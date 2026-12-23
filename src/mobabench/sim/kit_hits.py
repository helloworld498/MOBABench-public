"""What hits do under the rules of ranked hero kits (part of `Kits`, see kits.py): parry, marks, damage added to
basic attacks, redirected and stored damage, and what a kill or a landed hit gives its dealer.

What a hit switches on is collected in `now` and applied in `finish`, after all damage of the tick, so the order of
hits cannot matter.
"""
from __future__ import annotations

from .grid import in_range
from .kit_data import fresh
from .ruleset import STRUCTURES


class HitMixin:
    def own_effect(self, sim, u, ab, e, g, tick) -> None:
        st, aid, kind = u.m["kit"], ab["id"], e["type"]
        if kind == "parry":
            u.parry_until, u.parry_stun = tick + e["ticks"], e["stun_ticks"]
            sim.emit("parry_stance", sim.seers(u), unit=u.id, ability=aid, ticks=e["ticks"])
            return
        if kind == "next_attack":
            st["charges"][aid] = [e["charges"], tick + e["ticks"], ab["rank"]]
        if kind not in ("buff", "redirect", "store", "chase"):
            return
        b = st["buffs"][aid] = {"type": kind, "until": tick + e["ticks"], "rank": ab["rank"]}
        if kind == "buff":
            b.update({k: v for k, v in e.items() if k not in ("type", "ticks", "fill_passive")})
            p = sim.kits[u.kit]["passive"]
            if e.get("fill_passive"):
                st["stacks"] = [p["max_stacks"], tick + max(p["ticks"], e["ticks"])]
        elif kind == "redirect":
            b.update(redirect_pct=e["redirect_pct"], r2=e["r2"],
                     left=sim.match.combat.amount(e["amount"], e, g["power"], bonus=False))
        elif kind == "store":
            b.update(store_pct=e["store_pct"], cap=e["cap"], stored=0, power=g["power"])       # stored: hundredths
            st["recast"][aid] = {"from": tick + e["recast_after"], "until": b["until"]}
        else:
            b.update(target=g["tgt"].id, chase_mc=e["chase_mc"])

    def landed_beside(self, sim, u, ab) -> None:
        for e in ab["own"]:
            if e["type"] == "beside_marked" and any(
                    sim.units[i].alive and u.id + ":" + e["mark"] in sim.units[i].m["on"].get("marks", {})
                    and in_range(u.pos, sim.units[i].pos, 3) for i in sim.hero_ids):
                u.m["kit"]["buffs"][ab["id"]] = {"type": "buff", "until": sim.tick + e["ticks"], "rank": ab["rank"],
                                                 "speed_mc": e["speed_mc"]}

    def parried(self, sim, u, v, ab, stuns) -> bool:
        """The first ability or attack a hero aims at a hero in its parry stance has no effect."""
        if v.parry_until <= sim.tick or u.kind != "hero" or self.now["first"].get(v.id) != (u.id, ab["id"]):
            return False
        sim.emit("parry", sim.seers(v) | {u.team}, unit=v.id, src=u.id, ability=ab["id"])
        n = sim.match.neutrals
        if v.parry_stun and not (n is not None and n.asc.guards_parry(sim, u, v)):
            stuns.setdefault(u.id, []).append((v.id, ab["id"], v.parry_stun, "parry"))
        v.parry_until = sim.tick
        return True

    def meet(self, sim, resolutions, groups) -> None:
        """Which of several direct hits of one tick a parry stance stops: abilities before basic attacks, then the
        nearest hero, then the lower number in its id."""
        direct = [(r["unit"], r["ab"], r["tgt"]) for r in resolutions if r["ab"]["target"] == "enemy"]
        direct += [(g["unit"], g["ab"], v) for g in groups if g["direct"] for v, _, _ in g["victims"]]
        best = {}
        for u, ab, v in direct:
            if u.kind == "hero" and v.parry_until > sim.tick:
                key = (ab["basic"], (u.pos[0] - v.pos[0]) ** 2 + (u.pos[1] - v.pos[1]) ** 2, u.id, ab["id"])
                best[v.id] = min(best.get(v.id, key), key)
        self.now["first"] = {i: k[2:] for i, k in best.items()}

    def use_marks(self, sim, u, v, aid, power, hits) -> None:
        """Damage added by the marks of `u` on `v` that this ability uses up."""
        marks = (v.m or {}).get("on", {}).get("marks", {})
        for name, ranks in sorted(sim.kits[u.kit]["ranks"].items()):
            for e in ranks[0]["effects"]:
                if e["type"] == "mark" and aid in e["used_by"] and u.id + ":" + name in marks:
                    rank = marks.pop(u.id + ":" + name)[1]
                    e = next(e for e in ranks[rank - 1]["effects"] if e["type"] == "mark")
                    self._add(sim, u, v, aid, e, power, name, hits)

    def _add(self, sim, u, v, aid, e, power, by, hits) -> None:
        amount = sim.match.combat.amount(e["amount"], e, power, bonus=False)
        if amount > 0:
            hits.setdefault(v.id, []).append((u.id, aid, amount, None, {
                "type": e["damage_type"], "power": power, "crit": False, "basic": aid == sim.kits[u.kit]["basic"],
                "added": {"added_by": by}}))

    def on_basic(self, sim, u, v, power, hits) -> None:
        """What a basic attack of a hero that landed adds to it, and what it brings back."""
        if u.kind != "hero" or v.kind in STRUCTURES:
            return
        kit, st, tick = sim.kits[u.kit], u.m["kit"], sim.tick
        for aid, c in sorted(st["charges"].items()):
            if c[0] > 0 and c[1] > tick:
                e = next(e for e in kit["ranks"][aid][c[2] - 1]["own"] if e["type"] == "next_attack")
                self._add(sim, u, v, kit["basic"], e, power, aid, hits)
                c[0] -= 1
        st["charges"] = {k: c for k, c in st["charges"].items() if c[0] > 0}
        self.use_marks(sim, u, v, kit["basic"], power, hits)
        if v.kind != "hero":
            return
        p, key = kit["passive"], "cut_off:" + v.id
        if p["id"] == "cut_off" and st["cd"].get(key, 0) <= tick and not any(
                i != v.id and sim.units[i].alive and sim.units[i].team == v.team
                and in_range(v.pos, sim.units[i].pos, p["r2"]) for i in sim.hero_ids):
            st["cd"][key] = tick + p["cooldown_ticks"]
            hits.setdefault(v.id, []).append((u.id, kit["basic"], p["base"] + p["force_pct"] * power["force"] // 100,
                                              None, {"type": p["damage_type"], "power": power, "crit": False,
                                                     "basic": True, "added": {"added_by": p["id"]}}))
        p, key = sim.kits[v.kit]["passive"], "barbs:" + u.id
        if p["id"] == "barbs" and u.alive and v.m["kit"]["cd"].get(key, 0) <= tick:
            v.m["kit"]["cd"][key] = tick + p["every_ticks"]
            back = sim.match.combat.snapshot(sim, v, next(iter(sim.kits[v.kit]["ranks"].values()))[0])
            hits.setdefault(u.id, []).append((v.id, p["id"], p["base"] + p["plating_pct"] * back["plating"] // 1000,
                                              None, {"type": p["damage_type"], "power": back, "crit": False,
                                                     "basic": False, "added": {"reflected": True}}))

    def between(self, sim, src, v, amount) -> int:
        """Damage between a hero and the one it challenged."""
        for a, b, name, sign in ((src, v, "deal_pct", 1), (v, src, "take_pct", -1)):
            if a is None or b is None or a.kind != "hero":
                continue
            for c in a.m["kit"]["buffs"].values():
                if c["type"] == "challenge" and c["target"] == b.id and c["until"] > sim.tick:
                    amount = amount * (100 + sign * c[name]) // 100
        return amount

    def redirect(self, sim, v, src_id, aid, loss) -> int:
        """Part of the hp loss of a hero that another hero of its team takes instead."""
        if v.kind != "hero" or loss <= 0:
            return 0
        best = None
        for i in sim.hero_ids:
            p = sim.units[i]
            for b in p.m["kit"]["buffs"].values():
                if b["type"] == "redirect" and p.alive and p.team == v.team and p is not v and b["left"] > 0 \
                        and b["until"] > sim.tick and in_range(p.pos, v.pos, b["r2"]) \
                        and (best is None or b["redirect_pct"] > best[1]["redirect_pct"]):
                    best = (p, b)
        if best is None:
            return 0
        n = min(best[1]["left"], loss * best[1]["redirect_pct"] // 100)
        best[1]["left"] -= n
        if n:
            self.now["moved"].append((best[0], src_id, aid, n, v.id))
        return n

    def take_over(self, sim, hits) -> dict:
        """Redirected damage reaches its new target: no second reduction, but shields absorb it. Returns
        {unit id: killer id} and adds the units to `hits`."""
        killers = {}
        for p, src, aid, amount, first in self.now["moved"]:
            hits.setdefault(p.id, [])
            absorbed = self.absorb(p, amount) if p.shield > 0 and p.shield_until > sim.tick else 0
            was_up = p.hp > 0
            p.hp = max(0, p.hp - (amount - absorbed))
            if was_up and p.hp == 0:
                killers[p.id] = src
            sim.emit("attack_hit", sim.seers(p), src=src, dst=p.id, ability=aid, amount=amount, hp=p.hp,
                     **({"absorbed": absorbed} if absorbed else {}), redirected_from=first)
            sim.match.on_damage(sim, p, src, amount - absorbed, False)
            if sim.match.neutrals is not None:
                sim.match.neutrals.asc.hit(sim, None, p, aid, amount, False, None)     # it took damage
        return killers

    def struck(self, sim, src, v, aid, lost, info, killed) -> None:
        """One hit took `lost` hp from `v`. Collects what follows from it."""
        now, tick, added = self.now, sim.tick, info["added"]
        if killed:
            now["slain"][v.id] = (src and src.id, aid, info["power"], added)
        if src is None or src.kind != "hero":
            return
        hero = v.kind == "hero"
        if hero:
            for b in v.m["kit"]["buffs"].values():
                if b["type"] == "store" and b["until"] > tick:
                    b["stored"] = min(100 * b["cap"], b["stored"] + lost * b["store_pct"])
        if added:
            return
        p, heal = sim.kits[src.kit]["passive"], 0
        if hero and p["id"] == "abrasion" and (info["basic"] or aid == p["also"]):
            now["worn"].append((v, src.id))
        if info["basic"]:
            now["stacks"].add(src.id)
            for b in src.m["kit"]["buffs"].values():
                if b["until"] > tick and b["type"] == "buff":
                    heal += lost * b.get("siphon_pct", 0) // 100
                    if hero and "shorten" in b:
                        now["refund"][src.id] = (b["shorten"], b["shorten_ticks"])
        else:
            pct, others = info.get("drain", (0, 0))
            heal = lost * pct * (100 if hero else others) // 10000
            if hero and p["id"] == "tension" and v.slow_pct and v.slow_until > tick:
                now["tension"].add((src.id, aid, info["power"]["cast"]))
        if heal:
            now["heals"].append((src, sim.kits[src.kit]["abilities"][aid], src, heal))

    def healed(self, sim, u, tgt, before, gained) -> None:
        """Mana back for healing a weakened ally."""
        p = sim.kits[u.kit]["passive"]
        if p["id"] == "triage" and u is not tgt and gained > 0 and tgt.kind == "hero" and u.alive and "mana" in u.m \
                and before * 100 < p["below_pct"] * self._full(sim, tgt) and u.m["kit"]["cd"].get("triage", 0) <= sim.tick:
            u.m["kit"]["cd"]["triage"] = sim.tick + p["every_ticks"]
            u.m["mana"] = min(1000 * sim.match.combat.max_mana(sim, u), u.m["mana"] + 1000 * p["mana"])

    def fallen(self, sim, dead) -> None:
        """Deaths of a tick: kills pay their hero, then everything temporary of the dead ends."""
        tick = sim.tick
        for v, killer, _ in dead:
            k = sim.units.get(killer)
            if v.kind != "hero" or k is None or k.kind != "hero" or k.team == v.team:
                continue
            p, st = sim.kits[k.kit]["passive"], k.m["kit"]
            if p["id"] == "death_rhythm":
                k.ready[p["refresh"]] = min(k.ready[p["refresh"]], tick)
                left = k.ready[p["halve"]] - tick
                if left > 0:
                    k.ready[p["halve"]] = tick + left // 2
            by, aid, power, added = self.now["slain"].get(v.id, (None,) * 4)
            ab = sim.kits[k.kit]["ranks"].get(aid, (None,))[0]
            if by == k.id and ab is not None and ab["kill_recast_ticks"] and not power["again"] and not added:
                st["recast"][aid] = {"from": tick + 1, "until": tick + 1 + ab["kill_recast_ticks"]}
        for v, _, _ in dead:
            if v.m is not None:
                v.m["on"] = {}
            if v.kind == "hero":
                v.m["kit"].update(fresh())
                v.parry_until = min(v.parry_until, tick)

    def control(self, sim, stuns) -> None:
        """Roots, silences and slows on the survivors, after the stuns; they interrupt channels."""
        tick, n = sim.tick, sim.match.neutrals
        for vid, src, aid, kind, ticks, pct in sorted(self.now["control"]):
            v = sim.units[vid]
            if not v.alive or kind != "slow" and v.m.get("steadfast"):
                continue
            on = v.m.setdefault("on", {})
            if kind == "slow":
                pct = pct if n is None else n.asc.control(sim, v, pct)
                on.setdefault("slows", {})[src + ":" + aid] = [pct, tick + ticks]
                self._slow(v, tick)
            else:
                ticks = ticks if n is None else n.asc.control(sim, v, ticks)
                on[kind] = max(on.get(kind, 0), tick + ticks)
            sim.emit(kind, sim.seers(v), src=src, dst=vid, ability=aid, ticks=ticks,
                     **({"slow_pct": pct} if kind == "slow" else {}))
            if kind == "silence":
                self.stop_channel(sim, v, "silence")
        for vid in stuns:
            if sim.units[vid].alive and sim.units[vid].stun_until > tick:
                self.stop_channel(sim, sim.units[vid], "stun")

    def finish(self, sim) -> None:
        """What the hits of the tick switched on, for the ticks after it."""
        tick, units, now = sim.tick, sim.units, self.now
        for v, src, aid, ticks, rank in now["marks"]:
            if v.alive:
                v.m.setdefault("on", {}).setdefault("marks", {})[src + ":" + aid] = [tick + 1 + ticks, rank]
        for v, src in now["worn"]:
            if v.alive:
                p, worn = sim.kits[units[src].kit]["passive"], v.m["on"].setdefault("worn", {})
                old = worn.get(src, (0, 0))[0]
                worn[src] = [min(p["max_stacks"], old + 1), tick + 1 + p["ticks"], p["plating"]]
        gain = {}
        for uid in now["stacks"]:
            if sim.kits[units[uid].kit]["passive"]["id"] in ("frenzy", "momentum"):
                gain[uid] = 1
        for uid, _, _ in now["tension"]:
            gain[uid] = gain.get(uid, 0) + 1
        for uid, n in sorted(gain.items()):
            u, p = units[uid], sim.kits[units[uid].kit]["passive"]
            if u.alive:
                old = u.m["kit"]["stacks"]
                u.m["kit"]["stacks"] = [min(p["max_stacks"], (old[0] if old[1] > tick else 0) + n),
                                        max(old[1], tick + 1 + p["ticks"])]
        for uid, (aid, ticks) in now["refund"].items():
            if units[uid].ready[aid] > tick:
                units[uid].ready[aid] = max(tick, units[uid].ready[aid] - ticks)
        for uid in sim.hero_ids:
            st, p = units[uid].m["kit"], sim.kits[units[uid].kit]["passive"]
            for b in st["buffs"].values():
                if b.get("extend_ticks") and b["until"] > tick and st["stacks"][0] >= p["max_stacks"] \
                        and st["stacks"][1] > tick:
                    b["until"] += b.pop("extend_ticks")
        self.near = None
        self._clear()

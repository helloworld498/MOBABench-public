"""The wilds (`rules.match.wilds`): camps of several kinds, river camps, and the hunter item's effects.

Active when the rules have the block; the match then lists its camps with a `camp` (their kind). All numbers
are data (`config/wilds.*.json`). Brush is terrain, see grid.py; what it hides follows from there.

A team knows about camps only what it has seen: `known` keeps, for each team and camp, the last sighting.
"""
from __future__ import annotations

from .grid import in_range
from .ruleset import effective_stats

NEUTRAL = "neutral"
KEYS = {"leash_range", "growth", "clear_heal", "cull_lock_ticks", "camps"}
CAMP = {"units", "gold", "xp", "first_spawn_tick", "respawn_ticks"}
EXTRAS = {"buff": {"force", "flux", "recovery", "ticks"}, "beacon": {"sight", "ticks"}}
GROWTH = {"interval_ticks", "max_steps", "hp_pct", "damage_pct", "gold_pct", "xp_pct"}
AROUND = ((0, 0), (0, 1), (0, -1), (1, 0), (-1, 0))       # home cells of the creatures of one camp
CALM_TICKS = 50         # a creature that never fights back regains its hp after this time without damage


def validate(cfg) -> dict:
    if not isinstance(cfg, dict) or set(cfg) != KEYS or set(cfg["growth"]) != GROWTH \
            or set(cfg["clear_heal"]) != {"max_hp_pct", "max_mana_pct"} or cfg["growth"]["interval_ticks"] < 1:
        raise ValueError("wilds needs exactly: %s" % ", ".join(sorted(KEYS)))
    for name, c in cfg["camps"].items():
        if not CAMP <= set(c) <= CAMP | set(EXTRAS) or not 1 <= len(c["units"]) <= len(AROUND):
            raise ValueError("wilds.camps.%s needs %s" % (name, ", ".join(sorted(CAMP))))
        for extra, keys in EXTRAS.items():
            if extra in c and set(c[extra]) != keys:
                raise ValueError("wilds.camps.%s.%s needs %s" % (name, extra, ", ".join(sorted(keys))))
    return cfg


class Wilds:
    def __init__(self, ms, sim):
        self.cfg = validate(ms.cfg["wilds"])
        if ms.combat is None or ms.shop is None:
            raise ValueError("wilds need the shop")
        self.sites = [s for s in ms.sites if "camp" in s]
        for s in self.sites:
            if s["camp"] not in self.cfg["camps"]:
                raise ValueError("unknown kind of camp %r" % s["camp"])
            s.update(units=[], next=self.cfg["camps"][s["camp"]]["first_spawn_tick"])
        self.known = {t: {s["id"]: [None, 0, s["next"]] for s in self.sites} for t in sim.teams}
        self.locks = {}                 # [unit id, team] -> tick until which this team cannot cull it again
        self.culls = []                 # culls of the current tick
        self.fed = {}                   # hero id -> damage dealt to neutral units on the current tick

    def canonical(self) -> dict:
        return {"units": [s["units"] for s in self.sites], "known": self.known,
                "locks": sorted([*k, v] for k, v in self.locks.items())}

    def kind(self, s) -> dict:
        return self.cfg["camps"][s["camp"]]

    def steps(self, tick) -> int:
        g = self.cfg["growth"]
        return min(g["max_steps"], tick // g["interval_ticks"])

    # ------------------------------------------------------------- appearing
    def tick(self, sim, ms, occ) -> None:
        for k in [k for k, until in self.locks.items() if until <= sim.tick or not sim.units[k[0]].alive]:
            del self.locks[k]
        for s in self.sites:
            if s["next"] is None or s["next"] > sim.tick:
                continue
            taken, cells, n = occ(), [], self.steps(sim.tick)
            for i, _ in enumerate(self.kind(s)["units"]):
                home = (s["pos"][0] + AROUND[i][0], s["pos"][1] + AROUND[i][1])
                if home in taken or not sim.grid.walkable(home):
                    break
                cells.append(home)
            else:
                g = self.cfg["growth"]
                s["n"] += 1
                s["next"] = None
                for i, (kit, home) in enumerate(zip(self.kind(s)["units"], cells)):
                    uid = "%s.%d%s" % (s["id"], s["n"], "abcde"[i] if len(cells) > 1 else "")
                    hp = sim.kits[kit]["hp"] * g["hp_pct"] * n // 100
                    ms._add_unit(sim, uid, NEUTRAL, kit, "neutral", home, {
                        "home": home, "site": ms.sites.index(s), "aggro": None, "died": None, "tally": [-1, {}],
                        "step": n}, [{"stat": "max_hp", "add": hp}, {"stat": "damage_pct", "add": g["damage_pct"] * n}])
                    s["units"].append(uid)
                    taken.add(home)
                s["unit"] = s["units"][0]

    # -------------------------------------------------------------- behaviour
    def drive(self, sim, ms, u, seen, guard) -> None:
        """`guard`: the common rule of neutral guards. The creatures of one camp answer together."""
        s = ms.sites[u.m["site"]]
        if "patrol" in s:
            self._walk(sim, u, s["patrol"])
            return
        last = sim.tick - 1
        if u.m["tally"][0] != last and len(s["units"]) > 1:
            dealt = {}
            for uid in s["units"]:
                t, by = sim.units[uid].m["tally"]
                for src, n in by.items() if t == last and uid != u.id else ():
                    dealt[src] = dealt.get(src, 0) + n
            if dealt and u.m["aggro"] is None:
                u.m["aggro"] = min(dealt, key=lambda i: (-dealt[i], i))
        guard(sim, ms, u, seen, int(self.cfg["leash_range"] * 2))

    @staticmethod
    def _walk(sim, u, ends) -> None:
        """Back and forth between two cells, whatever happens to it."""
        m = u.m
        leg = m.setdefault("leg", 0)
        if u.pos == ends[leg]:
            leg = m["leg"] = 1 - leg
        if u.order is None or u.order["kind"] != "move" or u.order["path"][0] != ends[leg]:
            u.order = {"kind": "move", "path": [ends[leg]], "wp": 0}
            u.blocked = 0
        if m["tally"][0] < sim.tick - CALM_TICKS:
            u.hp = effective_stats(u, sim.kits[u.kit], sim.tick)["max_hp"]

    # ------------------------------------------------------- the hunter item
    @staticmethod
    def cull_damage(e, level) -> int:
        return e["cull_base"] + e["cull_per_level"] * (level - 1)

    def check_cull(self, sim, unit, e, target):
        tgt = sim.units.get(target)
        if tgt is None:
            return "unknown_target"
        if tgt.kind != "neutral":
            return "bad_target"
        if target in sim.known_dead[unit.team]:
            return "target_dead"
        if not tgt.alive or target not in sim.visible[unit.team]:
            return "target_not_visible"
        if not in_range(unit.pos, tgt.pos, int(e["cull_range"] * 2)):
            return "out_of_range"
        return "culled_recently" if self.locks.get((target, unit.team), 0) > sim.tick else None

    def cull(self, sim, unit, e, target) -> None:
        self.locks[(target, unit.team)] = sim.tick + self.cfg["cull_lock_ticks"]
        self.culls.append((target, (unit.id, "cull", self.cull_damage(e, unit.m["level"]), None, {
            "type": "pure", "power": {"breach": 0, "disruption": 0}, "crit": False, "basic": False,
            "added": {"item": e["item"]}, "fixed": True})))

    def hits(self) -> list:
        out, self.culls = self.culls, []
        return out

    def dealt(self, sim, ms, src, v, amount) -> int:
        """A hit of a hero on a neutral unit, with the item's bonus."""
        if v.kind != "neutral" or src is None or src.kind != "hero":
            return amount
        e = ms.combat.effect(src, "hunter")
        return amount if e is None else amount * (100 + e["damage_pct"]) // 100

    def hurt(self, v, src, loss) -> None:
        if v.kind == "neutral" and src is not None and src.kind == "hero":
            self.fed[src.id] = self.fed.get(src.id, 0) + loss

    def heals(self, sim, ms) -> list:
        """[(hero, source, hero, amount)] for the damage of this tick, in the format of effects.py."""
        out, fed, self.fed = [], self.fed, {}
        for uid in sorted(fed):
            h = sim.units[uid]
            e = ms.combat.effect(h, "hunter")
            n = 0 if e is None else fed[uid] * e["heal_pct"] // 100
            if n:
                out.append((h, {"id": e["item"]}, h, n))
        return out

    # --------------------------------------------------------------- captures
    def fallen(self, sim, ms, v, k, seers) -> None:
        """A creature died: its reward at once, the rest when it was the last of its camp."""
        s = ms.sites[v.m["site"]]
        c, g, tick = self.kind(s), self.cfg["growth"], sim.tick
        dealt = {t: 0 for t in sim.teams}
        for src, n in v.m["tally"][1].items() if v.m["tally"][0] == tick else ():
            dealt[sim.units[src].team] += n
        a, b = sim.teams
        # hits of both teams on the killing tick: the team that dealt more on it, nobody on an exact tie
        team = None if dealt[a] == dealt[b] else a if dealt[a] > dealt[b] else b
        k = k if k is not None and k.kind == "hero" and k.team == team else None
        s["units"].remove(v.id)
        s["unit"] = s["units"][0] if s["units"] else None
        if team is not None:
            n = v.m["step"]
            ms._share(sim, team, v.pos, c["gold"] * (100 + g["gold_pct"] * n) // 100,
                      c["xp"] * (100 + g["xp_pct"] * n) // 100, "camp", k)
        if s["units"]:
            return
        s["next"] = tick + c["respawn_ticks"]
        for t in sim.teams:
            if t in seers:
                self.known[t][s["id"]] = [tick, 0, s["next"]]
        sim.emit("camp_cleared", seers, camp=s["id"], kind=s["camp"], team=team, next_spawn_tick=s["next"])
        if team is None:
            return
        ms.stats[team]["camps"] += 1
        if "beacon" in c:
            self._beacon(sim, ms, team, s, c["beacon"])
        if k is not None and k.alive and k.hp > 0:
            self._restore(sim, ms, k)
            if "buff" in c:
                k.m["rune"] = tick + c["buff"]["ticks"]

    def _restore(self, sim, ms, h) -> None:
        r, full = self.cfg["clear_heal"], effective_stats(h, sim.kits[h.kit], sim.tick)["max_hp"]
        gained = max(0, min(full - h.hp, full * r["max_hp_pct"] // 100))
        h.hp += gained
        if "mana" in h.m:
            top = ms.combat.max_mana(sim, h) * 1000
            h.m["mana"] = min(top, h.m["mana"] + top * r["max_mana_pct"] // 100)
        sim.emit("heal", sim.seers(h), src=h.id, dst=h.id, ability="camp_cleared", amount=gained, hp=h.hp)

    @staticmethod
    def _beacon(sim, ms, team, s, b) -> None:
        sim.wards.append({"id": "mw%d" % ms.next_ward, "team": team, "pos": s["pos"], "sight": b["sight"],
                          "sight2": int(b["sight"] * 2), "expire": sim.tick + b["ticks"]})
        sim.emit("beacon", (team,), ward="mw%d" % ms.next_ward, camp=s["id"], pos=list(s["pos"]), ticks=b["ticks"])
        ms.next_ward += 1

    # ------------------------------------------------------------- knowledge
    def rune(self, u, tick):
        """The buff of a runehorn on this hero now, or None."""
        if u.m.get("rune", 0) <= tick:
            return None
        return next(c["buff"] for c in self.cfg["camps"].values() if "buff" in c)

    def look(self, sim) -> None:
        """After every tick: what each team sees of each camp now. A sighting never tells more than that."""
        now = sim.tick + 1
        for t in sim.teams:
            seen, mask = sim.visible[t], sim.vision[t]
            for s in self.sites:
                n = sum(1 for uid in s["units"] if uid in seen)
                old = self.known[t][s["id"]]
                if n:
                    self.known[t][s["id"]] = [now, n, None]
                elif mask & sim.grid.bit(s["pos"]):
                    self.known[t][s["id"]] = [now, 0, None if old[2] is not None and old[2] < now else old[2]]

    def view(self, team, tick) -> list:
        out = []
        for s in self.sites:
            last, n, due = self.known[team][s["id"]]
            out.append({"id": s["id"], "camp": s["camp"], "pos": list(s["pos"]), "last_seen_tick": last,
                        "creatures_seen": n, "next_spawn_tick": None if due is not None and due < tick else due})
        return out

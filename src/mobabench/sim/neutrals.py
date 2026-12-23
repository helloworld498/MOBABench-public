"""Neutral objectives of a match: Brood Nests, Convergence, Warden and Sovereign.

Active when a scenario lists sites with a `type` and the rules have `rules.match.objectives`. Every part
(`nests`, `convergence`, `warden`, `sovereign`) is optional; all numbers are data. A sovereign needs a
convergence, because it first appears after one team's Ascension.

Nothing here depends on the order of units, except the lowest id as the last tie-break of a guard's target.
"""
from __future__ import annotations

from . import ascension
from .combat import roll
from .grid import in_range
from .ruleset import STRUCTURES, effective_stats

PARTS = {"nest": "nests", "convergence": "convergence", "warden": "warden", "sovereign": "sovereign"}
BONUSES = ("damage_dealt_pct", "plating", "insulation", "max_hp_pct", "speed_mc", "recovery", "support_pct")
KEYS = {
    "nests": {"kits", "spawn_ticks", "leash_range", "gold", "xp", "reward"},
    "convergence": {"kits", "first_spawn_tick", "respawn_ticks", "announce_ticks", "leash_range", "gold", "xp",
                    "heavy", "pulses", "variants", "ascension"},
    "warden": {"kits", "first_spawn_tick", "respawn_ticks", "hp_growth", "leash_range", "gold", "xp", "heavy",
               "pulses", "buff"},
    "sovereign": {"kits", "after_ascension_ticks", "respawn_ticks", "hp_growth", "leash_range", "gold", "xp",
                  "heavy", "pulses", "buff"},
}
PLAIN = {"pct": 100, "force": 0, "flux": 0, "breach": 0, "disruption": 0, "crit": False}
NEUTRAL = "neutral"


def validate(cfg) -> dict:
    """The parts that are on. Raises ValueError on anything unclear."""
    if not isinstance(cfg, dict) or set(cfg) - set(KEYS):
        raise ValueError("objectives: known parts are %s" % ", ".join(KEYS))
    out = {k: v for k, v in cfg.items() if v}
    for name, part in out.items():
        if set(part) != KEYS[name]:
            raise ValueError("objectives.%s needs exactly: %s" % (name, ", ".join(sorted(KEYS[name]))))
    if "nests" in out and len(out["nests"]["kits"]) != len(out["nests"]["spawn_ticks"]):
        raise ValueError("objectives.nests needs one kit per cycle")
    conv = out.get("convergence")
    if conv is not None:
        if not len(conv["kits"]) == len(conv["gold"]) == len(conv["xp"]) <= len(conv["variants"]):
            raise ValueError("objectives.convergence needs gold and xp for every kit, and enough variants")
        if any(set(b) - set(BONUSES) for b in conv["variants"].values()):
            raise ValueError("objectives.convergence: known bonuses are %s" % ", ".join(BONUSES))
        ascension.validate(conv["ascension"]["combinations"], conv["variants"])
    elif "sovereign" in out:
        raise ValueError("a sovereign needs a convergence")
    return out


class Neutrals:
    def __init__(self, ms, sim):
        self.cfg = validate(ms.cfg["objectives"])
        if ms.combat is None or not ms.combat.resist or ms.combat.shop is None:
            raise ValueError("objectives need resistances and the shop")
        self.sites = [s for s in ms.sites if s.get("type")]
        self.brood = {t: 0 for t in sim.teams}
        self.won = {t: [] for t in sim.teams}           # variants by team, in order of capture
        self.ascended = None
        self.announced = 0                              # variants made public so far
        self.blasts = []                                # area damage of the current tick
        self.burning = {}                               # unit id -> [hero id, last tick, next tick]
        self.slowed = {}                                # unit id -> [percent, tick it ends]
        conv = self.cfg.get("convergence")
        self.asc = ascension.Ascension(
            ascension.validate(conv["ascension"]["combinations"], conv["variants"]) if conv else {})
        names = sorted(conv["variants"]) if conv else []
        self.order = []                                 # a draw without repeats, fixed by the match seed
        while names:
            self.order.append(names.pop(roll(sim.seed, len(names), "convergence") * len(names) // 100))
        for s in self.sites:
            part = self.cfg[PARTS[s["type"]]]
            s["next"] = part["spawn_ticks"][0] if s["type"] == "nest" else part.get("first_spawn_tick")
        for t in sim.teams:
            ms.stats[t].update(nests=0, convergences=0, sovereigns=0)

    def part(self, ms, u) -> dict:
        return self.cfg[PARTS[ms.sites[u.m["site"]]["type"]]]

    def canonical(self) -> dict:
        return {"brood": self.brood, "won": self.won, "ascended": self.ascended, "announced": self.announced,
                "burning": self.burning, "slowed": self.slowed, "order": self.order}

    # ------------------------------------------------------------- appearing
    def tick(self, sim, ms, occ) -> None:
        now = sim.tick
        for s in self.sites:
            u = sim.units.get(s["unit"])
            if u is not None and u.m["tally"][0] == now - 1:        # also while it is stunned
                for src, amount in u.m["tally"][1].items():
                    u.m["foes"][src] = u.m["foes"].get(src, 0) + amount
        for s in self.sites:
            part = self.cfg[PARTS[s["type"]]]
            if s["next"] is None:
                continue
            if s["type"] == "convergence" and s["unit"] is None and self.announced == s["n"] \
                    and s["next"] - part["announce_ticks"] <= now:
                self.announced += 1
                sim.emit("objective_announced", sim.teams, objective=s["id"], convergence_variant=self.order[s["n"]],
                         spawn_tick=s["next"])
            if s["next"] > now:
                continue
            if s["type"] == "nest":
                taken = occ()
                if s["unit"] is not None:
                    taken.discard(sim.units[s["unit"]].pos)
                    self._despawn(sim, ms, s)
                if self._spawn(sim, ms, s, part, part["kits"][s["n"]], taken):
                    s["next"] = part["spawn_ticks"][s["n"]] if s["n"] < len(part["kits"]) else None
            elif s["unit"] is None:
                if self._spawn(sim, ms, s, part, part["kits"][min(s["n"], len(part["kits"]) - 1)], occ()):
                    s["next"] = None
        self._shield_minions(sim)

    def _spawn(self, sim, ms, s, part, kit, occ) -> bool:
        x, y = s["pos"]
        cell = s["pos"] if s["pos"] not in occ else ms._nearest_free(
            sim, [(x + i, y + j) for i in range(-3, 4) for j in range(-3, 4)], s["pos"], 0, occ)
        if cell is None:
            return False
        grown = part.get("hp_growth", 0) * s["n"]
        s["n"] += 1
        s["unit"] = "%s.%d" % (s["id"], s["n"])
        ms._add_unit(sim, s["unit"], NEUTRAL, kit, "neutral", cell,
                     {"home": s["pos"], "site": ms.sites.index(s), "aggro": None, "died": None, "tally": [-1, {}],
                      "foes": {}, "swings": 0, "next_pulse": {}, "steadfast": s["type"] != "nest"},
                     [{"stat": "max_hp", "add": grown}] if grown else ())
        occ.add(cell)
        extra = {"convergence_variant": self.order[s["n"] - 1]} if s["type"] == "convergence" else {}
        sim.emit("objective_spawned", sim.teams, objective=s["id"], unit=s["unit"], pos=list(cell), **extra)
        return True

    def _despawn(self, sim, ms, s) -> None:
        u = sim.units[s["unit"]]
        u.alive, u.windup, u.order = False, None, None
        u.m["died"] = sim.tick
        ms.corpses.append([sim.tick + ms.cfg["corpse_ticks"], u.id])
        for t in sim.teams:
            sim.known_dead[t].add(u.id)
        sim.emit("objective_despawned", sim.teams, objective=s["id"], unit=u.id)
        s["unit"] = None

    # -------------------------------------------------------------- fighting
    def drive(self, sim, ms, u, seen, attack) -> None:
        """Order of one guard for this tick, and its timed area damage."""
        m, part, home, kit = u.m, self.part(ms, u), u.m["home"], sim.kits[u.kit]
        leash2 = int(part["leash_range"] * 2)
        def valid(uid):
            t = sim.units[uid]
            return t.alive and in_range(home, t.pos, leash2)

        if m["aggro"] is None or not valid(m["aggro"]):
            fresh = m["aggro"] is None
            near = [((sim.units[i].pos[0] - u.pos[0]) ** 2 + (sim.units[i].pos[1] - u.pos[1]) ** 2, -n, i)
                    for i, n in m["foes"].items() if valid(i)]
            m["aggro"] = min(near)[2] if near else None
            if fresh and near:
                m["next_pulse"] = {p["id"]: sim.tick + p["every_ticks"] for p in part.get("pulses", ())}
        if m["aggro"] is None:
            m["foes"], m["next_pulse"], m["swings"] = {}, {}, 0
            u.hp = effective_stats(u, kit, sim.tick)["max_hp"]
            self._cancel(sim, u)
            if u.pos == home:
                u.order = None
            elif u.order is None or u.order["kind"] != "move":
                u.order = {"kind": "move", "path": [home], "wp": 0}
                u.blocked = 0
            return
        tgt = sim.units[m["aggro"]]
        seen.add(tgt.id)
        attack(u, kit["basic"], tgt)
        for p in part.get("pulses", ()):
            if m["next_pulse"][p["id"]] <= sim.tick:
                m["next_pulse"][p["id"]] += p["every_ticks"]
                self._pulse(sim, u, p, u.pos if p["center"] == "self" else tgt.pos)

    @staticmethod
    def _cancel(sim, u) -> None:
        """Announced area damage ends with the fight."""
        if any(f["src"] == u.id for f in sim.fields):
            sim.fields = [f for f in sim.fields if f["src"] != u.id]

    @staticmethod
    def shows(sim, team, f) -> bool:
        """Is this announced area shown to the team? Its centre is where a hero stood: the team must see that cell
        or have a hero inside."""
        return bool(sim.vision[team] & sim.grid.bit(f["center"])) or any(
            sim.units[i].alive and sim.units[i].team == team and sim.units[i].pos in f["cells"] for i in sim.hero_ids)

    def _pulse(self, sim, u, p, center) -> None:
        sim.emit("boss_ability", sim.seers(u), unit=u.id, ability=p["id"], ticks=p["telegraph_ticks"])
        if not p["telegraph_ticks"]:
            self.blasts.append({"src": u.id, "ability": p["id"], "center": center, "radius": p["radius"],
                                "damage": p["damage"], "type": p["damage_type"], "skip": None,
                                "slow": [p["slow_pct"], p["slow_ticks"]], "spell": True})
            return
        armed = sim.tick + p["telegraph_ticks"]
        sim.fields.append({"id": "f%d" % sim.next_field, "team": NEUTRAL, "src": u.id, "ability": p["id"],
                           "kind": "damage", "center": center, "radius2": int(p["radius"] * 2), "armed": armed,
                           "expire": armed + 1, "damage": p["damage"], "slow_pct": 0, "damage_type": p["damage_type"],
                           "cells": frozenset(sim.grid.disc(center, int(p["radius"] * 2))), "power": dict(PLAIN)})
        sim.next_field += 1

    def swing(self, sim, ms, u, ab, tgt, power) -> None:
        """Called when a guard's basic attack takes effect: every n-th one is stronger."""
        if "swings" not in u.m:
            return
        heavy = self.part(ms, u).get("heavy")
        u.m["swings"] += 1
        if not heavy or u.m["swings"] % heavy["every"]:
            return
        power["pct"] = heavy["damage_pct"]
        if heavy["radius"]:
            e = ab["effects"][0]
            self.blasts.append({"src": u.id, "ability": ab["id"], "center": tgt.pos, "radius": heavy["radius"],
                                "damage": e["amount"] * heavy["damage_pct"] // 100, "type": e["damage_type"],
                                "skip": tgt.id, "slow": [0, 0], "spell": False})

    def hits(self, sim) -> list:
        """[(victim id, hit)] of this tick's area damage and burns, in the format of effects.py."""
        out = []
        for b in self.blasts:
            for uid in sim.order_ids:
                v = sim.units[uid]
                if v.alive and v.team != NEUTRAL and v.kind not in STRUCTURES and uid != b["skip"] \
                        and in_range(b["center"], v.pos, int(b["radius"] * 2)) \
                        and not (b["spell"] and self.asc.guards(sim, v, sim.units[b["src"]], b["ability"])):
                    out.append((uid, (b["src"], b["ability"], b["damage"], None, {
                        "type": b["type"], "power": PLAIN, "crit": False, "basic": False, "added": None})))
                    if b["slow"][0]:
                        self.slowed[uid] = [self.asc.control(sim, v, b["slow"][0]), sim.tick + b["slow"][1]]
                        self._slow(v, sim.tick)
        self.blasts = []
        for uid, burn in sorted(self.burning.items()):
            v, buff = sim.units[uid], self.cfg["sovereign"]["buff"]
            if not v.alive:
                del self.burning[uid]
            elif burn[2] <= sim.tick:
                full = effective_stats(v, sim.kits[v.kit], sim.tick)["max_hp"]
                out.append((uid, (burn[0], "burn", full * buff["burn_max_hp_pct"] * buff["burn_every_ticks"]
                                  // (100 * buff["burn_ticks"]), None,
                                  {"type": "pure", "power": PLAIN, "crit": False, "basic": False,
                                   "added": {"burn": True}})))
                burn[2] += buff["burn_every_ticks"]
                if burn[2] > burn[1]:
                    del self.burning[uid]
        return out

    def apply_slows(self, sim) -> None:
        for uid in list(self.slowed):
            u = sim.units[uid]
            if self.slowed[uid][1] <= sim.tick or not u.alive:
                del self.slowed[uid]
                continue
            self._slow(u, sim.tick)

    def _slow(self, u, tick) -> None:
        """The stronger of two slows counts; this one comes back when the other has ended."""
        pct, until = self.slowed[u.id]
        if u.slow_until <= tick or pct >= u.slow_pct:
            u.slow_pct, u.slow_until = pct, until

    # ------------------------------------------------------------ team bonuses
    def boon(self, u, name, tick) -> dict | None:
        """The buff `name` of a hero that has it now."""
        if u is not None and u.kind == "hero" and u.m.get("boons", {}).get(name, 0) > tick:
            return self.cfg[name]["buff"]
        return None

    def dealt_pct(self, sim, src, structure) -> int:
        """Percentage of damage that a hero deals after its team's and its own bonuses."""
        pct = 100 + src.m.get("bonuses", {}).get("damage_dealt_pct", 0)
        b = self.boon(src, "warden", sim.tick)
        if b is not None:
            pct += b["damage_dealt_pct"] + (b["structure_damage_pct"] if structure else 0)
        return pct

    def dealt(self, sim, src, v, amount) -> int:
        if src is None or src.kind != "hero":
            return amount
        return amount * self.dealt_pct(sim, src, v.kind in STRUCTURES) // 100

    @staticmethod
    def support(src, amount) -> int:
        """A heal or shield given by `src`."""
        return amount * (100 + (src.m or {}).get("bonuses", {}).get("support_pct", 0)) // 100

    def struck(self, sim, v, dealt) -> str | None:
        """After all hits of a tick on `v`, with the direct damage by source: burns it, or returns the hero that
        executes it. Of several with the buff, the one that dealt most counts, then the lowest id."""
        able = [(-n, i) for i, n in dealt.items() if n > 0 and sim.units[i].team != v.team
                and self.boon(sim.units[i], "sovereign", sim.tick) is not None]
        if not able or v.hp <= 0 or v.kind in STRUCTURES:
            return None
        src, b = sim.units[min(able)[1]], self.cfg["sovereign"]["buff"]
        if v.kind == "hero" and v.hp * 100 < b["execute_below_pct"] * effective_stats(
                v, sim.kits[v.kit], sim.tick)["max_hp"]:
            return src.id
        old = self.burning.get(v.id)
        self.burning[v.id] = [src.id, sim.tick + b["burn_ticks"],
                              old[2] if old else sim.tick + b["burn_every_ticks"]]
        return None

    def speed(self, sim, u, cell, speed) -> int:
        """Movement budget of a step to `cell`: more while it leads to the nearest enemy hero in sight."""
        b = self.boon(u, "sovereign", sim.tick)
        if b is None:
            return speed
        foes = [sim.units[i].pos for i in sim.hero_ids if sim.units[i].team != u.team and i in sim.visible[u.team]]
        if not foes:
            return speed
        dist = lambda a, c: (a[0] - c[0]) ** 2 + (a[1] - c[1]) ** 2
        foe = min(foes, key=lambda c: (dist(c, u.pos), dist(c, cell)))
        return speed * (100 + b["pursuit_speed_pct"]) // 100 if dist(cell, foe) < dist(u.pos, foe) else speed

    def recall_ticks(self, sim, u, usual) -> int:
        b = self.boon(u, "warden", sim.tick)
        return usual if b is None else min(usual, b["recall_ticks"])

    def _shield_minions(self, sim) -> None:
        if "warden" not in self.cfg:
            return
        s, tick = self.cfg["warden"]["buff"]["minion_shield"], sim.tick
        holders = [sim.units[i] for i in sim.hero_ids if sim.units[i].alive and self.boon(sim.units[i], "warden", tick)]
        if not holders:
            return
        for uid in sim.order_ids:
            v = sim.units[uid]
            if v.kind == "minion" and v.alive and v.m.get("shield_at", 0) <= tick and any(
                    h.team == v.team and in_range(h.pos, v.pos, int(s["radius"] * 2)) for h in holders):
                v.shield, v.shield_until = s["amount"], tick + s["every_ticks"]
                v.m["shield_at"] = tick + s["every_ticks"]

    def minion_mods(self, team, kit, mods) -> list:
        """Modifiers of a minion that spawns now, with its team's nest captures."""
        n = self.brood[team]
        if not n:
            return mods
        r = self.cfg["nests"]["reward"]
        hp = kit["hp"] + sum(x["add"] for x in mods if x["stat"] == "max_hp")
        return list(mods) + [{"stat": "max_hp", "add": hp * r["minion_hp_pct"] * n // 100},
                             {"stat": "damage_pct", "add": r["minion_damage_pct"] * n}]

    def reinforcement(self, team, wave) -> list:
        """One more minion per lane in some waves, by the number of captured nests."""
        if "nests" not in self.cfg:
            return []
        r = self.cfg["nests"]["reward"]
        every = [e for need, e in r["every_waves"] if self.brood[team] >= need]
        return [r["reinforcement"]] if every and wave % min(every) == 0 else []

    # --------------------------------------------------------------- captures
    def _winner(self, sim, v) -> str:
        """The team whose hit killed the guard. Hits of both teams on that same tick: the team that dealt more
        on it, then more in the whole fight, then a draw by the match seed."""
        now, fight = {t: 0 for t in sim.teams}, {t: 0 for t in sim.teams}
        for src, n in v.m["tally"][1].items():
            now[sim.units[src].team] += n
        for src, n in v.m["foes"].items():
            fight[sim.units[src].team] += n
        a, b = sim.teams
        ka, kb = (now[a], fight[a]), (now[b], fight[b])
        if ka == kb:
            return sim.teams[roll(sim.seed, sim.tick, "capture") % 2]
        return a if ka > kb else b

    def taken(self, sim, ms, v, killer) -> None:
        s = ms.sites[v.m["site"]]
        part, kind, tick = self.part(ms, v), s["type"], sim.tick
        team = self._winner(sim, v)
        killer = killer if killer is not None and killer.team == team else None
        heroes = [sim.units[i] for i in sim.hero_ids if sim.units[i].team == team]
        s["unit"] = None
        self._cancel(sim, v)
        extra = {}
        if kind == "nest":
            self.brood[team] += 1
            ms.stats[team]["nests"] += 1
            ms._share(sim, team, v.pos, part["gold"], part["xp"], "nest", killer)
        else:
            i = min(s["n"], len(part["gold"])) - 1
            for h in heroes:
                ms.reward(sim, h, part["gold"][i], 0, kind)
            ms._share(sim, team, v.pos, 0, part["xp"][i], kind, killer)
            ms.stats[team][kind + "s"] += 1
            s["next"] = tick + part["respawn_ticks"]
        if kind == "convergence":
            extra["convergence_variant"] = self.order[s["n"] - 1]
            self.won[team].append(extra["convergence_variant"])
            if s["n"] >= len(part["kits"]):
                s["next"] = None
            if self.ascended is None and len(self.won[team]) >= part["ascension"]["captures"]:
                self.ascended, s["next"] = team, None
                for x in self.sites:
                    if x["type"] == "sovereign":
                        x["next"] = tick + self.cfg["sovereign"]["after_ascension_ticks"]
            self._grant(sim, heroes, part["variants"][extra["convergence_variant"]])
            if self.ascended == team:
                self.asc.begin(sim, team, self.won[team])
        elif "buff" in part:
            extra["buff_ticks"] = part["buff"]["ticks"]
            if kind == "warden":
                ms.buff[team] = tick + part["buff"]["ticks"]
            for h in heroes:
                if h.alive:
                    h.m.setdefault("boons", {})[kind] = tick + part["buff"]["ticks"]
        sim.emit("objective_taken", sim.teams, objective=s["id"], team=team, next_spawn_tick=s["next"], **extra)
        if kind == "convergence" and self.ascended == team and s["next"] is None \
                and len(self.won[team]) == part["ascension"]["captures"]:
            sim.emit("ascension", sim.teams, team=team, variants=list(self.won[team]),
                     effect=self.asc.id)

    def _grant(self, sim, heroes, gain) -> None:
        for h in heroes:
            kit = sim.kits[h.kit]
            before = effective_stats(h, kit, sim.tick)["max_hp"]
            have = h.m.setdefault("bonuses", {})
            for k, n in gain.items():
                have[k] = have.get(k, 0) + n
            if h.alive:
                h.hp += effective_stats(h, kit, sim.tick)["max_hp"] - before

    # ------------------------------------------------------------------ views
    def view(self, sim, ms, u, out) -> None:
        """What a team that sees a guard reads off it."""
        if "swings" not in u.m:
            return
        heavy = self.part(ms, u).get("heavy")
        if heavy:
            out["heavy_attack_in"] = heavy["every"] - u.m["swings"] % heavy["every"]
        if self.part(ms, u).get("pulses"):
            out["abilities_in"] = {k: max(0, t - sim.tick) for k, t in u.m["next_pulse"].items()}

    def public(self, ms, s) -> dict:
        """Public facts about a site beyond its position and timer."""
        out = {"type": s["type"], "spawned": s["n"]}
        if s["type"] == "convergence":
            shown = s["unit"] is not None or self.announced > s["n"]
            out["convergence_variant"] = self.order[self.announced - 1] if shown else None
        return out

    def totals(self) -> dict:
        return {"nests": dict(self.brood), "convergence": {t: list(v) for t, v in self.won.items()},
                "ascension": self.ascended, "ascension_effect": self.asc.id}

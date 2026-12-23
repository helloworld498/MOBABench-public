"""How the abilities of ranked hero kits take effect (part of `Kits`, see kits.py).

An ability that takes effect is a "group": its user, the units it hits, the friends it helps, where it moves its
user. `resolve` makes the group of a cast, `due` those of everything started earlier: later hits, pulses, bolts,
stored damage, channels. `protect` and `collect` feed them into the one resolution of the tick (effects.py), so
they are judged from the state at the start of the tick like everything else.
"""
from __future__ import annotations

from math import gcd, isqrt

from . import kit_motion as motion
from .effects import reveal
from .grid import in_range
from .orders import set_hold
from .ruleset import STRUCTURES, effective_stats


def group(u, ab, power, start, **more) -> dict:
    return {"unit": u, "ab": ab, "tgt": None, "cell": None, "power": power, "start": start, "spell": True,
            "victims": [], "friends": [], "effects": ab["effects"], "own": (), "first": True, "direct": not ab["area"],
            "center": None, "dir": None, "field": None, **more}


class CastMixin:
    # ------------------------------------------------------------------ what a cast does
    def foes(self, sim, team, inside) -> list:
        """Living enemies, neutral units included, structures not, on the cells for which `inside` is true."""
        return [v for v in (sim.units[i] for i in sim.order_ids) if v.alive and v.team != team
                and v.kind not in STRUCTURES and inside(v.pos)]

    @staticmethod
    def _around(sim, host, ab) -> list:
        return [v for v in (sim.units[i] for i in sim.hero_ids) if v.alive and v.team == host.team
                and in_range(host.pos, v.pos, ab["radius2"])]

    def resolve(self, sim, u, ab, tgt, cell, wd, power, taken) -> list:
        """Groups of an ability whose windup has just ended. `taken`: cells with a living unit."""
        tick, shape, again = sim.tick, ab["shape"], wd.get("again", False)
        power["again"] = again
        g = group(u, ab, power, None if again else wd["start"], own=ab["own"], tgt=tgt, cell=cell)
        store = u.m["kit"]["buffs"].get(ab["id"]) if again else None
        if store is not None and store["type"] == "store":
            return [self._release(sim, u, ab, store)]
        if again and ab["return_ticks"]:
            home = tuple(wd["home"])
            u_like = [home] + motion.beside(sim, u, home, taken, True)
            return [group(u, ab, power, wd["start"], effects=(), move=[] if home == u.pos else u_like)]
        hit = lambda units: [(v, 100, 0) for v in units]
        if ab["target"] == "ally":
            g["friends"] = [tgt]
            if shape == "aura":
                self.auras.append({"host": tgt.id, "src": u.id, "ability": ab["id"], "rank": ab["rank"],
                                   "at": tick + ab["every_ticks"], "left": ab["pulses"] - 1, "power": power,
                                   "start": wd["start"]})
                g["friends"] = self._around(sim, tgt, ab)
            if ab["channel_ticks"]:
                g["own"], g["channel"] = (), tgt.id
        elif shape == "around":
            g["victims"] = hit(self.foes(sim, u.team, lambda c: in_range(u.pos, c, ab["radius2"])))
            g["center"] = u.pos
        elif shape == "cone":
            g["victims"] = hit(self.foes(sim, u.team, lambda c: in_range(u.pos, c, ab["r2"])
                                         and motion.in_cone(u.pos, cell, c, ab["angle"]) and sim.grid.los(u.pos, c)))
            g["center"] = u.pos
        elif shape == "bolt":
            self._launch(sim, u, ab, cell, power, wd["start"])
        elif shape in ("zone", "well"):
            g["place"] = cell
        elif shape == "charge":
            foes = {sim.units[i].pos: i for i in sim.hero_ids if sim.units[i].alive and sim.units[i].team != u.team}
            path, met = motion.rush_path(sim, u, cell, ab["r2"], foes)
            g["move"], g["dir"] = path[::-1], (cell[0] - u.pos[0], cell[1] - u.pos[1])
            v = sim.units.get(met)
            if v is not None and in_range(next((c for c in g["move"] if c not in taken), u.pos), v.pos, 3):
                wall = not motion.passable(sim, v.pos, motion.step_to(v.pos, g["dir"], 1))
                g["victims"] = [(v, 100, sum(e.get("wall", 0) for e in ab["effects"]) if wall else 0)]
        elif shape == "dash":
            units = {sim.units[i].pos: i for i in sim.order_ids if sim.units[i].alive}
            g["move"] = motion.rush_path(sim, u, cell, ab["r2"], units)[0][::-1]
        elif shape == "blink":
            g["move"] = [cell] + motion.beside(sim, u, cell, taken, True)
        elif ab["target"] == "enemy":
            if not ab["harmless"]:
                g["victims"] = hit([tgt])
            if shape in ("leap", "blink_to"):
                g["move"] = [] if in_range(u.pos, tgt.pos, 3) else motion.beside(
                    sim, u, tgt.pos, taken, shape == "blink_to")
            if ab["return_ticks"]:
                u.m["kit"]["recast"][ab["id"]] = {"from": tick + 1, "until": tick + ab["return_ticks"] + 1,
                                                  "home": list(u.pos)}
            if ab["hits"] > 1:
                u.m["kit"]["later"].append({
                    "ability": ab["id"], "rank": ab["rank"], "target": tgt.id, "at": tick + ab["every_ticks"],
                    "left": ab["hits"] - 1, "power": power, "start": wd["start"]})
        return [g]

    def _launch(self, sim, u, ab, cell, power, start) -> None:
        cells = [[x, y, isqrt(10 ** 6 * ((x - u.pos[0]) ** 2 + (y - u.pos[1]) ** 2))]
                 for x, y in motion.ray(sim, u.pos, cell, ab["r2"])]
        if not cells:
            return
        b = {"id": "b%d" % self.next_bolt, "src": u.id, "team": u.team, "ability": ab["id"], "rank": ab["rank"],
             "from": list(u.pos), "cells": cells, "at": 0, "next": 0, "hit": [], "power": power, "start": start,
             "born": sim.tick}
        self.next_bolt += 1
        self.bolts.append(b)
        sim.emit("projectile", sim.seers(u), id=b["id"], src=u.id, ability=ab["id"], target=cells[-1][:2],
                 speed_mc=ab["bolt_speed_mc"], **{"from": list(u.pos)})

    def _release(self, sim, u, ab, store) -> dict:
        """The damage stored by a store effect, all around its user."""
        del u.m["kit"]["buffs"][ab["id"]]
        u.m["kit"]["recast"].pop(ab["id"], None)
        e = next(e for e in ab["own"] if e["type"] == "store")
        out = {**e, "type": "damage", "amount": e["amount"] + store["stored"] // 100}
        return group(u, ab, store["power"], None, effects=[out], direct=False, area=True, center=u.pos, victims=[
            (v, 100, 0) for v in self.foes(sim, u.team, lambda c: in_range(u.pos, c, e["r2"]))])

    # -------------------------------------------------------------- what was started earlier
    def due(self, sim, taken) -> list:
        tick, units, out = sim.tick, sim.units, []
        at = lambda src, aid, rank: sim.kits[units[src].kit]["ranks"][aid][rank - 1]
        for uid in sim.hero_ids:
            u = units[uid]
            st = u.m["kit"]
            if not u.alive:
                continue
            for aid, b in sorted(st["buffs"].items()):
                if b["type"] == "store" and b["until"] <= tick:
                    out.append(self._release(sim, u, at(uid, aid, b["rank"]), b))
            for n in [n for n in st["later"] if n["at"] <= tick]:
                ab, v = at(uid, n["ability"], n["rank"]), units[n["target"]]
                if v.alive and u.stun_until <= tick and v.id in sim.visible[u.team] and in_range(
                        u.pos, v.pos, ab["later_r2"]) and sim.grid.los(u.pos, v.pos):
                    out.append(group(u, ab, n["power"], n["start"], victims=[(v, 100, 0)], first=False))
                n["at"], n["left"] = n["at"] + ab["every_ticks"], n["left"] - 1
            st["later"] = [n for n in st["later"] if n["left"] > 0]
            o = u.order
            if o is not None and o["kind"] == "channel":
                host = units[o["target"]]
                if not host.alive:
                    self.stop_channel(sim, u, "target_dead")
                elif o["done"] <= tick:
                    ab = sim.kits[u.kit]["abilities"][o["ability"]]
                    set_hold(u)
                    near = in_range(u.pos, host.pos, 3)
                    if not near and not self.rooted(u, tick):
                        out.append(group(u, ab, None, tick, effects=(),
                                         move=motion.beside(sim, u, host.pos, taken, True)))
        for a in [a for a in self.auras if a["at"] <= tick]:
            host, ab = units[a["host"]], at(a["src"], a["ability"], a["rank"])
            if not host.alive:
                a["left"] = 0
                continue
            a["at"], a["left"] = a["at"] + ab["every_ticks"], a["left"] - 1
            out.append(group(units[a["src"]], ab, a["power"], a["start"], friends=self._around(sim, host, ab)))
        self.auras = [a for a in self.auras if a["left"] > 0 and units[a["host"]].alive]
        for f in sim.fields:
            w = f.get("well")
            if w is None or w["at"] != tick:
                continue
            ab = at(f["src"], f["ability"], w["rank"])
            w["at"], w["left"] = w["at"] + ab["every_ticks"], w["left"] - 1
            effects = [e for e in ab["effects"] if e["type"] != "damage" or not w["left"]]
            out.append(group(units[f["src"]], ab, f["power"], w["start"], effects=effects, center=f["center"],
                             field=f["id"], first=w["left"] == ab["pulses"] - 1,
                             victims=[(v, 100, 0) for v in self.foes(sim, f["team"], lambda c: c in f["cells"])]))
        self._fly(sim, out, at)
        return out

    def _fly(self, sim, out, at) -> None:
        """Bolts go on along their line. The last cell passed is looked at again: a unit may have stepped onto it
        from the next one."""
        keep = []
        for b in self.bolts:
            if b["born"] == sim.tick:
                keep.append(b)
                continue
            ab = at(b["src"], b["ability"], b["rank"])
            b["at"] += ab["bolt_speed_mc"]
            seen, stopped = max(0, b["next"] - 1), False
            while b["next"] < len(b["cells"]) and b["cells"][b["next"]][2] <= b["at"]:
                b["next"] += 1
            met = {v.pos: v for v in self.foes(sim, b["team"], lambda c: True) if v.id not in b["hit"]}
            for x, y, _ in b["cells"][seen:b["next"]]:
                v = met.get((x, y))
                if v is None:
                    continue
                pct = max(ab["pierce_floor_pct"], 100 - ab["pierce_loss_pct"] * len(b["hit"]))
                b["hit"].append(v.id)
                out.append(group(sim.units[b["src"]], ab, b["power"], b["start"], victims=[(v, pct, 0)]))
                if not ab["pierce_loss_pct"]:
                    stopped = True
                    break
            if not stopped and b["next"] < len(b["cells"]):
                keep.append(b)
        self.bolts = keep

    # --------------------------------------------------------- into the resolution of the tick
    def protect(self, sim, groups) -> None:
        """Shields, cleanses and the user's own effects, before the hits of the tick."""
        combat, tick = sim.match.combat, sim.tick
        neutrals = sim.match.neutrals
        for g in groups:
            u, ab, power = g["unit"], g["ab"], g["power"]
            for tgt in g["friends"]:
                for e in g["effects"]:
                    if e["type"] == "cleanse":
                        self.cleanse(sim, tgt)
                        sim.emit("cleanse", sim.seers(tgt), src=u.id, dst=tgt.id, ability=ab["id"])
                    elif e["type"] == "shield":
                        size = combat.amount(e["amount"], e, power, bonus=False)
                        self.shield(sim, u, tgt, ab, size, e["ticks"])
                        if e.get("caster_pct") and tgt is not u:
                            self.shield(sim, u, u, ab, size * e["caster_pct"] // 100, e["ticks"])
                if neutrals is not None and any(e["type"] == "shield" for e in g["effects"]):
                    neutrals.asc.gave(u, tgt)
            for e in g["own"]:
                self.own_effect(sim, u, ab, e, g, tick)

    def collect(self, sim, groups, hits, stuns, heals) -> None:
        """Hits, heals and control of the groups. An ability stopped by a parry or a Spellguard does nothing."""
        combat, neutrals = sim.match.combat, sim.match.neutrals
        asc = None if neutrals is None else neutrals.asc
        for g in groups:
            u, ab, power = g["unit"], g["ab"], g["power"]
            for tgt in g["friends"]:
                for e in g["effects"]:
                    if e["type"] == "heal":
                        size = combat.amount(e["amount"], e, power, bonus=False)
                        if tgt is u:
                            size = size * e.get("self_pct", 100) // 100
                        heals.append((u, ab, tgt, size if neutrals is None else neutrals.support(u, size)))
            for v, pct, extra in g["victims"]:
                if v.team in sim.vision:
                    if g["start"] is not None:                  # None: a second use, which starts no cooldown
                        sim.note_cast(v.team, u, ab, g["start"])
                    if g["direct"] and ab["target"] == "enemy" and u.alive and u.id not in sim.visible[v.team]:
                        reveal(sim, u, v.team, sim.rules["reveal_ticks"])
                stopped = g["direct"] and self.parried(sim, u, v, ab, stuns)
                if not stopped and asc is not None and asc.guards_group(sim, v, u, ab, g):
                    stopped = True
                    u.m["kit"]["later"] = [n for n in u.m["kit"]["later"] if n["ability"] != ab["id"]]
                if not stopped:
                    for e in g["effects"]:
                        self._effect(sim, g, v, e, pct, extra, hits, stuns)
                    if g["direct"]:
                        self.use_marks(sim, u, v, ab["id"], power, hits)

    def _effect(self, sim, g, v, e, pct, extra, hits, stuns) -> None:
        u, ab, kind = g["unit"], g["ab"], e["type"]
        if kind == "damage":
            amount = sim.match.combat.amount(e["amount"], e, g["power"]) + extra
            if e.get("missing_hp_pct"):
                gone = effective_stats(v, sim.kits[v.kit], sim.tick)["max_hp"] - v.hp
                gone = max(0, gone) * e["missing_hp_pct"] // 100
                amount += gone if v.kind == "hero" else min(gone, e["missing_cap"])
            hits.setdefault(v.id, []).append((u.id, ab["id"], amount * pct // 100, g["field"], {
                "type": e["damage_type"], "power": g["power"], "crit": False, "basic": False, "added": None,
                "area": not g["direct"], "drain": (e.get("drain_pct", 0), e.get("drain_others_pct", 0))}))
        elif kind == "stun":
            stuns.setdefault(v.id, []).append((u.id, ab["id"], e["ticks"], None))
        elif kind in ("root", "silence", "slow"):
            self.now["control"].append((v.id, u.id, ab["id"], kind, e["ticks"], e.get("slow_pct", 0)))
        elif kind in ("push", "pull"):
            self._push(g, v, e)
        elif kind == "mark":
            self.now["marks"].append((v, u.id, ab["id"], e["ticks"], ab["rank"]))
        elif kind == "challenge":
            u.m["kit"]["buffs"][ab["id"]] = {
                "type": "challenge", "until": sim.tick + 1 + e["ticks"], "rank": ab["rank"], "target": v.id,
                "deal_pct": e["deal_pct"], "take_pct": e["take_pct"]}

    def _push(self, g, v, e) -> None:
        u, cells = g["unit"], e["cells"]
        center = u.pos if g["center"] is None else g["center"]
        d = (v.pos[0] - center[0], v.pos[1] - center[1])
        if e["type"] == "pull":
            cells, d = min(cells, max(abs(d[0]), abs(d[1]))), (-d[0], -d[1])
        elif g["dir"] is not None:
            d = g["dir"]
        n = gcd(abs(d[0]), abs(d[1]))
        if n and cells:
            self.now["pushes"].append({
                "unit": v.id, "src": u.id, "ability": g["ab"]["id"], "cells": cells, "dir": (d[0] // n, d[1] // n),
                "dist2": (v.pos[0] - center[0]) ** 2 + (v.pos[1] - center[1]) ** 2})

    # ------------------------------------------------------------------------ after the deaths
    def move(self, sim, groups, taken, cast_events) -> None:
        """Dashes and blinks, then pushes and pulls, then new areas and channels."""
        units, tick = sim.units, sim.tick
        moves = {g["unit"].id: g["move"] for g in groups if g.get("move") is not None and g["unit"].alive}
        names = {g["unit"].id: g["ab"] for g in groups if g.get("move") is not None}
        dest = motion.settle(sim, moves, taken)
        for uid in sorted(moves):
            u, ab, origin = units[uid], names[uid], units[uid].pos
            if uid in dest:
                u.pos, u.route, u.route_goal = dest[uid], None, None
            self._went(sim, u, ab, origin, cast_events.get(uid))
        for uid in sorted(moves):
            self.landed_beside(sim, units[uid], names[uid])
        steady = [p for p in self.now["pushes"] if not units[p["unit"]].m.get("steadfast")]
        for p, a, b in motion.displace(sim, steady):
            v = units[p["unit"]]
            sim.emit("displaced", sim.seers(v), src=p["src"], unit=v.id, ability=p["ability"],
                     **{"from": list(a), "to": list(b)})
            self.stop_channel(sim, v, "displaced")
        for g in groups:
            if "place" in g:
                self._place(sim, g)
            if "channel" in g and g["unit"].alive and g["unit"].stun_until <= tick:
                u, ab = g["unit"], g["ab"]
                u.order = {"kind": "channel", "ability": ab["id"], "target": g["channel"],
                           "done": tick + ab["channel_ticks"]}
                u.orig = {"kind": "cast", "ability": ab["id"], "target": g["channel"]}

    @staticmethod
    def _went(sim, u, ab, origin, ev) -> None:
        """Tells about a dash or blink; a team that does not see the cell it ends on is not told which one it is."""
        way, there = {"from": list(origin), "to": list(u.pos)}, sim.grid.bit(u.pos)
        blind = frozenset(t for t in sim.seers(u) if t != u.team and not sim.vision[t] & there)
        if ev is None or ev["ability"] != ab["id"]:
            sim.emit("dash", sim.seers(u) - blind, unit=u.id, ability=ab["id"], **way)
            if blind:
                sim.emit("dash", blind, spec=False, unit=u.id, ability=ab["id"], **{"from": list(origin)})
            return
        if blind:
            at = next(i for i in range(len(sim.events) - 1, -1, -1) if sim.events[i][0] is ev)
            sim.events[at] = (ev, sim.events[at][1] - blind, sim.events[at][2])
            sim.events.append(({**ev, "from": list(origin)}, blind, False))
        ev.update(way)

    def _place(self, sim, g) -> None:
        u, ab, cell, tick = g["unit"], g["ab"], g["place"], sim.tick
        f = {"id": "f%d" % sim.next_field, "team": u.team, "src": u.id, "ability": ab["id"], "center": cell,
             "radius2": ab["radius2"], "damage": 0, "slow_pct": 0, "damage_type": "kinetic", "power": g["power"],
             "cells": frozenset(sim.grid.disc(cell, ab["radius2"]))}
        sim.next_field += 1
        if ab["shape"] == "well":
            first = tick + ab["delay_ticks"]
            f.update(kind="pull", armed=first, expire=first + (ab["pulses"] - 1) * ab["every_ticks"] + 1,
                     well={"at": first, "left": ab["pulses"], "rank": ab["rank"], "start": g["start"]})
        else:
            e = ab["effects"][0]
            if e["type"] == "damage":
                armed = tick + max(1, ab["delay_ticks"])
                f.update(kind="damage", armed=armed, expire=armed + 1, damage_type=e["damage_type"],
                         damage=sim.match.combat.amount(e["amount"], e, g["power"]))
            else:
                f.update(kind="slow", armed=tick + 1, expire=tick + 1 + ab["zone_ticks"], slow_pct=e["slow_pct"])
        sim.fields.append(f)

"""Ranked hero kits (`mechanics.hero_kits`): skill points, passives, temporary effects and control.

    hero_kits  {"rank_levels": hero level needed for ranks 1, 2 and 3 of q, w and e, "ultimate_levels": the same for
               r, "spell_growth_pct": percentage points of damage that abilities other than the basic attack gain
               per level (0: they grow by ranks only)}

State of a hero, in u.m["kit"]; everything but `ranks` and `cd` ends with its death:
    ranks   {ability id: 0 to 3}            cd      {passive cooldown: ready tick}
    buffs   {ability id: {"type", "until", "rank", ...}} of its own abilities
    stacks  [number, until] of its passive  charges {ability id: [basic attacks left, until, rank]}
    recast  {ability id: {"from", "until"}} later   hits of a cast that are still to come
    shields [[amount, until, "source:ability"]]; u.shield is always their sum
State of any unit that an ability affected, in u.m["on"]:
    root, silence  until; slows {source:ability: [pct, until]}; marks {source:ability: [until, rank]};
    worn    {source: [stacks, until, Plating per stack]} Plating taken away by basic attacks
"""
from __future__ import annotations

from . import kit_motion as motion
from .grid import in_range
from .kit_cast import CastMixin
from .kit_data import RANKS, fresh
from .kit_hits import HitMixin
from .ruleset import STRUCTURES, effective_stats

ORDER = "level"


class Kits(CastMixin, HitMixin):
    def __init__(self, on):
        self.on = on
        self.kits = {}              # hero id -> its compiled kit
        self.bolts, self.next_bolt, self.auras = [], 1, []
        self.seen = {}              # team -> {enemy id: {ability id: rank of the last cast it saw}}
        self.near = None            # {hero id: (Plating, Insulation)} of passives that look around, during a tick
        self._clear()

    def _clear(self) -> None:
        self.now = {"control": [], "marks": [], "pushes": [], "stacks": set(), "worn": [], "tension": set(),
                    "heals": [], "moved": [], "slain": {}, "refund": {}, "first": {}}

    def setup(self, sim, u) -> None:
        if "ranks" not in sim.kits[u.kit]:
            raise ValueError("hero %r: the kit %r has no ranks, which these rules need" % (u.id, u.kit))
        self.kits[u.id] = sim.kits[u.kit]
        names = [a for a in sim.kits[u.kit]["ability_order"] if a in sim.kits[u.kit]["ranks"]]
        u.m["kit"] = {"ranks": dict.fromkeys(names, 0), "cd": {}, **fresh()}
        u.m["on"] = {}

    def canonical(self) -> dict:
        return {"bolts": self.bolts, "next_bolt": self.next_bolt, "auras": self.auras, "seen": self.seen}

    # ------------------------------------------------------------------- ranks and points
    def points(self, u) -> int:
        return u.m["level"] - sum(u.m["kit"]["ranks"].values())

    def needs_level(self, sim, u, aid) -> int | None:
        """Hero level needed for the next rank, None at the highest rank."""
        rank, ab = u.m["kit"]["ranks"][aid], sim.kits[u.kit]["abilities"][aid]
        return None if rank >= RANKS else self.on["ultimate_levels" if ab["ultimate"] else "rank_levels"][rank]

    def normalize_level(self, sim, u, raw):
        aid = raw.get("ability")
        if not isinstance(aid, str):
            return None, "bad_syntax"
        return ({"kind": ORDER, "ability": aid}, None) if aid in u.m["kit"]["ranks"] else (None, "unknown_ability")

    def check_level(self, sim, u, aid):
        if self.points(u) < 1:
            return "no_skill_point"
        need = self.needs_level(sim, u, aid)
        return "highest_rank" if need is None else "level_too_low" if u.m["level"] < need else None

    def level(self, sim, u, aid) -> None:
        ranks = u.m["kit"]["ranks"]
        ranks[aid] += 1
        sim.emit("rank_up", (u.team,), unit=u.id, ability=aid, rank=ranks[aid], skill_points=self.points(u))

    def ability(self, sim, u, ab) -> dict:
        """The ability as this hero has it now: its rank and what changes its range."""
        st = u.m["kit"]
        if ab["basic"]:
            more = sum(b.get("attack_range", 0) for b in st["buffs"].values() if b["until"] > sim.tick)
            return {**ab, "r2": ab["r2"] + 2 * more} if more else ab
        ab = sim.kits[u.kit]["ranks"][ab["id"]][max(1, st["ranks"][ab["id"]]) - 1]
        if ab["shielded2"] and u.shield > 0 and u.shield_until > sim.tick:
            return {**ab, "r2": ab["r2"] + ab["shielded2"]}
        return ab

    def noted(self, team, u, ab) -> None:
        if "rank" in ab:
            self.seen.setdefault(team, {}).setdefault(u.id, {})[ab["id"]] = ab["rank"]

    # ------------------------------------------------------------------------- starting
    def recast(self, u, aid, tick):
        """The open recast of an ability, or None."""
        r = u.m["kit"]["recast"].get(aid)
        return r if r is not None and r["from"] <= tick < r["until"] else None

    def normalize_cast(self, sim, u, ab, target):
        """Reason why this target can never be right, or None."""
        tgt = sim.units.get(target)
        if ab["heroes_only"] and tgt.kind != "hero" or ab["target"] == "ally" and tgt.kind != "hero" \
                or tgt.kind in STRUCTURES or ab["others_only"] and tgt is u:
            return "bad_target"
        return None

    def check(self, sim, u, ab, target, enemy_reason):
        """State-dependent reason against a cast now, or None. `enemy_reason(unit)`: the usual checks of a target."""
        st, aid, tick = u.m["kit"], ab["id"], sim.tick
        o = u.order
        if o is not None and o["kind"] == "channel" and (o["ability"], o["target"]) == (aid, target):
            return None                     # the order it is carrying out
        if not st["ranks"][aid]:
            return "not_learned"
        again = self.recast(u, aid, tick)
        if again is None and u.ready[aid] > tick:
            return "on_cooldown"
        if again is None and not sim.match.combat.affordable(u, ab):
            return "not_enough_mana"
        if ab["target"] == "self" or again is not None and ab["return_ticks"]:
            return None
        if target is None:
            return "bad_syntax"
        if ab["target"] == "ground":
            cell = (target[0], target[1])
            if not ab["clamp"] and not in_range(u.pos, cell, ab["r2"]):
                return "out_of_range"
            return self.problem(sim, u, ab, cell)
        tgt = sim.units[target]
        if ab["target"] == "ally":
            return None if tgt.alive else "target_dead"
        reason = enemy_reason(tgt)
        return reason or (self.problem(sim, u, ab, tgt) if ab["below_pct"] else None)

    def problem(self, sim, u, ab, target):
        """Reason why the ability cannot start on this target now, apart from range, sight and readiness."""
        shape, grid, seen = ab["shape"], sim.grid, sim.visible[u.team]
        around = [v for v in (sim.units[i] for i in sim.order_ids) if v.alive and v is not u
                  and (v.team == u.team or v.id in seen)]
        if ab["target"] == "ground":
            if ab["clamp"] and target == u.pos:
                return "no_direction"
            if shape == "blink":
                if not grid.walkable(target):
                    return "blocked_cell"
                if not sim.vision[u.team] & grid.bit(target):
                    return "cell_not_visible"
                return "cell_occupied" if target == u.pos or any(v.pos == target for v in around) else None
            if ab["not_toward2"]:
                foes = [v.pos for v in around if v.kind == "hero" and v.team != u.team
                        and in_range(u.pos, v.pos, ab["not_toward2"])]
                dist = lambda c: (c[0] - u.pos[0]) ** 2 + (c[1] - u.pos[1]) ** 2
                for c in foes:
                    if dist(c) == min(map(dist, foes)) and (c[0] - u.pos[0]) * (target[0] - u.pos[0]) \
                            + (c[1] - u.pos[1]) * (target[1] - u.pos[1]) > 0:
                        return "toward_enemy"
            return None
        if ab["below_pct"] and target.hp * 100 >= ab["below_pct"] * self._full(sim, target):
            return "target_hp_too_high"
        if shape in ("leap", "blink_to") and not in_range(u.pos, target.pos, 3) and not motion.beside(
                sim, u, target.pos, {v.pos for v in around} | {u.pos}, shape == "blink_to"):
            return "no_free_cell"
        return None

    def begin(self, sim, u, ab, target):
        """Feedback for an order that can no longer start, or None. Called when the hero is free to start it."""
        if ab["basic"]:
            return None
        again = self.recast(u, ab["id"], sim.tick)
        if again is None and u.ready[ab["id"]] > sim.tick:
            return "on_cooldown"
        if again is None and not sim.match.combat.affordable(u, ab):
            return "not_enough_mana"
        if ab["target"] == "self" or again is not None and ab["return_ticks"]:
            return None
        if target is None:
            return "bad_syntax"
        if ab["target"] == "ground":
            if not ab["clamp"] and not in_range(u.pos, target, ab["r2"]):
                return "out_of_range"
            return self.problem(sim, u, ab, target)
        return self.problem(sim, u, ab, sim.units[target])

    def waits(self, sim, u, ab) -> bool:
        """Is the hero kept from starting this ability by something that passes?"""
        tick, on = sim.tick, u.m["on"]
        if u.lock_until > tick:
            return True
        if ab["basic"]:
            return u.ready[ab["id"]] > tick
        return on.get("silence", 0) > tick or ab["moves"] and self.rooted(u, tick)

    def available(self, sim, u, ab) -> bool:
        st, aid = u.m["kit"], ab["id"]
        if not u.alive or self.waits(sim, u, ab):
            return False
        return ab["basic"] or bool(st["ranks"][aid]) and (self.recast(u, aid, sim.tick) is not None
                                                          or u.ready[aid] <= sim.tick
                                                          and sim.match.combat.affordable(u, ab))

    @staticmethod
    def rooted(u, tick) -> bool:
        return u.m is not None and u.m.get("on", {}).get("root", 0) > tick

    def stop_channel(self, sim, u, cause) -> None:
        if u.order is not None and u.order["kind"] == "channel":
            sim.emit("interrupt", sim.seers(u), unit=u.id, ability=u.order["ability"], cause=cause)
            u.order = u.orig = None

    # --------------------------------------------------------------------------- numbers
    @staticmethod
    def _full(sim, u) -> int:
        return effective_stats(u, sim.kits[u.kit], sim.tick)["max_hp"]

    def snapshot(self, sim, u, ab, power) -> dict:
        """What ranked abilities add to the numbers fixed when an ability takes effect."""
        steps, base = u.m["level"] - 1, sim.kits[u.kit]["hp"]
        if not ab["basic"]:
            power["pct"] += (self.on["spell_growth_pct"] - u.m["grow_dmg"]) * steps
        power["bonus_hp"] = max(0, self._full(sim, u) - base - base * u.m["grow_hp"] * steps // 100)
        power["plating"] = max(0, sim.match.combat.resistance10(sim, u, "plating"))         # in tenths
        power["cast"] = sim.tick
        return power

    def attributes(self, sim, u, out) -> None:
        st, p, tick = u.m["kit"], sim.kits[u.kit]["passive"], sim.tick
        for b in st["buffs"].values():
            if b["until"] > tick:
                out["tempo"] += b.get("tempo", 0)
        if st["stacks"][1] > tick:
            for name in ("tempo", "flux"):
                out[name] += p.get(name, 0) * st["stacks"][0]

    def resist10(self, sim, u, name, public=False) -> int:
        """Plating or Insulation in tenths from abilities, passives and what enemies took away. `public` leaves out
        what depends on the heroes nearby: it would tell an enemy who sees it, or the hp of somebody it cannot see."""
        tick, st, out = sim.tick, u.m["kit"], 0
        for b in st["buffs"].values():
            if b["until"] > tick:
                out += 10 * b.get(name, 0)
        if name == "plating":
            out -= 10 * sum(n[0] * n[2] for n in u.m["on"].get("worn", {}).values() if n[1] > tick)
        if public:
            return out
        near = self.near[u.id] if self.near is not None else self._nearby(sim, u)
        return out + 10 * near[name == "insulation"]

    def _nearby(self, sim, u) -> tuple:
        p, units = sim.kits[u.kit]["passive"], sim.units
        if p["id"] == "crowd_temper":
            n = sum(1 for i in sim.hero_ids if units[i].alive and units[i].team != u.team
                    and i in sim.visible[u.team] and in_range(u.pos, units[i].pos, p["r2"]))
            n = min(n, p["max_heroes"])
        elif p["id"] == "vigil":
            n = int(any(units[i].alive and units[i].team == u.team and i != u.id and in_range(
                u.pos, units[i].pos, p["r2"]) and units[i].hp * 100 < p["below_pct"] * self._full(sim, units[i])
                for i in sim.hero_ids))
        else:
            return 0, 0
        return n * p["plating"], n * p["insulation"]

    def pursuit(self, sim, u, cell, speed) -> int:
        """Movement budget of a step to `cell`, more while it leads toward the hero that is chased and in sight."""
        for b in u.m["kit"]["buffs"].values():
            if b["type"] == "chase" and b["until"] > sim.tick and b["target"] in sim.visible[u.team]:
                foe = sim.units[b["target"]].pos
                dist = lambda c: (c[0] - foe[0]) ** 2 + (c[1] - foe[1]) ** 2
                if dist(cell) < dist(u.pos):
                    speed += b["chase_mc"]
        return speed

    # --------------------------------------------------------------------------- shields
    def _sum(self, u) -> None:
        s = u.m["kit"]["shields"]
        u.shield, u.shield_until = sum(x[0] for x in s), max((x[1] for x in s), default=0)

    def put_shield(self, u, key, size, until) -> None:
        """Shields of different sources add up; a new one of the same source replaces the old."""
        s = u.m["kit"]["shields"]
        s[:] = sorted([x for x in s if x[2] != key] + ([[size, until, key]] if size > 0 else []),
                      key=lambda x: (x[1], x[2]))
        self._sum(u)

    def shield(self, sim, u, tgt, ab, size, ticks) -> None:
        n = sim.match.neutrals
        if n is not None:
            size = n.asc.incoming(sim, tgt, n.support(u, size))
        self.put_shield(tgt, u.id + ":" + ab["id"], size, sim.tick + ticks)
        seers = sim.seers(tgt)
        knows = {t for t in seers if t == u.team or u.id in sim.visible[t]}
        sim.emit("shield", knows, src=u.id, dst=tgt.id, ability=ab["id"], amount=size, ticks=ticks)
        if seers - knows:
            sim.emit("shield", seers - knows, spec=False, dst=tgt.id, amount=size, ticks=ticks)

    @staticmethod
    def shield_left(u, tick) -> int:
        return sum(x[0] for x in u.m["kit"]["shields"] if x[1] > tick)

    @staticmethod
    def shield_of(u, key, tick) -> int:
        return sum(x[0] for x in u.m["kit"]["shields"] if x[1] > tick and x[2] == key)

    def absorb(self, u, amount) -> int:
        """Damage taken by the shields, the one that ends first before the others."""
        left = amount
        for x in u.m["kit"]["shields"]:
            n = min(x[0], left)
            x[0] -= n
            left -= n
        u.m["kit"]["shields"] = [x for x in u.m["kit"]["shields"] if x[0] > 0]
        self._sum(u)
        return amount - left

    # ------------------------------------------------------------------- phases of a tick
    def expire(self, sim) -> None:
        """Before the abilities of a tick: what has ended goes, slows are set, neighbours are looked at."""
        tick = sim.tick
        for uid in sim.hero_ids:
            u = sim.units[uid]
            st = u.m["kit"]
            st["buffs"] = {k: b for k, b in st["buffs"].items() if b["until"] > tick or b["type"] == "store"}
            st["charges"] = {k: c for k, c in st["charges"].items() if c[1] > tick}
            st["recast"] = {k: r for k, r in st["recast"].items() if r["until"] > tick}
            st["shields"] = [x for x in st["shields"] if x[1] > tick]
            st["cd"] = {k: t for k, t in st["cd"].items() if t > tick}
            self._sum(u)
        for uid in sim.order_ids:
            u = sim.units[uid]
            on = None if u.m is None else u.m.get("on")
            if on:
                for name, at in (("slows", 1), ("marks", 0), ("worn", 1)):
                    if name in on:
                        on[name] = {k: x for k, x in on[name].items() if x[at] > tick}
                self._slow(u, tick)
        self.near = {i: self._nearby(sim, sim.units[i]) for i in sim.hero_ids}

    @staticmethod
    def _slow(u, tick) -> None:
        """The strongest slow counts; a weaker one that lasts longer comes back after it."""
        slows = u.m["on"].get("slows")
        if slows:
            pct, until = max(slows.values())
            if u.slow_until <= tick or pct >= u.slow_pct:
                u.slow_pct, u.slow_until = pct, until

    @staticmethod
    def cleanse(sim, tgt) -> None:
        tick, on = sim.tick, tgt.m["on"]
        tgt.stun_until, tgt.slow_pct, tgt.slow_until = min(tgt.stun_until, tick), 0, min(tgt.slow_until, tick)
        on.pop("root", None), on.pop("slows", None)
        if sim.match.neutrals is not None:
            sim.match.neutrals.slowed.pop(tgt.id, None)

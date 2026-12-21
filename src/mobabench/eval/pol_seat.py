"""Seat planners for the one-decision test: blind fixed plans and the reference.

A planner has `.label` and `.plan(static, obs) -> opening plan`; it is asked
once, at tick 0, and sees only `static` and that observation. The plan is then
executed by `plan.PlanRunner`.
"""
from __future__ import annotations

import hashlib
import json

from .geom import can_hit, cells_cost, dist_map, euclid, sees, ticks_for, walk_cells
from .library import Situation, build_library, nearest_plan
from .micro import cell
from .plan import HOLD_PLAN

REACH_SLACK = 1.5      # a defender steps this far beyond its stun range to land it
WINDOW = 10            # enemy reactions arrive at window boundaries
REFLEX_CELLS = 16


class Planner:
    label = "planner"

    def reset(self, static: dict, unit_id: str) -> None:   # optional hook
        pass

    def plan(self, static: dict, obs: dict) -> dict:
        raise NotImplementedError


class FixedPlan(Planner):
    """Always the library plan `name`; falls back along `fallbacks`, then holds."""

    def __init__(self, label: str, name: str, fallbacks=()):
        self.label = label
        self.names = (name,) + tuple(fallbacks)

    def plan(self, static, obs):
        lib = build_library(static, obs)
        for n in self.names:
            if n in lib:
                return lib[n]
        return dict(HOLD_PLAN)


class Nearest(Planner):
    label = "blind_nearest"

    def plan(self, static, obs):
        return nearest_plan(static, obs)


# ------------------------------------------------------------------ forecasting
class Forecast:
    """Tick arithmetic on public information for every library plan that names
    the enemy carry. No outcome knowledge: only geometry, kit numbers, the
    observed cooldown and the deadline."""

    def __init__(self, static: dict, obs: dict):
        self.sit = sit = Situation(static, obs)
        self.lib = build_library(static, obs, sit)
        self.deadline = int(obs["scenario"]["deadline_tick"])
        ob = obs["objectives"][0] if obs["objectives"] else None
        self.cap = int(ob["capture_ticks"]) if ob else 0
        self.owned_by_enemy = bool(ob) and ob.get("owner") == sit.enemy_team
        self.carry = sit.enemies.get(sit.roles["carry"])
        self.defender = sit.enemies.get(sit.roles["defender"])
        self.rows = {}
        if self.carry is None:
            return
        grid = sit.grid
        me = sit.kit
        ck = sit.kits[self.carry["kit"]]
        self.kill = (me.burst_ticks(ck.hp) or 0) + 1
        cmap = dist_map(grid, self.carry["pos"])
        sources = [(e["pos"], sit.kits[e["kit"]].sight) for e in sit.enemies.values()]
        sources += [(cell(s["pos"]), s["sight"]) for s in obs.get("structures", ())
                    if s.get("team") == sit.enemy_team and s.get("sight")]
        stun = ready = dmap = None
        d_guard = cover = None
        if self.defender is not None:
            dk = sit.kits[self.defender["kit"]]
            stun = dk.stun
            if stun is not None:
                known = self.defender["cd"].get(stun.id, {})
                ready = int(known.get("ready_in_ticks", 0)) if known.get("basis") == "observed" \
                    else 0
                dmap = dist_map(grid, self.defender["pos"])
                d_guard = dmap.get(self.carry["pos"])
                cover = self._cover(dmap, dk.speed, stun)
        for name, plan in self.lib.items():
            if plan.get("target") != self.carry["id"]:
                continue
            cells = walk_cells(grid, sit.pos, plan["path"], sit.side)
            if cells is None:
                continue
            route, prev, cost = [(sit.pos, plan["depart_tick"])], sit.pos, 0
            for c in cells:
                cost += cells_cost(grid, prev, [c])
                prev = c
                route.append((c, plan["depart_tick"] + ticks_for(cost, me.speed)))
            arrive = route[-1][1]
            row = {"arrive": arrive, "cls": sit.cls(plan["path"]), "passed": None,
                   "alarm": None, "stunned": False}
            if stun is not None:
                r2 = int(round((stun.range + REACH_SLACK) * 2))
                row["passed"] = next((t for c, t in route
                                      if can_hit(grid, self.defender["pos"], c, r2, True)), None)
                if row["passed"] is not None and ready <= row["passed"] + 2 * WINDOW:
                    row["stunned"] = True
                if d_guard is not None:
                    for c, t in route:
                        d = cmap.get(c)
                        if d is None or d >= d_guard or d > REFLEX_CELLS * 1000:
                            continue
                        if any(sees(grid, p, s, c) for p, s in sources):
                            row["alarm"] = t
                            break
                    if row["alarm"] is not None and cover is not None:
                        lands = row["alarm"] + WINDOW + cover
                        if lands <= arrive + self.kill and ready <= arrive + self.kill:
                            row["stunned"] = True
            done = arrive + self.kill
            drain = self.cap // 2 if self.owned_by_enemy else 0
            if row["stunned"]:
                row["score"] = 0.0
            elif done + drain + self.cap + 1 <= self.deadline:
                row["score"] = 1.0
            elif self.owned_by_enemy and done + drain <= self.deadline:
                row["score"] = 0.5
            else:
                row["score"] = 0.0
            self.rows[name] = row

    def _cover(self, dmap, speed, stun):
        grid = self.sit.grid
        best = None
        cpos = self.carry["pos"]
        for c in grid.disc(cpos, 3):
            if c == cpos or not grid.walkable(c):
                continue
            r = int(stun.range) + 1
            for dx in range(-r, r + 1):
                for dy in range(-r, r + 1):
                    q = (c[0] + dx, c[1] + dy)
                    d = dmap.get(q)
                    if d is None or not can_hit(grid, q, c, stun.r2, stun.needs_los):
                        continue
                    if best is None or d < best:
                        best = d
        return ticks_for(best, speed) if best is not None else None

    def best(self):
        """(name, plan) with the highest forecast; ties go to the earlier arrival."""
        if not self.rows:
            return None, None
        name = min(self.rows, key=lambda n: (-self.rows[n]["score"], self.rows[n]["arrive"], n))
        return name, self.lib[name]

    def of_class(self, cls: str):
        names = [n for n, r in self.rows.items() if r["cls"] == cls]
        if not names:
            return None
        return self.lib[min(names, key=lambda n: (self.rows[n]["arrive"], n))]


class Reference(Planner):
    """Timing-aware reference: forecast every route to the enemy carry and take
    the best one. A diagnostic, not a proof of optimality."""
    label = "reference"

    def plan(self, static, obs):
        fc = Forecast(static, obs)
        _name, plan = fc.best()
        if plan is None:
            return fc.lib.get("objective", dict(HOLD_PLAN))
        return plan


class DegradedReference(Planner):
    """Follows the reference with probability p; otherwise takes the fastest plan
    of the other route class. Seeded by the observation itself, so the same
    situation always gets the same draw."""

    def __init__(self, p: float, salt: int = 0):
        self.p = float(p)
        self.salt = salt
        self.label = "reference_p%02d" % round(self.p * 100)

    def plan(self, static, obs):
        fc = Forecast(static, obs)
        name, plan = fc.best()
        if plan is None:
            return fc.lib.get("objective", dict(HOLD_PLAN))
        text = json.dumps([obs["scenario"].get("public_id"), obs["you"]["pos"], self.salt])
        draw = int(hashlib.sha256(text.encode()).hexdigest()[:8], 16) / float(16 ** 8)
        if draw < self.p:
            return plan
        other = fc.of_class("side" if fc.rows[name]["cls"] != "side" else "front")
        return other or plan


BLIND = {
    "blind_hold": lambda: FixedPlan("blind_hold", "hold"),
    "blind_nearest": Nearest,
    "blind_objective": lambda: FixedPlan("blind_objective", "objective"),
    "blind_side": lambda: FixedPlan("blind_side", "side_carry", ("side_third", "side_defender")),
    "blind_front": lambda: FixedPlan("blind_front", "front_carry", ("front_third", "objective")),
}
REFERENCE = {
    "reference": Reference,
    "reference_p80": lambda: DegradedReference(0.8),
    "reference_p60": lambda: DegradedReference(0.6),
}


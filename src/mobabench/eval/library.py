"""Mechanical plan library for the one-decision test.

Given only `static` and the tick-0 observation, build a small set of concrete
opening plans: both ways round the dividing wall to each enemy, the direct walk
to the objective, waiting variants, and holding. The library is used for
screening, for outcome regret, and as the action set of the scripted policies
(reference, blind plans, exploit baselines). It contains no outcome knowledge.
"""
from __future__ import annotations

from .geom import (centroid, dist_map, euclid, gated_path, grid_for, route_class, to_waypoints,
                   wall_gates)
from .kitinfo import kits_of, team_roles
from .micro import cell
from .plan import HOLD_PLAN

WAIT_TICKS = 30


class Situation:
    """Public facts about the opening position, parsed once."""

    def __init__(self, static: dict, obs: dict):
        self.static = static
        self.obs = obs
        self.team = static["your_team"]
        teams = list(static["rosters"])
        self.side = teams.index(self.team)
        self.enemy_team = teams[1 - self.side]
        self.kits = kits_of(static)
        self.me = obs["you"]
        self.pos = cell(self.me["pos"])
        self.kit = self.kits[self.me["kit"]]
        self.grid = grid_for(static["map"], obs.get("structures", ()))
        self.beacon = [cell(c) for c in obs["objectives"][0]["cells"]] if obs["objectives"] else []
        self.front_ref = centroid(self.beacon) if self.beacon else (float(self.pos[0]),
                                                                   float(self.pos[1]))
        self.gates = wall_gates(self.grid, self.front_ref)
        self.roles = team_roles(static, self.enemy_team, self.kits)
        self.enemies = {}
        for e in obs["enemies_visible"]:
            if e["alive"]:
                self.enemies[e["id"]] = {"id": e["id"], "kit": e["kit"], "pos": cell(e["pos"]),
                                         "hp": e["hp"], "seen": True,
                                         "cd": e.get("known_cooldowns", {})}
        for e in obs["enemies_remembered"]:
            if e.get("last_seen_pos") is not None and not e.get("known_dead"):
                self.enemies[e["id"]] = {"id": e["id"], "kit": e["kit"],
                                         "pos": cell(e["last_seen_pos"]),
                                         "hp": e["last_seen_hp"], "seen": False,
                                         "cd": e.get("known_cooldowns", {})}

    def role_of(self, uid: str) -> str:
        if uid == self.roles["carry"]:
            return "carry"
        if uid == self.roles["defender"]:
            return "defender"
        return "third"

    def route(self, goal, cls: str, stop_short: bool = False):
        """Waypoints to `goal` passing the wall on the `cls` side, or None."""
        goal = cell(goal)
        if self.gates is None:
            if cls != "front":
                return None
            avoid = frozenset()
        else:
            avoid = self.gates["side"] if cls == "front" else self.gates["front"]
        cells = gated_path(self.grid, self.pos, goal, avoid, self.side)
        if cells is None:
            return None
        cells = list(cells)
        if stop_short and cells:
            cells = cells[:-1]
        wps = to_waypoints(self.grid, self.pos, cells, avoid, self.side)
        if wps is None:
            return None
        if cls == "side" and self.cls(wps) != "side":
            return None
        if cls == "front" and self.cls(wps) == "side":
            return None
        return wps

    def cls(self, waypoints) -> str:
        return route_class(self.grid, self.front_ref, self.pos, waypoints, self.side)

    def route_cost(self, waypoints):
        cost = 0
        prev = self.pos
        for wp in waypoints:
            leg = dist_map(self.grid, prev).get(cell(wp))
            if leg is None:
                return None
            cost += leg
            prev = cell(wp)
        return cost


def build_library(static: dict, obs: dict, sit: Situation | None = None) -> dict:
    """{name: plan}. Names are harness-side labels; controllers only see plans."""
    sit = sit or Situation(static, obs)
    lib = {"hold": dict(HOLD_PLAN)}
    if sit.beacon:
        best = None
        for c in sit.beacon:
            wps = sit.route(c, "front")
            if wps is None:
                continue
            cost = sit.route_cost(wps)
            if best is None or (cost, c) < best[0]:
                best = ((cost, c), wps)
        if best is not None:
            lib["objective"] = {"path": best[1], "depart_tick": 0, "target": None}
    for uid in sorted(sit.enemies):
        role = sit.role_of(uid)
        for cls in ("front", "side"):
            wps = sit.route(sit.enemies[uid]["pos"], cls, stop_short=True)
            if wps is None:
                continue
            name = "%s_%s" % (cls, role)
            if name in lib:
                continue
            lib[name] = {"path": wps, "depart_tick": 0, "target": uid}
            if role == "carry":
                lib[name + "_wait"] = {"path": wps, "depart_tick": WAIT_TICKS, "target": uid}
    return lib


def nearest_plan(static: dict, obs: dict, sit: Situation | None = None) -> dict:
    """Walk straight at the nearest visible enemy and attack it."""
    sit = sit or Situation(static, obs)
    seen = [e for e in sit.enemies.values() if e["seen"]]
    if not seen:
        return dict(HOLD_PLAN)
    tgt = min(seen, key=lambda e: (euclid(sit.pos, e["pos"]), e["id"]))
    cells = gated_path(sit.grid, sit.pos, tgt["pos"], None, sit.side)
    if cells is None:
        return dict(HOLD_PLAN)
    wps = to_waypoints(sit.grid, sit.pos, list(cells)[:-1], frozenset(), sit.side)
    return {"path": wps or [], "depart_tick": 0, "target": tgt["id"]}


def plan_class(static: dict, obs: dict, plan: dict, sit: Situation | None = None) -> str:
    sit = sit or Situation(static, obs)
    if plan is None or plan.get("depart_tick", 0) >= 10 ** 6:
        return "none"
    return sit.cls(plan.get("path") or [])

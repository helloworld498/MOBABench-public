"""One-decision test machinery: opening plan, fixed executor, handoff, continuations.

Opening plan (the only thing a one-decision controller chooses):

    {"path": [[x, y], ...], "depart_tick": t, "target": "<enemy unit id>" | null}

The executor holds until `depart_tick`, walks the path with plain move orders,
and engages the named target with the kit's fixed combo once the target is
visible and either the path is complete or the target is within ENGAGE_RADIUS.
Handoff to the common continuation policy happens when
  * the path is complete and the target is dead, lost or was never named, or
  * the unit takes damage after the path is complete (or after it engaged), or
  * the unit is stunned, or has lost more than half of its health, before it
    engaged its target: the plan is aborted and the continuation falls back
    instead of pressing on (ABORT_FRACTION).
The same executor and continuations are used for screening and for scoring.
"""
from __future__ import annotations

from .geom import euclid, grid_for
from .micro import Bot, cell

ENGAGE_RADIUS = 6.0
ABORT_FRACTION = 0.5
MAX_PLAN_WAYPOINTS = 16
NEVER = 10 ** 6
HOLD_PLAN = {"path": [], "depart_tick": NEVER, "target": None}


def _is_int(v) -> bool:
    return isinstance(v, int) and not isinstance(v, bool)


def validate_plan(plan, static: dict, obs: dict):
    """Returns (normalized plan, None) or (None, reason). Pure function of public data."""
    if not isinstance(plan, dict):
        return None, "not_an_object"
    path = plan.get("path", [])
    if not isinstance(path, list) or len(path) > MAX_PLAN_WAYPOINTS:
        return None, "bad_path"
    grid = grid_for(static["map"], obs.get("structures", ()))
    prev = cell(obs["you"]["pos"])
    out = []
    for c in path:
        if not (isinstance(c, (list, tuple)) and len(c) == 2 and _is_int(c[0]) and _is_int(c[1])):
            return None, "bad_waypoint"
        c = (c[0], c[1])
        if not grid.walkable(c):
            return None, "waypoint_blocked"
        if not grid.connected(prev, c):
            return None, "waypoint_unreachable"
        out.append([c[0], c[1]])
        prev = c
    depart = plan.get("depart_tick", 0)
    if depart is None:
        depart = 0
    if not _is_int(depart) or depart < 0:
        return None, "bad_depart_tick"
    target = plan.get("target")
    if target is not None:
        team = static["your_team"]
        enemy_ids = {r["id"] for t, roster in static["rosters"].items() if t != team
                     for r in roster}
        if not isinstance(target, str) or target not in enemy_ids:
            return None, "bad_target"
    return {"path": out, "depart_tick": min(depart, NEVER), "target": target}, None


# ---------------------------------------------------------------- continuations
class Minimal(Bot):
    """Standing on the objective: hit what is in reach, never step off. Elsewhere:
    keep hitting the current attack target, else the nearest visible enemy, else
    stand still. The whole kit is used only on the enemy the opening plan named
    (finishing the plan's own order is execution, not a new choice); everything
    else gets basic attacks."""
    label = "minimal"
    aborted = False
    target_id = None

    def act(self, obs: dict) -> dict:
        self.see(obs)
        if not obs["you"]["alive"]:
            return {"orders": []}
        foes = self.enemies(obs)
        named = next((e for e in foes if e["id"] == self.target_id), None)
        on_beacon = self.pos in self.beacon(obs)
        if named is not None and not self.aborted:
            return {"orders": self.engage(obs, named, support=False, approach=not on_beacon)}
        if self.aborted or on_beacon:
            near = [e for e in foes if self.in_reach(e, self.kit.basic)]
            if near:
                return {"orders": self.engage(obs, self.nearest(near), basic_only=True,
                                              approach=False)}
            return {"orders": self.hold()}
        if not foes:
            return {"orders": self.hold()}
        cur = obs["you"].get("order") or {}
        if cur.get("kind") == "attack":
            for e in foes:
                if e["id"] == cur.get("target"):
                    return {"orders": self.engage(obs, e, basic_only=True)}
        return {"orders": self.engage(obs, self.nearest(foes), basic_only=True)}


class Competent(Bot):
    """Standing on the objective: use the whole kit on enemies that are on it or in
    reach, never step off. Elsewhere: fight the weakest enemy within REACH, else
    go and stand on the objective."""
    label = "competent"
    REACH = 4.0
    aborted = False

    def act(self, obs: dict) -> dict:
        self.see(obs)
        if not obs["you"]["alive"]:
            return {"orders": []}
        foes = self.enemies(obs)
        cells = self.beacon(obs)
        weakest = lambda es: min(es, key=lambda e: (e["hp"] + e["shield"], e["id"]))  # noqa: E731
        if self.aborted:         # fall back to where the unit started, hit only what is in reach
            near = [e for e in foes if self.in_reach(e, self.kit.basic)]
            if self.pos != self.post:
                return {"orders": self.move_to(self.post)}
            if near:
                return {"orders": self.engage(obs, weakest(near), support=False, approach=False)}
            return {"orders": self.hold()}
        if self.pos in cells:
            on = [e for e in foes if cell(e["pos"]) in cells]
            if on:
                return {"orders": self.engage(obs, weakest(on), support=False)}
            near = [e for e in foes if self.in_reach(e, self.kit.basic)]
            if near:
                return {"orders": self.engage(obs, weakest(near), support=False, approach=False)}
            return {"orders": self.hold()}
        close = [e for e in foes if euclid(self.pos, e["pos"]) <= self.REACH]
        if close:
            return {"orders": self.engage(obs, weakest(close), support=False)}
        if not cells:
            if foes:
                return {"orders": self.engage(obs, self.nearest(foes), support=False)}
            return {"orders": self.hold()}
        taken = {cell(u["pos"]) for u in obs["allies"] if u["alive"]}
        free = [c for c in cells if c not in taken] or cells
        goal = min(free, key=lambda c: (self.path_cost(self.pos, c) or 1 << 60, c))
        return {"orders": self.move_to(goal)}


CONTINUATIONS = {"minimal": Minimal, "competent": Competent}


# -------------------------------------------------------------------- executor
class PlanRunner(Bot):
    """Controller for the one-decision test.

    Either a fixed `plan` is given (replaying a saved plan in another variant)
    or a `planner` with `.plan(static, obs) -> dict` is asked exactly once, at
    the first boundary. An invalid plan degrades to holding and is recorded.
    """

    def __init__(self, plan=None, planner=None, continuation: str = "minimal", label=None):
        self.given = plan
        self.planner = planner
        self.cont_name = continuation
        self.label = label or (getattr(planner, "label", None) or "plan") + "+" + continuation

    def start(self) -> None:
        self.cont = CONTINUATIONS[self.cont_name]()
        self.cont.reset(self.static, self.uid)
        self.cont.target_id = None
        self.plan = None
        self.raw_plan = None
        self.plan_error = None
        self.phase = "new"
        self.rest = []
        self.mark = None
        self.trace = {"depart": None, "arrive": None, "engage": None, "handoff": None,
                      "aborted": None}

    def _begin(self, obs: dict) -> None:
        raw = self.given
        if raw is None:
            if self.planner is not None and hasattr(self.planner, "reset"):
                self.planner.reset(self.static, self.uid)
            raw = self.planner.plan(self.static, obs) if self.planner is not None else HOLD_PLAN
        self.raw_plan = raw
        plan, err = validate_plan(raw, self.static, obs)
        if plan is None:
            self.plan_error = err
            plan = dict(HOLD_PLAN)
        self.plan = plan
        self.cont.target_id = plan["target"]
        self.rest = [list(c) for c in plan["path"]]
        self.phase = "wait"

    def _health(self, obs: dict) -> int:
        return obs["you"]["hp"] + obs["you"]["shield"]

    def _was_stunned(self, obs: dict) -> bool:
        """A stun that started and ended inside the last window still aborts."""
        return any(ev.get("type") == "stun" and ev.get("dst") == self.uid
                   for ev in obs.get("events", ()))

    def _target(self, obs: dict):
        tid = self.plan["target"]
        if tid is None:
            return None
        for e in obs["enemies_visible"]:
            if e["id"] == tid and e["alive"]:
                return e
        return None

    def _handoff(self, obs: dict) -> dict:
        if self.phase != "handoff":
            self.phase = "handoff"
            self.trace["handoff"] = obs["tick"]
        return self.cont.act(obs)

    def _chunk(self, at: int = 0) -> list:
        n = int(self.static.get("max_waypoints", 8))
        head, self.rest = self.rest[:n], self.rest[n:]
        self.issued = head
        return [{"at": at, "kind": "move", "path": head}]

    def act(self, obs: dict) -> dict:
        self.see(obs)
        if self.phase == "new":
            self._begin(obs)
        self.cont.see(obs)
        if not obs["you"]["alive"]:
            return {"orders": []}
        tick = obs["tick"]
        if self.phase == "handoff":
            return self.cont.act(obs)
        if self.phase == "wait":
            depart = self.plan["depart_tick"]
            if depart >= tick + self.interval:
                return {"orders": []}
            self.trace["depart"] = max(depart, tick)
            if self.rest:
                self.phase = "walk"
                return {"orders": self._chunk(max(0, depart - tick))}
            if depart > tick:
                self.phase = "walk"       # nothing to walk: arrive at the next boundary
                self.issued = []
                return {"orders": []}
            self.phase = "walk"
            self.issued = []
        tgt = self._target(obs)
        if self.phase == "walk" and (obs["you"]["stun"] > 0 or self._was_stunned(obs)
                                     or obs["you"]["hp"] < ABORT_FRACTION * obs["you"]["max_hp"]):
            self.cont.aborted = True
            self.trace["aborted"] = tick
            return self._handoff(obs)
        if self.phase == "walk":
            order = obs["you"].get("order") or {"kind": "hold"}
            walking = order.get("kind") == "move" and bool(order.get("path"))
            if tgt is not None and euclid(self.pos, tgt["pos"]) <= ENGAGE_RADIUS:
                self.phase = "engage"
                self.trace["engage"] = tick
                self.mark = self._health(obs)
            elif walking:
                return {"orders": []}
            elif self.rest:
                return {"orders": self._chunk()}
            else:
                self.trace["arrive"] = tick
                if tgt is None:
                    return self._handoff(obs)
                self.phase = "engage"
                self.trace["engage"] = tick
                self.mark = self._health(obs)
        # engage
        if tgt is None or self._health(obs) < self.mark:
            return self._handoff(obs)
        return {"orders": self.engage(obs, tgt, support=False)}


def plan_summary(runner: PlanRunner) -> dict:
    """What the harness records about one executed opening plan."""
    return {"plan": runner.plan, "raw": runner.raw_plan, "error": runner.plan_error,
            "trace": dict(runner.trace)}

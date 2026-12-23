"""Tick phase 4: simultaneous movement.

A unit with a movement goal gains `speed_mc` budget per tick and steps when the
budget covers the next step (1000 orthogonal, 1414 diagonal). Routes come from
terrain-only A*; nothing here looks at threats, safety or better targets.
"""
from __future__ import annotations

from .combat import roll
from .orders import public_order, set_hold
from .ruleset import effective_stats


def move_goal(unit):
    """Current waypoint of a move order, skipping waypoints already reached."""
    o = unit.order
    path = o["path"]
    wp = o["wp"]
    while wp < len(path) and path[wp] == unit.pos:
        wp += 1
    if wp >= len(path):
        set_hold(unit)
        return None
    o["wp"] = wp
    return path[wp]


def _adjacent(a, b) -> bool:
    return a != b and abs(a[0] - b[0]) <= 1 and abs(a[1] - b[1]) <= 1


def _next_cell(sim, unit):
    goal = unit.goal
    route = unit.route
    if unit.route_goal != goal or not route or not _adjacent(unit.pos, route[0]) \
            or (route[0][0] != unit.pos[0] and route[0][1] != unit.pos[1]
                and not (sim.grid.free[unit.pos[1]][route[0][0]]
                         and sim.grid.free[route[0][1]][unit.pos[0]])):
        path = sim.grid.path(unit.pos, goal, unit.side)
        if not path:
            return None
        unit.route = list(path)
        unit.route_goal = goal
    return unit.route[0]


def _through(sim, unit, cost) -> tuple:
    """(cell, cost, steps) to the first cell of the route without a unit, through those that have one; the next
    cell as usual if there is none."""
    taken = {sim.units[i].pos for i in sim.order_ids if sim.units[i].alive}
    total, pos = 0, unit.pos
    for n, cell in enumerate(unit.route, 1):
        total, pos = total + sim.grid.step_cost(pos, cell), cell
        if cell not in taken:
            return cell, total, n
    return unit.route[0], cost, 1


def _tie(sim, cell, ids) -> str:
    """Who enters a cell that several units reach equally: a team drawn from the match seed, there the lowest id."""
    teams = sorted({sim.units[i].team for i in ids})
    team = teams[roll(sim.seed, sim.tick, "cell:%d,%d" % cell) * len(teams) // 100]
    return min(i for i in ids if sim.units[i].team == team)


def run_movement(sim) -> None:
    tick = sim.tick
    units = sim.units
    grid = sim.grid
    wants = {}   # uid -> (cell, cost, speed)
    occ = {}
    neutrals = None if sim.match is None else sim.match.neutrals
    hk = None if sim.match is None else sim.match.hk
    asc = None if neutrals is None or neutrals.asc.team is None else neutrals.asc
    steps = {}   # uid -> cells of its route it enters at once (more than one: walking through units)
    walking = {}
    for uid in sim.order_ids:
        u = units[uid]
        if not u.alive:
            continue
        occ[u.pos] = uid
        if u.goal is None or u.stun_until > tick or u.windup is not None or u.acted == tick \
                or hk is not None and hk.rooted(u, tick):
            u.budget = 0
            continue
        nxt = _next_cell(sim, u)
        if nxt is None:
            sim.add_feedback(uid, {"tick": tick, "status": "ended", "order": public_order(u),
                                   "reason": "unreachable"})
            set_hold(u)
            u.budget = 0
            continue
        speed = effective_stats(u, sim.kits[u.kit], tick)["speed_mc"]
        cost = grid.step_cost(u.pos, nxt)
        if u.kind == "hero" and neutrals is not None:
            speed = neutrals.speed(sim, u, nxt, speed)
            if asc is not None:
                walking[uid] = 0
                if asc.phases(sim, u):
                    nxt, cost, steps[uid] = _through(sim, u, cost)
        if hk is not None and u.kind == "hero":
            speed = hk.pursuit(sim, u, nxt, speed)
        u.budget += speed
        if u.budget >= cost:
            wants[uid] = (nxt, cost, speed)
    if not wants:
        if asc is not None:
            asc.walked(sim, walking)
        return

    # Contention: the larger accumulated budget enters; an exact tie stops everyone.
    # With `cell_ties` a tie is decided instead, so that two equally fast units cannot stop each other for good.
    decide = sim.match is not None and sim.match.cfg.get("cell_ties") == "decided"
    by_cell = {}
    for uid, (cell, _, _) in wants.items():
        by_cell.setdefault(cell, []).append(uid)
    ok = set()
    for cell, ids in by_cell.items():
        if len(ids) == 1:
            ok.add(ids[0])
            continue
        best = max(units[i].budget for i in ids)
        top = [i for i in ids if units[i].budget == best]
        if len(top) == 1:
            ok.add(top[0])
        elif decide:
            ok.add(_tie(sim, cell, top))
    # Occupied cells: entering is allowed only if the occupant itself moves away
    # this tick, and never as a swap. Removal to a fixpoint is order independent.
    changed = True
    while changed:
        changed = False
        for uid in sorted(ok):
            if uid not in ok:
                continue
            holder = occ.get(wants[uid][0])
            if holder is None:
                continue
            if holder not in ok:
                ok.discard(uid)
                changed = True
            elif wants[holder][0] == units[uid].pos:
                ok.discard(uid)
                ok.discard(holder)
                changed = True

    replan_after = sim.rules["blocked_replan_ticks"]
    for uid in sorted(wants):
        u = units[uid]
        cell, cost, speed = wants[uid]
        if uid in ok:
            u.pos = cell
            u.budget = min(u.budget - cost, speed)
            u.blocked = 0
            del u.route[:steps.get(uid, 1)]
            if uid in walking:
                walking[uid] = cost
            if u.order is not None and u.order["kind"] == "move":
                move_goal(u)
        else:
            u.blocked += 1
            walking.pop(uid, None)
    if asc is not None:
        asc.walked(sim, walking)
    avoid_by_team = {}
    for uid in sorted(wants):
        u = units[uid]
        if uid not in ok and u.blocked >= replan_after:
            _replan(sim, u, avoid_by_team)


def _replan(sim, unit, avoid_by_team) -> None:
    """After several blocked ticks: route around units the team can see right now."""
    unit.blocked = 0
    goal = unit.goal
    seen = sim.visible[unit.team]
    avoid = avoid_by_team.get(unit.team)
    if avoid is None:
        # Cells of every living unit the team knows about. The mover's own cell may be
        # in the set: the search starts there and never re-enters it.
        avoid = avoid_by_team[unit.team] = frozenset(
            v.pos for v in (sim.units[i] for i in sim.order_ids)
            if v.alive and (v.team == unit.team or v.id in seen))
    order = unit.order
    if (order is not None and order["kind"] == "move" and goal in avoid
            and unit.route and unit.route[0] == goal):
        # The waypoint itself is taken: treat it as reached and carry on.
        sim.add_feedback(unit.id, {"tick": sim.tick, "status": "note",
                                   "order": public_order(unit), "reason": "waypoint_occupied"})
        order["wp"] += 1
        unit.route = None
        unit.route_goal = None
        if order["wp"] >= len(order["path"]):
            set_hold(unit)
        return
    if (order is not None and order["kind"] != "move" and goal in avoid
            and unit.route and unit.route[0] == goal
            and order["target"] not in seen
            and sim.units[order["target"]].team != unit.team):
        # Walking to a hidden target's last seen cell, and that cell is taken: arrived.
        sim.emit("target_lost", (unit.team,), unit=unit.id, target=order["target"],
                 last_seen_pos=list(goal))
        sim.add_feedback(unit.id, {"tick": sim.tick, "status": "target_lost",
                                   "order": public_order(unit), "reason": "target_lost"})
        set_hold(unit)
        return
    limit = None
    if sim.match is not None:      # match maps are large: bound the detour search
        limit = sim.match.cfg["replan_cell_limit" if unit.kind == "hero"
                              else "minion_replan_cell_limit"]
    path = sim.grid.path(unit.pos, goal, unit.side, avoid, limit)
    if path:
        unit.route = list(path)
        unit.route_goal = goal

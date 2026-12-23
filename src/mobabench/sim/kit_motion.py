"""Geometry of ranked hero kits: lines, landing cells, simultaneous moves and displacement.

Nothing here depends on the order in which units are visited, and everything is the same in a mirrored map.
"""
from __future__ import annotations

from math import isqrt

from .grid import in_range, line_steps
from .kit_data import COS2


def ray(sim, start, aim, r2) -> list:
    """Cells of the straight line from `start` through `aim`, continued to the range; ends before walls."""
    dx, dy = aim[0] - start[0], aim[1] - start[1]
    k = 1 + r2 // max(1, isqrt(dx * dx + dy * dy))
    out, grid = [], sim.grid
    for c, sides in line_steps(start, (start[0] + k * dx, start[1] + k * dy)):
        if not in_range(start, c, r2) or not grid.inside(c) or grid.wall[c[1]][c[0]] \
                or any(grid.wall[y][x] for x, y in sides):
            break
        out.append(c)
    return out


def in_cone(start, aim, cell, angle) -> bool:
    ax, ay, bx, by = aim[0] - start[0], aim[1] - start[1], cell[0] - start[0], cell[1] - start[1]
    dot, (n, d) = ax * bx + ay * by, COS2[angle]
    return dot > 0 and d * dot * dot >= n * (ax * ax + ay * ay) * (bx * bx + by * by)


def rush_path(sim, u, aim, r2, stop) -> tuple:
    """(cells, id of the unit in `stop` that ends the way or None) of a dash toward `aim`. `stop`: {cell: unit id}
    of the units that stop it; other units are passed."""
    out, grid = [], sim.grid
    for c, sides in line_steps(u.pos, aim):
        if not in_range(u.pos, c, r2) or not grid.walkable(c) or any(not grid.free[y][x] for x, y in sides):
            break
        if c in stop:
            return out, stop[c]
        out.append(c)
    return out, None


def beside(sim, u, cell, taken, through_walls=False) -> list:
    """Free cells next to `cell`, the nearest to `u` first."""
    grid, out = sim.grid, []
    for dx in (-1, 0, 1):
        for dy in (-1, 0, 1):
            c = (cell[0] + dx, cell[1] + dy)
            if c != cell and grid.walkable(c) and c not in taken and grid.los(cell, c) \
                    and (through_walls or grid.los(u.pos, c)):
                out.append(((c[0] - u.pos[0]) ** 2 + (c[1] - u.pos[1]) ** 2, c[1], c[0] if u.side == 0 else -c[0], c))
    return [k[3] for k in sorted(out)]


def settle(sim, moves, taken) -> dict:
    """{unit id: cell} of dashes and blinks of one tick. `moves`: {unit id: cells it would take, best first}. Units
    that would land on one cell all take their next one; with none left a unit stays where it is."""
    left = {uid: [c for c in cells if c not in taken] for uid, cells in moves.items()}
    while True:
        dest = {}
        for uid, cells in left.items():
            if cells:
                dest.setdefault(cells[0], []).append(uid)
        clash = [i for ids in dest.values() if len(ids) > 1 for i in ids]
        if not clash:
            return {uid: cells[0] for uid, cells in left.items() if cells}
        for uid in clash:
            left[uid].pop(0)


def step_to(pos, direction, n) -> tuple:
    """The cell `n` steps from `pos` in a direction; every step leads to a neighbouring cell."""
    dx, dy = direction
    major = max(abs(dx), abs(dy))
    part = lambda d: (1 if d > 0 else -1) * ((2 * n * abs(d) + major) // (2 * major))
    return pos[0] + part(dx), pos[1] + part(dy)


def passable(sim, a, b) -> bool:
    """Can a unit be moved from `a` to the neighbouring cell `b`, units aside?"""
    grid = sim.grid
    return grid.walkable(b) and (a[0] == b[0] or a[1] == b[1] or grid.free[a[1]][b[0]] and grid.free[b[1]][a[0]])


def choose(pushes) -> dict:
    """{victim id: push} from [push]. Of several on one unit the one over most cells counts, then the one from the
    nearest; if that leaves different directions, the unit is not moved."""
    out = {}
    for vid in sorted({p["unit"] for p in pushes}):
        rank = lambda p: (-p["cells"], p["dist2"])
        mine = [p for p in pushes if p["unit"] == vid]
        best = [p for p in mine if rank(p) == min(map(rank, mine))]
        if len({p["dir"] for p in best}) == 1:
            out[vid] = min(best, key=lambda p: (p["src"], p["ability"]))
    return out


def displace(sim, pushes) -> list:
    """Move the pushed and pulled units one cell at a time, all together. Returns [(push, from, to)]."""
    units = sim.units
    going = {vid: p for vid, p in choose(pushes).items() if units[vid].alive}
    first = {vid: units[vid].pos for vid in going}
    pos, active = dict(first), set(going)
    for n in range(1, max([p["cells"] for p in going.values()], default=0) + 1):
        want = {v: step_to(first[v], going[v]["dir"], n) for v in active if n <= going[v]["cells"]}
        want = {v: c for v, c in want.items() if passable(sim, pos[v], c)}
        holder = {units[i].pos if i not in pos else pos[i]: i for i in sim.order_ids if units[i].alive}
        ok = {v for v, c in want.items() if sum(c == x for x in want.values()) == 1}
        changed = True
        while changed:              # a cell is free if its unit moves away too; two cannot swap
            keep = {v for v in ok if holder.get(want[v]) is None or holder[want[v]] in ok
                    and want[holder[want[v]]] != pos[v]}
            changed, ok = keep != ok, keep
        for v in ok:
            pos[v] = want[v]
        active = ok
    out = []
    for vid in sorted(going):
        if pos[vid] != first[vid]:
            v = units[vid]
            v.pos, v.route, v.route_goal, v.budget = pos[vid], None, None, 0
            out.append((going[vid], first[vid], pos[vid]))
    return out

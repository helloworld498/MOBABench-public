"""Public-terrain geometry for controllers and generators.

Everything here is computed from data a player can see (`static["map"]`, the
public structure list, kit numbers). It reuses the engine's Grid class, which
depends only on terrain, so path lengths and sight lines match the executor.
"""
from __future__ import annotations

import heapq

from mobabench.sim.grid import get_grid, in_range

ORTH = 1000
DIAG = 1414


def grid_for(map_block: dict, structures=()):
    """Grid for a public map block; structure cells block movement, not sight."""
    solid = [tuple(s["pos"]) for s in structures]
    return get_grid(map_block["rows"], solid, ORTH, DIAG)


def dist_map(grid, start, blocked=None) -> dict:
    """Movement cost (milli-cells) from `start` to every reachable cell.

    Same step rules as the engine: 8 neighbours, no corner cutting. `blocked`
    is an optional frozenset of extra impassable cells (never cached).
    """
    start = (start[0], start[1])
    cache = None
    if not blocked:
        cache = grid.__dict__.setdefault("_eval_dm", {})
        hit = cache.get(start)
        if hit is not None:
            return hit
    free = grid.free
    w, h = grid.w, grid.h
    dist = {start: 0}
    heap = [(0, start[0], start[1])]
    while heap:
        d, x, y = heapq.heappop(heap)
        if d > dist[(x, y)]:
            continue
        for dx in (-1, 0, 1):
            nx = x + dx
            if nx < 0 or nx >= w:
                continue
            for dy in (-1, 0, 1):
                ny = y + dy
                if (dx == 0 and dy == 0) or ny < 0 or ny >= h or not free[ny][nx]:
                    continue
                if dx and dy and not (free[y][nx] and free[ny][x]):
                    continue
                nxt = (nx, ny)
                if blocked and nxt in blocked:
                    continue
                nd = d + (DIAG if dx and dy else ORTH)
                if nd < dist.get(nxt, 1 << 60):
                    dist[nxt] = nd
                    heapq.heappush(heap, (nd, nx, ny))
    if cache is not None:
        if len(cache) > 4000:
            cache.clear()
        cache[start] = dist
    return dist


def ticks_for(cost_mc, speed_mc: int):
    """Ticks to cover `cost_mc` of movement at `speed_mc` (None if unreachable)."""
    if cost_mc is None or speed_mc <= 0:
        return None
    return -(-int(cost_mc) // int(speed_mc))


def euclid2(a, b) -> int:
    return (a[0] - b[0]) ** 2 + (a[1] - b[1]) ** 2


def euclid(a, b) -> float:
    return euclid2(a, b) ** 0.5


def can_hit(grid, a, b, r2: int, needs_los: bool = True) -> bool:
    a = (a[0], a[1])
    b = (b[0], b[1])
    return in_range(a, b, r2) and (not needs_los or grid.los(a, b))


def sees(grid, src, sight, cell) -> bool:
    r2 = int(round(float(sight) * 2))
    src = (src[0], src[1])
    cell = (cell[0], cell[1])
    return in_range(src, cell, r2) and grid.los(src, cell)


def walk_cells(grid, start, waypoints, side: int = 0):
    """Cells the engine's executor walks for a move order (None if a leg is unreachable)."""
    cells = []
    prev = (start[0], start[1])
    for wp in waypoints:
        wp = (wp[0], wp[1])
        leg = grid.path(prev, wp, side)
        if leg is None:
            return None
        cells.extend(leg)
        prev = wp
    return cells


def cells_cost(grid, start, cells) -> int:
    cost = 0
    prev = (start[0], start[1])
    for c in cells:
        cost += grid.step_cost(prev, c)
        prev = c
    return cost


# ----------------------------------------------------------------- dividing wall
def main_wall(grid):
    """Largest wall component that does not touch the map border, or None.

    Returns {"cells", "bbox": (x0, y0, x1, y1), "axis": "h"|"v"}; axis "h" means
    the wall is at least as wide as it is tall.
    """
    cache = grid.__dict__.setdefault("_eval_wall", {})
    if "w" in cache:
        return cache["w"]
    w, h = grid.w, grid.h
    seen = set()
    best = None
    for y in range(h):
        for x in range(w):
            if not grid.wall[y][x] or (x, y) in seen:
                continue
            comp = []
            border = False
            stack = [(x, y)]
            seen.add((x, y))
            while stack:
                cx, cy = stack.pop()
                comp.append((cx, cy))
                if cx in (0, w - 1) or cy in (0, h - 1):
                    border = True
                for dx in (-1, 0, 1):
                    for dy in (-1, 0, 1):
                        n = (cx + dx, cy + dy)
                        if 0 <= n[0] < w and 0 <= n[1] < h and grid.wall[n[1]][n[0]] \
                                and n not in seen:
                            seen.add(n)
                            stack.append(n)
            if not border and (best is None or len(comp) > len(best)):
                best = comp
    out = None
    if best:
        xs = [c[0] for c in best]
        ys = [c[1] for c in best]
        bbox = (min(xs), min(ys), max(xs), max(ys))
        axis = "h" if bbox[2] - bbox[0] >= bbox[3] - bbox[1] else "v"
        out = {"cells": frozenset(best), "bbox": bbox, "axis": axis}
    cache["w"] = out
    return out


def wall_gates(grid, front_ref):
    """The two virtual barriers used to tell route classes apart.

    Take the dividing wall's central line across its long axis. The free cells on
    that line on the side of `front_ref` (the objective) form the front gate; the
    free cells on the other side form the side gate. A path that crosses the side
    gate went behind the wall. Returns {"front": frozenset, "side": frozenset,
    "axis", "mid"} or None when the map has no dividing wall.
    """
    wall = main_wall(grid)
    if wall is None:
        return None
    key = ("g", int(round(front_ref[0] * 2)), int(round(front_ref[1] * 2)))
    cache = grid.__dict__.setdefault("_eval_wall", {})
    if key in cache:
        return cache[key]
    x0, y0, x1, y1 = wall["bbox"]
    horiz = wall["axis"] == "h"
    mid = (x0 + x1) // 2 if horiz else (y0 + y1) // 2
    span = range(grid.h) if horiz else range(grid.w)
    line = [(mid, t) if horiz else (t, mid) for t in span]
    walled = [i for i, c in enumerate(line) if c in wall["cells"]]
    lo, hi = min(walled), max(walled)
    ref = front_ref[1] if horiz else front_ref[0]
    front_low = ref < (lo + hi) / 2.0
    low = frozenset(c for i, c in enumerate(line) if i < lo and grid.walkable(c))
    high = frozenset(c for i, c in enumerate(line) if i > hi and grid.walkable(c))
    out = {"front": low if front_low else high, "side": high if front_low else low,
           "axis": wall["axis"], "mid": mid}
    cache[key] = out
    return out


def centroid(cells):
    n = float(len(cells))
    return (sum(c[0] for c in cells) / n, sum(c[1] for c in cells) / n)


def route_class(grid, front_ref, start, waypoints, side: int = 0) -> str:
    """Coarse label of an opening path: "side" if the walked cells cross the side
    gate (pass behind the dividing wall), "front" if the unit moves otherwise,
    "none" if it does not move. Computed from the path and the public map only.
    """
    cells = walk_cells(grid, start, waypoints, side)
    if not cells:
        return "none"
    gates = wall_gates(grid, front_ref)
    if gates is not None and any(c in gates["side"] for c in cells):
        return "side"
    return "front"


def gated_path(grid, start, goal, avoid, side: int = 0):
    """Shortest terrain path from start to goal that does not enter `avoid`."""
    start = (start[0], start[1])
    goal = (goal[0], goal[1])
    if start == goal:
        return ()
    return grid.path(start, goal, side, frozenset(avoid) if avoid else None)


def to_waypoints(grid, start, cells, avoid, side: int = 0, limit: int = 16):
    """Compress a cell path into waypoints such that the executor's own leg-by-leg
    shortest paths have the same length and never enter `avoid`."""
    out = []
    prev = (start[0], start[1])
    i = 0
    n = len(cells)
    while i < n:
        j = n - 1
        while j > i:
            leg = grid.path(prev, cells[j], side)
            if leg is not None and cells_cost(grid, prev, leg) == cells_cost(
                    grid, prev, cells[i:j + 1]) and not any(c in avoid for c in leg):
                break
            j -= 1
        out.append([cells[j][0], cells[j][1]])
        prev = cells[j]
        i = j + 1
        if len(out) > limit:
            return None
    return out

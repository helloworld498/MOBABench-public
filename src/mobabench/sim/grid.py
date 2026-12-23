"""Static map geometry: terrain, range, line of sight, vision masks, pathing.

Everything here depends only on public terrain, so results are cached per map
and shared between Sim instances. All arithmetic is integer.
"""
from __future__ import annotations

import heapq
from collections import deque

_GRIDS: dict = {}
_INF = 1 << 60


def in_range(a, b, r2: int) -> bool:
    """Euclidean range between cell centres. `r2` is twice the range (so x.5 is exact)."""
    dx = a[0] - b[0]
    dy = a[1] - b[1]
    return 4 * (dx * dx + dy * dy) <= r2 * r2


def line_steps(a, b):
    """Walk the supercover line from cell `a` to cell `b` (exclusive of `a`).

    Yields `(cell, sides)`. `sides` is empty for an orthogonal step. When the
    segment passes exactly through a grid corner the walk steps diagonally and
    `sides` holds the two cells that touch that corner. The set of yielded cells
    and sides is the same in both directions (the line is symmetric).
    """
    x, y = a
    x1, y1 = b
    dx = abs(x1 - x)
    dy = abs(y1 - y)
    sx = 1 if x1 > x else -1
    sy = 1 if y1 > y else -1
    err = dx - dy
    dx2 = 2 * dx
    dy2 = 2 * dy
    n = dx + dy
    while n > 0:
        if err > 0:
            x += sx
            err -= dy2
            n -= 1
            yield (x, y), ()
        elif err < 0:
            y += sy
            err += dx2
            n -= 1
            yield (x, y), ()
        else:
            sides = ((x + sx, y), (x, y + sy))
            x += sx
            y += sy
            err += dx2 - dy2
            n -= 2
            yield (x, y), sides


class Grid:
    """Terrain plus cached geometry queries for one map."""

    def __init__(self, rows, solid_extra=(), orth_cost=1000, diag_cost=1414):
        if not rows or any(len(r) != len(rows[0]) for r in rows):
            raise ValueError("map rows must be non-empty and of equal length")
        self.rows = tuple(rows)
        self.w = len(rows[0])
        self.h = len(rows)
        self.orth = orth_cost
        self.diag = diag_cost
        self.wall = [[c == "#" for c in r] for r in rows]
        # free = walkable terrain (not a wall, not a structure footprint)
        self.free = [[not c for c in r] for r in self.wall]
        for (x, y) in solid_extra:
            self.free[y][x] = False
        self.ncells = self.w * self.h
        self.nbits = 4 * ((self.ncells + 3) // 4)
        self.hex_digits = self.nbits // 4
        self._pre = self._prefix_walls()
        self.brush = self._patches()    # cell -> bitmap of its patch of brush
        self.covered = 0                # bitmap of all brush
        for patch in self.brush.values():
            self.covered |= patch
        self.comp = self._components()
        self._los: dict = {}
        self._vis: dict = {}
        self._paths: dict = {}
        self.landmarks: set = set()   # goals with an exact distance field (match maps)
        self._fields: dict = {}

    # ---------------------------------------------------------------- basics
    def inside(self, c) -> bool:
        return 0 <= c[0] < self.w and 0 <= c[1] < self.h

    def walkable(self, c) -> bool:
        return self.inside(c) and self.free[c[1]][c[0]]

    def bit(self, c) -> int:
        """Bitmap bit for a cell: row-major, cell 0 is the most significant bit."""
        return 1 << (self.nbits - 1 - (c[1] * self.w + c[0]))

    def hex(self, mask: int) -> str:
        return format(mask, "0%dx" % self.hex_digits)

    def cells_of(self, mask: int) -> list:
        out = []
        w = self.w
        top = self.nbits - 1
        for i in range(self.ncells):
            if (mask >> (top - i)) & 1:
                out.append((i % w, i // w))
        return out

    def _patches(self) -> dict:
        """Brush cells ('~') that touch along an edge form one patch."""
        out = {}
        todo = {(x, y) for y, r in enumerate(self.rows) for x, c in enumerate(r) if c == "~"}
        while todo:
            patch, edge = set(), [todo.pop()]
            while edge:
                x, y = edge.pop()
                patch.add((x, y))
                near = {(x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1)} & todo
                todo -= near
                edge.extend(near)
            mask = 0
            for c in patch:
                mask |= self.bit(c)
            out.update(dict.fromkeys(patch, mask))
        return out

    def _prefix_walls(self):
        w, h = self.w, self.h
        pre = [[0] * (w + 1) for _ in range(h + 1)]
        for y in range(h):
            row = self.wall[y]
            acc = 0
            up = pre[y]
            cur = pre[y + 1]
            for x in range(w):
                acc += row[x]
                cur[x + 1] = up[x + 1] + acc
        return pre

    def _components(self):
        comp = {}
        cid = 0
        for y in range(self.h):
            for x in range(self.w):
                if not self.free[y][x] or (x, y) in comp:
                    continue
                cid += 1
                comp[(x, y)] = cid
                dq = deque([(x, y)])
                while dq:
                    cx, cy = dq.popleft()
                    for nx, ny in ((cx + 1, cy), (cx - 1, cy), (cx, cy + 1), (cx, cy - 1)):
                        if 0 <= nx < self.w and 0 <= ny < self.h and self.free[ny][nx] \
                                and (nx, ny) not in comp:
                            comp[(nx, ny)] = cid
                            dq.append((nx, ny))
        return comp

    def connected(self, a, b) -> bool:
        ca = self.comp.get(a)
        return ca is not None and ca == self.comp.get(b)

    def step_cost(self, a, b) -> int:
        return self.diag if (a[0] != b[0] and a[1] != b[1]) else self.orth

    # --------------------------------------------------------- line of sight
    def _los_raw(self, a, b) -> bool:
        x0, y0 = a
        x1, y1 = b
        lox, hix = (x0, x1) if x0 <= x1 else (x1, x0)
        loy, hiy = (y0, y1) if y0 <= y1 else (y1, y0)
        pre = self._pre
        if pre[hiy + 1][hix + 1] - pre[loy][hix + 1] - pre[hiy + 1][lox] + pre[loy][lox] == 0:
            return True
        wall = self.wall
        for cell, sides in line_steps(a, b):
            for sx, sy in sides:
                if wall[sy][sx]:
                    return False
            if cell != b and wall[cell[1]][cell[0]]:
                return False
        return True

    def los(self, a, b) -> bool:
        """Symmetric supercover sight line. Endpoints never block; units never block."""
        if a == b:
            return True
        key = (a, b) if a <= b else (b, a)
        hit = self._los.get(key)
        if hit is None:
            hit = self._los[key] = self._los_raw(key[0], key[1])
        return hit

    def vision_mask(self, c, r2: int) -> int:
        """Bitmap of cells within range `r2/2` of `c` with a clear sight line. Brush is seen only from
        a cell of the same patch; it does not block the sight of what lies behind it."""
        key = (c, r2)
        mask = self._vis.get(key)
        if mask is not None:
            return mask
        cx, cy = c
        r = r2 // 2
        lim = r2 * r2
        mask = 0
        for y in range(max(0, cy - r), min(self.h - 1, cy + r) + 1):
            dy = y - cy
            for x in range(max(0, cx - r), min(self.w - 1, cx + r) + 1):
                dx = x - cx
                if 4 * (dx * dx + dy * dy) <= lim and (
                        (dx == 0 and dy == 0) or self.los(c, (x, y))):
                    mask |= self.bit((x, y))
        if self.covered:
            mask &= ~self.covered | self.brush.get(c, 0)
        self._vis[key] = mask
        return mask

    def disc(self, c, r2: int) -> list:
        """Cells within Euclidean range of `c`, ignoring walls (area effects)."""
        cx, cy = c
        r = r2 // 2
        lim = r2 * r2
        out = []
        for y in range(max(0, cy - r), min(self.h - 1, cy + r) + 1):
            for x in range(max(0, cx - r), min(self.w - 1, cx + r) + 1):
                if 4 * ((x - cx) ** 2 + (y - cy) ** 2) <= lim:
                    out.append((x, y))
        return out

    # ---------------------------------------------------------------- pathing
    def path(self, start, goal, side: int = 0, avoid=None, limit=None):
        """Shortest terrain path as a tuple of cells after `start` up to `goal`.

        `side` is 0 for a mover whose base is on the low-x side and 1 for the
        high-x side; every tie is broken on mirrored coordinates so the result
        is equivariant under "mirror x and swap sides". `avoid` is an optional
        set of extra blocked cells (the goal itself is always allowed).
        `limit` caps the cells an `avoid` search may expand (None = no cap).
        Returns None when no path exists (or the cap is hit).
        """
        if start == goal:
            return ()
        if avoid:
            return self._astar(start, goal, side, avoid, limit)
        key = (start, goal, side)
        hit = self._paths.get(key, 0)
        if hit == 0:
            if len(self._paths) > 200000:
                self._paths.clear()
            hit = self._paths[key] = self._astar(start, goal, side, None)
        return hit

    def _astar(self, start, goal, side, avoid, limit=None):
        if not self.walkable(goal) or not self.connected(start, goal):
            return None
        field = None
        if goal in self.landmarks:
            field = self._fields.get(goal) or self._field(goal)
        free = self.free
        w, h = self.w, self.h
        orth, diag = self.orth, self.diag
        dfix = diag - orth
        gx, gy = goal
        flip = side == 1
        wm = w - 1
        sx0, sy0 = start
        adx, ady = abs(sx0 - gx), abs(sy0 - gy)
        h0 = field[start] if field else orth * max(adx, ady) + dfix * min(adx, ady)
        g = {start: 0}
        parent = {}
        closed = set()
        heap = [(h0, h0, (wm - sx0) if flip else sx0, sy0, sx0)]
        found = False
        while heap:
            _, _, _, y, x = heapq.heappop(heap)
            cur = (x, y)
            if cur in closed:
                continue
            if cur == goal:
                found = True
                break
            closed.add(cur)
            if limit is not None and len(closed) > limit:
                return None
            gc = g[cur]
            for dxc in (-1, 0, 1):
                dx = -dxc if flip else dxc
                nx = x + dx
                if nx < 0 or nx >= w:
                    continue
                for dy in (-1, 0, 1):
                    ny = y + dy
                    if ny < 0 or ny >= h or not free[ny][nx] or (dx == 0 and dy == 0):
                        continue
                    if dx and dy:
                        if not (free[y][nx] and free[ny][x]):
                            continue
                        ng = gc + diag
                    else:
                        ng = gc + orth
                    nxt = (nx, ny)
                    if avoid and nxt in avoid and nxt != goal:
                        continue
                    if ng < g.get(nxt, _INF):
                        g[nxt] = ng
                        parent[nxt] = cur
                        if field:
                            hn = field[nxt]
                        else:
                            adx, ady = abs(nx - gx), abs(ny - gy)
                            hn = orth * max(adx, ady) + dfix * min(adx, ady)
                        heapq.heappush(heap, (ng + hn, hn, (wm - nx) if flip else nx, ny, nx))
        if not found:
            return None
        out = []
        cur = goal
        while cur != start:
            out.append(cur)
            cur = parent[cur]
        out.reverse()
        return tuple(out)

    def _field(self, goal) -> dict:
        """Exact walking cost from every connected cell to `goal` (Dijkstra). Used as
        the A* heuristic for landmark goals, so long routes on big maps stay cheap.
        The route is still a shortest path with the same mirrored tie-breaks."""
        free = self.free
        w, h = self.w, self.h
        orth, diag = self.orth, self.diag
        dist = {goal: 0}
        heap = [(0, goal[0], goal[1])]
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
                    if ny < 0 or ny >= h or not free[ny][nx] or (dx == 0 and dy == 0):
                        continue
                    if dx and dy:
                        if not (free[y][nx] and free[ny][x]):
                            continue
                        nd = d + diag
                    else:
                        nd = d + orth
                    if nd < dist.get((nx, ny), _INF):
                        dist[(nx, ny)] = nd
                        heapq.heappush(heap, (nd, nx, ny))
        if len(self._fields) > 256:
            self._fields.clear()
        self._fields[goal] = dist
        return dist

    def path_ticks(self, start, cells, speed_mc: int):
        """Ticks for a unit starting with an empty move budget to walk `cells`."""
        if speed_mc <= 0:
            return None
        ticks = 0
        budget = 0
        prev = start
        for c in cells:
            cost = self.step_cost(prev, c)
            need = cost - budget
            n = -(-need // speed_mc) if need > 0 else 0
            ticks += n
            budget += n * speed_mc - cost
            prev = c
        return ticks


def get_grid(rows, solid_extra=(), orth_cost=1000, diag_cost=1414, tag=None) -> Grid:
    """Shared Grid for a map (terrain is public and static, so caches are reusable).
    `tag` keeps differently configured grids (e.g. match landmarks) apart."""
    key = (tuple(rows), tuple(sorted(tuple(c) for c in solid_extra)), orth_cost, diag_cost,
           tag)
    g = _GRIDS.get(key)
    if g is None:
        if len(_GRIDS) > 64:
            _GRIDS.clear()
        g = _GRIDS[key] = Grid(key[0], key[1], orth_cost, diag_cost)
    return g

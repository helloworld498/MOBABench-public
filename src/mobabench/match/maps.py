"""Original lane maps, generated from a small spec and mirrored in x.

A map is carved out of solid rock on the west half (x <= centre column) and
then mirrored, so it is exactly symmetric under x -> w-1-x. Width is odd so the
mirror axis is a column of cells (the warden stands on it). The layouts are our
own: `splitfork` (two lanes, 41x41, 3v3) and `threereach` (three lanes, 65x65,
5v5). `bastion65`, `bastion75` and `bastion85` are one 5v5 layout in three sizes, with room
for three towers per lane, an inhibitor and two core towers. Run `python -m mobabench.match.maps` to regenerate `config/maps/*.json`.
"""
from __future__ import annotations

import json
from pathlib import Path

SPECS = {
    "splitfork": {
        "w": 41, "h": 41, "team_size": 3,
        "base": [2, 16, 8, 24], "core": [3, 20],
        "spawns": [[5, 20], [5, 19], [5, 21]],
        "lanes": [
            {"id": "north", "west": [[6, 18], [9, 9], [20, 5]], "towers": [0.62]},
            {"id": "south", "west": [[6, 22], [12, 29], [20, 31]], "towers": [0.62]},
        ],
        "links": [[[13, 8], [13, 29]], [[20, 5], [20, 31]], [[13, 15], [16, 15]],
                  [[13, 24], [16, 24]]],
        "camps": [[16, 15], [16, 24]],
        "pits": [[20, 18, 2]], "warden": [20, 18],
    },
    "threereach": {
        "w": 65, "h": 65, "team_size": 5,
        "base": [2, 26, 10, 38], "core": [4, 32],
        "spawns": [[7, 32], [7, 31], [7, 33], [7, 30], [7, 34]],
        "lanes": [
            {"id": "top", "west": [[7, 29], [11, 13], [32, 7]], "towers": [0.35, 0.68]},
            {"id": "mid", "west": [[8, 32], [20, 36], [32, 32]], "towers": [0.33, 0.68]},
            {"id": "bot", "west": [[7, 35], [12, 52], [32, 58]], "towers": [0.35, 0.68]},
        ],
        "links": [[[18, 11], [18, 54]], [[32, 7], [32, 58]], [[18, 20], [30, 20]],
                  [[18, 46], [30, 46]], [[18, 14], [24, 14]], [[18, 27], [24, 27]],
                  [[18, 41], [24, 41]], [[18, 51], [24, 50]]],
        "camps": [[24, 14], [24, 27], [24, 41], [24, 50]],
        "pits": [[32, 20, 2], [32, 46, 2]], "warden": [32, 20],
    },
}


def bastion(n: int) -> dict:
    """The layered 5v5 layout on n x n cells. The bases have the same size on every map; lanes, side
    corridors and neutral sites scale with it."""
    m = n // 2
    x = lambda f: round(f * m)                  # share of the way from the edge to the centre column
    y = lambda f: round(m + f * m)              # -1 top edge, 0 middle row, 1 bottom edge
    side = {"top": -1, "bot": 1}
    lanes = [{"id": k, "west": [[7, m + 2 * s], [12, m + 5 * s], [13, m + 12 * s], [x(.38), y(.7 * s)],
                                [x(.62), y(.81 * s)], [m, y(.81 * s)]],
              "towers": [.27, .50, .80]} for k, s in side.items()]
    mid = [[7, m], [18, m + 2], [x(.7), m + 4], [m, m]]
    cells = polyline(mid)
    at = lambda col: next(i for i, c in enumerate(cells) if c[0] == col) / (len(cells) - 1) + 1e-9
    # base tower at the gate, outer tower eight columns from the centre, inner tower half-way
    lanes.insert(1, {"id": "mid", "west": mid, "towers": [at(19), at((19 + m - 8) // 2), at(m - 8)]})
    links = [[[x(.56), y(-.7)], [x(.56), y(.7)]], [[m, y(-.8)], [m, y(.8)]],
             [[x(.80), y(-.52)], [x(.80), y(.52)]]]
    for s in side.values():
        links += [[[x(.34), y(.52 * s)], [m, y(.52 * s)]], [[x(.56), y(.30 * s)], [m, y(.30 * s)]],
                  [[17, m + 9 * s], [x(.56), m + 9 * s]]]
    return {"w": n, "h": n, "team_size": 5, "base": [2, m - 10, 17, m + 10], "core": [5, m],
            "inhibitor": [14, m], "core_towers": [[9, m - 4], [9, m + 4]],
            "spawns": [[3, m], [3, m - 1], [3, m + 1], [3, m - 2], [3, m + 2]], "lanes": lanes, "links": links,
            "camps": [[x(.68), y(-.52)], [x(.68), y(-.30)], [x(.68), y(.30)], [x(.68), y(.52)]],
            "pits": [[m, y(-.41), 2], [m, y(.41), 2]], "warden": [m, y(-.41)],
            "convergence": [m, y(.41)], "nests": [[m, y(-.52)], [m - 4, y(-.30)], [m + 4, y(-.30)]],
            "wilds": wilds(m, x, y)}


def wilds(m, x, y) -> dict:
    """What rules with `wilds` add to the layout (west half; mirrored like everything else): rectangles of brush
    [x0, y0, x1, y1], the kinds of the four camps of a side in their order, and the two river camps with the
    cells between which their creature walks. A rectangle may open rock beside a lane."""
    brush = []
    for s in (-1, 1):
        def box(x0, x1, a, b):
            brush.append([x0, min(m + s * a, m + s * b), x1, max(m + s * a, m + s * b)])
        lane, camps = abs(y(.81) - m), abs(y(.52) - m)
        box(m - 1, m, 4, 5)                                     # river beside the middle lane
        box(m - 1, m, lane - 5, lane - 3)                       # river beside a side lane
        box(m - 7, m - 4, lane + 2, lane + 3)                   # alcove of a side lane
        box(x(.56) - 1, x(.56) + 1, camps + 4, camps + 6)       # way from the camps to a side lane
        box(x(.56) - 1, x(.56) + 1, 7, 8)                       # way from the camps to the middle lane
        box(m - 6, m - 4, camps - 1, camps + 1)                 # beside the objective of that half
    return {"brush": brush, "camps": ["gnawers", "boulderback", "runehorn", "slasher"],
            "river": [{"pos": [m, m + 8 * s], "patrol": [[m, m + 6 * s], [m, m + 10 * s]]} for s in (-1, 1)]}


def walk4(a, b) -> list:
    """4-connected cells from a to b (so a carved corridor is walkable without
    cutting corners)."""
    x, y = a
    dx, dy = abs(b[0] - x), abs(b[1] - y)
    sx = 1 if b[0] > x else -1
    sy = 1 if b[1] > y else -1
    ix = iy = 0
    out = [(x, y)]
    while ix < dx or iy < dy:
        if iy >= dy or (ix < dx and ix * dy <= iy * dx):
            x += sx
            ix += 1
        else:
            y += sy
            iy += 1
        out.append((x, y))
    return out


def polyline(points) -> list:
    out = [tuple(points[0])]
    for a, b in zip(points, points[1:]):
        out.extend(walk4(tuple(a), tuple(b))[1:])
    return out


SPECS.update({"bastion%d" % n: bastion(n) for n in (65, 75, 85)})


def build_map(name: str) -> dict:
    spec = SPECS[name]
    w, h = spec["w"], spec["h"]
    mid = w // 2
    if w % 2 != 1:
        raise ValueError("map width must be odd")
    floor = set()

    def carve(c, r):
        for dx in range(-r, r + 1):
            for dy in range(-r, r + 1):
                x, y = c[0] + dx, c[1] + dy
                if 1 <= x <= mid and 1 <= y <= h - 2:
                    floor.add((x, y))

    def mirror(c):
        return [w - 1 - c[0], c[1]]

    x0, y0, x1, y1 = spec["base"]
    for x in range(x0, x1 + 1):
        for y in range(y0, y1 + 1):
            floor.add((x, y))
    lanes, towers = [], []
    for ln in spec["lanes"]:
        if ln["west"][-1][0] != mid:
            raise ValueError("lane %r must end on the centre column" % ln["id"])
        cells = polyline(ln["west"])
        for c in cells:
            carve(c, 1)
        west = [list(p) for p in ln["west"]]
        lanes.append({"id": ln["id"], "path": west + [mirror(p) for p in west[-2::-1]]})
        for k, frac in enumerate(sorted(ln["towers"], reverse=True)):
            cell = cells[int(frac * (len(cells) - 1))]
            carve(cell, 2)
            # k = 0 is the outer tower (nearest the centre), higher k nearer the base
            towers.append({"lane": ln["id"], "rank": k + 1, "pos": list(cell)})
    for link in spec["links"]:
        for c in polyline(link):
            carve(c, 1)
    for c in spec["camps"]:
        carve(c, 1)
    for x, y, r in spec["pits"]:
        carve((x, y), r)
    floor |= {(w - 1 - x, y) for x, y in floor}
    rows = ["".join("." if (x, y) in floor else "#" for x in range(w)) for y in range(h)]

    def sided(fn):
        return {"west": fn(lambda c: list(c)), "east": fn(mirror)}

    out = {
        "name": name, "w": w, "h": h, "team_size": spec["team_size"], "rows": rows,
        "lanes": lanes,
        "bases": {"west": {"rect": [x0, y0, x1, y1]},
                  "east": {"rect": [w - 1 - x1, y0, w - 1 - x0, y1]}},
        "cores": sided(lambda f: f(spec["core"])),
        "spawns": sided(lambda f: [f(c) for c in spec["spawns"]]),
        "towers": sided(lambda f: [{"lane": t["lane"], "rank": t["rank"], "pos": f(t["pos"])}
                                   for t in towers]),
        "camps": sided(lambda f: [f(c) for c in spec["camps"]]),
        "warden": spec.get("warden"),
    }
    if "convergence" in spec:         # sites of the objectives in rules with `objectives`
        out.update(convergence=spec["convergence"], nests=spec["nests"])
    if "wilds" in spec:               # used by rules with `wilds` only
        west = spec["wilds"]["brush"]
        out["wilds"] = {**spec["wilds"], "brush": west + [[w - 1 - x1, y0, w - 1 - x0, y1] for x0, y0, x1, y1 in west]}
    if "inhibitor" in spec:
        out["inhibitors"] = sided(lambda f: f(spec["inhibitor"]))
        out["core_towers"] = sided(lambda f: [f(c) for c in spec["core_towers"]])
    return out


def main(argv=None) -> int:
    out_dir = Path(__file__).resolve().parents[3] / "config" / "maps"
    out_dir.mkdir(parents=True, exist_ok=True)
    for name in SPECS:
        data = build_map(name)
        (out_dir / (name + ".json")).write_text(json.dumps(data, indent=1), encoding="utf-8")
        print("wrote", name, "%dx%d" % (data["w"], data["h"]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

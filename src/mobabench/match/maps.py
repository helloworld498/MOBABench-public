"""Original lane maps, generated from a small spec and mirrored in x.

A map is carved out of solid rock on the west half (x <= centre column) and
then mirrored, so it is exactly symmetric under x -> w-1-x. Width is odd so the
mirror axis is a column of cells (the warden stands on it). The layouts are our
own: `splitfork` (two lanes, 41x41, 3v3) and `threereach` (three lanes, 65x65,
5v5). Run `python -m mobabench.match.maps` to regenerate `config/maps/*.json`.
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

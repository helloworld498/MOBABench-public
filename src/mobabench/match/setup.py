"""Turn a map + hero line-ups into a match scenario and its ruleset.

All match numbers come from `config/match.json` and `config/items.json`; the
tactical `config/kits.json` and `config/rules.json` are read, never written.
The opening assignment of each hero is one coordinate and nothing else.
"""
from __future__ import annotations

import copy
import json
from pathlib import Path

from ..sim.grid import get_grid
from ..sim.ruleset import default_config_dir, make_ruleset

DEFAULT_HEROES = {3: ["anvil", "quill", "dart"], 5: ["anvil", "quill", "dart", "loom", "mend"]}
REFERENCE_SPEED = 250


def _read(name: str, config_dir=None) -> dict:
    d = Path(config_dir) if config_dir is not None else default_config_dir()
    return json.loads((d / name).read_text(encoding="utf-8"))


def load_map(name: str, config_dir=None) -> dict:
    return _read("maps/%s.json" % name, config_dir)


def match_ruleset(config_dir=None, match_cfg=None) -> dict:
    """Tactical rules and kits + match kits, match numbers and items."""
    rules = _read("rules.json", config_dir)
    kits = {k["id"]: k for k in _read("kits.json", config_dir)["kits"]}
    cfg = copy.deepcopy(match_cfg) if match_cfg is not None else _read("match.json", config_dir)
    for kid, over in (cfg.pop("kit_overrides", None) or {}).items():
        for aid, fields in over.get("abilities", {}).items():
            for ab in kits[kid]["abilities"]:
                if ab["id"] == aid:
                    ab.update(fields)
    for kit in cfg.pop("kits", []):
        kits[kit["id"]] = kit
    rules["match"] = cfg
    rules["items"] = _read("items.json", config_dir)
    return make_ruleset(rules, kits)


def _grid(game_map, ruleset):
    solid = [tuple(t["pos"]) for side in game_map["towers"].values() for t in side]
    solid += [tuple(c) for c in game_map["cores"].values()]
    r = ruleset["rules"]
    return get_grid(game_map["rows"], solid, r["step_cost_orthogonal_mc"],
                    r["step_cost_diagonal_mc"])


def opening_assignments(game_map, ruleset, n: int, heavy_lane=None) -> dict:
    """One cell per hero and side: {"west": [cell, ...], "east": [...], "report": {...}}.

    Heroes are spread over the lanes (two lanes: 2-1, the lane with two chosen
    by `heavy_lane`; three lanes: 2-1-2; otherwise round-robin). Every cell lies
    on the walking route from the base along its lane, at the same route cost
    for all lanes, on the hero's own side. The east cells are the mirror image.
    """
    grid = _grid(game_map, ruleset)
    lanes = game_map["lanes"]
    ids = [ln["id"] for ln in lanes]
    if heavy_lane is None:
        heavy_lane = ids[0]
    if heavy_lane not in ids:
        raise ValueError("unknown lane %r" % heavy_lane)
    if len(lanes) == 2 and n == 3:
        counts = [2 if i == heavy_lane else 1 for i in ids]
    elif len(lanes) == 3 and n == 5:
        counts = [2, 1, 2]
    else:
        counts = [n // len(lanes) + (1 if i < n % len(lanes) else 0) for i in range(len(lanes))]
    start = tuple(game_map["spawns"]["west"][0])
    mid = game_map["w"] // 2
    routes = []
    for ln in lanes:
        cells, prev = [], start
        for wp in ln["path"]:
            if wp[0] > mid:
                break
            leg = grid.path(prev, tuple(wp), 0)
            if leg is None:
                raise ValueError("lane %r is not reachable from the base" % ln["id"])
            cells.extend(leg)
            prev = tuple(wp)
        towers = [tuple(t["pos"]) for t in game_map["towers"]["west"] if t["lane"] == ln["id"]]
        outer = min(towers, key=lambda t: abs(t[0] - mid)) if towers else cells[-1]
        stop = min(range(len(cells)), key=lambda i: (cells[i][0] - outer[0]) ** 2
                   + (cells[i][1] - outer[1]) ** 2)
        routes.append(cells[:max(4, stop - 2)])      # stop two cells short of the outer tower
    length = min(len(r) for r in routes)
    west, ticks = [], []
    def travel(cell):
        return grid.path_ticks(start, grid.path(start, cell, 0), REFERENCE_SPEED)

    for route, count in zip(routes, counts):
        anchor = route[length - 1]
        base = travel(anchor)
        west.append(list(anchor))
        ticks.append(base)
        for _ in range(count - 1):
            # further heroes of the lane stand next to the anchor, at the closest travel time
            ring = [(anchor[0] + dx, anchor[1] + dy) for dx in (-2, -1, 0, 1, 2)
                    for dy in (-2, -1, 0, 1, 2)]
            ring = [c for c in ring if grid.walkable(c) and list(c) not in west
                    and grid.connected(start, c)]
            cell = min(ring, key=lambda c: (abs(travel(c) - base), c[1], c[0]))
            west.append(list(cell))
            ticks.append(travel(cell))
    w = game_map["w"]
    east = [[w - 1 - c[0], c[1]] for c in west]
    spread = (max(ticks) - min(ticks)) * 100 // max(ticks)
    ok = (len({tuple(c) for c in west}) == len(west)
          and all(grid.walkable(tuple(c)) and grid.connected(start, tuple(c)) for c in west)
          and all(c[0] < mid for c in west) and spread <= 25)
    if not ok:
        raise ValueError("opening assignments failed validation: %r %r" % (west, ticks))
    return {"west": west, "east": east,
            "report": {"lane_counts": dict(zip(ids, counts)), "travel_ticks": ticks,
                       "travel_spread_pct": spread}}


def build_match(map_name="splitfork", heroes=None, heavy_lane=None, start_mode="base",
                order_delay_ticks=None, time_cap_ticks=None, config_dir=None,
                match_cfg=None, game_map=None, scenario_id=None):
    """Return (scenario, ruleset) for a match on `map_name`.

    `heroes`: {"west": [kit ids], "east": [kit ids]} (default line-up otherwise).
    `start_mode`: "base" (heroes start on their spawn cells) or "assigned"
    (heroes start on their assigned cells; resources are identical either way).
    """
    game_map = game_map or load_map(map_name, config_dir)
    ruleset = match_ruleset(config_dir, match_cfg)
    cfg = ruleset["rules"]["match"]
    n = game_map["team_size"]
    heroes = heroes or {"west": DEFAULT_HEROES[n], "east": DEFAULT_HEROES[n]}
    if start_mode not in ("base", "assigned"):
        raise ValueError("start_mode must be 'base' or 'assigned'")
    assign = opening_assignments(game_map, ruleset, n, heavy_lane)
    units, guards = [], {}
    for team in ("west", "east"):
        p = team[0]
        if len(heroes[team]) != n:
            raise ValueError("%s needs %d heroes" % (team, n))
        for i, kit in enumerate(heroes[team]):
            spawn = game_map["spawns"][team][i]
            cell = assign[team][i]
            units.append({"id": "%s%d" % (p, i + 1), "team": team, "kit": kit, "kind": "hero",
                          "pos": list(cell if start_mode == "assigned" else spawn),
                          "spawn": list(spawn), "assignment": list(cell)})
        by_lane = {}
        for t in sorted(game_map["towers"][team], key=lambda t: (t["lane"], t["rank"])):
            tid = "%st_%s_%d" % (p, t["lane"], t["rank"])
            if by_lane.get(t["lane"]):
                guards[tid] = [[by_lane[t["lane"]][-1]]]      # guarded by the tower in front
            by_lane.setdefault(t["lane"], []).append(tid)
            units.append({"id": tid, "team": team, "kit": cfg["towers"]["kit"], "kind": "tower",
                          "pos": list(t["pos"]), "lane": t["lane"]})
        core = "%s_core" % p
        guards[core] = [list(v) for v in by_lane.values()]
        units.append({"id": core, "team": team, "kit": cfg["cores"]["kit"], "kind": "core",
                      "pos": list(game_map["cores"][team])})
    camps = []
    for team in ("west", "east"):
        for i, c in enumerate(game_map["camps"][team]):
            camps.append({"id": "n%s%d" % (team[0], i + 1), "pos": list(c), "kit": "camp"})
    if game_map.get("warden"):
        camps.append({"id": "warden", "pos": list(game_map["warden"]), "kit": cfg["boss"]["kit"],
                      "boss": True})
    cap = time_cap_ticks or cfg["time_cap_ticks"]["%dv%d" % (n, n)]
    scenario = {
        "id": scenario_id or "match-%s" % game_map["name"],
        "public_id": "match-%s" % game_map["name"],
        "map": {"rows": list(game_map["rows"])},
        "units": units,
        "match": {"map": game_map["name"], "lanes": copy.deepcopy(game_map["lanes"]),
                  "bases": copy.deepcopy(game_map["bases"]), "guards": guards, "camps": camps,
                  "start_mode": start_mode},
        "win": {"type": "destroy_core"},
        "max_ticks": int(cap),
        "decision_interval_ticks": cfg["decision_interval_ticks"],
        "objective_text": "Destroy the enemy core before the time cap. Your own core must "
                          "survive.",
        "meta": {"assignment_report": assign["report"]},
    }
    if order_delay_ticks:
        scenario["order_delay_ticks"] = dict(order_delay_ticks)
    return scenario, ruleset

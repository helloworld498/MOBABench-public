"""Maps, opening assignments, start modes and the evaluator-only assignment log."""
import json
from pathlib import Path

import pytest
from matchkit import give, place, quiet, step, tiny_match, walk_json

from mobabench.match import build_match, load_map, opening_assignments
from mobabench.match.maps import SPECS, build_map
from mobabench.match.setup import _grid, match_ruleset
from mobabench.sim import Sim
from mobabench.sim.ruleset import default_config_dir

MAPS = sorted(SPECS)


@pytest.mark.parametrize("name", MAPS)
def test_saved_map_is_the_builder_output_and_mirror_symmetric(name):
    built = build_map(name)
    saved = json.loads((Path(default_config_dir()) / "maps" / (name + ".json")).read_text())
    assert saved == built
    w = built["w"]
    assert w % 2 == 1 and all(len(r) == w for r in built["rows"])
    assert all(r == r[::-1] for r in built["rows"])
    mir = lambda c: [w - 1 - c[0], c[1]]
    for ln in built["lanes"]:
        assert [mir(c) for c in ln["path"]][::-1] == ln["path"]
    for key in ("spawns", "camps"):
        assert [mir(c) for c in built[key]["west"]] == built[key]["east"]
    assert mir(built["cores"]["west"]) == built["cores"]["east"]
    assert [dict(t, pos=mir(t["pos"])) for t in built["towers"]["west"]] == built["towers"]["east"]
    assert built["warden"][0] == w // 2
    assert len(built["camps"]["west"]) >= 2


@pytest.mark.parametrize("name", MAPS)
def test_everything_on_the_map_is_connected_floor(name):
    m = load_map(name)
    grid = _grid(m, match_ruleset())
    start = tuple(m["spawns"]["west"][0])
    cells = [c for ln in m["lanes"] for c in ln["path"]]
    cells += m["spawns"]["west"] + m["spawns"]["east"] + m["camps"]["west"] + m["camps"]["east"]
    cells.append(m["warden"])
    for c in cells:
        assert grid.walkable(tuple(c)) and grid.connected(start, tuple(c)), c
    for side in ("west", "east"):
        x0, y0, x1, y1 = m["bases"][side]["rect"]
        assert all(x0 <= c[0] <= x1 and y0 <= c[1] <= y1 for c in m["spawns"][side])


@pytest.mark.parametrize("name", MAPS)
def test_opening_assignments_are_reachable_distinct_comparable_and_mirrored(name):
    m = load_map(name)
    rs = match_ruleset()
    grid = _grid(m, rs)
    n = m["team_size"]
    a = opening_assignments(m, rs, n)
    assert len(a["west"]) == n == len({tuple(c) for c in a["west"]})
    start = tuple(m["spawns"]["west"][0])
    for c in a["west"]:
        assert grid.walkable(tuple(c)) and grid.connected(start, tuple(c))
        assert c[0] < m["w"] // 2                       # own side of the map
    assert a["east"] == [[m["w"] - 1 - c[0], c[1]] for c in a["west"]]
    assert a["report"]["travel_spread_pct"] <= 25
    counts = list(a["report"]["lane_counts"].values())
    assert sorted(counts) == ([1, 2] if n == 3 else [1, 2, 2])


def test_heavy_lane_parameter_counterbalances_the_two_lane_split():
    m = load_map("splitfork")
    rs = match_ruleset()
    north = opening_assignments(m, rs, 3, "north")["report"]["lane_counts"]
    south = opening_assignments(m, rs, 3, "south")["report"]["lane_counts"]
    assert north == {"north": 2, "south": 1} and south == {"north": 1, "south": 2}
    assert opening_assignments(m, rs, 3)["report"]["lane_counts"] == north
    five = opening_assignments(load_map("threereach"), rs, 5)["report"]["lane_counts"]
    assert five == {"top": 2, "mid": 1, "bot": 2}


def test_start_modes_place_heroes_and_keep_resources_identical():
    views = {}
    for mode in ("base", "assigned"):
        sc, rs = build_match("splitfork", start_mode=mode)
        sim = Sim(sc, rs)
        for spec in sc["units"]:
            if spec["kind"] != "hero":
                continue
            want = spec["spawn"] if mode == "base" else spec["assignment"]
            assert list(sim.units[spec["id"]].pos) == want
        views[mode] = {uid: {k: v for k, v in sim.observe(uid)["you"].items()
                             if k in ("hp", "max_hp", "gold", "level", "xp", "items", "wards",
                                      "cd", "damage_pct", "speed_mc")}
                       for uid in sim.hero_ids}
    assert views["base"] == views["assigned"]
    golds = {v["gold"] for v in views["base"].values()}
    assert len(golds) == 1                               # everyone starts with the same gold


def test_assignments_are_coordinates_only_and_private_to_the_team():
    sc, rs = build_match("threereach")
    sim = Sim(sc, rs)
    own = {u["id"]: u["assignment"] for u in sc["units"] if u["kind"] == "hero"}
    for uid in ("w3", "e1"):
        static = sim.static_for(uid)
        team = static["your_team"]
        mates = sorted(u for u in own if sim.units[u].team == team)
        assert sorted(static["opening_assignments"]) == mates
        assert all(static["opening_assignments"][u] == own[u] for u in mates)
        flat = json.dumps(static)
        assert "assignment_report" not in flat and "lane_counts" not in flat
        assert "start_mode" not in flat and '"meta"' not in flat
        text = static["rules_text"].lower() + " " + static["objective_text"].lower()
        for word in (" role", "jungler", "support player", "stay in", "your lane",
                     "assigned lane", "must hold", "penalt"):
            assert word not in text, word
        obs = sim.observe(uid)
        assert "assignment" not in json.dumps(obs)


def test_assignment_log_is_recorded_for_the_evaluator_only():
    sim, sc, _ = tiny_match(over=quiet())
    cell = tuple(sim.units["w1"].assignment)
    give(sim, "w1", {"kind": "move", "path": [list(cell)]})
    for _ in range(80):
        step(sim)
        if sim.units["w1"].pos == cell:
            break
    reached = sim.tick
    step(sim, 5)
    give(sim, "w1", {"kind": "move", "path": [[20, 8]]})
    step(sim, 120)
    log = sim.replay()["match_log"]["assignments"]["w1"]
    assert log["cell"] == list(cell)
    assert log["reached_tick"] is not None and log["reached_tick"] <= reached
    assert log["left_tick"] > log["reached_tick"]
    assert max(abs(log["left_pos"][0] - cell[0]), abs(log["left_pos"][1] - cell[1])) > 3
    assert log["went"] == [20, 8]
    never = sim.replay()["match_log"]["assignments"]["e1"]
    assert never["reached_tick"] is None and never["left_tick"] is None
    assert sim.replay()["match_log"]["track"]["w1"][0][0] == 50
    for uid in sim.hero_ids:                             # nothing of it reaches a player
        flat = json.dumps([sim.observe(uid), sim.static_for(uid), sim.team_frame("west")])
        assert "reached_tick" not in flat and "match_log" not in flat and "track" not in flat

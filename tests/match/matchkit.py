"""Helpers for match tests: a tiny mirrored map, fast timers, order shortcuts."""
import copy
import json
from pathlib import Path

from mobabench.match import build_match
from mobabench.sim import Sim
from mobabench.sim.ruleset import default_config_dir

W, H = 31, 11


def tiny_map() -> dict:
    """31x11 open field, one lane along row 5, two pillars, mirrored in x."""
    rows = []
    for y in range(H):
        row = ""
        for x in range(W):
            wall = x in (0, W - 1) or y in (0, H - 1) or (x in (12, 18) and y in (2, 3))
            row += "#" if wall else "."
        rows.append(row)
    mir = lambda c: [W - 1 - c[0], c[1]]
    west = {"core": [2, 5], "spawns": [[4, 4], [4, 6]], "tower": [9, 3], "camp": [8, 8]}
    return {
        "name": "tiny", "w": W, "h": H, "team_size": 2, "rows": rows,
        "lanes": [{"id": "mid", "path": [[5, 5], [15, 5], [25, 5]]}],
        "bases": {"west": {"rect": [1, 3, 4, 7]}, "east": {"rect": [26, 3, 29, 7]}},
        "cores": {"west": west["core"], "east": mir(west["core"])},
        "spawns": {"west": west["spawns"], "east": [mir(c) for c in west["spawns"]]},
        "towers": {"west": [{"lane": "mid", "rank": 1, "pos": west["tower"]}],
                   "east": [{"lane": "mid", "rank": 1, "pos": mir(west["tower"])}]},
        "camps": {"west": [west["camp"]], "east": [mir(west["camp"])]},
        "warden": [15, 8],
    }


FAST = {
    "decision_interval_ticks": 1,
    "time_cap_ticks": {"2v2": 400},
    "waves": {"first_tick": 5, "interval_ticks": 60, "stagger_ticks": 4},
    "boss": {"first_spawn_tick": 30, "respawn_ticks": 80},
    "camps": {"respawn_ticks": 50},
    "recall": {"channel_ticks": 10},
    "respawn": {"base_ticks": 20, "per_minute_ticks": 10},
    "wards": {"ticks": 30},
}


def merged_cfg(over=None) -> dict:
    cfg = json.loads((Path(default_config_dir()) / "match.json").read_text(encoding="utf-8"))
    for src in (FAST, over or {}):
        for k, v in src.items():
            if isinstance(v, dict) and isinstance(cfg.get(k), dict):
                cfg[k].update(copy.deepcopy(v))
            else:
                cfg[k] = copy.deepcopy(v)
    return cfg


def tiny_match(heroes=None, over=None, **kw):
    """(sim, scenario, ruleset) on the tiny map with fast timers and 1-tick windows."""
    heroes = heroes or {"west": ["anvil", "quill"], "east": ["anvil", "quill"]}
    sc, rs = build_match(game_map=tiny_map(), heroes=heroes, match_cfg=merged_cfg(over), **kw)
    return Sim(sc, rs), sc, rs


def quiet(over=None) -> dict:
    """Timer overrides that keep waves and neutral units out of a test."""
    out = {"waves": {"first_tick": 10 ** 6}, "boss": {"first_spawn_tick": 10 ** 6}}
    for k, v in (over or {}).items():
        out.setdefault(k, {}).update(v) if isinstance(v, dict) else out.__setitem__(k, v)
    return out


def place(sim, uid, cell) -> None:
    u = sim.units[uid]
    u.pos = (cell[0], cell[1])
    u.route = None
    u.route_goal = None


def give(sim, uid, *orders):
    return sim.submit(uid, {"orders": [dict(o) for o in orders]})


def step(sim, ticks=1) -> None:
    for _ in range(ticks):
        if sim.done:
            return
        sim.step_tick()


def run_until(sim, cond, limit=400) -> bool:
    for _ in range(limit):
        if cond(sim):
            return True
        if sim.done:
            break
        sim.step_tick()
    return cond(sim)


def events(sim, etype, **match):
    return [ev for ev, _, _ in sim.events if ev["type"] == etype
            and all(ev.get(k) == v for k, v in match.items())]


def add_minion(sim, uid, team, cell, kit="minion_melee"):
    return sim.match._add_unit(sim, uid, team, kit, "minion", tuple(cell),
                               {"lane": 0, "wp": 1, "died": None})


def check_invariants(sim) -> None:
    """Legal-state checks that must hold after every tick of a match."""
    seen = {}
    for uid in sim.order_ids:
        u = sim.units[uid]
        if not u.alive:
            continue
        assert sim.grid.inside(u.pos), uid
        assert not sim.grid.wall[u.pos[1]][u.pos[0]], "%s stands in a wall" % uid
        if u.kind not in ("tower", "core", "inhibitor"):
            assert sim.grid.walkable(u.pos), "%s on a solid cell" % uid
        assert u.pos not in seen, "%s and %s share %r" % (uid, seen.get(u.pos), u.pos)
        seen[u.pos] = uid
        assert u.hp > 0, uid
        if u.kind == "hero":
            assert u.m["gold"] >= 0 and u.m["wards"] >= 0 and u.m["level"] >= 1, uid


def walk_json(obj, path=""):
    if isinstance(obj, dict):
        for k, v in obj.items():
            yield path + "/" + str(k), k
            yield from walk_json(v, path + "/" + str(k))
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            yield from walk_json(v, path + "/%d" % i)
    else:
        yield path, obj

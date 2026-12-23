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
VERSIONS = {"m0": "match.json", "m1": "match.m1.json", "m2": "match.m2.json",
            "m3": "match.m3.json", "m3.1": "match.m3_1.json",
            "m3.2": "match.m3_2.json", "m4": "match.m4.json", "m5": "match.m5.json",
            "m5.1": "match.m5_1.json", "m5.2": "match.m5_2.json"}            # match rules by version
CURRENT = "m5.2"
LAYERED_MAP = "bastion75"          # the 5v5 map with room for every layer of defences; bastion65 and 85 are for comparison
# m1 is the first experimental environment. Its rules, kits and items are frozen: a changed number
# changes this hash. New balance work belongs in a new version. m2 is the
# baseline of m3; its hash and a recorded match are pinned in tests/match/test_m3.py, and so are those of m3,
# the baseline of m3.1, of m3.1, the baseline of m3.2 (test_m3_2.py), of m3.2, the baseline of m4 (test_m4.py), of m4, the baseline of m5
# (test_m5.py), of m5, the baseline of m5.1 (test_m5_1.py), and of m5.1, the baseline of m5.2 (test_m5_2.py).
FROZEN = {"m1": "358934926a45752085fc34c0adbf7b70af05a4cfe51f1b1febfa6d5ac249e2d8"}


def _read(name: str, config_dir=None) -> dict:
    d = Path(config_dir) if config_dir is not None else default_config_dir()
    return json.loads((d / name).read_text(encoding="utf-8"))


def load_map(name: str, config_dir=None) -> dict:
    return _read("maps/%s.json" % name, config_dir)


def match_config(version=None, config_dir=None) -> dict:
    """The match numbers of one version. A version may extend another and lists only its changes."""
    version = version or CURRENT
    if version not in VERSIONS:
        raise ValueError("unknown match rules %r (known: %s)" % (version, ", ".join(VERSIONS)))
    cfg = _read(VERSIONS[version], config_dir)
    base = cfg.pop("extends", None)
    if isinstance(cfg.get("objectives"), str):
        cfg["objectives"] = _read(cfg["objectives"], config_dir)
    if isinstance(cfg.get("wilds"), str):
        cfg["wilds"] = _read(cfg["wilds"], config_dir)
    return cfg if base is None else {**match_config(base, config_dir), **cfg}


def five_map(version=None) -> str:
    """The 5v5 map a version is played on by default."""
    return LAYERED_MAP if "defences" in match_config(version) else "threereach"


def assert_frozen(ruleset: dict) -> None:
    """Refuse to run an experiment on a version whose rules differ from the frozen ones."""
    version = ruleset["rules"]["match"].get("version")
    if version in FROZEN and ruleset["hash"] != FROZEN[version]:
        raise ValueError("rules %s are frozen, but this ruleset differs from them" % version)


def match_ruleset(config_dir=None, match_cfg=None, version=None) -> dict:
    """Tactical rules and kits + match kits, match numbers and items."""
    rules = _read("rules.json", config_dir)
    kits = {k["id"]: k for k in _read("kits.json", config_dir)["kits"]}
    cfg = copy.deepcopy(match_cfg) if match_cfg is not None else match_config(version, config_dir)
    for kid, over in (cfg.pop("kit_overrides", None) or {}).items():
        for aid, fields in over.get("abilities", {}).items():
            for ab in kits[kid]["abilities"]:
                if ab["id"] == aid:
                    ab.update(fields)
    for kit in cfg.pop("kits", []):
        kits[kit["id"]] = kit
    for kit in _read(cfg.pop("defence_kits"), config_dir)["kits"] if "defence_kits" in cfg else ():
        kits[kit["id"]] = kit
    if "objectives" in cfg:
        kits.update({kit["id"]: kit for kit in (cfg["objectives"].pop("kits", None) or [])})
    if "wilds" in cfg:
        kits.update({kit["id"]: kit for kit in (cfg["wilds"].pop("kits", None) or [])})
    on = cfg.get("mechanics") or {}
    tower_range = cfg.pop("tower_range", None)
    if tower_range is not None:         # every tower, and the distance at which it defends allied heroes
        for kit in kits.values():
            if kit.get("shape") == "tower":
                for ab in kit["abilities"]:
                    ab["range"] = tower_range
        on["tower_aggression"]["protect_range"] = tower_range
    tower_changes = cfg.pop("tower_changes", None)
    if tower_changes is not None:       # other durability and damage growth, and no other number
        if "tower_growth" in on:        # a study may have switched it off
            on["tower_growth"]["damage"] = tower_changes["growth_damage"]
        for kid, over in tower_changes["kits"].items():
            kits[kid].update(over)
    more_items = cfg.pop("more_items", [])
    parts, shop_items = cfg.pop("hero_parts", None), cfg.pop("shop_items", None)
    if parts is not None:
        _add_parts(kits, _read(parts, config_dir), on)
    ranked = cfg.pop("ranked_heroes", None)
    if ranked is not None:              # these heroes and no others
        for kit in _read("kits.json", config_dir)["kits"]:
            del kits[kit["id"]]
        kits.update({kit["id"]: kit for kit in _read(ranked, config_dir)["kits"]})
    rules["match"] = cfg
    rules["items"] = _read(shop_items if shop_items and on.get("shop") else "items.json", config_dir)
    rules["items"]["items"] += more_items
    return make_ruleset(rules, kits)


def _add_parts(kits, parts, on) -> None:
    """Extend kits with the numbers of every mechanic that is on, and of no other. An entry under
    `abilities` belongs to the number (damage, heal or shield) of that ability, one under
    `ability_fields` to the ability itself."""
    for name, part in parts.items():
        if not on.get(name) or not isinstance(part, dict):
            continue
        for kit in part.get("add_kits", []):
            kits[kit["id"]] = kit
        for kid, extra in part.get("kits", {}).items():
            kit = kits[kid]
            kit.update({k: v for k, v in extra.items() if k not in ("abilities", "costs", "ability_fields")})
            for ab in kit["abilities"]:
                if ab["id"] in extra.get("costs", {}):
                    ab["mana"] = extra["costs"][ab["id"]]
                ab.update(extra.get("ability_fields", {}).get(ab["id"], {}))
                for e in ab["effects"]:
                    if "amount" in e or "damage" in e:
                        e.update(extra.get("abilities", {}).get(ab["id"], {}))


def _grid(game_map, ruleset):
    solid = [tuple(t["pos"]) for side in game_map["towers"].values() for t in side]
    solid += [tuple(c) for c in game_map["cores"].values()]
    solid += [tuple(c) for c in (game_map.get("inhibitors") or {}).values()]
    solid += [tuple(c) for side in (game_map.get("core_towers") or {}).values() for c in side]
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
    elif len(lanes) == 3 and n == 4:        # beside a strider
        counts = [1, 1, 2]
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
    return {"west": west, "east": east, "lanes": [i for i, k in zip(ids, counts) for _ in range(k)],
            "report": {"lane_counts": dict(zip(ids, counts)), "travel_ticks": ticks,
                       "travel_spread_pct": spread}}


def _structures(game_map, team, cfg) -> tuple:
    """(unit specs, guards) of one team. A tower is guarded by the tower in front of it, the core by the
    towers of any one lane. With `defences` in the rules and a place for an inhibitor on the map, every tier
    has its own kit and the core lies behind any base tower, the inhibitor and two core towers:

        defences: {"tiers": tiers that stand, from the outside in; "tower_kits": {tier: kit};
                   "core_towers", "inhibitor": kit or null for none; "core": kit}
    """
    p, d = team[0], cfg.get("defences") if game_map.get("inhibitors") else None
    units, guards, by_lane = [], {}, {}
    for t in sorted(game_map["towers"][team], key=lambda t: (t["lane"], t["rank"])):
        tier = {} if d is None else {"tier": ("outer", "inner", "base")[t["rank"] - 1]}
        if d is not None and tier["tier"] not in d["tiers"]:
            continue
        tid = "%st_%s_%d" % (p, t["lane"], t["rank"])
        if by_lane.get(t["lane"]):
            guards[tid] = [[by_lane[t["lane"]][-1]]]      # guarded by the tower in front
        by_lane.setdefault(t["lane"], []).append(tid)
        units.append({"id": tid, "team": team, "kit": cfg["towers"]["kit"] if d is None
                      else d["tower_kits"][tier["tier"]], "kind": "tower",
                      "pos": list(t["pos"]), "lane": t["lane"], **tier})
    core = "%s_core" % p
    guards[core] = [list(v) for v in by_lane.values()]
    if d is not None:
        lanes = [[v[-1]] for v in by_lane.values()]       # the last tower of any one lane
        inside = []                                       # what every structure further in depends on
        if d["inhibitor"]:
            inside = ["%s_inhibitor" % p]
            guards[inside[0]] = lanes
            units.append({"id": inside[0], "team": team, "kit": d["inhibitor"], "kind": "inhibitor",
                          "pos": list(game_map["inhibitors"][team])})
        if d["core_towers"]:
            ids = ["%st_core_%d" % (p, i + 1) for i in range(len(game_map["core_towers"][team]))]
            for tid, pos in zip(ids, game_map["core_towers"][team]):
                guards[tid] = [list(inside)] if inside else copy.deepcopy(lanes)
                units.append({"id": tid, "team": team, "kit": d["core_towers"], "kind": "tower",
                              "pos": list(pos), "tier": "core"})
            inside = inside + ids
        guards[core] = [inside] if inside else lanes
    units.append({"id": core, "team": team, "kit": cfg["cores"]["kit"] if d is None else d["core"],
                  "kind": "core", "pos": list(game_map["cores"][team])})
    return units, guards


def _objective_sites(game_map, cfg) -> list:
    """Sites of the neutral objectives (sim/neutrals.py), on maps that have places for them. The sovereign
    appears where the convergence was."""
    on = {k: v for k, v in (cfg.get("objectives") or {}).items() if v}
    if not on or "convergence" not in game_map:
        return []
    places = [("convergence", "convergence", game_map["convergence"]),
              ("sovereign", "sovereign", game_map["convergence"]), ("warden", "warden", game_map["warden"])]
    out = [{"id": i, "pos": list(pos), "kit": on[i]["kits"][0], "boss": True, "type": kind}
           for i, kind, pos in places if i in on]
    return out + [{"id": "nest_%d" % (n + 1), "pos": list(pos), "kit": on["nests"]["kits"][0], "boss": True,
                   "type": "nest"} for n, pos in enumerate(game_map["nests"]) if "nests" in on]


def with_brush(game_map, cfg) -> dict:
    """The map as rules with `wilds` play it: its brush is grown. Other rules get the map as it is."""
    if not cfg.get("wilds") or "wilds" not in game_map:
        return game_map
    rows = [list(r) for r in game_map["rows"]]
    for x0, y0, x1, y1 in game_map["wilds"]["brush"]:
        for y in range(y0, y1 + 1):
            rows[y][x0:x1 + 1] = "~" * (x1 + 1 - x0)
    return {**game_map, "rows": ["".join(r) for r in rows]}


def _camps(game_map, cfg) -> list:
    """The camps of both sides; with `wilds` each has a kind, and the map may have river camps."""
    wild = cfg.get("wilds")
    kinds = [k for k in wild["camps"] if k != "skitter"] if wild else []
    kinds = game_map.get("wilds", {}).get("camps", kinds)
    out = []
    for team in ("west", "east"):
        for i, c in enumerate(game_map["camps"][team]):
            out.append({"id": "n%s%d" % (team[0], i + 1), "pos": list(c), "kit": "camp"})
            if wild:
                kind = kinds[i % len(kinds)]
                out[-1].update(camp=kind, kit=wild["camps"][kind]["units"][0])
    for i, c in enumerate(game_map.get("wilds", {}).get("river", []) if wild else []):
        out.append({"id": "river%d" % (i + 1), "pos": list(c["pos"]), "kit": wild["camps"]["skitter"]["units"][0],
                    "camp": "skitter", "patrol": copy.deepcopy(c["patrol"])})
    return out


def _assign(game_map, ruleset, n, heavy_lane) -> tuple:
    """(opening assignments, index of each team's strider or None). With `strider` in the rules and more heroes
    than lanes, the hero of that seat is assigned to the camps and the others are spread over the lanes."""
    role = ruleset["rules"]["match"].get("strider")
    if not role or n <= len(game_map["lanes"]) or not game_map["camps"]["west"]:
        return opening_assignments(game_map, ruleset, n, heavy_lane), None
    seat = role["seat"] - 1
    if not 0 <= seat < n:
        raise ValueError("strider.seat must be from 1 to %d" % n)
    out = opening_assignments(game_map, ruleset, n - 1, heavy_lane)
    grid, start = _grid(game_map, ruleset), tuple(game_map["spawns"]["west"][0])
    travel = lambda c: grid.path_ticks(start, grid.path(start, c, 0), REFERENCE_SPEED)
    x, y = min((tuple(c) for c in game_map["camps"]["west"]), key=lambda c: (travel(c), c[1], c[0]))
    ring = [(x + dx, y + dy) for dx in (-2, 0, 2) for dy in (-2, 0, 2) if dx or dy]
    cell = min((c for c in ring if grid.walkable(c) and grid.connected(start, c) and grid.los(c, (x, y))
                and list(c) not in out["west"]), key=lambda c: (travel(c), c[1], c[0]))
    out["lanes"].insert(seat, None)
    out["west"].insert(seat, list(cell))
    out["east"].insert(seat, [game_map["w"] - 1 - cell[0], cell[1]])
    return out, seat


COMMUNICATION = ("silent", "open", "captain")


def message_senders(units, communication) -> dict:
    """Who may send messages under a communication condition.

    `communication` is one of COMMUNICATION for both teams, or {"west": ..., "east": ...}.
    silent: nobody. open: every hero. captain: one hero per team, the first one listed unless
    another is named ("captain:w2"). Receiving is never restricted.
    """
    spec = communication if isinstance(communication, dict) else {
        "west": communication, "east": communication}
    if set(spec) != {"west", "east"}:
        raise ValueError("communication needs a condition for west and east")
    out = {}
    for team, text in spec.items():
        ids = [u["id"] for u in units if u.get("kind") == "hero" and u["team"] == team]
        mode, _, captain = str(text).partition(":")
        if mode not in COMMUNICATION or (captain and (mode != "captain" or captain not in ids)):
            raise ValueError("unknown communication condition %r for %s" % (text, team))
        out[team] = {"silent": [], "open": ids, "captain": [captain or ids[0]]}[mode]
    return out


def line_ups(texts, map_name, version) -> dict | None:
    """--heroes west=anvil,dart,... east=...: the heroes of both teams; a team not named keeps the usual ones."""
    if not texts:
        return None
    n = load_map(map_name)["team_size"]
    out = {"west": list(DEFAULT_HEROES[n]), "east": list(DEFAULT_HEROES[n])}
    known = {k for k, v in build_match(map_name, version=version)[1]["kits"].items() if len(v["abilities"]) > 1}
    for text in texts:
        team, eq, names = text.partition("=")
        kits = names.split(",")
        if not eq or team not in out or len(kits) != n or not known.issuperset(kits):
            raise ValueError("--heroes takes west= or east= and %d of: %s" % (n, ", ".join(sorted(known))))
        out[team] = kits
    return out


def build_match(map_name="splitfork", heroes=None, heavy_lane=None, start_mode="base",
                order_delay_ticks=None, time_cap_ticks=None, config_dir=None,
                match_cfg=None, game_map=None, scenario_id=None, version=None,
                communication="open", farming=None, assign_lanes=False):
    """Return (scenario, ruleset) for a match on `map_name`.

    `heroes`: {"west": [kit ids], "east": [kit ids]} (default line-up otherwise).
    `start_mode`: "base" (heroes start on their spawn cells) or "assigned"
    (heroes start on their assigned cells; resources are identical either way).
    `communication`: who may send messages, see `message_senders` (default: every hero).
    `version`: match rules, one of VERSIONS (default CURRENT); `match_cfg` replaces them entirely.
    `farming`: "shared", "proximity" or "precision", for rules that have that mechanic.
    `assign_lanes`: tell every hero the lane it is assigned to (by its place in the line-up; both teams
    alike). Otherwise the choice of lanes is left to the players. Nothing enforces an assignment.
    """
    game_map = game_map or load_map(map_name, config_dir)
    if farming is not None:
        match_cfg = copy.deepcopy(match_cfg) if match_cfg is not None \
            else match_config(version, config_dir)
        if "farming" not in (match_cfg.get("mechanics") or {}):
            raise ValueError("rules %s have no farming modes" % match_cfg.get("version"))
        match_cfg["mechanics"]["farming"] = {"mode": farming}
    ruleset = match_ruleset(config_dir, match_cfg, version)
    cfg = ruleset["rules"]["match"]
    game_map = with_brush(game_map, cfg)
    n = game_map["team_size"]
    heroes = heroes or {"west": DEFAULT_HEROES[n], "east": DEFAULT_HEROES[n]}
    if start_mode not in ("base", "assigned"):
        raise ValueError("start_mode must be 'base' or 'assigned'")
    assign, strider = _assign(game_map, ruleset, n, heavy_lane)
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
        built, protects = _structures(game_map, team, cfg)
        units += built
        guards.update(protects)
    camps = _camps(game_map, cfg)
    sites = _objective_sites(game_map, cfg)
    if sites:
        camps += sites
    elif game_map.get("warden"):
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
    if strider is not None:
        scenario["match"]["striders"] = {t: "%s%d" % (t[0], strider + 1) for t in ("west", "east")}
    if assign_lanes:                  # left out otherwise: the scenario is then unchanged
        scenario["match"]["lane_of"] = {"%s%d" % (t[0], i + 1): lane for t in ("west", "east")
                                        for i, lane in enumerate(assign["lanes"]) if lane}
    if order_delay_ticks:
        scenario["order_delay_ticks"] = dict(order_delay_ticks)
    if communication != "open":       # left out when open: the scenario is then unchanged
        scenario["message_senders"] = message_senders(units, communication)
    return scenario, ruleset

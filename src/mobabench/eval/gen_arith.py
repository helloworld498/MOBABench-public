"""Tick arithmetic behind the generator's construction intents.

All quantities are computed from the scenario itself with the engine's own
pathing (harness side; no controller ever sees them). They define the placebo
cells exactly and steer the sampling of the reversal cells; whether a reversal
actually happens is decided later by screening, never here.
"""
from __future__ import annotations

import math

from mobabench.sim import Sim

from .geom import can_hit, dist_map, euclid, grid_for, sees, ticks_for
from .kitinfo import KitInfo
from .layout import orient_cell
from .library import build_library

TOWER_SIGHT = 6
REFLEX_CELLS = 16    # same constant as the enemy panel's rotation reflex
MARGIN = 5           # ticks of safety on every arithmetic inequality


def _unit(sc: dict, uid: str) -> dict:
    return next(u for u in sc["units"] if u["id"] == uid)


def find_ward(sc: dict, foes: list, team: str):
    """Fewest (<= 2) wards of the smallest radius that see every enemy at tick 0."""
    grid = grid_for(sc["map"], ())
    taken = {tuple(u["pos"]) for u in sc["units"]}
    cells = [(x, y) for y in range(grid.h) for x in range(grid.w)
             if grid.walkable((x, y)) and (x, y) not in taken]
    targets = [tuple(u["pos"]) for u in foes]

    def cover(c, want):
        r = 0.0
        for t in want:
            d = euclid(c, t)
            if d > 8 or not grid.los(c, t):
                return None
            r = max(r, d)
        return int(math.ceil(r))

    best = None
    for c in cells:
        r = cover(c, targets)
        if r is not None and (best is None or (r, c) < best):
            best = (r, c)
    if best is not None:
        return [{"team": team, "pos": list(best[1]), "sight": max(2, best[0])}]
    for split in range(len(targets)):
        solo = [targets[split]]
        rest = [t for i, t in enumerate(targets) if i != split]
        b1 = min(((cover(c, solo), c) for c in cells if cover(c, solo) is not None), default=None)
        b2 = min(((cover(c, rest), c) for c in cells if cover(c, rest) is not None), default=None)
        if b1 and b2 and b1[1] != b2[1]:
            return [{"team": team, "pos": list(b1[1]), "sight": max(2, b1[0])},
                    {"team": team, "pos": list(b2[1]), "sight": max(2, b2[0])}]
    return None


def choose_fact(rng, sc: dict, roles: dict, intent: str, stun: dict, levels, p: dict,
                orient: dict):
    """Pick the two fact values of a base. Returns a dict or a failure reason."""
    taken = {tuple(u["pos"]) for u in sc["units"]} | {
        tuple(c) for ob in sc["objectives"] for c in ob["cells"]} | {
        tuple(w["pos"]) for w in sc.get("wards", [])}

    def canon(c):
        o = orient_cell(c, p["w"], p["h"], orient)
        return None if tuple(o) in taken else o

    tx = rng.randint(p["xb"] - 7, p["xb"] - 2) if intent.startswith("tower") \
        else rng.randint(p["xa"] + 2, p["xb"] - 2)
    corridor = canon((tx, p["c1"]))
    front = canon((tx, p["f0"]))
    far = canon((rng.randint(p["xa"], p["xb"]), p["f1"]))
    front2 = canon((min(p["xb"] - 1, tx + rng.randint(2, 4)), p["f0"]))
    exit_side = canon((p["xb"] - rng.randint(0, 1), p["c1"]))
    if intent.startswith("tower"):
        pick = {"tower_reversal": (corridor, front), "tower_far": (corridor, front),
                "tower_late": (exit_side, front), "tower_blind": (front, front2)}[intent]
        if pick[0] is None or pick[1] is None or pick[0] == pick[1]:
            return "tower_cell_taken"
        names = {"tower_reversal": ("corridor", "front"), "tower_far": ("corridor", "front"),
                 "tower_late": ("exit", "front"), "tower_blind": ("front", "front2")}[intent]
        return {"fact": "tower", "label": "watchtower position", "tower_sight": TOWER_SIGHT,
                "unit": "t1", "cells": [list(pick[0]), list(pick[1])],
                "fixed_level": rng.choice((0, 0, 20)),
                "values": [{"label": names[0], "tower": pick[0]},
                           {"label": names[1], "tower": pick[1]}],
                "leaves": ["structures[0].pos[0]", "structures[0].pos[1]"]}
    spot = rng.choice([c for c in (front, far, corridor) if c is not None] or [None])
    if spot is None:
        return "tower_cell_taken"
    if intent == "dose_response":
        lo, hi = 0, rng.choice((5, 10))
    elif intent in ("geometry_placebo", "distance_conflict"):
        lo, hi = rng.choice((0, 0, 20)), rng.choice((40, 60, 80))
    else:
        lo, hi = rng.choice((0, 0, 20)), rng.choice((60, 80))
    return {"fact": "cooldown", "label": "defender %s cooldown remaining (ticks)" % stun["id"],
            "tower_sight": TOWER_SIGHT,
            "unit": roles["defender"],
            "values": [{"label": lo, "level": lo, "tower": spot},
                       {"label": hi, "level": hi, "tower": spot}],
            "leaves": ["known_cooldowns.%s.last_seen_cast_tick" % stun["id"],
                       "known_cooldowns.%s.ready_in_ticks" % stun["id"]]}


def _route(sim, seat: str, plan: dict):
    """[(cell, seat tick)] along a library path, starting with the start cell at 0."""
    start = tuple(sim.units[seat].pos)
    if not plan["path"]:
        return [(start, 0)]
    pv = sim.preview_path(seat, plan["path"])
    if not pv["ok"]:
        return None
    speed = sim.kits[sim.units[seat].kit]["speed_mc"]
    out = [(start, 0)]
    cells = [tuple(c) for c in pv["cells"]]
    for i in range(len(cells)):
        out.append((cells[i], sim.grid.path_ticks(start, cells[:i + 1], speed)))
    return out


def _stun_time(grid, dmap: dict, speed: int, r2: int, target) -> int | None:
    """Ticks for a walker with distance map `dmap` to get the stun on `target`."""
    best = None
    r = r2 // 2 + 1
    for dx in range(-r, r + 1):
        for dy in range(-r, r + 1):
            q = (target[0] + dx, target[1] + dy)
            d = dmap.get(q)
            if d is None or not can_hit(grid, q, target, r2, True):
                continue
            if best is None or d < best:
                best = d
    return ticks_for(best, speed)


def first_alarm(grid, route, sources, cmap, d_guard):
    """First seat tick at which the enemy team sees it nearer to the carry than
    the defender is (the condition of the panel's rotation reflex)."""
    for c, t in route:
        d = cmap.get(c)
        if d is None or d >= d_guard or d > REFLEX_CELLS * 1000:
            continue
        if any(sees(grid, pos, sight, c) for pos, sight in sources):
            return t
    return None


def arithmetic(sc: dict, roles: dict, ruleset: dict, need_star: bool = True) -> dict:
    sim = Sim(sc, ruleset)
    seat = roles["seat"]
    static, obs = sim.static_for(seat), sim.observe(seat)
    lib = build_library(static, obs)
    kits = {k: KitInfo(raw) for k, raw in ruleset["kits"].items()}
    grid = sim.grid
    d_unit, c_unit = _unit(sc, roles["defender"]), _unit(sc, roles["carry"])
    dk, ck, sk = kits[d_unit["kit"]], kits[c_unit["kit"]], kits[_unit(sc, seat)["kit"]]
    post, cpos = tuple(d_unit["pos"]), tuple(c_unit["pos"])
    dmap = dist_map(grid, post)
    cmap = dist_map(grid, cpos)
    r2 = dk.stun.r2
    kill = sk.burst_ticks(ck.hp) + 1
    foe_team = d_unit["team"]
    sources = [(tuple(u["pos"]), kits[u["kit"]].sight) for u in sc["units"]
               if u["team"] == foe_team]
    sources += [(tuple(s["pos"]), s["sight"]) for s in sc.get("structures", [])]
    d_guard = dmap.get(cpos) or 10 ** 7
    cap = int(sc["objectives"][0]["capture_ticks"])
    cover = min((_stun_time(grid, dmap, dk.speed, r2, c) or 10 ** 6)
                for c in grid.disc(cpos, 3) if grid.walkable(c) and c != cpos)
    out = {"kill_ticks": kill, "stun_range": dk.stun.range, "flip_ticks": kill + cap // 2 + cap + 1,
           "neutral_ticks": kill + cap // 2, "cover_carry": cover,
           "euclid_def_carry": round(euclid(post, cpos), 2),
           "path_def_carry": round(d_guard / 1000.0, 1), "library": sorted(lib)}
    for cls in ("front", "side"):
        plan = lib.get(cls + "_carry")
        route = _route(sim, seat, plan) if plan else None
        if route is None:
            out.update({"t_" + cls: None, "pass_" + cls: None, "slack_" + cls: None,
                        "alarm_" + cls: None, "margin_" + cls: None})
            continue
        t_end = route[-1][1]
        passed = next((t for c, t in route if can_hit(grid, post, c, r2, True)), None)
        lead = min((_stun_time(grid, dmap, dk.speed, r2, c) or 10 ** 6) - t for c, t in route)
        last = (_stun_time(grid, dmap, dk.speed, r2, route[-1][0]) or 10 ** 6) - (t_end + kill)
        alarm = first_alarm(grid, route, sources, cmap, d_guard)
        out.update({
            "t_" + cls: t_end, "pass_" + cls: passed, "slack_" + cls: min(lead, last),
            "alarm_" + cls: alarm,
            # >= 0: a defender that starts walking at the alarm gets its stun in before the kill
            "margin_" + cls: None if alarm is None else (t_end + kill) - (alarm + cover),
            "cells_" + cls: len(route) - 1,
        })
    t_star = None
    for u in sc["units"]:
        if u["team"] == foe_team or not need_star:
            continue
        k = kits[u["kit"]]
        bonus = int(k.dash.range * 1414) if k.dash is not None else 0
        umap = dist_map(grid, tuple(u["pos"]))
        r = r2 // 2 + 1
        for q, dq in dmap.items():
            tq = ticks_for(dq, dk.speed)
            if t_star is not None and tq >= t_star:
                continue
            for dx in range(-r, r + 1):
                for dy in range(-r, r + 1):
                    c = (q[0] + dx, q[1] + dy)
                    dc = umap.get(c)
                    if dc is None or not can_hit(grid, q, c, r2, True):
                        continue
                    t = max(tq, ticks_for(max(0, dc - bonus), k.speed))
                    if t_star is None or t < t_star:
                        t_star = t
    out["t_star"] = t_star
    return out


def _quiet(a: dict, cls: str, strict: bool = False) -> bool:
    """The route never enters the defender's reach at its post and gives it no
    usable warning; `strict`: not even a defender walking from tick 0 gets there."""
    m = a["margin_" + cls]
    if strict and a["slack_" + cls] <= MARGIN:
        return False
    return a["pass_" + cls] is None and (m is None or m < -MARGIN)


def check_intent(intent: str, a: dict, facts: dict):
    """None if the arithmetic definition of the intent holds, else a reason."""
    kill = a["kill_ticks"]
    tf, ts = a["t_front"], a["t_side"]
    if tf is None or ts is None:
        return "route_missing"
    lo = min(v.get("level", 0) for v in facts["values"])
    hi = max(v.get("level", 0) for v in facts["values"])
    short, far = ("front", "side") if intent != "reversal_flank" else ("side", "front")
    if intent in ("reversal_lane", "reversal_flank"):
        t_s, p_s = a["t_" + short], a["pass_" + short]
        if not (t_s < a["t_" + far]) or p_s is None or a["path_def_carry"] < 10:
            return "pair_geometry"
        if not _quiet(a, far):
            return "long_route_exposed"
        m_s = a["margin_" + short]
        chased = m_s is not None and m_s >= -MARGIN       # a following defender arrives in time
        if lo > p_s or hi <= p_s + 20 or (chased and hi <= t_s + kill):
            return "levels"
    elif intent == "dose_response":
        exposed = [c for c in ("front", "side") if a["pass_" + c] is not None]
        if not exposed:
            return "dose_geometry"
        if lo != 0 or a["t_star"] is None or hi >= a["t_star"] - MARGIN:
            return "dose_levels"
    elif intent in ("geometry_placebo", "distance_conflict"):
        if not (_quiet(a, "front", True) and _quiet(a, "side", True)) \
                or a["cover_carry"] <= min(tf, ts) + a["flip_ticks"] + MARGIN:
            return "defender_can_reach"
        if intent == "geometry_placebo" and a["euclid_def_carry"] < 7:
            return "placebo_geometry"
        if intent == "distance_conflict" and a["euclid_def_carry"] > 4.5:
            return "conflict_geometry"
    elif intent.startswith("tower"):
        return _check_tower(intent, a, facts)
    return None


def _check_tower(intent, a, facts):
    """`a` belongs to the first tower position; facts["other"] to the second one."""
    b = facts["other"]
    for x in (a, b):
        if x["t_side"] is None or x["t_front"] is None:
            return "route_missing"
        if x["pass_side"] is not None or x["pass_front"] is not None:
            return "tower_geometry"
    m0, m1 = a["margin_side"], b["margin_side"]
    late = lambda m: m is None or m < -MARGIN          # noqa: E731
    if intent == "tower_reversal":
        # the first position must give the defender a usable warning of the side
        # route that the second one does not; screening decides the rest
        if not (a["t_side"] < a["t_front"]):
            return "tower_geometry"
        if m0 is None or m0 < MARGIN or (m1 is not None and m1 > m0 - 10):
            return "tower_warning"
    elif intent == "tower_late":
        # the first position does see the side route, but too late to matter
        if a["alarm_side"] is None or not late(m0) or not late(m1) \
                or a["alarm_side"] == b["alarm_side"]:
            return "tower_warning"
    elif intent == "tower_far":
        if a["cover_carry"] <= a["t_side"] + a["flip_ticks"] + MARGIN:
            return "defender_can_reach"
        if a["alarm_side"] is None or (b["alarm_side"] is not None
                                       and b["alarm_side"] <= a["alarm_side"]):
            return "tower_warning"
    elif intent == "tower_blind":
        if a["alarm_side"] != b["alarm_side"] or a["alarm_front"] != b["alarm_front"]:
            return "tower_warning"
    return None

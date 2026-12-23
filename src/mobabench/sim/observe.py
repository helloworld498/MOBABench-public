"""The only module that builds controller-facing or viewer-facing data.

Player observations and team frames contain exactly what that team can know.
Scenario `id`, `meta`, seeds, opponent policies and any hidden state are never
read here. The spectator frame is for replays and must not reach a controller.
"""
from __future__ import annotations

import copy
import json

from . import ability_panel, kit_view, match_view
from .orders import locked, public_order
from .perception import true_seen_by
from .projectiles import visible_projectiles
from .ruleset import effective_stats


def _target_out(target):
    return list(target) if isinstance(target, tuple) else target


def _action(sim, u, viewer=None):
    """What the unit is doing. `viewer` is the enemy team looking at it, if any: the
    target is withheld when it is one of the unit's allies that the viewer cannot see."""
    wd, o = u.windup, u.order
    if o is not None and o["kind"] == "channel":
        ability, target, left = o["ability"], o["target"], max(0, o["done"] - sim.tick)
    elif wd is not None:
        ability, target, left = wd["ability"], wd["target"], max(0, wd["done"] - sim.tick)
    else:
        la = u.last_action
        if la is None or la["tick"] != sim.tick - 1 or not u.alive:
            return None
        ability, target, left = la["ability"], la["target"], 0
    if viewer is not None and isinstance(target, str) and target != u.id \
            and sim.units[target].team == u.team and target not in sim.visible[viewer]:
        target = None
    return {"ability": ability, "target": _target_out(target),
            "channel_left" if o is not None and o["kind"] == "channel" else "windup_left": left}


def _unit_common(sim, u) -> dict:
    tick = sim.tick
    out = {
        "id": u.id, "team": u.team, "kit": u.kit, "pos": list(u.pos),
        "hp": u.hp, "max_hp": effective_stats(u, sim.kits[u.kit], tick)["max_hp"],
        "shield": u.shield if u.shield_until > tick else 0,
        "alive": u.alive,
        "stun": max(0, u.stun_until - tick),
        "slow": u.slow_pct if u.slow_until > tick else 0,
    }
    if sim.match is not None and sim.match.hk is not None and u.kind == "hero":
        kit_view.status(sim, u, out)
    return out


def _unit_full(sim, u) -> dict:
    """Own-team view of a unit: everything, including cooldowns and its order."""
    tick = sim.tick
    out = _unit_common(sim, u)
    out["cd"] = {aid: max(0, u.ready[aid] - tick) for aid in sim.kits[u.kit]["ability_order"]}
    out["order"] = public_order(u)
    out["action"] = _action(sim, u)
    if u.m is not None:
        match_view.own(sim, u, out)
    return out


def known_cooldowns(sim, team, u) -> dict:
    """Cooldowns of an enemy as derived from casts `team` observed (never from state)."""
    tick = sim.tick
    kit = sim.kits[u.kit]
    seen = sim.known_casts[team].get(u.id, {})
    out = {}
    for aid in kit["ability_order"]:
        ab = kit["abilities"][aid]
        if ab["basic"]:
            continue
        if aid in seen:
            used = {} if sim.match is None or sim.match.hk is None else kit_view.cooldown(sim, team, u, ab)
            cooldown = used.pop("cooldown", ab["cooldown"])
            out[aid] = {"basis": "observed", "last_seen_cast_tick": seen[aid],
                        "ready_in_ticks": max(0, seen[aid] + cooldown - tick), **used}
        else:
            out[aid] = {"basis": "unknown"}
    return out


def _unit_enemy(sim, u, team) -> dict:
    out = _unit_common(sim, u)
    out["action"] = _action(sim, u, team)
    out["known_cooldowns"] = known_cooldowns(sim, team, u)
    if u.m is not None:
        match_view.enemy(sim, u, out)
    return out


def _remembered(sim, team) -> list:
    out = []
    for uid in sim.hero_ids:
        u = sim.units[uid]
        if u.team == team or uid in sim.visible[team]:
            continue
        mem = sim.memory[team].get(uid)
        entry = {
            "id": uid, "kit": u.kit,
            "last_seen_pos": None if mem is None else list(mem["pos"]),
            "last_seen_tick": None if mem is None else mem["tick"],
            "last_seen_hp": None if mem is None else mem["hp"],
            "known_cooldowns": known_cooldowns(sim, team, u),
        }
        if uid in sim.known_dead[team]:
            entry["known_dead"] = True
            entry["last_seen_hp"] = 0
        if u.m is not None:
            match_view.remembered(sim, team, uid, entry)
        out.append(entry)
    return out


def _radius(r2):
    return r2 // 2 if r2 % 2 == 0 else r2 / 2


def _fields(sim, team) -> list:
    tick = sim.tick
    grid = sim.grid
    out = []
    for f in sim.fields:
        if team is not None and f["team"] != team:
            mask = sim.vision[team]
            if not any(mask & grid.bit(c) for c in f["cells"]):
                continue
            if f["team"] == "neutral" and not sim.match.neutrals.shows(sim, team, f):
                continue
        out.append({"id": f["id"], "team": f["team"], "kind": f["kind"],
                    "ability": f["ability"], "center": list(f["center"]),
                    "radius": _radius(f["radius2"]),
                    "armed_in": max(0, f["armed"] - tick),
                    "ticks_left": max(0, f["expire"] - tick)})
        if "well" in f:
            out[-1].update(next_in=max(0, f["well"]["at"] - tick), pulses_left=f["well"]["left"])
    return out


def _wards(sim, team) -> list:
    tick = sim.tick
    out = []
    for w in sim.wards:
        if team is not None and w["team"] != team \
                and not sim.vision[team] & sim.grid.bit(w["pos"]):
            continue
        out.append({"id": w["id"], "team": w["team"], "pos": list(w["pos"]),
                    "sight": w["sight"],
                    "ticks_left": None if w["expire"] is None else max(0, w["expire"] - tick)})
    return out


def _structures(sim) -> list:
    # Structures are public: both teams always know their position and sight radius.
    out = [{"id": s["id"], "type": s["type"], "team": s["team"], "pos": list(s["pos"]),
            "sight": s["sight"]} for s in sim.structures]
    if sim.match is not None:
        out.extend(match_view.structures(sim))
    return out


def _objectives(sim) -> list:
    # Objective state is public to both teams at all times (stated in rules_text).
    return [{"id": o["id"], "type": o["type"], "owner": o["owner"],
             "progress": dict(o["progress"]), "capture_ticks": o["capture_ticks"],
             "cells": [list(c) for c in o["cells"]]} for o in sim.objectives]


def _events(sim, start, team, quiet=False) -> list:
    if team is None:
        return [copy.deepcopy(ev) for ev, _, spec in sim.events[start:] if spec]
    if quiet:       # match observations leave out chatter between non-hero units
        return json.loads(json.dumps([ev for ev, teams, _ in sim.events[start:]
                                      if team in teams and not match_view.is_noise(sim, ev)]))
    return [copy.deepcopy(ev) for ev, teams, _ in sim.events[start:] if team in teams]


def _order_syntax(sim, u) -> dict:
    kit = sim.kits[u.kit]
    here = list(u.pos)
    enemy = next((v for v in sim.hero_ids if sim.units[v].team != u.team), None)
    syn = {"move": {"kind": "move", "path": [here]}}
    if kit["basic"] is not None and enemy is not None:
        syn["attack"] = {"kind": "attack", "target": enemy}
    for aid in kit["ability_order"]:
        ab = kit["abilities"][aid]
        if ab["basic"]:
            continue
        mode = ab["target"]
        if mode == "enemy" and enemy is not None:
            syn.setdefault("cast_unit", {"kind": "cast", "ability": aid, "target": enemy})
        elif mode == "ally":
            syn.setdefault("cast_ally", {"kind": "cast", "ability": aid, "target": u.id})
        elif mode == "ground":
            syn.setdefault("cast_ground", {"kind": "cast", "ability": aid, "target": here})
        elif mode == "self":
            syn.setdefault("cast_self", {"kind": "cast", "ability": aid})
    syn["hold"] = {"kind": "hold"}
    return syn


def build_static(sim, unit_id: str) -> dict:
    u = sim.units[unit_id]
    sc = sim.scenario
    used = []
    for uid in sim.order_ids:
        if sim.units[uid].kit not in used:
            used.append(sim.units[uid].kit)
    listed = [s["id"] for s in sc.get("units", []) if sim.units[s["id"]].kind == "hero"]
    rosters = {t: [{"id": uid, "kit": sim.units[uid].kit} for uid in listed
                   if sim.units[uid].team == t] for t in sim.teams}
    out = {
        "your_unit": u.id,
        "your_team": u.team,
        "rules_text": sim.rules_text(),
        "kits": copy.deepcopy(kit_view.static_kits(sim, {k: sim.kits_raw[k] for k in used})),
        "map": {"w": sim.grid.w, "h": sim.grid.h, "rows": list(sim.grid.rows),
                "legend": {"#": "wall", ".": "floor", **({"~": "brush"} if sim.grid.covered else {})}},
        "rosters": rosters,
        "objective_text": sc.get("objective_text", ""),
        "opening_assignments": {
            uid: list(sim.units[uid].assignment) for uid in sim.order_ids
            if sim.units[uid].team == u.team and sim.units[uid].assignment is not None},
        "decision_interval_ticks": sim.interval,
        "ticks_per_second": sim.rules["ticks_per_second"],
        "max_orders_per_window": sim.rules["max_orders_per_window"],
        "max_waypoints": sim.rules["max_waypoints"],
        "message_max_chars": sim.rules["message_max_chars"],
        "order_syntax": _order_syntax(sim, u),
    }
    if sim.senders is not None:
        out["can_send_messages"] = sim.can_send(unit_id)
    if sim.delays:      # public handicap: ticks added to every order's delivery
        out["order_delay_ticks"] = {uid: sim.delays.get(uid, 0) for uid in sim.hero_ids}
    if sim.match is not None:
        match_view.static(sim, u, out)
    return out


def _trail(sim, team) -> dict:
    out = {}
    n = len(sim._trail)
    for i, (_, positions, seen) in enumerate(sim._trail):
        vis = seen[team]
        for uid, pos in positions.items():
            if sim.units[uid].team == team or uid in vis:
                out.setdefault(uid, [None] * n)[i] = list(pos)
    return out


def build_observation(sim, unit_id: str) -> dict:
    u = sim.units[unit_id]
    team = u.team
    tick = sim.tick
    units = sim.units
    kit = sim.kits[u.kit]
    hk = None if sim.match is None else sim.match.hk
    out = {
        "tick": tick,
        "time_s": tick / sim.rules["ticks_per_second"],
        "scenario": {"public_id": sim.scenario.get("public_id"),
                     "deadline_tick": sim.max_ticks},
        "you": _unit_full(sim, u),
        "allies": [_unit_full(sim, units[v]) for v in sim.hero_ids
                   if units[v].team == team and v != unit_id],
        "enemies_visible": [_unit_enemy(sim, units[v], team) for v in sim.hero_ids
                            if units[v].team != team and v in sim.visible[team]],
        "enemies_remembered": _remembered(sim, team),
        "projectiles": visible_projectiles(sim, team),
        "fields": _fields(sim, team),
        "wards": _wards(sim, team),
        "structures": _structures(sim),
        "objectives": _objectives(sim),
        "visible_cells": sim.grid.hex(sim.vision[team]),
        "trail": _trail(sim, team),
        "events": _events(sim, sim._ev_win_start, team, sim.match is not None),
        "messages": [dict(m) for m in sim.inbox
                     if m["from"] != unit_id and units[m["from"]].team == team],
        "feedback": copy.deepcopy(sim.feedback[unit_id]),
        "available": {aid: bool(u.alive and not locked(u, kit["abilities"][aid]) and u.ready[aid] <= tick and u.lock_until <= tick and (
            sim.match is None or sim.match.combat is None
            or sim.match.combat.affordable(u, kit["abilities"][aid])))
                      for aid in kit["ability_order"]} if hk is None else {
            aid: hk.available(sim, u, hk.ability(sim, u, kit["abilities"][aid])) for aid in kit["ability_order"]},
    }
    if sim.match is not None:
        match_view.observation(sim, u, out)
        if sim.match.cfg.get("ability_panel"):
            out["abilities_now"] = ability_panel.build(sim, u, out["you"])
    return out


def build_frame(sim, team) -> dict:
    """Spectator frame (`team` None) or one team's frame (only what it sees)."""
    units = sim.units
    out_units = []
    for uid in sim.order_ids:
        u = units[uid]
        hero = u.kind == "hero"
        if team is None:
            d = _unit_full(sim, u) if hero else match_view.other(sim, u, True)
            d["seen_by"] = true_seen_by(sim, u)
        elif u.team == team:
            d = _unit_full(sim, u) if hero else match_view.other(sim, u, True)
            d["seen_by"] = []   # a team is never told whether its own units are seen
        elif uid in sim.visible[team]:
            d = _unit_enemy(sim, u, team) if hero else match_view.other(sim, u, True)
            d["seen_by"] = [team]
        else:
            continue
        out_units.append(d)
    if team is None:
        vision = {t: sim.grid.hex(sim.vision[t]) for t in sim.teams}
    else:
        vision = {team: sim.grid.hex(sim.vision[team])}
    out = {
        "tick": sim.tick,
        "units": out_units,
        "remembered": [] if team is None else _remembered(sim, team),
        "projectiles": visible_projectiles(sim, team),
        "fields": _fields(sim, team),
        "wards": _wards(sim, team),
        "structures": _structures(sim),
        "objectives": _objectives(sim),
        "vision": vision,
        "events": _events(sim, sim._ev_tick_start, team),
    }
    if sim.match is not None:
        match_view.frame(sim, team, out)
    return out

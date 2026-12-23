"""Order parsing, validation and delivery. Same code path for every controller.

Rejection reasons are machine strings. An invalid order always degrades to
"hold"; it never raises and never picks a different action for the player.
"""
from __future__ import annotations

import json

from .grid import in_range

KINDS = ("move", "attack", "cast", "hold")
MATCH_KINDS = ("buy", "recall", "ward")     # legal only in match mode
SHOP_KINDS = ("sell", "use")                 # legal only with `mechanics.shop`
LEVEL = "level"                              # legal only with `mechanics.hero_kits`
INSTANT = ("buy", "ward", LEVEL) + SHOP_KINDS       # applied on delivery, standing order kept


def sanitize(action):
    """JSON round trip: plain data only, tuples become lists, no aliasing."""
    try:
        return json.loads(json.dumps(action)), True
    except (TypeError, ValueError):
        return {"unserializable": repr(action)[:200]}, False


def _is_int(v) -> bool:
    return isinstance(v, int) and not isinstance(v, bool)


def _is_cell(v) -> bool:
    return isinstance(v, list) and len(v) == 2 and _is_int(v[0]) and _is_int(v[1])


def normalize_order(sim, unit, raw):
    """Static checks. Returns (order, None) or (None, reason). No `at` in the result."""
    if not isinstance(raw, dict):
        return None, "bad_syntax"
    kind = raw.get("kind")
    if kind in MATCH_KINDS and sim.match is not None:
        return sim.match.normalize(sim, unit, raw)
    if kind in SHOP_KINDS and sim.match is not None and sim.match.shop:
        return sim.match.normalize(sim, unit, raw)
    hk = None if sim.match is None else sim.match.hk
    if kind == LEVEL and hk is not None:
        return hk.normalize_level(sim, unit, raw)
    if kind == "attack_once" and sim.match is not None and sim.match.mech.farming is not None:
        order, reason = normalize_order(sim, unit, {**raw, "kind": "attack"})
        return (None if order is None else {**order, "kind": kind}), reason
    if kind not in KINDS:
        return None, "bad_syntax"
    kit = sim.kits[unit.kit]
    grid = sim.grid
    if kind == "hold":
        return {"kind": "hold"}, None
    if kind == "move":
        path = raw.get("path")
        if not isinstance(path, list) or not path or not all(_is_cell(c) for c in path):
            return None, "bad_syntax"
        if len(path) > sim.rules["max_waypoints"]:
            return None, "too_many_waypoints"
        if not all(grid.inside(c) for c in path):
            return None, "out_of_bounds"
        return {"kind": "move", "path": [[c[0], c[1]] for c in path]}, None
    if kind == "attack":
        target = raw.get("target")
        if not isinstance(target, str):
            return None, "bad_syntax"
        if kit["basic"] is None:
            return None, "no_basic_attack"
        tgt = sim.units.get(target)
        if tgt is None:
            return None, "unknown_target"
        if tgt.team == unit.team:
            return None, "bad_target"
        return {"kind": "attack", "target": target}, None
    # cast
    aid = raw.get("ability")
    if not isinstance(aid, str):
        return None, "bad_syntax"
    ab = kit["abilities"].get(aid)
    if ab is None:
        return None, "unknown_ability"
    if not ab["implemented"]:
        return None, "not_implemented"
    target = raw.get("target")
    mode = ab["target"]
    if hk is not None and target is None and ab["return_ticks"]:
        return {"kind": "cast", "ability": aid}, None       # its second use, which has no target
    if mode == "self":
        if target is not None and target != unit.id:
            return None, "bad_target"
        return {"kind": "cast", "ability": aid}, None
    if mode == "ground":
        if not _is_cell(target):
            return None, "bad_target" if target is not None else "bad_syntax"
        if not grid.inside(target):
            return None, "out_of_bounds"
        return {"kind": "cast", "ability": aid, "target": [target[0], target[1]]}, None
    if not isinstance(target, str):
        return None, "bad_target" if target is not None else "bad_syntax"
    tgt = sim.units.get(target)
    if tgt is None:
        return None, "unknown_target"
    if (mode == "enemy") != (tgt.team != unit.team):
        return None, "bad_target"
    if hk is not None and hk.normalize_cast(sim, unit, ab, target):
        return None, "bad_target"
    return {"kind": "cast", "ability": aid, "target": target}, None


def parse_action(sim, unit, action):
    """Turn a raw action into queue entries. Returns (entries, message, notes).

    Each entry: {"at", "order" (normalized or None), "raw", "reason" (or None)}.
    """
    notes = []
    if not isinstance(action, dict):
        return [_reject(0, action, "bad_syntax")], None, notes
    message = action.get("message")
    if message is not None:
        if not isinstance(message, str):
            notes.append("bad_message")
            message = None
        else:
            limit = sim.rules["message_max_chars"]
            if len(message) > limit:
                message = message[:limit]
                notes.append("message_truncated")
            if not message:
                message = None
    orders = action.get("orders")
    if orders is None:
        return [], message, notes
    if not isinstance(orders, list):
        return [_reject(0, orders, "bad_syntax")], message, notes
    if len(orders) > sim.rules["max_orders_per_window"]:
        return [_reject(0, {"orders": len(orders)}, "too_many_orders")], message, notes
    ats = []
    for raw in orders:
        at = raw.get("at", 0) if isinstance(raw, dict) else None
        if not _is_int(at) or at < 0 or at >= sim.interval or (ats and at <= ats[-1]):
            return [_reject(0, orders, "bad_at")], message, notes
        ats.append(at)
    entries = []
    for at, raw in zip(ats, orders):
        order, reason = normalize_order(sim, unit, raw)
        entries.append({"at": at, "order": order, "raw": raw, "reason": reason})
    return entries, message, notes


def _reject(at, raw, reason):
    return {"at": at, "order": None, "raw": raw, "reason": reason}


def check_order(sim, unit, order):
    """State-dependent checks at the delivery tick. Returns a reason or None."""
    kind = order["kind"]
    grid = sim.grid
    tick = sim.tick
    if kind == "hold":
        return None
    if kind in MATCH_KINDS or kind in SHOP_KINDS:
        return sim.match.check(sim, unit, order)
    if kind == LEVEL:
        return sim.match.hk.check_level(sim, unit, order["ability"])
    if kind == "move":
        prev = unit.pos
        for c in order["path"]:
            cell = (c[0], c[1])
            if not grid.walkable(cell) or not grid.connected(prev, cell):
                return "unreachable"
            prev = cell
        return None
    kit = sim.kits[unit.kit]
    if kind in ("attack", "attack_once"):
        return _check_enemy(sim, unit, sim.units[order["target"]])
    ab = kit["abilities"][order["ability"]]
    if sim.match is not None and sim.match.hk is not None:
        return sim.match.hk.check(sim, unit, sim.match.hk.ability(sim, unit, ab), order.get("target"),
                                  lambda tgt: _check_enemy(sim, unit, tgt))
    if locked(unit, ab):
        return "level_too_low"
    if unit.ready[ab["id"]] > tick:
        return "on_cooldown"
    if sim.match is not None and sim.match.combat is not None \
            and not sim.match.combat.affordable(unit, ab):
        return "not_enough_mana"
    mode = ab["target"]
    if mode == "self":
        return None
    if mode == "ground":
        cell = (order["target"][0], order["target"][1])
        if not ab["clamp"] and not in_range(unit.pos, cell, ab["r2"]):
            return "out_of_range"
        if ab["needs_los"] and not grid.los(unit.pos, cell):
            return "no_line_of_sight"
        return None
    tgt = sim.units[order["target"]]
    if mode == "enemy":
        return _check_enemy(sim, unit, tgt)
    return None if tgt.alive else "target_dead"


def locked(unit, ab) -> bool:
    """Does the ability need a higher level than the hero has?"""
    return ab["min_level"] > (unit.m or {}).get("level", 1)


def _check_enemy(sim, unit, tgt):
    if tgt.id in sim.known_dead[unit.team]:
        return "target_dead"
    if not tgt.alive or tgt.id not in sim.visible[unit.team]:
        return "target_not_visible"
    if sim.match is not None and not sim.match.vulnerable(sim, tgt):
        return "target_invulnerable"
    return None


def internal_order(sim, unit, order):
    kind = order["kind"]
    if kind == "hold":
        return None
    if kind == "recall":
        ticks, neutrals = sim.match.cfg["recall"]["channel_ticks"], sim.match.neutrals
        return {"kind": "recall", "done": sim.tick + (ticks if neutrals is None
                                                      else neutrals.recall_ticks(sim, unit, ticks))}
    if kind == "move":
        return {"kind": "move", "path": [(c[0], c[1]) for c in order["path"]], "wp": 0}
    kit = sim.kits[unit.kit]
    if kind in ("attack", "attack_once"):
        return {"kind": kind, "ability": kit["basic"], "target": order["target"]}
    ab = kit["abilities"][order["ability"]]
    mode = ab["target"]
    if sim.match is not None and sim.match.hk is not None and (
            "target" not in order or ab["return_ticks"] and sim.match.hk.recast(unit, ab["id"], sim.tick)):
        mode = "self"
    if mode == "self":
        target = None
    elif mode == "ground":
        target = (order["target"][0], order["target"][1])
    else:
        target = order["target"]
    return {"kind": "cast", "ability": ab["id"], "target": target, "mode": mode}


def public_order(unit) -> dict:
    """The order as shown to its owner's team (remaining waypoints for moves)."""
    o = unit.order
    if o is None:
        return {"kind": "hold"}
    if o["kind"] == "move":
        return {"kind": "move", "path": [list(c) for c in o["path"][o["wp"]:]]}
    if o["kind"] in ("attack", "attack_once"):
        return {"kind": o["kind"], "target": o["target"]}
    if o["kind"] == "recall":
        return {"kind": "recall"}
    out = {"kind": "cast", "ability": o["ability"]}
    if o["target"] is not None:
        out["target"] = list(o["target"]) if isinstance(o["target"], tuple) else o["target"]
    if "then" in o:
        out["then"] = {"kind": "attack", "target": o["then"]["target"]}
    return out


def cancel_windup(sim, unit, cause: str) -> None:
    if unit.order is not None and unit.order["kind"] == "channel":
        sim.match.hk.stop_channel(sim, unit, cause)
    if unit.windup is None:
        return
    sim.emit("interrupt", sim.seers(unit), unit=unit.id, ability=unit.windup["ability"],
             cause=cause)
    unit.windup = None


def set_hold(unit) -> None:
    unit.order = None
    unit.orig = None
    unit.route = None
    unit.route_goal = None
    unit.blocked = 0


def end_cast(unit, target=None) -> None:
    """The cast order is over: back to the attack order it interrupted (`match.after_cast`), or hold. `target`: a unit
    that can no longer be attacked."""
    then = (unit.order or {}).get("then")
    set_hold(unit)
    if then is not None and then["target"] != target:
        unit.order, unit.orig = dict(then), {"kind": "attack", "target": then["target"]}


def _interrupted_attack(sim, unit, order):
    """The attack order that a cast delivered now interrupts, or None."""
    if order["kind"] != "cast" or unit.order is None or sim.match is None or not sim.match.resume:
        return None
    return dict(unit.order) if unit.order["kind"] == "attack" else unit.order.get("then")


def deliver(sim) -> None:
    """Phase 1: deliver the orders scheduled for this tick, in unit-id order.

    Delivery of one unit's order never reads another unit's new order, so the
    iteration order cannot change the outcome.
    """
    tick = sim.tick
    due = sim.queue.pop(tick, None)
    if not due:
        return
    rec = sim.window_record()
    for uid in sorted(due):
        entry = due[uid]
        unit = sim.units[uid]
        if not unit.alive:
            continue
        at = tick - sim._win["start"]     # equals entry["at"] unless delivery was delayed
        order = entry["order"]
        reason = entry["reason"]
        if reason is None:
            reason = check_order(sim, unit, order)
        shown = dict(entry["raw"]) if isinstance(entry["raw"], dict) else {"raw": entry["raw"]}
        if reason is not None:
            cancel_windup(sim, unit, "order")
            set_hold(unit)
            shown.setdefault("at", at)
            sim.emit("order_rejected", (unit.team,), unit=uid, order=shown, reason=reason)
            sim.add_feedback(uid, {"tick": tick, "status": "rejected", "order": shown,
                                   "reason": reason})
            rec["rejected"].append({"unit": uid, "at": at, "order": entry["raw"],
                                    "reason": reason})
            rec["accepted"].append({"unit": uid, "at": at, "order": {"kind": "hold"},
                                    "forced_hold": {"order": entry["raw"], "reason": reason}})
            continue
        shown = {"at": at, **order}
        if order["kind"] in INSTANT:
            sim.match.apply_instant(sim, unit, order)
        elif order != unit.orig and not (order["kind"] == "hold" and unit.order is None):
            then = _interrupted_attack(sim, unit, order)
            cancel_windup(sim, unit, "order")
            set_hold(unit)
            unit.order = internal_order(sim, unit, order)
            if then is not None:
                unit.order["then"] = then
            unit.orig = None if unit.order is None else order
        sim.emit("order_accepted", (unit.team,), unit=uid, order=shown)
        sim.add_feedback(uid, {"tick": tick, "status": "accepted", "order": shown})
        rec["accepted"].append({"unit": uid, "at": at, "order": order})

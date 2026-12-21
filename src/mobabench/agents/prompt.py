"""Prompt construction for model seats. Built from `static` and `obs` only.

The wording is deliberately bare: who you are, what wins, how to answer. No
route, role, target or tactic is suggested anywhere. PROMPT_VERSION is part of
the frozen manifest; change it whenever any text below changes.
"""
from __future__ import annotations

import json

from mobabench.eval.plan import ABORT_FRACTION, ENGAGE_RADIUS, MAX_PLAN_WAYPOINTS

PROMPT_VERSION = "p2"

_INTRO = (
    "You are playing one unit in a team game on a grid. Everything you need is below: "
    "the rules, every unit kit, the map and what your team currently knows. "
    "All other units, allied and enemy, are controlled by other players under the same rules. "
    "Coordinates are [x, y] with [0, 0] at the upper-left; x grows to the right, y grows downward. "
    "A map row string is one y; the character at index x in that string is cell [x, y]."
)

ONE_DECISION_FORMAT = (
    "ANSWER FORMAT (one decision)\n"
    "You give one opening plan now and are not asked again in this game. You cannot send messages. "
    "Reply with a JSON object:\n"
    f'  "path": list of 0 to {MAX_PLAN_WAYPOINTS} waypoints [x, y] your unit walks through in order '
    "(shortest terrain route between them); an empty list means it stays where it is;\n"
    '  "depart_tick": the tick at which your unit starts walking (0 = immediately; before that it holds still);\n'
    '  "target": the id of one enemy unit, or null;\n'
    '  "reason": one or two sentences (not used by the game).\n'
    "How the plan is carried out, exactly:\n"
    f"- If you named a target: as soon as it is visible to your team and within {ENGAGE_RADIUS:g} cells "
    "(straight-line) of your unit, during the walk or when the walk ends, your unit stops walking and "
    "attacks it with its abilities and basic attacks.\n"
    f"- If your unit is stunned, or falls below {int(ABORT_FRACTION * 100)}% of its maximum health, before "
    "it has started attacking the target, the plan is abandoned.\n"
    "- When the plan is abandoned, when the walk ends with no target named or the target not visible, when "
    "the target dies or is lost from sight, or when your unit loses health while attacking it, a fixed "
    "routine that you do not control plays the rest of the game for your unit.\n"
    "- A plan that is not valid (a waypoint on a wall or not reachable, too many waypoints, a target that "
    "is not an enemy unit id, a negative depart_tick) is not repaired: your unit holds still for the whole game."
)

INTERACTIVE_FORMAT = (
    "ANSWER FORMAT (every decision boundary)\n"
    "Reply with a JSON object:\n"
    '  "orders": list of 0 to 3 orders. Each order has "at" (tick offset 0-9 inside the coming window), '
    '"kind" ("move", "attack", "cast" or "hold") and the fields that kind needs; set the others to null: '
    '"path" (list of waypoints, for move), "target_unit" (unit id, for attack or a unit-targeted cast), '
    '"target_cell" ([x, y], for a ground-targeted cast), "ability" (ability id, for cast). '
    "An empty list means: keep following the current order.\n"
    '  "message": short text for your teammates (delivered at the next boundary), or null;\n'
    '  "notes": private notes to yourself (at most 400 characters); they are shown back to you at the next '
    "boundary and are the only thing you remember between boundaries."
)

ONE_DECISION_SCHEMA = {
    "type": "object",
    "properties": {
        "path": {"type": "array", "items": {"type": "array", "items": {"type": "integer"}}},
        "depart_tick": {"type": "integer"},
        "target": {"anyOf": [{"type": "string"}, {"type": "null"}]},
        "reason": {"type": "string"},
    },
    "required": ["path", "depart_tick", "target", "reason"],
    "additionalProperties": False,
}

_CELL = {"type": "array", "items": {"type": "integer"}}
INTERACTIVE_SCHEMA = {
    "type": "object",
    "properties": {
        "orders": {"type": "array", "items": {
            "type": "object",
            "properties": {
                "at": {"type": "integer"},
                "kind": {"type": "string", "enum": ["move", "attack", "cast", "hold"]},
                "path": {"anyOf": [{"type": "array", "items": _CELL}, {"type": "null"}]},
                "target_unit": {"anyOf": [{"type": "string"}, {"type": "null"}]},
                "target_cell": {"anyOf": [_CELL, {"type": "null"}]},
                "ability": {"anyOf": [{"type": "string"}, {"type": "null"}]},
            },
            "required": ["at", "kind", "path", "target_unit", "target_cell", "ability"],
            "additionalProperties": False}},
        "message": {"anyOf": [{"type": "string"}, {"type": "null"}]},
        "notes": {"type": "string"},
    },
    "required": ["orders", "message", "notes"],
    "additionalProperties": False,
}


def system_prompt(static: dict, mode: str) -> str:
    """Stable part: rules, kits, order syntax, answer format."""
    fmt = ONE_DECISION_FORMAT if mode == "one_decision" else INTERACTIVE_FORMAT
    return "\n\n".join([
        _INTRO,
        "RULES\n" + static["rules_text"],
        "UNIT KITS (identical for both teams; speed_mc is move budget per tick, 1000 = one orthogonal cell)\n"
        + json.dumps(static["kits"], separators=(",", ":")),
        fmt,
    ])


def board_text(static: dict, obs: dict) -> str:
    """Text board: terrain plus what the team currently sees. Same information as
    the JSON (and as the human client draws); only the rendering differs."""
    rows = static["map"]["rows"]
    w, h = static["map"]["w"], static["map"]["h"]
    seen = _bits(obs.get("visible_cells", ""), w * h)
    grid = [[("#" if rows[y][x] == "#" else ("." if seen[y * w + x] else ":")) for x in range(w)]
            for y in range(h)]
    for obj in obs.get("objectives", []):
        for x, y in obj.get("cells", []):
            if grid[y][x] != "#":
                grid[y][x] = "o"
    for s in obs.get("structures", []):
        x, y = s["pos"]
        grid[y][x] = "T"
    legend = []
    marks = "ABCDEFGHIJ"
    units = [obs["you"]] + list(obs.get("allies", []))
    for i, unit in enumerate(u for u in units if u.get("alive", True)):
        x, y = unit["pos"]
        grid[y][x] = marks[i]
        legend.append(f"{marks[i]}={unit['id']}" + (" (you)" if i == 0 else ""))
    foes = "zyxwvutsrq"
    for i, unit in enumerate(obs.get("enemies_visible", [])):
        x, y = unit["pos"]
        grid[y][x] = foes[i]
        legend.append(f"{foes[i]}={unit['id']} (enemy)")
    header = "     " + "".join(str(x % 10) for x in range(w))
    lines = [header] + [f"y={y:2d} " + "".join(grid[y]) for y in range(h)]
    key = ("# wall, . floor your team sees now, : floor not seen now, o objective cell, "
           "T structure, " + ", ".join(legend))
    return "\n".join(lines) + "\n" + key


def _bits(hex_text: str, n: int) -> list:
    out = []
    for ch in hex_text:
        value = int(ch, 16)
        out.extend([(value >> 3) & 1, (value >> 2) & 1, (value >> 1) & 1, value & 1])
    return (out + [0] * n)[:n]


def user_prompt(static: dict, obs: dict, notes: str | None = None, memory: str | None = None,
                mode: str = "interactive") -> str:
    you, team = static["your_unit"], static["your_team"]
    slim = {k: v for k, v in obs.items() if k != "visible_cells"}
    head = f"You control unit {you} on the {team} team. {static['objective_text']}"
    if mode != "one_decision":
        head += " You may send short messages to teammates."
    parts = [head]
    if static.get("opening_assignments"):
        # coordinates only, the same data every controller gets; no behaviour is prescribed
        parts.append("Opening positions assigned to your team, by unit (coordinates only; what you do "
                     "is your decision): "
                     + json.dumps(static["opening_assignments"], separators=(",", ":")))
    parts += [
        "TEAMS\n" + json.dumps(static["rosters"], separators=(",", ":")),
        "MAP (terrain)\n" + "\n".join(f"y={y:2d} {row}" for y, row in enumerate(static["map"]["rows"])),
        "BOARD NOW\n" + board_text(static, obs),
        "STATE NOW (JSON)\n" + json.dumps(slim, separators=(",", ":")),
    ]
    if memory:
        parts.append("YOUR NOTES FROM EARLIER MATCHES (written by you)\n" + memory)
    if notes is not None:
        parts.append("YOUR PRIVATE NOTES FROM THE LAST BOUNDARY\n" + (notes or "(none)"))
    return "\n\n".join(parts)


def to_engine_action(parsed: dict) -> dict:
    """Translate the interactive answer into the engine's action format. No repair:
    anything malformed is passed through and rejected by the engine like any bad order."""
    orders = []
    for item in parsed.get("orders") or []:
        order = {"at": item.get("at", 0), "kind": item.get("kind")}
        if item.get("kind") == "move":
            order["path"] = item.get("path")
        elif item.get("kind") == "attack":
            order["target"] = item.get("target_unit")
        elif item.get("kind") == "cast":
            order["ability"] = item.get("ability")
            target = item.get("target_unit") if item.get("target_unit") is not None else item.get("target_cell")
            if target is not None:
                order["target"] = target
        orders.append(order)
    return {"orders": orders, "message": parsed.get("message")}

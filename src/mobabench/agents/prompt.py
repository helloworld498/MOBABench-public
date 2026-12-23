"""Prompt construction for model seats. Built from `static` and `obs` only.

The wording is deliberately bare: who you are, what wins, how to answer. No
route, role, target or tactic is suggested anywhere. PROMPT_VERSION is part of
the frozen manifest; change it whenever any text below changes.
"""
from __future__ import annotations

import json

from mobabench.eval.plan import ABORT_FRACTION, ENGAGE_RADIUS, MAX_PLAN_WAYPOINTS
from mobabench.sim.ability_panel import lines as ability_lines
from mobabench.sim.ruleset import STRUCTURES

PROMPT_VERSION = "p7"

_INTRO = (
    "You are playing one unit in a team game on a grid. Everything you need is below: "
    "the rules, every unit kit, the map and what your team currently knows. "
    "All other units, allied and enemy, are controlled by other players under the same rules. "
    "Coordinates are [x, y] with [0, 0] at the upper-left; x grows to the right, y grows downward. "
    "A map row string is one y; the character at index x in that string is cell [x, y]."
)

_MATCH_INTRO = (
    "You are playing one hero in a team lane match on a grid. Everything you need is below: "
    "the rules, every unit kit, the map and what your team currently knows. "
    "All other heroes, allied and enemy, are controlled by other players under the same rules; "
    "minions, towers and neutral units follow the fixed rules below. "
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

_MESSAGE_LINE = '  "message": short text for your teammates (delivered at the next boundary), or null;\n'

INTERACTIVE_FORMAT = (
    "ANSWER FORMAT (every decision boundary)\n"
    "Reply with a JSON object:\n"
    '  "orders": list of 0 to 3 orders. Each order has "at" (tick offset 0-9 inside the coming window), '
    '"kind" ("move", "attack", "cast" or "hold") and the fields that kind needs; set the others to null: '
    '"path" (list of waypoints, for move), "target_unit" (unit id, for attack or a unit-targeted cast), '
    '"target_cell" ([x, y], for a ground-targeted cast), "ability" (ability id, for cast). '
    "An empty list means: keep following the current order.\n"
    + _MESSAGE_LINE +
    '  "notes": private notes to yourself (at most 400 characters); they are shown back to you at the next '
    "boundary and are the only thing you remember between boundaries."
)

MATCH_FORMAT = (
    "ANSWER FORMAT (every decision boundary)\n"
    "Reply with a JSON object:\n"
    '  "orders": list of 0 to 3 orders. Each order has "at" (tick offset 0-9 inside the coming window, '
    'strictly increasing from one order to the next), "kind" ("move", "attack", "cast", "hold", "buy", '
    '"recall" or "ward") and the fields that kind needs; set the others to null: '
    '"path" (list of waypoints, for move), "target_unit" (unit id, for attack or a unit-targeted cast), '
    '"target_cell" ([x, y], for a ground-targeted cast or a ward), "ability" (ability id, for cast), '
    '"item" (item id, for buy). "hold" and "recall" need no further field. '
    "An empty list means: keep following the current order.\n"
    + _MESSAGE_LINE +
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


def _match_schema() -> dict:
    """The interactive schema plus the orders that exist only in a lane match."""
    schema = json.loads(json.dumps(INTERACTIVE_SCHEMA))
    order = schema["properties"]["orders"]["items"]
    order["properties"]["kind"]["enum"] += ["buy", "recall", "ward"]
    order["properties"]["item"] = {"anyOf": [{"type": "string"}, {"type": "null"}]}
    order["required"].append("item")
    return schema


MATCH_SCHEMA = _match_schema()
# Public map data the rules text refers to by name; identical for every seat of both teams.
MATCH_DATA = ("lanes", "bases", "guards", "neutral_sites")


# Labels in the kit files that name an intended use; a player is given numbers and effects only.
KIT_LABELS = ("role", "shape")
# Orders that exist only under some match rules, each listed after the order it resembles.
OPTIONAL_KINDS = (("attack_once", "attack"), ("sell", "buy"), ("use", "sell"), ("level", "cast"))


def can_send(static: dict) -> bool:
    return static.get("can_send_messages", True)


def answer_schema(static: dict) -> dict:
    schema = MATCH_SCHEMA if static.get("match") else INTERACTIVE_SCHEMA
    extra = [pair for pair in OPTIONAL_KINDS if pair[0] in static["order_syntax"]]
    if extra:
        schema = json.loads(json.dumps(schema))
        kinds = schema["properties"]["orders"]["items"]["properties"]["kind"]["enum"]
        for kind, after in extra:
            kinds.insert(kinds.index(after) + 1, kind)
    if can_send(static):
        return schema
    schema = json.loads(json.dumps(schema))        # no field for a message nobody would receive
    del schema["properties"]["message"]
    schema["required"].remove("message")
    return schema


def terrain(static: dict) -> str:
    return "MAP (terrain)\n" + "\n".join(
        f"y={y:2d} {row}" for y, row in enumerate(static["map"]["rows"]))


def system_prompt(static: dict, mode: str, answer_format: str | None = None) -> str:
    """Stable part: rules, kits, order syntax, answer format (`answer_format` replaces the last)."""
    match = static.get("match")
    if mode == "one_decision":
        fmt = ONE_DECISION_FORMAT
    else:
        fmt = MATCH_FORMAT if match else INTERACTIVE_FORMAT
        if "attack_once" in static["order_syntax"]:       # only where the rules have that order
            fmt = fmt.replace('"attack", ', '"attack", "attack_once", ', 1).replace(
                "(unit id, for attack or", "(unit id, for attack, attack_once or", 1)
        if "sell" in static["order_syntax"]:
            fmt = fmt.replace('"buy", ', '"buy", "sell", "use", ', 1).replace(
                "(item id, for buy)", "(item id, for buy, sell or use)", 1)
        if "target" in static["order_syntax"].get("use", ()):
            fmt = fmt.replace("a unit-targeted cast)", "a unit-targeted cast, or for use of an item with a target)", 1)
        if "level" in static["order_syntax"]:
            fmt = fmt.replace('"cast", ', '"cast", "level", ', 1).replace(
                "(ability id, for cast)", "(ability id, for cast or level)", 1)
        if not can_send(static):
            fmt = fmt.replace(_MESSAGE_LINE, "")
    fmt = answer_format or fmt
    kits = {k: {a: b for a, b in kit.items() if a not in KIT_LABELS}
            for k, kit in static["kits"].items()}
    data = [] if not match else [
        "MATCH MAP DATA (base rectangles are [x0, y0, x1, y1])\n"
        + json.dumps({k: match[k] for k in MATCH_DATA}, separators=(",", ":")), terrain(static)]
    if static.get("order_delay_ticks"):
        data.append("ORDER DELAY (order_delay_ticks, by unit)\n"
                    + json.dumps(static["order_delay_ticks"], separators=(",", ":")))
    return "\n\n".join([
        _MATCH_INTRO if match else _INTRO,
        "RULES\n" + static["rules_text"],
        "UNIT KITS (identical for both teams; speed_mc is move budget per tick, 1000 = one orthogonal cell)\n"
        + json.dumps(kits, separators=(",", ":")),
        *data,
        fmt,
    ])


def board_text(static: dict, obs: dict) -> str:
    """Text board: terrain plus what the team currently sees. Same information as
    the JSON (and as the human client draws); only the rendering differs."""
    rows = static["map"]["rows"]
    w, h = static["map"]["w"], static["map"]["h"]
    seen = _bits(obs.get("visible_cells", ""), w * h)
    grid = [[("#" if rows[y][x] == "#" else (rows[y][x] if seen[y * w + x] else ":")) for x in range(w)]
            for y in range(h)]
    for obj in obs.get("objectives", []):
        for x, y in obj.get("cells", []):
            if grid[y][x] != "#":
                grid[y][x] = "o"
    for s in obs.get("structures", []):
        x, y = s["pos"]
        if "alive" not in s:
            grid[y][x] = "T"
        elif not s["alive"]:
            grid[y][x] = "%"
        else:
            mark = {"core": "K", "inhibitor": "L"}.get(s["type"], "T")   # A-J are heroes
            grid[y][x] = mark if s["team"] == static["your_team"] else mark.lower()
    legend = []
    if static.get("match"):
        for u in obs.get("units_other", []):
            x, y = u["pos"]
            if u["kind"] == "minion":
                grid[y][x] = "+" if u["team"] == static["your_team"] else "-"
            elif u["kind"] not in STRUCTURES:
                grid[y][x] = "n"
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
    marks_text = ("T/K your tower/core, t/k enemy tower/core, % destroyed structure, + your minion, "
                  "- enemy minion, n neutral unit, " if static.get("match")
                  else "o objective cell, T structure, ")
    if any(s["type"] == "inhibitor" for s in obs.get("structures", [])):
        marks_text = marks_text.replace("enemy tower/core, ", "enemy tower/core, L your inhibitor, l enemy inhibitor, ")
    brush = "~ brush your team sees now, " if any("~" in row for row in rows) else ""
    key = "# wall, . floor your team sees now, " + brush + ": floor not seen now, " + marks_text + ", ".join(legend)
    return "\n".join(lines) + "\n" + key


def _bits(hex_text: str, n: int) -> list:
    out = []
    for ch in hex_text:
        value = int(ch, 16)
        out.extend([(value >> 3) & 1, (value >> 2) & 1, (value >> 1) & 1, value & 1])
    return (out + [0] * n)[:n]


def user_prompt(static: dict, obs: dict, notes: str | None = None, memory: str | None = None,
                mode: str = "interactive", discussion: str | None = None) -> str:
    you, team = static["your_unit"], static["your_team"]
    slim = {k: v for k, v in obs.items() if k not in ("visible_cells", "abilities_now")}
    head = f"You control unit {you} on the {team} team. {static['objective_text']}"
    if static.get("match"):
        head += f" Your spawn cell is {json.dumps(static['match']['spawn'])}."
        if static["match"]["rules"].get("tower_sides"):
            foe = next(t for t in static["rosters"] if t != team)
            head += (f" Towers with ids that start with {team[0]}t_ are your team's and never attack your team; those "
                     f"that start with {foe[0]}t_ are the enemy's.")
        strider = static["match"].get("striders", {}).get(team)
        if strider == you:
            head += (" You are your team's Strider, its only one: you are assigned to the wilds (camps, river creatures, "
                     "objectives) instead of a lane.")
        elif strider:
            head += f" Your team's Strider is {strider}; you are assigned to the lanes, not to the wilds."
        lane_of = static["match"].get("lane_of")
        if lane_of:
            if you in lane_of:
                head += (f" Your assigned lane is {lane_of[you]}. You may leave it whenever you decide to, for example "
                         "to help your team.")
            head += " Lanes of your team: " + ", ".join(f"{uid} {lane}" for uid, lane in lane_of.items()) + "."
    if mode == "interactive" and can_send(static):
        head += " You may send short messages to teammates."
    parts = [head]
    if static.get("opening_assignments") and not static.get("match"):
        # tactical scenarios only; in a lane match where to go is the player's own decision
        parts.append("Opening positions assigned to your team, by unit (coordinates only; what you do "
                     "is your decision): "
                     + json.dumps(static["opening_assignments"], separators=(",", ":")))
    parts += [
        "TEAMS\n" + json.dumps(static["rosters"], separators=(",", ":")),
        *([] if static.get("match") else [terrain(static)]),
        "BOARD NOW\n" + board_text(static, obs),
        *(["YOUR ABILITIES NOW\n" + ability_lines(obs["abilities_now"])] if obs.get("abilities_now") else []),
        "STATE NOW (JSON)\n" + json.dumps(slim, separators=(",", ":")),
    ]
    if memory:
        parts.append("YOUR NOTES FROM EARLIER MATCHES (written by you)\n" + memory)
    if discussion:
        parts.append("YOUR TEAM'S DISCUSSION BEFORE THIS MATCH\n" + discussion)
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
        elif item.get("kind") in ("attack", "attack_once"):
            order["target"] = item.get("target_unit")
        elif item.get("kind") == "cast":
            order["ability"] = item.get("ability")
            target = item.get("target_unit") if item.get("target_unit") is not None else item.get("target_cell")
            if target is not None:
                order["target"] = target
        elif item.get("kind") == "level":
            order["ability"] = item.get("ability")
        elif item.get("kind") in ("buy", "sell", "use"):
            order["item"] = item.get("item")
            if item["kind"] == "use" and item.get("target_unit") is not None:       # read by items with a target only
                order["target"] = item["target_unit"]
        elif item.get("kind") == "ward":
            order["target"] = item.get("target_cell")
        orders.append(order)
    return {"orders": orders, "message": parsed.get("message")}

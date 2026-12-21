"""Text round trip for the one-decision test: observation -> JSON text -> reply
text -> opening plan. Used to prove that the path a model takes (text in, text
out, parsed into the same executor) reproduces direct-call scores.

Only player-observable data goes into the text: the `static` block and the
tick-0 observation, exactly as a Controller receives them.
"""
from __future__ import annotations

import json

from .pol_seat import Planner

PLAN_KEYS = ("path", "depart_tick", "target")


def obs_to_text(static: dict, obs: dict) -> str:
    return json.dumps({"static": static, "observation": obs}, sort_keys=True,
                      separators=(",", ":"))


def text_to_obs(text: str):
    data = json.loads(text)
    return data["static"], data["observation"]


def _objects(text: str):
    """Yield every balanced {...} span of `text` that parses as a JSON object."""
    dec = json.JSONDecoder()
    i = text.find("{")
    while i != -1:
        try:
            obj, end = dec.raw_decode(text, i)
        except ValueError:
            i = text.find("{", i + 1)
            continue
        if isinstance(obj, dict):
            yield obj
        i = text.find("{", end)


def parse_plan(text):
    """(plan, None) or (None, reason). Takes the last JSON object in the reply
    that has a "path" key; unknown keys are dropped. Validation against the map
    happens later, in the executor, exactly as for scripted planners."""
    if not isinstance(text, str):
        return None, "not_text"
    found = None
    for obj in _objects(text):
        if "path" in obj:
            found = obj
    if found is None:
        return None, "no_plan_object"
    return {k: found.get(k, 0 if k == "depart_tick" else None) for k in PLAN_KEYS}, None


class TextPlanner(Planner):
    """Planner backed by a text -> text function (a model call, or a scripted
    stand-in). A reply that cannot be parsed yields an invalid plan, which the
    executor records and turns into holding."""

    def __init__(self, agent, label: str = "text"):
        self.agent = agent
        self.label = label
        self.last_reply = None
        self.parse_error = None

    def plan(self, static, obs):
        self.last_reply = self.agent(obs_to_text(static, obs))
        plan, self.parse_error = parse_plan(self.last_reply)
        return plan if plan is not None else {"path": None}


def scripted_text_agent(planner: Planner):
    """A text agent that reads the JSON text back, asks `planner`, and answers the
    way a model might: some prose, a fenced JSON plan, a trailing remark."""

    def agent(text: str) -> str:
        static, obs = text_to_obs(text)
        plan = planner.plan(static, obs)
        return ("I considered both ways round the wall {front, side}.\n```json\n%s\n```\n"
                "That is my opening plan." % json.dumps(plan))

    return agent

"""Model seats: a language model playing one unit through the same Controller
and SeriesAgent interfaces as every script.

Each decision is one clean-context call. The only things carried between
calls are the model's own short notes (within a match) and its own memory text
(between matches of a series), both written by the model itself.
`client` is anything with ModelClient.call's signature, so tests can pass a stub.
"""
from __future__ import annotations

from . import prompt
from .llm import ModelCallError
from .memory import MEMORY_CAP_CHARS, digest_text

NOTES_CAP = 400

MEMORY_SCHEMA = {
    "type": "object",
    "properties": {"memory": {"type": "string"}},
    "required": ["memory"],
    "additionalProperties": False,
}


def memory_prompt(cap: int) -> str:
    return (
        "You have just finished one match of a series played against the same opponents under the "
        "same rules. Below are your notes from before this match and a record of what you personally "
        "observed during it. Write the notes you want to have at the start of the next match. You "
        f"decide what is worth keeping. At most {cap} characters; anything longer is cut off. These "
        "notes are the only thing you will remember.\n"
        'Reply with a JSON object: {"memory": "..."}'
    )


class ModelController:
    """Interactive seat: one call per decision boundary."""

    def __init__(self, client, model: str, effort: str = "medium", memory: str = "",
                 max_tokens: int = 3000, tag: dict | None = None):
        self.client, self.model, self.effort = client, model, effort
        self.memory, self.max_tokens = memory, max_tokens
        self.tag = dict(tag or {})
        self.label = f"model:{model}"
        self.failures: list[dict] = []
        self.calls = 0

    def reset(self, static, unit_id):
        self.static, self.unit_id = static, unit_id
        self.notes = ""
        self.system = prompt.system_prompt(static, "interactive")

    def act(self, obs):
        user = prompt.user_prompt(self.static, obs, notes=self.notes, memory=self.memory or None)
        self.calls += 1
        try:
            record = self.client.call(
                model=self.model, system=self.system, user=user, schema=prompt.INTERACTIVE_SCHEMA,
                tag=dict(self.tag, unit=self.unit_id, tick=obs["tick"], kind="decision"),
                max_tokens=self.max_tokens, effort=self.effort)
        except ModelCallError as exc:          # BudgetError is deliberately not caught
            self.failures.append({"tick": obs["tick"], "error": str(exc)[:200]})
            return {"orders": []}
        if not record.get("ok"):
            self.failures.append({"tick": obs["tick"], "error": record.get("stop_reason") or "unparsed"})
            return {"orders": []}                # keep the current order; logged as a failed decision
        parsed = record["parsed"]
        self.notes = str(parsed.get("notes") or "")[:NOTES_CAP]
        return prompt.to_engine_action(parsed)


class ModelSeriesAgent:
    """A model seat across a series: it writes its own memory after every match."""

    def __init__(self, client, model: str, effort: str = "medium", cap_chars: int = MEMORY_CAP_CHARS,
                 tag: dict | None = None):
        self.client, self.model, self.effort, self.cap = client, model, effort, cap_chars
        self.tag = dict(tag or {})
        self.choice = None
        self.controller: ModelController | None = None

    def fresh(self) -> "ModelSeriesAgent":
        """New instance per match (series isolation); the client and its ledger are shared."""
        return ModelSeriesAgent(self.client, self.model, self.effort, self.cap, self.tag)

    def begin_match(self, match_index: int, memory: str):
        self.controller = ModelController(self.client, self.model, self.effort, memory=memory,
                                          tag=dict(self.tag, match=match_index + 1))
        return self.controller

    def end_match(self, match_index: int, memory: str, digest: dict) -> str:
        user = ("YOUR NOTES BEFORE THIS MATCH\n" + (memory or "(none)")
                + "\n\nWHAT YOU OBSERVED IN THIS MATCH (JSON)\n" + digest_text(digest))
        try:
            record = self.client.call(
                model=self.model, system=memory_prompt(self.cap), user=user, schema=MEMORY_SCHEMA,
                tag=dict(self.tag, match=match_index + 1, kind="memory"),
                max_tokens=1500, effort=self.effort)
        except ModelCallError:
            return memory                          # keep the old notes on an infrastructure failure
        if not record.get("ok"):
            return memory
        return str(record["parsed"].get("memory") or "")

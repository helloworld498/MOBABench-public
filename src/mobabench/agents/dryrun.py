"""Rehearse a model run without calling a model.

A scripted player sits behind the real model seat: the same prompts are built, the same answer
format is translated, messages, notes, memories and discussions are filled to their limits, and
every call is priced from its length. Nothing is sent and the spending ledger is not touched.
"""
from __future__ import annotations

import json
import threading

from mobabench.match.baselines import make_player

from .budget import cost_usd
from .model_agent import ModelController, ModelSeriesAgent

# Characters per token and output tokens per call, used for cost estimates. Discussion
# length is an assumption.
USER_CHARS, SYSTEM_CHARS = 2.2, 2.35
OUTPUT_TOKENS = {"decision": 495, "memory": 385, "discussion": 250}
HIGH_OUTPUT = 1.6            # 90th percentile over mean output


class RehearsalClient:
    """Stands in for ModelClient; `rows` holds one priced entry per call.

    `chatty` seats send a full-length message at every decision, the costliest case."""

    def __init__(self, chatty: bool = True):
        self.chatty = chatty
        self.rows, self.orders, self._seen = [], {}, set()
        self._lock = threading.Lock()

    def call(self, *, model, system, user, schema, tag, max_tokens=4000, effort="medium") -> dict:
        kind = tag["kind"].partition("_")[0]
        fixed = round((len(system) + len(json.dumps(schema))) / SYSTEM_CHARS)
        with self._lock:
            cached = (model, system) in self._seen
            self._seen.add((model, system))
        usage = {"input_tokens": round(len(user) / USER_CHARS), "output_tokens": OUTPUT_TOKENS[kind],
                 "cache_read_input_tokens" if cached else "cache_creation_input_tokens": fixed}
        row = {"kind": kind, "match": tag.get("match"), "usage": usage, "cost": cost_usd(model, usage)}
        row["high"] = cost_usd(model, {**usage, "output_tokens": usage["output_tokens"] * HIGH_OUTPUT})
        with self._lock:
            self.rows.append(row)
        if kind == "memory":
            parsed = {"memory": "m" * 1500}
        elif kind == "discussion":
            parsed = {"message": "d" * 300}
        else:
            parsed = {"orders": self.orders[tag["unit"]], "notes": "n" * 400}
            if "message" in schema["properties"]:
                parsed["message"] = "t" * 140 if self.chatty else None
        assert set(parsed) == set(schema["required"])
        return {"ok": True, "parsed": parsed}


class ScriptedSeat(ModelController):
    """A scripted player that answers through the model prompt, schema and translation."""

    def __init__(self, style, client, model="claude-haiku-5-5", **kw):
        super().__init__(client, model, **kw)
        self.bot = make_player(style)

    def reset(self, static, unit_id):
        super().reset(static, unit_id)
        self.bot.reset(static, unit_id)

    def act(self, obs):
        orders = []
        for o in (self.bot.act(obs) or {}).get("orders", []):
            target = o.get("target")
            unit = target if isinstance(target, str) else None
            orders.append({"at": o["at"], "kind": o["kind"], "path": o.get("path"), "target_unit": unit,
                           "target_cell": None if target is None or unit else list(target),
                           "ability": o.get("ability"), "item": o.get("item")})
        self.client.orders[self.unit_id] = orders
        return super().act(obs)


class RehearsalAgent(ModelSeriesAgent):
    """ModelSeriesAgent whose decisions come from a script."""

    def __init__(self, style, client, model, **kw):
        super().__init__(client, model, **kw)
        self.style, self.kw = style, kw

    def fresh(self):
        return RehearsalAgent(self.style, self.client, self.model, **self.kw)

    def begin_match(self, match_index, memory):
        self.controller = ScriptedSeat(self.style, self.client, self.model, memory=memory,
                                       tag={"match": match_index + 1})
        return self.controller


def totals(rows: list) -> dict:
    kinds = {}
    for r in rows:
        k = kinds.setdefault(r["kind"], {"calls": 0, "usd": 0.0})
        k["calls"] += 1
        k["usd"] += r["cost"]
    return {"calls": len(rows), "usd": sum(r["cost"] for r in rows),
            "usd_high": sum(r["high"] for r in rows), "by_kind": kinds}

"""Spending ledger for paid model calls.

Every call is reserved against a hard cumulative limit *before* it is sent
(worst case: all input at the uncached price plus max_tokens of output) and
recorded from the API's own usage block afterwards. If a model has no price
entry, or a response has no usage, the ledger refuses to continue: spend that
cannot be tracked is treated as a stop condition, not as zero.

The ledger file contains no credentials.
"""
from __future__ import annotations

import functools
import json
import os
import threading
import time
from pathlib import Path

from mobabench.sim.runner import FatalControllerError

ROOT = Path(__file__).resolve().parents[3]
LEDGER_PATH = ROOT / "runs" / "api" / "ledger.json"
HARD_LIMIT_USD = 10.00

# USD per million tokens, from Anthropic's price list as of 2026-11-03 (Haiku 5.5's cache-read
# price as of 2026-12-21, for prompts up to 100,000 tokens). Check current prices before relying
# on the ledger. cache_write is the 5-minute rate (1.25x input).
PRICES = {
    "claude-opus-5-5": {"input": 4.00, "output": 20.00, "cache_read": 0.20, "cache_write": 5.00},
    "claude-sonnet-5-5": {"input": 2.00, "output": 10.00, "cache_read": 0.10, "cache_write": 2.50},
    "claude-haiku-5-5": {"input": 0.10, "output": 0.50, "cache_read": 0.01, "cache_write": 0.125},
    "claude-fable-5-2": {"input": 8.00, "output": 40.00, "cache_read": 0.20, "cache_write": 10.00},
}


class BudgetError(FatalControllerError):
    """Raised when a call would exceed the limit or spend cannot be tracked. Stops the run."""


def cost_usd(model: str, usage: dict) -> float:
    if model not in PRICES:
        raise BudgetError(f"no price entry for model {model!r}; refusing to spend untracked money")
    p = PRICES[model]
    try:
        tokens_in = int(usage["input_tokens"])
        tokens_out = int(usage["output_tokens"])
    except (KeyError, TypeError, ValueError):
        raise BudgetError("response usage is missing input/output token counts")
    cache_read = int(usage.get("cache_read_input_tokens") or 0)
    cache_write = int(usage.get("cache_creation_input_tokens") or 0)
    return (tokens_in * p["input"] + tokens_out * p["output"]
            + cache_read * p["cache_read"] + cache_write * p["cache_write"]) / 1_000_000


def worst_case_usd(model: str, est_input_tokens: int, max_tokens: int) -> float:
    if model not in PRICES:
        raise BudgetError(f"no price entry for model {model!r}")
    p = PRICES[model]
    return (est_input_tokens * max(p["input"], p["cache_write"]) + max_tokens * p["output"]) / 1_000_000


def estimate_tokens(text: str) -> int:
    """Pessimistic offline estimate."""
    return len(text) // 2 + 16


def _locked(method):
    @functools.wraps(method)
    def inner(self, *args, **kwargs):
        with self._lock:
            return method(self, *args, **kwargs)
    return inner


class Ledger:
    def __init__(self, path: Path = LEDGER_PATH, limit_usd: float = HARD_LIMIT_USD):
        self.path = Path(path)
        self._lock = threading.RLock()   # seats of one boundary call concurrently
        self.limit = min(float(limit_usd), HARD_LIMIT_USD)
        self.data = {"limit_usd": self.limit, "spent_usd": 0.0, "reserved_usd": 0.0,
                     "calls": 0, "failed_calls": 0, "by_model": {}, "by_batch": {}}
        if self.path.exists():
            saved = json.loads(self.path.read_text(encoding="utf-8"))
            self.data.update(saved)
            self.data["limit_usd"] = self.limit
            self.data["reserved_usd"] = 0.0  # reservations never survive a restart

    # -- queries ---------------------------------------------------------
    @property
    def spent(self) -> float:
        return float(self.data["spent_usd"])

    @property
    def remaining(self) -> float:
        return self.limit - self.spent - float(self.data["reserved_usd"])

    def summary(self) -> dict:
        return {k: self.data[k] for k in ("limit_usd", "spent_usd", "calls", "failed_calls",
                                          "by_model", "by_batch")}

    # -- mutation --------------------------------------------------------
    def _save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.data, indent=1), encoding="utf-8")
        os.replace(tmp, self.path)

    def reserve(self, model: str, est_input_tokens: int, max_tokens: int) -> float:
        """Hold the worst-case cost of one call; raises if it would cross the limit."""
        hold = worst_case_usd(model, est_input_tokens, max_tokens)
        with self._lock:
            if hold > self.remaining + 1e-12:
                raise BudgetError(
                    f"call could cost up to ${hold:.4f} but only ${self.remaining:.4f} of the "
                    f"${self.limit:.2f} limit remains (spent ${self.spent:.4f})")
            self.data["reserved_usd"] = float(self.data["reserved_usd"]) + hold
        return hold

    @_locked
    def settle_unconfirmed(self, hold: float, model: str, batch: str = "") -> float:
        """The request was sent but no usable response came back, so it may have
        been billed. Count the whole reservation as spent (upper bound)."""
        self.data["reserved_usd"] = max(0.0, float(self.data["reserved_usd"]) - hold)
        self.data["spent_usd"] = round(self.spent + hold, 8)
        self.data["failed_calls"] += 1
        self.data["unconfirmed_usd"] = round(float(self.data.get("unconfirmed_usd", 0.0)) + hold, 8)
        row = self.data["by_batch"].setdefault(batch or "unlabelled", {
            "calls": 0, "usd": 0.0, "input_tokens": 0, "output_tokens": 0,
            "cache_read_tokens": 0, "cache_write_tokens": 0})
        row["usd"] = round(row["usd"] + hold, 8)
        self._save()
        return hold

    @_locked
    def settle(self, hold: float, model: str, usage: dict | None, batch: str = "") -> float:
        """Release a reservation and record actual spend. `usage=None` means the
        request failed before any billable response was produced."""
        self.data["reserved_usd"] = max(0.0, float(self.data["reserved_usd"]) - hold)
        if usage is None:
            self.data["failed_calls"] += 1
            self._save()
            return 0.0
        spent = cost_usd(model, usage)
        self.data["spent_usd"] = round(self.spent + spent, 8)
        self.data["calls"] += 1
        for key, name in (("by_model", model), ("by_batch", batch or "unlabelled")):
            row = self.data[key].setdefault(name, {"calls": 0, "usd": 0.0, "input_tokens": 0,
                                                   "output_tokens": 0, "cache_read_tokens": 0,
                                                   "cache_write_tokens": 0})
            row["calls"] += 1
            row["usd"] = round(row["usd"] + spent, 8)
            row["input_tokens"] += int(usage.get("input_tokens") or 0)
            row["output_tokens"] += int(usage.get("output_tokens") or 0)
            row["cache_read_tokens"] += int(usage.get("cache_read_input_tokens") or 0)
            row["cache_write_tokens"] += int(usage.get("cache_creation_input_tokens") or 0)
        self.data["updated"] = time.strftime("%Y-%m-%dT%H:%M:%S")
        self._save()
        return spent

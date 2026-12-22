"""Claude API access for benchmark participants: one clean-context call at a time.

Guarantees:
* every call is independent (no conversation history, no tools, no shared state);
* the prompt is built by the caller from player-visible data only; this module
  never sees a Sim, a scenario's `meta`, a score or another branch;
* every attempt is reserved in the spending ledger before it is sent and
  settled from the API's own usage afterwards; an attempt whose billing status
  is unknown (timeout or dropped connection after sending) is charged at its
  worst case, so the ledger can only over-count;
* requests, responses, token usage, cost and latency are logged; credentials
  never are (the SDK reads them from the environment and this module never
  touches headers or key material).

Server-side model fallbacks are deliberately NOT enabled: a benchmark result
must be attributable to exactly one model. A refusal is recorded as a refusal.
"""
from __future__ import annotations

import hashlib
import json
import os
import threading
import time
from pathlib import Path

from mobabench.sim.runner import FatalControllerError

from .budget import BudgetError, Ledger, estimate_tokens

ROOT = Path(__file__).resolve().parents[3]
API_DIR = ROOT / "runs" / "api"
BUSY_ATTEMPTS = 6        # rate limited or overloaded: not billed, so worth waiting for
UNCONFIRMED_ATTEMPTS = 2 # timed out: each one is charged at its worst case


class ModelCallError(RuntimeError):
    """Infrastructure failure of one call (not a game result)."""


class ModelSetupError(ModelCallError, FatalControllerError):
    """The API rejected the request itself (credentials, credit, model, parameters):
    every further call would fail the same way, so the run must stop."""


def _sdk():
    import anthropic          # optional dependency: pip install anthropic
    return anthropic


def credentials_available() -> bool:
    """Is there a key, a token or a stored sign-in where the SDK would look for one?"""
    if os.environ.get("ANTHROPIC_API_KEY") or os.environ.get("ANTHROPIC_AUTH_TOKEN"):
        return True
    if os.environ.get("ANTHROPIC_CONFIG_DIR"):
        base = Path(os.environ["ANTHROPIC_CONFIG_DIR"])
    elif os.name == "nt" and os.environ.get("APPDATA"):
        base = Path(os.environ["APPDATA"]) / "Anthropic"
    else:
        base = Path.home() / ".config" / "anthropic"
    return any((base / "credentials").glob("*.json"))


def _retry_wait(exc, attempt: int) -> float:
    try:
        return min(60.0, max(0.5, float(exc.response.headers.get("retry-after"))))
    except (AttributeError, TypeError, ValueError):
        return min(60.0, 2.0 * 2 ** attempt)


class ModelClient:
    def __init__(self, batch: str, ledger: Ledger | None = None, log_dir: Path | None = None,
                 timeout_s: float = 180.0):
        self.batch = batch
        self.ledger = ledger or Ledger()
        self.log_dir = Path(log_dir or (API_DIR / batch))
        self.log_dir.mkdir(parents=True, exist_ok=True)
        self.timeout_s = timeout_s
        self._client = None
        self._lock = threading.Lock()

    def _api(self):
        anthropic = _sdk()
        with self._lock:
            if self._client is None:
                # max_retries=0: each attempt must pass through the ledger, so the
                # bounded retries below are explicit instead of hidden inside the SDK.
                self._client = anthropic.Anthropic(max_retries=0, timeout=self.timeout_s)
            return self._client

    def _store_prompt(self, system: str, user: str) -> str:
        digest = hashlib.sha256((system + "\x1e" + user).encode("utf-8")).hexdigest()[:16]
        system_id = "system-" + hashlib.sha256(system.encode("utf-8")).hexdigest()[:16]
        folder = self.log_dir / "prompts"
        with self._lock:
            folder.mkdir(parents=True, exist_ok=True)
            if not (folder / f"{system_id}.txt").exists():      # shared by every call of a match
                (folder / f"{system_id}.txt").write_text(system, encoding="utf-8")
            if not (folder / f"{digest}.json").exists():
                (folder / f"{digest}.json").write_text(
                    json.dumps({"system_id": system_id, "user": user}, indent=1), encoding="utf-8")
        return digest

    def _log(self, record: dict) -> None:
        with self._lock, (self.log_dir / "calls.jsonl").open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(record, separators=(",", ":")) + "\n")

    def call(self, *, model: str, system: str, user: str, schema: dict, tag: dict,
             max_tokens: int = 4000, effort: str = "medium") -> dict:
        """One structured-output request. Returns the call record:
        {ok, parsed, text, stop_reason, usage, cost_usd, latency_s, ...}.
        Raises BudgetError when the limit would be crossed (nothing is sent)."""
        anthropic = _sdk()
        est_in = estimate_tokens(system) + estimate_tokens(user) + estimate_tokens(json.dumps(schema))
        prompt_id = self._store_prompt(system, user)
        last_error, unconfirmed = None, 0
        for attempt in range(1, BUSY_ATTEMPTS + 1):
            hold = self.ledger.reserve(model, est_in, max_tokens)   # may raise BudgetError
            started = time.time()
            record = {"batch": self.batch, "tag": tag, "model_requested": model, "effort": effort,
                      "max_tokens": max_tokens, "prompt_id": prompt_id, "attempt": attempt,
                      "started": time.strftime("%Y-%m-%dT%H:%M:%S")}
            try:
                response = self._api().messages.create(
                    model=model,
                    max_tokens=max_tokens,
                    system=[{"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}],
                    messages=[{"role": "user", "content": user}],
                    output_config={"effort": effort,
                                   "format": {"type": "json_schema", "schema": schema}},
                )
            except (anthropic.APITimeoutError, anthropic.APIConnectionError) as exc:
                # The request may have been processed and billed: charge the worst case.
                spent = self.ledger.settle_unconfirmed(hold, model, self.batch)
                record.update(ok=False, error=type(exc).__name__, billing="unconfirmed_worst_case",
                              cost_usd=spent, latency_s=round(time.time() - started, 3))
                self._log(record)
                last_error, unconfirmed = exc, unconfirmed + 1
                if unconfirmed >= UNCONFIRMED_ATTEMPTS:
                    break
                continue
            except (anthropic.RateLimitError, anthropic.InternalServerError,
                    anthropic.RequestTimeoutError, anthropic.ConflictError) as exc:
                self.ledger.settle(hold, model, None, self.batch)   # rejected before billing
                record.update(ok=False, error=type(exc).__name__, billing="not_billed",
                              cost_usd=0.0, latency_s=round(time.time() - started, 3))
                self._log(record)
                last_error = exc
                if attempt < BUSY_ATTEMPTS:
                    time.sleep(_retry_wait(exc, attempt))
                continue
            except anthropic.APIStatusError as exc:
                self.ledger.settle(hold, model, None, self.batch)
                record.update(ok=False, error=type(exc).__name__, status=exc.status_code,
                              detail=str(exc.message)[:300], billing="not_billed", cost_usd=0.0,
                              latency_s=round(time.time() - started, 3))
                self._log(record)
                raise ModelSetupError(f"{type(exc).__name__} ({exc.status_code}): {exc.message}") from exc
            usage = response.usage.to_dict() if response.usage is not None else None
            if usage is None:
                self.ledger.settle_unconfirmed(hold, model, self.batch)
                raise BudgetError("response carried no usage block; spend cannot be tracked")
            spent = self.ledger.settle(hold, model, usage, self.batch)
            text = next((b.text for b in response.content if b.type == "text"), "")
            parsed, parse_error = None, None
            if response.stop_reason == "end_turn":
                try:
                    parsed = json.loads(text)
                except ValueError as exc:
                    parse_error = str(exc)[:200]
            record.update(
                ok=parsed is not None, model_served=response.model, response_id=response.id,
                request_id=getattr(response, "_request_id", None), stop_reason=response.stop_reason,
                stop_category=getattr(getattr(response, "stop_details", None), "category", None),
                usage=usage, cost_usd=round(spent, 8), latency_s=round(time.time() - started, 3),
                text=text, parsed=parsed, parse_error=parse_error,
                spent_total_usd=round(self.ledger.spent, 6))
            self._log(record)
            return record
        raise ModelCallError(f"call failed after retry: {type(last_error).__name__}")

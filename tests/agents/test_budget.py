"""The spending ledger must make the $10 limit impossible to cross and never lose track."""
from __future__ import annotations

import json

import pytest

from mobabench.agents.budget import (HARD_LIMIT_USD, PRICES, BudgetError, Ledger, cost_usd,
                                     worst_case_usd)

USAGE = {"input_tokens": 4000, "output_tokens": 1000, "cache_read_input_tokens": 0,
         "cache_creation_input_tokens": 0}


def test_cost_matches_the_price_table():
    assert cost_usd("claude-opus-5-5", USAGE) == pytest.approx(4000 * 4e-6 + 1000 * 20e-6)
    assert cost_usd("claude-haiku-5-5", USAGE) == pytest.approx(4000 * 0.1e-6 + 1000 * 0.5e-6)


def test_unknown_model_or_missing_usage_is_a_stop_condition():
    with pytest.raises(BudgetError):
        cost_usd("some-future-model", USAGE)
    with pytest.raises(BudgetError):
        cost_usd("claude-opus-5-5", {"output_tokens": 5})
    with pytest.raises(BudgetError):
        worst_case_usd("some-future-model", 100, 100)


def test_limit_cannot_be_raised_above_the_authorised_ceiling(tmp_path):
    assert Ledger(tmp_path / "l.json", limit_usd=500).limit == HARD_LIMIT_USD


def test_reservation_blocks_the_call_that_could_cross_the_limit(tmp_path):
    ledger = Ledger(tmp_path / "l.json", limit_usd=0.10)
    hold = ledger.reserve("claude-opus-5-5", 4000, 2000)       # worst case 0.02 + 0.04
    assert hold == pytest.approx(4000 * 5e-6 + 2000 * 20e-6)
    with pytest.raises(BudgetError):
        ledger.reserve("claude-opus-5-5", 4000, 2000)          # second hold would exceed 0.10
    spent = ledger.settle(hold, "claude-opus-5-5", USAGE, "t")
    assert spent <= hold
    assert ledger.spent == pytest.approx(spent)
    ledger.reserve("claude-opus-5-5", 4000, 2000)              # room again after settling


def test_actual_spend_never_exceeds_the_limit_over_many_calls(tmp_path):
    ledger = Ledger(tmp_path / "l.json", limit_usd=0.50)
    sent = 0
    with pytest.raises(BudgetError):
        for _ in range(1000):
            hold = ledger.reserve("claude-opus-5-5", 4000, 4000)
            ledger.settle(hold, "claude-opus-5-5", dict(USAGE, output_tokens=4000), "t")
            sent += 1
    assert 0 < sent < 1000
    assert ledger.spent <= 0.50


def test_unconfirmed_attempt_is_charged_at_worst_case_and_persisted(tmp_path):
    path = tmp_path / "l.json"
    ledger = Ledger(path, limit_usd=1.0)
    hold = ledger.reserve("claude-sonnet-5-5", 3000, 1000)
    ledger.settle_unconfirmed(hold, "claude-sonnet-5-5", "t")
    assert ledger.spent == pytest.approx(hold)
    reloaded = Ledger(path, limit_usd=1.0)
    assert reloaded.spent == pytest.approx(hold)
    assert reloaded.data["unconfirmed_usd"] == pytest.approx(hold)


def test_ledger_file_holds_no_credentials(tmp_path):
    path = tmp_path / "l.json"
    ledger = Ledger(path)
    ledger.settle(ledger.reserve("claude-haiku-5-5", 100, 100), "claude-haiku-5-5", USAGE, "t")
    text = path.read_text()
    assert "sk-ant" not in text and "api_key" not in text.lower() and "authorization" not in text.lower()
    assert set(json.loads(text)["by_model"]) == {"claude-haiku-5-5"}
    assert all(set(p) == {"input", "output", "cache_read", "cache_write"} for p in PRICES.values())

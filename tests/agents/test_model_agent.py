"""Model-seat plumbing, tested with a stub client: no network, no spend."""
from __future__ import annotations

import copy
import json

import pytest

from mobabench.agents import prompt
from mobabench.agents.budget import BudgetError
from mobabench.agents.model_agent import ModelController, ModelSeriesAgent
from mobabench.agents.learners import FixedAgent
from mobabench.agents.series import play_match, run_series
from mobabench.agents.series_world import WORLD_A, Hold

FORBIDDEN = ("series-world", "series_fixture", "series-fixture", '"meta"', '"seed"', "variant",
             "policy", "controllers", "ruleset_hash")


class StubClient:
    """Plays 'walk to the beacon' and records every prompt it is shown."""

    def __init__(self, fail_after=None):
        self.seen, self.fail_after = [], fail_after

    def call(self, *, model, system, user, schema, tag, max_tokens=0, effort="medium"):
        self.seen.append({"system": system, "user": user, "tag": tag})
        if self.fail_after is not None and len(self.seen) > self.fail_after:
            raise BudgetError("limit reached")
        if tag["kind"] == "memory":
            return {"ok": True, "parsed": {"memory": "beacon is at 4,4; walking there wins"}}
        return {"ok": True, "parsed": {
            "orders": [{"at": 0, "kind": "move", "path": [[4, 4]], "target_unit": None,
                        "target_cell": None, "ability": None}],
            "message": None, "notes": f"tick {tag['tick']}"}}


def test_model_seat_plays_through_the_ordinary_controller_interface():
    client = StubClient()
    sim, replay, errors = play_match(copy.deepcopy(WORLD_A),
                                     {"w1": ModelController(client, "stub-model"), "e1": Hold()})
    assert not errors and sim.result["winner"] == "west"
    assert len(client.seen) == WORLD_A["max_ticks"] // WORLD_A["decision_interval_ticks"]


def test_prompts_contain_only_player_visible_information():
    client = StubClient()
    play_match(copy.deepcopy(WORLD_A), {"w1": ModelController(client, "stub-model"), "e1": Hold()})
    for call in client.seen:
        text = call["system"] + call["user"]
        for word in FORBIDDEN:
            assert word not in text, word
        assert "P-AAAA" in call["user"]                       # public id is fine
    assert "tick 0" in client.seen[1]["user"]                 # own notes come back
    assert client.seen[0]["system"] == client.seen[5]["system"]   # stable prefix (cacheable)


def test_series_memory_is_written_by_the_model_and_shown_next_match():
    client = StubClient()
    record = run_series(agents={"w1": ModelSeriesAgent(client, "stub-model"),
                                "e1": FixedAgent(Hold, "hold")},
                        scenario=WORLD_A, condition="asymmetric", n_matches=2, out_dir=False)
    assert [m["u"]["west"] for m in record["matches"]] == [1.0, 1.0]
    memory_calls = [c for c in client.seen if c["tag"]["kind"] == "memory"]
    assert len(memory_calls) == 2
    for call in memory_calls:
        for word in FORBIDDEN:
            assert word not in call["user"], word
    first_of_match_2 = next(c for c in client.seen if c["tag"]["kind"] == "decision" and c["tag"]["match"] == 2)
    assert "beacon is at 4,4" in first_of_match_2["user"]
    first_of_match_1 = next(c for c in client.seen if c["tag"]["kind"] == "decision")
    assert "EARLIER MATCHES" not in first_of_match_1["user"]


def test_budget_stop_aborts_the_match_instead_of_playing_on():
    with pytest.raises(BudgetError):
        play_match(copy.deepcopy(WORLD_A),
                   {"w1": ModelController(StubClient(fail_after=3), "stub-model"), "e1": Hold()})


def test_answer_schemas_are_closed_and_translation_does_not_repair():
    for schema in (prompt.ONE_DECISION_SCHEMA, prompt.INTERACTIVE_SCHEMA):
        assert schema["additionalProperties"] is False
        assert set(schema["required"]) == set(schema["properties"])
    bad = {"orders": [{"at": 0, "kind": "cast", "path": None, "target_unit": None,
                       "target_cell": None, "ability": "no_such"}], "message": None, "notes": ""}
    assert prompt.to_engine_action(bad)["orders"] == [{"at": 0, "kind": "cast", "ability": "no_such"}]
    json.dumps(prompt.INTERACTIVE_SCHEMA)

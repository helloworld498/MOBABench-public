"""Participant mode: a human tester cannot browse blind scenarios, pairs or replays."""
import pytest

from mobabench.server import app
from mobabench.server.store import ScenarioStore


@pytest.fixture
def participant(monkeypatch):
    monkeypatch.setattr(app, "PARTICIPANT", True)


def _blind_replay_ids():
    return [r["id"] for r in app.REPLAYS.listing() if r["blind"]]


def test_blind_replays_and_pairs_are_hidden(participant):
    if not _blind_replay_ids():
        pytest.skip("no saved replays of blind pairs")
    assert not any(r["blind"] for r in app.replay_listing())
    with pytest.raises(app.ApiError) as err:
        app._guard_blind_replay(_blind_replay_ids()[0])
    assert err.value.status == 403


def test_evaluator_mode_still_sees_them():
    assert any(r["blind"] for r in app.replay_listing())
    app._guard_blind_replay(_blind_replay_ids()[0])          # no error


def test_random_draw_never_serves_both_variants_of_a_pair():
    store = ScenarioStore()
    pairs = [store.get("random:transfer")["meta"]["pair"] for _ in range(40)]
    assert len(set(pairs)) == 40

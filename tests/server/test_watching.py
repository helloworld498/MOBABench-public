"""What a viewer gets beside the board: hero statistics, and long replays that open part by part."""
from __future__ import annotations

import json

import pytest

from mobabench.match import build_match
from mobabench.match.baselines import make_player
from mobabench.server import app
from mobabench.server.growing import Shelf
from mobabench.sim import frames_from_replay, run_episode
from mobabench.sim.tally import Tally


@pytest.fixture(scope="module")
def match():
    """A minute and a half on the three-lane map: long enough for kills, last hits and several answers."""
    sc, rs = build_match("bastion75", time_cap_ticks=900)
    style = {"w": "rotator", "e": "pusher"}
    heroes = [u["id"] for u in sc["units"] if u.get("kind", "hero") == "hero"]
    seen = {}
    replay = run_episode(sc, {u: make_player(style[u[0]]) for u in heroes}, ruleset=rs, on_window=lambda sim: seen.update(sim=sim))
    return replay, seen["sim"]


@pytest.fixture(scope="module")
def frames(match):
    """All frames of each view, made the direct way."""
    return {view: frames_from_replay(match[0], view, app.frame_step(match[0], None)) for view in ("spectator", "west", "east")}


@pytest.fixture(scope="module")
def shelf():
    return Shelf()


def payload(*args):
    out = app.growing_payload(*args)
    return out if isinstance(out, dict) else json.loads(out.encode())


@pytest.fixture
def served(match, shelf, monkeypatch):
    monkeypatch.setattr(app.REPLAYS, "load", lambda rid: match[0])
    monkeypatch.setattr(app, "GROWING", shelf)


def test_hero_statistics_add_up_to_what_the_engine_counts(match, frames):
    sim, last = match[1], frames["spectator"][-1]
    heroes, stats = last["heroes"], last["match"]["stats"]
    assert set(heroes) == set(sim.hero_ids)
    for uid, row in heroes.items():
        m = sim.units[uid].m
        assert (row["kills"], row["deaths"], row["assists"]) == (m["kills"], m["deaths"], m["assists"])
    for team in ("west", "east"):
        mine = [r for u, r in heroes.items() if sim.units[u].team == team]
        assert sum(r["gold_earned"] for r in mine) == stats[team]["gold_earned"]
        assert sum(r["last_hits"] for r in mine) > 0
    assert sum(r["hero_damage"] for r in heroes.values()) <= sum(r["damage_taken"] for r in heroes.values())


def test_a_team_view_has_only_kills_and_deaths_of_the_enemy(match, frames):
    sim = match[1]
    for frame in frames["west"][::20]:
        for uid, row in frame["heroes"].items():
            assert (set(row) == {"kills", "deaths"}) == (sim.units[uid].team == "east")


def test_statistics_are_no_part_of_the_match(match):
    sim = match[1]
    before = sim.state_hash()
    Tally(sim).view(sim, "west")
    assert sim.state_hash() == before
    assert "heroes" not in sim.observe("w1")


@pytest.mark.parametrize("view", ["spectator", "west", "east"])
def test_the_parts_of_a_long_replay_are_its_frames(served, frames, monkeypatch, view):
    monkeypatch.setattr(app, "replay_frames", lambda rid, v, every=None: frames[v])
    got, part = [], {"complete": False}
    while not part["complete"]:
        part = payload("m", view, len(got))
        assert part["from"] == len(got) and ("static" in part) == (not got)
        got += part["frames"]
    assert got == json.loads(json.dumps(frames[view]))
    whole = app.replay_payload("m", view)
    assert part["markers"] == whole["markers"] and part["explanation"] == whole["explanation"]
    assert part["result"] == whole["result"]


def test_an_unknown_view_is_refused(served):
    with pytest.raises(app.ApiError) as err:
        app.growing_payload("m", "nobody", 0)
    assert err.value.status == 400


def test_a_replay_that_is_no_match_comes_whole():
    part = payload("handmade-side-passage-A__bots", "spectator", 0)
    assert "complete" not in part and part["frames"] and part["static"]

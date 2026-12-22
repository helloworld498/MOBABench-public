"""Watching a match while it is played: files, server payloads, isolation from the match."""
from __future__ import annotations

import json
import os
import time

import pytest

from mobabench.agents.dryrun import RehearsalClient, ScriptedSeat
from mobabench.match import build_match
from mobabench.match.baselines import make_player
from mobabench.server import app, live
from mobabench.sim import Sim, frames_from_replay, run_episode, verify_replay

SEATS = ["w1", "w2", "w3", "e1", "e2", "e3"]


def played(tmp_path, on_window=None, cap=200, model=False):
    sc, rs = build_match("splitfork", time_cap_ticks=cap)
    client = RehearsalClient()
    seats = {u: ScriptedSeat("sieger", client) if model else make_player("sieger") for u in SEATS}
    return run_episode(sc, seats, ruleset=rs, on_window=on_window)


def test_a_viewer_that_polls_sees_exactly_the_replay_frames(tmp_path, monkeypatch):
    writer, store = live.LiveWriter("demo", tmp_path), live.LiveStore(tmp_path)
    monkeypatch.setattr(app, "LIVE", store)
    got = {"spectator": [], "west": []}

    def on_window(sim):
        writer.window(sim, controllers={"w1": "me"})
        if sim.tick % 30 == 0:                                   # polls less often than it is written
            for view, frames in got.items():
                part = app.live_payload("demo", view, len(frames))
                assert part["status"] == "live" and part["result"] is None
                assert ("static" in part) == (not frames)
                frames += part["frames"]
            assert store.listing()[0]["tick"] == sim.tick
    replay = played(tmp_path, on_window)
    writer.end(replay["result"], "demo-replay")
    for view, frames in got.items():
        last = app.live_payload("demo", view, len(frames))
        assert last["status"] == "finished" and last["replay"] == "demo-replay" and last["result"]
        assert frames + last["frames"] == frames_from_replay(replay, view, live.FRAME_TICKS)
    assert replay["final_hash"] == played(tmp_path)["final_hash"]          # watching changes nothing
    with pytest.raises(app.ApiError):
        app.live_payload("demo", "nobody", 0)
    with pytest.raises(KeyError):
        app.live_payload("missing", "spectator", 0)


def test_what_a_model_writes_is_shown_and_a_team_view_hides_the_enemy(tmp_path):
    writer, store = live.LiveWriter("m", tmp_path), live.LiveStore(tmp_path)
    replay = played(tmp_path, writer.window, cap=30, model=True)
    assert verify_replay(replay)["ok"]
    everyone = store.read("m", "spectator", 0)["frames"][-1]["thoughts"]
    assert set(everyone) == set(SEATS) and everyone["w1"]["notes"] == "n" * 400
    assert set(store.read("m", "west", 0)["frames"][-1]["thoughts"]) == {"w1", "w2", "w3"}


def test_notes_never_reach_another_player():
    sim = Sim(*build_match("splitfork"))
    for u in SEATS:
        sim.submit(u, {"orders": [], "message": None, "notes": f"SECRET-{u}"})
    sim.advance_window()
    assert not any("SECRET" in json.dumps(sim.observe(u)) for u in SEATS)


def test_half_written_lines_stalled_runs_and_disk_errors(tmp_path, monkeypatch):
    writer, store = live.LiveWriter("a", tmp_path), live.LiveStore(tmp_path)
    sims = [Sim(*build_match("splitfork")) for _ in range(2)]
    for sim in sims:                                             # a second match gets its own file
        sim.advance_window()
        writer.window(sim)
    assert {r["id"] for r in store.listing()} == {"a", "a-2"}
    path = tmp_path / "a.jsonl"
    with path.open("ab") as fh:
        fh.write(b'{"window": {"ti')
    assert len(store.read("a", "spectator", 0)["frames"]) == 3
    old = time.time() - live.STALLED_S - 5
    os.utime(path, (old, old))
    assert store.read("a", "spectator", 0)["status"] == "stalled"
    writer.end({"winner": None, "tick": 10}, None)
    older = time.time() - live.KEEP_S - 5
    for p in tmp_path.glob("*.jsonl"):
        os.utime(p, (older, older))
    live.LiveWriter("b", tmp_path)                               # only the finished one is cleared away
    assert [p.name for p in tmp_path.glob("*.jsonl")] == ["a.jsonl"]
    blocked = tmp_path / "file"
    blocked.write_text("x")
    live.LiveWriter("c", blocked).window(sims[0])                # not a folder: the match goes on


@pytest.mark.parametrize("version", ["m2", "m3"])
def test_a_forked_lane_match_starts_from_exactly_the_recorded_state(version):
    from mobabench.match.cli import play
    from mobabench.server.sessions import SessionManager
    replay, _ = play("splitfork", "pusher", "rotator", cap=1000, seed=77, version=version)
    assert any(e["unit"] in SEATS for f in frames_from_replay(replay) for e in f["events"] if e["type"] == "death")
    was = replayed(replay, 900)
    now = SessionManager(None).fork(replay, "demo", 900, "w1")
    assert (now.sim.tick, now.sim.seed) == (900, 77)
    for u in was.order_ids:
        assert [getattr(was.units[u], k) for k in ("pos", "hp", "m")] == [
            getattr(now.sim.units[u], k) for k in ("pos", "hp", "m")], u
    assert {type(c.fallback).__name__ for c in now.controllers.values()} == {"Pusher", "Rotator"}   # they play on


def replayed(replay, tick):
    h = replay["header"]
    sim = Sim(h["scenario"], h["ruleset"], h["seed"])
    for window in replay["windows"][:tick // 10]:
        sim.load_window(window)
        sim.advance_window()
    return sim

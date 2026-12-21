"""Replay verification and frame regeneration by re-simulation.

A replay is canonical without frames: header (ruleset data, scenario, seed),
the accepted orders of every decision window and a state hash per window.
"""
from __future__ import annotations

from .engine import Sim


def _sim_from(replay: dict) -> Sim:
    header = replay["header"]
    return Sim(header["scenario"], header["ruleset"], header.get("seed", 0))


def verify_replay(replay: dict) -> dict:
    """Re-simulate from accepted orders only; compare every window hash and the result."""
    sim = _sim_from(replay)
    header = replay["header"]
    mismatches = []
    if sim.ruleset["hash"] != header.get("ruleset_hash"):
        mismatches.append({"what": "ruleset_hash", "expected": header.get("ruleset_hash"),
                           "got": sim.ruleset["hash"]})
    if sim.state_hash() != replay.get("initial_hash"):
        mismatches.append({"what": "initial_hash", "expected": replay.get("initial_hash"),
                           "got": sim.state_hash()})
    checked = 0
    for i, rec in enumerate(replay["windows"]):
        if sim.done or sim.tick != rec["tick"]:
            mismatches.append({"what": "window_tick", "window": i, "expected": rec["tick"],
                               "got": sim.tick})
            break
        sim.load_window({"accepted": rec["accepted"], "messages": rec.get("messages", [])})
        sim.advance_window()
        got = sim.state_hash()
        checked += 1
        if got != rec["hash"] or sim.tick != rec.get("end_tick", sim.tick):
            mismatches.append({"what": "window_hash", "window": i, "tick": rec["tick"],
                               "expected": rec["hash"], "got": got})
            break
    result_match = sim.result == replay.get("result")
    if not result_match and not mismatches:
        mismatches.append({"what": "result", "expected": replay.get("result"),
                           "got": sim.result})
    return {
        "ok": not mismatches and result_match,
        "windows_checked": checked,
        "result_match": result_match,
        "result": sim.result,
        "final_tick": sim.tick,
        "mismatches": mismatches,
    }


def frames_from_replay(replay: dict, view: str = "spectator", every: int = 1) -> list:
    """One frame for the initial state and one after every tick, for `view`.

    `view` is "spectator" or a team name. Frame `tick` is the time of the state
    shown; its `events` are those of the tick that produced it (labelled tick-1).
    With `every` > 1 only every n-th tick (and the last) yields a frame, and that
    frame's `events` cover all ticks since the previous frame (long matches).
    """
    sim = _sim_from(replay)
    if view != "spectator" and view not in sim.teams:
        raise ValueError("unknown view %r" % view)
    team = None if view == "spectator" else view

    def grab(s):
        if every > 1 and s.tick % every and not s.done:
            return
        if every > 1:
            s._ev_tick_start = mark[0]
            mark[0] = len(s.events)
        frames.append(s.spectator_frame() if team is None else s.team_frame(team))

    mark = [0]

    frames: list = []
    grab(sim)
    for rec in replay["windows"]:
        if sim.done:
            break
        sim.load_window(rec)
        sim.advance_window(on_tick=grab)
    return frames

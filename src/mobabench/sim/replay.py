"""Replay verification and frame regeneration by re-simulation.

A replay is canonical without frames: header (ruleset data, scenario, seed),
the accepted orders of every decision window and a state hash per window.
"""
from __future__ import annotations

from .engine import Sim
from .tally import Tally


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


class FrameFeed:
    """Frames of a match rebuilt window by window from its recorded orders.

    One frame for the initial state and one after every tick, for each of `views` ("spectator"
    or a team name). Frame `tick` is the time of the state shown; its `events` are those of the
    tick that produced it (labelled tick-1). With `every` > 1 only every n-th tick (and the last)
    yields a frame, and that frame's `events` cover all ticks since the previous frame.
    `thoughts` holds what each hero last wrote (message and private notes) where the record has it;
    a team's view has only its own. `heroes` counts what each hero of a match has done (see Tally).
    """

    def __init__(self, header: dict, views=("spectator",), every: int = 1):
        self.sim = Sim(header["scenario"], header["ruleset"], header.get("seed", 0))
        for view in views:
            if view != "spectator" and view not in self.sim.teams:
                raise ValueError("unknown view %r" % view)
        self.every, self._mark, self._thoughts = every, 0, {}
        self.frames: dict[str, list] = {view: [] for view in views}
        self.tally = Tally(self.sim)
        self._grab(self.sim)

    def add(self, window: dict) -> None:
        for uid, action in (window.get("issued") or {}).items():
            said = {k: action[k] for k in ("message", "notes")
                    if isinstance(action, dict) and isinstance(action.get(k), str) and action[k]}
            if said:
                self._thoughts = {**self._thoughts, uid: {"tick": window["tick"], **said}}
        self.sim.load_window(window)
        self.sim.advance_window(on_tick=self._grab)

    def _grab(self, sim) -> None:
        self.tally.update(sim)
        if self.every > 1:
            if sim.tick % self.every and not sim.done:
                return
            sim._ev_tick_start = self._mark
            self._mark = len(sim.events)
        for view, frames in self.frames.items():
            frame = sim.spectator_frame() if view == "spectator" else sim.team_frame(view)
            seen = {uid: t for uid, t in self._thoughts.items()
                    if view in ("spectator", sim.units[uid].team)}
            if seen:
                frame["thoughts"] = seen
            if self.tally.on:
                frame["heroes"] = self.tally.view(sim, None if view == "spectator" else view)
            frames.append(frame)


def frames_from_replay(replay: dict, view: str = "spectator", every: int = 1) -> list:
    """All frames of a finished replay for one view (see FrameFeed)."""
    feed = FrameFeed(replay["header"], (view,), every)
    for rec in replay["windows"]:
        if feed.sim.done:
            break
        feed.add(rec)
    return feed.frames[view]

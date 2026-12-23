"""Interactive sessions: one human (or nobody) plus scripted controllers on one Sim.

The session never contains game logic. Per window it (1) asks every scripted
controller for an action from the same frozen state, (2) submits the human
action and the scripted actions, (3) advances the engine and collects the
per-tick frames the viewer is entitled to see.
"""
from __future__ import annotations

import threading
import time
import uuid

from .store import ReplayStore, seat_team


class HoldController:
    """Fallback when no policy library is installed."""
    label = "hold"

    def reset(self, static, unit_id):
        pass

    def act(self, obs):
        return {"orders": [{"at": 0, "kind": "hold"}]}


class RecordedController:
    """Replays the actions a unit issued in a saved replay, window by window,
    while keeping a live fallback controller in step so it can take over."""

    def __init__(self, actions: dict[int, dict | None], fallback):
        self.actions = actions
        self.fallback = fallback

    def reset(self, static, unit_id):
        self.fallback.reset(static, unit_id)

    def act(self, obs):
        live = self.fallback.act(obs)
        if obs["tick"] in self.actions:          # by tick: a dead unit is not asked
            return self.actions[obs["tick"]] or {"orders": []}
        return live


def policy_names() -> dict:
    try:
        from mobabench.eval import policies
        return {"opponents": policies.names("opponent"), "allies": policies.names("ally"),
                "seat": policies.names("seat")}
    except Exception:  # policy library not present yet
        return {"opponents": ["hold"], "allies": ["hold"], "seat": ["hold"]}


def make_policy(name: str | None):
    if not name or name == "hold":
        return HoldController()
    try:
        from mobabench.eval import policies
        return policies.make(name)
    except Exception:
        return HoldController()


class Session:
    def __init__(self, sid: str, scenario: dict, seat: str | None, controllers: dict,
                 labels: dict, extra: dict | None = None, ruleset: dict | None = None,
                 save_name: str | None = None, seed: int = 0):
        from mobabench.sim import Sim
        from mobabench.sim.tally import Tally
        self.sid = sid
        self.scenario = scenario
        self.seat = seat
        self.team = seat_team(scenario, seat)
        self.sim = Sim(scenario, ruleset, seed)
        self.tally = Tally(self.sim)
        self.save_name = save_name
        self.controllers = controllers
        self.labels = labels
        self.extra = dict(extra or {})
        self.lock = threading.Lock()
        self.touched = time.time()
        self.replay_id: str | None = None
        for uid, ctl in controllers.items():
            ctl.reset(self.sim.static_for(uid), uid)

    # -- views -----------------------------------------------------------
    def frame(self) -> dict:
        frame = self.sim.team_frame(self.team) if self.team else self.sim.spectator_frame()
        if self.tally.on:                    # for the person at the screen; never part of an observation
            self.tally.update(self.sim)
            frame["heroes"] = self.tally.view(self.sim, self.team)
        return frame

    def start_payload(self) -> dict:
        return {
            "session": self.sid,
            "seat": self.seat,
            "static": self._seat_static() if self.seat else self._spectator_static(),
            "obs": self.sim.observe(self.seat) if self.seat else None,
            "frame": self.frame(),
            "done": self.sim.done,
            "result": self.sim.result if self.sim.done else None,
        }

    def _seat_static(self) -> dict:
        static = dict(self.sim.static_for(self.seat))
        static["deadline_tick"] = self.scenario.get("max_ticks")   # also in obs.scenario
        return static

    def _spectator_static(self) -> dict:
        any_unit = self.sim.unit_ids()[0]
        static = dict(self.sim.static_for(any_unit))
        static.pop("your_unit", None)
        static.pop("your_team", None)
        static["opening_assignments"] = {}
        static["deadline_tick"] = self.scenario.get("max_ticks")
        return static

    # -- stepping --------------------------------------------------------
    def act(self, action: dict | None, store: ReplayStore) -> dict:
        with self.lock:
            self.touched = time.time()
            sim = self.sim
            if sim.done:
                return self._after([], [])
            # 1. every scripted controller decides from the same frozen state
            pending = {}
            for uid in sorted(self.controllers):
                obs = sim.observe(uid)
                if obs["you"].get("alive", True):
                    pending[uid] = self.controllers[uid].act(obs)
            # 2. submit (order of submission must not matter to the engine)
            feedback = []
            if self.seat:
                feedback = sim.submit(self.seat, action or {"orders": []})
            for uid, act in pending.items():
                sim.submit(uid, act or {"orders": []})
            # 3. advance one window, collecting what the viewer may see
            frames: list[dict] = []
            sim.advance_window(on_tick=lambda s: frames.append(self.frame()))
            if sim.done and self.replay_id is None:
                self.replay_id = self._save(store)
            return self._after(feedback, frames)

    def _after(self, feedback, frames) -> dict:
        sim = self.sim
        return {
            "feedback": feedback,
            "frames": frames,
            "obs": sim.observe(self.seat) if self.seat else None,
            "frame": self.frame(),
            "done": sim.done,
            "result": sim.result if sim.done else None,
            "replay_id": self.replay_id,
        }

    def _save(self, store: ReplayStore) -> str:
        replay = self.sim.replay(controllers=self.labels, extra=self.extra)
        seat_label = self.labels.get(self.seat, "bots") if self.seat else "bots"
        blind = self.scenario.get("meta", {}).get("blind")
        name = self.scenario.get("public_id") if blind else self.scenario["id"]   # no pair/variant in file names
        return store.save(replay, self.save_name or f"{name}__{seat_label}")

    def preview(self, path) -> dict:
        with self.lock:
            if not self.seat:
                return {"ok": False, "cells": [], "ticks": 0, "reason": "no_seat"}
            return self.sim.preview_path(self.seat, path)


class SessionManager:
    def __init__(self, store: ReplayStore, limit: int = 40):
        self.store = store
        self.limit = limit
        self.sessions: dict[str, Session] = {}
        self.lock = threading.Lock()

    def _add(self, session: Session) -> Session:
        with self.lock:
            if len(self.sessions) >= self.limit:
                oldest = min(self.sessions.values(), key=lambda s: s.touched)
                del self.sessions[oldest.sid]
            self.sessions[session.sid] = session
        return session

    def get(self, sid: str) -> Session:
        return self.sessions[sid]

    def create(self, scenario: dict, seat: str | None, opponent: str | None,
               ally: str | None, seat_policy: str | None = None) -> Session:
        seats = scenario.get("seats") or []
        if seat is not None and all(u["id"] != seat for u in scenario["units"]):
            raise KeyError(f"unknown seat {seat!r}")
        my_team = seat_team(scenario, seat) or seat_team(scenario, seats[0] if seats else None) or "west"
        controllers, labels = {}, {}
        for u in scenario["units"]:
            uid = u["id"]
            if uid == seat:
                labels[uid] = "human"
                continue
            if seat is None and uid in seats and seat_policy:
                name = seat_policy
            else:
                name = (ally if u["team"] == my_team else opponent) or "hold"
            controllers[uid] = make_policy(name)
            labels[uid] = name
        sid = uuid.uuid4().hex[:12]
        return self._add(Session(sid, scenario, seat, controllers, labels, {"session": sid}))

    def create_match(self, spec: dict, seat: str | None) -> Session:
        """A lane match: scripted lane bots on every hero except an optional human seat.
        spec: {map, west, east, start, heavy_lane}; styles come from mobabench.match.bots."""
        from mobabench.match import build_match
        from mobabench.match.bots import make_bot
        map_name = str(spec.get("map") or "splitfork")
        styles = {"west": str(spec.get("west") or "pusher"), "east": str(spec.get("east") or "rotator")}
        scenario, ruleset = build_match(map_name, heavy_lane=spec.get("heavy_lane") or None,
                                        start_mode=str(spec.get("start") or "base"))
        heroes = [u for u in scenario["units"] if u.get("kind", "hero") == "hero"]
        if seat is not None and all(u["id"] != seat for u in heroes):
            raise KeyError(f"unknown seat {seat!r}")
        controllers, labels = {}, {}
        for u in heroes:
            if u["id"] == seat:
                labels[u["id"]] = "human"
                continue
            controllers[u["id"]] = make_bot(styles[u["team"]])
            labels[u["id"]] = styles[u["team"]]
        sid = uuid.uuid4().hex[:12]
        who = "human" if seat else "bots"
        name = f"match-{map_name}-{styles['west']}-vs-{styles['east']}__{who}"
        return self._add(Session(sid, scenario, seat, controllers, labels,
                                 {"session": sid, "map": map_name, **styles}, ruleset, name,
                                 seed=uuid.uuid4().int % 10 ** 6))

    def fork(self, replay: dict, replay_id: str, tick: int, seat: str) -> Session:
        """Rebuild the saved encounter up to a decision boundary, then hand `seat` to a human."""
        from mobabench.match.baselines import make_player, player_names
        hdr = replay["header"]
        scenario = hdr["scenario"]
        interval = scenario.get("decision_interval_ticks", 10)
        n_windows = max(0, tick // interval)
        windows = replay.get("windows", [])[:n_windows]
        old_labels = hdr.get("controllers", {})
        controllers, labels = {}, {}
        seat_actions = []
        for u in scenario["units"]:
            if u.get("kind", "hero") != "hero":
                continue
            uid = u["id"]
            recorded = [(w.get("issued") or {}).get(uid) for w in windows]
            if uid == seat:
                seat_actions = recorded
                labels[uid] = "human"
                continue
            name = old_labels.get(uid, "hold")
            controllers[uid] = RecordedController(
                dict(zip((w["tick"] for w in windows), recorded)),
                make_player(name.rpartition(":")[2]) if name.rpartition(":")[2] in player_names()
                else make_policy(name))
            labels[uid] = name
        sid = uuid.uuid4().hex[:12]
        extra = {"session": sid, "forked_from": replay_id, "fork_tick": n_windows * interval}
        session = Session(sid, scenario, seat, controllers, labels, extra, hdr.get("ruleset"),
                          seed=hdr.get("seed", 0))
        for action in seat_actions:
            if session.sim.done:
                break
            session.act(action, self.store)
        return self._add(session)

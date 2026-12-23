"""The Sim: one deterministic simulation of one scenario under one ruleset.

Full state stays inside this object. Controllers only ever receive what
`observe.py` builds. The only inputs that change state are orders submitted at
decision boundaries; wall-clock time never enters.
"""
from __future__ import annotations

import copy

from . import observe, perception
from .abilities import expire, run_abilities
from .movement import run_movement
from .objectives import check_terminal, update_objectives
from .orders import check_order, deliver, parse_action, sanitize
from .ruleset import compile_kits, effective_stats, normalize_ruleset
from .rules_text import build_rules_text
from .state import build_state, state_hash

REPLAY_FORMAT = "mobabench-replay/0"


class Sim:
    def __init__(self, scenario: dict, ruleset: dict | None = None, seed: int = 0):
        self.ruleset = normalize_ruleset(ruleset)
        self.rules = self.ruleset["rules"]
        self.kits_raw = self.ruleset["kits"]
        self.kits = compile_kits(self.ruleset)
        self.scenario = copy.deepcopy(scenario)
        self.seed = int(seed)   # reserved for explicitly seeded execution noise (none in v0)
        self.tick = 0
        self.done = False
        self.result = None
        self.queue: dict = {}        # delivery tick -> {unit id: entry}
        self.inbox: list = []        # messages readable at the current boundary
        self.events: list = []       # (event dict, frozenset of teams, spectator flag)
        self.feedback: dict = {}
        self.controller_labels: dict = {}
        self._submitted: dict = {}
        self._bad_submits: list = []
        self._win = None
        self._windows: list = []
        self._trail: list = []
        self._ev_tick_start = 0
        self._ev_win_start = 0
        self._static: dict = {}
        self._rules_text = None
        self.moment = None           # while observations of one frozen state are built: parts they share
        build_state(self)
        self.feedback = {uid: [] for uid in self.hero_ids}
        perception.update(self, 0, initial=True)
        self._initial_hash = self.state_hash()

    # ------------------------------------------------------------- queries
    def unit_ids(self, team: str | None = None) -> list:
        """Controllable units (heroes), optionally of one team."""
        return [uid for uid in self.hero_ids if team is None or self.units[uid].team == team]

    def can_send(self, unit_id: str) -> bool:
        """May this hero's messages be delivered to its team?"""
        return self.senders is None or unit_id in self.senders[self.units[unit_id].team]

    def state_hash(self) -> str:
        return state_hash(self)

    def rules_text(self) -> str:
        if self._rules_text is None:
            self._rules_text = build_rules_text(self)
        return self._rules_text

    def static_for(self, unit_id: str) -> dict:
        if unit_id not in self._static:
            self._static[unit_id] = observe.build_static(self, unit_id)
        return copy.deepcopy(self._static[unit_id])

    def observe(self, unit_id: str) -> dict:
        return observe.build_observation(self, unit_id)

    def observe_all(self, unit_ids) -> dict:
        """Observations of several units at this moment; the same as separate calls, but faster."""
        self.moment = {}
        try:
            return {uid: observe.build_observation(self, uid) for uid in unit_ids}
        finally:
            self.moment = None

    def spectator_frame(self) -> dict:
        return observe.build_frame(self, None)

    def team_frame(self, team: str) -> dict:
        if team not in self.teams:
            raise ValueError("unknown team %r" % team)
        return observe.build_frame(self, team)

    def preview_path(self, unit_id: str, path) -> dict:
        """Route and travel time for a move order, from public terrain and the
        unit's own speed only (same pathing as the executor; units are ignored)."""
        unit = self.units.get(unit_id)
        if unit is None:
            return {"ok": False, "cells": [], "ticks": None, "reason": "unknown_unit"}
        path, _ = sanitize(path)
        order, reason = _normalize_move(self, unit, path)
        if reason is None:
            reason = check_order(self, unit, order)
        if reason is not None:
            return {"ok": False, "cells": [], "ticks": None, "reason": reason}
        cells = []
        prev = unit.pos
        for c in order["path"]:
            leg = self.grid.path(prev, (c[0], c[1]), unit.side)
            if leg is None:
                return {"ok": False, "cells": [], "ticks": None, "reason": "unreachable"}
            cells.extend(leg)
            prev = (c[0], c[1])
        speed = effective_stats(unit, self.kits[unit.kit], self.tick)["speed_mc"]
        ticks = self.grid.path_ticks(unit.pos, cells, speed)
        return {"ok": True, "cells": [list(c) for c in cells], "ticks": ticks, "reason": None}

    # ------------------------------------------------------- engine internals
    def emit(self, etype: str, teams, spec: bool = True, **fields) -> dict:
        ev = {"tick": self.tick, "type": etype}
        ev.update(fields)
        self.events.append((ev, frozenset(teams), spec))
        return ev

    def seers(self, unit) -> set:
        """Teams that see `unit` in the start-of-tick vision (its own team always)."""
        out = {unit.team}
        for t in self.teams:
            if unit.id in self.visible[t]:
                out.add(t)
        return out

    def note_cast(self, team: str, unit, ab: dict, tick: int) -> None:
        """Record that `team` observed `unit` start `ab` at `tick` (non-basic only)."""
        if ab["basic"] or team == unit.team:
            return
        if self.match is not None and self.match.hk is not None:
            self.match.hk.noted(team, unit, ab)
        casts = self.known_casts[team].setdefault(unit.id, {})
        if tick > casts.get(ab["id"], -(1 << 60)):
            casts[ab["id"]] = tick

    def add_feedback(self, unit_id: str, entry: dict) -> None:
        log = self.feedback.get(unit_id)     # engine-driven units have no feedback log
        if log is not None:
            log.append(entry)

    def window_record(self) -> dict:
        return self._win["rec"]

    # ------------------------------------------------------------- stepping
    def submit(self, unit_id: str, action: dict) -> list:
        """Validate an action now, queue it for the coming window, return feedback.

        A second submit for the same unit before the window advances replaces the
        first. Submission order between units has no effect on the outcome.
        """
        tick = self.tick
        if self.done:
            return [{"tick": tick, "status": "rejected", "reason": "episode_over"}]
        if self._win is not None:
            raise RuntimeError("submit() is only legal at a decision boundary")
        unit = self.units.get(unit_id)
        if unit is None:
            self._bad_submits.append({"unit": str(unit_id)[:64], "reason": "unknown_unit"})
            return [{"tick": tick, "status": "rejected", "reason": "unknown_unit"}]
        if unit.kind != "hero":
            self._bad_submits.append({"unit": unit_id, "reason": "not_controllable"})
            return [{"tick": tick, "status": "rejected", "reason": "not_controllable"}]
        if not unit.alive:
            self._bad_submits.append({"unit": unit_id, "reason": "unit_dead"})
            return [{"tick": tick, "status": "rejected", "reason": "unit_dead"}]
        action, _ = sanitize(action)
        entries, message, notes = parse_action(self, unit, action)
        if message is not None and not self.can_send(unit_id):
            message = None
            notes.append("message_not_sent")
        self._submitted[unit_id] = {"raw": action, "entries": entries, "message": message}
        out = []
        for e in entries:
            reason = e["reason"]
            late = self.delays.get(unit_id, 0)
            if reason is None and e["at"] == 0 and not late:
                reason = check_order(self, unit, e["order"])
            shown = {"at": e["at"], **e["order"]} if e["order"] is not None else e["raw"]
            if reason is not None:
                out.append({"tick": tick + e["at"], "status": "rejected", "order": shown,
                            "reason": reason})
            else:
                out.append({"tick": tick + e["at"],
                            "status": "accepted" if e["at"] + late == 0 else "queued",
                            "order": shown})
        for note in notes:
            out.append({"tick": tick, "status": "note", "reason": note})
        return out

    def load_window(self, rec: dict) -> None:
        """Replay support: queue a recorded window's accepted orders and messages."""
        if self._win is not None:
            raise RuntimeError("load_window() is only legal at a decision boundary")
        self._submitted = {}
        for a in rec["accepted"]:
            forced = a.get("forced_hold")
            sub = self._submitted.setdefault(
                a["unit"], {"raw": rec.get("issued", {}).get(a["unit"]), "entries": [],
                            "message": None})
            if forced is not None:
                sub["entries"].append({"at": a["at"], "order": None, "raw": forced["order"],
                                       "reason": forced["reason"], "direct": True})
            else:
                sub["entries"].append({"at": a["at"], "order": copy.deepcopy(a["order"]),
                                       "raw": {"at": a["at"], **a["order"]}, "reason": None,
                                       "direct": True})
        for m in rec.get("messages", []):
            sub = self._submitted.setdefault(
                m["from"], {"raw": rec.get("issued", {}).get(m["from"]), "entries": [],
                            "message": None})
            sub["message"] = m["text"]
        for uid, raw in rec.get("issued", {}).items():
            self._submitted.setdefault(uid, {"raw": raw, "entries": [], "message": None})

    def _open_window(self) -> None:
        start = self.tick
        rec = {"tick": start, "issued": {}, "accepted": [], "rejected": [], "messages": []}
        if self._bad_submits:
            rec["invalid_submissions"] = self._bad_submits
            self._bad_submits = []
        self.feedback = {uid: [] for uid in self.hero_ids}
        self._ev_win_start = len(self.events)
        self._trail = []
        self._win = {"start": start, "end": start + self.interval, "rec": rec}
        for uid in sorted(self._submitted):
            sub = self._submitted[uid]
            rec["issued"][uid] = sub["raw"]
            # Recorded (replayed) entries already carry their delivery offset.
            late = self.delays.get(uid, 0)
            for e in sub["entries"]:
                when = start + e["at"] + (0 if e.get("direct") else late)
                self.queue.setdefault(when, {})[uid] = e
            if sub["message"]:
                msg = {"tick": start, "from": uid, "text": sub["message"]}
                rec["messages"].append(msg)
                self.emit("message", (self.units[uid].team,), text=sub["message"],
                          **{"from": uid})
        self._submitted = {}

    def _close_window(self) -> None:
        rec = self._win["rec"]
        self.inbox = [dict(m) for m in rec["messages"]]
        rec["end_tick"] = self.tick
        if self.done or not self.delays:
            self.queue = {}   # undelivered orders are dropped (delayed ones carry over)
        rec["hash"] = self.state_hash()
        self._windows.append(rec)
        self._win = None

    def step_tick(self) -> None:
        """Advance one tick. Opens a decision window if none is open."""
        if self.done:
            return
        if self._win is None:
            self._open_window()
        self._ev_tick_start = len(self.events)
        deliver(self)            # 1. orders scheduled for this tick
        match = self.match
        if match is not None:
            match.pre_tick(self)     # clocked spawns, respawns, income, engine-driven units
        expire(self)             # 2. expiry, slow fields
        run_abilities(self)      # 3. simultaneous ability resolution
        run_movement(self)       # 4. simultaneous movement
        perception.update(self, self.tick + 1)   # 5. vision, memory
        update_objectives(self)
        if match is not None:
            match.post_tick(self)
        self.tick += 1
        self._trail.append((self.tick,
                            {uid: self.units[uid].pos for uid in self.hero_ids
                             if self.units[uid].alive},
                            {t: frozenset(self.visible[t]) for t in self.teams}))
        result = check_terminal(self)
        if result is not None:
            self.done = True
            self.result = result
            self.emit("end", self.teams, winner=result["winner"], reason=result["reason"])
        if self.done or self.tick >= self._win["end"]:
            self._close_window()

    def advance_window(self, on_tick=None) -> None:
        """Run one decision window (stops early when the episode ends).

        `on_tick(sim)` is called after every tick, e.g. to collect frames.
        """
        if self.done:
            return
        if self._win is None:
            self._open_window()
        while self._win is not None:
            self.step_tick()
            if on_tick is not None:
                on_tick(self)

    # --------------------------------------------------------------- replay
    def replay(self, controllers: dict | None = None, extra: dict | None = None) -> dict:
        """Canonical record: header, per-window orders and hashes, result. No frames."""
        labels = dict(self.controller_labels)
        if controllers:
            labels.update(controllers)
        header = {
            "format": REPLAY_FORMAT,
            "engine_version": self.ruleset["engine_version"],
            "ruleset_hash": self.ruleset["hash"],
            "ruleset": {"rules": copy.deepcopy(self.rules), "kits": copy.deepcopy(self.kits_raw)},
            "scenario": copy.deepcopy(self.scenario),
            "seed": self.seed,
            "controllers": labels,
            "extra": copy.deepcopy(extra) if extra else {},
        }
        out = {
            "header": header,
            "initial_hash": self._initial_hash,
            "windows": copy.deepcopy(self._windows),
            "complete": self.done,
            "final_tick": self.tick,
            "final_hash": self.state_hash(),
            "result": copy.deepcopy(self.result),
        }
        if self.match is not None:      # evaluator/spectator data, never controller-facing
            out["match_log"] = self.match.report(self)
        return out


def _normalize_move(sim, unit, path):
    from .orders import normalize_order
    return normalize_order(sim, unit, {"kind": "move", "path": path})

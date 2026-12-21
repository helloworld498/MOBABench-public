"""Episode runner: the same loop for scripts, models and (through the server) humans."""
from __future__ import annotations

from typing import Protocol, runtime_checkable

from .engine import Sim


@runtime_checkable
class Controller(Protocol):
    def reset(self, static: dict, unit_id: str) -> None: ...

    def act(self, obs: dict) -> dict: ...   # {"orders": [...], "message": str | None}


def run_episode(scenario: dict, controllers: dict, ruleset: dict | None = None, seed: int = 0,
                labels: dict | None = None, extra: dict | None = None,
                on_tick=None) -> dict:
    """Run one episode to the end and return the replay.

    `controllers` maps unit id -> Controller; units without one hold. At every
    boundary all living controlled units are observed first, then all actions
    are submitted, then the window advances, so call order cannot matter and no
    controller sees another's uncommitted orders. A controller exception is an
    infrastructure failure: it is logged in the replay (`header.extra` is not
    touched; see `errors`) and the unit simply receives no new orders.
    """
    sim = Sim(scenario, ruleset, seed)
    unknown = [uid for uid in controllers if uid not in sim.units]
    if unknown:
        raise ValueError("controllers for unknown units: %r" % unknown)
    auto = {}
    for uid, ctrl in controllers.items():
        auto[uid] = getattr(ctrl, "label", None) or type(ctrl).__name__
        ctrl.reset(sim.static_for(uid), uid)
    if labels:
        auto.update(labels)
    errors = []
    while not sim.done:
        actions = {}
        for uid, ctrl in controllers.items():
            if not sim.units[uid].alive:
                continue
            obs = sim.observe(uid)
            try:
                actions[uid] = ctrl.act(obs)
            except Exception as exc:   # infrastructure failure, not a game result
                errors.append({"tick": sim.tick, "unit": uid, "error": type(exc).__name__,
                               "detail": str(exc)[:200]})
        for uid, action in actions.items():
            if action is not None:
                sim.submit(uid, action)
        sim.advance_window(on_tick=on_tick)
    replay = sim.replay(controllers=auto, extra=extra)
    replay["errors"] = errors
    return replay

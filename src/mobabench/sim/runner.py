"""Episode runner: the same loop for scripts, models and (through the server) humans."""
from __future__ import annotations

import time
from concurrent.futures import ThreadPoolExecutor
from typing import Protocol, runtime_checkable

from .engine import Sim


@runtime_checkable
class Controller(Protocol):
    def reset(self, static: dict, unit_id: str) -> None: ...

    def act(self, obs: dict) -> dict: ...   # {"orders": [...], "message": str | None}


class FatalControllerError(RuntimeError):
    """A controller failure that must stop the run (spending limit, rejected credentials).

    Playing on would record a normal-looking result for a side that stopped deciding.
    `partial_replay` holds what was played up to that point."""

    partial_replay: dict | None = None


def drive(sim, controllers: dict, *, workers: int = 1, on_tick=None, on_window=None,
          delay_s=None) -> list:
    """Play `sim` to its end; returns the list of non-fatal controller errors.

    At every boundary all living controlled units are observed first, then all actions
    are submitted, then the window advances, so neither call order nor the time a
    controller takes can matter and no controller sees another's uncommitted orders.
    With `workers` > 1 the controllers of one boundary are asked concurrently (for
    seats that wait on a network); each controller is only ever used by one thread at a
    time. A controller with a `watch` method is shown the boundaries at which its unit is dead.
    """
    errors: list = []
    pool = ThreadPoolExecutor(max_workers=workers) if workers > 1 else None

    def ask(uid, obs):
        if delay_s:
            time.sleep(max(0.0, delay_s(uid, sim.tick)))
        try:
            return controllers[uid].act(obs), None
        except FatalControllerError:
            raise
        except Exception as exc:   # infrastructure failure, not a game result
            return None, {"tick": sim.tick, "unit": uid, "error": type(exc).__name__,
                          "detail": str(exc)[:200]}

    try:
        while not sim.done:
            views = sim.observe_all([uid for uid, ctrl in controllers.items()
                                     if sim.units[uid].alive or hasattr(ctrl, "watch")])
            seats = [(uid, obs) for uid, obs in views.items() if sim.units[uid].alive]
            for uid, obs in views.items():
                if not sim.units[uid].alive:
                    controllers[uid].watch(obs)
            if pool is None:
                answers = [ask(uid, obs) for uid, obs in seats]
            else:
                futures = [pool.submit(ask, uid, obs) for uid, obs in seats]
                answers = [f.result() for f in futures]
            for (uid, _obs), (action, error) in zip(seats, answers):
                if error is not None:
                    errors.append(error)
                elif action is not None:
                    sim.submit(uid, action)
            sim.advance_window(on_tick=on_tick)
            if on_window is not None:
                on_window(sim)
    finally:
        if pool is not None:
            pool.shutdown(wait=True, cancel_futures=True)
    return errors


def run_episode(scenario: dict, controllers: dict, ruleset: dict | None = None, seed: int = 0,
                labels: dict | None = None, extra: dict | None = None,
                on_tick=None, workers: int = 1, on_window=None) -> dict:
    """Run one episode to the end and return the replay.

    `controllers` maps unit id -> Controller; units without one hold. An ordinary
    controller exception is logged in the replay's `errors` and the unit simply receives
    no new orders; a FatalControllerError stops the episode and is raised.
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
    try:
        errors = drive(sim, controllers, workers=workers, on_tick=on_tick, on_window=on_window)
    except FatalControllerError as exc:
        exc.partial_replay = sim.replay(controllers=auto, extra=extra)
        raise
    replay = sim.replay(controllers=auto, extra=extra)
    replay["errors"] = errors
    return replay

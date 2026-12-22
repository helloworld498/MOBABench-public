"""Fork a saved match: replay it to a tick, then let other controllers take over some heroes.

The engine is deterministic, so the prefix is exactly the saved match. After the fork every
hero without an override keeps sending the actions recorded for it (`Recorded`). Those are an
open-loop script: they do not react to what the overridden heroes now do. Conclusions should
therefore hold against reacting opponents too; pass bots for the other side to check that.
"""
from __future__ import annotations

import copy

from ..sim import Sim
from ..sim.runner import drive


class Recorded:
    """Sends the actions one hero issued in a saved match, then nothing (orders stand)."""
    label = "recorded"

    def __init__(self, replay, uid):
        self.actions = {w["tick"]: w.get("issued", {}).get(uid) for w in replay["windows"]}

    def reset(self, static, unit_id) -> None:
        pass

    def act(self, obs):
        action = self.actions.get(obs["tick"])
        return copy.deepcopy(action) if action else None


class Scripted:
    """Fixed orders by tick: {tick: [orders]}. Ticks without an entry send nothing."""
    label = "scripted"

    def __init__(self, orders_by_tick):
        self.orders = orders_by_tick

    def reset(self, static, unit_id) -> None:
        pass

    def act(self, obs):
        orders = self.orders.get(obs["tick"])
        return {"orders": copy.deepcopy(orders)} if orders else None


def fork(replay, at_tick, overrides=None, edit=None) -> Sim:
    """Replay `replay` to `at_tick`, hand `overrides` {unit id: controller} their heroes, and
    play to the end. `edit(sim)` may change the state at the fork (counterfactual only)."""
    h = replay["header"]
    sim = Sim(h["scenario"], h["ruleset"], h.get("seed", 0))
    for rec in replay["windows"]:
        if sim.tick >= at_tick or sim.done:
            break
        sim.load_window(rec)
        sim.advance_window()
    if edit is not None:
        edit(sim)
    controllers = {uid: Recorded(replay, uid) for uid in sim.hero_ids}
    for uid, ctrl in (overrides or {}).items():
        ctrl.reset(sim.static_for(uid), uid)
        controllers[uid] = ctrl
    drive(sim, controllers)
    return sim

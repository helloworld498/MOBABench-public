"""Layered defences of a match: inhibitors that come back and the super minions they hold off.

Which structure protects which is data: `guards` of the scenario (see `MatchState.vulnerable`), written by
`match/setup.py`. This module adds what guards alone cannot say:

  * a destroyed inhibitor stands again, at full hp, `respawn_ticks` after it fell. Whatever it guards is
    protected again from that tick on: orders and windups against it end, projectiles in flight miss;
  * a wave that starts while a team's inhibitor is down brings one super minion for the other team in every
    lane whose base tower of the first team has fallen.

Without an inhibitor on the map nothing here does anything.
"""
from __future__ import annotations

from bisect import insort


class Defences:
    def __init__(self, ms, sim):
        self.on = ms.mech.on.get("inhibitor")
        self.inhibitors = {}            # team -> unit
        self.base_towers = {}           # (team, lane id) -> unit
        for uid in ms.struct_ids:
            u = sim.units[uid]
            if u.kind == "inhibitor":
                if self.on is None:
                    raise ValueError("an inhibitor needs the mechanic `inhibitor`")
                if u.team in self.inhibitors:
                    raise ValueError("a team has one inhibitor")
                self.inhibitors[u.team] = u
                u.m["respawn"] = None
            elif u.m.get("tier") == "base":
                self.base_towers[(u.team, u.m["lane"])] = u
        if self.on is not None and self.on["respawn_ticks"] <= ms.cfg["corpse_ticks"]:
            raise ValueError("an inhibitor may only come back after its corpse is gone")
        if self.inhibitors:
            for t in sim.teams:
                ms.stats[t]["inhibitors"] = 0

    def canonical(self) -> dict:
        """Destroyed units leave the list of units, so the time they return is hashed here."""
        if not self.inhibitors:
            return {}
        return {"inhibitors": {t: u.m["respawn"] for t, u in self.inhibitors.items()}}

    def fallen(self, ms, u, tick) -> None:
        u.m["respawn"] = tick + self.on["respawn_ticks"]
        for t in ms.stats:
            if t != u.team:
                ms.stats[t]["inhibitors"] += 1

    def restore(self, ms, sim) -> None:
        """Start of a tick, before waves: inhibitors whose time has come stand again."""
        for u in self.inhibitors.values():
            if u.alive or u.m["respawn"] is None or u.m["respawn"] > sim.tick:
                continue
            u.alive = True
            u.hp = sim.kits[u.kit]["hp"]
            u.m["died"] = u.m["respawn"] = None
            insort(sim.order_ids, u.id)
            for known in sim.known_dead.values():
                known.discard(u.id)
            sim.emit("structure_restored", sim.teams, unit=u.id, team=u.team, kind=u.kind)

    def reinforcement(self, ms, sim, team, lane) -> list:
        """Extra minions of the wave that `team` starts now in this lane."""
        foe = self.inhibitors.get(ms.other(sim, team))
        if ms.mech.super is None or foe is None or foe.alive:
            return []
        tower = self.base_towers.get((foe.team, ms.lanes[lane]["id"]))
        return [ms.mech.super["kit"]] if tower is not None and not tower.alive else []

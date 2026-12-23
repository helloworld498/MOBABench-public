"""What every hero has done so far, for people who watch a match.

Reads the simulation and its event log after each tick and changes neither, so it is no part of the
rules, the state hash or anything a player is given. A team's view has everything about its own heroes
and only the kills and deaths of the enemies, which that team was told or saw itself.
"""
from __future__ import annotations

COUNTS = ("last_hits", "hero_damage", "structure_damage", "damage_taken", "support", "gold_earned", "wards")


class Tally:
    def __init__(self, sim):
        self.on = sim.match is not None
        self._read = 0
        self.of = {uid: dict.fromkeys(COUNTS, 0) for uid in sim.hero_ids} if self.on else {}
        if self.on:
            eco = sim.match.cfg["economy"]
            self._every, self._passive = eco["passive_interval_ticks"], eco["passive_gold"]
            self.update(sim)

    def update(self, sim) -> None:
        """Call after every tick, while the units that died on it are still known."""
        if not self.on:
            return
        units, of = sim.units, self.of
        for ev, _, spec in sim.events[self._read:]:
            kind = ev["type"]
            if not spec:                                  # a second version of an event for one team
                continue
            if kind == "attack_hit":
                amount, dst = ev["amount"] - ev.get("redirected", 0), ev["dst"]
                if dst in of:
                    of[dst]["damage_taken"] += amount
                    if ev["src"] in of:
                        of[ev["src"]]["hero_damage"] += amount
                elif ev["src"] in of and dst in units and units[dst].kind in ("tower", "inhibitor", "core"):
                    of[ev["src"]]["structure_damage"] += amount
            elif kind in ("heal", "shield") and ev.get("src") in of:
                of[ev["src"]]["support"] += ev["amount"]
            elif kind == "death" and ev.get("killer") in of and ev["unit"] in units:
                if units[ev["unit"]].kind in ("minion", "neutral"):
                    of[ev["killer"]]["last_hits"] += 1
            elif kind == "bounty":
                of[ev["unit"]]["gold_earned"] += ev["gold"]
            elif kind == "ward_placed" and ev["unit"] in of:
                of[ev["unit"]]["wards"] += 1
        self._read = len(sim.events)

    def view(self, sim, team: str | None = None) -> dict:
        """{hero id: record}; `team` None is a spectator."""
        out = {}
        income = self._passive * (max(0, sim.tick - 1) // self._every) if self.on else 0
        for uid, counts in self.of.items():
            u = sim.units[uid]
            row = {"kills": u.m["kills"], "deaths": u.m["deaths"]}
            if team in (None, u.team):
                row.update(counts, assists=u.m["assists"], gold_earned=counts["gold_earned"] + income)
            out[uid] = row
        return out

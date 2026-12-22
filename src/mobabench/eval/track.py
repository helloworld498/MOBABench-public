"""What happened on the map, tick by tick, rebuilt from a match record for analysis.

Only positions, health and events of the simulation are read; messages and notes are not.
Evaluator-side: nothing here is ever shown to a player.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from math import hypot

from mobabench.sim.engine import Sim


def dist(a, b) -> float:
    return hypot(a[0] - b[0], a[1] - b[1])


class Lane:
    """A lane as a line from the west end to the east end; `along` is the distance walked on it."""

    def __init__(self, lane_id, path):
        self.id, self.path, self._memo = lane_id, [tuple(p) for p in path], {}
        self.legs, total = [], 0.0
        for a, b in zip(self.path, self.path[1:]):
            self.legs.append((a, b, total, dist(a, b)))
            total += dist(a, b)
        self.length = total

    def project(self, pos) -> tuple:
        """(distance along the lane, distance from the lane) of a cell."""
        if pos not in self._memo:
            best = None
            for a, b, start, size in self.legs:
                t = ((pos[0] - a[0]) * (b[0] - a[0]) + (pos[1] - a[1]) * (b[1] - a[1])) / (size * size)
                t = min(1.0, max(0.0, t))
                off = dist(pos, (a[0] + t * (b[0] - a[0]), a[1] + t * (b[1] - a[1])))
                if best is None or off < best[1]:
                    best = (start + t * size, off)
            self._memo[pos] = best
        return self._memo[pos]

    def point(self, along) -> tuple:
        for a, b, start, size in self.legs:
            if along <= start + size:
                t = (along - start) / size
                return (a[0] + t * (b[0] - a[0]), a[1] + t * (b[1] - a[1]))
        return self.path[-1]


@dataclass
class Track:
    teams: tuple
    tps: int
    ticks: int                                    # last tick; every per-tick list has ticks + 1 entries
    lanes: list
    heroes: dict                                  # id -> {"team", "kit", "reach"}
    pos: dict                                     # hero id -> [cell or None while dead]
    hp: dict                                      # hero id -> [share of maximum health]
    in_base: dict                                 # hero id -> [bool]
    minions: list                                 # per tick: {id: cell} of living minions
    minion_info: dict                             # id -> {"team", "lane", "died", "pos"}
    structures: dict                              # id -> {"team", "lane", "kind", "pos", "reach", "died"}
    economy: dict = field(default_factory=dict)
    events: list = field(default_factory=list)    # spectator events in time order

    def foe(self, team) -> str:
        return self.teams[1] if team == self.teams[0] else self.teams[0]

    def own_side(self, team, lane, along) -> float:
        """Distance along the lane from `team`'s own end."""
        return along if team == self.teams[0] else lane.length - along

    def standing(self, team, lane_index, tick) -> list:
        return [s for s in self.structures.values() if s["team"] == team and s["lane"] == lane_index
                and s["kind"] == "tower" and (s["died"] is None or s["died"] > tick)]


def track(replay: dict) -> Track:
    """Play the recorded orders again and note what matters for the analysis."""
    header = replay["header"]
    sim = Sim(header["scenario"], header["ruleset"], header.get("seed", 0))
    if sim.match is None:
        raise ValueError("this record is a tactical scenario, not a lane match")
    lanes = [Lane(ln["id"], ln["path"]) for ln in sim.match.lanes]
    index = {ln.id: i for i, ln in enumerate(lanes)}

    def reach(u):
        kit = sim.kits[u.kit]
        return kit["abilities"][kit["basic"]]["r2"] / 2 if kit["basic"] else 0

    out = Track(
        teams=tuple(sim.teams), tps=sim.rules["ticks_per_second"], ticks=0, lanes=lanes,
        heroes={u: {"team": sim.units[u].team, "kit": sim.units[u].kit, "reach": reach(sim.units[u])}
                for u in sim.hero_ids},
        pos={u: [] for u in sim.hero_ids}, hp={u: [] for u in sim.hero_ids},
        in_base={u: [] for u in sim.hero_ids}, minions=[], minion_info={},
        structures={i: {"team": sim.units[i].team, "lane": index.get(sim.units[i].m["lane"]),
                        "kind": sim.units[i].kind, "pos": tuple(sim.units[i].pos),
                        "reach": reach(sim.units[i]), "died": None} for i in sim.match.struct_ids},
        economy=dict(sim.match.cfg["economy"]))

    def note(_sim=None):
        for uid in sim.hero_ids:
            u = sim.units[uid]
            out.pos[uid].append(tuple(u.pos) if u.alive else None)
            out.hp[uid].append(u.hp / max(1, sim.kits[u.kit]["hp"]) if u.alive else 0.0)
            out.in_base[uid].append(bool(u.alive and sim.match.in_base(u)))
        now = {}
        for uid in sim.order_ids:
            u = sim.units[uid]
            if u.kind == "minion" and u.alive:
                now[uid] = tuple(u.pos)
                if uid not in out.minion_info:
                    lane = u.m["lane"]
                    out.minion_info[uid] = {"team": u.team, "died": None, "pos": None,
                                            "gold": u.m.get("bounty", out.economy["minion_gold"]),
                                            "lane": index.get(lane, lane)}
        out.minions.append(now)

    note()
    for window in replay["windows"]:
        if sim.done:
            break
        sim.load_window(window)
        sim.advance_window(on_tick=note)
    out.ticks = sim.tick
    out.events = [ev for ev, _, spec in sim.events if spec]
    for ev in out.events:
        if ev["type"] == "death":
            uid = ev["unit"]
            if uid in out.minion_info:
                out.minion_info[uid].update(died=ev["tick"], pos=out.minions[ev["tick"]].get(uid),
                                            killer=ev.get("killer"))
            elif uid in out.structures:
                out.structures[uid]["died"] = ev["tick"]
    return out

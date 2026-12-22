"""Tick phase 5a: team vision, sighting events, memory and derived knowledge.

Rules implemented here:
* A team sees the union of what its living units, wards and owned structures
  see (range + line of sight), plus cells revealed to it by hostile abilities.
* Memory (`last seen`) is refreshed only while an enemy is visible.
* `sighted` / `lost_sight` events are private to the sighting team. A team is
  never told that, when, or by whom its own units are seen.
"""
from __future__ import annotations

from . import hero_stats
from .grid import in_range
from .ruleset import effective_stats


def _sources(sim, team, tick):
    """(entity id, cell, sight2, kind, vision mask) for every vision source of `team`."""
    out = []
    grid = sim.grid
    for uid in sim.order_ids:
        u = sim.units[uid]
        if u.alive and u.team == team:
            v = u.vis       # sight depends only on the kit and the unit's mods
            if v is None or v[0] != len(u.mods):
                v = u.vis = [len(u.mods),
                             effective_stats(u, sim.kits[u.kit], tick)["sight2"], None, 0]
            if v[2] != u.pos:
                v[2] = u.pos
                v[3] = grid.vision_mask(u.pos, v[1])
            out.append((uid, u.pos, v[1], "unit", v[3]))
    for w in sim.wards:
        if w["team"] == team:
            out.append((w["id"], w["pos"], w["sight2"], "ward",
                        grid.vision_mask(w["pos"], w["sight2"])))
    for s in sim.structures:
        if s["team"] == team and s["sight2"] > 0:
            out.append((s["id"], s["pos"], s["sight2"], "structure",
                        grid.vision_mask(s["pos"], s["sight2"])))
    return out


def update(sim, state_tick: int, initial: bool = False) -> None:
    """Recompute vision for the state at `state_tick` and emit knowledge events."""
    grid = sim.grid
    teams = sim.teams
    units = sim.units
    stats = sim.match is not None and sim.match.mech.on.get("visible_stats")
    sources = {t: _sources(sim, t, state_tick) for t in teams}
    masks = {}
    for t in teams:
        mask = 0
        for src in sources[t]:
            mask |= src[4]
        for r in sim.reveals:
            if r["team"] == t and r["until"] >= state_tick:
                mask |= grid.bit(r["cell"])
        masks[t] = mask

    for i, t in enumerate(teams):
        mask = masks[t]
        seen = set()
        mem = sim.memory[t]
        for uid in sim.order_ids:
            u = units[uid]
            if u.team == t or not u.alive:
                continue
            if mask & grid.bit(u.pos):
                seen.add(uid)
                mem[uid] = {"pos": u.pos, "tick": state_tick, "hp": u.hp}
                if u.m is not None and "level" in u.m:
                    mem[uid]["level"] = u.m["level"]
                    mem[uid]["items"] = list(u.m["items"])
                    if "mana" in u.m:
                        mem[uid]["mana"] = u.m["mana"] // 1000
                    if stats:
                        mem[uid]["stats"] = hero_stats.snapshot(sim, u, state_tick)
        before = sim.visible[t]
        if sim.match is not None:
            sim.match.sightings(sim, t, seen, before, sources[t], initial)
        elif not initial:
            for uid in sorted(seen - before):
                u = units[uid]
                by = "reveal"
                for sid, cell, sight2, _, _ in sources[t]:
                    if in_range(cell, u.pos, sight2) and grid.los(cell, u.pos):
                        by = sid
                        break
                sim.emit("sighted", (t,), team=t, unit=uid, by=by)
            for uid in sorted(before - seen):
                if units[uid].alive:
                    sim.emit("lost_sight", (t,), team=t, unit=uid)
        sim.visible[t] = seen
        sim.vision[t] = mask


def true_seen_by(sim, unit) -> list:
    """Teams (other than its own) that currently see `unit` (spectator view)."""
    return [t for t in sim.teams if t != unit.team and unit.id in sim.visible[t]]

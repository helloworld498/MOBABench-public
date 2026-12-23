"""Clocked projectile travel (optional per ability: `projectile_speed_mc`).

An ability with a projectile speed does not resolve when its windup ends; it
launches a projectile from the caster's cell instead. Position is kept in
integer milli-cells (cell c is centred at c * 1000). Every later tick the
projectile moves `speed` milli-cells straight toward its target (the target
unit's current cell: it homes, or the fixed ground cell). It resolves on the
tick it arrives, together with everything else that resolves on that tick. It
is destroyed without effect if it enters a wall cell (unless the ability has
`projectile_ignores_walls`) or its target unit dies.
"""
from __future__ import annotations

from math import isqrt

from .ruleset import effective_stats


def launch(sim, unit, ab, tgt, cell, start, power=None) -> None:
    pid = "p%d" % sim.next_projectile
    sim.next_projectile += 1
    pct = 100
    if unit.m is not None:
        pct = effective_stats(unit, sim.kits[unit.kit], sim.tick)["damage_pct"]
    proj = {"id": pid, "src": unit, "team": unit.team, "ability": ab["id"], "ab": ab,
            "x": unit.pos[0] * 1000, "y": unit.pos[1] * 1000, "speed": ab["proj"],
            "target": tgt.id if tgt is not None else cell, "pct": pct, "start": start,
            "born": sim.tick, "power": power}
    sim.projectiles.append(proj)
    fields = {"id": pid, "src": unit.id, "ability": ab["id"], "from": list(unit.pos),
              "target": proj["target"] if tgt is not None else list(cell), "speed_mc": ab["proj"]}
    sim.emit("projectile", sim.seers(unit), **fields)


def cells_at(x: int, y: int) -> list:
    """Cells a milli-cell point lies in (two when exactly on a boundary, so that
    the wall test is the same in a mirrored map)."""
    xs = [(x + 500) // 1000] if x % 1000 != 500 else [x // 1000, x // 1000 + 1]
    ys = [(y + 500) // 1000] if y % 1000 != 500 else [y // 1000, y // 1000 + 1]
    return [(cx, cy) for cx in xs for cy in ys]


def advance_projectiles(sim, resolutions) -> None:
    """Move every projectile launched before this tick; arrivals join `resolutions`."""
    tick = sim.tick
    grid = sim.grid
    units = sim.units
    keep = []
    for p in sim.projectiles:
        if p["born"] == tick:
            keep.append(p)
            continue
        target = p["target"]
        tgt = None
        if isinstance(target, str):
            tgt = units[target]
            if not tgt.alive:
                continue                      # target died: the projectile is gone
            tx, ty = tgt.pos[0] * 1000, tgt.pos[1] * 1000
        else:
            tx, ty = target[0] * 1000, target[1] * 1000
        dx, dy = tx - p["x"], ty - p["y"]
        dist = isqrt(dx * dx + dy * dy)
        speed = p["speed"]
        if dist <= speed:
            resolutions.append({"unit": p["src"], "ab": p["ab"], "tgt": tgt,
                                "cell": None if tgt is not None else target,
                                "start": p["start"], "pct": p["pct"], "power": p["power"]})
            continue
        p["x"] += (1 if dx > 0 else -1) * (abs(dx) * speed // dist)
        p["y"] += (1 if dy > 0 else -1) * (abs(dy) * speed // dist)
        if not p["ab"]["through_walls"] and any(not grid.inside(c) or grid.wall[c[1]][c[0]] for c in cells_at(p["x"], p["y"])):
            sim.emit("projectile_blocked", sim.seers(p["src"]), id=p["id"], src=p["src"].id,
                     ability=p["ability"], pos=[p["x"] // 1000, p["y"] // 1000])
            continue
        keep.append(p)
    sim.projectiles = keep


def visible_projectiles(sim, team) -> list:
    """Projectiles as shown to `team` (None = spectator): a team sees its own and
    those currently over a cell it sees."""
    out = []
    grid = sim.grid
    for p in sim.projectiles:
        if team is not None and p["team"] != team:
            mask = sim.vision[team]
            if not any(grid.inside(c) and mask & grid.bit(c) for c in cells_at(p["x"], p["y"])):
                continue
        target = p["target"]
        out.append({"id": p["id"], "team": p["team"], "src": p["src"].id,
                    "ability": p["ability"], "pos": [p["x"] / 1000, p["y"] / 1000],
                    "target": target if isinstance(target, str) else list(target),
                    "speed_mc": p["speed"]})
        if sim.match is not None and sim.match.mech.farming is not None:
            hits = [e for e in p["ab"]["effects"] if e["type"] == "damage"]
            if p["power"] is None:
                out[-1]["damage"] = sum(e["amount"] * p["pct"] // 100 for e in hits)
            elif team not in (None, p["team"]) and p["src"].kind == "hero" \
                    and p["src"].id not in sim.visible[team]:
                out[-1]["damage"] = None        # would tell the items and level of a hero it does not see
            else:
                kind = sim.units[target].kind if isinstance(target, str) else None
                out[-1]["damage"] = sum(sim.match.combat.strike(e, p["power"], kind)[0] for e in hits)
    if sim.match is not None and sim.match.hk is not None:
        from .kit_view import bolts
        out += bolts(sim, team)
    return out

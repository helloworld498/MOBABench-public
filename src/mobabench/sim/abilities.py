"""Tick phases 2 and 3: expiry, ability starts and simultaneous resolution.

Every check in phase 3 reads the start-of-tick state (positions, vision,
statuses). Effects are collected first and applied together, so the order in
which units are visited cannot change the outcome.
"""
from __future__ import annotations

from .effects import apply_resolutions
from .grid import in_range
from .movement import move_goal
from .orders import end_cast, public_order
from .projectiles import advance_projectiles, launch


def expire(sim) -> None:
    """Phase 2: drop expired fields, wards, reveals and statuses; apply slow fields."""
    tick = sim.tick
    if sim.fields:
        sim.fields = [f for f in sim.fields if f["expire"] > tick]
    if sim.wards:
        sim.wards = [w for w in sim.wards if w["expire"] is None or w["expire"] > tick]
    if sim.reveals:
        sim.reveals = [r for r in sim.reveals if r["until"] >= tick]
    units = sim.units
    asc = None if sim.match is None or sim.match.neutrals is None else sim.match.neutrals.asc
    for uid in sim.order_ids:
        u = units[uid]
        if u.shield_until <= tick:
            u.shield = 0
        if u.slow_until <= tick:
            u.slow_pct = 0
    for f in sim.fields:
        pct = f["slow_pct"]
        if not pct or f["armed"] > tick:
            continue
        for uid in sim.order_ids:
            u = units[uid]
            if u.alive and u.team != f["team"] and u.pos in f["cells"]:
                size = pct
                if asc is not None:
                    if asc.guards_field(sim, u, f):
                        continue
                    size = asc.control(sim, u, pct)
                if u.slow_until <= tick or size > u.slow_pct:
                    u.slow_pct = size
                u.slow_until = tick + 1
    if sim.match is not None and sim.match.neutrals is not None:
        sim.match.neutrals.apply_slows(sim)
    if sim.match is not None and sim.match.hk is not None:
        sim.match.hk.expire(sim)


def start_ability(sim, unit, ab, target, cast_events) -> None:
    """Begin an ability: spend the cooldown, set the lock, open the windup."""
    tick = sim.tick
    cooldown, windup = ab["cooldown"], ab["windup"]
    again = None if sim.match is None or sim.match.hk is None or ab["basic"] else sim.match.hk.recast(
        unit, ab["id"], tick)
    if again is not None:       # the free second use of an ability of a ranked kit
        cooldown = unit.ready[ab["id"]] - tick
        del unit.m["kit"]["recast"][ab["id"]]
    elif sim.match is not None and sim.match.combat is not None:
        cooldown, windup = sim.match.combat.start(sim, unit, ab)
        if sim.match.neutrals is not None:
            sim.match.neutrals.asc.cast(unit, ab)
    unit.ready[ab["id"]] = tick + cooldown
    unit.lock_until = tick + ab["lock"]
    unit.windup = {"ability": ab["id"], "target": target, "start": tick,
                   "done": tick + windup}
    if again is not None:
        unit.windup.update(again=True, **({"home": again["home"]} if "home" in again else {}))
    unit.acted = tick
    seers = sim.seers(unit)
    fields = {"src": unit.id, "ability": ab["id"]}
    if target is not None:
        fields["target"] = list(target) if isinstance(target, tuple) else target
    if windup:
        fields["windup_ticks"] = windup
    # An enemy watching the caster is not told who an ally-targeted ability is aimed at
    # unless it also sees that unit.
    blind = set()
    if ab["target"] == "ally":
        blind = {t for t in seers if t != unit.team and target not in sim.visible[t]}
    cast_events[unit.id] = sim.emit("cast", seers - blind, **fields)
    if blind:
        redacted = {k: v for k, v in fields.items() if k != "target"}
        sim.emit("cast", blind, spec=False, **redacted)
    for team in seers:
        if team != unit.team and again is None:
            sim.note_cast(team, unit, ab, tick)


def _unit_target(sim, unit, order, cast_events) -> None:
    """Attack orders and unit-targeted casts: act if possible, else approach."""
    tick = sim.tick
    tgt = sim.units[order["target"]]
    ab = sim.kits[unit.kit]["abilities"][order["ability"]]
    hk = None if sim.match is None else sim.match.hk
    if hk is not None and unit.kind == "hero":
        ab = hk.ability(sim, unit, ab)
    hostile = tgt.team != unit.team
    # A hostile target counts as dead only if the team saw it die; an unseen death is
    # handled like any other disappearance (walk to the last sighting).
    if (tgt.id in sim.known_dead[unit.team]) if hostile else (not tgt.alive):
        sim.add_feedback(unit.id, {"tick": tick, "status": "ended", "order": public_order(unit),
                                   "reason": "target_dead"})
        end_cast(unit, tgt.id)
        return
    if hostile and tgt.id not in sim.visible[unit.team]:
        # Live tracking stops here: the unit heads for the team's last sighting (never the
        # true position). It resumes if the target is seen again before it arrives;
        # otherwise it holds there.
        mem = sim.memory[unit.team].get(tgt.id)
        if mem is None or mem["pos"] == unit.pos:
            last = None if mem is None else list(mem["pos"])
            sim.emit("target_lost", (unit.team,), unit=unit.id, target=tgt.id,
                     last_seen_pos=last)
            sim.add_feedback(unit.id, {"tick": tick, "status": "target_lost",
                                       "order": public_order(unit), "reason": "target_lost"})
            end_cast(unit, tgt.id)
        else:
            unit.goal = mem["pos"]
        return
    if hostile and sim.match is not None and not sim.match.vulnerable(sim, tgt):
        sim.add_feedback(unit.id, {"tick": tick, "status": "ended", "order": public_order(unit),
                                   "reason": "target_invulnerable"})
        end_cast(unit, tgt.id)
        return
    if in_range(unit.pos, tgt.pos, ab["r2"]) and (
            not ab["needs_los"] or sim.grid.los(unit.pos, tgt.pos)):
        if hk is not None and unit.kind == "hero":
            _start_ranked(sim, hk, unit, ab, tgt.id, cast_events)
        elif unit.ready[ab["id"]] <= tick and unit.lock_until <= tick:
            start_ability(sim, unit, ab, tgt.id, cast_events)
        return  # in range but not ready: wait in place, never reposition
    unit.goal = tgt.pos if sim.grid.walkable(tgt.pos) else _beside(sim, unit, tgt.pos)


def _start_ranked(sim, hk, unit, ab, target, cast_events) -> None:
    """Start an ability of a hero with a ranked kit as soon as nothing passing keeps it from that."""
    if hk.waits(sim, unit, ab):
        return
    why = hk.begin(sim, unit, ab, target)
    if why is None:
        start_ability(sim, unit, ab, target, cast_events)
        return
    sim.add_feedback(unit.id, {"tick": sim.tick, "status": "ended", "order": public_order(unit), "reason": why})
    end_cast(unit)


def _beside(sim, unit, cell):
    """Approach cell for a target on a non-walkable cell (a structure): the
    reachable neighbouring cell nearest to the unit (free cells first with `free_approach`)."""
    grid = sim.grid
    taken = ()
    if sim.match is not None and sim.match.mech.free_approach:
        seen = sim.visible[unit.team]
        taken = {v.pos for v in (sim.units[i] for i in sim.order_ids) if v.alive and v is not unit
                 and (v.team == unit.team or v.id in seen)}
    best = None
    for dx in (-1, 0, 1):
        for dy in (-1, 0, 1):
            c = (cell[0] + dx, cell[1] + dy)
            if c == cell or not grid.walkable(c) or not grid.connected(unit.pos, c):
                continue
            key = (c in taken, (c[0] - unit.pos[0]) ** 2 + (c[1] - unit.pos[1]) ** 2, c[1],
                   c[0] if unit.side == 0 else -c[0])
            if best is None or key < best[0]:
                best = (key, c)
    return cell if best is None else best[1]


def run_abilities(sim) -> None:
    """Phase 3: decide each unit's intent, then resolve everything due this tick."""
    tick = sim.tick
    units = sim.units
    hk = None if sim.match is None else sim.match.hk
    cast_events: dict = {}
    for uid in sim.order_ids:
        u = units[uid]
        u.goal = None
        if not u.alive or u.stun_until > tick or u.windup is not None:
            continue
        o = u.order
        if o is None:
            continue
        kind = o["kind"]
        if kind == "move":
            u.goal = move_goal(u)
        elif kind in ("recall", "channel"):
            pass    # channelling; completion and interruption are handled by the match clock
        elif kind in ("attack", "attack_once") or o["mode"] in ("enemy", "ally"):
            _unit_target(sim, u, o, cast_events)
        elif hk is not None and u.kind == "hero":
            _start_ranked(sim, hk, u, hk.ability(sim, u, sim.kits[u.kit]["abilities"][o["ability"]]), o["target"],
                          cast_events)
        elif u.lock_until <= tick:
            start_ability(sim, u, sim.kits[u.kit]["abilities"][o["ability"]], o["target"],
                          cast_events)

    grid = sim.grid
    combat = None if sim.match is None else sim.match.combat
    resolutions = []
    taken = () if hk is None else {units[i].pos for i in sim.order_ids if units[i].alive}
    groups = [] if hk is None else hk.due(sim, taken)
    for uid in sim.order_ids:
        u = units[uid]
        wd = u.windup
        if not u.alive or wd is None or wd["done"] != tick:
            continue
        ab = sim.kits[u.kit]["abilities"][wd["ability"]]
        if hk is not None and u.kind == "hero":
            ab = hk.ability(sim, u, ab)
        u.windup = None
        u.acted = tick
        u.last_action = {"ability": ab["id"], "target": wd["target"], "tick": tick}
        if u.order is not None and u.order["kind"] in ("cast", "attack_once"):
            end_cast(u)
        mode = "self" if "home" in wd else ab["target"]
        tgt = None
        cell = None
        if mode == "self":
            tgt = u
        elif mode == "ground":
            cell = wd["target"]
        else:
            tgt = units[wd["target"]]
            why = None
            if mode == "enemy" and tgt.id not in sim.visible[u.team]:
                # never disclose an unseen death through the miss reason
                why = "target_dead" if tgt.id in sim.known_dead[u.team] else "target_not_visible"
            elif not tgt.alive:
                why = "target_dead"
            elif mode == "enemy" and sim.match is not None and not sim.match.vulnerable(sim, tgt):
                why = "target_invulnerable"
            elif not in_range(u.pos, tgt.pos, ab["r2"]):
                why = "out_of_range"
            elif ab["needs_los"] and not grid.los(u.pos, tgt.pos):
                why = "no_line_of_sight"
            if why is not None:
                sim.emit("miss", sim.seers(u), src=u.id, ability=ab["id"], target=tgt.id,
                         reason=why)
                continue
        power = None if combat is None else combat.snapshot(sim, u, ab)
        if u.kind == "neutral" and sim.match.neutrals is not None:
            sim.match.neutrals.swing(sim, sim.match, u, ab, tgt, power)
        if "rank" in ab:
            groups += hk.resolve(sim, u, ab, tgt, cell, wd, power, taken)
            continue
        if ab["proj"]:
            launch(sim, u, ab, tgt, cell, wd["start"], power)
            continue
        resolutions.append({"unit": u, "ab": ab, "tgt": tgt, "cell": cell,
                            "start": wd["start"], "power": power})
    if sim.projectiles:
        advance_projectiles(sim, resolutions)
    detonations = [f for f in sim.fields if f["damage"] and f["armed"] == tick]
    extra = [] if sim.match is None or sim.match.neutrals is None else sim.match.neutrals.hits(sim)
    if sim.match is not None and sim.match.wilds is not None:
        extra = extra + sim.match.wilds.hits()
    if resolutions or detonations or extra or groups:
        apply_resolutions(sim, resolutions, detonations, cast_events, extra, groups)
    if hk is not None:
        hk.finish(sim)
    if sim.match is not None and sim.match.neutrals is not None:
        sim.match.neutrals.asc.finish(sim)

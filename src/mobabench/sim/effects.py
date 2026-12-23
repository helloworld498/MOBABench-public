"""Simultaneous application of everything that resolves on one tick.

Order of application inside a tick (documented in rules_text):
  1. cleanse, shields and parry stances;
  2. hostile hits are tested against parry; damage is summed per victim,
     shields absorb first;
  3. heals (only on units still above 0 hp);
  4. deaths;
  5. stuns on survivors (cancelling unfinished windups);
  6. dashes (using start-of-tick occupancy);
  7. new fields.
No effect type is tied to a kit id; kits are plain data.
"""
from __future__ import annotations

from .grid import in_range, line_steps
from .orders import end_cast, set_hold
from .ruleset import STRUCTURES, effective_stats


def apply_resolutions(sim, resolutions, detonations, cast_events, extra=(), groups=()) -> None:
    """`groups`: abilities of ranked hero kits, see kit_cast.py."""
    tick = sim.tick
    units = sim.units
    occ0 = {units[i].pos for i in sim.order_ids if units[i].alive}
    match = sim.match
    combat = None if match is None else match.combat
    neutrals = None if match is None else match.neutrals
    hk = None if match is None else match.hk
    asc = None if neutrals is None else neutrals.asc
    wilds = None if match is None else match.wilds
    # victim id -> [(src id, ability id, amount, field id, details for combat.py or None)]
    hits: dict = {}
    stuns: dict = {}     # victim id -> [(src id, ability id, ticks, cause)]
    heals = []
    dashes = []
    new_fields = []

    # 1. protective effects first, so they cover hits landing on the same tick
    for r in resolutions:
        u, ab, tgt = r["unit"], r["ab"], r["tgt"]
        for e in ab["effects"]:
            et = e["type"]
            if et == "cleanse":
                tgt.stun_until = min(tgt.stun_until, tick)
                tgt.slow_pct = 0
                tgt.slow_until = min(tgt.slow_until, tick)
                if neutrals is not None:
                    neutrals.slowed.pop(tgt.id, None)
                sim.emit("cleanse", sim.seers(tgt), src=u.id, dst=tgt.id, ability=ab["id"])
            elif et == "shield":
                cur = tgt.shield if tgt.shield_until > tick else 0
                until = tick + e["ticks"]
                size = e["amount"]
                if combat is not None:
                    size = combat.amount(size, e, r["power"], bonus=False)
                if neutrals is not None:
                    size = asc.incoming(sim, tgt, neutrals.support(u, size))
                    asc.gave(u, tgt)
                if size > cur or (size == cur and until > tgt.shield_until):
                    tgt.shield = size
                    tgt.shield_until = until
                sim.emit("shield", sim.seers(tgt), src=u.id, dst=tgt.id, ability=ab["id"],
                         amount=size, ticks=e["ticks"])
            elif et == "parry":
                tgt.parry_until = max(tgt.parry_until, tick + e["ticks"])
                tgt.parry_stun = e["stun_ticks"]
                sim.emit("parry_stance", sim.seers(tgt), unit=tgt.id, ability=ab["id"],
                         ticks=e["ticks"])

    if hk is not None:
        hk.protect(sim, groups)
        hk.meet(sim, resolutions, groups)

    # 2. hostile unit-targeted abilities: parry test, then collect damage and stuns
    reveal_ticks = sim.rules["reveal_ticks"]
    for r in resolutions:
        u, ab, tgt = r["unit"], r["ab"], r["tgt"]
        pct = 100
        if u.m is not None:
            pct = r["pct"] if "pct" in r else effective_stats(u, sim.kits[u.kit], tick)["damage_pct"]
        if ab["target"] == "enemy":
            if match is not None and not match.vulnerable(sim, tgt):      # protected again on the way
                sim.emit("miss", sim.seers(u), src=u.id, ability=ab["id"], target=tgt.id,
                         reason="target_invulnerable")
                continue
            if match is None:
                sim.note_cast(tgt.team, u, ab, r["start"])
                reveal(sim, u, tgt.team, reveal_ticks)
            elif tgt.team in sim.vision:
                sim.note_cast(tgt.team, u, ab, r["start"])
                if u.alive and u.id not in sim.visible[tgt.team]:
                    reveal(sim, u, tgt.team, reveal_ticks)
            if hk is not None:
                if hk.parried(sim, u, tgt, ab, stuns):
                    continue
            elif tgt.parry_until > tick:
                sim.emit("parry", sim.seers(tgt) | {u.team}, unit=tgt.id, src=u.id,
                         ability=ab["id"])
                if tgt.parry_stun and not (asc is not None and asc.guards_parry(sim, u, tgt)):
                    stuns.setdefault(u.id, []).append((tgt.id, ab["id"], tgt.parry_stun, "parry"))
                continue
            if asc is not None and asc.guards(sim, tgt, u, ab["id"], frozenset((u.team,))):
                continue
        for e in ab["effects"]:
            et = e["type"]
            if et == "damage":
                amount = e["amount"] if pct == 100 else e["amount"] * pct // 100
                info = None
                if combat is not None:
                    amount, crit = combat.strike(e, r["power"], tgt.kind)
                    info = {"type": e["damage_type"], "power": r["power"], "crit": crit,
                            "basic": ab["basic"], "added": None, "ignores_pct": e["penetration_pct"]}
                hits.setdefault(tgt.id, []).append((u.id, ab["id"], amount, None, info))
            elif et == "stun":
                if tgt.kind not in STRUCTURES:      # structures cannot be stunned
                    stuns.setdefault(tgt.id, []).append((u.id, ab["id"], e["ticks"], None))
            elif et == "heal":
                size = e["amount"] if combat is None else combat.amount(e["amount"], e, r["power"], bonus=False)
                heals.append((u, ab, tgt, size if neutrals is None else neutrals.support(u, size)))
            elif et == "dash":
                dashes.append((u, ab, r["cell"]))
            elif et == "field":
                new_fields.append((u, ab, r["cell"], e, pct, r.get("power")))
        if combat is not None and tgt is not None:
            for amount, added in combat.added_hits(sim, u, ab, tgt, r["power"]):
                hits.setdefault(tgt.id, []).append((u.id, ab["id"], amount, None, {
                    "type": "energy", "power": r["power"], "crit": False, "basic": True, "added": added}))
        if hk is not None and ab["basic"]:
            hk.on_basic(sim, u, tgt, r["power"], hits)
    if hk is not None:
        hk.collect(sim, groups, hits, stuns, heals)
    for f in detonations:
        for uid in sim.order_ids:
            v = units[uid]
            if v.alive and v.team != f["team"] and v.pos in f["cells"] and (
                    hk is None or v.kind not in STRUCTURES) and (
                    match is None or match.vulnerable(sim, v)) and not (
                    asc is not None and asc.guards_field(sim, v, f)):
                info = None if combat is None else {
                    "type": f["damage_type"], "power": f["power"], "crit": False, "basic": False,
                    "added": None}
                hits.setdefault(uid, []).append((f["src"], f["ability"], f["damage"], f["id"], info))

    for vid, hit in extra:              # area damage of neutral guards, burns
        hits.setdefault(vid, []).append(hit)

    # damage: shields absorb first; several hits on one victim all land
    killers = {}
    for vid in sorted(hits):
        v = units[vid]
        seers = sim.seers(v)
        hp_before = v.hp
        by_hero = {}                    # direct damage by source, for the sovereign buff
        for src, aid, amount, fid, info in sorted(hits[vid], key=lambda h: (h[0], h[1])):
            full = amount
            direct = info is None or info["added"] is None or "burn" not in info["added"]
            fixed = info is not None and "fixed" in info        # a cull: nothing changes its number
            if match is not None and not fixed:
                amount = match.mech.hit(sim, units.get(src), v, amount)
                if neutrals is not None and direct:
                    amount = neutrals.dealt(sim, units.get(src), v, amount)
                if wilds is not None and direct:
                    amount = wilds.dealt(sim, match, units.get(src), v, amount)
                if hk is not None:
                    amount = hk.between(sim, units.get(src), v, amount)
            if combat is not None and not fixed:
                amount = combat.reduce(sim, units.get(src), v, amount, info, hp_before)
            absorbed = 0
            if v.shield > 0 and v.shield_until > tick:
                absorbed = min(v.shield, amount)
                if hk is not None and v.kind == "hero":
                    absorbed = hk.absorb(v, amount)
                else:
                    v.shield -= absorbed
            moved = 0 if hk is None else hk.redirect(sim, v, src, aid, amount - absorbed)
            loss = amount - absorbed - moved
            was_up, had = v.hp > 0, v.hp
            v.hp = max(0, v.hp - loss)
            if direct and src in units:
                by_hero[src] = by_hero.get(src, 0) + loss
            if was_up and v.hp == 0:
                killers[vid] = src
            ev = {"src": src, "dst": vid, "ability": aid, "amount": amount, "hp": v.hp}
            if absorbed:
                ev["absorbed"] = absorbed
            if amount < full:
                ev["resisted"] = full - amount
            if moved:
                ev["redirected"] = moved
            if fid is not None:
                ev["field"] = fid
            if info is not None:
                ev["damage_type"] = info["type"]
                if info["crit"]:
                    ev["critical"] = True
                if info["added"]:
                    ev.update(info["added"])
            sim.emit("attack_hit", seers, **ev)
            if wilds is not None and direct and not fixed:
                wilds.hurt(v, units.get(src), loss)
            if match is not None:
                match.on_damage(sim, v, src, loss, direct)
            if combat is not None:
                combat.landed(sim, units.get(src), v, info)
            if asc is not None:
                asc.hit(sim, units.get(src), v, aid, amount, fid is not None or bool(info and info.get("area")), info)
            if hk is not None:
                hk.struck(sim, units.get(src), v, aid, had - v.hp, info, was_up and v.hp == 0)
        by = None if neutrals is None else neutrals.struck(sim, v, by_hero)
        if by is not None:
            v.hp, killers[vid] = 0, by
            sim.emit("executed", seers, src=by, dst=vid)

    if hk is not None:
        killers.update(hk.take_over(sim, hits))
        heals += hk.now["heals"]

    if wilds is not None:
        heals += wilds.heals(sim, match)

    # 3. heals never bring back a unit that was reduced to 0 on this tick
    if asc is not None:                 # all by the hp before the first of them
        heals = [(u, ab, tgt, asc.incoming(sim, tgt, amount)) for u, ab, tgt, amount in heals]
    for u, ab, tgt, amount in heals:
        if tgt.alive and tgt.hp > 0:
            cap = effective_stats(tgt, sim.kits[tgt.kit], tick)["max_hp"]
            gained = max(0, min(amount, cap - tgt.hp))
            tgt.hp += gained
            if hk is not None:
                hk.healed(sim, u, tgt, tgt.hp - gained, gained)
            if asc is not None:
                asc.gave(u, tgt)
            sim.emit("heal", sim.seers(tgt), src=u.id, dst=tgt.id, ability=ab["id"],
                     amount=gained, hp=tgt.hp)

    # 4. deaths (both sides of a trade die on the same tick)
    fallen = []
    for vid in sorted(hits):
        v = units[vid]
        if v.alive and v.hp <= 0:
            seers = sim.seers(v)
            v.alive = False
            v.windup = None
            v.shield = 0
            v.budget = 0
            set_hold(v)
            for team in seers:
                if team != v.team:
                    sim.known_dead[team].add(vid)
            sim.emit("death", seers, unit=vid, killer=killers.get(vid))
            fallen.append((v, killers.get(vid), seers))
    if match is not None and fallen:
        match.on_deaths(sim, fallen)
        if hk is not None:
            hk.fallen(sim, fallen)

    # 5. stuns; a stun cancels a windup that has not completed yet
    for vid in sorted(stuns):
        v = units[vid]
        if not v.alive or v.m is not None and v.m.get("steadfast"):
            continue
        seers = sim.seers(v)
        for src, aid, ticks, cause in sorted(stuns[vid], key=lambda s: (s[0], s[1])):
            if asc is not None:
                ticks = asc.control(sim, v, ticks)
            v.stun_until = max(v.stun_until, tick + ticks)
            ev = {"src": src, "dst": vid, "ability": aid, "ticks": ticks}
            if cause:
                ev["cause"] = cause
            sim.emit("stun", seers, **ev)
        if v.windup is not None:
            sim.emit("interrupt", seers, unit=vid, ability=v.windup["ability"], cause="stun")
            v.windup = None
            if v.order is not None and v.order["kind"] in ("cast", "attack_once"):
                end_cast(v)

    # 6. dashes
    if dashes:
        _apply_dashes(sim, dashes, occ0, cast_events)
    if hk is not None:
        hk.control(sim, stuns)
        hk.move(sim, groups, occ0, cast_events)

    # 7. fields
    for u, ab, cell, e, pct, power in new_fields:
        fid = "f%d" % sim.next_field
        sim.next_field += 1
        if e["damage"]:
            armed = tick + max(1, e["delay"])
            expire = armed + max(1, e["ticks"]) if e["slow_pct"] else armed + 1
        else:
            armed = tick + 1 + e["delay"]
            expire = armed + max(1, e["ticks"])
        sim.fields.append({
            "id": fid, "team": u.team, "src": u.id, "ability": ab["id"],
            "kind": "damage" if e["damage"] else "slow", "center": cell,
            "radius2": e["radius2"], "armed": armed, "expire": expire,
            "damage": e["damage"] * pct // 100, "slow_pct": e["slow_pct"],
            "cells": frozenset(sim.grid.disc(cell, e["radius2"]))})
        if combat is not None:
            sim.fields[-1].update(damage=combat.amount(e["damage"], e, power) if e["damage"] else 0,
                                  damage_type=e["damage_type"], power=power)


def reveal(sim, actor, team, ticks) -> None:
    """A hostile unit-targeted ability reveals the actor's cell to the target's team."""
    if ticks <= 0:
        return
    until = sim.tick + ticks
    for r in sim.reveals:
        if r["team"] == team and r["cell"] == actor.pos:
            r["until"] = max(r["until"], until)
            break
    else:
        sim.reveals.append({"team": team, "cell": actor.pos, "until": until})
    # Private to the team that gains the sight, like every sighting event.
    sim.emit("reveal", (team,), team=team, unit=actor.id, pos=list(actor.pos), ticks=ticks)


def dash_chain(sim, unit, cell, r2, occupied) -> list:
    """Cells a dash passes through: straight toward `cell`, stopping before walls,
    structures, units and the range limit. Never cuts a wall corner."""
    grid = sim.grid
    chain = []
    for c, sides in line_steps(unit.pos, cell):
        if not grid.walkable(c) or c in occupied or not in_range(unit.pos, c, r2):
            break
        if any(not grid.free[s[1]][s[0]] for s in sides):
            break
        chain.append(c)
    return chain


def _apply_dashes(sim, dashes, occ0, cast_events) -> None:
    chains = {}
    info = {}
    for u, ab, cell in dashes:
        chains[u.id] = dash_chain(sim, u, cell, ab["r2"], occ0)
        info[u.id] = (u, ab)
    # Two dashers that would land on one cell both stop one cell short (repeat).
    while True:
        dest = {}
        for uid, chain in chains.items():
            if chain:
                dest.setdefault(chain[-1], []).append(uid)
        clash = [ids for ids in dest.values() if len(ids) > 1]
        if not clash:
            break
        for ids in clash:
            for uid in ids:
                chains[uid].pop()
    for uid in sorted(chains):
        u, ab = info[uid]
        if not u.alive:
            continue
        origin = u.pos
        if chains[uid]:
            u.pos = chains[uid][-1]
            u.route = None
            u.route_goal = None
        ev = cast_events.get(uid)
        if ev is not None and ev["ability"] == ab["id"]:
            ev["from"] = list(origin)
            ev["to"] = list(u.pos)
        else:
            sim.emit("dash", sim.seers(u), unit=uid, ability=ab["id"], **{
                "from": list(origin), "to": list(u.pos)})

"""Complete current statistics of a hero (mechanic `visible_stats`): for its own team, for enemies that see
it, and as the snapshot kept from the last sighting. Gold, xp, ward charges, orders and item cooldowns are
never part of what an enemy gets."""
from __future__ import annotations

from . import kit_view
from .ruleset import effective_stats


def buffs(sim, u, own=True) -> list:
    """Active temporary effects on the hero, each with its remaining ticks. Enemies do not get those that date
    a cast or the use of an item, which they may not have seen."""
    ms, m, tick, out = sim.match, u.m, sim.tick, []

    def add(name, until, **more):
        if until > tick:
            out.append({"id": name, "ticks_left": until - tick, **more})
    for name, until in sorted(m.get("boons", {}).items()):
        add(name, until)
    add("rune", m.get("rune", 0))
    fx, item = m["fx"], lambda kind: (ms.combat.effect(u, kind) or {}).get("item", kind)
    if fx.get("stacks") and ms.combat.effect(u, "stacking_tempo"):
        add(item("stacking_tempo"), fx["stacks"][1], stacks=fx["stacks"][0])
    if "haste" in m:
        add(item("critical_haste"), m["haste"][1], speed_mc=m["haste"][0])
    if fx.get("guard") and not own:
        if fx["guard"][1] > tick:
            out.append({"id": item("energy_guard"), "energy_reduction_pct": fx["guard"][0]})
    elif fx.get("guard"):
        add(item("energy_guard"), fx["guard"][1], energy_reduction_pct=fx["guard"][0])
    if own and fx.get("charged") and ms.combat.effect(u, "after_cast_hit"):
        add(item("after_cast_hit"), fx["charged"])
    if own and fx.get("empowered"):
        add("next_attack:" + fx["empowered"][0], fx["empowered"][1])
    if ms.neutrals is not None and u.id in ms.neutrals.burning:
        add("burn", ms.neutrals.burning[u.id][1] + 1)
    if ms.neutrals is not None:
        out += ms.neutrals.asc.buffs(sim, u, own)
    if ms.hk is not None:
        out += kit_view.buffs(sim, u, own)
    return out


def extras(sim, u, own=True) -> dict:
    """What no other field states: temporary effects and the bonuses of captured objectives."""
    out = {"buffs": buffs(sim, u, own)}
    n = sim.match.neutrals
    if n is not None:
        out["damage_dealt_pct"] = {"units": n.dealt_pct(sim, u, False), "structures": n.dealt_pct(sim, u, True)}
        out["healing_and_shielding_pct"] = n.support(u, 100)
        if own:
            out.update(n.asc.state(sim, u))
    out.update(_field_slow(sim, u))
    return out


def _field_slow(sim, u) -> dict:
    """slow and speed_mc of a hero on a slowing field, which takes effect at the start of every tick there."""
    asc = None if sim.match.neutrals is None else sim.match.neutrals.asc
    around = [f for f in sim.fields if f["slow_pct"] and f["armed"] <= sim.tick < f["expire"]
              and f["team"] != u.team and u.pos in f["cells"]]
    pct = max((f["slow_pct"] for f in (asc.felt(sim, u, around) if asc else around)), default=0)
    if asc:
        pct = asc.control(sim, u, pct)
    kept = u.slow_pct, u.slow_until
    if not u.alive or pct <= (kept[0] if kept[1] > sim.tick else 0):
        return {}
    u.slow_pct, u.slow_until = pct, sim.tick + 1
    speed = effective_stats(u, sim.kits[u.kit], sim.tick)["speed_mc"]
    u.slow_pct, u.slow_until = kept
    return {"slow": pct, "speed_mc": speed}


def shown(sim, u) -> dict:
    """The statistics that an enemy in sight reads off the hero."""
    st = effective_stats(u, sim.kits[u.kit], sim.tick)
    out = {"damage_pct": st["damage_pct"], "speed_mc": st["speed_mc"]}
    sim.match.combat.view(sim, u, out, own=False, stats=True)
    return {**out, **extras(sim, u, own=False)}


def snapshot(sim, u, tick) -> dict:
    """`shown` for the state at `tick`, as kept in a team's memory while it sees the hero."""
    now, sim.tick = sim.tick, tick
    try:
        return {"max_hp": effective_stats(u, sim.kits[u.kit], tick)["max_hp"], **shown(sim, u)}
    finally:
        sim.tick = now

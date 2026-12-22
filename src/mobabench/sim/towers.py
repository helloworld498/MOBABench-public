"""Tower combat with aggression (optional, `mechanics.tower_aggression`): whom a tower attacks and when it stops.

    tower_aggression  {"protect_range", "cancelled_attack"}
        A tower attacks minions first. A hit of an enemy hero on an allied hero that stands within
        `protect_range` cells of the tower calls the tower onto the attacker, if it can attack it.
        A hero that is its target stays its target until it leaves the range, dies or can no longer
        be targeted (not seen, or no line of sight). A target lost during the windup cancels the
        attack; `cancelled_attack` says what happens to the cooldown that began with it:
        "cooldown_runs" (it goes on) or "ready_again" (the tower may attack at once).
        Optional: `minion_damage_pct`, the share of its damage that a tower deals to minions (100).
    tower_growth      {"interval_ticks", "max_steps", "damage"}: base damage added per step

Without `tower_aggression` towers follow `match_ai._tower`, exactly as in m0 to m3.1.
"""
from __future__ import annotations

from .grid import in_range


def called(sim, ms, u, can_attack):
    """The hero that this tower was called onto by the hits of the last tick: nearest, then lowest id."""
    reach = int(ms.mech.aggression["protect_range"] * 2)
    best = None
    for src, victim in ms.calls:
        a, v = sim.units[src], sim.units[victim]
        if v.team == u.team and in_range(u.pos, v.pos, reach) and can_attack(a):
            key = ((a.pos[0] - u.pos[0]) ** 2 + (a.pos[1] - u.pos[1]) ** 2, a.id)
            best = key if best is None or key < best else best
    return None if best is None else best[1]


def drive(sim, ms, u, choose, attack) -> None:
    """Write the tower's order for this tick. `choose()`: the best target without any call, or None."""
    kit, m, units = sim.kits[u.kit], u.m, sim.units
    basic = kit["basic"]
    if basic is None:
        return
    r2 = kit["abilities"][basic]["r2"]

    def can_attack(t):
        return t.alive and t.id in sim.visible[u.team] and in_range(u.pos, t.pos, r2) \
            and sim.grid.los(u.pos, t.pos)

    cur = None if u.order is None else units[u.order["target"]]
    if cur is not None and not can_attack(cur):
        m.pop("held", None)
        if u.windup is not None:
            sim.emit("interrupt", sim.seers(u), unit=u.id, ability=basic, cause="target_lost", target=cur.id)
            u.windup = None
            if ms.mech.aggression["cancelled_attack"] == "ready_again":
                u.ready[basic] = sim.tick
        u.order = cur = None
    if cur is not None and m.get("held") == cur.id:      # called on this hero: kept, whoever else attacks
        m.pop("called", None)
        return
    call = m.pop("called", None)
    if call is None or not can_attack(units[call]):
        call = called(sim, ms, u, can_attack)
    if u.windup is not None:                        # finish the attack in progress first
        if call is not None:
            m["called"] = call
        return
    if call is not None:
        m["held"] = call
        attack(u, basic, units[call])
    elif cur is None:
        best = choose(r2)
        if best is not None:
            attack(u, basic, best)


def respawn_ticks(r, level, tick, tps) -> int:
    """How long a hero of this level that dies at `tick` is dead."""
    minute = 60 * tps
    if "per_level_ticks" in r:          # match time counts in fractions of a minute
        wait = r["base_ticks"] + r["per_level_ticks"] * (level - 1) + r["per_minute_ticks"] * tick // minute
    else:
        wait = r["base_ticks"] + r["per_minute_ticks"] * (tick // minute)
    return min(wait, r.get("max_ticks", wait))


# ---------------------------------------------------------------- what agents are told
def respawn_text(r) -> str:
    cap = ", in all at most %d ticks" % r["max_ticks"] if "max_ticks" in r else ""
    if "per_level_ticks" in r:
        return ("%d ticks after dying, plus %d ticks for every level above 1 it has when it dies, plus %d ticks "
                "for every minute of match time at that moment (fractions of a minute count; the sum is rounded "
                "down to whole ticks)%s" % (r["base_ticks"], r["per_level_ticks"], r["per_minute_ticks"], cap))
    return "%d ticks after dying, plus %d ticks for every full minute of match time at the moment of death%s" % (
        r["base_ticks"], r["per_minute_ticks"], cap)


def rules_lines(mech) -> list:
    L, a, g = [], mech.aggression, mech.tower_growth
    if a is not None:
        L += ["- Tower targets: a tower can attack an enemy minion or hero that its team sees, inside its attack "
              "range and in its line of sight. With no target it takes the nearest minion (a siege minion before "
              "others), and a hero, the nearest, only if there is no minion; ties go to the lowest id. It keeps its "
              "target while it can attack it, unless it is called as follows.",
              "- Tower aggression: when a hit of an enemy hero lands on an allied hero of the tower that is within %g "
              "cells of the tower, the tower's target becomes the attacker on the next tick, if it can attack it and "
              "it was not called on another hero before (after several such hits on one tick: the nearest attacker). An "
              "attack in its windup is finished first. A tower called on a hero keeps it, whatever else is in range, "
              "until that hero leaves the attack range, dies, is no longer seen or is out of its line of sight. A hero "
              "that comes back is chosen like any other unit." % a["protect_range"],
              "- A tower attack starts when the tower has a target and its cooldown is over; the cooldown counts from "
              "the start of the windup. If the tower can no longer attack the target during the windup, the attack is "
              "cancelled (interrupt, target_lost) and %s. A new target does not change the cooldown. Once launched, a "
              "tower's projectile follows its target at any distance."
              % ("the cooldown runs on" if a["cancelled_attack"] == "cooldown_runs" else "the tower is ready again")]
    if g is not None:
        L.append("- Tower growth: the base damage of a tower attack is the amount of its kit + %d x (T / %d, rounded "
                 "down, at most %d), where T is the tick on which it is launched. damage of a tower you see is the "
                 "current value." % (g["damage"], g["interval_ticks"], g["max_steps"]))
    return L

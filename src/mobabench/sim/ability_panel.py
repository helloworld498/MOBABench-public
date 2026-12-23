"""What a hero's own abilities can do at this moment (`match.ability_panel`): state, numbers and units in reach.

Everything here follows from the kits and from what the hero's team sees. It is worked out for the player as
`basic_attack` already is; nothing is ranked or recommended.
"""
from __future__ import annotations

from .grid import in_range
from .ruleset import STRUCTURES

STATS = (("plating", "Plating"), ("insulation", "Insulation"), ("tempo", "Tempo"), ("speed_mc", "speed_mc"),
         ("attack_range", "basic attack range"))


def _num(v):
    return v // 2 if v % 2 == 0 else v / 2


def _effects(combat, ab, power) -> list:
    """Short texts with the numbers of the effects as they would be now."""
    out = []
    times = " x %d hits" % ab["hits"] if ab["hits"] > 1 else " x %d pulses" % ab["pulses"] if ab["shape"] == "aura" else ""
    for e in ab["effects"] + ab["own"]:
        kind = e["type"]
        size = combat.amount(e["amount"], e, power, bonus=kind == "damage") if "amount" in e else None
        if kind == "damage":
            text = "%d %s damage%s" % (size, e["damage_type"], times)
            if e.get("missing_hp_pct"):
                text += " + %d%% of the target's missing hp" % e["missing_hp_pct"]
            if e.get("wall"):
                text += " (+%d against a wall)" % e["wall"]
        elif kind in ("heal", "shield"):
            text = "%s %d%s" % (kind, size, times)
        elif kind in ("stun", "root", "silence"):
            text = "%s %d ticks" % (kind, e["ticks"])
        elif kind == "slow":
            text = "slow %d%%" % e["slow_pct"]
        elif kind in ("push", "pull"):
            text = "%s %d" % (kind, e["cells"])
        elif kind == "mark":
            text = "mark worth %d %s damage" % (size, e["damage_type"])
        elif kind == "next_attack":
            text = "+%d %s damage on your next %s" % (
                size, e["damage_type"], "basic attack" if e["charges"] == 1 else "%d basic attacks" % e["charges"])
        elif kind == "redirect":
            text = "takes up to %d hp loss for your team" % size
        elif kind == "store":
            text = "releases %d %s damage + what is stored" % (size, e["damage_type"])
        elif kind == "buff":
            text = ", ".join(["%+d %s" % (e[k], word) for k, word in STATS if k in e]
                             + (["%+d%% movement speed" % e["speed_pct"]] if "speed_pct" in e else [])
                             + (["basic attacks heal %d%%" % e["siphon_pct"]] if "siphon_pct" in e else []))
        else:
            continue                    # described in the kit, without a number of its own
        if text not in out:
            out.append(text)
    return out


def _state(sim, u, ab) -> str:
    hk, tick, aid = sim.match.hk, sim.tick, ab["id"]
    again = None if ab["basic"] else hk.recast(u, aid, tick)
    if again is not None:
        return "second use open for %d ticks" % (again["until"] - tick)
    if u.ready[aid] > tick:
        return "ready in %d ticks" % (u.ready[aid] - tick)
    if not ab["basic"] and not sim.match.combat.affordable(u, ab):
        return "not enough mana"
    if u.stun_until > tick:
        return "stunned"
    if hk.waits(sim, u, ab):
        return "locked" if u.lock_until > tick else "silenced" if u.m["on"].get("silence", 0) > tick else "rooted"
    return "ready"


def _reach(sim, u, ab) -> list | None:
    """Ids of the units the ability would reach from here if they stay where they are; None: it is not used on units."""
    units, hk, seen, shape = sim.units, sim.match.hk, sim.visible[u.team], ab["shape"] if not ab["basic"] else None
    sight = lambda v: sim.grid.los(u.pos, v.pos)
    if ab["target"] == "ally":
        return [i for i in sim.hero_ids if units[i].alive and units[i].team == u.team
                and not (ab["others_only"] and i == u.id) and in_range(u.pos, units[i].pos, ab["r2"])
                and (not ab["needs_los"] or sight(units[i]))]
    if ab["target"] == "self" and shape != "around" or shape in ("dash", "blink"):
        return None
    out = []
    for i in sim.order_ids:
        v = units[i]
        if not v.alive or v.team == u.team or i not in seen:
            continue
        if not in_range(u.pos, v.pos, ab["radius2"] if shape == "around" else ab["r2"]):
            continue
        if ab["basic"]:
            ok = sight(v) and sim.match.vulnerable(sim, v)
        elif v.kind in STRUCTURES or (ab["heroes_only"] or shape == "charge") and v.kind != "hero":
            ok = False
        elif ab["target"] == "enemy":
            ok = (not ab["needs_los"] or sight(v)) and hk.problem(sim, u, ab, v) is None
        else:
            ok = shape not in ("cone", "bolt", "charge") or sight(v)
        if ok:
            out.append(i)
    return sorted(out, key=lambda i: units[i].kind != "hero")


def build(sim, u, you) -> list:
    """One entry per ability, the basic attack first. `you`: the hero's own part of the observation."""
    if not u.alive:
        return []
    hk, combat, kit, out = sim.match.hk, sim.match.combat, sim.kits[u.kit], []
    recovery = you["attributes"]["recovery"]
    for aid in kit["ability_order"]:
        ab = hk.ability(sim, u, kit["abilities"][aid])
        entry = {"ability": aid}
        if ab["basic"]:
            b = you["basic_attack"]
            entry.update(state=_state(sim, u, ab), range=_num(ab["r2"]), cooldown_ticks=b["cooldown_ticks"],
                         now=["%d kinetic damage" % b["damage"]])
        else:
            entry["slot"], entry["rank"] = ab["slot"], u.m["kit"]["ranks"][aid]
            if not entry["rank"]:
                out.append({**entry, "state": "not learned"})
                continue
            entry["state"] = _state(sim, u, ab)
            if ab["target"] != "self" and ab["r2"] < 10 ** 4:
                entry["range"] = _num(ab["r2"])
            if ab["radius2"]:
                entry["radius"] = _num(ab["radius2"])
            entry["cooldown_ticks"] = combat.recovered(ab["cooldown"], recovery)
            if ab["mana"]:
                entry["mana"] = ab["mana"]
            entry["now"] = _effects(combat, ab, combat.snapshot(sim, u, ab))
        reach = _reach(sim, u, ab)
        if reach is not None:
            entry["in_reach"] = reach
        out.append(entry)
    return out


def lines(panel) -> str:
    """The panel as text, one line per ability."""
    out = []
    for e in panel:
        head = e["ability"] + (" (%s, rank %d)" % (e["slot"], e["rank"]) if "slot" in e else "")
        parts = [e["state"]] + e.get("now", [])
        parts += ["%s %s" % (k, e[k]) for k in ("range", "radius", "mana") if k in e]
        if "cooldown_ticks" in e:
            parts.append("cooldown %s ticks" % e["cooldown_ticks"])
        if "in_reach" in e:
            parts.append("in reach now: " + (", ".join(e["in_reach"]) or "nobody"))
        out.append("%s: %s" % (head, "; ".join(parts)))
    return "\n".join(out)


def rules_line() -> str:
    return ("- abilities_now lists what your own abilities can do at this moment: state, numbers with your current attributes "
            "(before Plating, Insulation, shields and item percentages), range, mana, the cooldown a use would start, and in_reach: the "
            "units you see that it would reach from your cell if they stay where they are. For a bolt that stops at the first unit it meets "
            "the units in between are not considered. Conditions and further effects are in UNIT KITS.")

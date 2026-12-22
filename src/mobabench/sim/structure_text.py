"""Rules text for layered defences (structures.py) and hardening structures. Generated from the loaded
numbers and the guards of the scenario: the mechanical rule and nothing about its use."""
from __future__ import annotations

NAMES = (("minion, tower, core, neutral", "minion, tower, inhibitor, core, neutral"),
         ("towers and cores", "towers, inhibitors and cores"), ("Towers and cores", "Towers, inhibitors and cores"),
         ("towers or cores", "towers, inhibitors or cores"), ("tower or core", "tower, inhibitor or core"),
         ("towers, cores", "towers, inhibitors, cores"))


SUPER = (("siege minion bonus", "siege or super minion bonus"),
         ("a siege minion's bonus", "a siege or super minion's bonus"))


def with_inhibitors(ms, lines) -> list:
    """The general rules name every kind of structure and minion that exists in this match."""
    if not ms.defences.inhibitors:
        return lines
    out = []
    for line in lines:
        for old, new in NAMES + (SUPER if ms.mech.super is not None else ()):
            line = line.replace(old, new)
        out.append(line)
    return out


def _secs(ticks, tps) -> str:
    return "%d ticks (%g s)" % (ticks, ticks / tps)


def structure_lines(sim) -> list:
    ms, L = sim.match, []
    tps = sim.rules["ticks_per_second"]
    tiers = {sim.units[u].m.get("tier") for u in ms.struct_ids}
    if tiers - {None}:
        L.append("- Both teams have the same structures, in mirrored places. Tiers of towers in this match: %s; "
                 "structures lists the tier, team, lane and kit of each, and UNIT KITS its numbers." % ", ".join(
                     t for t in ("outer", "inner", "base", "core") if t in tiers))
        if "core" in tiers:
            kits = sorted({sim.units[u].kit for u in ms.struct_ids if sim.units[u].m.get("tier") == "core"})
            L.append("- Towers of tier core stand beside the core, belong to no lane and use the kit %s. Every "
                     "tower chooses its target and counts its consecutive hits on its own." % ", ".join(kits))
    g = ms.mech.hardening
    kits = sorted({sim.units[u].kit for u in ms.struct_ids if sim.kits[sim.units[u].kit]["resist"] is not None})
    if g is not None and kits:
        L.append("- Structure growth: at tick T a structure has plating + plating_per_minute x S Plating and "
                 "insulation + insulation_per_minute x S Insulation of its kit's resist, where S = T / %d rounded "
                 "down, at most %d. It holds for structures that were rebuilt as well. plating and insulation in "
                 "structures are the current values and public." % (g["interval_ticks"], g["max_steps"]))
    if not ms.defences.inhibitors:
        return L
    L += ["- What protects what (the same for both teams; guards lists it by id): an inner tower can be damaged "
          "after the outer tower of its lane is destroyed, a base tower after the inner tower of its lane, the "
          "inhibitor after the base tower of any one lane, the core towers while the inhibitor is destroyed, the "
          "core while the inhibitor and both core towers are destroyed." if tiers >= {"outer", "inner", "base", "core"}
          else "- What protects what is listed by id in guards and is the same for both teams.",
          "- Towers never come back. An inhibitor stands again at full hp %s after it was destroyed, at the start "
          "of a tick, before waves of that tick start. From then on everything it guards is protected again; what "
          "was destroyed stays destroyed. A destroyed inhibitor pays no gold or xp. Its destruction and return are "
          "announced to both teams (structure_destroyed, structure_restored), and respawn_in in structures counts "
          "down." % _secs(ms.mech.on["inhibitor"]["respawn_ticks"], tps),
          "- When a structure becomes protected again, orders to attack it end (target_invulnerable), an attack in "
          "its windup misses, and a projectile that arrives later has no effect."]
    s = ms.mech.super
    if s is not None:
        L.append("- Super minions: when a wave starts while a team's inhibitor is destroyed, the other team's wave "
                 "has one more minion, a %s, last in line (after a siege minion), in each lane where that team's base tower is destroyed. "
                 "Those already on the map stay when the inhibitor returns; later waves have none until it is "
                 "destroyed again. Super minions follow the same rules as other minions and count as minions for "
                 "structure resistance. Each keeps the maximum hp of its kit plus %d x (its spawn tick / %d, rounded "
                 "down, at most %d); its damage does not grow. Its hits on structures deal %d%% of its damage. It is "
                 "worth %d gold and the xp of any minion."
                 % (s["kit"], s["hp_per_step"], s["interval_ticks"], s["max_steps"], s["structure_damage_pct"], s["gold"]))
    return L


def level_line(sim) -> list:
    """Only where a kit in the match has an ability with a level requirement."""
    if any(ab["min_level"] > 1 for u in sim.hero_ids for ab in sim.kits[sim.units[u].kit]["abilities"].values()):
        return ["- An ability with min_level can be used from that hero level on; before, orders to cast it are "
                "rejected (level_too_low)."]
    return []

"""Rules text for the optional engine features: projectiles, order delay and
match mode. Generated from the loaded ruleset; empty when none is in use, so a
plain tactical scenario's rules text is unchanged.
"""
from __future__ import annotations

from . import ability_panel, combat_text, kit_text, neutral_text, structure_text, towers, wilds_text
from .mechanics import Mechanics, rules_lines


def _secs(ticks, tps) -> str:
    return "%g s" % (ticks / tps)


def extra_sections(sim) -> list:
    L = []
    add = L.append
    tps = sim.rules["ticks_per_second"]
    kits_in_play = {sim.units[u].kit for u in sim.units}
    if sim.match is not None:
        kits_in_play |= set(sim.match.cfg["waves"]["composition"])
        kits_in_play |= {s["kit"] for s in sim.match.sites}
        if sim.match.mech.siege is not None:
            kits_in_play.add(sim.match.mech.siege["kit"])
        if sim.match.mech.super is not None and sim.match.defences.inhibitors:
            kits_in_play.add(sim.match.mech.super["kit"])
    if any(ab["proj"] for k in kits_in_play for ab in sim.kits[k]["abilities"].values()):
        add("")
        add("PROJECTILES")
        add("- An ability with projectile_speed_mc does not take effect when its windup ends. "
            "It launches a projectile from the caster's cell, which then moves that many "
            "milli-cells per tick (1000 = one cell) in a straight line toward its target. A "
            "projectile aimed at a unit follows that unit's current cell, whether or not the "
            "caster still sees it; one aimed at the ground flies to that cell. It takes effect "
            "on the tick it arrives, with the caster's damage bonus from launch time.")
        ghosts = any(ab["through_walls"] for k in kits_in_play for ab in sim.kits[k]["abilities"].values())
        add("- A projectile is destroyed without effect if it enters a wall cell" + (
            " (not one of an ability with projectile_ignores_walls)" if ghosts else "") + " or if its "
            "target unit dies first. You see your team's projectiles and any projectile over "
            "a cell your team sees.")
    if sim.delays:
        add("")
        add("ORDER DELAY")
        add("- Some units have an order delay, listed for every unit of both teams in "
            "order_delay_ticks. Each of that unit's orders is delivered that many ticks "
            "later than its 'at' offset; an order may therefore take effect in the next "
            "window. Nothing else about the unit differs.")
    if sim.match is None:
        return L
    ms = sim.match
    c = ms.cfg
    eco, lv, w, mn = c["economy"], c["levels"], c["waves"], c["minions"]
    own_rule = ms.mech.aggression is not None       # towers have a rule of their own (towers.py)
    add("")
    add("MATCH: LANES, MINIONS, TOWERS, CORES")
    add("- Unit kinds: hero (the only kind players control), minion, tower, core, neutral. "
        "Minions, towers and neutral guards follow the fixed rules below and are executed "
        "by the same order executor as heroes. Every unit obeys the same range, sight, "
        "collision and cooldown rules; one unit per cell.")
    add("- Each lane is a list of waypoints from the %s side to the %s side. Starting at "
        "tick %d and every %d ticks (%s) after that, each team spawns one wave per lane at "
        "its end of the lane: %s, one every %d ticks. If the spawn cell is occupied the "
        "minion appears on the nearest free neighbouring cell."
        % (sim.teams[0], sim.teams[1], w["first_tick"], w["interval_ticks"],
           _secs(w["interval_ticks"], tps), ", ".join(w["composition"]), w["stagger_ticks"]))
    add("- A minion with no target walks to its next lane waypoint (a waypoint counts as "
        "passed within 2.5 cells). A minion attacks an enemy unit that its team sees, within "
        "%g cells of it and in its line of sight. It re-chooses every %d ticks, or when its "
        "target dies, is no longer seen, or is more than %g cells away." % (
            mn["aggro_range"], mn["retarget_ticks"], mn["leash_range"])
        + ("" if own_rule else " A tower attacks an "
           "enemy unit its team sees inside its attack range with line of sight, and keeps its "
           "target while that stays true."))
    add("- Target choice for minions" + ("" if own_rule else " and towers") + ", in this order: (1) an enemy hero that "
        "damaged one of their allied heroes in the last %d ticks" % c["aggressor_ticks"]
        + ("" if own_rule else " (a tower switches to such a hero immediately)") + "; (2) enemy minions; (3) enemy towers and cores that can be "
        "damaged; (4) other enemy heroes. Within a class: nearest first, then lowest id. "
        "Neutral units are never chosen.")
    add("- Blocked movement in a match: the search for a way around units stops after "
        "examining %d cells for a hero and %d cells for a minion or neutral guard; if no way "
        "is found within that, the unit waits and tries again."
        % (c["replan_cell_limit"], c["minion_replan_cell_limit"]))
    add("- Towers and cores stand on their cell, block movement (also after destruction: the "
        "rubble stays), cannot be stunned, and give their team sight. A structure listed in "
        "'guards' cannot be damaged or targeted (target_invulnerable) until every structure "
        "in at least one of its guard groups is destroyed. Positions, destruction and "
        "vulnerability of all towers and cores are public; their hp is seen like any unit's.")
    if c.get("tower_sides"):
        add("- Sides of towers: %s; structures lists the team of each. A tower attacks only units of the other team. It "
            "never attacks or damages a unit of its own team, wherever that unit stands." % ", ".join(
                "ids that start with %st_ are towers of %s" % (t[0], t) for t in sim.teams))
    for line in structure_text.structure_lines(sim):
        add(line)
    for line in rules_lines(c) + combat_text.minion_lines(ms.mech, c):
        add(line)
    L.extend(combat_text.damage_lines(ms))
    L.extend(combat_text.mana_lines(ms))
    if ms.hk is not None:
        L = kit_text.adapt("\n".join(L), kit_text.MATCH_CHANGES).split("\n") + kit_text.section(ms)
        if ms.resume:
            L.append("- After a cast: a hero that was carrying out an attack order (not attack_once) when a cast order arrived goes back to that "
                     "attack as soon as the cast has taken effect or has ended without effect; the order shows it as then. Any order you "
                     "give in between replaces both. After an ability with a channel, a rejected order, or a cast that "
                     "interrupted no attack order, the hero holds.")
        if c.get("ability_panel"):
            L.append(ability_panel.rules_line())
        add = L.append
    add("")
    add("MATCH: ECONOMY AND HEROES")
    add("- Every hero starts with %d gold and gains %d gold every %d ticks, alive or dead. "
        "Gold is private to your team." % (eco["start_gold"], eco["passive_gold"],
                                           eco["passive_interval_ticks"]))
    mode = Mechanics(c.get("mechanics")).farming
    worth = "gold" if ms.mech.growth or ms.mech.siege else "%d gold" % eco["minion_gold"]
    if mode is None:
        add("- Bounties. When a minion dies, the living enemy heroes within %g cells of it split "
            "%d gold and %d xp equally (integer division); who struck the last blow does not "
            "matter, a hero that dies on the same tick still receives its share, and with no enemy "
            "hero in that radius nobody receives anything." % (
                eco["share_radius"], eco["minion_gold"], eco["minion_xp"]) + _other_bounties(eco))
    else:
        gold = {
            "shared": "Its %s is split equally among the same heroes; who struck the last blow "
                      "does not matter." % worth,
            "proximity": "Its %s is split equally among the living enemy heroes that have it "
                         "within the range of their own basic attack; who struck the last blow does "
                         "not matter." % worth,
            "precision": "Its %s goes to the hero whose hit, with any ability, brought its hp to "
                         "0. If a minion, a tower or any other unit dealt that hit, nobody receives "
                         "gold. Hits that land on the same tick are applied in order of their users' "
                         "ids, heroes before minions and towers." % worth}[mode]
        add("- Bounties. When a minion dies, the living enemy heroes within %g cells of it split %d xp "
            "equally. %s Divisions round down, and a hero that dies on the same tick still receives "
            "its part." % (eco["share_radius"], eco["minion_xp"], gold)
            + _other_bounties(eco).replace("the same way", "split equally within %g cells"
                                           % eco["share_radius"], 1))
    add("- A hero kill pays %d gold to the killing hero and %d gold to every other enemy "
        "hero that damaged the victim in the last %d ticks; %d + %d x victim level xp is "
        "split among the killer and the enemy heroes within %g cells."
        % (eco["hero_gold"], eco["hero_assist_gold"], eco["assist_window_ticks"],
           eco["hero_xp_base"], eco["hero_xp_per_level"], eco["share_radius"]))
    add("- Levels: total xp needed for levels 1..%d is %s. Each level above 1 adds %d%% of "
        "the kit's base hp to maximum hp and %d percentage points to damage dealt. Damage "
        "bonuses (level, %swarden buff) add up and multiply every damage number of "
        "the hero's abilities, rounded down."
        % (len(lv["xp_to_reach"]), lv["xp_to_reach"], lv["max_hp_pct_per_level"],
           lv["damage_pct_per_level"], "" if ms.shop else "items, "))
    if ms.neutrals is not None:
        L[-1] = L[-1].replace("bonuses (level, warden buff) add up and multiply", "bonuses (level) multiply")
    if ms.hk is not None:
        L[-1] = L[-1].split(" percentage points to damage dealt.")[0] + "% of the kit's number to the damage of its basic attack."
    add("- A dead hero respawns at its spawn cell (or the nearest free cell of its base) %s. "
        "Hero deaths and respawns are announced to both teams; the killer "
        "is named only to teams that saw the death." % towers.respawn_text(c["respawn"]))
    L.extend(structure_text.level_line(sim))
    add("- Base: inside your base rectangle a hero that has taken no damage in the last %d "
        "ticks regains %d%% of maximum hp per tick, and ward charges refill. Items can only "
        "be bought there." % (c["base"]["combat_ticks"], c["base"]["heal_pct_per_tick"]))
    if ms.shop:
        L.extend(combat_text.shop_lines(ms))
    else:
        add("- Items (at most %d, duplicates allowed, no selling): %s."
            % (ms.max_slots, "; ".join("%s costs %d: %s" % (i["id"], i["cost"], i["text"])
                                       for i in ms.items.values())))
    add("- An enemy that sees your hero sees its level and items, never its gold.")
    L.extend(neutral_text.stats_lines(ms))
    add("")
    add("MATCH: EXTRA ORDERS")
    if mode is not None:
        add("- attack_once {target}: like attack, but for one basic attack only. The unit approaches "
            "if the target is out of range, waits if the attack is not ready, starts it as soon as "
            "both allow, and holds when its windup ends, whether it hit or missed.")
    if ms.shop:
        L.extend(combat_text.order_lines())
    else:
        add("- buy {item}: instant when delivered; your hero must be alive inside its base with "
            "enough gold and a free slot. It does not replace the hero's standing order. "
            "Rejections: unknown_item, not_in_base, not_enough_gold, no_free_slot.")
    add("- recall: the hero stands still for %d ticks, then appears at its spawn cell. Any "
        "damage taken, a stun or any new order%s cancels it (interrupted). Rejected inside "
        "your own base (already_in_base). Enemies that see the hero see the channel."
        % (c["recall"]["channel_ticks"], " except ward and use" if ms.shop else ""))
    wd = c["wards"]
    add("- ward {target cell}: instant; places a ward on a floor cell within %g cells in "
        "line of sight. It gives your team sight radius %g for %d ticks, cannot be attacked, "
        "and is seen by enemies who see its cell. Costs one ward charge; a hero holds at "
        "most %d (more with some items) and refills only in base. Rejections: "
        "no_ward_charges, blocked_cell, out_of_range, no_line_of_sight."
        % (wd["place_range"], wd["sight"], wd["ticks"], wd["max_charges"]))
    L.extend(wilds_text.role_lines(sim))
    if ms.lane_of:
        L.extend(["", "MATCH: ASSIGNED LANES",
                  "- Before the match every hero%s was assigned to one lane; you are told those of your team. An "
                  "assignment is not a restriction: a hero may leave its lane at any time, for example to help its team, "
                  "and come back or not. Every hero decides this itself." % (" except the Striders" if ms.striders else "")])
    L.extend(wilds_text.sight_lines(sim))
    if ms.sites:
        cp, bs = c["camps"], c["boss"]
        add("")
        add("MATCH: NEUTRAL UNITS")
        add("- Neutral guards stand on the cells listed in neutral_sites and are hostile to "
            "both teams. A guard attacks the unit that damaged it most recently (if several "
            "did on the same tick: the one that dealt the most, then the nearest; if still "
            "tied its target does not change) while that unit is "
            "alive, in the guard's sight and within %g cells (warden: %g) of the guard's "
            "home cell; otherwise it walks home and returns to full hp on arrival. A camp "
            "guard reappears %d ticks after it dies." % (cp["leash_range"], bs["leash_range"],
                                                         cp["respawn_ticks"]))
        if ms.wilds is not None:
            L[-1:] = wilds_text.camp_lines(sim)
            L.extend(neutral_text.objective_lines(ms))
        elif ms.neutrals is not None:
            L[-1] = L[-1].replace(" (warden: %g)" % bs["leash_range"], "").replace(
                "- Neutral guards stand on the cells listed in neutral_sites", "- Camp guards stand on the cells "
                "listed in neutral_sites without a type")
            L.extend(neutral_text.objective_lines(ms))
        elif any(s["boss"] for s in ms.sites):
            add("- The warden first appears at tick %d and reappears %d ticks after it dies. "
                "When it dies, every hero of the team that dealt more damage to it on that "
                "tick (nobody if both teams dealt the same) deals %d percentage "
                "points more damage for %d ticks. Its appearance, its death, the team that "
                "took it and the next appearance tick are announced to both teams."
                % (bs["first_spawn_tick"], bs["respawn_ticks"], bs["buff"]["damage_pct"],
                   bs["buff"]["ticks"]))
    add("")
    add("MATCH: WHAT YOU ARE TOLD")
    add("- units_other lists the living minions, towers, cores and neutral units your team "
        "can see (your own always). Attack and cast events between units that are not "
        "heroes are left out of your event list. Enemy minions out of sight are not "
        "listed or remembered.")
    if mode is not None:
        add("- Every minion, tower and neutral unit in units_other is shown with hp, max_hp, the "
            "target it is attacking (null if none), windup_left (ticks until its attack in progress "
            "takes effect or is launched, null if none is in progress) and ready_in (ticks until it "
            "can start its next attack); stun is listed while it is stunned. Every projectile is "
            "shown with its position, target, speed_mc and damage (before a structure's or a "
            "consecutive hit's percentage is applied%s)." % (
                (", before a siege minion's bonus" if ms.mech.siege else "")
                + (", before Plating or Insulation" if ms.combat and ms.combat.resist else "")
                + ("; a critical hit is included, added damage is not" if ms.shop else ""))
            + (" damage is null for a projectile of an enemy hero your team does not see." if ms.combat else ""))
    if ms.neutrals is not None:
        L = [ln.replace(" (the warden %d and %d)" % (eco["boss_gold"], eco["boss_xp"]), "").replace(
            "A neutral guard pays", "A camp guard pays") for ln in L]
    if ms.wilds is not None:
        L = [ln.replace("A camp guard pays %d gold and %d xp" % (eco["camp_gold"], eco["camp_xp"]),
                        "A camp creature pays the gold and xp of its kind (NEUTRAL UNITS)").replace(
            "A neutral guard pays %d gold and %d xp (the warden %d and %d)" % (
                eco["camp_gold"], eco["camp_xp"], eco["boss_gold"], eco["boss_xp"]),
            "A camp creature pays the gold and xp of its kind (NEUTRAL UNITS)") for ln in L]
    return structure_text.with_inhibitors(ms, L)


def _other_bounties(eco) -> str:
    return (" A neutral "
            "guard pays %d gold and %d xp (the warden %d and %d) the same way to the heroes of "
            "the team that dealt more damage to it on the tick it died (nobody on an exact "
            "tie), the killer always included. A destroyed tower pays %d "
            "gold to every hero of the other team and %d xp split among those near it."
            % (eco["camp_gold"], eco["camp_xp"], eco["boss_gold"], eco["boss_xp"],
               eco["tower_gold"], eco["tower_xp"]))

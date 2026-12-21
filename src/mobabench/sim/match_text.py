"""Rules text for the optional engine features: projectiles, order delay and
match mode. Generated from the loaded ruleset; empty when none is in use, so a
plain tactical scenario's rules text is unchanged.
"""
from __future__ import annotations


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
    if any(ab["proj"] for k in kits_in_play for ab in sim.kits[k]["abilities"].values()):
        add("")
        add("PROJECTILES")
        add("- An ability with projectile_speed_mc does not take effect when its windup ends. "
            "It launches a projectile from the caster's cell, which then moves that many "
            "milli-cells per tick (1000 = one cell) in a straight line toward its target. A "
            "projectile aimed at a unit follows that unit's current cell, whether or not the "
            "caster still sees it; one aimed at the ground flies to that cell. It takes effect "
            "on the tick it arrives, with the caster's damage bonus from launch time.")
        add("- A projectile is destroyed without effect if it enters a wall cell or if its "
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
        "target dies, is no longer seen, or is more than %g cells away. A tower attacks an "
        "enemy unit its team sees inside its attack range with line of sight, and keeps its "
        "target while that stays true." % (mn["aggro_range"], mn["retarget_ticks"],
                                           mn["leash_range"]))
    add("- Target choice for minions and towers, in this order: (1) an enemy hero that "
        "damaged one of their allied heroes in the last %d ticks (a tower switches to such a "
        "hero immediately); (2) enemy minions; (3) enemy towers and cores that can be "
        "damaged; (4) other enemy heroes. Within a class: nearest first, then lowest id. "
        "Neutral units are never chosen." % c["aggressor_ticks"])
    add("- Blocked movement in a match: the search for a way around units stops after "
        "examining %d cells for a hero and %d cells for a minion or neutral guard; if no way "
        "is found within that, the unit waits and tries again."
        % (c["replan_cell_limit"], c["minion_replan_cell_limit"]))
    add("- Towers and cores stand on their cell, block movement (also after destruction: the "
        "rubble stays), cannot be stunned, and give their team sight. A structure listed in "
        "'guards' cannot be damaged or targeted (target_invulnerable) until every structure "
        "in at least one of its guard groups is destroyed. Positions, destruction and "
        "vulnerability of all towers and cores are public; their hp is seen like any unit's.")
    add("")
    add("MATCH: ECONOMY AND HEROES")
    add("- Every hero starts with %d gold and gains %d gold every %d ticks, alive or dead. "
        "Gold is private to your team." % (eco["start_gold"], eco["passive_gold"],
                                           eco["passive_interval_ticks"]))
    add("- Bounties. When a minion dies, the living enemy heroes within %g cells of it split "
        "%d gold and %d xp equally (integer division); who struck the last blow does not "
        "matter, a hero that dies on the same tick still receives its share, and with no enemy hero in that radius nobody receives anything. A neutral "
        "guard pays %d gold and %d xp (the warden %d and %d) the same way to the heroes of "
        "the team that dealt more damage to it on the tick it died (nobody on an exact "
        "tie), the killer always included. A destroyed tower pays %d "
        "gold to every hero of the other team and %d xp split among those near it."
        % (eco["share_radius"], eco["minion_gold"], eco["minion_xp"], eco["camp_gold"],
           eco["camp_xp"], eco["boss_gold"], eco["boss_xp"], eco["tower_gold"],
           eco["tower_xp"]))
    add("- A hero kill pays %d gold to the killing hero and %d gold to every other enemy "
        "hero that damaged the victim in the last %d ticks; %d + %d x victim level xp is "
        "split among the killer and the enemy heroes within %g cells."
        % (eco["hero_gold"], eco["hero_assist_gold"], eco["assist_window_ticks"],
           eco["hero_xp_base"], eco["hero_xp_per_level"], eco["share_radius"]))
    add("- Levels: total xp needed for levels 1..%d is %s. Each level above 1 adds %d%% of "
        "the kit's base hp to maximum hp and %d percentage points to damage dealt. Damage "
        "bonuses (level, items, warden buff) add up and multiply every damage number of "
        "the hero's abilities, rounded down."
        % (len(lv["xp_to_reach"]), lv["xp_to_reach"], lv["max_hp_pct_per_level"],
           lv["damage_pct_per_level"]))
    r = c["respawn"]
    add("- A dead hero respawns at its spawn cell (or the nearest free cell of its base) "
        "%d ticks after dying, plus %d ticks for every full minute of match time at the "
        "moment of death. Hero deaths and respawns are announced to both teams; the killer "
        "is named only to teams that saw the death." % (r["base_ticks"], r["per_minute_ticks"]))
    add("- Base: inside your base rectangle a hero that has taken no damage in the last %d "
        "ticks regains %d%% of maximum hp per tick, and ward charges refill. Items can only "
        "be bought there." % (c["base"]["combat_ticks"], c["base"]["heal_pct_per_tick"]))
    add("- Items (at most %d, duplicates allowed, no selling): %s."
        % (ms.max_slots, "; ".join("%s costs %d: %s" % (i["id"], i["cost"], i["text"])
                                   for i in ms.items.values())))
    add("- An enemy that sees your hero sees its level and items, never its gold.")
    add("")
    add("MATCH: EXTRA ORDERS")
    add("- buy {item}: instant when delivered; your hero must be alive inside its base with "
        "enough gold and a free slot. It does not replace the hero's standing order. "
        "Rejections: unknown_item, not_in_base, not_enough_gold, no_free_slot.")
    add("- recall: the hero stands still for %d ticks, then appears at its spawn cell. Any "
        "damage taken, a stun or any new order cancels it (interrupted). Rejected inside "
        "your own base (already_in_base). Enemies that see the hero see the channel."
        % c["recall"]["channel_ticks"])
    wd = c["wards"]
    add("- ward {target cell}: instant; places a ward on a floor cell within %g cells in "
        "line of sight. It gives your team sight radius %g for %d ticks, cannot be attacked, "
        "and is seen by enemies who see its cell. Costs one ward charge; a hero holds at "
        "most %d (more with some items) and refills only in base. Rejections: "
        "no_ward_charges, blocked_cell, out_of_range, no_line_of_sight."
        % (wd["place_range"], wd["sight"], wd["ticks"], wd["max_charges"]))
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
        if any(s["boss"] for s in ms.sites):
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
    return L

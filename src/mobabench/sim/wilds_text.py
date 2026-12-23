"""Rules text for brush, sight and wards, and for the camps of wilds.py. Generated from the loaded numbers: what
happens and what is shown, and nothing about when to use it."""
from __future__ import annotations

WORDS = {"force": "Force", "flux": "Flux", "recovery": "Recovery"}


def sight_lines(sim) -> list:
    """What sight is worth knowing about: what is missing without it, and what a ward adds."""
    ms = sim.match
    if ms is None or ms.wilds is None:
        return []
    wd = ms.cfg["wards"]
    secs = wd["ticks"] / sim.rules["ticks_per_second"]
    L = ["", "MATCH: SIGHT, BRUSH AND WARDS"]
    if sim.grid.covered:
        L.append(
            "- Brush. '~' cells are floor covered with brush; brush cells that touch along an edge are one patch. "
            "Units walk and fight in it as on floor. A cell of brush is seen only from inside the same patch: a team "
            "without a unit or ward in that patch does not see who stands in it, however near its units are, and a "
            "tower does not either. Whoever stands in brush sees out of it as usual, and brush hides nothing behind "
            "it. A hero that uses an ability or attack on an enemy unit from brush is revealed (see Reveal).")
    L.append(
        "- What your team does not see is missing from your observation. An enemy hero on such cells is not in "
        "enemies_visible, you get no event about what it does there, and it cannot be the target of an attack or of an "
        "ability aimed at a unit. Nothing announces its approach; it is listed from the first boundary at which it "
        "stands on a cell your team sees. A hero with speed_mc 250 walks 2.5 cells per second, so between one that "
        "appears 8 cells away and one that appears 3 cells away there are 2 seconds, that is, two decisions.")
    L.append(
        "- What a ward adds. It shows its surroundings to your whole team for %g s wherever your heroes are: every "
        "enemy hero, minion and camp creature on the cells it sees is listed with its position at each boundary, and a "
        "hero that enters them is reported (sighted, with the ward as by). A ward in brush also sees that patch. "
        "Enemies see a ward only when they see its cell." % secs)
    L.append(
        "- Ward charges. Every hero starts the match with %d and has %d again whenever it stands in its base, so also "
        "each time it respawns. The number you hold is wards in your own entry (you). A charge that has not been placed "
        "shows nothing, and charges above %d are not kept." % (wd["start_charges"], wd["max_charges"], wd["max_charges"]))
    return L


def role_lines(sim) -> list:
    """The one assigned role. It says what is assigned and what comes with it, nothing about how to play it."""
    ms = sim.match
    if not ms.striders:
        return []
    knife = next(i for i, it in ms.items.items() if it.get("effect", {}).get("type") == "hunter")
    return ["", "MATCH: THE STRIDER",
            "- Each team has exactly one Strider, assigned before the match and the same hero until its end: %s. No "
            "other hero can become it." % ", ".join("%s for %s" % (ms.striders[t], t) for t in sim.teams),
            "- The Strider is assigned to the wilds instead of a lane: the camps, the creatures of the river and the "
            "objectives. The other heroes of its team are assigned to the lanes.",
            "- Only the Strider can buy %s; the order of any other hero is rejected (not_your_role). Apart from this "
            "the Strider follows the same rules as every hero, and every hero may fight camps." % knife]


def camp_lines(sim) -> list:
    ms = sim.match
    cfg, eco = ms.wilds.cfg, ms.cfg["economy"]
    g, r = cfg["growth"], cfg["clear_heal"]
    used = []
    for s in ms.wilds.sites:
        if s["camp"] not in used:
            used.append(s["camp"])
    L = ["- Camps stand on the sites in neutral_sites that have a camp (its kind). Their creatures are hostile to both "
         "teams and attack nobody who has not damaged them or another creature of their camp. A creature attacks the "
         "unit that damaged it most recently (several on one tick: the one that dealt the most, then the nearest) "
         "while that unit is alive, in its sight and within %g cells of its home cell; otherwise it walks home and "
         "has full hp again on arrival." % cfg["leash_range"],
         "- Kinds of camps, with the gold and xp of each creature:\n" + "\n".join(_camp(k, cfg["camps"][k]) for k in used),
         "- Growth: a creature that appears at tick T keeps the values of step T / %d, rounded down, at most %d. Each "
         "step adds %d%% of the kit's hp, %d%% of its damage, %d%% of the gold and %d%% of the xp."
         % (g["interval_ticks"], g["max_steps"], g["hp_pct"], g["damage_pct"], g["gold_pct"], g["xp_pct"]),
         "- Reward: gold and xp of a creature are split equally, rounded down, among the living heroes within %g cells "
         "of the team that dealt more damage to it on the tick it died (nobody on an exact tie). When the last "
         "creature of a camp dies, the camp is cleared: the hero that dealt that last hit regains %d%% of its maximum "
         "hp and %d%% of its maximum mana, and the respawn time of the camp starts."
         % (eco["share_radius"], r["max_hp_pct"], r["max_mana_pct"]),
         "- What you know about camps: match.camps holds, for each camp, only what your team has seen. last_seen_tick: "
         "when your team last saw the site or a creature of the camp (null: never). creatures_seen: how many of its "
         "creatures were in sight then. next_spawn_tick: known when your team saw the camp being cleared, or before "
         "the first appearance; null once that tick has passed, and otherwise. Nobody tells you that a camp out of your sight was cleared. "
         "camp_cleared events go to the teams that saw it."]
    if any(it.get("effect", {}).get("type") == "hunter" for it in ms.items.values()):
        L.append("- Culling: a unit that was culled by a hero of a team cannot be culled by that team again for %d ticks "
                 "(culled_recently). A cull takes effect on the tick of the order, together with all other hits of that "
                 "tick. Other rejections: target_not_visible, out_of_range, bad_target (not a neutral unit), on_cooldown."
                 % cfg["cull_lock_ticks"])
    return L


def _camp(name, c) -> str:
    many = "%d creatures (%s)" % (len(c["units"]), c["units"][0]) if len(c["units"]) > 1 else "one creature"
    out = "  %s: %s, %d gold and %d xp each; first at tick %d, again %d ticks after it was cleared." % (
        name, many, c["gold"], c["xp"], c["first_spawn_tick"], c["respawn_ticks"])
    if "buff" in c:
        out += " The hero that clears it has the buff rune for %d ticks or until it dies: %s." % (
            c["buff"]["ticks"], ", ".join("+%d %s" % (c["buff"][k], w) for k, w in WORDS.items()))
    if "beacon" in c:
        out += (" It never attacks: it walks back and forth along the river near its site, and has full hp again after "
                "50 ticks without damage. The team that clears it gets a beacon on the site: a ward with sight radius "
                "%g for %d ticks that costs no charge." % (c["beacon"]["sight"], c["beacon"]["ticks"]))
    return out

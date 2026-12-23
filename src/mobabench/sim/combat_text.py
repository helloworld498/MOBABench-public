"""Rules text for the mechanics of combat.py, shop.py, minion growth and siege minions. Generated
from the loaded numbers: the mechanical rule and nothing about its use."""
from __future__ import annotations

from .combat import CRIT_PCT, TEMPO_CAP


def _name(iid, items) -> str:
    it = items[iid]
    parts = ""
    if "recipe" in it:
        parts = " (components: %s)" % ", ".join(it["recipe"])
    return "  %s, %d gold%s: %s" % (iid, it["cost"], parts, it["text"])


def minion_lines(mech, cfg) -> list:
    L, eco = [], cfg["economy"]
    if mech.siege is not None:
        s = mech.siege
        L.append("- Siege minions: the first wave at or after tick %d and every %s wave after it contain one "
                 "%s per lane and team, last in line. Its hits on towers and cores deal %d%% of its damage. A "
                 "tower choosing a new target takes a siege minion before other minions."
                 % (s["first_tick"], _ordinal(s["every_waves"]), s["kit"], s["structure_damage_pct"]))
    if mech.growth is not None:
        g = mech.growth
        hp = ", ".join("+%d for %s" % (n, k) for k, n in g["hp"].items()
                       if k in cfg["waves"]["composition"] or mech.siege and k == mech.siege["kit"])
        L.append("- Minion growth: a minion that spawns at tick T keeps for its whole life the values of step "
                 "T / %d, rounded down, at most %d. Each step adds maximum hp (%s), %d%% of the kit's damage "
                 "and %d gold to the %d it is worth%s. Heroes' levels have no influence, and both teams' "
                 "minions are the same."
                 % (g["interval_ticks"], g["max_steps"], hp, g["damage_pct"], g["gold"], eco["minion_gold"],
                    " (a siege minion is always worth %d)" % mech.siege["gold"] if mech.siege else ""))
    if L:
        L.append("- A minion you see is shown with damage_pct (its damage in percent of its kit's numbers) and "
                 "gold (what it is worth).")
    return L


def _ordinal(n) -> str:
    return {1: "single", 2: "second", 3: "third"}.get(n, "%dth" % n)


def damage_lines(ms) -> list:
    c = ms.combat
    if c is None or not c.resist:
        return []
    L = ["", "MATCH: DAMAGE AND ATTRIBUTES"]
    add = L.append
    add("- Every damage number has a type: energy where the kit says damage_type energy, pure where it says "
        "pure, otherwise kinetic. Plating reduces kinetic damage, Insulation reduces energy damage, nothing "
        "reduces pure damage. A hit deals damage x 100 / (100 + R), where R is the victim's Plating or "
        "Insulation after penetration and never below 0. Kits give both at level 1 and the growth per later "
        "level (resist); fractions of growth count. A kit without resist (%s) has 0 of both."
        % ("most minions, " + ("some camp creatures" if ms.wilds is not None else "camp guards" if ms.neutrals is not None else "neutral guards") if ms.defences.inhibitors else "minions, towers, cores, neutral guards"))
    if any(e["penetration_pct"] for u in ms.struct_ids for ab in ms.kits[u]["abilities"].values() for e in ab["effects"]):
        add("- penetration_pct of a damage effect: that share of the victim's Plating (of its Insulation for energy "
            "damage) does not count for the hit%s." % (", and Breach or Disruption is subtracted from the rest" if c.shop else ""))
    if c.shop:
        add("- Attributes come from items. Force and Flux: an effect with force_pct and flux_pct has the value "
            "(number x damage_pct + force_pct x Force + flux_pct x Flux) / 100; heals and shields leave out "
            "damage_pct. Tempo: a basic attack's cooldown and windup are divided by (100 + Tempo) / 100, with "
            "at most %d Tempo; fractions of a cooldown tick are carried to the next attack. Precision: the "
            "chance in percent (at most 100) that a basic attack is critical and deals %d%% damage, %s; towers and "
            "cores never take critical hits. Breach and Disruption: subtracted from the victim's Plating and "
            "from its Insulation. Recovery: the cooldown of other abilities is multiplied by 100 / (100 + "
            "Recovery). Item cooldowns are not changed by it." % (TEMPO_CAP, CRIT_PCT, "drawn separately for every attack"
               if c.shop["crit_luck"] == "independent" else "decided by a random number from 0 to 99 below "
               "Precision, which on any tick is the same for the heroes in the same place of both teams' lists"))
    add("- Order of one hit, each step rounded down: the value above%s; tower consecutive-hit percentage, siege "
        "minion bonus and structure resistance;%s Plating or Insulation;%s the shield; hp."
        % ((", then the critical multiplier, all fixed when the windup ends",
            " item percentages;", " the victim's temporary energy reduction;") if c.shop
           else (", fixed when the windup ends", "", "")))
    if c.shop:
        add("- Where a kit has them: added_damage of a basic attack adds flux_pct x Flux / 100 energy damage to "
            "each one that hits a unit other than a tower or core. next_attack_damage of an ability does the same "
            "once, to your first basic attack that hits such a unit within ticks ticks after the ability starts.")
        add("- Energy damage that an item or a kit adds to a basic attack is a separate hit on the same tick (event "
            "field item, or added_by with the ability). It is never critical, sets off no other item effect and is not changed by damage_pct; item "
            "percentages for energy damage and Insulation apply to it.")
        add("- Your own hero and your allies show attributes, the current damage, cooldown and windup of the "
            "basic attack (basic_attack, without critical hits and added damage, before resistances), and "
            "item_cd.")
    add("- plating and insulation of every hero you see are its current values. Known cooldowns of enemies are "
        "computed from the kit's cooldown_ticks%s."
        % (" and do not take Recovery into account" if c.shop else ""))
    return L


def mana_lines(ms) -> list:
    c = ms.combat
    if c is None or c.mana is None:
        return []
    m = c.mana
    return ["- Mana: a kit with a mana entry has max mana and regains regen mana per second. An ability with a "
            "mana number spends it when it starts; a cast without enough mana is rejected (not_enough_mana) and "
            "spends nothing. Each level above 1 adds %d%% of the kit's max and %d%% of its regen, and a level-up adds the increase of the maximum to the current mana. In your base a "
            "hero regains another %d%% of its maximum per second; it respawns with full mana. Kits without a "
            "mana entry use cooldowns only. A hero's mana is shown to every team that sees the hero."
            % (m["max_pct_per_level"], m["regen_pct_per_level"], m["base_restore_pct"])]


def shop_lines(ms) -> list:
    s = ms.shop
    items = ms.items
    parts = [i for i in items if "recipe" not in items[i] and not items[i].get("unique")]
    single = [i for i in items if items[i].get("unique")]
    whole = [i for i in items if "recipe" in items[i]]
    return ["- Shop. A hero has %d item slots, shared by components and completed items. Components may be held "
            "several times, each completed item once. A completed item costs its price less the prices of the "
            "components of its recipe that the hero holds; those are used up and their slots become free. "
            "Selling returns %d%% of the full price, rounded down. Buying and selling need your hero alive "
            "inside its base. Bonus maximum hp keeps your share of hp unchanged. An item's cooldown continues "
            "while it is not held; an effect you activated ends when you sell the item." % (s["max_slots"], s["sell_pct"]),
            "- Components:\n" + "\n".join(_name(i, items) for i in parts),
            "- Completed items:\n" + "\n".join(_name(i, items) for i in whole)] + (
                ["- Items without a recipe that are part of none; a hero holds each once at most:\n" + "\n".join(
                    _name(i, items) for i in single)] if single else [])


def order_lines() -> list:
    return ["- buy {item} and sell {item}: instant when delivered; the standing order stays. Rejections: "
            "unknown_item, not_in_base, not_enough_gold, no_free_slot, already_held, item_not_held.",
            "- use {item}: activates a held item that has a use, anywhere; instant, the standing order stays. "
            "Rejections: item_not_held, item_has_no_use, on_cooldown, stunned. Enemies that see the hero see "
            "it (item_used)."]

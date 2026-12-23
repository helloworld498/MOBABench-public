"""The item shop (`mechanics.shop`): components, completed items, selling, item activation.

Items are data (`config/items.*.json`): a price, `mods` (attributes), and for completed items a
`recipe` of components and an `effect`. A completed item costs its listed price less the listed
price of every recipe component the hero already holds; those components are used up. Effect texts
are generated from the numbers, so the description cannot differ from the rule.
"""
from __future__ import annotations

from .ruleset import effective_stats

ORDERS = ("buy", "sell", "use")
# effect type -> (fields, text)
EFFECTS = {
    "low_target_breach": (
        ("below_pct", "breach", "ticks"),
        "When you damage a hero with an ability or attack and leave it below {below_pct}% hp, you have "
        "+{breach} Breach against that hero for {ticks} ticks."),
    "critical_haste": (
        ("speed_mc", "ticks"), "A critical hit gives you +{speed_mc} speed_mc for {ticks} ticks."),
    "stacking_tempo": (
        ("tempo", "max_stacks", "ticks"),
        "Each basic attack that hits gives +{tempo} Tempo, up to {max_stacks} times; all of it ends when "
        "no basic attack of yours has hit for {ticks} ticks."),
    "attack_damage": (
        ("base", "flux_pct"),
        "Basic attacks that hit a unit other than a tower or core deal {base} + {flux_pct}% of Flux more "
        "energy damage."),
    "healthy_target": (
        ("above_pct", "damage_pct"),
        "Your energy damage to heroes that began the tick above {above_pct}% hp is {damage_pct}% higher."),
    "after_cast_hit": (
        ("base", "flux_pct", "ticks", "cooldown_ticks"),
        "After you start an ability other than the basic attack, the first of your basic attacks that hits a "
        "unit other than a tower or core within {ticks} ticks and while this item is off cooldown deals {base} + "
        "{flux_pct}% of Flux more energy damage. That starts its cooldown of {cooldown_ticks} ticks."),
    "critical_guard": (("reduce_pct",), "Critical hits on you deal {reduce_pct}% less damage."),
    "energy_guard": (
        ("reduce_pct", "ticks", "cooldown_ticks"),
        "Activate (use order): energy damage to you is {reduce_pct}% lower for {ticks} ticks. Cooldown "
        "{cooldown_ticks} ticks."),
    "hunter": (
        ("damage_pct", "heal_pct", "minion_gold_pct", "cull_base", "cull_per_level", "cull_range", "cooldown_ticks"),
        "Your hits on neutral units (camp creatures and objectives) deal {damage_pct}% more damage, and you regain "
        "{heal_pct}% of the damage they deal as hp. You receive {minion_gold_pct}% of the gold of minions. Activate "
        "(use order with a target): cull a neutral unit your team sees within {cull_range} cells, instantly, for "
        "{cull_base} pure damage plus {cull_per_level} for each of your levels above 1; nothing raises or reduces this "
        "number and it heals nothing. Cooldown {cooldown_ticks} ticks."),
}
ACTIVE = ("energy_guard", "hunter")
STATS = {"force": "Force", "flux": "Flux", "tempo": "Tempo", "precision": "Precision",
         "breach": "Breach", "disruption": "Disruption", "plating": "Plating",
         "insulation": "Insulation", "recovery": "Recovery", "max_hp": "maximum hp"}


def load(raw: list) -> dict:
    """Validated items by id, with generated texts. Raises ValueError on an unclear entry."""
    items = {}
    for it in raw:
        it = dict(it)
        if it["id"] in items:
            raise ValueError("duplicate item %r" % it["id"])
        if not isinstance(it["cost"], int) or it["cost"] < 1:
            raise ValueError("item %r needs a positive price" % it["id"])
        for mod in it["mods"]:
            if mod["stat"] not in STATS or not isinstance(mod["add"], int):
                raise ValueError("item %r: unclear attribute %r" % (it["id"], mod))
        if it.get("unique") and "recipe" in it:
            raise ValueError("item %r: completed items are unique anyway" % it["id"])
        words = [", ".join("+%d %s" % (m["add"], STATS[m["stat"]]) for m in it["mods"]) + "."]
        if "effect" in it:
            e = it["effect"] = {**it["effect"], "item": it["id"]}
            if e["type"] not in EFFECTS or set(e) != {"type", "item", *EFFECTS[e["type"]][0]}:
                raise ValueError("item %r: unclear effect" % it["id"])
            words.append(EFFECTS[e["type"]][1].format(**e))
        items[it["id"]] = {**it, "text": " ".join(words)}
    for it in items.values():
        parts = [items.get(p) for p in it.get("recipe", ())]
        if any(p is None or "recipe" in p for p in parts):
            raise ValueError("item %r: a recipe lists components only" % it["id"])
        if sum(p["cost"] for p in parts) >= it["cost"] and parts:
            raise ValueError("item %r costs no more than its components" % it["id"])
    return items


def quote(items, held, item_id) -> tuple:
    """(gold to pay, components used up) for buying `item_id` with the items in `held`."""
    left, used = list(held), []
    for part in items[item_id].get("recipe", ()):
        if part in left:
            left.remove(part)
            used.append(part)
    return items[item_id]["cost"] - sum(items[p]["cost"] for p in used), used


def normalize(ms, raw):
    item = raw.get("item")
    if not isinstance(item, str):
        return None, "bad_syntax"
    if item not in ms.items:
        return None, "unknown_item"
    if raw["kind"] == "use" and ms.items[item].get("effect", {}).get("type") == "hunter":
        if not isinstance(raw.get("target"), str):
            return None, "bad_target" if raw.get("target") is not None else "bad_syntax"
        return {"kind": "use", "item": item, "target": raw["target"]}, None
    return {"kind": raw["kind"], "item": item}, None


def check(sim, ms, unit, order):
    m, item, kind = unit.m, order["item"], order["kind"]
    if kind == "use":
        if item not in m["items"]:
            return "item_not_held"
        if ms.items[item].get("effect", {}).get("type") not in ACTIVE:
            return "item_has_no_use"
        if unit.stun_until > sim.tick:
            return "stunned"
        if m["item_ready"].get(item, 0) > sim.tick:
            return "on_cooldown"
        return ms.wilds.check_cull(sim, unit, ms.items[item]["effect"], order["target"]) if "target" in order else None
    if not ms.in_base(unit):
        return "not_in_base"
    if kind == "sell":
        return None if item in m["items"] else "item_not_held"
    if ms.items[item].get("effect", {}).get("type") == "hunter" and ms.striders.get(unit.team) != unit.id:
        return "not_your_role"
    if ("recipe" in ms.items[item] or ms.items[item].get("unique")) and item in m["items"]:
        return "already_held"
    price, used = quote(ms.items, m["items"], item)
    if len(m["items"]) - len(used) >= ms.combat.shop["max_slots"]:
        return "no_free_slot"
    return "not_enough_gold" if m["gold"] < price else None


def apply(sim, ms, unit, order) -> None:
    m, item, kind, tick = unit.m, order["item"], order["kind"], sim.tick
    if kind == "use":
        e = ms.items[item]["effect"]
        if "target" in order:
            m["item_ready"][item] = tick + e["cooldown_ticks"]
            ms.wilds.cull(sim, unit, e, order["target"])
            sim.emit("item_used", sim.seers(unit), unit=unit.id, item=item, target=order["target"])
            return
        m["fx"]["guard"] = [e["reduce_pct"], tick + e["ticks"]]
        m["item_ready"][item] = tick + e["cooldown_ticks"]
        sim.emit("item_used", sim.seers(unit), unit=unit.id, item=item, ticks=e["ticks"])
        return
    kit = sim.kits[unit.kit]
    before = effective_stats(unit, kit, tick)["max_hp"]
    if kind == "sell":
        m["items"].remove(item)
        if ms.items[item].get("effect", {}).get("type") == "energy_guard":
            m["fx"].pop("guard", None)          # the effect ends with the item
        paid = ms.items[item]["cost"] * ms.combat.shop["sell_pct"] // 100
        m["gold"] += paid
        extra = {"received": paid}
    else:
        price, used = quote(ms.items, m["items"], item)
        for part in used:
            m["items"].remove(part)
        m["items"].append(item)
        m["gold"] -= price
        extra = {"paid": price, "components_used": used}
    unit.mods = [dict(mod) for i in m["items"] for mod in ms.items[i]["mods"]]
    unit.vis = None
    # The share of hp stays the same, so buying and selling is never a heal.
    after = effective_stats(unit, kit, tick)["max_hp"]
    if after != before:
        unit.hp = max(1, unit.hp * after // before)
    sim.emit(kind, (unit.team,), unit=unit.id, item=item, gold=m["gold"], **extra)

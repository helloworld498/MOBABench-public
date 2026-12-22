"""Rules m3: damage types, mana, components and items, minion growth, siege minions; m2 stays as it was."""
import json
from pathlib import Path

import pytest
from matchkit import FAST, add_minion, events, give, place, step, tiny_map

from mobabench.agents import prompt
from mobabench.match import build_match
from mobabench.match.cli import play
from mobabench.match.setup import match_config, match_ruleset
from mobabench.sim import Sim, verify_replay
from mobabench.sim.combat import Combat, roll
from mobabench.sim.ruleset import effective_stats
from mobabench.sim.shop import load, quote

M2_HASH = "36325462e3d251392bfe757209e34d9d048685e35624575e86b3295360897879"
M3_HASH = "8196a269bf266881b73d34cda3e8b305a6cc1f6db6302e8e2e4b18f6f551a036"
FIXTURE = Path(__file__).resolve().parents[1] / "fixtures" / "m2_golden.json"
NEW = ("resistances", "mana", "shop", "minion_growth", "siege_minions")


def game(west=("anvil", "quill"), east=("anvil", "loom"), waves=False, off=(), seed=0, crit_luck=None):
    """m3 on the tiny map, by default without waves and neutral guards."""
    cfg = match_config("m3")
    for key, value in FAST.items():
        cfg[key] = {**cfg[key], **value} if isinstance(value, dict) else value
    cfg["time_cap_ticks"] = {"2v2": 5000}
    if not waves:
        cfg["waves"]["first_tick"] = cfg["boss"]["first_spawn_tick"] = 10 ** 6
    if crit_luck is not None:
        cfg["mechanics"]["shop"]["crit_luck"] = crit_luck
    for name in off:
        cfg["mechanics"][name] = False
    sc, rs = build_match(game_map=tiny_map(), heroes={"west": list(west), "east": list(east)}, match_cfg=cfg)
    return Sim(sc, rs, seed)


def hold(sim, uid, *items, gold=None):
    """Give items (and gold) without a shop visit."""
    u = sim.units[uid]
    u.m["items"] = list(items)
    u.mods = [dict(m) for i in items for m in sim.match.items[i]["mods"]]
    u.hp = effective_stats(u, sim.kits[u.kit], sim.tick)["max_hp"]
    if gold is not None:
        u.m["gold"] = gold
    return u


def face(sim, a="w2", b="e1", gap=2):
    """Two heroes in the open middle of the map, everybody else in base."""
    place(sim, a, (15, 6))
    place(sim, b, (15 + gap, 6))
    step(sim, 1)


def hits(sim, src=None, item=None):
    return [e for e in events(sim, "attack_hit") if src in (None, e["src"]) and e.get("item") == item
            and "added_by" not in e]


def reasons(sim, uid):
    return [e["reason"] for e in events(sim, "order_rejected", unit=uid)]


# ------------------------------------------------------------------ m2 is untouched
def test_m2_hash_and_recorded_match_are_unchanged():
    for name in ("splitfork", "threereach"):
        assert build_match(name, version="m2")[1]["hash"] == M2_HASH
    check = verify_replay(json.loads(FIXTURE.read_text(encoding="utf-8")))
    assert check["ok"] and check["windows_checked"] == 150


def test_m3_hash_and_recorded_match_are_unchanged():
    """m3 is a baseline too: later rules get a version of their own."""
    for name in ("splitfork", "threereach"):
        assert build_match(name, version="m3")[1]["hash"] == M3_HASH
    check = verify_replay(json.loads(FIXTURE.with_name("m3_golden.json").read_text(encoding="utf-8")))
    assert check["ok"] and check["windows_checked"] == 220


def test_with_every_new_part_off_m3_is_m2():
    old, cfg = match_config("m2"), match_config("m3")
    for name in NEW:
        cfg["mechanics"][name] = False
    cfg["economy"], cfg["version"] = old["economy"], old["version"]
    new, was = match_ruleset(match_cfg=cfg), match_ruleset(version="m2")
    assert new["kits"] == was["kits"]
    assert new["rules"]["items"] == was["rules"]["items"]
    cfg["mechanics"] = {k: v for k, v in cfg["mechanics"].items() if v is not False}
    assert match_ruleset(match_cfg=cfg)["hash"] == M2_HASH


@pytest.mark.parametrize("name", [n for n in NEW if n != "resistances"])
def test_each_part_can_be_switched_off_alone(name):
    sim = game(waves=True, off=(name,))
    step(sim, 200)
    prompt.system_prompt(sim.static_for("w2"), "interactive")
    assert ("mana" in sim.units["w1"].m) == (name != "mana")
    assert ("fx" in sim.units["w1"].m) == (name != "shop")


def test_a_shop_without_resistances_is_refused():
    with pytest.raises(ValueError, match="needs resistances"):
        game(off=("resistances",))


# ------------------------------------------------------------------ damage and resistances
def test_plating_reduces_a_basic_attack_by_the_stated_formula():
    sim = game()
    face(sim)
    give(sim, "w2", {"kind": "attack", "target": "e1"})
    step(sim, 12)
    hit = hits(sim, "w2")[0]
    assert (hit["amount"], hit["damage_type"]) == (85 * 1000 // 1450, "kinetic")


@pytest.mark.parametrize("breach, taken", [(0, 1000 * 1000 // 1450), (15, 1000 * 1000 // 1300), (45, 1000), (99, 1000)])
def test_penetration_never_takes_a_resistance_below_zero(breach, taken):
    sim = game()
    info = {"type": "kinetic", "crit": False, "added": None, "basic": True,
            "power": {"breach": breach, "disruption": 99}}
    w, e = sim.units["w2"], sim.units["e1"]
    assert sim.match.combat.reduce(sim, w, e, 1000, info, e.hp) == taken
    assert sim.match.combat.reduce(sim, w, e, 1000, {**info, "type": "pure"}, e.hp) == 1000


def test_resistances_grow_with_level_in_tenths():
    sim = game(west=("rasp", "quill"))
    sim.units["w1"].m["level"] = 2
    you = sim.observe("w1")["you"]
    assert (you["plating"], you["insulation"]) == (43, 32.5)


# ------------------------------------------------------------------ mana
def test_abilities_cost_mana_and_are_refused_without_it():
    sim = game()
    face(sim, "w1", "e1", 1)
    u = sim.units["w1"]
    before = u.m["mana"]
    give(sim, "w1", {"kind": "cast", "ability": "bash", "target": "e1"})
    step(sim, 1)
    assert before - 50_000 <= u.m["mana"] < before - 49_000
    u.m["mana"], u.ready["bash"] = 10_000, 0
    step(sim, 12)
    u.m["mana"] = 10_000
    assert sim.observe("w1")["available"]["bash"] is False
    give(sim, "w1", {"kind": "cast", "ability": "bash", "target": "e1"})
    step(sim, 1)
    assert reasons(sim, "w1")[-1] == "not_enough_mana"


def test_mana_regenerates_faster_in_base_and_quill_has_none():
    sim = game()
    out, home = sim.units["w1"], sim.units["e1"]
    place(sim, "w1", (15, 6))
    out.m["mana"] = home.m["mana"] = 0
    step(sim, 10)
    assert out.m["mana"] == 3000 < home.m["mana"]
    assert "mana" not in sim.units["w2"].m and "mana" not in sim.observe("w2")["you"]


# ------------------------------------------------------------------ shop
def test_components_lower_the_price_and_free_their_slots():
    sim = game()
    u = hold(sim, "w2", "ingot", "ingot", "awl", "cell", "cell", "cell", gold=150)
    assert quote(sim.match.items, u.m["items"], "severance") == (150, ["ingot", "ingot", "awl"])
    give(sim, "w2", {"kind": "buy", "item": "severance"})
    step(sim, 1)
    assert u.m["items"] == ["cell", "cell", "cell", "severance"] and u.m["gold"] < 5


def test_shop_refusals():
    for held, gold, order, reason in (
            (["cell"] * 6, 999, ("buy", "ingot"), "no_free_slot"),
            (["severance"], 999, ("buy", "severance"), "already_held"),
            ([], 100, ("buy", "ingot"), "not_enough_gold"),
            ([], 0, ("sell", "ingot"), "item_not_held"),
            ([], 0, ("use", "null_horizon"), "item_not_held"),
            (["ingot"], 0, ("use", "ingot"), "item_has_no_use")):
        sim = game()
        hold(sim, "w2", *held, gold=gold)
        give(sim, "w2", {"kind": order[0], "item": order[1]})
        step(sim, 1)
        assert reasons(sim, "w2") == [reason]


def test_selling_pays_seventy_percent_and_trading_never_heals():
    sim = game()
    u = hold(sim, "w2", "bastion_plate", gold=0)
    full = u.hp
    u.hp = full // 2
    give(sim, "w2", {"kind": "sell", "item": "bastion_plate"})
    step(sim, 1)
    assert events(sim, "sell")[0]["received"] == 315 and u.m["items"] == [] and u.mods == []
    share = u.hp / effective_stats(u, sim.kits["quill"], sim.tick)["max_hp"]
    assert share < 0.6                          # half, plus one tick of base healing


def test_an_item_cooldown_survives_selling_and_buying_again():
    sim = game()
    u = hold(sim, "w2", "null_horizon", gold=2000)
    give(sim, "w2", {"kind": "use", "item": "null_horizon"})
    step(sim, 1)
    assert u.m["fx"]["guard"][0] == 40
    give(sim, "w2", {"kind": "sell", "item": "null_horizon"})
    step(sim, 1)
    assert "guard" not in u.m["fx"]             # sold: the effect is over
    give(sim, "w2", {"kind": "buy", "item": "null_horizon"})
    step(sim, 1)
    give(sim, "w2", {"kind": "use", "item": "null_horizon"})
    step(sim, 1)
    assert u.m["items"] == ["null_horizon"] and reasons(sim, "w2") == ["on_cooldown"]
    assert len(events(sim, "item_used")) == 1


@pytest.mark.parametrize("change", [
    {"recipe": ["nothing"]}, {"recipe": ["b", "b"]}, {"mods": [{"stat": "luck", "add": 1}]},
    {"effect": {"type": "critical_guard"}}, {"cost": 0}])
def test_unclear_items_are_refused(change):
    item = {"id": "a", "cost": 100, "mods": []}
    with pytest.raises(ValueError):
        load([{"id": "b", "cost": 60, "mods": []}, {**item, **change}])


# ------------------------------------------------------------------ attributes and item effects
def test_tempo_shortens_attacks_without_losing_fractions():
    sim = game()
    hold(sim, "w2", "spring")
    ab = sim.kits["quill"]["abilities"]["attack"]
    u, combat = sim.units["w2"], sim.match.combat
    cooldowns = [combat.start(sim, u, ab)[0] for _ in range(115)]
    # 115 attacks take the time of 100, less at most a hundredth of a tick each
    assert ab["cooldown"] * 100 - 2 <= sum(cooldowns) <= ab["cooldown"] * 100
    assert combat.start(sim, u, ab)[1] == ab["windup"] * 100 // 115


def test_critical_hits_repeat_with_the_seed_and_match_their_chance():
    rolls = [roll(7, t, "w1") < 30 for t in range(4000)]
    assert rolls == [roll(7, t, "w1") < 30 for t in range(4000)]
    assert 0.27 < sum(rolls) / 4000 < 0.33 and rolls != [roll(8, t, "w1") < 30 for t in range(4000)]


def crits(luck, ticks=3000):
    """{hero: [critical?]} of attacks that opposing heroes in one seat finish on the same ticks."""
    sim = game(crit_luck=luck)
    for uid in ("w2", "e2", "w1"):
        sim.units[uid].mods.append({"stat": "precision", "add": 30})
    out = {}
    for sim.tick in range(ticks):
        for uid in ("w2", "e2", "w1"):
            u = sim.units[uid]
            ab = sim.kits[u.kit]["abilities"]["attack"]
            out.setdefault(uid, []).append(sim.match.combat.snapshot(sim, u, ab)["crit"])
    return out


def test_opponents_have_independent_luck_unless_it_is_mirrored_on_purpose():
    own, shared = crits("independent"), crits("mirrored")
    for a, b in (("w2", "e2"), ("w1", "w2"), ("w1", "e2")):
        both = sum(x and y for x, y in zip(own[a], own[b])) / 3000
        assert 0.07 < both < 0.11                       # 0.3 x 0.3
    assert shared["w2"] == shared["e2"] != shared["w1"]
    text = lambda luck: prompt.system_prompt(game(crit_luck=luck).static_for("w1"), "interactive")
    assert "drawn separately for every attack" in text("independent")
    assert "same for the heroes in the same place" in text("mirrored")


def test_a_critical_hit_multiplies_damage_and_speeds_the_attacker_up():
    sim = game()
    u = hold(sim, "w2", "silverline")
    u.mods.append({"stat": "precision", "add": 80})
    face(sim)
    give(sim, "w2", {"kind": "attack", "target": "e1"})
    step(sim, 12)
    hit = hits(sim, "w2")[0]
    assert hit["critical"] and hit["amount"] == (85 + 25) * 175 // 100 * 1000 // 1450
    assert u.m["haste"][0] == 40


def test_flywheel_stacks_and_expires():
    sim = game()
    u = hold(sim, "w2", "flywheel")
    face(sim)
    give(sim, "w2", {"kind": "attack", "target": "e1"})
    step(sim, 60)
    tempo = lambda: sim.match.combat.attributes(sim, u)["tempo"]
    assert tempo() == 45 + 5 * min(6, len(hits(sim, "w2"))) > 50
    give(sim, "w2", {"kind": "hold"})
    step(sim, 45)
    assert tempo() == 45


def test_added_item_damage_is_its_own_hit_and_triggers_nothing():
    sim = game()
    hold(sim, "w2", "voltage", "flywheel")
    face(sim)
    give(sim, "w2", {"kind": "attack", "target": "e1"})
    step(sim, 12)
    basic, added = hits(sim, "w2"), hits(sim, "w2", "voltage")
    assert len(basic) == len(added) > 0
    assert added[0]["damage_type"] == "energy" and not added[0].get("critical")
    assert added[0]["amount"] == (15 + 20 * 35 // 100) * 1000 // 1350
    assert sim.units["w2"].m["fx"]["stacks"][0] == len(basic)       # the added hits do not count


def test_quill_turns_flux_into_attack_damage_and_hop_empowers_one_attack():
    def fight(*items, hop=False, target="e1"):
        sim = game()
        hold(sim, "w2", *items)
        face(sim)
        if hop:
            give(sim, "w2", {"kind": "cast", "ability": "hop", "target": [15, 7]})
            step(sim, 1)
        give(sim, "w2", {"kind": "attack", "target": target})
        step(sim, 30)
        return sim, {by: [e["amount"] for e in events(sim, "attack_hit", src="w2", added_by=by)] for by in ("attack", "hop")}
    after = lambda n: n * 1000 // 1350                  # Anvil's 35 Insulation
    sim, added = fight("coil", "coil", "coil", "coil", hop=True)
    basic = hits(sim, "w2")
    assert len(basic) >= 3 and added["attack"] == [after(15)] * len(basic) and added["hop"] == [after(40)]
    assert all(e["damage_type"] == "energy" for e in events(sim, "attack_hit", added_by="attack"))
    assert fight("coil")[1]["hop"] == [] and fight("ingot", hop=True)[1] == {"attack": [], "hop": []}


def test_an_empowered_attack_expires_and_added_damage_spares_structures():
    sim = game()
    u, combat = hold(sim, "w2", "coil", "coil"), sim.match.combat
    ab, e1 = sim.kits["quill"]["abilities"], sim.units["e1"]
    power = combat.snapshot(sim, u, ab["attack"])
    tower = next(v for v in sim.units.values() if v.kind == "tower" and v.team == "east")
    combat.start(sim, u, ab["hop"])
    assert combat.added_hits(sim, u, ab["attack"], tower, power) == []
    sim.tick += 50
    assert combat.added_hits(sim, u, ab["attack"], e1, power) == [(7, {"added_by": "attack"})]


def test_spellloom_adds_one_hit_after_an_ability():
    sim = game(west=("anvil", "loom"))
    u = hold(sim, "w2", "spellloom")
    face(sim)
    u.m["fx"]["charged"] = sim.tick + 100
    give(sim, "w2", {"kind": "attack", "target": "e1"})
    step(sim, 50)
    assert len(hits(sim, "w2")) >= 2 and len(hits(sim, "w2", "spellloom")) == 1


def test_severance_eventide_bastion_and_null_horizon_change_the_right_hits():
    sim = game()
    c, w, e = sim.match.combat, hold(sim, "w2", "severance", "eventide"), sim.units["e1"]
    power = {"breach": 0, "disruption": 0}
    kinetic = {"type": "kinetic", "crit": False, "added": None, "basic": True, "power": power}
    energy = {**kinetic, "type": "energy"}
    e.hp = 300                                            # below 40% of 1100
    c.landed(sim, w, e, kinetic)
    assert c.reduce(sim, w, e, 1000, kinetic, e.hp) == 1000 * 1000 // 1350
    assert c.reduce(sim, w, e, 1000, energy, e.hp) == 1000 * 1000 // 1350
    assert c.reduce(sim, w, e, 1000, energy, 1100) == 1120 * 1000 // 1350
    hold(sim, "e1", "bastion_plate")
    assert c.reduce(sim, sim.units["w1"], e, 1000, {**kinetic, "crit": True}, e.hp) == 800 * 1000 // 1950
    hold(sim, "e1", "null_horizon")
    give(sim, "e1", {"kind": "use", "item": "null_horizon"})
    step(sim, 1)
    assert c.reduce(sim, sim.units["w1"], e, 1000, energy, 0) == (1000 * 1000 // 1950) * 60 // 100
    assert c.reduce(sim, sim.units["w1"], e, 1000, kinetic, 0) == 1000 * 1000 // 1450


# ------------------------------------------------------------------ minions
def test_later_minions_are_stronger_up_to_the_stated_limits():
    sim = game()
    mech, eco = sim.match.mech, sim.match.cfg["economy"]
    def at(minute, kit):
        extra, mods = mech.minion(600 * minute, kit, eco)
        m = {x["stat"]: x["add"] for x in mods}
        return sim.kits[kit]["hp"] + m["max_hp"], m["damage_pct"], extra["bounty"]
    assert [at(t, "minion_melee") for t in (0, 1, 10, 30)] == [(200, 0, 14), (225, 5, 15), (450, 50, 24), (450, 50, 24)]
    assert [at(t, "minion_ranged")[0] for t in (0, 10)] == [130, 280]
    assert at(5, "minion_siege") == (700, 25, 40)


def test_siege_minions_join_every_fourth_wave_from_two_minutes():
    mech, waves = game().match.mech, match_config("m3")["waves"]
    ticks = [waves["first_tick"] + waves["interval_ticks"] * n for n in range(30)]
    siege = [t for t in ticks if "minion_siege" in mech.composition(t, waves)]
    assert siege[0] == min(t for t in ticks if t >= 1200)
    assert {b - a for a, b in zip(siege, siege[1:])} == {4 * waves["interval_ticks"]}


def test_towers_choose_a_siege_minion_first_and_it_hits_structures_twice_as_hard():
    sim = game()
    extra, _ = sim.match.mech.minion(0, "minion_siege", sim.match.cfg["economy"])
    add_minion(sim, "em1", "east", (11, 3))
    sim.match._add_unit(sim, "em2", "east", "minion_siege", "minion", (11, 6),
                        {"lane": 0, "wp": 1, "died": None, **extra})
    tower = next(u for u in sim.units.values() if u.kind == "tower" and u.team == "west")
    step(sim, 25)
    assert {e["dst"] for e in hits(sim, tower.id)} == {"em2"}
    assert {e["amount"] for e in hits(sim, "em2") if e["dst"] == tower.id} == {80}


# ------------------------------------------------------------------ what players see
def test_items_and_mana_of_an_enemy_are_visible_but_not_its_private_numbers():
    sim = game()
    hold(sim, "e2", "coil")
    place(sim, "e2", (15, 6))
    place(sim, "w2", (12, 6))
    step(sim, 1)
    seen = next(e for e in sim.observe("w2")["enemies_visible"] if e["id"] == "e2")
    assert seen["items"] == ["coil"] and seen["max_mana"] == 450 and seen["insulation"] == 27
    assert not {"attributes", "basic_attack", "item_cd", "gold"} & set(seen)
    own = sim.observe("e2")["you"]
    assert own["attributes"]["flux"] == 25 and own["basic_attack"]["damage"] > 0


def test_prompt_states_the_new_rules_and_the_new_orders():
    static = build_match("threereach", version="m3")
    text = prompt.system_prompt(Sim(*static).static_for("w1"), "interactive")
    for word in ("Plating", "Insulation", "mana", "severance", "null_horizon", "minion_siege", "sell"):
        assert word in text
    old = prompt.system_prompt(Sim(*build_match("threereach", version="m2")).static_for("w1"), "interactive")
    assert "severance" not in old and "Plating" not in old and "mana" not in old


def test_a_shot_from_an_unseen_hero_does_not_show_its_damage():
    sim = game()
    hold(sim, "w2", "severance")
    face(sim, gap=4)
    give(sim, "w2", {"kind": "attack", "target": "e1"})
    for _ in range(10):
        step(sim, 1)
        if sim.projectiles:
            break
    shown = lambda team: sim.team_frame(team)["projectiles"][0]["damage"]
    assert shown("west") == shown("east") == 85 + 35
    sim.visible["east"] = set(sim.visible["east"]) - {"w2"}
    assert (shown("west"), shown("east")) == (120, None)


def test_wards_and_item_use_leave_a_recall_running():
    sim = game()
    hold(sim, "w2", "null_horizon")
    place(sim, "w2", (15, 6))
    step(sim, 1)
    give(sim, "w2", {"kind": "recall"})
    step(sim, 1)
    give(sim, "w2", {"kind": "use", "item": "null_horizon"})
    step(sim, 1)
    give(sim, "w2", {"kind": "ward", "target": [16, 6]})
    step(sim, 1)
    assert sim.units["w2"].order["kind"] == "recall"
    assert events(sim, "item_used") and events(sim, "ward_placed")


# ------------------------------------------------------------------ whole matches
@pytest.mark.parametrize("name", ["splitfork", "threereach"])
def test_a_scripted_match_runs_without_errors_and_replays(name):
    replay, summary = play(name, "farmer", "pusher", version="m3", cap=1500, seed=3)
    assert summary["controller_errors"] == 0
    bought = {o["order"]["item"] for w in replay["windows"] for o in w["accepted"] if o["order"]["kind"] == "buy"}
    assert bought & {"ingot", "coil"} and bought & {"severance", "silverline", "eventide", "spellloom"}
    assert verify_replay(replay)["ok"]


def test_combat_without_any_part_changes_nothing():
    c = Combat({}, {})
    assert (c.resist, c.mana, c.shop) == (False, None, None)

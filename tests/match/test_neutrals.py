"""Brood Nests, Convergence, Warden and Sovereign (rules m3.2): appearance, fights, captures, rewards."""
import json

import pytest
from matchkit import add_minion, events, give, place, step

from mobabench.match import build_match
from mobabench.match.setup import match_config
from mobabench.sim import Sim
from mobabench.sim.ruleset import effective_stats

CONV, WARDEN = (37, 52), (37, 22)


def game(change=None, seed=0, first=None):
    """No waves; objectives far in the future unless `first` = {part: first tick}."""
    cfg = match_config("m3.2")
    cfg["decision_interval_ticks"] = 1
    cfg["waves"]["first_tick"] = 10 ** 6
    ob = cfg["objectives"]
    ob["nests"]["spawn_ticks"] = [10 ** 6 + i for i in range(3)]
    ob["convergence"]["first_spawn_tick"] = ob["warden"]["first_spawn_tick"] = 10 ** 6
    for part, tick in (first or {}).items():
        if part == "nests":
            ob[part]["spawn_ticks"] = [tick, tick + 1200, tick + 2400]
        else:
            ob[part]["first_spawn_tick"] = tick
    if change is not None:
        change(cfg)
    sim = Sim(*build_match("bastion75", match_cfg=cfg), seed)
    for uid in sim.hero_ids:
        sim.units[uid].hp = 10 ** 6
    return sim


def site(sim, name):
    return next(s for s in sim.match.sites if s["id"] == name)


def guard(sim, name):
    uid = site(sim, name)["unit"]
    return None if uid is None else sim.units[uid]


def strike(sim, src, dst):
    sim.units[src].ready["attack"] = 0
    give(sim, src, {"at": 0, "kind": "attack_once", "target": dst})


def finish(sim, name, src="w2"):
    """`src` lands the killing blow on the objective."""
    u = guard(sim, name)
    place(sim, src, (u.pos[0] - 1, u.pos[1]))
    step(sim)
    u.hp = 1
    u.m["foes"][src] = 1
    strike(sim, src, u.id)
    for _ in range(12):
        step(sim)
        if not u.alive:
            return u
    raise AssertionError("not killed")


def full_hp(sim, uid):
    u = sim.units[uid]
    return effective_stats(u, sim.kits[u.kit], sim.tick)["max_hp"]


def bare(sim, *ids):
    for uid in ids:
        sim.units[uid].mods += [{"stat": "plating", "add": -500}, {"stat": "insulation", "add": -500}]


# ---------------------------------------------------------------- numbers and appearance
def test_numbers_of_the_specification():
    cfg, rs = match_config("m3.2"), build_match("bastion75")[1]
    ob = cfg["objectives"]
    row = lambda k: (rs["kits"][k]["hp"], rs["kits"][k]["abilities"][0]["effects"][0]["amount"],
                     rs["kits"][k]["abilities"][0]["cooldown_ticks"], rs["kits"][k]["resist"]["plating"],
                     rs["kits"][k]["resist"]["insulation"])
    assert [row("brood_%d" % i) for i in (1, 2, 3)] == [
        (700, 40, 12, 20, 20), (950, 55, 12, 20, 20), (1200, 70, 12, 20, 20)]
    assert [row("convergence_%d" % i) for i in (1, 2, 3)] == [
        (2200, 85, 12, 30, 30), (3500, 120, 12, 40, 40), (5000, 155, 12, 50, 50)]
    assert row("warden_siege") == (6000, 180, 12, 60, 60) and row("sovereign") == (9000, 220, 10, 75, 75)
    assert ob["nests"]["spawn_ticks"] == [900, 2100, 3300]
    assert (ob["convergence"]["first_spawn_tick"], ob["convergence"]["respawn_ticks"]) == (1200, 1800)
    assert (ob["warden"]["first_spawn_tick"], ob["warden"]["respawn_ticks"]) == (3600, 1800)
    assert (ob["sovereign"]["after_ascension_ticks"], ob["sovereign"]["respawn_ticks"]) == (1800, 2400)


def test_sites_are_symmetric_connected_and_apart():
    sim = game()
    spots = {s["id"]: s["pos"] for s in sim.match.sites if "type" in s}
    assert spots["convergence"] == spots["sovereign"] == CONV and spots["warden"] == WARDEN
    nests = {spots["nest_%d" % i] for i in (1, 2, 3)}
    assert len(nests) == 3 and {(74 - x, y) for x, y in nests} == nests
    assert all(sim.grid.walkable(c) and sim.grid.connected(c, sim.units["w1"].pos) for c in spots.values())


def test_maps_without_places_keep_the_old_warden():
    for name in ("splitfork", "threereach"):
        sc, rs = build_match(name)
        sim = Sim(sc, rs)
        assert sim.match.neutrals is None and "Sovereign" not in sim.rules_text()
        assert [s["id"] for s in sim.match.sites if s["boss"]] == ["warden"]


def test_each_part_can_be_left_out():
    for part in ("nests", "convergence", "warden", "sovereign"):
        def change(cfg, part=part):
            cfg["objectives"][part] = None
            if part == "convergence":
                cfg["objectives"]["sovereign"] = None
        sim = game(change)
        kinds = {s.get("type") for s in sim.match.sites}
        assert ("nest" if part == "nests" else part) not in kinds and len(kinds) >= 3
        sim.rules_text(), step(sim, 3)

    def none(cfg):
        cfg["objectives"] = dict.fromkeys(cfg["objectives"])
    assert game(none).match.neutrals is None


def test_unclear_settings_are_refused():
    def wrong(cfg):
        cfg["objectives"]["convergence"]["variants"]["ember"] = {"luck": 1}
    with pytest.raises(ValueError):
        game(wrong)

    def orphan(cfg):
        cfg["objectives"]["convergence"] = None
    with pytest.raises(ValueError):
        game(orphan)


# ---------------------------------------------------------------- brood nests
def test_nest_cycles_despawn_and_do_not_come_back_early():
    sim = game(first={"nests": 5})
    step(sim, 7)
    assert [guard(sim, "nest_%d" % i).kit for i in (1, 2, 3)] == ["brood_1"] * 3
    old = guard(sim, "nest_1").id
    finish(sim, "nest_2")
    assert guard(sim, "nest_2") is None and site(sim, "nest_2")["next"] == 1205
    sim.tick = 1204
    step(sim, 3)
    assert not sim.units[old].alive and guard(sim, "nest_1").kit == guard(sim, "nest_2").kit == "brood_2"
    assert {e["objective"] for e in events(sim, "objective_despawned")} == {"nest_1", "nest_3"}
    assert sim.match.neutrals.brood == {"west": 1, "east": 0}


def test_nest_pay_and_minion_bonuses():
    sim = game(first={"nests": 5})
    step(sim, 7)
    gold = sim.units["w2"].m["gold"]
    finish(sim, "nest_1")
    paid = [e for e in events(sim, "bounty") if e["source"] == "nest"]
    assert [(e["unit"], e["gold"], e["xp"]) for e in paid] == [("w2", 60, 75)] and sim.units["w2"].m["gold"] >= gold + 60
    n = sim.match.neutrals
    n.brood["west"] = 3
    mods = n.minion_mods("west", sim.kits["minion_melee"], [{"stat": "max_hp", "add": 50}, {"stat": "damage_pct", "add": 10}])
    assert sum(m["add"] for m in mods if m["stat"] == "max_hp") == 50 + 250 * 6 // 100
    assert sum(m["add"] for m in mods if m["stat"] == "damage_pct") == 16
    assert n.minion_mods("east", sim.kits["minion_melee"], []) == []


@pytest.mark.parametrize("captures, waves", [(2, []), (3, [3, 6]), (5, [3, 6]), (6, [2, 4, 6]), (9, [1, 2, 3, 4, 5, 6])])
def test_reinforcements_by_captures(captures, waves):
    sim = game()
    sim.match.neutrals.brood["west"] = captures
    assert [w for w in range(1, 7) if sim.match.neutrals.reinforcement("west", w)] == waves
    assert not any(sim.match.neutrals.reinforcement("east", w) for w in range(1, 7))


def test_a_reinforced_wave_really_has_one_more_minion_per_lane():
    def soon(cfg):
        cfg["waves"].update(first_tick=3, interval_ticks=10 ** 5)
    sim = game(soon)
    sim.match.neutrals.brood["west"] = 9
    step(sim, 40)
    size = {t: sum(u.kind == "minion" and u.team == t for u in sim.units.values()) for t in ("west", "east")}
    assert size == {"west": 12, "east": 9}
    hp = {t: next(u.hp for u in sim.units.values() if u.kit == "minion_melee" and u.team == t) for t in size}
    assert hp == {"west": 236, "east": 200}


# ---------------------------------------------------------------- convergence
def test_the_variant_is_announced_45_seconds_ahead_and_not_before():
    sim = game(first={"convergence": 460})
    ob = lambda: next(o for o in sim.observe("w1")["match"]["objectives"] if o["id"] == "convergence")
    step(sim, 9)
    assert ob()["convergence_variant"] is None and ob()["next_spawn_tick"] == 460 and not events(sim, "objective_announced")
    text = json.dumps(sim.observe("w1"))
    assert '"ember"' not in text and '"swift"' not in text
    step(sim, 3)
    ev = events(sim, "objective_announced")[0]
    assert ev["tick"] == 10 and ev["spawn_tick"] == 460 and ob()["convergence_variant"] == ev["convergence_variant"]
    step(sim, 452)
    assert guard(sim, "convergence").kit == "convergence_1" and ob()["convergence_variant"] == ev["convergence_variant"] and ob()["alive"]


def test_variants_do_not_repeat_and_depend_on_the_seed():
    orders = [game(seed=s).match.neutrals.order for s in range(30)]
    assert all(sorted(o) == sorted(set(o)) and len(o) == 6 for o in orders)
    assert {o[0] for o in orders} == set(orders[0]) and orders[4] == game(seed=4).match.neutrals.order


def test_every_fourth_attack_is_stronger_and_splashes_two_cells():
    sim = game(first={"convergence": 2})
    bare(sim, "w1", "w2", "e1", "e2")
    step(sim, 4)
    u = guard(sim, "convergence")
    for uid, cell in (("w1", (35, 52)), ("w2", (34, 53)), ("e1", (35, 54)), ("e2", (39, 54))):
        place(sim, uid, cell)
    step(sim)
    u.m["foes"]["w1"] = 1
    step(sim, 60)
    hits = [(e["dst"], e["amount"]) for e in events(sim, "attack_hit", src=u.id)]
    assert hits[:6] == [("w1", 85)] * 3 + [("e1", 127), ("w1", 127), ("w2", 127)] or \
        sorted(hits[:6]) == sorted([("w1", 85)] * 3 + [("e1", 127), ("w1", 127), ("w2", 127)])
    assert "e2" not in dict(hits)               # more than two cells from the target


def test_two_captures_are_ascension_and_the_sovereign_follows():
    sim = game(first={"convergence": 2})
    step(sim, 4)
    finish(sim, "convergence", "w2")
    first = sim.tick - 1
    assert site(sim, "convergence")["next"] == first + 1800 and not events(sim, "ascension")
    assert sim.match.neutrals.announced == 1
    site(sim, "convergence")["next"] = sim.tick + 1
    step(sim, 3)
    assert guard(sim, "convergence").kit == "convergence_2"
    finish(sim, "convergence", "e2")
    site(sim, "convergence")["next"] = sim.tick + 1
    step(sim, 3)
    u = finish(sim, "convergence", "e2")
    assert u.kit == "convergence_3" and events(sim, "ascension")[0]["team"] == "east"
    assert site(sim, "convergence")["next"] is None and site(sim, "sovereign")["next"] == u.m["died"] + 1800
    assert sim.match.neutrals.totals()["ascension"] == "east"
    sim.tick = u.m["died"] + 1800
    step(sim, 2)
    assert guard(sim, "sovereign").pos == CONV and guard(sim, "convergence") is None
    finish(sim, "sovereign", "w2")
    assert events(sim, "objective_taken")[-1]["team"] == "west"         # whoever ascended


def test_convergence_pay():
    sim = game(first={"convergence": 2})
    sim.units["w5"].alive = False
    step(sim, 4)
    finish(sim, "convergence")
    pay = [e for e in events(sim, "bounty") if e["source"] == "convergence"]
    assert {e["unit"] for e in pay if e["gold"] == 50} == {"w1", "w2", "w3", "w4", "w5"}
    assert [(e["unit"], e["xp"]) for e in pay if e["xp"]] == [("w2", 150)]


@pytest.mark.parametrize("variant", ["ember", "iron", "vital", "swift", "astral", "dawn"])
def test_permanent_bonuses(variant):
    sim = game(first={"convergence": 2})
    n, w = sim.match.neutrals, sim.units["w4"]
    n.order.remove(variant)
    n.order.insert(0, variant)
    kit = sim.kits[w.kit]
    before = {**effective_stats(w, kit, 0), **sim.match.combat.attributes(sim, w),
              "pl": sim.match.combat.resistance10(sim, w, "plating"), "ins": sim.match.combat.resistance10(sim, w, "insulation")}
    step(sim, 4)
    finish(sim, "convergence")
    sim.units["w4"].m["boons"] = {}
    after = {**effective_stats(w, kit, sim.tick), **sim.match.combat.attributes(sim, w),
             "pl": sim.match.combat.resistance10(sim, w, "plating"), "ins": sim.match.combat.resistance10(sim, w, "insulation")}
    diff = {k: after[k] - before[k] for k in after if after[k] != before[k]}
    want = {"ember": {}, "iron": {"pl": 120, "ins": 120}, "vital": {"max_hp": before["max_hp"] * 8 // 100},
            "swift": {"speed_mc": 25}, "astral": {"recovery": 10}, "dawn": {}}[variant]
    assert diff == want
    assert n.dealt_pct(sim, w, False) == (106 if variant == "ember" else 100)
    assert n.support(w, 200) == (230 if variant == "dawn" else 200)
    assert "bonuses" not in sim.units["e4"].m


def test_a_combination_can_carry_a_further_bonus():
    def change(cfg):
        cfg["objectives"]["convergence"]["ascension"]["combinations"] = {"ember+iron": {"speed_mc": 40}}
    sim = game(change, first={"convergence": 2})
    n = sim.match.neutrals
    n.order[:] = ["iron", "ember", "vital", "swift", "astral", "dawn"]
    step(sim, 4)
    finish(sim, "convergence")
    site(sim, "convergence")["next"] = sim.tick + 1
    step(sim, 3)
    finish(sim, "convergence")
    assert sim.units["w1"].m["bonuses"] == {"plating": 12, "insulation": 12, "damage_dealt_pct": 6, "speed_mc": 40}
    assert "ember+iron: +40 speed_mc" in sim.rules_text()


# ---------------------------------------------------------------- fights
def test_nearest_attacker_first_then_kept_and_reset_when_all_left():
    sim = game(first={"warden": 2})
    step(sim, 4)
    u = guard(sim, "warden")
    place(sim, "w1", (37, 25))
    place(sim, "e1", (36, 23))
    u.m["foes"].update(w1=500, e1=1)
    u.hp = 3000
    step(sim, 2)
    assert u.order["target"] == "e1"
    place(sim, "w1", (37, 23))
    step(sim, 2)
    assert u.order["target"] == "e1"            # kept although another one is nearer now
    place(sim, "e1", (37, 34))                  # beyond the leash
    step(sim, 2)
    assert u.order["target"] == "w1" and u.hp == 3000
    place(sim, "w1", (37, 34))
    step(sim, 30)
    assert u.pos == WARDEN and u.hp == 6000 and u.m["foes"] == {} and u.order is None


def test_warden_shockwave_crush_and_no_stun():
    sim = game(first={"warden": 2})
    bare(sim, "w1", "e1", "e2")
    step(sim, 4)
    u = guard(sim, "warden")
    for uid, cell in (("w1", (36, 22)), ("e1", (37, 26)), ("e2", (39, 27))):
        place(sim, uid, cell)
    step(sim)
    start = sim.tick
    u.m["foes"]["w1"] = 1
    u.stun_until = 0
    step(sim, 82)
    wave = [e for e in events(sim, "attack_hit", src=u.id) if e["ability"] == "shockwave"]
    assert {(e["dst"], e["amount"], e["damage_type"]) for e in wave} == {("w1", 180, "energy"), ("e1", 180, "energy")}
    assert wave[0]["tick"] == start + 80
    assert sim.observe("w1")["you"]["slow"] == 30
    swings = [e["amount"] for e in events(sim, "attack_hit", src=u.id, dst="w1") if e["ability"] == "attack"]
    assert swings[:6] == [180, 180, 180, 180, 270, 180]
    step(sim, 20)
    assert sim.observe("w1")["you"]["slow"] == 0


def test_major_objectives_cannot_be_stunned_but_a_brood_creature_can():
    for name, kind, stunned in (("warden", "warden", False), ("nest_1", "nests", True)):
        sim = game(first={kind: 2})
        step(sim, 4)
        u = guard(sim, name)
        place(sim, "w1", (u.pos[0] - 1, u.pos[1]))
        step(sim)
        bash = next(a for a in sim.kits["anvil"]["abilities"].values()
                    if a["target"] == "enemy" and any(e["type"] == "stun" for e in a["effects"]))
        give(sim, "w1", {"at": 0, "kind": "cast", "ability": bash["id"], "target": u.id})
        step(sim, 10)
        assert events(sim, "attack_hit", src="w1", dst=u.id) and bool(events(sim, "stun", dst=u.id)) is stunned


def test_steal_goes_to_the_killing_blow_and_a_shared_tick_to_the_larger_hit():
    sim = game(first={"warden": 2})
    step(sim, 4)
    n, u = sim.match.neutrals, guard(sim, "warden")
    u.m["foes"], u.m["tally"] = {"w1": 5900}, [sim.tick, {"e2": 100}]
    assert n._winner(sim, u) == "east"
    u.m["tally"] = [sim.tick, {"e2": 100, "w2": 60, "w3": 50}]
    assert n._winner(sim, u) == "west"
    u.m["tally"] = [sim.tick, {"e2": 100, "w2": 100}]
    assert n._winner(sim, u) == "west"          # equal hits: more in the whole fight


def test_hp_grows_with_every_appearance():
    sim = game(first={"warden": 2})
    step(sim, 4)
    finish(sim, "warden")
    assert site(sim, "warden")["next"] == sim.tick - 1 + 1800
    site(sim, "warden")["next"] = sim.tick
    step(sim, 2)
    assert guard(sim, "warden").hp == 6500


def test_an_occupied_site_does_not_stop_the_objective():
    sim = game(first={"warden": 5})
    place(sim, "w1", WARDEN)
    step(sim, 8)
    u = guard(sim, "warden")
    assert u is not None and max(abs(u.pos[0] - 37), abs(u.pos[1] - 22)) == 1


# ---------------------------------------------------------------- warden buff
def test_warden_buff():
    sim = game(first={"warden": 2})
    step(sim, 4)
    sim.units["w5"].alive = False
    finish(sim, "warden")
    n, w = sim.match.neutrals, sim.units["w1"]
    left = next(b for b in sim.observe("w1")["you"]["buffs"] if b["id"] == "warden")["ticks_left"]
    assert 880 < left <= 900 and "boons" not in sim.units["w5"].m
    assert (n.dealt_pct(sim, w, False), n.dealt_pct(sim, w, True)) == (115, 135)
    place(sim, "w1", (37, 25))
    m = add_minion(sim, "wm9", "west", (37, 28))
    m.stun_until = 10 ** 6
    far = add_minion(sim, "wm8", "west", (37, 34))
    step(sim, 2)
    assert m.shield == 150 and far.shield == 0
    m.shield = 40
    step(sim, 50)
    assert m.shield == 40                        # renewed after 100 ticks, not added up
    step(sim, 52)
    assert m.shield == 150
    give(sim, "w1", {"at": 0, "kind": "recall"})
    step(sim)
    assert sim.units["w1"].order["done"] == sim.tick - 1 + 30
    w.hp = 1
    place(sim, "e2", (36, 25))
    step(sim)
    strike(sim, "e2", "w1")
    step(sim, 12)
    assert not w.alive and n.boon(w, "warden", sim.tick) is None
    assert n.boon(sim.units["w2"], "warden", sim.tick) is not None


def test_the_damage_bonus_reaches_the_hit():
    amounts = {}
    for boon in ({}, {"warden": 10 ** 6}):
        sim = game()
        bare(sim, "e1")
        sim.units["w2"].m["boons"] = boon
        place(sim, "e1", (37, 25))
        place(sim, "w2", (37, 22))
        step(sim, 2)
        strike(sim, "w2", "e1")
        step(sim, 15)
        amounts[bool(boon)] = events(sim, "attack_hit", src="w2", dst="e1")[0]["amount"]
    assert amounts[True] == amounts[False] * 115 // 100


# ---------------------------------------------------------------- sovereign
def sovereign_scene():
    sim = game()
    sim.units["w2"].m["boons"] = {"sovereign": 10 ** 6}
    place(sim, "e1", (37, 25))
    place(sim, "w2", (37, 22))
    sim.units["e1"].hp = full_hp(sim, "e1")
    step(sim, 2)
    return sim


def test_burn_is_three_percent_over_three_seconds_and_refreshes():
    sim = sovereign_scene()
    strike(sim, "w2", "e1")
    step(sim, 60)
    burns = [e for e in events(sim, "attack_hit", dst="e1") if e.get("burn")]
    hit = events(sim, "attack_hit", dst="e1", src="w2")[0]["tick"]
    assert [e["tick"] - hit for e in burns] == [10, 20, 30]
    assert {(e["amount"], e["damage_type"]) for e in burns} == {(full_hp(sim, "e1") // 100, "pure")}
    sim = sovereign_scene()
    strike(sim, "w2", "e1")
    step(sim, 12)
    strike(sim, "w2", "e1")
    step(sim, 60)
    hits = [e["tick"] for e in events(sim, "attack_hit", dst="e1") if not e.get("burn")]
    burns = [e["tick"] for e in events(sim, "attack_hit", dst="e1") if e.get("burn")]
    assert len(hits) == 2 and burns[-1] <= hits[1] + 30 and [b - a for a, b in zip(burns, burns[1:])] == [10] * (len(burns) - 1)


def test_execute_below_twelve_percent_by_direct_damage_only():
    sim = sovereign_scene()
    sim.units["e1"].hp = full_hp(sim, "e1") * 12 // 100 + 5
    strike(sim, "w2", "e1")
    step(sim, 10)
    assert not sim.units["e1"].alive and events(sim, "executed", dst="e1")[0]["src"] == "w2"
    sim = sovereign_scene()
    v = sim.units["e1"]
    sim.match.neutrals.burning["e1"] = ["w2", sim.tick + 30, sim.tick + 1]
    v.hp = full_hp(sim, "e1") * 12 // 100 + 5
    step(sim, 40)
    assert v.alive and v.hp < full_hp(sim, "e1") * 12 // 100


def test_a_burn_calls_no_tower_and_makes_no_aggressor():
    sim = sovereign_scene()
    sim.match.neutrals.burning["e1"] = ["w2", sim.tick + 30, sim.tick + 1]
    before = sim.units["w2"].m["hit_hero"]
    step(sim, 3)
    assert events(sim, "attack_hit", dst="e1") and sim.units["w2"].m["hit_hero"] == before and not sim.match.calls
    assert "w2" in sim.units["e1"].m["hurt_by"]


def test_speed_only_toward_a_visible_enemy_hero():
    sim = sovereign_scene()
    n, u = sim.match.neutrals, sim.units["w2"]
    assert n.speed(sim, u, (37, 23), 250) == 275 and n.speed(sim, u, (37, 21), 250) == 250
    sim.visible["west"].discard("e1")
    assert n.speed(sim, u, (37, 23), 250) == 250


def test_rupture_is_announced_and_can_be_left_and_dominion_hits_five_cells():
    def early(cfg):
        cfg["objectives"]["sovereign"]["after_ascension_ticks"] = 1
        cfg["objectives"]["convergence"]["ascension"]["captures"] = 1
    sim = game(early, first={"convergence": 2})
    bare(sim, "w1", "w3", "e1")
    step(sim, 4)
    finish(sim, "convergence")
    step(sim, 4)
    u = guard(sim, "sovereign")
    place(sim, "w2", (20, 30))
    for uid, cell in (("w1", (36, 52)), ("w3", (36, 54)), ("e1", (37, 57))):
        place(sim, uid, cell)
    step(sim)
    start = sim.tick
    u.m["foes"], u.m["aggro"] = {"w1": 1}, None
    step(sim, 71)
    field = sim.observe("w1")["fields"][0]
    assert field["ability"] == "rupture" and field["armed_in"] == 9 and field["center"] == [36, 52]
    place(sim, "w3", (34, 54))                    # steps out of the marked area
    step(sim, 12)
    hit = [(e["tick"] - start, e["dst"], e["amount"]) for e in events(sim, "attack_hit", src=u.id) if e["ability"] == "rupture"]
    assert hit == [(80, "w1", 300)]
    step(sim, 40)
    dom = {(e["dst"], e["amount"]) for e in events(sim, "attack_hit", src=u.id) if e["ability"] == "dominion"}
    assert dom == {("w1", 200), ("w3", 200), ("e1", 200)}


# ---------------------------------------------------------------- what teams learn
def test_hidden_fights_stay_hidden():
    sim = game(first={"warden": 2})
    step(sim, 4)
    u = guard(sim, "warden")
    place(sim, "w1", (36, 22))
    step(sim, 1)
    u.m["foes"]["w1"] = 1
    u.hp = 4321
    step(sim, 90)
    text = json.dumps(sim.observe("e1"))
    ob = sim.observe("e1")
    assert "4321" not in text and "shockwave" not in json.dumps(ob["events"]) and u.id not in [x["id"] for x in ob["units_other"]]
    mine = next(x for x in sim.observe("w1")["units_other"] if x["id"] == u.id)
    assert mine["hp"] <= 4321 and mine["heavy_attack_in"] in range(1, 6) and 0 <= mine["abilities_in"]["shockwave"] <= 80


def test_rules_text_gives_no_advice_and_matches_the_numbers():
    text = game().rules_text()
    for part in ("ember +6% damage dealt", "+12 Plating", "+8% maximum hp", "+25 speed_mc", "+10 Recovery",
                 "+15% healing and shielding", "3% of its maximum hp", "below 12%", "1800 ticks later the Sovereign",
                 "each time with 500 more hp", "each time with 750 more hp", "announced 450 ticks before"):
        assert part in text, part
    assert "deals 25 percentage points more damage" not in text and "(warden: " not in text
    for word in (" should ", " contest", " steal", " siege objective", " comeback", " prioriti", " best "):
        assert word not in text.lower(), word


def test_replay_of_a_match_with_captures_is_exact():
    from mobabench.match.cli import play
    from mobabench.sim import verify_replay
    replay, _ = play("bastion75", "rotator", "rotator", cap=2400, version="m3.2", seed=5)
    check = verify_replay(json.loads(json.dumps(replay)))
    assert check["ok"] and replay["match_log"]["stats"]["west"].keys() >= {"nests", "convergences", "sovereigns"}
    got = replay["match_log"]["stats"]
    assert sum(got[t]["nests"] + got[t]["convergences"] for t in got) > 0


# ---------------------------------------------------------------- cases found in review
def test_a_stunned_creature_remembers_who_hit_it():
    sim = game(first={"nests": 2})
    step(sim, 4)
    u = guard(sim, "nest_1")
    place(sim, "w2", (u.pos[0] - 1, u.pos[1]))
    step(sim)
    u.stun_until = sim.tick + 25
    strike(sim, "w2", u.id)
    step(sim, 40)
    hurt = sum(e["amount"] for e in events(sim, "attack_hit", src="w2", dst=u.id))
    assert hurt and u.hp == 700 - hurt and u.m["foes"] == {"w2": hurt} and events(sim, "attack_hit", src=u.id, dst="w2")


@pytest.mark.parametrize("holder, other", [("w1", "w3"), ("w3", "w1")])
def test_an_execution_does_not_depend_on_the_order_of_hits(holder, other):
    sim = sovereign_scene()
    sim.units["w2"].m["boons"] = {}
    sim.units[holder].m["boons"] = {"sovereign": 10 ** 6}
    v = sim.units["e1"]
    full = full_hp(sim, "e1")
    v.hp = full * 20 // 100
    info = {"type": "pure", "power": {"pct": 100, "force": 0, "flux": 0, "breach": 0, "disruption": 0, "crit": False},
            "crit": False, "basic": False, "added": None}
    from mobabench.sim.effects import apply_resolutions
    apply_resolutions(sim, [], [], [], [("e1", (holder, "x", full * 5 // 100, None, info)),
                                        ("e1", (other, "x", full * 6 // 100, None, info))])
    assert not v.alive and events(sim, "death", unit="e1")[0]["killer"] == holder


def test_full_hp_at_once_when_the_last_attacker_leaves_and_no_free_damage_on_the_way_back():
    sim = game(first={"warden": 2})
    step(sim, 4)
    u = guard(sim, "warden")
    place(sim, "w1", (37, 27))
    u.m["foes"], u.hp = {"w1": 1}, 300
    step(sim, 8)
    assert u.pos != WARDEN and u.hp == 300
    place(sim, "w1", (37, 34))
    place(sim, "e1", WARDEN)                    # someone who never touched it stands on the site
    step(sim, 1)
    assert u.hp == 6000 and u.m["aggro"] is None
    step(sim, 60)
    assert u.hp == 6000 and max(abs(u.pos[0] - 37), abs(u.pos[1] - 22)) == 1


def test_an_attacker_behind_a_wall_is_followed():
    sim = game(first={"convergence": 2})
    step(sim, 4)
    u = guard(sim, "convergence")
    hidden = next((x, y) for x in range(31, 44) for y in range(46, 59) if sim.grid.walkable((x, y))
                  and (x - 37) ** 2 + (y - 52) ** 2 <= 36 and not sim.grid.los(CONV, (x, y)))
    place(sim, "w1", hidden)
    step(sim)
    u.m["foes"]["w1"] = 1
    step(sim, 60)
    assert events(sim, "attack_hit", src=u.id, dst="w1")


def test_a_new_cycle_uses_the_nests_of_the_old_one():
    sim = game(first={"nests": 5})
    step(sim, 7)
    w = sim.units["w5"]                          # a respawn on that tick makes the engine list the cells early
    w.alive, w.m["respawn"] = False, 1205
    if w.id in sim.order_ids:
        w.hp = 0
    sim.tick = 1205
    step(sim, 1)
    assert [guard(sim, "nest_%d" % i).pos for i in (1, 2, 3)] == [site(sim, "nest_%d" % i)["pos"] for i in (1, 2, 3)]


def rupture_scene():
    def early(cfg):
        cfg["objectives"]["sovereign"]["after_ascension_ticks"] = 1
        cfg["objectives"]["convergence"]["ascension"]["captures"] = 1
    sim = game(early, first={"convergence": 2})
    step(sim, 4)
    finish(sim, "convergence", "e2")
    step(sim, 4)
    u = guard(sim, "sovereign")
    place(sim, "e2", (62, 40))
    place(sim, "e1", (36, 52))
    step(sim)
    u.m["foes"] = {"e1": 1}
    step(sim, 71)
    assert [f["ability"] for f in sim.observe("e1")["fields"]] == ["rupture"]
    return sim, u


def test_an_announced_area_is_shown_only_to_who_sees_its_centre_or_stands_in_it():
    sim, u = rupture_scene()
    f = sim.fields[0]
    sim.vision["west"] = sim.grid.bit((34, 52)) | sim.grid.bit((38, 52))
    sim.vision["west"] &= ~sim.grid.bit(f["center"])
    assert sim.observe("w1")["fields"] == []
    place(sim, "w1", (36, 53))
    assert [x["ability"] for x in sim.observe("w1")["fields"]] == ["rupture"]
    assert all("center" not in e for e in events(sim, "boss_ability"))


def test_announced_damage_ends_with_the_fight():
    sim, u = rupture_scene()
    u.hp = 1
    strike(sim, "e1", u.id)
    step(sim, 5)
    if not u.alive:
        assert not sim.fields
    else:
        place(sim, "e1", (62, 41))
        step(sim, 2)
        assert not sim.fields and u.hp == full_hp(sim, u.id)


def test_objective_events_can_be_retold_in_the_agents_own_match_recap():
    from mobabench.agents.memory import assert_digest_clean

    def early(cfg):
        cfg["objectives"]["convergence"]["ascension"]["captures"] = 1
    sim = game(early, first={"nests": 2, "convergence": 2, "warden": 2})
    step(sim, 4)
    for name in ("nest_1", "convergence", "warden"):
        finish(sim, name, "e2")
        step(sim, 2)
    told = [ev for ev, _teams, _spec in sim.events]
    assert {"objective_spawned", "objective_taken", "ascension"} <= {ev["type"] for ev in told}
    assert_digest_clean(told)
    assert_digest_clean(sim.observe("e2"))

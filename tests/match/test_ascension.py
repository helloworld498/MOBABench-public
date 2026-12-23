"""The fifteen Ascension effects (rules m3.2) and the rules that hold for all of them."""
import json

import pytest
from matchkit import check_invariants, events, give, place, step
from test_neutrals import finish, full_hp, game, site

from mobabench.match.setup import match_config
from mobabench.sim import ascension
from mobabench.sim.neutrals import PLAIN
from mobabench.sim.ruleset import effective_stats

COMBOS = {c["id"]: (k, c) for k, c in
          match_config("m3.2")["objectives"]["convergence"]["ascension"]["combinations"].items()}
FAR = {s + str(i): (x(20 + 2 * i), 56) for s, x in (("w", lambda c: c), ("e", lambda c: 74 - c)) for i in range(1, 6)}
A, B, C, D = (36, 18), (37, 18), (38, 18), (36, 19)     # open ground without structures in reach


def asc_game(effect, change=None, team="west", **where):
    """A match in which `team` has the Ascension `effect`; heroes full, apart, on the cells of `where`."""
    sim = game(change)
    for uid in sim.hero_ids:
        u = sim.units[uid]
        u.hp = full_hp(sim, uid)
        u.m["level"] = 1
    for uid, cell in {**FAR, **where}.items():
        place(sim, uid, cell)
    n = sim.match.neutrals
    if effect is not None:
        n.won[team], n.ascended = COMBOS[effect][0].split("+"), team
        n.asc.begin(sim, team, n.won[team])
    step(sim)
    return sim


def use(sim, src, ability, target=None):
    u = sim.units[src]
    u.ready[ability] = u.lock_until = 0
    if ability == "attack":
        give(sim, src, {"at": 0, "kind": "attack_once", "target": target})
    else:
        give(sim, src, {"at": 0, "kind": "cast", "ability": ability, "target": target})
    if "mana" in u.m:
        u.m["mana"] = max(u.m["mana"], 200000)


def cast(sim, src, ability, target=None, ticks=1):
    use(sim, src, ability, target)
    step(sim, ticks)


def burn(sim, src, dst, added, amount=50, area=False):
    """Damage that is not of the hero's own attacks and abilities."""
    asc, v = sim.match.neutrals.asc, sim.units[dst]
    asc.hit(sim, sim.units[src], v, "x", amount, area,
            {"type": "pure", "power": {**PLAIN, "cast": sim.tick}, "crit": False, "basic": False, "added": added})
    asc.finish(sim)


def armor(sim, uid):
    return sim.match.combat.resistance10(sim, sim.units[uid], "plating") // 10


def speed(sim, uid):
    u = sim.units[uid]
    return effective_stats(u, sim.kits[u.kit], sim.tick)["speed_mc"]


def hurt(sim, uid, share):
    """hp of `share` percent."""
    sim.units[uid].hp = full_hp(sim, uid) * share // 100


# ------------------------------------------------------------------- numbers
def test_the_numbers_of_the_specification():
    p = {k: v[1] for k, v in COMBOS.items()}
    assert len(p) == 15 and set(p) == set(ascension.EFFECTS)
    assert {tuple(k.split("+")) for k, _ in COMBOS.values()} == {
        (a, b) for a in ("astral", "dawn", "ember", "iron", "swift", "vital")
        for b in ("astral", "dawn", "ember", "iron", "swift", "vital") if a < b}
    want = {"warforged": (5, 50, 4, 10), "bloodfire": (8, 4), "wildfire": (20, 40, 4, 10), "chain_reaction": (8, 20),
            "radiance": (40, 4, 50, 60), "adamant": (80, 12), "juggernaut": (8, 20, 15, 40, 100), "spellguard": (350,),
            "sanctuary": (25, 40), "second_wind": (100, 35, 50), "lifebloom": (2, 8, 20),
            "resurgence": (40, 30, 20, 10, 30, 600), "phase_shift": (80, 20, 50), "tailwind": (75, 30, 50),
            "divine_circuit": (5, 10, 4, 30, 60)}
    assert {k: tuple(p[k][f] for f in ascension.EFFECTS[k][1]) for k in p} == want


@pytest.mark.parametrize("effect, parts", [(k, v[0].split("+")) for k, v in COMBOS.items()])
def test_two_captures_in_any_order_give_the_effect_to_the_whole_team_for_good(effect, parts):
    for order in (parts, parts[::-1]):
        sim = game(first={"convergence": 2})
        n = sim.match.neutrals
        n.order[:] = order + [v for v in n.order if v not in order]
        step(sim, 4)
        finish(sim, "convergence")
        assert n.asc.id is None and n.totals()["ascension_effect"] is None
        site(sim, "convergence")["next"] = sim.tick + 1
        step(sim, 3)
        finish(sim, "convergence")
        assert n.asc.id == effect and n.totals()["ascension_effect"] == effect
        assert events(sim, "ascension")[0]["effect"] == effect
        assert all(n.asc.has(sim.units[u]) == (u[0] == "w") for u in sim.hero_ids)
        conv = sim.match.cfg["objectives"]["convergence"]["variants"]
        for k in {**conv[order[0]], **conv[order[1]]}:      # bonuses of the variants stay
            assert sim.units["w1"].m["bonuses"][k] == conv[order[0]].get(k, 0) + conv[order[1]].get(k, 0)
        assert site(sim, "convergence")["next"] is None     # the Sovereign has the place from now on


def test_unclear_configuration_is_refused():
    for bad in ({"iron+ember": COMBOS["warforged"][1]}, {"ember+gold": COMBOS["warforged"][1]},
                {"ember+iron": {"id": "warforged"}}, {"ember+iron": {"id": "other"}},
                {"ember+iron": {**COMBOS["warforged"][1], "ticks": -1}},
                {"ember+iron": {**COMBOS["warforged"][1], "ticks": 1.5}}):
        with pytest.raises(ValueError):
            game(lambda cfg, b=bad: cfg["objectives"]["convergence"]["ascension"].update(combinations=b))


def test_a_combination_can_be_switched_off():
    def change(cfg):
        cfg["objectives"]["convergence"]["ascension"]["combinations"]["ember+iron"] = None
    sim = asc_game("warforged", change, w3=A, e1=B)
    assert sim.match.neutrals.asc.team is None and "Warforged" not in sim.rules_text()
    cast(sim, "w3", "strike", "e1", 3)
    assert "asc" not in sim.units["w3"].m


# --------------------------------------------------------------------- ember
def test_warforged_and_wildfire_stack_once_a_second_up_to_four_and_end_together():
    for effect, read, size, ticks in (("warforged", armor, 5, 50), ("wildfire", speed, 20, 40)):
        sim = asc_game(effect, w3=A, e1=B)
        base = read(sim, "w3")
        seen = []
        for _ in range(6):
            sim.units["e1"].hp = full_hp(sim, "e1")
            cast(sim, "w3", "strike", "e1")
            seen.append(read(sim, "w3") - base)
            cast(sim, "w3", "strike", "e1", 4)          # within the second: nothing more
            assert read(sim, "w3") - base == seen[-1]
            step(sim, 5)
        assert seen == [size, 2 * size, 3 * size, 4 * size, 4 * size, 4 * size]
        step(sim, ticks - 10 - (effect == "wildfire"))
        assert read(sim, "w3") - base == 4 * size
        step(sim, 1)
        assert read(sim, "w3") == base and read(sim, "w1") == read(asc_game(None), "w1")


def test_bloodfire_heals_by_what_arrived_and_half_for_areas():
    sim = asc_game("bloodfire", w3=A, e1=B, w4=D)
    hurt(sim, "w3", 50), hurt(sim, "w4", 50)
    sim.units["e1"].shield, sim.units["e1"].shield_until = 60, sim.tick + 99
    was = sim.units["w3"].hp
    cast(sim, "w3", "strike", "e1")
    hit = events(sim, "attack_hit", src="w3")[-1]
    assert hit["absorbed"] == 60 and sim.units["w3"].hp - was == hit["amount"] * 8 // 100
    was = sim.units["w4"].hp
    cast(sim, "w4", "burst", [37, 18], 14)
    hit = events(sim, "attack_hit", src="w4")[-1]
    assert hit["field"] and sim.units["w4"].hp - was == hit["amount"] * 4 // 100
    sim.units["e1"].hp, was = 10, sim.units["w3"].hp
    cast(sim, "w3", "strike", "e1")
    hit = events(sim, "attack_hit", src="w3")[-1]       # the amount of the hit, not the hp that was left
    assert not sim.units["e1"].alive and sim.units["w3"].hp - was == hit["amount"] * 8 // 100


def test_chain_reaction_shortens_the_other_abilities_once_per_cast():
    sim = asc_game("chain_reaction", w4=A, e1=C, e2=(38, 19))
    u = sim.units["w4"]
    cast(sim, "w4", "burst", [38, 18])
    u.ready["snare"], burst = sim.tick + 80, u.ready["burst"]
    snare = u.ready["snare"]
    step(sim, 13)
    assert len(events(sim, "attack_hit", src="w4")) == 2
    assert u.ready["snare"] == snare - 8 and u.ready["burst"] == burst
    sim = asc_game("chain_reaction", w3=A, e1=B)
    u = sim.units["w3"]
    u.ready["dash"] = 200
    cast(sim, "w3", "attack", "e1", 2)
    assert u.ready["dash"] == 200                       # a basic attack is no ability
    cast(sim, "w3", "strike", "e1")
    assert u.ready["dash"] == 192
    cast(sim, "w3", "strike", "e1", 15)
    assert u.ready["dash"] == 192                       # internal cooldown
    step(sim, 6)
    sim.units["e1"].hp = full_hp(sim, "e1")
    cast(sim, "w3", "strike", "e1")
    assert u.ready["dash"] == 184


def test_radiance_charges_the_next_basic_attack_of_the_recipient():
    sim = asc_game("radiance", w5=D, w3=A, e1=B)
    hurt(sim, "w3", 50)
    cast(sim, "w5", "mend", "w3")
    cast(sim, "w3", "strike", "e1")
    assert not [e for e in events(sim, "attack_hit") if "ascension" in e]       # an ability does not use it
    cast(sim, "w3", "attack", "e1", 2)
    added = [e for e in events(sim, "attack_hit") if e.get("ascension") == "radiance"]
    assert len(added) == 1 and added[0]["damage_type"] == "energy" and added[0]["src"] == "w3"
    assert added[0]["amount"] + added[0].get("resisted", 0) == 40 + full_hp(sim, "w3") * 4 // 100
    cast(sim, "w5", "mend", "w3")                       # its own cooldown runs
    assert "charge" not in sim.units["w3"].m["asc"]
    cast(sim, "w5", "mend", "w5")                       # oneself does not count
    assert "charge" not in sim.units["w5"].m["asc"]
    step(sim, 60)
    cast(sim, "w5", "aegis", "w3")
    step(sim, 49)
    assert sim.match.neutrals.asc.charge(sim, sim.units["w3"], sim.units["e1"]) > 0
    sim.units["w3"].m["asc"].update(charge=sim.tick)
    assert sim.match.neutrals.asc.charge(sim, sim.units["w3"], sim.units["e1"]) == 0


# ---------------------------------------------------------------------- iron
def test_adamant_shield_after_eight_quiet_seconds():
    sim = asc_game("adamant", w1=A, e3=B)
    u = sim.units["w1"]
    size = full_hp(sim, "w1") * 12 // 100
    assert u.shield == size                             # no damage in the last eight seconds
    step(sim, 300)
    assert u.shield == size and len(events(sim, "shield", dst="w1")) == 1
    cast(sim, "e3", "attack", "w1", 1)
    left = u.shield
    assert left < size
    step(sim, 79)
    assert u.shield == left
    step(sim)
    assert u.shield == size


def test_adamant_counts_damage_before_the_capture():
    sim = asc_game(None, w1=A, e3=B)
    cast(sim, "e3", "attack", "w1", 1)
    n = sim.match.neutrals
    n.won["west"], n.ascended = ["iron", "vital"], "west"
    n.asc.begin(sim, "west", n.won["west"])
    step(sim, 79)
    assert sim.units["w1"].shield == 0 and sim.units["w2"].shield
    step(sim)
    assert sim.units["w1"].shield


def test_juggernaut_after_eight_cells():
    sim = asc_game("juggernaut", w1=(30, 18), e1=(31, 25), e4=(38, 23))
    u, base = sim.units["w1"], armor(sim, "w1")
    give(sim, "w1", {"at": 0, "kind": "move", "path": [[37, 18]]})
    step(sim, 45)
    assert u.pos == (37, 18) and armor(sim, "w1") == base
    give(sim, "w1", {"at": 0, "kind": "move", "path": [[38, 18]]})
    for _ in range(9):
        step(sim)
        if u.pos == (38, 18):
            break
    assert armor(sim, "w1") == base + 15
    start = sim.tick
    asc = sim.match.neutrals.asc
    assert (asc.control(sim, u, 25), asc.control(sim, u, 50), asc.control(sim, sim.units["e1"], 25)) == (20, 40, 25)
    place(sim, "e1", (39, 18))
    cast(sim, "e1", "bash", "w1")
    assert events(sim, "stun")[-1]["ticks"] == 20
    place(sim, "e1", (31, 25))
    cast(sim, "e4", "snare", [38, 18], 2)
    assert u.slow_pct == 40
    step(sim, start + 39 - sim.tick)
    assert armor(sim, "w1") == base + 15
    step(sim)
    assert armor(sim, "w1") == base
    u.m["asc"]["walked"] = 7999                         # cooldown: steps do not count
    asc.walked(sim, {"w1": 1000})
    assert armor(sim, "w1") == base and u.m["asc"]["walked"] == 7999


def test_spellguard_blocks_one_whole_ability():
    sim = asc_game("spellguard", w1=A, e1=B, e3=(35, 18))
    u = sim.units["w1"]
    was = u.hp
    cast(sim, "e3", "attack", "w1")
    assert u.hp < was and u.m["asc"]["cd"] <= sim.tick        # basic attacks pass and do not use it
    was = u.hp
    cast(sim, "e1", "bash", "w1")
    at = sim.tick - 1
    assert u.hp == was and u.stun_until <= sim.tick and u.m["asc"]["cd"] == at + 350
    blocked = events(sim, "ability_blocked")
    assert len(blocked) == 1 and (blocked[0]["unit"], blocked[0]["src"], blocked[0]["ability"]) == ("w1", "e1", "bash")
    cast(sim, "e1", "bash", "w1")
    assert u.hp < was and u.stun_until > sim.tick


def test_spellguard_and_fields():
    sim = asc_game("spellguard", w1=A, w2=D, e4=(40, 18))
    u = sim.units["w1"]
    was = u.hp
    cast(sim, "e4", "snare", [36, 18], 20)
    assert u.slow_pct == 0 and len(events(sim, "ability_blocked", unit="w1")) == 1     # the whole field, one use
    from mobabench.sim import hero_stats
    assert "slow" not in hero_stats.extras(sim, u)
    cast(sim, "e4", "burst", [36, 18], 14)
    assert u.hp < was
    json.dumps(sim.fields[0]["spared"] if sim.fields else [])


def test_spellguard_lets_ultimates_through():
    sim = asc_game("spellguard", w1=A, e1=B)
    sim.kits["anvil"]["abilities"]["bash"]["ultimate"] = True
    was = sim.units["w1"].hp
    cast(sim, "e1", "bash", "w1")
    assert sim.units["w1"].hp < was and not events(sim, "ability_blocked")


def test_spellguard_blocks_the_rupture_of_an_objective():
    sim = asc_game("spellguard", w1=(40, 22))
    asc, u = sim.match.neutrals.asc, sim.units["w1"]
    boss = sim.match._add_unit(sim, "nx", "neutral", "warden", "neutral", (37, 22), {"site": "x"}) \
        if "warden" in sim.kits else sim.units["e1"]
    assert asc.guards(sim, u, boss, "rupture") and not asc.guards(sim, u, boss, "rupture")


def test_sanctuary_refreshes_and_never_stacks():
    sim = asc_game("sanctuary", w5=D, w1=B, w3=A)
    base = armor(sim, "w3")
    cast(sim, "w5", "aegis", "w3")
    assert armor(sim, "w3") == base + 25
    step(sim, 20)
    cast(sim, "w1", "guard", "w3")
    assert armor(sim, "w3") == base + 25
    step(sim, 39)
    assert armor(sim, "w3") == base + 25
    step(sim)
    assert armor(sim, "w3") == base
    was = armor(sim, "w5")
    cast(sim, "w5", "aegis", "w5")
    assert armor(sim, "w5") == was


# --------------------------------------------------------------------- vital
def test_second_wind_only_while_walking():
    sim = asc_game("second_wind", w1=(30, 18), w2=(30, 39))
    for uid in ("w1", "w2"):
        hurt(sim, uid, 50)
    start = {i: sim.units[i].hp for i in ("w1", "w2")}
    give(sim, "w1", {"at": 0, "kind": "move", "path": [[45, 18]]})
    step(sim, 50)
    assert sim.units["w1"].hp - start["w1"] == full_hp(sim, "w1") * 5 // 100 and sim.units["w2"].hp == start["w2"]
    sim.units["w1"].m["asc"]["fight"] = sim.tick
    was = sim.units["w1"].hp
    step(sim, 20)
    assert sim.units["w1"].hp - was == pytest.approx(full_hp(sim, "w1") * 0.007, abs=1)


def test_lifebloom_heals_missing_hp_when_an_ability_starts():
    sim = asc_game("lifebloom", w3=A, e1=B)
    u, full = sim.units["w3"], full_hp(sim, "w3")
    hurt(sim, "w3", 50)
    cast(sim, "w3", "attack", "e1")
    assert u.hp == full // 2
    cast(sim, "w3", "strike", "e1")
    assert u.hp == full // 2 + (full - full // 2) * 2 // 100
    was = u.hp
    cast(sim, "w3", "strike", "e1")
    assert u.hp == was
    sim.kits["dart"]["abilities"]["strike"]["ultimate"] = True
    cast(sim, "w3", "strike", "e1")
    assert u.hp == was + (full - was) * 8 // 100


def test_resurgence_more_support_when_low_and_one_emergency_shield():
    sim = asc_game("resurgence", w5=D, w3=A, e3=B)
    u, full = sim.units["w3"], full_hp(sim, "w3")
    u.hp = full * 40 // 100
    cast(sim, "w5", "mend", "w3")
    plain = events(sim, "heal")[-1]["amount"]
    u.hp = full * 40 // 100 - 1
    cast(sim, "w5", "mend", "w3")
    assert events(sim, "heal")[-1]["amount"] == plain * 130 // 100
    u.hp = full * 39 // 100
    cast(sim, "w5", "aegis", "w3")
    assert events(sim, "shield", ability="aegis")[-1]["amount"] == 234
    u.shield, u.hp = 0, full * 20 // 100 - 1
    step(sim)
    at = sim.tick - 1
    assert u.shield == full // 10 and u.m["asc"]["cd"] == at + 600
    step(sim, 30)
    assert u.shield == full // 10
    step(sim)
    assert u.shield == 0
    step(sim, 100)
    assert u.shield == 0


# --------------------------------------------------------------------- swift
def test_phase_shift_walks_through_units_and_never_shares_a_cell():
    sim = asc_game("phase_shift", w2=(30, 18), **{"e%d" % i: (31 + i, 18) for i in range(1, 6)})
    u = sim.units["w2"]
    base = speed(sim, "w2")
    for i in range(1, 6):
        sim.units["e%d" % i].stun_until = 10 ** 6
    use(sim, "w2", "hop", [31, 18])
    step(sim)
    assert speed(sim, "w2") == base + 80
    give(sim, "w2", {"at": 0, "kind": "move", "path": [[40, 18]]})
    u.m["quick"][1] = sim.tick + 40
    visited = set()
    for _ in range(25):
        step(sim)
        check_invariants(sim)
        visited.add(u.pos)
    assert (37, 18) in visited and not visited & {(31 + i, 18) for i in range(1, 6)}
    assert {y for _, y in visited} == {18}


def test_phase_shift_does_not_pass_walls_and_ends():
    sim = asc_game("phase_shift", w2=A)
    u, grid = sim.units["w2"], sim.grid
    cast(sim, "w2", "hop", [37, 18])
    u.m["quick"][1] = 10 ** 6
    give(sim, "w2", {"at": 0, "kind": "move", "path": [[37, 27]]})
    pos = u.pos
    for _ in range(100):
        step(sim)
        assert max(abs(u.pos[0] - pos[0]), abs(u.pos[1] - pos[1])) <= 1 and grid.walkable(u.pos)
        pos = u.pos
    u.m["quick"][1] = sim.tick
    assert not sim.match.neutrals.asc.phases(sim, u)
    cast(sim, "w2", "attack", "e1")
    assert not sim.match.neutrals.asc.phases(sim, u)     # a basic attack is no ability


def test_tailwind_speeds_up_both():
    sim = asc_game("tailwind", w5=D, w3=A, w1=B)
    base = {i: speed(sim, i) for i in ("w5", "w3", "w1")}
    cast(sim, "w5", "aegis", "w3")
    assert [speed(sim, i) - base[i] for i in ("w5", "w3", "w1")] == [75, 75, 0]
    step(sim, 28)
    assert [speed(sim, i) - base[i] for i in ("w5", "w3")] == [75, 75]
    step(sim)
    assert [speed(sim, i) - base[i] for i in ("w5", "w3")] == [0, 0]
    cast(sim, "w5", "mend", "w3")                        # the same recipient: not yet; nobody gains
    assert [speed(sim, i) - base[i] for i in ("w5", "w3")] == [0, 0]
    cast(sim, "w5", "mend", "w1")
    assert [speed(sim, i) - base[i] for i in ("w5", "w1")] == [75, 75]
    step(sim, 40)
    cast(sim, "w5", "aegis", "w5")
    assert speed(sim, "w5") == base["w5"]


# -------------------------------------------------------------------- astral
def test_divine_circuit_mana_cooldowns_and_shield_for_the_manaless():
    sim = asc_game("divine_circuit", w5=D, w3=A, w1=B)
    a, b, c = (sim.units[i] for i in ("w5", "w1", "w3"))
    full = {i: sim.match.combat.max_mana(sim, sim.units[i]) * 1000 for i in ("w5", "w1")}
    a.ready["aegis"] = sim.tick + 90
    due = a.ready["aegis"]
    use(sim, "w5", "mend", "w1")
    a.m["mana"], b.m["mana"] = 200000, 100000
    step(sim)
    cost = sim.kits["mend"]["abilities"]["mend"]["mana"] * 1000
    assert 0 <= a.m["mana"] - (200000 - cost + full["w5"] // 20) < 2000
    assert 0 <= b.m["mana"] - (100000 + full["w1"] // 20) < 2000
    assert a.ready["aegis"] == due - 10
    assert a.m["asc"]["cd"] == sim.tick - 1 + 60
    cast(sim, "w5", "mend", "w3")                        # cooldown per caster
    assert c.shield == 0
    step(sim, 60)
    cast(sim, "w5", "mend", "w3")
    assert c.shield == full_hp(sim, "w3") * 4 // 100 and "mana" not in c.m
    step(sim, 30)
    assert c.shield
    step(sim)
    assert not c.shield


# --------------------------------------------------------------- general rules
def test_added_damage_and_burns_set_nothing_off():
    for effect in ("warforged", "wildfire", "bloodfire", "chain_reaction"):
        sim = asc_game(effect, w3=A, e1=B)
        hurt(sim, "w3", 50)
        u = sim.units["w3"]
        u.ready["dash"] = 500
        before = (u.hp, armor(sim, "w3"), speed(sim, "w3"))
        for added in ({"item": "x"}, {"ascension": "radiance"}, {"burn": True}):
            burn(sim, "w3", "e1", added)
        assert (u.hp, armor(sim, "w3"), speed(sim, "w3"), u.ready["dash"]) == (*before, 500), effect


def test_only_heroes_of_that_team_and_only_hero_victims():
    for effect in ("warforged", "wildfire", "bloodfire"):
        sim = asc_game(effect, w3=A, e3=B)
        hurt(sim, "e3", 50)
        was = (armor(sim, "e3"), speed(sim, "e3"))
        cast(sim, "e3", "strike", "w3")
        assert (armor(sim, "e3"), speed(sim, "e3")) == was and "asc" not in sim.units["e3"].m
        assert not events(sim, "heal")


def test_an_effect_sets_off_no_other_effect():
    sim = asc_game("divine_circuit", w5=D, w3=A)
    cast(sim, "w5", "mend", "w3")                       # its shield is no support by an ability
    assert not sim.match.neutrals.asc.given and events(sim, "shield")[-1]["ability"] == "divine_circuit"
    cd = sim.units["w3"].m["asc"]["cd"]
    step(sim, 5)
    assert sim.units["w3"].m["asc"]["cd"] == cd == 0


def test_internal_cooldowns_ignore_recovery():
    def run(recovery):
        sim = asc_game("lifebloom", w3=A, e1=B)
        sim.units["w3"].m["bonuses"] = {"recovery": recovery}
        hurt(sim, "w3", 50)
        cast(sim, "w3", "strike", "e1")
        u = sim.units["w3"]
        return u.m["asc"]["cd"] - sim.tick, u.ready["strike"] - sim.tick
    (cd, strike), (cd2, strike2) = run(0), run(100)
    assert cd == cd2 == 19 and strike2 < strike


def test_death_ends_what_is_temporary_and_nothing_else():
    sim = asc_game("warforged", w3=A, e1=B)
    base = armor(sim, "w3")
    cast(sim, "w3", "strike", "e1")
    u = sim.units["w3"]
    assert armor(sim, "w3") == base + 5
    u.m["asc"]["cd"] = cd = sim.tick + 5000
    u.hp = 1
    place(sim, "e3", (35, 18))
    cast(sim, "e3", "strike", "w3")
    assert not u.alive
    for _ in range(1000):
        step(sim)
        if u.alive:
            break
    assert u.alive and armor(sim, "w3") == base and "stacks" not in u.m["asc"] and u.m["asc"]["cd"] == cd
    u.m["asc"]["cd"] = 0
    place(sim, "w3", A), place(sim, "e1", B)
    step(sim)
    sim.units["e1"].hp = full_hp(sim, "e1")
    cast(sim, "w3", "strike", "e1")
    assert armor(sim, "w3") == base + 5                 # the Ascension itself lasts


@pytest.mark.parametrize("effect", sorted(COMBOS))
def test_both_sides_are_treated_alike(effect):
    """A mirrored exchange gives mirrored results."""
    def run(team):
        a, b = ("w", "e") if team == "west" else ("e", "w")
        x = (lambda c: c) if team == "west" else (lambda c: (74 - c[0], c[1]))
        sim = asc_game(effect, team=team, **{a + "3": x(A), a + "5": x(D), a + "4": x((34, 18)),
                                             b + "1": x(B), b + "4": x((40, 18))})
        ids = [a + str(i) for i in range(1, 6)] + [b + str(i) for i in range(1, 6)]
        for uid in ids:
            hurt(sim, uid, 60)
        for src, ability, target in (("a3", "strike", "b1"), ("a5", "mend", "a3"), ("b1", "bash", "a3"),
                                     ("a4", "burst", list(x(B))), ("b4", "snare", list(x(A)))):
            use(sim, (a if src[0] == "a" else b) + src[1], ability,
                target if isinstance(target, list) else (a if target[0] == "a" else b) + target[1])
        step(sim, 40)
        return [(sim.units[i].hp, sim.units[i].shield, sim.units[i].m.get("armor"), sim.units[i].m.get("quick"),
                 sim.units[i].m.get("mana"), sorted(sim.units[i].ready.items())) for i in ids]
    assert run("west") == run("east")


@pytest.mark.parametrize("effect", sorted(COMBOS))
def test_state_can_be_replayed_and_shown(effect):
    sim = asc_game(effect, w3=A, w5=D, e1=B)
    hurt(sim, "w3", 50)
    for src, ability, target in (("w3", "strike", "e1"), ("w5", "mend", "w3"), ("e1", "bash", "w3")):
        use(sim, src, ability, target)
    step(sim, 3)
    json.dumps(sim.units["w3"].canonical()), sim.state_hash()
    own, foe = (json.loads(json.dumps(sim.observe(i))) for i in ("w3", "e1"))
    for ob in (own, foe):                               # both teams know who has what
        assert ob["match"]["captured"]["ascension"] == "west"
        assert ob["match"]["captured"]["ascension_effect"] == effect
    seen = next(h for h in foe["enemies_visible"] if h["id"] == "w3")
    assert "ascension" not in seen                      # cooldowns stay private
    assert all("ticks_left" not in b for b in seen.get("buffs", []) if b["id"] == effect)
    text = sim.rules_text()
    assert ascension.describe(COMBOS[effect][1]) in text and "{" not in ascension.describe(COMBOS[effect][1])


def test_older_rules_have_no_ascension():
    from mobabench.match import build_match
    from mobabench.sim import Sim
    for rules in ("m3", "m3.1"):
        sim = Sim(*build_match("bastion75", match_cfg=match_config(rules)), 0)
        assert sim.match.neutrals is None and "Ascension" not in sim.rules_text()


# ------------------------------------------------------- several things on one tick
def test_every_hit_of_a_killing_tick_counts():
    for effect, key in (("warforged", "armor"), ("wildfire", "quick")):
        sim = asc_game(effect, w1=(37, 19), w3=A, e1=B)
        sim.units["e1"].hp = 30
        use(sim, "w1", "bash", "e1"), use(sim, "w3", "strike", "e1")
        step(sim)
        assert not sim.units["e1"].alive and all(key in sim.units[i].m for i in ("w1", "w3"))


def test_divine_circuit_pays_for_every_activation():
    sim = asc_game("divine_circuit", w5=D, w1=B)
    use(sim, "w5", "mend", "w1"), use(sim, "w1", "guard", "w5")
    for i in ("w1", "w5"):
        sim.units[i].m["mana"] = 200000
    step(sim)
    for i, ability in (("w1", "guard"), ("w5", "mend")):
        u = sim.units[i]
        gain = 2 * (sim.match.combat.max_mana(sim, u) * 1000 * 5 // 100)
        cost = sim.kits[u.kit]["abilities"][ability]["mana"] * 1000
        assert 0 <= u.m["mana"] - (200000 - cost + gain) < 2000


def test_a_charge_ends_with_its_owner():
    sim = asc_game("radiance", w4=A, e1=(40, 18))
    u = sim.units["w4"]
    u.m["asc"]["charge"] = sim.tick + 50
    cast(sim, "w4", "attack", "e1", 3)
    assert sim.projectiles
    u.hp, u.alive = 0, False
    step(sim, 10)
    assert events(sim, "attack_hit", src="w4") and not [e for e in events(sim, "attack_hit") if "ascension" in e]


def test_a_returning_guard_is_not_spent_on_a_field_that_already_slows():
    sim = asc_game("spellguard", w1=A, e4=(40, 18), e1=(38, 19))
    u = sim.units["w1"]
    u.m["asc"]["cd"] = sim.tick + 8
    cast(sim, "e4", "snare", [36, 18], 20)
    assert u.slow_pct == 50 and u.m["asc"]["cd"] <= sim.tick and not events(sim, "ability_blocked")
    cast(sim, "e1", "bash", "w1")
    assert len(events(sim, "ability_blocked", unit="w1")) == 1


def test_a_guard_takes_one_of_two_fields_and_the_other_is_shown():
    sim = asc_game("spellguard", w1=A, e4=(40, 18))
    use(sim, "e4", "snare", [36, 18])
    step(sim)
    sim.fields.append({**sim.fields[0], "id": "f99", "slow_pct": 30})
    from mobabench.sim import hero_stats
    shown = hero_stats.extras(sim, sim.units["w1"])["slow"]
    step(sim)
    assert shown == 30 and sim.units["w1"].slow_pct == 30 and len(events(sim, "ability_blocked")) == 1


def test_spellguard_and_the_stun_of_a_parry():
    sim = asc_game("spellguard", w1=A, e1=B)
    for i in (1, 2):
        sim.units["e1"].parry_until, sim.units["e1"].parry_stun = sim.tick + 5, 6
        cast(sim, "w1", "bash", "e1")
        assert (sim.units["w1"].stun_until > sim.tick) == (i == 2)

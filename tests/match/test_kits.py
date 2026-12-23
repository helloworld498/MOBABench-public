"""The abilities of Anvil, Thorn, Bastion, Rasp and Fang under rules m4, with exact numbers."""
import pytest
from kitkit import A, B, C, D, E, armor, cast, dealt, field, hurt, left, more, order, ranks, speed, tempo
from matchkit import add_minion, events, give, place, step
from test_ascension import FAR


# ---------------------------------------------------------------------- Anvil
def test_crowd_temper_counts_visible_heroes_near_up_to_three():
    sim = field(w1=("anvil", A), e1=("anvil", D), e2=("quill", (36, 17)), e3=("dart", (35, 19)), e4=("loom", (40, 17)))
    sim.units["w1"].mods = []
    step(sim)
    assert (armor(sim, "w1"), armor(sim, "w1", "insulation")) == (45 + 18, 35 + 15)     # the fourth is too far
    place(sim, "e2", (32, 18))
    place(sim, "e4", FAR["e4"])
    step(sim)
    assert armor(sim, "w1") == 45 + 18                      # exactly 4 cells count
    place(sim, "e2", (31, 18))
    step(sim)
    assert armor(sim, "w1") == 45 + 12


@pytest.mark.parametrize("rank, base, stun, cooldown", [(1, 70, 10, 100), (2, 100, 12, 90), (3, 130, 14, 80)])
def test_bash(rank, base, stun, cooldown):
    sim = field(w1=("anvil", A), e3=("dart", D))
    ranks(sim, "w1", rank)
    more(sim, "w1", flux=100, max_hp=200, force=500)
    cast(sim, "w1", "bash", "e3")
    assert dealt(sim, "w1", "e3") == [base + 45 + 12]                  # Force does nothing for it
    t = sim.tick - 1
    assert sim.units["e3"].stun_until == t + stun and sim.units["w1"].ready["bash"] == t + cooldown
    assert sim.units["w1"].m["mana"] < 1000 * (320 - 40) + 1000


def test_guard_scales_and_lasts_three_seconds():
    sim = field(w1=("anvil", A), w3=("dart", E))
    more(sim, "w1", flux=40, max_hp=100)
    cast(sim, "w1", "guard", "w3")
    assert sim.units["w3"].shield == 110 + 20 + 9
    step(sim, 28)
    assert sim.observe("w3")["you"]["shield"] == 139
    step(sim)
    assert sim.observe("w3")["you"]["shield"] == 0


def test_shoulder_stops_at_the_first_hero_passes_minions_and_pushes():
    sim = field(w1=("anvil", A), e3=("dart", D))
    add_minion(sim, "em0001", "east", B)
    more(sim, "w1", force=100)
    sim.units["e3"].stun_until = 10 ** 6                    # a stunned hero can be moved
    cast(sim, "w1", "shoulder", list(D))
    assert sim.units["w1"].pos == C and sim.units["e3"].pos == E
    assert dealt(sim, "w1") == [100] and events(sim, "displaced")[0]["unit"] == "e3"


def test_shoulder_against_a_wall_deals_more_and_without_a_target_is_a_dash():
    sim = field(w1=("anvil", A))
    grid = sim.grid
    cell = next((x, y) for y in range(20, 40) for x in range(20, 50) if grid.walkable((x, y)) and grid.walkable(
        (x - 1, y)) and grid.walkable((x - 2, y)) and not grid.walkable((x + 1, y)) and all(
        abs(x - s["pos"][0]) + abs(y - s["pos"][1]) > 14 for s in sim.observe("w1")["structures"]))
    place(sim, "e3", cell)
    sim.units["e3"].mods += [{"stat": "plating", "add": -500}]
    place(sim, "w1", (cell[0] - 2, cell[1]))
    step(sim)
    cast(sim, "w1", "shoulder", list(cell))
    assert dealt(sim, "w1", "e3") == [90] and sim.units["e3"].pos == cell
    sim = field(w1=("anvil", A))
    cast(sim, "w1", "shoulder", [45, 18])                    # beyond the range: as far as it reaches
    assert sim.units["w1"].pos == D and not dealt(sim)


def test_shelter_takes_a_share_after_reduction_up_to_its_limit():
    sim = field(w1=("anvil", A), w3=("dart", C), e3=("dart", D))
    more(sim, "w1", max_hp=100)
    cast(sim, "w1", "shelter")
    assert sim.units["w1"].m["kit"]["buffs"]["shelter"]["left"] == 270
    hp = {u: sim.units[u].hp for u in ("w1", "w3")}
    cast(sim, "e3", "attack", "w3")
    hit = events(sim, "attack_hit", dst="w3")[0]
    assert (hit["amount"], hit["redirected"]) == (105 + 0, 21)
    assert hp["w3"] - sim.units["w3"].hp == 84 and hp["w1"] - sim.units["w1"].hp == 21
    assert events(sim, "attack_hit", dst="w1")[0]["redirected_from"] == "w3"
    sim.match.hk.put_shield(sim.units["w1"], "x", 10, sim.tick + 100)          # shields absorb it
    sim.units["w1"].m["kit"]["buffs"]["shelter"]["left"] = 15                   # and the limit ends it
    before = sim.units["w1"].hp
    cast(sim, "e3", "attack", "w3")
    assert before - sim.units["w1"].hp == 5
    cast(sim, "e3", "attack", "w3")
    assert "redirected" not in events(sim, "attack_hit", dst="w3")[-1]


def test_redirected_damage_kills_and_is_not_redirected_again():
    sim = field(w1=("anvil", A), w2=("anvil", B), w3=("dart", C), e3=("dart", D))
    cast(sim, "w1", "shelter")
    cast(sim, "w2", "shelter")
    sim.units["w1"].hp = sim.units["w2"].hp = 5
    cast(sim, "e3", "attack", "w3")
    dead = [e for e in events(sim, "death")]
    assert len(dead) == 1 and dead[0]["killer"] == "e3"                      # one of them only


# ---------------------------------------------------------------------- Thorn
def test_barbs_answer_a_basic_attack_once_every_half_second():
    sim = field(w1=("thorn", A), e3=("dart", B))
    more(sim, "w1", plating=550)                               # 50 of the kit - 500 + 550 = 100
    for wait, n in ((3, 1), (0, 1), (1, 2)):
        sim.units["e3"].ready["attack"] = 0
        order(sim, "e3", "attack", "w1")
        step(sim)
        assert len(dealt(sim, "w1", "e3")) == n
        step(sim, wait)
    assert dealt(sim, "w1", "e3") == [25, 25]
    cast(sim, "e3", "strike", "w1")
    assert len(dealt(sim, "w1", "e3")) == 2                    # abilities do not set it off


def test_briar_lock_after_its_windup_roots_everybody_around():
    sim = field(w1=("thorn", A), e3=("dart", C), e2=("quill", (36, 19)), e4=("loom", D))
    more(sim, "w1", flux=100)
    cast(sim, "w1", "briar_lock", ticks=7)
    assert not dealt(sim)
    step(sim)
    assert dealt(sim, "w1", "e3") == dealt(sim, "w1", "e2") == [100] and not dealt(sim, "w1", "e4")
    t = sim.tick - 1
    assert sim.units["e3"].m["on"]["root"] == t + 10
    place(sim, "e4", FAR["e4"])
    give(sim, "e3", {"at": 0, "kind": "move", "path": [[45, 18]]})
    step(sim, 9)
    assert sim.units["e3"].pos == C
    step(sim, 3)
    assert sim.units["e3"].pos != C


def test_harden():
    sim = field(w1=("thorn", A))
    sim.units["w1"].mods = []
    ranks(sim, "w1", 3)
    was = speed(sim, "w1")
    cast(sim, "w1", "harden")
    assert (armor(sim, "w1"), armor(sim, "w1", "insulation"), speed(sim, "w1")) == (105, 65, was * 85 // 100)
    step(sim, 28)
    assert armor(sim, "w1") == 105
    step(sim)
    assert (armor(sim, "w1"), speed(sim, "w1")) == (50, was)


def test_needle_fan_hits_a_cone_of_sixty_degrees():
    sim = field(w1=("thorn", (30, 18)), e3=("dart", (34, 18)), e2=("quill", (33, 19)), e4=("loom", (31, 19)),
                e5=("mend", (29, 18)))
    more(sim, "w1", plating=550, force=100)                    # Plating 100
    cast(sim, "w1", "needle_fan", [35, 18])
    assert dealt(sim, "w1", "e3") == dealt(sim, "w1", "e2") == [55 + 45 + 20]
    assert not dealt(sim, "w1", "e4") and not dealt(sim, "w1", "e5")           # 45 degrees, and behind
    assert sim.units["e3"].slow_pct == 35 and sim.units["e3"].slow_until == sim.tick - 1 + 15


def test_backlash_stores_what_heroes_take_and_answers_at_the_end_or_on_a_second_use():
    for wait in (False, True):
        sim = field(w1=("thorn", A), e3=("dart", B), e2=("quill", (39, 18)))
        sim.units["w1"].mods = []
        cast(sim, "w1", "backlash")
        hp = sim.units["w1"].hp
        cast(sim, "e3", "attack", "w1")
        lost = hp - sim.units["w1"].hp
        assert not sim.match.hk.recast(sim.units["w1"], "backlash", sim.tick)
        step(sim, 9)
        if wait:
            step(sim, 28)
            assert not dealt(sim, "w1", ability="backlash")
            step(sim, 2)
        else:
            assert sim.observe("w1")["you"]["recast"] == {"backlash": 29}
            cast(sim, "w1", "backlash", ready=False)
        assert dealt(sim, "w1", "e3", ability="backlash") == [90 + lost * 30 // 100]
        assert len(dealt(sim, "w1", "e2", ability="backlash")) == 1              # exactly 3 cells
        assert "backlash" not in sim.units["w1"].m["kit"]["buffs"]


def test_backlash_ends_with_its_user_and_has_a_limit():
    sim = field(w1=("thorn", A), e3=("dart", B))
    cast(sim, "w1", "backlash")
    sim.units["w1"].hp = 10 ** 5
    more(sim, "e3", force=2000)
    cast(sim, "e3", "attack", "w1")
    assert sim.units["w1"].m["kit"]["buffs"]["backlash"]["stored"] == 150 * 100
    sim.units["w1"].hp = 1
    cast(sim, "e3", "attack", "w1")
    step(sim, 45)
    assert not sim.units["w1"].alive and not dealt(sim, "w1", ability="backlash")


# ---------------------------------------------------------------------- Bastion
def test_vigil():
    sim = field(w1=("bastion", A), w3=("dart", E))
    sim.units["w1"].mods = []
    assert armor(sim, "w1") == 42
    hurt(sim, "w3", 39)
    step(sim)
    assert (armor(sim, "w1"), armor(sim, "w1", "insulation")) == (57, 50)
    hurt(sim, "w1", 10)
    hurt(sim, "w3", 41)
    step(sim)
    assert armor(sim, "w1") == 42                              # the own hp does not count


def test_shield_slam_reaches_further_with_a_shield():
    sim = field(w1=("bastion", A), e3=("dart", D))
    order(sim, "w1", "shield_slam", "e3")
    step(sim)
    assert not dealt(sim)
    place(sim, "w1", A)
    sim.match.hk.put_shield(sim.units["w1"], "x", 5, sim.tick + 50)
    more(sim, "w1", force=50, max_hp=100)
    cast(sim, "w1", "shield_slam", "e3")
    assert dealt(sim, "w1", "e3") == [70 + 20 + 5] and sim.units["e3"].slow_pct == 30


def test_cover_gives_half_to_the_caster_only_for_somebody_else():
    sim = field(w1=("bastion", A), w3=("dart", C))
    cast(sim, "w1", "cover", "w3")
    assert (sim.units["w3"].shield, sim.units["w1"].shield) == (100, 50)
    cast(sim, "w1", "cover", "w1")
    assert sim.units["w1"].shield == 100                      # the same ability renews, it does not add up


def test_repulse_pushes_two_cells_away():
    sim = field(w1=("bastion", A), e3=("dart", B), e2=("quill", (34, 18)))
    cast(sim, "w1", "repulse")
    assert sim.units["e3"].pos == (39, 18) and sim.units["e2"].pos == (32, 18)
    assert dealt(sim, "w1", "e3") == [55]


def test_intervention_shields_at_once_then_channels_and_blinks():
    sim = field(w1=("bastion", A), w3=("dart", (22, 56)))
    more(sim, "w1", max_hp=100)
    cast(sim, "w1", "intervention", "w3")
    assert sim.units["w3"].shield == 190 and sim.units["w1"].pos == A
    assert sim.observe("w1")["you"]["action"] == {"ability": "intervention", "target": "w3", "channel_left": 29}
    step(sim, 29)
    assert sim.units["w1"].pos == A
    step(sim)
    x, y = sim.units["w1"].pos
    assert max(abs(x - 22), abs(y - 56)) == 1


@pytest.mark.parametrize("how", ["order", "stun", "silence", "pushed", "death", "own death"])
def test_what_ends_the_channel_of_intervention(how):
    sim = field(w1=("bastion", A), w3=("dart", (22, 56)), e1=("anvil", D), e2=("bastion", (36, 16)))
    cast(sim, "w1", "intervention", "w3", ticks=5)
    if how == "order":
        give(sim, "w1", {"at": 0, "kind": "move", "path": [[33, 18]]})
    elif how == "stun":
        order(sim, "e1", "bash", "w1")
    elif how == "silence":
        sim.match.hk.now["control"].append(("w1", "e1", "x", "silence", 5, 0))
        sim.match.hk.control(sim, {})
    elif how == "pushed":
        order(sim, "e2", "repulse")
    else:
        sim.units["w3" if how == "death" else "w1"].hp = 0
        sim.units["w3" if how == "death" else "w1"].alive = False
    step(sim, 40)
    assert max(abs(sim.units["w1"].pos[0] - 22), abs(sim.units["w1"].pos[1] - 56)) > 1
    assert left(sim, "w1", "intervention") == 1000 - 45                          # the whole cooldown
    if how != "own death":
        assert events(sim, "interrupt", unit="w1", ability="intervention")


# ---------------------------------------------------------------------- Rasp
def test_abrasion_stacks_with_attacks_and_both_hits_of_double_cut():
    sim = field(w1=("rasp", A), e3=("dart", B))
    sim.units["e3"].mods = []
    cast(sim, "w1", "double_cut", "e3")
    assert armor(sim, "e3") == 27
    step(sim, 3)
    assert armor(sim, "e3") == 24 and len(dealt(sim, "w1", "e3")) == 2
    for _ in range(3):
        cast(sim, "w1", "attack", "e3", 4)
    assert armor(sim, "e3") == 18                             # four stacks at most
    assert sim.observe("e3")["you"]["buffs"][-1]["id"] == "abrasion"
    step(sim, 29)
    assert armor(sim, "e3") == 30


def test_the_second_hit_of_double_cut_needs_range_and_its_user_awake():
    for spoil in ("range", "stun", "none"):
        sim = field(w1=("rasp", A), e3=("dart", B))
        more(sim, "w1", force=100)
        cast(sim, "w1", "double_cut", "e3")
        if spoil == "range":
            place(sim, "e3", D)
        elif spoil == "stun":
            sim.units["w1"].stun_until = sim.tick + 10
        step(sim, 5)
        assert dealt(sim, "w1", "e3") == [85] * (2 if spoil == "none" else 1)


def test_sidestep_only_sideways_or_away_and_empowers_one_attack():
    sim = field(w1=("rasp", A), e3=("dart", B))
    sim.units["w1"].ready["sidestep"] = 0
    order(sim, "w1", "sidestep", [37, 19])
    step(sim)
    assert events(sim, "order_rejected", unit="w1")[-1]["reason"] == "toward_enemy" and sim.units["w1"].pos == A
    cast(sim, "w1", "sidestep", [36, 19])
    assert sim.units["w1"].pos == (36, 19)
    more(sim, "w1", force=100)
    cast(sim, "w1", "attack", "e3", 4)
    cast(sim, "w1", "attack", "e3", 4)
    assert sorted(dealt(sim, "w1", "e3")) == [35 + 35, 190, 190]
    place(sim, "e3", (45, 18))                                 # out of its five cells: any direction
    step(sim)
    cast(sim, "w1", "sidestep", [39, 19])
    assert sim.units["w1"].pos == (39, 19)


def test_challenge_changes_the_damage_between_the_two_only():
    sim = field(w1=("rasp", A), e3=("dart", B), e2=("rasp", (36, 19)), w2=("rasp", (38, 18)))
    ranks(sim, "w1", 3)
    cast(sim, "w1", "challenge", "e3")
    for src, dst, want in (("w1", "e3", 108), ("e3", "w1", 105 * 75 // 100), ("w1", "e2", 90), ("e2", "w1", 90),
                           ("w2", "e3", 90)):
        n = len(dealt(sim, src, dst))
        cast(sim, src, "attack", dst, 4)
        assert dealt(sim, src, dst)[n:][:1] == [want], (src, dst)
    assert sim.observe("e3")["you"]["marks"][0]["ability"] == "challenge"


# ---------------------------------------------------------------------- Fang
def test_frenzy_and_rush():
    sim = field(w1=("fang", A), e1=("anvil", B))
    sim.units["e1"].hp = 10 ** 6
    was = speed(sim, "w1")
    cast(sim, "w1", "rush")
    until = sim.units["w1"].m["kit"]["buffs"]["rush"]["until"]
    for n in range(1, 8):
        cast(sim, "w1", "attack", "e1", 4)
        assert tempo(sim, "w1") == 20 + 5 * min(n, 6)
        assert speed(sim, "w1") == was + (30 if n >= 6 else 0)
    assert sim.units["w1"].m["kit"]["buffs"]["rush"]["until"] == until + 10       # longer, once
    step(sim, 40)
    assert tempo(sim, "w1") == 0 and speed(sim, "w1") == was


def test_lunge_leaps_and_heals_by_the_hp_it_took():
    sim = field(w1=("fang", A), e3=("dart", D))
    more(sim, "w1", force=100, flux=100)
    hurt(sim, "w1", 50)
    hp = sim.units["w1"].hp
    cast(sim, "w1", "lunge", "e3")
    assert sim.units["w1"].pos == C and dealt(sim, "w1", "e3") == [75 + 70 + 35]
    assert sim.units["w1"].hp == hp + 45
    m = add_minion(sim, "em0001", "east", (37, 19))
    m.hp = 100
    step(sim)
    hp = sim.units["w1"].hp
    cast(sim, "w1", "lunge", "em0001")
    assert sim.units["w1"].hp == hp + 100 * 25 * 25 // 10000                       # hp taken, not damage


def test_hunt_needs_a_hurt_hero_and_speeds_steps_toward_it():
    sim = field(w1=("fang", (30, 18)), e3=("dart", (36, 18)))
    order(sim, "w1", "hunt", "e3")
    step(sim)
    assert events(sim, "order_rejected", unit="w1")[-1]["reason"] == "target_hp_too_high"
    hurt(sim, "e3", 59)
    cast(sim, "w1", "hunt", "e3")
    hk, u = sim.match.hk, sim.units["w1"]
    assert hk.pursuit(sim, u, (31, 18), 300) == 360 and hk.pursuit(sim, u, (29, 18), 300) == 300
    place(sim, "e3", FAR["e3"])
    step(sim)
    assert hk.pursuit(sim, u, (31, 18), 300) == 300            # out of sight
    assert not dealt(sim, "w1")


def test_red_tide_heals_fills_frenzy_and_shortens_lunge():
    sim = field(w1=("fang", A), e3=("dart", B))
    ranks(sim, "w1", 2)
    cast(sim, "w1", "lunge", "e3")
    cast(sim, "w1", "red_tide")
    assert tempo(sim, "w1") == 30
    hurt(sim, "w1", 50)
    hp, wait = sim.units["w1"].hp, left(sim, "w1", "lunge")
    cast(sim, "w1", "attack", "e3", 3)
    assert sim.units["w1"].hp == hp + 75 * 18 // 100 and left(sim, "w1", "lunge") == wait - 3 - 5

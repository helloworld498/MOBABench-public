"""Rules m3.2: tower damage, timing, aggression and death timers. m3.1 stays as it was."""
import json
from pathlib import Path

import pytest
from matchkit import add_minion, events, give, place, step

from mobabench.match import build_match
from mobabench.match.setup import match_config
from mobabench.sim import Sim
from mobabench.sim.towers import respawn_ticks

M3_1_HASH = "46a07d1f43f94a3bf36c9f63092e803ee360a467766444b9880cd84705076ede"
T = "et_top_1"          # an east outer tower with open ground to its west


def game(change=None, name="bastion75"):
    cfg = match_config("m3.2")
    cfg["decision_interval_ticks"] = 1
    cfg["waves"]["first_tick"] = cfg["boss"]["first_spawn_tick"] = 10 ** 6
    if change is not None:
        change(cfg)
    sim = Sim(*build_match(name, match_cfg=cfg))
    for uid in sim.hero_ids:
        sim.units[uid].hp = 10 ** 6
    return sim


def spot(sim, dist, dy=0, tower=T):
    """A floor cell `dist` columns west of the tower."""
    x, y = sim.units[tower].pos
    cell = (x - dist, y + dy)
    assert sim.grid.walkable(cell) and sim.grid.los((x, y), cell), cell
    return cell


def shots(sim, tower=T):
    """(tick launched, target) of every projectile of the tower."""
    return [(e["tick"], e["target"]) for e in events(sim, "projectile", src=tower)]


def landed(sim, tower=T, dst=None):
    return [(e["tick"], e["dst"], e["amount"]) for e in events(sim, "attack_hit", src=tower)
            if dst in (None, e["dst"])]


def strike(sim, src, dst):
    """One basic attack of `src` on `dst`, landing as soon as it can."""
    sim.units[src].ready["attack"] = 0
    give(sim, src, {"at": 0, "kind": "attack_once", "target": dst})


def bare(sim, *heroes):
    """No Plating: damage as the tower deals it."""
    for uid in heroes:
        sim.units[uid].mods.append({"stat": "plating", "add": -500})


# ---------------------------------------------------------------- m3.1 is a baseline now
def test_m3_1_hash_and_recorded_match_are_unchanged():
    for name in ("splitfork", "bastion75"):
        assert build_match(name, version="m3.1")[1]["hash"] == M3_1_HASH
    from mobabench.sim import verify_replay
    path = Path(__file__).resolve().parents[1] / "fixtures" / "m3_1_golden.json"
    check = verify_replay(json.loads(path.read_text(encoding="utf-8")))
    assert check["ok"] and check["windows_checked"] == 150


# ---------------------------------------------------------------- damage
def test_numbers():
    sim = game()
    want = {"tower_outer": 200, "tower_inner": 220, "tower_base": 240, "tower": 200}
    for kit, amount in want.items():
        ab = sim.kits[kit]["abilities"]["attack"]
        e = ab["effects"][0]
        assert (e["amount"], e["damage_type"], e["penetration_pct"]) == (amount, "kinetic", 30)
        assert (ab["r2"], ab["cooldown"], ab["windup"], ab["proj"]) == (13, 12, 2, 900)
    assert sim.units["et_core_1"].kit == "tower_base"


@pytest.mark.parametrize("minute, base", [(0, 200), (1, 215), (3, 245), (10, 350), (14, 350)])
def test_base_damage_grows_every_completed_minute(minute, base):
    sim = game()
    bare(sim, "w1")
    sim.tick = minute * 600
    place(sim, "w1", spot(sim, 5))
    step(sim, 12)
    assert landed(sim)[0][2] == base
    assert [u for u in sim.observe("w1")["units_other"] if u["id"] == T][0]["damage"] == base


def test_growth_steps_when_the_minute_is_complete():
    for tick, base in ((599, 200), (600, 215)):
        sim = game()
        sim.tick = tick
        assert sim.match.mech.tower_bonus(sim, sim.units[T])["add"] + 200 == base


def test_thirty_percent_of_plating_is_ignored():
    sim = game()
    sim.units["w1"].mods.append({"stat": "plating", "add": 60})
    place(sim, "w1", spot(sim, 5))
    step(sim, 12)
    tenths = sim.match.combat.resistance10(sim, sim.units["w1"], "plating")
    assert tenths >= 600
    assert landed(sim)[0][2] == 200 * 1000 // (1000 + tenths * 70 // 100)


def test_ramp_is_40_points_per_hit_up_to_220():
    sim = game()
    bare(sim, "w1")
    place(sim, "w1", spot(sim, 5))
    step(sim, 80)
    assert [a for _, _, a in landed(sim)][:6] == [200, 280, 360, 440, 440, 440]


def test_ramp_carries_over_to_another_hero_and_past_a_minion():
    sim = game()
    bare(sim, "w1", "w2")
    place(sim, "w1", spot(sim, 5))
    step(sim, 22)
    assert [a for _, _, a in landed(sim)] == [200, 280]
    place(sim, "w1", spot(sim, 12))
    m = add_minion(sim, "wm9", "west", spot(sim, 4))
    m.hp = 1
    step(sim, 14)
    assert landed(sim)[-1][1:] == ("wm9", 200)          # a minion takes 100%, the count stays
    place(sim, "w2", spot(sim, 5))
    step(sim, 14)
    assert landed(sim, dst="w2")[0][2] == 360


def test_damage_to_minions_can_be_set_apart():
    sim = game(lambda c: c["mechanics"]["tower_aggression"].update(minion_damage_pct=55))
    add_minion(sim, "wm9", "west", spot(sim, 4)).hp = 10 ** 5
    step(sim, 12)
    assert landed(sim)[0][1:] == ("wm9", 110) and "Minions take 55%" in sim.rules_text()
    assert "Minions take 100%" in game().rules_text()


@pytest.mark.parametrize("gap, amount", [(30, 280), (31, 200)])
def test_ramp_ends_after_three_seconds_without_a_hit_on_a_hero(gap, amount):
    sim = game()
    t, w = sim.units[T], sim.units["w1"]
    bare(sim, "w1")
    sim.tick = 100
    assert sim.match.mech.hit(sim, t, w, 200) == 200
    sim.tick += gap
    assert sim.match.mech.hit(sim, t, w, 200) == amount


# ---------------------------------------------------------------- timing
def test_a_shot_every_12_ticks_with_a_windup_of_two():
    sim = game()
    place(sim, "w1", spot(sim, 5))
    step(sim, 60)
    casts = [e["tick"] for e in events(sim, "cast", src=T)]
    launches = [t for t, _ in shots(sim)]
    assert [b - a for a, b in zip(casts, casts[1:])] == [12] * (len(casts) - 1) and len(casts) >= 4
    assert launches == [c + 2 for c in casts][:len(launches)]


@pytest.mark.parametrize("dist, hit", [(6, True), (7, False)])
def test_range(dist, hit):
    sim = game()
    place(sim, "w1", spot(sim, dist))
    step(sim, 15)
    assert bool(landed(sim)) is hit


def test_leaving_during_the_windup_cancels_and_the_cooldown_runs_on():
    sim = game()
    place(sim, "w1", spot(sim, 6))
    while not events(sim, "cast", src=T):
        step(sim)
    start = events(sim, "cast", src=T)[0]["tick"]
    place(sim, "w1", spot(sim, 7))
    step(sim)
    assert events(sim, "interrupt", unit=T)[0]["cause"] == "target_lost" and not shots(sim)
    place(sim, "w2", spot(sim, 5))
    step(sim, 20)
    assert [e["tick"] for e in events(sim, "cast", src=T)][1] == start + 12
    assert shots(sim)[0] == (start + 14, "w2")


def test_a_cancelled_attack_can_be_made_ready_again():
    sim = game(lambda c: c["mechanics"]["tower_aggression"].update(cancelled_attack="ready_again"))
    place(sim, "w1", spot(sim, 6))
    while not events(sim, "cast", src=T):
        step(sim)
    place(sim, "w1", spot(sim, 7))
    place(sim, "w2", spot(sim, 5))
    step(sim, 3)
    a, b = [e["tick"] for e in events(sim, "cast", src=T)]
    assert b - a <= 2


def test_a_launched_projectile_connects_out_of_range_and_round_a_corner():
    sim = game()
    place(sim, "w1", spot(sim, 6))
    while not shots(sim):
        step(sim)
    behind = next(c for c in ((x, y) for x in range(20, 40) for y in range(5, 30))
                  if sim.grid.walkable(c) and not sim.grid.los(sim.units[T].pos, c))
    place(sim, "w1", behind)
    step(sim, 60)
    assert len(landed(sim, dst="w1")) == 1 and not events(sim, "projectile_blocked", src=T)


def test_a_new_target_does_not_reset_the_cooldown():
    sim = game()
    place(sim, "w1", spot(sim, 5))
    while not shots(sim):
        step(sim)
    first = events(sim, "cast", src=T)[0]["tick"]
    place(sim, "w1", spot(sim, 9))
    place(sim, "w2", spot(sim, 4))
    step(sim, 20)
    assert events(sim, "cast", src=T)[1]["tick"] == first + 12 and shots(sim)[1][1] == "w2"


# ---------------------------------------------------------------- aggression
def dive(minion=True, victim=2, **kw):
    """w1 under the tower beside an own minion, e1 on the other side of it."""
    sim = game(**kw)
    if minion:
        add_minion(sim, "wm9", "west", spot(sim, 3)).hp = 10 ** 5
    place(sim, "w1", spot(sim, 4))
    place(sim, "e1", spot(sim, victim))
    step(sim, 3)
    return sim


def target(sim, tower=T):
    o = sim.units[tower].order
    return None if o is None else o["target"]


def test_minions_come_first_and_a_hit_on_a_protected_hero_calls_the_tower():
    sim = dive()
    assert target(sim) == "wm9"
    strike(sim, "w1", "e1")
    while not events(sim, "attack_hit", src="w1", dst="e1"):
        assert target(sim) == "wm9"
        step(sim)
    step(sim, 3)                    # an attack in its windup is finished first
    assert target(sim) == "w1"
    step(sim, 60)                   # one hit is enough: the hero stays the target
    assert target(sim) == "w1" and "wm9" in sim.order_ids
    assert [d for _, d in shots(sim)][-3:] == ["w1"] * 3


def test_a_call_during_a_windup_waits_for_that_shot():
    sim = dive()
    while sim.units[T].windup is None or sim.units[T].windup["start"] != sim.tick - 1:
        step(sim)
    sim.match.calls.append(("w1", "e1"))
    step(sim)
    assert target(sim) == "wm9"
    step(sim, 3)
    assert shots(sim)[-1][1] == "wm9" and target(sim) == "w1"


def test_hitting_a_minion_or_a_hero_far_from_the_tower_calls_nothing():
    sim = dive()
    m = add_minion(sim, "em9", "east", spot(sim, 5))
    m.hp, m.stun_until = 10 ** 5, 10 ** 6
    step(sim)
    strike(sim, "w1", "em9")
    step(sim, 15)
    assert events(sim, "attack_hit", src="w1", dst="em9") and target(sim) == "wm9"
    sim.match.calls.append(("w1", "e1"))
    place(sim, "e1", spot(sim, 8))                       # not protected: 8 cells away
    step(sim, 4)
    assert target(sim) == "wm9"


def test_aggression_ends_when_the_hero_leaves_and_does_not_come_back_with_it():
    sim = dive()
    sim.match.calls.append(("w1", "e1"))
    step(sim, 4)
    assert target(sim) == "w1"
    place(sim, "w1", spot(sim, 8))
    step(sim)
    assert target(sim) == "wm9"
    place(sim, "w1", spot(sim, 4))
    step(sim, 20)
    assert target(sim) == "wm9"


def test_aggression_ends_with_death_and_with_sight():
    sim = dive()
    sim.match.calls.append(("w1", "e1"))
    step(sim, 4)
    sim.units["w1"].hp = 1
    step(sim, 25)
    assert not sim.units["w1"].alive and target(sim) == "wm9"


def test_a_second_attacker_does_not_take_over_until_the_first_is_gone():
    """A dive in turns: the tower stays on the first hero until that one leaves."""
    sim = dive()
    place(sim, "w2", spot(sim, 5))
    sim.match.calls.append(("w1", "e1"))
    step(sim, 4)
    sim.match.calls.append(("w2", "e1"))
    step(sim, 4)
    assert target(sim) == "w1"
    place(sim, "w1", spot(sim, 9))
    sim.match.calls.append(("w2", "e1"))
    step(sim, 2)
    assert target(sim) == "w2"


def test_several_calls_on_one_tick_go_to_the_nearest_attacker():
    sim = dive()
    place(sim, "w2", spot(sim, 6))
    place(sim, "w3", spot(sim, 5))
    step(sim)
    sim.match.calls += [("w2", "e1"), ("w3", "e1")]
    step(sim, 4)
    assert target(sim) == "w3"


def test_a_hero_alone_is_attacked_and_kept_when_minions_arrive():
    sim = dive(minion=False)
    assert target(sim) == "w1"
    add_minion(sim, "wm9", "west", spot(sim, 3)).hp = 10 ** 5
    step(sim, 20)
    assert target(sim) == "w1"


def test_a_hero_taken_without_a_call_gives_way_to_one():
    """Standing under the tower first does not protect a teammate that then hits a protected hero."""
    sim = dive(minion=False)
    place(sim, "w2", spot(sim, 5))
    step(sim, 2)
    assert target(sim) == "w1"
    sim.match.calls.append(("w2", "e1"))
    step(sim, 4)
    assert target(sim) == "w2"
    sim.match.calls.append(("w1", "e1"))
    step(sim, 4)
    assert target(sim) == "w2"


def test_lost_minion_targets_are_not_reported_but_lost_heroes_are():
    from mobabench.sim.match_view import is_noise
    sim = dive()
    base = {"type": "interrupt", "unit": T, "ability": "attack", "cause": "target_lost"}
    assert is_noise(sim, {**base, "target": "wm9"}) and not is_noise(sim, {**base, "target": "w1"})


def test_a_poke_from_outside_the_range_is_free():
    """A hero out of the tower's range that hits a protected one is no target, then or later."""
    sim = game()
    ranged = next(u for u in sim.hero_ids if u[0] == "w" and
                  sim.kits[sim.units[u].kit]["abilities"]["attack"]["r2"] > 10)
    place(sim, "e1", spot(sim, 4))
    place(sim, ranged, spot(sim, 9))
    step(sim, 2)
    strike(sim, ranged, "e1")
    step(sim, 15)
    assert events(sim, "attack_hit", src=ranged, dst="e1") and not shots(sim)


def test_both_core_towers_follow_the_rule_on_their_own():
    sim = game()
    x, y = sim.units["et_core_1"].pos
    cell = next(c for c in ((x - dx, y + dy) for dx in range(1, 6) for dy in range(0, 9)) if sim.grid.walkable(c)
                and all(sim.grid.los(c, sim.units[t].pos) and (c[0] - x) ** 2 + (c[1] - sim.units[t].pos[1]) ** 2 <= 42
                        for t in ("et_core_1", "et_core_2")))
    bare(sim, "w1")
    place(sim, "w1", cell)
    step(sim, 20)
    for t in ("et_core_1", "et_core_2"):
        assert [a for _, _, a in landed(sim, t)][0] == 240 and sim.units[t].m["ramp"][1] >= 1


def test_aggression_can_be_switched_off_alone():
    def off(cfg):
        cfg["mechanics"]["tower_aggression"] = False
    sim = dive(change=off)
    assert target(sim) == "wm9" and "Tower aggression" not in sim.rules_text()
    assert sim.ruleset["engine_version"] == "0.6.0"


# ---------------------------------------------------------------- death timers
@pytest.mark.parametrize("level, tick, seconds", [
    (1, 0, 6), (1, 600, 7.5), (1, 300, 6.7), (5, 3000, 19.5), (12, 9000, 45), (12, 18000, 50), (3, 100, 9.2)])
def test_respawn_formula(level, tick, seconds):
    r = match_config("m3.2")["respawn"]
    assert respawn_ticks(r, level, tick, 10) == round(seconds * 10)
    exact = min(50, 6 + 1.5 * (level - 1) + 1.5 * tick / 600)
    assert 0 <= exact * 10 - respawn_ticks(r, level, tick, 10) < 1


def test_the_timer_is_set_at_death_with_the_level_of_that_moment():
    sim = game()
    u = sim.units["w1"]
    u.m["level"] = 4
    u.hp = 1
    sim.tick = 700
    place(sim, "w1", spot(sim, 5))
    while u.alive:
        step(sim)
    died = u.m["died"]
    assert u.m["respawn"] - died == 60 + 45 + 15 * died // 600
    assert sim.observe("w2")["match"] is not None


# ---------------------------------------------------------------- what agents see
def test_agents_see_target_timing_multiplier_and_projectiles():
    sim = game()
    bare(sim, "w1")
    place(sim, "w1", spot(sim, 6))
    seen = []
    for _ in range(30):
        step(sim)
        obs = sim.observe("w1")
        t = next(u for u in obs["units_other"] if u["id"] == T)
        real = sim.units[T]
        assert t["target"] == target(sim) and t["ready_in"] == max(0, real.ready["attack"] - sim.tick)
        assert t["windup_left"] == (None if real.windup is None else real.windup["done"] - sim.tick)
        for p in obs["projectiles"]:
            if p["src"] == T:
                assert p["target"] == "w1" and p["damage"] == 200
        seen.append((t["next_hit"]["damage_pct"], len(obs["projectiles"])))
    assert {pct for pct, _ in seen} >= {100, 140, 180} and any(n for _, n in seen)


def test_an_unseen_tower_tells_nothing():
    sim = game()
    place(sim, "e1", spot(sim, 4))
    step(sim, 3)
    obs = sim.observe("w1")
    assert T not in [u["id"] for u in obs["units_other"]]
    public = next(s for s in obs["structures"] if s["id"] == T)
    assert not {"target", "ready_in", "windup_left", "next_hit", "damage", "hp"} & set(public)


def test_rules_text_states_the_numbers_and_gives_no_advice():
    text = game().rules_text()
    for part in ("plus 40 percentage points", "at most 220%", "more than 30 ticks", "+ 15 x (T / 600",
                 "within 6.5 cells of the tower", "the cooldown runs on", "penetration_pct", "follows its target at any distance",
                 "60 ticks after dying, plus 15 ticks for every level above 1", "in all at most 500 ticks"):
        assert part in text, part
    assert "a tower switches to such a hero immediately" not in text
    for word in ("should", "poke", "dive", "safe", "avoid", "careful", "advantage"):
        assert " %s " % word not in text.lower(), word


def test_state_with_a_pending_call_is_part_of_the_hash():
    sim = dive()
    before = sim.state_hash()
    sim.match.calls.append(("w1", "e1"))
    assert sim.state_hash() != before

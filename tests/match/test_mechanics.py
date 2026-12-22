"""Match rules m1: structure resistance, tower ramp and free approach, one at a time and together."""
import hashlib
import json
import re
from pathlib import Path

import pytest
from matchkit import add_minion, events, give, place, quiet, run_until, step, tiny_match

from mobabench.match import build_match
from mobabench.match.baselines import make_player
from mobabench.match.setup import assert_frozen, match_config
from mobabench.sim import Sim, run_episode, verify_replay
from mobabench.sim.mechanics import validate

RESIST = {"structure_resistance": {"radius": 6, "damage_taken_pct": 20}}
RAMP = {"tower_ramp": {"pct_per_hit": 50, "max_bonus_pct": 200, "reset_ticks": 30}}
FREE = {"free_approach": True}
ALL = {**RESIST, **RAMP, **FREE}
TOWER = "et_mid_1"                      # stands on [21, 3] of the tiny map


def game(mechanics=None):
    over = quiet()
    if mechanics is not None:
        over["mechanics"] = mechanics
    return tiny_match(over=over)[0]


def tower_hits(sim, dst=TOWER, src=None):
    return [(e["tick"], e["amount"]) for e in events(sim, "attack_hit", dst=dst)
            if src is None or e["src"] == src]


# ------------------------------------------------------------------ versions
def test_m0_rules_are_byte_identical_to_the_released_version():
    pins = {"splitfork": ("5a231f92b385e1d3", "a2900b6cbd605e8412d841f53d4500c4a4cdb56e16b811b8f495454c728226bd"), "threereach": ("5a231f92b385e1d3", "a2900b6cbd605e8412d841f53d4500c4a4cdb56e16b811b8f495454c728226bd")}
    for name, (rules, text) in pins.items():
        sc, rs = build_match(name, version="m0")
        got = Sim(sc, rs).static_for("w1")["rules_text"]
        assert rs["engine_version"] == "0.1.0" and rs["hash"].startswith(rules)
        assert hashlib.sha256(got.encode()).hexdigest() == text


def test_m1_changes_nothing_but_the_mechanics():
    old, new = match_config("m0"), match_config("m1")
    assert set(new.pop("mechanics")) == set(ALL)
    assert new.pop("time_cap_ticks") == {"3v3": 6000, "5v5": 6000} and old.pop("time_cap_ticks")
    assert (old.pop("version"), new.pop("version")) == ("m0", "m1") and old == new
    assert build_match(version="m1")[1]["engine_version"] == "0.2.0"
    with pytest.raises(ValueError):
        match_config("m9")


def test_m1_is_frozen():
    """Rules by hash, engine behaviour by a recorded match that must re-simulate exactly."""
    sc, rs = build_match(version="m1")
    assert_frozen(rs)
    assert sc["max_ticks"] == 6000 and build_match(version="m1", time_cap_ticks=900)[0]["max_ticks"] == 900
    changed = match_config("m1")
    changed["mechanics"]["structure_resistance"]["damage_taken_pct"] = 25
    with pytest.raises(ValueError):
        assert_frozen(build_match(match_cfg=changed)[1])
    golden = json.loads((Path(__file__).resolve().parents[1] / "fixtures" / "m1_golden.json").read_text())
    check = verify_replay(golden)
    assert check["ok"] and check["windows_checked"] == 150 and golden["header"]["ruleset_hash"] == rs["hash"]


@pytest.mark.parametrize("bad", [
    [], {"typo": True}, {"free_approach": 1}, {"tower_ramp": {"pct_per_hit": 50}},
    {"structure_resistance": {"radius": 6, "damage_taken_pct": 120}},
    {"structure_resistance": {"radius": 6, "damage_taken_pct": 20, "extra": 1}},
    {"structure_resistance": {"radius": "6", "damage_taken_pct": 20}}])
def test_unclear_settings_are_refused(bad):
    with pytest.raises(ValueError):
        validate(bad)


# ------------------------------------------------------- structure resistance
def siege(mechanics, minions=()):
    sim = game(mechanics)
    place(sim, "w1", (20, 3))
    sim.kits["tower"]["abilities"]["attack"]["effects"][0]["amount"] = 0
    sim.kits["anvil"]["abilities"]["attack"].update(windup=0, lock=0, cooldown=1)   # hits every tick
    for uid, team, cell in minions:
        add_minion(sim, uid, team, cell).stun_until = 10 ** 6                       # stands still
    step(sim, 1)                                                                    # sight
    give(sim, "w1", {"kind": "attack", "target": TOWER})
    return sim


def test_a_structure_resists_unless_an_enemy_minion_is_near():
    full = siege(None)
    step(full, 1)
    amount = tower_hits(full)[0][1]
    for minions, share in [((), 20), ((("wm9", "west", (15, 3)),), 100),     # exactly 6 cells
                           ((("wm9", "west", (14, 4)),), 20),                 # just outside
                           ((("em9", "east", (20, 4)),), 20)]:                # the owner's own minion
        sim = siege(RESIST, minions)
        before = sim.units[TOWER].hp
        step(sim, 1)
        hit = events(sim, "attack_hit", dst=TOWER, src="w1")[0]
        assert hit["amount"] == amount * share // 100 == before - sim.units[TOWER].hp
        assert hit.get("resisted", 0) == amount - hit["amount"]


def test_killing_the_last_minion_restores_resistance_on_the_next_tick():
    """The defender's counterplay: w1 hits every tick it can, e1 kills the escorting minion."""
    sim = siege(RESIST, [("wm9", "west", (18, 5))])
    sim.units["wm9"].hp = 1
    pct = lambda: next(s for s in sim.observe("e1")["structures"] if s["id"] == TOWER)["damage_taken_pct"]
    step(sim, 3)
    assert pct() == 100
    place(sim, "e1", (19, 5))
    give(sim, "e1", {"kind": "attack", "target": "wm9"})
    assert run_until(sim, lambda s: not s.units["wm9"].alive, 5)
    died = events(sim, "death", unit="wm9")[0]["tick"]
    assert pct() == 20                                              # visible at once
    step(sim, 3)
    by_tick = {}
    for tick, amount in tower_hits(sim, src="w1"):
        by_tick[tick] = amount
    full = by_tick[died - 1]
    assert by_tick[died] == full                    # hits landing together with the kill are full
    assert by_tick[died + 1] == by_tick[died + 2] == full * 20 // 100


def test_a_new_minion_removes_resistance_and_a_leaving_one_restores_it():
    sim = siege(RESIST)
    tower = sim.units[TOWER]
    assert sim.match.mech.taken_pct(sim, tower) == 20
    m = add_minion(sim, "wm9", "west", (18, 5))
    assert sim.match.mech.taken_pct(sim, tower) == 100
    m.pos = (10, 5)
    assert sim.match.mech.taken_pct(sim, tower) == 20


def test_the_projectile_is_judged_when_it_lands_and_cores_resist_too():
    sim = game(RESIST)
    sim.units[TOWER].alive = False
    place(sim, "w2", (23, 5))                                       # quill: a flying arrow
    m = add_minion(sim, "wm9", "west", (26, 3))
    m.stun_until = 10 ** 6
    step(sim, 1)
    give(sim, "w2", {"kind": "attack", "target": "e_core"})
    assert run_until(sim, lambda s: s.projectiles, 20)
    m.alive = False                                                 # gone while the arrow flies
    assert run_until(sim, lambda s: tower_hits(s, "e_core"), 20)
    assert events(sim, "attack_hit", dst="e_core")[0]["resisted"] > 0


# ----------------------------------------------------------------- tower ramp
def dive(mechanics):
    sim = game(mechanics)
    place(sim, "w1", (18, 5))
    sim.units["w1"].hp = 10 ** 6
    return sim


def test_consecutive_tower_hits_grow_to_the_limit():
    plain, ramped = dive(None), dive(RAMP)
    step(plain, 70)
    step(ramped, 70)
    assert {a for _, a in tower_hits(plain, "w1")} == {80}
    assert [a for _, a in tower_hits(ramped, "w1")][:6] == [80, 120, 160, 200, 240, 240]


def test_the_ramp_restarts_after_another_target_or_a_pause():
    sim = dive(RAMP)
    assert run_until(sim, lambda s: len(tower_hits(s, "w1")) == 3)
    m = add_minion(sim, "wm9", "west", (18, 4))                     # tower keeps its target ...
    place(sim, "w1", (10, 5))                                       # ... until it leaves
    assert run_until(sim, lambda s: tower_hits(s, "wm9"))
    m.alive = False
    place(sim, "w1", (18, 5))
    n = len(tower_hits(sim, "w1"))
    assert run_until(sim, lambda s: len(tower_hits(s, "w1")) == n + 2)
    assert [a for _, a in tower_hits(sim, "w1")][n:] == [80, 120]
    place(sim, "w1", (10, 5))
    step(sim, 45)
    place(sim, "w1", (18, 5))
    n = len(tower_hits(sim, "w1"))
    assert run_until(sim, lambda s: len(tower_hits(s, "w1")) == n + 1)
    assert tower_hits(sim, "w1")[-1][1] == 80


def test_the_ramp_is_per_hero_and_shown_to_those_who_see_the_tower():
    sim = dive(RAMP)
    assert run_until(sim, lambda s: len(tower_hits(s, "w1")) == 2)
    view = next(u for u in sim.observe("w1")["units_other"] if u["id"] == TOWER)
    assert view["next_hit"] == {"unit": "w1", "damage_pct": 200}
    assert sim.match.mech.ramp_pct(sim, sim.units[TOWER], "w2") == 100


# -------------------------------------------------------------- free approach
def crowd(mechanics):
    sim = tiny_match(heroes={"west": ["anvil", "dart"], "east": ["anvil", "quill"]},
                     over=dict(quiet(), **({"mechanics": mechanics} if mechanics is not None else {})))[0]
    sim.kits["tower"]["abilities"]["attack"]["effects"][0]["amount"] = 0
    place(sim, "w1", (20, 3))
    place(sim, "w2", (19, 3))
    step(sim, 1)
    for uid in ("w1", "w2"):
        give(sim, uid, {"kind": "attack", "target": TOWER})
    step(sim, 40)
    return sim


def test_a_second_melee_attacker_walks_to_a_free_cell():
    assert not tower_hits(crowd({}), src="w2")                      # the defect of m0
    assert not tower_hits(crowd(None), src="w2")
    assert tower_hits(crowd(FREE), src="w2")


def test_an_unseen_enemy_on_the_cell_is_not_given_away():
    from mobabench.sim.abilities import _beside
    sim = game(FREE)
    place(sim, "w1", (19, 3))
    place(sim, "e1", (20, 3))
    sim.visible["west"].discard("e1")
    assert _beside(sim, sim.units["w1"], (21, 3)) == (20, 3)
    sim.visible["west"].add("e1")
    assert _beside(sim, sim.units["w1"], (21, 3)) != (20, 3)


# ----------------------------------------------------------- what agents see
def text_of(mechanics):
    return game(mechanics).static_for("w1")["rules_text"]


def test_each_rule_is_described_exactly_when_it_is_on():
    marks = {"Structure resistance": RESIST, "Tower damage": RAMP, "nearest to it and not occupied": FREE}
    for mark, own in marks.items():
        for mechanics in (None, {}, RESIST, RAMP, FREE, ALL):
            on = mechanics is not None and set(own) <= set(mechanics)
            assert (mark in text_of(mechanics)) == on
    text = text_of(ALL)
    for fact in ("20% of its damage", "within 6 cells", "50 percentage points", "at most 300%", "30 ticks"):
        assert fact in text
    changed = text_of({"structure_resistance": {"radius": 4.5, "damage_taken_pct": 35}})
    assert "35% of its damage" in changed and "within 4.5 cells" in changed


def test_the_added_text_states_rules_and_no_advice():
    added = " ".join(set(text_of(ALL).splitlines()) - set(text_of(None).splitlines())).lower()
    assert added
    for word in ("should", "push", "siege", "split", "rotat", "defend", "escort", "clear", "protect", "wave",
                 "dive", "wait", "avoid", "careful", "best", "try", "danger", "advantage", "strateg"):
        assert not re.search(r"\b%s" % word, added), word


def test_without_a_mechanic_nothing_new_is_shown():
    ob = json.dumps(game(None).observe("w1"))
    assert "damage_taken_pct" not in ob and "next_hit" not in ob


# ------------------------------------------------------------ whole matches
@pytest.mark.parametrize("west,east", [("pusher", "splitter"), ("rusher", "rusher")])
def test_m1_matches_replay_exactly_and_stay_mirrored(west, east):
    sc, rs = build_match("splitfork", version="m1", time_cap_ticks=1200)
    bots = {u["id"]: make_player(west if u["team"] == "west" else east)
            for u in sc["units"] if u["kind"] == "hero"}
    replay = json.loads(json.dumps(run_episode(sc, bots, ruleset=rs)))
    assert replay["errors"] == [] and replay["header"]["engine_version"] == "0.2.0"
    check = verify_replay(replay)
    assert check["ok"], check["mismatches"][:2]
    if west == east:
        assert replay["result"]["winner"] is None
        a, b = (replay["match_log"]["stats"][t] for t in ("west", "east"))
        assert a == b

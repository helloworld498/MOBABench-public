"""The tool that asks why matches end: its changes do what they say, and nothing else."""
from __future__ import annotations

from mobabench.eval import economy
from mobabench.eval.endings import Defended, change_match, trace
from mobabench.match import build_match
from mobabench.match.baselines import make_player
from mobabench.sim import Sim, make_ruleset


def job(**kw):
    return {"map": "splitfork", "rules": "m3", "west": "pusher", "east": "holder", "seed": 1, "skip": 10,
            "cap": 900, **kw}


def changed(*changes, map_name="splitfork"):
    scenario, ruleset = build_match(map_name, version="m3")
    rules, kits = ruleset["rules"], ruleset["kits"]
    change_match(changes, map_name)(scenario, kits)
    return Sim(scenario, make_ruleset(rules, kits))


def fell(sim, *ids):
    for i in ids:
        sim.units[i].hp = 0
        sim.units[i].alive = False
    return lambda uid: sim.match.vulnerable(sim, sim.units[uid])


def test_tracing_does_not_change_the_match():
    plain, traced = economy.play(job()), trace(job(changes=("none",)))
    assert (plain["tick"], plain["heroes"]) == (traced["tick"], traced["heroes"])


def test_hit_points_change_alone():
    was, towers, core = changed("none"), changed("tower_hp"), changed("core_hp")
    hp = lambda sim: (sim.units["wt_north_1"].hp, sim.units["w_core"].hp)
    assert hp(was) == (1400, 2400) and hp(towers) == (2100, 2400) and hp(core) == (1400, 4800)


def test_all_lanes_must_fall():
    was, new = changed("none"), changed("all_lanes")
    assert fell(was, "et_north_1")("e_core")
    assert not fell(new, "et_north_1")("e_core") and fell(new, "et_south_1")("e_core")


def test_base_towers_open_like_the_core_did_and_shield_it():
    for name, lane in (("splitfork", ["et_north_1"]), ("threereach", ["et_mid_1", "et_mid_2"])):
        sim = changed("base_towers", map_name=name)
        extra = ["et_base_1", "et_base_2"]
        assert not fell(sim)(extra[0])
        open_ = fell(sim, *lane)
        assert open_(extra[0]) and open_(extra[1]) and not open_("e_core")
        assert not fell(sim, extra[0])("e_core") and fell(sim, extra[1])("e_core")
        spawn = sim.units["w1"].m["spawn"]               # nobody is walled in
        for ln in sim.scenario["match"]["lanes"]:
            assert sim.grid.path(tuple(spawn), tuple(ln["path"][-1]), 0)


def test_a_level_field_gives_both_teams_the_same_income():
    result = trace(job(changes=("level_field",), cap=1500))
    heroes = result["heroes"]
    for a, b in (("w1", "e1"), ("w2", "e2"), ("w3", "e3")):
        assert abs(heroes[a]["at_end"][0] - heroes[b]["at_end"][0]) < 60
    assert result["trace"]["gold"][-1][1:] != [0, 0]


def test_a_defender_goes_home_only_when_an_open_structure_is_attacked():
    sim = changed("none")
    bot = Defended(make_player("pusher"))
    bot.reset(sim.static_for("w1"), "w1")
    bot.act(sim.observe("w1"))
    assert not bot.duty.called
    fell(sim, "wt_north_1")
    core, foe = sim.units["w_core"], sim.units["e1"]
    foe.pos = (core.pos[0] + 2, core.pos[1])
    sim.visible["west"] = set(sim.visible["west"]) | {"e1"}
    called = []
    for uid in ("w1", "w2", "w3"):
        bot = Defended(make_player("pusher"))
        bot.reset(sim.static_for(uid), uid)
        bot.act(sim.observe(uid))
        called.append(bot.duty.called)
    assert called.count(True) == 1                      # one attacker, one defender


def test_timeouts_are_kept_apart_from_natural_endings():
    rows = [{"tick": t, "reason": "core_destroyed"} for t in (1000, 2000, 3000)] + [{"tick": 6000, "reason": "max_ticks"}]
    d = economy.durations(rows)
    assert (d["matches"], d["timeouts"], d["finished"]["n"], d["finished"]["max"], d["all"]["max"]) == (4, 1, 3, 300, 600)

"""Cooldowns, windups, stuns, deaths and the data-driven effects resolve on the intended tick."""
from mobabench.sim import Sim, load_ruleset

from simkit import (check_invariants, events, give, make_sim, open_map, order, run, scenario,
                    unit)


def test_equal_lethal_attacks_trade_on_the_same_tick():
    sim = make_sim([unit("w1", "west", "glass", (4, 4)), unit("e1", "east", "glass", (5, 4))])
    give(sim, "w1", order("attack", target="e1"))
    give(sim, "e1", order("attack", target="w1"))
    sim.step_tick()
    deaths = events(sim, "death")
    assert sorted((e["tick"], e["unit"]) for e in deaths) == [(0, "e1"), (0, "w1")]
    assert not sim.units["w1"].alive and not sim.units["e1"].alive
    assert sim.done and sim.result == {"winner": None, "reason": "mutual_elimination", "tick": 1}


def test_basic_attack_repeats_exactly_on_cooldown():
    sim = make_sim([unit("w1", "west", "grunt", (4, 4)), unit("e1", "east", "grunt", (5, 4))])
    give(sim, "w1", order("attack", target="e1"))
    run(sim, 35)
    assert [e["tick"] for e in events(sim, "attack_hit", src="w1")] == [0, 10, 20, 30]
    assert sim.units["e1"].hp == 600
    obs = sim.observe("w1")
    assert obs["you"]["cd"]["attack"] == 5 and obs["available"]["attack"] is False


def test_windup_delays_the_hit_and_spends_the_cooldown_at_start():
    sim = make_sim([unit("w1", "west", "slowpoke", (4, 4)), unit("e1", "east", "grunt", (5, 4))])
    give(sim, "w1", order("attack", target="e1"))
    sim.step_tick()
    assert sim.units["w1"].windup == {"ability": "attack", "target": "e1", "start": 0, "done": 3}
    assert sim.units["w1"].ready["attack"] == 10
    assert sim.observe("w1")["you"]["action"] == {"ability": "attack", "target": "e1",
                                                  "windup_left": 2}
    run(sim, 13)
    assert [e["tick"] for e in events(sim, "cast", src="w1")] == [0, 10]
    assert [e["tick"] for e in events(sim, "attack_hit", src="w1")] == [3, 13]


def test_stun_interrupts_an_unfinished_windup_and_blocks_until_it_ends():
    sim2 = make_sim([unit("w1", "west", "slowpoke", (4, 4)),
                     unit("e1", "east", "stunner", (5, 4))])
    give(sim2, "w1", order("attack", target="e1"))
    sim2.step_tick()                                   # windup started at tick 0, lands at 3
    give(sim2, "e1", order("cast", ability="zap", target="w1"))
    sim2.step_tick()                                   # stun lands at tick 1
    assert [(e["tick"], e["unit"], e["cause"]) for e in events(sim2, "interrupt")] == \
        [(1, "w1", "stun")]
    assert sim2.units["w1"].windup is None and sim2.units["w1"].stun_until == 13
    assert sim2.observe("w1")["you"]["stun"] == 11
    run(sim2, 20)
    # no hit from the cancelled windup; the cooldown (spent at tick 0) and the stun both
    # end by tick 13, so the next attack starts at 13 and lands at 16
    assert [e["tick"] for e in events(sim2, "attack_hit", src="w1")] == [16]
    assert [e["tick"] for e in events(sim2, "cast", src="w1")] == [0, 13]


def test_simultaneous_stuns_both_land():
    sim = make_sim([unit("w1", "west", "stunner", (4, 4)), unit("e1", "east", "stunner", (6, 4))])
    give(sim, "w1", order("cast", ability="zap", target="e1"))
    give(sim, "e1", order("cast", ability="zap", target="w1"))
    sim.step_tick()
    assert sorted(e["dst"] for e in events(sim, "stun")) == ["e1", "w1"]
    assert sim.units["w1"].stun_until == 12 and sim.units["e1"].stun_until == 12


def test_cast_on_cooldown_is_rejected_and_unit_holds():
    sim = make_sim([unit("w1", "west", "stunner", (4, 4), cooldowns={"zap": 7}),
                    unit("e1", "east", "grunt", (6, 4))])
    fb = give(sim, "w1", order("cast", ability="zap", target="e1"))
    assert fb[0]["status"] == "rejected" and fb[0]["reason"] == "on_cooldown"
    run(sim, 7)
    assert sim.observe("w1")["available"]["zap"] is True
    fb = give(sim, "w1", order("cast", ability="zap", target="e1"))
    assert fb[0]["status"] == "accepted"
    sim.step_tick()
    assert [e["tick"] for e in events(sim, "stun")] == [7]


def test_heal_shield_and_cleanse():
    sim = make_sim([unit("w1", "west", "priest", (3, 4)), unit("w2", "west", "grunt", (5, 4), hp=500),
                    unit("e1", "east", "stunner", (6, 4))])
    give(sim, "w1", order("cast", ability="heal", target="w2"))
    sim.step_tick()
    assert sim.units["w2"].hp == 720
    assert events(sim, "heal")[0] == {"tick": 0, "type": "heal", "src": "w1", "dst": "w2",
                                      "ability": "heal", "amount": 220, "hp": 720}
    give(sim, "e1", order("cast", ability="zap", target="w2"))
    sim.step_tick()
    assert sim.units["w2"].stun_until == 13
    give(sim, "w1", order("cast", ability="ward_ally", target="w2"))
    give(sim, "e1", order("attack", target="w2"))
    sim.step_tick()                                    # tick 2: cleanse + shield, then the hit
    w2 = sim.units["w2"]
    assert w2.stun_until <= 3 and w2.hp == 720 and w2.shield == 130
    hit = events(sim, "attack_hit", dst="w2")[0]
    assert hit["absorbed"] == 50 and hit["hp"] == 720
    run(sim, 25)
    assert sim.observe("w2")["you"]["shield"] == 0     # expired after 25 ticks
    assert sim.units["w2"].hp == 720                   # hits at 12 and 22 went into the shield
    run(sim, 6)
    assert sim.units["w2"].hp == 670                   # hit at 32: no shield left


def test_heal_caps_at_max_hp_and_does_not_revive():
    sim = make_sim([unit("w1", "west", "priest", (3, 4)), unit("w2", "west", "glass", (5, 4)),
                    unit("e1", "east", "grunt", (6, 4))])
    give(sim, "w1", order("cast", ability="heal", target="w2"))
    give(sim, "e1", order("attack", target="w2"))
    sim.step_tick()
    assert not sim.units["w2"].alive and events(sim, "heal") == []


def test_dash_moves_in_a_line_and_stops_before_walls_and_units():
    rows = open_map(16, 9, walls=[(9, 4)])
    sim = make_sim([unit("w1", "west", "jumper", (3, 4)), unit("w2", "west", "jumper", (3, 6)),
                    unit("e1", "east", "grunt", (6, 6)), unit("w3", "west", "jumper", (7, 2))],
                   rows=rows)
    give(sim, "w1", order("cast", ability="leap", target=[12, 4]))   # far: clamped to range 4
    give(sim, "w2", order("cast", ability="leap", target=[7, 6]))    # e1 in the way
    give(sim, "w3", order("cast", ability="leap", target=[11, 6]))   # diagonal into the wall
    sim.step_tick()
    assert sim.units["w1"].pos == (7, 4)
    assert sim.units["w2"].pos == (5, 6)
    assert sim.units["w3"].pos == (8, 3)
    ev = events(sim, "cast", src="w1")[0]
    assert ev["from"] == [3, 4] and ev["to"] == [7, 4] and ev["target"] == [12, 4]
    assert sim.units["w1"].ready["leap"] == 60
    check_invariants(sim)


def test_two_dashes_to_one_cell_both_stop_short():
    sim = make_sim([unit("w1", "west", "jumper", (3, 4)), unit("e1", "east", "jumper", (9, 4))])
    give(sim, "w1", order("cast", ability="leap", target=[6, 4]))
    give(sim, "e1", order("cast", ability="leap", target=[6, 4]))
    sim.step_tick()
    assert sim.units["w1"].pos == (5, 4) and sim.units["e1"].pos == (7, 4)


def test_a_hit_resolving_on_the_dash_tick_still_lands():
    sim = make_sim([unit("w1", "west", "jumper", (3, 4)), unit("e1", "east", "grunt", (4, 4))])
    give(sim, "w1", order("cast", ability="leap", target=[1, 4]))
    give(sim, "e1", order("attack", target="w1"))
    sim.step_tick()
    assert sim.units["w1"].pos == (1, 4) and sim.units["w1"].hp == 900


def test_parry_negates_targeted_hits_and_stuns_the_attacker():
    sim = make_sim([unit("w1", "west", "fencer", (4, 4)), unit("e1", "east", "grunt", (5, 4))])
    give(sim, "w1", order("cast", ability="riposte"))
    give(sim, "e1", order("attack", target="w1"))
    sim.step_tick()
    assert sim.units["w1"].hp == 1000
    assert sim.units["e1"].stun_until == 6
    assert [e["cause"] for e in events(sim, "stun", dst="e1")] == ["parry"]
    run(sim, 20)                                       # parry lasts ticks 0..7
    assert [e["tick"] for e in events(sim, "attack_hit", dst="w1")] == [10, 20]


def test_damage_field_detonates_after_its_delay_and_slow_field_slows():
    sim = make_sim([unit("w1", "west", "mage", (3, 4)), unit("e1", "east", "grunt", (8, 4)),
                    unit("e2", "east", "grunt", (8, 6))], rows=open_map(20, 9))
    give(sim, "w1", order("cast", ability="bomb", target=[8, 4]))
    sim.step_tick()
    frame = sim.spectator_frame()
    assert frame["fields"] == [{"id": "f1", "team": "west", "kind": "damage", "ability": "bomb",
                                "center": [8, 4], "radius": 1.5, "armed_in": 11,
                                "ticks_left": 12}]
    run(sim, 11)
    assert sim.units["e1"].hp == 1000
    sim.step_tick()                                    # tick 12
    hit = events(sim, "attack_hit", dst="e1")[0]
    assert hit["tick"] == 12 and hit["amount"] == 260 and hit["field"] == "f1"
    assert sim.units["e2"].hp == 1000                  # 2 cells away: outside radius 1.5
    sim.step_tick()
    assert sim.spectator_frame()["fields"] == []

    sim = make_sim([unit("w1", "west", "mage", (3, 4)), unit("e1", "east", "grunt", (8, 4))],
                   rows=open_map(24, 9))
    give(sim, "w1", order("cast", ability="mud", target=[8, 4]))
    give(sim, "e1", order("move", path=[[18, 4]]))
    run(sim, 40)
    # speed 250 -> 125 while inside radius 2 (cells x=8..10), full speed afterwards
    assert sim.units["e1"].pos == (8 + 3 + 4, 4)       # 3 cells in 24 ticks, then 4 in 16
    assert sim.units["w1"].ready["mud"] == 90


def test_unimplemented_effect_is_rejected_not_crashed():
    sim = make_sim([unit("w1", "west", "mage", (3, 4)), unit("e1", "east", "grunt", (8, 4))])
    fb = give(sim, "w1", order("cast", ability="warp", target=[5, 4]))
    assert fb[0]["status"] == "rejected" and fb[0]["reason"] == "not_implemented"
    sim.step_tick()
    assert sim.units["w1"].pos == (3, 4)


def test_live_kits_load_and_every_ability_is_castable_or_flagged():
    rs = load_ruleset()
    assert set(rs["kits"]) == {"anvil", "dart", "quill", "loom", "mend", "rasp"}
    sc = scenario([unit("w%d" % i, "west", k, (2 + i, 3)) for i, k in enumerate(sorted(rs["kits"]))]
                  + [unit("e1", "east", "anvil", (8, 6))], rows=open_map(16, 10))
    sim = Sim(sc, rs)
    for u in sim.units.values():
        for ab in sim.kits[u.kit]["abilities"].values():
            assert ab["implemented"], (u.kit, ab["id"])
    assert sim.kits["anvil"]["abilities"]["bash"]["r2"] == 6
    assert sim.kits["dart"]["abilities"]["attack"]["r2"] == 3
    assert len(rs["hash"]) == 64

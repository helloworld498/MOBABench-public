"""Beacon contests and win conditions resolve on the intended tick."""
from mobabench.sim import make_ruleset

from simkit import TEST_KITS, events, give, make_sim, open_map, order, run, unit

BEACON = {"id": "beacon", "type": "beacon", "cells": [[6, 4], [7, 4]], "owner": "east",
          "capture_ticks": 10}
WIN = {"type": "beacon_owner_at_deadline", "objective": "beacon"}


def beacon_sim(units, max_ticks=60, **ob):
    return make_sim(units, rows=open_map(16, 9), objectives=[dict(BEACON, **ob)], win=WIN,
                    max_ticks=max_ticks)


def progress(sim):
    ob = sim.observe(next(iter(sim.units)))["objectives"][0]
    return ob["owner"], ob["progress"]["west"], ob["progress"]["east"]


def test_drain_neutralise_build_capture_on_exact_ticks():
    sim = beacon_sim([unit("w1", "west", "grunt", (5, 4)), unit("e1", "east", "grunt", (13, 7))])
    assert progress(sim) == ("east", 0, 10)
    give(sim, "w1", order("move", path=[[6, 4]]))
    run(sim, 3)
    assert sim.units["w1"].pos == (5, 4) and progress(sim) == ("east", 0, 7)   # empty: decays 1/tick
    sim.step_tick()                                   # tick 3: w1 steps on; drain 2
    assert sim.units["w1"].pos == (6, 4) and progress(sim) == ("east", 0, 5)
    run(sim, 2)
    assert progress(sim) == ("east", 0, 1)            # still owned while any progress is left
    sim.step_tick()                                   # tick 6: drained to 0 -> unowned
    assert progress(sim) == (None, 0, 0)
    sim.step_tick()                                   # tick 7: building starts only now
    assert progress(sim) == (None, 1, 0)
    run(sim, 8)
    assert progress(sim) == (None, 9, 0)
    sim.step_tick()                                   # tick 16: tenth build tick -> captured
    assert progress(sim) == ("west", 10, 0)
    assert [(e["tick"], e["owner"]) for e in events(sim, "objective_owner")] == \
        [(6, None), (16, "west")]
    sim.step_tick()
    states = [(e["tick"], e["state"]) for e in events(sim, "objective_progress")]
    assert states == [(0, "decaying"), (3, "draining"), (7, "building"), (17, "held")]
    # both teams are told (objective state is public)
    assert [e["type"] for e in sim.observe("e1")["events"] if e["type"] == "objective_progress"]


def test_unowned_beacon_at_deadline_is_a_draw():
    # deadline falls after neutralisation (tick 6) but before capture (tick 16)
    sim = beacon_sim([unit("w1", "west", "grunt", (5, 4)), unit("e1", "east", "grunt", (13, 7))],
                     max_ticks=12)
    give(sim, "w1", order("move", path=[[6, 4]]))
    run(sim, 12)
    assert sim.result == {"winner": None, "reason": "no_owner_at_deadline", "tick": 12}


def test_owner_progress_decay_never_changes_the_owner_by_itself():
    sim = beacon_sim([unit("w1", "west", "grunt", (2, 2)), unit("e1", "east", "grunt", (13, 7))])
    run(sim, 20)
    assert progress(sim) == ("east", 0, 0)            # decayed to 0, still the owner
    assert events(sim, "objective_owner") == []
    give(sim, "w1", order("move", path=[[6, 4]]))
    while sim.units["w1"].pos != (6, 4):
        sim.step_tick()
    # first tick an enemy stands on it alone: unowned, and that tick already builds
    assert progress(sim) == (None, 1, 0)
    # with owner_decays off, an absent owner keeps its full buffer
    rs = make_ruleset({"beacon": {"owner_decays": False}}, TEST_KITS)
    sim = make_sim([unit("w1", "west", "grunt", (2, 2)), unit("e1", "east", "grunt", (13, 7))],
                   ruleset=rs, rows=open_map(16, 9), objectives=[dict(BEACON)], win=WIN)
    run(sim, 20)
    assert progress(sim) == ("east", 0, 10)


def test_contested_beacon_is_frozen_and_death_ends_the_contest():
    sim = beacon_sim([unit("w1", "west", "grunt", (6, 4)), unit("e1", "east", "glass", (7, 4))],
                     owner=None)
    run(sim, 5)
    assert progress(sim) == (None, 0, 0)              # both present: nothing moves
    give(sim, "w1", order("attack", target="e1"))
    sim.step_tick()                                   # tick 5: e1 dies; west alone from now
    assert not sim.units["e1"].alive and progress(sim) == (None, 1, 0)
    run(sim, 9)
    assert progress(sim) == ("west", 10, 0)
    assert not sim.done                               # elimination does not end a beacon scenario


def test_owner_at_deadline_wins_and_no_owner_is_a_draw():
    sim = beacon_sim([unit("w1", "west", "grunt", (2, 2)), unit("e1", "east", "grunt", (13, 7))],
                     max_ticks=30)
    run(sim, 40)
    assert sim.done and sim.tick == 30
    assert sim.result == {"winner": "east", "reason": "beacon_owner_at_deadline", "tick": 30}
    end = events(sim, "end")
    assert end == [{"tick": 30, "type": "end", "winner": "east",
                    "reason": "beacon_owner_at_deadline"}]
    sim = beacon_sim([unit("w1", "west", "grunt", (2, 2)), unit("e1", "east", "grunt", (13, 7))],
                     max_ticks=20, owner=None)
    run(sim, 25)
    assert sim.result == {"winner": None, "reason": "no_owner_at_deadline", "tick": 20}
    sim.step_tick()                                   # stepping a finished sim is a no-op
    assert sim.tick == 20
    assert sim.submit("w1", {"orders": []})[0]["reason"] == "episode_over"


def test_eliminate_rule_and_draw_at_max_ticks():
    sim = make_sim([unit("w1", "west", "grunt", (4, 4)), unit("e1", "east", "glass", (5, 4))])
    give(sim, "w1", order("attack", target="e1"))
    sim.step_tick()
    assert sim.result == {"winner": "west", "reason": "eliminated", "tick": 1}
    sim = make_sim([unit("w1", "west", "grunt", (4, 4)), unit("e1", "east", "grunt", (9, 4))],
                   max_ticks=15)
    run(sim, 20)
    assert sim.result == {"winner": None, "reason": "max_ticks", "tick": 15}

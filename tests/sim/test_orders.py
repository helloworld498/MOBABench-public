"""Order interface: timed orders, persistence, rejections, messages, movement rules."""
from simkit import check_invariants, events, give, make_sim, open_map, order, run, unit


def two(interval=10, **kw):
    return make_sim([unit("w1", "west", "grunt", (3, 4)), unit("w2", "west", "grunt", (3, 6)),
                     unit("e1", "east", "grunt", (12, 4))], interval=interval, **kw)


def test_move_follows_waypoints_then_holds_and_persists_across_windows():
    sim = two()
    fb = give(sim, "w1", order("move", path=[[3, 2], [6, 2]]))
    assert fb == [{"tick": 0, "status": "accepted",
                   "order": {"at": 0, "kind": "move", "path": [[3, 2], [6, 2]]}}]
    sim.advance_window()
    assert sim.tick == 10
    assert sim.units["w1"].pos == (3, 2)                  # 2 cells in 8 ticks at 250 mc
    assert sim.observe("w1")["you"]["order"] == {"kind": "move", "path": [[6, 2]]}
    assert sim.observe("w1")["feedback"] == fb
    sim.advance_window()                                  # no new orders: keeps going
    sim.advance_window()
    assert sim.units["w1"].pos == (6, 2)
    assert sim.observe("w1")["you"]["order"] == {"kind": "hold"}
    assert sim.observe("w1")["feedback"] == []


def test_preview_path_matches_what_the_executor_does():
    sim = two()
    pv = sim.preview_path("w1", [[3, 2], [6, 2]])
    assert pv == {"ok": True, "cells": [[3, 3], [3, 2], [4, 2], [5, 2], [6, 2]], "ticks": 20,
                  "reason": None}
    give(sim, "w1", order("move", path=[[3, 2], [6, 2]]))
    run(sim, 19)
    assert sim.units["w1"].pos == (5, 2)
    sim.step_tick()
    assert sim.units["w1"].pos == (6, 2)
    assert sim.preview_path("w1", [[0, 0]])["reason"] == "unreachable"
    assert sim.preview_path("w1", [[99, 0]])["reason"] == "out_of_bounds"
    assert sim.preview_path("nobody", [[1, 1]])["reason"] == "unknown_unit"


def test_timed_orders_are_delivered_at_their_offsets():
    sim = two()
    fb = give(sim, "w1", order("move", path=[[5, 4]]), order("hold", at=4),
              order("move", at=8, path=[[3, 4]]))
    assert [f["status"] for f in fb] == ["accepted", "queued", "queued"]
    sim.advance_window()
    acc = [(e["tick"], e["order"]["kind"]) for e in events(sim, "order_accepted", unit="w1")]
    assert acc == [(0, "move"), (4, "hold"), (8, "move")]
    assert sim.units["w1"].pos == (4, 4)                  # one step at tick 3, then held
    assert [f["tick"] for f in sim.observe("w1")["feedback"]] == [0, 4, 8]


def test_invalid_orders_hold_with_machine_reasons():
    sim = two()
    cases = [
        ({"orders": [{"at": 0, "kind": "fly"}]}, "bad_syntax"),
        ({"orders": [{"at": 0, "kind": "move", "path": []}]}, "bad_syntax"),
        ({"orders": [{"at": 0, "kind": "move", "path": [[0, 0]]}]}, "unreachable"),
        ({"orders": [{"at": 0, "kind": "move", "path": [[40, 4]]}]}, "out_of_bounds"),
        ({"orders": [{"at": 0, "kind": "move", "path": [[4, 4]] * 9}]}, "too_many_waypoints"),
        ({"orders": [{"at": 0, "kind": "attack", "target": "zz"}]}, "unknown_target"),
        ({"orders": [{"at": 0, "kind": "attack", "target": "w2"}]}, "bad_target"),
        ({"orders": [{"at": 0, "kind": "cast", "ability": "nope", "target": "e1"}]},
         "unknown_ability"),
        ({"orders": [{"at": 0, "kind": "hold"}] * 4}, "too_many_orders"),
        ({"orders": [{"at": 3, "kind": "hold"}, {"at": 3, "kind": "hold"}]}, "bad_at"),
        ({"orders": [{"at": 10, "kind": "hold"}]}, "bad_at"),
        ({"orders": "attack e1"}, "bad_syntax"),
        ("attack e1", "bad_syntax"),
    ]
    for action, reason in cases:
        sim = two()
        give(sim, "w1", order("move", path=[[8, 4]]))
        sim.advance_window()
        moved = sim.units["w1"].pos
        fb = sim.submit("w1", action)
        assert fb[0]["status"] == "rejected" and fb[0]["reason"] == reason, (action, fb)
        sim.advance_window()
        assert sim.units["w1"].pos == moved, action        # the unit held
        assert sim.observe("w1")["you"]["order"] == {"kind": "hold"}
        rec = sim.replay()["windows"][-1]
        assert [r["reason"] for r in rec["rejected"]] == [reason]
        assert rec["issued"]["w1"] == action
        assert [e["reason"] for e in events(sim, "order_rejected")] == [reason]
    assert sim.submit("ghost", {"orders": []}) == [
        {"tick": 20, "status": "rejected", "reason": "unknown_unit"}]


def test_target_not_visible_and_empty_action_keep_going():
    sim = two()
    assert sim.observe("w1")["enemies_visible"] == []      # 9 cells apart, sight 8
    fb = give(sim, "w1", order("attack", target="e1"))
    assert fb[0]["reason"] == "target_not_visible"
    give(sim, "w2", order("move", path=[[9, 6]]))
    sim.advance_window()
    assert sim.submit("w2", {"orders": []}) == []          # nothing new: carry on
    sim.advance_window()
    assert sim.units["w2"].pos == (8, 6)


def test_identical_order_is_a_no_op_and_a_new_order_cancels_a_windup():
    sim = make_sim([unit("w1", "west", "slowpoke", (4, 4)), unit("e1", "east", "grunt", (5, 4))])
    give(sim, "w1", order("attack", target="e1"))
    sim.step_tick()
    give(sim, "w1", order("attack", target="e1"))          # same order again
    sim.step_tick()
    assert sim.units["w1"].windup is not None
    assert events(sim, "interrupt") == []
    give(sim, "w1", order("move", path=[[2, 4]]))          # different order
    sim.step_tick()
    assert sim.units["w1"].windup is None
    assert [(e["cause"], e["tick"]) for e in events(sim, "interrupt")] == [("order", 2)]
    run(sim, 6)
    assert events(sim, "attack_hit") == []                 # the hit never happened
    assert sim.units["w1"].ready["attack"] == 10           # but the cooldown was spent


def test_messages_arrive_at_the_next_boundary_for_allies_only():
    sim = two()
    give(sim, "w1", message="Wait for my signal.")
    assert sim.observe("w2")["messages"] == []
    sim.advance_window()
    assert sim.observe("w2")["messages"] == [
        {"tick": 0, "from": "w1", "text": "Wait for my signal."}]
    assert sim.observe("w1")["messages"] == []
    assert sim.observe("e1")["messages"] == []
    assert all(e["type"] != "message" for e in sim.observe("e1")["events"])
    sim.advance_window()
    assert sim.observe("w2")["messages"] == []
    fb = give(sim, "w1", message="x" * 500)
    assert fb == [{"tick": 20, "status": "note", "reason": "message_truncated"}]
    sim.advance_window()
    assert len(sim.observe("w2")["messages"][0]["text"]) == sim.rules["message_max_chars"]


def test_contention_tie_blocks_both_and_larger_budget_wins():
    sim = make_sim([unit("w1", "west", "grunt", (3, 4)), unit("e1", "east", "grunt", (5, 4))])
    give(sim, "w1", order("move", path=[[4, 4]]))
    give(sim, "e1", order("move", path=[[4, 4]]))
    run(sim, 12)
    assert sim.units["w1"].pos == (3, 4) and sim.units["e1"].pos == (5, 4)   # exact tie
    sim = make_sim([unit("w1", "west", "grunt", (3, 4)), unit("e1", "east", "jumper", (5, 4))])
    give(sim, "w1", order("move", path=[[4, 4]]))
    give(sim, "e1", order("move", path=[[4, 4]]))
    run(sim, 6)
    assert sim.units["e1"].pos == (4, 4) and sim.units["w1"].pos == (3, 4)
    check_invariants(sim)


FAR = unit("e1", "east", "grunt", (13, 9))


def test_no_swaps_but_following_is_allowed_and_blocked_waypoint_is_skipped():
    sim = make_sim([unit("w1", "west", "grunt", (3, 4)), unit("w2", "west", "grunt", (4, 4)), FAR])
    give(sim, "w1", order("move", path=[[4, 4]]))
    give(sim, "w2", order("move", path=[[3, 4]]))
    run(sim, 8)
    assert sim.units["w1"].pos == (3, 4) and sim.units["w2"].pos == (4, 4)
    sim = make_sim([unit("w1", "west", "grunt", (3, 4)), unit("w2", "west", "grunt", (4, 4)), FAR])
    give(sim, "w1", order("move", path=[[6, 4]]))
    give(sim, "w2", order("move", path=[[7, 4]]))
    run(sim, 4)
    assert sim.units["w1"].pos == (4, 4) and sim.units["w2"].pos == (5, 4)   # same tick
    # a waypoint occupied by a holding ally is given up after the re-plan delay
    sim = make_sim([unit("w1", "west", "grunt", (3, 4)), unit("w2", "west", "grunt", (5, 4)), FAR])
    give(sim, "w1", order("move", path=[[5, 4], [5, 6]]))
    run(sim, 40)
    assert sim.units["w1"].pos == (5, 6)
    check_invariants(sim)


def test_blocked_unit_replans_around_visible_units():
    rows = open_map(12, 7, walls=[(5, 1), (5, 2), (5, 4), (5, 5)])   # door at (5, 3)
    sim = make_sim([unit("w1", "west", "grunt", (2, 3)), unit("w2", "west", "grunt", (5, 3)),
                    unit("e1", "east", "grunt", (10, 5))],
                   rows=rows)
    give(sim, "w1", order("move", path=[[8, 3]]))
    run(sim, 40)
    assert sim.units["w1"].pos == (4, 3)                   # door is held: no way round
    assert sim.observe("w1")["you"]["order"]["kind"] == "move"
    rows = open_map(12, 7)
    sim = make_sim([unit("w1", "west", "grunt", (2, 3)), unit("w2", "west", "grunt", (5, 3)),
                    unit("e1", "east", "grunt", (10, 5))],
                   rows=rows)
    give(sim, "w1", order("move", path=[[8, 3]]))
    run(sim, 40)
    assert sim.units["w1"].pos == (8, 3)                   # walks round the standing ally
    check_invariants(sim)


def test_submit_is_only_legal_at_a_boundary_and_resubmit_replaces():
    sim = two()
    give(sim, "w1", order("move", path=[[8, 4]]))
    give(sim, "w1", order("move", path=[[3, 2]]))
    sim.step_tick()
    try:
        give(sim, "w1", order("hold"))
    except RuntimeError:
        pass
    else:
        raise AssertionError("mid-window submit must raise")
    sim.advance_window()
    assert sim.tick == 10 and sim.units["w1"].pos == (3, 2)
    assert sim.replay()["windows"][0]["issued"]["w1"]["orders"][0]["path"] == [[3, 2]]

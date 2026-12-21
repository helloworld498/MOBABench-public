"""Replays, controller-order independence, human/bot equivalence, payload shapes."""
import copy
import json

from mobabench.sim import Sim, frames_from_replay, run_episode, verify_replay
from mobabench.sim.demo import AttackNearestVisible, HoldController, WalkToBeacon

from simkit import Script, load_fixture, walk_json


def demo_controllers(scenario):
    return {s["id"]: (AttackNearestVisible() if s["team"] == "west" else WalkToBeacon())
            for s in scenario["units"]}


def test_replay_reproduces_hashes_and_outcome_and_detects_tampering():
    sc = load_fixture("scenario.json")
    replay = run_episode(sc, demo_controllers(sc), seed=7, labels={"w1": "seat"},
                         extra={"run": "r-1"})
    replay = json.loads(json.dumps(replay))               # replays are plain JSON
    assert replay["complete"] and replay["result"]["tick"] == 400
    assert len(replay["windows"]) == 40
    head = replay["header"]
    assert head["scenario"]["meta"] == sc["meta"] and head["seed"] == 7
    assert head["controllers"]["w1"] == "seat" and head["controllers"]["e1"] == "walk_to_beacon"
    assert head["extra"] == {"run": "r-1"} and len(head["ruleset_hash"]) == 64
    for rec in replay["windows"]:
        assert set(rec) >= {"tick", "issued", "accepted", "rejected", "messages", "hash"}
    check = verify_replay(replay)
    assert check["ok"] and check["windows_checked"] == 40 and check["result_match"]

    bad = copy.deepcopy(replay)
    first = next(a for rec in bad["windows"] for a in rec["accepted"]
                 if a["order"]["kind"] == "attack")
    first["order"] = {"kind": "hold"}
    assert not verify_replay(bad)["ok"]
    bad = copy.deepcopy(replay)
    bad["result"]["winner"] = "east"
    assert not verify_replay(bad)["ok"]
    bad = copy.deepcopy(replay)
    bad["header"]["ruleset"]["kits"]["dart"]["hp"] = 801
    assert not verify_replay(bad)["ok"]


def test_rejected_orders_replay_as_forced_holds():
    sc = load_fixture("scenario.json")
    table = {0: {"orders": [{"at": 0, "kind": "move", "path": [[8, 11]]}]},
             10: {"orders": [{"at": 2, "kind": "attack", "target": "e2"}]},   # not visible
             20: {"orders": [{"at": 0, "kind": "cast", "ability": "dash", "target": [9, 11]},
                             {"at": 1, "kind": "cast", "ability": "dash", "target": [3, 3]}]}}
    replay = run_episode(sc, {"w1": Script(table)})
    rejected = [(rec["tick"], r["at"], r["reason"]) for rec in replay["windows"]
                for r in rec["rejected"]]
    assert rejected == [(10, 2, "target_not_visible"), (20, 1, "on_cooldown")]
    assert verify_replay(replay)["ok"]
    frames = frames_from_replay(replay, "west")
    kinds = [e["type"] for f in frames for e in f["events"] if e["type"].startswith("order_")]
    assert kinds.count("order_rejected") == 2


def test_reversing_controller_call_order_changes_nothing():
    sc = load_fixture("scenario.json")
    ids = [s["id"] for s in sc["units"]]
    def play(order):
        ctrl = {uid: AttackNearestVisible() for uid in order}
        return run_episode(sc, ctrl)
    a = play(ids)
    b = play(list(reversed(ids)))
    assert [w["hash"] for w in a["windows"]] == [w["hash"] for w in b["windows"]]
    assert a["result"] == b["result"] and a["final_hash"] == b["final_hash"]


def test_human_json_path_and_bot_controller_give_identical_results():
    sc = load_fixture("scenario.json")
    table = {0: {"orders": [{"at": 0, "kind": "move", "path": [(6, 3), (19, 3), (19, 9)]}],
                 "message": "Going round."},
             130: {"orders": [{"at": 0, "kind": "cast", "ability": "dash", "target": (18, 11)},
                              {"at": 1, "kind": "cast", "ability": "strike", "target": "e2"},
                              {"at": 2, "kind": "attack", "target": "e2"}]}}
    others = lambda: {uid: AttackNearestVisible() for uid in ("w2", "w3", "e1", "e2", "e3")}

    bot = dict(others(), w1=Script(table))
    replay_bot = run_episode(sc, bot)

    sim = Sim(sc)
    ctrl = others()
    for uid, c in ctrl.items():
        c.reset(sim.static_for(uid), uid)
    while not sim.done:
        actions = {uid: c.act(sim.observe(uid)) for uid, c in ctrl.items()
                   if sim.units[uid].alive}
        body = json.dumps(table.get(sim.tick, {"orders": []}))     # as posted over HTTP
        if sim.units["w1"].alive:
            sim.submit("w1", json.loads(body))
        for uid, action in actions.items():
            sim.submit(uid, action)
        sim.advance_window()
    replay_human = sim.replay()

    assert [w["hash"] for w in replay_human["windows"]] == \
        [w["hash"] for w in replay_bot["windows"]]
    assert replay_human["result"] == replay_bot["result"]
    assert replay_human["windows"][0]["issued"]["w1"] == replay_bot["windows"][0]["issued"]["w1"]
    assert verify_replay(replay_human)["ok"] and verify_replay(replay_bot)["ok"]


def test_frames_from_replay_and_on_tick_agree():
    sc = load_fixture("scenario.json")
    live = []
    replay = run_episode(sc, demo_controllers(sc),
                         on_tick=lambda s: live.append(s.team_frame("west")))
    frames = frames_from_replay(replay, "west")
    assert len(frames) == replay["final_tick"] + 1
    assert frames[1:] == live
    spec = frames_from_replay(replay)
    assert [f["tick"] for f in spec] == list(range(401))
    assert set(spec[0]["vision"]) == {"west", "east"} and set(frames[0]["vision"]) == {"west"}
    assert all(len(f["units"]) == 6 for f in spec)
    assert spec[-1]["events"][-1]["type"] == "end"
    # team frames never contain an enemy the team does not see
    for f in frames:
        for u in f["units"]:
            assert u["team"] == "west" or u["seen_by"] == ["west"]


def _keys(d):
    return set(d.keys())


def test_payload_shapes_match_the_contract_fixtures():
    sc = load_fixture("scenario.json")
    fx_obs, fx_static, fx_frame = (load_fixture(n) for n in
                                   ("observation.json", "static.json", "frame.json"))
    fx_events = load_fixture("events.json")
    sim = Sim(sc)
    static = sim.static_for("w1")
    assert _keys(static) >= _keys(fx_static)
    for k in ("your_unit", "your_team", "map", "rosters", "objective_text",
              "opening_assignments", "decision_interval_ticks", "max_orders_per_window",
              "message_max_chars"):
        assert static[k] == fx_static[k], k
    assert set(static["kits"]) == {"dart", "anvil", "quill"}
    assert isinstance(static["rules_text"], str) and len(static["rules_text"]) > 1500
    assert _keys(static["order_syntax"]) >= {"move", "attack", "cast_unit", "cast_ground", "hold"}

    ctrl = {uid: AttackNearestVisible() for uid in sim.unit_ids()}
    for uid, c in ctrl.items():
        c.reset(sim.static_for(uid), uid)
    seen_event_types = {}
    while not sim.done:
        for uid, c in ctrl.items():
            if sim.units[uid].alive:
                sim.submit(uid, c.act(sim.observe(uid)))
        sim.advance_window()
        if sim.tick == 60:
            seat = next(u for u in sim.unit_ids("west") if sim.units[u].alive)
            obs = sim.observe(seat)
            frame = sim.spectator_frame()
            tframe = sim.team_frame("west")
    for ev, _, _ in sim.events:
        seen_event_types.setdefault(ev["type"], ev)

    assert _keys(obs) == _keys(fx_obs)
    assert _keys(obs["you"]) == _keys(fx_obs["you"])
    assert _keys(obs["allies"][0]) == _keys(fx_obs["allies"][0])
    assert _keys(obs["enemies_visible"][0]) == _keys(fx_obs["enemies_visible"][0])
    assert _keys(obs["objectives"][0]) == _keys(fx_obs["objectives"][0])
    assert _keys(obs["structures"][0]) == _keys(fx_obs["structures"][0])
    assert _keys(obs["scenario"]) == _keys(fx_obs["scenario"])
    assert len(obs["visible_cells"]) == 24 * 24 // 4
    assert all(len(v) == 10 for v in obs["trail"].values())
    assert obs["trail"][seat][-1] == obs["you"]["pos"]
    dead_id = next(u for u in sim.unit_ids() if not sim.units[u].alive)
    dead = sim.observe(dead_id)
    assert dead["you"]["alive"] is False and _keys(dead) == _keys(fx_obs)
    assert dead["available"] == {k: False for k in dead["available"]}

    assert _keys(frame) == _keys(fx_frame) == _keys(tframe)
    assert _keys(frame["units"][0]) == _keys(fx_frame["units"][0])
    fx_by_type = {}
    for e in fx_events:
        fx_by_type.setdefault(e["type"], e)
    for etype in ("order_accepted", "cast", "attack_hit", "death", "sighted", "end"):
        assert etype in seen_event_types, etype
        assert _keys(seen_event_types[etype]) >= _keys(fx_by_type[etype]) - {"from", "to"}, etype
    # nothing engine-internal leaks into what a controller sees
    for payload in (obs, static, tframe, dead):
        for path, key, value in walk_json(payload):
            assert key not in ("meta", "seed", "pair", "variant"), path
            assert value != sc["id"], path


def test_observing_a_dead_unit_and_uncontrolled_units_hold():
    sc = load_fixture("scenario.json")
    replay = run_episode(sc, {"w1": HoldController()})
    assert replay["result"]["winner"] == "east" and not replay["errors"]
    assert all(set(rec["issued"]) <= {"w1"} for rec in replay["windows"])


def test_controller_exception_is_logged_separately_from_the_result():
    class Broken:
        label = "broken"
        def reset(self, static, unit_id): pass
        def act(self, obs):
            raise TimeoutError("model timed out")
    sc = load_fixture("scenario.json")
    replay = run_episode(sc, {"w1": Broken()})
    assert len(replay["errors"]) == 40 and replay["errors"][0]["error"] == "TimeoutError"
    assert replay["result"]["winner"] == "east" and verify_replay(replay)["ok"]

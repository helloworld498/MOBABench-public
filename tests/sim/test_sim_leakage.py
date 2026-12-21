"""Hidden state must not reach a controller through any channel."""
import copy
import json

from mobabench.sim import Sim, run_episode

from simkit import KitUser, RandomController, load_fixture, walk_json

BANNED_KEYS = ("meta", "seed", "pair", "variant")


def dump(obj):
    return json.dumps(obj, sort_keys=True)


def branch(e2_pos):
    sc = load_fixture("scenario.json")
    for u in sc["units"]:
        if u["id"] == "e2":
            u["pos"] = list(e2_pos)
    sim = Sim(sc)
    # identical observable history: west walks around inside its own half, east holds
    plan = {0: {"w1": {"orders": [{"at": 0, "kind": "move", "path": [[6, 10], [6, 15]]}],
                       "message": "scouting"},
                "w3": {"orders": [{"at": 0, "kind": "move", "path": [[3, 16]]}]}},
            20: {"w2": {"orders": [{"at": 3, "kind": "move", "path": [[5, 9]]},
                                   {"at": 6, "kind": "attack", "target": "e2"}]}},   # rejected
            30: {"w1": {"orders": [{"at": 0, "kind": "cast", "ability": "dash",
                                    "target": [2, 20]}]}}}
    record = []
    for _ in range(6):
        snap = {"tick": sim.tick}
        for uid in ("w1", "w2", "w3"):
            snap[uid] = {
                "obs": sim.observe(uid),
                "static": sim.static_for(uid),
                "previews": [sim.preview_path(uid, p) for p in
                             ([[18, 12]], [[20, 20]], [[12, 3], [19, 3], [19, 12]], [[20, 21]])],
            }
        snap["frame"] = sim.team_frame("west")
        feedback = {}
        for uid, action in plan.get(sim.tick, {}).items():
            feedback[uid] = sim.submit(uid, action)
        snap["feedback"] = feedback
        record.append(snap)
        sim.advance_window()
    return sim, record


def test_moving_an_unseen_enemy_changes_nothing_a_player_can_observe():
    sim_a, rec_a = branch((18, 12))
    sim_b, rec_b = branch((20, 20))
    # the worlds really differ, and the difference is visible to privileged views
    assert sim_a.state_hash() != sim_b.state_hash()
    assert dump(sim_a.spectator_frame()) != dump(sim_b.spectator_frame())
    assert dump(sim_a.observe("e2")) != dump(sim_b.observe("e2"))
    assert "e2" not in sim_a.visible["west"] and "e2" not in sim_b.visible["west"]
    # byte-identical player-facing data for the whole observing team, every boundary
    for a, b in zip(rec_a, rec_b):
        assert dump(a) == dump(b), a["tick"]
    assert len(rec_a) == 6 and rec_a[-1]["tick"] == 50
    assert rec_a[3]["w2"]["obs"]["feedback"][-1]["reason"] == "target_not_visible"


def test_no_internal_field_reaches_any_seat():
    sc = load_fixture("scenario.json")
    sim = Sim(sc, seed=424242)
    ctrl = {uid: KitUser() for uid in sim.unit_ids()}
    for uid, c in ctrl.items():
        c.reset(sim.static_for(uid), uid)
    while not sim.done:
        for uid in sim.unit_ids():
            team = sim.units[uid].team
            payloads = [sim.observe(uid), sim.static_for(uid), sim.team_frame(team),
                        sim.preview_path(uid, [[12, 12]])]
            for payload in payloads:
                text = dump(payload)
                assert sc["id"] not in text and "424242" not in text
                assert "never sent to controllers" not in text
                for path, key, value in walk_json(payload):
                    assert key not in BANNED_KEYS, (uid, path, key)
        for uid, c in ctrl.items():
            if sim.units[uid].alive:
                sim.submit(uid, c.act(sim.observe(uid)))
        sim.advance_window()


def test_a_team_is_never_told_that_it_is_seen():
    sc = load_fixture("scenario.json")
    sightings = {"west": 0, "east": 0}
    for seed in range(4):
        sim = Sim(copy.deepcopy(sc))
        ctrl = {uid: (KitUser() if seed % 2 == 0 else RandomController(seed))
                for uid in sim.unit_ids()}
        for uid, c in ctrl.items():
            c.reset(sim.static_for(uid), uid)
        while not sim.done:
            for uid in sim.unit_ids():
                team = sim.units[uid].team
                obs = sim.observe(uid)
                assert "seen_by" not in dump(obs)
                for ev in obs["events"]:
                    if ev["type"] in ("sighted", "lost_sight", "reveal"):
                        # only the team that gains or loses the sight hears about it,
                        # and only about enemy units
                        assert ev["team"] == team, ev
                        assert sim.units[ev["unit"]].team != team, ev
                        sightings[team] += 1
                frame = sim.team_frame(team)
                for u in frame["units"]:
                    assert u["seen_by"] == ([] if u["team"] == team else [team])
                for ev in frame["events"]:
                    if ev["type"] in ("sighted", "lost_sight", "reveal"):
                        assert ev["team"] == team
            for uid, c in ctrl.items():
                if sim.units[uid].alive:
                    sim.submit(uid, c.act(sim.observe(uid)))
            sim.advance_window()
    assert sightings["west"] > 0 and sightings["east"] > 0     # the check had something to see


def test_events_about_unseen_enemies_are_filtered():
    sc = load_fixture("scenario.json")
    replay_ctrl = {uid: KitUser() for uid in ("e1", "e2", "e3")}
    sim = Sim(sc)
    for uid, c in replay_ctrl.items():
        c.reset(sim.static_for(uid), uid)
    while not sim.done and sim.tick < 100:
        for uid, c in replay_ctrl.items():
            sim.submit(uid, c.act(sim.observe(uid)))
        for uid in ("w1", "w2", "w3"):
            for ev in sim.observe(uid)["events"]:
                # west never sees east in this run: nothing about east units may appear
                assert ev["type"] in ("objective_progress", "objective_owner", "message",
                                      "order_accepted", "order_rejected"), ev
        assert not sim.visible["west"]
        sim.advance_window()

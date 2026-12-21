"""Fog rules: walls, shared vision, reveal on attack, memory, lost targets, known cooldowns."""
from simkit import events, give, make_sim, open_map, order, run, unit

WALL = [(7, y) for y in range(2, 7)]          # column with gaps at y=1 and y=7
ROWS = open_map(16, 9, walls=WALL)


def test_wall_blocks_sight_and_attack_orders_on_unseen_targets_are_rejected():
    sim = make_sim([unit("w1", "west", "archer", (4, 4)), unit("e1", "east", "grunt", (10, 4))],
                   rows=ROWS)
    obs = sim.observe("w1")
    assert obs["enemies_visible"] == []
    assert sim.observe("e1")["enemies_visible"] == []
    fb = give(sim, "w1", order("attack", target="e1"))
    assert fb[0]["status"] == "rejected" and fb[0]["reason"] == "target_not_visible"
    run(sim, 20)
    assert sim.units["e1"].hp == 1000 and sim.units["w1"].pos == (4, 4)
    assert events(sim, "cast") == []


def test_wall_blocks_a_ranged_attack_even_when_an_ally_ward_sees_the_target():
    sim = make_sim([unit("w1", "west", "archer", (4, 4)), unit("e1", "east", "grunt", (10, 4))],
                   rows=ROWS, wards=[{"id": "wd1", "team": "west", "pos": [9, 1], "sight": 5}])
    assert [e["id"] for e in sim.observe("w1")["enemies_visible"]] == ["e1"]
    fb = give(sim, "w1", order("attack", target="e1"))
    assert fb[0]["status"] == "accepted"
    grid = sim.grid
    first_cast = None
    for _ in range(60):
        before = sim.units["w1"].pos
        sim.step_tick()
        casts = events(sim, "cast", src="w1")
        if casts and first_cast is None:
            first_cast = casts[0]["tick"]
            # the shot starts only from a cell with range and a clear line
            assert grid.los(before, sim.units["e1"].pos)
            dx, dy = before[0] - 10, before[1] - 4
            assert dx * dx + dy * dy <= 36
            break
        assert sim.units["e1"].hp == 1000
    assert first_cast is not None and first_cast > 0
    assert not grid.los((4, 4), (10, 4))


def test_blind_ground_casts_follow_the_same_rules_for_both_teams():
    def setup():
        return make_sim([unit("w1", "west", "mage", (4, 4)), unit("e1", "east", "mage", (11, 4))],
                        rows=ROWS)
    sim = setup()
    assert sim.observe("w1")["enemies_visible"] == [] == sim.observe("e1")["enemies_visible"]
    # in range, unseen cell behind the wall: accepted for both
    fw = give(sim, "w1", order("cast", ability="bomb", target=[10, 4]))
    fe = give(sim, "e1", order("cast", ability="bomb", target=[5, 4]))
    assert fw[0]["status"] == fe[0]["status"] == "accepted"
    run(sim, 14)
    assert sim.units["w1"].hp == sim.units["e1"].hp == 740
    # neither caster is told about a hit on a unit it cannot see, and a ground cast
    # does not reveal its user
    for uid in ("w1", "e1"):
        own_hits = [e for e in sim.observe(uid)["events"] if e["type"] == "attack_hit"]
        assert all(e["dst"] == uid for e in own_hits)
        assert sim.observe(uid)["enemies_visible"] == []
    assert events(sim, "reveal") == []
    # out of range: rejected for both with the same reason
    sim = setup()
    fw = give(sim, "w1", order("cast", ability="bomb", target=[11, 4]))
    fe = give(sim, "e1", order("cast", ability="bomb", target=[4, 4]))
    assert (fw[0]["status"], fw[0]["reason"]) == (fe[0]["status"], fe[0]["reason"]) == \
        ("rejected", "out_of_range")


def test_hidden_target_breaks_live_tracking():
    sim = make_sim([unit("w1", "west", "scout", (3, 4)), unit("e1", "east", "jumper", (6, 4))],
                   rows=open_map(24, 12))
    give(sim, "w1", order("attack", target="e1"))
    give(sim, "e1", order("move", path=[[18, 4], [18, 9]]))
    goals = set()
    for _ in range(120):
        sim.step_tick()
        if "e1" not in sim.visible["west"] and sim.units["w1"].goal is not None:
            goals.add(sim.units["w1"].goal)
            # while hidden, the pursuer's goal is the remembered cell, never the true one
            assert sim.units["w1"].goal == sim.memory["west"]["e1"]["pos"]
            assert sim.units["w1"].goal != sim.units["e1"].pos
    lost = events(sim, "target_lost")
    assert len(lost) == 1
    mem = sim.memory["west"]["e1"]
    last_seen = mem["pos"]
    assert lost[0]["last_seen_pos"] == list(last_seen)
    # the pursuer ends on the last seen cell, not where the target really went
    assert sim.units["e1"].pos == (18, 9)
    assert sim.units["w1"].pos == last_seen != sim.units["e1"].pos
    assert last_seen[1] == 4 and last_seen[0] < 18
    obs = sim.observe("w1")
    assert obs["you"]["order"] == {"kind": "hold"}
    rem = obs["enemies_remembered"][0]
    assert rem["id"] == "e1" and rem["last_seen_pos"] == list(last_seen)
    assert rem["last_seen_tick"] == mem["tick"] < lost[0]["tick"]
    assert "pos" not in rem and "hp" not in rem


def test_attack_resumes_if_the_target_is_seen_again_before_arrival():
    rows = open_map(16, 9, walls=[(7, 3), (7, 4), (7, 5)])
    sim = make_sim([unit("w1", "west", "grunt", (3, 4)), unit("e1", "east", "grunt", (6, 2))],
                   rows=rows)
    give(sim, "w1", order("attack", target="e1"))
    give(sim, "e1", order("move", path=[[9, 2], [9, 4]]))     # steps behind the wall
    run(sim, 80)
    assert events(sim, "target_lost") == []
    assert events(sim, "attack_hit", src="w1"), "pursuer should re-acquire and hit"


def test_attack_reveals_the_attacker_cell_for_reveal_ticks():
    sim = make_sim([unit("w1", "west", "archer", (3, 4)), unit("e1", "east", "scout", (8, 4))])
    assert sim.observe("e1")["enemies_visible"] == []          # scout sees 3 cells
    sim2 = make_sim([unit("w1", "west", "archer", (3, 4)), unit("e1", "east", "scout", (8, 4))])
    give(sim2, "w1", order("attack", target="e1"))
    run(sim2, 2)
    assert sim2.observe("e1")["enemies_visible"] == []         # a windup is not a hit
    sim2.step_tick()                                           # hit resolved on tick 2
    assert [e["tick"] for e in events(sim2, "reveal")] == [2]
    give(sim2, "w1", order("hold"))
    seen_ticks = []
    for _ in range(14):
        if [e["id"] for e in sim2.observe("e1")["enemies_visible"]] == ["w1"]:
            seen_ticks.append(sim2.tick)
        sim2.step_tick()
    assert seen_ticks == list(range(3, 13))                    # 10 ticks
    obs = sim2.observe("e1")
    assert obs["enemies_remembered"][0]["last_seen_pos"] == [3, 4]
    assert obs["enemies_remembered"][0]["last_seen_tick"] == 12


def test_known_cooldowns_are_derived_from_observed_casts_only():
    sim = make_sim([unit("w1", "west", "grunt", (4, 4)), unit("e1", "east", "stunner", (7, 4))],
                   known_casts={"west": [{"unit": "e1", "ability": "zap", "tick": -30}]})
    kc = sim.observe("w1")["enemies_visible"][0]["known_cooldowns"]
    assert kc == {"zap": {"basis": "observed", "last_seen_cast_tick": -30, "ready_in_ticks": 10}}
    assert "cd" not in sim.observe("w1")["enemies_visible"][0]
    run(sim, 12)
    assert sim.observe("w1")["enemies_visible"][0]["known_cooldowns"]["zap"]["ready_in_ticks"] == 0
    give(sim, "e1", order("cast", ability="zap", target="w1"))
    sim.step_tick()
    run(sim, 5)
    kc = sim.observe("w1")["enemies_visible"][0]["known_cooldowns"]["zap"]
    assert kc == {"basis": "observed", "last_seen_cast_tick": 12, "ready_in_ticks": 34}

    sim = make_sim([unit("w1", "west", "grunt", (4, 4)), unit("e1", "east", "stunner", (7, 4))])
    assert sim.observe("w1")["enemies_visible"][0]["known_cooldowns"] == \
        {"zap": {"basis": "unknown"}}


def test_watchtower_shares_vision_and_sightings_are_private_to_the_sighting_team():
    rows = open_map(20, 9)
    sim = make_sim([unit("w1", "west", "scout", (2, 4)), unit("e1", "east", "scout", (17, 4))],
                   rows=rows, structures=[{"id": "t1", "type": "watchtower", "team": "east",
                                           "pos": [9, 2], "sight": 4}])
    assert sim.observe("e1")["enemies_visible"] == []
    assert sim.observe("w1")["structures"] == [{"id": "t1", "type": "watchtower", "team": "east",
                                               "pos": [9, 2], "sight": 4}]
    give(sim, "w1", order("move", path=[[13, 4]]))
    seen = {}
    east_told, west_told = [], []
    for _ in range(60):
        sim.step_tick()
        seen[sim.tick] = bool(sim.observe("e1")["enemies_visible"])
        east_told += [e for e in sim.observe("e1")["events"]
                      if e["type"] in ("sighted", "lost_sight")]
        west_told += [e for e in sim.observe("w1")["events"]
                      if e["type"] in ("sighted", "lost_sight", "reveal")]
        frame = sim.team_frame("west")
        assert all(u["seen_by"] == [] for u in frame["units"] if u["team"] == "west")
    first = min(t for t, v in seen.items() if v)
    # tower at (9,2) sight 4: w1 on row y=4 is seen for x in 6..12 (dx^2 + 4 <= 16)
    assert sim.grid.path_ticks((2, 4), sim.grid.path((2, 4), (6, 4)), 250) == first
    assert east_told[0] == {"tick": first - 1, "type": "sighted", "team": "east", "unit": "w1",
                            "by": "t1"}
    assert east_told[1]["type"] == "lost_sight" and not seen[east_told[1]["tick"] + 1]
    # the watched team is never told that, when or by whom it was seen
    assert west_told == []
    spec_seen = [u["seen_by"] for u in sim.spectator_frame()["units"] if u["id"] == "w1"]
    assert spec_seen == [[]]                               # spectator keeps the true value
    # the tower blocks movement but not sight
    assert sim.preview_path("w1", [[9, 2]])["reason"] == "unreachable"


def test_an_unseen_death_is_not_disclosed_to_the_pursuer():
    sim = make_sim([unit("w1", "west", "scout", (3, 4)), unit("e1", "east", "jumper", (6, 4)),
                    unit("e2", "east", "grunt", (13, 9))], rows=open_map(24, 12))
    give(sim, "w1", order("attack", target="e1"))
    give(sim, "e1", order("move", path=[[16, 4]]))
    while "e1" in sim.visible["west"]:
        sim.step_tick()
    victim = sim.units["e1"]                      # dies out of sight (state edited directly)
    victim.alive, victim.hp, victim.order = False, 0, None
    fb = give(sim, "w1", order("cast", ability="attack", target="e1"))
    assert fb[0]["reason"] == "target_not_visible"       # not "target_dead"
    give(sim, "w1", order("attack", target="e1"))
    statuses = []
    for _ in range(60):
        sim.step_tick()
        statuses += [(f["status"], f.get("reason")) for f in sim.feedback["w1"]]
    assert ("ended", "target_dead") not in statuses
    assert all(reason != "target_dead" for _, reason in statuses)
    rem = sim.observe("w1")["enemies_remembered"][0]
    assert rem["id"] == "e1" and "known_dead" not in rem and rem["last_seen_hp"] == 1000


def test_enemy_is_not_told_which_hidden_ally_a_cast_is_aimed_at():
    sim = make_sim([unit("w1", "west", "priest", (6, 4)), unit("w2", "west", "grunt", (2, 4), hp=500),
                    unit("e1", "east", "scout", (9, 4))])
    assert sim.visible["east"] == {"w1"}
    give(sim, "w1", order("cast", ability="heal", target="w2"))
    sim.step_tick()
    assert sim.units["w2"].hp == 720
    east = sim.observe("e1")
    casts = [e for e in east["events"] if e["type"] == "cast"]
    assert casts == [{"tick": 0, "type": "cast", "src": "w1", "ability": "heal"}]
    assert all(e["type"] != "heal" for e in east["events"])
    assert east["enemies_visible"][0]["action"] == {"ability": "heal", "target": None,
                                                    "windup_left": 0}
    west = sim.observe("w2")
    assert [e["target"] for e in west["events"] if e["type"] == "cast"] == ["w2"]
    spec = [e for e in sim.spectator_frame()["events"] if e["type"] == "cast"]
    assert len(spec) == 1 and spec[0]["target"] == "w2"

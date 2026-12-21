"""Mirror symmetry, seeded scripted smoke matches and the performance target."""
import copy
import time

from mobabench.sim import Sim, load_ruleset, run_episode, verify_replay
from mobabench.sim.demo import AttackNearestVisible, HoldController, WalkToBeacon

from simkit import KitUser, RandomController, Script, check_invariants, load_fixture

SIX_KIT_ROWS = [
    "####################",
    "#..................#",
    "#..................#",
    "#....##......##....#",
    "#....#........#....#",
    "#..................#",
    "#........##........#",
    "#........##........#",
    "#..................#",
    "#....#........#....#",
    "#....##......##....#",
    "#..................#",
    "#..................#",
    "####################",
]


def six_kit_scenario():
    """All six live kits on an asymmetric placement (so mirroring is a real test)."""
    return {
        "id": "internal-six", "public_id": "S-0600", "family": "smoke",
        "map": {"w": 20, "h": 14, "rows": SIX_KIT_ROWS, "legend": {"#": "wall", ".": "floor"}},
        "decision_interval_ticks": 10, "max_ticks": 300,
        "units": [
            {"id": "w1", "team": "west", "kit": "rasp", "pos": [3, 5]},
            {"id": "w2", "team": "west", "kit": "loom", "pos": [2, 7]},
            {"id": "w3", "team": "west", "kit": "mend", "pos": [2, 9], "hp": 700},
            {"id": "e1", "team": "east", "kit": "anvil", "pos": [15, 6], "cooldowns": {"bash": 30}},
            {"id": "e2", "team": "east", "kit": "quill", "pos": [17, 8]},
            {"id": "e3", "team": "east", "kit": "dart", "pos": [16, 2]},
        ],
        "structures": [{"id": "t1", "type": "watchtower", "team": "east", "pos": [12, 2],
                        "sight": 5}],
        "wards": [{"id": "wd1", "team": "west", "pos": [7, 11], "sight": 4, "ticks": 150}],
        "objectives": [{"id": "beacon", "type": "beacon", "owner": None, "capture_ticks": 40,
                        "cells": [[9, 8], [10, 8], [9, 5], [10, 5]]}],
        "known_casts": {"west": [{"unit": "e1", "ability": "bash", "tick": -50}]},
        "win": {"type": "beacon_owner_at_deadline", "objective": "beacon"},
        "objective_text": "Own the beacon at 30.0 s.",
        "meta": {"pair": "none", "variant": "A"},
    }


# ----------------------------------------------------------------- mirroring
def swap_id(uid):
    return {"w": "e", "e": "w"}.get(uid[0], uid[0]) + uid[1:] if uid[0] in "we" else uid


def swap_team(team):
    return {"west": "east", "east": "west", None: None}[team]


def mirror_scenario(sc):
    w = sc["map"]["w"]
    mx = lambda c: [w - 1 - c[0], c[1]]
    out = copy.deepcopy(sc)
    out["map"]["rows"] = [r[::-1] for r in sc["map"]["rows"]]
    for u in out["units"]:
        u["id"], u["team"], u["pos"] = swap_id(u["id"]), swap_team(u["team"]), mx(u["pos"])
        if u.get("assignment"):
            u["assignment"] = mx(u["assignment"])
    for s in out.get("structures", []):
        s["team"], s["pos"] = swap_team(s["team"]), mx(s["pos"])
    for wd in out.get("wards", []):
        wd["team"], wd["pos"] = swap_team(wd["team"]), mx(wd["pos"])
    for ob in out.get("objectives", []):
        ob["owner"] = swap_team(ob.get("owner"))
        ob["cells"] = [mx(c) for c in ob["cells"]]
    out["known_casts"] = {
        swap_team(t): [dict(c, unit=swap_id(c["unit"])) for c in casts]
        for t, casts in sc.get("known_casts", {}).items()}
    return out


def mirror_action(action, w):
    out = copy.deepcopy(action)
    for o in out.get("orders", []):
        if not isinstance(o, dict):
            continue                                   # garbage stays garbage
        if isinstance(o.get("path"), list):
            o["path"] = [[w - 1 - c[0], c[1]] for c in o["path"]]
        if isinstance(o.get("target"), str):
            o["target"] = swap_id(o["target"])
        elif isinstance(o.get("target"), list):
            o["target"] = [w - 1 - o["target"][0], o["target"][1]]
    return out


def snapshot(sim):
    return {uid: (u.pos, u.hp, u.alive, u.stun_until, u.shield) for uid, u in sim.units.items()}


def check_mirrored(sc, controllers):
    w = sc["map"]["w"]
    track_a, track_b = [], []
    rep_a = run_episode(sc, controllers, on_tick=lambda s: track_a.append(
        (snapshot(s), [(o["owner"], dict(o["progress"])) for o in s.objectives])))
    tables = {}
    for rec in rep_a["windows"]:
        for uid, action in rec["issued"].items():
            tables.setdefault(swap_id(uid), {})[rec["tick"]] = mirror_action(action, w)
    rep_b = run_episode(mirror_scenario(sc), {uid: Script(t) for uid, t in tables.items()},
                        on_tick=lambda s: track_b.append(
                            (snapshot(s), [(o["owner"], dict(o["progress"])) for o in s.objectives])))
    assert len(track_a) == len(track_b) == rep_a["final_tick"]
    for tick, ((ua, oa), (ub, ob)) in enumerate(zip(track_a, track_b)):
        for uid, (pos, hp, alive, stun, shield) in ua.items():
            assert ub[swap_id(uid)] == ((w - 1 - pos[0], pos[1]), hp, alive, stun, shield), \
                (tick, uid)
        for (owner_a, prog_a), (owner_b, prog_b) in zip(oa, ob):
            assert owner_b == swap_team(owner_a), tick
            assert prog_b == {swap_team(t): v for t, v in prog_a.items()}, tick
    ra, rb = rep_a["result"], rep_b["result"]
    assert rb == {"winner": swap_team(ra["winner"]), "reason": ra["reason"], "tick": ra["tick"]}
    return rep_a


def test_mirrored_map_swapped_teams_mirrored_orders_give_the_mirrored_outcome():
    sc = load_fixture("scenario.json")
    rep = check_mirrored(sc, {u["id"]: KitUser() for u in sc["units"]})
    kinds = {a["order"]["kind"] for rec in rep["windows"] for a in rec["accepted"]}
    assert {"move", "attack", "cast"} <= kinds            # the run exercised the mechanics


def test_mirror_symmetry_with_all_six_kits_and_with_fuzzed_orders():
    sc = six_kit_scenario()
    check_mirrored(sc, {u["id"]: KitUser() for u in sc["units"]})
    for seed in (1, 2, 3):
        check_mirrored(sc, {u["id"]: RandomController(seed) for u in sc["units"]})
        check_mirrored(load_fixture("scenario.json"),
                       {u["id"]: RandomController(seed + 10)
                        for u in load_fixture("scenario.json")["units"]})


# --------------------------------------------------------------------- smoke
def smoke(sc, controllers, seed=0):
    ticks = []

    def on_tick(sim):
        check_invariants(sim)
        ticks.append(sim.tick)

    replay = run_episode(sc, controllers, seed=seed, on_tick=on_tick)
    assert replay["complete"] and replay["errors"] == []
    assert ticks == list(range(1, replay["final_tick"] + 1))       # no skipped or repeated tick
    assert replay["final_tick"] <= sc["max_ticks"]
    assert len(replay["windows"]) == -(-replay["final_tick"] // sc["decision_interval_ticks"])
    assert replay["result"]["winner"] in ("west", "east", None)
    check = verify_replay(replay)
    assert check["ok"], check["mismatches"]
    return replay


def test_scripted_smoke_matches_on_the_fixture_scenario():
    sc = load_fixture("scenario.json")
    ids = [u["id"] for u in sc["units"]]
    line_ups = {
        "hold": lambda: {uid: HoldController() for uid in ids},
        "walk": lambda: {uid: WalkToBeacon() for uid in ids},
        "attack": lambda: {uid: AttackNearestVisible() for uid in ids},
        "kit": lambda: {uid: KitUser() for uid in ids},
        "mixed": lambda: {uid: (KitUser() if uid[0] == "w" else AttackNearestVisible())
                          for uid in ids},
    }
    results = {name: smoke(sc, make())["result"] for name, make in line_ups.items()}
    assert results["hold"] == {"winner": "east", "reason": "beacon_owner_at_deadline",
                               "tick": 400}
    assert all(r["tick"] == 400 for r in results.values())


def test_seeded_fuzz_matches_stay_legal_and_replayable():
    rejected = 0
    for seed in range(8):
        for sc in (load_fixture("scenario.json"), six_kit_scenario()):
            ids = [u["id"] for u in sc["units"]]
            replay = smoke(sc, {uid: RandomController(seed) for uid in ids}, seed=seed)
            rejected += sum(len(rec["rejected"]) for rec in replay["windows"])
    assert rejected > 100          # invalid input was exercised and never crashed the engine


def test_eliminate_scenarios_end_early_without_hanging():
    sc = six_kit_scenario()
    sc["objectives"] = []
    sc["win"] = {"type": "eliminate"}
    sc["max_ticks"] = 1200
    ids = [u["id"] for u in sc["units"]]
    replay = smoke(sc, {uid: KitUser() for uid in ids})
    assert replay["result"]["reason"] in ("eliminated", "mutual_elimination", "max_ticks")


def test_400_tick_episode_with_six_observing_seats_is_fast():
    sc = load_fixture("scenario.json")
    ids = [u["id"] for u in sc["units"]]
    best = 9.0
    for _ in range(3):
        t0 = time.perf_counter()
        replay = run_episode(sc, {uid: AttackNearestVisible() for uid in ids})
        best = min(best, time.perf_counter() - t0)
    assert replay["final_tick"] == 400
    assert best < 0.5, "episode took %.3f s" % best


def test_static_block_is_cached_and_rules_text_is_generated_from_the_ruleset():
    sc = load_fixture("scenario.json")
    sim = Sim(sc)
    text = sim.rules_text()
    assert sim.static_for("w1") == sim.static_for("w1")
    for needle in ("1000", "1414", "10 ticks = 1 second", "target_lost", "unowned",
                   "never told", "last saw", "cooldown_ticks", "exact tie"):
        assert needle in text, needle
    rs = load_ruleset()
    rs["rules"]["reveal_ticks"] = 17
    rs["rules"]["beacon"]["drain_per_tick"] = 3
    other = Sim(sc, rs).rules_text()
    assert "for 17 ticks" in other and "drains by 3 per tick" in other
    assert Sim(sc, rs).ruleset["hash"] != sim.ruleset["hash"]
    assert "dart" not in text and "anvil" not in text      # rules never name a kit

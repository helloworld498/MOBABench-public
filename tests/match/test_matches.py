"""Complete scripted matches: termination, legality, replay, mirror symmetry,
clock independence from controller latency, CLI, observation size."""
import json
import time

import pytest
from matchkit import check_invariants

from mobabench.match import build_match
from mobabench.match.bots import STYLES, make_bot, team_bots
from mobabench.match.cli import main, play
from mobabench.match.setup import match_config
from mobabench.sim import Sim, run_episode, verify_replay


def run_checked(map_name, west, east, every=1, cap=None, version="m0"):
    sc, rs = build_match(map_name, time_cap_ticks=cap, version=version)
    bots = team_bots(sc, {"west": west, "east": east})
    born, state = {}, {"peak": 0, "oldest": 0}

    def on_tick(sim):
        if sim.tick % every == 0:
            check_invariants(sim)
        state["peak"] = max(state["peak"], len(sim.order_ids))
        for uid in sim.order_ids:
            u = sim.units[uid]
            if u.kind == "minion" and u.alive:
                state["oldest"] = max(state["oldest"], sim.tick - born.setdefault(uid, sim.tick))

    replay = run_episode(sc, bots, ruleset=rs, on_tick=on_tick)
    return replay, bots, state


def test_full_3v3_match_ends_by_core_and_replays_exactly():
    replay, bots, state = run_checked("splitfork", "pusher", "skirmisher")
    assert replay["errors"] == []
    assert replay["complete"] and replay["result"]["reason"] == "core_destroyed"
    assert replay["result"]["winner"] in ("west", "east")
    assert replay["final_tick"] < 3000
    assert state["peak"] < 120 and state["oldest"] < 900        # no runaway, no stuck minions
    log = replay["match_log"]
    assert sum(s["towers"] for s in log["stats"].values()) >= 1
    assert any(h["items"] for h in log["heroes"].values())      # bots shop
    assert any(h["level"] > 1 for h in log["heroes"].values())
    assert sum(b.decisions for b in bots.values()) > 300
    kinds = {o["kind"] for w in replay["windows"] for a in w["accepted"] for o in [a["order"]]}
    assert {"move", "attack", "buy", "recall", "ward"} <= kinds
    check = verify_replay(json.loads(json.dumps(replay)))
    assert check["ok"], check["mismatches"][:3]
    assert check["windows_checked"] == len(replay["windows"])


def test_full_5v5_match_terminates_legally():
    replay, _, state = run_checked("threereach", "pusher", "skirmisher", every=10)
    assert replay["errors"] == []
    assert replay["complete"] and replay["result"]["reason"] == "core_destroyed"
    assert state["peak"] < 220 and state["oldest"] < 1200
    stats = replay["match_log"]["stats"]
    assert stats["west"]["towers"] + stats["east"]["towers"] >= 2
    assert len(replay["match_log"]["heroes"]) == 10


@pytest.mark.parametrize("map_name,every", [("splitfork", 1), ("threereach", 10)])
def test_m1_matches_stay_legal(map_name, every):
    replay, _, state = run_checked(map_name, "pusher", "skirmisher", every=every, version="m1")
    assert replay["errors"] == [] and replay["complete"]        # by core or at the time cap
    assert state["peak"] < 220 and state["oldest"] < 1200
    assert sum(s["towers"] for s in replay["match_log"]["stats"].values()) >= 1


def twin(uid):
    if uid.startswith("warden"):
        return uid
    if uid[0] == "n":
        return "n" + {"w": "e", "e": "w"}[uid[1]] + uid[2:]
    return {"w": "e", "e": "w"}[uid[0]] + uid[1:]


def mirrored(sim) -> bool:
    w = sim.grid.w
    for uid in sim.order_ids:
        u, v = sim.units[uid], sim.units.get(twin(uid))
        if v is None or (u.pos[0], u.pos[1], u.hp, u.alive) != (
                w - 1 - v.pos[0], v.pos[1], v.hp, v.alive):
            return False
        if u.kind == "hero" and [u.m[k] for k in ("gold", "xp", "level", "items")] != [
                v.m[k] for k in ("gold", "xp", "level", "items")]:
            return False
    return True


@pytest.mark.parametrize("map_name,style,cap", [
    ("splitfork", "skirmisher", 3000), ("splitfork", "rotator", 1500),
    ("threereach", "pusher", 1200)])
def test_identical_mirrored_bots_play_a_mirrored_game_and_draw(map_name, style, cap):
    cfg = match_config()
    cfg["mechanics"]["shop"]["crit_luck"] = "mirrored"        # chance is the only other asymmetry,
    cfg.pop("cell_ties")                                      # also where two enemies want one cell
    sc, rs = build_match(map_name, time_cap_ticks=cap, match_cfg=cfg)
    bots = team_bots(sc, {"west": style, "east": style})
    bad = []

    def on_tick(sim):
        if not bad and sim.tick % 5 == 0 and not mirrored(sim):
            bad.append(sim.tick)

    replay = run_episode(sc, bots, ruleset=rs, on_tick=on_tick)
    assert not bad, "mirror symmetry broke at tick %r" % bad
    assert replay["result"] == {"winner": None, "reason": "max_ticks", "tick": cap}
    stats = replay["match_log"]["stats"]
    assert stats["west"] == stats["east"]


class Slow:
    """A controller that takes real time to answer (the simulated clock must not care)."""

    def __init__(self, inner, delay):
        self.inner, self.delay, self.label = inner, delay, inner.label

    def reset(self, static, unit_id):
        self.inner.reset(static, unit_id)

    def act(self, obs):
        time.sleep(self.delay)
        return self.inner.act(obs)


def test_wall_clock_delay_in_a_controller_changes_no_state_hash():
    sc, rs = build_match("splitfork", time_cap_ticks=400)
    fast = run_episode(sc, team_bots(sc, {"west": "rotator", "east": "skirmisher"}), ruleset=rs)
    slow_bots = {uid: Slow(bot, 0.004 if uid.startswith("w") else 0.0)
                 for uid, bot in team_bots(sc, {"west": "rotator", "east": "skirmisher"}).items()}
    slow = run_episode(sc, slow_bots, ruleset=rs)
    assert [w["hash"] for w in fast["windows"]] == [w["hash"] for w in slow["windows"]]
    assert fast["final_hash"] == slow["final_hash"] and fast["result"] == slow["result"]


def test_cli_runs_a_match_and_saves_a_verifiable_replay(tmp_path, capsys):
    out = tmp_path / "replay.json"
    code = main(["--map", "splitfork", "--west", "pusher", "--east", "rotator,rotator,skirmisher",
                 "--cap", "300", "--delay", "east=2", "--start", "assigned", "--out", str(out)])
    assert code == 0
    text = capsys.readouterr().out
    assert "simulated" in text and "decisions" in text and "gold" in text and "towers" in text
    replay = json.loads(out.read_text())
    assert replay["header"]["scenario"]["order_delay_ticks"] == {"east": 2}
    assert replay["summary"]["ticks"] == 300 and replay["summary"]["decisions"] > 0
    assert verify_replay(replay)["ok"]
    with pytest.raises(ValueError):
        make_bot("nope")
    assert sorted(STYLES) == ["pusher", "rotator", "skirmisher"]


def test_observation_stays_small_enough_to_send_every_decision():
    sizes = {}
    for name, limit in (("splitfork", 16000), ("threereach", 26000)):
        sc, rs = build_match(name)
        sim = Sim(sc, rs)
        bots = team_bots(sc, {"west": "pusher", "east": "skirmisher"})
        for uid, bot in bots.items():
            bot.reset(sim.static_for(uid), uid)
        worst = 0
        while not sim.done and sim.tick < 900:
            for uid, bot in bots.items():
                if sim.units[uid].alive:
                    obs = sim.observe(uid)
                    worst = max(worst, len(json.dumps(obs, separators=(",", ":"))))
                    action = bot.act(obs)
                    if action:
                        sim.submit(uid, action)
            sim.advance_window()
        sizes[name] = worst
        assert worst < limit, sizes

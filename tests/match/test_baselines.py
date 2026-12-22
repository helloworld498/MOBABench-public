"""The team baselines."""
import pytest

from mobabench.match import build_match
from mobabench.match.baselines import make_player, players
from mobabench.sim import Sim, run_episode


def play(west, east, cap=None, version="m1"):
    sc, rs = build_match("splitfork", time_cap_ticks=cap, version=version)
    bots = {u["id"]: make_player(west if u["team"] == "west" else east)
            for u in sc["units"] if u["kind"] == "hero"}
    return run_episode(sc, bots, ruleset=rs)


@pytest.mark.parametrize("name", sorted(players()))
def test_baselines_play_legally_and_mirror_fairly(name):
    replay = play(name, name, cap=700)
    assert replay["errors"] == []
    assert replay["result"]["winner"] is None       # identical players on a mirrored map
    issued = sum(len(a["orders"]) for w in replay["windows"] for a in w["issued"].values() if a)
    assert sum(len(w["rejected"]) for w in replay["windows"]) < issued / 5


def test_a_baseline_beats_plain_pushing_from_both_sides():
    assert play("splitter", "pusher", version="m0")["result"]["winner"] == "west"
    assert play("pusher", "splitter", version="m0")["result"]["winner"] == "east"


@pytest.mark.parametrize("lane", ["top", "mid", "bot"])
@pytest.mark.parametrize("name", ["pusher", "splitter"])
def test_scripts_go_to_the_lane_that_lost_its_towers(name, lane):
    """Structures and lanes are listed in different orders on the 5v5 map."""
    sim = Sim(*build_match("threereach", version="m3"))
    for uid in sim.match.struct_ids:
        if uid.startswith("et_" + lane):
            sim.units[uid].alive = False
    bot = make_player(name)
    bot.reset(sim.static_for("w1"), "w1")
    bot.act(sim.observe("w1"))
    chosen = bot.weakest_lane() if name == "pusher" else bot.best_lane()
    assert sim.scenario["match"]["lanes"][chosen]["id"] == lane

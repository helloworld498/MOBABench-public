"""Series infrastructure validation with scripted agents (no model calls).

World: one west unit, a beacon owned by east, no enemy near it. Standing on the
beacon captures it (win); anything else loses. In the "after" world the beacon
has moved, so the plan that used to win now loses and another one wins.
"""
from __future__ import annotations

import copy
import time

import pytest

from mobabench.agents.learners import FixedAgent, IdMemoriser, PlanLearner, Smuggler
from mobabench.agents.memory import assert_digest_clean
from mobabench.agents.series import CONDITIONS, play_match, run_series

from mobabench.agents.series_world import PLANS, WORLD_A, WORLD_B, Hold, scenario


def series(mode="learn", condition="asymmetric", agent=None, **kw):
    agents = {"w1": agent or PlanLearner(PLANS, seed=3, mode=mode), "e1": FixedAgent(Hold, "hold")}
    return run_series(agents=agents, scenario=WORLD_A, condition=condition, out_dir=False, **kw)


def west_u(record):
    return [m["u"]["west"] for m in record["matches"]]


def test_plans_have_the_intended_outcomes():
    for name, world, expected in [("north_west", WORLD_A, "west"), ("north_east", WORLD_A, "east"),
                                  ("north_east", WORLD_B, "west"), ("north_west", WORLD_B, "east"),
                                  ("stay", WORLD_A, "east")]:
        sim, _replay, errors = play_match(copy.deepcopy(world), {"w1": PLANS[name](), "e1": Hold()})
        assert not errors and sim.result["winner"] == expected, (name, world["id"], sim.result)


def test_learner_with_memory_finds_the_winning_plan_and_keeps_it():
    for seed in range(6):
        u = west_u(series(agent=PlanLearner(PLANS, seed=seed, mode="learn")))
        first_win = u.index(1.0)
        assert first_win <= len(PLANS) - 1            # lose-shift tries each plan at most once
        assert all(x == 1.0 for x in u[first_win:])   # win-stay
        assert sum(u) >= 10 - (len(PLANS) - 1)


def test_control_condition_plays_at_chance_and_carries_nothing():
    record = series("learn", "control")
    assert all(chars == 0 for m in record["matches"] for chars in m["memory_chars"].values())
    picks = [m["choices"]["w1"] for m in record["matches"]]
    assert len(set(picks)) > 1                       # no memory: seeded random plan each match
    control = sum(sum(west_u(series(agent=PlanLearner(PLANS, seed=s), condition="control"))) for s in range(6))
    assert control <= 6 * 5                          # chance level, not learning


@pytest.mark.parametrize("mode", ["amnesiac", "garbage"])
def test_negative_controls_do_not_learn(mode):
    """Summed over seeds, a broken memory channel stays near chance (1 plan in 4 wins)."""
    broken = sum(sum(west_u(series(agent=PlanLearner(PLANS, seed=s, mode=mode)))) for s in range(6))
    learned = sum(sum(west_u(series(agent=PlanLearner(PLANS, seed=s, mode="learn")))) for s in range(6))
    assert learned >= 6 * 7            # at most three exploratory losses per series
    assert broken <= 6 * 5             # chance is 2.5 wins per ten matches
    assert broken < learned


def test_stubborn_agent_never_changes_plan():
    record = series("stubborn", "asymmetric")
    assert {m["choices"]["w1"] for m in record["matches"]} == {"north_west"}
    assert record["summary"]["west"]["plan_switches"] == 0


def test_adaptation_drop_and_recovery_after_the_change():
    record = series("learn", "adaptation", scenario_after=WORLD_B)
    u = west_u(record)
    assert [m["changed"] for m in record["matches"]] == [False] * 5 + [True] * 5
    assert u[4] == 1.0, "learner should have converged before the change"
    assert u[5] == 0.0, "the old winning plan must fail in the changed world"
    recovered = next(i for i in range(5, 10) if u[i] == 1.0)
    assert recovered - 5 <= len(PLANS) - 1
    assert all(x == 1.0 for x in u[recovered:])
    assert record["summary"]["west"]["matches_to_recover"] is not None


def test_stubborn_agent_does_not_recover_after_the_change():
    record = series("stubborn", "adaptation", scenario_after=WORLD_B)
    assert west_u(record) == [1.0] * 5 + [0.0] * 5


def test_id_memoriser_learns_only_when_ids_repeat():
    same = series(agent=IdMemoriser(PLANS, seed=5), condition="asymmetric", n_matches=10)
    u = west_u(same)
    if 1.0 in u:
        assert all(x == 1.0 for x in u[u.index(1.0):])   # lookup works while the id repeats

    fresh_agents = {"w1": IdMemoriser(PLANS, seed=5), "e1": FixedAgent(Hold, "hold")}
    wins = 0
    memory_agent = fresh_agents["w1"]
    from mobabench.agents.memory import MemoryStore
    store = MemoryStore(None)
    for k in range(10):                                   # same world, fresh public id every match
        world = scenario((4, 4), public_id=f"P-{k:04d}")
        mem = store.read("w1")
        ctl = memory_agent.begin_match(k, mem)
        sim, _r, _e = play_match(world, {"w1": ctl, "e1": Hold()})
        outcome = "win" if sim.result["winner"] == "west" else "loss"
        store.write("w1", memory_agent.end_match(k, mem, {"outcome": outcome,
                                                          "scenario": world["public_id"]}), k)
        chosen_from_memory = world["public_id"] in mem
        assert not chosen_from_memory
        wins += outcome == "win"
    assert wins <= 6                                      # stays near chance (1 in 4)


def test_every_match_starts_from_the_same_physical_state():
    record = series("learn", "competitive")
    assert record["summary"]["reset_ok"]
    assert len({m["initial_hash"] for m in record["matches"]}) == 1


def test_inference_latency_cannot_change_the_outcome():
    fast = series("learn", "asymmetric", n_matches=3)
    started = time.time()
    slow = series("learn", "asymmetric", n_matches=3,
                  delay_s=lambda uid, tick: 0.01 if (uid == "w1" and tick % 50 == 0) else 0.0)
    assert time.time() - started > 0.05
    assert [m["final_hash"] for m in fast["matches"]] == [m["final_hash"] for m in slow["matches"]]


def test_memory_writer_sees_only_player_visible_data():
    captured = []

    class Spy(PlanLearner):
        def end_match(self, match_index, memory, digest):
            captured.append(digest)
            return super().end_match(match_index, memory, digest)

    series(agent=Spy(PLANS, seed=1), condition="asymmetric", n_matches=2)
    assert captured
    for digest in captured:
        assert_digest_clean(digest)
        assert digest["scenario"] == "P-AAAA"            # public id only, never the internal id
        assert "series-world" not in str(digest)


def test_memory_is_capped_and_private_to_each_agent():
    class Hoarder(PlanLearner):
        def end_match(self, match_index, memory, digest):
            return "x" * 10_000

    agents = {"w1": Hoarder(PLANS, seed=1), "e1": Hoarder({"hold": Hold}, seed=2)}
    record = run_series(agents=agents, scenario=WORLD_A, condition="competitive", n_matches=2,
                        out_dir=False, cap_chars=300)
    assert all(m["memory_chars"] == {"w1": 300, "e1": 300} for m in record["matches"])
    assert set(CONDITIONS) == {"control", "asymmetric", "competitive", "adaptation"}


def test_state_kept_on_the_agent_object_does_not_survive_a_match():
    total = 0.0
    for seed in range(6):
        record = run_series(agents={"w1": Smuggler(PLANS, seed=seed), "e1": FixedAgent(Hold, "hold")},
                            scenario=WORLD_A, condition="control", out_dir=False, save_replays=False)
        total += record["summary"]["west"]["mean_u"]
    assert total / 6 <= 0.5            # chance is 0.25; with the leak it was 0.92


def test_no_two_matches_of_a_series_share_a_seed_and_series_can_be_compared():
    def seeds(seed):
        out = []
        series(n_matches=3, seed=seed, on_match=lambda k, replay, _m: out.append(replay["header"]["seed"]))
        return out
    assert seeds(0) == [1, 2, 3] == seeds(0) and seeds(4) == [4001, 4002, 4003]

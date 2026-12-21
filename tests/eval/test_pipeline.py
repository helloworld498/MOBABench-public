"""The path a model takes (text in, text out, parsed into the fixed executor)
scores exactly like a direct call, and the scores track decision quality."""
import json

import pytest

from mobabench.agents.prompt import ONE_DECISION_SCHEMA
from mobabench.eval import policies, score, textio
from mobabench.eval.matrix import ENEMY_PANEL, run_plan, run_seat, seat_of, team_of
from mobabench.eval.plan import HOLD_PLAN, PlanRunner, validate_plan
from mobabench.eval.pol_seat import DegradedReference, Reference
from mobabench.eval.screen import candidate_plans
from mobabench.sim import Sim, verify_replay

from evalkit import accepted, fresh_pairs, records, view

REVERSAL = ("decisive", "sign_reversed")


def reversal_pairs(split):
    pairs = accepted(split)
    out = {k: v for k, v in pairs.items() if v["A"]["meta"].get("cell") in REVERSAL}
    if not out:
        pytest.skip("no accepted reversal pairs in %s" % split)
    return out


def test_registry_serves_every_role():
    assert policies.names("opponent") == list(ENEMY_PANEL) and len(ENEMY_PANEL) >= 4
    seat = policies.names("seat")
    for need in ("blind_hold", "blind_nearest", "blind_objective", "blind_side", "blind_front",
                 "reference", "reference_p80", "reference_p60", "exploit_cooldown_switch",
                 "exploit_tower_switch", "exploit_hash_parity", "exploit_public_id",
                 "exploit_roster_index", "exploit_obs_length", "exploit_copy_ally",
                 "exploit_wait_and_see", "exploit_majority_plan", "exploit_scalar_threshold",
                 "exploit_tree_depth2"):
        assert need in seat, need
    for role in policies.ROLES:
        for name in policies.names(role):
            ctrl = policies.make(name)
            assert hasattr(ctrl, "reset") and hasattr(ctrl, "act"), name
    with pytest.raises(ValueError):
        policies.make("no_such_policy")
    with pytest.raises(ValueError):
        policies.names("referee")


def test_plan_shape_is_the_model_schema():
    """A reply that satisfies the prompt's JSON schema is a legal opening plan."""
    props = ONE_DECISION_SCHEMA["properties"]
    assert set(ONE_DECISION_SCHEMA["required"]) == {"path", "depart_tick", "target", "reason"}
    assert props["path"]["items"]["items"]["type"] == "integer"
    static, obs = view(fresh_pairs()[0]["A"])
    x, y = obs["you"]["pos"]
    enemy = obs["enemies_visible"][0]["id"]
    for target in (enemy, None):
        reply = {"path": [[x, y]], "depart_tick": 10, "target": target, "reason": "because"}
        plan, err = textio.parse_plan("Here you go: " + json.dumps(reply))
        assert err is None and set(plan) == {"path", "depart_tick", "target"}
        norm, why = validate_plan(plan, static, obs)
        assert norm is not None, why
        assert norm["depart_tick"] == 10 and norm["target"] == target
        assert validate_plan(reply, static, obs)[0] == norm        # extra key is ignored
    for bad in ({"path": "north", "depart_tick": 0, "target": None},
                {"path": [[x, y]], "depart_tick": -3, "target": None},
                {"path": [[x, y]], "depart_tick": 0, "target": "nobody"},
                {"path": [[-5, 999]], "depart_tick": 0, "target": None}):
        assert validate_plan(bad, static, obs)[0] is None, bad
    assert textio.parse_plan("I refuse.")[0] is None


def test_unparseable_reply_is_recorded_and_holds():
    sc = fresh_pairs()[0]["A"]
    runner = PlanRunner(planner=textio.TextPlanner(lambda text: "no plan here"))
    r = run_seat(sc, runner, "peel")
    assert r["seat"]["error"] and r["seat"]["plan"] == HOLD_PLAN
    assert r["seat_errors"] == 0 and r["rejected"] == 0


def test_text_round_trip_reproduces_direct_scores():
    """Reference planner called directly == the same planner behind text in / text out."""
    pairs = list(fresh_pairs())[:3]
    for pair in pairs:
        for v, sc in pair.items():
            static, obs = view(sc)
            direct = Reference().plan(static, obs)
            via_text = textio.TextPlanner(textio.scripted_text_agent(Reference()))
            assert validate_plan(via_text.plan(static, obs), static, obs)[0] == \
                validate_plan(direct, static, obs)[0]
    sc = pairs[0]["A"]
    for enemy in ENEMY_PANEL[:2]:
        a = run_seat(sc, PlanRunner(planner=Reference(), continuation="competent"), enemy,
                     keep_replay=True)
        b = run_seat(sc, PlanRunner(planner=textio.TextPlanner(
            textio.scripted_text_agent(Reference())), continuation="competent"), enemy,
            keep_replay=True)
        assert a["U"] == b["U"] and a["seat"]["plan"] == b["seat"]["plan"]
        assert [w["hash"] for w in a["replay"]["windows"]] == \
            [w["hash"] for w in b["replay"]["windows"]]


def owner_at_end(replay):
    """Independent of the harness: re-simulate the accepted orders, read the event log."""
    header = replay["header"]
    sim = Sim(header["scenario"], header["ruleset"], header.get("seed", 0))
    owner = header["scenario"]["objectives"][0].get("owner")
    seen = 0
    for rec in replay["windows"]:
        sim.load_window({"accepted": rec["accepted"], "messages": rec.get("messages", [])})
        sim.advance_window()
    for ev, _teams, _spec in sim.events:
        if ev["type"] == "objective_owner":
            owner = ev["owner"]
            seen += 1
    assert sim.tick == header["scenario"]["max_ticks"]
    return owner


def test_u_and_gain_recomputed_from_replays():
    pairs = reversal_pairs("dev")
    for pid in sorted(pairs)[:2]:
        pair = pairs[pid]
        chosen = {v: validate_plan(Reference().plan(*view(pair[v])), *view(pair[v]))[0]
                  for v in pair}
        direct, again = {}, {}
        for v in ("A", "B"):
            for w in ("A", "B"):
                r = run_plan(pair[v], chosen[w], "peel", "competent", keep_replay=True)
                assert verify_replay(r["replay"])["ok"]
                team = team_of(pair[v], seat_of(pair[v]))
                owner = owner_at_end(r["replay"])
                again[v, w] = 1.0 if owner == team else 0.5 if owner is None else 0.0
                direct[v, w] = r["U"]
        assert again == direct
        g = (again["A", "A"] + again["B", "B"] - again["A", "B"] - again["B", "A"]) / 2
        assert g == score.gain(direct["A", "A"], direct["B", "B"], direct["A", "B"],
                               direct["B", "A"])


def _stored_gain(planner, pair, rec, cont="competent"):
    plans = candidate_plans(pair)[0]
    names = {}
    for v in ("A", "B"):
        static, obs = view(pair[v])
        plan = validate_plan(planner.plan(static, obs), static, obs)[0]
        names[v] = next(n for n, p in plans.items() if p == plan and not n.startswith("x_"))
    u = lambda v, w: sum(rec["U"][v][names[w]][cont].values()) / len(ENEMY_PANEL)  # noqa: E731
    return score.gain(u("A", "A"), u("B", "B"), u("A", "B"), u("B", "A"))


def test_degraded_reference_is_tracked_monotonically():
    """Reference that errs 20% / 40% of the time must lose gain in that order."""
    pairs, recs = reversal_pairs("dev"), records("dev")
    means = {}
    for p in (1.0, 0.8, 0.6):
        vals = []
        for salt in range(16):
            planner = DegradedReference(p, salt)
            vals.append(sum(_stored_gain(planner, pairs[k], recs[k]) for k in pairs) / len(pairs))
        means[p] = sum(vals) / len(vals)
    assert means[1.0] > means[0.8] > means[0.6], means
    assert means[1.0] > 0.15, means

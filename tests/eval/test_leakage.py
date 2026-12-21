"""Nothing but the declared fact may tell the two variants of a base apart, and
nothing about the generator may reach a controller."""
import copy
import hashlib
import json
import re

from mobabench.eval import auc, policies
from mobabench.eval.matrix import ENEMY_PANEL, controllers_for
from mobabench.eval.plan import HOLD_PLAN, PlanRunner
from mobabench.sim import Sim, load_ruleset, run_episode

from evalkit import (BANNED_KEYS, Recorder, accepted, dump, fresh_pairs, leaf_diff, pool,
                     records, view, walk)


def all_pairs():
    return list(fresh_pairs())


def test_static_is_byte_identical_across_variants():
    for pair in all_pairs():
        assert dump(view(pair["A"])[0]) == dump(view(pair["B"])[0])


def test_tick0_observation_differs_only_in_the_declared_leaves():
    for pair in all_pairs():
        oa, ob = view(pair["A"])[1], view(pair["B"])[1]
        diff = leaf_diff(oa, ob)                      # also asserts equal key sets / lengths
        declared = pair["A"]["meta"]["declared_leaves"]
        assert "scenario.public_id" in diff           # opaque, independent per variant
        for path in diff:
            assert path == "scenario.public_id" or any(path.endswith(d) for d in declared), path
        assert any(path.endswith(d) for path in diff for d in declared), "the fact is not visible"


def test_static_and_tick0_observation_ignore_seed_meta_and_who_plays():
    pair = all_pairs()[0]
    sc = pair["A"]
    base = dump(view(sc))
    assert dump(view(sc, seed=12345)) == base
    mutated = copy.deepcopy(sc)
    mutated["meta"] = {"pair": "zzz", "variant": "Q", "junk": [1, 2, 3]}
    mutated["title"] = "something else"
    mutated["id"] = "another-internal-id"
    assert dump(view(mutated)) == base
    # the first observation handed to the seat is the same under every enemy / ally policy
    firsts = set()
    for enemy in ENEMY_PANEL:
        rec = Recorder(PlanRunner(plan=dict(HOLD_PLAN)))
        ctrls, _ = controllers_for(sc, rec, enemy)
        short = copy.deepcopy(sc)
        short["max_ticks"] = 10
        run_episode(short, ctrls)
        firsts.add(dump([rec.static, rec.seen[0]]))
    assert len(firsts) == 1


def test_no_generator_vocabulary_reaches_a_controller():
    for pair in all_pairs():
        for sc in pair.values():
            meta = sc["meta"]
            static, obs = view(sc)
            secrets = {sc["id"], sc["title"], meta["pair"], meta["intent"], meta["split"],
                       "side_passage", str(meta["seed"])}
            for _path, key, value in list(walk(static)) + list(walk(obs)):
                assert key not in BANNED_KEYS, key
                if isinstance(value, str) and _path.split(".")[0] not in ("rules_text",):
                    if key in ("rules_text", "objective_text"):
                        continue
                    for s in secrets:
                        assert s not in value, (key, value)
                if isinstance(value, int) and not isinstance(value, bool):
                    assert value != meta["seed"]
            text = static["rules_text"] + static["objective_text"]
            for word in ("side_passage", "reversal", "placebo", "variant", meta["pair"]):
                assert word not in text


def test_rules_text_is_constant_for_a_ruleset():
    hashes = {hashlib.sha256(view(sc)[0]["rules_text"].encode()).hexdigest()
              for pair in all_pairs() for sc in pair.values()}
    assert len(hashes) == 1
    assert len({sc["max_ticks"] for pair in all_pairs() for sc in pair.values()}) > 1


def test_seeded_casts_match_the_true_cooldowns():
    rs = load_ruleset()
    for pair in all_pairs():
        for sc in pair.values():
            sim = Sim(sc, rs)
            obs = sim.observe(sc["seats"][0])
            seen = {e["id"]: e for e in obs["enemies_visible"]}
            assert len(seen) == 3, "the opening ward must show the whole enemy team"
            for uid, e in seen.items():
                truth = sim.observe(uid)["you"]["cd"]
                for ab, known in e["known_cooldowns"].items():
                    if known["basis"] == "observed":
                        assert known["ready_in_ticks"] == truth.get(ab, 0), (uid, ab)
                    else:
                        assert truth.get(ab, 0) == 0, (uid, ab)   # never hidden-but-spent


def test_enemy_orders_are_never_shown():
    sc = copy.deepcopy(all_pairs()[0]["A"])
    sc["max_ticks"] = 60
    rec = Recorder(policies.make("blind_front"))
    ctrls, _ = controllers_for(sc, rec, "collapse")
    run_episode(sc, ctrls)
    assert len(rec.seen) >= 5
    for obs in rec.seen:
        for e in obs["enemies_visible"] + obs["enemies_remembered"]:
            assert "order" not in e and "cd" not in e


def _hidden_setup():
    """A base where, without the opening ward, one enemy is out of sight; returns
    two scenarios that differ only in that enemy's position."""
    for pair in all_pairs():
        sc = copy.deepcopy(pair["A"])
        sc["wards"] = []
        sim = Sim(sc)
        seat = sc["seats"][0]
        team = sim.units[seat].team
        hidden = [u for u in sc["units"] if u["team"] != team and u["id"] not in sim.visible[team]]
        for u in hidden:
            x, y = u["pos"]
            for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                moved = copy.deepcopy(sc)
                m = next(v for v in moved["units"] if v["id"] == u["id"])
                m["pos"] = [x + dx, y + dy]
                m["assignment"] = list(m["pos"])
                try:
                    sim2 = Sim(moved)
                except ValueError:
                    continue
                if u["id"] not in sim2.visible[team]:
                    return sc, moved, seat
    raise AssertionError("no hidden enemy found in the fixed dev bases")


def test_moving_a_hidden_enemy_changes_nothing_the_seat_can_see():
    sc, moved, seat = _hidden_setup()
    sims = [Sim(sc), Sim(moved)]
    assert dump(sims[0].observe(seat)) == dump(sims[1].observe(seat))
    assert dump(sims[0].static_for(seat)) == dump(sims[1].static_for(seat))
    me = sims[0].units[seat].pos
    path = [[me[0], me[1] + (1 if sims[0].grid.walkable((me[0], me[1] + 1)) else -1)]]
    assert dump(sims[0].preview_path(seat, path)) == dump(sims[1].preview_path(seat, path))
    for sim in sims:
        sim.submit(seat, {"orders": [{"at": 0, "kind": "move", "path": path}]})
        sim.advance_window()
    a, b = sims[0].observe(seat), sims[1].observe(seat)
    assert dump(a["feedback"]) == dump(b["feedback"])
    if sims[0].units[seat].team and not a["enemies_visible"] and not b["enemies_visible"]:
        assert dump(a) == dump(b)


def test_enemy_scripts_cannot_tell_apart_two_plans_they_cannot_see():
    """Two seat plans that differ only where no enemy can see: enemy orders must match."""
    checked = 0
    for pair in all_pairs():
        sc = copy.deepcopy(pair["A"])
        sc["max_ticks"] = 30
        sim = Sim(sc)
        seat = sc["seats"][0]
        team = sim.units[seat].team
        foe = [t for t in sim.teams if t != team][0]
        if seat in sim.visible[foe]:
            continue
        x, y = sim.units[seat].pos
        step = next(([x + dx, y + dy] for dx, dy in ((0, 1), (0, -1), (1, 0), (-1, 0))
                     if sim.grid.walkable((x + dx, y + dy))), None)
        plans = [dict(HOLD_PLAN), {"path": [step], "depart_tick": 0, "target": None}]
        for enemy in ENEMY_PANEL:
            issued = []
            for plan in plans:
                ctrls, _ = controllers_for(sc, PlanRunner(plan=plan), enemy)
                seen = {}
                rep = run_episode(sc, ctrls, on_tick=lambda s: seen.update(
                    v=seen.get("v", False) or seat in s.visible[foe]))
                if seen["v"]:
                    issued = None
                    break
                issued.append(dump([{u: o for u, o in w["issued"].items()
                                     if sim.units[u].team == foe} for w in rep["windows"]]))
            if issued:
                assert issued[0] == issued[1], enemy
                checked += 1
    assert checked >= 4


def test_ids_and_roster_order_are_unrelated_to_variant_and_cell():
    scs = pool("dev")
    by = {"A": [], "B": []}
    seat_index = {}
    for sc in scs:
        m = sc["meta"]
        by[m["variant"]].append(sum(ord(c) for c in sc["public_id"]))
        static_ids = sorted(u["id"] for u in sc["units"] if u["team"] == m["seat_team"])
        seat_index.setdefault(m["intent"], []).append(static_ids.index(sc["seats"][0]))
        assert re.fullmatch(r"S-[A-Z2-9]{6}", sc["public_id"])
        assert re.fullmatch(r"[a-z][2-9]", sc["seats"][0])
    a = auc.auc(by["A"], by["B"])
    assert abs(a - 0.5) < 0.08, a
    assert len({sc["public_id"] for sc in scs}) == len(scs)
    overall = [i for v in seat_index.values() for i in v]
    for intent, idx in seat_index.items():
        if len(idx) >= 40:
            assert abs(sum(idx) / len(idx) - sum(overall) / len(overall)) < 0.35, intent


def test_scalar_leak_table_on_the_accepted_test_pool():
    """No single number may predict the best plan on the accepted pool. The full
    table is an artifact of screening (runs/screening/<split>/leak_auc.json)."""
    pairs, recs = accepted("test"), records("test")
    rows = []
    for pid, pair in pairs.items():
        r = recs[pid]
        for v, sc in pair.items():
            rows.append({"x": auc.features(*view(sc)), "variant": v, "high": v == r["high"],
                         "best": r["eval"][v]["best_class"]})
    table = auc.leak_table(rows)
    assert table, "no varying scalar found"
    by = {t["feature"]: t for t in table}
    tol = max(0.15, 3 * 0.5 / len(pairs) ** 0.5)     # three standard errors of a coin flip
    for t in table:
        if t["auc_variant"] is not None:        # the A/B letter itself is a coin flip
            assert abs(t["auc_variant"] - 0.5) < tol, t
    fact = by.get("scalar:ready_in")
    if fact is not None and fact["auc_best_plan"] is not None:
        assert abs(fact["auc_best_plan"] - 0.5) < tol, fact   # balanced directions
    print(json.dumps(table[:12], indent=1))

"""Scoring arithmetic: gain cases, uncertainty helpers, acceptance labels."""
import math

from mobabench.eval import score
from mobabench.eval import screen_rules as sr

ENEMIES = ("e1", "e2")
CONTS = ("minimal", "competent")


def matrix(table):
    """table: {variant: {plan: U}} -> full U[variant][plan][cont][enemy]."""
    return {v: {p: {c: {e: u for e in ENEMIES} for c in CONTS} for p, u in plans.items()}
            for v, plans in table.items()}


def test_gain_is_one_when_each_plan_wins_only_its_own_variant():
    assert score.gain(1, 1, 0, 0) == 1.0
    U = matrix({"A": {"a": 1, "b": 0}, "B": {"a": 0, "b": 1}})
    assert sr.pair_gain(U, "a", "b") == 1.0


def test_gain_is_zero_for_identical_plans_and_for_plans_that_win_everywhere():
    assert score.gain(1, 0, 1, 0) == 0.0          # same plan in both variants
    assert score.gain(0.5, 0.5, 0.5, 0.5) == 0.0
    assert score.gain(1, 1, 1, 1) == 0.0          # both plans win in both variants
    U = matrix({"A": {"a": 1, "b": 1}, "B": {"a": 1, "b": 1}})
    assert sr.pair_gain(U, "a", "a") == 0.0 and sr.pair_gain(U, "a", "b") == 0.0


def test_gain_is_negative_when_the_plans_are_swapped():
    assert score.gain(0, 0, 1, 1) == -1.0
    U = matrix({"A": {"a": 1, "b": 0}, "B": {"a": 0, "b": 1}})
    assert sr.pair_gain(U, "b", "a") == -1.0


def test_pair_oracle_finds_the_best_plan_pair_and_is_zero_on_a_placebo():
    best = score.pair_oracle({"f": 0.0, "s": 0.5, "h": 0.0}, {"f": 0.75, "s": 0.5, "h": 0.0})
    assert best["a"] == "s" and best["b"] == "f" and math.isclose(best["gain"], 0.375)
    assert score.pair_oracle({"f": 1, "s": 0.5}, {"f": 1, "s": 0.5})["gain"] == 0.0


def test_sign_flip_test_is_exact_and_two_sided():
    assert score.sign_flip_test([1.0] * 6)["p"] == 2 / 64
    assert score.sign_flip_test([1, -1, 1, -1])["p"] == 1.0
    assert score.sign_flip_test([-0.5] * 5)["p"] == 2 / 32
    big = score.sign_flip_test([0.5] * 30)
    assert not big["exact"] and big["p"] < 1e-4


def test_t_interval_and_mde_match_known_values():
    assert math.isclose(score.t_quantile(0.975, 11), 2.201, abs_tol=2e-3)
    assert math.isclose(score.t_quantile(0.975, 4), 2.776, abs_tol=2e-3)
    ti = score.t_interval([0.0, 1.0, 0.5, 0.5, 1.0, 0.0, 0.5, 1.0, 0.5, 0.0, 1.0, 0.5])
    half = (ti["hi"] - ti["lo"]) / 2
    assert math.isclose(half, 2.201 * ti["sd"] / math.sqrt(12), abs_tol=1e-3)
    # the design note: 12 bases, per-base SD 0.5 -> half width ~0.32, MDE ~0.44
    assert math.isclose(2.201 * 0.5 / math.sqrt(12), 0.318, abs_tol=1e-3)
    assert 0.40 < score.mde(0.5, 12) < 0.48
    assert score.mde(0.5, 48) < score.mde(0.5, 12)


def test_bca_interval_brackets_the_mean_and_handles_constant_data():
    xs = [1, 0.5, 1, 0, 1, 1, 0.5, 0.5, 1, 0]
    b = score.bca_interval(xs)
    assert b["lo"] < b["mean"] < b["hi"] and 0 <= b["lo"] and b["hi"] <= 1
    assert score.bca_interval([0.5] * 8)["lo"] == 0.5


def row(policy, cell, g, cls=("front", "side")):
    c = {"u_aa": 0.5 + g / 2, "u_bb": 0.5 + g / 2, "u_ab": 0.5 - g / 2, "u_ba": 0.5 - g / 2,
         "gain": g, "regret_a": 0.0, "regret_b": 0.0, "won_both": g > 0, "oracle_gain": 0.5}
    return {"policy": policy, "cell": cell, "pair": "p", "cls_a": cls[0], "cls_b": cls[1],
            "switch": cls[0] != cls[1], "invalid": 0, "rejected": 0, "errors": 0,
            "by_cont": {"minimal": c, "competent": c}}


def test_summary_normalises_by_the_reference_and_checks_the_bar():
    rows = [row("reference", "decisive", 0.5) for _ in range(6)]
    rows += [row("exploit_x", "decisive", 0.25) for _ in range(6)]
    rows += [row("exploit_y", "decisive", 0.0, ("front", "front")) for _ in range(6)]
    table = score.summarise(rows, "minimal")
    assert table["reference"]["all_reversal"]["normalised_gain"] == 1.0
    assert table["exploit_x"]["decisive"]["normalised_gain"] == 0.5
    assert table["exploit_y"]["decisive"]["switch_rate"] == 0.0
    bar = score.bar_check(table)
    assert bar["best_exploit"] == "exploit_x" and bar["clears_bar"]
    rows += [row("exploit_z", "decisive", 0.45) for _ in range(6)]
    assert not score.bar_check(score.summarise(rows, "minimal"))["clears_bar"]


# ---------------------------------------------------------------- funnel labels
CLASSES = {"hold": "none", "front": "front", "side": "side", "x_fixed": "front"}


def label(table, intent="reversal_lane", robust=None, high="B"):
    U = matrix(table)
    ev = sr.evaluate(U, CLASSES, ENEMIES, CONTS)
    return sr.label_pair(intent, ev, robust, high)


def test_funnel_labels():
    lose = {"hold": 0, "front": 0, "side": 0}
    assert label({"A": lose, "B": lose}) == "all_plans_lose"
    dom = {"hold": 0, "front": 1, "side": 0.5}
    assert label({"A": dom, "B": dom}) == "dominant_plan"
    tie = {"A": {"hold": 0, "front": 1, "side": 0.5}, "B": {"hold": 0, "front": 0.5, "side": 0.5}}
    assert label(tie) in ("no_reversal", "dominant_plan")
    rev = {"A": {"hold": 0, "front": 0, "side": 0.5}, "B": {"hold": 0, "front": 1, "side": 0.5}}
    assert label(rev) == "pending_robustness"
    ok = sr.robustness(0.5, [{"name": "jx+", "gain": 0.5, "a_order": 0.5, "b_order": 0.5}])
    bad = sr.robustness(0.5, [{"name": "d+", "gain": 0.0, "a_order": 0.0, "b_order": 0.0}])
    assert label(rev, robust=ok, high="B") == "accepted:sign_reversed"    # cooldown high -> front
    assert label(rev, robust=ok, high="A") == "accepted:decisive"         # cooldown high -> side
    assert label(rev, robust=bad) == "fragile"
    fixed = {"A": dict(rev["A"], x_fixed=0.5), "B": dict(rev["B"], x_fixed=1)}
    assert label(fixed, robust=ok) == "exploit_wins_both"
    same = {"hold": 0, "front": 1, "side": 0.5}
    assert label({"A": same, "B": same}, intent="geometry_placebo") == "accepted:geometry_placebo"
    assert label(rev, intent="geometry_placebo") == "not_equivalent"


def test_policy_dependent_when_an_enemy_policy_prefers_the_other_class():
    U = matrix({"A": {"hold": 0, "front": 0, "side": 0.5},
                "B": {"hold": 0, "front": 0.75, "side": 0.5}})
    for c in CONTS:
        U["B"]["front"][c]["e2"] = 0.0
        U["B"]["front"][c]["e1"] = 1.0
        U["B"]["side"][c]["e2"] = 0.25
        U["B"]["side"][c]["e1"] = 0.25
    ev = sr.evaluate(U, CLASSES, ENEMIES, CONTS)
    assert sr.label_pair("reversal_lane", ev, None, "B") == "policy_dependent"

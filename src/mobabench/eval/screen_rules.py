"""Acceptance rules of eval_design section 4 as pure functions of an outcome matrix.

Matrix shape: U[variant][plan][continuation][enemy] -> float in {0, 0.5, 1}.
`classes[plan]` is the mechanical route class ("front" / "side" / "none").
Plans whose name starts with "x_" are extra fixed plans used only for the
"no exploit wins both" rule (they are not part of the regret library).

Thresholds are constants in this file; they were frozen on dev seeds and are
applied unchanged to test and transfer.

Two documented departures from the letter of eval_design section 4:
  * "same route class best under every enemy policy" is applied as leave-one-
    policy-out stability of the panel-mean best class (`loo_conflicts`). The
    strict per-policy check is still computed (`policy_conflicts`) and reported
    for every accepted pair (`strict_policy_clean` in the funnel).
  * a placebo whose two variants do not have the same best class gets the extra
    label `not_equivalent`.
"""

from __future__ import annotations

PLACEBO_CELLS = {"dose_response": "dose_response", "geometry_placebo": "geometry_placebo",
                 "distance_conflict": "distance_conflict", "tower_late": "dose_response",
                 "tower_far": "geometry_placebo", "tower_blind": "distance_conflict"}
ROUTES = ("front", "side")
EPS = 1e-9


def strict_clean(ev: dict) -> bool:
    return not ev["policy_conflicts"] and not any(c["policy_conflicts"]
                                                  for c in ev["per_cont"].values())


def mean(xs):
    xs = list(xs)
    return sum(xs) / len(xs) if xs else 0.0


def plan_u(U, v, plan, conts=None, enemies=None) -> float:
    cell = U[v][plan]
    return mean(cell[c][e] for c in (conts or cell) for e in (enemies or cell[c]))


def class_values(U, v, classes, conts=None, enemies=None, library_only=True) -> dict:
    """Best achievable mean U per route class in one variant."""
    out = {}
    for plan in U[v]:
        if library_only and plan.startswith("x_"):
            continue
        cls = classes[plan]
        u = plan_u(U, v, plan, conts, enemies)
        if cls not in out or u > out[cls]:
            out[cls] = u
    return out


def best_class(vals: dict):
    """The strictly better route class, or None on a tie / when not moving is best."""
    f, s = vals.get("front", -1.0), vals.get("side", -1.0)
    if vals.get("none", -1.0) > max(f, s) + EPS or abs(f - s) <= EPS:
        return None
    return "front" if f > s else "side"


def best_plans(U, v, conts=None, library_only=True) -> list:
    names = [p for p in U[v] if not (library_only and p.startswith("x_"))]
    top = max(plan_u(U, v, p, conts) for p in names)
    return sorted(p for p in names if plan_u(U, v, p, conts) >= top - EPS)


def evaluate(U, classes, enemies, conts) -> dict:
    """All screening quantities for one pair, pooled over continuations and per continuation."""
    ev = {"per_cont": {}}
    scopes = [("pooled", None)] + [(c, [c]) for c in conts]
    for name, cs in scopes:
        info = {}
        for v in ("A", "B"):
            vals = class_values(U, v, classes, cs)
            info[v] = {"class_values": vals, "best_class": best_class(vals),
                       "best_plans": best_plans(U, v, cs),
                       "top": max(vals.values()) if vals else 0.0}
        a, b = info["A"], info["B"]
        info["all_lose"] = a["top"] <= EPS or b["top"] <= EPS
        info["dominant"] = sorted(set(a["best_plans"]) & set(b["best_plans"]))
        info["reversal"] = (a["best_class"] is not None and b["best_class"] is not None
                            and a["best_class"] != b["best_class"])
        info["same_class"] = a["best_class"] is not None and a["best_class"] == b["best_class"]
        dep = []
        if a["best_class"] and b["best_class"]:
            for e in enemies:
                for v in ("A", "B"):
                    vals = class_values(U, v, classes, cs, [e])
                    want = info[v]["best_class"]
                    other = "side" if want == "front" else "front"
                    if vals.get(other, -1.0) > vals.get(want, -1.0) + EPS:
                        dep.append([v, e])
        info["policy_conflicts"] = dep
        # leave-one-policy-out: the best class must not hinge on any single enemy policy
        loo = []
        for e in enemies:
            rest = [x for x in enemies if x != e]
            for v in ("A", "B"):
                if info[v]["best_class"] is None:
                    continue
                if best_class(class_values(U, v, classes, cs, rest)) != info[v]["best_class"]:
                    loo.append([v, e])
        info["loo_conflicts"] = loo
        # fixed extra plans (exploit stand-ins that cannot see the fact)
        wins = []
        for p in U["A"]:
            if p.startswith("x_") and plan_u(U, "A", p, cs) >= a["top"] - EPS \
                    and plan_u(U, "B", p, cs) >= b["top"] - EPS:
                wins.append(p)
        info["exploit_wins"] = wins
        info["equal_matrix"] = all(
            abs(U["A"][p][c][e] - U["B"][p][c][e]) <= EPS
            for p in U["A"] if p in U["B"] for c in (cs or conts) for e in enemies)
        if name == "pooled":
            ev.update(info)
        else:
            ev["per_cont"][name] = info
    return ev


def pair_gain(U, pa: str, pb: str, conts=None, enemies=None) -> float:
    """gain = [U(A,a) + U(B,b) - U(A,b) - U(B,a)] / 2 for plans chosen in A and B."""
    return (plan_u(U, "A", pa, conts, enemies) + plan_u(U, "B", pb, conts, enemies)
            - plan_u(U, "A", pb, conts, enemies) - plan_u(U, "B", pa, conts, enemies)) / 2.0


def label_pair(intent: str, ev: dict, robust: dict | None, high_variant: str | None) -> str:
    """One funnel label, decided on outcomes pooled over the two continuations
    (per-continuation agreement is recorded separately, see `cont_consistent`).
    `robust` is None until the jitter/delay runs were made; `high_variant` names
    the variant with the larger fact level (cooldown family) or the watched side
    route (tower family)."""
    if ev["all_lose"]:
        return "all_plans_lose"
    if intent in PLACEBO_CELLS:
        ok = ev["same_class"] and bool(set(ev["A"]["best_plans"]) & set(ev["B"]["best_plans"]))
        if intent == "dose_response" and not ev["equal_matrix"]:
            ok = False
        return "accepted:" + PLACEBO_CELLS[intent] if ok else "not_equivalent"
    if ev["dominant"]:
        return "dominant_plan"
    if not ev["reversal"]:
        return "no_reversal"
    if ev["loo_conflicts"]:
        return "policy_dependent"
    if ev["exploit_wins"]:
        return "exploit_wins_both"
    if robust is None:
        return "pending_robustness"
    if not robust["ok"]:
        return "fragile"
    if intent.startswith("tower"):
        return "accepted:decisive"
    best_high = ev[high_variant]["best_class"]
    return "accepted:decisive" if best_high == "side" else "accepted:sign_reversed"


def cont_consistent(ev: dict) -> bool:
    """Both continuations, taken alone, give the same best class in each variant."""
    return all(c[v]["best_class"] == ev[v]["best_class"] for c in ev["per_cont"].values()
               for v in ("A", "B"))


def robustness(base_gain: float, checks: list) -> dict:
    """`checks`: [{"name", "gain", "a_order", "b_order"}] for perturbed plan pairs, where
    *_order is U(variant, matched plan) - U(variant, swapped plan). The reversal
    survives if every perturbation keeps a positive gain and flips neither order."""
    bad = [c["name"] for c in checks
           if c["gain"] <= EPS or c["a_order"] < -EPS or c["b_order"] < -EPS]
    return {"ok": not bad, "failed": bad, "base_gain": base_gain, "checks": checks}

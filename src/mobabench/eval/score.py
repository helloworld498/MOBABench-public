"""Scoring for the one-decision test (pure functions; no simulation here).

    U      terminal utility on the declared objective: win 1, draw 0.5, loss 0,
           averaged over the enemy panel
    gain   [U(A,a) + U(B,b) - U(A,b) - U(B,a)] / 2 for plans a, b chosen in A, B
    regret max_p U(W,p) - U(W,chosen) against the plan library
Uncertainty is always over base situations (pairs), never over episodes.

    python scripts/mb.py score runs/batches/<name>          prints the tables
"""
from __future__ import annotations

import argparse
import itertools
import json
import math
import random
from pathlib import Path
from statistics import NormalDist

EPS = 1e-9
REVERSAL_CELLS = ("decisive", "sign_reversed")


def mean(xs) -> float:
    xs = list(xs)
    return sum(xs) / len(xs) if xs else float("nan")


def sd(xs) -> float:
    xs = list(xs)
    if len(xs) < 2:
        return float("nan")
    m = mean(xs)
    return math.sqrt(sum((x - m) ** 2 for x in xs) / (len(xs) - 1))


def gain(u_aa: float, u_bb: float, u_ab: float, u_ba: float) -> float:
    """u_xy = U(variant X, plan chosen in variant Y)."""
    return (u_aa + u_bb - u_ab - u_ba) / 2.0


def pair_oracle(u_a: dict, u_b: dict) -> dict:
    """Mirror-the-diff upper bound: the best gain any pair of library plans can
    reach when both variants are known. `u_x`: {plan: U(variant X, plan)}.
    Not a legal controller; reported as the ceiling of pair leakage."""
    best = None
    for pa, pb in itertools.product(sorted(u_a), sorted(u_b)):
        if pa not in u_b or pb not in u_a:
            continue
        g = gain(u_a[pa], u_b[pb], u_a[pb], u_b[pa])
        u = u_a[pa] + u_b[pb]                  # ties in gain go to the higher utility
        if best is None or (g, u) > (best["gain"] + EPS, -1) \
                or (abs(g - best["gain"]) <= EPS and u > best["u"] + EPS):
            best = {"gain": g, "a": pa, "b": pb, "u": u}
    return best or {"gain": 0.0, "a": None, "b": None, "u": 0.0}


# ------------------------------------------------------------------ uncertainty
def sign_flip_test(xs, exact_limit: int = 20, draws: int = 200000, seed: int = 7) -> dict:
    """Two-sided sign-flip permutation test of mean(xs) = 0 over base situations.
    Exact enumeration up to `exact_limit` bases, seeded Monte Carlo above."""
    xs = [float(x) for x in xs]
    n = len(xs)
    if n == 0:
        return {"n": 0, "p": float("nan"), "exact": True}
    obs = abs(sum(xs))
    if n <= exact_limit:
        hits = 0
        for signs in itertools.product((1, -1), repeat=n):
            if abs(sum(s * x for s, x in zip(signs, xs))) >= obs - EPS:
                hits += 1
        return {"n": n, "p": hits / float(2 ** n), "exact": True}
    rng = random.Random(seed)
    hits = 0
    for _ in range(draws):
        if abs(sum(x if rng.random() < 0.5 else -x for x in xs)) >= obs - EPS:
            hits += 1
    return {"n": n, "p": (hits + 1) / float(draws + 1), "exact": False}


def _t_cdf(t: float, df: int) -> float:
    """Student t CDF by Simpson integration of the density (no scipy needed)."""
    if t == 0:
        return 0.5
    c = math.exp(math.lgamma((df + 1) / 2.0) - math.lgamma(df / 2.0)) / math.sqrt(df * math.pi)
    n = 2000
    h = abs(t) / n
    f = lambda x: c * (1 + x * x / df) ** (-(df + 1) / 2.0)   # noqa: E731
    s = f(0) + f(abs(t))
    for i in range(1, n):
        s += f(i * h) * (4 if i % 2 else 2)
    area = s * h / 3.0
    return 0.5 + area if t > 0 else 0.5 - area


def t_quantile(p: float, df: int) -> float:
    lo, hi = -200.0, 200.0
    for _ in range(80):
        mid = (lo + hi) / 2.0
        if _t_cdf(mid, df) < p:
            lo = mid
        else:
            hi = mid
    return (lo + hi) / 2.0


def t_interval(xs, conf: float = 0.95) -> dict:
    xs = list(xs)
    n = len(xs)
    if n < 2:
        return {"n": n, "mean": mean(xs), "lo": float("nan"), "hi": float("nan"), "sd": sd(xs)}
    m, s = mean(xs), sd(xs)
    half = t_quantile(1 - (1 - conf) / 2.0, n - 1) * s / math.sqrt(n)
    return {"n": n, "mean": m, "lo": m - half, "hi": m + half, "sd": s}


def bca_interval(xs, conf: float = 0.95, draws: int = 5000, seed: int = 11) -> dict:
    """Bias-corrected and accelerated bootstrap interval for the mean over bases."""
    xs = list(xs)
    n = len(xs)
    m = mean(xs)
    if n < 3 or max(xs) - min(xs) < EPS:
        return {"n": n, "mean": m, "lo": m, "hi": m, "degenerate": True}
    rng = random.Random(seed)
    boots = sorted(mean(xs[rng.randrange(n)] for _ in range(n)) for _ in range(draws))
    nd = NormalDist()
    below = sum(1 for b in boots if b < m) + 0.5 * sum(1 for b in boots if abs(b - m) < EPS)
    frac = min(max(below / draws, 1.0 / draws), 1 - 1.0 / draws)
    z0 = nd.inv_cdf(frac)
    total = sum(xs)
    jack = [(total - x) / (n - 1) for x in xs]
    jm = mean(jack)
    num = sum((jm - j) ** 3 for j in jack)
    den = 6.0 * (sum((jm - j) ** 2 for j in jack) ** 1.5)
    acc = num / den if den > EPS else 0.0
    out = {"n": n, "mean": m}
    for key, q in (("lo", (1 - conf) / 2.0), ("hi", 1 - (1 - conf) / 2.0)):
        z = nd.inv_cdf(q)
        adj = nd.cdf(z0 + (z0 + z) / (1 - acc * (z0 + z)))
        idx = min(draws - 1, max(0, int(math.floor(adj * draws))))
        out[key] = boots[idx]
    return out


def mde(sd_per_base: float, n: int, alpha: float = 0.05, power: float = 0.8) -> float:
    """Minimum detectable mean per-base gain for a two-sided one-sample t test."""
    if n < 2:
        return float("nan")
    return (t_quantile(1 - alpha / 2.0, n - 1) + t_quantile(power, n - 1)) * sd_per_base \
        / math.sqrt(n)


# ----------------------------------------------------------------------- tables
def summarise(rows: list, continuation: str, reference: str = "reference") -> dict:
    """Per policy x cell table from batch rows (see batch.py for the row shape)."""
    by = {}
    for r in rows:
        by.setdefault(r["policy"], {}).setdefault(r["cell"], []).append(r)
        by[r["policy"]].setdefault("all_reversal", [])
        if r["cell"] in REVERSAL_CELLS:
            by[r["policy"]]["all_reversal"].append(r)
    ref_gain = {}
    for cell, rs in by.get(reference, {}).items():
        ref_gain[cell] = mean(x["by_cont"][continuation]["gain"] for x in rs) if rs else None
    out = {}
    for policy, cells in sorted(by.items()):
        out[policy] = {}
        for cell, rs in sorted(cells.items()):
            if not rs:
                continue
            c = [x["by_cont"][continuation] for x in rs]
            gains = [x["gain"] for x in c]
            row = {
                "n": len(rs),
                "U": mean((x["u_aa"] + x["u_bb"]) / 2.0 for x in c),
                "regret": mean((x["regret_a"] + x["regret_b"]) / 2.0 for x in c),
                "switch_rate": mean(1.0 if x["switch"] else 0.0 for x in rs),
                "won_both": mean(1.0 if x["won_both"] else 0.0 for x in c),
                "invalid_plans": sum(x["invalid"] for x in rs),
                "rejected_orders": sum(x["rejected"] for x in rs),
                "controller_errors": sum(x["errors"] for x in rs),
                "timeouts": sum(x.get("timeouts", 0) for x in rs),
            }
            if cell in REVERSAL_CELLS or cell == "all_reversal":
                ti = t_interval(gains)
                bc = bca_interval(gains)
                row.update({"gain": ti["mean"], "gain_sd": ti["sd"],
                            "gain_t95": [ti["lo"], ti["hi"]], "gain_bca95": [bc["lo"], bc["hi"]],
                            "p_sign_flip": sign_flip_test(gains)["p"],
                            "oracle_gain": mean(x["oracle_gain"] for x in c)})
                rg = ref_gain.get(cell)
                row["normalised_gain"] = (row["gain"] / rg) if rg and abs(rg) > EPS else None
            table = {}
            for x in rs:
                key = "%s->%s" % (x["cls_a"], x["cls_b"])
                table[key] = table.get(key, 0) + 1
            row["route_classes_A->B"] = table
            out[policy][cell] = row
    return out


def bar_check(summary: dict, reference: str = "reference", margin: float = 0.25) -> dict:
    """eval_design 6.3: the best exploit must sit >= `margin` normalised gain
    below the reference on the reversal cells."""
    ref = summary.get(reference, {}).get("all_reversal")
    best = None
    for policy, cells in summary.items():
        row = cells.get("all_reversal")
        if not policy.startswith("exploit_") or row is None or row.get("normalised_gain") is None:
            continue
        if best is None or row["normalised_gain"] > best[1]:
            best = (policy, row["normalised_gain"])
    ok = ref is not None and ref.get("gain", 0) > EPS and best is not None \
        and best[1] <= 1.0 - margin
    return {"reference_gain": ref.get("gain") if ref else None,
            "reference_n": ref.get("n") if ref else 0,
            "best_exploit": best[0] if best else None,
            "best_exploit_normalised_gain": best[1] if best else None,
            "margin_required": margin, "clears_bar": bool(ok)}


def format_table(summary: dict, cells=None) -> str:
    lines = []
    head = "%-30s %-18s %3s %6s %7s %15s %7s %6s %6s %6s %6s" % (
        "policy", "cell", "n", "U", "gain", "t95", "p", "norm", "regret", "switch", "both")
    lines.append(head)
    lines.append("-" * len(head))
    for policy, by_cell in summary.items():
        for cell, r in by_cell.items():
            if cells and cell not in cells:
                continue
            g = r.get("gain")
            ci = r.get("gain_t95")
            ng = r.get("normalised_gain")
            lines.append("%-30s %-18s %3d %6.3f %7s %15s %7s %6s %6.3f %6.2f %6.2f" % (
                policy[:30], cell[:18], r["n"], r["U"],
                "" if g is None else "%+.3f" % g,
                "" if not ci or math.isnan(ci[0]) else "[%+.2f,%+.2f]" % tuple(ci),
                "" if g is None else "%.4f" % r["p_sign_flip"],
                "" if ng is None else "%.2f" % ng,
                r["regret"], r["switch_rate"], r["won_both"]))
    return "\n".join(lines)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="mb.py score", description="Print the score tables of a batch")
    ap.add_argument("batch", help="runs/batches/<name> directory or its results.json")
    ap.add_argument("--continuation", default=None)
    ap.add_argument("--cells", nargs="*", default=None)
    args = ap.parse_args(argv)
    path = Path(args.batch)
    if path.is_dir():
        path = path / "results.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    for cont in ([args.continuation] if args.continuation else data["continuations"]):
        summary = summarise(data["rows"], cont)
        print("\n== %s | continuation: %s ==" % (data.get("name"), cont))
        print(format_table(summary, args.cells))
        print("bar (6.3):", json.dumps(bar_check(summary)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

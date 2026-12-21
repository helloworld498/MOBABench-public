"""Generate and screen candidate base situations (scripted, offline).

    python scripts/mb.py screen --split dev --count 300 [--start 0] [--workers 16]

Every candidate is kept. Outputs under runs/screening/<split>/:
  candidates.jsonl   one record per candidate: parameters, arithmetic, plans,
                     full plan x variant x continuation x enemy outcome matrix,
                     robustness runs, funnel label
  pool.json          every generated scenario (accepted or not)
  funnel.json        counts per label / intent / cell, generator failures,
                     parameter histograms for accepted vs rejected, timings
and the accepted, balanced set to config/scenarios/generated/<split>.json.
"""
from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import multiprocessing as mp
import os
import time
from pathlib import Path

from mobabench.sim import Sim, load_ruleset

from . import auc as leak
from .proc import full_speed
from . import screen_rules as sr
from .gen_side_passage import SPLITS, build_candidate
from .library import Situation, build_library, nearest_plan, plan_class
from .matrix import CONTINUATIONS, ENEMY_PANEL, run_plan, seat_of
from .plan import validate_plan
from .select import funnel_summary, select_balanced

ROOT = Path(__file__).resolve().parents[3]
OUT_DIR = ROOT / "runs" / "screening"
GEN_DIR = ROOT / "config" / "scenarios" / "generated"
JITTERS = (("jx+", (1, 0)), ("jx-", (-1, 0)), ("jy+", (0, 1)), ("jy-", (0, -1)))
DELAY = 5


def open_saved(path: Path):
    """Open a screening artifact for reading, or its .gz copy if only that exists."""
    packed = path.with_name(path.name + ".gz")
    if not path.exists() and packed.exists():
        return gzip.open(packed, "rt", encoding="utf-8")
    return open(path, encoding="utf-8")


def opening_view(sc: dict, ruleset=None):
    """(static, tick-0 observation) of the scored seat. Harness-side helper."""
    sim = Sim(sc, ruleset)
    seat = seat_of(sc)
    return sim.static_for(seat), sim.observe(seat)


def candidate_plans(pair: dict, ruleset=None):
    """Library + extra fixed plans that are legal in both variants.

    Returns (plans, classes, dropped). A plan built differently in the two
    variants (the watchtower can block a cell) is kept once per variant.
    """
    views = {v: opening_view(sc, ruleset) for v, sc in pair.items()}
    built = {}
    for v, (static, obs) in views.items():
        sit = Situation(static, obs)
        lib = build_library(static, obs, sit)
        lib["x_nearest"] = nearest_plan(static, obs, sit)
        mates = [u for u in static.get("opening_assignments", {}) if u != static["your_unit"]]
        if mates:
            lib["x_copy_ally"] = {"path": [static["opening_assignments"][sorted(mates)[0]]],
                                  "depart_tick": 0, "target": None}
        built[v] = lib
    plans, classes, dropped = {}, {}, []
    for name in sorted(set(built["A"]) | set(built["B"])):
        pa, pb = built["A"].get(name), built["B"].get(name)
        for tag, plan, home in (("", pa, "A"),) if pa == pb else (("@A", pa, "A"), ("@B", pb, "B")):
            if plan is None:
                continue
            if any(validate_plan(plan, *views[v])[0] is None for v in views):
                dropped.append(name + tag)
                continue
            plans[name + tag] = plan
            classes[name + tag] = plan_class(*views[home], plan)
    return plans, classes, dropped, views


def perturb(plan: dict, view, shift=None, delay: int = 0) -> dict:
    """Shift every waypoint by `shift` where the result is still a legal path of
    the same route class (a waypoint pushed out of a gate would be another plan,
    not a jittered one)."""
    static, obs = view
    out = {"path": [list(c) for c in plan["path"]], "depart_tick": plan["depart_tick"] + delay,
           "target": plan["target"]}
    if shift:
        cls = plan_class(static, obs, plan)
        for i, c in enumerate(out["path"]):
            trial = [list(x) for x in out["path"]]
            trial[i] = [c[0] + shift[0], c[1] + shift[1]]
            moved = dict(out, path=trial)
            if validate_plan(moved, static, obs)[0] is not None \
                    and plan_class(static, obs, moved) == cls:
                out["path"] = trial
    return out


def run_matrix(pair, plans, ruleset=None):
    U, D = {}, {}
    for v, sc in pair.items():
        U[v], D[v] = {}, {}
        for name, plan in plans.items():
            U[v][name], D[v][name] = {}, {}
            for cont in CONTINUATIONS:
                U[v][name][cont], D[v][name][cont] = {}, {}
                for enemy in ENEMY_PANEL:
                    r = run_plan(sc, plan, enemy, cont, ruleset=ruleset)
                    U[v][name][cont][enemy] = r["U"]
                    d = r["diag"]
                    D[v][name][cont][enemy] = [d.get("seat_dead"), d.get("carry_dead"),
                                               d.get("seat_stunned"), r["rejected"], r["errors"]]
    return U, D


def robustness_runs(pair, plans, ev, views, base_u, ruleset=None) -> dict:
    """Re-run the two matched plans under +/-1 cell waypoint jitter and +/-5 tick delay."""
    cls_a, cls_b = ev["A"]["best_class"], ev["B"]["best_class"]
    cl = {p: plan_class(*views["A"], plans[p]) for p in plans}
    pa = next(p for p in ev["A"]["best_plans"] if cl[p] == cls_a)
    pb = next(p for p in ev["B"]["best_plans"] if cl[p] == cls_b)
    variants = [(n, s, 0) for n, s in JITTERS] + [("d+", None, DELAY)]
    if min(plans[pa]["depart_tick"], plans[pb]["depart_tick"]) >= DELAY:
        variants.append(("d-", None, -DELAY))
    checks = []
    for name, shift, delay in variants:
        two = {"a": perturb(plans[pa], views["A"], shift, delay),
               "b": perturb(plans[pb], views["B"], shift, delay)}
        if any(validate_plan(two[k], *views[v])[0] is None for k in two for v in views):
            checks.append({"name": name, "gain": 0.0, "a_order": -1.0, "b_order": -1.0,
                           "note": "illegal_in_one_variant"})
            continue
        U, _ = run_matrix(pair, two, ruleset)
        checks.append({"name": name, "gain": sr.pair_gain(U, "a", "b"),
                       "a_order": sr.plan_u(U, "A", "a") - sr.plan_u(U, "A", "b"),
                       "b_order": sr.plan_u(U, "B", "b") - sr.plan_u(U, "B", "a")})
    out = sr.robustness(sr.pair_gain(base_u, pa, pb), checks)
    out["plans"] = {"a": pa, "b": pb}
    return out


def high_variant(cand: dict) -> str:
    """Variant with the larger cooldown level (cooldown family) or the first
    listed tower position, i.e. the one built to watch the side route."""
    la, lb = cand["levels"]["A"], cand["levels"]["B"]
    if cand["fact"] == "cooldown":
        return "A" if la > lb else "B"
    first = {"tower_reversal": "corridor", "tower_far": "corridor", "tower_late": "exit",
             "tower_blind": "front"}[cand["intent"]]
    return "A" if la == first else "B"


def screen_candidate(seed: int, split: str, intent: str | None = None, keep_scenarios=True):
    """Generate one candidate, run its outcome matrix, label it. Never raises on a
    bad candidate; engine or policy exceptions are recorded as `invalid`."""
    t0 = time.perf_counter()
    try:
        cand = build_candidate(seed, split, intent)
    except Exception as exc:    # a generator failure is recorded, never fatal
        cand = {"seed": seed, "split": split, "intent": intent or "unknown", "fact": None,
                "ok": False, "tries": 0, "try_reasons": {},
                "reason": "generator_exception:%s:%s" % (type(exc).__name__, str(exc)[:120])}
    rec = {k: cand.get(k) for k in ("seed", "split", "intent", "fact", "ok", "reason", "tries",
                                    "try_reasons", "levels", "params", "arith")}
    rec["gen_s"] = round(time.perf_counter() - t0, 3)
    scenarios = []
    if not cand["ok"]:
        rec["label"] = "invalid"
        return rec, scenarios
    pair = cand["scenarios"]
    scenarios = [pair["A"], pair["B"]]
    rec["ids"] = {v: pair[v]["id"] for v in pair}
    rec["public_ids"] = {v: pair[v]["public_id"] for v in pair}
    rec["high"] = high_variant(cand)
    ruleset = load_ruleset()
    try:
        plans, classes, dropped, views = candidate_plans(pair, ruleset)
        U, D = run_matrix(pair, plans, ruleset)
        ev = sr.evaluate(U, classes, ENEMY_PANEL, CONTINUATIONS)
        label = sr.label_pair(cand["intent"], ev, None, rec["high"])
        robust = None
        if label == "pending_robustness":
            robust = robustness_runs(pair, plans, ev, views, U, ruleset)
            label = sr.label_pair(cand["intent"], ev, robust, rec["high"])
        rec.update({"plans": plans, "classes": classes, "dropped_plans": dropped, "U": U,
                    "diag": D, "eval": ev, "robust": robust, "label": label,
                    "episode_errors": sum(x[4] for v in D for p in D[v] for c in D[v][p]
                                          for x in D[v][p][c].values())})
    except Exception as exc:   # an engine or policy failure is a result, not a crash
        rec["label"] = "invalid"
        rec["reason"] = "exception:%s:%s" % (type(exc).__name__, str(exc)[:160])
    rec["total_s"] = round(time.perf_counter() - t0, 3)
    return rec, (scenarios if keep_scenarios else [])


def _work(args):
    return screen_candidate(*args)


def run_split(split: str, start: int, count: int, workers: int, intent: str | None = None):
    seed0 = SPLITS[split]["seed0"]
    jobs = [(seed0 + i, split, intent) for i in range(start, start + count)]
    if workers <= 1:
        results = [_work(j) for j in jobs]
    else:
        with mp.Pool(workers, initializer=full_speed) as pool:
            results = pool.map(_work, jobs, chunksize=1)
    return [r for r, _ in results], [s for _, ss in results for s in ss]


def write_outputs(split: str, records: list, scenarios: list, elapsed: float, argv) -> dict:
    out = OUT_DIR / split
    out.mkdir(parents=True, exist_ok=True)
    with open(out / "candidates.jsonl", "w", encoding="utf-8") as fh:
        for r in records:
            fh.write(json.dumps(r, separators=(",", ":"), sort_keys=True) + "\n")
    (out / "pool.json").write_text(json.dumps({"scenarios": scenarios}, separators=(",", ":")),
                                   encoding="utf-8")
    selection = select_balanced(records)
    chosen = set(selection["selected"])
    accepted = [s for s in scenarios if s["meta"]["pair"] in chosen]
    for s in accepted:
        s["meta"]["cell"] = selection["cells"][s["meta"]["pair"]]
    GEN_DIR.mkdir(parents=True, exist_ok=True)
    (GEN_DIR / ("%s.json" % split)).write_text(
        json.dumps({"scenarios": accepted}, indent=1), encoding="utf-8")
    by_pair = {r["ids"]["A"].rsplit("-", 1)[0]: r for r in records if r.get("ids")}
    rows = []
    for sc in accepted:
        rec, v = by_pair[sc["meta"]["pair"]], sc["meta"]["variant"]
        rows.append({"x": leak.features(*opening_view(sc)), "variant": v,
                     "high": v == rec["high"], "best": rec["eval"][v]["best_class"]})
    (out / "leak_auc.json").write_text(json.dumps(
        {"n_variants": len(rows), "table": leak.leak_table(rows)}, indent=1), encoding="utf-8")
    summary = funnel_summary(records, selection)
    summary.update({"split": split, "elapsed_s": round(elapsed, 1), "args": list(argv),
                    "ruleset_hash": load_ruleset()["hash"], "enemy_panel": list(ENEMY_PANEL),
                    "continuations": list(CONTINUATIONS)})
    (out / "funnel.json").write_text(json.dumps(summary, indent=1, sort_keys=True),
                                     encoding="utf-8")
    (out / "selection.json").write_text(json.dumps(selection, indent=1, sort_keys=True),
                                        encoding="utf-8")
    files = {"accepted": GEN_DIR / ("%s.json" % split), "pool": out / "pool.json",
             "candidates": out / "candidates.jsonl"}
    manifest = {"split": split, "seed0": SPLITS[split]["seed0"],
                "seeds": [records[0]["seed"], records[-1]["seed"]] if records else [],
                "ruleset_hash": summary["ruleset_hash"], "candidates": len(records),
                "accepted_pairs": len(chosen),
                "sha256": {k: hashlib.sha256(p.read_bytes()).hexdigest()
                           for k, p in files.items()}}
    (out / "manifest.json").write_text(json.dumps(manifest, indent=1), encoding="utf-8")
    summary["manifest_sha256"] = manifest["sha256"]["accepted"]
    return summary


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="mb.py screen", description=__doc__.split("\n")[0])
    ap.add_argument("--split", choices=sorted(SPLITS), default="dev")
    ap.add_argument("--start", type=int, default=0)
    ap.add_argument("--count", type=int, default=200)
    ap.add_argument("--workers", type=int, default=max(1, (os.cpu_count() or 2) - 2))
    ap.add_argument("--intent", default=None, help="force one construction intent (dev only)")
    ap.add_argument("--dry", action="store_true", help="do not write outputs")
    args = ap.parse_args(argv)
    full_speed()
    if args.intent and args.split != "dev":
        print("--intent is a tuning aid and is only allowed on the dev split")
        return 2
    t0 = time.perf_counter()
    records, scenarios = run_split(args.split, args.start, args.count, args.workers, args.intent)
    elapsed = time.perf_counter() - t0
    labels = {}
    for r in records:
        labels[r["label"]] = labels.get(r["label"], 0) + 1
    print("split %s: %d candidates in %.1f s (%d workers)" % (
        args.split, len(records), elapsed, args.workers))
    for k in sorted(labels):
        print("  %-28s %d" % (k, labels[k]))
    if not args.dry:
        summary = write_outputs(args.split, records, scenarios, elapsed, argv or [])
        print("selected (balanced):", summary["selected_by_cell"])
        print("wrote", OUT_DIR / args.split, "and", GEN_DIR / ("%s.json" % args.split))
        if args.split == "dev":
            from .fit_exploits import fit_and_write
            fits = fit_and_write()
            print("exploit fits (dev only):", {k: v.get("dev_U") for k, v in fits.items()
                                               if isinstance(v, dict)})
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

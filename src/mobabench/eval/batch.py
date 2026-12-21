"""Run seat policies over a scenario split against the enemy panel (scripted, offline).

    python scripts/mb.py batch --split test --name test_scripted
    python scripts/mb.py batch --split test --rejected-sample 20 --name test_rejected

Outputs under runs/batches/<name>/: results.json (one row per policy x base),
results.csv, summary.json (per-cell tables with uncertainty, bar check). A few
representative pairs are also written as replays to runs/replays/ for the
paired viewer.
"""
from __future__ import annotations

import argparse
import csv
import json
import multiprocessing as mp
import os
import random
import time
from pathlib import Path

from mobabench.sim import load_ruleset

from . import policies, score
from .library import plan_class
from .matrix import CONTINUATIONS, ENEMY_PANEL, run_plan, run_seat
from .plan import HOLD_PLAN, validate_plan
from .proc import full_speed
from .screen import GEN_DIR, OUT_DIR, ROOT, candidate_plans, open_saved

BATCH_DIR = ROOT / "runs" / "batches"
REPLAY_DIR = ROOT / "runs" / "replays"
REPLAY_POLICIES = ("reference", "exploit_cooldown_switch")
EPS = 1e-9


def default_policies() -> list:
    return [n for n in policies.names("seat") if n not in policies.names("ally")]


def _mean(xs):
    xs = list(xs)
    return sum(xs) / len(xs) if xs else 0.0


class PairEval:
    """Episode cache for one base situation: U(variant, plan, continuation, enemy)."""

    def __init__(self, pair: dict, ruleset=None):
        self.pair = pair
        self.ruleset = ruleset or load_ruleset()
        self.cache = {}
        self.plans, self.classes, self.dropped, self.views = candidate_plans(pair, self.ruleset)
        self.counts = {"episodes": 0}

    def cell(self, v: str, plan: dict) -> dict:
        key = (v, json.dumps(plan, sort_keys=True))
        if key not in self.cache:
            out = {}
            for cont in CONTINUATIONS:
                out[cont] = {}
                for enemy in ENEMY_PANEL:
                    r = run_plan(self.pair[v], plan, enemy, cont, ruleset=self.ruleset)
                    self.counts["episodes"] += 1
                    out[cont][enemy] = {"U": r["U"], "rejected": r["rejected"],
                                        "errors": r["errors"]}
            self.cache[key] = out
        return self.cache[key]

    def u(self, v: str, plan: dict, cont: str) -> float:
        return _mean(x["U"] for x in self.cell(v, plan)[cont].values())

    def library_u(self, v: str, cont: str) -> dict:
        return {n: self.u(v, p, cont) for n, p in self.plans.items() if not n.startswith("x_")}


def _safe(plan, view):
    """What the executor will actually run: an invalid plan degrades to holding."""
    norm, err = validate_plan(plan, *view)
    return (norm, None) if norm is not None else (dict(HOLD_PLAN), err)


def eval_planner(pe: PairEval, name: str) -> dict:
    pl = policies.planner(name)
    chosen, errs = {}, 0
    for v in ("A", "B"):
        if hasattr(pl, "reset"):
            pl.reset(pe.views[v][0], pe.views[v][0]["your_unit"])
        chosen[v], err = _safe(pl.plan(*pe.views[v]), pe.views[v])
        errs += 1 if err else 0
    a, b = chosen["A"], chosen["B"]
    row = {"plan_a": a, "plan_b": b, "invalid": errs,
           "cls_a": plan_class(*pe.views["A"], a), "cls_b": plan_class(*pe.views["B"], b),
           "rejected": 0, "errors": 0, "timeouts": 0, "by_cont": {}}
    for cont in CONTINUATIONS:
        per = {e: [pe.cell("A", a)[cont][e]["U"], pe.cell("B", b)[cont][e]["U"],
                   pe.cell("A", b)[cont][e]["U"], pe.cell("B", a)[cont][e]["U"]]
               for e in ENEMY_PANEL}
        row["by_cont"][cont] = per
        for v, p in (("A", a), ("B", b)):
            row["rejected"] += sum(x["rejected"] for x in pe.cell(v, p)[cont].values())
            row["errors"] += sum(x["errors"] for x in pe.cell(v, p)[cont].values())
    return row


def eval_interactive(pe: PairEval, name: str) -> dict:
    """An interactive controller commits to an opening plan during play; that plan
    (with its departure tick) is replayed in the other variant for the gain."""
    row = {"plan_a": None, "plan_b": None, "invalid": 0, "cls_a": "none", "cls_b": "none",
           "rejected": 0, "errors": 0, "timeouts": 0, "by_cont": {}}
    for cont in CONTINUATIONS:
        per = {}
        for enemy in ENEMY_PANEL:
            got = {}
            for v in ("A", "B"):
                ctrl = policies.make("%s+%s" % (name, cont))
                r = run_seat(pe.pair[v], ctrl, enemy, ruleset=pe.ruleset)
                pe.counts["episodes"] += 1
                plan = getattr(ctrl, "committed", None) or dict(HOLD_PLAN)
                got[v] = (r["U"], plan)
                row["rejected"] += r["rejected"]
                row["errors"] += r["errors"]
            (u_aa, a), (u_bb, b) = got["A"], got["B"]
            u_ab = run_plan(pe.pair["A"], b, enemy, cont, ruleset=pe.ruleset)["U"]
            u_ba = run_plan(pe.pair["B"], a, enemy, cont, ruleset=pe.ruleset)["U"]
            pe.counts["episodes"] += 2
            per[enemy] = [u_aa, u_bb, u_ab, u_ba]
            if enemy == ENEMY_PANEL[0] and cont == CONTINUATIONS[-1]:
                row.update({"plan_a": a, "plan_b": b,
                            "cls_a": plan_class(*pe.views["A"], a),
                            "cls_b": plan_class(*pe.views["B"], b)})
        row["by_cont"][cont] = per
    return row


def eval_pair(args):
    pair, names, want_replays = args
    t0 = time.perf_counter()
    meta = pair["A"]["meta"]
    pe = PairEval(pair)
    rows = []
    best = {c: {v: pe.library_u(v, c) for v in ("A", "B")} for c in CONTINUATIONS}
    for name in names:
        row = eval_interactive(pe, name) if policies.is_interactive(name) \
            else eval_planner(pe, name)
        row.update({"policy": name, "pair": meta["pair"], "cell": meta.get("cell", "unlabelled"),
                    "fact": meta.get("fact"), "intent": meta.get("intent"),
                    "split": meta.get("split"), "switch": row["cls_a"] != row["cls_b"]})
        for cont in CONTINUATIONS:
            per = row["by_cont"][cont]
            u = [_mean(per[e][i] for e in ENEMY_PANEL) for i in range(4)]
            top_a = max(list(best[cont]["A"].values()) + [u[0]])
            top_b = max(list(best[cont]["B"].values()) + [u[1]])
            row["by_cont"][cont] = {
                "u_aa": u[0], "u_bb": u[1], "u_ab": u[2], "u_ba": u[3],
                "gain": score.gain(*u), "regret_a": top_a - u[0], "regret_b": top_b - u[1],
                "won_both": u[0] >= top_a - EPS and u[1] >= top_b - EPS,
                "oracle_gain": score.pair_oracle(best[cont]["A"], best[cont]["B"])["gain"],
                "per_enemy": per}
        rows.append(row)
    saved = []
    if want_replays:
        REPLAY_DIR.mkdir(parents=True, exist_ok=True)
        for name in want_replays:
            for v in ("A", "B"):
                ctrl = policies.make(name)
                r = run_seat(pair[v], ctrl, ENEMY_PANEL[0], ruleset=pe.ruleset, keep_replay=True,
                             label=ctrl.label)
                rid = "%s-%s__%s" % (meta["pair"], v, name)
                (REPLAY_DIR / (rid + ".json")).write_text(
                    json.dumps(r["replay"], separators=(",", ":")), encoding="utf-8")
                saved.append(rid)
    return rows, saved, {"pair": meta["pair"], "episodes": pe.counts["episodes"],
                         "seconds": round(time.perf_counter() - t0, 2)}


def load_pairs(path: Path) -> dict:
    with open_saved(path) as fh:
        data = json.load(fh)
    scs = data["scenarios"] if isinstance(data, dict) else data
    pairs = {}
    for sc in scs:
        pairs.setdefault(sc["meta"]["pair"], {})[sc["meta"]["variant"]] = sc
    return {k: v for k, v in pairs.items() if set(v) == {"A", "B"}}


def rejected_sample(split: str, n: int, seed: int) -> dict:
    """A seeded random sample of screened-out (but valid) candidates of a split."""
    labels = {}
    with open_saved(OUT_DIR / split / "candidates.jsonl") as fh:
        for line in fh:
            r = json.loads(line)
            if r["label"] != "invalid" and not r["label"].startswith("accepted:"):
                labels[r["ids"]["A"].rsplit("-", 1)[0]] = r["label"]
    pairs = load_pairs(OUT_DIR / split / "pool.json")
    keys = sorted(k for k in pairs if k in labels)
    random.Random(seed).shuffle(keys)
    out = {}
    for k in keys[:n]:
        for sc in pairs[k].values():
            sc["meta"]["cell"] = "rejected:" + labels[k]
        out[k] = pairs[k]
    return out


def write_csv(path: Path, rows: list) -> None:
    cols = ["policy", "pair", "split", "cell", "fact", "intent", "continuation", "u_aa", "u_bb",
            "u_ab", "u_ba", "gain", "regret_a", "regret_b", "won_both", "oracle_gain", "cls_a",
            "cls_b", "switch", "invalid", "rejected", "errors", "timeouts"]
    with open(path, "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(cols)
        for r in rows:
            for cont, c in r["by_cont"].items():
                flat = dict(r, continuation=cont, **{k: v for k, v in c.items() if k != "per_enemy"})
                w.writerow([flat.get(k) for k in cols])


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="mb.py batch", description=__doc__.split("\n")[0])
    ap.add_argument("--split", default="test")
    ap.add_argument("--scenarios", default=None, help="scenario file (default: accepted set)")
    ap.add_argument("--rejected-sample", type=int, default=0)
    ap.add_argument("--sample-seed", type=int, default=20260101)
    ap.add_argument("--policies", nargs="*", default=None)
    ap.add_argument("--name", default=None)
    ap.add_argument("--replays", type=int, default=3, help="pairs to save as replays")
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--workers", type=int, default=max(1, (os.cpu_count() or 2) - 2))
    args = ap.parse_args(argv)
    full_speed()
    names = args.policies or default_policies()
    if args.rejected_sample:
        pairs = rejected_sample(args.split, args.rejected_sample, args.sample_seed)
    else:
        pairs = load_pairs(Path(args.scenarios) if args.scenarios
                           else GEN_DIR / ("%s.json" % args.split))
    keys = sorted(pairs)[:args.limit or None]
    name = args.name or "%s_%s" % (args.split, "rejected" if args.rejected_sample else "scripted")
    show = [k for k in keys if pairs[k]["A"]["meta"].get("cell") in score.REVERSAL_CELLS]
    show = set(show[:args.replays] + [k for k in keys if k not in show][:1 if args.replays else 0])
    reps = [n for n in REPLAY_POLICIES if n in names]
    jobs = [(pairs[k], names, reps if k in show else None) for k in keys]
    t0 = time.perf_counter()
    if args.workers <= 1 or len(jobs) <= 1:
        done = [eval_pair(j) for j in jobs]
    else:
        with mp.Pool(min(args.workers, len(jobs)), initializer=full_speed) as pool:
            done = pool.map(eval_pair, jobs, chunksize=1)
    elapsed = time.perf_counter() - t0
    rows = [r for rs, _, _ in done for r in rs]
    out = BATCH_DIR / name
    out.mkdir(parents=True, exist_ok=True)
    result = {"name": name, "split": args.split, "policies": names,
              "continuations": list(CONTINUATIONS), "enemy_panel": list(ENEMY_PANEL),
              "ruleset_hash": load_ruleset()["hash"], "bases": len(keys),
              "episodes": sum(s["episodes"] for _, _, s in done), "elapsed_s": round(elapsed, 1),
              "replays": [x for _, saved, _ in done for x in saved], "rows": rows}
    (out / "results.json").write_text(json.dumps(result, separators=(",", ":")), encoding="utf-8")
    write_csv(out / "results.csv", rows)
    summary = {}
    for cont in CONTINUATIONS:
        table = score.summarise(rows, cont)
        summary[cont] = {"table": table, "bar": score.bar_check(table)}
        print("\n== %s | %d bases | continuation: %s ==" % (name, len(keys), cont))
        print(score.format_table(table))
        print("bar (6.3):", json.dumps(summary[cont]["bar"]))
    (out / "summary.json").write_text(json.dumps(summary, indent=1), encoding="utf-8")
    print("\n%d episodes in %.1f s; wrote %s" % (result["episodes"], elapsed, out))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

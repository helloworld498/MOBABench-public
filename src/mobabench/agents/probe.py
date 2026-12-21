"""`python scripts/mb.py probe ...` : a small, budgeted one-decision model probe.

  probe forecast  [--split test --reversal 6 --placebo 6 --models ...]   cost estimate, no calls
  probe export    [...]            write the exact prompts that would be sent (no calls)
  probe run       --model ID [...] make the calls, score the plans, write everything down

One call per (base situation, variant): a clean context containing only what the
seat's player can see at tick 0. The reply is an opening plan; the fixed executor,
both continuations and the enemy-policy panel are exactly those used for the
scripted baselines, so model and script rows are comparable. Scripts and
developer agents are never run through this path as "models".
"""
from __future__ import annotations

import argparse
import json
import random
import time
from pathlib import Path

from . import prompt
from ..opaque import mask
from .budget import Ledger, cost_usd, estimate_tokens, worst_case_usd, PRICES
from .llm import API_DIR, ModelCallError, ModelClient, credentials_available

ROOT = Path(__file__).resolve().parents[3]
REVERSAL = ("decisive", "sign_reversed")
PLACEBO = ("geometry_placebo", "distance_conflict", "dose_response")
ASSUMED_OUTPUT_TOKENS = 1800       # visible answer plus thinking, for the expected-cost line


def select_pairs(split: str, n_reversal: int, n_placebo: int, seed: int) -> dict:
    """Balanced, seeded sample of accepted pairs; the choice never looks at any score."""
    from mobabench.eval.batch import load_pairs
    pairs = load_pairs(ROOT / "config" / "scenarios" / "generated" / f"{split}.json")
    rng = random.Random(seed)
    chosen = {}
    for cells, n in ((REVERSAL, n_reversal), (PLACEBO, n_placebo)):
        for i, cell in enumerate(cells):
            ids = sorted(k for k, v in pairs.items() if v["A"]["meta"].get("cell") == cell)
            rng.shuffle(ids)
            take = n // len(cells) + (1 if i < n % len(cells) else 0)
            for k in ids[:take]:
                chosen[k] = {v: mask(sc) for v, sc in pairs[k].items()}
    return chosen


def prompts_for(pairs: dict) -> list:
    """[(pair id, variant, system, user)] built from the seat's tick-0 view only."""
    from mobabench.eval.batch import PairEval
    out = []
    for pid, pair in pairs.items():
        pe = PairEval(pair)
        for v in ("A", "B"):
            static, obs = pe.views[v]
            out.append((pid, v, prompt.system_prompt(static, "one_decision"),
                        prompt.user_prompt(static, obs, mode="one_decision"), pe))
    return out


def forecast(args) -> int:
    pairs = select_pairs(args.split, args.reversal, args.placebo, args.seed)
    items = prompts_for(pairs)
    schema_t = estimate_tokens(json.dumps(prompt.ONE_DECISION_SCHEMA))
    tokens = [estimate_tokens(s) + estimate_tokens(u) + schema_t for _, _, s, u, _ in items]
    ledger = Ledger()
    print(f"{len(pairs)} pairs ({args.reversal} reversal, {args.placebo} placebo), {len(items)} calls, "
          f"split {args.split}, seed {args.seed}")
    print(f"input tokens per call (estimated at ~3 chars/token): min {min(tokens)}, "
          f"mean {sum(tokens) // len(tokens)}, max {max(tokens)}")
    print(f"ledger: spent ${ledger.spent:.4f} of ${ledger.limit:.2f}, remaining ${ledger.remaining:.4f}\n")
    print(f"{'model':<20}{'expected $':>12}{'worst case $':>14}   (max_tokens {args.max_tokens})")
    for model in args.models:
        if model not in PRICES:
            print(f"{model:<20}  no price entry: cannot be budgeted, will not be called")
            continue
        expected = sum(cost_usd(model, {"input_tokens": t, "output_tokens": ASSUMED_OUTPUT_TOKENS})
                       for t in tokens)
        worst = sum(worst_case_usd(model, t, args.max_tokens) for t in tokens)
        note = "" if worst <= ledger.remaining else "   exceeds remaining budget at worst case"
        print(f"{model:<20}{expected:>12.3f}{worst:>14.3f}{note}")
    print("\nNo calls were made.")
    return 0


def export(args) -> int:
    pairs = select_pairs(args.split, args.reversal, args.placebo, args.seed)
    folder = API_DIR / "export" / args.name
    folder.mkdir(parents=True, exist_ok=True)
    n = 0
    for _pid, _v, system, user, pe in prompts_for(pairs):
        public_id = json.loads(user.split("STATE NOW (JSON)\n", 1)[1].split("\n\n")[0])["scenario"]["public_id"]
        (folder / f"{public_id}.json").write_text(json.dumps(
            {"system": system, "user": user, "schema": prompt.ONE_DECISION_SCHEMA,
             "prompt_version": prompt.PROMPT_VERSION}, indent=1), encoding="utf-8")
        n += 1
    print(f"wrote {n} prompt files (named by public id only) to {folder}")
    return 0


def _gain(pe, a, b, cont):
    return (pe.u("A", a, cont) + pe.u("B", b, cont) - pe.u("A", b, cont) - pe.u("B", a, cont)) / 2


def run(args) -> int:
    from mobabench.eval.batch import CONTINUATIONS, _safe
    from mobabench.eval.plan import HOLD_PLAN
    if not credentials_available():
        print("No Claude API credentials found. Sign in with `ant auth login` (or set ANTHROPIC_API_KEY) "
              "in your own terminal, then run this again. Nothing was sent.")
        return 2
    if not args.acknowledge_failed_bar:
        print("Family 1 failed its pre-declared exploit bar (docs/eval_design.md, change log). A probe on it "
              "is exploratory only. Re-run with --acknowledge-failed-bar to proceed.")
        return 2
    pairs = select_pairs(args.split, args.reversal, args.placebo, args.seed)
    items = prompts_for(pairs)
    client = ModelClient(batch=args.name)
    worst = sum(worst_case_usd(args.model, estimate_tokens(s) + estimate_tokens(u) + 200, args.max_tokens)
                for _, _, s, u, _ in items)
    if worst > client.ledger.remaining:
        print(f"worst-case cost ${worst:.2f} exceeds the remaining ${client.ledger.remaining:.2f}; "
              "reduce --reversal/--placebo or --max-tokens. Nothing was sent.")
        return 2
    order = list(range(len(items)))
    random.Random(args.seed + 1).shuffle(order)
    plans, raw = {}, []
    for i in order:
        pid, v, system, user, pe = items[i]
        public_id = pe.views[v][1]["scenario"]["public_id"]
        try:
            rec = client.call(model=args.model, system=system, user=user,
                              schema=prompt.ONE_DECISION_SCHEMA, tag={"scenario": public_id},
                              max_tokens=args.max_tokens, effort=args.effort)
        except ModelCallError as exc:
            rec = {"ok": False, "error": str(exc)[:200]}
        answer = rec.get("parsed") if rec.get("ok") else None
        plan, invalid = _safe(answer if answer is not None else dict(HOLD_PLAN), pe.views[v])
        plans[(pid, v)] = plan
        raw.append({"scenario": public_id, "ok": bool(rec.get("ok")), "invalid": invalid,
                    "stop_reason": rec.get("stop_reason"), "answer": answer,
                    "cost_usd": rec.get("cost_usd"), "model_served": rec.get("model_served")})
        print(f"  {public_id}  ok={rec.get('ok')}  invalid={invalid}  spent ${client.ledger.spent:.4f}")
    rows = []
    for pid, pair in pairs.items():
        pe = next(p for q, _, _, _, p in items if q == pid)
        a, b = plans[(pid, "A")], plans[(pid, "B")]
        cell = pair["A"]["meta"].get("cell")
        row = {"pair": pid, "cell": cell, "plan_a": a, "plan_b": b, "switched": a != b}
        for cont in CONTINUATIONS:
            row[cont] = {"u": (pe.u("A", a, cont) + pe.u("B", b, cont)) / 2,
                         "gain": _gain(pe, a, b, cont) if cell in REVERSAL else None}
        rows.append(row)
    out = {"batch": args.name, "model": args.model, "effort": args.effort,
           "prompt_version": prompt.PROMPT_VERSION, "split": args.split, "seed": args.seed,
           "time": time.strftime("%Y-%m-%dT%H:%M:%S"), "ledger": client.ledger.summary(),
           "calls": raw, "pairs": rows}
    path = API_DIR / args.name / "results.json"
    path.write_text(json.dumps(out, indent=1), encoding="utf-8")
    for cont in CONTINUATIONS:
        rev = [r[cont]["gain"] for r in rows if r[cont]["gain"] is not None]
        plc = [r for r in rows if r["cell"] in PLACEBO]
        print(f"{cont}: reversal gain {sum(rev) / max(1, len(rev)):+.3f} (n={len(rev)}); "
              f"placebo U {sum(r[cont]['u'] for r in plc) / max(1, len(plc)):.3f}, "
              f"placebo switch rate {sum(r['switched'] for r in plc) / max(1, len(plc)):.2f} (n={len(plc)})")
    print(f"results: {path}   (compare with `python scripts/mb.py score runs/batches/{args.split}_scripted`)")
    return 0


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="mb probe", description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="cmd", required=True)
    for name, fn in (("forecast", forecast), ("export", export), ("run", run)):
        p = sub.add_parser(name)
        p.add_argument("--split", default="test", choices=["dev", "test", "transfer"])
        p.add_argument("--reversal", type=int, default=6)
        p.add_argument("--placebo", type=int, default=6)
        p.add_argument("--seed", type=int, default=7)
        p.add_argument("--max-tokens", type=int, default=4000)
        p.add_argument("--name", default="probe1")
        p.add_argument("--models", nargs="+",
                       default=["claude-opus-5-5", "claude-sonnet-5-5", "claude-haiku-5-5"])
        if name == "run":
            p.add_argument("--model", required=True)
            p.add_argument("--effort", default="medium")
            p.add_argument("--acknowledge-failed-bar", action="store_true")
        p.set_defaults(fn=fn)
    args = parser.parse_args(argv)
    return args.fn(args)

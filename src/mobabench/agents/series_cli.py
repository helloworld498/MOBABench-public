"""`python scripts/mb.py series ...` : 10-match series between the same agents.

  series validate                 scripted validation of the series machinery itself
  series run --scenario ID ...    a series on a real scenario with scripted policies

Nothing here calls a model. Model seats plug in through the same SeriesAgent
interface (mobabench.agents.model_agent) and the same spending ledger.
"""
from __future__ import annotations

import argparse
import copy
import json
import time

from .learners import MODES, FixedAgent, IdMemoriser, PlanLearner, Smuggler
from .series import CONDITIONS, SERIES_DIR, run_series
from .series_world import PLANS, WORLD_A, WORLD_B, Hold


def _row(cells, widths):
    return "  ".join(str(c).ljust(w) for c, w in zip(cells, widths))


def print_series(record: dict, team: str) -> None:
    s = record["summary"][team]
    marks = "".join({1.0: "W", 0.5: "d", 0.0: "."}[u] for u in s["u_by_match"])
    cut = record.get("change_after")
    if cut:
        marks = marks[:cut] + "|" + marks[cut:]
    print(f"  {record['condition']:<12} memory {record['memory_on']}  {team}: {marks}  "
          f"mean U {s['mean_u']:.2f}  halves {s['first_half_u']:.2f} -> {s['second_half_u']:.2f}  "
          f"switches {s['plan_switches']}  drop {s['post_change_drop']}  "
          f"recover {s['matches_to_recover']}  reset_ok {record['summary']['reset_ok']}")


def validate(args) -> int:
    """All four conditions x learner and negative controls, on the toy world."""
    out = False if args.no_save else SERIES_DIR
    seeds = list(range(args.seeds))
    table, failures = [], []
    stamp = int(time.time())
    for condition in CONDITIONS:
        for mode in MODES:
            total, first, second, drop, recover, reset = 0.0, 0.0, 0.0, [], [], True
            for seed in seeds:
                record = run_series(
                    agents={"w1": PlanLearner(PLANS, seed=seed, mode=mode), "e1": FixedAgent(Hold, "hold")},
                    scenario=WORLD_A, condition=condition, scenario_after=WORLD_B,
                    out_dir=out, series_id=f"validate-{stamp}/{condition}-{mode}-s{seed}",
                    save_replays=False)
                s = record["summary"]["west"]
                total += s["mean_u"]; first += s["first_half_u"]; second += s["second_half_u"]
                reset = reset and record["summary"]["reset_ok"]
                if s["post_change_drop"] is not None:
                    drop.append(s["post_change_drop"])
                    recover.append(s["matches_to_recover"])
            n = len(seeds)
            rec = [r for r in recover if r is not None]
            table.append((condition, mode, f"{total / n:.2f}", f"{first / n:.2f}", f"{second / n:.2f}",
                          f"{sum(drop) / len(drop):+.2f}" if drop else "-",
                          (f"{sum(rec) / len(rec):.1f} ({len(rec)}/{len(recover)})" if rec else f"never (0/{len(recover)})") if recover else "-",
                          "yes" if reset else "NO"))
            if not reset:
                failures.append(f"{condition}/{mode}: physical state leaked between matches")
    widths = (12, 9, 7, 9, 10, 11, 16, 8)
    print("Series machinery validation on the toy world (1 of 4 plans wins; chance = 0.25).")
    print(f"West unit w1 is the learner; memory per condition as defined; {len(seeds)} seeds each.\n")
    print(_row(("condition", "agent", "mean U", "matches 1-5", "matches 6-10", "drop at 6", "recovery (n)", "reset ok"), widths))
    for row in table:
        print(_row(row, widths))
    by = {(r[0], r[1]): float(r[2]) for r in table}
    checks = [
        ("learner beats chance when it has memory (asymmetric)", by[("asymmetric", "learn")] >= 0.7),
        ("learner without memory stays near chance (control)", by[("control", "learn")] <= 0.5),
        ("amnesiac control stays near chance", by[("asymmetric", "amnesiac")] <= 0.5),
        ("garbage-memory control stays near chance", by[("asymmetric", "garbage")] <= 0.5),
    ]
    # clock check: wall-clock delay inside a controller must not change any state hash
    fast = run_series(agents={"w1": PlanLearner(PLANS, seed=1), "e1": FixedAgent(Hold, "hold")},
                      scenario=WORLD_A, condition="asymmetric", n_matches=3, out_dir=False)
    slow = run_series(agents={"w1": PlanLearner(PLANS, seed=1), "e1": FixedAgent(Hold, "hold")},
                      scenario=WORLD_A, condition="asymmetric", n_matches=3, out_dir=False,
                      delay_s=lambda uid, tick: 0.02 if (uid == "w1" and tick % 40 == 0) else 0.0)
    checks.append(("injected controller latency changes no state hash",
                   [m["final_hash"] for m in fast["matches"]] == [m["final_hash"] for m in slow["matches"]]))
    # isolation: an agent that hides its tally on its own instance must gain nothing
    smuggled = [run_series(agents={"w1": Smuggler(PLANS, seed=seed), "e1": FixedAgent(Hold, "hold")},
                           scenario=WORLD_A, condition="control", out_dir=False,
                           save_replays=False)["summary"]["west"]["mean_u"] for seed in seeds]
    checks.append(("state hidden on the agent object does not survive a match (control)",
                   sum(smuggled) / len(smuggled) <= 0.5))
    print()
    for name, ok in checks:
        print(f"  [{'pass' if ok else 'FAIL'}] {name}")
        if not ok:
            failures.append(name)
    for f in failures:
        print("  FAILURE:", f)
    if out is not False:
        print(f"\nRecords: {SERIES_DIR / f'validate-{stamp}'}")
    return 1 if failures else 0


def _agent(spec: str, seed: int):
    """learn:planA,planB | amnesiac:... | stubborn:... | garbage:... | idmemo:... | fixed:policy"""
    from ..server.sessions import make_policy
    kind, _, rest = spec.partition(":")
    names = [n for n in rest.split(",") if n]
    if kind == "fixed":
        name = names[0] if names else "hold"
        return FixedAgent(lambda: make_policy(name), name)
    plans = {n: (lambda n=n: make_policy(n)) for n in names}
    if not plans:
        raise SystemExit(f"agent spec {spec!r} needs at least one policy name")
    if kind == "idmemo":
        return IdMemoriser(plans, seed=seed)
    if kind in MODES:
        return PlanLearner(plans, seed=seed, mode=kind)
    raise SystemExit(f"unknown agent kind {kind!r}")


def run(args) -> int:
    from ..server.store import ScenarioStore
    store = ScenarioStore()
    scenario = store.get(args.scenario)
    after = store.get(args.scenario_after) if args.scenario_after else None
    if scenario is None or (args.scenario_after and after is None):
        raise SystemExit("unknown scenario id")
    specs = dict(item.split("=", 1) for item in args.agent)
    team_of = {u["id"]: u["team"] for u in scenario["units"]}
    seats = scenario.get("seats") or [scenario["units"][0]["id"]]
    my_team = team_of[seats[0]]
    agents, agents_after = {}, {}
    for i, unit in enumerate(scenario["units"]):
        default = args.allies if unit["team"] == my_team else args.opponents
        agents[unit["id"]] = _agent(specs.get(unit["id"], default), args.seed + i)
    for item in args.agent_after:
        uid, spec = item.split("=", 1)
        agents_after[uid] = _agent(spec, args.seed + 100)
    if args.opponents_after:
        for unit in scenario["units"]:
            if unit["team"] != my_team:
                agents_after[unit["id"]] = _agent(args.opponents_after, args.seed + 200)
    record = run_series(agents=agents, scenario=copy.deepcopy(scenario), condition=args.condition,
                        n_matches=args.matches, change_after=args.change_after, scenario_after=after,
                        agents_after=agents_after or None, memory_team=my_team, series_id=args.id)
    print(f"seat {seats[0]} ({my_team}); '.' loss, 'd' draw, 'W' win; '|' marks the change point")
    for team in record["teams"]:
        print_series(record, team)
    for m in record["matches"]:
        picks = {k: v for k, v in m["choices"].items() if v not in (None, "hold")}
        print(f"   match {m['match']:>2}{' *' if m['changed'] else '  '} {m['scenario']:<28} "
              f"{json.dumps(m['result'])}  {picks}")
    print(f"Saved: {SERIES_DIR / record['series']}")
    return 0


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="mb series", description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="cmd", required=True)
    v = sub.add_parser("validate", help="validate the series machinery with scripted agents")
    v.add_argument("--seeds", type=int, default=6)
    v.add_argument("--no-save", action="store_true")
    v.set_defaults(fn=validate)
    r = sub.add_parser("run", help="run one series on a scenario with scripted policies")
    r.add_argument("--scenario", required=True)
    r.add_argument("--scenario-after", help="scenario used from the change point (adaptation)")
    r.add_argument("--condition", choices=list(CONDITIONS), default="competitive")
    r.add_argument("--matches", type=int, default=10)
    r.add_argument("--change-after", type=int, default=5)
    r.add_argument("--agent", action="append", default=[], metavar="UNIT=KIND:POLICY[,POLICY]")
    r.add_argument("--agent-after", action="append", default=[], metavar="UNIT=KIND:POLICY",
                   help="replacement agent from the change point (opponent strategy change)")
    r.add_argument("--allies", default="fixed:frontline", help="default agent for the seat's team")
    r.add_argument("--opponents", default="fixed:peel", help="default agent for the other team")
    r.add_argument("--opponents-after", help="opponent agent from the change point (strategy change)")
    r.add_argument("--seed", type=int, default=0)
    r.add_argument("--id")
    r.set_defaults(fn=run)
    args = parser.parse_args(argv)
    return args.fn(args)

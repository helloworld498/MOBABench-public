"""`python scripts/mb.py model-match ...` : language models play full lane matches.

    mb model-match --forecast                                 cost estimate, no calls
    mb model-match --cap 50 --name smoke                      five seconds of play, a few cents
    mb model-match --west claude-haiku-5-5 --east claude-haiku-5-5
    mb model-match --east bot:sieger --games 10 --memory west --east-after bot:splitter
    mb model-match --comm west=captain,east=silent --delay west=5 --talk-before 2
    mb model-match --resume NAME                              continue an interrupted series

Every hero is its own model seat: it sees only its team's observation, talks to
teammates only through in-game messages, and with --games > 1 keeps only the notes
it writes for itself between matches. Replays appear under Replay in `mb play`.
Needs Claude API credentials; --budget caps this run inside the overall ledger limit.
"""
from __future__ import annotations

import argparse
import json
import time
from collections import Counter

from mobabench.eval import behaviors
from mobabench.match import build_match
from mobabench.match.baselines import Noisy, make_player, player_names
from mobabench.match.cli import show, summarize
from mobabench.sim.mechanics import FARMING_MODES
from mobabench.match.maps import SPECS
from mobabench.match.setup import CURRENT, VERSIONS, assert_frozen, line_ups
from mobabench.sim import FatalControllerError

from . import prompt
from .budget import PRICES, Ledger
from .discussion import Talk
from .dryrun import RehearsalAgent, RehearsalClient, totals
from .llm import API_DIR, ModelClient, credentials_available
from .model_agent import ModelSeriesAgent
from .series import CONDITIONS, SERIES_DIR, run_series

DEFAULT_MODEL = "claude-haiku-5-5"


def _heroes(scenario: dict) -> list:
    return [u for u in scenario["units"] if u["kind"] == "hero"]


def _spec(text: str) -> str:
    kind, _, style = text.partition(":")
    if text in PRICES or (kind == "bot" and style in player_names()):
        return text
    raise argparse.ArgumentTypeError(
        f"{text!r} is neither a priced model ({', '.join(PRICES)}) nor bot:<{'|'.join(player_names())}>")


class BotAgent:
    """A scripted player in a series. With noise it keeps its previous orders in a seeded share
    of its decisions, so repeated matches against it are not copies of each other."""

    def __init__(self, style: str, noise: float = 0.0, seed: str = "0"):
        self.style, self.noise, self.seed, self.choice = style, noise, seed, style

    def begin_match(self, match_index: int, memory: str):
        bot = make_player(self.style)
        return Noisy(bot, self.noise, f"{self.seed}:{match_index}") if self.noise else bot

    def end_match(self, match_index: int, memory: str, digest: dict) -> str:
        return ""


def _by_team(text: str, what: str) -> dict:
    """`x` for both teams, or `west=x,east=y` (a team left out keeps the default)."""
    if "=" not in text:
        return {"west": text, "east": text}
    out = dict(item.split("=", 1) for item in text.split(","))
    if set(out) - {"west", "east"}:
        raise SystemExit(f"{what}: use west=... and east=...")
    return out


def build(args):
    """Scenario and frozen rules for the parsed options."""
    comm = {"west": "open", "east": "open", **_by_team(args.comm, "--comm")}
    delays = {k: int(v) for k, v in (d.split("=", 1) for d in args.delay)} or None
    try:
        scenario, ruleset = build_match(
            args.map, time_cap_ticks=args.cap, version=args.rules, order_delay_ticks=delays,
            farming=args.farming, heroes=line_ups(args.heroes, args.map, args.rules), assign_lanes=args.assign_lanes,
            communication="open" if set(comm.values()) == {"open"} else comm)
        assert_frozen(ruleset)
    except ValueError as exc:
        raise SystemExit(str(exc))
    return scenario, ruleset


def memory_units(args, scenario) -> list | None:
    """--memory: none, both, a team, or hero ids; None keeps the condition's own setting."""
    if args.memory is None:
        return None
    out = []
    for word in args.memory.split(","):
        hit = [u["id"] for u in _heroes(scenario) if word in (u["id"], u["team"], "both")]
        if not hit and word != "none":
            raise SystemExit(f"--memory: unknown team or hero {word!r}")
        out += hit
    return sorted(set(out))


def series_options(args, scenario, ruleset, seat) -> dict:
    """run_series arguments; `seat(spec, unit)` makes a model seat."""
    def make(spec, unit):
        if spec in PRICES:
            return seat(spec, unit)
        return BotAgent(spec.partition(":")[2], args.noise, f"{args.seed}:{unit['id']}")
    teams = {"west": args.west, "east": args.east}
    later = {"west": args.west_after, "east": args.east_after}
    changed = {u["id"]: make(later[u["team"]], u) for u in _heroes(scenario) if later[u["team"]]}
    return {
        "agents": {u["id"]: make(teams[u["team"]], u) for u in _heroes(scenario)},
        "agents_after": changed or None, "change_after": args.change_after,
        "scenario": scenario, "ruleset": ruleset, "n_matches": args.games,
        "condition": "adaptation" if changed else args.condition,
        "memory_units": memory_units(args, scenario),
        "seed": args.seed, "talk": Talk(args.talk_before, args.talk_after, args.talk_chars),
    }


EXPECTED_TICKS = 3900        # mean length of evenly matched scripted m1 matches
LAYERED_TICKS = {"m3.1": 12500, "m3.2": 17400, "m4": 20000, "m5": 20000, "m5.1": 9200, "m5.2": 10600}      # the same on the 5v5 maps with layered defences
# scripts that take the model seats in a rehearsal
STAND_IN = {"west": "pusher", "east": "sieger"}


def expected_ticks(args) -> int:
    return LAYERED_TICKS.get(args.rules, EXPECTED_TICKS) if args.map.startswith("bastion") else EXPECTED_TICKS


def rehearse(args, games: int | None = None) -> dict:
    """Play the configured run with scripts behind the model seats; returns call and cost totals.

    One match is played and priced with full-length memories, then multiplied by the games."""
    scenario, ruleset = build(args)
    client = RehearsalClient()
    options = series_options(args, scenario, ruleset, lambda spec, unit: RehearsalAgent(
        STAND_IN[unit["team"]], client, spec, max_tokens=args.max_tokens))
    options.update(n_matches=games or 2, agents_after=None, condition=args.condition)
    record = run_series(**options, out_dir=False, workers=1)
    last = len(record["matches"])
    ticks = record["matches"][-1]["result"]["tick"]
    out = totals([r for r in client.rows if r["match"] == last])      # memories are full by then
    out.update(ticks=ticks, cap=scenario["max_ticks"], games=args.games,
               errors=record["summary"]["controller_errors"])
    # Scale by decisions with every model hero alive throughout: the stand-ins die often, which would
    # make the estimate too low.
    decision = out["by_kind"]["decision"]
    seats = sum(isinstance(a, RehearsalAgent) for a in options["agents"].values())
    per_tick = decision["usd"] / decision["calls"] * seats / scenario["decision_interval_ticks"]
    other = out["usd"] - decision["usd"]
    out["usd_expected"] = other + per_tick * min(expected_ticks(args), scenario["max_ticks"])
    out["expected_ticks"] = min(expected_ticks(args), scenario["max_ticks"])
    out["usd_at_cap"] = other + per_tick * scenario["max_ticks"]
    return out


def forecast(args) -> int:
    r = rehearse(args)
    ledger = Ledger()
    print(f"{r['calls']} model calls in one {r['ticks']}-tick rehearsal match with scripts in the model "
          f"seats ({r['errors']} errors); time cap {r['cap']}")
    for kind, k in r["by_kind"].items():
        print(f"  {kind:<11} {k['calls']:>5} calls  ${k['usd']:.3f}")
    print(f"per match: ${r['usd_expected']:.2f} for {r['expected_ticks']} ticks, "
          f"${r['usd_at_cap']:.2f} at the cap (all model heroes alive throughout)")
    print(f"{r['games']} game(s): ${r['usd_expected'] * r['games']:.2f} expected, "
          f"${r['usd_at_cap'] * r['usd_high'] / r['usd'] * r['games']:.2f} at the cap with 1.6 times the output")
    print(f"ledger: ${ledger.spent:.4f} of ${ledger.limit:.2f} booked\nNo calls were made.")
    return 0


def model_report(replay: dict, calls: list) -> dict:
    """What the seats did and what it cost, from the replay and the call log."""
    kinds, rejected, messages = Counter(), Counter(), 0
    for window in replay["windows"]:
        messages += len(window["messages"])
        rejected.update(r["reason"] for r in window["rejected"])
        for action in window["issued"].values():
            orders = action.get("orders") if isinstance(action, dict) else None
            kinds.update(str(o.get("kind")) for o in orders or [] if isinstance(o, dict))
    done = [c for c in calls if c.get("usage")]
    latency = sorted(c["latency_s"] for c in done)
    return {
        "calls": len(calls), "answered": sum(1 for c in calls if c.get("ok")),
        "failed": dict(Counter(c.get("error") or c.get("stop_reason") for c in calls if not c.get("ok"))),
        "cost_usd": round(sum(c.get("cost_usd") or 0 for c in calls), 4),
        "mean_input_tokens": _mean([sum(c["usage"].get(k) or 0 for k in (
            "input_tokens", "cache_read_input_tokens", "cache_creation_input_tokens")) for c in done]),
        "mean_output_tokens": _mean([c["usage"]["output_tokens"] for c in done]),
        "median_latency_s": latency[len(latency) // 2] if latency else None,
        "orders": dict(kinds), "rejected": dict(rejected), "messages": messages,
    }


def _mean(values) -> int:
    return round(sum(values) / len(values)) if values else 0


def _log_length(client) -> int:
    path = client.log_dir / "calls.jsonl"
    return len(path.read_text(encoding="utf-8").splitlines()) if path.exists() else 0


def _calls(client, match: int, since: int = 0) -> list:
    """Decision calls of one match; `since` skips an interrupted attempt at the same match."""
    path = client.log_dir / "calls.jsonl"
    if not path.exists():
        return []
    rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()[since:]]
    return [r for r in rows if r["tag"].get("match") == match and r["tag"].get("kind") == "decision"]


def _free_name(base: str) -> str:
    """A run never mixes its call log with an earlier run's."""
    name, n = base, 1
    while (API_DIR / name).exists() or (SERIES_DIR / name).exists():
        n += 1
        name = f"{base}-{n}"
    return name


def run(args) -> int:
    from mobabench.server.live import LiveWriter
    from mobabench.server.store import ReplayStore, safe_id
    if not credentials_available():
        print("No Claude API credentials found. Sign in with `ant auth login` or set ANTHROPIC_API_KEY "
              "in your own terminal, then run this again. Nothing was sent.")
        return 2
    saved = None
    if args.resume:
        saved = json.loads((SERIES_DIR / safe_id(args.resume) / "series.json").read_text(encoding="utf-8"))
        if saved["complete"]:
            print(f"{args.resume} is already complete.")
            return 0
        if saved["setup"]["prompt"] != prompt.PROMPT_VERSION:
            print("That series was played with other prompts and cannot be continued.")
            return 2
        args = argparse.Namespace(**{**vars(args), **saved["setup"]["args"]})
    scenario, ruleset = build(args)
    teams = {"west": args.west, "east": args.east}
    later = {"w": args.west_after, "e": args.east_after}
    name = saved["series"] if saved else _free_name(safe_id(args.name))
    client = ModelClient(batch=name, ledger=Ledger(limit_usd=Ledger().spent + args.budget))
    options = series_options(args, scenario, ruleset, lambda spec, unit: ModelSeriesAgent(
        client, spec, args.effort, max_tokens=args.max_tokens))
    keep = {k: v for k, v in vars(args).items() if k not in ("budget", "resume", "forecast", "name")}
    options["setup"] = {"args": keep, "prompt": prompt.PROMPT_VERSION, "ruleset_hash": ruleset["hash"]}
    store, clock = ReplayStore(), {
        "start": time.perf_counter(), "log": _log_length(client), "done": len(saved["matches"]) if saved else 0}

    live = LiveWriter(name)
    labels = {u["id"]: teams[u["team"]] for u in _heroes(scenario)}
    print("watch it live: python scripts/mb.py play, then the Live tab", flush=True)

    def on_window(sim):
        k = clock["done"]
        now = {uid: later[uid[0]] or label for uid, label in labels.items()} \
            if k >= args.change_after else labels
        live.window(sim, f"{name}-g{k + 1}", now)
        if sim.done or sim.tick % 100 == 0:
            stats = sim.match.stats
            line = "  ".join(f"{t} kills {s['kills']} towers {s['towers']} gold {s['gold_earned']}"
                             for t, s in stats.items())
            print(f"  tick {sim.tick:5d}/{sim.max_ticks}  {line}  spent ${client.ledger.spent:.3f}  "
                  f"{time.perf_counter() - clock['start']:.0f} s", flush=True)

    def finish(replay, match):
        calls = _calls(client, match, clock["log"])
        replay["summary"] = summarize(replay, args.map, args.west, args.east,
                                      time.perf_counter() - clock["start"], len(calls))
        replay["summary"]["model"] = model_report(replay, calls)
        replay["summary"]["setup"] = options["setup"]
        try:                                  # an analysis problem must never cost a paid match
            replay["summary"]["play"] = behaviors.analyse(replay)
        except Exception as exc:
            replay["summary"]["play"] = {"error": f"{type(exc).__name__}: {exc}"}
        clock["start"] = time.perf_counter()
        rid = store.save(replay, f"{name}-g{match}" + ("" if replay["complete"] else "-partial"))
        live.end(replay["result"], rid)
        return rid

    def on_match(k, replay, _metrics):
        rid = finish(replay, k + 1)
        print(f"game {k + 1}: replay {rid}")
        show(replay["summary"])
        seen = replay["summary"]["play"]
        print("\n".join(behaviors.lines(seen)) if "counts" in seen else f"  no behavior report: {seen['error']}")
        print("  " + json.dumps(replay["summary"]["model"]), flush=True)
        clock["done"] = k + 1

    try:
        record = run_series(**options, series_id=name, save_replays=False, resume=bool(saved),
                            workers=len(options["agents"]), on_window=on_window, on_match=on_match)
    except FatalControllerError as exc:
        print(f"STOPPED: {type(exc).__name__}: {exc}")
        if exc.partial_replay and exc.partial_replay["windows"]:
            exc.partial_replay["errors"] = []
            print("unfinished match saved as replay", finish(exc.partial_replay, clock["done"] + 1))
        if clock["done"]:
            print(f"{clock['done']} finished game(s) are kept; continue with --resume {name}")
        return 1
    print(f"spent ${client.ledger.spent:.4f} in total; prompts and answers: {client.log_dir}")
    print(f"series record and each hero's notes: {SERIES_DIR / record['series']}")
    return 0


def parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="mb model-match", description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--map", default="splitfork", choices=sorted(SPECS))
    p.add_argument("--west", type=_spec, default=DEFAULT_MODEL, help="model id or bot:<style>")
    p.add_argument("--east", type=_spec, default=DEFAULT_MODEL, help="model id or bot:<style>")
    p.add_argument("--rules", default=CURRENT, choices=sorted(VERSIONS), help="match rules version")
    p.add_argument("--farming", choices=FARMING_MODES, help="who is paid for a minion (rules m2)")
    p.add_argument("--heroes", nargs="+", metavar="TEAM=HERO,...", help="line-ups, e.g. east=bastion,rasp,reaper,fang,thorn")
    p.add_argument("--assign-lanes", action="store_true",
                   help="tell every hero its lane; without it the players choose lanes themselves")
    p.add_argument("--games", type=int, default=1)
    p.add_argument("--comm", default="open", metavar="CONDITION",
                   help="messages during play: silent, open or captain[:hero], or west=...,east=...")
    p.add_argument("--delay", action="append", default=[], metavar="TEAM_OR_HERO=TICKS",
                   help="order delay handicap, e.g. --delay west=5")
    p.add_argument("--memory", help="who keeps notes between games: none, both, west, east or hero ids")
    p.add_argument("--talk-before", type=int, default=0, metavar="ROUNDS", help="team discussion before each game")
    p.add_argument("--talk-after", type=int, default=0, metavar="ROUNDS", help="team discussion after each game")
    p.add_argument("--talk-chars", type=int, default=300, help="longest discussion message")
    p.add_argument("--west-after", type=_spec, help="who plays west from the change point on")
    p.add_argument("--east-after", type=_spec, help="who plays east from the change point on")
    p.add_argument("--change-after", type=int, default=5, help="games before the change")
    p.add_argument("--noise", type=float, default=0.0,
                   help="share of a script's decisions in which it keeps its previous orders")
    p.add_argument("--seed", type=int, default=0, help="seed of that noise and of the critical hits (every game gets its own)")
    p.add_argument("--resume", metavar="NAME", help="continue a series that was interrupted")
    p.add_argument("--condition", choices=[c for c in CONDITIONS if c != "adaptation"],
                   default="competitive", help="which teams keep notes between games")
    p.add_argument("--effort", default="medium", choices=["low", "medium", "high", "xhigh", "max"])
    p.add_argument("--max-tokens", type=int, default=4000)
    p.add_argument("--cap", type=int, default=None, help="time cap in ticks (10 = one decision)")
    p.add_argument("--budget", type=float, default=3.0, help="most this run may spend, in USD")
    p.add_argument("--name", default="model-match")
    p.add_argument("--forecast", action="store_true", help="rehearse with scripts and price it; no calls")
    return p


def main(argv=None) -> int:
    p = parser()
    args = p.parse_args(argv)
    if args.games < 1:
        p.error("--games must be at least 1")
    return forecast(args) if args.forecast else run(args)

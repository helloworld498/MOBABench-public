"""Run scripted lane matches from the command line.

    python -m mobabench.match.cli --map splitfork --west pusher --east rotator
    python -m mobabench.match.cli --map threereach --west skirmisher --east pusher,pusher,rotator,rotator,pusher
    python -m mobabench.match.cli --matrix --map splitfork        # every style pairing

Besides the lane bots, the team baselines in baselines.py can be named (e.g. splitter).
A style list with one name applies to the whole team; with several, seat by
seat. The replay is saved under runs/replays/ unless --no-save is given.
"""
from __future__ import annotations

import argparse
import json
import time
from pathlib import Path

from ..sim import run_episode, verify_replay
from ..sim.mechanics import FARMING_MODES
from .baselines import make_player
from .bots import STYLES
from .setup import CURRENT, VERSIONS, build_match, line_ups, load_map


def _seats(scenario, team, spec):
    ids = [u["id"] for u in scenario["units"] if u["kind"] == "hero" and u["team"] == team]
    names = spec.split(",")
    if len(names) == 1:
        names = names * len(ids)
    if len(names) != len(ids):
        raise SystemExit("%s: give one style or %d (one per seat)" % (team, len(ids)))
    return {uid: make_player(n) for uid, n in zip(ids, names)}


def play(map_name, west, east, heavy_lane=None, start_mode="base", delays=None, cap=None,
         seed=0, version=None, on_window=None, farming=None, heroes=None):
    """Run one scripted match; returns (replay, summary)."""
    scenario, ruleset = build_match(map_name, heavy_lane=heavy_lane, start_mode=start_mode,
                                    order_delay_ticks=delays, time_cap_ticks=cap, version=version,
                                    farming=farming, heroes=heroes)
    bots = {**_seats(scenario, "west", west), **_seats(scenario, "east", east)}
    t0 = time.perf_counter()
    replay = run_episode(scenario, bots, ruleset=ruleset, seed=seed,
                         on_window=on_window, extra={"map": map_name, "west": west, "east": east,
                                "rules": ruleset["rules"]["match"]["version"]})
    return replay, summarize(replay, map_name, west, east, time.perf_counter() - t0,
                             sum(b.decisions for b in bots.values()))


def summarize(replay, map_name, west, east, wall, decisions) -> dict:
    log = replay["match_log"]
    tps = replay["header"]["ruleset"]["rules"]["ticks_per_second"]
    return {
        "map": map_name, "west": west, "east": east,
        "rules": replay["header"]["ruleset"]["rules"]["match"]["version"],
        "result": replay["result"], "ticks": replay["final_tick"],
        "sim_seconds": replay["final_tick"] / tps, "wall_seconds": round(wall, 2),
        "decisions": decisions,
        "windows": len(replay["windows"]), "controller_errors": len(replay["errors"]),
        "teams": {t: {"gold_earned": s["gold_earned"], "kills": s["kills"],
                      "towers": s["towers"], "minions": s["minions"], "camps": s["camps"],
                      "wardens": s["wardens"]} for t, s in log["stats"].items()},
    }


def show(s) -> None:
    r = s["result"]
    who = r["winner"] or "draw"
    print("%s [rules %s]: %s vs %s -> %s (%s) at tick %d = %d:%02d simulated, %.1f s wall, %d decisions"
          % (s["map"], s["rules"], s["west"], s["east"], who, r["reason"], s["ticks"],
             int(s["sim_seconds"]) // 60, int(s["sim_seconds"]) % 60, s["wall_seconds"],
             s["decisions"]))
    for t, v in s["teams"].items():
        print("  %-5s gold %5d  kills %2d  towers %d  minions %3d  camps %d  wardens %d"
              % (t, v["gold_earned"], v["kills"], v["towers"], v["minions"], v["camps"],
                 v["wardens"]))


def matrix(map_name, cap=None, version=None) -> list:
    out = []
    for west in sorted(STYLES):
        for east in sorted(STYLES):
            _, s = play(map_name, west, east, cap=cap, version=version)
            out.append(s)
            show(s)
    games = [s for s in out if s["west"] != s["east"]]
    draws = sum(1 for s in games if s["result"]["winner"] is None)
    print("non-mirror pairings: %d, draws: %d, core kills: %d, mean ticks %d"
          % (len(games), draws, len(games) - draws,
             sum(s["ticks"] for s in games) // max(1, len(games))))
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="mb match", description=__doc__.split("\n")[0])
    ap.add_argument("--map", default="splitfork")
    ap.add_argument("--rules", default=CURRENT, choices=sorted(VERSIONS), help="match rules version")
    ap.add_argument("--farming", choices=FARMING_MODES, help="who is paid for a minion (rules m2)")
    ap.add_argument("--west", default="pusher")
    ap.add_argument("--east", default="rotator")
    ap.add_argument("--heroes", nargs="+", metavar="TEAM=HERO,...", help="line-ups, e.g. east=bastion,rasp,reaper,fang,thorn")
    ap.add_argument("--heavy-lane", default=None, help="lane that gets two heroes (3v3)")
    ap.add_argument("--start", default="base", choices=("base", "assigned"))
    ap.add_argument("--delay", action="append", default=[], metavar="TEAM_OR_UNIT=TICKS",
                    help="order delay handicap, e.g. --delay east=2")
    ap.add_argument("--cap", type=int, default=None, help="time cap in ticks")
    ap.add_argument("--seed", type=int, default=0, help="seed of the critical hits")
    ap.add_argument("--matrix", action="store_true", help="play every style pairing")
    ap.add_argument("--live", type=float, nargs="?", const=1.0, default=None, metavar="SECONDS",
                    help="show it in the Live tab of `mb play`, waiting this long per decision")
    ap.add_argument("--no-save", action="store_true")
    ap.add_argument("--out", default=None, help="replay path (default runs/replays/...)")
    ap.add_argument("--verify", action="store_true", help="re-simulate and check the replay")
    args = ap.parse_args(argv)
    load_map(args.map)          # fail early on an unknown map
    if args.matrix:
        matrix(args.map, args.cap, args.rules)
        return 0
    delays = {k: int(v) for k, v in (d.split("=", 1) for d in args.delay)} or None
    try:
        heroes = line_ups(args.heroes, args.map, args.rules)
    except ValueError as exc:
        ap.error(str(exc))
    live = None
    if args.live is not None:
        from ..server.live import LiveWriter
        live = LiveWriter("%s-vs-%s" % (args.west.replace(",", "+"), args.east.replace(",", "+")))
        print("watch it live: python scripts/mb.py play, then the Live tab", flush=True)

    def on_window(sim):
        live.window(sim, controllers={u: (args.west if sim.units[u].team == "west" else args.east)
                                      for u in sim.hero_ids})
        time.sleep(max(0.0, args.live))
    replay, summary = play(args.map, args.west, args.east, args.heavy_lane, args.start,
                           delays, args.cap, args.seed, version=args.rules, on_window=on_window if live else None,
                           farming=args.farming, heroes=heroes)
    if live:
        live.end(replay["result"])
    show(summary)
    if args.verify:
        check = verify_replay(replay)
        print("  replay verified:", check["ok"], "(%d windows)" % check["windows_checked"])
    if not args.no_save:
        path = Path(args.out) if args.out else (
            Path(__file__).resolve().parents[3] / "runs" / "replays" /
            ("match-%s-%s-vs-%s.json" % (args.map, args.west.replace(",", "+"),
                                         args.east.replace(",", "+"))))
        path.parent.mkdir(parents=True, exist_ok=True)
        replay["summary"] = summary
        path.write_text(json.dumps(replay, separators=(",", ":")), encoding="utf-8")
        print("  replay saved:", path)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

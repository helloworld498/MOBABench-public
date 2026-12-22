"""Economy, match length and item comparisons with scripted players. No model is called.

    python scripts/mb.py economy --map threereach --rules m3            # natural matches
    python scripts/mb.py economy --map threereach --rules m3 --no-end   # cores cannot fall, to 10:00
    python scripts/mb.py economy --map splitfork --set economy.passive_gold=2 --price 90

Every ordered pair of --styles is played once per --seeds. A seed changes which decisions the
scripts skip (--skip percent of them) and the critical hits, so repeated pairs are not copies.
3v3 and 5v5 are different maps and are never pooled.
"""
from __future__ import annotations

import argparse
import json
import statistics
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

from ..match.baselines import Noisy, make_player
from ..match.setup import CURRENT, VERSIONS, build_match, five_map, match_config
from ..match.shopping import POLICIES, Shopper
from ..sim import make_ruleset
from ..sim.engine import Sim
from ..sim.runner import drive

STYLES = ("farmer", "pusher", "rotator", "skirmisher", "holder", "splitter")
MINUTE = 600


def set_number(cfg: dict, path: str, value) -> None:
    """cfg["a"]["b"] = value for the path "a.b"; the entry must exist."""
    *parents, last = path.split(".")
    for key in parents:
        cfg = cfg[key]
    if last not in cfg:
        raise ValueError("no such number: %s" % path)
    cfg[last] = value


def prepare(job, change=None, tune=None) -> tuple:
    cfg = match_config(job["rules"])
    if tune is not None:
        tune(cfg)
    for path, value in job.get("set", {}).items():
        set_number(cfg, path, value)
    scenario, ruleset = build_match(job["map"], match_cfg=cfg, heroes=job.get("heroes"),
                                    time_cap_ticks=job.get("cap"))
    rules, kits = ruleset["rules"], ruleset["kits"]
    if job.get("price", 100) != 100:
        for it in rules["items"]["items"]:
            it["cost"] = it["cost"] * job["price"] // 100
    if job.get("no_end"):
        kits["core"]["hp"] = 10 ** 8
    if change is not None:
        change(scenario, kits)
    return scenario, make_ruleset(rules, kits)


def play(job, change=None, adapt=None, watch=None, tune=None) -> dict:
    """One match: {"tick", "winner", "reason", "heroes": {id: {...}}}; samples are per minute.

    For experiments: tune(cfg) edits the match rules, change(scenario, kits) edits the match before it is
    built, adapt(bot) may replace a player
    (adapt(bot, team) if it has `by_team`), watch(sim) is called at every decision boundary."""
    scenario, ruleset = prepare(job, change, tune)
    sim = Sim(scenario, ruleset, job["seed"])
    bots = {}
    for i, uid in enumerate(sim.hero_ids):
        bot = make_player(job[sim.units[uid].team])
        if hasattr(bot, "shopper"):
            build = job.get("builds", {}).get(uid)
            policy = job.get("policy", "parts")         # one for everybody, or {team: policy}
            bot.shopper = Shopper(build, policy if isinstance(policy, str) else policy[sim.units[uid].team])
        if adapt is not None:
            bot = adapt(bot, sim.units[uid].team) if getattr(adapt, "by_team", False) else adapt(bot)
        bots[uid] = bot = Noisy(bot, job.get("skip", 0) / 100, job["seed"] * 100 + i)
        bot.reset(sim.static_for(uid), uid)
    eco = sim.match.cfg["economy"]
    whole = {i for i, it in sim.match.items.items() if "recipe" in it} or set(sim.match.items)
    rows = {uid: {"team": sim.units[uid].team, "kit": sim.units[uid].kit, "earned": [], "whole": [],
                  "first": None, "cs": 0, "bounty": 0, "minions": 0, "damage": 0, "alive": 0, "casting": 0,
                  "completed": {}} for uid in sim.hero_ids}
    costs = {uid: min((a["mana"] for a in sim.kits[sim.units[uid].kit]["abilities"].values()
                       if a["mana"]), default=0) for uid in sim.hero_ids}
    done = [0]

    def on_window(_sim):
        for ev, _, spectator in sim.events[done[0]:]:
            if not spectator:
                continue
            if ev["type"] == "bounty":
                rows[ev["unit"]]["bounty"] += ev["gold"]
                if ev["source"] == "minion":
                    rows[ev["unit"]]["minions"] += ev["gold"]
                    rows[ev["unit"]]["cs"] += ev["gold"] > 0
            elif ev["type"] == "buy" and ev["item"] in whole:
                rows[ev["unit"]]["completed"].setdefault(ev["item"], ev["tick"])
                if rows[ev["unit"]]["first"] is None:
                    rows[ev["unit"]]["first"] = ev["tick"]
            elif ev["type"] == "attack_hit" and ev["src"] in rows and ev["dst"] in rows:
                rows[ev["src"]]["damage"] += ev["amount"]
        done[0] = len(sim.events)
        for uid, row in rows.items():
            u = sim.units[uid]
            if u.alive and costs[uid]:
                row["alive"] += 1
                row["casting"] += u.m.get("mana", 0) >= costs[uid] * 1000
            if sim.tick % MINUTE == 0:
                passive = eco["passive_gold"] * ((sim.tick - 1) // eco["passive_interval_ticks"])
                row["earned"].append(eco["start_gold"] + passive + row["bounty"])
                row["whole"].append(sum(i in whole for i in u.m["items"]))
        if watch is not None:
            watch(sim)

    errors = drive(sim, bots, on_window=on_window)
    if errors:
        raise RuntimeError("a scripted player failed: %r" % errors[0])
    for uid, row in rows.items():
        row["reach"] = "ranged" if sim.kits[row["kit"]]["abilities"]["attack"]["r2"] > 6 else "melee"
        row["at_end"] = [eco["start_gold"] + eco["passive_gold"] * ((sim.tick - 1) // eco["passive_interval_ticks"])
                         + row["bounty"], sum(i in whole for i in sim.units[uid].m["items"])]
        row["items"], row["level"] = list(sim.units[uid].m["items"]), sim.units[uid].m["level"]
        row["kills"], row["deaths"] = sim.units[uid].m["kills"], sim.units[uid].m["deaths"]
    return {"job": {k: job[k] for k in ("map", "west", "east", "seed")}, "tick": sim.tick,
            "winner": sim.result["winner"], "reason": sim.result["reason"], "heroes": rows}


def jobs(map_name, rules, styles=STYLES, seeds=(1,), **options) -> list:
    return [{"map": map_name, "rules": rules, "west": w, "east": e, "seed": s, **options}
            for s in seeds for w in styles for e in styles]


def run(todo, workers=8) -> list:
    if workers <= 1:
        return [play(j) for j in todo]
    with ProcessPoolExecutor(workers) as pool:
        return list(pool.map(play, todo))


def quantiles(values) -> dict:
    v = sorted(values)
    if not v:
        return {}
    pick = lambda q: v[min(len(v) - 1, int(q * len(v)))]
    return {"n": len(v), "min": v[0], "p10": pick(.1), "p25": pick(.25), "median": pick(.5),
            "p75": pick(.75), "p90": pick(.9), "max": v[-1],
            "mean": round(statistics.fmean(v), 2)}


def durations(results) -> dict:
    """Match lengths in seconds. A timeout has no natural length, only the cap as a lower bound: `all` counts
    it as the cap, `finished` leaves it out (and so leans towards short matches)."""
    over = [r["tick"] / 10 for r in results if r["reason"] == "max_ticks"]
    return {"matches": len(results), "timeouts": len(over), "all": quantiles([r["tick"] / 10 for r in results]),
            "finished": quantiles([r["tick"] / 10 for r in results if r["reason"] != "max_ticks"])}


def clock(seconds) -> str:
    return "%d:%02d" % divmod(round(seconds), 60)


def show_durations(d) -> None:
    print("  %d matches, %d timeouts (%d%%)" % (d["matches"], d["timeouts"], round(100 * d["timeouts"] / d["matches"])))
    for name in ("finished", "all"):
        if d[name]:
            print("  length, %-9s" % name + "  ".join(
                "%s %5s" % (q, clock(d[name][q])) for q in ("p10", "p25", "median", "p75", "p90")))


def end_state(rows) -> dict:
    """What heroes hold when their match ends, whenever that is."""
    done = [h["at_end"][1] for h in rows]
    return {"n": len(rows), "gold": round(statistics.fmean(h["at_end"][0] for h in rows)),
            "completed": round(statistics.fmean(done), 2), "median": statistics.median_low(done),
            "reached_pct": {k: round(100 * sum(d >= k for d in done) / len(done)) for k in range(1, 7)}}


def summary(results) -> dict:
    heroes = [h for r in results for h in r["heroes"].values()]
    ends = [r["tick"] / 10 for r in results]
    minutes = max((len(h["earned"]) for h in heroes), default=0)
    return {
        "durations": durations(results), "matches": len(results), "draws": sum(r["winner"] is None for r in results),
        "west_wins": sum(r["winner"] == "west" for r in results),
        "seconds": quantiles(ends),
        "ended_by_minute": {m: sum(e < 60 * m for e in ends) for m in range(2, 11)},
        "gold": {m + 1: quantiles([h["earned"][m] for h in heroes if len(h["earned"]) > m])
                 for m in range(minutes)},
        "completed": {m + 1: quantiles([h["whole"][m] for h in heroes if len(h["whole"]) > m])
                      for m in range(minutes)},
        "at_end": {name: end_state(rows) for name, rows in (
            ("all heroes", heroes),
            ("winners", [h for r in results for h in r["heroes"].values() if h["team"] == r["winner"]]),
            ("losers", [h for r in results for h in r["heroes"].values() if r["winner"] not in (None, h["team"])]),
            ("draws", [h for r in results for h in r["heroes"].values() if r["winner"] is None])) if rows},
        "first_item_s": quantiles([h["first"] / 10 for h in heroes if h["first"] is not None]),
        "kits": {k: {"gold_at_end": round(statistics.fmean(h["earned"][-1] for h in rows if h["earned"])),
                     "cs": round(statistics.fmean(h["cs"] for h in rows), 1),
                     "minion_gold": round(statistics.fmean(h["minions"] for h in rows)),
                     "able_to_cast_pct": round(100 * sum(h["casting"] for h in rows)
                                               / max(1, sum(h["alive"] for h in rows))),
                     "kd": "%d/%d" % (sum(h["kills"] for h in rows), sum(h["deaths"] for h in rows))}
                 for k in sorted({h["kit"] for h in heroes})
                 for rows in [[h for h in heroes if h["kit"] == k]]},
    }


def show(title, s) -> None:
    print("%s: %d matches, %d draws, west won %d" % (title, s["matches"], s["draws"], s["west_wins"]))
    show_durations(s["durations"])
    print("  ended before minute: " + "  ".join("%d:%d" % kv for kv in s["ended_by_minute"].items()))
    for name in ("gold", "completed"):
        print("  %s per hero at minute (n, p10, median, mean, p90, max):" % name)
        for m, v in s[name].items():
            if v and m in (2, 4, 6, 8, 10):
                print("    %2d  %4d  %6.0f %6.0f %7.1f %6.0f %6.0f" % (
                    m, v["n"], v["p10"], v["median"], v["mean"], v["p90"], v["max"]))
    print("  when the match ended, whenever that was:")
    for name, v in s["at_end"].items():
        print("    %-10s n %4d, gold %5d, completed items mean %.2f, median %d; at least " % (
            name, v["n"], v["gold"], v["completed"], v["median"])
              + ", ".join("%d: %d%%" % kv for kv in v["reached_pct"].items()))
    if s["first_item_s"]:
        print("  first completed item in s: median %(median).0f, p90 %(p90).0f" % s["first_item_s"])
    for k, v in s["kits"].items():
        print("  %-6s cs %5.1f, gold from minions %4d, k/d %s%s" % (
            k, v["cs"], v["minion_gold"], v["kd"],
            ", can pay for an ability %d%% of the time" % v["able_to_cast_pct"] if v["able_to_cast_pct"] else ""))


def _value(text):
    path, _, value = text.partition("=")
    return path, json.loads(value)


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="mb economy", description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--map", help="default: the 5v5 map of the rules")
    p.add_argument("--rules", default=CURRENT, choices=sorted(VERSIONS))
    p.add_argument("--styles", default=",".join(STYLES))
    p.add_argument("--seeds", type=int, default=1)
    p.add_argument("--skip", type=int, default=10, help="percent of decisions a script skips")
    p.add_argument("--set", type=_value, action="append", default=[], metavar="PATH=NUMBER",
                   help="change one match number, e.g. economy.passive_gold=2")
    p.add_argument("--price", type=int, default=100, help="all item prices in percent")
    p.add_argument("--policy", choices=POLICIES, default="parts")
    p.add_argument("--no-end", action="store_true", help="cores cannot be destroyed")
    p.add_argument("--workers", type=int, default=8)
    p.add_argument("--out", type=Path, help="also write the raw results (JSON)")
    a = p.parse_args(argv)
    a.map = a.map or five_map(a.rules)
    results = run(jobs(a.map, a.rules, a.styles.split(","), range(1, a.seeds + 1), skip=a.skip,
                       set=dict(a.set), price=a.price, policy=a.policy, no_end=a.no_end), a.workers)
    show("%s, rules %s" % (a.map, a.rules), summary(results))
    if a.out:
        a.out.parent.mkdir(parents=True, exist_ok=True)
        a.out.write_text(json.dumps(results), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

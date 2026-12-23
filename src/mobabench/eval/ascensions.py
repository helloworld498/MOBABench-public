"""What each Ascension effect is worth in a fight of five against five, under the real rules. No model is called.

    python scripts/mb.py ascensions --seeds 1-12
    python scripts/mb.py ascensions --only adamant tailwind --level 9 --items 4

Both teams have the same heroes, level and items and start 24 cells apart on open ground, after ten quiet seconds.
Every script hero uses all it has on the nearest enemy, heals and shields the weakest ally in reach, and skips a
tenth of its decisions. One team has the effect, on both sides in turn. The margin is that team's hp left minus the
other's, in points of a full team; without an effect it is 0 on average by construction. It says nothing about
lanes, towers, objectives or walking across the map, so effects that help there are worth more than it shows.
"""
from __future__ import annotations

import argparse
import json
import math
import random
import statistics
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

from ..match.setup import CURRENT, VERSIONS, build_match, match_config
from ..match.shopping import BUILDS
from ..sim.ascension import EFFECTS
from ..sim.engine import Sim
from ..sim.ruleset import effective_stats
from .contests import Captures
from .duels import equip, player

QUIET, LIMIT = 100, 700             # ticks before the first order, and the end
MIDDLE, ROWS = 37, (17, 18, 19)     # open ground on bastion75
BASIC_REACH, SKIP = 10, 0.1


def field(effect, team, level, items, seed, rules=CURRENT) -> Sim:
    cfg = match_config(rules)
    cfg["waves"]["first_tick"] = 10 ** 6
    ob = cfg["objectives"]
    ob["nests"] = ob["warden"] = None
    ob["convergence"]["first_spawn_tick"] = 10 ** 6
    sim = Sim(*build_match("bastion75", match_cfg=cfg), seed)
    rng = random.Random("%s field" % seed)
    cells = rng.sample([(dx, y) for dx in (12, 13, 14) for y in ROWS], 5)
    for i, (dx, y) in enumerate(cells, 1):
        for side, x in (("w", MIDDLE - dx), ("e", MIDDLE + dx)):
            uid = side + str(i)
            sim.units[uid].pos = (x, y)
            equip(sim, uid, level, BUILDS[sim.units[uid].kit][:items])
    if effect is not None:
        n = sim.match.neutrals
        pair = next(k for k, p in ob["convergence"]["ascension"]["combinations"].items() if p and p["id"] == effect)
        n.won[team], n.ascended = pair.split("+"), team
        n.asc.begin(sim, team, n.won[team])
        sim.emit("ascension", sim.teams, team=team, variants=n.won[team], effect=effect)
    return sim


def full(sim, u) -> int:
    return effective_stats(u, sim.kits[u.kit], sim.tick)["max_hp"]


def orders(sim, uid, rng) -> list:
    """Up to two abilities that apply now, then the basic attack."""
    me, kit = sim.units[uid], sim.kits[sim.units[uid].kit]
    dist = lambda u: (u.pos[0] - me.pos[0]) ** 2 + (u.pos[1] - me.pos[1]) ** 2
    others = [sim.units[i] for i in sim.hero_ids if sim.units[i].alive]
    foes = sorted((u for u in others if u.team != me.team and u.id in sim.visible[me.team]), key=lambda u: (dist(u), u.id))
    if not foes:
        far = [u.pos for u in others if u.team != me.team]
        return [{"at": 0, "kind": "move", "path": [list(min(far, key=lambda c: abs(c[0] - me.pos[0])))]}] if far else []
    if sim.match.hk is not None:
        obs = sim.observe(uid)
        return player(sim, uid).window(obs, next(e for e in obs["enemies_visible"] if e["id"] == foes[0].id))
    foe, out, ready = foes[0], [], sim.observe(uid)["available"]
    inside = lambda u, ab: 4 * dist(u) <= ab["r2"] ** 2
    for aid in kit["ability_order"]:
        ab = kit["abilities"][aid]
        if ab["basic"] or not ready[aid] or len(out) == 2:
            continue
        kinds = {e["type"] for e in ab["effects"]}
        if ab["target"] == "ally":
            weak = [u for u in others if u.team == me.team and inside(u, ab) and u.hp * 100 < 75 * full(sim, u)]
            if weak:
                pick = min(weak, key=lambda u: (u.hp / full(sim, u), u.id))
                out.append({"kind": "cast", "ability": aid, "target": pick.id})
        elif ab["target"] == "enemy" and inside(foe, ab):
            out.append({"kind": "cast", "ability": aid, "target": foe.id})
        elif "field" in kinds and inside(foe, ab):
            out.append({"kind": "cast", "ability": aid, "target": list(foe.pos)})
        elif "dash" in kinds and 16 < dist(foe) <= 144 and kit["abilities"][kit["basic"]]["r2"] <= BASIC_REACH:
            out.append({"kind": "cast", "ability": aid, "target": list(foe.pos)})
    out.append({"kind": "attack", "target": foe.id})
    return [{**o, "at": 3 * i} for i, o in enumerate(out)]


def fight(job) -> dict:
    effect, team, level, items, seed, rules = (*job, CURRENT)[:6]
    sim, rng, seen = field(effect, team, level, items, seed, rules), random.Random("%s orders" % seed), Captures()
    alive = lambda t: [sim.units[i] for i in sim.hero_ids if sim.units[i].team == t and sim.units[i].alive]
    fallen = {t: set() for t in sim.teams}
    while sim.tick < LIMIT and not sim.done and all(len(fallen[t]) < 5 for t in sim.teams):
        if sim.tick >= QUIET:
            for uid in sim.hero_ids:
                skip, u = rng.random() < SKIP, sim.units[uid]
                if u.alive and not skip and uid not in fallen[u.team]:
                    sim.submit(uid, {"orders": orders(sim, uid, rng)})

        def note(s):
            seen(s)
            for ev, _, _ in s.events[-40:]:
                if ev["type"] == "death" and ev["unit"] in s.hero_ids:
                    fallen[s.units[ev["unit"]].team].add(ev["unit"])
        sim.advance_window(note)
    left = {t: sum(u.hp / full(sim, u) for u in alive(t) if u.id not in fallen[t]) / 5 for t in sim.teams}
    other = "east" if team == "west" else "west"
    return {"effect": effect, "team": team, "seed": seed, "margin": round(100 * (left[team] - left[other]), 2),
            "tick": sim.tick, "fallen": {t: len(fallen[t]) for t in sim.teams}, "seen": seen.effect}


def table(results) -> dict:
    """{effect: margin, its standard error over seeds, fights won, use per hero minute}"""
    out = {}
    for effect in dict.fromkeys(r["effect"] for r in results):
        rows = [r for r in results if r["effect"] == effect]
        by_seed = [statistics.fmean(r["margin"] for r in rows if r["seed"] == s) for s in sorted({r["seed"] for r in rows})]
        minutes = sum(r["seen"]["seconds"] for r in rows) / 60 or 1
        out[effect or "none"] = {
            "margin": round(statistics.fmean(by_seed), 1),
            "error": round(statistics.stdev(by_seed) / math.sqrt(len(by_seed)), 1) if len(by_seed) > 1 else None,
            "won_pct": round(100 * statistics.fmean((r["margin"] > 0) + (r["margin"] == 0) / 2 for r in rows)),
            "seconds": round(statistics.fmean(r["tick"] - QUIET for r in rows) / 10),
            "active_pct": round(100 * sum(r["seen"]["active"] for r in rows) / 60 / minutes),
            **{k: round(sum(r["seen"][k] for r in rows) / minutes, 1)
               for k in ("uses", "healed", "shielded", "damage", "blocked")}}
    return out


def _seeds(text) -> list:
    a, _, b = text.partition("-")
    return list(range(int(a), int(b or a) + 1))


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="mb ascensions", description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--only", nargs="+", choices=sorted(EFFECTS), default=list(EFFECTS))
    p.add_argument("--level", type=int, default=7)
    p.add_argument("--items", type=int, default=2, help="completed items of every hero")
    p.add_argument("--seeds", type=_seeds, default=_seeds("1-12"), help="like 1-12")
    p.add_argument("--rules", default=CURRENT, choices=[v for v in VERSIONS if "objectives" in match_config(v)])
    p.add_argument("--workers", type=int, default=8)
    p.add_argument("--out", type=Path, help="file for the raw results (JSON)")
    a = p.parse_args(argv)
    todo = [(e, team, a.level, a.items, s, a.rules) for e in [None, *a.only] for s in a.seeds for team in ("west", "east")]
    with ProcessPoolExecutor(a.workers) as pool:
        results = list(pool.map(fight, todo, chunksize=4))
    rows = table(results)
    print("5v5 fights, rules %s, level %d, %d items, %d seeds, both sides; use per minute that a hero lives with it"
          % (a.rules, a.level, a.items, len(a.seeds)))
    print("%-15s %14s %5s %5s %7s %6s %7s %9s %7s %8s" % (
        "", "margin", "won", "secs", "active", "uses", "healed", "shielded", "damage", "blocked"))
    for name, r in sorted(rows.items(), key=lambda kv: -kv[1]["margin"]):
        print("%-15s %+6.1f +/-%4.1f %4d%% %5d %6d%% %6.1f %7.0f %9.0f %7.0f %8.1f" % (
            name, r["margin"], r["error"] or 0, r["won_pct"], r["seconds"], r["active_pct"], r["uses"], r["healed"],
            r["shielded"], r["damage"], r["blocked"]))
    if a.out:
        a.out.parent.mkdir(parents=True, exist_ok=True)
        a.out.write_text(json.dumps({"level": a.level, "items": a.items, "summary": rows, "fights": results}),
                         encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

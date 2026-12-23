"""What the hero kits of rules m4 do in small scripted scenes. No model is called.

    python scripts/mb.py kits burst        # damage of one opening on a Quill that stands still, level 4
    python scripts/mb.py kits last         # seconds each hero lasts against one attacker, level 11 with four items
    python scripts/mb.py kits builds       # damage in 15 s with Force items and with Flux items of similar price
    python scripts/mb.py kits clear        # seconds to clear one enemy wave, by level
    python scripts/mb.py kits duels        # every hero against every other: margin in points of hp
    python scripts/mb.py kits teams        # random teams of five against each other: how often each hero wins
    python scripts/mb.py kits parry        # what Parry stops when a script decides once per second

The scripts use every ability in a fixed way (match/kit_play.py), so the numbers compare heroes in these hands
only. Scenes on open ground say nothing about lanes, towers or objectives.
"""
from __future__ import annotations

import argparse
import json
import random
import statistics
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

from ..match.kit_play import ranked
from ..match.setup import CURRENT, build_match, match_config
from ..match.shopping import BUILDS
from ..sim.engine import Sim
from ..sim.ruleset import effective_stats
from .duels import equip, player

QUIET = 20                          # ticks before the first order
FORCE, FLUX = ["severance", "silverline"], ["spellloom", "eventide"]         # 950 and 1000 gold
MIDDLE, ROWS = 37, (17, 18, 19)     # open ground on bastion75


def kits() -> list:
    return sorted(k for k, v in build_match("bastion75", version=CURRENT)[1]["kits"].items() if ranked(v))


def scene(west, east, seed, level, items=None, gap=4, wave=False) -> Sim:
    """The first heroes of both teams `gap` cells apart, everybody else in the base; items: {uid: item ids}."""
    cfg = match_config(CURRENT)
    cfg["waves"]["first_tick"] = 10 ** 6
    ob = cfg["objectives"]
    ob["nests"] = ob["warden"] = None
    ob["convergence"]["first_spawn_tick"] = 10 ** 6
    fill = lambda team: (list(team) + ["anvil"] * 5)[:5]
    sim = Sim(*build_match("bastion75", match_cfg=cfg, heroes={"west": fill(west), "east": fill(east)}), seed)
    for side, team, sign in (("w", west, -1), ("e", east, 1)):
        rng = random.Random("%s scene" % seed)                  # the same places on both sides
        cells = [(18,)] if len(team) == 1 else rng.sample([(y, d) for y in ROWS for d in (0, 1)], len(team))
        for i, (y, *d) in enumerate(cells, 1):
            uid = side + str(i)
            sim.units[uid].pos = (MIDDLE + sign * (gap // 2 + sum(d)) + (gap % 2 if sign > 0 else 0), y)
            held = (items or {}).get(uid, ())
            equip(sim, uid, level, BUILDS[sim.units[uid].kit][:held] if isinstance(held, int) else held)
    return sim


def full(sim, u) -> int:
    return effective_stats(u, sim.kits[u.kit], sim.tick)["max_hp"]


def act(sim, uid) -> None:
    """One decision: the nearest enemy hero, with everything that applies; to the middle if none is in sight."""
    u, obs = sim.units[uid], sim.observe(uid)
    foes = [e for e in obs["enemies_visible"] if e["alive"]]
    if foes:
        foe = min(foes, key=lambda e: ((e["pos"][0] - u.pos[0]) ** 2 + (e["pos"][1] - u.pos[1]) ** 2, e["id"]))
        sim.submit(uid, {"orders": player(sim, uid).window(obs, foe)})
    else:
        sim.submit(uid, {"orders": [{"at": 0, "kind": "move", "path": [[MIDDLE, u.pos[1]]]}]})


def hits(sim, start, src, dst) -> int:
    return sum(ev["amount"] for ev, _, _ in sim.events if ev["type"] == "attack_hit" and ev["tick"] >= start
               and ev["src"] == src and ev["dst"] == dst)


def wait(sim) -> None:
    while sim.tick < QUIET:
        sim.advance_window()


def burst(job) -> dict:
    """Damage within one, two and three seconds on a Quill without items that does nothing."""
    kit, level, seed = job
    sim = scene([kit], ["quill"], seed, level, gap=3)
    wait(sim)
    foe, out = sim.units["e1"], []
    whole = full(sim, foe)
    foe.mods.append({"stat": "max_hp", "add": 10 ** 6})
    foe.hp = 10 ** 6
    for _ in range(3):
        act(sim, "w1")
        sim.advance_window()
        out.append(100 * hits(sim, QUIET, "w1", "e1") / whole)
    return {"kit": kit, "level": level, "pct": out}


def last(job) -> dict:
    """Seconds until `kit` falls to one attacker, both using everything; the attacker is healed every second."""
    kit, foe, level, items, seed = job
    sim = scene([foe], [kit], seed, level, {"w1": items, "e1": items}, gap=5)      # odd: see movement ties
    wait(sim)
    while sim.units["e1"].alive and sim.tick < QUIET + 900:
        sim.units["w1"].hp = full(sim, sim.units["w1"])
        act(sim, "w1"), act(sim, "e1")
        sim.advance_window()
    dead = next((ev["tick"] for ev, _, _ in sim.events if ev["type"] == "death" and ev["unit"] == "e1"), sim.tick)
    return {"kit": kit, "foe": foe, "seconds": (dead - QUIET) / 10}


def builds(job) -> dict:
    """Damage in 15 seconds on an Anvil with both resistance items that stands still and is healed every second."""
    kit, level, held, seed = job
    sim = scene([kit], ["anvil"], seed, level, {"w1": FLUX if held == "flux" else FORCE,
                                                "e1": ["bastion_plate", "null_horizon"]}, gap=2)
    wait(sim)
    for _ in range(15):
        sim.units["e1"].hp = full(sim, sim.units["e1"])
        act(sim, "w1")
        sim.advance_window()
    return {"kit": kit, "held": held, "damage": hits(sim, QUIET, "w1", "e1")}


def clear(job) -> dict:
    """Seconds until six minions that stand still (four melee, two ranged) are dead."""
    kit, level, seed = job
    sim = scene([kit], ["anvil"], seed, level, gap=3)
    sim.units["e1"].pos = tuple(sim.units["e1"].m["spawn"])
    for i, dx in enumerate((2, 3, 3, 4, 5, 5)):
        sim.match._add_unit(sim, "em%04d" % i, "east", "minion_ranged" if i > 3 else "minion_melee", "minion",
                            (MIDDLE + dx, ROWS[i % 3]), {"lane": 0, "wp": 1, "died": None}).stun_until = 10 ** 6
    wait(sim)
    while any(u.kind == "minion" and u.alive for u in sim.units.values()) and sim.tick < QUIET + 600:
        me, obs = sim.units["w1"], sim.observe("w1")
        foes = [u for u in obs["units_other"] if u["kind"] == "minion"]
        if foes:
            foe = min(foes, key=lambda e: ((e["pos"][0] - me.pos[0]) ** 2 + (e["pos"][1] - me.pos[1]) ** 2, e["id"]))
            sim.submit("w1", {"orders": player(sim, "w1").window(obs, foe)})
        sim.advance_window()
    return {"kit": kit, "level": level, "seconds": (sim.tick - QUIET) / 10}


def fight(job) -> dict:
    """Two teams of any size with everything they have; margin of the west in points of a full team."""
    west, east, level, items, seed = job
    sim = scene(west, east, seed, level, {s + str(i): items for s, t in (("w", west), ("e", east))
                                          for i in range(1, len(t) + 1)}, gap=8)
    wait(sim)
    mine = {t: [s + str(i) for i in range(1, len(k) + 1)] for t, s, k in (("west", "w", west), ("east", "e", east))}
    fallen, n = set(), len(sim.events)
    parry = {"casts": 0, "stopped": 0}
    while sim.tick < QUIET + 600 and all(set(v) - fallen for v in mine.values()):
        for uid in mine["west"] + mine["east"]:
            if uid not in fallen:
                act(sim, uid)
        sim.advance_window()
        for ev, _, _ in sim.events[n:]:
            if ev["type"] == "death":
                fallen.add(ev["unit"])
            elif ev["type"] == "cast" and ev["ability"] == "parry":
                parry["casts"] += 1
            elif ev["type"] == "parry":
                parry["stopped"] += 1
        n = len(sim.events)
    left = {t: sum(sim.units[u].hp / full(sim, sim.units[u]) for u in v if u not in fallen) / len(v)
            for t, v in mine.items()}
    return {"west": west, "east": east, "margin": 100 * (left["west"] - left["east"]), "seconds": (sim.tick - QUIET) / 10,
            "parry": parry}


# ---------------------------------------------------------------- the studies
def run(what, args) -> tuple:
    """(rows of a table, raw results)"""
    ten, seeds = kits(), args.seeds
    mean = lambda rows, key, **m: statistics.fmean(r[key] for r in rows if all(r[k] == v for k, v in m.items()))
    with ProcessPoolExecutor(args.workers) as pool:
        go = lambda f, todo: list(pool.map(f, todo, chunksize=4))
        if what == "burst":
            raw = go(burst, [(k, args.level or 4, s) for k in ten for s in seeds])
            by = {k: [statistics.fmean(r["pct"][i] for r in raw if r["kit"] == k) for i in range(3)] for k in ten}
            return [["", "1 s", "2 s", "3 s"]] + [[k, *("%d%%" % p for p in by[k])] for k in sorted(ten, key=lambda k: -by[k][2])], raw
        if what == "last":
            foes = [k for k in ten if k not in ("anvil", "thorn", "bastion", "mend")]
            raw = go(last, [(k, f, args.level or 11, 4, s) for k in ten for f in foes for s in seeds])
            return [["", *foes, "mean"]] + [[k, *("%.0f" % mean(raw, "seconds", kit=k, foe=f) for f in foes),
                                             "%.0f" % mean(raw, "seconds", kit=k)] for k in ten], raw
        if what == "builds":
            raw = go(builds, [(k, args.level or 9, h, s) for k in ten for h in ("force", "flux") for s in seeds])
            by = {(k, h): mean(raw, "damage", kit=k, held=h) for k in ten for h in ("force", "flux")}
            return [["", "force", "flux", "flux/force"]] + [
                [k, "%d" % by[k, "force"], "%d" % by[k, "flux"], "%.2f" % (by[k, "flux"] / by[k, "force"])] for k in ten], raw
        if what == "clear":
            levels = (1, 3, 5, 7, 9, 12)
            raw = go(clear, [(k, lv, s) for k in ten for lv in levels for s in seeds])
            return [["level", *map(str, levels)]] + [
                [k, *("%.0f" % mean(raw, "seconds", kit=k, level=lv) for lv in levels)] for k in ten], raw
        if what in ("duels", "parry"):
            lv = args.level or 7
            raw = go(fight, [([a], [b], lv, 2, s) for a in ten for b in ten if a != b and (
                what == "duels" or "rasp" in (a, b)) for s in seeds])
            if what == "parry":
                foes = [k for k in ten if k != "rasp"]
                rows = {f: [r["parry"] for r in raw if f in (r["west"][0], r["east"][0])] for f in foes}
                return [["Rasp against", "parries", "stopped a hit"]] + [
                    [f, str(sum(p["casts"] for p in v)), "%d%%" % (100 * sum(p["stopped"] for p in v) / max(1, sum(
                        p["casts"] for p in v)))] for f, v in rows.items()], raw
            cell = lambda a, b: statistics.fmean([r["margin"] for r in raw if (r["west"], r["east"]) == ([a], [b])]
                                                 + [-r["margin"] for r in raw if (r["west"], r["east"]) == ([b], [a])])
            table = {a: {b: cell(a, b) for b in ten if b != a} for a in ten}
            return [["", *(b[:6] for b in ten), "mean"]] + [
                [a, *("%+.0f" % table[a][b] if a != b else "" for b in ten), "%+.0f" % statistics.fmean(table[a].values())]
                for a in sorted(ten, key=lambda a: -statistics.fmean(table[a].values()))], raw
        todo = []
        for s in seeds:                                 # five against the other five, both sides
            order = random.Random("%s teams" % s).sample(ten, 10)
            todo += [(order[:5], order[5:], args.level or 9, 3, s), (order[5:], order[:5], args.level or 9, 3, s)]
        raw = go(fight, todo)
        won = {k: [100 * (m > 0) + 50 * (m == 0) for r in raw for m in [r["margin"] if k in r["west"] else -r["margin"]]]
               for k in ten}
        rows = [[k, "%d%%" % statistics.fmean(won[k])] for k in sorted(ten, key=lambda k: -statistics.fmean(won[k]))]
        west = statistics.fmean(100 * (r["margin"] > 0) + 50 * (r["margin"] == 0) for r in raw)
        return [["hero", "fights won"], *rows, ["(west)", "%d%%" % west],
                ["(seconds)", "%.0f" % statistics.fmean(r["seconds"] for r in raw)]], raw


STUDIES = ("burst", "last", "builds", "clear", "duels", "teams", "parry")


def _seeds(text) -> list:
    a, _, b = text.partition("-")
    return list(range(int(a), int(b or a) + 1))


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="mb kits", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("what", nargs="+", choices=STUDIES)
    p.add_argument("--level", type=int, help="instead of the level named above")
    p.add_argument("--seeds", type=_seeds, default=_seeds("1-4"), help="like 1-4")
    p.add_argument("--workers", type=int, default=8)
    p.add_argument("--out", type=Path, help="folder for the raw results (JSON)")
    a = p.parse_args(argv)
    for what in a.what:
        rows, raw = run(what, a)
        print("%s, rules %s, seeds %d-%d%s" % (what, CURRENT, a.seeds[0], a.seeds[-1], ", level %d" % a.level if a.level else ""))
        for row in rows:
            print("  %-13s" % row[0] + "".join("%9s" % c for c in row[1:]))
        if a.out:
            a.out.mkdir(parents=True, exist_ok=True)
            name = "%s%s-seeds%d-%d.json" % (what, "-level%d" % a.level if a.level else "", a.seeds[0], a.seeds[-1])
            (a.out / name).write_text(json.dumps({"rules": CURRENT, "table": rows, "raw": raw}), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

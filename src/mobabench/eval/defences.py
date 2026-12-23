"""What each part of the layered defences (rules m3.1) does to scripted 5v5 matches.

    python scripts/mb.py defences --sets full plain plain,+layers full,-supers --seeds 1
    python scripts/mb.py defences --sets full,hp=70,inhibitor=90 --map bastion75 --out runs/studies/x

A set starts from `full` (the rules as configured) or `plain` (the same map with the numbers of m3: two towers
per lane, then the core) and lists changes:

  +x / -x   one part on or off: %s
  key=n     a number: %s

  layers    base towers, inhibitor and core towers        hp       their hit points (off: tower 1400, core 2400)
  resist    Plating and Insulation of structures (off: growth goes too)      growth   how they grow per minute
  damage    tower damage (off: 80)                        supers   super minions
  levels    levels 9 to 12                                timing   6 s recall, and respawn times after m3
  Rules m3.2 (in m3.1 these change nothing):
  aggression  towers are called by hits on their allies   scaling  tower damage grows by the minute
  ramp      40%% per hit, kept across heroes (off: m3.1)   pierce   towers ignore 30%% of Plating
  deaths    respawn time by level (off: m3.1)
  nests, convergence, warden, sovereign   one kind of neutral objective (without convergence: no sovereign)
  ascension   the effects of Ascension; ascension=NAME: every pair of variants gives this one
  hp, resist, growth, damage, supers = percent of the configured number (supers: hit points and damage)
  inhibitor = seconds until it returns; cap = match length in seconds
  minions = percent of its damage that a tower deals to minions (rules m3.2)

Scripts play every pair of styles, both sides, with the same seeds for every set. With --defend each script also
answers attacks on its own structures (eval/endings.py). With --contest both teams (or only west, or east) also
go for the neutral objectives together (eval/contests.py). The cap is that of the rules in every set, 60 minutes in
5v5 (m3 itself stops at 10). No model is called.
"""
from __future__ import annotations

import argparse
import copy
import json
import statistics
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

from ..match.baselines import player_names
from ..match.setup import CURRENT, LAYERED_MAP, VERSIONS, line_ups, match_config
from ..sim.ascension import EFFECTS
from . import contests
from .economy import STYLES, clock, durations, end_state, jobs, play, show_durations
from .endings import Defended

PARTS = ("layers", "hp", "resist", "growth", "damage", "supers", "levels", "timing",
         "aggression", "scaling", "ramp", "pierce", "deaths", "nests", "convergence", "warden", "sovereign", "ascension")
NUMBERS = ("hp", "resist", "growth", "damage", "supers", "inhibitor", "cap", "minions")
TOWERS = ("tower_outer", "tower_inner", "tower_base")
FIGHT_GAP = 50              # ticks without a hit between two heroes that end a fight
__doc__ = __doc__ % (", ".join(PARTS), ", ".join(NUMBERS))


# ---------------------------------------------------------------- the changes
def parse_set(text) -> tuple:
    """"full,-supers,hp=70" -> (parts that are on, {number: value})."""
    base, *rest = text.split(",")
    if base not in ("full", "plain"):
        raise ValueError("a set starts with full or plain: %r" % text)
    on, numbers = set(PARTS if base == "full" else ()), {}
    for change in rest:
        key, eq, value = change.partition("=")
        if eq and key in NUMBERS and value.isdigit() and int(value) > 0:
            numbers[key] = int(value)
        elif key == "ascension" and value in EFFECTS:
            numbers[key] = value
        elif not eq and change[:1] in ("+", "-") and change[1:] in PARTS:
            (on.add if change[0] == "+" else on.discard)(change[1:])
        else:
            raise ValueError("unknown change %r in %r" % (change, text))
    return on, numbers


M3_1_RAMP = {"pct_per_hit": 50, "max_bonus_pct": 200, "reset_ticks": 30}
M3_RESPAWN = {"base_ticks": 80, "per_minute_ticks": 30}


def tuner(on, numbers):
    """Edits the match rules: which mechanics and structures exist, and timing."""
    def tune(cfg):
        d, mech = copy.deepcopy(cfg["defences"]), copy.deepcopy(cfg["mechanics"])
        if "layers" not in on:
            d.update(tiers=["outer", "inner"], core_towers=None, inhibitor=None)
            mech.pop("inhibitor"), mech.pop("super_minions", None)
        if "supers" not in on:
            mech.pop("super_minions", None)
        if "levels" not in on:
            cfg["levels"] = dict(cfg["levels"], xp_to_reach=cfg["levels"]["xp_to_reach"][:8])
        if "timing" not in on:
            cfg["recall"] = {"channel_ticks": 40}
            cfg["respawn"] = M3_RESPAWN
        elif "deaths" not in on:
            cfg["respawn"] = dict(M3_RESPAWN, max_ticks=400)
        for part in cfg.get("objectives", {}):
            if part in PARTS and (part not in on or part == "sovereign" and "convergence" not in on):
                cfg["objectives"][part] = None
        if cfg.get("objectives", {}).get("convergence"):
            asc = cfg["objectives"]["convergence"]["ascension"]
            if "ascension" not in on:
                asc["combinations"] = {}
            elif "ascension" in numbers:
                one = next(p for p in asc["combinations"].values() if p and p["id"] == numbers["ascension"])
                asc["combinations"] = {k: one for k in asc["combinations"]}
        if "aggression" not in on:
            mech.pop("tower_aggression", None)
        elif "minions" in numbers:
            mech["tower_aggression"]["minion_damage_pct"] = numbers["minions"]
        if "scaling" not in on:
            mech.pop("tower_growth", None)
        if "ramp" not in on:
            mech["tower_ramp"] = M3_1_RAMP
        if "inhibitor" in numbers and "inhibitor" in mech:
            mech["inhibitor"]["respawn_ticks"] = numbers["inhibitor"] * 10
        if "supers" in numbers and "super_minions" in mech:
            mech["super_minions"]["hp_per_step"] = mech["super_minions"]["hp_per_step"] * numbers["supers"] // 100
        cfg["defences"], cfg["mechanics"] = d, mech
    return tune


def changer(on, numbers):
    """Edits the kits of structures and super minions."""
    def scale(value, name):
        return value * numbers[name] / 100 if name in numbers else value

    def damage(kit, f):
        for ab in kit["abilities"]:
            for e in ab["effects"]:
                e["amount"] = f(e["amount"])
                if "pierce" not in on:
                    e.pop("penetration_pct", None)

    def change(scenario, kits):
        for kid in (*TOWERS, "inhibitor", "core_guarded"):
            kit = kits[kid] = copy.deepcopy(kits[kid])
            kit["hp"] = round(scale(kit["hp"], "hp")) if "hp" in on else 2400 if kid == "core_guarded" else 1400
            for k in kit["resist"]:
                part = "growth" if k.endswith("_per_minute") else "resist"
                kit["resist"][k] = (round(scale(kit["resist"][k], part), 1) if part in numbers
                                    else kit["resist"][k]) if {part, "resist"} <= on else 0
            damage(kit, (lambda a: round(scale(a, "damage"))) if "damage" in on else lambda a: 80)
        kit = kits["minion_super"] = copy.deepcopy(kits["minion_super"])
        kit["hp"] = round(scale(kit["hp"], "supers"))
        damage(kit, lambda a: round(scale(a, "supers")))
    return change


# ---------------------------------------------------------------- one match
class Watch:
    """Structures, gold, fights between heroes and what super minions hit, from the event log."""

    def __init__(self):
        self.done, self.falls, self.returns, self.fights, self.gold_rows = 0, [], [], [], []
        self.gold = {"west": 0, "east": 0}
        self.damage = {"hero": 0, "minion": 0, "super": 0}
        self.supers = 0
        self.known = set()

    def __call__(self, sim) -> None:
        units = sim.units
        for uid in sim.order_ids:
            if units[uid].kit == "minion_super" and uid not in self.known:
                self.known.add(uid)
        for ev, _, spectator in sim.events[self.done:]:
            if not spectator:
                continue
            kind = ev["type"]
            if kind == "bounty":
                self.gold[units[ev["unit"]].team] += ev["gold"]
            elif kind == "structure_destroyed":
                self.falls.append([ev["tick"], ev["kind"], ev["team"], ev["unit"]])
            elif kind == "structure_restored":
                self.returns.append([ev["tick"], ev["team"]])
            elif kind == "attack_hit":
                src, dst = units.get(ev["src"]), units.get(ev["dst"])
                if src is None or dst is None:
                    continue
                if dst.kind in ("tower", "inhibitor", "core"):
                    name = "super" if src.kit == "minion_super" else src.kind
                    self.damage[name] = self.damage.get(name, 0) + ev["amount"]
                elif src.kind == dst.kind == "hero":
                    self.hit(ev["tick"], src, dst)
        self.done = len(sim.events)
        if sim.tick % 300 == 0:
            self.gold_rows.append([sim.tick, self.gold["west"], self.gold["east"]])

    def hit(self, tick, a, b) -> None:
        """Hits that share a hero within FIGHT_GAP belong to one fight."""
        mine, rest = {"start": tick, "end": tick, "west": set(), "east": set()}, []
        mine[a.team].add(a.id), mine[b.team].add(b.id)
        for f in self.fights:
            if tick - f["end"] <= FIGHT_GAP and (f["west"] & mine["west"] or f["east"] & mine["east"]):
                mine["start"] = min(mine["start"], f["start"])
                mine["west"] |= f["west"]
                mine["east"] |= f["east"]
            else:
                rest.append(f)
        self.fights = rest + [mine]

    def report(self, sim) -> dict:
        eco, size = sim.match.cfg["economy"], len(sim.hero_ids) // 2
        base = lambda tick: size * (eco["start_gold"] + eco["passive_gold"] * (tick // eco["passive_interval_ticks"]))
        return {"falls": self.falls, "returns": self.returns, "damage": self.damage, "supers": len(self.known),
                "gold": [[t, w + base(t), e + base(t)] for t, w, e in self.gold_rows],
                "fights": [[f["start"], f["end"], len(f["west"]), len(f["east"])] for f in self.fights]}


def trace(job) -> dict:
    on, numbers = parse_set(job["set_name"])
    watch, captures, last = Watch(), contests.Captures(), []

    def see(sim):
        last[:] = [sim]
        watch(sim)
        captures(sim)

    def adapt(bot, team):
        if job.get("contest") in ("both", team):
            bot = contests.Contested(bot)
        return Defended(bot) if job["defend"] else bot
    adapt.by_team = True
    result = play(job, tune=tuner(on, numbers), change=changer(on, numbers), watch=see,
                  adapt=adapt)
    result.update(set=job["set_name"], defend=job["defend"],
                  trace={**watch.report(last[0]), "objectives": captures.report()})
    return result


# ---------------------------------------------------------------- the summary
def pct(part, whole) -> str:
    return "%d of %d" % (part, whole)


def summary(results) -> dict:
    """Everything the balance questions need, from saved results."""
    won = [r for r in results if r["winner"]]
    first = lambda r, kind: next((f for f in r["trace"]["falls"] if f[1] == kind), None)
    med = lambda v: round(statistics.median(v)) if v else None
    towers = [first(r, "tower") for r in results if first(r, "tower")]
    inhibitors = [(r, first(r, "inhibitor")) for r in results if first(r, "inhibitor")]
    falls = [(r, f) for r in results for f in r["trace"]["falls"] if f[1] == "inhibitor"]
    back = [any(t > f[0] and team == f[2] for t, team in r["trace"]["returns"]) or r["winner"] == f[2] for r, f in falls]
    held = sum(back)            # the team survived until it returned; falls cut off by the time cap say nothing
    known = sum(b or r["winner"] is not None for b, (r, _) in zip(back, falls))
    size = 3 if len(results[0]["heroes"]) == 10 else 2
    big = [sum(min(f[2], f[3]) >= size for f in r["trace"]["fights"]) / (r["tick"] / 600) for r in results]
    behind = 0
    for r in won:
        me = 1 if r["winner"] == "west" else 2
        behind += any(row[me] * 10 <= row[3 - me] * 9 for row in r["trace"]["gold"])
    damage = {k: sum(r["trace"]["damage"].get(k, 0) for r in results) for k in ("hero", "minion", "super")}
    styles = {}
    for r in results:
        for side in ("west", "east"):
            if r["job"]["west"] != r["job"]["east"]:
                styles.setdefault(r["job"][side], []).append(
                    1 if r["winner"] == side else 0 if r["winner"] else .5)
    return {
        "durations": durations(results), "west_wins": sum(r["winner"] == "west" for r in won), "decided": len(won),
        "first_tower_s": med([f[0] / 10 for f in towers]), "first_inhibitor_s": med([f[0] / 10 for _, f in inhibitors]),
        "matches_with_inhibitor": len(inhibitors), "inhibitors_per_match": round(len(falls) / len(results), 2),
        "inhibitors_outlasted": [held, known],
        "first_inhibitor_won": [sum(r["winner"] not in (None, f[2]) for r, f in inhibitors),
                                sum(r["winner"] is not None for r, f in inhibitors)],
        "first_inhibitor_to_end_s": med([(r["tick"] - f[0]) / 10 for r, f in inhibitors if r["winner"]]),
        "comebacks": [behind, len(won)], "big_fights_per_minute": round(statistics.fmean(big), 2),
        "structure_damage_pct": {k: round(100 * v / max(1, sum(damage.values()))) for k, v in damage.items()},
        "supers_per_match": round(statistics.fmean(r["trace"]["supers"] for r in results), 1),
        "level_at_end": round(statistics.fmean(h["level"] for r in won or results for h in r["heroes"].values()), 1),
        "items_at_end": end_state([h for r in won or results for h in r["heroes"].values()]),
        "style_points_pct": {k: round(100 * statistics.fmean(v)) for k, v in sorted(styles.items())},
        "objectives": contests.summary(results)}


def show(title, results) -> dict:
    s = summary(results)
    print(title)
    show_durations(s["durations"])
    at = lambda v: "never" if v is None else clock(v)
    print("  first tower %s, first inhibitor %s (in %d matches); inhibitors per match %.2f, outlasted %s" % (
        at(s["first_tower_s"]), at(s["first_inhibitor_s"]), s["matches_with_inhibitor"], s["inhibitors_per_match"],
        pct(*s["inhibitors_outlasted"])))
    print("  first inhibitor -> win %s, %s later; comebacks from 10%% less gold %s; west won %s" % (
        pct(*s["first_inhibitor_won"]), at(s["first_inhibitor_to_end_s"]), pct(*s["comebacks"]),
        pct(s["west_wins"], s["decided"])))
    print("  decided matches end at level %.1f with %.1f items (four or more: %d%%); big fights per minute %.2f" % (
        s["level_at_end"], s["items_at_end"]["completed"], s["items_at_end"]["reached_pct"][4],
        s["big_fights_per_minute"]))
    print("  damage to structures: %s; supers per match %.1f" % (
        ", ".join("%s %d%%" % kv for kv in s["structure_damage_pct"].items()), s["supers_per_match"]))
    print("  points by script: " + ", ".join("%s %d%%" % kv for kv in s["style_points_pct"].items()))
    if any(r["trace"].get("objectives", {}).get("rows") for r in results):
        contests.show(s["objectives"], clock)
    return s


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="mb defences", description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--sets", nargs="+", default=["full"], metavar="SET")
    p.add_argument("--map", default=LAYERED_MAP)
    p.add_argument("--rules", default=CURRENT, choices=[v for v in VERSIONS if "defences" in match_config(v)])
    p.add_argument("--styles", default=",".join(STYLES), help="scripts that meet each other")
    p.add_argument("--versus", help="only matches between these scripts and --styles, both sides")
    p.add_argument("--seeds", type=int, nargs="+", default=[1])
    p.add_argument("--skip", type=int, default=10, help="percent of decisions a script skips")
    p.add_argument("--defend", action="store_true", help="every script answers attacks on its own structures")
    p.add_argument("--contest", choices=("both", "west", "east"), help="teams that go for the neutral objectives")
    p.add_argument("--heroes", nargs="+", metavar="TEAM=HERO,...", help="line-ups, e.g. east=bastion,rasp,reaper,fang,thorn")
    p.add_argument("--workers", type=int, default=8)
    p.add_argument("--out", type=Path, help="folder for the raw results (JSON, one file per set)")
    a = p.parse_args(argv)
    styles, versus = a.styles.split(","), a.versus.split(",") if a.versus else []
    for name in set(styles + versus) - set(player_names()):
        p.error("unknown script %r" % name)
    todo = []
    try:
        heroes = line_ups(a.heroes, a.map, a.rules)
    except ValueError as exc:
        p.error(str(exc))
    for text in a.sets:
        try:
            cap = parse_set(text)[1].get("cap")
        except ValueError as exc:
            p.error(str(exc))
        options = dict(skip=a.skip, set_name=text, defend=a.defend, contest=a.contest, cap=None if cap is None else cap * 10,
                       heroes=heroes)
        batch = jobs(a.map, a.rules, styles + [v for v in versus if v not in styles], a.seeds, **options)
        if versus:
            batch = [j for j in batch if (j["west"] in versus) != (j["east"] in versus)]
        todo.append(batch)
    with ProcessPoolExecutor(a.workers) as pool:
        results = iter(list(pool.map(trace, [j for batch in todo for j in batch])))
    for text, batch in zip(a.sets, todo):
        part = [next(results) for _ in batch]
        name = "%s, rules %s, %s%s" % (a.map, a.rules, text, (", all scripts defend" if a.defend else "") + (", objectives: " + a.contest if a.contest else ""))
        s = show(name, part)
        if a.out:
            a.out.mkdir(parents=True, exist_ok=True)
            file = "-".join([a.map, text.replace(",", "_"), *(["vs-" + "+".join(versus)] if versus else []),
                             *(["defend"] if a.defend else []), *(["contest-" + a.contest] if a.contest else []), "seed" + "+".join(map(str, a.seeds))])
            (a.out / (file + ".json")).write_text(json.dumps({"name": name, "summary": s, "matches": part}),
                                                  encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

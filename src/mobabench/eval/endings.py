"""Why matches end when they do: traces scripted matches and changes one suspected cause at a time.

    python scripts/mb.py endings --map threereach                       # trace m3 as it is
    python scripts/mb.py endings --map threereach --only core_hp        # one change, same pairs and seeds

Every change is an experiment on a copy of the rules or on the players; no rules version is touched.

  tower_hp    towers have half as many hit points again
  core_hp     the core has twice its hit points
  all_lanes   the core opens when the towers of all lanes are down (m3: of any one lane)
  base_towers two more towers beside the core; they open as the core does in m3, and shield the core
  level_field no lead can grow: every bounty is split evenly with the opposite hero, so both teams have the
              same income and the total stays what it was
  defend      players as before, but as many living heroes as attack an own open structure go and fight there

No model is called.
"""
from __future__ import annotations

import argparse
import json
import statistics
from pathlib import Path

from ..match.baselines import d2
from ..match.setup import VERSIONS
from ..match.wave_bots import Holder
from .economy import STYLES, clock, durations, end_state, jobs, play, show_durations

BASE_TOWERS = {"splitfork": ((7, 17), (7, 23)), "threereach": ((9, 29), (9, 35))}      # west; east mirrored
CHANGES = ("none", "tower_hp", "core_hp", "all_lanes", "base_towers", "level_field", "defend")
NEAR = 12            # cells from a core that count as being there
GAP = 100            # ticks without damage that end an attack on a structure


# ---------------------------------------------------------------- the changes
def change_match(changes, map_name):
    def change(scenario, kits):
        if "tower_hp" in changes:
            kits["tower"]["hp"] = kits["tower"]["hp"] * 3 // 2
        if "core_hp" in changes:
            kits["core"]["hp"] *= 2
        guards, units = scenario["match"]["guards"], scenario["units"]
        cores = {u["team"]: u["id"] for u in units if u["kind"] == "core"}
        if "all_lanes" in changes:
            for core in cores.values():
                guards[core] = [[t for group in guards[core] for t in group]]
        if "base_towers" in changes:
            width = len(scenario["map"]["rows"][0])
            for team, core in cores.items():
                ids = []
                for i, (x, y) in enumerate(BASE_TOWERS[map_name]):
                    ids.append("%st_base_%d" % (team[0], i + 1))
                    units.append({"id": ids[-1], "team": team, "kit": "tower", "kind": "tower",
                                  "pos": [x if team == "west" else width - 1 - x, y]})
                    guards[ids[-1]] = [list(group) for group in guards[core]]
                guards[core] = [ids]
    return change


class Duty(Holder):
    """Says what a defender would do now; `called` is False when this hero is not needed at home."""
    name = "duty"

    def team_plan(self):
        for s in sorted(self.own_structs, key=lambda s: (s["type"] != "core", s["id"])):
            foes = self.foes_near(s["pos"], NEAR if s["type"] == "core" else 10) if s["vulnerable"] else []
            if not foes:
                continue

            def eta(a):
                walk = max(abs(a["pos"][i] - s["pos"][i]) for i in (0, 1)) * 1000 // a["speed_mc"]
                home = max(abs(self.spawn[i] - s["pos"][i]) for i in (0, 1)) * 1000 // a["speed_mc"]
                return min(walk, self.rules["recall"]["channel_ticks"] + home), a["id"]
            if self.uid not in [a["id"] for a in sorted(self.team_up, key=eta)[:len(foes)]]:
                continue
            self.called = True
            near = [e for e in self.foe_heroes if d2(e["pos"], s["pos"]) <= 196]
            if near and d2(self.pos, s["pos"]) <= 225:
                return self.fight(min(near, key=lambda e: (e["hp"], e["id"])))
            x = s["pos"][0] + (-2 if self.west else 2)
            return self.go(self.spawn if s["type"] == "core" else (x, s["pos"][1]))
        return [{"kind": "hold"}]


class Defended:
    """A player that answers attacks on its own structures and otherwise plays as before."""

    def __init__(self, bot):
        self.bot, self.duty, self.label = bot, Duty(), bot.label
        self.duty.shopper = bot.shopper

    def reset(self, static, unit_id) -> None:
        self.bot.reset(static, unit_id)
        self.duty.reset(static, unit_id)

    def act(self, obs):
        own = self.bot.act(obs)
        self.duty.called = False
        answer = self.duty.act(obs)
        return answer if self.duty.called else own


class Field:
    """Splits every bounty of the last second between its hero and the opposite one."""

    def __init__(self):
        self.done = 0

    def __call__(self, sim) -> None:
        new = [ev for ev, _, spectator in sim.events[self.done:] if spectator and ev["type"] == "bounty"]
        teams = [[u for u in sim.hero_ids if sim.units[u].team == t] for t in ("west", "east")]
        opposite = {a: b for x, y in (teams, teams[::-1]) for a, b in zip(x, y)}
        for ev in new if not sim.done else ():
            m = sim.units[ev["unit"]].m
            gold, xp = min(ev["gold"] // 2, m["gold"]), min(ev["xp"] // 2, m["xp"])
            m["gold"] -= gold
            m["xp"] -= xp                 # a level that was just reached stays
            sim.emit("bounty", (), unit=ev["unit"], gold=-gold, xp=-xp, source="level_field")
            sim.match.reward(sim, sim.units[opposite[ev["unit"]]], gold, xp, "level_field")
        self.done = len(sim.events)


# ---------------------------------------------------------------- the trace
class Trace:
    """Damage to structures, who was there, and the gold of both teams, second by second."""

    def __init__(self):
        self.done, self.hits, self.fell, self.core, self.rows = 0, {}, {}, None, []
        self.gold = {"west": 0, "east": 0}

    def __call__(self, sim) -> None:
        units = sim.units
        structs = [units[u] for u in sim.match.struct_ids]
        for ev, _, spectator in sim.events[self.done:]:
            if not spectator:
                continue
            if ev["type"] == "bounty" and ev["source"] != "level_field":
                self.gold[units[ev["unit"]].team] += ev["gold"]
            elif ev["type"] == "attack_hit" and ev["dst"] in units and units[ev["dst"]].kind in ("tower", "core"):
                src = units.get(ev["src"])
                self.hits.setdefault(ev["dst"], []).append(
                    (ev["tick"], ev["amount"], "hero" if src is not None and src.kind == "hero" else "minion"))
        self.done = len(sim.events)
        for s in structs:
            if not s.alive and s.id not in self.fell:
                self.fell[s.id] = sim.tick
        heroes = [units[u] for u in sim.hero_ids]
        row = {"tick": sim.tick, "gold": dict(self.gold)}
        for s in structs:
            if s.kind == "core":
                foe = [h for h in heroes if h.team != s.team and h.alive]
                own = [h for h in heroes if h.team == s.team and h.alive]
                row[s.team] = {"open": sim.match.vulnerable(sim, s), "alive": len(own),
                               "home": sum(d2(h.pos, s.pos) <= NEAR ** 2 for h in own),
                               "attackers": sum(d2(h.pos, s.pos) <= NEAR ** 2 for h in foe)}
        self.rows.append(row)
        self.teams = {s.id: s.team for s in structs}
        self.kinds = {s.id: s.kind for s in structs}

    def attack(self, uid):
        """(first tick, last tick, damage by source) of the last uninterrupted attack on a structure."""
        hits = self.hits.get(uid, [])
        start = len(hits) - 1
        while start > 0 and hits[start][0] - hits[start - 1][0] <= GAP:
            start -= 1
        by = {"hero": 0, "minion": 0}
        for _, amount, kind in hits[max(0, start):]:
            by[kind] += amount
        return (hits[start][0], hits[-1][0], by) if hits else None

    def report(self, winner) -> dict:
        towers = sorted((t, u) for u, t in self.fell.items() if self.kinds[u] == "tower")
        out = {"towers": [[t, u, self.teams[u]] for t, u in towers],
               "tower_attacks_s": [(self.fell[u] - self.attack(u)[0]) / 10 for _, u in towers if self.attack(u)],
               "gold": [[r["tick"], r["gold"]["west"], r["gold"]["east"]] for r in self.rows if r["tick"] % 300 == 0]}
        if winner is None:
            return out
        loser = "east" if winner == "west" else "west"
        core = next(u for u, k in self.kinds.items() if k == "core" and self.teams[u] == loser)
        first, last, by = self.attack(core)
        during = [r[loser] for r in self.rows if r["tick"] > first]
        before = [r for r in self.rows if r["tick"] <= first]
        opened = next(r["tick"] for r in self.rows if r[loser]["open"])
        gold = lambda tick: next(((r["gold"][winner] - r["gold"][loser]) for r in self.rows if r["tick"] >= tick), 0)
        out["core"] = {
            "opened": opened, "attack": [first, last], "damage": by, "gold_lead_opened": gold(opened),
            "gold_lead_first_tower": gold(towers[0][0]), "first_tower_by_winner": self.teams[towers[0][1]] == loser,
            "losers_towers_down": sum(self.teams[u] == loser for _, u in towers),
            "winners_towers_down": sum(self.teams[u] == winner for _, u in towers),
            "alive_at_start": before[-1][loser]["alive"] if before else None,
            "alive": statistics.fmean(r["alive"] for r in during), "home": statistics.fmean(r["home"] for r in during),
            "attackers": statistics.fmean(r["attackers"] for r in during),
            "undefended_pct": round(100 * sum(r["home"] == 0 for r in during) / len(during)),
            "ignored_pct": round(100 * sum(r["home"] == 0 and r["alive"] > 0 for r in during) / len(during))}
        return out


def trace(job) -> dict:
    changes = job.get("changes", ())
    seen, field = Trace(), Field() if "level_field" in changes else None

    def watch(sim):
        if field is not None:
            field(sim)
        seen(sim)
    result = play(job, change=change_match(changes, job["map"]), watch=watch,
                  adapt=Defended if "defend" in changes else None)
    result["changes"], result["trace"] = list(changes), seen.report(result["winner"])
    return result


# ---------------------------------------------------------------- the summary
def leads(results, second) -> str:
    """How often the team with more gold at `second` won, of the matches decided later."""
    won = n = 0
    for r in results:
        at = next((g for g in r["trace"]["gold"] if g[0] == second * 10), None)
        if at is not None and r["winner"] is not None and at[1] != at[2]:
            n += 1
            won += (at[1] > at[2]) == (r["winner"] == "west")
    return "%d of %d" % (won, n)


def show(title, results) -> None:
    print("%s" % title)
    show_durations(durations(results))
    ends = [(r["trace"]["core"], r["tick"], r) for r in results if r["winner"] is not None]
    mean = lambda f: statistics.fmean(f(c, t) for c, t, _ in ends)
    med = lambda f: statistics.median(f(c, t) for c, t, _ in ends)
    first = [r["trace"]["towers"][0][0] / 10 for r in results if r["trace"]["towers"]]
    attacks = [s for r in results for s in r["trace"]["tower_attacks_s"]]
    print("  first tower falls at %s (median); a tower's last attack takes %.0f s" % (
        clock(statistics.median(first)), statistics.median(attacks)))
    if ends:
        print("  core: opens at %s, falls %.0f s later; the last attack takes %.0f s, %d%% of damage by heroes" % (
            clock(med(lambda c, t: c["opened"] / 10)), med(lambda c, t: (t - c["opened"]) / 10),
            med(lambda c, t: (c["attack"][1] - c["attack"][0]) / 10),
            100 * mean(lambda c, t: c["damage"]["hero"] / max(1, sum(c["damage"].values())))))
        print("  during it: %.1f attackers, %.1f defenders alive, %.1f of them at home; nobody home %d%% of the time, "
              "%d%% although somebody was alive" % tuple(mean(lambda c, t, k=k: c[k]) for k in (
                  "attackers", "alive", "home", "undefended_pct", "ignored_pct")))
        print("  loser had lost %.1f towers, winner %.1f; winner took the first tower in %d of %d" % (
            mean(lambda c, t: c["losers_towers_down"]), mean(lambda c, t: c["winners_towers_down"]),
            sum(c["first_tower_by_winner"] for c, _, _ in ends), len(ends)))
        print("  team ahead in gold won: at 2:00 %s, 3:00 %s, 4:00 %s, 6:00 %s; winner's lead when the core opened "
              "%d" % (*(leads(results, s) for s in (120, 180, 240, 360)), med(lambda c, t: c["gold_lead_opened"])))
    heroes = [h for r in results for h in r["heroes"].values()]
    held = end_state(heroes)
    print("  completed items at the end: mean %.1f, at least four %d%%" % (held["completed"], held["reached_pct"][4]))


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="mb endings", description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--map", default="threereach", choices=sorted(BASE_TOWERS))
    p.add_argument("--rules", default="m3", choices=sorted(VERSIONS))
    p.add_argument("--styles", default=",".join(STYLES))
    p.add_argument("--seeds", type=int, nargs="+", default=[1])
    p.add_argument("--skip", type=int, default=10, help="percent of decisions a script skips")
    p.add_argument("--only", nargs="+", default=["none"], metavar="CHANGE",
                   help="sets of changes to play, each joined by +: %s" % ", ".join(CHANGES))
    p.add_argument("--cap", type=int, help="time cap in ticks")
    p.add_argument("--workers", type=int, default=8)
    p.add_argument("--out", type=Path, help="folder for the raw results (JSON, one file per set)")
    a = p.parse_args(argv)
    sets = [tuple(s.split("+")) for s in a.only]
    for name in {c for s in sets for c in s} - set(CHANGES):
        p.error("unknown change %r" % name)
    todo = [j for s in sets for j in jobs(a.map, a.rules, a.styles.split(","), a.seeds, skip=a.skip,
                                          cap=a.cap, changes=s)]
    from concurrent.futures import ProcessPoolExecutor
    with ProcessPoolExecutor(a.workers) as pool:
        results = list(pool.map(trace, todo))
    size = len(todo) // len(sets)
    for i, s in enumerate(sets):
        part = results[i * size:(i + 1) * size]
        show("%s, rules %s, changed: %s" % (a.map, a.rules, " + ".join(s)), part)
        if a.out:
            a.out.mkdir(parents=True, exist_ok=True)
            name = "%s-%s-%s%s.json" % (a.map, a.rules, "+".join(s), "-cap%d" % a.cap if a.cap else "")
            (a.out / name).write_text(json.dumps(part), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

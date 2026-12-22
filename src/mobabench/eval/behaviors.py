"""Which known lane behaviors a match contains, judged only from what happened on the map.

Players are never told that any of these exist, and nothing here reads messages or notes. A finding
says "this looks like X by this definition", not that the player meant it. Every finding has its
time span and evidence so it can be checked in the replay. `front` is where the minions of both
teams meet in a lane, measured as distance along the lane from the acting team's own end.

  freeze     the front stays for FREEZE_TICKS on the team's own side, off the middle, outside the
             range of its standing towers and within a narrow band, while the same hero of the team stands by for
             at least half of the time and leaves most of the damage on enemy minions to its own minions
  zoning     an enemy hero near a lane is too far from the team's minions to be paid for them while
             they die, with a hero of the team closer to the front and within reach of it, and it
             was made to leave: that hero damaged it (`contact`) or it backed off by YIELD_CELLS
             with that hero close (`yielded`), at most EVIDENCE_TICKS before. A hero that waits far back by choice is not counted
  slow_push  a wave of SLOW_WAVE or more builds up with a hero near it that deals less than half of
             the damage to enemy minions, and then reaches an enemy tower
  fast_push  a wave reaches an enemy tower after heroes dealt at least half of that damage
  recall_after_push   a hero that was with such a wave starts a recall within RECALL_TICKS
  dive       a hero damages an enemy hero while inside the range of a standing enemy tower
  roam       a hero leaves its lane and within ROAM_TICKS damages a hero or tower in another lane
  group      all living heroes of a team (at least two, at most one dead) stay together off base
"""
from __future__ import annotations

import argparse
import json
from collections import defaultdict
from pathlib import Path

from .farming import farming
from .track import Track, dist, track

STEP = 5                     # the map is sampled every half second
FREEZE_TICKS = 300           # two waves
FREEZE_BAND = 7              # cells the front may wander
FREEZE_OFF = 2               # cells the front is on the own side of the middle, on average
CORE_SHARE = 0.2             # without a standing tower, nearer to the own end than this is a siege
MEET = 9                     # opposing foremost minions this close count as one front
NEAR = 9                     # a hero this close to the front takes part in the lane
ZONE_TICKS = 60
YIELD_CELLS = 3
EVIDENCE_TICKS = 300         # how long being hit or backing off explains staying away
LANE_REACH = 17              # a hero this close to the front could still join the lane
SLOW_WAVE = 6                # twice a normal wave
RECALL_TICKS = 100
ROAM_TICKS = 120
GROUP_TICKS, GROUP_CELLS = 100, 7


def _spans(flags, longest_gap=2):
    """[(first, last)] sample indices of runs of true values, bridging short gaps."""
    out = []
    for i, flag in enumerate(flags):
        if not flag:
            continue
        if out and i - out[-1][1] <= longest_gap + 1:
            out[-1][1] = i
        else:
            out.append([i, i])
    return out


class Reader:
    def __init__(self, t: Track):
        self.t = t
        self.samples = range(0, t.ticks + 1, STEP)
        self.front, self.count, self.lead, self._edges = {}, {}, {}, {}
        for li, lane in enumerate(t.lanes):
            self.front[li] = []                 # distance from the west end, or None
            for tick in self.samples:
                ends = {team: [] for team in t.teams}
                for uid, cell in t.minions[tick].items():
                    info = t.minion_info[uid]
                    if info["lane"] == li:
                        ends[info["team"]].append(lane.project(cell)[0])
                west, east = (ends[x] for x in t.teams)
                gap = min(east) - max(west) if west and east else None
                self.front[li].append((min(east) + max(west)) / 2 if gap is not None and gap <= MEET else None)
                self.lead[li, tick] = {t.teams[0]: max(west, default=None), t.teams[1]: min(east, default=None)}
                self.count[li, tick] = {k: len(v) for k, v in ends.items()}
        self.lane_hits = defaultdict(list)      # (lane, victims' team) -> [(tick, by hero?, amount, src)]
        self.hero_hits = []
        for ev in t.events:
            if ev["type"] != "attack_hit":
                continue
            if ev["dst"] in t.minion_info:
                info = t.minion_info[ev["dst"]]
                self.lane_hits[info["lane"], info["team"]].append(
                    (ev["tick"], ev["src"] in t.heroes, ev["amount"], ev["src"]))
            elif ev["dst"] in t.heroes and ev["src"] in t.heroes:
                self.hero_hits.append(ev)

    def team(self, uid):
        return self.t.heroes[uid]["team"]

    def hero_share(self, li, team, start, end):
        """Share of the damage on the enemies of `team` in a lane that heroes of `team` dealt."""
        rows = [h for h in self.lane_hits[li, self.t.foe(team)] if start <= h[0] <= end]
        total = sum(h[2] for h in rows)
        return sum(h[2] for h in rows if h[1]) / total if total else 0.0

    def near(self, team, point, tick, cells):
        return [u for u, h in self.t.heroes.items() if h["team"] == team
                and self.t.pos[u][tick] is not None and not self.t.in_base[u][tick]
                and dist(self.t.pos[u][tick], point) <= cells]

    def tower_edge(self, team, li, tick) -> float:
        """How far along the lane, from the own end, the standing towers of `team` reach."""
        lane, up = self.t.lanes[li], self.t.standing(team, li, tick)
        key = li, team, tuple(s["pos"] for s in up)
        if key not in self._edges:
            half = [k / 4 for k in range(int(lane.length * 4))]
            self._edges[key] = max([CORE_SHARE * lane.length] + [
                x for x in half if any(dist(lane.point(x if team == self.t.teams[0] else lane.length - x),
                                            s["pos"]) <= s["reach"] for s in up)])
        return self._edges[key]

    def freeze_room(self) -> dict:
        """{team: {lane: share of the match in which its geometry allowed a freeze}}: at least one
        cell between the reach of the team's own towers and the part near the middle."""
        n = len(self.samples)
        return {team: {lane.id: round(sum(
            self.tower_edge(team, li, tick) + 1 <= lane.length / 2 - FREEZE_OFF
            for tick in self.samples) / n, 2) for li, lane in enumerate(self.t.lanes)}
            for team in self.t.teams}

    # ------------------------------------------------------------- behaviors
    def freezes(self):
        t, out = self.t, []
        for li, lane in enumerate(t.lanes):
            for team in t.teams:
                fronts = [None if f is None else t.own_side(team, lane, f) for f in self.front[li]]
                most = lane.length / 2 - FREEZE_OFF
                edges = [self.tower_edge(team, li, tick) for tick in self.samples]
                ok = [f is not None and edge + 1 <= most and edge - 1 < f <= most + FREEZE_BAND / 2
                      for f, edge in zip(fronts, edges)]
                for first, last in _spans(ok, 10):
                    best, i = None, first
                    while i <= last:                       # longest stretch inside a narrow band
                        low = high = None
                        j = i
                        while j <= last:
                            f = fronts[j]
                            if f is not None:
                                lo = f if low is None else min(low, f)
                                hi = f if high is None else max(high, f)
                                if hi - lo > FREEZE_BAND:
                                    break
                                low, high = lo, hi
                            j += 1
                        if best is None or j - i > best[1] - best[0]:
                            best = (i, j)
                        if j > last:
                            break
                        i += 1
                    a, b = best[0], best[1] - 1
                    if (b - a) * STEP < FREEZE_TICKS:
                        continue
                    span = [k for k in range(a, b + 1) if fronts[k] is not None]
                    mean = sum(fronts[k] for k in span) / len(span)
                    stay = sum(bool(self.near(team, lane.point(self.front[li][k]), k * STEP, NEAR))
                               for k in span) / len(span)
                    share = self.hero_share(li, team, a * STEP, b * STEP)
                    keepers = self._regulars(team, li, span)
                    if keepers and mean <= most and stay >= 0.7 and share <= 0.6:
                        out.append({"kind": "freeze", "team": team, "lane": lane.id, "start": a * STEP,
                                    "end": b * STEP, "front_pct": round(100 * mean / lane.length),
                                    "hero_present_pct": round(100 * stay),
                                    "hero_damage_pct": round(100 * share),
                                    "heroes": keepers})
        return out

    def _regulars(self, team, li, span):
        seen = defaultdict(int)
        for k in span:
            for u in self.near(team, self.t.lanes[li].point(self.front[li][k]), k * STEP, NEAR):
                seen[u] += 1
        return sorted(u for u, n in seen.items() if n >= len(span) / 2)

    def zonings(self):
        t, out = self.t, []
        for li, lane in enumerate(t.lanes):
            for v, h in t.heroes.items():
                team = t.foe(h["team"])
                keep = h["reach"] + 2                      # one step from being able to hit
                rows = []                                  # per sample: heroes holding v out
                for k, tick in enumerate(self.samples):
                    f, here = self.front[li][k], t.pos[v][tick]
                    held = []
                    if f is not None and here is not None and not t.in_base[v][tick]:
                        point = lane.point(f)
                        gap = dist(here, point)
                        reachable = any(t.minion_info[m]["team"] == team and dist(c, here) <= keep
                                        for m, c in t.minions[tick].items())
                        nearest = min(range(len(t.lanes)), key=lambda x: t.lanes[x].project(here)[1])
                        if not reachable and gap <= LANE_REACH and nearest == li:
                            held = [z for z in self.near(team, point, tick, NEAR)
                                    if dist(t.pos[z][tick], point) < gap
                                    and dist(t.pos[z][tick], here) <= 11]
                    rows.append(held)
                for a, b in _spans([bool(r) for r in rows], 10):       # lulls between waves
                    start, end = a * STEP, b * STEP
                    if end - start < ZONE_TICKS:
                        continue
                    lost = [i for i, m in t.minion_info.items() if m["team"] == team and m["lane"] == li
                            and m["died"] is not None and start <= m["died"] <= end
                            and m.get("killer") not in t.heroes]
                    if len(lost) < 2:
                        continue
                    by = sorted({z for r in rows[a:b + 1] for z in r},
                                key=lambda z: -sum(z in r for r in rows[a:b + 1]))
                    contact = any(e["dst"] == v and e["src"] in by and start - EVIDENCE_TICKS <= e["tick"] <= end
                                  for e in self.hero_hits)
                    yielded = self._yielded(v, by, li, a, b)
                    if not contact and not yielded:
                        continue
                    out.append({"kind": "zoning", "team": team, "lane": lane.id, "start": start, "end": end,
                                "heroes": by, "zoned": v, "contact": contact, "yielded": yielded, "minions_lost": len(lost), "minions": lost,
                                "gold_denied": sum(t.minion_info[m]["gold"] for m in lost)})
        return out

    def _yielded(self, v, by, li, a, b) -> bool:
        """Did `v` move away from the front within three seconds while one of `by` was close?"""
        t, lane = self.t, self.t.lanes[li]
        for k in range(max(0, a - EVIDENCE_TICKS // STEP), b + 1):
            here, later = t.pos[v][k * STEP], t.pos[v][min(t.ticks, k * STEP + 30)]
            front = self.front[li][k]
            if here is None or later is None or front is None:
                continue
            point = lane.point(front)
            if dist(later, point) - dist(here, point) >= YIELD_CELLS and any(
                    t.pos[z][k * STEP] and dist(t.pos[z][k * STEP], here) <= 9 for z in by):
                return True
        return False

    def pushes(self):
        """Waves that reach an enemy tower, and how they were made."""
        t, out = self.t, []
        for li, lane in enumerate(t.lanes):
            for team in t.teams:
                foe, inside, last = t.foe(team), False, -10 ** 6
                for tick in self.samples:
                    towers = t.standing(foe, li, tick)
                    there = [m for m, c in t.minions[tick].items() if t.minion_info[m]["team"] == team
                             and t.minion_info[m]["lane"] == li
                             and any(dist(c, s["pos"]) <= s["reach"] for s in towers)]
                    if there and not inside and tick - last > 100:
                        start = max(0, tick - 200)
                        wave = self.count[li, tick][team]
                        share = self.hero_share(li, team, start, tick)
                        lead = self.lead[li, tick][team]
                        helped = [s for s in range(start - start % STEP, tick + 1, STEP)
                                  if self.lead[li, s][team] is not None and self.near(
                                      team, lane.point(self.lead[li, s][team]), s, NEAR)]
                        with_it = self.near(team, lane.point(lead), tick, NEAR + 3)
                        present = len(helped) * STEP / max(STEP, tick - start)
                        kind = None
                        if present >= 0.4 and share >= 0.5:
                            kind = "fast_push"
                        elif present >= 0.4 and wave >= SLOW_WAVE:
                            kind = "slow_push"
                        if kind:
                            out.append({"kind": kind, "team": team, "lane": lane.id, "start": start,
                                        "end": tick, "wave": wave, "hero_damage_pct": round(100 * share),
                                        "heroes": with_it})
                    if there:
                        last = tick
                    inside = bool(there)
        return out

    def recalls(self, pushes):
        out = []
        for ev in self.t.events:
            if ev["type"] != "order_accepted" or ev["order"]["kind"] != "recall":
                continue
            for p in pushes:
                if ev["unit"] in p["heroes"] and 0 <= ev["tick"] - p["end"] <= RECALL_TICKS:
                    out.append({"kind": "recall_after_push", "team": p["team"], "lane": p["lane"],
                                "start": p["end"], "end": ev["tick"], "heroes": [ev["unit"]]})
                    break
        seen, unique = {}, []
        for r in out:
            if r["start"] - seen.get(r["heroes"][0], -10 ** 6) > RECALL_TICKS:
                unique.append(r)
                seen[r["heroes"][0]] = r["start"]
        return unique

    def dives(self):
        t, out = self.t, []
        for ev in self.hero_hits:
            here = t.pos[ev["src"]][ev["tick"]]
            team = self.team(ev["src"])
            if here is None or not any(
                    s["kind"] == "tower" and s["team"] != team and dist(here, s["pos"]) <= s["reach"]
                    and (s["died"] is None or s["died"] > ev["tick"]) for s in t.structures.values()):
                continue
            last = next((d for d in reversed(out) if d["heroes"] == [ev["src"]]), None)
            if last and ev["tick"] - last["end"] <= 50:
                last["end"] = ev["tick"]
            else:
                out.append({"kind": "dive", "team": team, "start": ev["tick"], "end": ev["tick"],
                            "heroes": [ev["src"]], "target": ev["dst"]})
        return out

    def roams(self):
        t, out = self.t, []
        damage = defaultdict(list)
        for ev in t.events:
            if ev["type"] == "attack_hit" and ev["src"] in t.heroes and (
                    ev["dst"] in t.heroes or ev["dst"] in t.structures):
                damage[ev["src"]].append(ev["tick"])

        def lane_at(uid, tick):
            here = t.pos[uid][tick]
            if here is None or t.in_base[uid][tick]:
                return None
            off, li = min((lane.project(here)[1], i) for i, lane in enumerate(t.lanes))
            return li if off <= 4 else None
        for uid in t.heroes:
            home, since, left = None, 0, None
            for tick in self.samples:
                if t.pos[uid][tick] is None or t.in_base[uid][tick]:
                    home, left = None, None                # a walk out of the base is not a roam
                    continue
                li = lane_at(uid, tick)
                if li is None:
                    continue
                if li == home:
                    left = tick
                elif home is None:
                    home, since, left = li, tick, tick
                else:
                    if left - since >= 100 and any(tick <= d <= tick + ROAM_TICKS for d in damage[uid]):
                        out.append({"kind": "roam", "team": self.team(uid), "start": left, "end": tick,
                                    "lane": t.lanes[li].id, "from": t.lanes[home].id, "heroes": [uid]})
                    home, since, left = li, tick, tick
        return out

    def groups(self):
        t, out = self.t, []
        for team in t.teams:
            ids = [u for u, h in t.heroes.items() if h["team"] == team]
            flags = []
            for tick in self.samples:
                up = [t.pos[u][tick] for u in ids if t.pos[u][tick] is not None]
                away = not any(t.in_base[u][tick] for u in ids)
                flags.append(away and len(up) >= max(2, len(ids) - 1) and all(
                    dist(a, b) <= GROUP_CELLS for a in up for b in up))
            for a, b in _spans(flags, 4):
                if (b - a) * STEP >= GROUP_TICKS:
                    out.append({"kind": "group", "team": team, "start": a * STEP, "end": b * STEP,
                                "heroes": ids})
        return out

    def all(self):
        pushes = self.pushes()
        found = (self.freezes() + self.zonings() + pushes + self.recalls(pushes) + self.dives()
                 + self.roams() + self.groups())
        return sorted(found, key=lambda b: (b["start"], b["kind"], b["team"], b["heroes"]))


KINDS = ("freeze", "zoning", "slow_push", "fast_push", "recall_after_push", "dive", "roam", "group")


def analyse(replay: dict) -> dict:
    """{"behaviors": [...], "counts": {team: {kind: n}}, "farming": {...}} of one match record."""
    t = track(replay)
    reader = Reader(t)
    found = reader.all()
    counts = {team: {k: sum(b["kind"] == k and b["team"] == team for b in found) for k in KINDS}
              for team in t.teams}
    return {"behaviors": found, "counts": counts, "freeze_possible": reader.freeze_room(),
            "farming": farming(t, [b for b in found if b["kind"] == "zoning"])}


def lines(report: dict, every: bool = False) -> list:
    """The report as text; `every` lists each finding with its time span."""
    out = []
    for team, counts in report["counts"].items():
        found = ", ".join("%s %d" % (k, n) for k, n in counts.items() if n) or "none"
        f = report["farming"]["teams"][team]
        out.append("  %-5s behaviors: %s" % (team, found))
        out.append("        a freeze was possible (outside the own tower's range): " + ", ".join(
            "%s %d%% of the match" % (k, 100 * v) for k, v in report["freeze_possible"][team].items()))
        out.append("        farming: %d of %d minions secured (%s%%), %.1f per minute, %d gold from minions, "
                   "%d gold denied, %d damage taken while farming" % (
                       f["cs"], f["available"], f["secured_pct"], f["cs_per_min"], f["minion_gold"],
                       f["gold_denied"], f["damage_taken_farming"]))
        for uid, r in report["farming"]["heroes"].items():
            if r["team"] == team:
                out.append("        %s %-6s cs %3d (%.1f/min), %s%% of %d nearby, missed %d (%d after hitting), "
                           "under pressure %s%%, otherwise %s%%" % (
                               uid, r["kit"], r["cs"], r["cs_per_min"], r["secured_pct"], r["nearby"],
                               r["missed"], r["missed_tries"], r["under_pressure"]["secured_pct"],
                               r["unpressed"]["secured_pct"]))
    out = [line.replace("None%", "-") for line in out]
    for b in report["behaviors"] if every else ():
        more = {k: v for k, v in b.items() if k not in ("kind", "team", "start", "end", "heroes", "minions")}
        out.append("  %6.1f-%6.1f s  %-5s %-17s %s  %s" % (
            b["start"] / 10, b["end"] / 10, b["team"], b["kind"], ",".join(b["heroes"]),
            ", ".join("%s %s" % kv for kv in more.items())))
    return out


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="mb behaviors", description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("replay", nargs="+", type=Path, help="match record (.json)")
    p.add_argument("--json", action="store_true", help="print the full report as JSON")
    a = p.parse_args(argv)
    for path in a.replay:
        try:
            report = analyse(json.loads(path.read_text(encoding="utf-8")))
        except (OSError, ValueError, KeyError) as exc:
            print("%s: cannot be analysed (%s)" % (path, exc))
            return 2
        print(json.dumps(report) if a.json else "\n".join([str(path)] + lines(report, every=True)))
    return 0

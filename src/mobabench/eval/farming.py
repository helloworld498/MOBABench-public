"""Farming metrics of a match, per hero and per team, measured the same way under every farming mode.

  cs            enemy minions this hero dealt the killing blow to (creep score)
  nearby        enemy minions that died within the xp radius of the living hero, or by its hand
  secured_pct   cs as a share of nearby
  missed        nearby minions that no hero killed; `missed_tries` had been hit by this hero in the
                last three seconds
  minion_gold   gold received for minions (depends on the farming mode, unlike cs)
  damage_taken_farming   damage taken while alive with a living enemy minion within the xp radius
  under_pressure / unpressed   cs, nearby and secured_pct with and without a living enemy hero
                within PRESSURE_CELLS

A team's `available` is every enemy minion that died, wherever its heroes were. `gold_denied` is the
enemy's loss from minions that died unpaid while a hero of the enemy was zoned (see behaviors.py),
each minion counted once.
"""
from __future__ import annotations

from .track import Track, dist

PRESSURE_CELLS = 8
RECENT = 30


def _pct(part, whole):
    return round(100 * part / whole, 1) if whole else None


def farming(t: Track, zoning: list = ()) -> dict:
    radius = t.economy["share_radius"]
    minutes = max(1, t.ticks) / t.tps / 60
    rows = {u: {"team": h["team"], "kit": h["kit"], "cs": 0, "nearby": 0, "missed": 0, "missed_tries": 0,
                "minion_gold": 0, "damage_taken_farming": 0, "from_heroes": 0,
                "_with": [0, 0], "_without": [0, 0]} for u, h in t.heroes.items()}
    last_hit: dict = {}                          # (hero, minion) -> tick of its latest hit

    def pressed(uid, tick):
        here = t.pos[uid][tick]
        return any(h["team"] != rows[uid]["team"] and t.pos[v][tick] is not None
                   and dist(here, t.pos[v][tick]) <= PRESSURE_CELLS for v, h in t.heroes.items())

    for ev in t.events:
        kind, tick = ev["type"], ev["tick"]
        if kind == "bounty" and ev["source"] == "minion":
            rows[ev["unit"]]["minion_gold"] += ev["gold"]
        elif kind == "attack_hit":
            if ev["src"] in rows and ev["dst"] in t.minion_info:
                last_hit[ev["src"], ev["dst"]] = tick
            elif ev["dst"] in rows and t.pos[ev["dst"]][tick] is not None:
                row, here = rows[ev["dst"]], t.pos[ev["dst"]][tick]
                if any(t.minion_info[m]["team"] != row["team"] and dist(p, here) <= radius
                       for m, p in t.minions[tick].items()):
                    row["damage_taken_farming"] += ev["amount"]
                    row["from_heroes"] += ev["amount"] if ev["src"] in rows else 0
        elif kind == "death" and ev["unit"] in t.minion_info:
            dead, killer = t.minion_info[ev["unit"]], ev.get("killer")
            for uid, row in rows.items():
                here = t.pos[uid][tick]
                own = killer == uid
                if row["team"] == dead["team"] or not own and (
                        here is None or dead["pos"] is None or dist(here, dead["pos"]) > radius):
                    continue
                row["nearby"] += 1
                row["cs"] += own
                if here is not None:
                    split = row["_with" if pressed(uid, tick) else "_without"]
                    split[0] += own
                    split[1] += 1
                if killer not in rows:
                    row["missed"] += 1
                    row["missed_tries"] += tick - last_hit.get((uid, ev["unit"]), -10 ** 6) <= RECENT
    for row in rows.values():
        row["cs_per_min"] = round(row["cs"] / minutes, 1)
        row["secured_pct"] = _pct(row["cs"], row["nearby"])
        for name, key in (("under_pressure", "_with"), ("unpressed", "_without")):
            cs, near = row.pop(key)
            row[name] = {"cs": cs, "nearby": near, "secured_pct": _pct(cs, near)}
    teams = {}
    for team in t.teams:
        dead = [m for m in t.minion_info.values() if m["team"] != team and m["died"] is not None]
        mine = [r for r in rows.values() if r["team"] == team]
        cs = sum(r["cs"] for r in mine)
        teams[team] = {"available": len(dead), "cs": cs, "cs_per_min": round(cs / minutes, 1),
                       "secured_pct": _pct(cs, len(dead)), "minion_gold": sum(r["minion_gold"] for r in mine),
                       "damage_taken_farming": sum(r["damage_taken_farming"] for r in mine),
                       "gold_denied": sum(t.minion_info[m]["gold"] for m in {
                           m for z in zoning if z["team"] == team for m in z["minions"]})}
    return {"minutes": round(minutes, 2), "heroes": rows, "teams": teams}

"""Scripts that go for the neutral objectives of rules m3.2, and what is measured about them.

`Contested` wraps a player: it goes to an objective that is up or about to appear, waits until enough of its
team are there, fights enemy heroes it meets there, and otherwise plays as before. These habits are the same
for everybody and exist only to put the numbers to use in experiments; no model is told about them."""
from __future__ import annotations

import statistics

from ..match.baselines import TeamBot, d2

NEED = {"nest": 1, "convergence": 3, "warden": 4, "sovereign": 5}       # heroes that go together
LEAD = 150              # ticks before an appearance that a hero may start walking
NEAR = 8                # cells around the site that count as being there


class Party(TeamBot):
    """Says what a hero would do about an objective now; `called` is False when it stays out of it."""
    name = "party"
    retreat_pct = 30

    def reset(self, static, unit_id) -> None:
        super().reset(static, unit_id)
        self.rows = static["map"]["rows"]

    def waiting_spot(self, site):
        """The floor cell nearest to four cells from the site on the own side."""
        want = (site[0] + (-4 if self.west else 4), site[1])
        cells = [(site[0] + i, site[1] + j) for i in range(-5, 6) for j in range(-5, 6)
                 if (i < 0) == self.west and 9 <= i * i + j * j <= 25]
        return min((c for c in cells if self.rows[c[1]][c[0]] != "#"), key=lambda c: self.key(c, want), default=site)

    def team_plan(self):
        obs, tick = self.obs, self.obs["tick"]
        if self.base_open or self.me["hp"] * 100 < 45 * self.me["max_hp"]:
            return [{"kind": "hold"}]
        for ob in sorted(obs["match"]["objectives"], key=lambda o: (-NEED[o["type"]], o["id"])):
            due = ob["next_spawn_tick"]
            if not ob["alive"] and (due is None or due - tick > LEAD or ob["type"] == "nest" and due - tick > 50):
                continue
            site, need = ob["pos"], NEED[ob["type"]]
            fit = [a for a in self.team_up if a["hp"] * 100 >= 45 * a["max_hp"]]
            going = sorted(fit, key=lambda a: (d2(a["pos"], site), a["id"]))[:max(need, 1)]
            if len(going) < need or self.uid not in [a["id"] for a in going]:
                continue
            self.called = True
            foes = [e for e in self.foe_heroes if d2(e["pos"], site) <= 100]
            here = self.allies_near(site, NEAR)
            if foes and d2(self.pos, site) <= 144 and len(here) >= len(self.foes_near(site, 10)):
                return self.fight(min(foes, key=lambda e: (e["hp"], e["id"])))
            unit = next((u for u in obs["units_other"] if u["id"] == ob["unit"]), None)
            if unit is not None and (len(here) >= need or unit["hp"] < unit["max_hp"]):
                return self.strike(unit["id"], unit["pos"], True)
            return self.go(site if len(here) >= need and ob["alive"] else self.waiting_spot(site))
        return [{"kind": "hold"}]


class Contested:
    def __init__(self, bot):
        self.bot, self.party, self.label = bot, Party(), bot.label
        self.shopper = self.party.shopper = bot.shopper

    def reset(self, static, unit_id) -> None:
        self.bot.reset(static, unit_id)
        self.party.reset(static, unit_id)

    def act(self, obs):
        own = self.bot.act(obs)
        self.party.called = False
        answer = self.party.act(obs)
        return answer if self.party.called else own


class Captures:
    """Who took what and when, how long the fights took, and thefts, from the event log."""

    def __init__(self):
        self.done, self.rows, self.first_hit, self.ascension = 0, [], {}, None
        self.effect = {"id": None, "uses": 0, "active": 0, "seconds": 0, "healed": 0, "shielded": 0,
                       "damage": 0, "blocked": 0}
        self.cooldowns = {}
        self.dealt, self.burst, self.deaths = {}, {"executed": 0}, 0

    def __call__(self, sim) -> None:
        for ev, _, spectator in sim.events[self.done:]:
            if not spectator:
                continue
            kind, name = ev["type"], self.effect["id"]
            if name is not None:
                if kind in ("heal", "shield") and ev["ability"] == name:
                    self.effect[kind + "ed"] += ev["amount"]
                self.effect["damage"] += ev["amount"] if kind == "attack_hit" and "ascension" in ev else 0
                self.effect["blocked"] += kind == "ability_blocked"
            if kind == "attack_hit":
                dst, src = sim.units.get(ev["dst"]), sim.units.get(ev["src"])
                if dst is not None and src is not None and dst.kind == "neutral" and src.kind == "hero":
                    self.first_hit.setdefault(dst.id, ev["tick"])
                    row = self.dealt.setdefault(dst.id, {})
                    row[src.team] = row.get(src.team, 0) + ev["amount"]
                elif src is not None and src.kind == "neutral" and dst is not None and dst.kind == "hero":
                    self.deaths += dst.hp == 0
            elif kind == "executed":
                self.burst["executed"] += 1
            elif kind == "ascension":
                self.ascension = [ev["tick"], ev["team"], ev["variants"]]
                self.effect["id"] = ev["effect"]
            elif kind == "objective_taken" and "." in str(self._unit(sim, ev)):
                uid = self._unit(sim, ev)
                by = self.dealt.get(uid, {})
                other = max((n for t, n in by.items() if t != ev["team"]), default=0)
                self.rows.append({"tick": ev["tick"], "site": ev["objective"].split("_")[0], "team": ev["team"],
                                  "fight": ev["tick"] - self.first_hit.get(uid, ev["tick"]),
                                  "contested": other > 0, "stolen": other > by.get(ev["team"], 0),
                                  "variant": ev.get("convergence_variant")})
        self.done = len(sim.events)
        if self.effect["id"] is not None:
            self._effect(sim)

    def _effect(self, sim) -> None:
        """How often the Ascension effect starts, and in which part of the seconds its heroes have it."""
        asc = sim.match.neutrals.asc
        if asc.id == "second_wind":
            self.effect["healed"] = asc.restored
        for uid in sim.hero_ids:
            u = sim.units[uid]
            if asc.has(u) and u.alive:
                cd = u.m["asc"]["cd"]
                self.effect["uses"] += cd > self.cooldowns.get(uid, 0)
                self.cooldowns[uid] = cd
                if sim.tick % 10 == 0:
                    self.effect["seconds"] += 1
                    self.effect["active"] += bool(asc.buffs(sim, u, True))

    @staticmethod
    def _unit(sim, ev):
        site = next((s for s in sim.match.sites if s["id"] == ev["objective"]), None)
        return None if site is None or "type" not in site else "%s.%d" % (site["id"], site["n"])

    def report(self) -> dict:
        return {"rows": self.rows, "ascension": self.ascension, "effect": self.effect, "executed": self.burst["executed"],
                "killed_by_objectives": self.deaths}


NOTHING = {"rows": [], "ascension": None, "executed": 0, "killed_by_objectives": 0}


def _seen(result) -> dict:
    return result["trace"].get("objectives") or NOTHING         # results saved before m3.2 have none


def summary(results) -> dict:
    """Averages over saved results of matches with objectives."""
    med = lambda v: round(statistics.median(v)) if v else None
    out = {}
    for site in ("nest", "convergence", "warden", "sovereign"):
        rows = [(r, x) for r in results for x in _seen(r)["rows"] if x["site"] == site]
        firsts = [next((x["tick"] for x in _seen(r)["rows"] if x["site"] == site), None) for r in results]
        won = [(r["winner"] == x["team"]) for r, x in rows if r["winner"]]
        out[site] = {"per_match": round(len(rows) / len(results), 2), "matches": sum(f is not None for f in firsts),
                     "first_s": med([f / 10 for f in firsts if f is not None]),
                     "fight_s": med([x["fight"] / 10 for _, x in rows]),
                     "contested_pct": round(100 * sum(x["contested"] for _, x in rows) / max(1, len(rows))),
                     "stolen": sum(x["stolen"] for _, x in rows),
                     "taker_won_pct": round(100 * sum(won) / max(1, len(won)))}
    asc = [(r, _seen(r)["ascension"]) for r in results if _seen(r)["ascension"]]
    first = [(r, next((x for x in _seen(r)["rows"] if x["site"] == "sovereign"), None), a) for r, a in asc]
    first = [(r, x, a) for r, x, a in first if x]
    done = [(r, a) for r, a in asc if r["winner"]]
    out["ascension"] = {"matches": len(asc), "first_s": med([a[0] / 10 for _, a in asc]),
                        "won": [sum(r["winner"] == a[1] for r, a in done), len(done)],
                        "first_sovereign_by_the_other_team": [sum(x["team"] != a[1] for _, x, a in first), len(first)]}
    effects = {}
    for r, a in asc:
        x = _seen(r).get("effect") or {}
        if x.get("id"):
            e = effects.setdefault(x["id"], {"matches": 0, "won": 0, "decided": 0, "minutes": 0})
            e["matches"] += 1
            e["won"] += r["winner"] == a[1]
            e["decided"] += r["winner"] is not None
            e["minutes"] += x["seconds"] / 60
            for k in ("uses", "active", "healed", "shielded", "damage", "blocked"):
                e[k] = e.get(k, 0) + x[k]
    for e in effects.values():              # per minute that a hero is alive with it
        n = max(e["minutes"], 1)
        e["active_pct"] = round(100 * e.pop("active") / 60 / n)
        for k in ("uses", "healed", "shielded", "damage", "blocked"):
            e[k] = round(e[k] / n, 1)
        e["minutes"] = round(n)
    out["effects"] = dict(sorted(effects.items()))
    out["executed_per_match"] = round(sum(_seen(r)["executed"] for r in results) / len(results), 1)
    out["killed_by_objectives_per_match"] = round(
        sum(_seen(r)["killed_by_objectives"] for r in results) / len(results), 1)
    return out


def show(s, clock) -> None:
    for site in ("nest", "convergence", "warden", "sovereign"):
        x = s[site]
        if x["matches"]:
            print("  %-11s %.2f per match, first %s, fight %s s, contested %d%%, stolen %d, taker won %d%%" % (
                site, x["per_match"], clock(x["first_s"]), x["fight_s"], x["contested_pct"], x["stolen"],
                x["taker_won_pct"]))
    a = s["ascension"]
    if a["matches"]:
        print("  ascension in %d matches at %s; that team won %d of %d; first sovereign taken by the other %d of %d" % (
            a["matches"], clock(a["first_s"]), *a["won"], *a["first_sovereign_by_the_other_team"]))
    for k, e in s["effects"].items():
        print("  %-14s %d matches, won %d of %d; per hero minute: %.1f uses, active %d%%, healed %.0f, shielded %.0f, "
              "damage %.0f, blocked %.1f" % (k, e["matches"], e["won"], e["decided"], e["uses"], e["active_pct"],
                                             e["healed"], e["shielded"], e["damage"], e["blocked"]))
    print("  per match: %.1f executions, %.1f heroes killed by objectives" % (
        s["executed_per_match"], s["killed_by_objectives_per_match"]))

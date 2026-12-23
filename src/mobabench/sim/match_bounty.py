"""Match mode, part two: damage and death hooks, bounties, levels.

Mixed into `MatchState` (see `match.py`). Sharing rules are stated in
`match_text.py`; nothing here depends on the order in which same-tick deaths
are processed.
"""
from __future__ import annotations

from .grid import in_range
from .orders import public_order, set_hold
from .ruleset import STRUCTURES, effective_stats
from .towers import respawn_ticks


class BountyMixin:
    def _stop_recall(self, sim, h, cause) -> None:
        sim.emit("interrupt", sim.seers(h), unit=h.id, ability="recall", cause=cause)
        sim.add_feedback(h.id, {"tick": sim.tick, "status": "ended", "order": public_order(h),
                                "reason": "interrupted"})
        set_hold(h)

    def on_damage(self, sim, v, src_id, dealt, direct=True) -> None:
        o = v.order
        if o is not None and o["kind"] == "recall" and v.alive:
            self._stop_recall(sim, v, "damage")
        src = sim.units.get(src_id)
        if v.kind == "hero":
            v.m["hurt"] = sim.tick
        if src is None:
            return
        if v.kind == "hero":
            if src.kind == "hero":
                v.m["hurt_by"][src_id] = sim.tick
                if not direct:          # a burn makes nobody an aggressor
                    return
                src.m["hit_hero"] = sim.tick
                if self.mech.aggression is not None and src.team != v.team:
                    self.calls.append((src_id, v.id))
        elif v.kind == "neutral":
            tally = v.m["tally"]
            if tally[0] != sim.tick:
                tally[0] = sim.tick
                tally[1] = {}
            tally[1][src_id] = tally[1].get(src_id, 0) + dealt

    def reward(self, sim, h, gold, xp, source) -> None:
        m = h.m
        m["gold"] += gold
        self.stats[h.team]["gold_earned"] += gold
        if gold or xp:
            sim.emit("bounty", (h.team,), unit=h.id, gold=gold, xp=xp, source=source)
        if not xp:
            return
        m["xp"] += xp
        need = self.cfg["levels"]["xp_to_reach"]
        kit = sim.kits[h.kit]
        while m["level"] < len(need) and m["xp"] >= need[m["level"]]:
            before = effective_stats(h, kit, sim.tick)["max_hp"]
            mana = self.combat.max_mana(sim, h) if "mana" in m else 0
            m["level"] += 1
            if h.alive:
                h.hp += effective_stats(h, kit, sim.tick)["max_hp"] - before
            if "mana" in m:
                m["mana"] += 1000 * (self.combat.max_mana(sim, h) - mana)
            sim.emit("level_up", sim.seers(h), unit=h.id, level=m["level"])

    def _share(self, sim, team, pos, gold, xp, source, extra=None) -> None:
        """Split a bounty equally (integer division) between the living heroes of
        `team` within the share radius of `pos` (plus `extra`, the killer)."""
        r2 = self.cfg["economy"]["share_radius"] * 2
        near = [sim.units[i] for i in sim.hero_ids
                if sim.units[i].team == team and (sim.units[i].alive or i in self.dying)
                and (in_range(sim.units[i].pos, pos, r2) or sim.units[i] is extra)]
        for h in near:
            self.reward(sim, h, gold // len(near), xp // len(near), source)

    def _share_minion(self, sim, team, v, killer) -> None:
        """xp within the share radius; gold by the farming mode (see mechanics.py)."""
        eco = self.cfg["economy"]
        heroes = [sim.units[i] for i in sim.hero_ids if sim.units[i].team == team]
        there = [h for h in heroes if h.alive or h.id in self.dying]
        near = [h for h in there if in_range(h.pos, v.pos, eco["share_radius"] * 2)]
        paid = self.mech.paid(sim, v, near, there, killer)
        gold = v.m.get("bounty", eco["minion_gold"])
        for h in heroes:
            if h in near or h in paid:
                e = None if self.wilds is None else self.combat.effect(h, "hunter")
                part = gold if e is None else gold * e["minion_gold_pct"] // 100
                self.reward(sim, h, part // len(paid) if h in paid else 0,
                            eco["minion_xp"] // len(near) if h in near else 0, "minion")

    def on_deaths(self, sim, fallen) -> None:
        """All deaths of one tick. Units that died on this same tick still count as
        present for bounty sharing, so simultaneous deaths are treated alike."""
        self.dying = {v.id: v.m.get("level", 1) for v, _, _ in fallen}   # levels before bounties
        for v, killer_id, seers in fallen:
            self.on_death(sim, v, killer_id, seers)
        self.dying = {}

    def on_death(self, sim, v, killer_id, seers) -> None:
        tick = sim.tick
        cfg = self.cfg
        eco = cfg["economy"]
        units = sim.units
        v.m["died"] = tick
        k = units.get(killer_id)
        kind = v.kind
        if kind == "neutral":
            site = self.sites[v.m["site"]]
            if "type" in site:
                self.corpses.append([tick + cfg["corpse_ticks"], v.id])
                self.neutrals.taken(sim, self, v, k)
                return
            if "camp" in site:
                self.corpses.append([tick + cfg["corpse_ticks"], v.id])
                self.wilds.fallen(sim, self, v, k, seers)
                return
            site["unit"] = None
            self.corpses.append([tick + cfg["corpse_ticks"], v.id])
            # Credit goes to the team that dealt more damage on the killing tick; an
            # exact tie between the teams credits nobody.
            dealt = {t: 0 for t in sim.teams}
            if v.m["tally"][0] == tick:
                for src, amount in v.m["tally"][1].items():
                    if units[src].team in dealt:
                        dealt[units[src].team] += amount
            a, b = sim.teams
            team = None if dealt[a] == dealt[b] else (a if dealt[a] > dealt[b] else b)
            if k is not None and k.team != team:
                k = None
            if site["boss"]:
                site["next"] = tick + cfg["boss"]["respawn_ticks"]
                buff = cfg["boss"]["buff"]
                if team is not None:
                    self.stats[team]["wardens"] += 1
                    self.buff[team] = tick + buff["ticks"]
                    for uid in sim.hero_ids:
                        if units[uid].team == team:
                            units[uid].m["buff"] = [buff["damage_pct"], tick + buff["ticks"]]
                    self._share(sim, team, v.pos, eco["boss_gold"], eco["boss_xp"], "warden", k)
                sim.emit("objective_taken", sim.teams, objective=site["id"], team=team,
                         buff_ticks=buff["ticks"], next_spawn_tick=site["next"])
            else:
                site["next"] = tick + cfg["camps"]["respawn_ticks"]
                if team is not None:
                    self.stats[team]["camps"] += 1
                    self._share(sim, team, v.pos, eco["camp_gold"], eco["camp_xp"], "camp", k)
            return
        other = self.other(sim, v.team)
        if kind == "minion":
            self.corpses.append([tick + cfg["corpse_ticks"], v.id])
            self.stats[other]["minions"] += 1
            if self.mech.farming is None:
                self._share(sim, other, v.pos, eco["minion_gold"], eco["minion_xp"], "minion")
            else:
                self._share_minion(sim, other, v, k)
            return
        for known in sim.known_dead.values():
            known.add(v.id)
        rest = [t for t in sim.teams if t not in seers]
        if kind in STRUCTURES:
            self.corpses.append([tick + cfg["corpse_ticks"], v.id])
            sim.emit("structure_destroyed", sim.teams, unit=v.id, team=v.team, kind=kind)
            if kind == "tower":
                self.stats[other]["towers"] += 1
                for uid in sim.hero_ids:
                    if units[uid].team == other:
                        self.reward(sim, units[uid], eco["tower_gold"], 0, "tower")
                self._share(sim, other, v.pos, 0, eco["tower_xp"], "tower")
            elif kind == "inhibitor":
                self.defences.fallen(self, v, tick)
            return
        # hero: public announcement (without the killer for teams that did not see it)
        if rest:
            sim.emit("death", rest, spec=False, unit=v.id)
        m = v.m
        m["deaths"] += 1
        m.pop("rune", None)
        if "boons" in m:
            m["boons"] = {}
        self.stats[v.team]["deaths"] += 1
        m["respawn"] = tick + respawn_ticks(cfg["respawn"], self.dying[v.id], tick, sim.rules["ticks_per_second"])
        recent = [units[a] for a, t0 in sorted(m["hurt_by"].items())
                  if t0 >= tick - eco["assist_window_ticks"] and units[a].team == other]
        m["hurt_by"] = {}
        if k is not None and k.team == other:
            self.stats[other]["kills"] += 1
        if k is not None and k.kind == "hero" and k.team == other:
            k.m["kills"] += 1
            self.reward(sim, k, eco["hero_gold"], 0, "kill")
        else:
            k = None
        for a in recent:
            if a is not k:
                a.m["assists"] += 1
                self.reward(sim, a, eco["hero_assist_gold"], 0, "assist")
        self._share(sim, other, v.pos, 0,
                    eco["hero_xp_base"] + eco["hero_xp_per_level"] * self.dying[v.id], "kill", k)

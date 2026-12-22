"""Team baselines that play around minion waves. Same contract as baselines.py: they read only
their own observation, send no messages, and appear in no prompt.

  sieger    all heroes walk one lane with their wave and hit structures at full damage;
  holder    clears enemy minions near its own structures first, fights attackers there, and
            attacks only with a wave and at least equal numbers;
  sidelaner the fastest hero pushes the lane where fewer enemies were seen and leaves when
            outnumbered; the other heroes play like `holder`.

They use `damage_taken_pct` when the rules publish it and otherwise treat structures as
taking full damage, so the same strategy can be played with every combination of mechanics.
"""
from __future__ import annotations

from .baselines import Splitter, d2


class WaveBot(Splitter):
    name = "wave"
    defend = True

    @staticmethod
    def full(s) -> bool:
        return s.get("damage_taken_pct", 100) == 100

    def wave_push(self, lane) -> list:
        """Advance with the wave of `lane`; hit structures that take full damage."""
        s = self.open_struct()
        core = s is not None and s["kind"] == "core"
        if s is not None and self.full(s) and (core or self.tanked(s) >= 1):
            return self.siege(s)
        near = [u for u in self.foe_minions if d2(u["pos"], self.pos) <= 64]
        near = [u for u in near if self.tower_threat(u["pos"], 0) is None
                or self.tanked(self.tower_threat(u["pos"], 0)) >= 1]
        if near:
            u = min(near, key=lambda u: self.key(u["pos"], self.pos))
            return self.strike(u["id"], u["pos"], False)
        if core:
            return self.siege(s)
        threat = self.tower_threat(self.pos, 2)
        if threat is not None and self.tanked(threat) < 1:
            return [{"kind": "move", "path": [list(self.back_cell(lane))]}]
        threat = self.tower_threat(self.pos, 4)
        if threat is not None and self.tanked(threat) < 1:
            return [{"kind": "hold"}]
        return self.march(lane)

    def intruders(self, s, r=8) -> list:
        return [u for u in self.foe_minions if d2(u["pos"], s["pos"]) <= r * r]

    def guard(self):
        """Orders to protect an own structure, or None if nothing threatens one."""
        spots = [s for s in self.own_structs if s["vulnerable"]
                 and (self.intruders(s) or self.foes_near(s["pos"], 10))]
        if not spots:
            return None
        s = min(spots, key=lambda s: (s["type"] != "core",) + self.key(s["pos"], self.pos))
        if d2(self.pos, s["pos"]) > 100:
            back = self.spawn if s["type"] == "core" else (
                s["pos"][0] + (-2 if self.west else 2), s["pos"][1])
            return self.go(back)
        minions = self.intruders(s)
        if minions:
            u = min(minions, key=lambda u: (u["hp"], u["id"]))
            return self.strike(u["id"], u["pos"], False)
        near = [e for e in self.foe_heroes if d2(e["pos"], s["pos"]) <= 100]
        if near and len(self.allies_near(s["pos"], 12)) >= len(near):
            return self.fight(min(near, key=lambda e: (e["hp"], e["id"])))
        return None

    def group(self):
        """Hold while leading the group by more than eight cells."""
        xs = sorted(a["pos"][0] for a in self.team_up)
        if len(self.team_up) > 1 and max(d2(a["pos"], self.pos) for a in self.team_up) > 64 \
                and self.pos[0] == (xs[-1] if self.west else xs[0]):
            return [{"kind": "hold"}]
        return None


class Sieger(WaveBot):
    name = "sieger"

    def team_plan(self):
        s = self.open_struct()
        if s is not None and s["kind"] == "core" and self.full(s):
            return self.siege(s)
        e = self.prey()
        if e is not None:
            return self.fight(e)
        if self.base_open and self.uid in self.defenders():
            plan = self.guard()
            if plan is not None:
                return plan
        return self.group() or self.wave_push(self.weakest_lane())


class Holder(WaveBot):
    name = "holder"

    def team_plan(self):
        s = self.open_struct()
        if s is not None and s["kind"] == "core" and self.full(s) and self.lead >= 0:
            return self.siege(s)
        plan = self.guard()
        if plan is not None:
            return plan
        e = self.prey()
        if e is not None:
            return self.fight(e)
        lane = self.weakest_lane() if self.lead >= 1 or len(self.foe_towers) < len(self.lanes) \
            else self.home_lane
        out = self.wave_push(lane)
        front = self.lanes[lane][len(self.lanes[lane]) // 2]
        if out[0]["kind"] == "move" and self.lead < 1 and not self.escort \
                and self.ahead(self.pos, front):
            return [{"kind": "hold"}]                 # do not walk past the middle alone
        return out


class Sidelaner(Holder):
    name = "sidelaner"

    def reset(self, static, unit_id) -> None:
        super().reset(static, unit_id)
        team = static["rosters"][self.team]
        self.side = max(team, key=lambda r: (self.kits[r["kit"]]["speed_mc"], r["id"]))["id"]

    def team_plan(self):
        if self.uid != self.side:
            return super().team_plan()
        s = self.open_struct()
        if s is not None and s["kind"] == "core" and self.full(s):
            return self.siege(s)
        foes = self.foes_near(self.pos, 9)
        lane = self.best_lane()
        if len(foes) > len(self.allies_near(self.pos, 8)):
            dash = self.escape_dash()
            return ([dash] if dash else []) + [
                {"kind": "move", "path": [list(self.back_cell(lane))]}]
        if foes:
            e = self.prey()
            if e is not None:
                return self.fight(e)
        return self.wave_push(lane)


WAVE_BOTS = {c.name: c for c in (Sieger, Holder, Sidelaner)}

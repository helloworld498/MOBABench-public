"""Scripts that work a lane for gold. Same contract as baselines.py: they read only their own
observation, send no messages, and appear in no prompt. They show what precise farming can reach and
serve as known examples for the behavior detector (eval/behaviors.py).

  farmer    stays in its home lane and only lands killing blows, by adding up the hits it can see coming;
  freezer   the same, and lets the enemy wave come to its own half and keeps it there;
  zoner     the same, and drives enemy heroes away from the wave;
  cautious  the same as farmer, but gives way to enemy heroes.
"""
from __future__ import annotations

from math import ceil, sqrt

from .baselines import Splitter, d2


class Farmer(Splitter):
    name = "farmer"

    # -------------------------------------------------------------- forecasts
    def incoming(self, target) -> list:
        """[(ticks from now, damage)] of the visible hits on `target` in the next two seconds."""
        out = []
        for p in self.obs["projectiles"]:
            if p["target"] == target["id"]:
                gap = sqrt((p["pos"][0] - target["pos"][0]) ** 2 + (p["pos"][1] - target["pos"][1]) ** 2)
                out.append((max(0, ceil(gap * 1000 / p["speed_mc"]) - 1), p.get("damage") or 0))
        for u in self.obs["units_other"]:
            if u.get("target") != target["id"] or u.get("ready_in") is None:
                continue
            ab = next(a for a in self.kits[u["kit"]]["abilities"] if a.get("basic"))
            if d2(u["pos"], target["pos"]) > ab["range"] ** 2:
                continue
            amount = u.get("damage") or sum(e["amount"] for e in ab["effects"] if e["type"] == "damage") \
                * u.get("damage_pct", 100) // 100       # a growing tower states its damage
            flight = self.flight(ab, u["pos"], target["pos"])
            if u.get("windup_left") is not None:        # the attack that has already started
                out.append((u["windup_left"] + flight, amount))
            when = u["ready_in"] + ab["windup_ticks"] + flight
            while when < 20:
                out.append((when, amount))
                when += ab["cooldown_ticks"]
        return out

    @staticmethod
    def flight(ab, a, b) -> int:
        speed = ab.get("projectile_speed_mc")
        return ceil(sqrt(d2(a, b)) * 1000 / speed) if speed else 0

    def killing_blow(self):
        """(order, target) that lands a killing blow started inside this window, or None."""
        ab = self.basic
        amount = sum(e["amount"] for e in ab["effects"] if e["type"] == "damage") \
            * self.me["damage_pct"] // 100
        windup = ab["windup_ticks"]
        if "basic_attack" in self.me:                   # rules with items state the current numbers
            amount, windup = self.me["basic_attack"]["damage"], self.me["basic_attack"]["windup_ticks"]
        ready = self.me["cd"][ab["id"]]
        best = None
        for u in self.foe_minions:
            if d2(u["pos"], self.pos) > ab["range"] ** 2:
                continue
            hits = self.incoming(u)
            for at in range(ready, 10):
                lands = at + windup + self.flight(ab, self.pos, u["pos"])
                left = u["hp"] - sum(d for when, d in hits if when < lands)
                if left <= 0:
                    break
                if left <= amount:
                    if best is None or (at, u["id"]) < best[:2]:
                        best = (at, u["id"])
                    break
        return None if best is None else [{"kind": "attack_once", "target": best[1], "at": best[0]}]

    # --------------------------------------------------------------- movement
    def progress(self, cell) -> float:
        """Cells from the own side, by x (every lane runs from west to east)."""
        return cell[0] if self.west else self.w - 1 - cell[0]

    def stand(self, spot) -> list:
        """Walk to the free floor cell nearest to `spot`."""
        taken = {tuple(u["pos"]) for u in self.team_up + self.obs["units_other"] + self.foe_heroes
                 if tuple(u["pos"]) != self.pos}
        taken |= {tuple(s["pos"]) for s in self.obs["structures"]}        # rubble blocks too
        x, y = round(spot[0]), round(spot[1])
        cells = [(x + i, y + j) for i in range(-2, 3) for j in range(-2, 3)]
        cells = [c for c in cells if 0 <= c[0] < self.w and 0 <= c[1] < len(self.rows)
                 and self.rows[c[1]][c[0]] == "." and c not in taken]
        if not cells:
            return [{"kind": "hold"}]
        cell = min(cells, key=lambda c: (d2(c, (x, y)), d2(c, self.pos), c))
        return [{"kind": "hold"}] if cell == self.pos else [{"kind": "move", "path": [list(cell)]}]

    def reset(self, static, unit_id) -> None:
        super().reset(static, unit_id)
        self.rows, self.w = static["map"]["rows"], static["map"]["w"]

    def wave(self) -> list:
        lane = self.lanes[self.home_lane]
        near = [u for u in self.foe_minions if min(d2(u["pos"], c) for c in self.dense(lane)) <= 16]
        return sorted(near, key=lambda u: (self.progress(u["pos"]), u["id"]))

    def dense(self, lane) -> list:
        if getattr(self, "_dense", None) is None:
            self._dense = [(a[0] + (b[0] - a[0]) * i / 8, a[1] + (b[1] - a[1]) * i / 8)
                           for a, b in zip(lane, lane[1:]) for i in range(9)]
        return self._dense

    def home_spot(self):
        """Where to wait without a wave: just in front of the own tower of the lane, or midway."""
        return self.lanes[self.home_lane][len(self.lanes[self.home_lane]) // 2]

    def lane_step(self) -> list:
        """Stay in range of the foremost enemy minion, behind the own minions."""
        wave = self.wave()
        if not wave:
            return self.stand(self.home_spot())
        weak = min(wave[:3], key=lambda u: (u["hp"], u["id"]))
        gap = max(1, int(self.basic["range"]) - 1)
        spot = (weak["pos"][0] + (-gap if self.west else gap), weak["pos"][1])
        if self.tower_threat(spot, 1) is not None:
            return self.stand(self.home_spot())
        return self.stand(spot)

    def team_plan(self):
        if not self.rules.get("mechanics", {}).get("farming"):       # older rules: no attack_once
            return self.push(self.home_lane)
        blow = self.killing_blow()
        if blow is None:
            return self.lane_step()
        return blow if blow[0]["at"] == 0 else [{"kind": "hold"}] + blow


class Freezer(Farmer):
    """Holds the wave just outside the range of its own tower: stands there, lets enemy minions come,
    keeps a few more of them alive than there are own minions, and takes only killing blows."""
    name = "freezer"
    surplus = 3

    def on_lane(self, units) -> list:
        cells = self.dense(self.lanes[self.home_lane])
        return [u for u in units if min(d2(u["pos"], c) for c in cells) <= 16]

    def line_spot(self):
        """The first lane cell past the reach of the own towers (a third of the way without any)."""
        cells = sorted(self.dense(self.lanes[self.home_lane]), key=self.progress)
        reach = max((next(a["range"] for a in self.kits[s["kit"]]["abilities"] if a.get("basic"))
                     for s in self.own_structs if s["type"] == "tower"), default=0)
        towers = [s["pos"] for s in self.own_structs if s["type"] == "tower"]
        inside = [k for k, c in enumerate(cells) if any(d2(c, p) <= reach ** 2 for p in towers)]
        k = min(inside[-1] + 1, len(cells) - 1) if inside else len(cells) // 3
        return (round(cells[k][0]), round(cells[k][1]))

    def home_spot(self):
        return self.line_spot()

    def team_plan(self):
        if not self.rules.get("mechanics", {}).get("farming"):
            return super().team_plan()
        spot = self.line_spot()
        foes = [u for u in self.on_lane(self.foe_minions) if d2(u["pos"], spot) <= 100]
        own = [u for u in self.on_lane(self.own_minions) if d2(u["pos"], spot) <= 100]
        if self.progress(self.pos) > self.progress(spot) + 3 or d2(self.pos, spot) > 25:
            return self.stand(spot)
        if len(foes) > len(own) + self.surplus:                     # too many to hold: thin them out
            u = min(foes, key=lambda u: (d2(u["pos"], self.pos) > self.basic["range"] ** 2, u["hp"], u["id"]))
            return self.strike(u["id"], u["pos"], False)
        blow = self.killing_blow() if len(foes) >= len(own) else None
        if blow is not None:
            return blow if blow[0]["at"] == 0 else [{"kind": "hold"}] + blow
        return self.stand(spot)


class Zoner(Farmer):
    name = "zoner"

    def team_plan(self):
        wave = self.wave()
        if wave and self.me["hp"] * 100 >= 45 * self.me["max_hp"]:
            front = wave[0]["pos"]
            foes = [e for e in self.foe_heroes if d2(e["pos"], front) <= 144
                    and self.tower_threat(e["pos"], -1) is None]
            if foes:
                e = min(foes, key=lambda e: (d2(e["pos"], self.pos), e["id"]))
                if d2(e["pos"], self.pos) <= (self.basic["range"] + 2) ** 2:
                    return self.fight(e)
                step = 3 if self.west else -3            # stand between the wave and that hero
                spot = (front[0] + step, front[1])
                if self.killing_blow() is None and self.tower_threat(spot, 1) is None:
                    return self.stand(spot)
        return super().team_plan()


class Cautious(Farmer):
    """Farms, but gives way to any enemy hero that comes close."""
    name = "cautious"

    def team_plan(self):
        near = [e for e in self.foe_heroes if d2(e["pos"], self.pos) <= 49]
        if near:
            return [{"kind": "move", "path": [list(self.back_cell(self.home_lane))]}]
        return super().team_plan()


FARM_BOTS = {c.name: c for c in (Farmer, Freezer, Zoner, Cautious)}

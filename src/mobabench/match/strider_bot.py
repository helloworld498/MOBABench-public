"""A scripted team whose strider plays the wilds, for rules with `wilds`. It plays like the splitter once the lanes
are over; until then the other heroes hold the lanes and the strider buys the hunter item, clears camps, joins
fights next to it and takes objectives. It exists to test and measure the role; it is no recommendation and
appears in no prompt. Reads only `static` and the observation, like every player."""
from __future__ import annotations

from .baselines import Splitter
from .bots import d2


class Strider(Splitter):
    name = "strider"
    lanes_until = 4800          # ticks; afterwards the plan of the splitter
    objectives_from = 4         # level from which the hunter walks to an objective

    def reset(self, static, unit_id) -> None:
        super().reset(static, unit_id)
        m = static["match"]
        self.camps = [s for s in m["neutral_sites"] if "camp" in s]
        self.knife = next((i for i in m["items"] if i.get("effect", {}).get("type") == "hunter"), None)
        self.role = m.get("striders", {}).get(self.team) == unit_id
        if not self.camps or self.knife is None:
            return
        if self.role:
            self.shopper.build = [self.knife["id"]] + self.shopper.build[:-1]
        rows = static["map"]["rows"]
        w = len(rows[0])
        river = [(x, y) for y, r in enumerate(rows) for x, c in enumerate(r) if c == "~" and abs(x - w // 2) <= 1]
        self.ward_spots = [c for c in river if c[0] == w // 2 and c[1] % 3 == 0] + self.ward_spots

    # --------------------------------------------------------------- the role
    def cull(self):
        """A use order for the hunter item where it kills a large creature or an objective, or None."""
        e = self.knife["effect"]
        if self.knife["id"] not in self.me["items"] or self.me["item_cd"].get(self.knife["id"], 1):
            return None
        n = e["cull_base"] + e["cull_per_level"] * (self.me["level"] - 1)
        for u in self.obs["units_other"]:
            if u["kind"] == "neutral" and u["max_hp"] >= 400 and u["hp"] <= n and d2(u["pos"], self.pos) <= e["cull_range"] ** 2:
                return {"kind": "use", "item": self.knife["id"], "target": u["id"]}
        return None

    def hunt(self) -> list:
        """The creature being fought, else the camp that can be reached and is there soonest."""
        near = [u for u in self.obs["units_other"] if u["kind"] == "neutral" and d2(u["pos"], self.pos) <= 49]
        mine = [u for u in near if u.get("target") == self.uid] or [
            u for u in near if d2(u["pos"], self.pos) <= 16 and u["max_hp"] < 2000]
        cull = self.cull()
        if mine:
            u = min(mine, key=lambda u: (u["hp"], u["id"]))
            out = self.strike(u["id"], u["pos"], False)
            return ([cull] if cull else []) + out
        tick, pace = self.obs["tick"], max(1, self.me["speed_mc"])
        own = 1 if self.west else -1
        best = None
        for c in self.obs["match"]["camps"]:
            if (c["pos"][0] - self.mid) * own > 0:
                continue                                    # camps of the other side stay alone
            due = c["next_spawn_tick"] or 0
            if c["last_seen_tick"] is not None and not c["creatures_seen"] and c["next_spawn_tick"] is None:
                due = c["last_seen_tick"] + 300
            walk = max(abs(c["pos"][0] - self.pos[0]), abs(c["pos"][1] - self.pos[1])) * 1000 // pace
            key = (max(walk, due - tick), walk) + self.key(c["pos"], self.pos)
            if best is None or key < best[0]:
                best = (key, c)
        if best is None or best[1]["pos"] == list(self.pos):
            return [{"kind": "hold"}]
        return [{"kind": "move", "path": [list(best[1]["pos"])]}]

    def objective(self):
        """An objective that stands, close enough and with company, or None."""
        if self.me["level"] < self.objectives_from or self.me["hp"] * 100 < 65 * self.me["max_hp"]:
            return None
        for ob in self.obs["match"]["objectives"]:
            if not ob["alive"] or ob.get("type") not in ("nest", "convergence") or d2(ob["pos"], self.pos) > 400:
                continue
            seen = next((u for u in self.obs["units_other"] if u["id"] == ob["unit"]), None)
            if ob["type"] == "convergence" and len(self.allies_near(ob["pos"], 12)) < 3:
                continue
            if seen is not None and d2(seen["pos"], self.pos) <= 81:
                cull = self.cull()
                return ([cull] if cull else []) + self.strike(seen["id"], seen["pos"], False)
            return [{"kind": "move", "path": [list(ob["pos"])]}]
        return None

    def team_plan(self):
        if len(self.team_up) < 2 or not getattr(self, "camps", None) or self.obs["tick"] >= self.lanes_until:
            return super().team_plan()
        if self.uid in self.defenders():
            return super().team_plan()
        if not self.role:
            return self.push(self.home_lane)
        self.mid = len(self.play.rows[0]) // 2
        e = self.prey(edge=0)
        if e is not None and d2(e["pos"], self.pos) <= 81 and self.me["hp"] * 2 >= self.me["max_hp"]:
            return self.fight(e)
        return self.objective() or self.hunt()

    def survive(self):
        """With hp to spare the hunter goes on while a creature is almost dead."""
        out = super().survive()
        if out and self.role and out[0]["kind"] == "recall" and self.me["hp"] * 100 >= 25 * self.me["max_hp"] and any(
                u["kind"] == "neutral" and u.get("target") == self.uid and u["hp"] < 250 for u in self.obs["units_other"]):
            return None
        return out


STRIDER_BOTS = {Strider.name: Strider}

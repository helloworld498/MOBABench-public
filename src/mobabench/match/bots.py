"""Scripted lane bots. Ordinary Controllers: they read only `static` and the
observation, exactly like any other player, and issue ordinary orders.

Three styles share one skeleton (shop, retreat, ward, fight, push):
  pusher      stays in the lane nearest its opening cell, farms minions, hits
              structures when its own minions are tanking, avoids hero fights;
  rotator     plays its lane until the warden is up, then walks to it and
              kills it, then pushes the weakest enemy lane with the buff;
  skirmisher  all heroes gather in one lane, focus the weakest visible enemy
              hero and push as a group.
The bots are deliberately simple and deterministic (no randomness, mirrored
tie-breaks), so two identical bots on a mirrored map play a mirrored game.
"""
from __future__ import annotations

from .kit_play import KitPlay, deals_energy, learn, ranked
from .shopping import Shopper

BUILDS = {
    "pusher": ["edge", "treads", "edge"],
    "rotator": ["edge", "lens", "plate"],
    "skirmisher": ["plate", "edge", "edge"],
}


def d2(a, b) -> int:
    return (a[0] - b[0]) ** 2 + (a[1] - b[1]) ** 2


class LaneBot:
    style = "pusher"
    retreat_pct = 35        # walk or recall home below this hp percentage
    engage_pct = 55         # start a hero fight only above this hp percentage
    engage_range = 4        # ... and only against heroes this close

    def __init__(self, style=None):
        if style is not None:
            self.style = style
        cls = STYLES[self.style]
        self.retreat_pct, self.engage_pct, self.engage_range = (
            cls.retreat_pct, cls.engage_pct, cls.engage_range)
        self.label = "bot:" + self.style
        self.decisions = 0
        self.shopper = Shopper()        # used by rules with a shop

    # ------------------------------------------------------------------ setup
    def reset(self, static, unit_id) -> None:
        self.uid = unit_id
        self.team = static["your_team"]
        m = static["match"]
        self.foe = next(t for t in static["rosters"] if t != self.team)
        self.lanes = [[tuple(c) for c in ln["path"]] for ln in m["lanes"]]
        self.lane_ids = [ln["id"] for ln in m["lanes"]]          # same order as self.lanes
        self.spawn = tuple(m["spawn"])
        self.west = m["bases"][self.team][0] < m["bases"][self.foe][0]
        self.items = {i["id"]: i for i in m["items"]}
        self.slots = m["max_item_slots"]
        self.rules = m["rules"]
        self.shop = bool((self.rules.get("mechanics") or {}).get("shop"))
        self.kits = static["kits"]
        kit = next(r["kit"] for r in static["rosters"][self.team] if r["id"] == unit_id)
        if self.shop:
            self.shopper.reset(static, kit)
        self.abilities = [a for a in self.kits[kit]["abilities"] if not a.get("basic")]
        self.basic = next((a for a in self.kits[kit]["abilities"] if a.get("basic")), None)
        self.play = KitPlay(static, self.kits[kit]) if ranked(self.kits[kit]) else None      # rules with ranks
        cell = static["opening_assignments"].get(unit_id) or list(self.spawn)
        self.home_lane = min(range(len(self.lanes)), key=lambda i: min(
            d2(cell, w) for w in self.lanes[i]))
        self.ward_spots = [tuple(s["pos"]) for s in m["neutral_sites"] if s["boss"]]
        w = len(static["map"]["rows"][0])
        self.ward_spots += [c for ln in self.lanes for c in ln if c[0] == w // 2]
        self.decisions = 0

    def key(self, pos, ref):
        """Mirror-safe ordering: nearest to `ref`, then by row, then by canonical x."""
        return (d2(pos, ref), pos[1], pos[0] if self.west else -pos[0])

    def ahead(self, a, b) -> bool:
        """Is cell a further toward the enemy side than cell b?"""
        return a[0] > b[0] if self.west else a[0] < b[0]

    # ------------------------------------------------------------------- act
    def act(self, obs):
        me = obs["you"]
        if not me["alive"]:
            return None
        self.decisions += 1
        self.obs, self.me, self.pos = obs, me, tuple(me["pos"])
        others = obs["units_other"]
        self.foe_minions = [u for u in others if u["team"] == self.foe and u["kind"] == "minion"]
        self.own_minions = [u for u in others if u["team"] == self.team and u["kind"] == "minion"]
        self.foe_structs = {u["id"]: u for u in others if u["team"] == self.foe
                            and u["kind"] in ("tower", "inhibitor", "core")}
        self.foe_towers = [s for s in obs["structures"] if s["team"] == self.foe
                           and s.get("alive") and s["type"] == "tower"]
        self.foe_heroes = [e for e in obs["enemies_visible"] if e["alive"]]
        self.escort = [u for u in self.own_minions if d2(u["pos"], self.pos) <= 49]
        point = learn(me, self.play.kit) if self.play is not None else None
        orders = [point] if point is not None else []
        item = self.next_item()
        if item is not None:
            orders.append({"kind": "buy", "item": item})
        elif self.shop:
            item = self.shopper.activate(me, self.energy_near())
            if item is not None:
                orders.append({"kind": "use", "item": item})
        ward = self.ward()
        if ward is not None:
            orders.append(ward)
        plan = self.survive() or self.support() or self.plan()
        for o in plan:
            if len(orders) < 3:
                orders.append(o)
        for i, o in enumerate(orders):
            o["at"] = max(i, o.get("at", 0))
        for a, b in zip(orders, orders[1:]):
            if b["at"] <= a["at"]:
                b["at"] = a["at"] + 1
        return {"orders": orders}

    # -------------------------------------------------------------- pieces
    def next_item(self):
        me = self.me
        if self.shop:
            return self.shopper.next(me) if me["in_base"] else None
        if not me["in_base"] or len(me["items"]) >= self.slots:
            return None
        build = BUILDS[self.style]
        want = build[min(len(me["items"]), len(build) - 1)]
        return want if want in self.items and me["gold"] >= self.items[want]["cost"] else None

    def energy_near(self) -> bool:
        """Is an enemy hero with an energy ability within seven cells?"""
        return any(d2(e["pos"], self.pos) <= 49 and deals_energy(self.kits[e["kit"]]) for e in self.foe_heroes)

    def ward(self):
        if self.me["wards"] < 1:
            return None
        reach = self.rules["wards"]["place_range"]
        mine = [tuple(w["pos"]) for w in self.obs["wards"] if w["team"] == self.team]
        for spot in sorted(self.ward_spots, key=lambda c: self.key(c, self.pos)):
            if 4 * d2(spot, self.pos) <= (2 * reach) ** 2 and all(d2(spot, w) > 9 for w in mine):
                return {"kind": "ward", "target": list(spot)}
        return None

    def tower_threat(self, cell, margin=1):
        """An enemy tower whose attack range (plus margin) covers `cell`, or None."""
        for s in self.foe_towers:
            ab = next((a for a in self.kits[s["kit"]]["abilities"] if a.get("basic")), None)
            if ab is not None and d2(cell, s["pos"]) <= (ab["range"] + margin) ** 2:
                return s
        return None

    def tanked(self, tower) -> int:
        """Allied minions standing inside an enemy tower's range (they draw its fire)."""
        reach = next((a["range"] for a in self.kits[tower["kit"]]["abilities"] if a.get("basic")), 6.5)
        return sum(1 for u in self.own_minions if d2(u["pos"], tower["pos"]) <= reach ** 2)

    def wants_shop(self) -> bool:
        me = self.me
        if self.shop:
            return self.shopper.worth_a_trip(me)
        build = BUILDS[self.style]
        if len(me["items"]) >= min(self.slots, len(build)):
            return False
        cost = self.items[build[len(me["items"])]]["cost"]
        pct = me["hp"] * 100 // me["max_hp"]
        return me["gold"] >= 2 * cost or (me["gold"] >= cost and pct < 70)

    def survive(self):
        me, pos = self.me, self.pos
        pct = me["hp"] * 100 // me["max_hp"]
        if me["in_base"]:
            return [{"kind": "hold"}] if pct < 90 else None
        if me.get("recall_left") is not None and not self.near_foe(5):
            return [{"kind": "recall"}]                 # keep channelling
        if pct >= self.retreat_pct:
            if self.wants_shop() and not self.near_foe(8) and not self.tower_threat(pos):
                return [{"kind": "recall"}]
            return None
        if self.near_foe(6) or self.tower_threat(pos):
            dash = self.escape_dash()
            return ([dash] if dash else []) + [{"kind": "move", "path": [list(self.spawn)]}]
        return [{"kind": "recall"}]

    def near_foe(self, r) -> bool:
        return any(d2(e["pos"], self.pos) <= r * r for e in self.foe_heroes) or any(
            d2(u["pos"], self.pos) <= 9 for u in self.foe_minions)

    def escape_dash(self):
        if self.play is not None:
            return self.play.escape(self.obs, self.spawn)
        for ab in self.abilities:
            if self.obs["available"].get(ab["id"]) and ab["target"] == "ground" and any(
                    e["type"] == "dash" for e in ab["effects"]):
                r = int(ab["range"])
                step = -r if self.west else r
                return {"kind": "cast", "ability": ab["id"],
                        "target": [max(0, self.pos[0] + step), self.pos[1]]}
        return None

    def support(self):
        """Heal or shield the most hurt allied hero in range (ally-targeted abilities)."""
        if self.play is not None:
            out = self.play.aid(self.obs)
            return out + [dict(o, at=3) for o in self.plan()[:1]] if out else None
        for ab in self.abilities:
            if ab["target"] != "ally" or not self.obs["available"].get(ab["id"]):
                continue
            team = [self.me] + [a for a in self.obs["allies"] if a["alive"]]
            hurt = [a for a in team if a["hp"] * 100 < 60 * a["max_hp"]
                    and 4 * d2(a["pos"], self.pos) <= (2 * ab["range"]) ** 2]
            if hurt:
                tgt = min(hurt, key=lambda a: (a["hp"] * 100 // a["max_hp"], a["id"]))
                return [{"kind": "cast", "ability": ab["id"], "target": tgt["id"]}] + \
                    [dict(o, at=3) for o in self.plan()[:1]]
        return None

    def strike(self, target_id, target_pos, hero):
        """Orders to fight one unit: a ready ability if it applies, then attack."""
        if self.play is not None:
            unit = next((u for u in self.foe_heroes + self.obs["units_other"] if u["id"] == target_id), None)
            out = self.play.strike(self.obs, unit) if unit is not None else []
            return out + [{"kind": "attack", "target": target_id, "at": self.play.after(out[0]) if out else 0}]
        out = []
        avail = self.obs["available"]
        dist4 = 4 * d2(target_pos, self.pos)
        for ab in self.abilities:
            if not avail.get(ab["id"]) or dist4 > (2 * ab["range"]) ** 2:
                continue
            kinds = {e["type"] for e in ab["effects"]}
            if ab["target"] == "enemy" and hero:
                out.append({"kind": "cast", "ability": ab["id"], "target": target_id})
            elif ab["target"] == "ground" and "field" in kinds and (
                    hero or len(self.foe_minions) >= 3):
                out.append({"kind": "cast", "ability": ab["id"], "target": list(target_pos)})
            elif ab["target"] == "self" and hero and dist4 <= 36:
                out.append({"kind": "cast", "ability": ab["id"]})
            if out:
                break
        out.append({"kind": "attack", "target": target_id, "at": 3 if out else 0})
        return out

    def hero_target(self):
        me = self.me
        if me["hp"] * 100 < self.engage_pct * me["max_hp"]:
            return None
        near = [e for e in self.foe_heroes
                if d2(e["pos"], self.pos) <= self.engage_range ** 2
                and all(self.tanked(s) >= 2 for s in self.foe_towers
                        if d2(e["pos"], s["pos"]) <= 49)]
        if not near:
            return None
        return min(near, key=lambda e: (e["hp"], e["id"]))

    def lane_fight(self, lane):
        """Farm and push along `lane`; the common behaviour of every style."""
        pos = self.pos
        open_structs = sorted((s for s in self.foe_structs.values()
                               if s["vulnerable"] and d2(s["pos"], pos) <= 100),
                              key=lambda s: self.key(s["pos"], pos))
        for s in open_structs:              # an open core comes before everything else
            if s["kind"] == "core":
                return [{"kind": "attack", "target": s["id"]}]
        core = next((s for s in self.obs["structures"] if s["team"] == self.foe
                     and s["type"] == "core" and s["alive"]), None)
        if core is not None and core["vulnerable"] and self.me["hp"] * 2 >= self.me["max_hp"]:
            # closing: walk the open lane to the core; fight only heroes in the way
            close = [e for e in self.foe_heroes if d2(e["pos"], pos) <= 9]
            if close:
                e = min(close, key=lambda e: (e["hp"], e["id"]))
                return self.strike(e["id"], e["pos"], True)
            return self.march(self.weakest_lane())
        tgt = self.hero_target()
        if tgt is not None:
            return self.strike(tgt["id"], tgt["pos"], True)
        for s in open_structs:              # a tower busy with two or more of our minions
            if self.tanked(s) >= 2:
                return [{"kind": "attack", "target": s["id"]}]
        near = [u for u in self.foe_minions if d2(u["pos"], pos) <= 64]
        if near:
            u = min(near, key=lambda u: self.key(u["pos"], pos))
            return self.strike(u["id"], u["pos"], False)
        for s in open_structs:
            if self.tanked(s) >= 1:
                return [{"kind": "attack", "target": s["id"]}]
        threat = self.tower_threat(pos, 2)
        if threat is not None and self.tanked(threat) < 1:
            return [{"kind": "move", "path": [list(self.back_cell(lane))]}]
        threat = self.tower_threat(pos, 4)
        if threat is not None and self.tanked(threat) < 1 and len(self.escort) < 2:
            return [{"kind": "hold"}]
        return self.march(lane)

    def march(self, lane):
        path = self.lanes[lane] if self.west else self.lanes[lane][::-1]
        ahead = [list(c) for c in path if self.ahead(c, (self.pos[0] + (1 if self.west else -1),
                                                         self.pos[1]))]
        if not ahead:         # past the last waypoint by x: finish the walk to the lane's end
            end = path[-1]
            if d2(self.pos, end) <= 2:
                return [{"kind": "hold"}]
            return [{"kind": "move", "path": [list(end)]}]
        on_lane = min(d2(self.pos, c) for c in path) <= 100
        if not on_lane:       # join the lane at its nearest waypoint first
            first = min(path, key=lambda c: self.key(c, self.pos))
            ahead = [list(first)] + [c for c in ahead if self.ahead(c, first)]
        return [{"kind": "move", "path": ahead[:6]}]

    def back_cell(self, lane):
        path = self.lanes[lane] if self.west else self.lanes[lane][::-1]
        behind = [c for c in path if self.ahead(self.pos, c)]
        return behind[-1] if behind else self.spawn

    def weakest_lane(self):
        """Lane index where the enemy has the fewest standing towers (lowest index wins)."""
        ids = self.lane_ids
        count = {i: 0 for i in ids}
        for s in self.foe_towers:
            if s.get("lane") in count:
                count[s["lane"]] += 1
        best = min(ids, key=lambda i: (count[i], ids.index(i)))
        return ids.index(best)

    def plan(self):
        return self.lane_fight(self.home_lane)


class Pusher(LaneBot):
    style = "pusher"
    retreat_pct, engage_pct, engage_range = 35, 60, 3


class Rotator(LaneBot):
    style = "rotator"
    retreat_pct, engage_pct, engage_range = 35, 55, 4

    def plan(self):
        obs = self.obs
        if obs["match"]["buffs"].get(self.team, 0) > 0:
            return self.lane_fight(self.weakest_lane())
        for ob in obs["match"]["objectives"]:
            if not ob["alive"] or self.me["level"] < 2:
                continue
            seen = next((u for u in obs["units_other"] if u["id"] == ob["unit"]), None)
            if seen is not None and d2(seen["pos"], self.pos) <= 81:
                return self.strike(seen["id"], seen["pos"], True)
            tgt = self.hero_target()
            if tgt is not None:
                return self.strike(tgt["id"], tgt["pos"], True)
            return [{"kind": "move", "path": [list(ob["pos"])]}]
        return self.lane_fight(self.home_lane)


class Skirmisher(LaneBot):
    style = "skirmisher"
    retreat_pct, engage_pct, engage_range = 30, 35, 8

    def plan(self):
        return self.lane_fight(self.weakest_lane())


STYLES = {"pusher": Pusher, "rotator": Rotator, "skirmisher": Skirmisher}


def make_bot(style: str) -> LaneBot:
    if style not in STYLES:
        raise ValueError("unknown bot style %r (have: %s)" % (style, ", ".join(sorted(STYLES))))
    return STYLES[style]()


def team_bots(scenario, styles: dict) -> dict:
    """{unit id: bot} for every hero; `styles` maps team -> style name."""
    return {u["id"]: make_bot(styles[u["team"]]) for u in scenario["units"]
            if u.get("kind", "hero") == "hero" and u["team"] in styles}

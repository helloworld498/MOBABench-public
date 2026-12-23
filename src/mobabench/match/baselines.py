"""Team-play baselines. Like the lane bots they are ordinary controllers: they read only the
static data and their own observation (team-shared sight), send no messages, and coordinate
because every member computes the same answer from the same shared facts.

  racer     all heroes take one lane behind their minions, ignore enemy heroes;
  rusher    the same without waiting for minions: straight to the tower, then the core;
  keeper    farms near its own towers, returns (walking or recalling) when enemy heroes
            threaten a tower or the core, and attacks only while it has more living heroes;
  hunter    moves as one group, looks for an enemy hero it outnumbers, pushes otherwise.
  punisher  fights as a group where it is not outnumbered, turns every numbers advantage into
            an immediate attack on the next structure, and defends its own core only when it
            would lose the race;
  splitter  sends home exactly as many heroes as attack its core and keeps the others
            attacking the lane where fewer enemies were seen.

They exist to test whether anything beats plain pushing. They are not shown to language
models and nothing about them appears in a prompt.
"""
from __future__ import annotations

import random
from .bots import STYLES, LaneBot, d2, make_bot


class TeamBot(LaneBot):
    style = "skirmisher"            # item build and the thresholds LaneBot falls back to
    name = "team"

    def __init__(self):
        super().__init__()
        self.label = "baseline:" + self.name

    # ------------------------------------------------------------ shared facts
    def facts(self) -> None:
        self.team_up = [self.me] + [a for a in self.obs["allies"] if a["alive"]]
        size = 1 + len(self.obs["allies"])
        dead = sum(1 for e in self.obs["enemies_remembered"] if e.get("known_dead"))
        self.lead = len(self.team_up) - (size - dead)
        self.own_structs = [s for s in self.obs["structures"]
                            if s["team"] == self.team and s["alive"]]
        self.own_core = next(s for s in self.own_structs if s["type"] == "core")
        # open inner base: the core, or with layered defences the inhibitor or a core tower
        self.base_open = any(s["vulnerable"] for s in self.own_structs
                             if s["type"] != "tower" or s.get("tier") == "core")

    def foes_near(self, cell, r, memory_ticks=30) -> list:
        """Enemy heroes seen within r cells of `cell` now or a moment ago: [(pos, hp)]."""
        out = [(e["pos"], e["hp"]) for e in self.foe_heroes if d2(e["pos"], cell) <= r * r]
        for e in self.obs["enemies_remembered"]:
            if (not e.get("known_dead") and e["last_seen_pos"] is not None
                    and self.obs["tick"] - e["last_seen_tick"] <= memory_ticks
                    and d2(e["last_seen_pos"], cell) <= r * r):
                out.append((e["last_seen_pos"], e["last_seen_hp"]))
        return out

    def allies_near(self, cell, r) -> list:
        return [a for a in self.team_up if d2(a["pos"], cell) <= r * r]

    def prey(self, reach=9, edge=0):
        """The visible enemy hero this team should fight, or None. Every member picks the
        same one: outnumbered by us (by `edge`), not under a tower, lowest hp first."""
        best = None
        for e in self.foe_heroes:
            ours = self.allies_near(e["pos"], reach)
            theirs = self.foes_near(e["pos"], 6)
            if self.me not in ours or len(ours) < len(theirs) + edge:
                continue
            if sum(a["hp"] for a in ours) * 10 < sum(hp for _, hp in theirs) * 9:
                continue
            tower = self.tower_threat(e["pos"], 0)
            if tower is not None and self.tanked(tower) < 2:
                continue
            key = (e["hp"], e["id"])
            if best is None or key < best[0]:
                best = (key, e)
        return None if best is None else best[1]

    def wants_shop(self) -> bool:
        return self.lead < 1 and super().wants_shop()

    def act(self, obs):
        self.obs, self.me = obs, obs["you"]
        if self.me["alive"]:
            self.facts()
        return super().act(obs)

    # ---------------------------------------------------------------- actions
    def fight(self, e) -> list:
        gap = d2(e["pos"], self.pos)
        reach = self.basic["range"]
        if gap > reach * reach and reach < 3 and self.play is None:
            for ab in self.abilities:       # close the gap with a dash
                if (self.obs["available"].get(ab["id"]) and ab["target"] == "ground"
                        and any(x["type"] == "dash" for x in ab["effects"])
                        and gap <= (ab["range"] + reach) ** 2):
                    return [{"kind": "cast", "ability": ab["id"], "target": list(e["pos"])}] \
                        + [dict(o, at=o.get("at", 0) + 1)
                           for o in self.strike(e["id"], e["pos"], True)][:2]
        return self.strike(e["id"], e["pos"], True)

    def siege(self, s) -> list:
        """Attack a structure from a free cell (an attack order alone can leave a melee hero
        waiting behind an ally that already stands on the nearest cell)."""
        r = self.basic["range"]
        attack = {"kind": "attack", "target": s["id"]}
        if r >= 3 or d2(self.pos, s["pos"]) <= r * r or d2(self.pos, s["pos"]) > 16:
            return [attack]
        taken = {tuple(u["pos"]) for u in self.team_up + self.obs["units_other"]
                 + self.foe_heroes}
        x, y = s["pos"]
        cells = [(x + i, y + j) for i in (-1, 0, 1) for j in (-1, 0, 1) if i or j]
        cells = [c for c in cells if c not in taken]
        if not cells:
            return [attack]
        return [{"kind": "move", "path": [list(min(cells, key=lambda c: self.key(c, self.pos)))]},
                dict(attack, at=6)]

    def open_struct(self, r=10):
        near = [s for s in self.foe_structs.values()
                if s["vulnerable"] and d2(s["pos"], self.pos) <= r * r]
        return min(near, key=lambda s: (s["kind"] != "core",) + self.key(s["pos"], self.pos),
                   default=None)

    def push(self, lane) -> list:
        """Lane pushing without the blocked-cell problem; otherwise the common behaviour."""
        out = self.lane_fight(lane)
        if out and out[0]["kind"] == "attack" and out[0]["target"] in self.foe_structs:
            return self.siege(self.foe_structs[out[0]["target"]])
        return out

    def assault(self, lane) -> list:
        """Go for the next structure of `lane` at once, without waiting for minions."""
        s = self.open_struct()
        return self.siege(s) if s is not None else self.march(lane)

    def go(self, cell) -> list:
        """Get to a cell of our own side, by recall when that is clearly faster."""
        far = max(abs(self.pos[0] - cell[0]), abs(self.pos[1] - cell[1]))
        home = max(abs(self.spawn[0] - cell[0]), abs(self.spawn[1] - cell[1]))
        walk = far * 1000 // max(1, self.me["speed_mc"])
        via_base = self.rules["recall"]["channel_ticks"] + home * 1000 // self.me["speed_mc"]
        if (walk > via_base + 10 and not self.me["in_base"] and not self.near_foe(5)
                and self.tower_threat(self.pos) is None):
            return [{"kind": "recall"}]
        return [{"kind": "move", "path": [list(cell)]}]

    def plan(self):
        return self.team_plan()


class Racer(TeamBot):
    name = "racer"
    retreat_pct = 20

    def survive(self):
        core = next((s for s in self.foe_structs.values() if s["kind"] == "core"), None)
        if core is not None and core["vulnerable"] and d2(core["pos"], self.pos) <= 64:
            return None                               # never leave an open core
        return super().survive()

    def hero_target(self):
        return None

    def team_plan(self):
        s = self.open_struct()
        if s is not None and (s["kind"] == "core" or self.tanked(s) >= 1):
            return self.siege(s)
        return self.push(self.weakest_lane())


class Rusher(Racer):
    name = "rusher"
    lane = None         # fixed lane index, or None for the lane with the fewest towers

    def __init__(self, **params):
        super().__init__()
        for k, v in params.items():
            setattr(self, k, v)

    def survive(self):
        return None

    def team_plan(self):
        return self.assault(self.weakest_lane() if self.lane is None else self.lane)


class Keeper(TeamBot):
    name = "keeper"

    def threatened(self):
        """Own structure to defend now, or None. The open core first."""
        spots = sorted(self.own_structs, key=lambda s: (s["type"] != "core", s["id"]))
        for s in spots:
            if s["vulnerable"] and self.foes_near(s["pos"], 14 if s["type"] == "core" else 10):
                return s
        return None

    def team_plan(self):
        core = self.open_struct()
        if core is not None and core["kind"] == "core" and (
                self.lead >= 1 or core["hp"] * 3 < core["max_hp"]):
            return self.siege(core)
        spot = self.threatened()
        if spot is not None:
            e = self.prey(reach=12)
            if e is not None and d2(e["pos"], self.pos) <= 144:
                return self.fight(e)
            x = spot["pos"][0] + (-2 if self.west else 2)
            behind = self.spawn if spot["type"] == "core" else (x, spot["pos"][1])
            return self.go(behind)
        e = self.prey(edge=1)
        if e is not None:
            return self.fight(e)
        if self.lead >= 1:
            return self.assault(self.weakest_lane())
        mid = self.home_lane
        front = self.lanes[mid][len(self.lanes[mid]) // 2]
        if self.ahead(self.pos, front):               # farm on our half of the lane
            return [{"kind": "move", "path": [list(self.back_cell(mid))]}]
        return self.push(mid)


class Hunter(TeamBot):
    name = "hunter"

    def team_plan(self):
        core = self.open_struct()
        if core is not None and core["kind"] == "core" and (
                self.lead >= 0 or core["hp"] * 3 < core["max_hp"]):
            return self.siege(core)
        if self.base_open and self.foes_near(self.own_core["pos"], 12):
            e = self.prey(reach=14)
            return self.fight(e) if e is not None else self.go(self.spawn)
        e = self.prey()
        if e is not None:
            return self.fight(e)
        lane = self.weakest_lane()
        if self.lead >= 1:
            return self.assault(lane)
        xs = sorted(a["pos"][0] for a in self.team_up)
        spread = max(d2(a["pos"], self.pos) for a in self.team_up)
        leading = self.pos[0] == (xs[-1] if self.west else xs[0])
        if spread > 64 and leading and len(self.team_up) > 1:      # wait for the group
            return [{"kind": "hold"}]
        return self.push(lane)


class Punisher(TeamBot):
    name = "punisher"
    retreat_pct = 25
    edge = 0            # living heroes we want beyond theirs before starting a fight
    commit = True       # keep attacking a structure while not outnumbered there
    race = True         # compare core kill times before going home to defend

    def __init__(self, **params):
        super().__init__()
        self.retreat_pct = type(self).retreat_pct
        for k, v in params.items():
            setattr(self, k, v)

    def reset(self, static, unit_id) -> None:
        super().reset(static, unit_id)
        self.core_hp = {}

    def dps(self, kit) -> float:
        """Sustained single-target damage per tick of a kit."""
        return sum(e["amount"] / a["cooldown_ticks"] for a in self.kits[kit]["abilities"]
                   if a["target"] == "enemy" for e in a.get("effects", ()) if e["type"] == "damage")

    def survive(self):
        near = self.open_struct(8)
        if near is not None and near["kind"] == "core":
            return None
        return super().survive()

    def core_left(self, core_id, full) -> int:
        for u in self.obs["units_other"]:
            if u["id"] == core_id:
                self.core_hp[core_id] = u["hp"]
        return self.core_hp.get(core_id, full)

    def winning_race(self) -> bool:
        """Would our heroes near or on the way to the enemy core kill it first?"""
        foe_core = next(s for s in self.obs["structures"]
                        if s["team"] == self.foe and s["type"] == "core")
        full = self.kits[foe_core["kit"]]["hp"]
        if not foe_core["vulnerable"]:
            return False
        ours = [a for a in self.team_up if d2(a["pos"], foe_core["pos"]) <= 225]
        power = sum(self.dps(a["kit"]) * a["damage_pct"] / 100 for a in ours)
        if not power:
            return False
        walk = min(max(abs(a["pos"][0] - foe_core["pos"][0]), abs(a["pos"][1] - foe_core["pos"][1]))
                   * 1000 / a["speed_mc"] for a in ours)
        mine = walk + self.core_left(foe_core["id"], full) / power
        kits = [e["kit"] for e in self.foe_heroes if d2(e["pos"], self.own_core["pos"]) <= 196]
        theirs = sum(self.dps(k) for k in kits)
        return not theirs or mine < self.core_left(self.own_core["id"], full) / theirs

    def team_plan(self):
        s = self.open_struct()
        if s is not None and s["kind"] == "core" and (not self.race or self.lead >= 0
                                                      or self.winning_race()):
            return self.siege(s)
        if self.base_open and self.foes_near(self.own_core["pos"], 12) \
                and not (self.race and self.winning_race()):
            e = self.prey(reach=14)
            return self.fight(e) if e is not None else self.go(self.spawn)
        e = self.prey(edge=self.edge)
        if e is not None:
            return self.fight(e)
        if self.lead >= 1:
            return self.assault(self.weakest_lane())
        if s is not None and self.commit and len(self.allies_near(s["pos"], 10)) >= max(
                2, len(self.foes_near(s["pos"], 10))):
            return self.siege(s)
        xs = sorted(a["pos"][0] for a in self.team_up)
        spread = max(d2(a["pos"], self.pos) for a in self.team_up)
        if spread > 64 and len(self.team_up) > 1 and self.pos[0] == (xs[-1] if self.west
                                                                    else xs[0]):
            return [{"kind": "hold"}]
        return self.push(self.weakest_lane())


class Splitter(Punisher):
    """Matched defence: as many heroes as there are attackers go home (the quickest ones),
    everybody else keeps attacking, in the lane where fewer enemy heroes were last seen."""
    name = "splitter"
    edge = 0
    retreat_pct = 30
    defend = True       # False: never go home (ablation)
    fights = True       # False: never choose a hero fight (ablation)
    spare = 0           # defenders sent beyond the number of attackers
    scout = True        # choose the lane by where enemies were seen; else fewest towers
    memory = 80         # ticks a sighting counts for the lane choice

    def defenders(self) -> list:
        core = self.own_core["pos"]
        foes = self.foes_near(core, 12) if self.defend and self.base_open else []
        if not foes:
            return []

        def eta(a):
            walk = max(abs(a["pos"][0] - core[0]), abs(a["pos"][1] - core[1])) * 1000 \
                // a["speed_mc"]
            return min(walk, self.rules["recall"]["channel_ticks"] + 10), a["id"]
        return [a["id"] for a in sorted(self.team_up, key=eta)[:len(foes) + self.spare]]

    def hero_target(self):
        return super().hero_target() if self.fights else None

    def best_lane(self) -> int:
        towers = {}
        for s in self.foe_towers:
            towers[s["lane"]] = towers.get(s["lane"], 0) + 1
        mid = [sum(c[1] for c in ln) / len(ln) for ln in self.lanes]
        seen = [0] * len(self.lanes)
        if self.scout:
            for e in self.obs["enemies_remembered"]:
                if (e["last_seen_pos"] is not None and not e.get("known_dead")
                        and self.obs["tick"] - e["last_seen_tick"] <= self.memory):
                    seen[min(range(len(mid)), key=lambda i: abs(mid[i] - e["last_seen_pos"][1]))] += 1
            for e in self.foe_heroes:
                seen[min(range(len(mid)), key=lambda i: abs(mid[i] - e["pos"][1]))] += 1
        ids = self.lane_ids
        return min(range(len(self.lanes)), key=lambda i: (towers.get(ids[i], 0), seen[i], i))

    def team_plan(self):
        if self.uid in self.defenders():
            core = self.own_core["pos"]
            near = [e for e in self.foe_heroes if d2(e["pos"], core) <= 196]
            if near and d2(self.pos, core) <= 225:
                return self.fight(min(near, key=lambda e: (e["hp"], e["id"])))
            return self.go(self.spawn)
        s = self.open_struct()
        if s is not None and s["kind"] == "core":
            return self.siege(s)
        e = self.prey(edge=self.edge) if self.fights else None
        if e is not None:
            return self.fight(e)
        lane = self.best_lane()
        if self.lead >= 1 or (s is not None and len(self.allies_near(s["pos"], 10)) >= max(
                2, len(self.foes_near(s["pos"], 10)))):
            return self.assault(lane)
        return self.push(lane)


BASELINES = {c.name: c for c in (Racer, Rusher, Keeper, Hunter, Punisher, Splitter)}


def make_player(name: str) -> LaneBot:
    """A lane bot or a team baseline by name."""
    return players()[name]() if name in players() else make_bot(name)


def players() -> dict:
    """Every team baseline, including the wave and farming scripts built on this module."""
    from .farm_bots import FARM_BOTS
    from .strider_bot import STRIDER_BOTS
    from .wave_bots import WAVE_BOTS
    return {**BASELINES, **WAVE_BOTS, **FARM_BOTS, **STRIDER_BOTS}


def player_names() -> list:
    return sorted(set(STYLES) | set(players()))


class Noisy:
    """Keeps its previous orders in a seeded share of its decisions."""

    def __init__(self, bot, p, seed):
        self.bot, self.p, self.rng, self.label = bot, p, random.Random(seed), bot.label

    def reset(self, static, unit_id):
        self.bot.reset(static, unit_id)

    def act(self, obs):
        action = self.bot.act(obs)
        return None if self.rng.random() < self.p else action

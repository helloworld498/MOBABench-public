"""Match mode: the clocked macro layer on top of the tactical engine.

Active only when the scenario has a `match` block and the ruleset has
`rules.match`. Everything here runs on the simulation tick: waves, neutral
respawns, income, respawn timers, recall channels, base healing. Minions,
towers and neutral guards are ordinary units whose orders are written by one
public rule (see `match_ai.py`) and executed by the same executor as hero
orders. Nothing in this file looks at wall-clock time or at a kit id.
"""
from __future__ import annotations

from bisect import insort

from . import match_ai, shop
from .combat import Combat
from .kits import Kits
from .match_bounty import BountyMixin
from .mechanics import Mechanics
from .neutrals import Neutrals
from .wilds import Wilds
from .grid import in_range
from .orders import set_hold
from .ruleset import STRUCTURES, effective_stats
from .state import Unit
from .structures import Defences

NEUTRAL = "neutral"


class MatchState(BountyMixin):
    def __init__(self, sim):
        cfg = sim.rules.get("match")
        if not isinstance(cfg, dict):
            raise ValueError("a match scenario needs a ruleset with rules.match")
        spec = sim.scenario["match"]
        grid = sim.grid
        self.cfg = cfg
        self.mech = Mechanics(cfg.get("mechanics"))
        items = sim.rules.get("items") or {}
        self.shop = self.mech.on.get("shop")
        self.items = shop.load(items["items"]) if self.shop else {
            it["id"]: it for it in items.get("items", [])}
        self.max_slots = self.shop["max_slots"] if self.shop else int(items.get("max_slots", 3))
        self.combat = Combat(self.mech.on, self.items) if any(
            self.mech.on.get(k) for k in ("resistances", "mana", "shop")) else None
        self.hk = Kits(self.mech.on["hero_kits"]) if "hero_kits" in self.mech.on else None
        self.lanes = []
        for ln in spec.get("lanes", []):
            path = [(int(c[0]), int(c[1])) for c in ln["path"]]
            if len(path) < 2 or not all(
                    grid.walkable(c) and grid.connected(path[0], c) for c in path):
                raise ValueError("lane %r: waypoints must be connected floor cells" % ln["id"])
            self.lanes.append({"id": ln["id"], "path": path})
        # lane waypoints in marching order for each team (teams[0] marches west -> east)
        self.march = {sim.teams[0]: [ln["path"] for ln in self.lanes],
                      sim.teams[1]: [ln["path"][::-1] for ln in self.lanes]}
        self.bases = {}
        for t in sim.teams:
            x0, y0, x1, y1 = spec["bases"][t]["rect"]
            self.bases[t] = frozenset(
                (x, y) for x in range(x0, x1 + 1) for y in range(y0, y1 + 1)
                if grid.walkable((x, y)))
        # Frequent far-away movement goals get an exact distance field (see Grid._field).
        for ln in self.lanes:
            grid.landmarks.update(ln["path"])
        for s in sim.scenario["units"]:
            if "spawn" in s:
                grid.landmarks.add((int(s["spawn"][0]), int(s["spawn"][1])))
        self.guards = {k: [list(g) for g in v] for k, v in (spec.get("guards") or {}).items()}
        self.sites = []
        for c in spec.get("camps", []):
            boss = bool(c.get("boss"))
            self.sites.append({"id": c["id"], "pos": (int(c["pos"][0]), int(c["pos"][1])),
                               "kit": c["kit"], "boss": boss, "unit": None, "n": 0,
                               "next": cfg["boss"]["first_spawn_tick"] if boss else 0,
                               **({"type": c["type"]} if "type" in c else {}),
                               **({"camp": c["camp"]} if "camp" in c else {}),
                               **({"patrol": [tuple(p) for p in c["patrol"]]} if "patrol" in c else {})})
        self.pending = []                  # minions waiting to spawn: [tick, team, lane, kit]
        self.next_wave = cfg["waves"]["first_tick"]
        self.wave = 0
        self.counter = {t: 0 for t in sim.teams}
        self.next_ward = 1
        self.buff = {t: 0 for t in sim.teams}
        self.stats = {t: {"kills": 0, "deaths": 0, "towers": 0, "minions": 0, "camps": 0,
                          "wardens": 0, "gold_earned": 0} for t in sim.teams}
        self.neutrals = Neutrals(self, sim) if any("type" in s for s in self.sites) else None
        if self.neutrals is not None:
            self.neutrals.asc.hk = self.hk
        self.wilds = Wilds(self, sim) if cfg.get("wilds") else None
        self.striders = dict(sim.scenario["match"].get("striders") or {})      # team -> its one hero with the role
        if self.cfg.get("after_cast", "resume_attack") != "resume_attack":
            raise ValueError("match.after_cast can only be resume_attack")
        self.resume = "after_cast" in self.cfg           # a hero goes back to the attack order a cast interrupted
        self.lane_of = dict(sim.scenario["match"].get("lane_of") or {})        # hero -> the lane it is assigned to
        self.corpses = []                  # [purge tick, unit id]
        self.calls = []                    # (hero, allied hero it hit) on this tick, for tower_aggression
        self.dying = {}                    # id -> level of units dying on the current tick
        self.log = {"assignments": {}, "track": {}}
        sim.visible[NEUTRAL] = set()
        sim.memory[NEUTRAL] = {}
        sim.known_dead[NEUTRAL] = set()
        sim.known_casts[NEUTRAL] = {}
        self.cores = {}
        self.struct_ids = [uid for uid in sim.order_ids
                           if sim.units[uid].kind in STRUCTURES]
        self.kits = {uid: sim.kits[sim.units[uid].kit] for uid in self.struct_ids}      # of the structures
        specs = {s["id"]: s for s in sim.scenario["units"]}
        lv = cfg["levels"]
        for uid in sim.order_ids:
            u = sim.units[uid]
            s = specs[uid]
            if u.kind == "hero":
                u.m = {"level": 1, "xp": 0, "gold": int(s.get("gold", cfg["economy"]["start_gold"])),
                       "items": [], "wards": cfg["wards"]["start_charges"],
                       "ward_max": cfg["wards"]["max_charges"],
                       "grow_hp": lv["max_hp_pct_per_level"],
                       "grow_dmg": lv["damage_pct_per_level"], "buff": [0, 0],
                       "respawn": None, "spawn": tuple(s.get("spawn", s["pos"])),
                       "hit_hero": -1000, "hurt": -1000, "hurt_by": {}, "died": None,
                       "kills": 0, "deaths": 0, "assists": 0}
                if self.combat is not None:
                    self.combat.setup(sim, u)
                if self.hk is not None:
                    self.hk.setup(sim, u)
                if u.assignment is not None:
                    self.log["assignments"][uid] = {
                        "cell": list(u.assignment), "reached_tick": None, "left_tick": None,
                        "left_pos": None, "went": None}
            else:
                u.m = {"lane": s.get("lane"), "died": None}
                if "tier" in s:
                    u.m["tier"] = s["tier"]
                if u.kind == "core":
                    self.cores[u.team] = u
        if set(self.cores) != set(sim.teams):
            raise ValueError("a match needs exactly one core per team")
        self.defences = Defences(self, sim)

    # ------------------------------------------------------------- queries
    def other(self, sim, team):
        return sim.teams[1 - sim.teams.index(team)]

    def core_alive(self, sim, team) -> bool:
        return self.cores[team].alive

    def vulnerable(self, sim, unit) -> bool:
        """A guarded structure can be damaged once any one of its guard groups is
        entirely destroyed. Everything else is always vulnerable."""
        groups = self.guards.get(unit.id)
        if not groups:
            return True
        units = sim.units
        return any(all(not units[g].alive for g in grp) for grp in groups)

    def in_base(self, unit) -> bool:
        return unit.pos in self.bases[unit.team]

    def canonical(self) -> dict:
        return {"pending": self.pending, "next_wave": self.next_wave, "wave": self.wave,
                "counter": self.counter, "next_ward": self.next_ward, "buff": self.buff,
                "sites": [[s["id"], s["next"], s["unit"], s["n"]] for s in self.sites],
                "stats": self.stats, "corpses": self.corpses, **({"calls": [list(c) for c in self.calls]} if self.calls else {}),
                **({} if self.neutrals is None else {"neutrals": self.neutrals.canonical()}),
                **({} if self.hk is None else {"hero_kits": self.hk.canonical()}),
                **({} if self.wilds is None else {"wilds": self.wilds.canonical()}),
                **self.defences.canonical()}

    def report(self, sim) -> dict:
        """Evaluator-side summary. Never shown to a controller."""
        heroes = {}
        for uid in sim.hero_ids:
            m = sim.units[uid].m
            heroes[uid] = {k: (list(m[k]) if k == "items" else m[k])
                           for k in ("level", "xp", "gold", "items", "kills", "deaths", "assists")}
        return {"stats": {t: dict(v) for t, v in self.stats.items()}, "heroes": heroes,
                "assignments": {k: dict(v) for k, v in self.log["assignments"].items()},
                "track": {k: list(v) for k, v in self.log["track"].items()},
                "structures": {uid: sim.units[uid].alive for uid in self.struct_ids}}

    # --------------------------------------------------------- order support
    def normalize(self, sim, unit, raw):
        kind = raw["kind"]
        if kind == "recall":
            return {"kind": "recall"}, None
        if self.shop and kind in shop.ORDERS:
            return shop.normalize(self, raw)
        if kind == "buy":
            item = raw.get("item")
            if not isinstance(item, str):
                return None, "bad_syntax"
            if item not in self.items:
                return None, "unknown_item"
            return {"kind": "buy", "item": item}, None
        t = raw.get("target")
        if not (isinstance(t, list) and len(t) == 2
                and all(isinstance(n, int) and not isinstance(n, bool) for n in t)):
            return None, "bad_syntax"
        if not sim.grid.inside(t):
            return None, "out_of_bounds"
        return {"kind": "ward", "target": [t[0], t[1]]}, None

    def check(self, sim, unit, order):
        kind = order["kind"]
        m = unit.m
        if kind == "recall":
            return "already_in_base" if self.in_base(unit) else None
        if self.shop and kind in shop.ORDERS:
            return shop.check(sim, self, unit, order)
        if kind == "buy":
            if not self.in_base(unit):
                return "not_in_base"
            if len(m["items"]) >= self.max_slots:
                return "no_free_slot"
            if m["gold"] < self.items[order["item"]]["cost"]:
                return "not_enough_gold"
            return None
        cell = (order["target"][0], order["target"][1])
        if m["wards"] < 1:
            return "no_ward_charges"
        if not sim.grid.walkable(cell):
            return "blocked_cell"
        if not in_range(unit.pos, cell, int(self.cfg["wards"]["place_range"] * 2)):
            return "out_of_range"
        if not sim.grid.los(unit.pos, cell):
            return "no_line_of_sight"
        return None

    def apply_instant(self, sim, unit, order) -> None:
        m = unit.m
        if order["kind"] == "level":
            self.hk.level(sim, unit, order["ability"])
            return
        if self.shop and order["kind"] in shop.ORDERS:
            shop.apply(sim, self, unit, order)
            return
        if order["kind"] == "buy":
            item = self.items[order["item"]]
            kit = sim.kits[unit.kit]
            before = effective_stats(unit, kit, sim.tick)["max_hp"]
            m["gold"] -= item["cost"]
            m["items"].append(item["id"])
            unit.mods.extend(dict(mod) for mod in item.get("mods", []))
            unit.hp += max(0, effective_stats(unit, kit, sim.tick)["max_hp"] - before)
            sim.emit("buy", (unit.team,), unit=unit.id, item=item["id"], gold=m["gold"])
            return
        w = self.cfg["wards"]
        m["wards"] -= 1
        ward = {"id": "mw%d" % self.next_ward, "team": unit.team,
                "pos": (order["target"][0], order["target"][1]), "sight": w["sight"],
                "sight2": int(w["sight"] * 2), "expire": sim.tick + w["ticks"]}
        self.next_ward += 1
        sim.wards.append(ward)
        sim.emit("ward_placed", (unit.team,), unit=unit.id, ward=ward["id"],
                 pos=list(ward["pos"]), ticks=w["ticks"])

    # ------------------------------------------------------------ tick phases
    def pre_tick(self, sim) -> None:
        tick = sim.tick
        cfg = self.cfg
        units = sim.units
        eco = cfg["economy"]
        occ = None
        if tick and tick % eco["passive_interval_ticks"] == 0:
            for uid in sim.hero_ids:
                units[uid].m["gold"] += eco["passive_gold"]
                self.stats[units[uid].team]["gold_earned"] += eco["passive_gold"]
        self.defences.restore(self, sim)
        heal = cfg["base"]["heal_pct_per_tick"]
        calm = tick - cfg["base"]["combat_ticks"]
        for uid in sim.hero_ids:
            h = units[uid]
            m = h.m
            if not h.alive:
                if m["respawn"] is not None and m["respawn"] <= tick:
                    occ = occ or self._occ(sim)
                    self._respawn(sim, h, occ)
                continue
            o = h.order
            if o is not None and o["kind"] == "recall":
                if h.stun_until > tick:
                    self._stop_recall(sim, h, "stun")
                elif o["done"] <= tick:
                    occ = occ or self._occ(sim)
                    cell = self._free_cell(sim, h, occ)
                    if cell is not None:
                        sim.emit("recall", sim.seers(h), unit=uid, to=list(cell),
                                 **{"from": list(h.pos)})
                        occ.discard(h.pos)
                        occ.add(cell)
                        h.pos = cell
                        h.budget = 0
                        set_hold(h)
            if h.pos in self.bases[h.team]:
                st = effective_stats(h, sim.kits[h.kit], tick)
                if h.hp < st["max_hp"] and m["hurt"] <= calm:
                    h.hp = min(st["max_hp"], h.hp + st["max_hp"] * heal // 100)
                if m["wards"] < st["ward_max"]:
                    m["wards"] = st["ward_max"]
            if self.combat is not None:
                self.combat.tick_hero(sim, h, h.pos in self.bases[h.team])
        w = cfg["waves"]
        if tick == self.next_wave:
            self.wave += 1
            self.next_wave += w["interval_ticks"]
            for li in range(len(self.lanes)):
                for t in sim.teams:
                    for k, kit in enumerate(self.mech.composition(tick, w)
                                            + ([] if self.neutrals is None else self.neutrals.reinforcement(t, self.wave))
                                            + self.defences.reinforcement(self, sim, t, li)):
                        self.pending.append([tick + k * w["stagger_ticks"], t, li, kit])
            sim.emit("wave", sim.teams, wave=self.wave, next_wave_tick=self.next_wave)
        if self.pending and any(p[0] <= tick for p in self.pending):
            occ = occ or self._occ(sim)
            self._spawn_minions(sim, occ)
        if self.neutrals is not None:
            self.neutrals.tick(sim, self, lambda: occ or self._occ(sim))
        if self.wilds is not None:
            self.wilds.tick(sim, self, lambda: self._occ(sim))
        for i, s in enumerate(self.sites):
            if "type" in s or "camp" in s:
                continue
            if s["unit"] is None and s["next"] is not None and s["next"] <= tick:
                occ = occ or self._occ(sim)
                if s["pos"] in occ:
                    continue
                s["n"] += 1
                s["unit"] = "%s.%d" % (s["id"], s["n"])
                s["next"] = None
                self._add_unit(sim, s["unit"], NEUTRAL, s["kit"], "neutral", s["pos"],
                               {"home": s["pos"], "site": i, "aggro": None, "died": None,
                                "tally": [-1, {}]})
                occ.add(s["pos"])
                if s["boss"]:
                    sim.emit("objective_spawned", sim.teams, objective=s["id"],
                             unit=s["unit"], pos=list(s["pos"]))
        match_ai.drive(sim, self)

    def post_tick(self, sim) -> None:
        tick = sim.tick
        units = sim.units
        while self.corpses and self.corpses[0][0] <= tick:
            _, uid = self.corpses.pop(0)
            sim.order_ids.remove(uid)
            for t in sim.teams:
                sim.memory[t].pop(uid, None)
                if units[uid].kind in ("minion", "neutral"):
                    sim.known_dead[t].discard(uid)
        if self.wilds is not None:
            self.wilds.look(sim)
        now = tick + 1
        for uid, rec in self.log["assignments"].items():
            if rec["went"] is not None:
                continue
            u = units[uid]
            a = rec["cell"]
            far = max(abs(u.pos[0] - a[0]), abs(u.pos[1] - a[1]))
            if rec["reached_tick"] is None:
                if u.alive and far <= 1:
                    rec["reached_tick"] = now
            elif rec["left_tick"] is None:
                if not u.alive or far > 3:
                    rec["left_tick"] = now
                    rec["left_pos"] = list(u.pos)
            elif now >= rec["left_tick"] + 50:
                rec["went"] = list(u.pos)
        if now % 50 == 0:
            for uid in sim.hero_ids:
                u = units[uid]
                self.log["track"].setdefault(uid, []).append(
                    [now, u.pos[0], u.pos[1], 1 if u.alive else 0])

    def sightings(self, sim, team, seen, before, sources, initial) -> None:
        """`sighted` / `lost_sight` for heroes only (private to the sighting team)."""
        if initial or seen == before:
            return
        units = sim.units
        grid = sim.grid
        for uid in sorted(seen - before):
            u = units[uid]
            if u.kind != "hero":
                continue
            by = "reveal"
            for sid, _, _, _, sees in sources:
                if sees & grid.bit(u.pos):
                    by = sid
                    break
            sim.emit("sighted", (team,), team=team, unit=uid, by=by)
        for uid in sorted(before - seen):
            if units[uid].alive and units[uid].kind == "hero":
                sim.emit("lost_sight", (team,), team=team, unit=uid)

    # ---------------------------------------------------------------- spawns
    def _occ(self, sim) -> set:
        return {sim.units[i].pos for i in sim.order_ids if sim.units[i].alive}

    def _add_unit(self, sim, uid, team, kit, kind, pos, m, mods=()):
        u = Unit({"id": uid, "team": team, "kit": kit, "kind": kind, "pos": list(pos), "mods": mods},
                 sim.kits[kit], sim.teams.index(team) if team in sim.teams else 0)
        u.m = m
        sim.units[uid] = u
        insort(sim.order_ids, uid)
        return u

    def _nearest_free(self, sim, cells, anchor, side, occ):
        best = None
        for c in cells:
            if c in occ or not sim.grid.walkable(c):
                continue
            dx, dy = c[0] - anchor[0], c[1] - anchor[1]
            key = (dx * dx + dy * dy, c[1], c[0] if side == 0 else -c[0])
            if best is None or key < best[0]:
                best = (key, c)
        return None if best is None else best[1]

    def _free_cell(self, sim, hero, occ):
        """The hero's own spawn cell, else the nearest free cell of its base."""
        spawn = hero.m["spawn"]
        if spawn not in occ:
            return spawn
        return self._nearest_free(sim, self.bases[hero.team], spawn, hero.side, occ)

    def _respawn(self, sim, h, occ) -> None:
        cell = self._free_cell(sim, h, occ)
        if cell is None:
            return
        occ.add(cell)
        m = h.m
        h.pos = cell
        h.alive = True
        h.hp = effective_stats(h, sim.kits[h.kit], sim.tick)["max_hp"]
        h.shield = h.stun_until = h.slow_pct = h.slow_until = h.parry_until = 0
        h.budget = 0
        h.lock_until = 0
        h.windup = None
        set_hold(h)
        if self.combat is not None:
            self.combat.respawned(sim, h)
        if self.neutrals is not None:
            self.neutrals.asc.reborn(sim, h)
        m["respawn"] = None
        m["died"] = None
        for known in sim.known_dead.values():
            known.discard(h.id)
        sim.emit("respawn", sim.teams, unit=h.id, pos=list(cell))

    def _spawn_minions(self, sim, occ) -> None:
        tick = sim.tick
        keep = []
        for p in self.pending:
            when, team, li, kit = p
            if when > tick:
                keep.append(p)
                continue
            path = self.march[team][li]
            side = sim.teams.index(team)
            cell = path[0]
            if cell in occ:
                x, y = cell
                ring = [(x + dx, y + dy) for dx in (-1, 0, 1) for dy in (-1, 0, 1) if dx or dy]
                cell = self._nearest_free(sim, ring, path[1], side, occ)
                if cell is None:
                    keep.append(p)
                    continue
            self.counter[team] += 1
            uid = "%sm%04d" % (team[0], self.counter[team])
            extra, mods = self.mech.minion(tick, kit, self.cfg["economy"])
            if self.neutrals is not None:
                mods = self.neutrals.minion_mods(team, sim.kits[kit], mods)
            self._add_unit(sim, uid, team, kit, "minion", cell,
                           {"lane": li, "wp": 1, "died": None, **extra}, mods)
            occ.add(cell)
        self.pending = keep

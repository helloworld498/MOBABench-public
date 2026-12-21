"""Shared helpers for the engine tests. Fixture kits here are test-only and are
deliberately separate from the live kits in config/kits.json."""
from __future__ import annotations

import copy
import json
from pathlib import Path

from mobabench.sim import Sim, make_ruleset

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "contract"


def load_fixture(name: str):
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


def open_map(w: int = 16, h: int = 12, walls=()) -> list:
    rows = [["#"] * w] + [["#"] + ["."] * (w - 2) + ["#"] for _ in range(h - 2)] + [["#"] * w]
    for (x, y) in walls:
        rows[y][x] = "#"
    return ["".join(r) for r in rows]


def attack(dmg=100, rng=1.5, windup=0, cd=10, **kw):
    return {"id": "attack", "basic": True, "target": "enemy", "range": rng,
            "windup_ticks": windup, "lock_ticks": 0, "cooldown_ticks": cd, "needs_los": True,
            "effects": [{"type": "damage", "amount": dmg}], **kw}


def kit(kid, hp=1000, speed=250, sight=8, abilities=()):
    return {"id": kid, "name": kid, "role": "test", "shape": "square", "hp": hp,
            "speed_mc": speed, "sight": sight, "abilities": list(abilities)}


TEST_KITS = [
    kit("grunt", abilities=[attack(100)]),
    kit("glass", hp=100, abilities=[attack(100)]),
    kit("slowpoke", speed=200, abilities=[attack(70, windup=3)]),
    kit("archer", hp=700, abilities=[attack(85, rng=6, windup=2, cd=8)]),
    kit("scout", sight=3, abilities=[attack(50)]),
    kit("stunner", abilities=[
        attack(50),
        {"id": "zap", "target": "enemy", "range": 4, "windup_ticks": 0, "lock_ticks": 0,
         "cooldown_ticks": 40, "needs_los": True, "effects": [{"type": "stun", "ticks": 12}]}]),
    kit("jumper", speed=350, abilities=[
        attack(150),
        {"id": "leap", "target": "ground", "range": 4, "range_mode": "clamp",
         "windup_ticks": 0, "lock_ticks": 0, "cooldown_ticks": 60, "needs_los": False,
         "effects": [{"type": "dash"}]}]),
    kit("priest", abilities=[
        attack(40, rng=4),
        {"id": "heal", "target": "ally", "range": 5, "windup_ticks": 0, "lock_ticks": 0,
         "cooldown_ticks": 60, "needs_los": True, "effects": [{"type": "heal", "amount": 220}]},
        {"id": "ward_ally", "target": "ally", "range": 5, "windup_ticks": 0, "lock_ticks": 0,
         "cooldown_ticks": 100, "needs_los": True,
         "effects": [{"type": "cleanse"}, {"type": "shield", "amount": 180, "ticks": 25}]}]),
    kit("mage", abilities=[
        attack(50, rng=5),
        {"id": "bomb", "target": "ground", "range": 6, "windup_ticks": 0, "lock_ticks": 0,
         "cooldown_ticks": 70, "needs_los": False,
         "effects": [{"type": "field", "radius": 1.5, "delay_ticks": 12, "damage": 260}]},
        {"id": "mud", "target": "ground", "range": 6, "windup_ticks": 0, "lock_ticks": 0,
         "cooldown_ticks": 90, "needs_los": False,
         "effects": [{"type": "field", "radius": 2, "delay_ticks": 0, "ticks": 30,
                      "slow_pct": 50}]},
        {"id": "warp", "target": "ground", "range": 6, "windup_ticks": 0, "lock_ticks": 0,
         "cooldown_ticks": 90, "needs_los": False, "effects": [{"type": "teleport"}]}]),
    kit("fencer", abilities=[
        attack(110, windup=2, cd=8),
        {"id": "riposte", "target": "self", "range": 0, "windup_ticks": 0, "lock_ticks": 0,
         "cooldown_ticks": 90, "needs_los": False,
         "effects": [{"type": "parry", "ticks": 8, "stun_ticks": 6}]}]),
]

TEST_RULESET = make_ruleset({}, TEST_KITS)


def unit(uid, team, kit_id, pos, **kw):
    return {"id": uid, "team": team, "kit": kit_id, "pos": list(pos), **kw}


def scenario(units, rows=None, interval=1, max_ticks=200, win=None, **kw):
    rows = rows or open_map()
    sc = {
        "id": "internal-test-scenario", "public_id": "T-0001", "family": "test",
        "map": {"w": len(rows[0]), "h": len(rows), "rows": rows,
                "legend": {"#": "wall", ".": "floor"}},
        "decision_interval_ticks": interval, "max_ticks": max_ticks,
        "units": units, "structures": [], "objectives": [],
        "win": win or {"type": "eliminate"},
        "objective_text": "test",
        "meta": {"pair": "p-secret", "variant": "B", "seed": 1234},
    }
    sc.update(kw)
    return sc


def make_sim(units, ruleset=None, **kw) -> Sim:
    return Sim(scenario(units, **kw), ruleset or TEST_RULESET)


def order(kind, at=0, **kw):
    return {"at": at, "kind": kind, **kw}


def give(sim, uid, *orders, message=None):
    action = {"orders": list(orders)}
    if message is not None:
        action["message"] = message
    return sim.submit(uid, action)


def run(sim, ticks):
    for _ in range(ticks):
        sim.step_tick()


def events(sim, etype=None, **match):
    out = []
    for ev, _, _ in sim.events:
        if etype is not None and ev["type"] != etype:
            continue
        if all(ev.get(k) == v for k, v in match.items()):
            out.append(ev)
    return out


def check_invariants(sim):
    """No stacking, nobody inside terrain, no living unit at or below 0 hp."""
    cells = {}
    for u in sim.units.values():
        if not u.alive:
            assert u.hp == 0
            continue
        assert u.hp > 0, "%s alive with hp %d" % (u.id, u.hp)
        assert sim.grid.walkable(u.pos), "%s inside terrain at %r" % (u.id, u.pos)
        assert u.pos not in cells, "%s and %s share %r" % (u.id, cells.get(u.pos), u.pos)
        cells[u.pos] = u.id


class Script:
    """Controller that plays a fixed {tick: action} table."""

    def __init__(self, table=None, label="script"):
        self.table = table or {}
        self.label = label
        self.seen = []

    def reset(self, static, unit_id):
        self.unit_id = unit_id
        self.static = static

    def act(self, obs):
        self.seen.append(obs)
        return copy.deepcopy(self.table.get(obs["tick"], {"orders": []}))


def walk_json(obj, path="$"):
    """Yield (path, key, value) for every key and every scalar in a JSON tree."""
    if isinstance(obj, dict):
        for k, v in obj.items():
            yield path, k, v
            yield from walk_json(v, "%s.%s" % (path, k))
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            yield from walk_json(v, "%s[%d]" % (path, i))
    else:
        yield path, None, obj


class KitUser:
    """Generic scripted player driven only by its observation and public kit data:
    uses the first ready ability on the nearest visible enemy, then attacks it;
    with nobody in sight it walks to an objective cell."""

    label = "kit_user"

    def reset(self, static, unit_id):
        team = static["your_team"]
        roster = static["rosters"][team]
        self.unit_id = unit_id
        self.index = [r["id"] for r in roster].index(unit_id)
        kit_id = next(r["kit"] for r in roster if r["id"] == unit_id)
        self.abilities = [a for a in static["kits"][kit_id]["abilities"] if not a.get("basic")]

    def act(self, obs):
        me = obs["you"]
        x, y = me["pos"]
        enemies = sorted((e for e in obs["enemies_visible"] if e["alive"]),
                         key=lambda e: ((e["pos"][0] - x) ** 2 + (e["pos"][1] - y) ** 2, e["id"]))
        if not enemies:
            if obs["objectives"] and me["order"]["kind"] == "hold":
                cells = obs["objectives"][0]["cells"]
                return {"orders": [order("move", path=[cells[(self.index * 4) % len(cells)]])]}
            return {"orders": []}
        tgt = enemies[0]
        orders = []
        for ab in self.abilities:
            if not obs["available"].get(ab["id"]):
                continue
            kind = ab["target"]
            if kind == "enemy":
                orders.append(order("cast", ability=ab["id"], target=tgt["id"]))
            elif kind == "ground":
                orders.append(order("cast", ability=ab["id"], target=tgt["pos"]))
            elif kind == "ally":
                orders.append(order("cast", ability=ab["id"], target=self.unit_id))
            else:
                orders.append(order("cast", ability=ab["id"]))
            break
        orders.append(order("attack", at=len(orders), target=tgt["id"]))
        return {"orders": orders, "message": "on %s" % tgt["id"]}


class RandomController:
    """Seeded fuzz: legal and illegal orders alike. Used only to shake the engine."""

    label = "random"

    def __init__(self, seed):
        self.seed = seed

    def reset(self, static, unit_id):
        import random
        self.rng = random.Random("%s/%s" % (self.seed, unit_id))
        self.unit_id = unit_id
        team = static["your_team"]
        self.w, self.h = static["map"]["w"], static["map"]["h"]
        self.enemies = [r["id"] for t, rs in static["rosters"].items() if t != team for r in rs]
        self.allies = [r["id"] for r in static["rosters"][team]]
        kit_id = next(r["kit"] for r in static["rosters"][team] if r["id"] == unit_id)
        self.abilities = static["kits"][kit_id]["abilities"]

    def _cell(self):
        return [self.rng.randrange(-1, self.w + 1), self.rng.randrange(-1, self.h + 1)]

    def _one(self, at):
        r = self.rng
        roll = r.random()
        if roll < 0.30:
            return order("move", at=at, path=[self._cell() for _ in range(r.randrange(1, 4))])
        if roll < 0.55:
            return order("attack", at=at, target=r.choice(self.enemies))
        if roll < 0.85 and self.abilities:
            ab = r.choice(self.abilities)
            target = r.choice([r.choice(self.enemies), r.choice(self.allies), self._cell(), None])
            o = order("cast", at=at, ability=ab["id"])
            if target is not None:
                o["target"] = target
            return o
        if roll < 0.95:
            return order("hold", at=at)
        return r.choice([{"at": at, "kind": "dance"}, "attack!", {"kind": "move", "path": "x"}])

    def act(self, obs):
        r = self.rng
        if r.random() < 0.35:
            return {"orders": []}
        ats = sorted(r.sample(range(10), r.randrange(1, 5)))
        action = {"orders": [self._one(at) for at in ats]}
        if r.random() < 0.2:
            action["message"] = "m" * r.randrange(0, 200)
        return action

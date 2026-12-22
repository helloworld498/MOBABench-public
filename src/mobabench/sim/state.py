"""Entities and scenario loading. Full state lives only here and in the Sim."""
from __future__ import annotations

from .grid import get_grid
from .ruleset import STRUCTURES, canonical_json, content_hash, effective_stats


class Unit:
    """A controllable entity. `kind` is "hero" now; minions, neutrals later."""

    __slots__ = (
        "id", "team", "kit", "kind", "pos", "hp", "alive", "shield", "shield_until",
        "stun_until", "slow_pct", "slow_until", "parry_until", "parry_stun",
        "budget", "ready", "lock_until", "windup", "order", "orig", "route",
        "route_goal", "blocked", "acted", "last_action", "mods", "assignment",
        "goal", "side", "m", "vis",
    )

    def __init__(self, spec: dict, kit: dict, side: int):
        self.id = spec["id"]
        self.team = spec["team"]
        self.kit = spec["kit"]
        self.kind = spec.get("kind", "hero")
        self.pos = (int(spec["pos"][0]), int(spec["pos"][1]))
        self.mods = [dict(m) for m in spec.get("mods", [])]
        self.m = None             # match-mode state (level, gold, lane, ...) or None
        self.vis = None           # cache: [len(mods), sight2, cell, vision mask]
        self.shield = 0
        self.shield_until = 0
        self.stun_until = 0
        self.slow_pct = 0
        self.slow_until = 0
        self.parry_until = 0
        self.parry_stun = 0
        max_hp = effective_stats(self, kit, 0)["max_hp"]
        hp = spec.get("hp")
        self.hp = max_hp if hp is None else max(0, min(int(hp), max_hp))
        self.alive = self.hp > 0
        self.budget = 0
        self.ready = {aid: 0 for aid in kit["ability_order"]}
        for aid, left in (spec.get("cooldowns") or {}).items():
            if aid not in self.ready:
                raise ValueError("unit %r: cooldown for unknown ability %r" % (self.id, aid))
            self.ready[aid] = max(0, int(left))
        self.lock_until = 0
        self.windup = None        # {"ability", "target", "start", "done"}
        self.order = None         # internal order dict or None (= hold)
        self.orig = None          # public normalized order as accepted, or None
        self.route = None         # remaining cells toward route_goal
        self.route_goal = None
        self.blocked = 0
        self.acted = -1           # tick of the last ability start or resolution
        self.last_action = None   # {"ability", "target", "tick"}
        a = spec.get("assignment")
        self.assignment = None if a is None else (int(a[0]), int(a[1]))
        self.goal = None          # transient: movement goal for the current tick
        self.side = side          # 0 = base on the low-x side, 1 = high-x side

    def canonical(self) -> dict:
        out = {
            "id": self.id, "team": self.team, "kit": self.kit, "kind": self.kind,
            "pos": list(self.pos), "hp": self.hp, "alive": self.alive,
            "shield": [self.shield, self.shield_until],
            "stun": self.stun_until, "slow": [self.slow_pct, self.slow_until],
            "parry": [self.parry_until, self.parry_stun],
            "budget": self.budget, "ready": self.ready, "lock": self.lock_until,
            "windup": _plain(self.windup), "order": _plain(self.order),
            "orig": self.orig,
            "route": None if self.route is None else [list(c) for c in self.route],
            "route_goal": None if self.route_goal is None else list(self.route_goal),
            "blocked": self.blocked, "acted": self.acted, "mods": self.mods,
        }
        if self.m is not None:
            out["m"] = self.m
        return out


SOLID_KINDS = STRUCTURES


def _plain(obj):
    """Tuples -> lists, recursively, for canonical JSON."""
    if isinstance(obj, dict):
        return {k: _plain(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_plain(v) for v in obj]
    if isinstance(obj, (set, frozenset)):
        return sorted(_plain(v) for v in obj)
    return obj


def _cell(v, what):
    if not (isinstance(v, (list, tuple)) and len(v) == 2
            and all(isinstance(n, int) and not isinstance(n, bool) for n in v)):
        raise ValueError("%s: expected [x, y], got %r" % (what, v))
    return (v[0], v[1])


def _message_senders(sim, spec):
    """Heroes whose messages are delivered; None (no such setting) means all of them."""
    if spec is None:
        return None
    if not isinstance(spec, dict) or set(spec) != set(sim.teams):
        raise ValueError("message_senders must list the senders of each team")
    for team, ids in spec.items():
        if not isinstance(ids, list) or any(
                uid not in sim.hero_ids or sim.units[uid].team != team for uid in ids):
            raise ValueError("message_senders: %r may only list heroes of that team" % team)
    return {team: sorted(set(ids)) for team, ids in spec.items()}


def build_state(sim) -> None:
    """Populate `sim` from `sim.scenario`. Raises ValueError on an illegal scenario."""
    sc = sim.scenario
    rules = sim.rules
    sim.teams = tuple(rules["teams"])
    if len(sim.teams) != 2:
        raise ValueError("exactly two teams are supported")
    sim.interval = int(sc.get("decision_interval_ticks", rules["ticks_per_second"]))
    sim.max_ticks = int(sc["max_ticks"])
    if sim.interval < 1 or sim.max_ticks < 1:
        raise ValueError("decision_interval_ticks and max_ticks must be positive")
    rows = sc["map"]["rows"]

    sim.structures = []
    solid = []
    for s in sc.get("structures", []):
        pos = _cell(s["pos"], "structure %r pos" % s.get("id"))
        if s["team"] not in sim.teams:
            raise ValueError("structure %r: unknown team" % s["id"])
        sight = s.get("sight", 0)
        sim.structures.append({
            "id": s["id"], "type": s.get("type", "structure"), "team": s["team"],
            "pos": pos, "sight": sight, "sight2": int(round(float(sight) * 2)),
            "kind": "structure"})
        solid.append(pos)
    for spec in sc["units"]:      # match structures are units standing on a solid cell
        if spec.get("kind") in SOLID_KINDS:
            solid.append(_cell(spec["pos"], "unit %r pos" % spec.get("id")))
    sim.grid = get_grid(rows, solid, rules["step_cost_orthogonal_mc"],
                        rules["step_cost_diagonal_mc"],
                        "match" if sc.get("match") is not None else None)
    grid = sim.grid
    for s in sim.structures:
        if not grid.inside(s["pos"]) or grid.wall[s["pos"][1]][s["pos"][0]]:
            raise ValueError("structure %r is not on a floor cell" % s["id"])

    sim.units = {}
    seen_cells = {}
    ids = {s["id"] for s in sim.structures}
    for spec in sc["units"]:
        uid = spec["id"]
        if uid in ids or uid in sim.units:
            raise ValueError("duplicate entity id %r" % uid)
        if spec["team"] not in sim.teams and spec.get("kind") != "neutral":
            raise ValueError("unit %r: unknown team %r" % (uid, spec["team"]))
        if spec["kit"] not in sim.kits:
            raise ValueError("unit %r: unknown kit %r" % (uid, spec["kit"]))
        _cell(spec["pos"], "unit %r pos" % uid)
        unit = Unit(spec, sim.kits[spec["kit"]],
                    sim.teams.index(spec["team"]) if spec["team"] in sim.teams else 0)
        if unit.kind in SOLID_KINDS:
            if not grid.inside(unit.pos) or grid.wall[unit.pos[1]][unit.pos[0]]:
                raise ValueError("structure %r is not on a floor cell" % uid)
        elif not grid.walkable(unit.pos):
            raise ValueError("unit %r starts on a blocked cell %r" % (uid, unit.pos))
        if unit.alive:
            if unit.pos in seen_cells:
                raise ValueError("units %r and %r share a cell" % (uid, seen_cells[unit.pos]))
            seen_cells[unit.pos] = uid
        sim.units[uid] = unit
    sim.order_ids = sorted(sim.units)       # units the tick loop iterates (live + corpses)
    sim.hero_ids = [uid for uid in sim.order_ids if sim.units[uid].kind == "hero"]
    sim.projectiles = []
    sim.next_projectile = 1
    sim.senders = _message_senders(sim, sc.get("message_senders"))
    sim.delays = {}
    for key, n in (sc.get("order_delay_ticks") or {}).items():
        n = int(n)
        if n < 0:
            raise ValueError("order_delay_ticks must be >= 0")
        hit = [uid for uid in sim.hero_ids if key in (uid, sim.units[uid].team)]
        if not hit:
            raise ValueError("order_delay_ticks: unknown unit or team %r" % key)
        for uid in hit:
            if key == uid or uid not in sim.delays:
                sim.delays[uid] = n

    sim.wards = []
    for i, wd in enumerate(sc.get("wards", [])):
        sight = wd.get("sight", rules["ward_sight"])
        ticks = wd.get("ticks")
        sim.wards.append({
            "id": wd.get("id", "wd%d" % (i + 1)), "team": wd["team"],
            "pos": _cell(wd["pos"], "ward pos"), "sight": sight,
            "sight2": int(round(float(sight) * 2)),
            "expire": None if ticks is None else int(ticks)})
    sim.fields = []
    sim.next_field = 1
    sim.reveals = []

    sim.objectives = []
    for ob in sc.get("objectives", []):
        if ob.get("type") != "beacon":
            raise ValueError("unknown objective type %r" % ob.get("type"))
        cells = [_cell(c, "objective cell") for c in ob["cells"]]
        cap = int(ob["capture_ticks"])
        owner = ob.get("owner")
        if owner is not None and owner not in sim.teams:
            raise ValueError("objective %r: unknown owner" % ob["id"])
        progress = {t: 0 for t in sim.teams}
        if owner is not None:
            progress[owner] = cap
        for t, v in (ob.get("progress") or {}).items():
            progress[t] = max(0, min(cap, int(v)))
        sim.objectives.append({
            "id": ob["id"], "type": "beacon", "cells": cells, "cellset": frozenset(cells),
            "owner": owner, "progress": progress, "capture_ticks": cap, "state": "idle"})

    sim.memory = {t: {} for t in sim.teams}
    sim.known_dead = {t: set() for t in sim.teams}
    sim.known_casts = {t: {} for t in sim.teams}
    for team, casts in (sc.get("known_casts") or {}).items():
        if team not in sim.teams:
            raise ValueError("known_casts: unknown team %r" % team)
        for c in casts:
            unit = sim.units.get(c["unit"])
            if unit is None or c["ability"] not in sim.kits[unit.kit]["abilities"]:
                raise ValueError("known_casts: bad entry %r" % (c,))
            sim.known_casts[team].setdefault(c["unit"], {})[c["ability"]] = int(c["tick"])
    sim.vision = {t: 0 for t in sim.teams}
    sim.visible = {t: set() for t in sim.teams}
    win = sc.get("win") or {"type": "eliminate"}
    sim.win = dict(win)
    sim.match = None
    if sc.get("match") is not None:
        from .match import MatchState
        sim.match = MatchState(sim)


def canonical_state(sim) -> dict:
    """Everything that determines the future of the simulation, JSON-plain."""
    out = {
        "tick": sim.tick,
        "done": sim.done,
        "result": sim.result,
        "units": [sim.units[uid].canonical() for uid in sim.order_ids],
        "structures": [[s["id"], s["team"], list(s["pos"]), s["sight2"]] for s in sim.structures],
        "wards": [[w["id"], w["team"], list(w["pos"]), w["sight2"], w["expire"]]
                  for w in sim.wards],
        "fields": [_plain({k: v for k, v in f.items() if k != "cells"}) for f in sim.fields],
        "next_field": sim.next_field,
        "reveals": [[r["team"], list(r["cell"]), r["until"]] for r in sim.reveals],
        "objectives": [[o["id"], o["owner"], o["progress"], o["state"]] for o in sim.objectives],
        "memory": {t: {u: _plain(m) for u, m in sorted(sim.memory[t].items())}
                   for t in sim.teams},
        "known_dead": {t: sorted(sim.known_dead[t]) for t in sim.teams},
        "known_casts": sim.known_casts,
        "visible": {t: sorted(sim.visible[t]) for t in sim.teams},
        "inbox": sim.inbox,
    }
    if sim.projectiles:
        out["projectiles"] = [[p["id"], p["src"].id, p["ability"], p["x"], p["y"],
                               _plain(p["target"]), p["pct"], p["start"]]
                              + ([] if p["power"] is None else [p["power"]])
                              for p in sim.projectiles]
    if sim.match is not None:
        out["match"] = sim.match.canonical()
    return out


def state_hash(sim) -> str:
    return content_hash(canonical_state(sim))


__all__ = ["Unit", "build_state", "canonical_state", "state_hash", "canonical_json"]

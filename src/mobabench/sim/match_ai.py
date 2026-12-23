"""The public rules that drive minions, towers and neutral guards.

These units are not controlled by any player. Each tick, before abilities
resolve, the engine writes their order from the rules below; the order is then
executed by the same executor as a hero's order (same ranges, line of sight,
cooldowns, movement and collision). The rules are printed in `rules_text`.

Target choice (minions and towers), among enemy units the unit's team can see,
inside the unit's reach, with line of sight, and not invulnerable:
  rank 0  an enemy hero that damaged an allied hero within `aggressor_ticks`;
  rank 1  minions (for a tower: siege minions before the others);
  rank 2  towers, inhibitors and cores;
  rank 3  other heroes;
then the nearest, then the lowest id. Neutral units are never targeted.
With the mechanic `tower_aggression` towers follow towers.py instead.
"""
from __future__ import annotations

from . import towers
from .grid import in_range
from .ruleset import effective_stats

RANK = {"minion": 1, "tower": 2, "inhibitor": 2, "core": 2, "hero": 3}


BUCKET = 8      # cells per bucket side; must be >= the largest reach used with _pick


def _pick(sim, ms, u, buckets, r2, since):
    vis = sim.visible[u.team]
    grid = sim.grid
    px, py = u.pos
    lim = r2 * r2
    best = None
    best_key = None
    bx, by = px // BUCKET, py // BUCKET
    enemies = []
    for i in (bx - 1, bx, bx + 1):
        for j in (by - 1, by, by + 1):
            cell = buckets.get((i, j))
            if cell:
                enemies.extend(cell)
    for e in enemies:
        ex, ey = e.pos
        d = (ex - px) * (ex - px) + (ey - py) * (ey - py)
        if 4 * d > lim or e.id not in vis:
            continue
        kind = e.kind
        rank = RANK[kind]
        if kind == "hero" and e.m["hit_hero"] >= since:
            rank = 0
        elif kind == "minion" and u.kind == "tower" and "siege" in e.m:
            rank = 0.5
        key = (rank, d, e.id)
        if best_key is not None and key >= best_key:
            continue
        if rank == 2 and not ms.vulnerable(sim, e):
            continue
        if not grid.los(u.pos, e.pos):
            continue
        best, best_key = e, key
    return best, best_key


def _attack(u, basic, tgt) -> None:
    o = u.order
    if o is None or o["kind"] != "attack" or o["target"] != tgt.id:
        u.order = {"kind": "attack", "ability": basic, "target": tgt.id}
        u.blocked = 0


def _minion(sim, ms, u, enemies, cfg, since) -> None:
    tick = sim.tick
    o = u.order
    if u.windup is not None:
        return
    if o is not None and o["kind"] == "attack" and tick % cfg["retarget_ticks"]:
        t = sim.units[o["target"]]
        if t.alive and t.id in sim.visible[u.team] and ms.vulnerable(sim, t) and in_range(
                u.pos, t.pos, int(cfg["leash_range"] * 2)):
            return
    basic = sim.kits[u.kit]["basic"]
    tgt, _ = _pick(sim, ms, u, enemies, int(cfg["aggro_range"] * 2), since)
    if tgt is not None:
        _attack(u, basic, tgt)
        return
    # no target: march along the lane (a waypoint counts as passed within 2.5 cells)
    m = u.m
    path = ms.march[u.team][m["lane"]]
    wp = m["wp"]
    last = len(path) - 1
    while wp < last and in_range(u.pos, path[wp], 5):
        wp += 1
    m["wp"] = wp
    goal = path[wp]
    if u.pos == goal or (wp == last and in_range(u.pos, goal, 5)):
        if o is not None:
            u.order = None
            u.route = None
            u.route_goal = None
        return
    if o is None or o["kind"] != "move" or o["path"][0] != goal:
        u.order = {"kind": "move", "path": [goal], "wp": 0}
        u.blocked = 0


def _tower(sim, ms, u, enemies, since) -> None:
    kit = sim.kits[u.kit]
    basic = kit["basic"]
    if basic is None or u.windup is not None:
        return
    r2 = kit["abilities"][basic]["r2"]
    best, key = _pick(sim, ms, u, enemies, r2, since)
    o = u.order
    if best is not None and key[0] != 0 and o is not None:
        cur = sim.units[o["target"]]          # keep the current target while it stays valid
        if cur.alive and cur.id in sim.visible[u.team] and in_range(u.pos, cur.pos, r2) \
                and sim.grid.los(u.pos, cur.pos):
            return
    if best is None:
        u.order = None
    else:
        _attack(u, basic, best)


def _neutral(sim, ms, u, seen, leash2) -> None:
    """Attack the unit that damaged it most recently (several on one tick: the
    one that dealt most, then the nearest; a remaining tie changes nothing) while
    that unit is alive, in the guard's sight and within the leash of its home
    cell; otherwise walk home and, once home, return to full hp."""
    m = u.m
    home = m["home"]
    kit = sim.kits[u.kit]
    tick, dealt = m["tally"]
    if tick == sim.tick - 1 and dealt:
        ranked = sorted((-amount, (sim.units[s].pos[0] - u.pos[0]) ** 2
                         + (sim.units[s].pos[1] - u.pos[1]) ** 2, s)
                        for s, amount in dealt.items() if sim.units[s].alive)
        if ranked and (len(ranked) == 1 or ranked[0][:2] != ranked[1][:2]):
            m["aggro"] = ranked[0][2]
    tgt = sim.units.get(m["aggro"]) if m["aggro"] is not None else None
    if tgt is not None and tgt.alive and in_range(home, tgt.pos, leash2) \
            and in_range(u.pos, tgt.pos, kit["sight2"]) and sim.grid.los(u.pos, tgt.pos):
        seen.add(tgt.id)
        _attack(u, kit["basic"], tgt)
        return
    m["aggro"] = None
    if u.windup is not None:
        return
    if u.pos == home:
        u.order = None
        full = effective_stats(u, kit, sim.tick)["max_hp"]
        if u.hp < full:
            u.hp = full
    elif u.order is None or u.order["kind"] != "move":
        u.order = {"kind": "move", "path": [home], "wp": 0}
        u.blocked = 0


def drive(sim, ms) -> None:
    tick = sim.tick
    units = sim.units
    cfg = ms.cfg
    since = tick - cfg["aggressor_ticks"]
    teams = sim.teams
    live = {t: [] for t in teams}
    driven = []
    for uid in sim.order_ids:
        u = units[uid]
        if not u.alive:
            continue
        if u.team in live:
            live[u.team].append(u)
        if u.kind != "hero":
            driven.append(u)
    foes = {}
    for t, o in ((teams[0], teams[1]), (teams[1], teams[0])):
        b = foes[t] = {}
        for e in live[o]:
            b.setdefault((e.pos[0] // BUCKET, e.pos[1] // BUCKET), []).append(e)
    seen = set()
    for u in driven:
        if u.stun_until > tick:
            continue
        kind = u.kind
        if kind == "minion":
            _minion(sim, ms, u, foes[u.team], cfg["minions"], since)
        elif kind == "tower":
            if ms.mech.aggression is None:
                _tower(sim, ms, u, foes[u.team], since)
            else:                # nobody counts as an aggressor in `_pick`: the calls say who is one
                towers.drive(sim, ms, u, lambda r2: _pick(sim, ms, u, foes[u.team], r2, tick + 1)[0], _attack)
        elif kind == "neutral":
            site = ms.sites[u.m["site"]]
            if "type" in site:
                ms.neutrals.drive(sim, ms, u, seen, _attack)
                continue
            if "camp" in site:
                ms.wilds.drive(sim, ms, u, seen, _neutral)
                continue
            leash = cfg["boss" if site["boss"] else "camps"]["leash_range"]
            _neutral(sim, ms, u, seen, int(leash * 2))
    ms.calls.clear()
    sim.visible["neutral"] = seen

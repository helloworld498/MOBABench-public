"""Controller-facing and viewer-facing data for match mode.

Same rule as `observe.py`: a team is shown only what it can know. Gold is
private to a team. A hero's level and items are shown to the enemy only while
that hero is visible (and remembered as last seen). Tower and core positions,
destruction and vulnerability are public; their hp is seen like any unit's.
"""
from __future__ import annotations

import copy

from .ruleset import effective_stats

NOISE = ("cast", "attack_hit", "miss", "projectile", "projectile_blocked")
PUBLIC_RULES = ("time_cap_ticks", "economy", "levels", "respawn", "base", "recall", "wards",
                "waves", "minions", "camps", "boss", "aggressor_ticks", "corpse_ticks")


def own(sim, u, out) -> None:
    """Own-team extras for a hero."""
    m = u.m
    if u.kind != "hero":
        return
    tick = sim.tick
    need = sim.match.cfg["levels"]["xp_to_reach"]
    st = effective_stats(u, sim.kits[u.kit], tick)
    out["kind"] = "hero"
    out["level"] = m["level"]
    out["xp"] = m["xp"]
    out["xp_next"] = need[m["level"]] if m["level"] < len(need) else None
    out["gold"] = m["gold"]
    out["items"] = list(m["items"])
    out["wards"] = m["wards"]
    out["damage_pct"] = st["damage_pct"]
    out["speed_mc"] = st["speed_mc"]
    out["in_base"] = bool(u.alive and sim.match.in_base(u))
    out["respawn_in"] = None if u.alive or m["respawn"] is None else max(0, m["respawn"] - tick)
    o = u.order
    out["recall_left"] = max(0, o["done"] - tick) if o is not None and o["kind"] == "recall" \
        else None


def enemy(sim, u, out) -> None:
    """What an enemy that sees this hero learns beyond the tactical view."""
    if u.kind != "hero":
        return
    out["kind"] = "hero"
    out["level"] = u.m["level"]
    out["items"] = list(u.m["items"])
    o = u.order
    out["recall_left"] = max(0, o["done"] - sim.tick) if o is not None and o["kind"] == "recall" \
        else None


def other(sim, u, full=False) -> dict:
    """Compact view of a minion, tower, core or neutral unit."""
    d = {"id": u.id, "team": u.team, "kit": u.kit, "kind": u.kind, "pos": list(u.pos),
         "hp": u.hp}
    if u.kind != "minion" or full:
        d["max_hp"] = effective_stats(u, sim.kits[u.kit], sim.tick)["max_hp"]
        o = u.order
        d["target"] = o["target"] if o is not None and o["kind"] == "attack" else None
    if u.kind in ("tower", "core"):
        d["vulnerable"] = sim.match.vulnerable(sim, u)
    if full:
        d["alive"] = u.alive
    return d


def remembered(sim, team, uid, entry) -> None:
    mem = sim.memory[team].get(uid)
    entry["last_seen_level"] = None if mem is None else mem.get("level")
    entry["last_seen_items"] = None if mem is None else list(mem.get("items", []))


def structures(sim) -> list:
    """Public: every tower and core, standing or destroyed."""
    out = []
    for uid in sim.match.struct_ids:
        u = sim.units[uid]
        out.append({"id": uid, "type": u.kind, "team": u.team, "kit": u.kit,
                    "pos": list(u.pos),
                    "sight": sim.kits[u.kit]["sight2"] / 2 if u.alive else 0,
                    "alive": u.alive, "vulnerable": sim.match.vulnerable(sim, u),
                    "lane": u.m["lane"]})
    return out


def public_block(sim) -> dict:
    ms = sim.match
    tick = sim.tick
    return {
        "wave": ms.wave, "next_wave_tick": ms.next_wave,
        "buffs": {t: max(0, ms.buff[t] - tick) for t in sim.teams},
        "score": {t: {"kills": ms.stats[t]["kills"], "towers": ms.stats[t]["towers"],
                      "wardens": ms.stats[t]["wardens"]} for t in sim.teams},
        "objectives": [{"id": s["id"], "pos": list(s["pos"]), "alive": s["unit"] is not None,
                        "unit": s["unit"], "next_spawn_tick": s["next"]}
                       for s in ms.sites if s["boss"]],
    }


def is_noise(sim, ev) -> bool:
    """Minion/tower/neutral chatter that involves no hero: kept in spectator
    frames, left out of player observations to keep them small."""
    if ev["type"] not in NOISE:
        return False
    units = sim.units
    for key in ("src", "dst", "target"):
        v = ev.get(key)
        if isinstance(v, str) and v in units and units[v].kind == "hero":
            return False
    return True


def observation(sim, u, out) -> None:
    team = u.team
    seen = sim.visible[team]
    units = sim.units
    out["units_other"] = [other(sim, units[v]) for v in sim.order_ids
                          if units[v].kind != "hero" and units[v].alive
                          and (units[v].team == team or v in seen)]
    out["match"] = public_block(sim)


def frame(sim, team, out) -> None:
    block = public_block(sim)
    ms = sim.match
    if team is None:
        block["stats"] = copy.deepcopy(ms.stats)
        block["gold"] = {t: sum(sim.units[i].m["gold"] for i in sim.hero_ids
                                if sim.units[i].team == t) for t in sim.teams}
        block["sites"] = [{"id": s["id"], "pos": list(s["pos"]), "unit": s["unit"],
                           "next_spawn_tick": s["next"], "boss": s["boss"]} for s in ms.sites]
    else:
        block["gold"] = {team: sum(sim.units[i].m["gold"] for i in sim.hero_ids
                                   if sim.units[i].team == team)}
    out["match"] = block


def static(sim, u, out) -> None:
    ms = sim.match
    cfg = ms.cfg
    used = list(out["kits"])
    extra = list(cfg["waves"]["composition"]) + [s["kit"] for s in ms.sites]
    extra += [v.kit for v in sim.units.values()]
    for k in extra:
        if k not in used:
            used.append(k)
    out["kits"] = {k: copy.deepcopy(sim.kits_raw[k]) for k in used}
    out["match"] = {
        "lanes": [{"id": ln["id"], "path": [list(c) for c in ln["path"]]} for ln in ms.lanes],
        "bases": {t: list(sim.scenario["match"]["bases"][t]["rect"]) for t in sim.teams},
        "spawn": list(u.m["spawn"]),
        "items": copy.deepcopy(list(ms.items.values())),
        "max_item_slots": ms.max_slots,
        "guards": copy.deepcopy(ms.guards),
        "neutral_sites": [{"id": s["id"], "pos": list(s["pos"]), "kit": s["kit"],
                           "boss": s["boss"]} for s in ms.sites],
        "rules": {k: copy.deepcopy(cfg[k]) for k in PUBLIC_RULES if k in cfg},
    }
    syn = out["order_syntax"]
    hold = syn.pop("hold")
    if ms.items:
        syn["buy"] = {"kind": "buy", "item": next(iter(ms.items))}
    syn["recall"] = {"kind": "recall"}
    syn["ward"] = {"kind": "ward", "target": list(u.pos)}
    syn["hold"] = hold

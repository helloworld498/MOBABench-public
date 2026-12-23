"""Controller-facing and viewer-facing data for match mode.

Same rule as `observe.py`: a team is shown only what it can know. Gold is
private to a team. A hero's level and items are shown to the enemy only while
that hero is visible (and remembered as last seen). Tower and core positions,
destruction and vulnerability are public; their hp is seen like any unit's.
"""
from __future__ import annotations

import copy

from . import hero_stats, kit_view
from .ruleset import STRUCTURES, effective_stats
from .shop import ACTIVE

NOISE = ("cast", "attack_hit", "miss", "projectile", "projectile_blocked")
PUBLIC_RULES = ("time_cap_ticks", "economy", "levels", "respawn", "base", "recall", "wards",
                "waves", "minions", "camps", "wilds", "boss", "objectives", "aggressor_ticks", "corpse_ticks", "mechanics",
                "tower_sides", "after_cast", "ability_panel")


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
    if sim.match.combat is not None:
        sim.match.combat.view(sim, u, out, own=True)
    if sim.match.mech.on.get("visible_stats"):
        out.update(hero_stats.extras(sim, u))
    if sim.match.hk is not None:
        kit_view.own(sim, u, out)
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
    if sim.match.combat is not None:
        sim.match.combat.view(sim, u, out, own=False)
    if sim.match.mech.on.get("visible_stats"):
        out.update(hero_stats.shown(sim, u))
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
    sim.match.mech.view_attack(sim, u, d)
    if u.kind in STRUCTURES:
        d["vulnerable"] = sim.match.vulnerable(sim, u)
        sim.match.mech.view(sim, u, d)
        sim.match.mech.view_tower(sim, u, d)
    if sim.match.combat is not None:
        sim.match.combat.view_resist(sim, u, d)
    if sim.match.neutrals is not None:
        if u.kind == "neutral":
            sim.match.neutrals.view(sim, sim.match, u, d)
        elif u.kind == "minion" and u.shield and u.shield_until > sim.tick:
            d["shield"] = u.shield
    if full:
        d["alive"] = u.alive
    return d


def remembered(sim, team, uid, entry) -> None:
    mem = sim.memory[team].get(uid)
    entry["last_seen_level"] = None if mem is None else mem.get("level")
    entry["last_seen_items"] = None if mem is None else list(mem.get("items", []))
    if "mana" in sim.units[uid].m:
        entry["last_seen_mana"] = None if mem is None else mem.get("mana")
    if sim.match.mech.on.get("visible_stats"):
        entry["last_seen_stats"] = None if mem is None else copy.deepcopy(mem.get("stats"))


def shared(sim, key, build) -> list:
    """A list of flat records that several observers of one frozen moment get: built once, copied for each."""
    if sim.moment is None:
        return build()
    if key not in sim.moment:
        sim.moment[key] = build()
    return [{k: list(v) if type(v) is list else dict(v) if type(v) is dict else v for k, v in d.items()}
            for d in sim.moment[key]]


def structures(sim) -> list:
    return shared(sim, "structures", lambda: _all_structures(sim))


def _all_structures(sim) -> list:
    """Public: every tower, inhibitor and core, standing or destroyed."""
    out = []
    for uid in sim.match.struct_ids:
        u = sim.units[uid]
        out.append({"id": uid, "type": u.kind, "team": u.team, "kit": u.kit,
                    "pos": list(u.pos),
                    "sight": sim.kits[u.kit]["sight2"] / 2 if u.alive else 0,
                    "alive": u.alive, "vulnerable": sim.match.vulnerable(sim, u),
                    "lane": u.m["lane"]})
        if "tier" in u.m:
            out[-1]["tier"] = u.m["tier"]
        if u.alive:
            sim.match.mech.view(sim, u, out[-1])
            if sim.match.combat is not None:
                sim.match.combat.view_resist(sim, u, out[-1])
        elif u.kind == "inhibitor":
            out[-1]["respawn_in"] = max(0, u.m["respawn"] - sim.tick)
    return out


def public_block(sim) -> dict:
    ms = sim.match
    tick = sim.tick
    names = ("kills", "towers", "wardens") + (("inhibitors",) if ms.defences.inhibitors else ()) \
        + (("nests", "convergences", "sovereigns") if ms.neutrals is not None else ())
    return {
        "wave": ms.wave, "next_wave_tick": ms.next_wave,
        "buffs": {t: max(0, ms.buff[t] - tick) for t in sim.teams},
        "score": {t: {k: ms.stats[t][k] for k in names} for t in sim.teams},
        "objectives": [{"id": s["id"], "pos": list(s["pos"]), "alive": s["unit"] is not None,
                        "unit": s["unit"], "next_spawn_tick": s["next"],
                        **({} if ms.neutrals is None else ms.neutrals.public(ms, s))}
                       for s in ms.sites if s["boss"]],
        **({} if ms.neutrals is None else {"captured": ms.neutrals.totals()}),
    }


def is_noise(sim, ev) -> bool:
    """Minion/tower/neutral chatter that involves no hero: kept in spectator
    frames, left out of player observations to keep them small."""
    if ev["type"] not in NOISE and not (ev["type"] == "interrupt" and "target" in ev):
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
    out["units_other"] = shared(sim, team, lambda: [
        other(sim, units[v]) for v in sim.order_ids if units[v].kind != "hero" and units[v].alive
        and (units[v].team == team or v in seen)])
    out["match"] = public_block(sim)
    if sim.match.wilds is not None:
        out["match"]["camps"] = sim.match.wilds.view(team, sim.tick)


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
        if ms.wilds is not None:
            block["camps"] = ms.wilds.view(team, sim.tick)
    out["match"] = block


def static(sim, u, out) -> None:
    ms = sim.match
    cfg = ms.cfg
    used = list(out["kits"])
    extra = list(cfg["waves"]["composition"]) + [s["kit"] for s in ms.sites]
    extra += [v.kit for v in sim.units.values()]
    if ms.mech.siege is not None:
        extra.append(ms.mech.siege["kit"])
    if ms.mech.super is not None and ms.defences.inhibitors:
        extra.append(ms.mech.super["kit"])
    if ms.wilds is not None:
        extra = [k for k in extra if k != "camp"] + [k for s in ms.wilds.sites for k in ms.wilds.kind(s)["units"]]
    if ms.neutrals is not None:
        extra += [k for part in ms.neutrals.cfg.values() for k in part["kits"]]
    for k in extra:
        if k not in used:
            used.append(k)
    out["kits"] = copy.deepcopy(kit_view.static_kits(sim, {k: sim.kits_raw[k] for k in used}))
    out["match"] = {
        "lanes": [{"id": ln["id"], "path": [list(c) for c in ln["path"]]} for ln in ms.lanes],
        "bases": {t: list(sim.scenario["match"]["bases"][t]["rect"]) for t in sim.teams},
        "spawn": list(u.m["spawn"]),
        "items": copy.deepcopy(list(ms.items.values())),
        "max_item_slots": ms.max_slots,
        "guards": copy.deepcopy(ms.guards),
        "neutral_sites": [{"id": s["id"], "pos": list(s["pos"]), "kit": s["kit"],
                           "boss": s["boss"], **({"type": s["type"]} if "type" in s else {}),
                           **({"camp": s["camp"]} if "camp" in s else {})} for s in ms.sites],
        **({"striders": dict(ms.striders)} if ms.striders else {}),
        **({"lane_of": {i: ln for i, ln in ms.lane_of.items() if sim.units[i].team == u.team}} if ms.lane_of else {}),
        "rules": {k: copy.deepcopy(cfg[k]) for k in PUBLIC_RULES if k in cfg
                  and k != ("objectives" if ms.neutrals is None else "boss") and not (k == "camps" and ms.wilds)},
    }
    syn = out["order_syntax"]
    hold = syn.pop("hold")
    if ms.mech.farming is not None and "attack" in syn:
        syn["attack_once"] = {"kind": "attack_once", "target": syn["attack"]["target"]}
    if ms.items:
        syn["buy"] = {"kind": "buy", "item": next(iter(ms.items))}
    if ms.shop:
        syn["sell"] = {"kind": "sell", "item": next(iter(ms.items))}
        syn["use"] = {"kind": "use", "item": next(
            (i for i, it in ms.items.items() if it.get("effect", {}).get("type") in ACTIVE), next(iter(ms.items)))}
    if ms.wilds is not None:
        knife = next((i for i, it in ms.items.items() if it.get("effect", {}).get("type") == "hunter"), None)
        if knife is not None:
            syn["use"] = {"kind": "use", "item": knife, "target": "id of a neutral unit (for %s only)" % knife}
    if ms.hk is not None:
        syn["level"] = {"kind": "level", "ability": next(iter(u.m["kit"]["ranks"]))}
    syn["recall"] = {"kind": "recall"}
    syn["ward"] = {"kind": "ward", "target": list(u.pos)}
    syn["hold"] = hold

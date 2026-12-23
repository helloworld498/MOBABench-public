"""Ruleset = engine version + global rules + kits. All of it is data.

`load_ruleset()` reads `config/rules.json` and `config/kits.json`. The engine
only ever looks at compiled kits (integers), never at a kit id.
"""
from __future__ import annotations

import copy
import hashlib
import json
import os
from pathlib import Path

from . import kit_data

ENGINE_VERSION = "0.9.0"           # newest rules this code runs: `match.after_cast`
WILDS_ENGINE_VERSION = "0.8.0"     # rules with `match.wilds`
KITS_ENGINE_VERSION = "0.7.0"      # rules with `mechanics.hero_kits`
OBJECTIVE_ENGINE_VERSION = "0.6.0" # rules with any of TOWER_MECHANICS, or `match.objectives`
DEFENCE_ENGINE_VERSION = "0.5.0"   # rules with any of DEFENCE_MECHANICS
COMBAT_ENGINE_VERSION = "0.4.0"    # rules with any of COMBAT_MECHANICS
FARMING_ENGINE_VERSION = "0.3.0"   # rules with `mechanics.farming`
MECHANICS_ENGINE_VERSION = "0.2.0" # rules with any other `match.mechanics`
BASE_ENGINE_VERSION = "0.1.0"      # rules without `match.mechanics`: unchanged behaviour and hashes
COMBAT_MECHANICS = ("resistances", "mana", "shop", "minion_growth", "siege_minions")
DEFENCE_MECHANICS = ("structure_growth", "inhibitor", "super_minions")
TOWER_MECHANICS = ("tower_aggression", "tower_growth", "visible_stats")
STRUCTURES = ("tower", "inhibitor", "core")        # unit kinds that stand on a solid cell and never move

DEFAULT_RULES = {
    "version": "v0",
    "teams": ["west", "east"],
    "ticks_per_second": 10,
    "step_cost_orthogonal_mc": 1000,
    "step_cost_diagonal_mc": 1414,
    "default_sight": 8,
    "reveal_ticks": 10,
    "max_orders_per_window": 3,
    "max_waypoints": 8,
    "message_max_chars": 140,
    "blocked_replan_ticks": 5,
    "ward_sight": 5,
    "ward_ticks": 300,
    "beacon": {"build_per_tick": 1, "drain_per_tick": 2, "decay_per_tick": 1,
               "owner_decays": True},
}

TARGET_KINDS = ("enemy", "ally", "ground", "self")
# effect type -> target kinds it can be applied with
EFFECT_TARGETS = {
    "damage": ("enemy",),
    "stun": ("enemy",),
    "shield": ("ally", "self"),
    "heal": ("ally", "self"),
    "cleanse": ("ally", "self"),
    "parry": ("self",),
    "dash": ("ground",),
    "field": ("ground",),
}


def canonical_json(obj) -> str:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=True)


def content_hash(obj) -> str:
    return hashlib.sha256(canonical_json(obj).encode("ascii")).hexdigest()


def default_config_dir() -> Path:
    env = os.environ.get("MOBABENCH_CONFIG")
    if env:
        return Path(env)
    return Path(__file__).resolve().parents[3] / "config"


def engine_version_for(rules: dict) -> str:
    """The engine version is a property of the rules in use, so old replays keep theirs."""
    match = rules.get("match")
    if not isinstance(match, dict) or "mechanics" not in match:
        return BASE_ENGINE_VERSION
    on = match["mechanics"] or {}
    if match.get("after_cast"):
        return ENGINE_VERSION
    if match.get("wilds"):
        return WILDS_ENGINE_VERSION
    if on.get("hero_kits"):
        return KITS_ENGINE_VERSION
    if match.get("objectives") or any(on.get(name) for name in TOWER_MECHANICS):
        return OBJECTIVE_ENGINE_VERSION
    if any(on.get(name) for name in DEFENCE_MECHANICS):
        return DEFENCE_ENGINE_VERSION
    if any(on.get(name) for name in COMBAT_MECHANICS):
        return COMBAT_ENGINE_VERSION
    return FARMING_ENGINE_VERSION if on.get("farming") else MECHANICS_ENGINE_VERSION


def make_ruleset(rules: dict | None = None, kits=None) -> dict:
    """Build a normalized ruleset dict: {engine_version, rules, kits{id: kit}, hash}."""
    merged = copy.deepcopy(DEFAULT_RULES)
    for k, v in (rules or {}).items():
        if isinstance(v, dict) and isinstance(merged.get(k), dict):
            merged[k].update(copy.deepcopy(v))
        else:
            merged[k] = copy.deepcopy(v)
    if kits is None:
        kits = {}
    if isinstance(kits, dict) and "kits" in kits and isinstance(kits["kits"], list):
        kits = kits["kits"]
    if isinstance(kits, dict):
        kit_list = list(kits.values())
    else:
        kit_list = list(kits)
    kit_map = {}
    for kit in kit_list:
        kit = copy.deepcopy(kit)
        if kit["id"] in kit_map:
            raise ValueError("duplicate kit id %r" % kit["id"])
        kit_map[kit["id"]] = kit
    version = engine_version_for(merged)
    rs = {"engine_version": version, "rules": merged, "kits": kit_map}
    compile_kits(rs)  # validates
    rs["hash"] = content_hash(
        {"engine_version": version, "rules": merged, "kits": kit_map})
    return rs


def normalize_ruleset(ruleset: dict | None) -> dict:
    """Accept a loaded ruleset, a raw {"rules", "kits"} dict, or None (load default)."""
    if ruleset is None:
        return load_ruleset()
    return make_ruleset(ruleset.get("rules"), ruleset.get("kits"))


_LOADED: dict = {}


def load_ruleset(config_dir=None) -> dict:
    """Load `rules.json` and `kits.json` from `config_dir` (default: repo `config/`)."""
    d = Path(config_dir) if config_dir is not None else default_config_dir()
    key = str(d.resolve())
    stamp = tuple((d / n).stat().st_mtime_ns for n in ("rules.json", "kits.json"))
    hit = _LOADED.get(key)
    if hit is None or hit[0] != stamp:
        rules = json.loads((d / "rules.json").read_text(encoding="utf-8"))
        kits = json.loads((d / "kits.json").read_text(encoding="utf-8"))
        hit = _LOADED[key] = (stamp, make_ruleset(rules, kits))
    return copy.deepcopy(hit[1])


def _r2(value) -> int:
    """Twice a range/radius as an integer (ranges may be x.5)."""
    r2 = round(float(value) * 2)
    if r2 < 0:
        raise ValueError("negative range")
    return int(r2)


def _compile_effect(eff: dict) -> dict:
    etype = eff.get("type")
    out = {"type": etype, "implemented": etype in EFFECT_TARGETS}
    if etype == "damage":
        out["amount"] = int(eff["amount"])
    elif etype == "stun":
        out["ticks"] = int(eff["ticks"])
    elif etype == "shield":
        out["amount"] = int(eff["amount"])
        out["ticks"] = int(eff["ticks"])
    elif etype == "heal":
        out["amount"] = int(eff["amount"])
    elif etype == "parry":
        out["ticks"] = int(eff["ticks"])
        out["stun_ticks"] = int(eff.get("stun_ticks", 0))
    elif etype == "field":
        out["radius2"] = _r2(eff["radius"])
        out["delay"] = int(eff.get("delay_ticks", 0))
        out["ticks"] = int(eff.get("ticks", 0))
        out["damage"] = int(eff.get("damage", 0))
        out["slow_pct"] = int(eff.get("slow_pct", 0))
        if not out["damage"] and not out["slow_pct"]:
            out["implemented"] = False
    # percent of the user's Force and Flux added to the number; read by combat.py only
    out["force_pct"] = int(eff.get("force_pct", 0))
    out["flux_pct"] = int(eff.get("flux_pct", 0))
    out["damage_type"] = eff.get("damage_type", "kinetic")
    # share of the victim's Plating (or Insulation) that a damage effect ignores; read by combat.py only
    out["penetration_pct"] = int(eff.get("penetration_pct", 0))
    if not 0 <= out["penetration_pct"] <= 100:
        raise ValueError("penetration_pct must be from 0 to 100")
    if out["damage_type"] not in ("kinetic", "energy", "pure"):
        raise ValueError("unknown damage type %r" % out["damage_type"])
    return out


def _compile_ability(ab: dict) -> dict:
    target = ab.get("target", "enemy")
    if target not in TARGET_KINDS:
        raise ValueError("ability %r: unknown target kind %r" % (ab.get("id"), target))
    effects = [_compile_effect(e) for e in ab.get("effects", [])]
    implemented = all(
        e["implemented"] and target in EFFECT_TARGETS[e["type"]] for e in effects)
    if ab.get("projectile_speed_mc") and (
            target == "self" or any(e["type"] == "dash" for e in effects)):
        implemented = False   # a projectile cannot carry a self effect or a dash
    return {
        "id": ab["id"],
        "basic": bool(ab.get("basic", False)),
        "ultimate": bool(ab.get("ultimate", False)),    # read by ascension.py only
        "target": target,
        "r2": _r2(ab.get("range", 0)),
        "windup": int(ab.get("windup_ticks", 0)),
        "lock": int(ab.get("lock_ticks", 0)),
        "cooldown": int(ab.get("cooldown_ticks", 0)),
        "needs_los": bool(ab.get("needs_los", target in ("enemy", "ally"))),
        "clamp": ab.get("range_mode") == "clamp",
        "proj": int(ab.get("projectile_speed_mc", 0)),
        "through_walls": bool(ab.get("projectile_ignores_walls", False)),
        "mana": int(ab.get("mana", 0)),
        "min_level": int(ab.get("min_level", 1)),       # hero level from which it can be used
        # energy damage added to basic attacks, in percent of Flux; read by combat.py only
        "added_flux_pct": int(ab.get("added_damage", {}).get("flux_pct", 0)),
        "next_attack": None if "next_attack_damage" not in ab else {
            k: int(ab["next_attack_damage"][k]) for k in ("flux_pct", "ticks")},
        "effects": effects,
        "implemented": implemented,
    }


def compile_kits(ruleset: dict) -> dict:
    """Integer-only kit tables used by the engine: {kit_id: compiled kit}."""
    rules = ruleset["rules"]
    out = {}
    for kid, kit in ruleset["kits"].items():
        abilities = {}
        order = []
        basic = None
        ranked = kit_data.is_ranked(kit)
        ranks = kit_data.compile_ranks(kid, kit) if ranked else {}
        for ab in kit.get("abilities", []):
            c = ranks[ab["id"]][0] if ab["id"] in ranks else _compile_ability(ab)
            if c["id"] in abilities:
                raise ValueError("kit %r: duplicate ability %r" % (kid, c["id"]))
            abilities[c["id"]] = c
            order.append(c["id"])
            if c["basic"]:
                if basic is not None:
                    raise ValueError("kit %r: more than one basic ability" % kid)
                basic = c["id"]
        out[kid] = {
            "id": kid,
            "hp": int(kit["hp"]),
            "speed_mc": int(kit["speed_mc"]),
            "sight2": _r2(kit.get("sight", rules["default_sight"])),
            "abilities": abilities,
            "ability_order": order,
            "basic": basic,
            "mana": None if "mana" not in kit else {k: int(kit["mana"][k]) for k in ("max", "regen")},
            # in tenths, so that growth per level keeps its fraction
            "resist": None if "resist" not in kit else {
                name + growth: round(kit["resist"].get(name + growth, 0) * 10)
                for name in ("plating", "insulation") for growth in ("", "_per_level", "_per_minute")},
        }
        if ranked:
            out[kid].update(ranks=ranks, passive=kit_data.compile_passive(kid, kit["passive"]))
    return out


def effective_stats(unit, kit: dict, tick: int) -> dict:
    """The single place where a unit's current stats are derived.

    Base kit numbers, then additive modifiers carried by the unit (`mods`, the
    hook for items and buffs), then temporary statuses. Integer arithmetic only.
    """
    max_hp = kit["hp"]
    speed = kit["speed_mc"]
    sight2 = kit["sight2"]
    damage = 100
    wards = 0
    m = unit.m
    if m is not None and "level" in m:      # match mode: levels, team buff
        steps = m["level"] - 1
        max_hp += kit["hp"] * m["grow_hp"] * steps // 100
        damage += m["grow_dmg"] * steps
        if m["buff"][1] > tick:
            damage += m["buff"][0]
        wards = m["ward_max"]
        if "haste" in m and m["haste"][1] > tick:       # an item effect (combat.py)
            speed += m["haste"][0]
        if "quick" in m and m["quick"][1] > tick:       # Ascension (ascension.py)
            speed += m["quick"][0]
    for mod in unit.mods:
        stat = mod.get("stat")
        add = int(mod.get("add", 0))
        if stat == "max_hp":
            max_hp += add
        elif stat == "speed_mc":
            speed += add
        elif stat == "sight":
            sight2 += 2 * add
        elif stat == "damage_pct":
            damage += add
        elif stat == "ward_charges":
            wards += add
    if m is not None and "bonuses" in m:            # permanent team bonuses (neutrals.py)
        max_hp += max_hp * m["bonuses"].get("max_hp_pct", 0) // 100
        speed += m["bonuses"].get("speed_mc", 0)
    if m is not None and "kit" in m:                # abilities and passives of ranked kits (kits.py)
        speed = kit_data.speed(m["kit"], kit, tick, speed)
    if unit.slow_until > tick and unit.slow_pct:
        speed = speed * (100 - unit.slow_pct) // 100
    return {"max_hp": max(1, max_hp), "speed_mc": max(0, speed), "sight2": max(0, sight2),
            "damage_pct": max(0, damage), "ward_max": max(0, wards)}

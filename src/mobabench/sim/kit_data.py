"""Ranked hero kits (`mechanics.hero_kits`): reading and checking the data of config/heroes.m4.json.

A number given as a list of three is the value at ranks 1, 2 and 3. Every ability is compiled once per
rank into plain integers, in the same format as the abilities of older kits plus the fields below.

    shape   how the ability finds what it affects (SHAPES); without one it is the target itself
    effects what happens to every unit it affects; `own` what the user gets
"""
from __future__ import annotations

RANKS = 3
GLOBAL_R2 = 10 ** 5             # twice a range that covers every map
# shape -> (target kind, needed fields, moves its user)
SHAPES = {
    "around": ("self", ("radius",), False), "cone": ("ground", ("angle",), False),
    "bolt": ("ground", ("bolt_speed_mc",), False), "zone": ("ground", ("radius",), False),
    "well": ("ground", ("radius", "delay_ticks", "pulses", "every_ticks"), False),
    "aura": ("ally", ("radius", "pulses", "every_ticks"), False),
    "charge": ("ground", (), True), "dash": ("ground", (), True), "blink": ("ground", (), True),
    "leap": ("enemy", (), True), "blink_to": ("enemy", ("return_ticks",), True),
}
AIMED = ("cone", "bolt", "charge", "dash")          # the target cell gives a direction; it may be out of range
AREAS = ("around", "cone", "zone", "well", "aura")
COS2 = {60: (3, 4), 90: (1, 2)}                     # squared cosine of half the angle of a cone
SCALES = ("force_pct", "flux_pct", "bonus_hp_pct", "plating_pct")
NUMBER = ("base", "damage_type") + SCALES
# effect type -> (needed fields, other fields); "base" stands for a number with its scalings
EFFECTS = {
    "damage": (("base",), ("missing_hp_pct", "missing_cap", "wall", "drain_pct", "drain_others_pct")),
    "stun": (("ticks",), ()), "root": (("ticks",), ()), "silence": (("ticks",), ()),
    "slow": (("slow_pct",), ("ticks",)), "push": (("cells",), ()), "pull": (("cells",), ()),
    "shield": (("base", "ticks"), ("caster_pct",)), "heal": (("base",), ("self_pct",)), "cleanse": ((), ()),
    "mark": (("base", "ticks", "used_by"), ()), "challenge": (("ticks", "deal_pct", "take_pct"), ()),
}
OWN = {
    "buff": (("ticks",), ("plating", "insulation", "speed_pct", "speed_mc", "tempo", "attack_range", "siphon_pct",
                          "extend_ticks", "fill_passive", "shorten", "shorten_ticks")),
    "redirect": (("redirect_pct", "range", "base", "ticks"), ()),
    "store": (("store_pct", "cap", "ticks", "recast_after", "radius", "base"), ()),
    "parry": (("ticks", "stun_ticks"), ()), "next_attack": (("charges", "ticks", "base"), ()),
    "chase": (("ticks", "chase_mc"), ()), "beside_marked": (("mark", "speed_mc", "ticks"), ()),
    "blink_beside": ((), ()),
}
FRIENDLY = ("shield", "heal", "cleanse")
PASSIVES = {
    "crowd_temper": ("range", "plating", "insulation", "max_heroes"),
    "barbs": ("base", "plating_pct", "damage_type", "every_ticks"),
    "vigil": ("range", "below_pct", "plating", "insulation"),
    "abrasion": ("plating", "max_stacks", "ticks", "also"),
    "frenzy": ("tempo", "ticks", "max_stacks", "full_speed_mc"),
    "cut_off": ("range", "base", "force_pct", "damage_type", "cooldown_ticks"),
    "death_rhythm": ("refresh", "halve"), "momentum": ("tempo", "ticks", "max_stacks"),
    "tension": ("flux", "ticks", "max_stacks"), "triage": ("below_pct", "mana", "every_ticks"),
}
ABILITY = ("id", "name", "slot", "target", "shape", "range", "cooldown_ticks", "mana", "windup_ticks", "lock_ticks",
           "needs_los", "effects", "own", "radius", "angle", "bolt_speed_mc", "pierce_loss_pct", "pierce_floor_pct",
           "delay_ticks", "zone_ticks", "pulses", "every_ticks", "hits", "later_range", "return_ticks",
           "channel_ticks", "heroes_only", "others_only", "below_pct", "harmless", "shielded_range", "not_toward",
           "kill_recast_ticks")


def fresh() -> dict:
    """The temporary part of a hero's state, see kits.py."""
    return {"buffs": {}, "stacks": [0, 0], "charges": {}, "recast": {}, "later": [], "shields": []}


def r2(value) -> int:
    n = round(float(value) * 2)
    if n < 0 or n != value * 2:
        raise ValueError("a range is a multiple of 0.5, not %r" % (value,))
    return n


def is_ranked(kit) -> bool:
    return any("slot" in ab for ab in kit.get("abilities", []))


def at_rank(value, rank):
    """The data of one rank: lists of three numbers become the number of that rank."""
    if isinstance(value, dict):
        return {k: at_rank(v, rank) for k, v in value.items()}
    if isinstance(value, list):
        if len(value) == RANKS and all(isinstance(n, (int, float)) for n in value):
            return value[rank - 1]
        return [at_rank(v, rank) for v in value]
    return value


def _effect(aid, e, known) -> dict:
    kind = e.get("type")
    if kind not in known:
        raise ValueError("ability %r: unknown effect %r" % (aid, kind))
    needed, other = known[kind]
    fine = {"type", *needed, *other, *(NUMBER if "base" in needed else ())}
    if set(needed) - set(e) or set(e) - fine:
        raise ValueError("ability %r: effect %s needs %s and may have %s" % (aid, kind, needed, sorted(fine)))
    out = {k: v for k, v in e.items() if k != "range" and k != "radius"}
    if "range" in e or "radius" in e:
        out["r2"] = r2(e.get("range", e.get("radius")))
    if "base" in needed:
        out["amount"] = out.pop("base")
        for k in SCALES:
            out[k] = e.get(k, 0)
        out["damage_type"], out["penetration_pct"] = e.get("damage_type", "kinetic"), 0
        if out["damage_type"] not in ("kinetic", "energy", "pure"):
            raise ValueError("ability %r: unknown damage type" % aid)
        out["scales"] = [[k[:-4], out[k]] for k in ("bonus_hp_pct", "plating_pct") if out[k]]
    for k, v in out.items():
        if isinstance(v, float):
            raise ValueError("ability %r: %s must be a whole number" % (aid, k))
    return out


def compile_ability(raw, rank) -> dict:
    """One ability at one rank."""
    ab, aid = at_rank(raw, rank), raw["id"]
    if set(ab) - set(ABILITY):
        raise ValueError("ability %r: unknown fields %s" % (aid, sorted(set(ab) - set(ABILITY))))
    if ab["slot"] not in ("q", "w", "e", "r") or ab["target"] not in ("enemy", "ally", "ground", "self"):
        raise ValueError("ability %r: unclear slot or target" % aid)
    shape = ab.get("shape")
    moves = False
    if shape is not None:
        target, needed, moves = SHAPES[shape]
        if ab["target"] != target or any(k not in ab for k in needed):
            raise ValueError("ability %r: a %s is aimed at %s and needs %s" % (aid, shape, target, needed))
    if shape == "cone" and ab["angle"] not in COS2:
        raise ValueError("ability %r: the angle of a cone is one of %s" % (aid, sorted(COS2)))
    if ab["target"] == "ground" and shape is None:
        raise ValueError("ability %r: a ground ability needs a shape" % aid)
    everywhere = ab.get("range") == "global"
    effects = [_effect(aid, e, EFFECTS) for e in ab.get("effects", [])]
    if any((e["type"] in FRIENDLY) != (ab["target"] == "ally") for e in effects):
        raise ValueError("ability %r: effect does not fit the target" % aid)
    whole = {k: int(ab.get(k, 0)) for k in (
        "delay_ticks", "zone_ticks", "pulses", "every_ticks", "return_ticks", "channel_ticks", "bolt_speed_mc",
        "pierce_loss_pct", "pierce_floor_pct", "below_pct", "kill_recast_ticks", "angle")}
    return {
        **whole, "id": aid, "rank": rank, "slot": ab["slot"], "shape": shape, "basic": False,
        "ultimate": ab["slot"] == "r", "target": ab["target"],
        "r2": GLOBAL_R2 if everywhere else r2(ab.get("range", 0)), "windup": int(ab.get("windup_ticks", 0)),
        "lock": int(ab.get("lock_ticks", 0)), "cooldown": int(ab["cooldown_ticks"]), "mana": int(ab.get("mana", 0)),
        "needs_los": bool(ab.get("needs_los", ab["target"] in ("enemy", "ally") and not everywhere)),
        "clamp": shape in AIMED, "proj": 0, "through_walls": False, "min_level": 1, "added_flux_pct": 0,
        "next_attack": None, "implemented": True, "effects": effects,
        "own": [_effect(aid, e, OWN) for e in ab.get("own", [])], "moves": moves, "area": shape in AREAS,
        "radius2": r2(ab.get("radius", 0)), "hits": int(ab.get("hits", 1)), "later_r2": r2(ab.get("later_range", 0)),
        "shielded2": r2(ab.get("shielded_range", 0)), "not_toward2": r2(ab.get("not_toward", 0)),
        "heroes_only": bool(ab.get("heroes_only")), "others_only": bool(ab.get("others_only")),
        "harmless": bool(ab.get("harmless")),
    }


def compile_passive(kid, raw) -> dict:
    want = PASSIVES.get(raw.get("id"))
    if want is None or set(raw) != {"id", "name", *want}:
        raise ValueError("kit %r: unknown passive or wrong numbers" % kid)
    out = {k: v for k, v in raw.items() if k not in ("name", "range")}
    if "range" in raw:
        out["r2"] = r2(raw["range"])
    return out


def compile_ranks(kid, kit) -> dict:
    """{ability id: (rank 1, rank 2, rank 3)} of the abilities with ranks."""
    out = {ab["id"]: tuple(compile_ability(ab, n) for n in range(1, RANKS + 1))
           for ab in kit["abilities"] if not ab.get("basic")}
    if sorted(v[0]["slot"] for v in out.values()) != ["e", "q", "r", "w"]:
        raise ValueError("kit %r needs one ability in each of the slots q, w, e and r" % kid)
    names = {*out, *(ab["id"] for ab in kit["abilities"])}
    for ab in (a for ranks in out.values() for a in ranks):
        for e in ab["effects"] + ab["own"]:
            if set(e.get("used_by", ())) - names or e.get("shorten", ab["id"]) not in names \
                    or e.get("mark", ab["id"]) not in names:
                raise ValueError("ability %r names an ability its kit does not have" % ab["id"])
    return out


def speed(state, kit, tick, value) -> int:
    """Movement speed with the hero's own temporary effects, before slows."""
    pct = 100
    for b in state["buffs"].values():
        if b["until"] > tick:
            value += b.get("speed_mc", 0)
            pct += b.get("speed_pct", 0)
    p = kit["passive"]
    if p.get("full_speed_mc") and state["stacks"][0] >= p["max_stacks"] and state["stacks"][1] > tick:
        value += p["full_speed_mc"]
    return value * pct // 100

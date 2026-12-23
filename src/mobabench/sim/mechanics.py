"""Optional match mechanics, each switched on by its own entry in `rules.match.mechanics`.

    structure_resistance  {"radius", "damage_taken_pct"}: a tower or core takes only that
                          share of every hit unless a living minion of the other team is
                          within `radius` cells of it at the moment the hit lands
    tower_ramp            {"pct_per_hit", "max_bonus_pct", "reset_ticks"}: consecutive hits of
                          one tower on the same hero deal more and more damage
                          (scope "one_hero", the default; with "any_hero" the count carries over to
                          other heroes, and only reset_ticks without a hit on a hero end it)
    tower_aggression, tower_growth   see towers.py
    free_approach         true: a unit walking up to a structure heads for the nearest
                          neighbouring cell that is not taken by a unit its team can see
    farming               {"mode"}: who is paid a dying minion's gold (its xp is always split
                          within the share radius):
                            shared     the heroes within the share radius, split;
                            proximity  the heroes that have it in basic attack range, split;
                            precision  the hero that dealt the killing blow, or nobody.
                          In every mode observations show the attack timing of minions and
                          towers and the damage of projectiles, and `attack_once` is an order.
    minion_growth         {"interval_ticks", "max_steps", "damage_pct", "gold", "hp": {kit: n}}:
                          minions that spawn later have more hp, damage and gold
    siege_minions         {"kit", "first_tick", "every_waves", "structure_damage_pct", "gold"}: one
                          more minion per lane in some waves; towers choose it before other minions
    structure_growth      {"interval_ticks", "max_steps"}: every step adds the `..._per_minute` numbers of
                          a structure's kit to its Plating and Insulation. Needs `resistances`.
    inhibitor             {"respawn_ticks"}: one structure per team that comes back; see structures.py
    super_minions         {"kit", "structure_damage_pct", "gold", "hp_per_step", "interval_ticks",
                          "max_steps"}: see structures.py. Needs `inhibitor`.
    resistances, mana, shop   see combat.py and shop.py
    hero_kits             {"rank_levels", "ultimate_levels", "spell_growth_pct"}: hero kits with a passive and
                          four abilities of three ranks; see kits.py. Needs `shop`, `mana` and `visible_stats`.
    visible_stats         true: heroes in sight show every current statistic and buff, and the last sighting
                          of a hero is remembered with them (hero_stats.py). Needs `shop`.

Rules without a `mechanics` block behave, hash and replay exactly as engine 0.1.0; a ruleset
with one is engine 0.2.0, 0.3.0 with `farming`, 0.4.0 with minion or combat mechanics, 0.5.0 with any of
`ruleset.DEFENCE_MECHANICS`, 0.6.0 with any of `ruleset.TOWER_MECHANICS` and 0.7.0 with `hero_kits` (see `ruleset.engine_version_for`).
"""
from __future__ import annotations

from . import combat, towers
from .grid import in_range
from .ruleset import STRUCTURES, effective_stats

FIELDS = {
    "structure_resistance": {"radius": (0.5, 20), "damage_taken_pct": (0, 100)},
    "tower_ramp": {"pct_per_hit": (1, 1000), "max_bonus_pct": (1, 10000),
                   "reset_ticks": (1, 100000)},
    "farming": {"mode": ("shared", "proximity", "precision")},
    "minion_growth": {"interval_ticks": (1, 100000), "max_steps": (0, 1000), "damage_pct": (0, 1000),
                      "gold": (0, 1000), "hp": dict},
    "siege_minions": {"kit": str, "first_tick": (0, 1000000), "every_waves": (1, 1000),
                      "structure_damage_pct": (100, 1000), "gold": (0, 10000)},
    "structure_growth": {"interval_ticks": (1, 100000), "max_steps": (0, 1000)},
    "inhibitor": {"respawn_ticks": (100, 1000000)},
    "super_minions": {"kit": str, "structure_damage_pct": (100, 1000), "gold": (0, 10000),
                      "hp_per_step": (0, 10000), "interval_ticks": (1, 100000), "max_steps": (0, 1000)},
    "tower_aggression": {"protect_range": (0.5, 20), "cancelled_attack": ("cooldown_runs", "ready_again")},
    "tower_growth": {"interval_ticks": (1, 100000), "max_steps": (0, 1000), "damage": (0, 10000)},
    "hero_kits": {"rank_levels": list, "ultimate_levels": list, "spell_growth_pct": (0, 100)},
    **combat.FIELDS,
}
OPTIONAL = {"tower_ramp": {"scope": ("one_hero", "any_hero")}, "tower_aggression": {"minion_damage_pct": (1, 100)}}
FARMING_MODES = FIELDS["farming"]["mode"]
FLAGS = ("free_approach", "resistances", "visible_stats")
NAMES = tuple(FIELDS) + FLAGS


def _number(v, whole) -> bool:
    return isinstance(v, int if whole else (int, float)) and not isinstance(v, bool)


def validate(raw) -> dict:
    """The enabled mechanics of a `mechanics` block. Raises ValueError on anything unclear."""
    if not isinstance(raw, dict):
        raise ValueError("rules.match.mechanics must be an object")
    out = {}
    for name, spec in raw.items():
        if name not in NAMES:
            raise ValueError("unknown mechanic %r (known: %s)" % (name, ", ".join(NAMES)))
        if spec is None or spec is False:
            continue
        if name in FLAGS:
            if spec is not True:
                raise ValueError("%s must be true or false" % name)
            out[name] = True
            continue
        want = FIELDS[name]
        if isinstance(spec, dict):
            want = {**want, **{k: v for k, v in OPTIONAL.get(name, {}).items() if k in spec}}
        if not isinstance(spec, dict) or set(spec) != set(want):
            raise ValueError("%s needs exactly: %s" % (name, ", ".join(want)))
        for key, limits in want.items():
            if limits is list:          # hero levels for ranks 1, 2 and 3
                if not isinstance(spec[key], list) or len(spec[key]) != 3 or not all(
                        _number(n, True) and n >= 1 for n in spec[key]) or spec[key] != sorted(spec[key]):
                    raise ValueError("%s.%s needs three rising levels" % (name, key))
                continue
            if limits is str or limits is dict:
                if not isinstance(spec[key], limits) or limits is dict and not all(
                        _number(n, True) and n >= 0 for n in spec[key].values()):
                    raise ValueError("%s.%s is unclear" % (name, key))
                continue
            if isinstance(limits[0], str):
                if spec[key] not in limits:
                    raise ValueError("%s.%s must be one of: %s" % (name, key, ", ".join(limits)))
                continue
            low, high = limits
            if not _number(spec[key], key not in ("radius", "protect_range")) or not low <= spec[key] <= high:
                raise ValueError("%s.%s must be a number from %s to %s" % (name, key, low, high))
        out[name] = dict(spec)
    for name, needs in (("structure_growth", "resistances"), ("super_minions", "inhibitor"),
                        ("tower_growth", "resistances"), ("visible_stats", "shop"), ("hero_kits", "shop"),
                        ("hero_kits", "mana"), ("hero_kits", "visible_stats")):
        if name in out and needs not in out:
            raise ValueError("%s needs %s" % (name, needs))
    return out


class Mechanics:
    def __init__(self, raw):
        on = self.on = validate(raw) if raw is not None else {}
        self.resist = on.get("structure_resistance")
        self.ramp = on.get("tower_ramp")
        self.any_hero = self.ramp is not None and self.ramp.get("scope") == "any_hero"
        self.aggression = on.get("tower_aggression")
        self.tower_growth = on.get("tower_growth")
        self.farming = on["farming"]["mode"] if "farming" in on else None
        self.free_approach = bool(on.get("free_approach"))
        self.growth = on.get("minion_growth")
        self.siege = on.get("siege_minions")
        self.super = on.get("super_minions")
        self.hardening = on.get("structure_growth")
        self.reach2 = round(self.resist["radius"] * 2) if self.resist else 0

    def composition(self, tick, waves) -> list:
        """Minions of the wave that starts at `tick`."""
        out, s = list(waves["composition"]), self.siege
        if s is not None and tick >= s["first_tick"]:
            first = waves["first_tick"]
            skipped = max(0, -((first - s["first_tick"]) // waves["interval_ticks"]))
            if ((tick - first) // waves["interval_ticks"] - skipped) % s["every_waves"] == 0:
                out.append(s["kit"])
        return out

    def minion(self, tick, kit, eco) -> tuple:
        """(extra state, modifiers) of a minion that spawns now; fixed for its whole life."""
        extra, mods, g = {}, [], self.growth
        if self.super is not None and kit == self.super["kit"]:       # its own growth: hp only
            s = self.super
            steps = min(s["max_steps"], tick // s["interval_ticks"])
            return {"super": True, "bounty": s["gold"]}, [{"stat": "max_hp", "add": s["hp_per_step"] * steps}]
        siege = self.siege is not None and kit == self.siege["kit"]
        if siege:
            extra = {"siege": True, "bounty": self.siege["gold"]}
        if g is not None:
            steps = min(g["max_steps"], tick // g["interval_ticks"])
            extra.setdefault("bounty", eco["minion_gold"] + g["gold"] * steps)
            mods = [{"stat": "max_hp", "add": g["hp"].get(kit, 0) * steps},
                    {"stat": "damage_pct", "add": g["damage_pct"] * steps}]
        return extra, mods

    def hardened(self, tick) -> int:
        """Growth steps of the structures' resistances at `tick`."""
        g = self.hardening
        return 0 if g is None else min(g["max_steps"], tick // g["interval_ticks"])

    def tower_bonus(self, sim, u) -> dict:
        """What growth adds to the base damage of a tower attack launched now; {} for other units."""
        g = self.tower_growth
        if g is None or u.kind != "tower":
            return {}
        return {"add": g["damage"] * min(g["max_steps"], sim.tick // g["interval_ticks"])}

    def paid(self, sim, v, near, there, killer) -> list:
        """Heroes that split the gold of the dead minion `v`: `near` are those within the share
        radius, `there` all that count as living, `killer` the unit that dealt the last hit."""
        if self.farming == "precision":
            return [killer] if killer is not None and killer.kind == "hero" else []
        if self.farming == "proximity":
            return [h for h in there if sim.kits[h.kit]["basic"] and in_range(
                h.pos, v.pos, sim.kits[h.kit]["abilities"][sim.kits[h.kit]["basic"]]["r2"])]
        return near

    def view_attack(self, sim, u, out) -> None:
        """Attack timing of a minion, tower or neutral guard, for teams that see it."""
        basic = sim.kits[u.kit]["basic"]
        if self.farming is None or basic is None:
            return
        out["max_hp"] = effective_stats(u, sim.kits[u.kit], sim.tick)["max_hp"]
        out["target"] = u.order["target"] if u.order is not None \
            and u.order["kind"] == "attack" else None
        out["windup_left"] = None if u.windup is None else max(0, u.windup["done"] - sim.tick)
        out["ready_in"] = max(0, u.ready[basic] - sim.tick)
        if u.stun_until > sim.tick:
            out["stun"] = u.stun_until - sim.tick
        if u.kind == "minion" and "bounty" in u.m:
            out["gold"] = u.m["bounty"]
            out["damage_pct"] = effective_stats(u, sim.kits[u.kit], sim.tick)["damage_pct"]

    def taken_pct(self, sim, v) -> int:
        """Share of incoming damage a unit takes, from the state at the start of the tick."""
        if self.resist is None or v.kind not in STRUCTURES:
            return 100
        units, (x, y), limit = sim.units, v.pos, self.reach2 ** 2 // 4     # in_range, without calls: runs often
        for uid in sim.order_ids:
            u = units[uid]
            if u.kind == "minion" and u.alive and u.team != v.team:
                dx, dy = u.pos[0] - x, u.pos[1] - y
                if dx * dx + dy * dy <= limit:
                    return 100
        return self.resist["damage_taken_pct"]

    def ramp_pct(self, sim, tower, hero_id) -> int:
        """Damage percentage of this tower's next hit on that hero."""
        if self.ramp is None or tower.kind != "tower":
            return 100
        last = tower.m.get("ramp")
        if last is None or last[0] != hero_id and not self.any_hero or sim.tick - last[2] > self.ramp["reset_ticks"]:
            return 100
        return 100 + min(self.ramp["max_bonus_pct"], self.ramp["pct_per_hit"] * last[1])

    def hit(self, sim, src, v, amount) -> int:
        """Final amount of one landing hit; also counts a tower's consecutive hits."""
        if self.ramp is not None and src is not None and src.kind == "tower":
            pct = self.ramp_pct(sim, src, v.id) if v.kind == "hero" else 100
            if v.kind == "hero":
                src.m["ramp"] = [v.id, src.m["ramp"][1] + 1 if pct > 100 else 1, sim.tick]
                amount = amount * pct // 100
            elif not self.any_hero:
                src.m["ramp"] = None
            if v.kind == "minion" and self.aggression is not None:
                amount = amount * self.aggression.get("minion_damage_pct", 100) // 100
        if v.kind in STRUCTURES and src is not None and src.kind == "minion":
            special = self.siege if "siege" in src.m else self.super if "super" in src.m else None
            if special is not None:
                amount = amount * special["structure_damage_pct"] // 100
        pct = self.taken_pct(sim, v)
        return amount if pct == 100 else amount * pct // 100

    def view(self, sim, u, out) -> None:
        """Current state of a structure for observations. Public, like `vulnerable`."""
        if self.resist is not None and u.kind in STRUCTURES:
            out["damage_taken_pct"] = self.taken_pct(sim, u)

    def view_tower(self, sim, u, out) -> None:
        """For teams that see the tower: its base damage, and the hero its next hit is stronger against."""
        if u.kind == "tower" and self.tower_growth is not None:
            kit = sim.kits[u.kit]
            out["damage"] = self.tower_bonus(sim, u)["add"] + sum(
                e["amount"] for e in kit["abilities"][kit["basic"]]["effects"] if e["type"] == "damage")
        if u.kind == "tower" and self.any_hero:
            last = u.m.get("ramp")
            left = 0 if last is None else max(0, last[2] + self.ramp["reset_ticks"] - sim.tick)
            out["next_hit"] = {"damage_pct": self.ramp_pct(sim, u, None), "ticks_left": left}
            return
        last = u.m.get("ramp") if self.ramp is not None and u.kind == "tower" else None
        if last is not None:
            pct = self.ramp_pct(sim, u, last[0])
            if pct > 100:
                out["next_hit"] = {"unit": last[0], "damage_pct": pct}


def rules_lines(cfg) -> list:
    """What agents are told: the mechanical rule and nothing about its use."""
    mech = Mechanics(cfg.get("mechanics"))
    L = []
    if mech.resist is not None:
        r = mech.resist
        L.append("- Structure resistance: a hit on a tower or core deals %d%% of its damage "
                 "(rounded down), whoever dealt it, unless at least one living minion of the "
                 "other team is within %g cells of the structure when the hit lands. This is "
                 "checked for every hit from the positions and living units at the start of "
                 "that tick, so it changes on the tick after a minion dies, enters or leaves. "
                 "damage_taken_pct is the current value of each structure and is public."
                 % (r["damage_taken_pct"], r["radius"]))
    if mech.any_hero:
        r = mech.ramp
        L.append("- Tower damage: a tower's hit on a hero deals 100%% of the tower's base damage plus %d percentage "
                 "points for each hit on a hero before it, at most %d%%. The count goes on when the tower changes to "
                 "another hero, and hits on minions leave it as it is; it starts again at 100%% when the tower has "
                 "not hit any hero for more than %d ticks. Minions take %d%%. next_hit on a tower you see "
                 "gives the percentage for its next hit on a hero (damage_pct) and in how many ticks the count ends "
                 "(ticks_left)." % (r["pct_per_hit"], 100 + r["max_bonus_pct"], r["reset_ticks"],
                                       (mech.aggression or {}).get("minion_damage_pct", 100)))
    elif mech.ramp is not None:
        r = mech.ramp
        L.append("- Tower damage: each consecutive hit of one tower on the same hero deals %d "
                 "percentage points more of the tower's base damage than the one before (the "
                 "first deals 100%%, at most %d%%). It starts again at 100%% when the tower hits "
                 "any other unit or has not hit that hero for more than %d ticks. next_hit on a "
                 "tower you see names the hero and the percentage while it is above 100."
                 % (r["pct_per_hit"], 100 + r["max_bonus_pct"], r["reset_ticks"]))
    L += towers.rules_lines(mech)
    if mech.free_approach:
        L.append("- A unit ordered to attack a tower or core that is out of its range walks to "
                 "the neighbouring cell of the structure that is nearest to it and not occupied "
                 "by a unit its team sees (the nearest one if all are occupied).")
    return L                    # farming is stated with the other bounties (match_text)

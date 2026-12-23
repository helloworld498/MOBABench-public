"""Optional combat rules of a match: resistances, item attributes, mana and critical hits.

Each part has its own switch in `rules.match.mechanics`:

    resistances  true: damage is kinetic (reduced by Plating), energy (Insulation) or pure
    mana         {"max_pct_per_level", "regen_pct_per_level", "base_restore_pct"}: kits with a
                 `mana` entry pay for abilities; kits without one do not
    shop         {"max_slots", "sell_pct", "crit_luck"}: components, completed items with attributes
                 and effects, selling and item activation (see shop.py). Needs `resistances`.
                 crit_luck "independent": every hero has its own random stream. "mirrored", for
                 controlled comparisons only: the heroes in one place of both teams' lists share one.

Order of one hit, every step rounded down:
    1  (base x damage bonus + force_pct x Force + flux_pct x Flux) / 100, fixed when the windup ends
    2  critical hit
    3  tower ramp, siege bonus and structure resistance (mechanics.py)
    4  percentage effects of items (attacker's, then victim's reduction of critical hits)
    5  resistance after penetration (first the share an effect ignores, `penetration_pct`, then Breach or
       Disruption): x 1000 / (1000 + 10 x effective resistance)
    6  the victim's temporary reductions, then its shield, then hp.
Damage added to a basic attack by an item (`effect`) or by the kit (`added_damage` of the basic attack,
`next_attack_damage` of another ability) is a hit of its own: never critical, triggers no item effect.
"""
from __future__ import annotations

import hashlib

from .ruleset import STRUCTURES, effective_stats

ATTRIBUTES = ("force", "flux", "tempo", "precision", "breach", "disruption", "plating",
              "insulation", "recovery")
TEMPO_CAP = 200
CRIT_PCT = 175
DAMAGE_TYPES = ("kinetic", "energy", "pure")
RESISTED_BY = {"kinetic": "plating", "energy": "insulation"}
FIELDS = {
    "mana": {"max_pct_per_level": (0, 1000), "regen_pct_per_level": (0, 1000),
             "base_restore_pct": (0, 100)},
    "shop": {"max_slots": (1, 20), "sell_pct": (0, 100), "crit_luck": ("independent", "mirrored")},
}


def roll(seed: int, tick: int, stream: str) -> int:
    """0-99, the same in every run with the same seed; streams are independent of each other."""
    digest = hashlib.sha256(("%d:%d:%s" % (seed, tick, stream)).encode("utf-8")).digest()
    return int.from_bytes(digest[:8], "big") % 100


class Combat:
    def __init__(self, on: dict, items: dict):
        self.resist = bool(on.get("resistances"))
        self.mana = on.get("mana")
        self.shop = on.get("shop")
        self.items = items
        self.streams = {}             # hero id -> random stream of its critical hits
        if self.shop and not self.resist:
            raise ValueError("the shop needs resistances: its items change them")

    # ---------------------------------------------------------------- state
    def setup(self, sim, u) -> None:
        """Extra match state of a hero; only for the parts that are on."""
        if self.shop:
            self.streams[u.id] = u.id if self.shop["crit_luck"] == "independent" else "seat %d" % [
                i for i in sim.hero_ids if sim.units[i].team == u.team].index(u.id)
            u.m["fx"] = {}            # temporary effects of items
            u.m["item_ready"] = {}    # item id -> tick; survives selling and death
            u.m["swing"] = 0          # hundredths of a tick carried to the next attack
        if self.uses_mana(sim, u):
            u.m["mana"] = self.max_mana(sim, u) * 1000

    def uses_mana(self, sim, u) -> bool:
        return self.mana is not None and sim.kits[u.kit]["mana"] is not None

    def max_mana(self, sim, u) -> int:
        steps = u.m["level"] - 1
        return sim.kits[u.kit]["mana"]["max"] * (100 + self.mana["max_pct_per_level"] * steps) // 100

    def tick_hero(self, sim, u, in_base) -> None:
        if "mana" not in u.m:
            return
        full = self.max_mana(sim, u) * 1000
        tps = sim.rules["ticks_per_second"]
        gain = sim.kits[u.kit]["mana"]["regen"] * 10 * (
            100 + self.mana["regen_pct_per_level"] * (u.m["level"] - 1)) // tps
        if in_base:
            gain += full * self.mana["base_restore_pct"] // 100 // tps
        u.m["mana"] = min(full, u.m["mana"] + gain)

    def respawned(self, sim, u) -> None:
        if "mana" in u.m:
            u.m["mana"] = self.max_mana(sim, u) * 1000
        if self.shop:
            u.m["fx"] = {}
            u.m.pop("haste", None)

    def affordable(self, u, ab) -> bool:
        return "mana" not in (u.m or {}) or u.m["mana"] >= ab["mana"] * 1000

    def effect(self, u, kind):
        """The effect of this type among the unit's items, or None. Completed items are unique."""
        if self.shop and u is not None and u.kind == "hero":
            for iid in u.m["items"]:
                e = self.items[iid].get("effect")
                if e is not None and e["type"] == kind:
                    return e
        return None

    def attributes(self, sim, u) -> dict:
        out = dict.fromkeys(ATTRIBUTES, 0)
        for mod in u.mods:
            if mod["stat"] in out:
                out[mod["stat"]] += mod["add"]
        e = self.effect(u, "stacking_tempo")
        if e is not None:
            stacks = u.m["fx"].get("stacks")
            if stacks and stacks[1] > sim.tick:
                out["tempo"] += e["tempo"] * stacks[0]
        if u.m is not None and "bonuses" in u.m:
            out["recovery"] += u.m["bonuses"].get("recovery", 0)
        if u.m is not None and "rune" in u.m:
            for k, n in (sim.match.wilds.rune(u, sim.tick) or {}).items():
                if k in out:
                    out[k] += n
        if u.m is not None and "kit" in u.m:
            sim.match.hk.attributes(sim, u, out)
        out["tempo"] = min(TEMPO_CAP, out["tempo"])
        out["precision"] = min(100, out["precision"])
        return out

    def resistance10(self, sim, u, name, public=False) -> int:
        """Current Plating or Insulation in tenths; `public`: as enemies read it off the unit."""
        base = sim.kits[u.kit]["resist"]
        out = 0
        if base is not None:
            out = base[name] + base[name + "_per_level"] * ((u.m or {}).get("level", 1) - 1)
            if u.kind in STRUCTURES:
                out += base[name + "_per_minute"] * sim.match.mech.hardened(sim.tick)
        if u.m is not None and "bonuses" in u.m:
            out += 10 * u.m["bonuses"].get(name, 0)
        if u.m is not None and "armor" in u.m and u.m["armor"][1] > sim.tick:         # Ascension
            out += 10 * u.m["armor"][0]
        out += 10 * sum(m["add"] for m in u.mods if m["stat"] == name)
        hk = sim.match.hk
        if hk is None or u.m is None:
            return out
        return max(0, out + (hk.resist10(sim, u, name, public) if "kit" in u.m else 0))

    # ------------------------------------------------------ starting an ability
    def start(self, sim, u, ab) -> tuple:
        """(cooldown, windup) of an ability started now; pays its mana."""
        cooldown, windup = ab["cooldown"], ab["windup"]
        if u.m is not None and "mana" in u.m:
            u.m["mana"] = max(0, u.m["mana"] - ab["mana"] * 1000)
        if not self.shop or u.kind != "hero":
            return cooldown, windup
        a = self.attributes(sim, u)
        if ab["basic"]:
            if a["tempo"]:
                exact = cooldown * 10000 // (100 + a["tempo"]) + u.m["swing"]
                cooldown, u.m["swing"] = max(1, exact // 100), exact % 100
                windup = windup * 100 // (100 + a["tempo"])
            else:
                u.m["swing"] = 0
        else:
            if sim.match.hk is None:
                cooldown = cooldown * 100 // (100 + a["recovery"])
            else:                       # to the nearest tick
                cooldown = self.recovered(cooldown, a["recovery"])
            e = self.effect(u, "after_cast_hit")
            if e is not None:
                u.m["fx"]["charged"] = sim.tick + e["ticks"]
            if ab["next_attack"] is not None:
                u.m["fx"]["empowered"] = [ab["id"], sim.tick + ab["next_attack"]["ticks"]]
        return cooldown, windup

    @staticmethod
    def recovered(cooldown, recovery) -> int:
        return (200 * cooldown + 100 + recovery) // (2 * (100 + recovery))

    def attack_timing(self, sim, u, ab) -> tuple:
        """(cooldown, windup) in ticks a basic attack has now, without starting one."""
        tempo = self.attributes(sim, u)["tempo"]
        return ab["cooldown"] * 100 / (100 + tempo), ab["windup"] * 100 // (100 + tempo)

    # ------------------------------------------------------------- hits
    def snapshot(self, sim, u, ab) -> dict:
        """Everything about the user that fixes the numbers of an ability, when its windup ends."""
        a = self.attributes(sim, u)
        power = {"pct": effective_stats(u, sim.kits[u.kit], sim.tick)["damage_pct"],
                "force": a["force"], "flux": a["flux"], "breach": a["breach"],
                "disruption": a["disruption"], **sim.match.mech.tower_bonus(sim, u),
                **({} if sim.match.neutrals is None else {"cast": sim.tick}),
                "crit": bool(ab["basic"] and a["precision"]
                             and roll(sim.seed, sim.tick, self.streams[u.id]) < a["precision"])}
        return power if u.m is None or "kit" not in u.m else sim.match.hk.snapshot(sim, u, ab, power)

    @staticmethod
    def amount(base, e, power, bonus=True) -> int:
        total = base * (power["pct"] if bonus else 100) + e["force_pct"] * power["force"] + e["flux_pct"] * power["flux"]
        for name, pct in e.get("scales", ()):           # of ranked kits; Plating is in tenths
            total += pct * power[name] // (10 if name == "plating" else 1)
        return total // 100

    def strike(self, e, power, target_kind) -> tuple:
        """(amount, critical) of a damage effect on a unit of that kind."""
        amount = self.amount(e["amount"] + power.get("add", 0), e, power)
        if power["crit"] and target_kind not in STRUCTURES:
            return amount * CRIT_PCT // 100, True
        return amount, False

    def added_hits(self, sim, u, ab, tgt, power) -> list:
        """[(amount, {"item": id} or {"added_by": ability id})] of energy damage added to a basic
        attack that landed."""
        out = []
        if not self.shop or u.kind != "hero" or not ab["basic"] or tgt.kind in STRUCTURES:
            return out
        if ab["added_flux_pct"]:
            out.append((ab["added_flux_pct"] * power["flux"] // 100, {"added_by": ab["id"]}))
        charge = u.m["fx"].pop("empowered", None)
        if charge is not None and charge[1] > sim.tick:
            pct = sim.kits[u.kit]["abilities"][charge[0]]["next_attack"]["flux_pct"]
            out.append((pct * power["flux"] // 100, {"added_by": charge[0]}))
        e = self.effect(u, "attack_damage")
        if e is not None:
            out.append((e["base"] + e["flux_pct"] * power["flux"] // 100, {"item": e["item"]}))
        e = self.effect(u, "after_cast_hit")
        if e is not None and u.m["fx"].get("charged", 0) > sim.tick \
                and u.m["item_ready"].get(e["item"], 0) <= sim.tick:
            out.append((e["base"] + e["flux_pct"] * power["flux"] // 100, {"item": e["item"]}))
            u.m["item_ready"][e["item"]] = sim.tick + e["cooldown_ticks"]
            del u.m["fx"]["charged"]
        if sim.match.neutrals is not None:
            asc = sim.match.neutrals.asc
            out.append((asc.charge(sim, u, tgt), {"ascension": asc.id}))
        return [hit for hit in out if hit[0] > 0]

    def reduce(self, sim, src, v, amount, info, hp_before) -> int:
        """Steps 4 to 6 (without the shield) for one hit; `hp_before`: hp at the start of the tick."""
        kind, power = info["type"], info["power"]
        if kind == "energy" and v.kind == "hero":
            e = self.effect(src, "healthy_target")
            if e is not None and hp_before * 100 > e["above_pct"] * self._max_hp(sim, v):
                amount = amount * (100 + e["damage_pct"]) // 100
        if info["crit"]:
            e = self.effect(v, "critical_guard")
            if e is not None:
                amount = amount * (100 - e["reduce_pct"]) // 100
        name = RESISTED_BY.get(kind)
        if self.resist and name is not None:
            pen = power["breach"] if kind == "kinetic" else power["disruption"]
            if kind == "kinetic" and self.shop and src is not None and src.kind == "hero":
                mark = src.m["fx"].get("marks", {}).get(v.id)
                e = self.effect(src, "low_target_breach")
                if e is not None and mark is not None and mark > sim.tick:
                    pen += e["breach"]
            resist = self.resistance10(sim, v, name) * (100 - info.get("ignores_pct", 0)) // 100
            amount = amount * 1000 // (1000 + max(0, resist - 10 * pen))
        if self.shop and v.kind == "hero" and kind == "energy":
            guard = v.m["fx"].get("guard")
            if guard and guard[1] > sim.tick:
                amount = amount * (100 - guard[0]) // 100
        return amount

    def landed(self, sim, src, v, info) -> None:
        """Effects that a hit switches on for its dealer. Added damage never does."""
        if not self.shop or src is None or src.kind != "hero" or not src.alive or info["added"]:
            return
        fx, tick = src.m["fx"], sim.tick
        e = self.effect(src, "low_target_breach")
        if e is not None and v.kind == "hero" and 0 < v.hp \
                and v.hp * 100 < e["below_pct"] * self._max_hp(sim, v):
            fx.setdefault("marks", {})[v.id] = tick + e["ticks"]
        if not info["basic"]:
            return
        e = self.effect(src, "stacking_tempo")
        if e is not None:
            old = fx.get("stacks")
            count = old[0] if old and old[1] > tick else 0
            fx["stacks"] = [min(e["max_stacks"], count + 1), tick + e["ticks"]]
        e = self.effect(src, "critical_haste")
        if e is not None and info["crit"]:
            src.m["haste"] = [e["speed_mc"], tick + e["ticks"]]

    @staticmethod
    def _max_hp(sim, v) -> int:
        return effective_stats(v, sim.kits[v.kit], sim.tick)["max_hp"]

    # ------------------------------------------------------------- views
    def _tenths(self, sim, u, name, public=False):
        value = self.resistance10(sim, u, name, public)
        return value // 10 if value % 10 == 0 else value / 10

    def view_resist(self, sim, u, out) -> None:
        """Current Plating and Insulation of a unit that is not a hero, where its kit has them."""
        if self.resist and sim.kits[u.kit]["resist"] is not None:
            for name in ("plating", "insulation"):
                out[name] = self._tenths(sim, u, name)

    def view(self, sim, u, out, own, stats=False) -> None:
        """What a team that sees this hero reads off it; `own`: also its private numbers; `stats`: also its
        attributes and basic attack."""
        tick = sim.tick
        if "mana" in u.m:
            out["mana"], out["max_mana"] = u.m["mana"] // 1000, self.max_mana(sim, u)
        if self.resist:
            for name in ("plating", "insulation"):
                out[name] = self._tenths(sim, u, name, public=not own)
        if self.shop:
            guard = u.m["fx"].get("guard")
            if guard and guard[1] > tick:
                out["energy_reduction"] = {"pct": guard[0], "ticks_left": guard[1] - tick}
        if not (own or stats) or not self.shop:
            return
        a = self.attributes(sim, u)
        out["attributes"] = {k: a[k] for k in ATTRIBUTES if k not in RESISTED_BY.values()}
        kit = sim.kits[u.kit]
        if kit["basic"]:
            ab = kit["abilities"][kit["basic"]]
            power = {"pct": effective_stats(u, kit, tick)["damage_pct"], "force": a["force"], "flux": a["flux"]}
            cooldown, windup = self.attack_timing(sim, u, ab)
            out["basic_attack"] = {
                "damage": sum(self.amount(e["amount"], e, power) for e in ab["effects"]
                              if e["type"] == "damage"),
                "cooldown_ticks": round(cooldown, 2), "windup_ticks": windup}
            if sim.match.hk is not None:
                out["basic_attack"]["range"] = sim.match.hk.ability(sim, u, ab)["r2"] / 2
        if not own:
            return
        out["item_cd"] = {i: max(0, u.m["item_ready"].get(i, 0) - tick) for i in u.m["items"]
                          if self.items[i].get("effect", {}).get("cooldown_ticks")}

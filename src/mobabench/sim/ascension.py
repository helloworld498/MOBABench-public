"""Ascension: the permanent team passive given by the two Convergence variants a team captured.

One effect per combination, all numbers in `objectives.convergence.ascension.combinations`; a combination
that is missing or null gives nothing. Only one team can achieve Ascension in a match.

What happens in a tick is collected first (`hit`, `gave`, `cast`) and answered once in `finish`, after
damage, heals and deaths, so the order of units cannot matter and no effect can set off another one.
Only `spellguard`, `incoming`, `control` and `charge` act while abilities resolve.

State of a hero of that team, in u.m:
    asc    {"cd": ready ticks, kept through death; "calm", "fight": last damage, last hero damage; the rest temporary}
    armor  [Plating and Insulation, until]; quick [speed_mc, until]: read by combat.py and ruleset.py
"""
from __future__ import annotations

from .ruleset import STRUCTURES, effective_stats

LASTING = 10 ** 9           # end of a shield that stays until it is used up
SUPPORT = "Giving another hero of the team a heal or shield with an ability"
# id -> (name, fields, text)
EFFECTS = {
    "warforged": ("Warforged", ("resistance", "ticks", "max_stacks", "every_ticks"),
        "damage to an enemy hero gives +{resistance} Plating and Insulation, up to {max_stacks} times, at most once "
        "per {every_ticks} ticks; each time all of it lasts {ticks} ticks from then."),
    "bloodfire": ("Bloodfire", ("heal_pct", "area_heal_pct"),
        "heals the dealer for {heal_pct}% of the damage it deals to enemy heroes, {area_heal_pct}% for damage of an "
        "area (field): the amount of attack_hit, after Plating and Insulation, with what a shield absorbs and "
        "what exceeds the victim's hp."),
    "wildfire": ("Wildfire", ("speed_mc", "ticks", "max_stacks", "every_ticks"),
        "damage to an enemy hero gives +{speed_mc} speed_mc, up to {max_stacks} times, at most once per "
        "{every_ticks} ticks; each time all of it lasts {ticks} ticks from then."),
    "chain_reaction": ("Chain Reaction", ("cooldown_less_ticks", "internal_cooldown_ticks"),
        "damaging an enemy hero with an ability shortens the running cooldowns of the hero's other basic abilities "
        "by {cooldown_less_ticks} ticks; once per cast, then not for {internal_cooldown_ticks} ticks."),
    "radiance": ("Radiance", ("damage", "max_hp_pct", "ticks", "recipient_cooldown_ticks"),
        SUPPORT + " gives the recipient a charge for {ticks} ticks: its next basic attack that hits a unit other "
        "than a structure deals {damage} + {max_hp_pct}% of the recipient's maximum hp more energy damage. Then not "
        "for the same recipient for {recipient_cooldown_ticks} ticks."),
    "adamant": ("Adamant", ("calm_ticks", "shield_max_hp_pct"),
        "a hero that has taken no damage for {calm_ticks} ticks has a shield of {shield_max_hp_pct}% of its maximum "
        "hp, which stays until it is used up and is full again after {calm_ticks} ticks without damage."),
    "juggernaut": ("Juggernaut", ("cells", "control_resist_pct", "resistance", "ticks", "internal_cooldown_ticks"),
        "walking {cells} cells (a diagonal step counts 1.414; dashes, recall and respawn count nothing; standing "
        "still loses nothing) gives +{resistance} Plating and Insulation for {ticks} ticks, during which stuns that "
        "begin are {control_resist_pct}% shorter and slows that are applied {control_resist_pct}% weaker. Cooldown "
        "{internal_cooldown_ticks} ticks, in which steps do not count."),
    "spellguard": ("Spellguard", ("internal_cooldown_ticks",),
        "blocks the next hostile ability that would affect the hero: all effects of that cast on this hero, for a "
        "field as long as it lasts, but not for one that has already affected the hero. Not basic attacks and "
        "ultimates; abilities of objectives are blocked too. Of several on one tick it blocks one: slowing fields "
        "first, then areas of objectives, then aimed abilities by id of the caster, then fields that damage. Back after {internal_cooldown_ticks} ticks."),
    "sanctuary": ("Sanctuary", ("resistance", "ticks"),
        SUPPORT + " gives the recipient +{resistance} Plating and Insulation for {ticks} ticks from then, never "
        "added up."),
    "second_wind": ("Second Wind", ("regen_pct_x100", "combat_regen_pct_x100", "combat_ticks"),
        "a hero restores {regen}% of its maximum hp per second on ticks on which it walks and is not blocked, "
        "{combat_regen}% if it damaged an enemy hero or was damaged by one in the last {combat_ticks} ticks."),
    "lifebloom": ("Lifebloom", ("missing_hp_pct", "ultimate_missing_hp_pct", "internal_cooldown_ticks"),
        "starting a basic ability restores {missing_hp_pct}% of the hero's missing hp, not again for "
        "{internal_cooldown_ticks} ticks; starting an ultimate {ultimate_missing_hp_pct}%, always."),
    "resurgence": ("Resurgence", ("support_below_pct", "support_pct", "shield_below_pct", "shield_max_hp_pct",
                                  "shield_ticks", "internal_cooldown_ticks"),
        "heals and shields that abilities give to a hero below {support_below_pct}% hp are {support_pct}% larger. A "
        "hero that is below {shield_below_pct}% hp after a tick's damage and has no larger shield gets one of "
        "{shield_max_hp_pct}% of its maximum hp for {shield_ticks} ticks. Cooldown {internal_cooldown_ticks} ticks."),
    "phase_shift": ("Phase Shift", ("speed_mc", "ticks", "internal_cooldown_ticks"),
        "starting an ability gives +{speed_mc} speed_mc for {ticks} ticks, in which the hero walks through other "
        "units (it steps to the next free cell of its way once it has the movement for all cells up to there; it "
        "cannot stop on another unit; walls block as always). Cooldown {internal_cooldown_ticks} ticks."),
    "tailwind": ("Tailwind", ("speed_mc", "ticks", "recipient_cooldown_ticks"),
        SUPPORT + " gives both +{speed_mc} speed_mc for {ticks} ticks. Then not with the same recipient for "
        "{recipient_cooldown_ticks} ticks."),
    "divine_circuit": ("Divine Circuit", ("mana_pct", "cooldown_less_ticks", "shield_max_hp_pct", "shield_ticks",
                                          "internal_cooldown_ticks"),
        SUPPORT + " restores {mana_pct}% of its own maximum mana to the caster and to each recipient, or gives one without mana a "
        "shield of {shield_max_hp_pct}% of its maximum hp for {shield_ticks} ticks, and shortens the caster's running "
        "cooldowns of basic abilities by {cooldown_less_ticks} ticks. Cooldown {internal_cooldown_ticks} ticks per "
        "caster."),
}


def validate(combinations, variants) -> dict:
    """The combinations that are on. Raises ValueError on anything unclear."""
    for key, p in combinations.items():
        parts = key.split("+")
        if parts != sorted(set(parts)) or set(parts) - set(variants):
            raise ValueError("a combination lists known variants once, in alphabetical order: %r" % key)
        if p is None:
            continue
        if p.get("id") not in EFFECTS or set(p) != {"id", *EFFECTS[p["id"]][1]}:
            raise ValueError("combination %r: unknown effect or wrong numbers" % key)
        if any(type(n) is not int or n < 0 for k, n in p.items() if k != "id"):
            raise ValueError("combination %r: numbers must be whole and not negative" % key)
    return {k: p for k, p in combinations.items() if p}


def describe(p) -> str:
    more = {k[:-9]: "%g" % (p[k] / 100) for k in p if k.endswith("_pct_x100")}
    more = {k.replace("_pct", ""): v for k, v in more.items()}
    return "%s (%s): %s" % (EFFECTS[p["id"]][0], p["id"], EFFECTS[p["id"]][2].format(**p, **more))


def lines(combinations, kits, add_up=False) -> list:
    if not combinations:
        return []
    ultimates = sorted({ab["id"] for k in kits.values() for ab in k["abilities"].values() if ab["ultimate"]})
    return ["- Ascension effects, by the variants the team captured in any order. Permanent and for every hero of the "
            "team, dead or alive at the capture, in addition to the bonuses of the variants: %s"
            % " ".join("%s: %s" % (k, describe(p)) for k, p in combinations.items()),
            "- For all of them: a basic ability is an ability other than the basic attack and an ultimate (%s). Only "
            "damage of the hero's own basic attacks and abilities sets one off, not the damage that items or an "
            "Ascension add nor a burn; heals and shields for oneself do not count as given. No Ascension effect sets "
            "off another one. Their effects begin after damage, heals and deaths of the tick. Percentages of healing, "
            "shielding and Recovery do not change them. Death ends temporary effects and stacks, not their "
            "cooldowns. Their shields follow the rule for shields: %s. known_cooldowns does not "
            "take shortened cooldowns into account." % (
                "ultimates here: " + ", ".join(ultimates) if ultimates else "no ability here is an ultimate",
                "they add up with those of abilities" if add_up else "the larger one stays"),
            "- captured.ascension and captured.ascension_effect show both teams which team has which effect. Temporary "
            "effects and a Spellguard that is ready are listed in buffs of heroes you see, for enemies without ticks_left; ascension of your own "
            "team's heroes shows the state of their cooldown."]


class Ascension:
    def __init__(self, combinations):
        self.combinations = combinations
        self.team, self.p, self.id = None, None, None
        self.hk = None          # ranked hero kits (kits.py), whose shields add up
        self.restored = 0       # hp by second_wind, which has no events; for measurements only
        self._clear()

    def _clear(self) -> None:
        self.dealt = {}         # hero id -> {"single": n, "area": n, "casts": {(ability, cast tick)}}
        self.given = set()      # (caster id, recipient id)
        self.casts = set()      # (hero id, ability id)

    def begin(self, sim, team, variants) -> None:
        p = self.combinations.get("+".join(sorted(variants)))
        if p is None:
            return
        self.team, self.p, self.id = team, p, p["id"]
        for i in sim.hero_ids:
            if sim.units[i].team == team:
                m = sim.units[i].m
                m["asc"] = {"cd": 0, "calm": m["hurt"], "fight": max(m["hit_hero"], *m["hurt_by"].values(), -10 ** 6)}

    def reborn(self, sim, u) -> None:
        """A hero comes back: temporary effects are gone, its cooldown runs on."""
        if self.has(u):
            u.m["asc"] = {"cd": u.m["asc"]["cd"], "calm": u.m["hurt"], "fight": -10 ** 6}
            u.m.pop("armor", None), u.m.pop("quick", None)

    def has(self, u, effect=None) -> bool:
        return self.team is not None and u.team == self.team and u.kind == "hero" and (
            effect is None or self.id == effect)

    # ------------------------------------------------------------ what happens in a tick
    def hit(self, sim, src, v, ability, amount, area, info) -> None:
        """One hit of `amount` on `v`, whatever hp it had left: which of several hits kills must not matter."""
        if self.team is None or amount <= 0:
            return
        heroes = src is not None and src.kind == v.kind == "hero" and src.team != v.team
        if self.has(v):
            v.m["asc"]["calm"] = sim.tick
            if heroes:
                v.m["asc"]["fight"] = sim.tick
        if not heroes or not self.has(src):
            return
        src.m["asc"]["fight"] = sim.tick
        if info["added"] and "added_by" not in info["added"]:       # of an item, an Ascension or a burn
            return
        d = self.dealt.setdefault(src.id, {"single": 0, "area": 0, "casts": set()})
        d["area" if area else "single"] += amount
        if not info["basic"]:
            d["casts"].add((ability, info["power"]["cast"]))

    def gave(self, u, tgt) -> None:
        """An ability of `u` healed or shielded `tgt`."""
        if self.has(u) and self.has(tgt) and u.id != tgt.id:
            self.given.add((u.id, tgt.id))

    def cast(self, u, ab) -> None:
        if not ab["basic"] and self.has(u):
            self.casts.add((u.id, ab["id"]))

    def incoming(self, sim, tgt, size) -> int:
        """A heal or shield of an ability as `tgt` receives it."""
        if self.has(tgt, "resurgence") and tgt.hp * 100 < self.p["support_below_pct"] * self._full(sim, tgt):
            return size * (100 + self.p["support_pct"]) // 100
        return size

    def control(self, sim, v, n) -> int:
        """Ticks of a stun, or percent of a slow, that begins now."""
        if self.has(v, "juggernaut") and v.m.get("armor", (0, 0))[1] > sim.tick:
            return n * (100 - self.p["control_resist_pct"]) // 100
        return n

    def charge(self, sim, u, tgt) -> int:
        """Damage added to a basic attack of `u` that hit `tgt`; uses the charge up."""
        if not self.has(u, "radiance") or not u.alive or tgt.kind in STRUCTURES or u.m["asc"].pop("charge", 0) <= sim.tick:
            return 0
        return self.p["damage"] + self.p["max_hp_pct"] * self._full(sim, u) // 100

    # ------------------------------------------------------------------- spellguard
    def ready(self, sim, v) -> bool:
        return self.has(v, "spellguard") and v.m["asc"]["cd"] <= sim.tick

    def guards(self, sim, v, src, ability, seers=frozenset()) -> bool:
        """Does the guard of `v` block this ability of a hostile `src`? Uses it up."""
        ab = sim.kits[src.kit]["abilities"].get(ability)        # None: area damage of an objective
        if not self.ready(sim, v) or ab is not None and (ab["basic"] or ab["ultimate"]):
            return False
        v.m["asc"]["cd"] = sim.tick + self.p["internal_cooldown_ticks"]
        sim.emit("ability_blocked", sim.seers(v) | seers, unit=v.id, src=src.id, ability=ability)
        return True

    def guards_field(self, sim, v, f) -> bool:
        if v.id in f.get("spared", ()):
            return True
        if not self.has(v, "spellguard") or v.id in f.get("struck", ()):
            return False
        if not self.guards(sim, v, sim.units[f["src"]], f["ability"]):
            f["struck"] = sorted([*f.get("struck", ()), v.id])
            return False
        f["spared"] = sorted([*f.get("spared", ()), v.id])
        return True

    def felt(self, sim, v, fields) -> list:
        """Those of the fields around `v` that will affect it: `guards_field` without using the guard up."""
        out, ready = [], self.ready(sim, v)
        for f in fields:
            ab = sim.kits[sim.units[f["src"]].kit]["abilities"].get(f["ability"])
            if v.id in f.get("spared", ()):
                continue
            if ready and v.id not in f.get("struck", ()) and not (ab is not None and ab["ultimate"]):
                ready = False
                continue
            out.append(f)
        return out

    def guards_parry(self, sim, v, src) -> bool:
        """The stun that a parry stance of `src` gives the hero that attacked it."""
        stance = next((a for a, ab in sim.kits[src.kit]["abilities"].items()
                       if any(e["type"] == "parry" for e in ab["effects"] + ab.get("own", []))), None)
        return self.guards(sim, v, src, stance, frozenset((src.team,)))

    def guards_group(self, sim, v, src, ab, g) -> bool:
        """The same for what an ability of a ranked kit does at one moment (kit_cast.py)."""
        if g["field"] is not None:
            return self.guards_field(sim, v, next(f for f in sim.fields if f["id"] == g["field"]))
        return g["first"] and self.guards(sim, v, src, ab["id"], frozenset((src.team,)))

    # ----------------------------------------------------- answers at the end of the phase
    def finish(self, sim) -> None:
        if self.team is None:
            return
        act = getattr(self, "_" + self.id, None)
        if act is not None:
            act(sim, sim.tick)
        self._clear()

    def _living(self, sim, ids=None) -> list:
        return [sim.units[i] for i in (sim.hero_ids if ids is None else sorted(ids))
                if sim.units[i].alive and self.has(sim.units[i])]

    @staticmethod
    def _full(sim, u) -> int:
        return effective_stats(u, sim.kits[u.kit], sim.tick)["max_hp"]

    def _heal(self, sim, u, amount) -> None:
        gained = min(amount, self._full(sim, u) - u.hp)
        if gained > 0:
            u.hp += gained
            sim.emit("heal", sim.seers(u), src=u.id, dst=u.id, ability=self.id, amount=gained, hp=u.hp)

    def _shield(self, sim, u, pct, until) -> bool:
        size = self._full(sim, u) * pct // 100
        if self.hk is not None:
            if size <= self.hk.shield_of(u, self.id, sim.tick):
                return False
            self.hk.put_shield(u, self.id, size, until)
        elif size <= (u.shield if u.shield_until > sim.tick else 0):
            return False
        else:
            u.shield, u.shield_until = size, until
        sim.emit("shield", sim.seers(u), src=u.id, dst=u.id, ability=self.id, amount=size,
                 **({} if until == LASTING else {"ticks": until - sim.tick}))
        return True

    def _shorten(self, sim, u, ticks, but=None) -> None:
        for aid, ab in sim.kits[u.kit]["abilities"].items():
            if aid != but and not ab["basic"] and not ab["ultimate"] and u.ready[aid] > sim.tick:
                u.ready[aid] = max(sim.tick, u.ready[aid] - ticks)

    def _stack(self, sim, tick) -> list:
        """[(hero, its number of stacks, their end)] of those that gain one now."""
        out = []
        for u in self._living(sim, self.dealt):
            a = u.m["asc"]
            if a["cd"] <= tick:
                old = a.get("stacks", (0, 0))
                n = min(self.p["max_stacks"], (old[0] if old[1] > tick else 0) + 1)
                # from the next tick on; speed counts from this one, as movement comes later in it
                until = tick + self.p["ticks"] + (self.id == "warforged")
                a["cd"], a["stacks"] = tick + self.p["every_ticks"], [n, until]
                out.append((u, n, until))
        return out

    def _warforged(self, sim, tick) -> None:
        for u, n, until in self._stack(sim, tick):
            u.m["armor"] = [n * self.p["resistance"], until]

    def _wildfire(self, sim, tick) -> None:
        for u, n, until in self._stack(sim, tick):
            u.m["quick"] = [n * self.p["speed_mc"], until]

    def _bloodfire(self, sim, tick) -> None:
        for u in self._living(sim, self.dealt):
            d = self.dealt[u.id]
            self._heal(sim, u, (d["single"] * self.p["heal_pct"] + d["area"] * self.p["area_heal_pct"]) // 100)

    def _chain_reaction(self, sim, tick) -> None:
        for u in self._living(sim, self.dealt):
            a = u.m["asc"]
            for ability, cast in sorted(self.dealt[u.id]["casts"]):
                if a["cd"] <= tick and a.setdefault("used", {}).get(ability) != cast:
                    a["cd"], a["used"][ability] = tick + self.p["internal_cooldown_ticks"], cast
                    self._shorten(sim, u, self.p["cooldown_less_ticks"], but=ability)

    def _recipients(self, sim, tick) -> list:
        """Living heroes that were given a heal or shield and are off their own cooldown, which starts."""
        out = [u for u in self._living(sim, {b for _, b in self.given}) if u.m["asc"]["cd"] <= tick]
        for u in out:
            u.m["asc"]["cd"] = tick + self.p["recipient_cooldown_ticks"]
        return out

    def _radiance(self, sim, tick) -> None:
        for u in self._recipients(sim, tick):
            u.m["asc"]["charge"] = tick + 1 + self.p["ticks"]

    def _tailwind(self, sim, tick) -> None:
        got = {u.id for u in self._recipients(sim, tick)}
        for u in self._living(sim, got | {a for a, b in self.given if b in got}):
            u.m["quick"] = [self.p["speed_mc"], tick + self.p["ticks"]]

    def _sanctuary(self, sim, tick) -> None:
        for u in self._living(sim, {b for _, b in self.given}):
            u.m["armor"] = [self.p["resistance"], tick + 1 + self.p["ticks"]]

    def _divine_circuit(self, sim, tick) -> None:
        gain = {}               # hero id -> activations it takes part in
        for u in self._living(sim, {a for a, _ in self.given}):
            if u.m["asc"]["cd"] <= tick:
                u.m["asc"]["cd"] = tick + self.p["internal_cooldown_ticks"]
                self._shorten(sim, u, self.p["cooldown_less_ticks"])
                for i in {u.id} | {b for a, b in self.given if a == u.id}:
                    gain[i] = gain.get(i, 0) + 1
        for u in self._living(sim, gain):
            if "mana" in u.m:
                full = sim.match.combat.max_mana(sim, u) * 1000
                u.m["mana"] = min(full, u.m["mana"] + gain[u.id] * full * self.p["mana_pct"] // 100)
            else:
                self._shield(sim, u, self.p["shield_max_hp_pct"], tick + 1 + self.p["shield_ticks"])

    def _adamant(self, sim, tick) -> None:
        for u in self._living(sim):
            if tick >= u.m["asc"]["calm"] + self.p["calm_ticks"]:
                self._shield(sim, u, self.p["shield_max_hp_pct"], LASTING)

    def _resurgence(self, sim, tick) -> None:
        for u in self._living(sim):
            if u.m["asc"]["cd"] <= tick and u.hp * 100 < self.p["shield_below_pct"] * self._full(sim, u) \
                    and self._shield(sim, u, self.p["shield_max_hp_pct"], tick + 1 + self.p["shield_ticks"]):
                u.m["asc"]["cd"] = tick + self.p["internal_cooldown_ticks"]

    def _lifebloom(self, sim, tick) -> None:
        for uid, ability in sorted(self.casts):
            u = sim.units[uid]
            if not u.alive:
                continue
            pct = self.p["ultimate_missing_hp_pct"]
            if not sim.kits[u.kit]["abilities"][ability]["ultimate"]:
                if u.m["asc"]["cd"] > tick:
                    continue
                u.m["asc"]["cd"], pct = tick + self.p["internal_cooldown_ticks"], self.p["missing_hp_pct"]
            self._heal(sim, u, (self._full(sim, u) - u.hp) * pct // 100)

    def _phase_shift(self, sim, tick) -> None:
        for u in self._living(sim, {i for i, _ in self.casts}):
            if u.m["asc"]["cd"] <= tick:
                u.m["asc"]["cd"] = tick + self.p["internal_cooldown_ticks"]
                u.m["quick"] = [self.p["speed_mc"], tick + 1 + self.p["ticks"]]     # no steps on the cast tick

    # -------------------------------------------------------------------- walking
    def phases(self, sim, u) -> bool:
        return self.has(u, "phase_shift") and u.m.get("quick", (0, 0))[1] > sim.tick

    def walked(self, sim, walking) -> None:
        """{hero id: thousandths of a cell stepped on this tick, 0 while on the way to the next cell}"""
        tick, p = sim.tick, self.p
        if self.id == "second_wind":
            for u in self._living(sim, walking):
                a, full = u.m["asc"], self._full(sim, u)
                calm = tick - a["fight"] >= p["combat_ticks"]
                # ten-thousandths of an hp per tick
                a["regen"] = a.get("regen", 0) + full * p["regen_pct_x100" if calm else "combat_regen_pct_x100"] \
                    // sim.rules["ticks_per_second"]
                hp, a["regen"] = min(full, u.hp + a["regen"] // 10000), a["regen"] % 10000
                self.restored += hp - u.hp
                u.hp = hp
        elif self.id == "juggernaut":
            for u in self._living(sim, walking):
                a = u.m["asc"]
                if a["cd"] > tick:
                    continue
                a["walked"] = a.get("walked", 0) + walking[u.id]
                if a["walked"] >= p["cells"] * 1000:
                    a["walked"], a["cd"] = 0, tick + p["internal_cooldown_ticks"]
                    u.m["armor"] = [p["resistance"], tick + 1 + p["ticks"]]

    # ---------------------------------------------------------------------- views
    def buffs(self, sim, u, own) -> list:
        """Temporary effects of the hero. Enemies get no ticks_left: it would date a cast they may not have seen."""
        if not self.has(u) or not u.alive:
            return []
        tick, a, out = sim.tick, u.m["asc"], {}
        armor, quick = u.m.get("armor", (0, 0)), u.m.get("quick", (0, 0))
        until = max(armor[1], quick[1], a.get("charge", 0))
        if self.id == "spellguard":
            return [{"id": self.id}] if a["cd"] <= tick else []
        if until <= tick:
            return []
        if armor[1] > tick:
            out.update(plating=armor[0], insulation=armor[0])
        if quick[1] > tick:
            out["speed_mc"] = quick[0]
        if "stacks" in a:
            out["stacks"] = a["stacks"][0]
        return [{"id": self.id, **({"ticks_left": until - tick} if own else {}), **out}]

    def state(self, sim, u) -> dict:
        """For the hero's own team."""
        if not self.has(u):
            return {}
        a, out = u.m["asc"], {"id": self.id}
        if self.id == "adamant":
            out["undamaged_ticks"] = sim.tick - a["calm"]
        elif self.id not in ("bloodfire", "sanctuary", "second_wind"):
            out["cooldown_ticks"] = max(0, a["cd"] - sim.tick)
        if self.id == "juggernaut":
            out["walked_cells"] = a.get("walked", 0) / 1000
        return {"ascension": out}

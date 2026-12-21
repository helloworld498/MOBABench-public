"""Kit numbers as a player reads them from `static["kits"]`.

Policies never branch on a kit id. They ask what a kit can do (stun, burst,
dash, shield, heal, field, parry) so new or re-balanced kits work unchanged.
"""
from __future__ import annotations


class Ability:
    __slots__ = ("id", "basic", "target", "range", "r2", "windup", "lock", "cooldown",
                 "needs_los", "damage", "stun", "shield", "heal", "dash", "field", "parry",
                 "clamp")

    def __init__(self, raw: dict):
        self.id = raw["id"]
        self.basic = bool(raw.get("basic", False))
        self.target = raw.get("target", "enemy")
        self.range = float(raw.get("range", 0))
        self.r2 = int(round(self.range * 2))
        self.windup = int(raw.get("windup_ticks", 0))
        self.lock = int(raw.get("lock_ticks", 0))
        self.cooldown = int(raw.get("cooldown_ticks", 0))
        self.needs_los = bool(raw.get("needs_los", self.target in ("enemy", "ally")))
        self.clamp = raw.get("range_mode") == "clamp"
        self.damage = 0
        self.stun = 0
        self.shield = 0
        self.heal = 0
        self.dash = False
        self.field = None
        self.parry = 0
        for e in raw.get("effects", []):
            t = e.get("type")
            if t == "damage":
                self.damage += int(e["amount"])
            elif t == "stun":
                self.stun = int(e["ticks"])
            elif t == "shield":
                self.shield = int(e["amount"])
            elif t == "heal":
                self.heal = int(e["amount"])
            elif t == "dash":
                self.dash = True
            elif t == "parry":
                self.parry = int(e["ticks"])
            elif t == "field":
                self.field = {"radius": float(e["radius"]), "delay": int(e.get("delay_ticks", 0)),
                              "damage": int(e.get("damage", 0)),
                              "slow_pct": int(e.get("slow_pct", 0))}


class KitInfo:
    def __init__(self, raw: dict):
        self.id = raw["id"]
        self.hp = int(raw["hp"])
        self.speed = int(raw["speed_mc"])
        self.sight = float(raw.get("sight", 8))
        self.abilities = {}
        self.basic = None
        self.stun = None        # enemy-targeted, stuns
        self.nuke = None        # enemy-targeted, damage only, not basic
        self.dash = None
        self.shield = None
        self.heal = None
        self.dmg_field = None
        self.slow_field = None
        self.parry = None
        for r in raw.get("abilities", []):
            ab = Ability(r)
            self.abilities[ab.id] = ab
            if ab.basic:
                self.basic = ab
            elif ab.target == "enemy" and ab.stun:
                self.stun = self.stun or ab
            elif ab.target == "enemy" and ab.damage:
                self.nuke = self.nuke or ab
            elif ab.target == "ground" and ab.dash:
                self.dash = self.dash or ab
            elif ab.target == "ground" and ab.field:
                if ab.field["damage"]:
                    self.dmg_field = self.dmg_field or ab
                elif ab.field["slow_pct"]:
                    self.slow_field = self.slow_field or ab
            elif ab.target == "ally" and ab.heal:
                self.heal = self.heal or ab
            elif ab.target == "ally" and ab.shield:
                self.shield = self.shield or ab
            elif ab.target == "self" and ab.parry:
                self.parry = self.parry or ab
        self.melee = self.basic is None or self.basic.range <= 2.0

    def burst_ticks(self, hp: int):
        """Ticks from the first hit to a kill on an undefended target of `hp`,
        using the burst ability once and then basic attacks (None if no attack)."""
        if self.basic is None:
            return None
        left = hp
        t = 0
        if self.nuke is not None:
            left -= self.nuke.damage
            t = max(self.nuke.lock, 1) if left > 0 else 0
        while left > 0:
            left -= self.basic.damage
            if left > 0:
                t += max(self.basic.cooldown, 1)
        return t + self.basic.windup


def kits_of(static: dict) -> dict:
    return {kid: KitInfo(raw) for kid, raw in static["kits"].items()}


def team_roles(static: dict, team: str, kits: dict) -> dict:
    """{"defender": id|None, "carry": id|None, "others": [...]} for one roster.

    defender = first unit whose kit has a stun; carry = the remaining unit with
    the longest basic range (ties: lowest hp), if that range is above melee.
    """
    roster = static["rosters"][team]
    defender = None
    for r in roster:
        if kits[r["kit"]].stun is not None:
            defender = r["id"]
            break
    carry = None
    best = None
    for r in roster:
        if r["id"] == defender:
            continue
        k = kits[r["kit"]]
        if k.basic is None or k.melee:
            continue
        key = (-k.basic.range, k.hp, r["id"])
        if best is None or key < best:
            best = key
            carry = r["id"]
    others = [r["id"] for r in roster if r["id"] not in (defender, carry)]
    return {"defender": defender, "carry": carry, "others": others}

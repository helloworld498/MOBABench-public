"""How the scripted players use ranked hero kits. Reads only `static` and the observation.

One fixed habit per ability, enough to exercise every ability in a match. The habits measure the
rules; they are no recommendation and appear in no prompt.
"""
from __future__ import annotations

# hit: cast on the enemy; aim: cast at its cell; near N: without target while it is within N cells;
# close: jump to an enemy out of reach; aside: a step that keeps the enemy in reach; save N: on the ally with the
# least hp, below N percent
HABITS = {
    "bash": ("hit",), "guard": ("save", 70), "shoulder": ("aim",), "shelter": ("cover", 4),
    "briar_lock": ("near", 2.5), "harden": ("near", 3), "needle_fan": ("aim",), "backlash": ("near", 3),
    "shield_slam": ("hit",), "cover": ("save", 75), "repulse": ("near", 2.5), "intervention": ("save", 35),
    "double_cut": ("hit",), "parry": ("near", 2), "sidestep": ("aside",), "challenge": ("hit",),
    "lunge": ("hit",), "rush": ("near", 2), "hunt": ("hit",), "red_tide": ("near", 2),
    "strike": ("hit",), "expose": ("hit",), "dash": ("close",), "round_trip": ("hit",),
    "sever": ("hit",), "brand": ("aim",), "blink": ("close",), "final_cut": ("finish",),
    "piercing_bolt": ("aim",), "charged_volley": ("near", 6), "hop": ("aside",), "overdrive": ("near", 6),
    "burst": ("aim",), "snare": ("aim",), "shuttle": ("hit",), "gravity": ("aim",),
    "mend": ("save", 75), "aegis": ("save", 60), "sedate": ("aim",), "haven": ("save", 50)}
HEROES_ONLY = {"challenge", "hunt", "expose", "round_trip", "final_cut", "shoulder", "parry", "backlash", "harden",
               "red_tide", "overdrive", "gravity", "rush"}
CLEARS = {"needle_fan", "briar_lock", "repulse", "piercing_bolt", "burst"}       # used on three or more minions
ESCAPES = ("dash", "blink", "hop", "sidestep")
ORDER = ("r", "q", "w", "e")                # the order in which skill points are spent


def ranked(kit) -> bool:
    return any(a.get("slot") for a in kit["abilities"])


def d2(a, b) -> int:
    return (a[0] - b[0]) ** 2 + (a[1] - b[1]) ** 2


def learn(me, kit):
    """A level order for the next skill point, or None."""
    slots = {a["id"]: a.get("slot") for a in kit["abilities"]}
    can = sorted(me.get("can_level") or (), key=lambda a: (slots[a] != "r", me["ranks"][a], ORDER.index(slots[a])))
    return {"kind": "level", "ability": can[0]} if can else None


def deals_energy(kit) -> bool:
    return any("energy damage" in a.get("text", "") or any(e.get("damage_type") == "energy" for e in a.get("effects", ()))
               for a in kit["abilities"])


class KitPlay:
    def __init__(self, static, kit):
        self.kit, self.rows = kit, static["map"]["rows"]
        self.abilities = [a for a in kit["abilities"] if a.get("slot")]
        self.basic = next(a for a in kit["abilities"] if a.get("basic"))

    def _look(self, obs) -> None:
        self.obs, self.me = obs, obs["you"]
        self.pos = self.me["pos"]
        self.foes = [e for e in obs["enemies_visible"] if e["alive"]]
        self.team = [self.me] + [a for a in obs["allies"] if a["alive"]]
        self.taken = {tuple(u["pos"]) for u in self.team + self.foes + obs.get("units_other", [])}

    def reach(self, ab) -> float:
        r = ab.get("range", 0)
        r = r[max(1, self.me["ranks"][ab["id"]]) - 1] if isinstance(r, list) else r
        return 10 ** 4 if r == "global" else r

    def ready(self):
        return [a for a in self.abilities if self.obs["available"].get(a["id"])]

    def free(self, cell) -> bool:
        x, y = cell
        return 0 <= y < len(self.rows) and 0 <= x < len(self.rows[y]) and self.rows[y][x] != "#" and tuple(cell) not in self.taken

    def aid(self, obs) -> list:
        """At most one cast on a hurt hero of the own team."""
        self._look(obs)
        for ab in self.ready():
            habit = HABITS[ab["id"]]
            if habit[0] != "save":
                continue
            hurt = [a for a in self.team if a["hp"] * 100 < habit[1] * a["max_hp"] and d2(a["pos"], self.pos) <= self.reach(ab) ** 2
                    and not (ab["id"] == "intervention" and a is self.me)]
            if hurt:
                tgt = min(hurt, key=lambda a: (a["hp"] * 100 // a["max_hp"], a["id"]))
                return [{"kind": "cast", "ability": ab["id"], "target": tgt["id"]}]
        return []

    def _aside(self, foe) -> list:
        """Free cells next to the hero, not toward the enemy, that keep it in reach; the nearest to it first."""
        (x, y), fx = self.pos, foe[0]
        nx, ny = min((e["pos"] for e in self.foes), key=lambda p: d2(p, self.pos), default=foe)
        cells = [(x + i, y + j) for i in (-1, 0, 1) for j in (-1, 0, 1) if (i or j) and i * (nx - x) + j * (ny - y) <= 0]
        return sorted((c for c in cells if self.free(c) and d2(c, foe) <= self.basic["range"] ** 2),
                      key=lambda c: (d2(c, foe), c[1], abs(c[0] - fx)))

    def _cast(self, ab, target, hero):
        """The order for one ready ability against `target`, or None."""
        aid, pos = ab["id"], target["pos"]
        habit, gap = HABITS[aid], d2(pos, self.pos)
        order = {"kind": "cast", "ability": aid}
        if aid in self.me["recast"]:
            if aid == "round_trip":
                return order if self.me["hp"] * 100 < 40 * self.me["max_hp"] else None
            if aid == "backlash":
                return order if gap <= 9 and self.me["recast"][aid] <= 15 else None
        if habit[0] in ("hit", "finish") and gap <= self.reach(ab) ** 2:
            share = target["hp"] * 100 / max(1, target["max_hp"])
            if habit[0] == "finish" and share > 35 or aid == "hunt" and share >= 60:
                return None
            return {**order, "target": target["id"]}
        if habit[0] == "aim" and 0 < gap <= self.reach(ab) ** 2:
            return {**order, "target": list(pos)}
        if habit[0] == "near" and gap <= habit[1] ** 2:
            return order
        if habit[0] == "cover" and any(d2(a["pos"], self.pos) <= habit[1] ** 2 for a in self.team[1:]):
            return order
        if habit[0] == "close" and hero and self.basic["range"] ** 2 < gap <= (self.reach(ab) + 1) ** 2:
            cells = [(pos[0] + i, pos[1] + j) for i in (-1, 0, 1) for j in (-1, 0, 1) if i or j]
            cells = [c for c in cells if self.free(c) and 0 < d2(c, self.pos) <= self.reach(ab) ** 2]
            if cells:
                return {**order, "target": list(min(cells, key=lambda c: (d2(c, self.pos), c[1], abs(c[0] - pos[0]))))}
        if habit[0] == "aside" and gap <= self.basic["range"] ** 2:
            cells = self._aside(pos)
            return {**order, "target": list(cells[0])} if cells else None
        return None

    def strike(self, obs, target, limit=1) -> list:
        """Up to `limit` casts against one enemy (a hero, minion or neutral unit)."""
        self._look(obs)
        hero = any(e["id"] == target["id"] for e in self.foes)
        crowd = sum(1 for u in obs.get("units_other", []) if u["kind"] == "minion" and u["team"] != self.me["team"]
                    and d2(u["pos"], target["pos"]) <= 9)
        single = not hero and target.get("kind") not in ("minion", None)
        out = []
        for ab in self.ready():
            if len(out) == limit:
                break
            if not hero and (ab["id"] in HEROES_ONLY or not single and (ab["id"] not in CLEARS or crowd < 3)):
                continue
            order = self._cast(ab, target, hero)
            if order is not None:
                out.append(order)
        return out

    def after(self, order) -> int:
        """The first offset at which another order does not stop the windup of this cast."""
        return max(3, 1 + next((a.get("windup_ticks", 0) for a in self.abilities if a["id"] == order["ability"]), 0))

    def window(self, obs, foe) -> list:
        """Orders for one decision of a fight: up to two casts, then the basic attack."""
        out = (self.aid(obs) + self.strike(obs, foe, 2))[:2]
        at = 0
        for o in out:
            o["at"], at = at, at + self.after(o)
        return [o for o in out + [{"kind": "attack", "target": foe["id"], "at": at}] if o["at"] < 10]

    def escape(self, obs, home):
        """A dash or blink in the direction of `home` (a cell), or None."""
        self._look(obs)
        by_id = {a["id"]: a for a in self.ready()}
        for aid in ESCAPES:
            if aid not in by_id:
                continue
            r = int(self.reach(by_id[aid]))
            x, y = self.pos
            cells = [(x + i, y + j) for i in range(-r, r + 1) for j in range(-r, r + 1) if 0 < i * i + j * j <= r * r]
            cells = [c for c in cells if self.free(c) and d2(c, home) < d2(self.pos, home)]
            if cells:
                return {"kind": "cast", "ability": aid, "target": list(min(cells, key=lambda c: (d2(c, home), c[1])))}
        return None

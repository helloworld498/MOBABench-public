"""Shared mechanical layer for scripted controllers.

`Bot` parses the static block once and offers kit-generic helpers: who is
visible, who is in reach, and the fixed way a kit is used on a chosen target
(`engage`). Choosing the target and where to stand is left to the policies.
Everything here reads `static` and `obs` only.
"""
from __future__ import annotations

from .geom import can_hit, dist_map, euclid, grid_for
from .kitinfo import kits_of, team_roles


def cell(p):
    return (p[0], p[1])


class Bot:
    label = "bot"

    def reset(self, static: dict, unit_id: str) -> None:
        self.static = static
        self.uid = unit_id
        self.team = static["your_team"]
        teams = list(static["rosters"])
        self.side = teams.index(self.team)
        self.enemy_team = teams[1 - self.side]
        self.kits = kits_of(static)
        self.kit_of = {r["id"]: r["kit"] for t in teams for r in static["rosters"][t]}
        self.kit = self.kits[self.kit_of[unit_id]]
        self.roles = team_roles(static, self.team, self.kits)
        self.enemy_roles = team_roles(static, self.enemy_team, self.kits)
        self.interval = int(static.get("decision_interval_ticks", 10))
        self.max_orders = int(static.get("max_orders_per_window", 3))
        self.grid = None
        self.post = None
        self.started = False
        self.start()

    def start(self) -> None:
        """Hook for subclasses (called at the end of reset)."""

    # ------------------------------------------------------------ observation
    def see(self, obs: dict) -> None:
        if self.grid is None:
            self.grid = grid_for(self.static["map"], obs.get("structures", ()))
        self.pos = cell(obs["you"]["pos"])
        if self.post is None:
            self.post = self.pos

    @staticmethod
    def enemies(obs: dict) -> list:
        return [e for e in obs["enemies_visible"] if e["alive"]]

    @staticmethod
    def team_alive(obs: dict) -> list:
        return [u for u in [obs["you"]] + obs["allies"] if u["alive"]]

    @staticmethod
    def beacon(obs: dict) -> list:
        return [cell(c) for c in obs["objectives"][0]["cells"]] if obs["objectives"] else []

    def kit_for(self, unit: dict):
        return self.kits[unit["kit"]]

    def nearest(self, units: list, ref=None):
        ref = ref or self.pos
        if not units:
            return None
        return min(units, key=lambda u: (euclid(ref, u["pos"]), u["id"]))

    def path_cost(self, a, b):
        return dist_map(self.grid, cell(a)).get(cell(b))

    def in_reach(self, tgt: dict, ability) -> bool:
        return ability is not None and can_hit(self.grid, self.pos, tgt["pos"], ability.r2,
                                               ability.needs_los)

    # ----------------------------------------------------------------- orders
    def pack(self, seq: list) -> list:
        """Give a short sequence consecutive tick offsets; the last entry always
        survives the per-window order limit."""
        if len(seq) > self.max_orders:
            seq = seq[:self.max_orders - 1] + [seq[-1]]
        return [{"at": i, **o} for i, o in enumerate(seq)]

    def move_to(self, target) -> list:
        return [{"at": 0, "kind": "move", "path": [[target[0], target[1]]]}]

    @staticmethod
    def hold() -> list:
        return [{"at": 0, "kind": "hold"}]

    def support(self, obs: dict) -> list:
        """Heal or shield a teammate in reach when it is worth a cooldown."""
        k = self.kit
        avail = obs["available"]
        out = []
        mates = self.team_alive(obs)
        if k.heal is not None and avail.get(k.heal.id):
            hurt = [u for u in mates if u["max_hp"] - u["hp"] >= (k.heal.heal * 4) // 5
                    and can_hit(self.grid, self.pos, u["pos"], k.heal.r2, k.heal.needs_los)]
            if hurt:
                tgt = min(hurt, key=lambda u: (u["hp"] * 1000 // u["max_hp"], u["id"]))
                out.append({"kind": "cast", "ability": k.heal.id, "target": tgt["id"]})
        if k.shield is not None and avail.get(k.shield.id):
            foes = self.enemies(obs)
            pressed = [u for u in mates if u["shield"] == 0
                       and any(euclid(u["pos"], e["pos"]) <= 2.5 for e in foes)
                       and can_hit(self.grid, self.pos, u["pos"], k.shield.r2,
                                   k.shield.needs_los)]
            if pressed:
                tgt = min(pressed, key=lambda u: (u["hp"], u["id"] == self.uid, u["id"]))
                out.append({"kind": "cast", "ability": k.shield.id, "target": tgt["id"]})
        return out

    def engage(self, obs: dict, tgt: dict, stun_ok: bool = True, approach: bool = True,
               support: bool = True, basic_only: bool = False) -> list:
        """The fixed way this kit is used on `tgt` during one window."""
        k = self.kit
        avail = obs["available"]
        tid = tgt["id"]
        tpos = cell(tgt["pos"])
        attack = {"kind": "attack", "target": tid}
        if basic_only:
            if approach or self.in_reach(tgt, k.basic):
                return [{"at": 0, **attack}]
            return self.hold()
        seq = self.support(obs) if support else []
        d = euclid(self.pos, tpos)
        dashed = False
        if k.dmg_field is not None and avail.get(k.dmg_field.id) \
                and can_hit(self.grid, self.pos, tpos, k.dmg_field.r2, k.dmg_field.needs_los) \
                and not seq:
            seq.append({"kind": "cast", "ability": k.dmg_field.id, "target": list(tpos)})
        elif k.slow_field is not None and avail.get(k.slow_field.id) and not seq \
                and can_hit(self.grid, self.pos, tpos, k.slow_field.r2, k.slow_field.needs_los):
            seq.append({"kind": "cast", "ability": k.slow_field.id, "target": list(tpos)})
        if k.dash is not None and k.melee and approach and avail.get(k.dash.id) \
                and not self.in_reach(tgt, k.basic) and d <= k.dash.range + 2.5:
            seq.append({"kind": "cast", "ability": k.dash.id, "target": list(tpos)})
            dashed = True
        if k.parry is not None and avail.get(k.parry.id) and d <= 1.5:
            seq.append({"kind": "cast", "ability": k.parry.id})
        if stun_ok and k.stun is not None and avail.get(k.stun.id):
            if dashed or self.in_reach(tgt, k.stun):
                seq.append({"kind": "cast", "ability": k.stun.id, "target": tid})
            elif approach and d <= k.stun.range + 1.5:
                # walk the last step and use it as soon as it reaches
                return self.pack(seq[:1] + [{"kind": "cast", "ability": k.stun.id,
                                             "target": tid}]) \
                    + [{"at": self.interval - 2, **attack}]
        if k.nuke is not None and avail.get(k.nuke.id) and (dashed or self.in_reach(tgt, k.nuke)):
            seq.append({"kind": "cast", "ability": k.nuke.id, "target": tid})
        if approach or self.in_reach(tgt, k.basic):
            seq.append(attack)
        elif not seq:
            return self.hold()
        return self.pack(seq)

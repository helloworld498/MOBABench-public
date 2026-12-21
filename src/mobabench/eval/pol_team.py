"""Scripted team-mates and the enemy panel.

One controller instance per unit. Units of a team coordinate only through what
every member can see (shared team observation), never through hidden channels.
Enemy policies react only to units their team currently sees.

Allies:  frontline        advance on the assignment/objective, fight what is seen
Enemies: peel             hold posts; the defender saves its stun for melee units and carry threats
         objective_first  hold posts, converge on the objective when it is threatened
         collapse         every unit goes for the nearest visible enemy
         interrupt_first  hold posts; the defender walks out to stun the first enemy it can reach
All enemy policies share one reflex: when the team sees a melee enemy nearer to
its carry than its defender is, the defender rotates to the carry.
"""
from __future__ import annotations

from .geom import euclid
from .micro import Bot, cell

LEASH = 2.5          # how far a melee unit steps from its post to hit something
THREAT_RADIUS = 7.0  # peel: an enemy this close to the carry is a threat
SORTIE_RADIUS = 9.0  # interrupt_first: how far from its post the defender goes to stun
REFLEX_CELLS = 16    # rotation reflex: only react to threats within this path length of the carry


class Frontline(Bot):
    """Walks to its assigned cell (or the objective) and fights the nearest visible enemy."""
    label = "frontline"

    def act(self, obs: dict) -> dict:
        self.see(obs)
        if not obs["you"]["alive"]:
            return {"orders": []}
        foes = self.enemies(obs)
        if foes:
            return {"orders": self.engage(obs, self.nearest(foes))}
        sup = self.support(obs)
        goal = self.static.get("opening_assignments", {}).get(self.uid)
        if goal is None:
            cells = self.beacon(obs)
            goal = min(cells, key=lambda c: (euclid(self.pos, c), c)) if cells else self.pos
        goal = cell(goal)
        if self.pos == goal:
            return {"orders": self.pack(sup) if sup else self.hold()}
        return {"orders": self.pack(sup + [{"kind": "move", "path": [list(goal)]}])}


class EnemyBot(Bot):
    """Base for the enemy panel: posts, in-place fighting, rotation reflex."""
    label = "enemy"
    guard_cell = None

    def mate(self, obs: dict, uid):
        for u in obs["allies"]:
            if u["id"] == uid and u["alive"]:
                return u
        return None

    def hold_fight(self, obs: dict, stun_ok: bool = True, anchor=None, focus=None) -> list:
        """Fight what can be reached without abandoning `anchor`; else return to it."""
        anchor = anchor or self.post
        k = self.kit
        cand = []
        for e in self.enemies(obs):
            if k.melee:
                reach = (k.basic.range if k.basic else 1.5) + LEASH
                if euclid(e["pos"], anchor) <= reach:
                    cand.append(e)
            elif self.in_reach(e, k.basic):
                cand.append(e)
            elif stun_ok and k.stun is not None and obs["available"].get(k.stun.id) \
                    and self.in_reach(e, k.stun):
                cand.append(e)
        if focus is not None and any(e["id"] == focus["id"] for e in cand):
            return self.engage(obs, focus, stun_ok=stun_ok, approach=k.melee)
        helpless = [e for e in cand if e["stun"] > 0]
        if helpless:       # every policy punishes a stunned enemy it can reach
            tgt = min(helpless, key=lambda e: (e["hp"] + e["shield"], e["id"]))
            return self.engage(obs, tgt, stun_ok=False, approach=k.melee)
        if cand:
            return self.engage(obs, self.nearest(cand), stun_ok=stun_ok, approach=k.melee)
        sup = self.support(obs)
        if self.pos != anchor:
            return self.pack(sup + [{"kind": "move", "path": [list(anchor)]}])
        return self.pack(sup) if sup else self.hold()

    def reflex(self, obs: dict):
        """Defender only: when the team sees a melee enemy that is nearer to the
        carry than the defender is, the defender rotates to the carry, stuns the
        intruder as soon as it can, and stays until no such enemy is in sight."""
        if self.uid != self.roles["defender"] or self.roles["carry"] is None:
            return None
        carry = self.mate(obs, self.roles["carry"])
        if carry is None:
            self.guard_cell = None
            return None
        cpos = cell(carry["pos"])
        d_me = self.path_cost(self.pos, cpos)
        threats = []
        for e in self.enemies(obs):
            if not self.kit_for(e).melee:
                continue
            d = self.path_cost(e["pos"], cpos)
            if d is not None and d <= REFLEX_CELLS * 1000:
                threats.append((d, e["id"], e))
        threats.sort(key=lambda x: x[:2])
        if getattr(self, "guard_cell", None) is not None:
            if not threats:
                self.guard_cell = None
                return None
            return self.hold_fight(obs, anchor=self.guard_cell, focus=threats[0][2])
        if d_me is None or not threats or threats[0][0] >= d_me:
            return None
        e = threats[0][2]
        k = self.kit
        gap = euclid(self.pos, e["pos"])
        if gap <= LEASH + 1.5 or (k.stun is not None and obs["available"].get(k.stun.id)
                                  and gap <= k.stun.range + 1.5):
            return self.engage(obs, e, stun_ok=True, approach=True)   # it is right here: fight it
        taken = {cell(u["pos"]) for u in self.team_alive(obs)} | {cell(x["pos"])
                                                                  for x in self.enemies(obs)}
        ring = [c for c in self.grid.disc(cpos, 3) if self.grid.walkable(c) and c not in taken]
        if not ring:
            return None
        goal = min(ring, key=lambda c: (self.path_cost(self.pos, c) or 1 << 60, c))
        if goal == self.pos or (self.path_cost(self.pos, goal) or 0) <= 1500:
            self.guard_cell = goal
        return self.move_to(goal)

    def act(self, obs: dict) -> dict:
        self.see(obs)
        if not obs["you"]["alive"]:
            return {"orders": []}
        orders = self.reflex(obs)
        if orders is None:
            orders = self.decide(obs)
        return {"orders": orders}

    def decide(self, obs: dict) -> list:
        return self.hold_fight(obs)


class Peel(EnemyBot):
    label = "peel"

    def decide(self, obs: dict) -> list:
        if self.uid == self.roles["defender"]:
            carry = self.mate(obs, self.roles["carry"])
            if carry is not None:
                near = [e for e in self.enemies(obs)
                        if euclid(e["pos"], carry["pos"]) <= THREAT_RADIUS]
                if near:
                    threat = self.nearest(near, cell(carry["pos"]))
                    return self.engage(obs, threat, stun_ok=True, approach=True)
                divers = [e for e in self.enemies(obs) if self.kit_for(e).melee
                          and euclid(e["pos"], self.pos) <= self.kit.stun.range + 1.5]
                if divers and obs["available"].get(self.kit.stun.id):
                    return self.engage(obs, self.nearest(divers), stun_ok=True, approach=True)
                return self.hold_fight(obs, stun_ok=False)
            return self.hold_fight(obs, stun_ok=True)
        if self.uid == self.roles["carry"]:
            near = [e for e in self.enemies(obs) if euclid(e["pos"], self.pos) <= 4.0
                    and self.in_reach(e, self.kit.basic)]
            if near:
                return self.engage(obs, self.nearest(near), approach=False)
        return self.hold_fight(obs)


class ObjectiveFirst(EnemyBot):
    label = "objective_first"

    def decide(self, obs: dict) -> list:
        cells = self.beacon(obs)
        if not cells:
            return self.hold_fight(obs)
        mine_on = any(cell(u["pos"]) in cells for u in self.team_alive(obs))
        foes = self.enemies(obs)
        pressed = any(min(euclid(e["pos"], c) for c in cells) <= 3.0 for e in foes)
        if self.pos in cells:
            return self.hold_fight(obs, anchor=self.pos)
        if not mine_on or (pressed and self.kit.melee):
            taken = {cell(u["pos"]) for u in self.team_alive(obs)} | {cell(e["pos"]) for e in foes}
            free = [c for c in cells if c not in taken] or cells
            goal = min(free, key=lambda c: (euclid(self.pos, c), c))
            return self.hold_fight(obs, anchor=goal)
        return self.hold_fight(obs)


class Collapse(EnemyBot):
    label = "collapse"

    def decide(self, obs: dict) -> list:
        foes = self.enemies(obs)
        helpless = [e for e in foes if e["stun"] > 0 and euclid(e["pos"], self.pos) <= 6.0]
        if helpless:
            tgt = min(helpless, key=lambda e: (e["hp"] + e["shield"], e["id"]))
            return self.engage(obs, tgt, stun_ok=False, approach=True)
        if foes:
            return self.engage(obs, self.nearest(foes), stun_ok=True, approach=True)
        return self.hold_fight(obs)


class InterruptFirst(EnemyBot):
    label = "interrupt_first"

    def decide(self, obs: dict) -> list:
        foes = self.enemies(obs)
        k = self.kit
        if self.uid == self.roles["defender"] and k.stun is not None \
                and obs["available"].get(k.stun.id):
            near = [e for e in foes if euclid(e["pos"], self.post) <= SORTIE_RADIUS]
            if near:
                return self.engage(obs, self.nearest(near), stun_ok=True, approach=True)
            return self.hold_fight(obs)
        stunned = [e for e in foes if e["stun"] > 0]
        focus = self.nearest(stunned) if stunned else None
        return self.hold_fight(obs, focus=focus)


ALLIES = {"frontline": Frontline}
ENEMIES = {"peel": Peel, "objective_first": ObjectiveFirst, "collapse": Collapse,
           "interrupt_first": InterruptFirst}

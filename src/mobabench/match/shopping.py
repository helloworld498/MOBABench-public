"""How the scripted players buy under rules with a shop. Reads only `static` and the observation.

A build is a list of completed items, bought in order. `parts` buys components on the way as soon as
they are affordable; `whole` waits for the full price. These builds measure the economy; they are
no recommendation and appear in no prompt.
"""
from __future__ import annotations

BUILDS = {
    "anvil": ["bastion_plate", "null_horizon", "severance", "silverline", "spellloom", "flywheel"],
    "quill": ["silverline", "flywheel", "severance", "voltage", "bastion_plate", "null_horizon"],
    "dart": ["severance", "silverline", "flywheel", "bastion_plate", "null_horizon", "voltage"],
    "rasp": ["flywheel", "severance", "bastion_plate", "silverline", "null_horizon", "voltage"],
    "loom": ["eventide", "spellloom", "null_horizon", "voltage", "bastion_plate", "severance"],
    "thorn": ["bastion_plate", "null_horizon", "flywheel", "severance", "voltage", "silverline"],
    "bastion": ["bastion_plate", "null_horizon", "spellloom", "voltage", "severance", "flywheel"],
    "fang": ["flywheel", "severance", "silverline", "bastion_plate", "null_horizon", "voltage"],
    "reaper": ["severance", "silverline", "flywheel", "bastion_plate", "null_horizon", "voltage"],
    "mend": ["spellloom", "eventide", "null_horizon", "voltage", "bastion_plate", "severance"],
}
POLICIES = ("parts", "whole")


class Shopper:
    def __init__(self, build=None, policy="parts"):
        if policy not in POLICIES:
            raise ValueError("unknown shopping policy %r" % policy)
        self.fixed, self.policy = build, policy

    def reset(self, static, kit) -> None:
        self.items = {i["id"]: i for i in static["match"]["items"]}
        self.slots = static["match"]["max_item_slots"]
        self.build = list(self.fixed if self.fixed is not None else BUILDS.get(kit, BUILDS["dart"]))

    def target(self, held):
        return next((i for i in self.build if i not in held), None)

    def missing(self, held, item) -> list:
        left, out = list(held), []
        for part in self.items[item].get("recipe", ()):
            if part in left:
                left.remove(part)
            else:
                out.append(part)
        return out

    def price(self, held, item) -> int:
        """What completing `item` costs now."""
        recipe = self.items[item].get("recipe", ())
        missing = self.missing(held, item)
        return self.items[item]["cost"] - sum(self.items[p]["cost"] for p in recipe) \
            + sum(self.items[p]["cost"] for p in missing)

    def next(self, me):
        """The item id to buy now, or None."""
        held, gold = me["items"], me["gold"]
        item = self.target(held)
        if item is None:
            return None
        used = len(self.items[item].get("recipe", ())) - len(self.missing(held, item))
        if self.price(held, item) <= gold and len(held) - used < self.slots:
            return item
        if self.policy == "whole" or len(held) >= self.slots:
            return None
        parts = [p for p in self.missing(held, item) if self.items[p]["cost"] <= gold]
        return max(parts, key=lambda p: (self.items[p]["cost"], p)) if parts else None

    def worth_a_trip(self, me) -> bool:
        """Walk home to shop: the next item can be completed, or, when hurt, anything can be bought."""
        item = self.target(me["items"])
        if item is None:
            return False
        if self.price(me["items"], item) <= me["gold"]:
            return True
        return me["hp"] * 100 < 60 * me["max_hp"] and self.next(me) is not None

    def activate(self, me, threatened):
        """An item to use now, or None: the energy reduction while an energy user is close."""
        for item, left in me["item_cd"].items():
            effect = self.items[item].get("effect", {})
            if left == 0 and effect.get("type") == "energy_guard" and threatened:
                return item
        return None

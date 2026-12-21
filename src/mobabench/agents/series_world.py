"""A deliberately tiny world for validating the series runner with scripted agents.

One west unit, a beacon owned by east, no enemy near it. Standing on the beacon
captures it (win); anything else loses. In WORLD_B the beacon has moved, so the
plan that used to win now loses and another one wins. This is infrastructure
validation, not a benchmark scenario.
"""
from __future__ import annotations

W = H = 16


def _rows():
    return ["#" * W] + ["#" + "." * (W - 2) + "#" for _ in range(H - 2)] + ["#" * W]


def scenario(beacon=(4, 4), sid="series-world-a", public_id="P-AAAA"):
    bx, by = beacon
    return {
        "id": sid, "public_id": public_id, "family": "series_fixture", "ruleset": "v0",
        "map": {"w": W, "h": H, "rows": _rows(), "legend": {"#": "wall", ".": "floor"}},
        "decision_interval_ticks": 10, "max_ticks": 200,
        "units": [{"id": "w1", "team": "west", "kit": "dart", "pos": [8, 8]},
                  {"id": "e1", "team": "east", "kit": "anvil", "pos": [14, 14]}],
        "structures": [],
        "objectives": [{"id": "beacon", "type": "beacon", "cells": [[bx, by]],
                        "owner": "east", "capture_ticks": 20}],
        "win": {"type": "beacon_owner_at_deadline", "objective": "beacon"},
        "objective_text": "Own the beacon at the deadline.",
        "seats": ["w1"], "meta": {"pair": "series-fixture", "variant": "A"},
    }


class MoveTo:
    def __init__(self, cell):
        self.cell = list(cell)
        self.label = f"move_{cell[0]}_{cell[1]}"

    def reset(self, static, unit_id):
        self.sent = False

    def act(self, obs):
        if self.sent:
            return {"orders": []}
        self.sent = True
        return {"orders": [{"at": 0, "kind": "move", "path": [self.cell]}]}


class Hold:
    label = "hold"

    def reset(self, static, unit_id):
        pass

    def act(self, obs):
        return {"orders": []}


PLANS = {"north_west": lambda: MoveTo((4, 4)), "north_east": lambda: MoveTo((11, 4)),
         "south_west": lambda: MoveTo((4, 11)), "stay": Hold}
WORLD_A = scenario((4, 4))
WORLD_B = scenario((11, 4), sid="series-world-b", public_id="P-BBBB")

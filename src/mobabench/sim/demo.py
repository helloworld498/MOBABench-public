"""Trivial controllers and a runnable smoke entry.

    python -m mobabench.sim.demo [scenario.json] [out.json]

Runs a scenario (default: the contract fixture) with simple scripted
controllers, verifies the replay and writes it to runs/tmp/demo_replay.json.
These controllers exist to exercise the engine; they are not benchmark policies.
"""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

from .replay import verify_replay
from .runner import run_episode


class HoldController:
    label = "hold"

    def reset(self, static, unit_id):
        pass

    def act(self, obs):
        return {"orders": []}


class WalkToBeacon:
    """Walks to one beacon cell (chosen by roster position) and stays."""
    label = "walk_to_beacon"

    def reset(self, static, unit_id):
        team = static["your_team"]
        self.index = [r["id"] for r in static["rosters"][team]].index(unit_id)
        self.sent = False

    def act(self, obs):
        if self.sent or not obs["objectives"]:
            return {"orders": []}
        cells = obs["objectives"][0]["cells"]
        self.sent = True
        return {"orders": [{"at": 0, "kind": "move",
                            "path": [cells[(self.index * 4) % len(cells)]]}]}


class AttackNearestVisible:
    """Attacks the nearest visible enemy; otherwise walks toward the beacon."""
    label = "attack_nearest"

    def reset(self, static, unit_id):
        self.fallback = WalkToBeacon()
        self.fallback.reset(static, unit_id)

    def act(self, obs):
        me = obs["you"]
        enemies = [e for e in obs["enemies_visible"] if e["alive"]]
        if not enemies:
            if me["order"]["kind"] == "hold":
                self.fallback.sent = False
            return self.fallback.act(obs)
        x, y = me["pos"]
        enemies.sort(key=lambda e: ((e["pos"][0] - x) ** 2 + (e["pos"][1] - y) ** 2, e["id"]))
        return {"orders": [{"at": 0, "kind": "attack", "target": enemies[0]["id"]}]}


def fixture_scenario() -> dict:
    path = Path(__file__).resolve().parents[3] / "tests" / "fixtures" / "contract" / "scenario.json"
    return json.loads(path.read_text(encoding="utf-8"))


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    scenario = json.loads(Path(argv[0]).read_text(encoding="utf-8")) if argv else fixture_scenario()
    out = Path(argv[1]) if len(argv) > 1 else (
        Path(__file__).resolve().parents[3] / "runs" / "tmp" / "demo_replay.json")
    controllers = {}
    for spec in scenario["units"]:
        controllers[spec["id"]] = AttackNearestVisible() if spec["team"] == "west" \
            else WalkToBeacon()
    t0 = time.perf_counter()
    replay = run_episode(scenario, controllers, seed=0)
    elapsed = time.perf_counter() - t0
    check = verify_replay(replay)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(replay), encoding="utf-8")
    print("result:", replay["result"])
    print("windows: %d, final tick: %d, episode time: %.3f s" % (
        len(replay["windows"]), replay["final_tick"], elapsed))
    print("replay verified:", check["ok"], "->", out)
    return 0 if check["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())

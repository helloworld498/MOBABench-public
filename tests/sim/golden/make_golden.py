"""Regenerate the golden tactical regression data.

    python tests/sim/golden/make_golden.py

Freezes today's ruleset (config/rules.json + config/kits.json) and records a
handful of scripted tactical episodes (accepted orders + state hashes). Only
rerun this on purpose: the point of the files is that they do NOT change when
match features are added to the engine.
"""
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE.parents[2] / "src"))

from mobabench.sim import load_ruleset, run_episode          # noqa: E402
from mobabench.sim.demo import AttackNearestVisible          # noqa: E402
from simkit import KitUser, RandomController, load_fixture   # noqa: E402
from test_mirror_smoke import six_kit_scenario               # noqa: E402


def cases():
    fx = load_fixture("scenario.json")
    six = six_kit_scenario()
    ids = lambda sc: [u["id"] for u in sc["units"]]
    return {
        "fixture_attack": (fx, {u: AttackNearestVisible() for u in ids(fx)}),
        "fixture_kit": (fx, {u: KitUser() for u in ids(fx)}),
        "fixture_fuzz1": (fx, {u: RandomController(1) for u in ids(fx)}),
        "fixture_fuzz2": (fx, {u: RandomController(2) for u in ids(fx)}),
        "six_kit": (six, {u: KitUser() for u in ids(six)}),
        "six_fuzz3": (six, {u: RandomController(3) for u in ids(six)}),
        "six_fuzz4": (six, {u: RandomController(4) for u in ids(six)}),
    }


def main():
    rs = load_ruleset()
    frozen = {"rules": rs["rules"], "kits": rs["kits"], "hash": rs["hash"]}
    (HERE / "ruleset.json").write_text(json.dumps(frozen, indent=1, sort_keys=True))
    out = {}
    for name, (sc, ctrl) in cases().items():
        rep = run_episode(sc, ctrl, ruleset=frozen)
        out[name] = {
            "scenario": sc,
            "initial_hash": rep["initial_hash"],
            "windows": [{"tick": w["tick"], "end_tick": w["end_tick"], "accepted": w["accepted"],
                         "messages": w["messages"], "hash": w["hash"]} for w in rep["windows"]],
            "final_hash": rep["final_hash"],
            "final_tick": rep["final_tick"],
            "result": rep["result"],
        }
    (HERE / "episodes.json").write_text(json.dumps(out, sort_keys=True, separators=(",", ":")))
    print("wrote", len(out), "episodes; ruleset", frozen["hash"][:12])


if __name__ == "__main__":
    main()

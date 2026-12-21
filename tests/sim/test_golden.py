"""Golden regression: tactical behaviour must stay bit-identical.

A frozen copy of the ruleset and recorded scripted episodes live in
tests/sim/golden/. Two independent checks:
* replaying the recorded accepted orders reproduces every window hash;
* running the same scripted controllers live reproduces the same hashes
  (so observations still drive the scripts to the same decisions).
Regenerate only deliberately, with tests/sim/golden/make_golden.py.
"""
import json
from pathlib import Path

import pytest

from mobabench.sim import run_episode, verify_replay

GOLDEN = Path(__file__).resolve().parent / "golden"
RULESET = json.loads((GOLDEN / "ruleset.json").read_text())
EPISODES = json.loads((GOLDEN / "episodes.json").read_text())


def frozen_ruleset():
    return {"rules": RULESET["rules"], "kits": RULESET["kits"]}


@pytest.mark.parametrize("name", sorted(EPISODES))
def test_recorded_orders_reproduce_recorded_hashes(name):
    ep = EPISODES[name]
    replay = {
        "header": {"scenario": ep["scenario"], "ruleset": frozen_ruleset(), "seed": 0,
                   "ruleset_hash": RULESET["hash"]},
        "initial_hash": ep["initial_hash"], "windows": ep["windows"], "result": ep["result"],
    }
    check = verify_replay(replay)
    assert check["ok"], check["mismatches"]
    assert check["windows_checked"] == len(ep["windows"]) and check["final_tick"] == ep["final_tick"]


@pytest.mark.parametrize("name", sorted(EPISODES))
def test_live_scripted_run_reproduces_recorded_hashes(name):
    import sys
    sys.path.insert(0, str(GOLDEN))
    from make_golden import cases
    sc, ctrl = cases()[name]
    rep = run_episode(sc, ctrl, ruleset=frozen_ruleset())
    ep = EPISODES[name]
    assert rep["initial_hash"] == ep["initial_hash"]
    assert [w["hash"] for w in rep["windows"]] == [w["hash"] for w in ep["windows"]]
    assert rep["final_hash"] == ep["final_hash"] and rep["result"] == ep["result"]

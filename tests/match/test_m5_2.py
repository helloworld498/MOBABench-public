"""Rules m5.2: towers have fewer hit points and harden and grow more slowly. m5.1 stays as it was."""
import json
from pathlib import Path

import pytest

from mobabench.match import build_match
from mobabench.match.setup import CURRENT, match_config
from mobabench.sim import Sim, verify_replay

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"
M5_1_HASH = "4445e0daf856c8adba5ade057f6f07c55edbf2389c4fe71ffc4d5f2b065b12ff"
TOWERS = {"tower_outer": (60, 2), "tower_inner": (50, 1.5), "tower_base": (40, 1.25)}


def test_m5_1_hash_and_recorded_match_are_unchanged():
    for name in ("splitfork", "bastion75"):
        assert build_match(name, version="m5.1")[1]["hash"] == M5_1_HASH
    check = verify_replay(json.loads((FIXTURES / "m5_1_golden.json").read_text(encoding="utf-8")))
    assert check["ok"] and check["windows_checked"] == 150


def test_only_the_named_rules_differ_from_m5_1():
    assert CURRENT == "m5.2"
    old, new = (build_match("bastion75", version=v)[1] for v in ("m5.1", "m5.2"))
    assert old["engine_version"] == new["engine_version"]
    for kid, (resist, growth) in TOWERS.items():
        assert (old["kits"][kid].pop("hp"), new["kits"][kid].pop("hp")) == (3000, 2000)
        assert old["kits"][kid].pop("resist") == {"plating": resist, "insulation": resist,
                                                  "plating_per_minute": 2 * growth, "insulation_per_minute": 2 * growth}
        assert new["kits"][kid].pop("resist") == {"plating": resist, "insulation": resist,
                                                  "plating_per_minute": growth, "insulation_per_minute": growth}
    growths = [rs["rules"]["match"]["mechanics"]["tower_growth"].pop("damage") for rs in (old, new)]
    assert growths == [15, 8]
    assert [rs["rules"]["match"].pop("version") for rs in (old, new)] == ["m5.1", "m5.2"]
    assert old["rules"] == new["rules"] and old["kits"] == new["kits"]


@pytest.mark.parametrize("minute, base", [(0, 200), (1, 208), (3, 224), (10, 280), (14, 280)])
def test_tower_damage_grows_by_eight_each_minute(minute, base):
    sim = Sim(*build_match("bastion75", version="m5.2"), 1)
    sim.tick = minute * 600
    assert sim.match.mech.tower_bonus(sim, sim.units["et_mid_1"])["add"] + 200 == base


def test_agents_are_told_the_new_numbers():
    sim = Sim(*build_match("bastion75", version="m5.2"), 1)
    assert sim.units["et_mid_1"].hp == 2000
    assert "+ 8 x (T / 600" in sim.rules_text() and "within 4 cells of the tower" in sim.rules_text()


def test_a_study_can_switch_tower_growth_off():
    cfg = match_config("m5.2")
    del cfg["mechanics"]["tower_growth"]
    rs = build_match("bastion75", match_cfg=cfg)[1]
    assert "tower_growth" not in rs["rules"]["match"]["mechanics"] and rs["kits"]["tower_outer"]["hp"] == 2000

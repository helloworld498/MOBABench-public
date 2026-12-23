"""Rules m4: ranked hero kits. m3.2 stays as it was: its hash, a recorded match and one fight per Ascension."""
import json
from pathlib import Path

import pytest

from mobabench.eval.ascensions import field
from mobabench.match import build_match
from mobabench.match.setup import line_ups
from mobabench.sim import verify_replay

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"
M3_2_HASH = "6ba2ed73de922cb2157f01d57a891ecb4c60fc88e5c26f90c77bb601d51acc83"
FIGHTS = json.loads((FIXTURES / "m3_2_ascension.json").read_text(encoding="utf-8"))


# ---------------------------------------------------------------- m3.2 is a baseline now
def test_m3_2_hash_and_recorded_match_are_unchanged():
    for name in ("splitfork", "bastion75"):
        assert build_match(name, version="m3.2")[1]["hash"] == M3_2_HASH
    check = verify_replay(json.loads((FIXTURES / "m3_2_golden.json").read_text(encoding="utf-8")))
    assert check["ok"] and check["windows_checked"] == 150


@pytest.mark.parametrize("effect", list(FIGHTS))
def test_m3_2_ascension_fights_are_unchanged(effect):
    want = FIGHTS[effect]
    sim = field(None if effect == "none" else effect, want["team"], 8, 3, want["seed"], "m3.2")
    while sim.tick < 100:
        sim.advance_window()
    for window in want["orders"]:
        for uid, orders in window.items():
            sim.submit(uid, {"orders": orders})
        sim.advance_window()
    assert sim.tick == 330 and sim.state_hash() == want["hash"]


def test_line_ups_can_be_named_for_a_match():
    east = "bastion,rasp,reaper,fang,thorn"
    assert line_ups(None, "bastion75", "m4") is None
    out = line_ups(["east=" + east], "bastion75", "m4")
    assert out == {"west": ["anvil", "quill", "dart", "loom", "mend"], "east": east.split(",")}
    for bad in ("east", "north=" + east, "east=bastion", "east=duelist,rasp,reaper,fang,thorn", "east=boss,rasp,reaper,fang,thorn"):
        with pytest.raises(ValueError):
            line_ups([bad], "bastion75", "m4")
    with pytest.raises(ValueError):
        line_ups(["east=" + east], "bastion75", "m3.2")             # not in that version

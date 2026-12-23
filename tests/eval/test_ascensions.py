"""The 5v5 fights that measure Ascension effects, and the matching switches of the defences study."""
import pytest

from mobabench.eval import ascensions, defences
from mobabench.match.setup import match_config


def test_a_fight_is_repeatable_and_starts_mirrored():
    sim = ascensions.field("adamant", "east", 7, 2, 3)
    for i in range(1, 6):
        w, e = sim.units["w%d" % i], sim.units["e%d" % i]
        assert (74 - w.pos[0], w.pos[1]) == e.pos and w.m["items"] == e.m["items"] and w.hp == e.hp
    assert sim.match.neutrals.asc.has(sim.units["e1"]) and not sim.match.neutrals.asc.has(sim.units["w1"])
    a, b = (ascensions.fight(("adamant", "west", 7, 2, 3)) for _ in range(2))
    assert a == b and a["seen"]["shielded"] > 0


def test_without_an_effect_the_margin_is_zero():
    rows = [ascensions.fight((None, team, 7, 2, 5)) for team in ("west", "east")]
    assert rows[0]["margin"] == -rows[1]["margin"]
    assert ascensions.table(rows)["none"]["margin"] == 0


def test_sets_switch_effects_off_or_force_one():
    combos = lambda text: _tuned(text)["objectives"]["convergence"]["ascension"]["combinations"]
    assert len({p["id"] for p in combos("full").values()}) == 15 and combos("full,-ascension") == {}
    assert {p["id"] for p in combos("full,ascension=tailwind").values()} == {"tailwind"}
    with pytest.raises(ValueError):
        defences.parse_set("full,ascension=other")


def _tuned(text):
    cfg = match_config("m3.2")
    defences.tuner(*defences.parse_set(text))(cfg)
    return cfg

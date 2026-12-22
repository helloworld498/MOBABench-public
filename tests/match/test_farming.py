"""Farming (rules m2): who is paid for a minion, what players see, and the single attack order."""
import json

import pytest
from matchkit import add_minion, events, give, place, quiet, step, tiny_match

from mobabench.agents import prompt
from mobabench.match import build_match
from mobabench.match.setup import match_config
from mobabench.sim import Sim
from mobabench.sim.mechanics import FARMING_MODES, validate

MINION = "em9"


def game(mode="precision"):
    return tiny_match(over={**quiet(), "mechanics": {"farming": {"mode": mode}}} if mode else quiet())[0]


def lane(mode="precision", hp=120, hits_in=(3, 6)):
    """Quill (w2) 4.5 cells from an enemy minion that one allied minion hits in 0.3 s, another in 0.6 s."""
    sim = game(mode)
    place(sim, "w1", (4, 9))
    place(sim, "w2", (11, 7))
    add_minion(sim, MINION, "east", (15, 5)).stun_until = 10 ** 6
    sim.units[MINION].hp = hp
    for i, (cell, wait) in enumerate(zip(((14, 5), (15, 4)), hits_in)):
        ally = add_minion(sim, "wm%d" % (i + 1), "west", cell)
        ally.ready["attack"] = sim.tick + 1 + wait
    step(sim, 1)                                                   # sight
    return sim


def gold(sim, team="west"):
    return {e["unit"]: (e["gold"], e["xp"]) for e in events(sim, "bounty") if e["source"] == "minion"
            and e["unit"][0] == team[0]}


def once(target=MINION):
    return {"kind": "attack_once", "target": target}


# ------------------------------------------------------------- the worked example
def test_quill_lands_the_killing_blow_after_two_allied_hits():
    sim = lane()
    start = sim.tick
    seen = {u["id"]: u for u in sim.observe("w2")["units_other"]}
    assert (seen[MINION]["hp"], seen[MINION]["max_hp"]) == (120, 200)
    assert [seen[m]["ready_in"] for m in ("wm1", "wm2")] == [3, 6]
    give(sim, "w2", once())
    step(sim, 8)
    hits = [(e["tick"] - start, e["src"], e["hp"]) for e in events(sim, "attack_hit", dst=MINION)]
    assert hits == [(3, "wm1", 100), (6, "wm2", 80), (7, "w2", 0)]
    assert gold(sim)["w2"][0] == 14


def test_attacking_at_the_wrong_moment_earns_nothing():
    early = lane(hits_in=(3, 9))               # 100 hp left when the 85 damage lands
    give(early, "w2", once())
    step(early, 12)
    assert not early.units[MINION].alive and gold(early)["w2"][0] == 0      # wm2 finished it
    late = lane(hp=40)                         # both allied hits come first
    give(late, "w2", once())
    step(late, 12)
    assert gold(late)["w2"][0] == 0 and gold(late)["w2"][1] > 0             # xp all the same


# ----------------------------------------------------------------- who is paid
def test_modes_pay_different_heroes_and_the_same_xp():
    pay = {}
    for mode in FARMING_MODES:
        sim = game(mode)
        place(sim, "w1", (11, 7))              # anvil: xp range, not its attack range
        place(sim, "w2", (10, 5))              # quill: 5 cells, in its attack range
        add_minion(sim, MINION, "east", (15, 5)).stun_until = 10 ** 6
        sim.units[MINION].hp = 1
        add_minion(sim, "wm1", "west", (14, 5))
        step(sim, 3)
        assert not sim.units[MINION].alive
        pay[mode] = gold(sim)
    assert pay == {"shared": {"w1": (7, 7), "w2": (7, 7)}, "proximity": {"w1": (0, 7), "w2": (14, 7)},
                   "precision": {"w1": (0, 7), "w2": (0, 7)}}


def test_only_one_hero_is_paid_when_two_hit_on_the_same_tick():
    sim = game()
    place(sim, "w1", (14, 5))
    place(sim, "w2", (10, 5))
    add_minion(sim, MINION, "east", (15, 5)).stun_until = 10 ** 6
    step(sim, 1)
    sim.units[MINION].hp = 60
    now = sim.tick
    give(sim, "w1", once())                    # 3 ticks windup, no flight
    sim.kits["quill"]["abilities"]["attack"].update(windup=0, proj=5000)      # lands with it
    step(sim, 2)
    give(sim, "w2", once())
    step(sim, 2)
    assert [e["tick"] - now for e in events(sim, "attack_hit", dst=MINION)] == [3, 3]
    assert {u: g for u, (g, _) in gold(sim).items()} == {"w1": 14, "w2": 0}


def test_an_ability_can_take_the_killing_blow():
    sim = tiny_match(heroes={"west": ["loom", "anvil"], "east": ["anvil", "quill"]},
                     over={**quiet(), "mechanics": {"farming": {"mode": "precision"}}})[0]
    place(sim, "w1", (10, 5))
    add_minion(sim, MINION, "east", (15, 5)).stun_until = 10 ** 6
    step(sim, 1)
    give(sim, "w1", {"kind": "cast", "ability": "burst", "target": [15, 5]})
    step(sim, 20)
    assert gold(sim)["w1"][0] == 14


# ----------------------------------------------------------------- attack_once
def test_attack_once_attacks_once_and_attack_goes_on():
    counts = {}
    for kind in ("attack", "attack_once"):
        sim = game()
        place(sim, "w2", (10, 5))
        add_minion(sim, MINION, "east", (15, 5)).stun_until = 10 ** 6
        sim.units[MINION].hp = 10 ** 6
        step(sim, 1)
        give(sim, "w2", {"kind": kind, "target": MINION})
        step(sim, 40)
        counts[kind] = len(events(sim, "attack_hit", dst=MINION, src="w2"))
        assert (sim.units["w2"].order is None) == (kind == "attack_once")
    assert counts["attack_once"] == 1 < counts["attack"]


def test_attack_once_starts_on_the_chosen_tick():
    sc, rs = build_match()
    sim = Sim(sc, rs)
    place(sim, "w2", (10, 10))
    m = add_minion(sim, MINION, "east", (13, 10))
    m.stun_until = m.hp = 10 ** 6           # stands beside a tower
    sim.advance_window()
    start = sim.tick
    sim.submit("w2", {"orders": [{"at": 2, **once()}]})
    sim.advance_window()
    assert [e["tick"] - start for e in events(sim, "cast", src="w2")] == [2]


def test_attack_once_walks_into_range_and_waits_for_the_cooldown():
    sim = game()
    place(sim, "w2", (6, 5))
    add_minion(sim, MINION, "east", (15, 5)).stun_until = 10 ** 6
    add_minion(sim, "wm1", "west", (14, 5))
    step(sim, 1)
    sim.units["w2"].ready["attack"] = sim.tick + 25
    ready = sim.units["w2"].ready["attack"]
    sim.units[MINION].hp = 10 ** 6
    give(sim, "w2", once())
    step(sim, 40)
    assert [e["tick"] for e in events(sim, "cast", src="w2")] == [ready]


@pytest.mark.parametrize("order,reason", [
    ({"kind": "attack_once"}, "bad_syntax"), (once("nobody"), "unknown_target"), (once("w1"), "bad_target")])
def test_bad_single_attacks_are_rejected(order, reason):
    sim = game()
    assert sim.submit("w2", {"orders": [{"at": 0, **order}]})[0]["reason"] == reason


# ------------------------------------------------- observations, rules, versions
def test_players_see_the_timing_of_visible_units_only():
    sim = lane()
    step(sim, 4)
    seen = {u["id"]: u for u in sim.observe("w2")["units_other"]}
    assert seen["wm1"]["target"] == MINION and seen["wm1"]["ready_in"] == 9
    assert {"hp", "max_hp", "pos", "target", "windup_left", "ready_in"} <= set(seen[MINION])
    assert "attack_in" not in json.dumps(seen) and "lands" not in json.dumps(seen)     # nothing is computed for them
    far = add_minion(sim, "em8", "east", (27, 5))
    step(sim, 1)
    assert far.id not in {u["id"] for u in sim.observe("w2")["units_other"]}
    give(sim, "w2", once())
    step(sim, 3)
    shot = next(p for p in sim.observe("w2")["projectiles"] if p["src"] == "w2")
    assert (shot["target"], shot["speed_mc"], shot["damage"]) == (MINION, 900, 85)


def test_older_rules_have_none_of_this():
    for version in ("m0", "m1"):
        sc, rs = build_match(version=version)
        sim = Sim(sc, rs)
        static = sim.static_for("w1")
        assert "attack_once" not in static["rules_text"] and "attack_once" not in static["order_syntax"]
        assert "attack_once" not in prompt.system_prompt(static, "interactive")
        assert "attack_once" not in json.dumps(prompt.answer_schema(static))
        assert sim.submit("w1", {"orders": [{"at": 0, **once("e1")}]})[0]["reason"] == "bad_syntax"
        with pytest.raises(ValueError):
            build_match(version=version, farming="precision")


def test_m2_adds_only_farming_and_the_mode_can_be_chosen():
    old, new = match_config("m1"), match_config("m2")
    assert new["mechanics"].pop("farming") == {"mode": "precision"}
    assert (old.pop("version"), new.pop("version")) == ("m1", "m2") and old == new
    hashes = set()
    for mode in FARMING_MODES:
        rs = build_match(version="m2", farming=mode)[1]
        assert rs["engine_version"] == "0.3.0"
        hashes.add(rs["hash"])
    assert len(hashes) == 3 and build_match(version="m2")[1]["hash"] in hashes
    for bad in ({"mode": "auto"}, {"mode": 1}, {}, {"mode": "shared", "radius": 4}):
        with pytest.raises(ValueError):
            validate({"farming": bad})


def test_models_can_give_the_order_and_are_told_no_tactics():
    static = Sim(*build_match(version="m2")).static_for("w1")
    text = prompt.system_prompt(static, "interactive")
    assert '"attack_once"' in text and "attack_once" in json.dumps(prompt.answer_schema(static))
    answer = {"orders": [{"at": 2, "kind": "attack_once", "target_unit": "em1"}], "message": None}
    assert prompt.to_engine_action(answer)["orders"] == [{"at": 2, "kind": "attack_once", "target": "em1"}]
    for word in ("last hit", "last-hit", "freezing", "freeze the", "zone", "zoning", "deny", "farm", "slow push"):
        assert word not in text.lower(), word

"""Rules m5.1: shorter tower range, whose tower is whose, attacks go on after a cast, a panel of the own abilities.
m5 stays as it was."""
import json
from pathlib import Path

import pytest

from mobabench.agents.prompt import user_prompt
from mobabench.match import build_match
from mobabench.match.setup import match_config
from mobabench.sim import Sim, verify_replay

from matchkit import events, give, place, step

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"
M5_HASH = "d5c26a64ac6b459b8de62032133046fd5a8a34dd4c8d0d50cd19fd56aa40e573"
STATED = "never attacks or damages a unit of its own team"


def towers(ruleset):
    return {k: v for k, v in ruleset["kits"].items() if v.get("shape") == "tower"}


def test_m5_hash_and_recorded_match_are_unchanged():
    for name in ("splitfork", "bastion75"):
        assert build_match(name, version="m5")[1]["hash"] == M5_HASH
    check = verify_replay(json.loads((FIXTURES / "m5_golden.json").read_text(encoding="utf-8")))
    assert check["ok"] and check["windows_checked"] == 150


def test_only_the_named_rules_differ_from_m5():
    old, new = (build_match("bastion75", version=v)[1] for v in ("m5", "m5.1"))
    assert {ab["range"] for k in towers(old).values() for ab in k["abilities"]} == {6.5}
    assert {ab["range"] for k in towers(new).values() for ab in k["abilities"]} == {4}
    assert new["rules"]["match"].pop("tower_sides") == "stated"
    assert new["rules"]["match"].pop("after_cast") == "resume_attack" and new["rules"]["match"].pop("ability_panel") is True
    assert (old["engine_version"], new["engine_version"]) == ("0.8.0", "0.9.0")
    assert new["rules"]["match"]["mechanics"]["tower_aggression"].pop("protect_range") == 4
    old["rules"]["match"]["mechanics"]["tower_aggression"].pop("protect_range")
    for rs in (old, new):
        rs["rules"]["match"].pop("version")
        for kit in towers(rs).values():
            for ab in kit["abilities"]:
                ab.pop("range")
    assert old["rules"] == new["rules"] and old["kits"] == new["kits"]


@pytest.mark.parametrize("gap, hit", [(4, True), (5, False)])
def test_a_tower_reaches_four_cells(gap, hit):
    sim = Sim(*build_match("bastion75", version="m5.1"), 1)
    tower, hero = sim.units["et_mid_1"], sim.units["w1"]
    place(sim, "w1", (tower.pos[0] - gap, tower.pos[1]))
    full = hero.hp
    for _ in range(3):
        sim.advance_window()
    assert (hero.hp < full) == hit


def test_agents_are_told_whose_towers_are_whose():
    sim = Sim(*build_match("bastion75", version="m5.1"), 1)
    assert STATED in sim.rules_text() and "within 4 cells of the tower" in sim.rules_text()
    for uid, own, foe in (("w3", "wt_", "et_"), ("e3", "et_", "wt_")):
        text = user_prompt(sim.static_for(uid), sim.observe(uid))
        assert f"start with {own} are your team's and never attack your team" in text
        assert f"those that start with {foe} are the enemy's" in text
    old = Sim(*build_match("bastion75", version="m5"), 1)
    assert STATED not in old.rules_text()
    assert "never attack your team" not in user_prompt(old.static_for("w3"), old.observe("w3"))


# ---------------------------------------------------------------- after a cast
def duel(version="m5.1", heroes=("anvil", "anvil"), gap=1, rank=1, **over):
    """w1 and e1 stand alone in the open, `gap` cells apart, without waves."""
    cfg = {**match_config(version), **over}
    cfg["waves"] = {**cfg["waves"], "first_tick": 10 ** 6}
    fill = ["loom", "mend", "quill", "bastion"]
    line_up = {t: [k] + [f for f in fill if f != k][:3] + ["thorn"] for t, k in zip(("west", "east"), heroes)}
    sim = Sim(*build_match("bastion75", version=version, match_cfg=cfg, heroes=line_up), 5)
    place(sim, "w1", (36, 38))
    place(sim, "e1", (36 + gap, 38))
    for uid in ("w1", "e1"):
        ranks = sim.units[uid].m["kit"]["ranks"]
        sim.units[uid].m["level"] = 12
        ranks.update(dict.fromkeys(ranks, rank))
    step(sim, 1)
    while sim.tick % sim.interval:
        step(sim, 1)
    return sim


def order(sim, uid="w1"):
    return sim.observe(uid)["you"]["order"]


ATTACK = {"kind": "attack", "target": "e1"}
BASH = {"kind": "cast", "ability": "bash", "target": "e1"}


@pytest.mark.parametrize("version, after", [("m5", {"kind": "hold"}), ("m5.1", ATTACK)])
def test_a_cast_goes_back_to_the_attack_it_interrupted(version, after):
    sim = duel(version)
    give(sim, "w1", {"at": 0, **ATTACK}, {"at": 5, **BASH})
    step(sim, 10)
    assert events(sim, "stun", src="w1") and order(sim) == after
    before = sim.units["e1"].hp
    step(sim, 20)
    assert (sim.units["e1"].hp < before) == (version == "m5.1")


def test_a_cast_without_an_attack_order_ends_in_hold():
    for first in ({"kind": "hold"}, {"kind": "move", "path": [[36, 38]]}, {"kind": "attack_once", "target": "e1"}):
        sim = duel(gap=3)
        give(sim, "w1", {"at": 0, **first}, {"at": 1, **BASH})
        step(sim, 10)
        assert events(sim, "stun", src="w1") and order(sim) == {"kind": "hold"}


def test_the_waiting_attack_is_shown_and_another_order_replaces_it():
    sim = duel(heroes=("thorn", "anvil"))
    give(sim, "w1", {"at": 0, **ATTACK}, {"at": 8, "kind": "cast", "ability": "briar_lock"})      # 7 ticks of windup
    step(sim, 10)
    assert order(sim) == {"kind": "cast", "ability": "briar_lock", "then": ATTACK}
    give(sim, "w1", {"at": 0, "kind": "move", "path": [[30, 38]]})
    step(sim, 10)
    assert order(sim)["kind"] == "move"


def test_two_casts_in_a_row_keep_the_attack():
    sim = duel()
    give(sim, "w1", {"at": 0, **ATTACK}, {"at": 5, "kind": "cast", "ability": "guard", "target": "w1"}, {"at": 6, **BASH})
    step(sim, 10)
    assert events(sim, "shield", src="w1") and events(sim, "stun", src="w1") and order(sim) == ATTACK


def test_a_stun_during_the_windup_gives_the_attack_back():
    sim = duel(heroes=("thorn", "anvil"))
    give(sim, "w1", {"at": 0, **ATTACK}, {"at": 2, "kind": "cast", "ability": "briar_lock"})
    give(sim, "e1", {"at": 4, "kind": "cast", "ability": "bash", "target": "w1"})
    step(sim, 10)
    assert events(sim, "interrupt", unit="w1", ability="briar_lock") and order(sim) == ATTACK


def test_a_rejected_cast_and_a_channel_end_in_hold():
    sim = duel()
    give(sim, "w1", {"at": 0, **ATTACK}, {"at": 5, "kind": "cast", "ability": "bash", "target": "nobody"})
    step(sim, 10)
    assert order(sim) == {"kind": "hold"}
    sim = duel(heroes=("bastion", "anvil"))
    give(sim, "w1", {"at": 0, **ATTACK}, {"at": 5, "kind": "cast", "ability": "intervention", "target": "w2"})
    step(sim, 50)
    assert events(sim, "shield", src="w1") and order(sim) == {"kind": "hold"}


def test_a_dead_target_is_not_attacked_again():
    sim = duel()
    sim.units["e1"].hp = 1
    give(sim, "w1", {"at": 0, "kind": "hold"}, {"at": 1, **ATTACK}, {"at": 2, **BASH})
    step(sim, 20)
    assert not sim.units["e1"].alive and order(sim) == {"kind": "hold"}


# ---------------------------------------------------------------- the panel
def panel(sim, uid="w1"):
    return {e["ability"]: e for e in sim.observe(uid)["abilities_now"]}


def test_the_panel_shows_what_the_abilities_do_now():
    sim = duel()
    p = panel(sim)
    assert list(p) == ["attack", "bash", "guard", "shoulder", "shelter"]
    assert p["attack"]["now"] == ["%d kinetic damage" % sim.observe("w1")["you"]["basic_attack"]["damage"]]
    assert p["bash"]["state"] == "ready" and p["bash"]["now"] == ["70 kinetic damage", "stun 10 ticks"]
    assert p["bash"]["in_reach"] == ["e1"] and p["guard"]["in_reach"] == ["w1"] and "in_reach" not in p["shelter"]
    give(sim, "w1", {"at": 0, **BASH})
    step(sim, 10)
    [hit] = events(sim, "attack_hit", src="w1", ability="bash")
    assert hit["amount"] <= 70 and panel(sim)["bash"]["state"] == "ready in %d ticks" % sim.observe("w1")["you"]["cd"]["bash"]


def test_the_numbers_of_the_panel_follow_the_attributes():
    sim = duel(heroes=("quill", "anvil"), gap=5)
    was = panel(sim)
    sim.units["w1"].mods.append({"stat": "force", "add": 50})
    sim.units["w1"].mods.append({"stat": "recovery", "add": 25})
    now = panel(sim)
    assert was["piercing_bolt"]["now"] == ["80 kinetic damage"] and now["piercing_bolt"]["now"] == ["140 kinetic damage"]
    assert (was["piercing_bolt"]["cooldown_ticks"], now["piercing_bolt"]["cooldown_ticks"]) == (100, 80)
    assert now["charged_volley"]["now"] == ["+20 energy damage on your next 3 basic attacks"]


@pytest.mark.parametrize("kit", ["anvil", "thorn", "bastion", "rasp", "fang", "dart", "reaper", "quill", "loom", "mend"])
def test_every_hero_has_a_panel_that_matches_what_the_engine_accepts(kit):
    sim = duel(heroes=(kit, "dart" if kit != "dart" else "anvil"), gap=1, rank=3)
    out = panel(sim)
    assert len(out) == 5
    for aid, e in out.items():
        assert e["state"] == "ready" and sim.observe("w1")["available"][aid]
        ab = sim.match.hk.ability(sim, sim.units["w1"], sim.kits[kit]["abilities"][aid])
        if ab["basic"] or ab["target"] != "enemy":
            continue
        assert e["in_reach"] == ([] if ab["below_pct"] else ["e1"]), aid
        assert sim.match.hk.problem(sim, sim.units["w1"], ab, sim.units["e1"]) == (
            "target_hp_too_high" if ab["below_pct"] else None)


def test_the_panel_tells_nothing_the_team_does_not_see():
    sim = duel(heroes=("quill", "anvil"), gap=5)
    assert panel(sim)["piercing_bolt"]["in_reach"] == ["e1"]
    place(sim, "e1", (60, 37))
    step(sim, 10)
    assert "e1" not in sim.visible["west"] and all("e1" not in e.get("in_reach", []) for e in panel(sim).values())


def test_states_of_abilities_that_cannot_be_used():
    sim = duel(rank=0)
    assert panel(sim)["bash"] == {"ability": "bash", "slot": "q", "rank": 0, "state": "not learned"}
    sim = duel()
    u = sim.units["w1"]
    u.m["on"]["silence"] = sim.tick + 5
    assert panel(sim)["bash"]["state"] == "silenced" and panel(sim)["attack"]["state"] == "ready"
    u.m["on"].pop("silence")
    u.m["on"]["root"] = sim.tick + 5
    assert panel(sim)["shoulder"]["state"] == "rooted" and panel(sim)["bash"]["state"] == "ready"
    u.m["mana"] = 0
    assert panel(sim)["bash"]["state"] == "not enough mana"


def test_the_prompt_has_the_panel_once_and_only_under_these_rules():
    sim = duel()
    text = user_prompt(sim.static_for("w1"), sim.observe("w1"))
    assert "YOUR ABILITIES NOW" in text and "bash (q, rank 1): ready; 70 kinetic damage; stun 10 ticks" in text
    assert "abilities_now" not in text and "abilities_now lists" in sim.rules_text() and "After a cast:" in sim.rules_text()
    old = duel("m5")
    assert "YOUR ABILITIES NOW" not in user_prompt(old.static_for("w1"), old.observe("w1"))
    assert "abilities_now" not in old.observe("w1") and "After a cast:" not in old.rules_text()
    for word in (" role", "should ", "recommend", "best"):
        assert word not in text.split("YOUR ABILITIES NOW")[1].split("STATE NOW")[0]

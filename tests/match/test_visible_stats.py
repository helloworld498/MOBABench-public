"""Complete hero statistics for whoever sees the hero, and the snapshot kept afterwards."""
import copy
import json

from matchkit import place, step
from test_neutrals import bare, game

STATS = {"damage_pct", "speed_mc", "attributes", "plating", "insulation", "basic_attack", "buffs", "damage_dealt_pct",
         "healing_and_shielding_pct"}
PRIVATE = {"gold", "xp", "xp_next", "wards", "item_cd", "order", "cd", "respawn_in"}


def scene():
    sim = game()
    place(sim, "e1", (37, 25))
    place(sim, "w2", (37, 22))
    e = sim.units["e1"]
    e.m["items"] = [i for i, it in sim.match.items.items() if "recipe" in it][:2]
    e.mods = [dict(m) for i in e.m["items"] for m in sim.match.items[i]["mods"]]
    step(sim, 2)
    return sim


def enemy(sim):
    return next((e for e in sim.observe("w2")["enemies_visible"] if e["id"] == "e1"), None)


def memory(sim):
    return next(e for e in sim.observe("w2")["enemies_remembered"] if e["id"] == "e1")


def test_a_visible_enemy_shows_the_numbers_its_own_team_reads():
    sim = scene()
    seen, own = enemy(sim), sim.observe("e1")["you"]
    assert STATS <= set(seen) and not PRIVATE & set(seen)
    for key in STATS | {"level", "items", "hp", "max_hp"}:
        assert seen[key] == own[key], key
    assert set(own["attributes"]) == {"force", "flux", "tempo", "precision", "breach", "disruption", "recovery"}


def test_the_last_sighting_is_frozen_until_the_hero_is_seen_again():
    sim = scene()
    seen, tick = enemy(sim), sim.tick
    place(sim, "e1", (62, 62))
    step(sim)
    assert enemy(sim) is None
    first = memory(sim)
    assert first["last_seen_tick"] == tick and first["last_seen_pos"] == [37, 25]
    stats = first["last_seen_stats"]
    assert {k: stats[k] for k in STATS} == {k: seen[k] for k in STATS} and stats["max_hp"] == seen["max_hp"]
    e = sim.units["e1"]
    e.m["level"], e.m["gold"] = 9, 777777
    e.m["items"].append(next(i for i, it in sim.match.items.items() if "recipe" not in it))
    bare(sim, "e1")
    step(sim, 40)
    assert memory(sim) == {**first, "known_cooldowns": memory(sim)["known_cooldowns"]}
    assert "777777" not in json.dumps(sim.observe("w2"))
    place(sim, "e1", (37, 25))
    step(sim, 2)
    assert enemy(sim)["level"] == 9 and len(enemy(sim)["items"]) == 3
    place(sim, "e1", (62, 62))
    step(sim, 2)
    assert memory(sim)["last_seen_level"] == 9


def test_a_never_seen_enemy_and_an_edited_copy():
    sim = game()
    step(sim, 2)
    assert memory(sim)["last_seen_stats"] is None
    sim = scene()
    place(sim, "e1", (62, 62))
    step(sim)
    memory(sim)["last_seen_stats"]["attributes"]["force"] = -1
    assert memory(sim)["last_seen_stats"]["attributes"]["force"] >= 0


def test_buffs_carry_their_remaining_time():
    sim = scene()
    e = sim.units["e1"]
    e.m["boons"] = {"warden": sim.tick + 50}
    e.m["haste"] = [40, sim.tick + 20]
    got = {b["id"]: b["ticks_left"] for b in enemy(sim)["buffs"]}
    assert got["warden"] == 50 and 20 in got.values()
    before = copy.deepcopy(enemy(sim))
    e.m["haste"] = [40, sim.tick]
    assert enemy(sim)["speed_mc"] == before["speed_mc"] - 40 and 20 not in [b["ticks_left"] for b in enemy(sim)["buffs"]]


def test_effects_that_date_an_unseen_cast_are_for_the_own_team_only():
    sim = scene()
    e = sim.units["e1"]
    e.m["fx"]["empowered"] = ["bash", sim.tick + 40]
    e.m["fx"]["guard"] = [30, sim.tick + 40]
    own = {b["id"]: b for b in sim.observe("e1")["you"]["buffs"]}
    seen = enemy(sim)["buffs"]
    assert own["next_attack:bash"]["ticks_left"] == 40 and "ticks_left" in own["energy_guard"]
    assert seen == [{"id": "energy_guard", "energy_reduction_pct": 30}]


def test_item_and_ability_formulas_are_given():
    sim = game()
    static = sim.static_for("w1")
    for it in static["match"]["items"]:
        assert it["text"]
    scaled = [e for k in ("quill", "dart", "loom", "mend") for a in static["kits"][k]["abilities"] for e in a["effects"]
              if "flux_pct" in e or "force_pct" in e]
    assert scaled and "force_pct x Force + flux_pct x Flux" in sim.rules_text()


def test_a_slowing_field_is_shown_in_slow_and_speed():
    sim = scene()
    e = sim.units["e1"]
    usual = enemy(sim)["speed_mc"]
    sim.fields.append({"id": "f9", "team": "west", "src": "w2", "ability": "x", "kind": "slow", "center": e.pos,
                       "radius2": 4, "armed": sim.tick, "expire": sim.tick + 30, "damage": 0, "slow_pct": 40,
                       "damage_type": "energy", "cells": frozenset([e.pos]), "power": None})
    step(sim, 2)
    assert enemy(sim)["slow"] == 40 and enemy(sim)["speed_mc"] < usual
    place(sim, "e1", (38, 25))
    assert enemy(sim)["slow"] == 0 and enemy(sim)["speed_mc"] == usual


def test_m3_1_shows_what_it_always_did():
    from mobabench.match import build_match
    from mobabench.sim import Sim
    sim = Sim(*build_match("bastion75", version="m3.1"))
    place(sim, "e1", (37, 25))
    place(sim, "w2", (37, 22))
    for _ in range(10):
        sim.step_tick()
    assert not {"attributes", "buffs", "damage_pct"} & set(enemy(sim)) and "last_seen_stats" not in sim.observe(
        "w2")["enemies_remembered"][0]

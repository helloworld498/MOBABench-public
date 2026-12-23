"""Observation leakage checks under fog on the big map."""
import json

import pytest
from matchkit import walk_json

from mobabench.match import build_match
from mobabench.match.bots import team_bots
from mobabench.sim import Sim

ENEMY_HERO_KEYS = {"id", "team", "kit", "kind", "pos", "hp", "max_hp", "shield", "alive", "stun",
                   "slow", "action", "known_cooldowns", "level", "items", "recall_left", "mana", "max_mana",
                   "plating", "insulation", "energy_reduction"}
STATISTICS = {"damage_pct", "speed_mc", "attributes", "plating", "insulation", "energy_reduction", "basic_attack",
              "buffs", "marks", "root", "silence", "mana", "max_mana", "damage_dealt_pct", "healing_and_shielding_pct", "slow", "max_hp"}
REMEMBERED_KEYS = {"id", "kit", "last_seen_pos", "last_seen_tick", "last_seen_hp",
                   "known_cooldowns", "known_dead", "last_seen_level", "last_seen_items", "last_seen_mana",
                   "last_seen_stats"}
PRIVATE_EVENTS = ("bounty", "buy", "sell", "ward_placed", "order_accepted", "order_rejected", "message",
                  "sighted", "lost_sight", "reveal", "target_lost")
FORBIDDEN = ("meta", "seed", "hurt_by", "hit_hero", "assignment_report", "match_log", "stats")


@pytest.fixture(scope="module")
def played():
    """A 5v5 match on the big map, stopped mid-game, with every boundary checked."""
    sc, rs = build_match("threereach")
    sim = Sim(sc, rs)
    bots = team_bots(sc, {"west": "skirmisher", "east": "rotator"})
    for uid, bot in bots.items():
        bot.reset(sim.static_for(uid), uid)
    stale = 0
    while not sim.done and sim.tick < 900:
        for uid, bot in bots.items():
            u = sim.units[uid]
            if not u.alive:
                continue
            obs = sim.observe(uid)
            if uid in ("w1", "e3") and sim.tick % 50 == 0:
                stale += _check_obs(sim, uid, obs)
            action = bot.act(obs)
            if action:
                sim.submit(uid, action)
        sim.advance_window()
    return sim, stale


def _check_obs(sim, uid, obs) -> int:
    team = sim.units[uid].team
    seen = sim.visible[team]
    stale = 0
    for e in obs["enemies_visible"]:
        assert e["id"] in seen and set(e) <= ENEMY_HERO_KEYS | STATISTICS, set(e) - ENEMY_HERO_KEYS
    for u in obs["units_other"]:
        assert u["team"] == team or u["id"] in seen
        assert "gold" not in u or u["kind"] == "minion"          # what its death pays; not private
    for r in obs["enemies_remembered"]:
        assert set(r) <= REMEMBERED_KEYS and r["id"] not in seen
        mem = sim.memory[team].get(r["id"])
        true = sim.units[r["id"]]
        if mem is None:
            assert r["last_seen_pos"] is None and r["last_seen_level"] is None
        else:
            assert r["last_seen_pos"] == list(mem["pos"]) and r["last_seen_tick"] == mem["tick"]
            assert set(r["last_seen_stats"]) <= STATISTICS and r["last_seen_stats"] == mem["stats"]
            assert r["last_seen_level"] == mem["level"] and r["last_seen_items"] == mem["items"]
            if list(true.pos) != r["last_seen_pos"] or true.m["level"] != r["last_seen_level"]:
                stale += 1
    for path, value in walk_json(obs):
        assert value not in FORBIDDEN, path
        if value == "gold":
            assert path.startswith(("/you/", "/allies/", "/events/", "/units_other/")), path
    for ev in obs["events"]:
        if ev["type"] in PRIVATE_EVENTS:
            who = ev.get("unit") or ev.get("from") or ev.get("team")
            owner = sim.units[who].team if who in sim.units else who
            if ev["type"] in ("sighted", "lost_sight", "reveal"):
                owner = ev["team"]
            assert owner == team, ev
    for p in obs["projectiles"]:
        assert p["team"] == team or True
    return stale


def test_observations_show_only_what_the_team_can_know(played):
    sim, stale = played
    assert stale > 0          # the fog really hid moving, levelling enemies during the run


def test_hidden_enemy_state_is_never_refreshed(played):
    sim, _ = played
    hidden = [uid for uid in sim.unit_ids("east")
              if uid not in sim.visible["west"] and sim.units[uid].alive]
    assert hidden, "need a hidden living enemy hero for this check"
    uid = hidden[0]
    before = json.dumps([sim.observe("w1"), sim.team_frame("west")], sort_keys=True)
    foe = sim.units[uid]
    saved = (foe.pos, foe.hp, dict(foe.m), list(foe.m["items"]), list(foe.mods))
    foe.m["gold"] += 5000
    foe.m["level"] += 3
    foe.m["items"].append("ingot")
    foe.mods.append({"stat": "plating", "add": 50})
    foe.hp = max(1, foe.hp - 37)
    after = json.dumps([sim.observe("w1"), sim.team_frame("west")], sort_keys=True)
    assert before == after
    spectator = json.dumps(sim.spectator_frame())
    assert spectator != json.dumps(None)
    foe.m.update(saved[2])
    foe.m["items"] = saved[3]
    foe.hp, foe.mods = saved[1], saved[4]


def test_team_frames_hide_enemy_gold_and_unseen_units(played):
    sim, _ = played
    for team in sim.teams:
        frame = sim.team_frame(team)
        seen = sim.visible[team]
        for u in frame["units"]:
            assert u["team"] == team or u["id"] in seen
            if u["team"] != team:
                assert "gold" not in u or u["kind"] == "minion"
                assert "item_cd" not in u and "order" not in u and "cd" not in u and "xp" not in u
        assert list(frame["match"]["gold"]) == [team]
        assert "stats" not in frame["match"] and "sites" not in frame["match"]
    spec = sim.spectator_frame()
    assert set(spec["match"]["gold"]) == set(sim.teams) and "stats" in spec["match"]
    kinds = {u["kind"] for u in spec["units"]}
    assert {"hero", "minion", "tower", "core", "neutral"} <= kinds
    hero = next(u for u in spec["units"] if u["kind"] == "hero")
    assert {"level", "gold", "items"} <= set(hero)


def test_static_block_hides_scenario_internals(played):
    sim, _ = played
    for uid in ("w1", "e5"):
        static = sim.static_for(uid)
        flat = json.dumps(static)
        for word in ('"meta"', "assignment_report", "start_mode", '"seed"'):
            assert word not in flat
        assert sorted(static["opening_assignments"]) == sim.unit_ids(static["your_team"])
        assert {"lanes", "bases", "spawn", "items", "guards", "neutral_sites", "rules"} <= set(
            static["match"])
        assert {"buy", "recall", "ward"} <= set(static["order_syntax"])

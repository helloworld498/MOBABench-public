"""Every clocked match feature fires on the tick the rules say it does."""
from matchkit import (add_minion, events, give, place, quiet, run_until, step, tiny_match)

from mobabench.sim import effective_stats, verify_replay


def stats(sim, uid):
    u = sim.units[uid]
    return effective_stats(u, sim.kits[u.kit], sim.tick)


def test_waves_spawn_on_schedule_at_both_lane_ends():
    sim, _, _ = tiny_match()
    step(sim, 5)
    assert not [u for u in sim.units.values() if u.kind == "minion"]
    step(sim, 1)                                   # tick 5: first minion of each team
    assert sorted(u.id for u in sim.units.values() if u.kind == "minion") == ["em0001", "wm0001"]
    assert sim.units["wm0001"].pos[1] == 5 and sim.units["em0001"].pos[1] == 5
    step(sim, 4)                                   # tick 9: second (stagger 4)
    assert len([u for u in sim.units.values() if u.kind == "minion"]) == 4
    run_until(sim, lambda s: s.tick > 66)
    assert [ev["tick"] for ev in events(sim, "wave")] == [5, 65]
    assert events(sim, "wave")[0]["next_wave_tick"] == 65


def test_minions_march_meet_and_fight_and_towers_shoot_them():
    sim, _, _ = tiny_match(over={"boss": {"first_spawn_tick": 10 ** 6}})
    assert run_until(sim, lambda s: any(
        ev["src"].startswith("wm") and ev["dst"].startswith("em")
        for ev in events(s, "attack_hit")), 200)
    hero_hits = [ev for ev in events(sim, "attack_hit") if ev["dst"] in sim.hero_ids]
    assert not hero_hits                            # idle heroes in base are never reached


def test_passive_gold_and_level_growth():
    sim, _, _ = tiny_match(over=quiet())
    start = sim.units["w1"].m["gold"]
    step(sim, 51)
    assert sim.units["w1"].m["gold"] == start + 10    # 1 gold every 5 ticks, ticks 5..50
    before = stats(sim, "w1")
    hp = sim.units["w1"].hp
    sim.match.reward(sim, sim.units["w1"], 0, 80, "test")
    after = stats(sim, "w1")
    assert sim.units["w1"].m["level"] == 2 and events(sim, "level_up", unit="w1")
    assert after["max_hp"] == before["max_hp"] + 1200 * 6 // 100
    assert sim.units["w1"].hp == hp + (after["max_hp"] - before["max_hp"])
    assert after["damage_pct"] == 105


def test_buy_only_in_base_and_items_change_stats():
    sim, _, _ = tiny_match(over=quiet())
    w1 = sim.units["w1"]
    w1.m["gold"] = 1000
    base = stats(sim, "w1")
    give(sim, "w1", {"kind": "buy", "item": "edge"})
    step(sim)
    assert w1.m["items"] == ["edge"] and w1.m["gold"] == 650
    assert stats(sim, "w1")["damage_pct"] == base["damage_pct"] + 20
    give(sim, "w1", {"kind": "buy", "item": "plate"})
    step(sim)
    assert stats(sim, "w1")["max_hp"] == base["max_hp"] + 250 and w1.hp == base["max_hp"] + 250
    place(sim, "w1", (10, 5))
    fb = give(sim, "w1", {"kind": "buy", "item": "treads"})
    assert fb[0]["status"] == "rejected" and fb[0]["reason"] == "not_in_base"
    place(sim, "w1", (4, 4))
    w1.m["gold"] = 10
    assert give(sim, "w1", {"kind": "buy", "item": "treads"})[0]["reason"] == "not_enough_gold"
    assert give(sim, "w1", {"kind": "buy", "item": "nope"})[0]["reason"] == "unknown_item"
    w1.m["gold"] = 5000
    give(sim, "w1", {"kind": "buy", "item": "treads"})
    step(sim)
    assert give(sim, "w1", {"kind": "buy", "item": "lens"})[0]["reason"] == "no_free_slot"
    assert stats(sim, "w1")["speed_mc"] == base["speed_mc"] + 50
    obs = sim.observe("w1")
    assert obs["you"]["items"] == ["edge", "plate", "treads"] and obs["you"]["gold"] == w1.m["gold"]


def test_buy_keeps_the_standing_order():
    sim, _, _ = tiny_match(over=quiet())
    sim.units["w1"].m["gold"] = 1000
    give(sim, "w1", {"kind": "move", "path": [[10, 5]]})
    step(sim)
    give(sim, "w1", {"kind": "buy", "item": "edge"})
    step(sim)
    assert sim.units["w1"].m["items"] == ["edge"]
    assert sim.units["w1"].order["kind"] == "move"


def test_recall_channel_completes_and_damage_interrupts():
    sim, _, _ = tiny_match(over=quiet())
    place(sim, "w1", (12, 6))
    step(sim)
    t0 = sim.tick
    give(sim, "w1", {"kind": "recall"})
    step(sim, 10)                                   # ticks t0 .. t0+9: still channelling
    assert sim.units["w1"].pos == (12, 6)
    assert sim.observe("w1")["you"]["recall_left"] == 0
    step(sim)                                       # tick t0+10: arrives
    assert sim.units["w1"].pos == (4, 4) and sim.units["w1"].order is None
    assert events(sim, "recall", unit="w1")[0]["tick"] == t0 + 10
    assert give(sim, "w1", {"kind": "recall"})[0]["reason"] == "already_in_base"
    # damage cancels the channel
    place(sim, "w1", (12, 6))
    place(sim, "e1", (13, 6))
    step(sim)
    give(sim, "w1", {"kind": "recall"})
    give(sim, "e1", {"kind": "attack", "target": "w1"})
    step(sim, 12)
    assert sim.units["w1"].pos == (12, 6) and sim.units["w1"].order is None
    assert events(sim, "interrupt", unit="w1", ability="recall", cause="damage")


def test_ward_charges_duration_and_vision():
    sim, _, _ = tiny_match(over=quiet())
    place(sim, "w1", (10, 6))
    step(sim)
    far = (18, 6)
    assert not sim.vision["west"] & sim.grid.bit((20, 6))
    assert give(sim, "w1", {"kind": "ward", "target": [14, 6]})[0]["reason"] == "out_of_range"
    assert give(sim, "w1", {"kind": "ward", "target": [12, 3]})[0]["reason"] == "blocked_cell"
    t0 = sim.tick
    give(sim, "w1", {"kind": "ward", "target": [13, 6]})
    step(sim)
    assert sim.units["w1"].m["wards"] == 0 and len(sim.wards) == 1
    assert sim.wards[0]["expire"] == t0 + 30
    assert give(sim, "w1", {"kind": "ward", "target": [12, 6]})[0]["reason"] == "no_ward_charges"
    place(sim, "w1", (4, 4))                        # walk away; base refills the charge
    step(sim, 2)
    assert sim.units["w1"].m["wards"] == 1
    assert sim.vision["west"] & sim.grid.bit(far)   # the ward still watches the lane
    run_until(sim, lambda s: s.tick > t0 + 30)
    assert not sim.wards and not sim.vision["west"] & sim.grid.bit(far)


def test_hero_respawn_timer_and_public_announcement():
    sim, _, _ = tiny_match(over=quiet())
    place(sim, "w1", (14, 6))
    place(sim, "e2", (16, 6))                       # quill, ranged
    step(sim)
    sim.units["w1"].hp = 1
    give(sim, "e2", {"kind": "attack", "target": "w1"})
    assert run_until(sim, lambda s: not s.units["w1"].alive, 40)
    died = events(sim, "death", unit="w1")[0]["tick"]
    assert sim.units["w1"].m["respawn"] == died + 20 + 10 * (died // 600)
    assert sim.units["e2"].m["gold"] >= 150 and sim.units["e2"].m["kills"] == 1
    assert sim.observe("w2")["allies"][0]["respawn_in"] == sim.units["w1"].m["respawn"] - sim.tick
    assert run_until(sim, lambda s: s.units["w1"].alive, 60)
    back = events(sim, "respawn", unit="w1")[0]
    assert back["tick"] == died + 20 and sim.units["w1"].pos == (4, 4)
    assert sim.units["w1"].hp == stats(sim, "w1")["max_hp"]
    assert "w1" not in sim.known_dead["east"]


def test_base_heals_only_out_of_combat():
    sim, _, _ = tiny_match(over=quiet())
    w1 = sim.units["w1"]
    w1.hp = 100
    step(sim)
    assert w1.hp == 100 + 1200 * 4 // 100
    w1.m["hurt"] = sim.tick                         # just took damage
    hp = w1.hp
    step(sim, 5)
    assert w1.hp == hp
    step(sim, 30)
    assert w1.hp > hp


def test_tower_prefers_minions_then_switches_to_an_aggressor_hero():
    sim, _, _ = tiny_match(over=quiet())
    add_minion(sim, "wmx", "west", (18, 5))
    place(sim, "w1", (19, 5))
    place(sim, "e1", (20, 6))
    step(sim, 2)
    assert sim.units["et_mid_1"].order["target"] == "wmx"
    sim.units["w1"].m["hit_hero"] = sim.tick        # w1 just damaged an enemy hero
    step(sim, 1)
    assert sim.units["et_mid_1"].order["target"] == "w1"
    assert run_until(sim, lambda s: any(ev["src"] == "et_mid_1" and ev["dst"] == "w1"
                                        for ev in events(s, "attack_hit")), 30)


def test_guarded_core_then_core_destruction_ends_the_match():
    sim, _, _ = tiny_match(over=quiet())
    place(sim, "w1", (26, 5))
    step(sim)
    fb = give(sim, "w1", {"kind": "attack", "target": "e_core"})
    assert fb[0]["status"] == "rejected" and fb[0]["reason"] == "target_invulnerable"
    core = next(s for s in sim.observe("w1")["structures"] if s["id"] == "e_core")
    assert core["vulnerable"] is False and core["alive"] is True
    sim.units["et_mid_1"].hp = 1
    place(sim, "w2", (17, 3))                       # quill next to the east tower
    step(sim)
    give(sim, "w2", {"kind": "attack", "target": "et_mid_1"})
    assert run_until(sim, lambda s: not s.units["et_mid_1"].alive, 40)
    assert events(sim, "structure_destroyed", unit="et_mid_1")
    assert sim.units["w1"].m["gold"] >= 200 + 100   # tower gold goes to the whole team
    core = next(s for s in sim.observe("w1")["structures"] if s["id"] == "e_core")
    assert core["vulnerable"] is True
    sim.units["e_core"].hp = 1
    give(sim, "w1", {"kind": "attack", "target": "e_core"})
    assert run_until(sim, lambda s: s.done, 60)
    assert sim.result["winner"] == "west" and sim.result["reason"] == "core_destroyed"


def test_time_cap_is_a_draw_without_tiebreak():
    sim, _, _ = tiny_match(over=quiet(), time_cap_ticks=30)
    sim.units["e_core"].hp = 1                      # nearly dead still is not a loss
    step(sim, 40)
    assert sim.done and sim.result == {"winner": None, "reason": "max_ticks", "tick": 30}


def test_camp_guard_aggro_leash_bounty_and_respawn():
    sim, _, _ = tiny_match(over=quiet())
    step(sim)
    guard = sim.units["nw1.1"]
    assert guard.pos == (8, 8) and guard.kind == "neutral"
    place(sim, "w2", (8, 4))                        # quill, range 6: far enough to kite
    step(sim)
    give(sim, "w2", {"kind": "attack", "target": "nw1.1"})
    assert run_until(sim, lambda s: guard.m["aggro"] == "w2", 30)
    full = sim.kits[guard.kit]["hp"]
    assert guard.hp < full
    give(sim, "w2", {"kind": "move", "path": [[20, 2]]})      # leave the leash
    assert run_until(sim, lambda s: guard.m["aggro"] is None and guard.pos == (8, 8)
                     and guard.hp == full, 150)
    gold = sim.units["w2"].m["gold"]
    place(sim, "w2", (8, 5))
    step(sim)
    give(sim, "w2", {"kind": "attack", "target": "nw1.1"})
    assert run_until(sim, lambda s: guard.m["aggro"] == "w2", 30)
    guard.hp = 1                                     # (an idle guard at home would reset)
    assert run_until(sim, lambda s: not guard.alive, 40)
    died = events(sim, "death", unit="nw1.1")[0]["tick"]
    share = events(sim, "bounty", source="camp")     # w1 (in base) is inside the share radius
    assert sorted((ev["unit"], ev["gold"], ev["xp"]) for ev in share) == [
        ("w1", 22, 25), ("w2", 22, 25)]
    assert sim.units["w2"].m["gold"] >= gold + 22 and sim.match.stats["west"]["camps"] == 1
    assert run_until(sim, lambda s: "nw1.2" in s.units, 80)
    assert sim.match.sites[0]["n"] == 2 and sim.tick == died + 50 + 1


def test_warden_spawn_buff_and_respawn_are_clocked_and_public():
    sim, _, _ = tiny_match(over={"waves": {"first_tick": 10 ** 6},
                                 "boss": {"buff": {"damage_pct": 25, "ticks": 50}}})
    step(sim, 30)
    assert "warden.1" not in sim.units
    step(sim)
    assert sim.units["warden.1"].pos == (15, 8)
    assert events(sim, "objective_spawned")[0]["tick"] == 30
    assert sim.observe("e1")["match"]["objectives"][0]["alive"] is True
    place(sim, "w2", (13, 6))
    step(sim)
    give(sim, "w2", {"kind": "attack", "target": "warden.1"})
    assert run_until(sim, lambda s: s.units["warden.1"].m["aggro"] == "w2", 30)
    sim.units["warden.1"].hp = 1
    assert run_until(sim, lambda s: not s.units["warden.1"].alive, 40)
    taken = events(sim, "objective_taken")[0]
    assert taken["team"] == "west" and taken["next_spawn_tick"] == taken["tick"] + 80
    assert stats(sim, "w1")["damage_pct"] == 125 and stats(sim, "e1")["damage_pct"] == 100
    for uid in ("w1", "e1"):                         # public to both teams
        assert sim.observe(uid)["match"]["buffs"]["west"] > 0
    assert run_until(sim, lambda s: "warden.2" in s.units, 120)
    assert events(sim, "objective_spawned")[1]["tick"] == taken["tick"] + 80
    run_until(sim, lambda s: s.tick > taken["tick"] + 50, 100)
    assert stats(sim, "w1")["damage_pct"] == 100    # the buff ran out


def test_projectile_travel_time_and_wall_block():
    sim, _, _ = tiny_match(over=quiet())
    place(sim, "w2", (10, 6))                       # quill: range 6, projectile 900 mc/tick
    place(sim, "e1", (15, 6))
    step(sim)
    give(sim, "w2", {"kind": "attack", "target": "e1"})
    assert run_until(sim, lambda s: events(s, "attack_hit", src="w2"), 30)
    launch = events(sim, "projectile", src="w2")[0]["tick"]
    hit = events(sim, "attack_hit", src="w2")[0]["tick"]
    assert hit - launch == -(-5000 // 900)          # ceil(distance / speed) = 6 ticks
    give(sim, "w2", {"kind": "hold"})
    step(sim, 12)
    # second shot: the target steps behind a pillar while the projectile is in flight
    place(sim, "w2", (9, 2))
    place(sim, "e1", (11, 2))
    step(sim)
    n = len(events(sim, "projectile", src="w2"))
    give(sim, "w2", {"kind": "attack", "target": "e1"})
    assert run_until(sim, lambda s: len(events(s, "projectile", src="w2")) > n, 30)
    hits = len(events(sim, "attack_hit", src="w2"))
    give(sim, "w2", {"kind": "hold"})
    place(sim, "e1", (14, 2))                       # pillar at x = 12 is now in between
    assert sim.observe("w1")["projectiles"] and sim.spectator_frame()["projectiles"]
    step(sim, 12)
    assert events(sim, "projectile_blocked", src="w2")
    assert len(events(sim, "attack_hit", src="w2")) == hits


def test_order_delay_is_public_and_shifts_delivery_and_replays():
    sim, sc, rs = tiny_match(over=quiet(), order_delay_ticks={"w1": 3})
    static = sim.static_for("e1")
    assert static["order_delay_ticks"] == {"e1": 0, "e2": 0, "w1": 3, "w2": 0}
    assert "ORDER DELAY" in static["rules_text"]
    for uid in ("w1", "e1"):
        fb = give(sim, uid, {"kind": "move", "path": [[14, 5]]})
        assert fb[0]["status"] == ("queued" if uid == "w1" else "accepted")
    step(sim, 6)
    acc = {ev["unit"]: ev["tick"] for ev in events(sim, "order_accepted")}
    assert acc == {"e1": 0, "w1": 3}
    step(sim, 30)
    replay = sim.replay()
    check = verify_replay(replay)
    assert check["ok"], check["mismatches"]
    plain, _, _ = tiny_match(over=quiet())
    assert "order_delay_ticks" not in plain.static_for("e1")

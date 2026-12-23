"""Rules m5: brush, camps of several kinds, river camps and the hunter item. m4 stays as it was."""
import json
from pathlib import Path

import pytest
from matchkit import add_minion, events, give, place, run_until, step

from mobabench.agents.prompt import user_prompt
from mobabench.match import build_match
from mobabench.match.baselines import make_player
from mobabench.match.setup import match_config
from mobabench.sim import Sim, verify_replay
from mobabench.sim.ruleset import effective_stats
from mobabench.sim.runner import run_episode

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"
M4_HASH = "399e7217b9bd04a6484009382ce3d6f1b6af650975fc8eda701b72b03ef46d75"
KNIFE = "trail_knife"
SIDE = {"w1": (4, 36), "w2": (4, 37), "w3": (4, 38), "w4": (3, 36), "w5": (3, 38),
        "e1": (70, 36), "e2": (70, 37), "e3": (70, 38), "e4": (71, 36), "e5": (71, 38)}


def game(ticks=0, heroes=None, **kw) -> Sim:
    """A quiet m5 match: no waves; the camps as in the rules."""
    cfg = json.loads(json.dumps(match_config("m5")))
    cfg["decision_interval_ticks"] = 1
    cfg["waves"]["first_tick"] = 10 ** 6
    sim = Sim(*build_match("bastion75", version="m5", heroes=heroes, match_cfg=cfg, **kw), 5)
    for uid, cell in SIDE.items():
        place(sim, uid, cell)
    step(sim, ticks)
    return sim


def camp(sim, kind, side="nw"):
    return next(s for s in sim.match.wilds.sites if s["camp"] == kind and s["id"].startswith(side))


def beside(sim, uid, target, gap=1):
    x, y = sim.units[target].pos
    for dx, dy in ((gap, 0), (-gap, 0), (0, gap), (0, -gap)):
        c = (x + dx, y + dy)
        if sim.grid.walkable(c) and sim.grid.los(c, (x, y)) and all(u.pos != c for u in sim.units.values() if u.alive):
            place(sim, uid, c)
            step(sim)                   # so that its team sees it
            return
    raise AssertionError("no room")


def finish(sim, uid, target):
    """The hero fights the creature; from the first hit on it is almost dead (unhurt ones heal at home)."""
    n = len(events(sim, "attack_hit", src=uid, dst=target))
    assert give(sim, uid, {"kind": "attack", "target": target})[0]["status"] == "accepted"
    assert run_until(sim, lambda s: len(events(s, "attack_hit", src=uid, dst=target)) > n, 60)
    if sim.units[target].alive:
        sim.units[target].hp = 1
        assert run_until(sim, lambda s: not s.units[target].alive, 60)
    step(sim)


def hunter(sim, uid, level=1):
    sim.units[uid].m["items"].append(KNIFE)
    sim.units[uid].m["level"] = level


def full(sim, uid):
    u = sim.units[uid]
    return effective_stats(u, sim.kits[u.kit], sim.tick)["max_hp"]


def patches(sim):
    return sorted({m for m in sim.grid.brush.values()}, key=lambda m: -bin(m).count("1"))


def cells(sim, mask):
    return sorted(c for c in sim.grid.brush if mask & sim.grid.bit(c))


def edge(sim):
    """(cells of the largest patch, one of them, a floor cell next to it outside brush)"""
    patch = cells(sim, patches(sim)[0])
    return next((patch, (x, y), c) for x, y in patch for c in ((x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1))
                if c not in sim.grid.brush and sim.grid.walkable(c))


# ------------------------------------------------------------------ m4 is a baseline now
def test_m4_hash_and_recorded_match_are_unchanged():
    for name in ("splitfork", "bastion75"):
        assert build_match(name, version="m4")[1]["hash"] == M4_HASH
    check = verify_replay(json.loads((FIXTURES / "m4_golden.json").read_text(encoding="utf-8")))
    assert check["ok"] and check["windows_checked"] == 150
    sc, rs = build_match("bastion75", version="m4")
    sim = Sim(sc, rs, 1)
    assert not sim.grid.covered and sim.match.wilds is None and "camps" not in sim.observe("w1")["match"]


@pytest.mark.parametrize("name", ["splitfork", "bastion65", "bastion75", "bastion85"])
def test_map_is_a_fair_mirror(name):
    sim = Sim(*build_match(name, version="m5"), 1)
    w = len(sim.grid.rows[0])
    assert all((w - 1 - x, y) in sim.grid.brush for x, y in sim.grid.brush)
    kinds = [[s["camp"] for s in sim.match.wilds.sites if s["id"].startswith(p)] for p in ("nw", "ne")]
    assert kinds[0] == kinds[1] and set(kinds[0]) <= set(sim.match.cfg["wilds"]["camps"])
    river = [s for s in sim.match.wilds.sites if s["camp"] == "skitter"]
    assert len(river) == (2 if name.startswith("bastion") else 0) and all(s["pos"][0] == w // 2 for s in river)


# ------------------------------------------------------------------------------- brush
def test_brush_hides_from_outside_and_a_ward_in_it_sees():
    sim = game()
    patch, inside, outside = edge(sim)
    place(sim, "e1", inside)
    place(sim, "w1", outside)
    step(sim)
    assert "e1" not in sim.visible["west"] and "w1" in sim.visible["east"]
    assert "e1" not in [u["id"] for u in sim.observe("w1")["enemies_visible"]]
    assert give(sim, "w1", {"kind": "attack", "target": "e1"})[0]["status"] == "rejected"
    ward = next(c for c in patch if c != inside and max(abs(c[0] - outside[0]), abs(c[1] - outside[1])) <= 2
                and sim.grid.los(outside, c))
    assert give(sim, "w1", {"kind": "ward", "target": list(ward)})[0]["status"] == "accepted"
    step(sim, 2)
    assert "e1" in sim.visible["west"] and events(sim, "sighted", unit="e1", team="west")


def test_two_units_in_one_patch_see_each_other():
    sim = game()
    patch = cells(sim, patches(sim)[0])
    a = patch[0]
    b = next(c for c in patch[1:] if sim.grid.los(a, c))
    place(sim, "w1", a)
    place(sim, "e1", b)
    step(sim)
    assert "e1" in sim.visible["west"] and "w1" in sim.visible["east"]


def test_attacking_out_of_brush_reveals():
    sim = game()
    _, a, b = edge(sim)
    place(sim, "e1", a)
    place(sim, "w1", b)
    step(sim)
    assert "e1" not in sim.visible["west"]
    give(sim, "e1", {"kind": "attack", "target": "w1"})
    step(sim, 15)
    assert events(sim, "reveal", unit="e1", team="west")


# ------------------------------------------------------------------------------- camps
def test_camps_appear_grow_and_pay_by_kind():
    sim = game(202)
    wilds = sim.match.wilds
    assert {s["camp"]: len(s["units"]) for s in wilds.sites} == {
        "gnawers": 3, "boulderback": 1, "runehorn": 1, "slasher": 1, "skitter": 0}
    uid = camp(sim, "boulderback")["units"][0]
    assert full(sim, uid) == sim.kits["boulderback"]["hp"] == sim.units[uid].hp
    late = game()
    camp(late, "boulderback")["next"] = late.tick = 1250            # step 2 of the growth
    step(late, 2)
    uid = camp(late, "boulderback")["units"][0]
    g = late.match.cfg["wilds"]["growth"]
    assert late.units[uid].hp == full(late, uid) == late.kits["boulderback"]["hp"] * (100 + 2 * g["hp_pct"]) // 100
    beside(late, "w1", uid)
    finish(late, "w1", uid)
    kind = late.match.cfg["wilds"]["camps"]["boulderback"]
    paid = events(late, "bounty", unit="w1", source="camp")[0]
    assert (paid["gold"], paid["xp"]) == (kind["gold"] * (100 + 2 * g["gold_pct"]) // 100,
                                          kind["xp"] * (100 + 2 * g["xp_pct"]) // 100)


def test_a_pack_answers_together_and_pays_each():
    sim = game(202)
    pack = list(camp(sim, "gnawers")["units"])
    beside(sim, "w1", pack[0])
    give(sim, "w1", {"kind": "attack", "target": pack[0]})
    assert run_until(sim, lambda s: events(s, "attack_hit", src="w1"), 60)
    step(sim, 2)
    assert all(sim.units[u].m["aggro"] == "w1" for u in pack)
    sim.units["w1"].hp = 900
    for u in pack:
        assert not events(sim, "camp_cleared")
        finish(sim, "w1", u)
    assert len(events(sim, "bounty", unit="w1", source="camp")) == 3
    assert [e["team"] for e in events(sim, "camp_cleared")] == ["west"] and sim.match.stats["west"]["camps"] == 1


def test_clearing_heals_and_the_runehorn_gives_its_buff():
    sim = game(202)
    uid = camp(sim, "runehorn")["units"][0]
    beside(sim, "w1", uid)
    w1 = sim.units["w1"]
    before = sim.match.combat.attributes(sim, w1)["force"]
    w1.hp = 500
    finish(sim, "w1", uid)
    heal = events(sim, "heal", ability="camp_cleared")[0]
    assert heal["amount"] == full(sim, "w1") * sim.match.cfg["wilds"]["clear_heal"]["max_hp_pct"] // 100
    buff = sim.match.cfg["wilds"]["camps"]["runehorn"]["buff"]
    assert sim.match.combat.attributes(sim, w1)["force"] == before + buff["force"]
    assert "rune" in [b["id"] for b in sim.observe("w1")["you"]["buffs"]]
    step(sim, buff["ticks"])
    assert sim.match.combat.attributes(sim, w1)["force"] == before


def test_river_camp_walks_never_attacks_and_leaves_a_beacon():
    sim = game(602)
    s = next(s for s in sim.match.wilds.sites if s["camp"] == "skitter")
    uid = s["units"][0]
    seen = set()
    for _ in range(120):
        step(sim)
        seen.add(sim.units[uid].pos)
    assert set(s["patrol"]) <= seen
    beside(sim, "w1", uid)
    hp = sim.units["w1"].hp
    finish(sim, "w1", uid)
    assert not sim.units[uid].alive and sim.units["w1"].hp >= hp
    beacon = events(sim, "beacon")[0]
    assert [w["team"] for w in sim.wards if w["id"] == beacon["ward"]] == ["west"]
    place(sim, "w1", SIDE["w1"])
    place(sim, "e1", (s["pos"][0], s["pos"][1] + 2))
    step(sim)
    assert "e1" in sim.visible["west"]


def test_a_team_knows_about_camps_only_what_it_saw():
    sim = game(202)
    s = camp(sim, "boulderback")
    uid = s["units"][0]
    view = lambda team: next(c for c in sim.match.wilds.view(team, sim.tick) if c["id"] == s["id"])
    place(sim, "e1", (sim.units[uid].pos[0] + 1, sim.units[uid].pos[1]))
    step(sim)
    place(sim, "e1", SIDE["e1"])
    step(sim, 2)
    assert view("east")["creatures_seen"] == 1
    beside(sim, "w1", uid)
    finish(sim, "w1", uid)
    assert view("west")["creatures_seen"] == 0 and view("west")["next_spawn_tick"] == s["next"]
    assert view("east")["creatures_seen"] == 1 and view("east")["next_spawn_tick"] is None
    assert not [1 for ev, seers, _ in sim.events if ev["type"] == "camp_cleared" and "east" in seers]
    unseen = next(c for c in sim.match.wilds.view("east", sim.tick) if c["id"] == camp(sim, "slasher")["id"])
    assert (unseen["last_seen_tick"], unseen["next_spawn_tick"]) == (None, None)        # its first tick has passed
    assert sim.observe("e1")["match"]["camps"] == sim.match.wilds.view("east", sim.tick)


# --------------------------------------------------------------------- the hunter item
def test_bonus_damage_and_healing_only_against_neutral_units():
    lost, gained = [], []
    for armed in (False, True):
        sim = game(202)
        uid = camp(sim, "boulderback")["units"][0]
        beside(sim, "w1", uid)
        if armed:
            hunter(sim, "w1")
        sim.units["w1"].hp = 500
        give(sim, "w1", {"kind": "attack_once", "target": uid})
        assert run_until(sim, lambda s: events(s, "attack_hit", src="w1"), 40)
        lost.append(full(sim, uid) - sim.units[uid].hp)
        gained.append(sum(e["amount"] for e in events(sim, "heal", dst="w1")))
    e = sim.match.items[KNIFE]["effect"]
    assert lost[1] == lost[0] * (100 + e["damage_pct"]) // 100
    assert gained == [0, lost[1] * e["heal_pct"] // 100]


def test_cull_is_exact_has_a_range_a_cooldown_and_a_lock():
    sim = game(202)
    uid = camp(sim, "boulderback")["units"][0]
    e = sim.match.items[KNIFE]["effect"]
    use = {"kind": "use", "item": KNIFE, "target": uid}
    for w in ("w1", "w2"):
        hunter(sim, w, 3)
    step(sim)
    far = give(sim, "w1", use)[0]
    assert far["status"] == "rejected" and far["reason"] in ("target_not_visible", "out_of_range")
    beside(sim, "w1", uid)
    beside(sim, "w2", uid)
    step(sim)
    assert give(sim, "w1", {**use, "target": "e1"})[0]["reason"] == "bad_target"
    assert give(sim, "w1", {"kind": "use", "item": KNIFE})[0]["status"] == "rejected"
    hp = sim.units[uid].hp
    assert give(sim, "w1", use)[0]["status"] == "accepted"
    step(sim)
    assert hp - sim.units[uid].hp == e["cull_base"] + 2 * e["cull_per_level"]
    assert give(sim, "w1", use)[0]["reason"] == "on_cooldown"
    assert give(sim, "w2", use)[0]["reason"] == "culled_recently"
    assert events(sim, "item_used", unit="w1", target=uid)


def test_a_cull_steals_an_objective():
    sim = game()
    nest = next(s for s in sim.match.sites if s.get("type") == "nest")
    nest["next"] = 5
    step(sim, 7)
    uid = nest["unit"]
    hunter(sim, "e1")
    beside(sim, "w1", uid)
    beside(sim, "e1", uid)
    give(sim, "w1", {"kind": "attack", "target": uid})
    assert run_until(sim, lambda s: events(s, "attack_hit", src="w1"), 60)
    sim.units[uid].hp = 200
    assert give(sim, "e1", {"kind": "use", "item": KNIFE, "target": uid})[0]["status"] == "accepted"
    step(sim)
    assert not sim.units[uid].alive and [e["team"] for e in events(sim, "objective_taken")] == ["east"]


def test_the_item_is_held_once_and_cuts_minion_gold():
    gold = []
    for armed in (False, True):
        sim = game()
        if armed:
            sim.units["w3"].m["gold"] = 1000
            assert give(sim, "w3", {"kind": "buy", "item": KNIFE})[0]["status"] == "accepted"
            step(sim)
            assert give(sim, "w3", {"kind": "buy", "item": KNIFE})[0]["reason"] == "already_held"
        place(sim, "w3", (36, 37))
        add_minion(sim, "em9", "east", (37, 37))
        sim.units["em9"].hp = 1
        step(sim)
        give(sim, "w3", {"kind": "attack", "target": "em9"})
        step(sim, 15)
        gold.append(events(sim, "bounty", unit="w3", source="minion")[0]["gold"])
    assert gold[1] == gold[0] * sim.match.items[KNIFE]["effect"]["minion_gold_pct"] // 100


# ----------------------------------------------------------------------------- the role
@pytest.mark.parametrize("name", ["splitfork", "threereach", "bastion65", "bastion75", "bastion85"])
def test_each_team_has_exactly_one_strider_and_every_lane_a_hero(name):
    sc, rs = build_match(name, version="m5")
    assert sc["match"]["striders"] == {"west": "w3", "east": "e3"}
    at = {u["id"]: tuple(u["assignment"]) for u in sc["units"] if u["kind"] == "hero"}
    w = len(sc["map"]["rows"][0])
    assert len(set(at.values())) == len(at)
    assert all(at["e" + i[1:]] == (w - 1 - c[0], c[1]) for i, c in at.items() if i[0] == "w")
    camps = [c["pos"] for c in sc["match"]["camps"] if c["id"].startswith("nw")]
    assert min(max(abs(at["w3"][0] - x), abs(at["w3"][1] - y)) for x, y in camps) <= 2
    lanes = [1, 1, 2] if len(sc["match"]["lanes"]) == 3 else [1, 1]
    assert sorted(sc["meta"]["assignment_report"]["lane_counts"].values()) == lanes
    assert "striders" not in build_match(name, version="m4")[0]["match"]


def test_only_the_strider_can_buy_the_item():
    sim = game()
    for uid in sim.hero_ids:
        sim.units[uid].m["gold"] = 1000
        got = give(sim, uid, {"kind": "buy", "item": KNIFE})[0]
        assert got["status"] == "accepted" if uid in ("w3", "e3") else got["reason"] == "not_your_role"


def test_every_agent_is_told_who_the_strider_is():
    sim = game()
    assert "exactly one Strider" in sim.rules_text() and "w3 for west, e3 for east" in sim.rules_text()
    told = {}
    for uid in ("w1", "w2", "w3", "w4", "w5"):
        st = sim.static_for(uid)
        assert st["match"]["striders"]["west"] == "w3"
        told[uid] = "You are your team's Strider" in user_prompt(st, sim.observe(uid))
        assert told[uid] or "Your team's Strider is w3; you are assigned to the lanes" in user_prompt(st, sim.observe(uid))
    assert told == {"w1": False, "w2": False, "w3": True, "w4": False, "w5": False}


def test_lanes_are_assigned_only_on_request():
    plain, _ = build_match("bastion75", version="m5")
    assert "lane_of" not in plain["match"] and "ASSIGNED LANES" not in game().rules_text()
    sim = game(assign_lanes=True)
    west = {"w1": "top", "w2": "mid", "w4": "bot", "w5": "bot"}
    assert sim.scenario["match"]["lane_of"] == {**west, **{"e" + k[1]: v for k, v in west.items()}}
    assert "may leave its lane at any time, for example to help its team" in sim.rules_text()
    for uid in ("w1", "w2", "w3", "w4", "w5"):
        st = sim.static_for(uid)
        assert st["match"]["lane_of"] == west           # its own team's only
        text = user_prompt(st, sim.observe(uid))
        assert "Lanes of your team: w1 top, w2 mid, w4 bot, w5 bot." in text
        assert (f"Your assigned lane is {west.get(uid)}. You may leave it whenever you decide to" in text) == (uid != "w3")
    told, _ = build_match("bastion75", version="m5", assign_lanes=True)
    del told["match"]["lane_of"]
    assert told == plain                                # nothing else differs


# ------------------------------------------------------------------- wards, moves, texts
def test_ward_charges_come_back_in_base():
    sim = game()
    full_charges = sim.match.cfg["wards"]["max_charges"]
    assert full_charges == sim.observe("w1")["you"]["wards"] == 2
    place(sim, "w1", (36, 37))
    give(sim, "w1", {"kind": "ward", "target": [36, 38]})
    step(sim, 2)
    assert sim.observe("w1")["you"]["wards"] == 1
    place(sim, "w1", SIDE["w1"])
    step(sim, 2)
    assert sim.observe("w1")["you"]["wards"] == 2


def test_teammates_do_not_block_each_other_for_good():
    moved = {}
    for ties in (None, "decided"):            # without the rule (m4) two equally fast allies never leave
        sim = game(heroes={t: ["thorn", "quill", "fang", "loom", "mend"] for t in ("west", "east")})
        sim.match.cfg["cell_ties"] = ties
        place(sim, "w1", (36, 36))
        place(sim, "w4", (36, 38))
        for uid in ("w1", "w4"):
            assert give(sim, uid, {"kind": "move", "path": [[37, 37], [44, 37]]})[0]["status"] == "accepted"
        step(sim, 60)
        moved[ties] = [sim.units[u].pos[0] > 38 for u in ("w1", "w4")]
    assert moved == {None: [False, False], "decided": [True, True]}


def test_enemies_who_want_one_cell_draw_for_it_evenly():
    winners = []
    for tick in range(0, 400, 10):
        sim = game()
        sim.tick = tick
        place(sim, "w1", (35, 37))
        place(sim, "e1", (37, 37))
        step(sim)
        give(sim, "w1", {"kind": "move", "path": [[40, 37]]})
        give(sim, "e1", {"kind": "move", "path": [[33, 37]]})
        run_until(sim, lambda s: any(s.units[u].pos == (36, 37) for u in ("w1", "e1")), 20)
        winners.append(next(u for u in ("w1", "e1") if sim.units[u].pos == (36, 37)))
    assert 10 <= winners.count("w1") <= 30


def test_texts_state_sight_wards_and_camps_without_advice():
    sim = game()
    text = sim.rules_text()
    for words in ("SIGHT, BRUSH AND WARDS", "What your team does not see is missing", "What a ward adds",
                  "each time it respawns", "Culling", "gnawers", "skitter", "never attacks", "trail_knife", "'~' is brush"):
        assert words in text, words
    for word in ("jungle", "smite", "should", "recommend", "gank"):
        assert word not in text.lower(), word
    st = sim.static_for("w1")
    assert st["map"]["legend"]["~"] == "brush" and "target" in st["order_syntax"]["use"]


def test_a_scripted_strider_match_replays():
    heroes = {t: ["thorn", "quill", "fang", "loom", "mend"] for t in ("west", "east")}
    sc, rs = build_match("bastion75", version="m5", heroes=heroes, time_cap_ticks=1200)
    players = {u["id"]: make_player("strider") for u in sc["units"] if u["kind"] == "hero"}
    r = run_episode(sc, players, rs, seed=3)
    stats = r["match_log"]["stats"]
    assert not r["errors"] and all(stats[t]["camps"] >= 3 for t in stats)
    assert verify_replay(json.loads(json.dumps(r)))["ok"]

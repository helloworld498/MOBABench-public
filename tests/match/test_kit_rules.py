"""Rules m4 shared by all ranked hero kits: skill points, casting, control, shields, parry, information, text."""
import copy
import json
import random
import re

import pytest
from kitkit import A, B, C, D, E, cast, dealt, field, left, more, order, speed
from matchkit import add_minion, check_invariants, events, give, place, step, walk_json
from test_ascension import FAR

from mobabench.agents import prompt
from mobabench.match import build_match
from mobabench.match.setup import match_config
from mobabench.sim import Sim
from mobabench.sim.kit_data import EFFECTS, OWN, PASSIVES

TEN = {"anvil", "thorn", "bastion", "rasp", "fang", "dart", "reaper", "quill", "loom", "mend"}


def reasons(sim, uid):
    return [e["reason"] for e in events(sim, "order_rejected", unit=uid)]


def level(sim, uid, ability, at=0):
    give(sim, uid, {"at": at, "kind": "level", "ability": ability})
    step(sim)


def fresh_field(lv, **who):
    sim = field(**who)
    for uid in sim.hero_ids:
        u = sim.units[uid]
        u.m["level"], u.m["kit"]["ranks"] = lv, dict.fromkeys(u.m["kit"]["ranks"], 0)
    return sim


# -------------------------------------------------------------------- skill points and ranks
def test_skill_points_ranks_and_their_levels():
    sim = fresh_field(1, w1=("dart", A), e1=("anvil", B))
    you = sim.observe("w1")["you"]
    assert (you["skill_points"], you["can_level"]) == (1, ["strike", "expose", "dash"]) and not any(you["ranks"].values())
    cast(sim, "w1", "strike", "e1")
    level(sim, "w1", "round_trip")
    level(sim, "w1", "bash")
    assert reasons(sim, "w1") == ["not_learned", "level_too_low", "unknown_ability"]
    assert sim.observe("w1")["you"]["skill_points"] == 1            # nothing was spent
    level(sim, "w1", "strike")
    level(sim, "w1", "strike")
    assert reasons(sim, "w1")[-1] == "no_skill_point"
    need = {}
    for lv in range(2, 13):
        sim.units["w1"].m["level"] = lv
        for aid in ("strike", "round_trip"):
            rank = sim.units["w1"].m["kit"]["ranks"][aid]
            while aid in sim.observe("w1")["you"]["can_level"]:
                level(sim, "w1", aid)
                rank += 1
                need[aid, rank] = lv
    assert need == {("strike", 2): 3, ("strike", 3): 5, ("round_trip", 1): 4, ("round_trip", 2): 8, ("round_trip", 3): 12}
    level(sim, "w1", "strike")
    assert reasons(sim, "w1")[-1] == "highest_rank" and sim.observe("w1")["you"]["skill_points"] == 6      # kept


def test_level_is_instant_keeps_the_order_and_counts_as_one():
    sim = fresh_field(5, w1=("dart", A))
    give(sim, "w1", {"at": 0, "kind": "move", "path": [[50, 18]]})
    step(sim, 3)
    level(sim, "w1", "dash")
    assert sim.observe("w1")["you"]["order"]["kind"] == "move"
    out = sim.submit("w1", {"orders": [{"at": i, "kind": "level", "ability": "strike"} for i in range(4)]})
    assert "too_many_orders" in json.dumps(out)


def test_ranked_abilities_do_not_grow_with_the_level_but_basic_attacks_do():
    for lv, basic in ((1, 105), (11, 157)):
        sim = field(level=lv, w1=("dart", A), e1=("anvil", B), e2=("quill", C))
        sim.units["e1"].hp = 10 ** 6
        cast(sim, "w1", "strike", "e1", 6)
        cast(sim, "w1", "attack", "e1")
        assert dealt(sim, "w1", "e1") == [130, basic]

    def grow(cfg):
        cfg["mechanics"]["hero_kits"]["spell_growth_pct"] = 5
    sim = field(grow, level=11, w1=("dart", A), e1=("anvil", B), e2=("quill", C))
    cast(sim, "w1", "strike", "e1")
    assert dealt(sim, "w1", "e1") == [195]                    # the old growth, kept for comparison


def test_cooldowns_are_rounded_to_the_nearest_tick():
    for recovery, want in ((0, 90), (8, 83), (13, 80), (24, 73)):     # 83.33, 79.65, 72.58
        sim = field(w1=("dart", A), e1=("anvil", B))
        more(sim, "w1", recovery=recovery)
        cast(sim, "w1", "strike", "e1")
        assert left(sim, "w1", "strike") == want - 1


def test_a_cast_that_fails_costs_nothing():
    sim = field(w1=("loom", A), e1=("anvil", (46, 18)))
    sim.units["w1"].m["mana"] = 40000
    order(sim, "w1", "burst", list(B))
    step(sim)
    assert reasons(sim, "w1") == ["not_enough_mana"] and left(sim, "w1", "burst") <= 0
    assert 40000 <= sim.units["w1"].m["mana"] < 41000
    # approaching when the mana runs out: the order ends, nothing is spent
    sim = field(w1=("loom", (30, 18)), e1=("anvil", (37, 18)))
    order(sim, "w1", "shuttle", "e1")
    step(sim, 2)
    sim.units["w1"].m["mana"], told = 0, ""
    for _ in range(12):
        step(sim)
        told += json.dumps(sim.observe("w1")["feedback"])
    assert left(sim, "w1", "shuttle") <= 0 and not dealt(sim) and "not_enough_mana" in told


# ------------------------------------------------------------------------------- control
def test_root_and_silence():
    sim = field(w1=("dart", A), e1=("anvil", B))
    on, t = sim.units["w1"].m["on"], sim.tick
    on["root"] = t + 10
    order(sim, "w1", "dash", [33, 18])
    step(sim, 9)
    assert sim.units["w1"].pos == A and not events(sim, "cast", src="w1")     # it waits
    assert not sim.observe("w1")["available"]["dash"]
    step(sim, 2)
    assert sim.units["w1"].pos != A
    place(sim, "w1", A)
    on["root"] = sim.tick + 20
    cast(sim, "w1", "attack", "e1")
    cast(sim, "w1", "strike", "e1")
    assert len(events(sim, "cast", src="w1")) == 3                            # rooted heroes strike
    on["root"], on["silence"] = 0, sim.tick + 20
    seen = sim.observe("e1")["enemies_visible"][0]
    assert seen["silence"] == 20 and seen["root"] == 0
    available = sim.observe("w1")["available"]
    assert not any(available[a] for a in ("strike", "expose", "dash", "round_trip"))
    n = len(events(sim, "cast", src="w1"))
    cast(sim, "w1", "expose", "e1", 5)
    cast(sim, "w1", "attack", "e1", 5)
    assert [e["ability"] for e in events(sim, "cast", src="w1")[n:]] == ["attack"]


def test_the_strongest_slow_counts_and_a_weaker_one_returns():
    sim = field(w1=("bastion", A), w2=("thorn", (36, 19)), e1=("quill", B))
    was = speed(sim, "e1")
    cast(sim, "w2", "needle_fan", list(B))
    t = sim.tick - 1
    step(sim, 5)
    cast(sim, "w1", "shield_slam", "e1")                       # 30% for 15 ticks, five ticks later
    assert speed(sim, "e1") == was * 65 // 100
    while sim.tick <= t + 15:
        step(sim)
    assert speed(sim, "e1") == was * 70 // 100
    step(sim, 6)
    assert speed(sim, "e1") == was


def test_pushes_of_one_tick_are_simultaneous():
    # from both sides, equally far: it stays
    sim = field(w1=("bastion", A), w2=("bastion", C), e1=("quill", B))
    order(sim, "w1", "repulse")
    order(sim, "w2", "repulse")
    step(sim)
    assert sim.units["e1"].pos == B and len(dealt(sim, dst="e1")) == 2
    # two in a row move together
    sim = field(w1=("bastion", A), e1=("quill", B), e2=("dart", C))
    cast(sim, "w1", "repulse")
    assert (sim.units["e1"].pos, sim.units["e2"].pos) == ((39, 18), (40, 18))
    # a unit that does not move stops both, after they closed up
    sim = field(w1=("bastion", A), e1=("quill", B), e2=("dart", C), w3=("dart", E))
    cast(sim, "w1", "repulse")
    assert (sim.units["e1"].pos, sim.units["e2"].pos) == (C, D)


def test_two_wells_pull_like_one_order():
    want = None
    for first, second in (("w1", "w2"), ("w2", "w1")):
        sim = field(w1=("loom", (31, 17)), w2=("loom", (31, 19)), e1=("quill", (37, 18)), e2=("dart", (36, 17)))
        for uid in (first, second):
            order(sim, uid, "gravity", [35, 18] if uid == "w1" else [35, 19])
        step(sim, 20)
        now = {i: sim.units[i].pos for i in sim.hero_ids}
        assert want in (None, now)
        want = now


# ------------------------------------------------------------------------------- shields
def test_shields_add_up_and_the_one_ending_first_is_used_first():
    sim = field(w1=("mend", A), w2=("anvil", (36, 19)), w3=("rasp", C), e1=("dart", D), e2=("quill", (39, 19)))
    cast(sim, "w1", "aegis", "w3")                             # 100 until +25
    cast(sim, "w2", "guard", "w3")                             # 110 until +30
    assert sim.units["w3"].shield == 210
    cast(sim, "e1", "attack", "w3")                            # 105
    assert [s["amount"] for s in sim.observe("w3")["you"]["shields"]] == [105]
    hp = sim.units["w3"].hp
    cast(sim, "w2", "guard", "w3")                             # the same source: renewed, not added
    assert sim.units["w3"].shield == 110 and sim.units["w3"].hp == hp
    enemy = next(e for e in sim.observe("e1")["enemies_visible"] if e["id"] == "w3")
    assert enemy["shield"] == 110 and "shields" not in enemy


# --------------------------------------------------------------------------------- parry
def test_parry_stops_the_first_direct_hit_of_a_hero_and_all_its_control():
    sim = field(w1=("rasp", A), e1=("anvil", B), e3=("dart", (36, 19)))
    ranks = sim.units["w1"].m["kit"]["ranks"]
    ranks["parry"] = 3
    sim.units["w1"].ready["parry"] = 0
    order(sim, "w1", "parry")
    order(sim, "e1", "bash", "w1")                             # the same tick: the stance comes first
    step(sim)
    assert not dealt(sim, "e1", "w1") and sim.units["w1"].stun_until <= sim.tick
    assert sim.units["e1"].stun_until == sim.tick - 1 + 10
    cast(sim, "e3", "strike", "w1")
    assert dealt(sim, "e3", "w1")                              # one only


def test_parry_and_bolts_areas_minions():
    sim = field(w1=("rasp", A), e1=("quill", (41, 18)))
    cast(sim, "e1", "piercing_bolt", list(A), 4)
    cast(sim, "w1", "parry", ticks=4)
    assert events(sim, "parry", src="e1") and not dealt(sim, "e1", "w1")
    sim = field(w1=("rasp", A), e1=("bastion", B))
    add_minion(sim, "em0001", "east", (36, 19))
    cast(sim, "w1", "parry")
    order(sim, "e1", "repulse")
    step(sim, 7)
    assert dealt(sim, "e1", "w1") == [55] and sim.units["w1"].pos == (34, 18) and not events(sim, "parry")


# -------------------------------------------------------------------------------- deaths
def test_heroes_kill_each_other_on_one_tick_and_death_clears_everything_temporary():
    sim = field(w1=("reaper", A), e1=("reaper", B), w2=("anvil", FAR["w2"]))
    for uid, foe in (("w1", "e1"), ("e1", "w1")):
        sim.units[uid].hp = 50
        sim.match.hk.put_shield(sim.units[uid], "x", 5, sim.tick + 500)
        order(sim, uid, "final_cut", foe)
    step(sim, 4)
    assert not sim.units["w1"].alive and not sim.units["e1"].alive
    for uid in ("w1", "e1"):
        st = sim.units[uid].m["kit"]
        assert not (st["recast"] or st["buffs"] or st["shields"] or st["later"] or st["charges"]) and st["ranks"]["sever"] == 1
        assert sim.units[uid].m["on"] == {}
    more(sim, "w1")
    while not sim.units["w1"].alive:
        step(sim)
    assert "final_cut" not in sim.observe("w1")["you"]["recast"] and sim.units["w1"].shield == 0


def test_bolts_and_fields_outlive_their_user_later_hits_do_not():
    sim = field(w1=("loom", A), w2=("rasp", (36, 19)), e1=("anvil", (37, 19)))
    cast(sim, "w1", "burst", [37, 19])
    cast(sim, "w2", "double_cut", "e1")
    for uid in ("w1", "w2"):
        sim.units[uid].hp = 1
        sim.units[uid].alive = True
    sim.units["e1"].hp = 10 ** 6
    cast(sim, "e1", "attack", "w2", 1)
    sim.units["w2"].alive, sim.units["w2"].hp = False, 0
    sim.units["w1"].alive, sim.units["w1"].hp = False, 0
    step(sim, 14)
    assert dealt(sim, "w1", "e1") == [135] and len(dealt(sim, "w2", "e1")) == 1


# --------------------------------------------------------------------------- information
def test_an_enemy_learns_only_what_it_can_see():
    sim = field(w1=("loom", A), e1=("anvil", (41, 18)))
    sim.units["w1"].m["kit"]["ranks"]["burst"] = 3
    sim.units["w1"].m["level"] = 7
    level(sim, "w1", "snare")
    assert events(sim, "rank_up", unit="w1")
    spied = [ev for ev in sim.observe("e1")["events"] if ev["type"] == "rank_up"]
    foe = next(e for e in sim.observe("e1")["enemies_visible"] if e["id"] == "w1")
    keys = {k for _, k in walk_json(foe)}
    assert not spied and not keys & {"ranks", "skill_points", "can_level", "recast", "shields", "cd", "order", "gold"}
    assert foe["known_cooldowns"]["burst"] == {"basis": "unknown"}
    more(sim, "w1", recovery=50)
    cast(sim, "w1", "burst", [40, 18])
    known = next(e for e in sim.observe("e1")["enemies_visible"] if e["id"] == "w1")["known_cooldowns"]["burst"]
    assert (known["rank"], known["ready_in_ticks"]) == (3, 69)                 # the kit's number, not Recovery
    place(sim, "w1", (20, 18))
    sim.units["w1"].m["kit"]["ranks"]["burst"] = 1
    step(sim)
    cast(sim, "w1", "burst", [21, 18])
    assert sim.match.hk.seen["east"]["w1"]["burst"] == 3                       # a cast out of sight tells nothing


def test_buffs_of_enemies_come_without_their_end():
    sim = field(w1=("quill", A), e1=("anvil", (41, 18)))
    cast(sim, "w1", "overdrive")
    cast(sim, "w1", "charged_volley")
    mine = {b["id"]: b for b in sim.observe("w1")["you"]["buffs"]}
    foe = {b["id"]: b for b in next(e for e in sim.observe("e1")["enemies_visible"] if e["id"] == "w1")["buffs"]}
    assert mine["overdrive"]["ticks_left"] == 48 and mine["next_attack:charged_volley"]["attacks"] == 3
    assert set(foe) == {"overdrive"} and "ticks_left" not in foe["overdrive"]


def test_bolts_are_visible_only_over_cells_in_sight():
    sim = field(w1=("quill", (20, 18)), e1=("anvil", (28, 18)))
    sim.units["e1"].hp = 10 ** 6
    cast(sim, "w1", "piercing_bolt", [27, 18], 3)
    mine = sim.observe("w1")["projectiles"]
    assert mine[0]["ability"] == "piercing_bolt" and mine[0]["pos"] == [22.0, 18.0] and mine[0]["target"] == [28, 18]
    seen = sim.observe("e1")["projectiles"]
    assert bool(seen) == bool(sim.vision["east"] & sim.grid.bit((22, 18)))
    place(sim, "e1", FAR["e1"])
    step(sim)
    assert not sim.observe("e1")["projectiles"]


def test_hits_on_somebody_out_of_sight_are_not_told():
    cell = next((x, y) for y in range(20, 50) for x in range(25, 50) if hidden_pair(x, y))
    sim = field(w1=("loom", cell), e1=("anvil", (cell[0] + 6, cell[1])))
    assert "e1" not in sim.visible["west"]
    cast(sim, "w1", "burst", [cell[0] + 6, cell[1]], 13)
    assert dealt(sim, "w1", "e1") == [135]
    told = json.dumps([ev for ev, seers, _ in sim.events if "west" in seers and ev["type"] == "attack_hit"])
    assert "e1" not in told


def hidden_pair(x, y, grid=Sim(*build_match("bastion75", version="m4")).grid) -> bool:
    """Two floor cells six apart without a line of sight between them, away from anything that sees one of them."""
    return grid.walkable((x, y)) and grid.walkable((x + 6, y)) and not grid.los((x, y), (x + 6, y))


# ---------------------------------------------------------------------------- data and text
def test_the_ten_kits_are_complete_and_only_these_heroes_can_be_picked():
    rs = build_match("bastion75", version="m4")[1]
    ranked = {k for k, v in rs["kits"].items() if "passive" in v}
    assert ranked == TEN and len({rs["kits"][k]["passive"]["id"] for k in TEN}) == 10
    for k in TEN:
        assert [a.get("slot") for a in rs["kits"][k]["abilities"]] == [None, "q", "w", "e", "r"]
    used = {e["type"] for k in TEN for a in rs["kits"][k]["abilities"][1:] for part in ("effects", "own")
            for e in a.get(part, [])}
    assert used <= set(EFFECTS) | set(OWN) and {rs["kits"][k]["passive"]["id"] for k in TEN} <= set(PASSIVES)
    with pytest.raises(ValueError):
        Sim(*build_match("bastion75", version="m4", heroes={"west": ["duelist"] * 5, "east": ["dart"] * 5}))


@pytest.mark.parametrize("change", [
    lambda c: c.update(rank_levels=[1, 3]), lambda c: c.update(rank_levels=[3, 1, 5]),
    lambda c: c.update(spell_growth_pct=-1), lambda c: c.update(more=1), lambda c: c.pop("ultimate_levels")])
def test_wrong_settings_are_refused(change):
    cfg = match_config("m4")
    change(cfg["mechanics"]["hero_kits"])
    with pytest.raises(ValueError):
        Sim(*build_match("bastion75", match_cfg=cfg))


def test_a_misspelled_kit_field_is_refused():
    sc, rs = build_match("bastion75", version="m4")
    for kid, path in (("anvil", ("abilities", 1)), ("anvil", ("passive",)), ("quill", ("abilities", 2, "own", 0))):
        bad = copy.deepcopy(rs)
        part = bad["kits"][kid]
        for p in path:
            part = part[p]
        part["cooldwn"] = 3
        with pytest.raises(ValueError):
            Sim(sc, bad)


def test_agents_read_every_number_and_no_labels():
    sc, rs = build_match("bastion75", version="m4", heroes={"west": sorted(TEN)[:5], "east": sorted(TEN)[5:]})
    static = Sim(sc, rs).static_for("w1")
    for kid in TEN:
        for ab, raw in zip(static["kits"][kid]["abilities"][1:], rs["kits"][kid]["abilities"][1:]):
            assert len(ab["text"]) > 40 and "{" not in ab["text"] and "effects" not in ab
            numbers = [n for part in ("effects", "own") for e in raw.get(part, []) for k, n in e.items()
                       if isinstance(n, list) and k != "used_by"]
            for n in numbers:
                assert "/".join("%g" % x for x in n) in ab["text"], (kid, ab["id"], n)
        assert static["kits"][kid]["passive"]["text"]
    text = prompt.system_prompt(static, "interactive")
    body = text.lower()
    for word in ("role", "shape", "assassin", "marksman", "tank", "fighter", "mage", "support", "you should", "best"):
        assert not re.search(r"\b%s\b" % word, body), word
    assert "larger one stays" not in body and body.count("add up") >= 2 and '"level"' in text
    kinds = prompt.answer_schema(static)["properties"]["orders"]["items"]["properties"]["kind"]["enum"]
    assert "level" in kinds
    assert prompt.to_engine_action({"orders": [{"at": 1, "kind": "level", "ability": "bash"}]})["orders"] == [
        {"at": 1, "kind": "level", "ability": "bash"}]


def test_older_rules_do_not_mention_any_of_it():
    static = Sim(*build_match("bastion75", version="m3.2")).static_for("w1")
    text = prompt.system_prompt(static, "interactive")
    assert static["rules_text"].count("larger one stays") == 2 and "HERO KITS" not in text and '"level", ' not in text
    assert "level" not in static["order_syntax"]


# ------------------------------------------------------------------- everything at once
def random_orders(rng, sim, uid):
    """Three random orders of a hero, mostly legal."""
    u, kit, out = sim.units[uid], sim.kits[sim.units[uid].kit], []
    foes = sorted(i for i in sim.visible[u.team] if sim.units[i].kind == "hero" and sim.units[i].team != u.team)
    for at in sorted(rng.sample(range(10), 3)):
        r, aid = rng.random(), rng.choice(sorted(kit["ranks"]))
        if r < 0.15 or not foes:
            o = {"kind": "level", "ability": aid}
        elif r < 0.35:
            o = {"kind": "attack", "target": rng.choice(foes)}
        elif r < 0.45:
            o = {"kind": "move", "path": [[rng.randint(30, 44), rng.randint(17, 19)]]}
        else:
            o, mode = {"kind": "cast", "ability": aid}, kit["ranks"][aid][0]["target"]
            if mode == "enemy":
                o["target"] = rng.choice(foes)
            elif mode == "ally":
                o["target"] = rng.choice([i for i in sim.hero_ids if sim.units[i].team == u.team])
            elif mode == "ground":
                o["target"] = [u.pos[0] + rng.randint(-5, 5), u.pos[1] + rng.randint(-2, 2)]
        out.append({"at": at, **o})
    return out


def melee(seed, west, east):
    rng = random.Random(seed)
    sim = Sim(*build_match("bastion75", version="m4", heroes={"west": west, "east": east}), seed)
    cells = rng.sample([(x, y) for x in range(27, 37) for y in (17, 18, 19)], 5)
    for i, (x, y) in enumerate(cells, 1):
        for uid, cell in (("w%d" % i, (x, y)), ("e%d" % i, (74 - x, y))):
            place(sim, uid, cell)
            sim.units[uid].m["level"] = 9
            sim.units[uid].hp = 4000
    return sim, rng


@pytest.mark.parametrize("seed", range(3))
def test_random_fights_stay_legal_and_repeat_exactly(seed):
    heroes = random.Random(seed).sample(sorted(TEN), 10)
    hashes = []
    for _ in range(2):
        sim, rng = melee(seed, heroes[:5], heroes[5:])
        for _ in range(25):
            for uid in sim.hero_ids:
                if sim.units[uid].alive:
                    sim.submit(uid, {"orders": random_orders(rng, sim, uid)})
            for _ in range(10):
                sim.step_tick()
                check_invariants(sim)
        json.dumps(sim.match.canonical())
        hashes.append(sim.state_hash())
    assert hashes[0] == hashes[1]


@pytest.mark.parametrize("seed", range(6))
def test_mirrored_orders_give_a_mirrored_fight(seed):
    """Neither side and no unit id has an advantage, whatever happens on one tick."""
    heroes = random.Random(seed).sample(sorted(TEN), 5)
    sim, rng = melee(seed, heroes, heroes)
    flip = lambda uid: ("e" if uid[0] == "w" else "w") + uid[1:]

    def mirror(o):
        o = dict(o)
        if "path" in o:
            o["path"] = [[74 - x, y] for x, y in o["path"]]
        if isinstance(o.get("target"), list):
            o["target"] = [74 - o["target"][0], o["target"][1]]
        elif "target" in o:
            o["target"] = flip(o["target"])
        return o
    state = lambda uid, f: (f(sim.units[uid].pos), sim.units[uid].hp, sim.units[uid].alive, sim.units[uid].shield,
                            sim.units[uid].ready, sim.units[uid].stun_until, sim.units[uid].slow_pct)
    for _ in range(25):
        for uid in [i for i in sim.hero_ids if i[0] == "w" and sim.units[i].alive]:
            orders = random_orders(rng, sim, uid)
            sim.submit(uid, {"orders": orders})
            sim.submit(flip(uid), {"orders": [mirror(o) for o in orders]})
        for _ in range(10):
            sim.step_tick()
            for uid in [i for i in sim.hero_ids if i[0] == "w"]:
                assert state(uid, lambda p: p) == state(flip(uid), lambda p: (74 - p[0], p[1])), (sim.tick, uid)

"""The abilities of Dart, Reaper, Quill, Loom and Mend under rules m4, with exact numbers."""
from kitkit import A, B, C, D, E, cast, dealt, field, hurt, left, more, order, ranks, speed, tempo
from matchkit import add_minion, events, place, step


# ---------------------------------------------------------------------- Dart
def test_cut_off_only_against_a_hero_alone_and_once_in_eight_seconds():
    sim = field(w1=("dart", A), e1=("anvil", B), e2=("quill", (41, 18)))
    sim.units["e1"].hp = 10 ** 6
    more(sim, "w1", force=100)
    cast(sim, "w1", "attack", "e1")
    assert dealt(sim, "w1", "e1") == [205]                      # e2 is 4 cells from it
    place(sim, "e2", (42, 18))
    cast(sim, "w1", "attack", "e1")
    assert sorted(dealt(sim, "w1", "e1")) == [65, 205, 205]
    step(sim, 78)
    cast(sim, "w1", "attack", "e1")
    assert len(dealt(sim, "w1", "e1")) == 4
    cast(sim, "w1", "attack", "e1")
    assert len(dealt(sim, "w1", "e1")) == 6


def test_only_strike_uses_the_mark_of_expose():
    sim = field(w1=("dart", A), e1=("anvil", B), e2=("quill", C))
    sim.units["e1"].hp = 10 ** 6
    more(sim, "w1", flux=100, force=100)
    cast(sim, "w1", "expose", "e1")
    assert sim.observe("e1")["you"]["marks"] == [{"by": "w1", "ability": "expose", "ticks_left": 40}]
    cast(sim, "w1", "attack", "e1")
    cast(sim, "w1", "strike", "e1")
    assert sorted(dealt(sim, "w1", "e1")) == [55 + 55, 205, 130 + 120 + 65]
    assert sim.units["w1"].lock_until == sim.tick - 1 + 5
    step(sim, 6)
    cast(sim, "w1", "strike", "e1")
    assert len(dealt(sim, "w1", "e1")) == 4
    cast(sim, "w1", "expose", "e1", 42)
    cast(sim, "w1", "strike", "e1")
    assert len(dealt(sim, "w1", "e1")) == 5                    # it has ended


def test_dash_next_to_the_marked_hero_gives_speed():
    sim = field(w1=("dart", A), e1=("anvil", E))
    was = speed(sim, "w1")
    cast(sim, "w1", "expose", "e1")
    cast(sim, "w1", "dash", [39, 18])
    assert sim.units["w1"].pos == D and speed(sim, "w1") == was + 30
    step(sim, 20)
    assert speed(sim, "w1") == was
    cast(sim, "w1", "dash", [35, 18])
    assert speed(sim, "w1") == was


def test_round_trip_there_three_hits_and_back():
    sim = field(w1=("dart", A), e1=("anvil", E))
    sim.units["e1"].hp = 10 ** 6
    more(sim, "w1", force=100)
    cast(sim, "w1", "round_trip", "e1")
    assert sim.units["w1"].pos == D
    step(sim, 5)
    assert dealt(sim, "w1", "e1") == [70, 70, 70]
    wait = left(sim, "w1", "round_trip")
    place(sim, "w3", A)                                        # somebody took the cell: next to it
    cast(sim, "w1", "round_trip", ready=False)
    x, y = sim.units["w1"].pos
    assert max(abs(x - 36), abs(y - 18)) == 1 and left(sim, "w1", "round_trip") == wait - 1
    order(sim, "w1", "round_trip", "e1")
    step(sim)
    assert events(sim, "order_rejected", unit="w1")[-1]["reason"] == "on_cooldown"


def test_the_lock_of_strike_delays_the_way_back():
    sim = field(w1=("dart", A), e1=("anvil", E))
    cast(sim, "w1", "round_trip", "e1")
    sim.units["w1"].ready["strike"] = 0
    cast(sim, "w1", "strike", "e1", ready=False)
    order(sim, "w1", "round_trip")
    step(sim, 4)
    assert sim.units["w1"].pos == D
    step(sim, 1)
    assert sim.units["w1"].pos == A


# ---------------------------------------------------------------------- Reaper
def test_sever_adds_missing_hp_with_a_limit_for_others():
    sim = field(w1=("reaper", A), e1=("anvil", B))
    hurt(sim, "e1", 50)
    cast(sim, "w1", "sever", "e1")
    assert dealt(sim, "w1", "e1") == [65 + 600 * 8 // 100]
    m = add_minion(sim, "em0001", "east", (36, 19))
    m.mods.append({"stat": "max_hp", "add": 5000})
    m.hp = 100
    step(sim)
    cast(sim, "w1", "sever", "em0001")
    hit = events(sim, "attack_hit", dst="em0001")[0]
    assert hit["amount"] + hit.get("resisted", 0) == 65 + 90


def test_brand_marks_and_attack_or_sever_uses_it():
    for user in ("attack", "sever"):
        sim = field(w1=("reaper", A), e1=("anvil", (41, 18)))
        more(sim, "w1", flux=100, force=100)
        cast(sim, "w1", "brand", [38, 18], 7)                   # it flies on past the cell
        assert dealt(sim, "w1", "e1") == [100]
        place(sim, "w1", (40, 18))
        cast(sim, "w1", user, "e1", 4)
        assert 35 + 35 in dealt(sim, "w1", "e1", added_by="brand")
        n = len(dealt(sim, "w1", "e1"))
        cast(sim, "w1", user, "e1", 4)
        assert len(dealt(sim, "w1", "e1")) == n + 1


def test_blink_needs_a_free_visible_floor_cell():
    sim = field(w1=("reaper", A), e1=("anvil", B))
    for cell, why in ((list(B), "cell_occupied"), ([36, 19], None), ([39, 19], "out_of_range")):
        place(sim, "w1", A)
        sim.units["w1"].ready["blink"] = 0
        order(sim, "w1", "blink", cell)
        n = len(events(sim, "order_rejected", unit="w1"))
        step(sim)
        new = events(sim, "order_rejected", unit="w1")[n:]
        assert [e["reason"] for e in new] == ([why] if why else []), cell
    assert sim.units["w1"].pos == A or sim.units["w1"].pos == (36, 19)
    ranks(sim, "w1", 2)
    place(sim, "w1", A)
    cast(sim, "w1", "blink", [39, 19])                          # 3.5 cells
    assert sim.units["w1"].pos == (39, 19)


def test_final_cut_is_pure_and_a_kill_gives_one_more_and_death_rhythm():
    sim = field(w1=("reaper", A), e1=("anvil", B), e2=("quill", (36, 19)), e3=("dart", (35, 18)))
    sim.units["e1"].mods = []                                   # resistances do not matter
    more(sim, "w1", force=100)
    u = sim.units["w1"]
    sim.units["e1"].hp = sim.units["e2"].hp = sim.units["e3"].hp = 150
    u.ready["blink"], u.ready["sever"] = sim.tick + 100, sim.tick + 61
    cast(sim, "w1", "final_cut", "e1", 4)
    assert dealt(sim, "w1", "e1") == [155] and not sim.units["e1"].alive
    assert left(sim, "w1", "blink") <= 0 and left(sim, "w1", "sever") == (61 - 3) // 2 - 1      # halved at the kill
    wait = left(sim, "w1", "final_cut")
    assert sim.observe("w1")["you"]["recast"]["final_cut"] == 50
    cast(sim, "w1", "final_cut", "e2", 4, ready=False)
    assert not sim.units["e2"].alive and left(sim, "w1", "final_cut") == wait - 4
    assert "final_cut" not in sim.observe("w1")["you"]["recast"]                    # not again


def test_a_shield_absorbs_final_cut_and_without_a_kill_there_is_no_second_use():
    sim = field(w1=("reaper", A), e1=("anvil", B))
    sim.units["e1"].hp = 90
    sim.match.hk.put_shield(sim.units["e1"], "x", 30, sim.tick + 50)
    cast(sim, "w1", "final_cut", "e1", 4)
    assert sim.units["e1"].hp == 20 and not sim.units["w1"].m["kit"]["recast"]


# ---------------------------------------------------------------------- Quill
def test_momentum_and_overdrive():
    sim = field(w1=("quill", A), e1=("anvil", (43, 18)))
    sim.units["e1"].hp = 10 ** 6
    ranks(sim, "w1", 3)
    was = speed(sim, "w1")
    cast(sim, "w1", "overdrive")
    assert (tempo(sim, "w1"), speed(sim, "w1")) == (60, was + 50)
    assert sim.observe("w1")["you"]["basic_attack"]["range"] == 7
    cast(sim, "w1", "attack", "e1", 12)                         # from 7 cells
    assert dealt(sim, "w1", "e1") == [85] and tempo(sim, "w1") == 64
    step(sim, 60)
    assert tempo(sim, "w1") == 0 and sim.observe("w1")["you"]["basic_attack"]["range"] == 6


def test_piercing_bolt_loses_fifteen_percent_per_unit_down_to_fifty_five():
    sim = field(w1=("quill", (30, 18)), e1=("anvil", (38, 18)))
    for i in range(5):
        m = add_minion(sim, "em000%d" % i, "east", (31 + i, 18))
        m.hp = 10 ** 4
        m.m["armor"] = [0, 0]
    sim.units["e1"].hp = 10 ** 6
    more(sim, "w1", force=100, flux=100)
    cast(sim, "w1", "piercing_bolt", [33, 18], 1)
    step(sim, 8)
    full = {e["dst"]: e["amount"] + e.get("resisted", 0) for e in events(sim, "attack_hit", ability="piercing_bolt")}
    assert [full["em000%d" % i] for i in range(4)] == [250 * p // 100 for p in (100, 85, 70, 55)]
    assert full["e1"] == 250 * 55 // 100


def test_volley_and_hop_empower_the_same_shot_but_not_against_structures():
    sim = field(w1=("quill", A), e1=("anvil", (40, 18)))
    sim.units["e1"].hp = 10 ** 6
    more(sim, "w1", flux=100)
    cast(sim, "w1", "charged_volley")
    cast(sim, "w1", "hop", [36, 19])
    for n in range(4):
        cast(sim, "w1", "attack", "e1", 9)
    by = lambda name: dealt(sim, "w1", "e1", added_by=name)
    assert by("charged_volley") == [55] * 3 and by("hop") == [40] and len(events(sim, "attack_hit", ability="attack")) >= 8
    tower = next(sim.units[i] for i in sim.match.struct_ids if sim.units[i].team == "east" and sim.units[i].kind == "tower"
                 and sim.match.vulnerable(sim, sim.units[i]))
    x, y = tower.pos
    place(sim, "w1", (x - 5, y))
    step(sim)
    cast(sim, "w1", "charged_volley")
    cast(sim, "w1", "attack", tower.id, 9)
    assert dealt(sim, "w1", tower.id) and not dealt(sim, "w1", tower.id, added_by="charged_volley")
    assert sim.units["w1"].m["kit"]["charges"]["charged_volley"][0] == 3


# ---------------------------------------------------------------------- Loom
def test_burst_after_more_than_a_second_and_tension():
    sim = field(w1=("loom", A), e1=("anvil", C))
    sim.units["e1"].hp = 10 ** 6
    more(sim, "w1", flux=100)
    cast(sim, "w1", "burst", list(C), 12)
    assert not dealt(sim)
    step(sim)
    assert dealt(sim, "w1", "e1") == [220]
    assert sim.units["w1"].m["kit"]["stacks"][0] == 0            # not slowed
    cast(sim, "w1", "snare", list(C), 2)
    assert sim.units["e1"].slow_pct == 35
    cast(sim, "w1", "burst", list(C), 13)
    assert dealt(sim, "w1", "e1") == [220, 220]                 # the stack comes after the damage
    cast(sim, "w1", "shuttle", "e1")
    assert dealt(sim, "w1", "e1")[-1] == 45 + 112 * 35 // 100


def test_shuttle_pulls_one_cell():
    sim = field(w1=("loom", A), e1=("anvil", E), e2=("quill", B))
    cast(sim, "w1", "shuttle", "e1")
    assert sim.units["e1"].pos == D
    cast(sim, "w1", "shuttle", "e2")
    assert sim.units["e2"].pos == B                             # never onto a unit


def test_gravity_pulls_three_times_and_hurts_once():
    sim = field(w1=("loom", (31, 18)), e1=("anvil", (39, 18)), e2=("quill", (36, 18)))
    sim.units["e1"].hp = 10 ** 6
    more(sim, "w1", flux=100)
    cast(sim, "w1", "gravity", [36, 18], 6)
    seen = []
    for _ in range(12):
        step(sim)
        seen.append((sim.units["e1"].pos[0], len(dealt(sim, "w1", "e1"))))
    assert seen[0] == (38, 0) and seen[5] == (37, 0) and seen[10] == (37, 1) and seen[9][1] == 0
    assert dealt(sim, "w1", "e1") == dealt(sim, "w1", "e2") == [165]
    assert not [f for f in sim.fields if f["ability"] == "gravity"]


# ---------------------------------------------------------------------- Mend
def test_mend_and_triage():
    sim = field(w1=("mend", A), w3=("dart", C))
    more(sim, "w1", flux=100, max_hp=100)
    hurt(sim, "w3", 49)
    hurt(sim, "w1", 20)
    cast(sim, "w1", "mend", "w3")
    assert events(sim, "heal", dst="w3")[0]["amount"] == 115 + 55 + 4
    assert 352000 <= sim.units["w1"].m["mana"] <= 352600          # 400 - 60 + 12
    cast(sim, "w1", "mend", "w1")
    assert events(sim, "heal", dst="w1")[0]["amount"] == 174 * 70 // 100
    hurt(sim, "w3", 49)
    cast(sim, "w1", "mend", "w3")
    assert sim.units["w1"].m["mana"] <= 341000                    # once every four seconds


def test_aegis_cleanses_and_shields_but_not_while_stunned():
    sim = field(w1=("mend", A), w3=("dart", C))
    v = sim.units["w3"]
    v.stun_until = sim.tick + 50
    v.m["on"].update(root=sim.tick + 50, silence=sim.tick + 50, slows={"e1:x": [40, sim.tick + 50]})
    step(sim)
    cast(sim, "w1", "aegis", "w3")
    assert v.stun_until <= sim.tick and not v.slow_pct and "root" not in v.m["on"] and v.shield == 100
    assert v.m["on"]["silence"] > sim.tick                        # it does not remove a silence
    sim.units["w1"].stun_until = sim.tick + 10
    n = len(events(sim, "cast", src="w1"))
    cast(sim, "w1", "aegis", "w1", 5)
    assert len(events(sim, "cast", src="w1")) == n


def test_sedate_hits_the_first_unit_and_slows():
    sim = field(w1=("mend", A), e1=("anvil", E), e2=("quill", C))
    ranks(sim, "w1", 3)
    cast(sim, "w1", "sedate", list(E), 8)
    assert dealt(sim, "w1", "e2") == [125] and not dealt(sim, "w1", "e1")
    assert sim.units["e2"].slow_pct == 50


def test_haven_follows_its_host_four_pulses_and_one_triage():
    sim = field(w1=("mend", A), w3=("dart", C), w2=("quill", (41, 18)))
    for uid in ("w1", "w2", "w3"):
        hurt(sim, uid, 20)
    more(sim, "w1", flux=100)
    cast(sim, "w1", "haven", "w3")
    heals = lambda uid: [e["amount"] for e in events(sim, "heal", dst=uid)]
    assert heals("w1") == heals("w2") == heals("w3") == [49]
    place(sim, "w3", (30, 18))
    step(sim, 30)
    assert heals("w3") == [49] * 4 and heals("w2") == [49]          # it moves with its host
    step(sim, 20)
    assert len(heals("w3")) == 4
    assert sim.units["w1"].m["mana"] == min(400000, sim.units["w1"].m["mana"])


def test_haven_ends_when_its_host_dies():
    sim = field(w1=("mend", A), w3=("dart", C), e1=("anvil", D))
    hurt(sim, "w1", 20)
    cast(sim, "w1", "haven", "w3", 3)
    sim.units["w3"].hp = 1
    cast(sim, "e1", "attack", "w3", 4)
    n = len(events(sim, "heal"))
    step(sim, 30)
    assert not sim.units["w3"].alive and len(events(sim, "heal")) == n

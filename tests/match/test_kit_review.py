"""Rules m4: what an independent review found, each with a test."""
import json

from kitkit import A, B, C, D, armor, cast, dealt, field, hurt, left, order, tempo
from matchkit import events, place, step
from test_ascension import FAR


def foe(sim, viewer, uid):
    return next(e for e in sim.observe(viewer)["enemies_visible"] if e["id"] == uid)


def told(sim, team, kind):
    return [ev for ev, seers, _ in sim.events if ev["type"] == kind and team in seers]


def test_enemies_do_not_read_hidden_heroes_off_a_passive():
    sim = field(w1=("dart", A), e1=("bastion", D), e2=("quill", (41, 18)), e3=("anvil", (39, 19)))
    for uid in ("e1", "e3"):
        sim.units[uid].mods = []
    step(sim)
    was = {u: (foe(sim, "w1", u)["plating"], foe(sim, "w1", u)["insulation"]) for u in ("e1", "e3")}
    assert was == {"e1": (42, 35), "e3": (45, 35)} and armor(sim, "e3") == 51      # Anvil sees one hero
    hurt(sim, "e2", 20)
    step(sim)
    assert armor(sim, "e1") == 57 and sim.observe("e1")["you"]["plating"] == 57
    assert foe(sim, "w1", "e1")["plating"] == 42
    place(sim, "w1", FAR["w1"])
    step(sim, 2)
    last = next(e for e in sim.observe("w1")["enemies_remembered"] if e["id"] == "e1")
    assert last["last_seen_stats"]["plating"] == 42


def test_shoulder_hits_only_from_a_cell_next_to_the_hero():
    sim = field(w1=("anvil", A), w2=("mend", C), e3=("dart", D))
    cast(sim, "w1", "shoulder", list(D))
    assert sim.units["w1"].pos == B and not dealt(sim, "w1") and sim.units["e3"].pos == D
    place(sim, "w2", FAR["w2"])
    cast(sim, "w1", "shoulder", list(D))
    assert sim.units["w1"].pos == C and len(dealt(sim, "w1")) == 1


def test_a_second_use_does_not_change_the_known_cooldown():
    for wait in (12, 41):                                       # cast again, or the time runs out
        sim = field(w1=("thorn", A), e3=("dart", B))
        cast(sim, "w1", "backlash")
        start = sim.tick - 1
        step(sim, wait)
        if wait == 12:
            cast(sim, "w1", "backlash", ready=False)
        assert dealt(sim, "w1", "e3", ability="backlash")
        known = foe(sim, "e3", "w1")["known_cooldowns"]["backlash"]
        assert known["ready_in_ticks"] == max(0, left(sim, "w1", "backlash")) and sim.known_casts["east"]["w1"]["backlash"] == start


def test_a_parry_stops_abilities_before_attacks_and_the_nearest_first():
    sim = field(w1=("rasp", B), e1=("anvil", (36, 19)), e2=("anvil", (38, 18)), e3=("dart", (37, 19)))
    cast(sim, "w1", "parry")
    order(sim, "e1", "bash", "w1")                               # a diagonal step away
    order(sim, "e2", "bash", "w1")                               # next to it
    order(sim, "e3", "attack", "w1")
    step(sim)
    assert [e["src"] for e in events(sim, "parry")] == ["e2"]
    assert dealt(sim, "e1", "w1") and dealt(sim, "e3", "w1") and not dealt(sim, "e2", "w1")


def test_an_unseen_giver_of_a_shield_is_not_named():
    sim = field(w1=("bastion", (22, 56)), w3=("dart", A), e1=("anvil", D))
    cast(sim, "w1", "intervention", "w3")
    seen = told(sim, "east", "shield")
    assert len(seen) == 1 and seen[0]["amount"] == 180 and "w1" not in json.dumps(seen) and "ability" not in seen[0]
    assert told(sim, "west", "shield")[0]["src"] == "w1"
    assert "w1" not in json.dumps([ev for ev, seers, _ in sim.events if "east" in seers and ev["type"] != "sighted"])


def test_a_blink_out_of_sight_does_not_tell_where_it_ends():
    sim = field(w1=("reaper", A), w2=("quill", FAR["w2"]), e1=("anvil", D))
    grid = sim.grid
    pairs = [((x, y), (x + i, y + j)) for y in range(22, 50) for x in range(20, 55) for i in range(-3, 4) for j in range(-3, 4)
             if 4 <= i * i + j * j <= 9 and grid.walkable((x, y)) and grid.walkable((x + i, y + j))]
    for here, there in pairs:
        watch = next(((here[0] + dx, here[1] + dy) for dx in range(-5, 6) for dy in range(-5, 6)
                      if grid.walkable((here[0] + dx, here[1] + dy)) and (dx or dy)
                      and grid.los((here[0] + dx, here[1] + dy), here)
                      and not grid.los((here[0] + dx, here[1] + dy), there)), None)
        if watch is None:
            continue
        place(sim, "w1", here)
        place(sim, "e1", watch)
        place(sim, "w3", FAR["w3"])
        step(sim)
        if "w1" in sim.visible["east"] and not sim.vision["east"] & grid.bit(there) and sim.vision["west"] & grid.bit(there):
            break
    else:
        raise AssertionError("no such place on the map")
    cast(sim, "w1", "blink", list(there))
    assert sim.units["w1"].pos == there
    mine, theirs = ([ev for ev in told(sim, t, "cast") if ev["ability"] == "blink"] for t in ("west", "east"))
    assert mine[0]["to"] == list(there) and len(theirs) == 1 and "to" not in theirs[0]


def test_red_tide_keeps_frenzy_full_for_all_its_time():
    sim = field(w1=("fang", A), e1=("anvil", B))
    cast(sim, "w1", "red_tide")
    cast(sim, "w1", "attack", "e1")                              # a hit does not shorten it
    step(sim, 56)
    assert tempo(sim, "w1") == 30
    step(sim, 4)
    assert tempo(sim, "w1") == 0


def test_redirected_damage_counts_as_damage_taken():
    sim = field(w1=("anvil", A), w3=("dart", C), e3=("dart", D))
    asc = sim.match.neutrals.asc
    calls = []
    real = asc.hit
    asc.hit = lambda s, src, v, *more: (calls.append(v.id), real(s, src, v, *more))
    cast(sim, "w1", "shelter")
    cast(sim, "e3", "attack", "w3")
    assert calls == ["w3", "w1"]

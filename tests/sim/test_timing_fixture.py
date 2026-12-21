"""The first timing fixture, kept separate from live kits and live scores.

A 700 hp target takes 400 opening damage, then 150 at each one-second interval.
A defender 8 cells from the attacker moves 2 cells/s and has an interrupt.
* interrupt range 3, clear route, defender reacts on the opener:
  kill at 2.0 s, earliest possible interrupt at 2.5 s  -> the target dies.
* interrupt range 9: the interrupt lands on the opener tick -> the target survives.
"""
from mobabench.sim import make_ruleset

from simkit import attack, events, give, kit, make_sim, open_map, order, unit


def fixture_ruleset(interrupt_range):
    return make_ruleset({}, [
        kit("fx_striker", hp=800, speed=350, sight=12, abilities=[
            attack(150, cd=10),
            {"id": "opener", "target": "enemy", "range": 1.5, "windup_ticks": 0,
             "lock_ticks": 10, "cooldown_ticks": 80, "needs_los": True,
             "effects": [{"type": "damage", "amount": 400}]}]),
        kit("fx_target", hp=700, speed=250, sight=12, abilities=[]),
        kit("fx_defender", hp=1200, speed=200, sight=12, abilities=[
            {"id": "interrupt", "target": "enemy", "range": interrupt_range,
             "windup_ticks": 0, "lock_ticks": 0, "cooldown_ticks": 200, "needs_los": True,
             "effects": [{"type": "stun", "ticks": 60}]}]),
    ])


def fixture_sim(interrupt_range):
    units = [
        unit("a", "west", "fx_striker", (4, 3)),
        unit("x", "east", "fx_target", (5, 3)),
        unit("d", "east", "fx_defender", (12, 3)),   # 8 cells from the attacker
    ]
    sim = make_sim(units, ruleset=fixture_ruleset(interrupt_range), rows=open_map(20, 7),
                   interval=10, max_ticks=50)
    give(sim, "a", order("cast", ability="opener", target="x"),
         order("attack", at=1, target="x"))
    give(sim, "d", order("cast", ability="interrupt", target="a"))   # reacts on the opener
    return sim


def test_short_interrupt_arrives_too_late():
    sim = fixture_sim(3)
    hp_by_tick = {}
    defender_x = {}
    while not sim.done and sim.tick < 30:
        sim.step_tick()
        hp_by_tick[sim.tick] = sim.units["x"].hp
        defender_x[sim.tick] = sim.units["d"].pos[0]

    # opener at tick 0 (0.0 s), follow-ups exactly one second apart
    hits = [(e["tick"], e["amount"], e["hp"]) for e in events(sim, "attack_hit", dst="x")]
    assert hits == [(0, 400, 300), (10, 150, 150), (20, 150, 0)]
    for t in range(1, 11):
        assert hp_by_tick[t] == 300
    for t in range(11, 21):
        assert hp_by_tick[t] == 150
    assert hp_by_tick[21] == 0

    deaths = events(sim, "death")
    assert [(e["tick"], e["unit"], e["killer"]) for e in deaths] == [(20, "x", "a")]
    assert deaths[0]["tick"] / sim.rules["ticks_per_second"] == 2.0

    # defender: 200 mc per tick -> one cell every 5 ticks, 5 cells to get within range 3
    for t in range(1, 26):
        assert defender_x[t] == 12 - t // 5, (t, defender_x[t])
    stuns = events(sim, "stun", dst="a")
    assert [e["tick"] for e in stuns] == [25]            # 2.5 s: after the kill
    assert stuns[0]["tick"] > deaths[0]["tick"]
    assert not sim.units["x"].alive


def test_long_interrupt_lands_on_the_opener_and_target_survives():
    sim = fixture_sim(9)
    while not sim.done:
        sim.step_tick()
        if sim.tick >= 1:
            assert sim.units["x"].hp == 300, sim.tick
            assert sim.units["d"].pos == (12, 3)          # never needed to move
    # the opener and the interrupt are simultaneous: both land on tick 0
    assert [(e["tick"], e["amount"]) for e in events(sim, "attack_hit", dst="x")] == [(0, 400)]
    assert [e["tick"] for e in events(sim, "stun", dst="a")] == [0]
    assert sim.units["a"].stun_until == 60
    assert sim.units["x"].alive and sim.tick == 50
    assert events(sim, "death") == []


def test_follow_up_attack_waits_for_the_lock_not_longer():
    sim = fixture_sim(3)
    for _ in range(12):
        sim.step_tick()
    casts = [(e["tick"], e["ability"]) for e in events(sim, "cast", src="a")]
    assert casts == [(0, "opener"), (10, "attack")]

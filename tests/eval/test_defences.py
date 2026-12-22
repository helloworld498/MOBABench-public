"""The tool that measures the layered defences: every switch changes what it names and nothing else."""
import pytest

from mobabench.eval.defences import PARTS, Watch, changer, parse_set, summary, trace, tuner
from mobabench.eval.economy import prepare
from mobabench.sim import Sim

JOB = {"map": "bastion65", "rules": "m3.1", "west": "pusher", "east": "holder", "seed": 1, "skip": 10}


def built(text):
    on, numbers = parse_set(text)
    scenario, ruleset = prepare(JOB, changer(on, numbers), tuner(on, numbers))
    return Sim(scenario, ruleset)


def towers(sim):
    return {u for u in sim.match.struct_ids if sim.units[u].kind == "tower"}


def test_sets_are_read_and_checked():
    assert parse_set("full") == (set(PARTS), {})
    assert parse_set("full,-supers,hp=70") == (set(PARTS) - {"supers"}, {"hp": 70})
    assert parse_set("plain,+layers") == ({"layers"}, {})
    for bad in ("most", "full,supers", "full,-nothing", "full,hp=", "full,hp=-3", "full,size=3"):
        with pytest.raises(ValueError):
            parse_set(bad)


def test_full_is_the_configured_game():
    sim = built("full")
    plain = Sim(*prepare(JOB))
    assert sim.ruleset["hash"] == plain.ruleset["hash"] and sim.state_hash() == plain.state_hash()


def test_plain_has_the_numbers_of_m3():
    sim = built("plain")
    m3 = Sim(*prepare(dict(JOB, rules="m3", map="threereach")))
    assert len(towers(sim)) == 12 and not sim.match.defences.inhibitors
    for a, b in (("wt_mid_1", "wt_mid_1"), ("wt_mid_2", "wt_mid_2"), ("w_core", "w_core")):
        a, b = sim.kits[sim.units[a].kit], m3.kits[m3.units[b].kit]
        assert a["hp"] == b["hp"] and not any((a["resist"] or {}).values())
        assert [x["effects"] for x in a["abilities"].values()] == [x["effects"] for x in b["abilities"].values()]
    assert sim.match.vulnerable(sim, sim.units["e_core"]) is False
    for uid in ("et_top_1", "et_top_2"):
        sim.units[uid].alive = False
    assert sim.match.vulnerable(sim, sim.units["e_core"])           # any one lane opens the core
    assert sim.match.cfg["recall"]["channel_ticks"] == 40 and "max_ticks" not in sim.match.cfg["respawn"]
    assert len(sim.match.cfg["levels"]["xp_to_reach"]) == 8


@pytest.mark.parametrize("change, what", [
    ("hp=50", {"hp": 1500}), ("resist=50", {"plating": 300}), ("growth=50", {"plating_per_minute": 20}),
    ("-resist", {"plating": 0, "plating_per_minute": 0}), ("-growth", {"plating_per_minute": 0}),
    ("-hp", {"hp": 1400}), ("-damage", {"damage": 80}), ("damage=200", {"damage": 220})])
def test_numbers_change_what_they_name(change, what):
    kit = built("full," + change).kits["tower_outer"]
    seen = {"hp": kit["hp"], "damage": kit["abilities"]["attack"]["effects"][0]["amount"],
            "plating": kit["resist"]["plating"], "plating_per_minute": kit["resist"]["plating_per_minute"]}
    assert seen == {"hp": 3000, "damage": 110, "plating": 600, "plating_per_minute": 40, **what}


def test_mechanics_can_be_left_out_or_retimed():
    assert built("full,-supers").match.mech.super is None
    assert built("full,inhibitor=60").match.mech.on["inhibitor"]["respawn_ticks"] == 600
    sim = built("full,supers=200")
    assert sim.kits["minion_super"]["hp"] == 1800 and sim.match.mech.super["hp_per_step"] == 120


def test_a_fight_joins_hits_that_share_a_hero():
    class U:
        def __init__(self, uid, team):
            self.id, self.team = uid, team
    w = [U("w%d" % i, "west") for i in range(5)]
    e = [U("e%d" % i, "east") for i in range(5)]
    watch = Watch()
    for tick, a, b in ((10, w[0], e[0]), (20, e[1], w[1]), (30, w[0], e[1]), (200, w[0], e[0])):
        watch.hit(tick, a, b)
    fights = sorted((f["start"], f["end"], len(f["west"]), len(f["east"])) for f in watch.fights)
    assert fights == [(10, 30, 2, 2), (200, 200, 1, 1)]


def match(winner, falls=(), returns=(), gold=(), tick=6000, west="a", east="b"):
    hero = {"at_end": [1000, 2], "level": 5, "team": "west"}
    return {"tick": tick, "winner": winner, "reason": "core_destroyed" if winner else "max_ticks",
            "job": {"west": west, "east": east}, "heroes": {str(i): hero for i in range(10)},
            "trace": {"falls": [list(f) for f in falls], "returns": [list(r) for r in returns], "supers": 0,
                      "damage": {"hero": 3, "minion": 1}, "gold": [list(g) for g in gold],
                      "fights": [[0, 50, 3, 3], [0, 50, 2, 5]]}}


def test_summary_counts():
    s = summary([
        match("west", falls=[(1000, "tower", "east", "x"), (2000, "inhibitor", "east", "y")], gold=[(300, 80, 100)]),
        match("east", falls=[(1500, "inhibitor", "east", "y"), (3500, "inhibitor", "west", "z")],
              returns=[(2700, "east")], gold=[(300, 95, 100)]),
        match(None, falls=[(8900, "inhibitor", "west", "z")], tick=9000)])
    assert s["durations"]["timeouts"] == 1 and s["decided"] == 2
    assert s["comebacks"] == [1, 2] and s["first_inhibitor_won"] == [1, 2]
    assert s["inhibitors_outlasted"] == [1, 3] and s["inhibitors_per_match"] == round(4 / 3, 2)
    assert s["style_points_pct"] == {"a": 50, "b": 50}


def test_watching_does_not_change_the_match():
    job = dict(JOB, set_name="full,cap=60", defend=False, cap=600)
    a, b = trace(job), trace(job)
    assert a == b and a["tick"] == 600 and a["trace"]["gold"][-1][0] == 600


def test_parts_of_m3_2_go_back_to_m3_1_one_by_one():
    def sim(text, rules="m3.2"):
        on, numbers = parse_set(text)
        return Sim(*prepare(dict(JOB, rules=rules), changer(on, numbers), tuner(on, numbers)))
    full, old = sim("full"), sim("full", "m3.1")
    assert full.ruleset["hash"] == Sim(*prepare(dict(JOB, rules="m3.2"))).ruleset["hash"]
    assert sim("full,-aggression").match.mech.aggression is None and full.match.mech.aggression
    assert sim("full,-scaling").match.mech.tower_growth is None and full.match.mech.tower_growth
    assert sim("full,-ramp").match.mech.ramp == old.match.mech.ramp != full.match.mech.ramp
    assert sim("full,-deaths").match.cfg["respawn"] == old.match.cfg["respawn"] != full.match.cfg["respawn"]
    effect = lambda s: s.kits["tower_base"]["abilities"]["attack"]["effects"][0]
    assert effect(sim("full,-pierce"))["penetration_pct"] == 0 and effect(full)["penetration_pct"] == 30
    for part in ("aggression", "scaling", "ramp", "pierce", "deaths"):
        assert sim("full,-" + part, "m3.1").ruleset["hash"] == old.ruleset["hash"], part


@pytest.mark.parametrize("part, kinds", [("nests", {"nest"}), ("warden", {"warden"}), ("sovereign", {"sovereign"}),
                                         ("convergence", {"convergence", "sovereign"})])
def test_objectives_can_be_left_out(part, kinds):
    def types(text):
        on, numbers = parse_set(text)
        job = dict(JOB, rules="m3.2")
        sim = Sim(*prepare(job, changer(on, numbers), tuner(on, numbers)))
        return {s["type"] for s in sim.match.sites if "type" in s}
    assert types("full") - types("full,-" + part) == kinds


def test_contesting_teams_take_objectives_and_both_sides_are_measured():
    job = dict(JOB, rules="m3.2", map="bastion75", set_name="full", defend=True, cap=1500)
    took = trace(dict(job, contest="west"))
    rows = took["trace"]["objectives"]["rows"]
    assert rows and {x["site"] for x in rows} <= {"nest", "convergence"} and all(x["fight"] > 0 for x in rows)
    s = summary([took])["objectives"]
    assert s["nest"]["matches"] == 1 and s["sovereign"]["matches"] == 0 and s["ascension"]["matches"] == 0


def test_contesting_objectives_is_measured_with_thefts():
    row = lambda site, team, tick, **kw: {"site": site, "team": team, "tick": tick, "fight": 100, "contested": False,
                                          "stolen": False, "variant": None, **kw}
    r = match("east", tick=9000)
    r["trace"]["objectives"] = {"rows": [row("convergence", "west", 2000), row("convergence", "west", 4000),
                                         row("sovereign", "east", 7000, contested=True, stolen=True)],
                                "ascension": [4000, "west", ["ember", "iron"]], "executed": 2, "killed_by_objectives": 1}
    s = summary([r, match(None)])["objectives"]
    assert s["convergence"]["per_match"] == 1 and s["sovereign"]["stolen"] == 1 and s["sovereign"]["taker_won_pct"] == 100
    assert s["ascension"] == {"matches": 1, "first_s": 400, "won": [0, 1], "first_sovereign_by_the_other_team": [1, 1]}

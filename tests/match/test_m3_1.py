"""Rules m3.1: layered defences, an inhibitor that returns, super minions, 12 levels and new timing."""
import copy
import json

import pytest

from mobabench.agents.prompt import board_text
from mobabench.match import build_match
from mobabench.match.baselines import make_player
from mobabench.match.setup import match_config
from mobabench.sim import Sim, run_episode
from mobabench.sim.replay import verify_replay

from matchkit import add_minion, events, give, place, step


def game(change=None, waves=False, name="bastion65", version="m3.1", heroes=None, kits=None):
    cfg = match_config(version)
    cfg["decision_interval_ticks"] = 1
    if not waves:
        cfg["waves"]["first_tick"] = cfg["boss"]["first_spawn_tick"] = 10 ** 6
    if change is not None:
        change(cfg)
    sc, rs = build_match(name, match_cfg=cfg, heroes=heroes)
    return Sim(sc, rs)


def raze(sim, uid, by="w1"):
    """Destroy a structure by a real hit of a hero that stands beside it."""
    u, h = sim.units[uid], sim.units[by]
    side = 1 if u.team == "east" else -1
    u.hp = 1
    h.hp = 10 ** 5
    h.ready["attack"] = 0
    place(sim, by, (u.pos[0] - side, u.pos[1]))
    step(sim)                                       # the team sees from there after this tick
    give(sim, by, {"at": 0, "kind": "attack", "target": uid})
    for _ in range(30):
        step(sim)
        h.hp = 10 ** 5
        if not u.alive:
            break
    assert not u.alive, uid
    home = sim.scenario["units"][[x["id"] for x in sim.scenario["units"]].index(by)]["spawn"]
    place(sim, by, home)
    give(sim, by, {"at": 0, "kind": "hold"})
    step(sim)


def lane(sim, name, by="w1", foe="e"):
    for rank in (1, 2, 3):
        raze(sim, "%st_%s_%d" % (foe, name, rank), by)


def open_to(sim):
    """Which structures of east can be damaged now?"""
    return {u for u in sim.match.struct_ids if u[0] == "e" and sim.units[u].alive
            and sim.match.vulnerable(sim, sim.units[u])}


TABLE = {   # hp, Plating = Insulation, growth per minute, damage per second
    "tower_outer": (3000, 60, 4, 110), "tower_inner": (3000, 50, 3, 110), "tower_base": (3000, 40, 2.5, 110),
    "inhibitor": (2500, 30, 2, None), "core_guarded": (5000, 10, 1, None)}


def test_structures_have_the_specified_numbers():
    sim = game()
    for kit, (hp, resist, growth, damage) in TABLE.items():
        raw, k = sim.kits_raw[kit], sim.kits[kit]
        assert k["hp"] == hp
        assert raw["resist"] == {"plating": resist, "insulation": resist,
                                 "plating_per_minute": growth, "insulation_per_minute": growth}
        attack = [(a["cooldown"], e["amount"]) for a in k["abilities"].values() for e in a["effects"]]
        assert attack == ([] if damage is None else [(10, damage)])
    kinds = [(u["kind"], u.get("tier"), u["kit"]) for u in sim.scenario["units"] if u["id"][0] == "e"
             and u["kind"] != "hero"]
    assert kinds.count(("tower", "outer", "tower_outer")) == 3 and kinds.count(("tower", "inner", "tower_inner")) == 3
    assert kinds.count(("tower", "base", "tower_base")) == 3 and kinds.count(("tower", "core", "tower_base")) == 2
    assert kinds.count(("inhibitor", None, "inhibitor")) == kinds.count(("core", None, "core_guarded")) == 1


def test_every_layer_opens_the_next_one():
    sim = game()
    outer = {"et_top_1", "et_mid_1", "et_bot_1"}
    assert open_to(sim) == outer
    raze(sim, "et_top_1")
    assert open_to(sim) == outer - {"et_top_1"} | {"et_top_2"}
    raze(sim, "et_top_2")
    assert "et_top_3" in open_to(sim) and "e_inhibitor" not in open_to(sim)
    raze(sim, "et_top_3")
    assert open_to(sim) == {"et_mid_1", "et_bot_1", "e_inhibitor"}
    raze(sim, "e_inhibitor")
    assert open_to(sim) == {"et_mid_1", "et_bot_1", "et_core_1", "et_core_2"}
    raze(sim, "et_core_1")
    assert "e_core" not in open_to(sim)
    raze(sim, "et_core_2")
    assert "e_core" in open_to(sim)
    raze(sim, "e_core")
    assert sim.result["winner"] == "west"


@pytest.mark.parametrize("name", ["mid", "bot"])
def test_any_base_tower_exposes_the_inhibitor(name):
    sim = game()
    lane(sim, name)
    assert "e_inhibitor" in open_to(sim)


def test_the_inhibitor_returns_and_protects_what_is_left():
    sim = game()
    lane(sim, "mid")
    raze(sim, "e_inhibitor")
    fell = events(sim, "structure_destroyed", unit="e_inhibitor")[0]["tick"]
    raze(sim, "et_core_1")
    view = lambda: next(s for s in sim.observe("w1")["structures"] if s["id"] == "e_inhibitor")
    assert view()["respawn_in"] == fell + 1200 - sim.tick and not view()["alive"]
    step(sim, fell + 1200 - sim.tick)
    assert not sim.units["e_inhibitor"].alive
    step(sim)
    u = sim.units["e_inhibitor"]
    assert u.alive and u.hp == 2500 and events(sim, "structure_restored")[0]["tick"] == fell + 1200
    assert view()["alive"] and view()["vulnerable"] and "respawn_in" not in view()
    assert not sim.units["et_core_1"].alive and "et_core_2" not in open_to(sim)
    assert not sim.units["et_mid_3"].alive
    raze(sim, "e_inhibitor")                        # it can be destroyed again, and opens the rest again
    assert "et_core_2" in open_to(sim)
    raze(sim, "et_core_2")
    assert "e_core" in open_to(sim)
    assert sim.match.stats["west"]["inhibitors"] == 2
    returns = sim.units["e_inhibitor"].m["respawn"]
    step(sim, returns + 1 - sim.tick)
    assert sim.units["e_inhibitor"].alive and "e_core" not in open_to(sim)


def test_attacks_under_way_do_nothing_once_the_target_is_protected_again():
    sim = game(lambda c: c["mechanics"]["inhibitor"].update(respawn_ticks=200))
    lane(sim, "mid")
    raze(sim, "e_inhibitor")
    back = sim.units["e_inhibitor"].m["respawn"]
    core, shooter = sim.units["et_core_1"], sim.units["w2"]            # a ranged hero with projectiles
    step(sim, back - 40 - sim.tick)
    place(sim, "w2", (core.pos[0] - 5, core.pos[1]))
    step(sim)
    give(sim, "w2", {"at": 0, "kind": "attack", "target": core.id})
    while sim.tick < back - 1:
        shooter.hp = 10 ** 5
        step(sim)
    sim.projectiles.clear()
    shooter.ready["attack"] = 0
    shooter.hp, before = 10 ** 5, core.hp
    reasons = []
    for _ in range(8):
        step(sim)
        reasons += [f.get("reason") for f in sim.feedback["w2"]]
    assert core.hp == before and shooter.order is None
    assert "target_invulnerable" in reasons + [e["reason"] for e in events(sim, "miss", src="w2")]
    give(sim, "w2", {"at": 0, "kind": "attack", "target": core.id})
    step(sim)
    assert events(sim, "order_rejected", unit="w2")[-1]["reason"] == "target_invulnerable"


@pytest.mark.parametrize("minute, steps", [(0, 0), (3, 3), (10, 10), (13, 10)])
@pytest.mark.parametrize("escorted", [False, True])
def test_structure_damage_uses_grown_resistance_times_the_minion_rule(minute, steps, escorted):
    sim = game()
    sim.tick = minute * 600
    tower = sim.units["et_mid_1"]
    if escorted:
        add_minion(sim, "x", "west", (tower.pos[0] - 4, tower.pos[1]))
    assert sim.match.combat.resistance10(sim, tower, "plating") == (60 + 4 * steps) * 10
    info = {"type": "kinetic", "power": {"breach": 0, "disruption": 0}, "crit": False, "basic": True, "added": None}
    amount = sim.match.mech.hit(sim, sim.units["w1"], tower, 1000)
    assert amount == (1000 if escorted else 200)
    dealt = sim.match.combat.reduce(sim, None, tower, amount, info, tower.hp)
    assert dealt == amount * 1000 // (1000 + (60 + 4 * steps) * 10)
    shown = next(s for s in sim.observe("w1")["structures"] if s["id"] == tower.id)
    assert (shown["plating"], shown["insulation"]) == (60 + 4 * steps,) * 2


@pytest.mark.parametrize("dx, dy, near", [(6, 0, True), (0, -6, True), (4, 4, True), (6, 1, False), (7, 0, False),
                                          (5, 4, False)])
def test_a_minion_counts_as_near_within_six_cells(dx, dy, near):
    sim = game()
    tower = sim.units["et_mid_1"]
    add_minion(sim, "x", "west", (tower.pos[0] + dx, tower.pos[1] + dy))
    assert sim.match.mech.taken_pct(sim, tower) == (100 if near else 20)


def test_towers_ramp_on_their_own_up_to_three_times_their_damage():
    sim = game()
    a, b, victim = sim.units["et_core_1"], sim.units["et_core_2"], sim.units["w1"]
    mech = sim.match.mech
    assert [mech.hit(sim, a, victim, 130) for _ in range(6)] == [130, 195, 260, 325, 390, 390]
    assert mech.hit(sim, b, victim, 130) == 130


# ------------------------------------------------------------ super minions
def waves(cfg):
    cfg["waves"]["first_tick"], cfg["boss"]["first_spawn_tick"] = 20, 10 ** 6
    cfg["mechanics"]["inhibitor"]["respawn_ticks"] = 400
    cfg["mechanics"]["siege_minions"]["first_tick"] = 10 ** 6


def supers(sim, team=None):
    return [sim.units[u] for u in sim.order_ids if sim.units[u].kit == "minion_super"
            and team in (None, sim.units[u].team)]


def test_super_minions_come_only_while_the_inhibitor_is_down_and_in_open_lanes():
    sim = game(waves)
    lane(sim, "mid")
    step(sim, 170)
    assert supers(sim) == []
    raze(sim, "e_inhibitor")
    fell = events(sim, "structure_destroyed", unit="e_inhibitor")[0]["tick"]
    while sim.units["e_inhibitor"].m["respawn"] is not None:
        step(sim)
    after = [t for t in range(20, 10 ** 4, 150) if fell < t < fell + 400]
    made = [w for w in sim.match.struct_ids] and [u for u in sim.units.values() if u.kit == "minion_super"]
    assert len(made) == len(after) >= 2 and {(u.team, u.m["lane"]) for u in made} == {("west", 1)}
    alive = {u.id for u in supers(sim)}
    assert alive
    step(sim, 160)                                   # the inhibitor stands: no more, but nobody vanishes
    assert {u.id for u in sim.units.values() if u.kit == "minion_super"} == {u.id for u in made}
    assert all(sim.units[i].alive or events(sim, "death", unit=i) for i in alive)


def test_super_minion_numbers():
    sim = game()
    kit = sim.kits["minion_super"]
    assert (kit["hp"], kit["speed_mc"], kit["resist"]["plating"], kit["resist"]["insulation"]) == (900, 220, 350, 250)
    assert [(a["cooldown"], a["effects"][0]["amount"]) for a in kit["abilities"].values()] == [(10, 65)]
    for tick, hp in ((0, 900), (599, 900), (600, 960), (3000, 1200), (6600, 1500)):
        extra, mods = sim.match.mech.minion(tick, "minion_super", sim.match.cfg["economy"])
        assert (extra["bounty"], 900 + mods[0]["add"]) == (60, hp)
    tower = sim.units["et_mid_1"]
    extra, mods = sim.match.mech.minion(0, "minion_super", sim.match.cfg["economy"])
    big = sim.match._add_unit(sim, "x", "west", "minion_super", "minion", (tower.pos[0] - 1, tower.pos[1]),
                              {"lane": 1, "wp": 1, "died": None, **extra}, mods)
    assert sim.match.mech.taken_pct(sim, tower) == 100          # it counts as a minion nearby
    assert sim.match.mech.hit(sim, big, tower, 65) == 113
    assert sim.match.mech.hit(sim, big, sim.units["e1"], 65) == 65


# ------------------------------------------------------ levels, timing, switches
def test_twelve_levels_and_timing():
    sim = game()
    hero = sim.units["w1"]
    levels = [0, 80, 190, 330, 500, 700, 930, 1190, 1480, 1800, 2150, 2530]
    for n, xp in enumerate(levels, 1):
        sim.match.reward(sim, hero, 0, xp - hero.m["xp"], "test")
        assert hero.m["level"] == n
    sim.match.reward(sim, hero, 0, 5000, "test")
    assert hero.m["level"] == 12
    assert sim.scenario["max_ticks"] == 36000 and sim.match.cfg["recall"]["channel_ticks"] == 60
    assert build_match("splitfork", version="m3.1")[0]["max_ticks"] == 6000


@pytest.mark.parametrize("minute, wait", [(0, 80), (1, 110), (10, 380), (11, 400), (14, 400)])
def test_respawn_time_is_capped(minute, wait):
    sim = game()
    sim.tick = minute * 600
    victim = sim.units["e1"]
    place(sim, "e1", (30, 34)), place(sim, "w1", (29, 34))
    victim.hp = 1
    step(sim)
    give(sim, "w1", {"at": 0, "kind": "attack", "target": "e1"})
    for _ in range(20):
        step(sim)
        if not victim.alive:
            break
    died = events(sim, "death", unit="e1")[0]["tick"]
    assert victim.m["respawn"] - died == wait


@pytest.mark.parametrize("off", ["structure_growth", "super_minions", "inhibitor"])
def test_every_mechanic_can_be_switched_off_alone(off):
    def change(cfg):
        cfg["mechanics"][off] = False
        if off == "inhibitor":
            cfg["mechanics"]["super_minions"] = False
            cfg["defences"]["inhibitor"] = None
        cfg["waves"]["first_tick"] = 20
    sim = game(change)
    text = sim.rules_text()
    assert ("Structure growth" in text) == (off != "structure_growth")
    assert ("Super minions:" in text) == (off not in ("super_minions", "inhibitor"))
    assert ("inhibitor" in text) == (off != "inhibitor")
    lane(sim, "mid")
    assert ("et_core_1" in open_to(sim)) == (off == "inhibitor")
    step(sim, 50)


def test_mechanics_that_need_another_one_say_so():
    for drop, needs in (("resistances", "structure_growth"), ("inhibitor", "super_minions")):
        with pytest.raises(ValueError, match=needs):
            game(lambda c: c["mechanics"].update({drop: False}))


def test_an_ability_can_wait_for_a_level():
    cfg = match_config("m3.1")
    sc, rs = build_match("splitfork", match_cfg=cfg)
    kits = copy.deepcopy(rs["kits"])
    sim = Sim(sc, rs)
    kit = kits[sim.units["w1"].kit]
    ab = next(a for a in kit["abilities"] if not a.get("basic"))
    ab["min_level"] = 6
    from mobabench.sim.ruleset import make_ruleset
    sim = Sim(sc, make_ruleset(rs["rules"], kits))
    assert "level_too_low" in sim.rules_text() and sim.observe("w1")["available"][ab["id"]] is False
    target = {"self": None, "ground": [5, 20], "enemy": "e1", "ally": "w2"}[ab["target"]]
    order = {"at": 0, "kind": "cast", "ability": ab["id"], **({} if target is None else {"target": target})}
    give(sim, "w1", order)
    step(sim)
    assert events(sim, "order_rejected", unit="w1")[-1]["reason"] == "level_too_low"
    sim.match.reward(sim, sim.units["w1"], 0, 700, "test")
    assert sim.observe("w1")["available"][ab["id"]] is True


# ------------------------------------------------------ what agents and replays see
def test_agents_read_the_rules_and_no_advice():
    sim = game(waves=True)
    text = sim.rules_text()
    for part in ("minion, tower, inhibitor, core, neutral", "1200 ticks (120 s)", "core towers while the inhibitor is destroyed", "minion_super",
                 "175% of its damage", "at most 400 ticks", "still for 60 ticks", "levels 1..12"):
        assert part.replace("still for", "stands still for") in text, part
    for word in ("should", "recommend", "you want to", "good time", "priority to defend", "split push", "siege the"):
        assert word not in text.lower(), word
    static = sim.static_for("w1")
    assert {"tower_outer", "tower_inner", "tower_base", "inhibitor", "core_guarded", "minion_super"} <= set(static["kits"])
    board = board_text(static, sim.observe("w1"))
    assert "L your inhibitor" in json.dumps(board)
    old = game(version="m3", name="threereach")
    assert "inhibitor" not in old.rules_text() and "inhibitor" not in json.dumps(old.static_for("w1"))


def test_hp_of_hidden_structures_stays_hidden():
    sim = game()
    sim.units["e_inhibitor"].hp = 1234
    assert "1234" not in json.dumps(sim.observe("w1"))


def test_3v3_keeps_its_single_towers():
    sim = Sim(*build_match("splitfork", version="m3.1"))
    assert {sim.units[u].kit for u in sim.match.struct_ids} == {"tower", "core"}
    assert "inhibitor" not in sim.rules_text() and "Super minions" not in sim.rules_text()
    assert "inhibitor" not in json.dumps(sim.observe("w1"))


def test_a_match_with_a_returning_inhibitor_replays_exactly():
    cfg = match_config("m3.1")
    cfg["mechanics"]["inhibitor"]["respawn_ticks"] = 300
    sc, rs = build_match("bastion65", match_cfg=cfg, time_cap_ticks=1500)
    kits = copy.deepcopy(rs["kits"])
    for kid in ("tower_outer", "tower_inner", "tower_base", "inhibitor"):
        kits[kid]["hp"] = 20
        for ab in kits[kid]["abilities"]:
            ab["effects"][0]["amount"] = 1
    from mobabench.sim.ruleset import make_ruleset
    bots = {u["id"]: make_player("rusher" if u["team"] == "west" else "pusher") for u in sc["units"] if u["kind"] == "hero"}
    replay = run_episode(sc, bots, ruleset=make_ruleset(rs["rules"], kits))
    assert replay["errors"] == [] and replay["match_log"]["stats"]["west"]["inhibitors"] >= 1
    assert verify_replay(json.loads(json.dumps(replay)))["ok"]


@pytest.mark.parametrize("version, name", [("m3", "splitfork"), ("m3.1", "bastion65")])
def test_observations_built_together_equal_separate_ones(version, name):
    sim = Sim(*build_match(name, version=version))
    bots = {uid: make_player("pusher") for uid in sim.hero_ids}
    for uid, bot in bots.items():
        bot.reset(sim.static_for(uid), uid)
    for _ in range(40):
        together = sim.observe_all(sim.hero_ids)
        assert sim.moment is None
        for uid in sim.hero_ids:
            assert json.dumps(together[uid]) == json.dumps(sim.observe(uid))
        a, b = (together[uid] for uid in sim.hero_ids[:2])
        nested = [(x, y) for key in ("structures", "units_other") for x, y in zip(a[key], b[key])]
        assert all(x is not y and x["pos"] is not y["pos"] for x, y in nested)
        for uid, bot in bots.items():
            if together[uid]["you"]["alive"]:
                sim.submit(uid, bot.act(together[uid]))
        sim.advance_window()

"""Helpers for the tests of rules m4: heroes with every ability learned on open ground, casts, and what came of them."""
from matchkit import events, give, place, step
from test_ascension import FAR
from test_neutrals import full_hp, game

from mobabench.sim.ruleset import effective_stats

FILL = ["anvil", "quill", "dart", "loom", "mend"]
A, B, C, D, E = (36, 18), (37, 18), (38, 18), (39, 18), (40, 18)       # open ground: x 12..62, y 17..19


def field(change=None, level=1, **who):
    """who: uid=(kit, cell). Those heroes stand there without resistances, everybody else far away; all full."""
    heroes = {"west": list(FILL), "east": list(FILL)}
    for uid, (kit, _) in who.items():
        heroes["west" if uid[0] == "w" else "east"][int(uid[1]) - 1] = kit
    sim = game(change, version="m4", heroes=heroes)
    for uid in sim.hero_ids:
        u = sim.units[uid]
        u.m["level"] = level
        u.m["kit"]["ranks"] = dict.fromkeys(u.m["kit"]["ranks"], 1)
        place(sim, uid, who[uid][1] if uid in who else FAR[uid])
    for uid in who:
        sim.units[uid].mods += [{"stat": "plating", "add": -500}, {"stat": "insulation", "add": -500}]
    for uid in sim.hero_ids:
        sim.units[uid].hp = full_hp(sim, uid)
    step(sim)
    return sim


def more(sim, uid, **stats):
    sim.units[uid].mods += [{"stat": k, "add": v} for k, v in stats.items()]


def ranks(sim, uid, n):
    st = sim.units[uid].m["kit"]
    st["ranks"] = dict.fromkeys(st["ranks"], n)


def order(sim, uid, ability, target=None):
    kind = "attack_once" if ability == "attack" else "cast"
    o = {"at": 0, "kind": kind, "ability": ability, "target": target}
    if kind == "attack_once":
        del o["ability"]
    if target is None:
        del o["target"]
    return give(sim, uid, o)


def cast(sim, uid, ability, target=None, ticks=1, ready=True):
    u = sim.units[uid]
    if ready:
        u.ready[ability] = u.lock_until = 0
        if "mana" in u.m:
            u.m["mana"] = 1000 * sim.match.combat.max_mana(sim, u)
    order(sim, uid, ability, target)
    step(sim, ticks)


def dealt(sim, src=None, dst=None, **match):
    match.update({k: v for k, v in (("src", src), ("dst", dst)) if v})
    return [e["amount"] for e in events(sim, "attack_hit", **match)]


def armor(sim, uid, name="plating"):
    return sim.match.combat.resistance10(sim, sim.units[uid], name) / 10


def speed(sim, uid):
    u = sim.units[uid]
    return effective_stats(u, sim.kits[u.kit], sim.tick)["speed_mc"]


def tempo(sim, uid):
    return sim.match.combat.attributes(sim, sim.units[uid])["tempo"]


def left(sim, uid, ability):
    return sim.units[uid].ready[ability] - sim.tick


def hurt(sim, uid, share):
    sim.units[uid].hp = full_hp(sim, uid) * share // 100

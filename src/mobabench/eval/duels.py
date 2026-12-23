"""What an item changes for a hero, measured in duels under the real rules. No model is called.

    python scripts/mb.py duels --level 4
    python scripts/mb.py duels --hero quill --builds silverline,flywheel spellloom,voltage

Two heroes stand six cells apart in the open and use everything they have until one falls or a
minute has passed. The margin is the hero's share of hp left minus the opponent's, in points. Each
item is given to one side alone, so its value is the change of that hero's margin against the
others. It says nothing about lanes, towers or team fights.
"""
from __future__ import annotations

import argparse
import statistics

from ..match.kit_play import KitPlay, learn
from ..match.setup import DEFAULT_HEROES, build_match, load_map, match_config
from ..sim.engine import Sim
from ..sim.ruleset import effective_stats

HEROES = tuple(DEFAULT_HEROES[5])
LIMIT = 600


def arena(rules, a, b, seed):
    """A match without waves or neutral guards; the first hero of each team stands in the open."""
    cfg = match_config(rules)
    cfg["waves"] = {**cfg["waves"], "first_tick": 10 ** 6}
    cfg["boss"] = {**cfg["boss"], "first_spawn_tick": 10 ** 6}
    game_map = {**load_map("threereach"), "camps": {"west": [], "east": []}}
    scenario, ruleset = build_match(game_map=game_map, match_cfg=cfg, heroes={
        "west": [a] + ["anvil"] * 4, "east": [b] + ["anvil"] * 4})
    sim = Sim(scenario, ruleset, seed)
    w = game_map["w"]
    towers = [sim.units[i].pos for i in sim.match.struct_ids]
    grid = sim.grid
    # the open row pair nearest the middle, out of reach of every tower
    spots = [((w // 2 - 3, y), (w // 2 + 3, y)) for y in range(1, grid.h - 1)
             if all(grid.walkable((x, y)) for x in range(w // 2 - 4, w // 2 + 5))
             and all((x - tx) ** 2 + (y - ty) ** 2 > 100 for x in (w // 2 - 3, w // 2 + 3)
                     for tx, ty in towers)]
    for uid, cell in zip(("w1", "e1"), min(spots, key=lambda s: abs(2 * s[0][1] - grid.h))):
        sim.units[uid].pos = cell
    return sim


def equip(sim, uid, level, items) -> None:
    ms, u = sim.match, sim.units[uid]
    u.m["level"] = level
    u.m["items"] = list(items)
    u.mods = [dict(mod) for i in items for mod in ms.items[i]["mods"]]
    if ms.hk is not None:                      # skill points as the scripted players spend them
        slots = [{"id": i, "slot": a[0]["slot"]} for i, a in sim.kits[u.kit]["ranks"].items()]
        ranks = u.m["kit"]["ranks"]
        while (can := [i for i in ranks if ms.hk.check_level(sim, u, i) is None]):
            ranks[learn({"can_level": can, "ranks": ranks}, {"abilities": slots})["ability"]] += 1
    ms.combat.respawned(sim, u)
    u.hp = effective_stats(u, sim.kits[u.kit], 0)["max_hp"]


def player(sim, uid) -> KitPlay:
    """The scripted use of a ranked kit, made once per hero and match."""
    made = sim.__dict__.setdefault("kit_players", {})
    if uid not in made:
        static = sim.static_for(uid)
        made[uid] = KitPlay(static, static["kits"][sim.units[uid].kit])
    return made[uid]


def orders(sim, uid, foe) -> list:
    """Every ready ability that applies, then the basic attack."""
    me, kit = sim.units[uid], sim.kits[sim.units[uid].kit]
    obs = sim.observe(uid)
    if sim.match.hk is not None:
        there = next((e for e in obs["enemies_visible"] if e["id"] == foe), None)
        return player(sim, uid).window(obs, there) if there else []
    share = me.hp * 100 // obs["you"]["max_hp"]
    out = [{"kind": "use", "item": i} for i, left in obs["you"]["item_cd"].items()
           if not left and "energy_guard" == sim.match.items[i]["effect"]["type"]][:1]
    seen = foe in sim.visible[me.team]
    gap = max(abs(me.pos[0] - sim.units[foe].pos[0]), abs(me.pos[1] - sim.units[foe].pos[1]))
    for aid in kit["ability_order"]:
        ab = kit["abilities"][aid]
        if ab["basic"] or not obs["available"][aid] or len(out) == 2:
            continue
        kinds = {e["type"] for e in ab["effects"]}
        if ab["target"] == "ally" and share < 75:
            out.append({"kind": "cast", "ability": aid, "target": uid})
        elif ab["target"] == "enemy" and seen and gap * 2 <= ab["r2"]:
            out.append({"kind": "cast", "ability": aid, "target": foe})
        elif seen and ab["next_attack"] is not None and gap * 2 <= kit["abilities"][kit["basic"]]["r2"] \
                and obs["you"]["attributes"]["flux"]:            # a sidestep, for the empowered attack
            out.append({"kind": "cast", "ability": aid, "target": [me.pos[0], me.pos[1] + 1]})
        elif seen and "field" in kinds and gap * 2 <= ab["r2"] or seen and "dash" in kinds and gap > 4 \
                and kit["abilities"][kit["basic"]]["r2"] <= 6:
            out.append({"kind": "cast", "ability": aid, "target": list(sim.units[foe].pos)})
    out.append({"kind": "attack", "target": foe})
    return [{**o, "at": 3 * i} for i, o in enumerate(out)]


def duel(rules, a, b, level, items_a=(), items_b=(), seed=1) -> float:
    """Margin of `a` in points."""
    sim = arena(rules, a, b, seed)
    equip(sim, "w1", level, items_a)
    equip(sim, "e1", level, items_b)
    w, e = sim.units["w1"], sim.units["e1"]
    sim.step_tick()                            # vision
    while sim.tick % sim.interval:
        sim.step_tick()
    while w.alive and e.alive and sim.tick < LIMIT:
        for uid, foe in (("w1", "e1"), ("e1", "w1")):
            sim.submit(uid, {"orders": orders(sim, uid, foe)})
        sim.advance_window()
    full = [max(1, effective_stats(u, sim.kits[u.kit], sim.tick)["max_hp"]) for u in (w, e)]
    return 100 * (w.hp * w.alive / full[0] - e.hp * e.alive / full[1])


def table(rules="m3", level=4, seeds=(1, 2)) -> dict:
    """{hero: {"none": margin, item: change of the margin}} averaged over the other heroes."""
    items = [i["id"] for i in build_match(version=rules)[1]["rules"]["items"]["items"] if "recipe" in i]
    out = {}
    for a in HEROES:
        def mean(held):
            return statistics.fmean(duel(rules, a, b, level, held, (), s)
                                    for b in HEROES if b != a for s in seeds)
        base = mean(())
        out[a] = {"none": base, **{i: mean((i,)) - base for i in items}}
    return out


def compare(rules, hero, builds, level, seeds) -> dict:
    """{build: {opponent: margin}}; opponents without items, and holding one resistance item."""
    foes = [(b, held) for b in HEROES if b != hero for held in ((), ("bastion_plate",), ("null_horizon",))]
    return {b: {"%s%s" % (foe, " + " + held[0] if held else ""): statistics.fmean(
        duel(rules, hero, foe, level, b.split(","), held, s) for s in seeds) for foe, held in foes} for b in builds}


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="mb duels", description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--rules", default="m3")
    p.add_argument("--level", type=int, default=4)
    p.add_argument("--seeds", type=int, default=6,
                   help="matter for heroes with Precision only: critical hits are drawn from the seed")
    p.add_argument("--hero", choices=HEROES, help="compare --builds on this hero instead")
    p.add_argument("--builds", nargs="+", default=[], help="item ids separated by commas")
    a = p.parse_args(argv)
    if a.hero:
        rows = compare(a.rules, a.hero, a.builds, a.level, range(1, a.seeds + 1))
        for i, b in enumerate(rows):
            print("build %d: %s" % (i + 1, b))
        for foe in next(iter(rows.values())):
            print("  %-22s" % foe + "".join("%7.0f" % r[foe] for r in rows.values()))
        return 0
    rows = table(a.rules, a.level, range(1, a.seeds + 1))
    names = list(next(iter(rows.values())))
    print("margin without items, then its change with one item (points), level %d" % a.level)
    print("%-14s" % "" + "".join("%8s" % h for h in rows))
    for n in names:
        print("%-14s" % n + "".join("%8.0f" % rows[h][n] for h in rows))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

"""What observations show of ranked hero kits. A team gets everything about its own heroes; of an enemy in sight
its statuses, marks and buffs, but no times that would date a cast the team may not have seen."""
from __future__ import annotations

from .kit_text import public
from .projectiles import cells_at


def static_kits(sim, kits) -> dict:
    """{id: raw kit} as agents get it."""
    if sim.match is None or sim.match.hk is None:
        return kits
    return {k: public(v) for k, v in kits.items()}


def status(sim, u, out) -> None:
    """Fields every team that sees the unit gets."""
    hk, tick, on = sim.match.hk, sim.tick, u.m["on"]
    out["shield"] = hk.shield_left(u, tick)
    out["root"], out["silence"] = (max(0, on.get(k, 0) - tick) for k in ("root", "silence"))
    marks = [{"by": k.split(":")[0], "ability": k.split(":")[1], "ticks_left": m[0] - tick}
             for k, m in sorted(on.get("marks", {}).items()) if m[0] > tick]
    for i in sim.hero_ids:
        for aid, b in sorted(sim.units[i].m["kit"]["buffs"].items()):
            if b["type"] == "challenge" and b["target"] == u.id and b["until"] > tick:
                marks.append({"by": i, "ability": aid, "ticks_left": b["until"] - tick})
    out["marks"] = marks


def own(sim, u, out) -> None:
    hk, tick, st = sim.match.hk, sim.tick, u.m["kit"]
    out["ranks"], out["skill_points"] = dict(st["ranks"]), hk.points(u)
    out["can_level"] = [a for a in st["ranks"] if hk.check_level(sim, u, a) is None]
    out["recast"] = {a: r["until"] - tick for a, r in sorted(st["recast"].items()) if r["from"] <= tick < r["until"]}
    out["shields"] = [{"amount": x[0], "ticks_left": x[1] - tick} if x[1] - tick < 10 ** 6 else {"amount": x[0], "ticks_left": None}
                      for x in st["shields"] if x[1] > tick]


def buffs(sim, u, own_team) -> list:
    """Effects of its own abilities and passive on the hero, and what others left on it."""
    tick, st, p, out = sim.tick, u.m["kit"], sim.kits[u.kit]["passive"], []

    def add(name, until, **more):
        if until > tick:
            out.append({"id": name, **({"ticks_left": until - tick} if own_team else {}), **more})
    if st["stacks"][0] and p["id"] in ("frenzy", "momentum", "tension"):
        add(p["id"], st["stacks"][1], stacks=st["stacks"][0])
    if p["id"] in ("crowd_temper", "vigil"):
        plating, insulation = sim.match.hk._nearby(sim, u)
        if plating and own_team:        # tells whom its team sees, or the hp of a hero the enemy may not see
            out.append({"id": p["id"], "plating": plating, "insulation": insulation})
    for aid, b in sorted(st["buffs"].items()):
        more = {k: b[k] for k in ("plating", "insulation", "speed_pct", "speed_mc", "tempo", "attack_range", "siphon_pct") if k in b}
        if b["type"] == "store" and own_team:
            more["stored"] = b["stored"] // 100
        if b["type"] == "redirect" and own_team:
            more["left"] = b["left"]
        if b["type"] in ("chase", "challenge") and (own_team or b["type"] == "challenge"):
            more["target"] = b["target"]
        add(aid, b["until"], **more)
    if u.parry_until > tick:
        add("parry", u.parry_until)
    if own_team:
        for aid, c in sorted(st["charges"].items()):
            add("next_attack:" + aid, c[1], attacks=c[0])
    for src, w in sorted(u.m["on"].get("worn", {}).items()):
        if w[1] > tick:
            out.append({"id": "abrasion", "by": src, "plating": -w[0] * w[2], "ticks_left": w[1] - tick})
    for a in sim.match.hk.auras:
        if a["host"] == u.id and a["left"] > 0:
            out.append({"id": a["ability"], **({"by": a["src"], "pulses_left": a["left"]} if own_team else {})})
    return out


def cooldown(sim, team, u, ab) -> dict:
    """{"rank", "cooldown"} of the last use of an ability that `team` saw."""
    rank = sim.match.hk.seen.get(team, {}).get(u.id, {}).get(ab["id"])
    return {} if rank is None else {"rank": rank, "cooldown": sim.kits[u.kit]["ranks"][ab["id"]][rank - 1]["cooldown"]}


def bolts(sim, team) -> list:
    """Bolts in flight in the format of `visible_projectiles`: a team sees its own and those over a cell it sees."""
    out, grid = [], sim.grid
    for b in sim.match.hk.bolts:
        (x0, y0), (x1, y1, length) = b["from"], b["cells"][-1]
        at = min(b["at"], length)
        x, y = (1000 * p + (q - p) * 1000 * at // length for p, q in ((x0, x1), (y0, y1)))
        if team is not None and b["team"] != team and not any(
                grid.inside(c) and sim.vision[team] & grid.bit(c) for c in cells_at(x, y)):
            continue
        src = sim.units[b["src"]]
        ab = sim.kits[src.kit]["ranks"][b["ability"]][b["rank"] - 1]
        pct = max(ab["pierce_floor_pct"], 100 - ab["pierce_loss_pct"] * len(b["hit"]))
        hidden = team not in (None, b["team"]) and src.id not in sim.visible[team]
        out.append({"id": b["id"], "team": b["team"], "src": src.id, "ability": b["ability"], "pos": [x / 1000, y / 1000],
                    "target": [x1, y1], "speed_mc": ab["bolt_speed_mc"],
                    "damage": None if hidden else sum(sim.match.combat.amount(e["amount"], e, b["power"]) * pct // 100
                                                      for e in ab["effects"] if e["type"] == "damage")})
    return out

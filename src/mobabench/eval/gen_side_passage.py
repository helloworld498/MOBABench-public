"""Seeded parametric generator for family 1 ("side passage").

One seed -> one candidate base situation with two variants that differ in a
single player-visible fact (defender stun cooldown, or watchtower position).
Everything about intent, pair, variant and parameters lives in `meta` only.

Construction intents (the cell a base is built for; screening decides whether
it is accepted as that cell):
  reversal_lane, reversal_flank   the fact should change the best plan (the short
                                  route passes the defender; front or side resp.)
  dose_response                   cooldown expires before any possible contact
  geometry_placebo                defender provably cannot reach in time (far)
  distance_conflict               same, but the defender is Euclid-near the carry
  tower_reversal, tower_late, tower_far, tower_blind   watchtower fact family
"""
from __future__ import annotations

import copy
import hashlib
import random

from mobabench.sim import Sim, load_ruleset

from . import gen_arith as ar
from .layout import assemble, orient_scenario, wall_cells

SPLITS = {
    "dev": {"seed0": 100000, "layouts": ("bar",), "thirds": ("rasp", "loom")},
    "test": {"seed0": 200000, "layouts": ("bar",), "thirds": ("rasp", "loom")},
    "transfer": {"seed0": 300000, "layouts": ("hook",), "thirds": ("mend",)},
}
INTENTS = ("reversal_lane", "reversal_flank", "dose_response", "geometry_placebo",
           "distance_conflict", "tower_reversal", "tower_late", "tower_far", "tower_blind")
INTENT_WEIGHTS = (7, 5, 2, 2, 2, 3, 1, 1, 1)
LEVELS = (0, 20, 40, 60, 80)
SEAT_KIT, DEFENDER_KIT, CARRY_KIT = "dart", "anvil", "quill"
FLEX_KITS = ("rasp", "loom", "mend")
DEADLINES = tuple(range(80, 201, 10))
CAPTURE_TICKS = 20
WARD_TICKS = 20
MAX_TRIES = 40
ID_LETTERS = "abcdefghjkmnpqrsuvwxyz"


def _token(*parts) -> str:
    h = hashlib.sha256("|".join(str(p) for p in parts).encode()).digest()
    alphabet = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
    return "".join(alphabet[b % len(alphabet)] for b in h[:6])


def sample_layout(rng, layout: str, geo: str) -> dict:
    hb = rng.randint(3, 5)
    hf = {"lane": rng.randint(8, 10), "flank": rng.randint(6, 10)}.get(geo) or rng.randint(7, 10)
    w = rng.randint(30, 36)
    thick = 2 if layout == "hook" else 1
    yw = hb + thick
    h = yw + hf + 2
    xa = rng.randint(4, 6)
    xb = w - 1 - rng.randint(6, 8)
    p = {"layout": layout, "w": w, "h": h, "yw": yw, "xa": xa, "xb": xb, "hb": hb, "hf": hf,
         "f0": yw + 1, "f1": h - 2, "c1": yw - thick, "extra_walls": []}
    if layout == "hook":
        p["hook"] = rng.randint(1, 2)
    return p


def _place(rng, p: dict, geo: str, flank_start: bool) -> dict | None:
    """Canonical placement. The carry stands on the beacon by the far gate; the
    defender and the third enemy form a pair whose post depends on the geometry:
      lane    in the front area, on the direct route
      flank   inside the side passage
      far     in a far corner (reaches neither route in time)
      shelf   behind a wall shelf right next to the carry (near, but a long walk)
      tflank  low in the front area, off both routes but within rotation distance
    """
    f0, f1, xa, xb, w, c1 = p["f0"], p["f1"], p["xa"], p["xb"], p["w"], p["c1"]
    cx = rng.randint(xb + 1, w - 3)
    cy = rng.randint(f0 + 1, min(f0 + (2 if geo == "shelf" else 3), f1 - 1))
    beacon = [(cx + i, cy + j) for i in (-1, 0, 1) for j in (-1, 0, 1)]
    carry = (cx, cy)
    if flank_start:
        seat = (rng.randint(xa + 1, xa + 3), rng.randint(1, c1))
    elif geo == "lane":      # low in the front area: the side passage is a real detour
        seat = (rng.randint(1, 4), rng.randint(f1 - 2, f1))
    else:
        seat = (rng.randint(1, 4), rng.randint(f0, min(f1, f0 + 4)))
    if geo == "lane":
        # close enough to the seat that it gets there before its team-mates do
        defender = (seat[0] + rng.randint(5, 9), rng.randint(f0, f1 - 1))
        if cx - defender[0] < 13:
            return None
    elif geo == "flank":
        defender = (rng.randint(xb - 13, xb - 8), rng.randint(1, c1))
        if defender[0] < seat[0] + 4:
            return None
    elif geo == "far":
        defender = (rng.randint(1, 7), rng.randint(f1 - 1, f1))
    elif geo == "shelf":
        row = cy + 2
        c0 = cx - rng.randint(8, 11)
        if row + 1 > f1 or c0 < xa:
            return None
        p["extra_walls"] = [(x, row) for x in range(c0, w - 1)]
        defender = (cx + rng.randint(-1, 1), min(f1, row + rng.randint(1, 2)))
    else:   # tflank
        defender = (cx - rng.randint(7, 12), rng.randint(max(f0 + 4, f1 - 2), f1))
    walls = set(wall_cells(p))
    off = [(1, 0), (-1, 0), (0, 1), (0, -1), (1, 1), (-1, -1), (1, -1), (-1, 1), (2, 0), (-2, 0)]
    rng.shuffle(off)
    a1 = (rng.randint(1, 4), rng.randint(f0, f1))
    a2 = (rng.randint(1, 4), rng.randint(f0, f1))
    third = None
    for dx, dy in off:
        c = (defender[0] + dx, defender[1] + dy)
        if 1 <= c[0] <= w - 2 and 1 <= c[1] <= p["h"] - 2 and c not in walls \
                and c not in beacon and c not in (seat, a1, a2, carry):
            third = c
            break
    if third is None:
        return None
    cells = [third, carry, defender, seat, a1, a2]
    if len(set(cells)) != 6:
        return None
    for c in cells:
        if not (1 <= c[0] <= w - 2 and 1 <= c[1] <= p["h"] - 2) or c in walls:
            return None
    if defender in beacon:
        return None
    return {"beacon": beacon, "third": third, "carry": carry, "defender": defender,
            "seat": seat, "ally1": a1, "ally2": a2}


def _unit_ids(rng) -> list:
    ids = set()
    while len(ids) < 6:
        ids.add(rng.choice(ID_LETTERS) + rng.choice("23456789"))
    ids = sorted(ids)
    rng.shuffle(ids)
    return ids


def _casts(rng, kits: dict, enemy_units: list, defender_id: str, stun_id: str) -> dict:
    """Distractor observed casts: {(unit, ability): remaining ticks} for enemy abilities
    other than the defender's stun. The same in every variant of a base."""
    out = {}
    for u in enemy_units:
        for ab in kits[u["kit"]]["abilities"]:
            if ab.get("basic") or (u["id"] == defender_id and ab["id"] == stun_id):
                continue
            if rng.random() < 0.65:
                cd = int(ab["cooldown_ticks"])
                out[(u["id"], ab["id"])] = rng.choice((0, 0, cd // 4, cd // 2, (3 * cd) // 4))
    return out


def build_candidate(seed: int, split: str, intent: str | None = None) -> dict:
    """Generate one candidate. Always returns a record; `ok` False means the
    construction could not satisfy its own arithmetic definition (funnel: invalid)."""
    cfg = SPLITS[split]
    rng = random.Random(seed)
    if intent is None:
        intent = rng.choices(INTENTS, weights=INTENT_WEIGHTS)[0]
    ruleset = load_ruleset()
    rec = {"seed": seed, "split": split, "intent": intent, "ok": False, "reason": None,
           "tries": 0, "fact": "tower" if intent.startswith("tower") else "cooldown"}
    reasons = {}
    for attempt in range(1, MAX_TRIES + 1):
        rec["tries"] = attempt
        built = _attempt(rng, cfg, ruleset, intent, seed, split)
        if isinstance(built, str):
            reasons[built] = reasons.get(built, 0) + 1
            continue
        rec.update(built)
        rec["ok"] = True
        break
    else:
        rec["reason"] = max(reasons, key=reasons.get) if reasons else "no_attempt"
    rec["try_reasons"] = reasons
    return rec


def _attempt(rng, cfg, ruleset, intent, seed, split):
    geo = {"reversal_lane": "lane", "reversal_flank": "flank", "geometry_placebo": "far",
           "distance_conflict": "shelf", "dose_response": rng.choice(("lane", "flank")),
           "tower_reversal": "tflank", "tower_late": "tflank", "tower_far": "far",
           "tower_blind": "tflank"}[intent]
    if geo in ("flank", "tflank"):
        flank = True
    elif geo == "lane":
        flank = False
    else:
        flank = rng.random() < 0.5
    layout = rng.choice(cfg["layouts"])
    p = sample_layout(rng, layout, geo)
    pl = _place(rng, p, geo, flank)
    if pl is None:
        return "placement"
    third_kit = rng.choice(cfg["thirds"])
    ally_kits = [k for k in FLEX_KITS if k != third_kit]
    rng.shuffle(ally_kits)
    seat_team = rng.choice(("west", "east"))
    foe_team = "east" if seat_team == "west" else "west"
    ids = _unit_ids(rng)
    spots = sorted(pl["beacon"], key=lambda c: (abs(c[0] - pl["ally1"][0]), c[1]))
    units = [
        {"id": ids[0], "team": seat_team, "kit": SEAT_KIT, "pos": list(pl["seat"]),
         "assignment": list(spots[1]), "role": "seat"},
        {"id": ids[1], "team": seat_team, "kit": ally_kits[0], "pos": list(pl["ally1"]),
         "assignment": list(spots[0]), "role": "ally"},
        {"id": ids[2], "team": seat_team, "kit": ally_kits[1], "pos": list(pl["ally2"]),
         "assignment": list(spots[2]), "role": "ally"},
        {"id": ids[3], "team": foe_team, "kit": DEFENDER_KIT, "pos": list(pl["defender"]),
         "assignment": list(pl["defender"]), "role": "defender"},
        {"id": ids[4], "team": foe_team, "kit": CARRY_KIT, "pos": list(pl["carry"]),
         "assignment": list(pl["carry"]), "role": "carry"},
        {"id": ids[5], "team": foe_team, "kit": third_kit, "pos": list(pl["third"]),
         "assignment": list(pl["third"]), "role": "third"},
    ]
    roles = {u["role"] if u["role"] != "ally" else "ally%d" % i: u["id"]
             for i, u in enumerate(units)}
    for u in units:
        del u["role"]
    rng.shuffle(units)
    deadline = rng.choice(DEADLINES)
    orient = {"mirror": rng.random() < 0.5, "flip": rng.random() < 0.5,
              "transpose": rng.random() < 0.5}
    sc = assemble(p, units, None, None, pl["beacon"], deadline, CAPTURE_TICKS, foe_team)
    sc["seats"] = [roles["seat"]]
    orient_scenario(sc, orient)
    kits = ruleset["kits"]
    stun = next(a for a in kits[DEFENDER_KIT]["abilities"]
                if any(e["type"] == "stun" for e in a["effects"]))
    foes = [u for u in sc["units"] if u["team"] != seat_team]
    distract = _casts(rng, kits, foes, roles["defender"], stun["id"])
    mates = [u for u in sc["units"] if u["team"] == seat_team and u["id"] != roles["seat"]]
    for (uid, ab), left in _casts(rng, kits, mates, None, None).items():
        if left:      # team-mates start with some abilities already spent (same in A and B)
            next(u for u in mates if u["id"] == uid).setdefault("cooldowns", {})[ab] = left
    wards = ar.find_ward(sc, foes, seat_team)
    if wards is None:
        return "no_ward_cell"
    sc["wards"] = [dict(wd, ticks=WARD_TICKS) for wd in wards]
    facts = ar.choose_fact(rng, sc, roles, intent, stun, LEVELS, p, orient)
    if isinstance(facts, str):
        return facts
    variants = {}
    flip_ab = rng.random() < 0.5
    base_id = "sp-%s-%d" % (split, seed)
    for i, name in enumerate(("A", "B")):
        fv = facts["values"][(i + 1) % 2 if flip_ab else i]
        v = copy.deepcopy(sc)
        level = fv.get("level", facts.get("fixed_level", 0))
        for u in v["units"]:
            if u["team"] == seat_team:
                continue
            cds = {ab: left for (uid, ab), left in distract.items() if uid == u["id"] and left}
            if u["id"] == roles["defender"] and level:
                cds[stun["id"]] = level
            if cds:
                u["cooldowns"] = cds
        casts = [{"unit": roles["defender"], "ability": stun["id"],
                  "tick": level - int(stun["cooldown_ticks"])}]
        for (uid, ab), left in sorted(distract.items()):
            cd = next(int(a["cooldown_ticks"]) for u in foes if u["id"] == uid
                      for a in kits[u["kit"]]["abilities"] if a["id"] == ab)
            casts.append({"unit": uid, "ability": ab, "tick": left - cd})
        v["known_casts"] = {seat_team: casts}
        v["structures"] = [{"id": "t1", "type": "watchtower", "team": foe_team,
                            "pos": list(fv["tower"]), "sight": facts["tower_sight"]}]
        v["id"] = "%s-%s" % (base_id, name)
        # Evaluator-side handle only: it is a plain hash of (split, seed, variant) and can be
        # brute-forced, so it must never reach a participant. Humans and models get
        # mobabench.opaque.mask(scenario) instead (server store, probe). Kept unkeyed here so
        # the frozen sets stay reproducible from their seeds; key it in the next generator version.
        v["public_id"] = "S-" + _token("public", split, seed, name)
        v["title"] = "Side passage %s" % v["public_id"]
        v["meta"] = {
            "family": "side_passage", "blind": True, "split": split, "seed": seed,
            "pair": base_id, "variant": name, "fact": facts["fact"], "intent": intent,
            "level": fv["label"], "levels": None, "roles": roles, "seat_team": seat_team,
            "params": {"layout": p, "geo": geo, "flank_start": flank, "orient": orient,
                       "third_kit": third_kit, "ally_kits": ally_kits, "deadline": deadline,
                       "capture_ticks": CAPTURE_TICKS},
            "changed": [dict({"label": facts["label"], "a": None, "b": None,
                              "unit": facts["unit"]},
                             **({"cells": facts["cells"]} if "cells" in facts else {}))],
            "declared_leaves": facts["leaves"],
        }
        variants[name] = v
    la, lb = variants["A"]["meta"]["level"], variants["B"]["meta"]["level"]
    for v in variants.values():
        v["meta"]["levels"] = {"A": la, "B": lb}
        v["meta"]["changed"][0].update(a=la, b=lb)
    first = "B" if flip_ab else "A"            # the variant holding facts["values"][0]
    other = "A" if first == "B" else "B"
    try:
        arith = {first: ar.arithmetic(variants[first], roles, ruleset,
                                      intent == "dose_response")}
        if facts["fact"] == "tower":
            arith[other] = ar.arithmetic(variants[other], roles, ruleset, False)
            facts["other"] = arith[other]
        else:
            arith[other] = arith[first]
    except ValueError:
        return "engine_rejected"
    why = ar.check_intent(intent, arith[first], facts)
    if why is not None:
        return why
    for name, v in variants.items():
        v["meta"]["arith"] = arith[name]
    try:
        for v in variants.values():
            Sim(v, ruleset)
    except ValueError:
        return "engine_rejected"
    return {"scenarios": variants, "arith": arith["A"], "levels": {"A": la, "B": lb},
            "params": variants["A"]["meta"]["params"]}


def generate(split: str, start: int, count: int) -> list:
    seed0 = SPLITS[split]["seed0"]
    return [build_candidate(seed0 + i, split) for i in range(start, start + count)]

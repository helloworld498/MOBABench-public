"""Balanced selection of accepted pairs and the screening funnel summary.

Selection is mechanical and uses scripted outcomes only: within every cell the
number of bases whose best route class is "front" and "side" is equalised
(lowest seeds first), so that no rule on the varied fact alone predicts the
best plan. Unselected accepted bases stay in the pool with their label.
"""
from __future__ import annotations

REVERSAL = ("decisive", "sign_reversed")


def cell_of(rec: dict):
    label = rec.get("label") or ""
    return label.split(":", 1)[1] if label.startswith("accepted:") else None


def _class_at(rec: dict, variant: str):
    return rec["eval"][variant]["best_class"]


def select_balanced(records: list) -> dict:
    groups = {}
    for r in sorted(records, key=lambda r: r["seed"]):
        cell = cell_of(r)
        if cell is None:
            continue
        pair = r["ids"]["A"].rsplit("-", 1)[0]
        if cell in REVERSAL and r["fact"] == "cooldown":
            key, side = (r["fact"], "reversal"), cell
        elif cell in REVERSAL:
            key, side = (r["fact"], cell), "only"
        else:
            key, side = (r["fact"], cell), _class_at(r, "A")
        groups.setdefault(key, {}).setdefault(side, []).append((pair, cell, r))
    selected, cells, surplus, notes = [], {}, [], []
    for key in sorted(groups):
        sides = groups[key]
        if "only" in sides:
            keep = {"only": len(sides["only"])}
            notes.append("%s/%s: one direction only (cannot be balanced)" % key)
        elif key[1] == "reversal":
            n = min(len(sides.get("decisive", [])), len(sides.get("sign_reversed", [])))
            keep = {s: n for s in sides}
            if n == 0:
                notes.append("%s/%s: %s" % (key[0], key[1], {s: len(v) for s, v in sides.items()})
                             + " -> nothing selected (one side empty)")
        else:       # placebos are never gain-scored: keep all, report the composition
            keep = {s: len(v) for s, v in sides.items()}
            notes.append("%s/%s best class: %s" % (key[0], key[1],
                                                   {s: len(v) for s, v in sorted(sides.items())}))
        for side, items in sides.items():
            for i, (pair, cell, _r) in enumerate(items):
                if i < keep.get(side, 0):
                    selected.append(pair)
                    cells[pair] = cell
                else:
                    surplus.append(pair)
    balance = {}
    for r in records:
        cell = cell_of(r)
        if cell is None or r["ids"]["A"].rsplit("-", 1)[0] not in cells:
            continue
        for v in ("A", "B"):
            lvl = "%s:%s" % (r["fact"], r["levels"][v])
            slot = balance.setdefault(lvl, {"front": 0, "side": 0})
            slot[_class_at(r, v)] = slot.get(_class_at(r, v), 0) + 1
    return {"selected": sorted(selected), "cells": cells, "surplus": sorted(surplus),
            "notes": notes, "best_class_by_level": balance}


def _bucket(v, step):
    if v is None:
        return "none"
    return int(v // step * step)


def _features(r: dict) -> dict:
    p = r.get("params") or {}
    a = r.get("arith") or {}
    lay = p.get("layout") or {}
    lv = r.get("levels") or {}
    nums = [x for x in lv.values() if isinstance(x, int)]
    return {
        "deadline": p.get("deadline"), "geo": p.get("geo"), "flank_start": p.get("flank_start"),
        "third_kit": p.get("third_kit"), "layout": lay.get("layout"),
        "w": lay.get("w"), "h": lay.get("h"), "corridor_rows": lay.get("hb"),
        "front_rows": lay.get("hf"),
        "wall_len": (lay.get("xb", 0) - lay.get("xa", 0) + 1) if lay else None,
        "t_front": _bucket(a.get("t_front"), 10), "t_side": _bucket(a.get("t_side"), 10),
        "level_high": max(nums) if nums else None, "level_low": min(nums) if nums else None,
        "euclid_def_carry": _bucket(a.get("euclid_def_carry"), 2),
        "path_def_carry": _bucket(a.get("path_def_carry"), 4),
    }


def funnel_summary(records: list, selection: dict) -> dict:
    labels, by_intent, by_fact, invalid, tries = {}, {}, {}, {}, {}
    hist = {"accepted": {}, "rejected": {}}
    for r in records:
        lab = r["label"]
        labels[lab] = labels.get(lab, 0) + 1
        by_intent.setdefault(r["intent"], {})
        by_intent[r["intent"]][lab] = by_intent[r["intent"]].get(lab, 0) + 1
        by_fact.setdefault(r["fact"], {})
        by_fact[r["fact"]][lab] = by_fact[r["fact"]].get(lab, 0) + 1
        if lab == "invalid":
            key = "%s:%s" % (r["intent"], r.get("reason"))
            invalid[key] = invalid.get(key, 0) + 1
        for why, n in (r.get("try_reasons") or {}).items():
            key = "%s:%s" % (r["intent"], why)
            tries[key] = tries.get(key, 0) + n
        if lab == "invalid":
            continue
        side = "accepted" if lab.startswith("accepted:") else "rejected"
        for name, val in _features(r).items():
            slot = hist[side].setdefault(name, {})
            slot[str(val)] = slot.get(str(val), 0) + 1
    by_cell, strict = {}, {}
    for pair, cell in selection["cells"].items():
        by_cell[cell] = by_cell.get(cell, 0) + 1
    chosen = set(selection["selected"])
    for r in records:
        if r.get("ids") and r["ids"]["A"].rsplit("-", 1)[0] in chosen:
            cell = cell_of(r)
            ev = r["eval"]
            clean = not ev["policy_conflicts"] and not any(
                c["policy_conflicts"] for c in ev["per_cont"].values())
            slot = strict.setdefault(cell, {"strict_policy_clean": 0, "loo_only": 0,
                                            "both_continuations_agree": 0})
            slot["strict_policy_clean" if clean else "loo_only"] += 1
            if all(c[v]["best_class"] == ev[v]["best_class"] for c in ev["per_cont"].values()
                   for v in ("A", "B")):
                slot["both_continuations_agree"] += 1
    return {
        "candidates": len(records), "labels": labels, "labels_by_intent": by_intent,
        "labels_by_fact": by_fact, "invalid_reasons": invalid,
        "construction_attempt_failures": tries,
        "accepted_total": sum(n for k, n in labels.items() if k.startswith("accepted:")),
        "selected_total": len(selection["selected"]), "selected_by_cell": by_cell,
        "selected_policy_rule": strict,
        "selection_notes": selection["notes"],
        "best_class_by_level_selected": selection["best_class_by_level"],
        "parameter_histograms": hist,
    }

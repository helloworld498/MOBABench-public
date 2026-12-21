"""Canonical "side passage" layouts and the transforms applied to them.

A canonical layout has the dividing wall horizontal, the concealed corridor on
the low-y side, the objective and the enemy cluster on the high-y side, and the
scored team entering from low x. Orientation (mirror / flip / transpose) is
applied afterwards to every coordinate, so nothing about "left", "top" or the
wall's axis is stable across base situations.

Layout families:
  bar    one straight wall, one cell thick                      (dev, test)
  hook   two-cell-thick wall with a spur at the far end that the
         corridor has to turn around                            (transfer only)
"""
from __future__ import annotations

FAMILIES = ("bar", "hook")


def build_rows(p: dict) -> list:
    """Map rows for canonical parameters `p` (see gen_side_passage.sample_layout)."""
    w, h = p["w"], p["h"]
    rows = [["#"] * w] + [["#"] + ["."] * (w - 2) + ["#"] for _ in range(h - 2)] + [["#"] * w]
    for (x, y) in wall_cells(p):
        rows[y][x] = "#"
    for (x, y) in p.get("extra_walls", []):
        rows[y][x] = "#"
    return ["".join(r) for r in rows]


def wall_cells(p: dict) -> list:
    yw, xa, xb = p["yw"], p["xa"], p["xb"]
    cells = [(x, yw) for x in range(xa, xb + 1)]
    if p.get("layout", "bar") == "hook":
        cells += [(x, yw - 1) for x in range(xa, xb + 1)]          # thicker bar
        cells += [(xb, yw + 1 + i) for i in range(p.get("hook", 2))]  # spur into the front area
    return cells


# ------------------------------------------------------------------ transforms
def orient_cell(c, w: int, h: int, o: dict):
    x, y = c
    if o.get("mirror"):
        x = w - 1 - x
    if o.get("flip"):
        y = h - 1 - y
    if o.get("transpose"):
        x, y = y, x
    return [x, y]


def orient_rows(rows: list, o: dict) -> list:
    if o.get("mirror"):
        rows = [r[::-1] for r in rows]
    if o.get("flip"):
        rows = rows[::-1]
    if o.get("transpose"):
        rows = ["".join(r[i] for r in rows) for i in range(len(rows[0]))]
    return list(rows)


def orient_scenario(sc: dict, o: dict) -> dict:
    """Apply an orientation to every coordinate of a canonical scenario (in place)."""
    w, h = sc["map"]["w"], sc["map"]["h"]

    def f(c):
        return orient_cell(c, w, h, o)

    sc["map"]["rows"] = orient_rows(sc["map"]["rows"], o)
    sc["map"]["w"] = len(sc["map"]["rows"][0])
    sc["map"]["h"] = len(sc["map"]["rows"])
    for u in sc["units"]:
        u["pos"] = f(u["pos"])
        if u.get("assignment") is not None:
            u["assignment"] = f(u["assignment"])
    for s in sc.get("structures", []):
        s["pos"] = f(s["pos"])
    for wd in sc.get("wards", []):
        wd["pos"] = f(wd["pos"])
    for ob in sc.get("objectives", []):
        ob["cells"] = sorted(f(c) for c in ob["cells"])
    return sc


def assemble(p: dict, units: list, tower, ward, beacon_cells: list, deadline: int,
             capture_ticks: int, owner=None) -> dict:
    """Canonical scenario dict (no ids, casts or meta yet)."""
    rows = build_rows(p)
    return {
        "family": "side_passage",
        "ruleset": "v0",
        "map": {"w": p["w"], "h": p["h"], "rows": rows, "legend": {"#": "wall", ".": "floor"}},
        "decision_interval_ticks": 10,
        "max_ticks": int(deadline),
        "units": units,
        "structures": [tower] if tower else [],
        "wards": [ward] if ward else [],
        "objectives": [{"id": "beacon", "type": "beacon",
                        "cells": [list(c) for c in beacon_cells],
                        "owner": owner, "capture_ticks": int(capture_ticks)}],
        "win": {"type": "beacon_owner_at_deadline", "objective": "beacon"},
        "objective_text": (
            "The team that owns the beacon when the clock reaches %.1f s wins. "
            "If nobody owns it then, the result is a draw." % (deadline / 10.0)),
    }

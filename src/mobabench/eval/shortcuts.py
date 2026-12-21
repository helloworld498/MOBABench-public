"""Can simple rules, fit on dev only, do what the benchmark claims to measure?

    python scripts/mb.py shortcuts

Uses the saved screening outcomes, so nothing is simulated. Two probes:

* rule search: "short route if the stun is ready in >= 40 ticks, or c1, or c2,
  else the long route", with thresholds c1 and c2 chosen on dev and scored once
  on test (reversal gain, placebo U, placebo switch rate). The 40-tick threshold
  itself came from a reviewer who had seen the test split, so it is post hoc.
* cell probe: a depth-4 decision tree trained on dev to name a scenario's cell
  type from what the seat sees at tick 0. High accuracy means the construction
  of the pairs is visible to a participant.
"""
from __future__ import annotations

import itertools
import json
from collections import Counter

from .geom import dist_map
from .library import Situation, build_library
from .pol_exploit import CLASS_PLANS, scalars
from .proc import full_speed
from .screen import GEN_DIR, OUT_DIR, open_saved, opening_view

REVERSAL = ("decisive", "sign_reversed")
RULE_FEATURES = ("d_def_carry", "path_def_carry", "d_seat_def", "deadline", "cost_ratio",
                 "d_seat_carry", "cost_front", "cost_side", "d_tower_seat")
MAP_FEATURES = ("path_def_carry", "cost_front", "cost_side", "cost_ratio", "short_is_front",
                "d_seat_carry", "d_def_carry", "d_seat_def", "d_tower_seat")


def features(static: dict, obs: dict) -> dict:
    """Public tick-0 numbers, including route lengths read off the map."""
    sit = Situation(static, obs)
    lib = build_library(static, obs, sit)
    x = dict(scalars(static, obs, sit))
    carry, dfn = (sit.enemies.get(sit.roles[r]) for r in ("carry", "defender"))
    walk = dist_map(sit.grid, dfn["pos"]).get(carry["pos"]) if carry and dfn else None
    cost = {c: sit.route_cost(lib[c + "_carry"]["path"]) if c + "_carry" in lib else None
            for c in ("front", "side")}
    both = None not in cost.values()
    x.update(path_def_carry=walk / 1000.0 if walk is not None else -1,
             cost_front=cost["front"] or -1, cost_side=cost["side"] or -1,
             cost_ratio=cost["front"] / cost["side"] if both else -1,
             short_is_front=int(both and cost["front"] <= cost["side"]),
             distractors=sum(k.get("basis") == "observed" for e in obs["enemies_visible"]
                             for k in e.get("known_cooldowns", {}).values()),
             visible=bin(int(obs["visible_cells"] or "0", 16)).count("1"),
             wards=len(obs["wards"]), static_len=len(json.dumps(static)))
    return x


def load(split: str) -> list:
    """[(cell, features A, features B, {(variant, class): U})] for accepted pairs."""
    records = {}
    with open_saved(OUT_DIR / split / "candidates.jsonl") as fh:
        for line in fh:
            r = json.loads(line)
            if r.get("ids"):
                records[r["ids"]["A"].rsplit("-", 1)[0]] = r
    pairs = {}
    for sc in json.loads((GEN_DIR / f"{split}.json").read_text(encoding="utf-8"))["scenarios"]:
        pairs.setdefault(sc["meta"]["pair"], {})[sc["meta"]["variant"]] = sc
    out = []
    for pair, v in pairs.items():
        table, u = records[pair]["U"], {}
        for name, cls in itertools.product("AB", ("front", "side")):
            options = (n for base in CLASS_PLANS[cls] for n in (base, f"{base}@{name}"))
            plan = next((n for n in options if n in table[name]), "hold")
            panel = table[name][plan]["competent"]
            u[name, cls] = sum(panel.values()) / len(panel)
        out.append((v["A"]["meta"]["cell"], features(*opening_view(v["A"])),
                    features(*opening_view(v["B"])), u))
    return out


def evaluate(rule, rows) -> tuple:
    """(reversal gain, placebo U, placebo switch rate); rule(x) is True for the short route."""
    gain, placebo, switched = [], [], []
    for cell, xa, xb, u in rows:
        a, b = ("front" if rule(x) == bool(x["short_is_front"]) else "side" for x in (xa, xb))
        if cell in REVERSAL:
            gain.append((u["A", a] + u["B", b] - u["A", b] - u["B", a]) / 2)
        else:
            placebo.append((u["A", a] + u["B", b]) / 2)
            switched.append(a != b)
    return tuple(sum(z) / len(z) for z in (gain, placebo, switched))


def fit_rule(dev) -> tuple:
    conditions = []
    for f in RULE_FEATURES:
        values = sorted({x[f] for _, xa, xb, _ in dev for x in (xa, xb)})
        for t in (values[int(len(values) * k / 12)] for k in range(1, 12)):
            conditions += [(f, t, True), (f, t, False)]
    best = None
    for c1, c2 in itertools.combinations(conditions, 2):
        gain, u, switch = evaluate(make_rule(c1, c2), dev)
        if best is None or gain + u - switch > best[0]:
            best = (gain + u - switch, c1, c2)
    return best[1:]


def make_rule(*conditions):
    def rule(x):
        return x["ready_in"] >= 40 or any((x[f] > t) if above else (x[f] <= t)
                                          for f, t, above in conditions)
    return rule


def grow(rows, names, depth):
    """Gini decision tree on [(features, label)]; leaves are labels."""
    labels = Counter(y for _, y in rows)
    top = labels.most_common(1)[0][0]
    if depth == 0 or len(labels) == 1:
        return top
    best = None
    for f in names:
        ordered = sorted(rows, key=lambda r: r[0][f])
        left, right = Counter(), Counter(labels)
        for i in range(len(ordered) - 1):
            y = ordered[i][1]
            left[y] += 1
            right[y] -= 1
            lo, hi = ordered[i][0][f], ordered[i + 1][0][f]
            if lo == hi:
                continue
            n = i + 1
            score = (sum(c * c for c in left.values()) / n
                     + sum(c * c for c in right.values()) / (len(rows) - n))
            if best is None or score > best[0]:
                best = (score, f, (lo + hi) / 2)
    if best is None:
        return top
    _, f, t = best
    return (f, t, grow([r for r in rows if r[0][f] <= t], names, depth - 1),
            grow([r for r in rows if r[0][f] > t], names, depth - 1))


def predict(tree, x):
    while isinstance(tree, tuple):
        f, t, low, high = tree
        tree = low if x[f] <= t else high
    return tree


def main(argv=None) -> int:
    full_speed()
    dev, test = load("dev"), load("test")
    fitted = fit_rule(dev)
    print("rule fit on dev: short route if ready_in >= 40"
          + "".join(f" or {f} {'>' if above else '<='} {t:g}" for f, t, above in fitted)
          + ", else long route\n")
    print(f"{'rule (test split)':<34}{'gain':>8}{'placebo U':>11}{'switches':>10}")
    for name, rule in (("ready_in >= 40", make_rule()), ("fit on dev", make_rule(*fitted))):
        gain, u, switch = evaluate(rule, test)
        print(f"{name:<34}{gain:>+8.3f}{u:>11.3f}{switch:>10.0%}")
    flat = {n: [(x, cell) for cell, xa, xb, _ in rows for x in (xa, xb)]
            for n, rows in (("dev", dev), ("test", test))}
    common = Counter(y for _, y in flat["test"]).most_common(1)[0][1] / len(flat["test"])
    print(f"\ncell type (5-way) named from tick-0 features, tree fit on dev, scored on test "
          f"(always guessing the most common: {common:.0%})")
    everything = sorted(flat["dev"][0][0])
    surface = [f for f in everything if f not in MAP_FEATURES]
    for name, names in (("without map distances", surface), ("with map distances", everything)):
        tree = grow(flat["dev"], names, 4)
        hits = sum(predict(tree, x) == y for x, y in flat["test"])
        print(f"  {name:<24}{hits / len(flat['test']):.0%}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

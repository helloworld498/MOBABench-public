"""Scalar leak table: can any single number a controller sees predict the variant
or the best plan? AUC 0.5 means no information. Reported, not tuned on."""
from __future__ import annotations

from .pol_exploit import scalars


def auc(pos: list, neg: list):
    """P(x_pos > x_neg) + 0.5 P(tie); None when a class is empty."""
    if not pos or not neg:
        return None
    wins = 0.0
    neg_sorted = sorted(neg)
    import bisect
    for x in pos:
        lo = bisect.bisect_left(neg_sorted, x)
        hi = bisect.bisect_right(neg_sorted, x)
        wins += lo + 0.5 * (hi - lo)
    return wins / (len(pos) * len(neg))


def numeric_leaves(obj, prefix="") -> dict:
    """Flatten the numeric leaves of a JSON value: {"a.b[0]": 3, ...}."""
    out = {}
    if isinstance(obj, bool) or obj is None:
        return out
    if isinstance(obj, (int, float)):
        out[prefix] = obj
    elif isinstance(obj, dict):
        for k, v in obj.items():
            out.update(numeric_leaves(v, "%s.%s" % (prefix, k) if prefix else str(k)))
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            out.update(numeric_leaves(v, "%s[%d]" % (prefix, i)))
    return out


def features(static: dict, obs: dict) -> dict:
    view = {k: v for k, v in obs.items() if k not in ("visible_cells", "trail", "events")}
    out = {"obs:" + k: v for k, v in numeric_leaves(view).items()}
    out.update({"scalar:" + k: v for k, v in scalars(static, obs).items()})
    return out


def leak_table(rows: list, min_n: int = 8) -> list:
    """rows: [{"x": features, "variant": "A"|"B", "high": bool, "best": "front"|"side"|None}].
    Returns one line per feature present in every row, sorted by the largest
    distance from 0.5."""
    if not rows:
        return []
    names = set(rows[0]["x"])
    for r in rows[1:]:
        names &= set(r["x"])
    table = []
    for name in sorted(names):
        vals = [r["x"][name] for r in rows]
        if max(vals) == min(vals):
            continue
        line = {"feature": name}
        for key, test in (("variant", lambda r: r["variant"] == "A"),
                          ("fact_level", lambda r: r["high"]),
                          ("best_plan", lambda r: r["best"] == "front")):
            use = [r for r in rows if key != "best_plan" or r["best"] in ("front", "side")]
            pos = [r["x"][name] for r in use if test(r)]
            neg = [r["x"][name] for r in use if not test(r)]
            line["auc_" + key] = None if min(len(pos), len(neg)) < min_n else round(auc(pos, neg), 3)
        line["max_dev"] = max((abs(v - 0.5) for k, v in line.items()
                               if k.startswith("auc_") and v is not None), default=0.0)
        table.append(line)
    table.sort(key=lambda x: (-x["max_dev"], x["feature"]))
    return table

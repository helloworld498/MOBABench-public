"""Shared helpers for the evaluation tests."""
import functools
import json
from pathlib import Path

import pytest

from mobabench.eval import gen_side_passage as gen
from mobabench.eval.screen import GEN_DIR, OUT_DIR, open_saved
from mobabench.sim import Sim

ROOT = Path(__file__).resolve().parents[2]
# (dev seed, forced intent): a few freshly generated bases of every construction
FRESH = [(100001, "reversal_lane"), (100002, "reversal_flank"), (100003, "geometry_placebo"),
         (100004, "distance_conflict"), (100005, "dose_response"), (100006, "tower_reversal"),
         (100007, "tower_blind"), (100008, "reversal_lane"), (100009, "reversal_flank")]
BANNED_KEYS = {"meta", "seed", "pair", "variant", "policy", "family", "title", "intent", "cell",
               "split", "arith", "level", "levels", "roles"}


def dump(obj) -> str:
    return json.dumps(obj, sort_keys=True)


@functools.lru_cache(maxsize=None)
def fresh_pairs() -> tuple:
    out = []
    for seed, intent in FRESH:
        c = gen.build_candidate(seed, "dev", intent)
        if c["ok"]:
            out.append(c["scenarios"])
    assert len(out) >= 5, "generator failed on most fixed dev seeds"
    return tuple(out)


@functools.lru_cache(maxsize=None)
def accepted(split: str) -> dict:
    """{pair id: {"A": scenario, "B": scenario}} of a screened split (skip if absent)."""
    path = GEN_DIR / ("%s.json" % split)
    if not path.exists():
        pytest.skip("no screened %s split yet (run: python scripts/mb.py screen --split %s)"
                    % (split, split))
    pairs = {}
    for sc in json.loads(path.read_text(encoding="utf-8"))["scenarios"]:
        pairs.setdefault(sc["meta"]["pair"], {})[sc["meta"]["variant"]] = sc
    if not pairs:
        pytest.skip("the %s split has no accepted pairs" % split)
    return pairs


@functools.lru_cache(maxsize=None)
def records(split: str) -> dict:
    path = OUT_DIR / split / "candidates.jsonl"
    try:
        saved = open_saved(path)
    except FileNotFoundError:
        pytest.skip("no screening records for %s" % split)
    out = {}
    with saved as fh:
        for line in fh:
            r = json.loads(line)
            if r.get("ids"):
                out[r["ids"]["A"].rsplit("-", 1)[0]] = r
    return out


@functools.lru_cache(maxsize=None)
def pool(split: str) -> tuple:
    path = OUT_DIR / split / "pool.json"
    try:
        saved = open_saved(path)
    except FileNotFoundError:
        pytest.skip("no candidate pool for %s" % split)
    with saved as fh:
        return tuple(json.load(fh)["scenarios"])


def view(sc: dict, seed: int = 0):
    sim = Sim(sc, seed=seed)
    seat = sc["seats"][0]
    return sim.static_for(seat), sim.observe(seat)


def walk(obj, path=""):
    """Yield (path, key, value) for every key and leaf of a JSON value."""
    if isinstance(obj, dict):
        for k, v in obj.items():
            yield path, k, v
            yield from walk(v, "%s.%s" % (path, k) if path else str(k))
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            yield from walk(v, "%s[%d]" % (path, i))


def leaf_diff(a, b, path=""):
    """Paths of differing leaves; raises AssertionError on any structural difference."""
    if isinstance(a, dict):
        assert isinstance(b, dict) and sorted(a) == sorted(b), "key sets differ at %r" % path
        out = []
        for k in a:
            out += leaf_diff(a[k], b[k], "%s.%s" % (path, k) if path else str(k))
        return out
    if isinstance(a, list):
        assert isinstance(b, list) and len(a) == len(b), "list lengths differ at %r" % path
        out = []
        for i, (x, y) in enumerate(zip(a, b)):
            out += leaf_diff(x, y, "%s[%d]" % (path, i))
        return out
    assert type(a) is type(b), "types differ at %r" % path
    return [path] if a != b else []


class Recorder:
    """Wraps a controller and keeps every observation it was given."""

    def __init__(self, inner):
        self.inner = inner
        self.label = getattr(inner, "label", "recorder")
        self.seen = []

    def reset(self, static, unit_id):
        self.static = static
        self.inner.reset(static, unit_id)

    def act(self, obs):
        self.seen.append(obs)
        return self.inner.act(obs)

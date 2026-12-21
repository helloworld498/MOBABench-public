"""Scenario and replay stores for the local server (filesystem backed)."""
from __future__ import annotations

import json
import random
import re
import threading
from pathlib import Path

from ..opaque import mask

ROOT = Path(__file__).resolve().parents[3]
SCENARIO_DIR = ROOT / "config" / "scenarios"
REPLAY_DIR = ROOT / "runs" / "replays"
CLIENT_DIR = ROOT / "src" / "mobabench" / "client"

_SAFE = re.compile(r"[^A-Za-z0-9_.-]")


def safe_id(text: str) -> str:
    """File-system safe identifier (also blocks path traversal)."""
    out = _SAFE.sub("_", str(text)).strip(".")[:140]
    return out or "x"


def _team_of(scenario: dict, unit_id: str) -> str | None:
    for u in scenario.get("units", []):
        if u["id"] == unit_id:
            return u["team"]
    return None


class ScenarioStore:
    """Playable scenarios: every JSON file under config/scenarios (one scenario,
    a list, or {"scenarios": [...]})."""

    def __init__(self, directory: Path = SCENARIO_DIR):
        self.directory = directory
        self._by_id: dict[str, dict] = {}
        self._served_pairs: set = set()
        self.reload()

    def reload(self) -> None:
        found: dict[str, dict] = {}
        if self.directory.exists():
            for path in sorted(self.directory.rglob("*.json")):
                try:
                    data = json.loads(path.read_text(encoding="utf-8"))
                except (OSError, ValueError):
                    continue
                items = data.get("scenarios", [data]) if isinstance(data, dict) else data
                for sc in items:
                    if isinstance(sc, dict) and "id" in sc and "map" in sc:
                        found[sc["id"]] = mask(sc)
        self._by_id = found

    def get(self, scenario_id: str) -> dict:
        """By internal id, by public id, or "random:<split>" (a random blind scenario)."""
        if scenario_id in self._by_id:
            return self._by_id[scenario_id]
        if scenario_id.startswith("random:"):
            split = scenario_id.split(":", 1)[1]
            # never both variants of one pair from the same server: the second
            # would be played with knowledge of the first
            pool = [sc for sc in self._by_id.values()
                    if sc.get("meta", {}).get("blind") and sc.get("meta", {}).get("split") == split
                    and sc["meta"].get("pair") not in self._served_pairs]
            if pool:
                pick = random.choice(pool)
                self._served_pairs.add(pick["meta"].get("pair"))
                return pick
            raise KeyError(f"no unseen blind scenario left in split {split!r}")
        for sc in self._by_id.values():
            if sc.get("public_id") == scenario_id:
                return sc
        raise KeyError(f"unknown scenario {scenario_id!r}")

    def listing(self) -> list[dict]:
        """Open scenarios one by one; blind scenarios only as "a random one from
        this split", so a player can neither pick nor recognise a specific one."""
        out, blind_count = [], {}
        for sc in self._by_id.values():
            meta = sc.get("meta", {})
            if meta.get("blind"):
                key = (sc.get("family", ""), meta.get("split") or "unsplit")
                blind_count[key] = blind_count.get(key, 0) + 1
                continue
            out.append({
                "id": sc["id"],
                "public_id": sc.get("public_id", sc["id"]),
                "title": sc.get("title") or sc.get("public_id", sc["id"]),
                "family": sc.get("family") or ("lane_match" if "match" in sc else ""),
                "blind": False,
                "seats": sc.get("seats") or [u["id"] for u in sc["units"] if u["team"] == "west"],
                "units": [{"id": u["id"], "team": u["team"], "kit": u["kit"]} for u in sc["units"]],
                "size": [sc["map"]["w"], sc["map"]["h"]],
            })
        out.sort(key=lambda s: (s["family"], s["title"]))
        for (family, split), n in sorted(blind_count.items()):
            out.append({"id": f"random:{split}", "public_id": "blind",
                        "title": f"Random blind scenario, {split} split ({n})", "family": family,
                        "blind": False, "random": True, "seats": ["auto"], "units": [], "size": [0, 0]})
        return out


def scenario_diff(a: dict, b: dict) -> list[dict]:
    """Human-readable list of what differs between two scenario dicts."""
    skip = {"id", "public_id", "title", "meta"}

    def flat(node, prefix, out):
        if isinstance(node, dict):
            for k in sorted(node):
                if not prefix and k in skip:
                    continue
                flat(node[k], f"{prefix}.{k}" if prefix else k, out)
        elif isinstance(node, list) and node and all(isinstance(x, dict) and "id" in x for x in node):
            for x in node:
                flat(x, f"{prefix}[{x['id']}]", out)
        else:
            out[prefix] = node

    fa, fb = {}, {}
    flat(a, "", fa)
    flat(b, "", fb)
    changed = []
    for key in sorted(set(fa) | set(fb)):
        if fa.get(key) != fb.get(key):
            changed.append({"label": key, "a": fa.get(key), "b": fb.get(key)})
    return changed


def _ordered(changed, sa: dict, sb: dict):
    """Pair-level changed facts with `cells` put in [A, B] order.

    The generator stores a moved structure's two cells in value order, which is
    not always variant order; the scenarios themselves say where it really is."""
    if not changed:
        return changed
    out = []
    for item in changed:
        item = dict(item)
        if "cells" in item and item.get("unit"):
            pos = [next((list(x["pos"]) for x in sc.get("structures", ()) if x["id"] == item["unit"]), None)
                   for sc in (sa, sb)]
            if None not in pos:
                item["cells"] = pos
        out.append(item)
    return out


class ReplayStore:
    def __init__(self, directory: Path = REPLAY_DIR):
        self.directory = directory
        self._lock = threading.Lock()
        self._cache: dict[str, tuple[float, dict]] = {}

    def save(self, replay: dict, hint: str) -> str:
        self.directory.mkdir(parents=True, exist_ok=True)
        with self._lock:
            base, n = safe_id(hint), 0
            rid = base
            while (self.directory / f"{rid}.json").exists():
                n += 1
                rid = f"{base}-{n}"
            (self.directory / f"{rid}.json").write_text(
                json.dumps(replay, separators=(",", ":")), encoding="utf-8")
        return rid

    def load(self, replay_id: str) -> dict:
        path = self.directory / f"{safe_id(replay_id)}.json"
        if not path.exists():
            raise KeyError(f"unknown replay {replay_id!r}")
        mtime = path.stat().st_mtime
        hit = self._cache.get(path.name)
        if hit and hit[0] == mtime:
            return hit[1]
        replay = json.loads(path.read_text(encoding="utf-8"))
        if len(self._cache) > 64:
            self._cache.clear()
        self._cache[path.name] = (mtime, replay)
        return replay

    def listing(self) -> list[dict]:
        out = []
        if not self.directory.exists():
            return out
        for path in sorted(self.directory.glob("*.json")):
            try:
                rp = self.load(path.stem)
                hdr = rp["header"]
                sc = hdr["scenario"]
            except (KeyError, ValueError, OSError):
                continue
            meta = sc.get("meta", {})
            out.append({
                "id": path.stem,
                "scenario": sc.get("id"),
                "public_id": sc.get("public_id"),
                "blind": bool(meta.get("blind", False)),
                "title": sc.get("title") or sc.get("public_id"),
                "family": sc.get("family") or ("lane_match" if "match" in sc else ""),
                "result": rp.get("result"),
                "pair": meta.get("pair"),
                "variant": meta.get("variant"),
                "controllers": hdr.get("controllers", {}),
                "label": (hdr.get("extra") or {}).get("label", ""),
            })
        return out

    def pairs(self) -> list[dict]:
        """Replays of the two variants of one base situation under identical controllers."""
        groups: dict[tuple, dict[str, dict]] = {}
        for item in self.listing():
            if not item["pair"] or item["variant"] not in ("A", "B"):
                continue
            key = (item["pair"], json.dumps(item["controllers"], sort_keys=True), item["label"])
            groups.setdefault(key, {})[item["variant"]] = item
        out = []
        for (pair, _ctl, label), variants in sorted(groups.items()):
            if "A" not in variants or "B" not in variants:
                continue
            sa = self.load(variants["A"]["id"])["header"]["scenario"]
            sb = self.load(variants["B"]["id"])["header"]["scenario"]
            changed = _ordered(sa.get("meta", {}).get("changed"), sa, sb) or scenario_diff(sa, sb)
            out.append({
                "pair": pair, "label": label, "family": variants["A"]["family"],
                "a": variants["A"]["id"], "b": variants["B"]["id"],
                "result_a": variants["A"]["result"], "result_b": variants["B"]["result"],
                "controllers": variants["A"]["controllers"],
                "changed": changed, "blind": bool(variants["A"]["blind"] or variants["B"]["blind"]),
            })
        return out


def seat_team(scenario: dict, seat: str | None) -> str | None:
    return _team_of(scenario, seat) if seat else None

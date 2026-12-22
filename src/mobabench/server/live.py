"""Watching a match while it is played.

The process that plays a match appends every finished decision window to a file in runs/live/;
the server re-simulates the file as it grows and serves frames. The match never reads the file
or waits for a viewer, so watching cannot change it.

File: one JSON object per line. First {"head": replay header}, then one {"window": record} per
decision, and at the end {"end": {"result", "replay", "status"}}.
"""
from __future__ import annotations

import json
import threading
import time
from pathlib import Path

from .store import ROOT, safe_id

LIVE_DIR = ROOT / "runs" / "live"
FRAME_TICKS = 5
STALLED_S = 180          # no new decision for this long: probably no longer running
KEEP_S = 24 * 3600       # finished files are removed after a day (the replay stays)
TAIL = 400_000


class LiveWriter:
    """Publishes the matches of one run. A disk error ends publishing, never the match."""

    def __init__(self, name: str, directory: Path | None = None, extra: dict | None = None):
        self.name, self.directory, self.extra = safe_id(name), Path(directory or LIVE_DIR), extra or {}
        self.sim = self.path = None
        for old in self.directory.glob("*.jsonl"):
            try:
                if time.time() - old.stat().st_mtime > KEEP_S and "end" in _last(old):
                    old.unlink()
            except OSError:
                pass

    def _write(self, mode: str, row: dict) -> None:
        if self.path is None:
            return
        try:
            with self.path.open(mode, encoding="utf-8", newline="\n") as fh:
                fh.write(json.dumps(row, separators=(",", ":")) + "\n")
        except OSError as exc:
            print(f"  live view stopped: {exc}")
            self.path = None

    def window(self, sim, title: str = "", controllers: dict | None = None) -> None:
        """Call after every decision window; a new `sim` starts a new file."""
        if sim is not self.sim:
            self.sim, base, n = sim, safe_id(title or self.name), 1
            self.path = self.directory / f"{base}.jsonl"
            try:
                self.directory.mkdir(parents=True, exist_ok=True)
                while self.path.exists():
                    n += 1
                    self.path = self.directory / f"{base}-{n}.jsonl"
            except OSError as exc:
                print(f"  live view not available: {exc}")
                self.path = None
            head = sim.replay(controllers=controllers, extra=self.extra)["header"]
            self._write("x", {"head": head})
        self._write("a", {"window": sim._windows[-1]})

    def end(self, result: dict | None, replay: str | None = None) -> None:
        self._write("a", {"end": {"result": result, "replay": replay,
                                  "status": "finished" if result else "stopped"}})
        self.path = None


def _last(path: Path) -> dict:
    """The last complete line of a file."""
    with path.open("rb") as fh:
        fh.seek(max(0, path.stat().st_size - TAIL))
        lines = fh.read().split(b"\n")[:-1]
    try:
        return json.loads(lines[-1])
    except (IndexError, ValueError):
        return {}


class _Match:
    """One live file, re-simulated as far as it has been written."""

    def __init__(self, path: Path):
        self.path, self.offset, self.head, self.feed, self.end = path, 0, None, None, None
        self.lock = threading.Lock()

    def update(self) -> None:
        from mobabench.sim.replay import FrameFeed
        with self.path.open("rb") as fh:
            fh.seek(self.offset)
            data = fh.read()
        data = data[: data.rfind(b"\n") + 1]              # a line still being written waits
        self.offset += len(data)
        for line in data.splitlines():
            row = json.loads(line)
            if "head" in row:
                self.head = row["head"]
                sides = tuple(dict.fromkeys(u["team"] for u in self.head["scenario"]["units"]))
                self.feed = FrameFeed(self.head, ("spectator", *sides), FRAME_TICKS)
            elif "window" in row:
                self.feed.add(row["window"])
            elif "end" in row:
                self.end = row["end"]


class LiveStore:
    def __init__(self, directory: Path = LIVE_DIR):
        self.directory, self._open, self._lock = Path(directory), {}, threading.Lock()

    def _status(self, path: Path, end: dict | None) -> tuple[str, float]:
        age = max(0.0, time.time() - path.stat().st_mtime)
        return (end["status"] if end else "stalled" if age > STALLED_S else "live"), round(age, 1)

    def listing(self) -> list[dict]:
        """Newest first; running matches before finished ones."""
        out = []
        for path in self.directory.glob("*.jsonl"):
            try:
                with path.open(encoding="utf-8") as fh:
                    head = json.loads(fh.readline())["head"]
                last = _last(path)
                status, age = self._status(path, last.get("end"))
                created = path.stat().st_ctime
            except (OSError, ValueError, KeyError):
                continue
            end = last.get("end") or {}
            window = last.get("window") or {}
            out.append({"id": path.stem, "status": status, "age_s": age, "result": end.get("result"),
                        "replay": end.get("replay"), "created": created,
                        "tick": window.get("end_tick") or (end.get("result") or {}).get("tick"),
                        "max_ticks": head["scenario"].get("max_ticks"),
                        "controllers": head.get("controllers", {}), "family": "lane_match"})
        return sorted(out, key=lambda r: (r["status"] != "live", -r["created"]))

    def read(self, live_id: str, view: str, start: int) -> dict:
        """Everything a viewer needs that is newer than its first `start` frames."""
        path = self.directory / f"{safe_id(live_id)}.jsonl"
        if not path.exists():
            raise KeyError(f"unknown live match {live_id!r}")
        with self._lock:
            if live_id not in self._open and len(self._open) >= 6:
                self._open.pop(next(iter(self._open)))
            match = self._open.setdefault(live_id, _Match(path))
        with match.lock:
            match.update()
            if match.feed is None:
                raise KeyError(f"live match {live_id!r} has not started")
            if view not in match.feed.frames:
                raise ValueError("view must be spectator, west or east")
            status, age = self._status(path, match.end)
            return {"header": match.head, "frames": match.feed.frames[view][start:],
                    "spectator": list(match.feed.frames["spectator"]), "status": status, "age_s": age,
                    "end": match.end}

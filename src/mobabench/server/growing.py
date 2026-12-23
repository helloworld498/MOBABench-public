"""Long matches open at once: their frames are rebuilt in the background and served as they come.

A match of half an hour takes about a minute to re-simulate. One pass makes the frames of all views, so
changing the view later needs no second one. Frames are kept as compressed JSON text; as Python
objects a match would need more than a gigabyte.
"""
from __future__ import annotations

import json
import threading
import time
import zlib

KEEP = 3                 # matches in memory; the oldest is stopped and dropped
FIRST, MOST = 20, 240    # frames a viewer waits for at the beginning; frames per answer
STORY = ("structure_destroyed", "structure_restored", "objective_taken", "ascension", "death")


class Text:
    """JSON that is already text: an object plus the finished items of its list `frames`."""

    def __init__(self, head: dict, frames: list[bytes]):
        self.head, self.frames = head, frames

    def encode(self) -> bytes:
        head = json.dumps(self.head, separators=(",", ":")).encode("utf-8")
        return head[:-1] + b',"frames":[' + b",".join(self.frames) + b"]}"


class Growing:
    """The frames of one replay, as far as they are ready."""

    def __init__(self, replay: dict, every: int):
        self.replay, self.every = replay, every
        teams = [u["team"] for u in replay["header"]["scenario"]["units"]]
        self.views = ("spectator", *(t for t in ("west", "east") if t in teams))
        self.frames: dict[str, list[bytes]] = {v: [] for v in self.views}
        self.story: list[dict] = []          # events for the markers and the account of the match
        self.done, self.error, self.stop = False, None, False
        self.news = threading.Condition()
        threading.Thread(target=self._run, daemon=True).start()

    def _run(self) -> None:
        from mobabench.sim.replay import FrameFeed
        try:
            feed = FrameFeed(self.replay["header"], self.views, self.every)
            self._take(feed)
            for rec in self.replay["windows"]:
                if self.stop or feed.sim.done:
                    break
                feed.add(rec)
                self._take(feed)
        except Exception as exc:             # the viewer is told; the server goes on
            self.error = f"{type(exc).__name__}: {exc}"
        with self.news:
            self.done = True
            self.news.notify_all()

    def _take(self, feed) -> None:
        story = [{"events": [ev for ev in f["events"] if ev["type"] in STORY]} for f in feed.frames["spectator"]]
        ready = {}
        for view, frames in feed.frames.items():
            ready[view] = [zlib.compress(json.dumps(f, separators=(",", ":")).encode("utf-8"), 1) for f in frames]
            frames.clear()
        with self.news:
            for view, texts in ready.items():
                self.frames[view] += texts
            self.story += [s for s in story if s["events"]]
            self.news.notify_all()

    def read(self, view: str, start: int) -> tuple[list[bytes], bool, list[dict]]:
        """Frames from number `start` on, whether these are the last, and the story so far.
        Waits for the first ones, and a moment for new ones."""
        if view not in self.frames:
            raise ValueError("view must be " + ", ".join(self.views))
        want, until = (FIRST, 60) if start == 0 else (start + 1, 5)
        until += time.monotonic()
        with self.news:
            while not self.done and len(self.frames[view]) < want and time.monotonic() < until:
                self.news.wait(1)
            if self.error:
                raise RuntimeError(self.error)
            part = self.frames[view][start:start + MOST]
            last = self.done and start + len(part) >= len(self.frames[view])
            story = list(self.story)
        return [zlib.decompress(t) for t in part], last, story


class Shelf:
    def __init__(self):
        self._open: dict[tuple, Growing] = {}
        self._lock = threading.Lock()

    def get(self, replay_id: str, replay: dict, every: int) -> Growing:
        key = (replay_id, every, replay.get("final_hash"))
        with self._lock:
            match = self._open.pop(key, None)
            if match is None or match.stop or match.error:
                match = Growing(replay, every)
            self._open[key] = match          # the newest is last
            while len(self._open) > KEEP:
                self._open.pop(next(iter(self._open))).stop = True
        return match

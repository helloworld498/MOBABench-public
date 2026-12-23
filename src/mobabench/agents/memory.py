"""Per-agent persistent memory and the player-visible match digest it is written from.

Rules enforced here:
* one memory per agent (unit seat), never shared between agents or teams;
* the same character cap for every agent;
* the digest handed to an agent for reflection is assembled only from that
  seat's own observations (what it saw, did and was told) plus the public result.
"""
from __future__ import annotations

import json
from pathlib import Path

MEMORY_CAP_CHARS = 1500
_KEEP_EVENTS = ("cast", "attack_hit", "stun", "interrupt", "shield", "heal", "death",
                "sighted", "lost_sight", "objective_owner", "target_lost", "end",
                "root", "silence", "displaced", "parry", "cleanse")        # the second line: ranked hero kits
# Lane matches run for minutes: these few events carry the story of the whole match.
_MATCH_EVENTS = ("structure_destroyed", "structure_restored", "objective_announced", "objective_spawned", "objective_taken",
                 "objective_despawned", "ascension", "respawn", "end")
_OWN_EVENTS = ("buy", "sell", "level_up", "rank_up", "recall")


class MemoryStore:
    """Text memory per agent, snapshotted after every match for later inspection."""

    def __init__(self, directory: Path | None = None, cap_chars: int = MEMORY_CAP_CHARS):
        self.directory = Path(directory) if directory else None
        self.cap = cap_chars
        self._text: dict[str, str] = {}
        self.history: dict[str, list[str]] = {}

    def read(self, agent_id: str) -> str:
        return self._text.get(agent_id, "")

    def write(self, agent_id: str, text: str, match_index: int) -> str:
        text = (text or "")[: self.cap]
        self._text[agent_id] = text
        self.history.setdefault(agent_id, []).append(text)
        if self.directory:
            folder = self.directory / agent_id
            folder.mkdir(parents=True, exist_ok=True)
            (folder / f"after_match_{match_index + 1:02d}.txt").write_text(text, encoding="utf-8")
        return text


    def restore(self, agent_id: str, after_match: int) -> None:
        """Load the memory an agent had after match number `after_match` of an interrupted series."""
        folder = self.directory / agent_id
        texts = [(folder / f"after_match_{n:02d}.txt").read_text(encoding="utf-8")
                 for n in range(1, after_match + 1)]
        self.history[agent_id], self._text[agent_id] = texts, texts[-1]


class DigestRecorder:
    """Wraps a Controller and records what that seat saw and did during one match."""

    def __init__(self, inner, unit_id: str):
        self.inner = inner
        self.unit_id = unit_id
        self.label = getattr(inner, "label", type(inner).__name__)
        self.team = None
        self.static = None
        self.events: list[dict] = []
        self.orders: list[dict] = []
        self.messages_in: list[dict] = []
        self.rejected = 0
        self.windows = 0
        self.last_obs: dict | None = None
        self.enemies_seen: dict[str, dict] = {}
        self.story: list[dict] = []       # lane matches only

    def reset(self, static, unit_id):
        self.static = static
        self.team = static.get("your_team")
        self.inner.reset(static, unit_id)

    def act(self, obs):
        self._absorb(obs)
        action = self.inner.act(obs)
        self.windows += 1
        for order in (action or {}).get("orders") or []:
            brief = {k: order[k] for k in ("kind", "ability", "target", "path") if k in order}
            self.orders.append({"tick": obs["tick"] + int(order.get("at", 0)), **brief})
        return action

    def watch(self, obs):
        """A boundary at which the unit is dead: no decision, but the player still sees it."""
        self._absorb(obs)

    def _absorb(self, obs: dict) -> None:
        self.last_obs = obs
        for ev in obs.get("events", []):
            if "match" in obs and self._in_story(ev, obs):
                self.story.append(ev)
            if ev.get("type") in _KEEP_EVENTS:
                self.events.append(ev)
        for fb in obs.get("feedback", []):
            if fb.get("status") == "rejected":
                self.rejected += 1
        self.messages_in.extend(obs.get("messages", []))
        for enemy in obs.get("enemies_visible", []):
            seen = self.enemies_seen.setdefault(enemy["id"], {"kit": enemy.get("kit"),
                                                             "first_seen_tick": obs["tick"],
                                                             "first_seen_pos": enemy.get("pos")})
            seen["last_seen_tick"] = obs["tick"]
            seen["last_seen_pos"] = enemy.get("pos")

    def _in_story(self, ev: dict, obs: dict) -> bool:
        kind, unit = ev.get("type"), ev.get("unit")
        if kind in _MATCH_EVENTS:
            return True
        if kind == "death":
            heroes = [h["id"] for side in self.static["rosters"].values() for h in side]
            return unit in heroes
        return kind in _OWN_EVENTS and unit == self.unit_id

    def close(self, final_obs: dict | None) -> None:
        """Feed the terminal observation (the seat is entitled to see how it ended)."""
        if final_obs is not None:
            self._absorb(final_obs)

    def digest(self, result: dict | None, match_index: int) -> dict:
        obs = self.last_obs or {}
        you = obs.get("you", {})
        winner = (result or {}).get("winner")
        outcome = "draw" if winner is None else ("win" if winner == self.team else "loss")
        dealt = sum(e.get("amount", 0) for e in self.events
                    if e.get("type") == "attack_hit" and e.get("src") == self.unit_id)
        taken = sum(e.get("amount", 0) for e in self.events
                    if e.get("type") == "attack_hit" and e.get("dst") == self.unit_id)
        lane = {} if "match" not in obs else {
            "match_story": self.story[-120:],
            "your_hero_at_end": {k: you.get(k) for k in ("level", "gold", "items")},
            "score_at_end": obs["match"].get("score"),
            "structures_at_end": [{k: s.get(k) for k in ("id", "team", "alive")}
                                  for s in obs.get("structures", [])]}
        return {
            **lane,
            "match": match_index + 1,
            "scenario": (obs.get("scenario") or {}).get("public_id"),
            "outcome": outcome,
            "result_reason": (result or {}).get("reason"),
            "end_tick": (result or {}).get("tick"),
            "you": {"id": self.unit_id, "kit": you.get("kit"), "alive_at_end": you.get("alive"),
                    "hp_at_end": you.get("hp"), "damage_dealt": dealt, "damage_taken": taken,
                    "orders_rejected": self.rejected},
            "your_orders": self.orders[-40:],
            "enemies_seen": self.enemies_seen,
            "events_you_saw": self.events[-80:],
            "ally_messages": self.messages_in[-20:],
            "objectives_at_end": obs.get("objectives", []),
        }


def digest_text(digest: dict) -> str:
    """Stable text form of a digest (what a language model would be shown)."""
    return json.dumps(digest, separators=(",", ":"), sort_keys=True)


FORBIDDEN_KEYS = ("meta", "seed", "pair", "variant", "family", "policy", "title", "controllers")


def assert_digest_clean(node, path: str = "digest") -> None:
    """Isolation check: nothing privileged may reach a memory writer."""
    if isinstance(node, dict):
        for key, value in node.items():
            if any(bad == str(key).lower() for bad in FORBIDDEN_KEYS):
                raise AssertionError(f"forbidden key {key!r} at {path}")
            assert_digest_clean(value, f"{path}.{key}")
    elif isinstance(node, list):
        for i, value in enumerate(node):
            assert_digest_clean(value, f"{path}[{i}]")

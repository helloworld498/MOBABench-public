"""Optional team discussions before and after a match.

A discussion is a fixed number of rounds. In a round every member of a team that can talk
writes at the same time, without seeing the others' messages of that round. A team only ever
sees its own discussion. It is separate from the messages sent during play: who may write
during a match (silent, open, captain) does not restrict these discussions.
The wording states the procedure and nothing else.
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass

DISCUSSION_SCHEMA = {
    "type": "object",
    "properties": {"message": {"anyOf": [{"type": "string"}, {"type": "null"}]}},
    "required": ["message"],
    "additionalProperties": False,
}


@dataclass(frozen=True)
class Talk:
    """Rounds before and after each match (0 = no discussion) and characters per message."""

    before: int = 0
    after: int = 0
    max_chars: int = 300

    def __post_init__(self):
        if min(self.before, self.after) < 0 or max(self.before, self.after) > 5:
            raise ValueError("a discussion has 0 to 5 rounds")
        if not 1 <= self.max_chars <= 2000:
            raise ValueError("discussion messages have 1 to 2000 characters")


def instructions(phase: str, rounds: int, max_chars: int) -> str:
    when = {
        "before": "The match has not started yet. The whole discussion will be shown to you at every "
                  "decision boundary of the match.",
        "after": "The match is over. The whole discussion will be shown to you when you write your "
                 "notes for the next match.",
    }[phase]
    return (
        f"TEAM DISCUSSION\n{when} The members of your team can now write to each other in {rounds} "
        "round(s). In a round all members write at the same time; the messages of a round are shown to "
        "the whole team before the next round. The enemy team cannot read them. A message has at most "
        f"{max_chars} characters; anything longer is cut off.\n"
        'Reply with a JSON object: {"message": "..."}, or {"message": null} to write nothing.'
    )


def transcript_text(entries: list) -> str:
    return "\n".join(f"[round {e['round']}] {e['from']}: {e['text']}" for e in entries)


def hold(phase: str, talk: Talk, match_index: int, agents: dict, team_of: dict, memories: dict,
         contexts: dict, workers: int = 1) -> dict:
    """Run one discussion per team; returns {team: [{"round", "from", "text"}, ...]}.

    Only agents with a `discuss` method take part. `contexts[uid]` is that seat's own view:
    static data and first observation before a match, its own digest after one.
    """
    rounds = talk.before if phase == "before" else talk.after
    said: dict[str, list] = {team: [] for team in dict.fromkeys(team_of[u] for u in agents)}
    speakers = [u for u in agents if hasattr(agents[u], "discuss")]
    if not rounds or not speakers:
        return said
    with ThreadPoolExecutor(max_workers=max(1, workers)) as pool:
        for n in range(1, rounds + 1):
            seen = {team: list(entries) for team, entries in said.items()}
            texts = list(pool.map(lambda uid: agents[uid].discuss(
                phase, match_index, n, talk, memories[uid], seen[team_of[uid]], contexts[uid]), speakers))
            for uid, text in zip(speakers, texts):
                text = str(text or "").strip()[: talk.max_chars]
                if text:
                    said[team_of[uid]].append({"round": n, "from": uid, "text": text})
    return said

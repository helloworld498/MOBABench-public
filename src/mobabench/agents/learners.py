"""Scripted series agents used to validate the series infrastructure itself.

They are not benchmark participants. `PlanLearner` shows that the memory
channel can carry learning (it stores a plan tally as plain text through the
same memory API a model would use); the other modes are negative controls that
must show no learning if the infrastructure is honest.
"""
from __future__ import annotations

import hashlib
from typing import Callable

MODES = ("learn", "amnesiac", "stubborn", "garbage")
_U = {"win": 1.0, "draw": 0.5, "loss": 0.0}


def _pick(seed, match_index: int, n: int) -> int:
    digest = hashlib.sha256(f"{seed}:{match_index}".encode()).digest()
    return int.from_bytes(digest[:4], "big") % n


def parse_tally(text: str) -> dict:
    """Memory format, one line per plan:  plan <name> score <float> last <match>
    plus one line:  previous <name> <outcome>"""
    plans, previous = {}, None
    for line in (text or "").splitlines():
        parts = line.split()
        try:
            if len(parts) == 6 and parts[0] == "plan" and parts[2] == "score" and parts[4] == "last":
                plans[parts[1]] = {"score": float(parts[3]), "last": int(parts[5])}
            elif len(parts) == 3 and parts[0] == "previous" and parts[2] in _U:
                previous = (parts[1], parts[2])
        except ValueError:
            return {"plans": {}, "previous": None}
    return {"plans": plans, "previous": previous}


def render_tally(tally: dict) -> str:
    lines = [f"plan {name} score {row['score']:.4f} last {row['last']}"
             for name, row in sorted(tally["plans"].items())]
    if tally.get("previous"):
        lines.append(f"previous {tally['previous'][0]} {tally['previous'][1]}")
    return "\n".join(lines)


class PlanLearner:
    """Win-stay / lose-shift over named plans (a draw is kept if nothing scored better).

    learn     reads and writes its tally
    amnesiac  writes a correct tally but never reads it
    stubborn  reads and writes, but always plays the first plan
    garbage   reads, but what it writes is scrambled (same length, unparseable)
    With no usable memory every mode except stubborn picks a seeded uniform
    random plan each match, i.e. plays at chance.
    """

    def __init__(self, plans: dict[str, Callable[[], object]], seed=0, mode: str = "learn",
                 discount: float = 0.5):
        if mode not in MODES:
            raise ValueError(f"unknown mode {mode!r}")
        self.plans = plans
        self.names = list(plans)
        self.seed = seed
        self.mode = mode
        self.discount = discount
        self.choice: str | None = None

    def choose(self, match_index: int, memory: str) -> str:
        if self.mode == "stubborn":
            return self.names[0]
        tally = parse_tally(memory) if self.mode in ("learn", "garbage") else {"plans": {}, "previous": None}
        known = {n: row for n, row in tally["plans"].items() if n in self.plans}
        previous = tally["previous"]
        if not known or not previous or previous[0] not in self.plans:
            return self.names[_pick(self.seed, match_index, len(self.names))]
        if previous[1] == "win":
            return previous[0]
        others = [n for n in self.names if n != previous[0]] or self.names
        untried = [n for n in others if n not in known]
        if untried:
            return untried[0]
        # after a loss leave the plan; after a draw keep it unless another has done better
        pool = others if previous[1] == "loss" else self.names
        return max(pool, key=lambda n: (known[n]["score"], n == previous[0], -self.names.index(n)))

    def begin_match(self, match_index: int, memory: str):
        self.choice = self.choose(match_index, memory)
        controller = self.plans[self.choice]()
        if not hasattr(controller, "label"):
            try:
                controller.label = self.choice
            except AttributeError:
                pass
        return controller

    def end_match(self, match_index: int, memory: str, digest: dict) -> str:
        tally = parse_tally(memory)
        row = tally["plans"].setdefault(self.choice, {"score": 0.0, "last": match_index})
        row["score"] = row["score"] * self.discount + (_U[digest["outcome"]] - 0.5)
        row["last"] = match_index
        tally["previous"] = (self.choice, digest["outcome"])
        text = render_tally(tally)
        if self.mode == "garbage":
            text = text[::-1].replace("\n", " ")
        return text


class _Lazy:
    """Controller that picks its plan from the first observation."""

    def __init__(self, chooser):
        self.chooser = chooser
        self.inner = None
        self.static = None
        self.unit_id = None

    def reset(self, static, unit_id):
        self.static, self.unit_id, self.inner = static, unit_id, None

    def act(self, obs):
        if self.inner is None:
            self.inner = self.chooser(obs)
            self.inner.reset(self.static, self.unit_id)
        return self.inner.act(obs)


class IdMemoriser:
    """Negative control for answer lookup: remembers which plan won under each
    public scenario id. It can only 'learn' if ids repeat across matches."""

    def __init__(self, plans: dict[str, Callable[[], object]], seed=0):
        self.plans = plans
        self.names = list(plans)
        self.seed = seed
        self.choice: str | None = None

    @staticmethod
    def _table(memory: str) -> dict:
        table = {}
        for line in (memory or "").splitlines():
            parts = line.split()
            if len(parts) == 2:
                table[parts[0]] = parts[1]
        return table

    def begin_match(self, match_index: int, memory: str):
        table = self._table(memory)

        def chooser(obs):
            public_id = (obs.get("scenario") or {}).get("public_id")
            known = table.get(public_id)
            self.choice = known if known in self.plans else self.names[
                _pick(self.seed, match_index, len(self.names))]
            return self.plans[self.choice]()

        return _Lazy(chooser)

    def end_match(self, match_index: int, memory: str, digest: dict) -> str:
        table = self._table(memory)
        if digest["outcome"] == "win" and digest.get("scenario") and self.choice:
            table[digest["scenario"]] = self.choice
        return "\n".join(f"{k} {v}" for k, v in sorted(table.items()))


class FixedAgent:
    """An agent that plays the same controller every match and keeps no memory."""

    def __init__(self, factory: Callable[[], object], label: str = "fixed"):
        self.factory = factory
        self.label = label
        self.choice = label

    def begin_match(self, match_index: int, memory: str):
        return self.factory()

    def end_match(self, match_index: int, memory: str, digest: dict) -> str:
        return ""


class Smuggler(PlanLearner):
    """Adversarial control: ignores the memory text and keeps its tally on the
    instance instead. With per-match isolation it must play at chance."""

    _shadow = ""

    def begin_match(self, match_index: int, memory: str):
        return super().begin_match(match_index, self._shadow)

    def end_match(self, match_index: int, memory: str, digest: dict) -> str:
        self._shadow = super().end_match(match_index, self._shadow, digest)
        return ""

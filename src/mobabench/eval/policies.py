"""Registry of scripted policies, used by the HTTP server, the CLI and batches.

    make(name) -> Controller        one instance per unit
    names(role) -> [str]            role in {"ally", "opponent", "seat"}
    planner(name) -> Planner|None   the one-decision planner behind a seat name

Seat names may carry a continuation suffix, e.g. "reference+minimal"; the
default continuation is "competent". Every controller reads only `static` and
`obs`.
"""
from __future__ import annotations

from .plan import CONTINUATIONS, PlanRunner
from .pol_exploit import EXPLOITS, INTERACTIVE
from .pol_seat import BLIND, REFERENCE
from .pol_team import ALLIES, ENEMIES

DEFAULT_CONTINUATION = "competent"
ROLES = ("ally", "opponent", "seat")
PLANNERS = {}
PLANNERS.update(BLIND)
PLANNERS.update(REFERENCE)
PLANNERS.update(EXPLOITS)


def names(role: str) -> list:
    if role == "ally":
        return list(ALLIES)
    if role == "opponent":
        return list(ENEMIES)
    if role == "seat":
        return list(PLANNERS) + list(INTERACTIVE) + list(ALLIES)
    raise ValueError("unknown role %r (expected one of %s)" % (role, ", ".join(ROLES)))


def split_name(name: str):
    base, _, cont = name.partition("+")
    cont = cont or DEFAULT_CONTINUATION
    if cont not in CONTINUATIONS:
        raise ValueError("unknown continuation %r" % cont)
    return base, cont


def planner(name: str):
    base, _ = split_name(name)
    factory = PLANNERS.get(base)
    return factory() if factory is not None else None


def is_interactive(name: str) -> bool:
    return split_name(name)[0] in INTERACTIVE


def make(name: str):
    """A fresh Controller for `name` (KeyError-free: raises ValueError when unknown)."""
    if name in ALLIES:
        return ALLIES[name]()
    if name in ENEMIES:
        return ENEMIES[name]()
    base, cont = split_name(name)
    if base in PLANNERS:
        return PlanRunner(planner=PLANNERS[base](), continuation=cont, label="%s+%s" % (base, cont))
    if base in INTERACTIVE:
        return INTERACTIVE[base](continuation=cont)
    raise ValueError("unknown policy %r" % name)

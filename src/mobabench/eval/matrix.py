"""Episode runner shared by screening, batches and tests (harness side).

`run_plan` / `run_seat` play one episode with the scored seat driven through
the opening-plan executor (or any Controller), scripted allies and one enemy
policy, and return a compact result. The harness may read the Sim; controllers
never do.
"""
from __future__ import annotations

from mobabench.sim import run_episode

from .plan import PlanRunner, plan_summary
from .pol_team import ALLIES, ENEMIES

ENEMY_PANEL = ("peel", "objective_first", "collapse", "interrupt_first")
CONTINUATIONS = ("minimal", "competent")
DEFAULT_ALLY = "frontline"


def seat_of(sc: dict) -> str:
    return sc["seats"][0]


def team_of(sc: dict, uid: str) -> str:
    return next(u["team"] for u in sc["units"] if u["id"] == uid)


def utility(result: dict | None, team: str) -> float:
    """Terminal score on the single declared objective: win 1, draw 0.5, loss 0."""
    if not result or result.get("winner") is None:
        return 0.5
    return 1.0 if result["winner"] == team else 0.0


def controllers_for(sc: dict, seat_ctrl, enemy: str, ally: str = DEFAULT_ALLY):
    seat = seat_of(sc)
    team = team_of(sc, seat)
    ctrls, labels = {}, {}
    for u in sc["units"]:
        uid = u["id"]
        if uid == seat:
            ctrls[uid] = seat_ctrl
            labels[uid] = getattr(seat_ctrl, "label", "seat")
        elif u["team"] == team:
            ctrls[uid] = ALLIES[ally]()
            labels[uid] = ally
        else:
            ctrls[uid] = ENEMIES[enemy]()
            labels[uid] = enemy
    return ctrls, labels


def _diagnostics(sim, sc: dict, seat: str) -> dict:
    roles = (sc.get("meta") or {}).get("roles", {})
    carry = roles.get("carry")
    d = {"seat_dead": None, "carry_dead": None, "seat_stunned": None, "owner": []}
    for ev, _, _ in sim.events:
        t = ev["type"]
        if t == "death":
            if ev["unit"] == seat:
                d["seat_dead"] = ev["tick"]
            elif ev["unit"] == carry:
                d["carry_dead"] = ev["tick"]
        elif t == "stun" and ev["dst"] == seat and d["seat_stunned"] is None:
            d["seat_stunned"] = ev["tick"]
        elif t == "objective_owner":
            d["owner"].append([ev["tick"], ev["owner"]])
    return d


def run_seat(sc: dict, seat_ctrl, enemy: str, ally: str = DEFAULT_ALLY, ruleset=None,
             keep_replay: bool = False, label: str | None = None) -> dict:
    """One episode. Returns {"U", "winner", "reason", "errors", "rejected", "diag", ...}."""
    seat = seat_of(sc)
    team = team_of(sc, seat)
    ctrls, labels = controllers_for(sc, seat_ctrl, enemy, ally)
    box = {}

    def grab(sim):
        box["sim"] = sim

    extra = {"label": label} if label else None
    replay = run_episode(sc, ctrls, ruleset=ruleset, labels=labels, extra=extra, on_tick=grab)
    rejected = sum(1 for w in replay["windows"] for r in w.get("rejected", [])
                   if r["unit"] == seat)
    out = {
        "U": utility(replay["result"], team),
        "winner": replay["result"]["winner"] if replay["result"] else None,
        "reason": replay["result"]["reason"] if replay["result"] else None,
        "errors": len(replay.get("errors", [])),
        "seat_errors": sum(1 for e in replay.get("errors", []) if e["unit"] == seat),
        "rejected": rejected,
        "diag": _diagnostics(box["sim"], sc, seat) if "sim" in box else {},
    }
    if isinstance(seat_ctrl, PlanRunner):
        out["seat"] = plan_summary(seat_ctrl)
    if keep_replay:
        out["replay"] = replay
    return out


def run_plan(sc: dict, plan: dict, enemy: str, continuation: str = "minimal",
             ally: str = DEFAULT_ALLY, ruleset=None, keep_replay: bool = False,
             label: str | None = None) -> dict:
    runner = PlanRunner(plan=plan, continuation=continuation, label=label)
    return run_seat(sc, runner, enemy, ally, ruleset, keep_replay, label)


def replay_plan_in_variants(pair: dict, plan: dict, enemy: str, continuation: str = "minimal",
                            ally: str = DEFAULT_ALLY, ruleset=None) -> dict:
    """Replay one chosen opening plan in both variants of a base: {"A": res, "B": res}."""
    return {name: run_plan(sc, plan, enemy, continuation, ally, ruleset)
            for name, sc in pair.items()}


def plan_matrix(pair: dict, plans: dict, enemies=ENEMY_PANEL, continuations=CONTINUATIONS,
                ally: str = DEFAULT_ALLY, ruleset=None) -> dict:
    """U[variant][plan][continuation][enemy] plus diagnostics for every cell."""
    out = {}
    for vname, sc in pair.items():
        out[vname] = {}
        for pname, plan in plans.items():
            cell = {}
            for cont in continuations:
                row = {}
                for enemy in enemies:
                    r = run_plan(sc, plan, enemy, cont, ally, ruleset)
                    row[enemy] = {"U": r["U"], "d": r["diag"], "err": r["errors"],
                                  "rej": r["rejected"],
                                  "bad": r["seat"]["error"], "h": r["seat"]["trace"]["handoff"]}
                cell[cont] = row
            out[vname][pname] = cell
    return out

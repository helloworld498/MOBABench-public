"""Multi-match series between the same teams, with per-agent persistent memory.

Physical state is rebuilt from the scenario for every match; the only thing
that crosses a match boundary is each agent's own memory text (and only for
teams whose condition allows it). Inference never touches the clock: the world
only advances inside `sim.advance_window()`.

Conditions
    control      neither team keeps memory
    asymmetric   one team keeps memory (default: the first team listed)
    competitive  both teams keep memory
    adaptation   both keep memory, and the environment and/or the opponent's
                 strategy changes after `change_after` matches
"""
from __future__ import annotations

import copy
import json
import time
from pathlib import Path
from typing import Callable, Protocol

from mobabench.sim import Sim

from .budget import BudgetError
from .memory import DigestRecorder, MemoryStore, assert_digest_clean

ROOT = Path(__file__).resolve().parents[3]
SERIES_DIR = ROOT / "runs" / "series"
CONDITIONS = {
    "control": {"memory": (False, False), "change": False},
    "asymmetric": {"memory": (True, False), "change": False},
    "competitive": {"memory": (True, True), "change": False},
    "adaptation": {"memory": (True, True), "change": True},
}


class SeriesAgent(Protocol):
    """One agent = one unit seat for the whole series."""

    def begin_match(self, match_index: int, memory: str): ...      # -> Controller
    def end_match(self, match_index: int, memory: str, digest: dict) -> str: ...  # -> new memory text


def _teams(scenario: dict) -> list[str]:
    seen: list[str] = []
    for unit in scenario["units"]:
        if unit["team"] not in seen:
            seen.append(unit["team"])
    return seen


def play_match(scenario: dict, controllers: dict, ruleset: dict | None = None,
               labels: dict | None = None, extra: dict | None = None,
               delay_s: Callable[[str, int], float] | None = None):
    """One match with the standard observe-all / submit-all / advance loop.

    `delay_s(unit_id, tick)` injects wall-clock latency into a controller call;
    it exists to prove that inference time cannot change the outcome.
    Returns (sim, replay, errors).
    """
    sim = Sim(scenario, ruleset)
    for uid, ctl in controllers.items():
        ctl.reset(sim.static_for(uid), uid)
    errors = []
    while not sim.done:
        actions = {}
        for uid in sorted(controllers):
            obs = sim.observe(uid)
            if not obs["you"].get("alive", True):
                continue
            if delay_s:
                time.sleep(max(0.0, delay_s(uid, sim.tick)))
            try:
                actions[uid] = controllers[uid].act(obs)
            except BudgetError:       # spending limit: abort the whole run, never continue
                raise
            except Exception as exc:  # infrastructure failure, never a game result
                errors.append({"tick": sim.tick, "unit": uid, "error": type(exc).__name__,
                               "detail": str(exc)[:200]})
        for uid, action in actions.items():
            if action is not None:
                sim.submit(uid, action)
        sim.advance_window()
    replay = sim.replay(controllers=labels, extra=extra)
    replay["errors"] = errors
    return sim, replay, errors


def match_metrics(sim: Sim, replay: dict, scenario: dict) -> dict:
    """Evaluator-side metrics from the full event log (never shown to agents)."""
    teams = _teams(scenario)
    team_of = {u["id"]: u["team"] for u in scenario["units"]}
    out = {t: {"deaths": 0, "damage_dealt": 0, "casts": 0, "messages": 0, "orders": 0,
               "rejected": 0, "focus_windows": 0, "first_capture_tick": None,
               "units_alive": 0, "hp_fraction": 0.0} for t in teams}
    for ev, _teams_visible, _spec in sim.events:
        kind = ev.get("type")
        if kind == "death" and ev.get("unit") in team_of:
            out[team_of[ev["unit"]]]["deaths"] += 1
        elif kind == "attack_hit" and ev.get("src") in team_of:
            out[team_of[ev["src"]]]["damage_dealt"] += int(ev.get("amount", 0))
        elif kind == "cast" and ev.get("src") in team_of:
            out[team_of[ev["src"]]]["casts"] += 1
        elif kind == "objective_owner" and ev.get("owner") in out:
            if out[ev["owner"]]["first_capture_tick"] is None:
                out[ev["owner"]]["first_capture_tick"] = ev["tick"]
        elif kind == "order_rejected" and ev.get("unit") in team_of:
            out[team_of[ev["unit"]]]["rejected"] += 1
    for window in replay.get("windows", []):
        targets: dict[str, list] = {t: [] for t in teams}
        for uid, action in (window.get("issued") or {}).items():
            if uid not in team_of or not action:
                continue
            team = team_of[uid]
            if action.get("message"):
                out[team]["messages"] += 1
            for order in action.get("orders") or []:
                out[team]["orders"] += 1
                if order.get("kind") in ("attack", "cast") and isinstance(order.get("target"), str):
                    targets[team].append((uid, order["target"]))
        for team, pairs in targets.items():
            by_target: dict[str, set] = {}
            for uid, target in pairs:
                by_target.setdefault(target, set()).add(uid)
            if any(len(units) >= 2 for units in by_target.values()):
                out[team]["focus_windows"] += 1
    hp, max_hp = {t: 0 for t in teams}, {t: 0 for t in teams}
    for unit in sim.spectator_frame()["units"]:
        team = unit["team"]
        max_hp[team] += unit.get("max_hp", 0)
        if unit.get("alive", True):
            out[team]["units_alive"] += 1
            hp[team] += max(0, unit.get("hp", 0))
    for team in teams:
        out[team]["hp_fraction"] = round(hp[team] / max_hp[team], 4) if max_hp[team] else 0.0
    return out


def utility(result: dict | None, team: str) -> float:
    winner = (result or {}).get("winner")
    return 0.5 if winner is None else (1.0 if winner == team else 0.0)


def fresh_agent(agent):
    """A new instance of a series agent for one match.

    `agent.fresh()` if it defines one (e.g. to share an API client), else a deep
    copy of the object as it was handed to run_series. This stops state kept on
    the instance; it cannot stop module-level state, so untrusted agent code
    still needs its own process per match."""
    make = getattr(agent, "fresh", None)
    return make() if callable(make) else copy.deepcopy(agent)


def run_series(*, agents: dict[str, SeriesAgent], scenario: dict, condition: str,
               n_matches: int = 10, change_after: int = 5,
               scenario_after: dict | None = None, agents_after: dict | None = None,
               ruleset: dict | None = None, ruleset_after: dict | None = None,
               memory_team: str | None = None, cap_chars: int = 1500,
               series_id: str | None = None, out_dir: Path | None = None,
               save_replays: bool = True, delay_s=None, labels: dict | None = None) -> dict:
    """Play `n_matches` between the same agents and return the series record.

    `scenario_after`, `agents_after` (unit id -> replacement agent) and
    `ruleset_after` describe the change applied from match `change_after`
    onward in the `adaptation` condition; they are ignored otherwise.
    """
    if condition not in CONDITIONS:
        raise ValueError(f"unknown condition {condition!r}")
    spec = CONDITIONS[condition]
    teams = _teams(scenario)
    first = memory_team or teams[0]
    order = [first] + [t for t in teams if t != first]
    memory_on = {team: spec["memory"][min(i, 1)] for i, team in enumerate(order)}
    team_of = {u["id"]: u["team"] for u in scenario["units"]}
    sid = series_id or f"{condition}-{int(time.time())}"
    folder = Path(out_dir or SERIES_DIR) / sid
    store = MemoryStore(folder / "memory" if out_dir is not False else None, cap_chars)
    fresh_hash: dict[str, str] = {}
    matches = []
    for k in range(n_matches):
        changed = bool(spec["change"] and k >= change_after)
        sc = scenario_after if (changed and scenario_after) else scenario
        rs = ruleset_after if (changed and ruleset_after) else ruleset
        active = dict(agents)
        if changed and agents_after:
            active.update(agents_after)
        # isolation: every match gets a new agent instance, so nothing an agent
        # keeps on itself survives; only the stored memory text carries over
        active = {uid: fresh_agent(a) for uid, a in active.items()}
        pristine = json.dumps(sc, sort_keys=True)
        recorders, memories = {}, {}
        for uid, agent in active.items():
            memories[uid] = store.read(uid) if memory_on[team_of[uid]] else ""
            recorders[uid] = DigestRecorder(agent.begin_match(k, memories[uid]), uid)
        tags = dict(labels or {})
        for uid, rec in recorders.items():
            tags.setdefault(uid, rec.label)
        sim, replay, errors = play_match(copy.deepcopy(sc), recorders, rs, tags,
                                         {"series": sid, "match": k + 1, "condition": condition,
                                          "changed": changed}, delay_s)
        # reset check: every match on the same scenario+ruleset starts from the same state
        key = sc["id"] + ("|after" if (changed and ruleset_after) else "")
        fresh_hash.setdefault(key, replay["initial_hash"])
        reset_ok = replay["initial_hash"] == fresh_hash[key] and json.dumps(sc, sort_keys=True) == pristine
        choices = {}
        for uid, agent in active.items():
            recorders[uid].close(sim.observe(uid))
            digest = recorders[uid].digest(sim.result, k)
            assert_digest_clean(digest)
            new_memory = agent.end_match(k, memories[uid], digest)   # always called: equal compute
            if memory_on[team_of[uid]]:
                store.write(uid, new_memory, k)
            choices[uid] = getattr(agent, "choice", None)
        if save_replays and out_dir is not False:
            (folder / "replays").mkdir(parents=True, exist_ok=True)
            (folder / "replays" / f"match_{k + 1:02d}.json").write_text(
                json.dumps(replay, separators=(",", ":")), encoding="utf-8")
        matches.append({
            "match": k + 1, "scenario": sc["id"], "changed": changed, "result": sim.result,
            "u": {t: utility(sim.result, t) for t in teams}, "final_hash": replay["final_hash"],
            "initial_hash": replay["initial_hash"], "reset_ok": reset_ok, "choices": choices,
            "metrics": match_metrics(sim, replay, sc), "errors": errors,
            "memory_chars": {uid: len(store.read(uid)) for uid in active},
        })
    record = {"series": sid, "condition": condition, "memory_on": memory_on,
              "n_matches": n_matches, "change_after": change_after if spec["change"] else None,
              "teams": teams, "unit_team": team_of, "matches": matches}
    record["summary"] = summarize(record)
    if out_dir is not False:
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "series.json").write_text(json.dumps(record, indent=1), encoding="utf-8")
    return record


def summarize(record: dict) -> dict:
    """Per-team series measures: improvement, adaptation, efficiency, coordination, recovery."""
    matches, teams = record["matches"], record["teams"]
    n = len(matches)
    half = n // 2
    cut = record.get("change_after") or half
    out = {}
    for team in teams:
        u = [m["u"][team] for m in matches]
        first, second = u[:half], u[half:]
        xs = list(range(n))
        mean_x, mean_u = sum(xs) / n, sum(u) / n
        var_x = sum((x - mean_x) ** 2 for x in xs)
        slope = sum((x - mean_x) * (y - mean_u) for x, y in zip(xs, u)) / var_x if var_x else 0.0
        metrics = [m["metrics"][team] for m in matches]
        switches = after_loss = losses = 0
        for a, b in zip(matches, matches[1:]):
            mine_a = {k: v for k, v in a["choices"].items() if v is not None and k in b["choices"]}
            moved = any(b["choices"].get(k) != v for k, v in mine_a.items()
                        if record["unit_team"].get(k) == team)
            switches += moved
            if a["u"][team] < 1.0:
                losses += 1
                after_loss += moved
        recovery = None
        if record.get("change_after"):
            before = sum(u[:cut]) / max(1, cut)
            for i in range(cut, n):
                if u[i] >= before and u[i] > 0:
                    recovery = i - cut
                    break
        captures = [m["first_capture_tick"] for m in metrics if m["first_capture_tick"] is not None]
        out[team] = {
            "mean_u": round(mean_u, 4),
            "u_by_match": u,
            "first_half_u": round(sum(first) / max(1, len(first)), 4),
            "second_half_u": round(sum(second) / max(1, len(second)), 4),
            "improvement": round(sum(second) / max(1, len(second)) - sum(first) / max(1, len(first)), 4),
            "slope_per_match": round(slope, 4),
            "plan_switches": switches,
            "switch_after_nonwin_rate": round(after_loss / losses, 4) if losses else None,
            "post_change_drop": round(u[cut] - sum(u[:cut]) / max(1, cut), 4) if record.get("change_after") and cut < n else None,
            "matches_to_recover": recovery,
            "mean_first_capture_tick": round(sum(captures) / len(captures), 1) if captures else None,
            "mean_hp_fraction_at_end": round(sum(m["hp_fraction"] for m in metrics) / n, 4),
            "damage_per_order": round(sum(m["damage_dealt"] for m in metrics)
                                      / max(1, sum(m["orders"] for m in metrics)), 2),
            "messages_per_match": round(sum(m["messages"] for m in metrics) / n, 2),
            "focus_windows_per_match": round(sum(m["focus_windows"] for m in metrics) / n, 2),
            "rejected_orders": sum(m["rejected"] for m in metrics),
        }
    out["reset_ok"] = all(m["reset_ok"] for m in matches)
    out["controller_errors"] = sum(len(m["errors"]) for m in matches)
    return out


def main(argv=None) -> int:
    from .series_cli import main as cli_main
    return cli_main(argv)

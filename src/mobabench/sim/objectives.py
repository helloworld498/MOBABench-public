"""Tick phase 5b: objectives and pluggable win conditions."""
from __future__ import annotations


def update_objectives(sim) -> None:
    """Beacon rule, evaluated after movement and deaths of the tick.

    Exactly one team present: the other team's stored progress drains first
    (`drain_per_tick`). When it reaches 0 the beacon becomes unowned if that
    team owned it; from the next tick the present team builds
    (`build_per_tick`) and takes ownership at `capture_ticks`. Both present:
    frozen. Nobody present: stored progress decays (`decay_per_tick`; the
    owner's too when `owner_decays`), which by itself never changes the owner.
    """
    cfg = sim.rules["beacon"]
    teams = sim.teams
    for ob in sim.objectives:
        present = set()
        for uid in sim.order_ids:
            u = sim.units[uid]
            if u.alive and u.pos in ob["cellset"]:
                present.add(u.team)
        prog = ob["progress"]
        cap = ob["capture_ticks"]
        if len(present) == 2:
            state = "contested"
        elif not present:
            state = "idle"
            for t in teams:
                if prog[t] > 0 and (cfg["owner_decays"] or ob["owner"] != t):
                    prog[t] = max(0, prog[t] - cfg["decay_per_tick"])
                    state = "decaying"
        else:
            team = next(iter(present))
            other = teams[1 - teams.index(team)]
            if prog[other] > 0:
                prog[other] = max(0, prog[other] - cfg["drain_per_tick"])
                state = "draining:" + team
                if prog[other] == 0 and ob["owner"] == other:
                    _set_owner(sim, ob, None)
            else:
                if ob["owner"] == other:      # its progress had already decayed to 0
                    _set_owner(sim, ob, None)
                if prog[team] < cap:
                    prog[team] = min(cap, prog[team] + cfg["build_per_tick"])
                    state = "building:" + team
                else:
                    state = "held:" + team
                if prog[team] >= cap and ob["owner"] != team:
                    _set_owner(sim, ob, team)
        if state != ob["state"]:
            ob["state"] = state
            kind, _, who = state.partition(":")
            ev = {"objective": ob["id"], "state": kind, "progress": dict(prog)}
            if who:
                ev["team"] = who
            sim.emit("objective_progress", teams, **ev)


def _set_owner(sim, ob, owner) -> None:
    ob["owner"] = owner
    sim.emit("objective_owner", sim.teams, objective=ob["id"], owner=owner)


def _win_beacon(sim):
    if sim.tick < sim.max_ticks:
        return None
    oid = sim.win.get("objective")
    owner = None
    for ob in sim.objectives:
        if oid is None or ob["id"] == oid:
            owner = ob["owner"]
            break
    if owner is None:
        return {"winner": None, "reason": "no_owner_at_deadline", "tick": sim.tick}
    return {"winner": owner, "reason": "beacon_owner_at_deadline", "tick": sim.tick}


def _win_eliminate(sim):
    alive = {t: False for t in sim.teams}
    for u in sim.units.values():
        if u.alive:
            alive[u.team] = True
    left = [t for t in sim.teams if alive[t]]
    if len(left) == 1:
        return {"winner": left[0], "reason": "eliminated", "tick": sim.tick}
    if not left:
        return {"winner": None, "reason": "mutual_elimination", "tick": sim.tick}
    if sim.tick >= sim.max_ticks:
        return {"winner": None, "reason": "max_ticks", "tick": sim.tick}
    return None


def _win_core(sim):
    lost = [t for t in sim.teams if not sim.match.core_alive(sim, t)]
    if len(lost) == 1:
        winner = sim.teams[1 - sim.teams.index(lost[0])]
        return {"winner": winner, "reason": "core_destroyed", "tick": sim.tick}
    if len(lost) == 2:
        return {"winner": None, "reason": "both_cores_destroyed", "tick": sim.tick}
    return None


# win type -> function(sim) returning a result dict or None. Called after every
# tick with sim.tick already advanced. Add match-mode rules here.
WIN_RULES = {
    "beacon_owner_at_deadline": _win_beacon,
    "eliminate": _win_eliminate,
    "destroy_core": _win_core,
}

WIN_TEXT = {
    "beacon_owner_at_deadline": (
        "The scenario ends when the clock reaches the deadline. The team that owns the "
        "beacon at that moment wins; if nobody owns it the result is a draw. Eliminating "
        "a team does not end the scenario early."),
    "eliminate": (
        "A team with no living units loses immediately. If both teams lose their last "
        "unit on the same tick, or the deadline is reached, the result is a draw."),
    "destroy_core": (
        "The match ends the moment a core is destroyed: the team whose core still stands "
        "wins. If both cores fall on the same tick, or the clock reaches the time cap with "
        "both cores standing, the result is a draw. Nothing else decides the match: kills, "
        "gold, towers and remaining hp are not tiebreakers."),
}


def check_terminal(sim):
    rule = WIN_RULES.get(sim.win.get("type"))
    if rule is None:
        raise ValueError("unknown win type %r" % sim.win.get("type"))
    result = rule(sim)
    if result is None and sim.tick >= sim.max_ticks:
        result = {"winner": None, "reason": "max_ticks", "tick": sim.tick}
    return result

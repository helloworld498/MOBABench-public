"""Plain-language rules, generated from the loaded ruleset and the scenario's
public settings. This is the only rules description a player receives, so every
convention the engine implements is stated here and nowhere else by hand.
"""
from __future__ import annotations

from .objectives import WIN_TEXT


def _secs(ticks, tps) -> str:
    return "%g s" % (ticks / tps)


def build_rules_text(sim) -> str:
    r = sim.rules
    tps = r["ticks_per_second"]
    orth = r["step_cost_orthogonal_mc"]
    diag = r["step_cost_diagonal_mc"]
    interval = sim.interval
    b = r["beacon"]
    teams = sim.teams
    L = []
    add = L.append

    add("CLOCK AND TURNS")
    add("- Time advances in ticks; %d ticks = 1 second. Nothing depends on real time." % tps)
    add("- Every %d ticks (%s) the world freezes at a decision boundary. All players see "
        "the same frozen moment and submit orders; then the next %d ticks play out. The "
        "order in which players submit has no effect." % (interval, _secs(interval, tps), interval))
    add("- Tick T is the step from time T to T+1; events are labelled with the tick in "
        "which they happened. An order with \"at\": 0 sent at the boundary at tick T is "
        "delivered in tick T, and an ability with no windup that it starts resolves in "
        "that same tick.")
    add("- Every scenario has a deadline tick; it is given with each observation (scenario.deadline_tick).")

    add("")
    add("MAP AND MOVEMENT")
    add("- Cells are [x, y]; [0, 0] is the upper-left corner, x grows right, y grows down. "
        "'#' is a wall (blocks movement, sight and targeted abilities), '.' is floor." + (" '~' is brush: floor on which units are "
                                               "hidden (SIGHT, BRUSH AND WARDS)." if sim.grid.covered else ""))
    add("- One living unit per cell. Structures occupy their cell and block movement but "
        "not sight. Units never block sight. A dead unit frees its cell.")
    add("- A moving unit gains its kit's speed_mc as move budget every tick and steps when "
        "the budget covers the step: %d for an orthogonal step, %d for a diagonal step. "
        "Example: speed_mc 250 crosses one orthogonal cell every 4 ticks. A diagonal step "
        "is legal only if both orthogonally adjacent cells are free (no corner cutting). "
        "Move budget is lost on any tick the unit is not trying to move." % (orth, diag))
    add("- Routes are shortest paths over terrain only, leg by leg through your waypoints. "
        "Units are ignored when planning; the route never avoids danger or enemies. Use "
        "waypoints to choose which way round an obstacle to go.")
    add("- Movement is simultaneous. If several units want one free cell, the one with the "
        "larger move budget enters; on an exact tie " + (
            "between teams a draw from the match seed, even for both, decides which team enters, and within one team "
            "the lowest id does" if sim.match is not None and sim.match.cfg.get("cell_ties") == "decided"
            else "none of them moves") + ". A unit may enter a "
        "cell that its occupant leaves on the same tick, but two units cannot swap cells. "
        "A unit whose next cell is taken waits; after %d blocked ticks it re-plans around "
        "the units its team can currently see, and if the cell it cannot enter is its "
        "waypoint, that waypoint counts as reached." % r["blocked_replan_ticks"])

    add("")
    add("RANGE, SIGHT AND KNOWLEDGE")
    add("- Range is straight-line distance between cell centres: a target at offset "
        "(dx, dy) is in range r when dx*dx + dy*dy <= r*r. Range 1.5 covers the 8 "
        "neighbouring cells.")
    add("- Line of sight is the straight segment between two cell centres. It is blocked if "
        "it touches any wall cell in between, including a wall that only touches the line "
        "at a corner. Sight is symmetric: if A has a line to B, B has one to A.")
    add("- Your team shares vision: you see every cell within the sight radius of, and in "
        "line of sight from, any of your living units, wards or structures" + (
        ", except brush seen from outside" if sim.grid.covered else "") + ". Enemy units "
        "are visible only while they stand on a cell your team sees. Structures and "
        "objective state are always known to both teams.")
    add("- Reveal: when an ability aimed at an enemy unit resolves (hit or parried), the "
        "cell its user stands on becomes visible to the target's team for %d ticks. "
        "Ground-targeted abilities do not reveal their user; a field is visible to any "
        "team that sees at least one of its cells." % r["reveal_ticks"])
    add("- Enemies you cannot see are listed as remembered, with the position, tick and hp "
        "of your team's last sighting. That information is stale and is never refreshed "
        "until the unit is seen again.")
    add("- Known cooldowns: when your team sees an enemy start an ability, or is hit by "
        "it, the start tick is recorded. ready_in_ticks = that tick + the ability's "
        "cooldown_ticks from its kit - the current tick (minimum 0). An ability your team "
        "has not seen used is shown as basis \"unknown\"; it may or may not be ready. "
        "Your own team's cooldowns are always exact.")
    add("- You are never told whether, when or by whom your own units are seen. Sighting "
        "events only report enemies your team has just seen or lost.")

    add("")
    add("ABILITIES")
    add("- Kits list every ability with range, windup_ticks, lock_ticks, cooldown_ticks "
        "and effects. Both teams use the same kits and rules.")
    add("- Starting an ability spends its cooldown immediately. During windup_ticks the "
        "unit is rooted; the effect happens when the windup ends. A new, different order "
        "or a stun cancels an unfinished windup and the cooldown stays spent. For "
        "lock_ticks after starting, the unit cannot start any other ability; an order "
        "that needs one waits for the lock to end.")
    add("- To start an ability on a unit, the target must be alive, visible to your team "
        "(enemies), in range and, where the ability needs_los, in line of sight. The same "
        "checks are made again when the windup ends; if they fail the ability misses.")
    add("- Everything that resolves on one tick is judged from the positions and vision at "
        "the start of that tick and then applied together: shields, cleanses and parry "
        "stances first, then damage (shields absorb first), then heals (a unit reduced to "
        "0 hp is not saved by a heal on the same tick), then deaths, then stuns, then "
        "dashes. Two units can kill each other on the same tick. After that, movement.")
    add("- stun N: applied on tick T, the unit cannot move from tick T and cannot act "
        "until tick T+N. shield: absorbs damage until it expires; shields do not stack, "
        "the larger one stays. dash: the unit moves in a straight line toward the target "
        "cell, up to the ability's range, stopping before walls, structures and units "
        "(two dashes that would end on the same cell both stop one cell short). "
        "field: an area around the target cell (walls do not stop it) that affects enemy "
        "units inside; a damage field goes off once after delay_ticks, a slow field "
        "reduces move speed by slow_pct while a unit is inside. cleanse: removes stun and "
        "slow. parry: for its duration, abilities aimed at this unit have no effect and "
        "their user is stunned for stun_ticks; fields are not parried.")

    add("")
    add("ORDERS")
    add("- At each boundary you may send up to %d orders for your unit, each with \"at\": "
        "the tick offset inside the coming window (0 to %d, strictly increasing). An "
        "order replaces the previous one when it is delivered. A unit keeps following its "
        "current order across windows; sending no orders means carry on. Sending an order "
        "identical to the current one changes nothing." % (
            r["max_orders_per_window"], interval - 1))
    add("- move: \"path\" of 1 to %d waypoints. The unit walks to each in turn, then holds."
        % r["max_waypoints"])
    add("- attack: \"target\" is an enemy unit your team can see. The unit walks toward the "
        "target's current cell by the shortest terrain path until it is in range with "
        "line of sight, "
        "then repeats its basic attack whenever it is ready. It does not reposition "
        "while waiting for a cooldown.")
    add("- cast: \"ability\" plus \"target\": a unit id, a ground cell [x, y], or nothing "
        "for self abilities. A cast on a unit approaches like attack and is used once. A "
        "ground cast must be in range when delivered, except dashes, which may be aimed "
        "at any cell and travel as far as their range allows. Ground casts may target "
        "cells you cannot see. A cast of an ability that is on cooldown is rejected.")
    add("- hold: stop. A holding unit never attacks on its own. No unit ever picks a "
        "target, dodges, retreats or times an ability by itself.")
    add("- If the target of an attack or cast stops being visible to your team, the unit "
        "walks to the cell where your team last saw it (never to its real position). If "
        "the target is seen again on the way, the order resumes; if the unit arrives and "
        "the target is still not visible, it holds and you receive target_lost. If your "
        "team sees the target die, the unit holds.")
    add("- An invalid order is rejected with a reason and your unit holds instead. Reasons "
        "include bad_syntax, bad_at, too_many_orders, unknown_ability, unknown_target, "
        "bad_target, target_not_visible, target_dead, out_of_range, out_of_bounds, "
        "no_line_of_sight, on_cooldown, unreachable, not_implemented.")
    add("- message: optional text of at most %d characters, one per window. Teammates "
        "receive it at the next boundary. Enemies never see it." % r["message_max_chars"])
    if sim.senders is not None:
        add("- Only these heroes can send messages: %s. A message from any other hero is not "
            "delivered. Every hero receives the messages of its own team." % "; ".join(
                "%s: %s" % (t, ", ".join(sim.senders[t]) or "none") for t in teams))

    add("")
    add("OBJECTIVE")
    if sim.objectives:
        add("- A beacon is a set of cells; its owner and both teams' stored progress are "
            "always visible to everyone. Each tick, after movement and deaths: if exactly "
            "one team has living units on it, the other team's stored progress first "
            "drains by %d per tick. When that reaches 0 the beacon becomes unowned (if the "
            "other team owned it), and from the next tick the present team gains %d "
            "progress per tick. A team becomes the owner when its own progress reaches "
            "capture_ticks. If both teams are on the beacon nothing changes. If nobody is "
            "on it, %s stored progress decays by %d per tick; this alone never changes "
            "the owner, but an owner whose progress has decayed to 0 loses the beacon on "
            "the first tick an enemy stands on it alone."
            % (b["drain_per_tick"], b["build_per_tick"],
               "every team's" if b["owner_decays"] else "a non-owner's", b["decay_per_tick"]))
    add("- " + WIN_TEXT.get(sim.win.get("type"), "The win condition is stated in the "
                            "objective text."))
    add("- Teams are %s and %s. Both follow exactly these rules." % (teams[0], teams[1]))
    from .match_text import extra_sections
    if sim.match is not None and sim.match.hk is not None:
        from .kit_text import adapt
        L = adapt("\n".join(L)).split("\n")
    L.extend(extra_sections(sim))
    return "\n".join(L)

"""Replay markers and plain-language explanations, derived only from the event log."""
from __future__ import annotations


def _events(frames: list[dict]):
    for frame in frames:
        for ev in frame.get("events", []):
            yield ev


def _t(tick: int) -> str:
    return f"{tick / 10:.1f}s"


def markers(frames: list[dict], seats: list[str] | None = None) -> dict:
    """Ticks to jump to: first sighting, first cast, first elimination, capture."""
    out = {"first_sighting": None, "first_cast": None, "first_death": None, "capture": None}
    seats = set(seats or [])
    any_sighting = None
    for ev in _events(frames):
        kind, tick = ev.get("type"), ev.get("tick")
        if kind == "sighted":
            if any_sighting is None:
                any_sighting = tick
            if out["first_sighting"] is None and (not seats or ev.get("unit") in seats):
                out["first_sighting"] = tick
        elif kind == "cast" and out["first_cast"] is None:
            out["first_cast"] = tick
        elif kind == "death" and out["first_death"] is None:
            out["first_death"] = tick
        elif kind == "objective_owner" and out["capture"] is None and ev.get("owner"):
            out["capture"] = tick
    if out["first_sighting"] is None:
        out["first_sighting"] = any_sighting
    return out


def explain(frames: list[dict], result: dict | None, seats: list[str] | None = None,
            limit: int = 16) -> list[str]:
    """Short, factual account of the decisive events. No tactic labels, no judgement."""
    seats = set(seats or [])
    events = list(_events(frames))
    deaths = {ev["unit"]: ev["tick"] for ev in events if ev.get("type") == "death"}
    lines: list[str] = []
    seen_once: set[tuple] = set()
    for ev in events:
        kind, tick = ev.get("type"), ev.get("tick", 0)
        if kind == "sighted":
            unit = ev.get("unit")
            key = ("sighted", unit, ev.get("team"))
            if (not seats or unit in seats) and key not in seen_once:
                seen_once.add(key)
                by = f" by {ev['by']}" if ev.get("by") else ""
                lines.append(f"{_t(tick)}  {unit} is first seen by {ev.get('team')}{by}.")
        elif kind == "stun":
            dst = ev.get("dst")
            fatal = dst in deaths and 0 <= deaths[dst] - tick <= 40
            if fatal or dst in seats or ev.get("src") in seats:
                tail = " It dies within 4s." if fatal else ""
                lines.append(f"{_t(tick)}  {ev.get('src')} stuns {dst} with {ev.get('ability')} "
                             f"for {ev.get('ticks', 0) / 10:.1f}s.{tail}")
        elif kind in ("root", "silence") and (ev.get("dst") in seats or ev.get("src") in seats):
            lines.append(f"{_t(tick)}  {ev.get('src')} {kind}s {ev.get('dst')} with {ev.get('ability')} "
                         f"for {ev.get('ticks', 0) / 10:.1f}s.")
        elif kind == "parry":
            lines.append(f"{_t(tick)}  {ev.get('unit')} parries {ev.get('src')}'s {ev.get('ability')}.")
        elif kind == "interrupt":
            lines.append(f"{_t(tick)}  {ev.get('unit')}'s {ev.get('ability')} is interrupted.")
        elif kind == "shield" and (ev.get("dst") in deaths or ev.get("dst") in seats or seats):
            key = ("shield", ev.get("dst"), tick // 30)
            if key not in seen_once:
                seen_once.add(key)
                lines.append(f"{_t(tick)}  {ev.get('src')} shields {ev.get('dst')} "
                             f"for {ev.get('amount')}.")
        elif kind == "death":
            killer = f" (last hit: {ev['killer']})" if ev.get("killer") else ""
            lines.append(f"{_t(tick)}  {ev.get('unit')} is eliminated{killer}.")
        elif kind == "objective_owner":
            owner = ev.get("owner") or "nobody"
            lines.append(f"{_t(tick)}  {ev.get('objective')} is now owned by {owner}.")
        elif kind in ("structure_destroyed", "objective_taken", "core_destroyed"):
            lines.append(f"{_t(tick)}  {kind.replace('_', ' ')}: "
                         f"{ev.get('unit') or ev.get('objective')} ({ev.get('team', '')}).")
    if len(lines) > limit:
        lines = lines[: limit - 1] + [f"... {len(lines) - limit + 1} more events"]
    if result:
        winner = result.get("winner") or "draw"
        lines.append(f"{_t(result.get('tick', 0))}  Result: {winner} ({result.get('reason', '')}).")
    return lines


def first_divergence(frames_a: list[dict], frames_b: list[dict]) -> int | None:
    """First tick at which unit positions or hp differ between two timelines."""
    for fa, fb in zip(frames_a, frames_b):
        ua = {u["id"]: (tuple(u["pos"]), u["hp"], u.get("alive", True)) for u in fa.get("units", [])}
        ub = {u["id"]: (tuple(u["pos"]), u["hp"], u.get("alive", True)) for u in fb.get("units", [])}
        if ua != ub:
            return fa.get("tick")
    return None


def _hero(unit_id: str) -> bool:
    return bool(unit_id) and len(unit_id) <= 3 and unit_id[0] in "we" and unit_id[1:].isdigit()


def match_markers(frames: list[dict]) -> dict:
    """Jump points for a lane match: first hero kill, first tower, warden, core."""
    out = {"first_death": None, "first_tower": None, "warden": None, "core": None}
    for ev in _events(frames):
        kind, tick = ev.get("type"), ev.get("tick")
        if kind == "death" and _hero(ev.get("unit", "")) and out["first_death"] is None:
            out["first_death"] = tick
        elif kind == "structure_destroyed" and ev.get("kind") == "tower" and out["first_tower"] is None:
            out["first_tower"] = tick
        elif kind == "objective_taken" and ev.get("objective") == "warden" and out["warden"] is None:
            out["warden"] = tick
        elif kind == "structure_destroyed" and ev.get("kind") == "core" and out["core"] is None:
            out["core"] = tick
    return out


def explain_match(frames: list[dict], result: dict | None) -> list[str]:
    """The turning points of a lane match, read from the event log only."""
    lines, kills = [], {}
    for ev in _events(frames):
        kind, tick = ev.get("type"), ev.get("tick", 0)
        if kind == "structure_destroyed":
            lines.append(f"{_t(tick)}  {ev.get('team')} loses {ev.get('kind')} {ev.get('unit')}.")
        elif kind == "structure_restored":
            lines.append(f"{_t(tick)}  {ev.get('kind')} {ev.get('unit')} of {ev.get('team')} stands again.")
        elif kind == "objective_taken":
            name = " ".join(x for x in (ev.get("convergence_variant"), ev.get("objective")) if x)
            lines.append(f"{_t(tick)}  {ev.get('team')} takes the {name}"
                         + (f" (buff for {_t(ev['buff_ticks'])})" if ev.get("buff_ticks") else "") + ".")
        elif kind == "ascension":
            lines.append(f"{_t(tick)}  {ev.get('team')} achieves Ascension"
                         + (f" {ev['effect'].replace('_', ' ')}" if ev.get("effect") else "")
                         + f" ({' + '.join(ev.get('variants', []))}).")
        elif kind == "death" and _hero(ev.get("unit", "")):
            killer = ev.get("killer")
            side = "west" if ev["unit"][0] == "e" else "east"
            kills[side] = kills.get(side, 0) + 1
            lines.append(f"{_t(tick)}  {ev['unit']} is eliminated"
                         + (f" by {killer}" if killer else "") + f" (hero kills: west {kills.get('west', 0)}, "
                         f"east {kills.get('east', 0)}).")
    if result:
        who = f"{result.get('winner')} wins" if result.get("winner") else "Draw"
        lines.append(f"{_t(result.get('tick', 0))}  Result: {who} ({result.get('reason')}).")
    return lines

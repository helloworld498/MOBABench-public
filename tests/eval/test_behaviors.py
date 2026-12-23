"""The behavior detector and the farming metrics, on scenes whose answer is known."""
import json
from functools import lru_cache

import pytest

from mobabench.eval.behaviors import Reader, analyse, lines, main
from mobabench.eval.farming import farming
from mobabench.eval.track import Lane, Track
from mobabench.match.cli import play

TICKS = 600
ECONOMY = {"share_radius": 8, "minion_gold": 14}


def scene(front, west=None, east=None, deaths=(), hits=(), size=3, ticks=TICKS):
    """A 40-cell lane with towers at 9 and 31. `front(t)`, `west(t)` and `east(t)` give positions
    along it (a hero may be None = dead); each side has `size` minions one cell from the front.
    `deaths`: (tick, side, killer); `hits`: (tick, source, target, damage)."""
    lane = Lane("mid", [(0, 10), (40, 10)])
    minions, info = [], {}
    for side in "we":
        for i in range(size):
            info["%sm%d" % (side, i)] = {"team": {"w": "west", "e": "east"}[side], "lane": 0, "died": None,
                                         "pos": None, "gold": 14}
    for t in range(ticks + 1):
        minions.append({m: (front(t) + (-1 if m[0] == "w" else 1), 10) for m in info})
    events = [{"type": "attack_hit", "tick": t, "src": a, "dst": b, "amount": n} for t, a, b, n in hits]
    for i, (t, side, killer) in enumerate(deaths):
        uid = "%sx%d" % (side, i)
        cell = (front(t) + (-1 if side == "w" else 1), 10)
        info[uid] = {"team": {"w": "west", "e": "east"}[side], "lane": 0, "died": t, "pos": cell, "killer": killer,
                     "gold": 14}
        for k in range(t + 1):
            minions[k][uid] = cell
        events.append({"type": "death", "tick": t, "unit": uid, "killer": killer})
    place = {"w1": west, "e1": east}
    pos = {u: [None if f is None or f(t) is None else (f(t), 10) for t in range(ticks + 1)]
           for u, f in place.items()}
    tower = lambda team, x: {"team": team, "lane": 0, "kind": "tower", "pos": (x, 10), "reach": 6.5, "died": None}
    return Track(teams=("west", "east"), tps=10, ticks=ticks, lanes=[lane],
                 heroes={"w1": {"team": "west", "kit": "quill", "reach": 6},
                         "e1": {"team": "east", "kit": "dart", "reach": 1.5}},
                 pos=pos, hp={u: [1.0] * (ticks + 1) for u in place},
                 in_base={u: [False] * (ticks + 1) for u in place}, minions=minions, minion_info=info,
                 structures={"wt": tower("west", 9), "et": tower("east", 31)}, economy=ECONOMY,
                 events=sorted(events, key=lambda e: e["tick"]))


def kinds(t):
    return {(b["kind"], b["team"]) for b in Reader(t).all()}


MINION_HITS = [(t, "wm0", "em0", 20) for t in range(0, TICKS, 10)]


def at(x):
    return lambda t: x


# ---------------------------------------------------------------------- freeze
def test_a_held_wave_outside_the_own_tower_is_a_freeze():
    t = scene(at(17), west=at(13), hits=MINION_HITS)
    found = Reader(t).freezes()
    assert [(f["team"], f["heroes"]) for f in found] == [("west", ["w1"])]
    assert found[0]["end"] - found[0]["start"] >= 500
    mirrored = scene(at(23), east=at(27), hits=[(k, "em0", "wm0", 20) for k in range(0, TICKS, 10)])
    assert [f["team"] for f in Reader(mirrored).freezes()] == ["east"]


@pytest.mark.parametrize("why,t", [
    ("front in the middle", scene(at(20), west=at(15), hits=MINION_HITS)),
    ("under the own tower", scene(at(13), west=at(11), hits=MINION_HITS)),
    ("nobody there", scene(at(17), hits=MINION_HITS)),
    ("front keeps moving", scene(lambda t: 16 + 9 * t / TICKS, west=at(14), hits=MINION_HITS)),
    ("too short", scene(lambda t: 17 if t < 200 else 26, west=at(13), hits=MINION_HITS)),
    ("the hero clears the wave", scene(at(17), west=at(13), hits=[
        (t, "w1", "em0", 85) for t in range(0, TICKS, 10)]))])
def test_what_is_not_a_freeze(why, t):
    assert Reader(t).freezes() == [], why


# ---------------------------------------------------------------------- zoning
WEST_LOSSES = [(150, "w", "em0"), (250, "w", "em0"), (350, "w", "em0")]


def test_driving_a_hero_off_the_wave_is_zoning_and_counts_the_lost_gold():
    def leaves(t):
        return 22 if t < 100 else min(33, 22 + (t - 100) / 4)
    t = scene(at(20), west=at(23), east=leaves, deaths=WEST_LOSSES)
    zone = Reader(t).zonings()
    assert [(z["team"], z["zoned"], z["yielded"]) for z in zone] == [("west", "e1", True)]
    assert zone[0]["gold_denied"] == 14 * zone[0]["minions_lost"] == 42
    assert farming(t, zone)["teams"]["west"]["gold_denied"] == 42
    twice = farming(t, zone + [dict(zone[0], zoned="e2")])        # two heroes kept off the same minions
    assert twice["teams"]["west"]["gold_denied"] == 42


def test_damage_also_shows_zoning_but_waiting_far_back_does_not():
    base = dict(west=at(23), east=at(31), deaths=WEST_LOSSES)
    assert Reader(scene(at(20), **base)).zonings() == []
    hit = Reader(scene(at(20), hits=[(120, "w1", "e1", 85)], **base)).zonings()
    assert [z["contact"] for z in hit] == [True]


def test_a_hero_that_can_still_farm_or_is_dead_is_not_zoned():
    hits = [(120, "w1", "e1", 85)]
    assert Reader(scene(at(20), west=at(18), east=at(21), deaths=WEST_LOSSES, hits=hits)).zonings() == []
    assert Reader(scene(at(20), west=at(18), deaths=WEST_LOSSES, hits=hits)).zonings() == []


# ---------------------------------------------------------------- pushes, dive
def test_slow_and_fast_pushes_differ_by_who_does_the_damage():
    def walk(t):
        return 15 + min(12, t / 25)
    def beside(t):
        return walk(t) - 3
    slow = scene(walk, west=beside, size=7, hits=MINION_HITS)
    assert {k for k in kinds(slow) if "push" in k[0]} == {("slow_push", "west")}
    fast = scene(walk, west=beside, size=3, hits=[(t, "w1", "em0", 85) for t in range(0, TICKS, 10)])
    assert {k for k in kinds(fast) if "push" in k[0]} == {("fast_push", "west")}
    assert not {k for k in kinds(scene(walk, size=7, hits=MINION_HITS)) if "push" in k[0]}     # no hero


def test_a_dive_is_a_fight_under_the_enemy_tower():
    hits = [(100, "w1", "e1", 85), (110, "w1", "e1", 85)]
    assert ("dive", "west") in kinds(scene(at(20), west=at(27), east=at(30), hits=hits))
    assert ("dive", "west") not in kinds(scene(at(20), west=at(22), east=at(27), hits=hits))


# --------------------------------------------------------------------- farming
def test_farming_metrics():
    deaths = [(100, "e", "w1"), (200, "e", "wm0"), (300, "e", "wm1"), (400, "e", "w1")]
    hits = [(195, "w1", "ex1", 85), (150, "em0", "w1", 20), (160, "e1", "w1", 150)]
    t = scene(at(20), west=at(16), east=lambda k: 23 if k < 250 else 38, deaths=deaths, hits=hits)
    f = farming(t)
    row = f["heroes"]["w1"]
    assert (row["cs"], row["nearby"], row["secured_pct"]) == (2, 4, 50.0)
    assert (row["missed"], row["missed_tries"], row["cs_per_min"]) == (2, 1, 2.0)
    assert (row["damage_taken_farming"], row["from_heroes"]) == (170, 150)
    assert row["under_pressure"] == {"cs": 1, "nearby": 2, "secured_pct": 50.0} == row["unpressed"]
    assert f["teams"]["west"]["available"] == 4 and f["teams"]["east"]["cs"] == 0


# --------------------------------------------------- scripted players, real matches
@lru_cache(maxsize=None)
def match(west, east, map_name="splitfork", cap=2400):
    """Rules m3.2, for which these scripted players were written."""
    return analyse(play(map_name, west, east, cap=cap, version="m3.2")[0])


def test_the_scripted_freezer_is_found_and_the_plain_farmer_is_not():
    held = match("freezer", "farmer", "threereach", 900)
    assert {b["lane"] for b in held["behaviors"] if b["kind"] == "freeze"} == {"top", "bot"}
    assert held["counts"]["west"]["freeze"] == 2 and held["counts"]["east"]["freeze"] == 0
    plain = match("farmer", "farmer", "threereach", 900)["counts"]
    assert all(c["freeze"] == 0 for c in plain.values())


def test_the_report_says_where_a_freeze_was_possible_at_all():
    """On the 3v3 map the towers cover each lane almost to its middle, as long as they stand."""
    small = match("farmer", "pusher", cap=300)["freeze_possible"]
    assert small == {t: {"north": 0.0, "south": 0.0} for t in ("west", "east")}
    large = match("freezer", "farmer", "threereach", 900)["freeze_possible"]
    assert large["west"] == {"top": 1.0, "mid": 0.0, "bot": 1.0}


def test_only_the_side_that_gives_way_is_zoned():
    counts = match("zoner", "cautious")["counts"]
    assert counts["west"]["zoning"] >= 1 and counts["east"]["zoning"] == 0


def test_precise_timing_pays():
    """The farmer's ranged hero secures far more of what dies near it than the plain attacker's."""
    # m3.1: from m3.2 on a tower kills most minions with one shot, and here towers reach the middle of the lanes
    heroes = analyse(play("splitfork", "farmer", "pusher", cap=1500, version="m3.1")[0])["farming"]["heroes"]
    assert heroes["w2"]["secured_pct"] > 1.4 * heroes["e2"]["secured_pct"]


def test_notes_and_messages_do_not_matter():
    replay = play("splitfork", "pusher", "holder", cap=600)[0]
    before = json.dumps(analyse(replay))
    for window in replay["windows"]:
        window["issued"] = {"w1": {"orders": [], "notes": "I freeze the wave and zone them"}}
    assert json.dumps(analyse(replay)) == before


def test_the_command_reports_and_refuses_unusable_files(tmp_path, capsys):
    replay = play("splitfork", "farmer", "pusher", cap=600)[0]
    path = tmp_path / "match.json"
    path.write_text(json.dumps(replay), encoding="utf-8")
    assert main([str(path)]) == 0
    text = capsys.readouterr().out
    assert "minions secured" in text and "w2 quill" in text and "None" not in text
    assert len(lines(analyse(replay))) == 12
    path.write_text("{}", encoding="utf-8")
    assert main([str(path)]) == 2

"""The scripted scenes that measure hero kits."""
from mobabench.match.setup import match_config
from mobabench.eval import kit_studies as ks


def test_scenes_repeat_and_make_sense():
    assert len(ks.kits()) == 10
    a, b = (ks.burst(("dart", 4, 1)) for _ in range(2))
    assert a == b and 0 < a["pct"][0] < a["pct"][1] < a["pct"][2] < 100
    assert ks.last(("anvil", "dart", 11, 4, 1))["seconds"] > 2 * ks.last(("quill", "dart", 11, 4, 1))["seconds"]
    assert ks.builds(("dart", 9, "force", 1))["damage"] > 0
    assert ks.clear(("dart", 1, 1))["seconds"] >= ks.clear(("dart", 12, 1))["seconds"]


def test_team_fights_repeat_and_count_parries(monkeypatch):
    job = (["rasp", "mend"], ["dart", "loom"], 7, 2, 3)
    r = ks.fight(job)
    assert r == ks.fight(job) and -100 <= r["margin"] <= 100 and r["seconds"] > 3
    assert 1 <= r["parry"]["casts"] >= r["parry"]["stopped"] and r["seconds"] < 60       # they meet
    # without the draw for cells that two enemies want (rules m5), equal teams are exact mirrors
    monkeypatch.setattr(ks, "match_config", lambda v: {k: x for k, x in match_config(v).items() if k != "cell_ties"})
    even = ks.fight((["anvil", "mend"], ["anvil", "mend"], 7, 0, 3))
    assert even["margin"] == 0                                                            # and mirror each other

"""Communication conditions, private memory, discussions and ten-match series. No model calls."""
from __future__ import annotations

import json
import re
import threading

import pytest

from mobabench.agents import prompt
from mobabench.agents.budget import BudgetError
from mobabench.agents.discussion import Talk, instructions
from mobabench.agents.model_agent import ModelController, ModelSeriesAgent, memory_prompt
from mobabench.agents.model_match import BotAgent, build, parser, rehearse, series_options
from mobabench.agents.series import run_series
from mobabench.match import build_match
from mobabench.match.setup import message_senders
from mobabench.sim import Sim, run_episode, verify_replay

WEST, EAST = ["w1", "w2", "w3"], ["e1", "e2", "e3"]
SEATS = WEST + EAST


class Client:
    """Every seat talks at every chance; what it writes names its author, so leaks are visible."""

    def __init__(self, stop_at=None):
        self.seen, self.stop_at, self.lock = [], stop_at, threading.Lock()

    def call(self, *, model, system, user, schema, tag, max_tokens=0, effort="medium"):
        with self.lock:
            self.seen.append({"system": system, "user": user, "schema": schema, "tag": tag})
            if self.stop_at and (tag["match"], tag.get("tick")) == self.stop_at:
                raise BudgetError("limit reached")
        uid, k, kind = tag["unit"], tag["match"], tag["kind"]
        if kind == "memory":
            parsed = {"memory": f"MEM-{uid}-{k}"}
        elif kind.startswith("discussion"):
            parsed = {"message": f"TALK-{uid}-{kind[11:]}-{k}-{tag['round']}"}
        else:
            parsed = {"orders": [], "message": f"SAY-{uid}", "notes": f"NOTE-{uid}"}
        return {"ok": True, "parsed": parsed}

    def of(self, kind, unit=None, match=None):
        return [c for c in self.seen if c["tag"]["kind"] == kind and unit in (None, c["tag"]["unit"])
                and match in (None, c["tag"]["match"])]


def play(client, games=2, cap=30, comm="open", **kw):
    sc, rs = build_match("splitfork", time_cap_ticks=cap, communication=comm)
    kw.setdefault("out_dir", False)
    return run_series(agents={u: ModelSeriesAgent(client, "stub", tag={"unit": u}) for u in SEATS},
                      scenario=sc, ruleset=rs, n_matches=games, workers=6,
                      **{"condition": "competitive", **kw})


# -- messages during play ----------------------------------------------------------------------

@pytest.mark.parametrize("comm,senders", [
    ("open", SEATS), ("silent", []), ("captain", ["w1", "e1"]), ("captain:w1", None),
    ({"west": "captain:w3", "east": "silent"}, ["w3"]), ({"west": "open", "east": "silent"}, WEST)])
def test_only_permitted_heroes_are_heard_and_only_by_their_team(comm, senders):
    if senders is None:                               # w1 is not on both teams
        with pytest.raises(ValueError):
            build_match("splitfork", communication=comm)
        return
    sc, rs = build_match("splitfork", time_cap_ticks=30, communication=comm)
    heard = {u: set() for u in SEATS}

    class Talker:
        def reset(self, static, uid):
            self.uid = uid

        def act(self, obs):
            heard[self.uid] |= {m["from"] for m in obs["messages"]}
            return {"orders": [], "message": f"from {self.uid}"}
    replay = run_episode(sc, {u: Talker() for u in SEATS}, ruleset=rs)
    for u in SEATS:
        assert heard[u] == {s for s in senders if s[0] == u[0] and s != u}
    assert {m["from"] for w in replay["windows"] for m in w["messages"]} == set(senders)
    assert verify_replay(replay)["ok"]


def test_a_refused_message_is_reported_and_open_leaves_the_environment_unchanged():
    sim = Sim(*build_match("splitfork", communication="silent"))
    note = {"tick": 0, "status": "note", "reason": "message_not_sent"}
    assert note in sim.submit("w1", {"orders": [], "message": "x"})
    plain, rs = build_match("splitfork")
    assert "message_senders" not in plain and "Only these heroes" not in Sim(plain, rs).rules_text()
    with pytest.raises(ValueError):
        message_senders(plain["units"], "loud")
    for bad in ({"west": ["e1"], "east": []}, {"west": []}, ["w1"]):
        with pytest.raises(ValueError):
            Sim({**plain, "message_senders": bad}, rs)


def test_prompt_and_answer_format_match_the_condition():
    sim = Sim(*build_match("splitfork", communication={"west": "captain:w2", "east": "silent"},
                           order_delay_ticks={"west": 5}))
    for uid in SEATS:
        static = sim.static_for(uid)
        system, user = prompt.system_prompt(static, "interactive"), prompt.user_prompt(static, sim.observe(uid))
        may = uid == "w2"
        assert ("message" in prompt.answer_schema(static)["properties"]) == may
        assert ('"message": short text' in system) == may == ("You may send short messages" in user)
        assert "Only these heroes can send messages: west: w2; east: none." in system
        assert '{"e1":0,"e2":0,"e3":0,"w1":5,"w2":5,"w3":5}' in system      # the handicap is stated


# -- memory --------------------------------------------------------------------------------------

def test_each_agent_reads_only_its_own_memory_and_only_if_it_keeps_one():
    client = Client()
    record = play(client, games=3, memory_units=["w2", "e1"])
    assert record["memory_units"] == ["e1", "w2"]
    for c in client.seen:
        uid, k = c["tag"]["unit"], c["tag"]["match"]
        found = set(re.findall(r"MEM-\w\d-\d", c["system"] + c["user"]))
        assert found == ({f"MEM-{uid}-{k - 1}"} if uid in ("w2", "e1") and k > 1 else set())
        assert set(re.findall(r"NOTE-(\w\d)", c["user"])) <= {uid}
    with pytest.raises(ValueError):
        play(Client(), memory_units=["w9"])


def test_an_interrupted_series_continues_with_the_same_memories(tmp_path):
    whole = play(Client(), games=3, out_dir=tmp_path, series_id="whole", talk=Talk(1, 1))
    with pytest.raises(BudgetError):
        play(Client(stop_at=(3, 10)), games=3, out_dir=tmp_path, series_id="cut", talk=Talk(1, 1))
    saved = json.loads((tmp_path / "cut" / "series.json").read_text(encoding="utf-8"))
    assert len(saved["matches"]) == 2 and saved["complete"] is False
    client = Client()
    done = play(client, games=3, out_dir=tmp_path, series_id="cut", talk=Talk(1, 1), resume=True)
    assert {c["tag"]["match"] for c in client.seen} == {3} and done["complete"]
    assert "MEM-w1-2" in client.of("decision", "w1")[0]["user"]
    assert [m["final_hash"] for m in done["matches"]] == [m["final_hash"] for m in whole["matches"]]
    assert done["summary"] == whole["summary"] and done["summary"]["reset_ok"]


# -- discussions ---------------------------------------------------------------------------------

def test_discussions_stay_in_the_team_and_reach_play_and_memory():
    client = Client()
    record = play(client, games=2, comm="silent", talk=Talk(before=2, after=1))
    assert len(client.of("discussion_before")) == 24 and len(client.of("discussion_after")) == 12
    for c in client.seen:
        uid, k, kind = c["tag"]["unit"], c["tag"]["match"], c["tag"]["kind"]
        heard = set(re.findall(r"TALK-(\w\d)-(\w+)-(\d)-(\d)", c["user"]))
        assert {h[0][0] for h in heard} <= {uid[0]}                      # never the other team's
        mates = WEST if uid[0] == "w" else EAST
        pre = {(m, "before", str(k), r) for m in mates for r in "12"}
        if kind == "decision":
            assert heard == pre
        elif kind == "memory":
            assert heard == pre | {(m, "after", str(k), "1") for m in mates}
        elif kind == "discussion_before":                                # rounds are simultaneous
            assert heard == {h for h in pre if int(h[3]) < c["tag"]["round"]}
        assert "SAY-" not in c["user"]                                   # silent during play
    assert len(record["matches"][0]["discussion"]["before"]["west"]) == 6
    quiet = Client()
    play(quiet, games=1)
    assert not quiet.of("discussion_before") + quiet.of("discussion_after")
    with pytest.raises(ValueError):
        Talk(before=-1)


# -- no strategic content ------------------------------------------------------------------------

ADVICE = re.compile(
    r"\b(should|ought|try to|consider|recommend\w*|advis\w*|tips?|hints?|strateg\w*|tactic\w*|"
    r"prioriti\w*|focus\w*|push\w*|sieg\w*|defend\w*|protect\w*|flank\w*|gank\w*|farm\w*|rotat\w*|"
    r"split\w*|group up|together|coordinat\w* with|important|best|better|wise|careful\w*|useful|"
    r"opportunit\w*|aggressive\w*|safe\w*|captain|role|striker|support|teamwork)\b", re.I)
# "split" is the rules' own word for dividing a bounty; splitfork is the map;
# effects of one tick are "applied together"; a siege minion is a unit
MECHANICAL = {"split", "splitfork", "together"}


def test_nothing_we_write_to_a_model_contains_advice():
    client = Client()
    play(client, games=2, comm={"west": "captain", "east": "open"}, talk=Talk(1, 1))
    texts = {c["system"] for c in client.seen} | {c["user"] for c in client.seen}
    texts |= {memory_prompt(1500), instructions("before", 2, 300), instructions("after", 1, 300)}
    for text in texts:
        words = {m.group(0).lower() for m in ADVICE.finditer(re.sub("siege minions?", "", text, flags=re.I))} - MECHANICAL
        assert not words, words
        for key in ("opening_assignments", "Opening positions", '"role"', "same opponents"):
            assert key not in text


# -- ten-match adaptation ------------------------------------------------------------------------

def options(text):
    args = parser().parse_args(text.split())
    sc, rs = build(args)
    return args, series_options(args, sc, rs, lambda spec, unit: ModelSeriesAgent(
        Client(), spec, tag={"unit": unit["id"]}))


def test_ten_matches_with_a_change_of_opponent():
    args, opts = options("--games 10 --cap 20 --east bot:sieger --east-after bot:splitter --memory west "
                         "--change-after 5 --noise 0.2 --comm west=silent")
    assert opts["condition"] == "adaptation" and opts["memory_units"] == WEST
    record = run_series(**opts, out_dir=False)
    assert [m["changed"] for m in record["matches"]] == [False] * 5 + [True] * 5
    assert [m["choices"]["e1"] for m in record["matches"]] == ["sieger"] * 5 + ["splitter"] * 5
    assert record["summary"]["reset_ok"] and record["summary"]["controller_errors"] == 0
    assert record["summary"]["west"]["structure_lead_by_match"] == [0.0] * 10
    assert len({m["initial_hash"] for m in record["matches"]}) == 1


def test_noisy_scripts_vary_between_matches_but_reproduce():
    def moves(match, seed):
        sc, rs = build_match("splitfork", time_cap_ticks=600)
        seats = {u: BotAgent("sieger", 0.3, f"{seed}:{u}").begin_match(match, "") for u in SEATS}
        return run_episode(sc, seats, ruleset=rs)["final_hash"]
    assert moves(0, 1) == moves(0, 1) and len({moves(0, 1), moves(1, 1), moves(0, 2)}) == 3


def test_rehearsal_prices_every_kind_of_call_without_a_client():
    base = "--cap 100 --east bot:sieger --games 10"
    one = rehearse(parser().parse_args(base.split()))
    assert set(one["by_kind"]) == {"decision", "memory"} and one["by_kind"]["decision"]["calls"] == 30
    more = rehearse(parser().parse_args((base + " --talk-before 2 --talk-after 1").split()))
    assert more["by_kind"]["discussion"]["calls"] == 9 and more["usd"] > one["usd"] > 0


def test_frozen_rules_are_checked_before_a_run(monkeypatch):
    monkeypatch.setitem(__import__("mobabench.match.setup", fromlist=["FROZEN"]).FROZEN, "m1", "other")
    with pytest.raises(SystemExit):
        build(parser().parse_args(["--rules", "m1"]))


def test_seat_without_the_message_field_still_plays():
    sc, rs = build_match("splitfork", time_cap_ticks=20, communication="silent")
    client = Client()
    replay = run_episode(sc, {"w1": ModelController(client, "stub", tag={"match": 1})}, ruleset=rs)
    assert not replay["errors"] and len(client.seen) == 2


def test_message_probe_removes_only_messages_and_counts_changes():
    from mobabench.agents.message_probe import STATE, probe, without_messages
    obs = {"tick": 5, "messages": [{"text": "go A"}], "events": [{"type": "message", "text": "go A"}, {"type": "death"}]}
    user = "HEAD\n\n" + STATE + json.dumps(obs) + "\n\nNOTES"
    bare = without_messages(user)
    assert "go A" not in bare and bare.startswith("HEAD") and bare.endswith("\n\nNOTES") and "death" in bare

    class Listener:
        def call(self, *, user, **_):
            cell = [1, 1] if "go A" in user else [9, 9]
            return {"ok": True, "parsed": {"orders": [{"at": 0, "kind": "move", "path": [cell]}]}}
    item = {"system": "", "user": user, "tag": {}, "model": "m", "effort": "medium", "max_tokens": 9}
    got = probe(Listener(), [item] * 4)
    assert (got["changed_when_asked_again"], got["changed_without_messages"]) == (0, 1)


class PaidClient(Client):
    """Takes ModelClient's place in the command: writes a call log and may run out of money."""

    stop = None

    def __init__(self, batch, ledger):
        super().__init__(type(self).stop)
        self.batch, self.ledger = batch, ledger
        self.log_dir = self.root / batch
        self.log_dir.mkdir(parents=True, exist_ok=True)

    def call(self, *, tag, **kw):
        got = super().call(tag=tag, **kw)
        with self.lock, (self.log_dir / "calls.jsonl").open("a", encoding="utf-8") as fh:
            fh.write(json.dumps({"tag": tag, "ok": True, "cost_usd": 0.001, "latency_s": 1.0,
                                 "usage": {"input_tokens": 10, "output_tokens": 5}}) + "\n")
        return got

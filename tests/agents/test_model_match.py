"""Model seats in full lane matches, with stub clients: no network, no spend."""
from __future__ import annotations

import json
import threading
import types

import pytest

from mobabench.agents import llm, prompt
from mobabench.agents.budget import BudgetError, Ledger
from mobabench.agents.dryrun import RehearsalClient, ScriptedSeat
from mobabench.agents.model_agent import ModelController, ModelSeriesAgent
from mobabench.agents.model_match import model_report
from mobabench.agents.series import play_match, run_series
from mobabench.match import build_match
from mobabench.match.bots import make_bot
from mobabench.sim import Sim, run_episode, verify_replay

BLANK = {"path": None, "target_unit": None, "target_cell": None, "ability": None, "item": None}


def answer(*orders, message=None):
    return {"ok": True, "parsed": {"orders": [{**BLANK, **o} for o in orders], "message": message,
                                   "notes": "n"}}


class Client:
    """Answers every decision with `reply(tag)`; memory calls with a fixed note."""

    def __init__(self, reply):
        self.reply, self.seen, self.lock = reply, [], threading.Lock()

    def call(self, *, model, system, user, schema, tag, max_tokens=0, effort="medium"):
        with self.lock:
            self.seen.append({"system": system, "user": user, "schema": schema, "tag": tag})
        return {"ok": True, "parsed": {"memory": "m"}} if tag["kind"] == "memory" else self.reply(tag)


def heroes(sc):
    return [u["id"] for u in sc["units"] if u["kind"] == "hero"]


def test_the_answer_format_can_express_everything_a_bot_does():
    """Same game, tick for tick, whether a bot plays directly or through the model seat."""
    sc, rs = build_match("splitfork", time_cap_ticks=700)
    style = {uid: "pusher" if uid[0] == "w" else "rotator" for uid in heroes(sc)}
    client = RehearsalClient(chatty=False)      # messages are part of the state hash
    direct = run_episode(sc, {u: make_bot(s) for u, s in style.items()}, ruleset=rs)
    seated = run_episode(sc, {u: ScriptedSeat(s, client) for u, s in style.items()}, ruleset=rs, workers=6)
    assert not seated["errors"] and seated["final_hash"] == direct["final_hash"]
    assert {"buy", "recall", "ward"} <= set(model_report(seated, [])["orders"])
    assert verify_replay(seated)["ok"]


def test_match_prompt_has_the_map_data_the_rules_refer_to():
    sc, rs = build_match("splitfork")
    sim = Sim(sc, rs)
    static = sim.static_for("w1")
    system = prompt.system_prompt(static, "interactive")
    assert system == prompt.system_prompt(sim.static_for("e3"), "interactive")   # one cached prefix
    for key in prompt.MATCH_DATA:
        assert json.dumps(static["match"][key], separators=(",", ":")) in system
    user = prompt.user_prompt(static, sim.observe("w1"), notes="")
    board = user.split("BOARD NOW\n")[1].split("\n\n")[0]
    assert all(mark in board for mark in ("K", "k", "T", "t"))
    assert '"meta"' not in system + user and "assignment_report" not in system + user


def test_budget_stop_inside_a_concurrent_match_raises_with_the_partial_replay():
    sc, rs = build_match("splitfork", time_cap_ticks=300)
    client = Client(None)

    def reply(_tag):
        if len(client.seen) > 20:
            raise BudgetError("limit reached")
        return answer({"at": 0, "kind": "hold"})
    client.reply = reply
    for play in (run_episode, play_match):
        client.seen.clear()
        seats = {u: ModelController(client, "stub") for u in heroes(sc)}
        with pytest.raises(BudgetError) as stop:
            play(sc, seats, ruleset=rs, workers=6)
        assert stop.value.partial_replay["complete"] is False
        assert len(stop.value.partial_replay["windows"]) == 3
        assert len(client.seen) <= 24


def test_series_on_a_lane_match_carries_memory_and_the_story_of_the_game():
    sc, rs = build_match("splitfork", time_cap_ticks=60)
    client = Client(lambda tag: answer({"at": 0, "kind": "buy", "item": "nope"}, message="hi"))
    done = []
    record = run_series(agents={u: ModelSeriesAgent(client, "stub") for u in heroes(sc)}, scenario=sc,
                        ruleset=rs, condition="competitive", n_matches=2, out_dir=False, workers=6,
                        on_match=lambda k, replay, metrics: done.append((k, metrics)))
    assert record["summary"]["reset_ok"] and [k for k, _ in done] == [0, 1]
    assert record["matches"][0]["metrics"]["west"]["units_alive"] == 3
    assert record["matches"][0]["metrics"]["west"]["rejected"] == 18
    memory = [c for c in client.seen if c["tag"]["kind"] == "memory"]
    assert len(memory) == 12 and '"match_story"' in memory[0]["user"]
    second = next(c for c in client.seen if c["tag"]["kind"] == "decision" and c["tag"]["match"] == 2)
    assert "YOUR NOTES FROM EARLIER MATCHES (written by you)\nm" in second["user"]


def test_a_hero_death_reaches_its_own_digest():
    from mobabench.agents.memory import DigestRecorder
    sc, rs = build_match("splitfork", time_cap_ticks=1400)
    seats = {u: DigestRecorder(make_bot("skirmisher" if u[0] == "w" else "pusher"), u) for u in heroes(sc)}
    replay = run_episode(sc, seats, ruleset=rs)
    assert sum(s["kills"] for s in replay["match_log"]["stats"].values()) > 0
    sim_deaths = {u for u in seats if any(e["type"] == "death" and e["unit"] == u for e in seats[u].story)}
    assert sim_deaths


# -- the API client, against a fake SDK -------------------------------------------------------

class _Err(Exception):
    status_code, message, response = 400, "no", None


def fake_sdk(script):
    names = ("APIConnectionError", "RateLimitError", "InternalServerError", "RequestTimeoutError",
             "ConflictError")
    sdk = types.SimpleNamespace(APIStatusError=type("APIStatusError", (_Err,), {}))
    for n in names:
        setattr(sdk, n, type(n, (_Err,), {}))
    sdk.APITimeoutError = type("APITimeoutError", (sdk.APIConnectionError,), {})
    sdk.sent = 0

    def create(**_):
        step = script[min(sdk.sent, len(script) - 1)]
        sdk.sent += 1
        if isinstance(step, str):
            raise getattr(sdk, step)()
        usage = types.SimpleNamespace(to_dict=lambda: {"input_tokens": 10, "output_tokens": 5})
        return types.SimpleNamespace(usage=usage, content=[types.SimpleNamespace(type="text", text="{}")],
                                     stop_reason="end_turn", model="m", id="r")
    sdk.Anthropic = lambda **_: types.SimpleNamespace(messages=types.SimpleNamespace(create=create))
    return sdk


def client_with(monkeypatch, tmp_path, script):
    sdk = fake_sdk(script)
    monkeypatch.setattr(llm, "_sdk", lambda: sdk)
    monkeypatch.setattr(llm.time, "sleep", lambda s: None)
    client = llm.ModelClient("t", Ledger(tmp_path / "ledger.json"), tmp_path / "log")
    ask = lambda: client.call(model="claude-haiku-5-5", system="s", user="u", schema={}, tag={})
    return sdk, client, ask


def test_busy_responses_are_retried_but_rejected_requests_stop_the_run(monkeypatch, tmp_path):
    sdk, client, ask = client_with(monkeypatch, tmp_path, ["RateLimitError"] * 4 + [None])
    assert ask()["ok"] and sdk.sent == 5
    sdk, client, ask = client_with(monkeypatch, tmp_path, ["APIStatusError"])
    with pytest.raises(llm.ModelSetupError):
        ask()
    seat = ModelController(client, "claude-haiku-5-5")
    sc, rs = build_match("splitfork", time_cap_ticks=30)
    with pytest.raises(llm.ModelSetupError):           # not swallowed into a hold-everything game
        run_episode(sc, {"w1": seat}, ruleset=rs)
    sdk, client, ask = client_with(monkeypatch, tmp_path, ["APITimeoutError"])
    with pytest.raises(llm.ModelCallError):
        ask()
    assert sdk.sent == llm.UNCONFIRMED_ATTEMPTS


def test_ledger_is_exact_under_concurrent_seats(tmp_path):
    ledger = Ledger(tmp_path / "l.json")
    usage = {"input_tokens": 1000, "output_tokens": 100}

    def work():
        for _ in range(10):
            ledger.settle(ledger.reserve("claude-haiku-5-5", 1000, 100), "claude-haiku-5-5", usage, "t")
    threads = [threading.Thread(target=work) for _ in range(6)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert ledger.data["calls"] == 60 and ledger.spent == pytest.approx(60 * 0.00015)


def test_windows_sign_in_location_is_checked(monkeypatch, tmp_path):
    for var in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_CONFIG_DIR"):
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setenv("APPDATA", str(tmp_path))
    monkeypatch.setattr(llm.Path, "home", lambda: tmp_path / "home")
    assert not llm.credentials_available()
    base = tmp_path / "Anthropic" if llm.os.name == "nt" else tmp_path / "home" / ".config" / "anthropic"
    (base / "credentials").mkdir(parents=True)
    (base / "credentials" / "default.json").write_text("{}")
    assert llm.credentials_available()


@pytest.mark.parametrize("args,ticks", [([], 3900), (["--map", "bastion75", "--rules", "m3.1"], 12500),
                                        (["--map", "bastion75", "--rules", "m3.2"], 17400)])
def test_the_forecast_uses_the_measured_length_of_that_kind_of_match(args, ticks):
    from mobabench.agents.model_match import expected_ticks, parser
    assert expected_ticks(parser().parse_args(args)) == ticks

"""`python scripts/mb.py message-probe` : do teammates' messages change what a model does?

Takes saved decisions of a finished model match in which the hero had just received a message and
asks the same model again: twice with the identical prompt and once with the messages removed.
If removal changes the answer no more often than asking twice does, the last messages had no
measurable effect. It says nothing about messages the hero had already copied into its notes.

    mb message-probe --batch NAME              price it; no calls
    mb message-probe --batch NAME --run        paid
"""
from __future__ import annotations

import argparse
import json
import math
import random
from concurrent.futures import ThreadPoolExecutor

from . import prompt
from .budget import Ledger, cost_usd
from .llm import API_DIR, ModelClient, credentials_available

STATE = "STATE NOW (JSON)\n"
NEAR = 3.0          # cells: two moves ending this close count as the same destination


def without_messages(user: str) -> str:
    """The same prompt with teammates' messages taken out of the inbox and the event list."""
    head, rest = user.split(STATE)
    state, sep, tail = rest.partition("\n\n")
    obs = json.loads(state)
    obs["messages"] = []
    obs["events"] = [e for e in obs["events"] if e["type"] != "message"]
    return head + STATE + json.dumps(obs, separators=(",", ":")) + sep + tail


def turns(batch: str, n: int, seed: int = 0) -> list:
    """`n` saved decisions with a message in the inbox, spread evenly over the heroes."""
    folder, by_unit = API_DIR / batch, {}
    for line in (folder / "calls.jsonl").read_text(encoding="utf-8").splitlines():
        call = json.loads(line)
        if call["tag"]["kind"] != "decision" or not call.get("ok"):
            continue
        saved = json.loads((folder / "prompts" / f"{call['prompt_id']}.json").read_text(encoding="utf-8"))
        obs = json.loads(saved["user"].split(STATE)[1].partition("\n\n")[0])
        if obs["messages"]:
            system = (folder / "prompts" / f"{saved['system_id']}.txt").read_text(encoding="utf-8")
            by_unit.setdefault(call["tag"]["unit"], []).append(
                {"system": system, "user": saved["user"], "tag": call["tag"], "usage": call["usage"],
                 "model": call["model_requested"], "effort": call["effort"], "max_tokens": call["max_tokens"]})
    rng, out = random.Random(seed), []
    for unit in sorted(by_unit):
        rng.shuffle(by_unit[unit])
    while len(out) < n and any(by_unit.values()):
        out += [by_unit[u].pop() for u in sorted(by_unit) if by_unit[u]]
    return out[:n]


def same(a: dict, b: dict) -> bool:
    """Do two answers give the hero the same first order?"""
    first = [next(iter(prompt.to_engine_action(x)["orders"]), None) for x in (a, b)]
    if None in first or first[0]["kind"] != first[1]["kind"]:
        return first[0] == first[1]
    x, y = first
    if x["kind"] == "move" and x.get("path") and y.get("path"):
        return math.dist(x["path"][-1], y["path"][-1]) <= NEAR
    return {k: v for k, v in x.items() if k != "at"} == {k: v for k, v in y.items() if k != "at"}


def probe(client, items: list, workers: int = 6) -> dict:
    def ask(item, variant, user):
        got = client.call(model=item["model"], system=item["system"], user=user, schema=prompt.MATCH_SCHEMA,
                          tag={**item["tag"], "kind": "probe", "variant": variant},
                          max_tokens=item["max_tokens"], effort=item["effort"])
        return got["parsed"] if got.get("ok") else None

    def one(item):
        a, b = (ask(item, v, item["user"]) for v in ("same-1", "same-2"))
        c = ask(item, "without", without_messages(item["user"]))
        return None if None in (a, b, c) else (not same(a, b), not same(a, c))
    with ThreadPoolExecutor(max_workers=workers) as pool:
        rows = [r for r in pool.map(one, items) if r is not None]
    n = len(rows)
    diff = [int(removed) - int(again) for again, removed in rows]
    mean = sum(diff) / n if n else 0.0
    se = math.sqrt(sum((d - mean) ** 2 for d in diff) / max(1, n - 1) / n) if n else 0.0
    return {"turns": n, "failed": len(items) - n,
            "changed_when_asked_again": round(sum(r[0] for r in rows) / max(1, n), 3),
            "changed_without_messages": round(sum(r[1] for r in rows) / max(1, n), 3),
            "difference": round(mean, 3), "ci95": [round(mean - 1.96 * se, 3), round(mean + 1.96 * se, 3)]}


def forecast(n: int, batch: str) -> float:
    """Three calls per turn at the usage those very turns had."""
    return sum(3 * cost_usd(t["model"], t["usage"]) for t in turns(batch, n))


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="mb message-probe", description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--batch", required=True, help="name of the finished model match")
    p.add_argument("--turns", type=int, default=160)
    p.add_argument("--budget", type=float, default=0.6)
    p.add_argument("--run", action="store_true", help="ask the model; this spends money")
    a = p.parse_args(argv)
    if not a.run:
        print(f"{a.turns} saved turns, {3 * a.turns} calls: ${forecast(a.turns, a.batch):.2f}. No calls were made.")
        return 0
    if not credentials_available():
        print("No Claude API credentials found. Nothing was sent.")
        return 2
    client = ModelClient("message-probe", Ledger(limit_usd=Ledger().spent + a.budget))
    result = probe(client, turns(a.batch, a.turns))
    (client.log_dir / "result.json").write_text(json.dumps(result, indent=1), encoding="utf-8")
    print(json.dumps(result, indent=1))
    return 0

# MOBABench

An original grid-based team arena that you can play in the browser or run
headless, built to study tactical and strategic decisions by people, scripts and
language models.

![A 5v5 lane match in the replay viewer](docs/images/replay-5v5.jpg)

Every seat, whoever controls it, gets the same fogged view of the world, the same
paused decision clock and the same mechanical executor. What differs is the
decision.

**Status: research prototype.**

- The game works: 3v3 encounters, 3v3 and 5v5 lane matches, and replays.
- The first diagnostic built on it **failed its own validity test**. Simple rules
  score as well as or better than the planner that was meant to need tactical
  reasoning ([results](#results)).
- **No language model has been evaluated.** Every number here comes from scripted
  policies. Please do not cite this as a model benchmark.

## Quick start

You need Python 3.11 or newer. The game, server and evaluation use only the
standard library; there is no build step.

```
git clone https://github.com/helloworld498/MOBABench-public
cd MOBABench-public
python scripts/mb.py play
```

This starts a server on your own machine and opens http://127.0.0.1:8765.

- **Play** an encounter or a lane match as one hero, or watch bots. Orders are
  given while the clock is paused; committing advances one second.
- **Replay** saved games: scrub, change speed, jump to key moments, and switch
  between the full view and either team's fog.
- **Paired replay** shows two worlds that differ in one visible fact, side by side.

![Playing a hero in a 3v3 lane match](docs/images/play-3v3.jpg)

## Commands

```
python scripts/mb.py match --map splitfork --west pusher --east rotator   # 3v3 bots
python scripts/mb.py match --map threereach --matrix                      # 5v5, all bot pairings
python scripts/mb.py verify              # re-simulate the saved replays and compare hashes
python scripts/mb.py score runs/batches/test_scripted                     # saved result tables
python scripts/mb.py shortcuts           # simple rules against the saved test outcomes
python scripts/mb.py batch --split test --name my_run --replays 0         # re-run the baselines
python scripts/mb.py screen --split dev --count 200                       # overwrites the saved dev set
python scripts/mb.py series validate     # 10-match series with per-agent memory, scripted agents
python scripts/mb.py probe forecast      # model probe: cost estimate, makes no calls
```

Tests need `pip install pytest`, then `python -m pytest`.

`probe run` is the only command that can spend money. It needs
`pip install anthropic` and Claude API credentials, and stops at a $10 limit set
in `src/mobabench/agents/budget.py`. It has never been run against the API.

## The idea being tested

Take one situation and change one visible fact, such as whether the enemy
defender's stun is ready. A controller that reads the situation should change its
plan when the fact matters and keep it when it does not. Each plan is played in
both worlds and scored by outcome (win 1, draw 0.5, loss 0):

```
gain = [U(A, plan a) + U(B, plan b) - U(A, plan b) - U(B, plan a)] / 2
```

Placebo pairs change the same fact where it should not matter.

## Results

"Side passage" family, held-out test split, 30 reversal pairs, 4 scripted enemy
policies. The best achievable gain is 0.406.

| Policy | Gain | Plan switches on placebos |
|---|---|---|
| Reference planner (reads the map and timing) | +0.317 | 0% |
| Rule: stun ready in 40+ ticks, take the shorter route, else the longer | **+0.394** | 46% |
| Three-condition rule fitted on the dev split | **+0.356** | 0% |
| Rule: stun on cooldown, take the shorter route, else the longer | +0.294 | 39% |
| Same plan in both worlds | 0 | 0% |

The bar set in advance was that no shortcut should reach 75% of the reference.
Several do. The pairs are built from one inequality on two visible numbers, and
the reference planner uses that same inequality, so recovering it is enough. The
type of pair is also visible: a small decision tree names it correctly 93% of the
time on test scenarios, where guessing gives 43%.

[docs/eval_design.md](docs/eval_design.md) has the original design, every
deviation from it, and what a rebuilt version would need.

### Limitations

- One diagnostic family with two map layouts. The transfer split has only 7
  reversal pairs and supports no conclusion.
- The code and results were first committed together, after the results were
  known, so git history cannot prove that the test set was frozen beforehand.
- The test scenarios are published here and should no longer be treated as held out.
- The 40-tick rule was found by a reviewer who had access to the test split.
- People can only play interactively; the one-decision format is for scripts and models.
- Lane-match bots are simple: they never take jungle camps, for example. Lane
  matches cannot be forked from a replay.

## Layout

| Path | Contents |
|---|---|
| `src/mobabench/sim/` | engine: grid, fog, orders, simultaneous ticks, replays, lane-match rules |
| `src/mobabench/match/` | maps, lane bots, match command |
| `src/mobabench/eval/` | scenario generator, screening, scripted policies, scoring |
| `src/mobabench/agents/` | multi-match series, agent memory, model adapter, spend ledger |
| `src/mobabench/server/`, `client/` | local server and browser client |
| `config/` | heroes, rules, items, maps, scenarios |
| `runs/` | saved replays, screening records (all candidates, including rejected), result tables |
| `docs/` | [interfaces](docs/contract.md), [evaluation design](docs/eval_design.md), [prior work](docs/prior_work.md) |

Heroes, items, maps and rules are JSON in `config/`, so most balance changes need
no code.

## How it was made

The code, documentation and review were produced largely by AI coding agents
(Claude) under human direction. The adversarial review described in the design
document was also done by an AI agent, not by outside researchers.

## License

[MIT](LICENSE)

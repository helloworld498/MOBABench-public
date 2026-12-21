# Prior work and overlap

A literature map compiled on 2026-12-20 with AI assistance, mostly from abstracts.
Every arXiv id was checked against arXiv's listing on 2026-12-21; the summaries
were not checked by the papers' authors, and no result was reproduced.
Corrections are welcome.

Status column: "V" = the abstract page, paper or official page was opened;
"V*" = opened, but the detail cited comes from a search snippet or was not
re-read; "U" = not opened. "No close match found" means the listed searches found
none, not that none exists.

## 1. Closest works

| # | Work | Year | URL | Status | What it actually covers |
|---|---|---|---|---|---|
| 1 | OpenAI Five, "Dota 2 with Large Scale Deep RL" | 2019 | arxiv.org/abs/1912.06680 | V* | Self-play RL beats Dota 2 world champions (restricted hero pool). Paper body discusses an enforced reaction time (~167-267 ms); that detail seen only in a snippet. |
| 2 | Wu et al., "Hierarchical Macro Strategy Model for MOBA Game AI" | 2018 | arxiv.org/abs/1812.07887 | V | Learned macro layer guiding micro in 5v5 Honor of Kings; each agent decides independently with imitated cross-agent communication; 48% vs top-1% human teams. |
| 3 | Ye et al., "Mastering Complex Control in MOBA Games" | 2019 | arxiv.org/abs/1912.09729 | V | 1v1 Honor of Kings RL agent beats professionals. |
| 4 | Ye et al., "Towards Playing Full MOBA Games with Deep RL" | 2020 | arxiv.org/abs/2011.12692 | V | Full 5v5 with a large hero pool; curriculum self-play, MCTS drafting; beats top esports players. |
| 5 | Honor of Kings Arena / Hokoff / Mini Honor of Kings | 2022-24 | arxiv.org/abs/2209.08483, /2408.10556, /2406.03978 | V | Open 1v1 RL environment; offline-RL datasets; lightweight editable MARL map. None is LLM-facing. |
| 6 | "Think in Games" (TiG) | 2025 | arxiv.org/abs/2508.21365 | V | LLM trained to pick macro actions ("Push Top Lane", "Secure Dragon") in Honor of Kings from JSON state. Scored by match with human-labelled actions from replays, not by playing matches. |
| 7 | WiA-LLM, "What-If Analysis of LLMs" | 2025 | arxiv.org/abs/2509.04791 | V | LLM trained to forecast state changes for candidate actions in Honor of Kings (74.2% accuracy). Training method, not a counterfactual-pair benchmark. |
| 8 | LOLPlay | 2026 | arxiv.org/abs/2611.03685 | V | Benchmark in the native League of Legends client: screenshots in, mouse/keyboard out, 36 tasks, 82 subgoal checks, live clock. Best task success 25%. No paired design; no mechanics/decision split. |
| 9 | SMAC-Talk | 2026 | arxiv.org/abs/2606.04202 | V | One LLM per unit, 5v5 and 10v10 StarCraft micro, ally broadcast messages delivered next step, deceptive-teammate setting, vs built-in AI. No cross-episode memory. |
| 10 | TextStarCraft II; LLM-PySC2; SwarmBrain | 2023-24 | arxiv.org/abs/2312.11865, /2411.05348, /2401.17749 | V | Text StarCraft II macro play by LLMs; full pysc2 action space with multi-agent micro tasks; LLM macro planner plus state-machine micro to hide latency. |
| 11 | PLAP (MicroRTS) | 2025 | arxiv.org/abs/2509.13127 | V | LLM plans over parameterised skills; a skill executor turns them into actions; 8 LLMs ranked. |
| 12 | "Timed Risk Play" (Ekne) | 2026 | arxiv.org/abs/2605.22238 | V | Holds execution fixed on one cheap scaffold and varies only the planner model; the provider gap largely disappears (p ~ 0.82). |
| 13 | VideoGameBench (+ Lite) | 2025 | arxiv.org/abs/2505.18134 | V | VLMs on 1990s games in real time; Lite variant pauses the game during inference. |
| 14 | RealtimeBench, "The World Won't Wait" | 2026 | arxiv.org/abs/2610.20665 | V | Same seeds/tasks under matched paused, live and 1.5x/2x clocks; six single-agent arcade games; model ranking flips between paused and live. |
| 15 | STAR benchmark | 2026 | arxiv.org/abs/2603.09337 | V | 1v1 zero-sum game in turn-based and real-time modes; reports a "strategy-execution gap". |
| 16 | "Win Fast or Lose Slow" | 2025 | arxiv.org/abs/2505.19481 | V | Latency-sensitive Street Fighter and trading benchmarks; speed/quality trade-off. |
| 17 | Jaderberg et al., Quake III CTF (FTW) | 2018/19 | arxiv.org/abs/1807.01281; deepmind.google blog | V | Agents retrained with a 267 ms observation lag still beat humans (strong humans win 21%); accuracy and reaction time were also artificially reduced. |
| 18 | AlphaStar | 2019 | deepmind.google blog | V | Camera interface and action cap (22 agent actions per 5 s). |
| 19 | CheckList; Contrast Sets | 2020 | arxiv.org/abs/2005.04118, /2004.02709 | V* | Behavioural tests with invariance and directional-expectation types (definitions are in the paper body); minimal edits that flip the gold label. |
| 20 | Wu et al., "Reasoning or Reciting?" | 2023 | arxiv.org/abs/2307.02477 | V | Counterfactual variants of 11 familiar tasks; performance drops. |
| 21 | Georgousis et al., "Evaluating Counterfactual Strategic Reasoning in LLMs" | 2026 | arxiv.org/abs/2603.19167 | V | Prisoner's Dilemma and Rock-Paper-Scissors with payoff and label counterfactuals; default vs counterfactual comparison. |
| 22 | Li et al., "Reading Right, Acting Wrong" | 2026 | arxiv.org/abs/2610.18579 | V | Matched triples: original state, a relevant edit (gold action changes), an irrelevant edit (it does not). Reports share of relevant edits that change the decision and share of irrelevant edits that keep it. ALFWorld and customer-service policy states; single-agent, gold-label scored. |
| 23 | Kingston et al., "Instrumenting Failure" | 2026 | arxiv.org/abs/2611.20644 | V | Per-node scoring in five imperfect-information games vs a CFR+ reference, including a "constant-action share" (action never varies with hidden state). |
| 24 | Hu et al., chess geometric stability | 2025 | arxiv.org/abs/2512.15033 | V | Metamorphic (rotation, mirror, colour-swap) pairs; checks evaluation consistency. Invariance only. |
| 25 | Reflexion; ExpeL; CLIN; Voyager | 2023 | arxiv.org/abs/2303.11366, /2308.10144, /2310.10134, /2305.16291 | V | Self-written reflections, distilled insights, causal memory revised after each trial, and a code skill library, all persisting across trials with frozen weights. |
| 26 | Agent-Pro | 2024 | arxiv.org/abs/2402.17574 | V | Policy-level reflection across Blackjack and Texas Hold'em games. |
| 27 | "Readable Minds" (LLM poker) | 2026 | arxiv.org/abs/2604.04157 | V | Three agents, 100 consecutive hands, 2x2 memory x domain knowledge; agents write their own notes file between hands; opponent models appear only with memory. All agents at a table share the condition; no strategy-shift test; performance difference not significant. |
| 28 | MemoPilot; MEMO | 2026 | arxiv.org/abs/2606.08656, /2603.09022 | V | Trained memory copilot for a frozen player across repeated RPS / Hold'em; persistent insight bank from self-play injected in later play. |
| 29 | TradeWar / TACTIC | 2026 | arxiv.org/abs/2610.42004 | V | 20 sequential negotiation episodes; persistent experience and opponent profiles; ablation without cross-episode updates; mid-run shocks. |
| 30 | Wang et al., in-context continual learning under non-stationarity | 2026 | arxiv.org/abs/2612.16519 | V | 20 LLMs; bandit and repeated RPS with hidden shifts and a reactive opponent; post-shift regret; stale context causes negative transfer. |
| 31 | Lux AI Season 3 (NeurIPS 2024, Kaggle) | 2024 | github.com/Lux-AI-Challenge/Lux-Design-S3 | V* | Best-of-5 series on one randomised map and parameter set, framed as meta-learning across matches. Whether agent state persists between matches was not stated on the page opened. |
| 32 | Kaggle Game Arena technical report | 2026 | arxiv.org/abs/2609.31473 | V | Chess, poker, Werewolf. Text harness, retry rules, Bradley-Terry Elo with bootstrap CIs, 40 chess games per pair, seat-swapped duplicate poker deals, per-turn cost. No real-time or spatial team game; no memory across games. |
| 33 | TextArena; MINDGAMES | 2025-26 | arxiv.org/abs/2504.11442, /2605.29512 | V | 57+ text games with TrueSkill and human online play; NeurIPS 2025 competition arena (944 agents). |
| 34 | BALROG; SmartPlay; GameBench; GTBench; lmgame-Bench; Orak; DSGBench; Cradle; BattleAgentBench; Age of LLM; OmniGameArena | 2023-26 | arxiv.org/abs/2411.13543, /2310.01557, /2406.06613, /2402.12348, /2505.15146, /2506.03610, /2503.06047, /2403.03186, /2408.15971, /2606.24391, /2606.09826 | V | General LLM/VLM game suites and arenas (existing or new games, mostly single-agent or 1v1; OmniGameArena adds a reflection-over-rounds curve). |
| 35 | ARC-AGI-3 | 2026 | arxiv.org/abs/2603.24621 | U | Original interactive games with human baselines and action-efficiency scoring (search summary only). |
| 36 | Kaggle "Measuring Progress Toward AGI - Cognitive Abilities" hackathon | 2026 | kaggle.com/competitions/kaggle-measuring-agi | U | Competition page did not render; dates (17 Mar-16 Apr 2026), prize and five tracks are from secondary reports. |

## 2. Claim-by-claim status

1. **An original arena where humans, scripts and language models share the same observation and order
   interface.** Partially covered. Original LLM game environments with human play exist (TextArena,
   Age of LLM, ARC-AGI-3, OmniGameArena). A spatial team arena with identical human/script/model
   seats was not found, but this is an engineering property, not a finding.
2. **Separating decision quality from execution speed with a paused decision clock.** Already covered as
   an idea: VideoGameBench Lite (pause during inference), RealtimeBench (matched paused/live/accelerated
   clocks), STAR (turn-based vs real-time). MOBABench only uses the paused side so far.
3. **A shared mechanical executor so only decisions differ.** Already covered in spirit by Timed Risk
   Play (execution fixed, planner varied), PLAP, SwarmBrain and TextStarCraft II (LLM plans, code executes).
4. **Matched pairs that change one visible fact, with a placebo where the change is irrelevant.**
   Partially covered. Reading Right, Acting Wrong reports both flip rates on relevant and irrelevant
   minimal edits; CheckList and contrast sets established the test types; Georgousis et al. apply
   counterfactual variants to matrix games. All of these score against a gold label or an equilibrium,
   on single-agent or matrix tasks.
5. **Crossing the fact with geometry so the same fact is decisive in some layouts and irrelevant in
   others, inside one distribution.** No close match found. Searched: counterfactual / minimal pair /
   contrast set / invariance-directional + game, chess, wargame, RTS, sequential decision, LLM agent.
6. **Cross-replay "gain" (each chosen plan executed in both worlds, scored by outcome).** No close match
   found under those searches. The statistic itself is an ordinary 2x2 interaction contrast with
   common random numbers; only its application here is unmatched.
7. **Language models making MOBA macro decisions (objective trades).** Already covered as a topic by
   TiG and WiA-LLM (real Honor of Kings data) and, without LLMs, by Hierarchical Macro Strategy.
   Outcome-scored paired macro scenarios were not found.
8. **A language-model benchmark in a MOBA.** Already covered: LOLPlay (real League of Legends, live).
9. **Full team matches with one independent model per unit and messages.** Partially covered: SMAC-Talk
   (one LLM per unit, 5v5/10v10, delayed ally messages) on micro battles; Hierarchical Macro Strategy
   and OpenAI Five for full 5v5 with RL. LLM-per-seat lane matches with only an opening coordinate
   were not found.
10. **Mechanical handicap (order delay) and how much delay a better decision policy tolerates.**
    Partially covered: FTW (267 ms lag, reduced accuracy), OpenAI Five reaction time, AlphaStar action
    cap; for LLMs, clock manipulations in RealtimeBench and STAR and natural-latency studies (Win Fast
    or Lose Slow). An injected-delay sweep crossed with decision policies was not found (searched:
    injected action delay / order delay / input lag / handicap + LLM game).
11. **Series with self-written persistent memory.** Already covered as a mechanism: Reflexion, CLIN,
    ExpeL, Agent-Pro; in multi-agent games Readable Minds (memory vs no memory), MemoPilot, MEMO,
    TradeWar; series formats in Lux AI S3.
12. **Four conditions (neither / one team / both / both plus a change after match five).** Partially
    covered: memory on/off (Readable Minds, TradeWar ablation); mid-run shifts and post-shift regret
    (Wang et al.; TradeWar shocks; AdaExploreBench rule drift, arxiv.org/abs/2610.25950). A one-team-only
    memory condition in a team game was not found (searched: asymmetric memory, one player has
    memory, opponent strategy shift, cross-episode, repeated matches).
13. **Fit with Kaggle formats.** Game Arena expects a rule-enforcing environment, a text harness,
    many games per pairing with side swaps, ratings with confidence intervals and cost reporting.
    It has no real-time, spatial or 5v5 game, so there is no direct comparator, and also no evidence
    that such a game would be accepted.

## 3. Claims the project should not make

- "First benchmark of language models in a MOBA" or "first LLM MOBA agents" (LOLPlay, TiG, WiA-LLM).
- "First to separate decisions from mechanics or reaction speed" (rows 12-18).
- "First counterfactual / minimal-pair evaluation of agent decisions" or "first placebo control" (rows 19-24).
- "First persistent or self-written memory across matches", or "first to show memory enables opponent
  modelling" (rows 25-30).
- "First independent multi-agent LLM team play with communication" (SMAC-Talk).
- Anything implying real-game rank, professional equivalence, or that agents discovered lane
  allocation (the evaluation assigns lanes).
- That gain measures "understanding": it measures whether a plan change paid off against the scripted
  opponents used; rows 22-23 show models can read a fact correctly and still not act on it.
- That scripted or developer-agent runs are model evidence.
- That a paused clock predicts live play: rows 13-15 show rankings change when the clock runs.

## 4. Not verified

- OpenAI Five reaction-time figures and the Lux AI S3 "explore in match 1" intent (snippets only).
- CheckList test-type definitions and whether Wu et al. include chess (abstract pages did not say).
- Kaggle hackathon rules and submission format; ARC-AGI-3 details.
- Whether MINDGAMES agents keep memory across matches; which game SAGE (arxiv.org/abs/2606.03544) uses.
- "Honor of Kings 3v3 Arena" was searched for and not found; it may exist under another title.
- Full texts were read only where noted; most rows rest on abstracts.

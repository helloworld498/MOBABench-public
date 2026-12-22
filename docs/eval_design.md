# Evaluation design and outcome

> **Outcome: the first family failed the bar set in section 6.** Sections 1 to 7
> are the design as written before any scenario was screened; they describe
> intentions, not achievements. The change log records what was done differently,
> the result, and an adversarial review that made the result worse. No language
> model has been evaluated on it.

## 1. Units and vocabulary

* **Base situation**: one generated geometry + placement + deadline. The unit of
  analysis and of resampling. Variants, mirrors, side swaps, enemy policies and
  repeats are nested inside it and never split across dev/test/transfer.
* **Variant**: a base situation with exactly one player-visible fact set to one
  of its levels. Variants of a base must have byte-identical `static` blocks and
  tick-0 observations that differ only in a declared set of leaves, with the
  same key sets, list lengths and ordering.
* **Route class**: a coarse, mechanically computed label of an opening path
  (which side of the dividing wall it passes), used only for reporting tables.
  It is never shown to a controller and never scored.
* **U**: terminal score on the scenario's single pre-declared objective, win 1 /
  draw 0.5 / loss 0, averaged over the enemy-policy panel within a base. The
  worst-case enemy policy is reported next to the mean.

## 2. Family 1 ("side passage") cell structure

The varied fact is the enemy defender's interrupt cooldown remaining at tick 0
(levels in ticks, e.g. 0, 20, 40, 60, 80), publicly known in every variant via
a seeded observed cast (the "ready" level seeds an old cast, so key sets match).
A second fact family varies a watchtower that is **always present**; only its
position / line of sight to the side route changes.

Generated bases must populate these cells, and the accepted pool must be
balanced so that the best route class is close to 50/50 **within every fact
level** (so no rule on the fact alone predicts the best plan):

| Cell | Construction | Purpose |
|---|---|---|
| decisive | the cooldown outlasts the earliest possible contact + kill window on one route, and the defender can reach the target | the fact changes the best plan |
| dose-response | cooldown is positive but expires before the earliest possible contact by any route (pure tick arithmetic, true for any enemy behaviour) | defeats "cooldown > 0 → flank"; arithmetic placebo |
| geometry placebo | defender cannot reach the target in time on any path (path distance, not Euclidean) | fact irrelevant; best plan fixed |
| sign-reversed | bases where the cooldown being down makes the *short* route best (e.g. tight deadline, side route too slow) | defeats "more enemy capability → front" |
| distance-conflict | Euclidean and path distance from defender to target disagree | defeats scalar probes; needs the map |

Other requirements:
* Decisive geometry is visible at the opening decision: every scenario starts
  with a short-lived allied ward (or equivalent) so the enemy cluster is seen
  live at tick 0, identically in all variants.
* Distractor observed cooldowns (other enemy abilities) are seeded in every
  variant so the manipulated field is not the only `observed` entry.
* Deadline is sampled independently of route length.
* Unit ids, roster order, which unit is the scored seat, and map orientation
  (mirror / flip / transpose) are randomised per base; `public_id` is an opaque
  random token. A team is never told when a hidden enemy sees it.

## 3. Policies (all use only `static` + `obs` through the Controller interface)

* **Blind fixed plans**: hold; nearest-visible pressure; direct objective rush;
  fixed side route; fixed front dive.
* **Reference**: a timing-aware policy that reads the map and the tick
  arithmetic. It is a diagnostic, not a proof of optimality.
* **Enemy panel** (>= 3, constructed without a sim handle): peel (protect the
  fragile unit when a threat is visible), objective-first, collapse on the
  nearest visible enemy, and one that spends the interrupt on the first ally in
  range. Enemies react only to what their team sees.
* **Exploit baselines** (reported next to every model, designed to beat the
  benchmark without reading the map):
  1. cooldown switch (`ready_in_ticks > 0` → side, else front)
  2. tower switch (structure presence / count)
  3. hash-parity flip of the tick-0 observation (content-blind null; its spread is the width of the null)
  4. mirror-the-diff pair oracle (sees both variants; upper bound on what pair leakage buys; not a legal controller, reported as such)
  5. majority plan (most often best on dev)
  6. copy ally (reissue an ally's order / target)
  7. id and ordering lookup (`public_id` parity, fixed roster index, fixed waypoint template)
  8. field presence / serialized length
  9. single-scalar threshold fit on dev (deadline, `ready_in_ticks`)
  10. shallow probe: depth-2 tree over ~12 scalars, no map, fit on dev
  11. wait-and-see (interactive only): stage out of sight, commit after an observed enemy stun cast or after tick T

## 4. Screening (scripted, before any model sees a scenario)

Candidates are generated from a seeded parameter sampler. **Every candidate is
kept**, with its full plan x variant x enemy-policy outcome matrix and one
funnel label: `invalid`, `all_plans_lose`, `dominant_plan`, `no_reversal`,
`fragile`, `policy_dependent`, `exploit_wins_both`, `accepted:<cell>`.

A decisive pair is accepted only if, through the *same* opening-plan +
continuation pipeline used for scoring:
* the best route class reverses between the two levels (mean U over the panel),
* the reversal survives +/-1 cell waypoint jitter and +/-5 tick departure delay,
* the same route class is best under every enemy policy within a variant
  (otherwise `policy_dependent`),
* no fixed plan and no exploit baseline wins both variants.

Placebo and sign-reversed cells are accepted by their arithmetic definition plus
outcome equivalence / reversal under the panel. Thresholds are frozen on dev
seeds and applied mechanically to test and transfer seeds. Models and baselines
are also scored on a random sample of **rejected** candidates ("unselected
stratum") so selection effects are visible.

Splits: `dev` (tune generator, kits, continuation, prompt), `test` (disjoint
seeds), `transfer` (a held-out layout family, never used for tuning, same
screen, own acceptance rate). A manifest hash over scenarios, ruleset, prompt,
continuation policies, enemy panel and analysis code is committed before the
first scored model call.

## 5. Tests and scores

* **One-decision test** (labelled as such; never pooled with interactive runs).
  The controller sees the tick-0 observation once and returns an opening plan:
  `{"path": [...waypoints...], "depart_tick": t, "target": <enemy unit id or null>}`.
  A fixed executor walks the path, engages the named target when it becomes
  visible, then hands over to a common continuation policy. Handoff is defined
  as: path complete and target dead/lost, or first damage taken after path
  completion. Each chosen plan is replayed in both variants:
  `gain = [U(A,a) + U(B,b) - U(A,b) - U(B,a)] / 2`.
  Gain is reported under two continuations (minimal and competent) because a
  strong continuation can rescue bad openings.
* **Interactive test**: the controller issues orders every window. Reported: U
  per variant, "won both variants" (chance is 25% for a random two-plan policy),
  outcome regret `max_p U(W,p) - U(W,chosen)` against the plan library.
* Placebos are scored by U, regret and **switch rate** (did the plan's route
  class change?), never by gain, which is identically zero there.
* Always reported together: per-cell and per-variant U, route-class 2x2 table,
  switch rates on decisive / placebo / same-prompt resamples, gain normalised by
  the reference policy, every exploit baseline, invalid / timeout / refusal
  rates, cost.
* **Uncertainty**: resample base situations. Exact sign-flip permutation test on
  per-base gains; t or BCa interval (not a naive percentile bootstrap) at small
  n. With 12 bases and per-base gain SD ~0.5 the 95% half-width is ~0.32, so the
  design can show "adapts vs. does not" but cannot rank models closer than ~0.4.

## 6. Pipeline proofs required before any paid call

1. Leakage suite passes (variant-identical static, declared-leaf diff, id /
   orientation randomisation, no forbidden keys, hidden-unit invariance of
   observations, feedback and path previews, enemy scripts blind to hidden plans).
2. The reference policy, driven through the same text → parse → Controller →
   continuation path a model uses, scores gain near its direct-call value; a
   degraded reference (correct with p = 0.6 / 0.8) is tracked monotonically.
3. Best exploit baseline sits below the reference by a margin declared here:
   **>= 0.25 mean normalised gain on the test split**. If not, the family is
   reported as failed and no model budget is spent on it.
4. Unscored interface drills and reading probes exist for model runs (move to a
   cell, dash then strike, "how many ticks until X is ready", "path ticks to Y").
5. Token meter and hard stop (see `agents/budget.py`), with a written forecast.

## 7. Series (10 matches, per-agent self-written memory)

Conditions: control (no memory), asymmetric (one team), competitive (both),
adaptation (both, plus an environment or opponent-strategy change after match
five). Physical state is reset every match; only each agent's own memory text
(equal size cap for everyone) persists. The memory writer receives only that
seat's own observations and results.

Scripted validation before any model: a bandit learner that stores plan tallies
as text through the real memory API (must show the exact expected win sequence,
chance level in control, drop then recovery after the switch); negative controls
(amnesiac, stubborn, garbage memory, id-memoriser under refreshed ids) that must
show no learning; reset check (match k's initial state hash equals a fresh
match); clock check (injected sleep in a controller changes no state hash).
Known confounds to report: match index vs. scenario order, both-learn flat win
rate (use fixed scripted probe matches), memory presence vs. content, extra
reflection compute, side/seat, and difficulty of the post-change strategy.

## Change log

All entries below were made on the dev split or before the test screen was run,
unless marked POST-HOC. Full detail: `runs/screening/tuning_log.jsonl`.

1. **Kit number (dev).** Anvil `bash`: stun 12 -> 25 ticks, damage 40 -> 100. With
   the original values the interrupt-cooldown fact changed no plan outcome on 40
   dev candidates.
2. **Executor (dev).** The opening plan is aborted (handoff to the continuation)
   if the unit is stunned or below half health before it engages; the minimal
   continuation uses the full kit on the plan's named target.
3. **Screening rules relaxed (dev).** "Same best class under every enemy policy"
   became leave-one-policy-out stability (strict flag stored per pair: 5 of 30
   test reversal pairs pass the strict rule). Labels are decided on outcomes
   pooled over both continuations. "No exploit wins both variants" is applied to
   the two fixed plans only. A jittered waypoint counts only if the route class is
   unchanged. New rejection label `not_equivalent` for placebos whose variants
   disagree.
4. **Placebos are all kept**, not balanced by best route class.
5. **Two adversaries added after seeing dev** (`exploit_cd_x_length`,
   `exploit_tree_depth2_rev`), fit on dev reversal cells only.
6. **Rules text** no longer states the scenario duration, so it is identical for
   every scenario under one ruleset (the deadline is in every observation).

### Result against section 6.3 (test split, frozen manifest `13c3d0a8b777...`)

FAILED. 30 reversal pairs, 4 enemy policies, competent continuation: reference
gain +0.317 [0.25, 0.38]; `exploit_cd_x_length` ("stun on cooldown -> shorter
route, else longer") +0.294, i.e. 0.93 of the reference (bar: <= 0.75). Among the
eleven exploits listed in section 3 the best is 0.28, but the added two-feature
rule is the scored decision in these two geometric templates, so the family is
reported as failed. Per section 6.3 no model budget is to be spent on the
reversal gain of this family as a ranking score.

What still separates the reference from the rule: placebo cells. The rule changes
plan on 44% / 20% / 93% of geometry / distance-conflict / dose-response placebos
(reference: 0%) and scores U 0.62 / 0.57 / 0.35 there against 0.73 / 0.78 / 0.66.

POST-HOC (not pre-registered, to be validated on new templates before any use as
a score): judge a policy on reversal gain AND placebo regret/switch rate jointly.
Known open problems: two geometric templates only; accepted deadlines correlate
with route length; distance scalars predict the best plan (AUC 0.67-0.79);
transfer has 7 reversal pairs (3 sign-reversed) and supports no conclusion; the
tower-sight fact yields no reversal pairs on test.

### Adversarial review (2026-12-21, after the result above)

The reviewer was an AI agent that had not worked on the project and was asked to
break its claims from the raw artifacts. `python scripts/mb.py shortcuts`
reproduces the rule and cell-type numbers in points 1 to 3. What it changes:

1. **The failure is worse than recorded.** A simpler rule than any tested,
   "stun ready in >= 40 ticks -> shorter route, else longer"
   (`exploit_level_x_length`, POST-HOC, found with access to test), scores test
   reversal gain +0.394 = 1.24x the reference (pair oracle 0.406). The reference
   is not a ceiling, so "normalised gain" relative to it is not meaningful.
   Saved as `runs/batches/test_review`.
2. **The placebo separation does not survive a fitted rule.** That simple rule
   still switches plan on 69% / 26% of geometry / distance-conflict placebos. But
   a three-condition rule fit on dev only (level >= 40, or defender-to-carry path
   length <= 12.66 or > 21.41) scores on test: reversal gain 0.356, placebo switch
   rate 0.00, placebo U 0.693 against the reference's 0.742. The POST-HOC "judge
   on gain and placebo behaviour jointly" idea above is therefore withdrawn.
3. **Cause: the construction is visible and circular.** Reversal levels straddle
   one threshold (pass time + 20 ticks); placebo cells are defined by the same
   inequality not flipping; the reference forecast uses the same inequality and
   the same constant as the enemy panel's reflex (16 cells). Fact levels and
   geometry differ by cell, so the cell type is readable at tick 0: a depth-4
   tree fit on dev names it correctly on test 66% of the time without map
   distances and 93% with them (always guessing the most common: 43%). Which
   route is shorter separates decisive from sign-reversed pairs completely. The
   leak table in screening is univariate and never targeted the cell.
4. **The bar is a point ratio.** Bootstrap over pairs puts the 0.93 ratio at
   [0.68, 1.26]; reference minus rule is 0.023 (sd 0.257, n = 30). The next bar
   must be a paired interval against the best rule fit on dev.
5. **Integrity problems found and fixed in code:** public ids were an unkeyed
   hash of (split, seed, variant), recovered 370/370 in seconds (now masked with
   a private key wherever a human or model receives a scenario,
   `src/mobabench/opaque.py`); a series agent could carry state on its own object
   past a match with memory off (U 0.92 vs chance 0.25; agents are now re-created
   every match); the play server showed test pairs and their replays to anyone
   (new `play --participant` mode; random draws never serve both variants of a pair);
   the one-decision model prompt mis-stated the executor and pointed at the
   objective (prompt p2).
6. **Not fixed:** the freeze cannot be audited, because code and results were
   first committed together after the results were known; the manifest lacks code, prompt and panel hashes;
   `timeouts` in batch output is a constant 0; humans have no one-decision mode;
   the state hash omits orders still in the delay queue; tuning_log.jsonl was
   written after the fact, not as the tuning happened.

Requirements for the next family or a rebuilt family 1, from this review:
labels from outcomes under an enemy panel the reference author has not read;
one common level distribution across cells; geometry drawn independently of the
cell; a multivariate probe for cell, variant and best class in the leakage
suite; the bar judged against the best dev-fit multivariate rule with a paired
interval; keyed ids at generation; everything committed before the test screen.

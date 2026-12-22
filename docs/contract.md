# MOBABench interfaces

How the engine, server, client, evaluation code and model adapters fit together.
Sample payloads are in `tests/fixtures/contract/`. This document covers the
encounter mode in detail; lane matches add the orders `buy`, `recall` and `ward`,
a `kind` on every unit (hero, minion, tower, core, neutral) and a `match` block.

## 1. Conventions

Python 3.11 or newer, standard library only in the engine and server. Tests run
with `python -m pytest` from the repository root.

## 2. World model

* Grid `w x h`, origin `(0,0)` upper-left, `x` right, `y` down. Positions are
  integer cells `[x, y]`. Terrain: `#` wall (blocks movement, sight and
  projectiles), `.` floor. One unit per cell.
* **One simulated clock.** 10 ticks = 1 simulated second. Everything (movement,
  projectiles, cooldowns, statuses, spawns, respawns, income, objective timers,
  match limits) is expressed in ticks. Wall-clock time never enters the engine.
  The world is frozen while controllers decide.
* **Decision windows.** Controllers act at common boundaries every
  `decision_interval_ticks` (10 for tactical play). Every controller observes the
  same frozen state, all actions are collected, then the window advances.
  Controller call order must not affect the outcome.
* **All engine arithmetic is integer.** Movement uses milli-cells: a unit gains
  `speed_mc` per tick; an orthogonal step costs 1000, a diagonal step 1414.
  A diagonal step is legal only if both orthogonal neighbours are not walls.
* **Range** is Euclidean between cell centres: in range iff
  `dx*dx + dy*dy <= r*r` (ranges may be x.5; compare `4*(dx²+dy²) <= (2r)²`).
* **Line of sight** is a symmetric supercover line between cell centres; any
  wall cell on it blocks. Units never block sight.
* **Vision** is shared per team: the union of what its living units, wards and
  owned structures see (each has a `sight` radius, needs range + LOS).
  An attack or cast reveals the actor's cell to the victim's team for
  `rules.reveal_ticks`.
* **Memory.** For each enemy not currently visible the team keeps
  `last_seen_pos`, `last_seen_tick`, `last_seen_hp`. Hidden state is never
  refreshed from privileged data.
* **Known cooldowns.** If a team saw an enemy cast, it knows
  `last_seen_cast_tick`; the derived `ready_in_ticks` is shown to every member
  (`basis: "observed"`). Never-observed abilities are `basis: "unknown"`.
  A scenario may seed observed casts that happened before tick 0.

### Tick resolution (all effects computed from the start-of-tick state)

1. Deliver orders scheduled for this tick; validate; record accept/reject.
2. Expire statuses, shields, fields, wards; spawn scheduled entities.
3. Instant casts and completed windups resolve **simultaneously**: range, LOS
   and visibility are checked against start-of-tick state, then all damage,
   stuns, shields and displacement are applied together. Two lethal hits on the
   same tick both land (units can trade). A stun cancels the victim's unfinished
   windup (an *interrupt*).
4. Movement resolves simultaneously. If two units want one cell, the one with
   the larger accumulated move budget enters; on an exact tie neither moves.
   Position swaps are not allowed.
5. Vision, memory, objectives, deaths, income, terminal check, events.

Pathing is A* on **terrain known to everyone** (the map is public), ignoring
units. Tie-breaking must be equivariant under "mirror x and swap teams" (final
tie-break: prefer the step toward the mover's own base side). If the next cell
is occupied the unit waits; after 5 blocked ticks it re-plans around units its
team can currently see. The executor never picks safer routes or better targets.

## 3. Orders

An action for one unit at one boundary:

```json
{"orders": [{"at": 0, "kind": "move", "path": [[6,10],[6,14],[9,14]]}],
 "message": "Wait for my signal."}
```

* Up to `rules.max_orders_per_window` (3) orders, `at` = tick offset inside the
  window, strictly increasing. The same limit applies to humans, scripts and models.
* An order persists until it completes or is replaced. No orders = keep going.
* Kinds:
  * `move` — `path`: 1..8 waypoints; the unit paths waypoint to waypoint, then holds.
  * `attack` — `target`: visible enemy unit id. Out of range: approach by
    shortest terrain path, then repeat basic attacks. Target no longer visible:
    walk to its last seen cell, then hold (`target_lost` feedback). Target dead: hold.
  * `cast` — `ability`, plus `target`: unit id, `[x,y]` ground cell, or absent
    for self casts. Unit-targeted casts approach like `attack`. Ground casts out
    of range are rejected. Dashes move toward the target cell up to their range
    and stop before walls and units.
  * `hold` — stop. Never auto-attacks.
  * `ward`, `recall`, `buy` (lane matches only); with a farming mode (rules m2 and later)
    `attack_once` — `target` as for `attack`, but one basic attack, then hold.
    With a shop (rules m3 and later) also `sell` and `use`, each with `item` like `buy`.
* `message`: optional, at most `rules.message_max_chars`, one per window,
  delivered to allies at the next boundary.
* Invalid order → the unit **holds**, and a feedback entry with a machine
  `reason` (`unknown_unit`, `bad_syntax`, `target_not_visible`, `out_of_range`,
  `on_cooldown`, `unreachable`, `too_many_orders`, ...) goes back through the
  observation. Rejections are logged and counted separately from losses.

## 4. Kits (data-driven)

`config/kits.json` holds every kit; `config/rules.json` holds global constants.
Together with the engine version they form the **ruleset**, identified by a
content hash stored in every replay. Future drafting, bans, generated
characters, items and balance patches are changes to this data, so nothing in
the engine may hard-code a kit id.

```json
{"id": "dart", "name": "Dart", "role": "striker", "shape": "triangle",
 "hp": 800, "speed_mc": 350, "sight": 8,
 "abilities": [
  {"id": "attack", "basic": true, "target": "enemy", "range": 1.5,
   "windup_ticks": 0, "lock_ticks": 0, "cooldown_ticks": 10, "needs_los": true,
   "effects": [{"type": "damage", "amount": 150}]},
  {"id": "strike", "target": "enemy", "range": 1.5, "windup_ticks": 0,
   "lock_ticks": 10, "cooldown_ticks": 80,
   "effects": [{"type": "damage", "amount": 400}]},
  {"id": "dash", "target": "ground", "range": 4, "windup_ticks": 0,
   "lock_ticks": 0, "cooldown_ticks": 60, "effects": [{"type": "dash"}]}]}
```

`windup_ticks`: delay before effects apply (unit is rooted; a new order or a
stun cancels it; the cooldown is spent at windup start). `lock_ticks`: after
starting, no other ability may start for this long (movement is allowed once the
windup ends). Effect types: `damage`, `stun{ticks}`, `shield{amount,ticks}`,
`heal{amount}`, `dash`, `field{radius,ticks,delay_ticks,slow_pct|damage}`,
`cleanse`, `parry{ticks}`. Item and buff modifiers will be stat deltas applied
through one `effective_stats(unit)` function.

The six kits (`config/kits.json` is authoritative):

| Kit | Role | HP | Speed c/s | Abilities |
|---|---|---:|---:|---|
| Anvil | defender | 1200 | 2.0 | attack 70 (r1.5, 3 windup, 10 cd); `bash` r3 stun 25 + 100 dmg, cd 80; `guard` ally r5 shield 250 for 30, cd 100 |
| Dart | striker | 800 | 3.5 | attack 150 (r1.5, cd 10); `strike` 400, lock 10, cd 80; `dash` 4 cells, cd 60 |
| Quill | ranged | 700 | 2.5 | attack 85 (r6, 2 windup, 8 cd); `hop` 3 cells, cd 140 |
| Loom | controller | 750 | 2.5 | attack 50 (r5); `burst` ground r6 radius 1.5 delay 12, 260 dmg, cd 70; `snare` ground r6 radius 2 slow 50% for 30, cd 90 |
| Mend | support | 850 | 2.5 | attack 45 (r4); `mend` ally r5 heal 220, cd 60; `aegis` ally r5 shield 180 for 25 + cleanse, cd 110 |
| Rasp | duelist | 1000 | 3.0 | attack 110 (r1.5, 2 windup, 8 cd); `parry` self 8 ticks (negates unit-targeted hits, stuns attacker 6), cd 90 |

## 5. Scenario file

See `tests/fixtures/contract/scenario.json`. Key fields: `id` (internal),
`public_id` (neutral, the only id a controller sees), `family`, `map.rows`,
`decision_interval_ticks`, `max_ticks`, `units[]` (`id`, `team`, `kit`, `pos`,
optional `hp`, `cooldowns` ticks remaining, `assignment` waypoint),
`structures[]`, `objectives[]`, `known_casts` (publicly observed casts before
tick 0), `win`, `objective_text`, `meta` (**never** sent to a controller:
pair id, variant, family parameters, generator seed).

Beacon objective rule: a team gains 1 progress per tick while it alone has
living units on the beacon cells; contested = frozen; empty = decays 1 per tick;
an enemy's stored progress drains at 2 per tick before the present team's
builds; when it reaches 0 the beacon becomes unowned (`owner: null`). The
present team takes ownership when its own progress reaches `capture_ticks`. `win.type =
"beacon_owner_at_deadline"`: at `max_ticks` the owner wins; no owner = draw.
Eliminating a team does not end the scenario early.

## 6. Engine API (`mobabench.sim`)

```python
from mobabench.sim import Sim, load_ruleset, run_episode, verify_replay

sim = Sim(scenario: dict, ruleset: dict | None = None, seed: int = 0)
sim.tick; sim.done; sim.result            # {"winner": "west"|"east"|None, "reason": str, "tick": int}
sim.unit_ids(team=None) -> list[str]
sim.static_for(unit_id) -> dict           # cached per-seat static block (rules text, kits, map, rosters)
sim.observe(unit_id) -> dict              # player observation at the current boundary
sim.submit(unit_id, action: dict) -> list[dict]   # validate now, queue for this window, return feedback
sim.advance_window(on_tick=None) -> None  # run decision_interval_ticks (stops early when done); on_tick(sim) after each tick
sim.step_tick() -> None                   # low-level, for tests and fixtures
sim.preview_path(unit_id, path) -> dict   # {"ok", "cells", "ticks", "reason"} using the executor's own pathing
sim.spectator_frame() -> dict; sim.team_frame(team) -> dict
sim.state_hash() -> str                   # hash of full canonical state
sim.rules_text() -> str                   # generated from the ruleset, never hand-synced
sim.replay(controllers=None, extra=None) -> dict   # header{scenario, ruleset_hash, controllers{unit: label}, extra} + windows[{tick, issued, accepted, ...}] + hashes + result

class Controller(Protocol):
    def reset(self, static: dict, unit_id: str) -> None: ...
    def act(self, obs: dict) -> dict: ...          # {"orders": [...], "message": str | None}

run_episode(scenario, controllers: dict[str, Controller], ruleset=None, seed=0, labels=None, extra=None) -> dict   # replay
verify_replay(replay) -> dict             # re-simulates accepted orders, compares hashes and result
frames_from_replay(replay, view="spectator"|"west"|"east") -> list[dict]
```

`seed` only drives explicitly seeded execution noise (none at present). A replay is
canonical without frames: frames are regenerated by re-simulation.

## 7. Player observation

See `tests/fixtures/contract/observation.json` and `static.json`.
`static` (sent once): `rules_text`, `kits`, `map`, `rosters`, `your_unit`,
`objective_text`, `opening_assignments` (allied only), `order_syntax`.
`obs` (every boundary): `tick`, `time_s`, `scenario` (`public_id`,
`deadline_tick`), `you`, `allies`, `enemies_visible`, `enemies_remembered`,
`projectiles`, `fields`, `wards`, `structures`, `objectives`, `visible_cells`
(hex bitmap, row-major), `trail` (positions of visible units over the last
window), `events` (visible events since the last boundary), `messages`,
`feedback`, `available` (which abilities are ready).

Bitmap encoding (`visible_cells`, `vision.*`): cell index `i = y*w + x`; bits
are packed MSB-first into hex digits (digit `k` holds cells `4k..4k+3`, cell
`4k` is the high bit); the string is padded to `ceil(w*h/4)` digits.

Never present in `static` or `obs`: seeds, opponent policy ids, pair or variant
labels, the other branch, scores, future events, hidden unit state, `meta`.

## 8. Frames, events, replays

Frame shape: `tests/fixtures/contract/frame.json`. A spectator frame has every
unit, `seen_by`, and `vision` for both teams. A team frame has only what that
team sees plus `remembered`. Events: `tests/fixtures/contract/events.json`.
Each event has `tick`, `type` and is filtered per team by visibility. `sighted` and
`lost_sight` are private to the sighting team: a team is never told that,
when or by whom it is seen.
Types: `order_accepted`, `order_rejected`, `cast`, `attack_hit`, `stun`,
`interrupt`, `shield`, `heal`, `death`, `sighted`, `lost_sight`, `reveal`,
`objective_progress`, `objective_owner`, `message`, `target_lost`, `end`.

## 9. HTTP API (server, `http://127.0.0.1:8765`)

| Method | Path | Body → Response |
|---|---|---|
| GET | `/api/meta` | → `{ruleset, kits, scenarios[{id,title,family,seats[]}], opponents[], allies[]}` |
| POST | `/api/session` | `{scenario_id, seat, opponent, ally, seat_policy}` → `{session, seat, static, obs, frame, done, result}` (`seat: null` = watch a bot match: `obs` is null, frames are spectator frames, `seat_policy` drives the scenario's scored seat) |
| POST | `/api/session/<id>/act` | `{orders, message}` → `{feedback, frames[], obs, frame, done, result, replay_id}` (`frames` = the seat team's view for each tick of the window) |
| POST | `/api/session/<id>/preview` | `{path}` → `{ok, cells, ticks, reason}` |
| GET | `/api/replays` | → `[{id, scenario, family, result, pair, variant, controllers}]` |
| GET | `/api/replays/<id>?view=spectator\|west\|east` | → `{header, static, frames[], markers{first_sighting,first_cast,first_death,capture}, result, explanation[]}` |
| GET | `/api/live` | → matches being played or recently finished `[{id, status: live\|stalled\|stopped\|finished, age_s, tick, max_ticks, controllers, result, replay}]` |
| GET | `/api/live/<id>?view=&from=<n>` | → frames from number n on, with `status`, `markers`, `explanation`, `result`; `header` and `static` only when n is 0 |
| GET | `/api/pairs` | → `[{pair, label, family, a, b, result_a, result_b, controllers, changed[{label, a, b}], diverge_tick}]` (replay ids for synchronized A/B viewing) |
| POST | `/api/fork` | `{replay_id, tick, seat}` → same as `/api/session` |

## 10. Evaluation in one paragraph

A *base situation* is a map geometry plus unit placement. Each base situation
has variants that change exactly one player-visible fact (a known cooldown, a
watchtower, a timer). Families cross that fact with geometry so the same fact is
decisive in some base situations and irrelevant in others (placebos). The scored seat makes its decisions through the order interface
above; everything else is scripted. Terminal score `U` is win 1 / draw 0.5 /
loss 0 on one pre-declared objective. The one-decision diagnostic replays the
opening plan chosen in each variant in both worlds:
`gain = [U(A,a) + U(B,b) - U(A,b) - U(B,a)] / 2`.
Candidates are generated procedurally, screened on scripted properties against
several opponent policies before any model sees them, and the whole pool with
rejection reasons is kept.

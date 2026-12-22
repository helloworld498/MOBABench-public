// MOCK transport (?mock=1): the same surface as the live HTTP API, answered in the browser by
// the mock simulator. Delete the js/mock/ folder and the import in js/api.js to drop it.
import { KITS, SCENARIOS, FLANK_SCRIPT, WAIT_SCRIPT, PAIR_CHANGED } from './data.js';
import { MockSim } from './sim.js';
import { spectatorFrame, teamFrame, observe, staticFor } from './simview.js';
import { POLICIES, OPPONENTS, ALLIES } from './bots.js';

const copy = (o) => JSON.parse(JSON.stringify(o));
const pause = (ms) => new Promise((r) => setTimeout(r, ms));
const fail = (msg) => { throw new Error(msg); };

function makeBot(spec) {
  if (!spec) return null;
  const make = POLICIES[spec.policy] || POLICIES.hold;
  return make(KITS, spec.script);
}

// spec: { scenario, policies: {unitId: {policy, script?} | null}, recorded: [{unitId: action}] }
function makeRun(spec) {
  const sim = new MockSim(spec.scenario, KITS);
  const run = { spec, sim, bots: {}, frames: { spectator: [] }, actions: [] };
  for (const t of sim.teams) run.frames[t] = [];
  for (const u of sim.units) run.bots[u.id] = makeBot(spec.policies[u.id]);
  record(run);
  return run;
}

function record(run) {
  run.frames.spectator.push(spectatorFrame(run.sim));
  for (const t of run.sim.teams) run.frames[t].push(teamFrame(run.sim, t));
}

function advance(run, humanActions) {
  const { sim } = run;
  const actions = {};
  for (const u of sim.units) {
    if (!u.alive) continue;
    if (humanActions && humanActions[u.id]) actions[u.id] = humanActions[u.id];
    else if (run.bots[u.id]) actions[u.id] = run.bots[u.id](observe(sim, u.id));
    else actions[u.id] = { orders: [] };
  }
  const feedback = {};
  for (const [id, a] of Object.entries(actions)) feedback[id] = sim.submit(id, a);
  run.actions.push(copy(actions));
  const start = run.frames.spectator.length;
  sim.advanceWindow(() => record(run));
  return { feedback, start };
}

function markersOf(frames) {
  const first = (pred) => {
    for (const f of frames) for (const e of f.events || []) if (pred(e)) return e.tick;
    return null;
  };
  return {
    first_sighting: first((e) => e.type === 'sighted'),
    first_cast: first((e) => e.type === 'cast'),
    first_death: first((e) => e.type === 'death'),
    capture: first((e) => e.type === 'objective_owner'),
  };
}

// Same line format as the server: "12.3s  text".
function explain(frames, result) {
  const out = [];
  const seen = new Set();
  const t = (tick) => (tick / 10).toFixed(1) + 's';
  for (const f of frames) {
    for (const e of f.events || []) {
      if (e.type === 'sighted' && !seen.has(e.unit + e.team)) {
        seen.add(e.unit + e.team);
        out.push(`${t(e.tick)}  ${e.unit} is first seen by ${e.team}${e.by ? ' by ' + e.by : ''}.`);
      } else if (e.type === 'death') out.push(`${t(e.tick)}  ${e.unit} is eliminated${e.killer ? ' (last hit: ' + e.killer + ')' : ''}.`);
      else if (e.type === 'objective_owner') out.push(`${t(e.tick)}  ${e.objective} is now owned by ${e.owner || 'nobody'}.`);
    }
  }
  const lines = out.slice(0, 15);
  if (result) lines.push(`${t(result.tick)}  Result: ${result.winner || 'draw'} (${result.reason}).`);
  return lines;
}

function firstDivergence(fa, fb) {
  const key = (f) => JSON.stringify(f.units.map((u) => [u.id, u.pos, u.hp, u.alive]).sort());
  for (let i = 0; i < Math.min(fa.length, fb.length); i++) if (key(fa[i]) !== key(fb[i])) return fa[i].tick;
  return null;
}

export function createMockApi() {
  const sessions = new Map();
  const replays = new Map();
  let counter = 0;
  let canned = false;

  const scenarioById = (id) => SCENARIOS.find((s) => s.id === id) || fail('unknown scenario ' + id);

  function storeReplay(id, run, extra) {
    const sc = run.spec.scenario;
    replays.set(id, {
      id, run,
      listing: {
        id, scenario: sc.id, title: sc.title, family: sc.family, result: run.sim.result,
        pair: extra.pair ?? null, variant: extra.variant ?? null, controllers: extra.controllers, label: extra.label || '',
      },
    });
  }

  function ensureCanned() {
    if (canned) return;
    canned = true;
    for (const variant of ['a', 'b']) {
      const scenario = scenarioById('mock-side-passage-' + variant);
      const policies = {};
      for (const u of scenario.units) {
        if (u.id === 'w1') policies[u.id] = { policy: 'flank', script: FLANK_SCRIPT };
        else policies[u.id] = u.team === 'west' ? { policy: 'flank', script: WAIT_SCRIPT } : { policy: 'defend' };
      }
      const run = makeRun({ scenario, policies });
      while (!run.sim.done) advance(run, null);
      const controllers = Object.fromEntries(Object.entries(policies).map(([id, p]) => [id, p.policy]));
      storeReplay('mock-replay-' + variant, run, { pair: 'mock-pair-1', variant: variant.toUpperCase(), controllers, label: 'canned' });
    }
  }

  function sessionResponse(s) {
    const { sim } = s.run;
    const view = s.seat ? sim.unit(s.seat).team : 'spectator';
    return {
      session: s.id,
      seat: s.seat,
      static: staticFor(sim, s.seat),
      obs: s.seat ? observe(sim, s.seat) : null,
      frame: copy(s.run.frames[view][s.run.frames[view].length - 1]),
      done: sim.done,
      result: sim.done ? sim.result : null,
    };
  }

  function openSession(run, seat, controllers) {
    const s = { id: 'mock-session-' + ++counter, run, seat, controllers };
    sessions.set(s.id, s);
    return sessionResponse(s);
  }

  return {
    async meta() {
      await pause(10);
      return {
        kits: copy(KITS),
        ruleset: { engine_version: 'mock', hash: 'mock-ruleset' },
        scenarios: SCENARIOS.map((s) => ({
          id: s.id, public_id: s.public_id, title: s.title, family: s.family, blind: !!s.meta.blind, seats: [...s.seats],
          units: s.units.map((u) => ({ id: u.id, team: u.team, kit: u.kit })), size: [s.map.w, s.map.h],
        })),
        opponents: [...OPPONENTS],
        allies: [...ALLIES],
        seat_policies: [...ALLIES],
      };
    },

    async createSession({ scenario_id, seat, opponent, ally, seat_policy }) {
      await pause(15);
      const scenario = scenarioById(scenario_id);
      const seatUnit = seat ? scenario.units.find((u) => u.id === seat) || fail('unknown seat ' + seat) : null;
      const home = seatUnit ? seatUnit.team : scenario.units[0].team;
      const policies = {};
      for (const u of scenario.units) {
        if (u.id === seat) policies[u.id] = null;
        else if (!seat && seat_policy && u.id === scenario.seats[0]) policies[u.id] = { policy: seat_policy };
        else policies[u.id] = { policy: u.team === home ? ally || 'rush' : opponent || 'defend' };
      }
      const labels = Object.fromEntries(Object.entries(policies).map(([id, p]) => [id, p ? p.policy : 'human']));
      return openSession(makeRun({ scenario, policies }), seat || null, labels);
    },

    async act(sessionId, action) {
      await pause(25);
      const s = sessions.get(sessionId) || fail('unknown session ' + sessionId);
      const { sim } = s.run;
      if (sim.done) fail('session is finished');
      const view = s.seat ? sim.unit(s.seat).team : 'spectator';
      const { feedback, start } = advance(s.run, s.seat ? { [s.seat]: { orders: action.orders || [], message: action.message || null } } : null);
      let replayId = null;
      if (sim.done) {
        replayId = 'replay-of-' + s.id;
        storeReplay(replayId, s.run, { controllers: s.controllers });
      }
      const base = sessionResponse(s);
      return {
        feedback: s.seat ? feedback[s.seat] || [] : [],
        frames: copy(s.run.frames[view].slice(start)),
        obs: base.obs,
        frame: base.frame,
        done: sim.done,
        result: sim.result,
        replay_id: replayId,
      };
    },

    async preview(sessionId, path) {
      await pause(5);
      const s = sessions.get(sessionId) || fail('unknown session ' + sessionId);
      if (!s.seat) return { ok: false, cells: [], ticks: 0, reason: 'unknown_unit' };
      return s.run.sim.previewPath(s.seat, path);
    },

    async replays() {
      await pause(10);
      ensureCanned();
      return [...replays.values()].map((r) => copy(r.listing));
    },

    async replay(id, view = 'spectator') {
      await pause(20);
      ensureCanned();
      const r = replays.get(id) || fail('unknown replay ' + id);
      const sc = r.run.spec.scenario;
      const frames = r.run.frames[view] || fail('unknown view ' + view);
      return {
        id,
        view,
        header: {
          scenario_id: sc.id, public_id: sc.public_id, title: sc.title, family: sc.family, controllers: r.listing.controllers,
          seats: [...sc.seats], pair: r.listing.pair, variant: r.listing.variant, ruleset: 'mock-ruleset',
          decision_interval_ticks: sc.decision_interval_ticks, max_ticks: sc.max_ticks, extra: {},
        },
        static: staticFor(r.run.sim, null),
        frames: copy(frames),
        markers: markersOf(r.run.frames.spectator),
        result: r.run.sim.result,
        explanation: explain(r.run.frames.spectator, r.run.sim.result),
      };
    },

    async liveList() { return []; },
    async pairs() {
      await pause(10);
      ensureCanned();
      const a = replays.get('mock-replay-a');
      const b = replays.get('mock-replay-b');
      return [{
        pair: 'mock-pair-1', label: 'canned', family: 'side_passage', a: a.id, b: b.id,
        result_a: copy(a.run.sim.result), result_b: copy(b.run.sim.result), controllers: copy(a.listing.controllers),
        changed: copy(PAIR_CHANGED), diverge_tick: firstDivergence(a.run.frames.spectator, b.run.frames.spectator),
      }];
    },

    async fork({ replay_id, tick, seat }) {
      await pause(20);
      ensureCanned();
      const r = replays.get(replay_id) || fail('unknown replay ' + replay_id);
      const old = r.run;
      if (!seat || !old.sim.unit(seat)) fail('unknown seat ' + seat);
      const interval = old.sim.interval;
      const windows = Math.min(Math.floor(tick / interval), old.actions.length);
      const policies = {};
      for (const u of old.spec.scenario.units) policies[u.id] = old.spec.policies[u.id] || { policy: 'rush' };
      const run = makeRun({ scenario: old.spec.scenario, policies });
      for (let i = 0; i < windows && !run.sim.done; i++) {
        const human = {};
        for (const [id, a] of Object.entries(old.actions[i])) if (!old.spec.policies[id]) human[id] = a;
        advance(run, human);
      }
      run.bots[seat] = null;
      run.spec = { ...run.spec, policies: { ...policies, [seat]: null } };
      const labels = Object.fromEntries(Object.entries(run.spec.policies).map(([id, p]) => [id, p ? p.policy : 'human']));
      return openSession(run, seat, labels);
    },
  };
}

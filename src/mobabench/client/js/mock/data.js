// MOCK DATA for client development only (?mock=1). Shapes follow docs/contract.md and
// tests/fixtures/contract/. The numbers are placeholders; the real ruleset comes from the server.

export const RULES = {
  reveal_ticks: 10,
  max_orders_per_window: 3,
  message_max_chars: 140,
};

const basic = (o) => ({ id: 'attack', basic: true, target: 'enemy', lock_ticks: 0, needs_los: true, ...o });
const ab = (o) => ({ windup_ticks: 0, lock_ticks: 0, needs_los: true, ...o });

export const KITS = {
  anvil: {
    id: 'anvil', name: 'Anvil', role: 'defender', shape: 'square', hp: 1200, speed_mc: 200, sight: 7,
    abilities: [
      basic({ range: 1.5, windup_ticks: 3, cooldown_ticks: 10, effects: [{ type: 'damage', amount: 70 }] }),
      ab({ id: 'bash', target: 'enemy', range: 3, cooldown_ticks: 80, effects: [{ type: 'stun', ticks: 12 }, { type: 'damage', amount: 40 }] }),
      ab({ id: 'guard', target: 'ally', range: 5, cooldown_ticks: 100, effects: [{ type: 'shield', amount: 250, ticks: 30 }] }),
    ],
  },
  dart: {
    id: 'dart', name: 'Dart', role: 'striker', shape: 'triangle', hp: 800, speed_mc: 350, sight: 8,
    abilities: [
      basic({ range: 1.5, windup_ticks: 0, cooldown_ticks: 10, effects: [{ type: 'damage', amount: 150 }] }),
      ab({ id: 'strike', target: 'enemy', range: 1.5, lock_ticks: 10, cooldown_ticks: 80, effects: [{ type: 'damage', amount: 400 }] }),
      ab({ id: 'dash', target: 'ground', range: 4, cooldown_ticks: 60, effects: [{ type: 'dash' }] }),
    ],
  },
  quill: {
    id: 'quill', name: 'Quill', role: 'ranged', shape: 'diamond', hp: 700, speed_mc: 250, sight: 8,
    abilities: [
      basic({ range: 6, windup_ticks: 2, cooldown_ticks: 8, effects: [{ type: 'damage', amount: 85 }] }),
      ab({ id: 'hop', target: 'ground', range: 3, cooldown_ticks: 140, effects: [{ type: 'dash' }] }),
    ],
  },
  loom: {
    id: 'loom', name: 'Loom', role: 'controller', shape: 'hexagon', hp: 750, speed_mc: 250, sight: 8,
    abilities: [
      basic({ range: 5, windup_ticks: 2, cooldown_ticks: 10, effects: [{ type: 'damage', amount: 50 }] }),
      ab({ id: 'burst', target: 'ground', range: 6, cooldown_ticks: 70, effects: [{ type: 'field', radius: 1.5, delay_ticks: 12, ticks: 1, damage: 260 }] }),
      ab({ id: 'snare', target: 'ground', range: 6, cooldown_ticks: 90, effects: [{ type: 'field', radius: 2, delay_ticks: 0, ticks: 30, slow_pct: 50 }] }),
    ],
  },
  mend: {
    id: 'mend', name: 'Mend', role: 'support', shape: 'circle', hp: 850, speed_mc: 250, sight: 8,
    abilities: [
      basic({ range: 4, windup_ticks: 2, cooldown_ticks: 10, effects: [{ type: 'damage', amount: 45 }] }),
      ab({ id: 'mend', target: 'ally', range: 5, cooldown_ticks: 60, effects: [{ type: 'heal', amount: 220 }] }),
      ab({ id: 'aegis', target: 'ally', range: 5, cooldown_ticks: 110, effects: [{ type: 'shield', amount: 180, ticks: 25 }, { type: 'cleanse' }] }),
    ],
  },
  rasp: {
    id: 'rasp', name: 'Rasp', role: 'duelist', shape: 'pentagon', hp: 1000, speed_mc: 300, sight: 8,
    abilities: [
      basic({ range: 1.5, windup_ticks: 2, cooldown_ticks: 8, effects: [{ type: 'damage', amount: 110 }] }),
      ab({ id: 'parry', target: 'self', range: 0, cooldown_ticks: 90, effects: [{ type: 'parry', ticks: 8 }] }),
    ],
  },
};

const beaconCells = (cx, cy) => {
  const out = [];
  for (let y = cy - 1; y <= cy + 1; y++) for (let x = cx - 1; x <= cx + 1; x++) out.push([x, y]);
  return out;
};

const passageRows = () => {
  const rows = [];
  for (let y = 0; y < 24; y++) {
    if (y === 0 || y === 23) rows.push('#'.repeat(24));
    else if (y === 7) rows.push('#....' + '#'.repeat(14) + '....#');
    else rows.push('#' + '.'.repeat(22) + '#');
  }
  return rows;
};

function sidePassage(variant) {
  return {
    id: 'mock-side-passage-' + variant.toLowerCase(),
    public_id: variant === 'A' ? 'S-0001' : 'S-0002',
    family: 'side_passage',
    title: 'Side passage (mock ' + variant + ')',
    ruleset: 'mock',
    map: { w: 24, h: 24, rows: passageRows(), legend: { '#': 'wall', '.': 'floor' } },
    decision_interval_ticks: 10,
    max_ticks: 400,
    units: [
      { id: 'w1', team: 'west', kit: 'dart', pos: [3, 11], assignment: null },
      { id: 'w2', team: 'west', kit: 'anvil', pos: [4, 12], assignment: null },
      { id: 'w3', team: 'west', kit: 'quill', pos: [2, 13], assignment: null },
      { id: 'e1', team: 'east', kit: 'anvil', pos: [16, 12], cooldowns: { bash: 40 } },
      { id: 'e2', team: 'east', kit: 'quill', pos: [18, 12] },
      { id: 'e3', team: 'east', kit: 'dart', pos: [14, 12] },
    ],
    structures: variant === 'A' ? [{ id: 't1', type: 'watchtower', team: 'east', pos: [12, 4], sight: 6 }] : [],
    objectives: [{ id: 'beacon', type: 'beacon', cells: beaconCells(14, 12), owner: 'east', capture_ticks: 50 }],
    known_casts: { west: [{ unit: 'e1', ability: 'bash', tick: -40 }] },
    win: { type: 'beacon_owner_at_deadline', objective: 'beacon' },
    objective_text: 'Your team wins if it owns the beacon when the clock reaches 40.0 s.',
    seats: ['w1', 'w2', 'w3', 'e1'],
    meta: { pair: 'mock-pair-1', variant, blind: false, note: 'never sent to controllers' },
  };
}

// A wider, non-square map with the other three kits: exercises data-driven rendering.
function crossing() {
  const w = 32;
  const h = 20;
  const rows = [];
  for (let y = 0; y < h; y++) {
    let r = '';
    for (let x = 0; x < w; x++) {
      const border = x === 0 || y === 0 || x === w - 1 || y === h - 1;
      const pillar = (x === 10 || x === 21) && y >= 5 && y <= 8;
      const bar = y === 13 && x >= 12 && x <= 19;
      const nub = (x === 15 || x === 16) && y >= 2 && y <= 4;
      r += border || pillar || bar || nub ? '#' : '.';
    }
    rows.push(r);
  }
  return {
    id: 'mock-crossing',
    public_id: 'S-0003',
    family: 'crossing',
    title: 'Crossing (mock)',
    ruleset: 'mock',
    map: { w, h, rows, legend: { '#': 'wall', '.': 'floor' } },
    decision_interval_ticks: 10,
    max_ticks: 300,
    units: [
      { id: 'w1', team: 'west', kit: 'rasp', pos: [4, 9], assignment: [12, 9] },
      { id: 'w2', team: 'west', kit: 'loom', pos: [3, 11], assignment: null },
      { id: 'w3', team: 'west', kit: 'mend', pos: [2, 8], assignment: null },
      { id: 'e1', team: 'east', kit: 'rasp', pos: [27, 9] },
      { id: 'e2', team: 'east', kit: 'loom', pos: [28, 11] },
      { id: 'e3', team: 'east', kit: 'mend', pos: [29, 8] },
    ],
    structures: [
      { id: 't1', type: 'watchtower', team: 'west', pos: [8, 16], sight: 5 },
      { id: 't2', type: 'watchtower', team: 'east', pos: [23, 16], sight: 5 },
    ],
    objectives: [{ id: 'beacon', type: 'beacon', cells: beaconCells(16, 9), owner: null, capture_ticks: 40 }],
    known_casts: {},
    win: { type: 'beacon_owner_at_deadline', objective: 'beacon' },
    objective_text: 'Your team wins if it owns the beacon when the clock reaches 30.0 s.',
    seats: ['w1', 'w2', 'w3', 'e1', 'e2', 'e3'],
    meta: { pair: null, variant: null, blind: true },
  };
}

export const SCENARIOS = [sidePassage('A'), sidePassage('B'), crossing()];

// Scripted opening for the flanking unit in the two canned replays (same plan in both worlds).
export const FLANK_SCRIPT = {
  0: { orders: [{ at: 0, kind: 'move', path: [[3, 5], [20, 5], [20, 10]] }], message: 'Taking the north passage.' },
};

// The other two attackers wait for the flank before walking in.
export const WAIT_SCRIPT = Object.fromEntries([0, 10, 20, 30, 40, 50].map((t) => [t, { orders: [] }]));

export const PAIR_CHANGED = [{ label: 'structures[t1]', a: 'watchtower (east, sight 6) at 12,4', b: null }];

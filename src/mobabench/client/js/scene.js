// Normalises server payloads (static block, frames, observations) into the shapes the
// renderer and panels use. Nothing here invents information: a scene built from an
// observation contains exactly what the observation contains.
import { decodeBitmap } from './util.js';

export function normalizeStatic(raw, fallbackKits) {
  const map = (raw && raw.map) || { w: 1, h: 1, rows: ['.'] };
  const w = map.w || (map.rows[0] || '').length;
  const h = map.h || map.rows.length;
  const legend = map.legend || { '#': 'wall' };
  const wall = new Uint8Array(w * h);
  for (let y = 0; y < h; y++) {
    const row = map.rows[y] || '';
    for (let x = 0; x < w; x++) if (legend[row[x]] === 'wall' || (!legend[row[x]] && row[x] === '#')) wall[y * w + x] = 1;
  }
  const brush = map.rows.map((row) => [...row].map((c) => legend[c] === 'brush'));
  const rosters = raw.rosters || {};
  const teams = Object.keys(rosters);
  const unitTeam = {};
  const unitKit = {};
  for (const t of teams) for (const u of rosters[t] || []) { unitTeam[u.id] = t; unitKit[u.id] = u.kit; }
  const kits = { ...(Array.isArray(fallbackKits) ? Object.fromEntries(fallbackKits.map((k) => [k.id, k])) : fallbackKits || {}) };
  for (const [id, k] of Object.entries(raw.kits || {})) if (k && Array.isArray(k.abilities)) kits[id] = k;
  const st = {
    raw, w, h, wall, teams, rosters, unitTeam, unitKit, kits,
    yourUnit: raw.your_unit || null,
    yourTeam: raw.your_team || unitTeam[raw.your_unit] || null,
    interval: raw.decision_interval_ticks || 10,
    maxOrders: raw.max_orders_per_window || 3,
    maxWaypoints: raw.max_waypoints || 8,
    messageMax: raw.message_max_chars || 140,
    objectiveText: raw.objective_text || '',
    assignments: raw.opening_assignments || {},
    rulesText: raw.rules_text || '',
    // optional: lets a seatless (watch) session show its neutral id and deadline
    publicId: (raw.scenario && raw.scenario.public_id) || raw.public_id || '',
    deadline: (raw.scenario && raw.scenario.deadline_tick) || raw.deadline_tick || raw.max_ticks || null,
  };
  // lane matches: the static `match` block (lanes, bases, items, neutral sites, rules)
  st.match = raw.match || null;
  st.isMatch = !!st.match;
  st.items = Object.fromEntries(((st.match && st.match.items) || []).map((it) => [it.id, it]));
  st.hasRecipes = Object.values(st.items).some((it) => it.recipe);
  st.isStrider = (id) => Object.values((st.match && st.match.striders) || {}).includes(id);
  // the lane a hero was assigned to, in matches that assign lanes
  st.laneOf = (id) => ((st.match && st.match.lane_of) || {})[id] || null;
  st.isHero = (id) => !!unitTeam[id];
  st.bounds = st.isMatch ? openBounds(wall, w, h) : [0, 0, w - 1, h - 1];
  st.isWall = (x, y) => x < 0 || y < 0 || x >= w || y >= h || wall[y * w + x] === 1;
  st.isBrush = (x, y) => !!(brush[y] && brush[y][x]);
  st.teamIndex = (team) => teams.indexOf(team);
  st.kitOf = (u) => kits[(u && u.kit) || unitKit[u && u.id]] || null;
  st.abilitiesOf = (u) => { const k = st.kitOf(u); return (k && k.abilities) || []; };
  return st;
}

/** Bounding box of the open cells plus a one-cell margin (lane maps have wide wall borders). */
function openBounds(wall, w, h) {
  let x0 = w; let y0 = h; let x1 = -1; let y1 = -1;
  for (let y = 0; y < h; y++) {
    for (let x = 0; x < w; x++) {
      if (wall[y * w + x]) continue;
      if (x < x0) x0 = x; if (x > x1) x1 = x; if (y < y0) y0 = y; if (y > y1) y1 = y;
    }
  }
  if (x1 < 0) return [0, 0, w - 1, h - 1];
  return [Math.max(0, x0 - 1), Math.max(0, y0 - 1), Math.min(w - 1, x1 + 1), Math.min(h - 1, y1 + 1)];
}

function indexUnits(scene) {
  scene.byId = new Map();
  for (const u of scene.units) scene.byId.set(u.id, u);
  return scene;
}

export function sceneFromFrame(frame, st) {
  const units = (frame.units || []).map((u) => (u.team ? u : { ...u, team: st.unitTeam[u.id] }));
  return indexUnits({
    tick: frame.tick ?? 0,
    units,
    remembered: frame.remembered || [],
    projectiles: frame.projectiles || [],
    fields: frame.fields || [],
    wards: frame.wards || [],
    structures: frame.structures || [],
    objectives: frame.objectives || [],
    vision: frame.vision || (frame.visible_cells && st.yourTeam ? { [st.yourTeam]: frame.visible_cells } : {}),
    events: frame.events || [],
    match: frame.match || null,
    thoughts: frame.thoughts || null, // what each hero last wrote, where the record has it
    heroes: frame.heroes || null, // matches: kills, damage and so on of each hero
    trail: null,
    source: 'frame',
  });
}

/** A scene built only from a player observation: the at-rest picture in PLAY. */
export function sceneFromObs(obs, st) {
  const withTeam = (u, team) => (u.team ? u : { ...u, team: team || st.unitTeam[u.id] });
  const units = [
    ...(obs.you ? [withTeam(obs.you, st.yourTeam)] : []),
    ...(obs.allies || []).map((u) => withTeam(u, st.yourTeam)),
    ...(obs.enemies_visible || []).map((u) => withTeam(u)),
    ...(obs.units_other || []).map((u) => ({ alive: true, ...withTeam(u) })),
  ];
  return indexUnits({
    tick: obs.tick ?? 0,
    units,
    remembered: obs.enemies_remembered || [],
    projectiles: obs.projectiles || [],
    fields: obs.fields || [],
    wards: obs.wards || [],
    structures: obs.structures || [],
    objectives: obs.objectives || [],
    vision: st.yourTeam ? { [st.yourTeam]: obs.visible_cells } : {},
    events: [],
    match: obs.match || null,
    trail: obs.trail || null,
    source: 'obs',
  });
}

export function visionBits(scene, team, st) {
  if (!scene || !team) return null;
  return decodeBitmap(scene.vision[team], st.w * st.h);
}

/** First frame index at which unit positions, life or hp differ between two timelines. */
export function firstDivergence(a, b) {
  const n = Math.min(a.length, b.length);
  for (let i = 0; i < n; i++) {
    const ids = new Set([...a[i].byId.keys(), ...b[i].byId.keys()]);
    for (const id of ids) {
      const ua = a[i].byId.get(id);
      const ub = b[i].byId.get(id);
      if (!ua || !ub) return i;
      if (ua.pos[0] !== ub.pos[0] || ua.pos[1] !== ub.pos[1] || ua.hp !== ub.hp || ua.alive !== ub.alive) return i;
    }
  }
  return a.length === b.length ? null : n;
}

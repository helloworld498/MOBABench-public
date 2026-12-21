// MOCK only: grid helpers (line of sight, pathing, order validation) for the mock simulator.
export const same = (a, b) => a[0] === b[0] && a[1] === b[1];
export const inRange = (a, b, r) => 4 * ((a[0] - b[0]) ** 2 + (a[1] - b[1]) ** 2) <= 4 * r * r;
const DIRS = [[1, 0], [-1, 0], [0, 1], [0, -1], [1, 1], [1, -1], [-1, 1], [-1, -1]];

export function los(sim, a, b) {
  let dx = Math.abs(b[0] - a[0]);
  let dy = Math.abs(b[1] - a[1]);
  let x = a[0];
  let y = a[1];
  let n = 1 + dx + dy;
  const xi = b[0] > a[0] ? 1 : -1;
  const yi = b[1] > a[1] ? 1 : -1;
  let err = dx - dy;
  dx *= 2; dy *= 2;
  for (; n > 0; n--) {
    const end = (x === a[0] && y === a[1]) || (x === b[0] && y === b[1]);
    if (!end && sim.isWall(x, y)) return false;
    if (err > 0) { x += xi; err -= dy; } else if (err < 0) { y += yi; err += dx; } else { x += xi; y += yi; err += dx - dy; n--; }
  }
  return true;
}

export function findPath(sim, from, to, blocked) {
  const W = sim.w;
  const N = W * sim.h;
  const start = sim.idx(from);
  const goal = sim.idx(to);
  if (sim.isWall(to[0], to[1])) return null;
  if (start === goal) return [];
  const dist = new Int32Array(N).fill(1e9);
  const prev = new Int32Array(N).fill(-1);
  const closed = new Uint8Array(N);
  dist[start] = 0;
  const open = [start];
  while (open.length) {
    let bi = 0;
    for (let i = 1; i < open.length; i++) if (dist[open[i]] < dist[open[bi]]) bi = i;
    const cur = open.splice(bi, 1)[0];
    if (closed[cur]) continue;
    closed[cur] = 1;
    if (cur === goal) break;
    const cx = cur % W;
    const cy = (cur - cx) / W;
    for (const [dx, dy] of DIRS) {
      const nx = cx + dx;
      const ny = cy + dy;
      if (sim.isWall(nx, ny)) continue;
      if (dx && dy && (sim.isWall(cx + dx, cy) || sim.isWall(cx, cy + dy))) continue;
      const ni = ny * W + nx;
      if (blocked && blocked.has(ni) && ni !== goal) continue;
      const nd = dist[cur] + (dx && dy ? 1414 : 1000);
      if (nd < dist[ni]) { dist[ni] = nd; prev[ni] = cur; open.push(ni); }
    }
  }
  if (prev[goal] < 0) return null;
  const cells = [];
  for (let c = goal; c !== start; c = prev[c]) cells.push([c % W, (c - (c % W)) / W]);
  return cells.reverse();
}

export function previewPath(sim, unitId, path) {
  const u = sim.unit(unitId);
  if (!u || !Array.isArray(path) || !path.length) return { ok: false, cells: [], ticks: 0, reason: 'bad_syntax' };
  let from = u.pos;
  let cost = 0;
  const cells = [];
  for (const wp of path) {
    const seg = Array.isArray(wp) ? findPath(sim, from, wp) : null;
    if (!seg) return { ok: false, cells, ticks: 0, reason: 'unreachable' };
    for (const c of seg) {
      const prev = cells.length ? cells[cells.length - 1] : u.pos;
      cost += c[0] !== prev[0] && c[1] !== prev[1] ? 1414 : 1000;
      cells.push(c);
    }
    from = wp;
  }
  return { ok: true, cells, ticks: Math.ceil(cost / sim.kit(u).speed_mc), reason: null };
}

export function validate(sim, u, o) {
  if (!o || typeof o !== 'object') return 'bad_syntax';
  if (o.kind === 'hold') return null;
  if (o.kind === 'move') {
    if (!Array.isArray(o.path) || o.path.length < 1 || o.path.length > 8) return 'bad_syntax';
    let from = u.pos;
    for (const p of o.path) {
      if (!Array.isArray(p) || p.length !== 2) return 'bad_syntax';
      if (!findPath(sim, from, p)) return 'unreachable';
      from = p;
    }
    return null;
  }
  if (o.kind === 'attack') {
    const t = sim.unit(o.target);
    if (!t || t.team === u.team) return 'unknown_unit';
    return t.alive && sim.sees(u.team, t.pos) ? null : 'target_not_visible';
  }
  if (o.kind === 'cast') {
    const a = sim.ability(u, o.ability);
    if (!a || a.basic) return 'bad_syntax';
    if (u.cd[a.id] > o.at) return 'on_cooldown';
    if (a.target === 'self') return null;
    if (a.target === 'ground') {
      if (!Array.isArray(o.target) || sim.isWall(o.target[0], o.target[1])) return 'bad_syntax';
      const dash = a.effects.some((e) => e.type === 'dash');
      return dash || inRange(u.pos, o.target, a.range) ? null : 'out_of_range';
    }
    const t = sim.unit(o.target);
    if (!t) return 'unknown_unit';
    if (a.target === 'ally') return t.team === u.team ? null : 'bad_syntax';
    if (t.team === u.team) return 'bad_syntax';
    return t.alive && sim.sees(u.team, t.pos) ? null : 'target_not_visible';
  }
  return 'bad_syntax';
}

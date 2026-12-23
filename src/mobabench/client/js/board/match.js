// Lane-match layers: bases, lanes, neutral sites, towers and cores, minions, neutrals,
// hero decorations (level, items, recall, warden buff) and projectiles. Drawn only from the
// scene and the static `match` block; a team view simply has fewer units in its scene.
import { THEME, teamStyle, hpColor } from '../theme.js';
import { fmtTime } from '../util.js';

const TAU = Math.PI * 2;
const WARDEN = '#cdb4ff';
const WARDEN_RGB = '205,180,255';

/** Heroes are drawn as if cells were at least this many pixels wide, so they stay readable. */
export const HERO_MIN_CS = 18;
export const heroG = (g) => (g.cs >= HERO_MIN_CS ? g : { ...g, cs: HERO_MIN_CS });

function text(ctx, s, x, y, size, color, align = 'center', weight = 700) {
  ctx.font = `${weight} ${size}px ${THEME.font}`;
  ctx.textAlign = align;
  ctx.textBaseline = 'middle';
  ctx.lineWidth = 3;
  ctx.lineJoin = 'round';
  ctx.strokeStyle = 'rgba(5,7,10,0.92)';
  ctx.strokeText(s, x, y);
  ctx.fillStyle = color;
  ctx.fillText(s, x, y);
}

function hpBar(ctx, x, y, w, h, frac, tone) {
  ctx.fillStyle = '#05070a';
  ctx.fillRect(Math.round(x - w / 2) - 1, Math.round(y) - 1, w + 2, h + 2);
  ctx.fillStyle = tone || hpColor(frac);
  ctx.fillRect(Math.round(x - w / 2), Math.round(y), w * Math.max(0, Math.min(1, frac)), h);
}

/** Bases, lane paths and neutral-site markers: drawn under everything else. */
export function drawMatchGround(g, st, scene, tick) {
  const { ctx, cs } = g;
  const m = st.match;
  ctx.save();
  for (const [team, rect] of Object.entries(m.bases || {})) {
    if (!Array.isArray(rect) || rect.length < 4) continue;
    const style = teamStyle(st.teamIndex(team));
    const x = g.ox + rect[0] * cs;
    const y = g.oy + rect[1] * cs;
    const w = (rect[2] - rect[0] + 1) * cs;
    const h = (rect[3] - rect[1] + 1) * cs;
    ctx.fillStyle = `rgba(${style.rgb},0.07)`;
    ctx.fillRect(x, y, w, h);
    ctx.setLineDash([4, 4]);
    ctx.lineWidth = 1;
    ctx.strokeStyle = `rgba(${style.rgb},0.45)`;
    ctx.strokeRect(x + 0.5, y + 0.5, w - 1, h - 1);
    ctx.setLineDash([]);
    if (cs >= 8) text(ctx, team.toUpperCase() + ' BASE', x + w / 2, y + Math.max(7, cs * 0.5), Math.max(9, Math.round(cs * 0.5)), `rgba(${style.rgb},0.75)`, 'center', 700);
  }
  ctx.lineJoin = 'round';
  ctx.lineCap = 'round';
  for (const lane of m.lanes || []) {
    const path = lane.path || [];
    if (path.length < 2) continue;
    ctx.beginPath();
    path.forEach((c, i) => (i ? ctx.lineTo(g.px(c[0]), g.py(c[1])) : ctx.moveTo(g.px(c[0]), g.py(c[1]))));
    ctx.lineWidth = Math.max(6, cs * 2.2);
    ctx.strokeStyle = 'rgba(214,224,236,0.035)';
    ctx.stroke();
    ctx.lineWidth = 1;
    ctx.setLineDash([2, Math.max(4, cs * 0.6)]);
    ctx.strokeStyle = 'rgba(214,224,236,0.22)';
    ctx.stroke();
    ctx.setLineDash([]);
    const mid = path[Math.floor(path.length / 2)];
    if (cs >= 8) text(ctx, lane.id, g.px(mid[0]), g.py(mid[1]) - cs * 1.1, Math.max(9, Math.round(cs * 0.55)), 'rgba(214,224,236,0.4)', 'center', 600);
  }
  // neutral sites: a dashed ring where nothing stands, with the respawn time when it is known
  const sites = (scene.match && scene.match.sites) || null;
  const objectives = [...((scene.match && scene.match.objectives) || []), ...((scene.match && scene.match.camps) || [])];
  for (const site of m.neutral_sites || []) {
    const live = sites ? sites.find((s) => s.id === site.id) : objectives.find((o) => o.id === site.id);
    const unitId = live && live.unit;
    if (unitId && scene.byId.get(unitId) && scene.byId.get(unitId).alive) continue;
    const x = g.px(site.pos[0]);
    const y = g.py(site.pos[1]);
    const r = Math.max(5, cs * (site.boss ? 0.7 : 0.45));
    ctx.beginPath(); ctx.arc(x, y, r, 0, TAU);
    ctx.setLineDash([2, 3]);
    ctx.lineWidth = 1.25;
    ctx.strokeStyle = site.boss ? `rgba(${WARDEN_RGB},0.6)` : 'rgba(154,166,180,0.45)';
    ctx.stroke();
    ctx.setLineDash([]);
    const next = live && typeof live.next_spawn_tick === 'number' ? live.next_spawn_tick : null;
    if (site.boss || next !== null) {
      const left = next !== null ? Math.max(0, next - tick) : null;
      const name = site.type === 'nest' ? 'nest' : site.type ? ((live && live.convergence_variant ? live.convergence_variant + ' ' : '') + site.type) : 'warden';
      if (site.type && left === null) continue;      // nothing is due here: two objectives share one place
      const label = site.boss ? (left !== null ? `${name} ${Math.ceil(left / 10)}s` : name) : (site.camp && cs >= 9 ? site.camp + ' ' : '') + `${Math.ceil(left / 10)}s`;
      text(ctx, label, x, y + r + 7, 9, site.boss ? WARDEN : THEME.dim, 'center', 600);
    }
  }
  ctx.restore();
}

/** Towers, inhibitors and cores. `scene.structures` gives alive/vulnerable; the unit of the same id gives hp. */
export function drawMatchStructures(g, st, scene, opts = {}) {
  const { ctx, cs } = g;
  for (const s of scene.structures) {
    if (!s.pos) continue;
    const u = scene.byId.get(s.id);
    const style = teamStyle(st.teamIndex(s.team));
    const x = g.px(s.pos[0]);
    const y = g.py(s.pos[1]);
    const core = s.type === 'core';
    const inhibitor = s.type === 'inhibitor';
    const half = Math.max(core ? 9 : 6.5, cs * (core ? 0.75 : inhibitor ? 0.62 : 0.48));
    const alive = s.alive !== false && !(u && u.alive === false);
    ctx.save();
    if (!alive) {
      ctx.globalAlpha = 0.55;
      ctx.strokeStyle = `rgba(${style.rgb},0.6)`;
      ctx.lineWidth = 2;
      ctx.beginPath();
      ctx.moveTo(x - half, y - half); ctx.lineTo(x + half, y + half); ctx.moveTo(x + half, y - half); ctx.lineTo(x - half, y + half);
      ctx.stroke();
      ctx.fillStyle = 'rgba(80,88,98,0.8)';
      for (const [dx, dy] of [[-0.5, 0.2], [0.3, -0.4], [0.45, 0.45], [-0.2, -0.55]]) ctx.fillRect(x + dx * half - 1.5, y + dy * half - 1.5, 3, 3);
      if (typeof s.respawn_in === 'number') { ctx.globalAlpha = 1; text(ctx, Math.ceil(s.respawn_in / 10) + 's', x, y + half + 7, 9, style.color, 'center', 700); }
      ctx.restore();
      continue;
    }
    if (opts.selected === s.id) {
      const kit = st.kits[s.kit] || {};
      const basic = (kit.abilities || []).find((a) => a.basic);
      if (basic && basic.range) {
        ctx.beginPath(); ctx.arc(x, y, basic.range * cs, 0, TAU);
        ctx.fillStyle = `rgba(${style.rgb},0.05)`; ctx.fill();
        ctx.setLineDash([3, 4]); ctx.lineWidth = 1; ctx.strokeStyle = `rgba(${style.rgb},0.7)`; ctx.stroke(); ctx.setLineDash([]);
      }
    }
    // body: dark plinth with a team rim; cores are hexagons, inhibitors diamonds, towers squares with a turret
    ctx.beginPath();
    if (core) {
      for (let i = 0; i < 6; i++) { const a = Math.PI / 6 + (i * TAU) / 6; ctx[i ? 'lineTo' : 'moveTo'](x + Math.cos(a) * half * 1.1, y + Math.sin(a) * half * 1.1); }
      ctx.closePath();
    } else if (inhibitor) {
      const d = half * 1.3;
      ctx.moveTo(x, y - d); ctx.lineTo(x + d, y); ctx.lineTo(x, y + d); ctx.lineTo(x - d, y); ctx.closePath();
    } else ctx.rect(x - half, y - half, half * 2, half * 2);
    ctx.fillStyle = '#0a0d11';
    ctx.fill();
    ctx.lineWidth = Math.max(2, half * 0.22);
    ctx.strokeStyle = style.color;
    ctx.stroke();
    ctx.beginPath(); ctx.arc(x, y, half * (core ? 0.5 : 0.42), 0, TAU);
    if (style.solid) { ctx.fillStyle = style.color; ctx.fill(); } else { ctx.lineWidth = Math.max(1.5, half * 0.18); ctx.strokeStyle = style.color; ctx.stroke(); }
    if (s.vulnerable === false) {
      // protected: a pale dashed shell around the body
      ctx.beginPath(); ctx.arc(x, y, half * 1.55, 0, TAU);
      ctx.setLineDash([3, 3]); ctx.lineWidth = 1.5; ctx.strokeStyle = 'rgba(214,232,255,0.75)'; ctx.stroke(); ctx.setLineDash([]);
    }
    if (u && u.alive && typeof u.hp === 'number') {
      const frac = u.hp / Math.max(1, u.max_hp || u.hp || 1);
      hpBar(ctx, x, y + half * (core ? 1.2 : 1.1) + 2, Math.max(core ? 26 : 18, half * 2.4), 3, frac, s.vulnerable === false ? '#aeb9c6' : null);
      if (u.target && opts.posOf) {
        const t = opts.posOf(u.target);
        if (t) {
          ctx.strokeStyle = `rgba(${style.rgb},0.55)`; ctx.lineWidth = 1; ctx.setLineDash([2, 3]);
          ctx.beginPath(); ctx.moveTo(x, y); ctx.lineTo(t[0], t[1]); ctx.stroke(); ctx.setLineDash([]);
        }
      }
    }
    if (opts.selected === s.id) {
      ctx.strokeStyle = '#ffffff'; ctx.lineWidth = 1.5; ctx.setLineDash([4, 3]); ctx.lineDashOffset = -g.time * 14;
      ctx.beginPath(); ctx.arc(x, y, half * 1.8, 0, TAU); ctx.stroke(); ctx.setLineDash([]);
    }
    ctx.restore();
  }
}

/** Minions: small team marks, ranged ones as diamonds; a super minion is larger with a white rim. */
export function drawMinion(g, st, u, x, y, alpha, selected) {
  const { ctx, cs } = g;
  const style = teamStyle(st.teamIndex(u.team));
  const big = u.kit === 'minion_super';
  const r = Math.max(2, Math.min(5, cs * 0.2)) * (big ? 1.7 : 1);
  const kit = st.kits[u.kit] || {};
  const basic = (kit.abilities || []).find((a) => a.basic);
  const ranged = basic && basic.range > 2;
  ctx.save();
  ctx.globalAlpha = alpha * (u.alive === false ? 0.35 : 1);
  ctx.beginPath();
  if (ranged) { ctx.moveTo(x, y - r * 1.25); ctx.lineTo(x + r * 1.25, y); ctx.lineTo(x, y + r * 1.25); ctx.lineTo(x - r * 1.25, y); ctx.closePath(); } else ctx.arc(x, y, r, 0, TAU);
  ctx.fillStyle = style.solid ? style.color : '#0c1117';
  ctx.fill();
  ctx.lineWidth = style.solid ? 1 : 1.5;
  ctx.strokeStyle = style.solid ? 'rgba(5,7,10,0.9)' : style.color;
  ctx.stroke();
  const frac = (u.hp || 0) / Math.max(1, u.max_hp || 1);
  if (big) { ctx.strokeStyle = '#ffffff'; ctx.lineWidth = 1.25; ctx.beginPath(); ctx.arc(x, y, r + 1.5, 0, TAU); ctx.stroke(); }
  if (u.alive !== false && frac < 0.99 && cs >= 12) hpBar(ctx, x, y - r - 4, Math.max(8, r * 2.6), 2, frac);
  if (selected) { ctx.strokeStyle = '#fff'; ctx.lineWidth = 1.25; ctx.beginPath(); ctx.arc(x, y, r + 4, 0, TAU); ctx.stroke(); }
  ctx.restore();
}

/** Neutral camps (claw) and the warden (crown). */
export function drawNeutral(g, st, u, x, y, alpha, selected) {
  const { ctx, cs } = g;
  const boss = (st.kits[u.kit] || {}).shape === 'crown' || u.kit === 'boss';
  const r = boss ? Math.max(8, cs * 0.6) : Math.max(4.5, cs * 0.34);
  const color = boss ? WARDEN : '#aab4c0';
  ctx.save();
  ctx.globalAlpha = alpha * (u.alive === false ? 0.35 : 1);
  ctx.beginPath();
  if (boss) {
    // crown: a base bar with three points
    ctx.moveTo(x - r, y + r * 0.6); ctx.lineTo(x - r, y - r * 0.2); ctx.lineTo(x - r * 0.5, y + r * 0.15); ctx.lineTo(x, y - r * 0.75);
    ctx.lineTo(x + r * 0.5, y + r * 0.15); ctx.lineTo(x + r, y - r * 0.2); ctx.lineTo(x + r, y + r * 0.6); ctx.closePath();
  } else {
    ctx.moveTo(x, y - r); ctx.lineTo(x + r, y); ctx.lineTo(x, y + r); ctx.lineTo(x - r, y); ctx.closePath();
  }
  ctx.fillStyle = '#12161c';
  ctx.fill();
  ctx.lineWidth = boss ? 2.25 : 1.5;
  ctx.strokeStyle = color;
  ctx.stroke();
  if (u.alive !== false) hpBar(ctx, x, y - r - 5, Math.max(boss ? 22 : 12, r * 2.2), boss ? 3 : 2, (u.hp || 0) / Math.max(1, u.max_hp || 1), boss ? WARDEN : null);
  if (boss && cs >= 9) text(ctx, ((st.kits[u.kit] || {}).name || 'Warden').toUpperCase(), x, y + r + 7, 9, WARDEN, 'center', 700);
  const site = boss ? null : ((st.match || {}).neutral_sites || []).find((s) => s.camp && String(u.id).startsWith(s.id + '.'));
  if (site && cs >= 11 && !/[b-e]$/.test(u.id)) text(ctx, (st.kits[u.kit] || {}).name || site.camp, x, y + r + 7, 9, THEME.dim, 'center', 600);
  if (selected) { ctx.strokeStyle = '#fff'; ctx.lineWidth = 1.25; ctx.setLineDash([4, 3]); ctx.beginPath(); ctx.arc(x, y, r + 5, 0, TAU); ctx.stroke(); }
  ctx.restore();
}

/** Extra marks on a hero: warden buff aura (under), id, level, item pips and recall channel. */
export function drawHeroAura(g, st, u, x, y, buffs) {
  if (!buffs || !(buffs[u.team] > 0) || !u.alive) return;
  const { ctx } = g;
  const r = Math.max(g.cs, HERO_MIN_CS) * 0.62;
  ctx.save();
  ctx.beginPath(); ctx.arc(x, y + 1, r, 0, TAU);
  ctx.fillStyle = `rgba(${WARDEN_RGB},0.16)`;
  ctx.fill();
  ctx.strokeStyle = `rgba(${WARDEN_RGB},0.7)`;
  ctx.lineWidth = 1;
  ctx.stroke();
  ctx.restore();
}

export function drawHeroDecor(g, st, u, x, y, opts = {}) {
  const { ctx } = g;
  const cs = Math.max(g.cs, HERO_MIN_CS);
  const style = teamStyle(st.teamIndex(u.team));
  ctx.save();
  ctx.globalAlpha = opts.alpha ?? 1;
  if (!u.alive) {
    if (typeof u.respawn_in === 'number' && u.respawn_in > 0) text(ctx, `${u.id} ${fmtTime(u.respawn_in).replace(' ', '')}`, x, y + cs * 0.45, 9, THEME.dim, 'center', 600);
    ctx.restore();
    return;
  }
  // id under the body; level badge to the upper left
  if (g.cs < 20) text(ctx, u.id, x, y + cs * 0.66, Math.max(9, Math.round(cs * 0.5)), style.color);
  if (typeof u.level === 'number') {
    const bx = x - cs * 0.56;
    const by = y - cs * 0.18;
    ctx.beginPath(); ctx.arc(bx, by, 6, 0, TAU);
    ctx.fillStyle = '#0a0d11'; ctx.fill();
    ctx.lineWidth = 1; ctx.strokeStyle = 'rgba(255,255,255,0.7)'; ctx.stroke();
    ctx.font = `700 9px ${THEME.mono}`;
    ctx.textAlign = 'center'; ctx.textBaseline = 'middle'; ctx.fillStyle = '#f2f5f8';
    ctx.fillText(String(u.level), bx, by + 0.5);
  }
  const slots = (st.match && st.match.max_item_slots) || 0;
  if (slots && Array.isArray(u.items)) {
    const s = 3.5;
    const x0 = x + cs * 0.48;
    for (let i = 0; i < slots; i++) {
      const py = y - cs * 0.22 + i * (s + 1.5);
      ctx.fillStyle = i < u.items.length ? '#f2e3a0' : 'rgba(5,7,10,0.8)';
      ctx.fillRect(x0, py, s, s);
      ctx.strokeStyle = 'rgba(242,227,160,0.6)'; ctx.lineWidth = 0.75; ctx.strokeRect(x0 + 0.5, py + 0.5, s - 1, s - 1);
    }
  }
  if (typeof u.recall_left === 'number' && u.recall_left > 0) {
    const total = (st.match && st.match.rules && st.match.rules.recall && st.match.rules.recall.channel_ticks) || 40;
    const frac = 1 - u.recall_left / total;
    ctx.strokeStyle = '#9ad0ff'; ctx.lineWidth = 2;
    ctx.beginPath(); ctx.arc(x, y + cs * 0.08, cs * 0.6, -Math.PI / 2, -Math.PI / 2 + TAU * frac); ctx.stroke();
    if (opts.labels) opts.labels.add({ text: 'recall', x, y: y - cs * 0.78, color: '#9ad0ff', pri: 1, size: 10 });
  }
  ctx.restore();
}

/** Projectiles flying toward a unit: a bright head with a short tail back along the flight line. */
export function drawMatchProjectiles(g, st, a, b, t, posOf) {
  const { ctx, cs } = g;
  const prev = new Map(((a && a.projectiles) || []).map((p) => [p.id, p]));
  for (const p of (b || a).projectiles || []) {
    if (!p.pos) continue;
    const q = prev.get(p.id);
    const x = g.px(q ? q.pos[0] + (p.pos[0] - q.pos[0]) * t : p.pos[0]);
    const y = g.py(q ? q.pos[1] + (p.pos[1] - q.pos[1]) * t : p.pos[1]);
    const to = posOf(p.target);
    let dx = 0; let dy = 0;
    if (to) { const d = Math.hypot(to[0] - x, to[1] - y) || 1; dx = (to[0] - x) / d; dy = (to[1] - y) / d; }
    const tower = typeof p.src === 'string' && /t_|_core/.test(p.src);
    const style = teamStyle(st.teamIndex(p.team));
    const tail = Math.max(5, cs * (tower ? 0.9 : 0.6));
    ctx.save();
    ctx.lineCap = 'round';
    ctx.strokeStyle = `rgba(${style.rgb},0.8)`;
    ctx.lineWidth = tower ? 2.5 : 1.5;
    ctx.beginPath(); ctx.moveTo(x, y); ctx.lineTo(x - dx * tail, y - dy * tail); ctx.stroke();
    ctx.fillStyle = tower ? '#ffffff' : '#e8edf3';
    ctx.beginPath(); ctx.arc(x, y, tower ? 2.5 : 1.6, 0, TAU); ctx.fill();
    ctx.restore();
  }
}

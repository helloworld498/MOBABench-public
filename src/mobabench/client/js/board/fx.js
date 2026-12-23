// Event-driven effects. Stateless: every effect is a pure function of the event and its age
// in ticks (playhead tick - event tick), so scrubbing and stepping show the right picture.
// Shapes (lines, rings) are drawn under the units; text goes through a Labels collector that
// de-overlaps and caps labels, so a crowded fight stays readable. Unknown events are ignored.
import { THEME, teamStyle } from '../theme.js';

const TAU = Math.PI * 2;
export const FX_SPAN = 10; // ticks an effect may live
const titled = (s) => String(s || '').replace(/_/g, ' ');

/** Collects floating labels, then draws them highest priority first, nudging overlaps apart. */
export class Labels {
  constructor() { this.items = []; }

  add(item) { if (item && item.text && (item.alpha ?? 1) > 0.05) this.items.push(item); }

  flush(ctx) {
    const placed = [];
    const perAnchor = new Map();
    this.items.sort((p, q) => (q.pri || 0) - (p.pri || 0));
    for (const it of this.items) {
      const key = Math.round(it.x / 8) + ':' + Math.round(it.y / 8);
      const n = perAnchor.get(key) || 0;
      if (n >= 2) continue; // at most two labels per spot
      const size = it.size || 11;
      ctx.font = `700 ${size}px ${THEME.font}`;
      const w = ctx.measureText(it.text).width + 6;
      const h = size + 3;
      let spot = null;
      for (const dy of [0, -h, h, -2 * h, 2 * h]) {
        const box = { x0: it.x - w / 2, x1: it.x + w / 2, y0: it.y + dy - h / 2, y1: it.y + dy + h / 2 };
        if (!placed.some((b) => b.x0 < box.x1 && box.x0 < b.x1 && b.y0 < box.y1 && box.y0 < b.y1)) { spot = box; break; }
      }
      if (!spot) continue;
      placed.push(spot);
      perAnchor.set(key, n + 1);
      ctx.save();
      ctx.globalAlpha = Math.max(0, Math.min(1, it.alpha ?? 1));
      ctx.textAlign = 'center';
      ctx.textBaseline = 'middle';
      ctx.lineWidth = 3;
      ctx.lineJoin = 'round';
      ctx.strokeStyle = 'rgba(5,7,10,0.92)';
      const cy = (spot.y0 + spot.y1) / 2;
      ctx.strokeText(it.text, it.x, cy);
      ctx.fillStyle = it.color || '#ffffff';
      ctx.fillText(it.text, it.x, cy);
      ctx.restore();
    }
    this.items = [];
  }
}

function ring(ctx, x, y, r, color, width, alpha, dash) {
  if (r <= 0 || alpha <= 0) return;
  ctx.save();
  ctx.globalAlpha = Math.min(1, alpha);
  ctx.strokeStyle = color;
  ctx.lineWidth = width;
  if (dash) ctx.setLineDash(dash);
  ctx.beginPath(); ctx.arc(x, y, r, 0, TAU); ctx.stroke();
  ctx.restore();
}

function line(ctx, s, d, color, width, alpha) {
  ctx.save();
  ctx.globalAlpha = Math.max(0, Math.min(1, alpha));
  ctx.strokeStyle = color;
  ctx.lineWidth = width;
  ctx.lineCap = 'round';
  ctx.beginPath(); ctx.moveTo(s[0], s[1]); ctx.lineTo(d[0], d[1]); ctx.stroke();
  ctx.restore();
}

/** Synthetic "became seen" events from spectator `seen_by` flips, skipping ones the frame already reports. */
export function spottedEvents(scenes, k) {
  if (k < 1 || !scenes[k] || !scenes[k - 1]) return [];
  const out = [];
  const reported = new Set(scenes[k].events.filter((e) => e.type === 'sighted').map((e) => e.unit + '|' + e.team));
  for (const u of scenes[k].units) {
    if (!Array.isArray(u.seen_by) || !u.alive || (u.kind && u.kind !== 'hero')) continue;
    const before = scenes[k - 1].byId.get(u.id);
    const was = (before && before.seen_by) || [];
    for (const team of u.seen_by) {
      if (!was.includes(team) && !reported.has(u.id + '|' + team)) out.push({ type: 'sighted', unit: u.id, team, tick: scenes[k].tick, synthetic: true });
    }
  }
  return out;
}

/**
 * info: { posOf(id) -> [px,py]|null, teamOf(id), objectiveCenter(id) -> [px,py]|null, viewerTeam,
 *         isBasic(srcId, ability), isMinor(id) (minions and other non-hero small fry), labels: Labels }
 */
export function drawEventFx(g, st, ev, age, info) {
  const { ctx, cs } = g;
  const R = Math.max(cs, 12); // effect radius unit: stays visible on large maps
  const size = Math.max(10, Math.min(13, Math.round(cs * 0.34)));
  const fade = (life) => 1 - age / life;
  const colorOf = (id) => teamStyle(st.teamIndex(info.teamOf(id))).color;
  const L = (text, p, dy, color, life, pri, sz) => {
    if (age < life) info.labels.add({ text, x: p[0], y: p[1] + dy, color, alpha: fade(life) * 2, pri, size: sz || size });
  };
  switch (ev.type) {
    case 'attack_hit': {
      if (info.isMinor(ev.src)) return;
      const s = info.posOf(ev.src);
      const d = info.posOf(ev.dst);
      if (!d) return;
      const basic = info.isBasic(ev.src, ev.ability);
      if (s && age < 3) line(ctx, s, d, colorOf(ev.src), basic ? 1.25 : 2.5, fade(3) * 0.9);
      if (age < 2) { ctx.save(); ctx.globalAlpha = fade(2); ctx.fillStyle = '#ffffff'; ctx.beginPath(); ctx.arc(d[0], d[1], Math.max(2, R * 0.12), 0, TAU); ctx.fill(); ctx.restore(); }
      if (!basic && ev.amount !== undefined) L('-' + ev.amount, d, -R * (0.75 + age * 0.04), '#ffd0c8', 8, 2);
      return;
    }
    case 'heal': {
      const d = info.posOf(ev.dst);
      if (!d) return;
      if (age < 5) ring(ctx, d[0], d[1], R * (0.85 - age * 0.04), THEME.ok, 1.5, fade(5));
      L('+' + (ev.amount ?? ''), d, -R * 0.75, THEME.ok, 8, 2);
      return;
    }
    case 'shield': {
      const d = info.posOf(ev.dst);
      if (d && age < 6) ring(ctx, d[0], d[1], R * (0.95 - age * 0.04), THEME.shield, 2, fade(6));
      return;
    }
    case 'cast': {
      if (info.isBasic(ev.src, ev.ability) || info.isMinor(ev.src)) return; // the hit shows basic attacks
      const s = info.posOf(ev.src);
      const color = colorOf(ev.src);
      if (Array.isArray(ev.from) && Array.isArray(ev.to) && age < 5) {
        line(ctx, [g.px(ev.from[0]), g.py(ev.from[1])], [g.px(ev.to[0]), g.py(ev.to[1])], color, Math.max(3, cs * 0.25), fade(5) * 0.8);
      }
      if (Array.isArray(ev.target) && age < 5) {
        const x = g.px(ev.target[0]);
        const y = g.py(ev.target[1]);
        const k = R * 0.25;
        ctx.save();
        ctx.globalAlpha = fade(5);
        ctx.strokeStyle = color;
        ctx.lineWidth = 2;
        ctx.beginPath(); ctx.moveTo(x - k, y - k); ctx.lineTo(x + k, y + k); ctx.moveTo(x + k, y - k); ctx.lineTo(x - k, y + k); ctx.stroke();
        ctx.restore();
      }
      const at = Array.isArray(ev.to) ? [g.px(ev.to[0]), g.py(ev.to[1])] : s;
      if (!at) return;
      if (age < 5) ring(ctx, at[0], at[1], R * (0.66 + age * 0.06), color, 1.5, fade(5));
      L(titled(ev.ability), at, -R * 0.95, '#ffffff', 7, 3);
      return;
    }
    case 'stun': {
      const d = info.posOf(ev.dst);
      if (!d || age >= 6) return;
      ctx.save();
      ctx.globalAlpha = fade(6);
      ctx.strokeStyle = THEME.stun;
      ctx.lineWidth = 1.5;
      ctx.beginPath();
      for (let i = 0; i < 8; i++) {
        const a = (i * TAU) / 8 + 0.2;
        const r0 = R * (0.66 + age * 0.02);
        const r1 = R * (0.85 + age * 0.04);
        ctx.moveTo(d[0] + Math.cos(a) * r0, d[1] + Math.sin(a) * r0);
        ctx.lineTo(d[0] + Math.cos(a) * r1, d[1] + Math.sin(a) * r1);
      }
      ctx.stroke();
      ctx.restore();
      return;
    }
    case 'interrupt': {
      if (ev.ability === 'attack' && ev.cause === 'order') return; // re-ordering a swing is routine
      const p = info.posOf(ev.unit);
      if (p) L(ev.ability === 'recall' ? 'recall broken' : 'interrupted', p, -R * 0.95, THEME.warn, 8, 2);
      return;
    }
    case 'death': {
      const p = info.posOf(ev.unit);
      if (!p) return;
      if (info.isMinor(ev.unit)) { if (age < 4) ring(ctx, p[0], p[1], Math.max(3, R * (0.2 + age * 0.06)), colorOf(ev.unit), 1, fade(4) * 0.7); return; }
      ring(ctx, p[0], p[1], R * (0.55 + age * 0.09), colorOf(ev.unit), 2.5, fade(FX_SPAN));
      L('DOWN', p, -R * 0.95, '#ffffff', FX_SPAN, 4);
      return;
    }
    case 'reveal': {
      // attackers are re-revealed every tick they act: a brief thin ring, never a label
      if (info.isMinor(ev.unit) || (st.isMatch && !st.isHero(ev.unit)) || age >= 3) return;
      const p = info.posOf(ev.unit);
      if (p) ring(ctx, p[0], p[1], R * 0.72, teamStyle(st.teamIndex(ev.team)).color, 1, fade(3) * 0.6, [2, 3]);
      return;
    }
    case 'sighted': {
      if (info.isMinor(ev.unit) || (st.isMatch && !st.isHero(ev.unit))) return;
      const p = Array.isArray(ev.pos) && !info.posOf(ev.unit) ? [g.px(ev.pos[0]), g.py(ev.pos[1])] : info.posOf(ev.unit);
      if (!p || age >= 7) return;
      const color = teamStyle(st.teamIndex(ev.team)).color;
      const k = age / 7;
      ring(ctx, p[0], p[1], R * (1.5 - 0.75 * k), color, 2, 1 - k * 0.6);
      const own = info.viewerTeam && info.teamOf(ev.unit) === info.viewerTeam;
      const text = info.viewerTeam && !own ? 'sighted' : 'spotted';
      L(text, p, R * 0.95, color, 6, 1, size - 1);
      return;
    }
    case 'lost_sight': {
      if (info.isMinor(ev.unit)) return;
      const p = info.posOf(ev.unit);
      if (p && age < 5) ring(ctx, p[0], p[1], R * (0.7 + age * 0.08), teamStyle(st.teamIndex(ev.team)).color, 1, fade(5) * 0.7, [3, 4]);
      return;
    }
    case 'objective_owner': {
      const p = info.objectiveCenter(ev.objective);
      if (!p) return;
      const color = teamStyle(st.teamIndex(ev.owner)).color;
      ring(ctx, p[0], p[1], R * (1.2 + age * 0.3), color, 3, fade(FX_SPAN));
      L(ev.owner ? 'CAPTURED' : 'NEUTRALISED', p, -R * 2.2, color, FX_SPAN, 5, size + 1);
      return;
    }
    case 'target_lost': {
      const p = info.posOf(ev.unit);
      if (p) L('target lost', p, -R * 0.95, THEME.warn, 8, 1);
      return;
    }
    // ---- lane-match events ----
    case 'structure_destroyed': {
      const p = info.posOf(ev.unit);
      if (!p) return;
      const color = colorOf(ev.unit) || '#fff';
      ring(ctx, p[0], p[1], R * (0.8 + age * 0.35), color, 3, fade(FX_SPAN));
      ring(ctx, p[0], p[1], R * (0.4 + age * 0.2), '#ffffff', 1.5, fade(FX_SPAN));
      L(ev.kind === 'core' ? 'CORE DESTROYED' : ev.kind === 'inhibitor' ? 'INHIBITOR DOWN' : 'TOWER DOWN', p, -R * 1.4, '#ffffff', FX_SPAN, 6, size + 1);
      return;
    }
    case 'structure_restored': {
      const p = info.posOf(ev.unit);
      if (!p) return;
      ring(ctx, p[0], p[1], R * (1.8 - age * 0.1), colorOf(ev.unit) || '#fff', 3, fade(FX_SPAN));
      L('INHIBITOR RESTORED', p, -R * 1.4, '#ffffff', FX_SPAN, 6, size + 1);
      return;
    }
    case 'level_up': {
      const p = info.posOf(ev.unit);
      if (p) L('level ' + ev.level, p, -R * 1.0, '#f2e3a0', 8, 1, size - 1);
      return;
    }
    case 'respawn':
    case 'recall': {
      const to = Array.isArray(ev.to) ? ev.to : ev.pos;
      if (!Array.isArray(to) || age >= 6) return;
      ring(ctx, g.px(to[0]), g.py(to[1]), R * (0.9 - age * 0.08), ev.type === 'recall' ? '#9ad0ff' : colorOf(ev.unit), 1.5, fade(6));
      return;
    }
    case 'ward_placed': {
      if (!Array.isArray(ev.pos) || age >= 6) return;
      ring(ctx, g.px(ev.pos[0]), g.py(ev.pos[1]), R * (0.3 + age * 0.12), colorOf(ev.unit), 1.5, fade(6));
      return;
    }
    case 'item_used': {
      const to = ev.target && info.posOf(ev.target);
      if (!to || age >= 6) return;
      ring(ctx, to[0], to[1], R * (1.4 - age * 0.15), '#ffd166', 3, fade(6));
      L('CULL', to, -R * 1.4, '#ffd166', 6, 4, size);
      return;
    }
    case 'camp_cleared': {
      const p = info.objectiveCenter(ev.camp);
      if (!p || !ev.team || age >= 8) return;
      ring(ctx, p[0], p[1], R * (0.6 + age * 0.15), teamStyle(st.teamIndex(ev.team)).color, 2, fade(8));
      return;
    }
    case 'objective_spawned':
    case 'objective_taken': {
      const p = info.objectiveCenter(ev.objective);
      if (!p) return;
      const taken = ev.type === 'objective_taken';
      const color = taken ? teamStyle(st.teamIndex(ev.team)).color : '#cdb4ff';
      ring(ctx, p[0], p[1], R * (1 + age * 0.3), color, 3, fade(FX_SPAN));
      const name = String(ev.objective).replace(/_\d+$/, '').toUpperCase();
      L(taken ? `${name} TAKEN: ${ev.team}` : `${name} AWAKE`, p, -R * 1.6, color, FX_SPAN, 5, size + 1);
      return;
    }
    case 'buy': {
      const p = info.posOf(ev.unit);
      if (p) L('+' + (info.itemName ? info.itemName(ev.item) : ev.item), p, R * 0.95, '#f2e3a0', 8, 1, size - 1);
      return;
    }
    default:
  }
}

// Unit silhouettes, bars, cooldown arcs, status marks and remembered-sighting ghosts.
// Shape comes from kit data (`shape`); nothing here knows a kit id.
import { THEME, teamStyle, hpColor } from '../theme.js';
import { fmtTime, atRank, rankOf } from '../util.js';

const TAU = Math.PI * 2;

function polygon(ctx, cx, cy, r, n, rot) {
  ctx.beginPath();
  for (let i = 0; i < n; i++) {
    const a = rot + (i * TAU) / n;
    const x = cx + Math.cos(a) * r;
    const y = cy + Math.sin(a) * r;
    if (i === 0) ctx.moveTo(x, y); else ctx.lineTo(x, y);
  }
  ctx.closePath();
}

function outline(ctx, cx, cy, r, n, radius) {
  ctx.beginPath();
  for (let i = 0; i < n; i++) {
    const a = -Math.PI / 2 + (i * TAU) / n;
    ctx.lineTo(cx + Math.cos(a) * r * radius(i), cy + Math.sin(a) * r * radius(i));
  }
  ctx.closePath();
}

/** Builds the silhouette path for a kit shape. Unknown shapes get an octagon. */
export function shapePath(ctx, shape, cx, cy, r) {
  switch (shape) {
    case 'square': polygon(ctx, cx, cy, r * 1.3, 4, Math.PI / 4); break;
    case 'triangle': polygon(ctx, cx, cy + r * 0.16, r * 1.34, 3, -Math.PI / 2); break;
    case 'diamond': polygon(ctx, cx, cy, r * 1.26, 4, 0); break;
    case 'hexagon': polygon(ctx, cx, cy, r * 1.14, 6, 0); break;
    case 'pentagon': polygon(ctx, cx, cy + r * 0.05, r * 1.18, 5, -Math.PI / 2); break;
    case 'circle': ctx.beginPath(); ctx.arc(cx, cy, r, 0, TAU); ctx.closePath(); break;
    case 'star': outline(ctx, cx, cy, r, 12, (i) => (i % 2 ? 0.82 : 1.3)); break;
    case 'fang': polygon(ctx, cx, cy - r * 0.16, r * 1.34, 3, Math.PI / 2); break;
    case 'scythe': ctx.beginPath(); ctx.arc(cx, cy, r * 1.15, -Math.PI * 0.35, Math.PI * 0.95); ctx.closePath(); break;
    default: polygon(ctx, cx, cy, r * 1.1, 8, Math.PI / 8);
  }
}

export function drawBody(ctx, shape, style, cx, cy, r, alpha = 1) {
  ctx.save();
  ctx.globalAlpha *= alpha;
  ctx.lineJoin = 'round';
  shapePath(ctx, shape, cx, cy, r);
  if (style.solid) {
    ctx.fillStyle = style.color;
    ctx.fill();
    ctx.lineWidth = Math.max(1.5, r * 0.16);
    ctx.strokeStyle = '#06080b';
    ctx.stroke();
    ctx.lineWidth = Math.max(1, r * 0.07);
    ctx.strokeStyle = 'rgba(255,255,255,0.55)';
    ctx.stroke();
  } else {
    ctx.fillStyle = '#0c1117';
    ctx.fill();
    ctx.lineWidth = Math.max(3, r * 0.42);
    ctx.strokeStyle = '#06080b';
    ctx.stroke();
    ctx.lineWidth = Math.max(2, r * 0.26);
    ctx.strokeStyle = style.color;
    ctx.stroke();
  }
  ctx.restore();
}

function cooldownArcs(g, st, u, x, y, r, known) {
  const { ctx } = g;
  const abilities = st.abilitiesOf(u).filter((a) => !a.basic);
  if (!abilities.length || g.cs < 14) return;
  const R = r * 1.42 + 2.5;
  const span = Math.min(2.6, 0.95 * abilities.length);
  const gap = 0.16;
  const each = (span - gap * (abilities.length - 1)) / abilities.length;
  let a0 = Math.PI / 2 + span / 2;
  ctx.lineCap = 'butt';
  ctx.lineWidth = Math.max(2, g.cs * 0.09);
  for (const ab of abilities) {
    const a1 = a0 - each;
    let frac = null;
    if (known) {
      const k = known[ab.id];
      if (k && k.basis === 'observed' && typeof k.ready_in_ticks === 'number') frac = 1 - Math.min(1, k.ready_in_ticks / Math.max(1, atRank(ab.cooldown_ticks, k.rank)));
    } else if (u.ranks && ab.slot && !u.ranks[ab.id]) frac = null; // not learned
    else if (u.cd && typeof u.cd[ab.id] === 'number') frac = 1 - Math.min(1, u.cd[ab.id] / Math.max(1, atRank(ab.cooldown_ticks, rankOf(u, ab.id))));
    ctx.beginPath();
    ctx.arc(x, y, R, a0, a1, true);
    if (frac === null) {
      ctx.setLineDash([2, 3]);
      ctx.strokeStyle = 'rgba(170,180,195,0.55)';
      ctx.stroke();
      ctx.setLineDash([]);
    } else {
      ctx.strokeStyle = 'rgba(0,0,0,0.75)';
      ctx.stroke();
      ctx.beginPath();
      ctx.arc(x, y, R, a0, a0 - each * Math.max(0.06, frac), true);
      ctx.strokeStyle = frac >= 1 ? '#f2f7ff' : THEME.warn;
      ctx.stroke();
    }
    a0 = a1 - gap;
  }
}

function bars(g, u, x, y) {
  const { ctx, cs } = g;
  const bw = cs * 0.86;
  const bh = Math.max(3, Math.round(cs * 0.13));
  const x0 = Math.round(x - bw / 2);
  const y0 = Math.round(y - cs * 0.5 + 1);
  const max = Math.max(1, u.max_hp || u.hp || 1);
  const frac = Math.max(0, Math.min(1, (u.hp || 0) / max));
  ctx.fillStyle = '#05070a';
  ctx.fillRect(x0 - 1, y0 - 1, bw + 2, bh + 2);
  ctx.fillStyle = hpColor(frac);
  ctx.fillRect(x0, y0, bw * frac, bh);
  const step = max / 250;
  if (bw / step >= 4) {
    ctx.fillStyle = 'rgba(0,0,0,0.6)';
    for (let i = 1; i < step; i++) ctx.fillRect(Math.round(x0 + (bw * i) / step), y0, 1, bh);
  }
  if (u.shield > 0) {
    const sf = Math.min(1, u.shield / max);
    ctx.fillStyle = THEME.shield;
    ctx.fillRect(x0, y0 - 1, bw * sf, Math.max(2, bh * 0.5));
    ctx.strokeStyle = 'rgba(255,255,255,0.9)';
    ctx.lineWidth = 1;
    ctx.strokeRect(x0 - 0.5, y0 - 1.5, bw + 1, bh + 2);
  }
}

function eye(ctx, x, y, s, color) {
  ctx.save();
  ctx.fillStyle = '#06080b';
  ctx.beginPath(); ctx.ellipse(x, y, s * 1.25, s * 0.85, 0, 0, TAU); ctx.fill();
  ctx.strokeStyle = color;
  ctx.lineWidth = 1.2;
  ctx.beginPath(); ctx.ellipse(x, y, s, s * 0.6, 0, 0, TAU); ctx.stroke();
  ctx.fillStyle = color;
  ctx.beginPath(); ctx.arc(x, y, s * 0.32, 0, TAU); ctx.fill();
  ctx.restore();
}

/**
 * opts: alpha, isYou, selected, known (enemy known_cooldowns map or null), showSeen (spectator),
 * targetPos ([px,py] of the action target, if resolvable), labels (a Labels collector for text).
 */
export function drawUnit(g, st, u, x, y, opts = {}) {
  const { ctx, cs, time } = g;
  const kit = st.kitOf(u) || {};
  const style = teamStyle(st.teamIndex(u.team));
  const r = cs * 0.37;
  const cy = y + cs * 0.08;
  ctx.save();
  ctx.globalAlpha = opts.alpha ?? 1;

  if (u.action && opts.targetPos) {
    const wind = u.action.windup_left || 0;
    ctx.save();
    ctx.strokeStyle = style.color;
    ctx.globalAlpha *= 0.8;
    ctx.lineWidth = wind > 0 ? 1.25 : 1.5;
    ctx.setLineDash(wind > 0 ? [4, 4] : []);
    ctx.lineDashOffset = -time * 24;
    ctx.beginPath(); ctx.moveTo(x, cy); ctx.lineTo(opts.targetPos[0], opts.targetPos[1]); ctx.stroke();
    ctx.setLineDash([]);
    if (wind > 0) {
      ctx.beginPath(); ctx.arc(opts.targetPos[0], opts.targetPos[1], cs * (0.22 + 0.08 * wind), 0, TAU); ctx.stroke();
    }
    ctx.restore();
  }

  if (opts.isYou) {
    const s = cs * 0.5 - 1;
    const k = cs * 0.2;
    ctx.strokeStyle = THEME.you;
    ctx.lineWidth = 1.5;
    ctx.beginPath();
    for (const [sx, sy] of [[-1, -1], [1, -1], [1, 1], [-1, 1]]) {
      ctx.moveTo(x + sx * s, y + sy * (s - k)); ctx.lineTo(x + sx * s, y + sy * s); ctx.lineTo(x + sx * (s - k), y + sy * s);
    }
    ctx.stroke();
  }

  drawBody(ctx, kit.shape, style, x, cy, r);

  if (u.stun > 0) {
    ctx.save();
    shapePath(ctx, kit.shape, x, cy, r);
    ctx.fillStyle = 'rgba(255,227,110,0.38)';
    ctx.fill();
    ctx.strokeStyle = THEME.stun;
    ctx.lineWidth = 2;
    ctx.setLineDash([3, 4]);
    ctx.lineDashOffset = time * 30;
    ctx.beginPath(); ctx.arc(x, cy, r * 1.32, 0, TAU); ctx.stroke();
    ctx.restore();
  }
  if (u.shield > 0) {
    ctx.strokeStyle = THEME.shield;
    ctx.lineWidth = 1.5;
    ctx.beginPath(); ctx.arc(x, cy, r * 1.25, 0, TAU); ctx.stroke();
  }
  if (u.action && (u.action.windup_left || 0) > 0) {
    ctx.strokeStyle = '#ffffff';
    ctx.lineWidth = 2;
    const a = time * 9;
    ctx.beginPath(); ctx.arc(x, cy, r * 0.62, a, a + 2.2); ctx.stroke();
  }
  if (cs >= 20 && u.id) {
    ctx.font = `700 ${Math.max(8, Math.round(cs * 0.34))}px ${THEME.font}`;
    ctx.textAlign = 'center';
    ctx.textBaseline = 'middle';
    ctx.fillStyle = style.solid ? style.ink : style.color;
    ctx.fillText(u.id, x, cy + (kit.shape === 'triangle' ? r * 0.3 : 0.5));
  }
  cooldownArcs(g, st, u, x, cy, r, opts.known);
  bars(g, u, x, y);
  if (u.slow > 0) {
    ctx.fillStyle = THEME.slow;
    const sx = x - cs * 0.4;
    const sy = y + cs * 0.3;
    ctx.beginPath(); ctx.moveTo(sx, sy); ctx.lineTo(sx + cs * 0.18, sy); ctx.lineTo(sx + cs * 0.09, sy + cs * 0.14); ctx.closePath(); ctx.fill();
  }
  const held = u.stun > 0 ? 'stun' : u.root > 0 ? 'root' : u.silence > 0 ? 'silence' : '';
  if (held && cs >= 18 && opts.labels) {
    opts.labels.add({ text: held, x, y: y + cs * 0.6, color: THEME.stun, pri: 2, size: Math.max(9, Math.round(cs * 0.28)) });
  }
  if (opts.showSeen && Array.isArray(u.seen_by)) {
    u.seen_by.forEach((team, i) => eye(ctx, x + cs * 0.47, y + cs * 0.02 + i * cs * 0.3, Math.max(3, cs * 0.14), teamStyle(st.teamIndex(team)).color));
  }
  if (opts.selected) {
    ctx.strokeStyle = '#ffffff';
    ctx.lineWidth = 1.5;
    ctx.setLineDash([5, 4]);
    ctx.lineDashOffset = -time * 14;
    ctx.beginPath(); ctx.arc(x, y, cs * 0.66, 0, TAU); ctx.stroke();
    ctx.setLineDash([]);
  }
  ctx.restore();
}

export function drawDead(g, st, u, x, y) {
  const { ctx, cs } = g;
  const style = teamStyle(st.teamIndex(u.team));
  const s = cs * 0.2;
  ctx.save();
  ctx.globalAlpha = 0.55;
  ctx.strokeStyle = '#06080b';
  ctx.lineWidth = 4;
  ctx.beginPath(); ctx.moveTo(x - s, y - s); ctx.lineTo(x + s, y + s); ctx.moveTo(x + s, y - s); ctx.lineTo(x - s, y + s); ctx.stroke();
  ctx.strokeStyle = style.color;
  ctx.lineWidth = 2;
  ctx.stroke();
  ctx.restore();
}

/** A remembered sighting: dashed, hollow, labelled with its age. Never looks like a live unit. */
export function drawGhost(g, st, m, tick, selected) {
  const { ctx, cs, time } = g;
  if (!m.last_seen_pos) return;
  const x = g.px(m.last_seen_pos[0]);
  const y = g.py(m.last_seen_pos[1]);
  const kit = st.kits[m.kit] || st.kitOf(m) || {};
  const style = teamStyle(st.teamIndex(m.team || st.unitTeam[m.id]));
  const r = cs * 0.37;
  ctx.save();
  shapePath(ctx, kit.shape, x, y + cs * 0.08, r);
  ctx.fillStyle = 'rgba(8,11,15,0.55)';
  ctx.fill();
  ctx.setLineDash([3, 3]);
  ctx.lineWidth = 1.5;
  ctx.strokeStyle = `rgba(${style.rgb},0.8)`;
  ctx.stroke();
  ctx.setLineDash([]);
  if (cs >= 16) {
    ctx.font = `700 ${Math.max(8, Math.round(cs * 0.34))}px ${THEME.font}`;
    ctx.textAlign = 'center';
    ctx.textBaseline = 'middle';
    ctx.fillStyle = `rgba(${style.rgb},0.85)`;
    ctx.fillText('?', x, y + cs * 0.09);
    const age = fmtTime(Math.max(0, tick - (m.last_seen_tick ?? tick))).replace(' ', '');
    const label = `${m.id} ${age} ago`;
    ctx.font = `600 ${Math.max(8, Math.round(cs * 0.3))}px ${THEME.font}`;
    const tw = ctx.measureText(label).width + 6;
    const ty = y + cs * 0.62;
    ctx.fillStyle = 'rgba(6,8,11,0.85)';
    ctx.fillRect(x - tw / 2, ty - cs * 0.19, tw, cs * 0.38);
    ctx.fillStyle = '#c4ccd6';
    ctx.fillText(label, x, ty + 0.5);
  }
  if (selected) {
    ctx.strokeStyle = '#ffffff';
    ctx.lineWidth = 1.5;
    ctx.setLineDash([5, 4]);
    ctx.lineDashOffset = -time * 14;
    ctx.beginPath(); ctx.arc(x, y, cs * 0.66, 0, TAU); ctx.stroke();
  }
  ctx.restore();
}

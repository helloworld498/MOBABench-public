// Player-facing overlays: route previews (cells come from the server's own pathing),
// waypoints, range rings, target reticles, active-order hints and observer highlights.
import { THEME } from '../theme.js';
import { fmtTime } from '../util.js';

const TAU = Math.PI * 2;

function pill(ctx, text, x, y, size, fg, bg) {
  ctx.save();
  ctx.font = `600 ${size}px ${THEME.font}`;
  const w = ctx.measureText(text).width + 10;
  const h = size + 7;
  ctx.fillStyle = bg;
  ctx.beginPath();
  if (ctx.roundRect) ctx.roundRect(x - w / 2, y - h / 2, w, h, 4); else ctx.rect(x - w / 2, y - h / 2, w, h);
  ctx.fill();
  ctx.fillStyle = fg;
  ctx.textAlign = 'center';
  ctx.textBaseline = 'middle';
  ctx.fillText(text, x, y + 0.5);
  ctx.restore();
}

function reticle(ctx, x, y, s, color, time) {
  const k = s * 0.45;
  ctx.save();
  ctx.translate(x, y);
  ctx.rotate(Math.sin(time * 2) * 0.12);
  ctx.strokeStyle = '#06080b';
  ctx.lineWidth = 4;
  for (let pass = 0; pass < 2; pass++) {
    ctx.beginPath();
    for (const [sx, sy] of [[-1, -1], [1, -1], [1, 1], [-1, 1]]) {
      ctx.moveTo(sx * s, sy * (s - k)); ctx.lineTo(sx * s, sy * s); ctx.lineTo(sx * (s - k), sy * s);
    }
    ctx.stroke();
    ctx.strokeStyle = color;
    ctx.lineWidth = 2;
  }
  ctx.restore();
}

export function drawRoutes(g, routes) {
  const { ctx, cs } = g;
  for (const r of routes || []) {
    const color = r.ok === false ? THEME.bad : r.draft ? '#ffffff' : 'rgba(255,255,255,0.6)';
    ctx.save();
    ctx.strokeStyle = color;
    ctx.fillStyle = color;
    ctx.lineJoin = 'round';
    ctx.lineCap = 'round';
    if (r.ok !== false && r.cells && r.cells.length && r.from) {
      ctx.lineWidth = Math.max(2, cs * 0.1);
      ctx.setLineDash([cs * 0.2, cs * 0.22]);
      ctx.beginPath();
      ctx.moveTo(g.px(r.from[0]), g.py(r.from[1]));
      for (const c of r.cells) ctx.lineTo(g.px(c[0]), g.py(c[1]));
      ctx.stroke();
      ctx.setLineDash([]);
    } else if (r.from && r.waypoints && r.waypoints.length) {
      // no server route (pending or rejected): straight hints between waypoints only
      ctx.lineWidth = 1;
      ctx.setLineDash([2, 5]);
      ctx.beginPath();
      ctx.moveTo(g.px(r.from[0]), g.py(r.from[1]));
      for (const c of r.waypoints) ctx.lineTo(g.px(c[0]), g.py(c[1]));
      ctx.stroke();
      ctx.setLineDash([]);
    }
    (r.waypoints || []).forEach((c, i) => {
      const x = g.px(c[0]);
      const y = g.py(c[1]);
      ctx.beginPath(); ctx.arc(x, y, Math.max(5, cs * 0.26), 0, TAU);
      ctx.fillStyle = '#0a0d11';
      ctx.fill();
      ctx.lineWidth = 1.5;
      ctx.strokeStyle = color;
      ctx.stroke();
      if (cs >= 16) {
        ctx.font = `700 ${Math.max(8, Math.round(cs * 0.3))}px ${THEME.font}`;
        ctx.textAlign = 'center'; ctx.textBaseline = 'middle';
        ctx.fillStyle = color;
        ctx.fillText(String(i + 1), x, y + 0.5);
      }
    });
    const end = r.waypoints && r.waypoints[r.waypoints.length - 1];
    if (end && (r.ticks !== undefined || r.reason)) {
      const text = r.ok === false ? String(r.reason || 'no route').replace(/_/g, ' ') : `${fmtTime(r.ticks)} / ${r.ticks} ticks`;
      pill(ctx, text, g.px(end[0]), g.py(end[1]) - cs * 0.75, Math.max(10, Math.round(cs * 0.36)), r.ok === false ? '#fff' : '#0a0d11', r.ok === false ? THEME.bad : '#f2f5f8');
    }
    ctx.restore();
  }
}

export function drawOverlay(g, st, ov, posOf) {
  const { ctx, cs, time } = g;
  if (ov.range && ov.range.r > 0) {
    const p = posOf(ov.range.unit);
    if (p) {
      ctx.save();
      ctx.beginPath(); ctx.arc(p[0], p[1], ov.range.r * cs, 0, TAU);
      ctx.fillStyle = 'rgba(255,255,255,0.045)';
      ctx.fill();
      ctx.setLineDash([6, 4]);
      ctx.lineDashOffset = -time * 10;
      ctx.lineWidth = 1.5;
      ctx.strokeStyle = 'rgba(255,255,255,0.85)';
      ctx.stroke();
      ctx.restore();
      if (ov.range.label) pill(ctx, ov.range.label, p[0], p[1] - ov.range.r * cs - 10, 11, '#0a0d11', '#f2f5f8');
    }
  }
  for (const h of ov.orderHints || []) {
    const from = posOf(h.unit);
    if (!from || !h.order) continue;
    const o = h.order;
    ctx.save();
    ctx.strokeStyle = 'rgba(255,255,255,0.5)';
    ctx.lineWidth = 1;
    ctx.setLineDash([2, 4]);
    if (o.kind === 'move' && Array.isArray(o.path)) {
      ctx.beginPath(); ctx.moveTo(from[0], from[1]);
      for (const c of o.path) ctx.lineTo(g.px(c[0]), g.py(c[1]));
      ctx.stroke();
      ctx.setLineDash([]);
      for (const c of o.path) { ctx.beginPath(); ctx.arc(g.px(c[0]), g.py(c[1]), Math.max(2.5, cs * 0.12), 0, TAU); ctx.stroke(); }
    } else if (o.target !== undefined && o.target !== null) {
      const to = Array.isArray(o.target) ? [g.px(o.target[0]), g.py(o.target[1])] : posOf(o.target);
      if (to) { ctx.beginPath(); ctx.moveTo(from[0], from[1]); ctx.lineTo(to[0], to[1]); ctx.stroke(); }
    }
    ctx.restore();
  }
  for (const a of ov.assignments || []) {
    const x = g.px(a.cell[0]);
    const y = g.py(a.cell[1]);
    const k = Math.max(5, cs * 0.3) * (a.you ? 1.4 : 1);
    ctx.save();
    ctx.strokeStyle = a.you ? '#ffffff' : 'rgba(255,255,255,0.7)';
    ctx.lineWidth = a.you ? 2 : 1.5;
    if (!a.you && a.label) ctx.setLineDash([3, 2]);
    ctx.beginPath(); ctx.moveTo(x, y - k); ctx.lineTo(x + k, y); ctx.lineTo(x, y + k); ctx.lineTo(x - k, y); ctx.closePath(); ctx.stroke();
    ctx.restore();
    if (a.label) pill(ctx, a.you ? 'your post' : a.label + ' post', x, y - k - 8, 10, '#0a0d11', a.you ? '#ffffff' : 'rgba(242,245,248,0.75)');
  }
  for (const t of ov.targets || []) {
    const p = t.cell ? [g.px(t.cell[0]), g.py(t.cell[1])] : posOf(t.unit);
    if (!p) continue;
    reticle(ctx, p[0], p[1], cs * 0.56, t.color || '#ffffff', time);
    if (t.label) pill(ctx, t.label, p[0], p[1] - cs * 0.95, Math.max(10, Math.round(cs * 0.36)), '#0a0d11', '#f2f5f8');
  }
  for (const h of ov.highlights || []) {
    const p = h.cell ? [g.px(h.cell[0]), g.py(h.cell[1])] : posOf(h.unit || h.structure);
    if (!p) continue;
    const pulse = 0.5 + 0.5 * Math.sin(time * 4);
    ctx.save();
    ctx.strokeStyle = THEME.changed;
    ctx.lineWidth = 2.5;
    ctx.beginPath(); ctx.arc(p[0], p[1], cs * (0.85 + 0.15 * pulse), 0, TAU); ctx.stroke();
    ctx.globalAlpha = 0.45;
    ctx.lineWidth = 1.5;
    ctx.beginPath(); ctx.arc(p[0], p[1], cs * (1.2 + 0.2 * pulse), 0, TAU); ctx.stroke();
    ctx.restore();
    pill(ctx, h.label || 'CHANGED', p[0], p[1] - cs * 1.45, 10, '#1a0514', THEME.changed);
  }
  if (ov.hover) {
    ctx.save();
    ctx.strokeStyle = ov.hoverColor || 'rgba(255,255,255,0.55)';
    ctx.lineWidth = 1;
    ctx.strokeRect(g.ox + ov.hover[0] * cs + 0.5, g.oy + ov.hover[1] * cs + 0.5, cs - 1, cs - 1);
    ctx.restore();
  }
}

/** Marks where a highlighted thing is missing in this world (e.g. a structure absent in variant B). */
export function drawAbsent(g, items) {
  const { ctx, cs } = g;
  for (const h of items || []) {
    if (!h.cell) continue;
    const x = g.px(h.cell[0]);
    const y = g.py(h.cell[1]);
    ctx.save();
    ctx.strokeStyle = THEME.changed;
    ctx.setLineDash([3, 3]);
    ctx.lineWidth = 1.5;
    ctx.strokeRect(x - cs * 0.42, y - cs * 0.42, cs * 0.84, cs * 0.84);
    ctx.restore();
    pill(ctx, h.label || 'ABSENT HERE', x, y + cs * 0.95, 10, '#1a0514', THEME.changed); // below: the CHANGED pill sits above
  }
}

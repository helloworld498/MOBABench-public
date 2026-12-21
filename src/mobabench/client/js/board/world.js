// Non-unit world objects: objectives, structures, wards, fields, projectiles, trails.
// Everything is drawn from the payload; unknown types fall back to a generic marker.
import { THEME, teamStyle } from '../theme.js';
import { lerp } from '../util.js';

const TAU = Math.PI * 2;

function regionEdges(ctx, g, cells) {
  const set = new Set(cells.map((c) => c[0] + ',' + c[1]));
  const { cs } = g;
  ctx.beginPath();
  for (const [x, y] of cells) {
    const x0 = g.ox + x * cs;
    const y0 = g.oy + y * cs;
    if (!set.has(x + ',' + (y - 1))) { ctx.moveTo(x0, y0); ctx.lineTo(x0 + cs, y0); }
    if (!set.has(x + ',' + (y + 1))) { ctx.moveTo(x0, y0 + cs); ctx.lineTo(x0 + cs, y0 + cs); }
    if (!set.has(x - 1 + ',' + y)) { ctx.moveTo(x0, y0); ctx.lineTo(x0, y0 + cs); }
    if (!set.has(x + 1 + ',' + y)) { ctx.moveTo(x0 + cs, y0); ctx.lineTo(x0 + cs, y0 + cs); }
  }
}

export function drawObjectives(g, st, scene) {
  const { ctx, cs } = g;
  for (const o of scene.objectives) {
    const cells = o.cells || [];
    if (!cells.length) continue;
    const owner = teamStyle(st.teamIndex(o.owner));
    ctx.save();
    ctx.fillStyle = `rgba(${owner.rgb},${o.owner ? 0.13 : 0.06})`;
    for (const [x, y] of cells) ctx.fillRect(g.ox + x * cs, g.oy + y * cs, cs, cs);
    regionEdges(ctx, g, cells);
    ctx.lineWidth = 2;
    ctx.strokeStyle = owner.color;
    if (!o.owner) ctx.setLineDash([5, 4]);
    ctx.stroke();
    ctx.setLineDash([]);
    // corner ticks make the region read as an objective even when crowded
    const xs = cells.map((c) => c[0]);
    const ys = cells.map((c) => c[1]);
    const x0 = g.ox + Math.min(...xs) * cs;
    const x1 = g.ox + (Math.max(...xs) + 1) * cs;
    const y0 = g.oy + Math.min(...ys) * cs;
    // capture progress: one thin bar per team above the region
    const cap = Math.max(1, o.capture_ticks || 1);
    const teams = Object.keys(o.progress || {});
    const bh = Math.max(3, Math.round(cs * 0.12));
    teams.forEach((team, i) => {
      const s = teamStyle(st.teamIndex(team));
      const y = y0 - (teams.length - i) * (bh + 2) - 2;
      ctx.fillStyle = 'rgba(5,7,10,0.85)';
      ctx.fillRect(x0, y, x1 - x0, bh);
      ctx.fillStyle = s.color;
      ctx.fillRect(x0, y, (x1 - x0) * Math.min(1, (o.progress[team] || 0) / cap), bh);
      if (!s.solid) { ctx.fillStyle = 'rgba(5,7,10,0.55)'; ctx.fillRect(x0 + 1, y + 1, Math.max(0, (x1 - x0) * Math.min(1, (o.progress[team] || 0) / cap) - 2), bh - 2); }
    });
    if (cs >= 16) {
      ctx.font = `600 ${Math.max(8, Math.round(cs * 0.32))}px ${THEME.font}`;
      ctx.textAlign = 'left';
      ctx.textBaseline = 'top';
      ctx.fillStyle = `rgba(${owner.rgb},0.9)`;
      ctx.fillText(String(o.id || o.type || '').toUpperCase(), x0 + 3, g.oy + (Math.max(...ys) + 1) * cs + 3);
    }
    ctx.restore();
  }
}

export function drawStructureRanges(g, st, scene) {
  const { ctx, cs } = g;
  for (const s of scene.structures) {
    if (!s.sight || !s.pos) continue;
    const style = teamStyle(st.teamIndex(s.team));
    ctx.save();
    ctx.beginPath();
    ctx.arc(g.px(s.pos[0]), g.py(s.pos[1]), s.sight * cs, 0, TAU);
    ctx.fillStyle = `rgba(${style.rgb},0.035)`;
    ctx.fill();
    ctx.setLineDash([2, 5]);
    ctx.lineWidth = 1.5;
    ctx.strokeStyle = `rgba(${style.rgb},0.6)`;
    ctx.stroke();
    ctx.restore();
  }
  for (const w of scene.wards) {
    if (!w.sight || !w.pos) continue;
    const style = teamStyle(st.teamIndex(w.team));
    ctx.save();
    ctx.beginPath();
    ctx.arc(g.px(w.pos[0]), g.py(w.pos[1]), w.sight * cs, 0, TAU);
    ctx.setLineDash([1, 5]);
    ctx.lineWidth = 1;
    ctx.strokeStyle = `rgba(${style.rgb},0.45)`;
    ctx.stroke();
    ctx.restore();
  }
}

export function drawStructures(g, st, scene) {
  const { ctx, cs, time } = g;
  for (const s of scene.structures) {
    if (!s.pos) continue;
    const style = teamStyle(st.teamIndex(s.team));
    const x = g.px(s.pos[0]);
    const y = g.py(s.pos[1]);
    const r = cs * 0.36;
    ctx.save();
    ctx.lineJoin = 'miter';
    if (s.type === 'watchtower') {
      // a mast seen from above: square plinth, crossed stays, sweeping sight line
      ctx.fillStyle = '#0a0d11';
      ctx.fillRect(x - r, y - r, r * 2, r * 2);
      ctx.strokeStyle = style.color;
      ctx.lineWidth = Math.max(1.5, cs * 0.08);
      ctx.strokeRect(x - r, y - r, r * 2, r * 2);
      ctx.lineWidth = 1;
      ctx.beginPath();
      ctx.moveTo(x - r, y - r); ctx.lineTo(x + r, y + r); ctx.moveTo(x + r, y - r); ctx.lineTo(x - r, y + r);
      ctx.stroke();
      ctx.fillStyle = style.color;
      ctx.beginPath(); ctx.arc(x, y, r * 0.36, 0, TAU); ctx.fill();
      const a = time * 0.9;
      ctx.strokeStyle = `rgba(${style.rgb},0.5)`;
      ctx.lineWidth = 1.5;
      ctx.beginPath(); ctx.moveTo(x, y); ctx.lineTo(x + Math.cos(a) * cs * 0.9, y + Math.sin(a) * cs * 0.9); ctx.stroke();
    } else {
      ctx.fillStyle = '#0a0d11';
      ctx.strokeStyle = style.color;
      ctx.lineWidth = 2;
      ctx.beginPath(); ctx.rect(x - r, y - r, r * 2, r * 2); ctx.fill(); ctx.stroke();
      if (cs >= 16) {
        ctx.font = `700 ${Math.round(cs * 0.36)}px ${THEME.font}`;
        ctx.textAlign = 'center'; ctx.textBaseline = 'middle';
        ctx.fillStyle = style.color;
        ctx.fillText(String(s.type || '?').charAt(0).toUpperCase(), x, y + 1);
      }
    }
    ctx.restore();
  }
  for (const w of scene.wards) {
    if (!w.pos) continue;
    const style = teamStyle(st.teamIndex(w.team));
    const x = g.px(w.pos[0]);
    const y = g.py(w.pos[1]);
    const r = cs * 0.2;
    ctx.save();
    ctx.fillStyle = '#0a0d11';
    ctx.strokeStyle = style.color;
    ctx.lineWidth = 1.5;
    ctx.beginPath(); ctx.moveTo(x, y - r); ctx.lineTo(x + r, y); ctx.lineTo(x, y + r); ctx.lineTo(x - r, y); ctx.closePath();
    ctx.fill(); ctx.stroke();
    ctx.fillStyle = style.color;
    ctx.beginPath(); ctx.arc(x, y, r * 0.3, 0, TAU); ctx.fill();
    ctx.restore();
  }
}

export function drawFields(g, st, scene) {
  const { ctx, cs, time } = g;
  for (const f of scene.fields) {
    if (!f.center) continue;
    const style = teamStyle(st.teamIndex(f.team));
    const tone = f.kind === 'slow' ? THEME.fieldSlow : THEME.fieldDamage;
    const x = g.px(f.center[0]);
    const y = g.py(f.center[1]);
    const R = (f.radius || 1) * cs;
    const arming = (f.armed_in || 0) > 0;
    ctx.save();
    ctx.beginPath(); ctx.arc(x, y, R, 0, TAU);
    ctx.fillStyle = `rgba(${tone},${arming ? 0.08 + 0.05 * Math.sin(time * 10) : 0.2})`;
    ctx.fill();
    ctx.lineWidth = 2;
    ctx.strokeStyle = style.color;
    if (arming) { ctx.setLineDash([6, 5]); ctx.lineDashOffset = -time * 20; }
    ctx.stroke();
    ctx.setLineDash([]);
    if (arming) {
      // closing ring: reaches the centre when the field arms
      ctx.beginPath(); ctx.arc(x, y, R * Math.min(1, f.armed_in / 12), 0, TAU);
      ctx.strokeStyle = `rgba(${tone},0.9)`;
      ctx.lineWidth = 1.5;
      ctx.stroke();
    } else if (f.kind === 'slow') {
      ctx.strokeStyle = `rgba(${tone},0.5)`;
      ctx.lineWidth = 1;
      for (const k of [0.35, 0.68]) { ctx.beginPath(); ctx.arc(x, y, R * k, 0, TAU); ctx.stroke(); }
    }
    if (cs >= 16) {
      ctx.font = `600 ${Math.max(8, Math.round(cs * 0.3))}px ${THEME.font}`;
      ctx.textAlign = 'center'; ctx.textBaseline = 'middle';
      ctx.fillStyle = `rgba(${tone},0.95)`;
      const label = arming ? `${f.kind || 'field'} in ${(f.armed_in / 10).toFixed(1)}s` : `${f.kind || 'field'} ${((f.ticks_left || 0) / 10).toFixed(1)}s`;
      ctx.fillText(label, x, y - R - cs * 0.2);
    }
    ctx.restore();
  }
}

export function drawProjectiles(g, st, a, b, t) {
  const { ctx, cs } = g;
  const prev = new Map((a ? a.projectiles : []).map((p) => [p.id, p]));
  for (const p of (b || a).projectiles) {
    if (!p.pos) continue;
    const q = prev.get(p.id);
    const px = q ? lerp(q.pos[0], p.pos[0], t) : p.pos[0];
    const py = q ? lerp(q.pos[1], p.pos[1], t) : p.pos[1];
    const style = teamStyle(st.teamIndex(p.team));
    const x = g.px(px);
    const y = g.py(py);
    const d = p.dir || [0, 0];
    ctx.save();
    ctx.strokeStyle = `rgba(${style.rgb},0.75)`;
    ctx.lineWidth = Math.max(2, cs * 0.1);
    ctx.lineCap = 'round';
    ctx.beginPath(); ctx.moveTo(x, y); ctx.lineTo(x - d[0] * cs * 0.8, y - d[1] * cs * 0.8); ctx.stroke();
    ctx.fillStyle = '#ffffff';
    ctx.beginPath(); ctx.arc(x, y, Math.max(2, cs * 0.11), 0, TAU); ctx.fill();
    ctx.restore();
  }
}

/** Where visible units were during the last window (from obs.trail). */
export function drawTrails(g, st, scene) {
  if (!scene.trail) return;
  const { ctx, cs } = g;
  ctx.save();
  for (const [id, pts] of Object.entries(scene.trail)) {
    if (!Array.isArray(pts) || pts.length < 2) continue;
    const style = teamStyle(st.teamIndex(st.unitTeam[id]));
    ctx.fillStyle = `rgba(${style.rgb},0.5)`;
    let last = null;
    for (const p of pts) {
      if (!p || (last && last[0] === p[0] && last[1] === p[1])) continue;
      ctx.beginPath(); ctx.arc(g.px(p[0]), g.py(p[1]), Math.max(1.5, cs * 0.07), 0, TAU); ctx.fill();
      last = p;
    }
  }
  ctx.restore();
}

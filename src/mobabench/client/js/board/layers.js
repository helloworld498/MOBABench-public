// Cached raster layers: terrain (floor texture + walls) and fog (one layer per vision bitmap).
import { THEME } from '../theme.js';

function hash(x, y, salt) {
  let n = (x * 374761393 + y * 668265263 + salt * 2147483647) | 0;
  n = (n ^ (n >>> 13)) * 1274126177;
  return ((n ^ (n >>> 16)) >>> 0) / 4294967295;
}

function makeCanvas(w, h, dpr) {
  const c = document.createElement('canvas');
  c.width = Math.max(1, Math.round(w * dpr));
  c.height = Math.max(1, Math.round(h * dpr));
  const ctx = c.getContext('2d');
  ctx.scale(dpr, dpr);
  return [c, ctx];
}

/** Brush: a green tint with blades of grass, so that a patch reads as cover at every zoom. */
function drawBrush(ctx, st, cs) {
  for (let y = 0; y < st.h; y++) {
    for (let x = 0; x < st.w; x++) {
      if (!st.isBrush(x, y)) continue;
      ctx.fillStyle = 'rgba(62,122,74,0.55)';
      ctx.fillRect(x * cs, y * cs, cs, cs);
      ctx.lineWidth = Math.max(1, cs * 0.07);
      for (let k = 0; k < (cs >= 9 ? 6 : 3); k++) {
        const px = (x + 0.1 + 0.8 * hash(x, y, 40 + k)) * cs;
        const py = (y + 0.55 + 0.4 * hash(x, y, 50 + k)) * cs;
        const lean = (hash(x, y, 60 + k) - 0.5) * cs * 0.3;
        ctx.strokeStyle = k % 2 ? 'rgba(132,196,120,0.75)' : 'rgba(34,82,48,0.9)';
        ctx.beginPath();
        ctx.moveTo(px, py);
        ctx.lineTo(px + lean, py - cs * 0.45);
        ctx.stroke();
      }
    }
  }
}

export function buildTerrain(st, cs, dpr) {
  const [canvas, ctx] = makeCanvas(st.w * cs, st.h * cs, dpr);
  const [fr, fg, fb] = THEME.floor;
  for (let y = 0; y < st.h; y++) {
    for (let x = 0; x < st.w; x++) {
      if (st.isWall(x, y)) continue;
      const v = Math.round((hash(x, y, 1) - 0.5) * 7);
      ctx.fillStyle = `rgb(${fr + v},${fg + v},${fb + v})`;
      ctx.fillRect(x * cs, y * cs, cs, cs);
      if (cs >= 12) {
        // sparse specks: a quiet, deterministic ground texture
        for (let k = 0; k < 3; k++) {
          const px = x * cs + hash(x, y, 10 + k) * cs;
          const py = y * cs + hash(x, y, 20 + k) * cs;
          ctx.fillStyle = hash(x, y, 30 + k) > 0.5 ? 'rgba(255,255,255,0.035)' : 'rgba(0,0,0,0.16)';
          ctx.fillRect(px, py, Math.max(1, cs * 0.05), Math.max(1, cs * 0.05));
        }
      }
    }
  }
  // grid: hairlines, slightly stronger every 4 cells for distance reading
  for (let x = 0; x <= st.w; x++) {
    ctx.fillStyle = x % 4 === 0 ? 'rgba(255,255,255,0.065)' : THEME.grid;
    ctx.fillRect(Math.round(x * cs) - 0.5, 0, 1, st.h * cs);
  }
  for (let y = 0; y <= st.h; y++) {
    ctx.fillStyle = y % 4 === 0 ? 'rgba(255,255,255,0.065)' : THEME.grid;
    ctx.fillRect(0, Math.round(y * cs) - 0.5, st.w * cs, 1);
  }
  drawBrush(ctx, st, cs);
  // shadows cast onto the floor south of walls
  const sh = cs * 0.28;
  for (let y = 0; y < st.h; y++) {
    for (let x = 0; x < st.w; x++) {
      if (st.isWall(x, y) || !st.isWall(x, y - 1) || y === 0) continue;
      const grad = ctx.createLinearGradient(0, y * cs, 0, y * cs + sh);
      grad.addColorStop(0, 'rgba(0,0,0,0.42)');
      grad.addColorStop(1, 'rgba(0,0,0,0)');
      ctx.fillStyle = grad;
      ctx.fillRect(x * cs, y * cs, cs, sh);
    }
  }
  // walls: flat top, darker south face, bright rim against open floor
  const face = Math.max(2, Math.round(cs * 0.16));
  const rim = Math.max(1, Math.round(cs * 0.06));
  for (let y = 0; y < st.h; y++) {
    for (let x = 0; x < st.w; x++) {
      if (!st.isWall(x, y)) continue;
      const X = x * cs;
      const Y = y * cs;
      ctx.fillStyle = THEME.wallTop;
      ctx.fillRect(X, Y, cs, cs);
      if ((x + y) % 2 === 0) { ctx.fillStyle = 'rgba(255,255,255,0.025)'; ctx.fillRect(X, Y, cs, cs); }
      const open = (dx, dy) => x + dx >= 0 && y + dy >= 0 && x + dx < st.w && y + dy < st.h && !st.isWall(x + dx, y + dy);
      if (open(0, 1)) { ctx.fillStyle = THEME.wallFace; ctx.fillRect(X, Y + cs - face, cs, face); }
      ctx.fillStyle = THEME.wallRim;
      if (open(0, -1)) ctx.fillRect(X, Y, cs, rim);
      if (open(-1, 0)) ctx.fillRect(X, Y, rim, cs);
      if (open(1, 0)) ctx.fillRect(X + cs - rim, Y, rim, cs);
      if (open(0, 1)) ctx.fillRect(X, Y + cs - face - rim, cs, rim);
    }
  }
  return canvas;
}

let hatchPattern = null;
function hatch(ctx) {
  if (!hatchPattern) {
    const c = document.createElement('canvas');
    c.width = 7; c.height = 7;
    const p = c.getContext('2d');
    p.strokeStyle = THEME.fogHatch;
    p.lineWidth = 1;
    p.beginPath();
    p.moveTo(-1, 8); p.lineTo(8, -1);
    p.moveTo(-1, 1); p.lineTo(1, -1);
    p.moveTo(6, 8); p.lineTo(8, 6);
    p.stroke();
    hatchPattern = c;
  }
  return ctx.createPattern(hatchPattern, 'repeat');
}

/** Fog layers keyed by the decoded bitmap object (decodeBitmap interns them by hex string). */
export class FogCache {
  constructor() { this.map = new Map(); this.key = ''; }

  get(bits, st, cs, dpr) {
    const key = `${st.w}x${st.h}@${cs}@${dpr}`;
    if (key !== this.key) { this.map.clear(); this.key = key; }
    let layer = this.map.get(bits);
    if (layer) return layer;
    const [canvas, ctx] = makeCanvas(st.w * cs, st.h * cs, dpr);
    ctx.fillStyle = THEME.fog;
    for (let y = 0; y < st.h; y++) {
      let run = -1;
      for (let x = 0; x <= st.w; x++) {
        const dark = x < st.w && !bits[y * st.w + x];
        if (dark && run < 0) run = x;
        if (!dark && run >= 0) { ctx.fillRect(run * cs, y * cs, (x - run) * cs, cs); run = -1; }
      }
    }
    ctx.globalCompositeOperation = 'source-atop';
    ctx.fillStyle = hatch(ctx);
    ctx.fillRect(0, 0, st.w * cs, st.h * cs);
    ctx.globalCompositeOperation = 'source-over';
    // crisp boundary between seen and unseen cells
    ctx.fillStyle = THEME.fogEdge;
    for (let y = 0; y < st.h; y++) {
      for (let x = 0; x < st.w; x++) {
        if (!bits[y * st.w + x]) continue;
        if (x + 1 < st.w && !bits[y * st.w + x + 1]) ctx.fillRect((x + 1) * cs - 0.5, y * cs, 1, cs);
        if (x > 0 && !bits[y * st.w + x - 1]) ctx.fillRect(x * cs - 0.5, y * cs, 1, cs);
        if (y + 1 < st.h && !bits[(y + 1) * st.w + x]) ctx.fillRect(x * cs, (y + 1) * cs - 0.5, cs, 1);
        if (y > 0 && !bits[(y - 1) * st.w + x]) ctx.fillRect(x * cs, y * cs - 0.5, cs, 1);
      }
    }
    if (this.map.size > 24) this.map.delete(this.map.keys().next().value);
    this.map.set(bits, canvas);
    return canvas;
  }
}

/** Outline of a vision area (spectator view), as a Path2D in board pixels, cached per bitmap. */
const outlineCache = new WeakMap();
export function visionOutline(bits, st, cs, inset) {
  const key = `${cs}:${inset}`;
  let entry = outlineCache.get(bits);
  if (entry && entry.key === key) return entry.path;
  const path = new Path2D();
  const at = (x, y) => x >= 0 && y >= 0 && x < st.w && y < st.h && bits[y * st.w + x] === 1;
  for (let y = 0; y < st.h; y++) {
    for (let x = 0; x < st.w; x++) {
      if (!at(x, y)) continue;
      const x0 = x * cs;
      const y0 = y * cs;
      if (!at(x, y - 1)) { path.moveTo(x0, y0 + inset); path.lineTo(x0 + cs, y0 + inset); }
      if (!at(x, y + 1)) { path.moveTo(x0, y0 + cs - inset); path.lineTo(x0 + cs, y0 + cs - inset); }
      if (!at(x - 1, y)) { path.moveTo(x0 + inset, y0); path.lineTo(x0 + inset, y0 + cs); }
      if (!at(x + 1, y)) { path.moveTo(x0 + cs - inset, y0); path.lineTo(x0 + cs - inset, y0 + cs); }
    }
  }
  entry = { key, path };
  outlineCache.set(bits, entry);
  return path;
}

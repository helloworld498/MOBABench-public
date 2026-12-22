// The tactical board: one canvas, scaled from the map size, drawn from a timeline of scenes.
// It renders only what the scenes contain; which scenes it gets (team view or spectator)
// is decided by the mode, so hidden information never reaches this file in PLAY.
// Camera: fit-to-map by default; wheel zooms around the cursor, drag pans, `follow` tracks a unit.
import { THEME, teamStyle } from '../theme.js';
import { clamp, lerp } from '../util.js';
import { visionBits } from '../scene.js';
import { buildTerrain, FogCache, visionOutline } from './layers.js';
import { drawUnit, drawDead, drawGhost } from './units.js';
import { drawObjectives, drawStructureRanges, drawStructures, drawFields, drawProjectiles, drawTrails } from './world.js';
import { drawEventFx, spottedEvents, FX_SPAN, Labels } from './fx.js';
import { drawRoutes, drawOverlay, drawAbsent } from './overlay.js';
import { drawMatchGround, drawMatchStructures, drawMinion, drawNeutral, drawHeroAura, drawHeroDecor, drawMatchProjectiles, heroG } from './match.js';

const MAX_CS = 44;
const PICK_ORDER = { hero: 0, tower: 1, inhibitor: 1, core: 1, neutral: 2, minion: 3 };

export class Board {
  constructor(host) {
    this.host = host;
    this.canvas = document.createElement('canvas');
    this.canvas.className = 'board-canvas';
    host.append(this.canvas);
    this.ctx = this.canvas.getContext('2d');
    this.st = null;
    this.scenes = [];
    this.playhead = 0;
    this.fxTime = 0;
    this.view = { fogTeam: null, outlines: true };
    this.overlay = {};
    this.selected = null;
    this.hover = null;
    this.cs = 0; this.ox = 0; this.oy = 0; this.W = 0; this.H = 0; this.dpr = 1; this.fitCs = 0;
    this.zoom = 1; this.center = null; this.follow = null;
    this.terrain = null;
    this.fog = new FogCache();
    this.labels = new Labels();
    this.spotCache = [];
    this.pos = new Map();
    this.onClick = null;
    this.onHover = null;
    this.onCamera = null;
    this.alive = true;

    this.ro = new ResizeObserver(() => this.layout());
    this.ro.observe(host);
    let drag = null;
    this.canvas.addEventListener('mousedown', (ev) => {
      if (ev.button === 0) { drag = { x: ev.clientX, y: ev.clientY, moved: false, shift: ev.shiftKey }; return; }
      const pick = this.pickAt(ev);
      if (pick && this.onClick) this.onClick({ ...pick, button: ev.button, shift: ev.shiftKey });
    });
    window.addEventListener('mouseup', (ev) => {
      if (!drag || ev.button !== 0) return;
      const d = drag;
      drag = null;
      if (d.moved) return;
      const pick = this.pickAt(ev);
      if (pick && this.onClick) this.onClick({ ...pick, button: 0, shift: d.shift });
    });
    this.canvas.addEventListener('contextmenu', (ev) => ev.preventDefault());
    this.canvas.addEventListener('mousemove', (ev) => {
      if (drag && (ev.buttons & 1)) {
        const dx = ev.clientX - drag.x;
        const dy = ev.clientY - drag.y;
        if (!drag.moved && Math.hypot(dx, dy) < 5) return;
        if (!drag.moved && this.zoom <= 1 && !this.follow) return; // nothing to pan at fit
        drag.moved = true;
        drag.x = ev.clientX; drag.y = ev.clientY;
        this.panBy(dx, dy);
        return;
      }
      const cell = this.cellAt(ev);
      const changed = (cell && cell.join()) !== (this.hover && this.hover.join());
      this.hover = cell;
      if (changed && this.onHover) this.onHover(cell ? this.pickAt(ev) : null);
    });
    this.canvas.addEventListener('mouseleave', () => { this.hover = null; if (this.onHover) this.onHover(null); });
    this.canvas.addEventListener('wheel', (ev) => {
      if (!this.st) return;
      ev.preventDefault();
      const r = this.canvas.getBoundingClientRect();
      this.zoomAt(ev.deltaY < 0 ? 1.25 : 0.8, ev.clientX - r.left, ev.clientY - r.top);
    }, { passive: false });
    const loop = (now) => {
      if (!this.alive) return;
      if (this.host.offsetParent !== null) this.render(now);
      requestAnimationFrame(loop);
    };
    requestAnimationFrame(loop);
  }

  destroy() { this.alive = false; this.ro.disconnect(); this.canvas.remove(); }

  setStatic(st) {
    const same = this.st && st && this.st.w === st.w && this.st.h === st.h && this.st.raw.map === st.raw.map;
    this.st = st;
    this.terrain = null;
    if (!same) this.resetCamera(true);
    this.layout();
  }

  setTimeline(scenes) {
    this.scenes = scenes || [];
    this.spotCache = [];
    this.playhead = clamp(this.playhead, 0, Math.max(0, this.scenes.length - 1));
  }

  setPlayhead(p, fxTime) {
    this.playhead = clamp(p, 0, Math.max(0, this.scenes.length - 1));
    this.fxTime = fxTime === undefined ? this.playhead : fxTime;
  }

  current() { return this.scenes[Math.round(clamp(this.playhead, 0, Math.max(0, this.scenes.length - 1)))] || null; }

  // ---- camera ----
  resetCamera(quiet) { this.zoom = 1; this.center = null; this.follow = null; if (!quiet && this.onCamera) this.onCamera(); }

  setFollow(id) { this.follow = id || null; if (id && this.zoom < 2) this.zoom = 2.5; if (this.onCamera) this.onCamera(); }

  zoomAt(factor, mx, my) {
    if (!this.st || !this.cs) return;
    const before = [(mx - this.ox) / this.cs, (my - this.oy) / this.cs];
    this.zoom = clamp(this.zoom * factor, 1, MAX_CS / Math.max(1, this.fitCs));
    if (this.zoom <= 1.001) { this.zoom = 1; if (!this.follow) this.center = null; if (this.onCamera) this.onCamera(); return; }
    const cs = this.csFor(this.zoom);
    // keep the cell under the cursor where it is
    const cx = before[0] - (mx - this.W / 2) / cs;
    const cy = before[1] - (my - this.H / 2) / cs;
    if (!this.follow) this.center = [cx, cy];
    if (this.onCamera) this.onCamera();
  }

  panBy(dx, dy) {
    if (!this.cs) return;
    this.follow = null;
    const c = this.center || this.fitCenter();
    this.center = [c[0] - dx / this.cs, c[1] - dy / this.cs];
    if (this.onCamera) this.onCamera();
  }

  fitCenter() {
    const b = this.st.bounds || [0, 0, this.st.w - 1, this.st.h - 1];
    return [(b[0] + b[2] + 1) / 2, (b[1] + b[3] + 1) / 2];
  }

  csFor(zoom) { return clamp(Math.round(this.fitCs * zoom), 3, MAX_CS); }

  layout() {
    const W = this.host.clientWidth;
    const H = this.host.clientHeight;
    const dpr = window.devicePixelRatio || 1;
    if (!W || !H) return;
    if (W !== this.W || H !== this.H || dpr !== this.dpr) {
      this.W = W; this.H = H; this.dpr = dpr;
      this.canvas.width = Math.round(W * dpr);
      this.canvas.height = Math.round(H * dpr);
      this.canvas.style.width = W + 'px';
      this.canvas.style.height = H + 'px';
    }
    if (!this.st) return;
    const pad = 6;
    const b = this.st.bounds || [0, 0, this.st.w - 1, this.st.h - 1];
    this.fitCs = Math.max(3, Math.floor(Math.min((W - pad * 2) / (b[2] - b[0] + 1), (H - pad * 2) / (b[3] - b[1] + 1))));
    this.place();
  }

  /** Sets cs/ox/oy from zoom and centre (or the followed unit). */
  place(followPos) {
    if (!this.st || !this.fitCs) return;
    const cs = this.zoom <= 1 ? this.fitCs : this.csFor(this.zoom);
    if (cs !== this.cs) { this.cs = cs; this.terrain = null; }
    const c = followPos || (this.zoom > 1 && this.center) || this.fitCenter();
    this.ox = Math.round(this.W / 2 - c[0] * cs);
    this.oy = Math.round(this.H / 2 - c[1] * cs);
  }

  cellAt(ev) {
    if (!this.st || !this.cs) return null;
    const r = this.canvas.getBoundingClientRect();
    const x = Math.floor((ev.clientX - r.left - this.ox) / this.cs);
    const y = Math.floor((ev.clientY - r.top - this.oy) / this.cs);
    return x >= 0 && y >= 0 && x < this.st.w && y < this.st.h ? [x, y] : null;
  }

  pickAt(ev) {
    const cell = this.cellAt(ev);
    if (!cell) return null;
    if (!this.st.isMatch) return this.pick(cell);
    const r = this.canvas.getBoundingClientRect();
    const mx = ev.clientX - r.left;
    const my = ev.clientY - r.top;
    const scene = this.current();
    const out = { cell, unit: null, ghost: null, structure: null };
    if (!scene) return out;
    const reach = Math.max(this.cs * 0.75, 10);
    let best = null;
    for (const u of scene.units) {
      const p = this.pos.get(u.id);
      if (!p) continue;
      const d = Math.hypot(p[0] - mx, p[1] - my);
      if (d > reach * (u.kind === 'core' ? 1.4 : 1)) continue;
      const score = (PICK_ORDER[u.kind || 'hero'] ?? 2) * 1000 + (u.alive ? 0 : 500) + d;
      if (!best || score < best.score) best = { u, score };
    }
    out.unit = best ? best.u : null;
    out.structure = scene.structures.find((s) => s.pos && Math.hypot(this.ox + (s.pos[0] + 0.5) * this.cs - mx, this.oy + (s.pos[1] + 0.5) * this.cs - my) < reach * 1.3) || null;
    out.ghost = scene.remembered.find((m) => m.last_seen_pos && m.last_seen_pos[0] === cell[0] && m.last_seen_pos[1] === cell[1]) || null;
    return out;
  }

  pick(cell) {
    const scene = this.current();
    const out = { cell, unit: null, ghost: null, structure: null };
    if (!scene) return out;
    const at = (p) => p && p[0] === cell[0] && p[1] === cell[1];
    out.unit = scene.units.find((u) => u.alive && at(u.pos)) || scene.units.find((u) => at(u.pos)) || null;
    out.ghost = scene.remembered.find((m) => at(m.last_seen_pos)) || null;
    out.structure = scene.structures.find((s) => at(s.pos)) || null;
    return out;
  }

  spotted(k) {
    if (this.spotCache[k] === undefined) this.spotCache[k] = spottedEvents(this.scenes, k);
    return this.spotCache[k];
  }

  /** Tick at a fractional playhead; past the last frame it extrapolates (effect tails). */
  tickAt(p) {
    const n = this.scenes.length;
    if (p <= n - 1) {
      const i = Math.floor(p);
      const b = this.scenes[Math.min(n - 1, i + 1)];
      return lerp(this.scenes[i].tick, b.tick, p - i);
    }
    const step = n > 1 ? Math.max(1, this.scenes[n - 1].tick - this.scenes[n - 2].tick) : 1;
    return this.scenes[n - 1].tick + (p - (n - 1)) * step;
  }

  render(now) {
    const { ctx, st } = this;
    ctx.setTransform(this.dpr, 0, 0, this.dpr, 0, 0);
    ctx.fillStyle = THEME.bg;
    ctx.fillRect(0, 0, this.W, this.H);
    const n = this.scenes.length;
    if (!st || !n || !this.fitCs) {
      ctx.fillStyle = THEME.dim;
      ctx.font = `13px ${THEME.font}`;
      ctx.textAlign = 'center';
      ctx.fillText(this.placeholder || 'No encounter loaded', this.W / 2, this.H / 2);
      return;
    }
    const p = clamp(this.playhead, 0, n - 1);
    const i = Math.min(n - 1, Math.floor(p));
    const t = p - i;
    const a = this.scenes[i];
    const b = this.scenes[Math.min(n - 1, i + 1)];
    let followPos = null;
    if (this.follow) {
      const ua = a.byId.get(this.follow);
      const ub = b.byId.get(this.follow) || ua;
      if (ua && ua.pos) followPos = [lerp(ua.pos[0], ub.pos[0], t) + 0.5, lerp(ua.pos[1], ub.pos[1], t) + 0.5];
    }
    this.place(followPos);
    const cs = this.cs;
    const match = !!st.isMatch;
    const g = {
      ctx, cs, ox: this.ox, oy: this.oy, time: now / 1000,
      px: (x) => this.ox + (x + 0.5) * cs,
      py: (y) => this.oy + (y + 0.5) * cs,
    };
    if (!this.terrain) this.terrain = buildTerrain(st, cs, this.dpr);
    ctx.drawImage(this.terrain, this.ox, this.oy, st.w * cs, st.h * cs);
    const tickNow = lerp(a.tick, b.tick, t);
    if (match) drawMatchGround(g, st, a, tickNow); else drawStructureRanges(g, st, a);

    const fogScene = t >= 0.5 ? b : a;
    if (this.view.fogTeam) {
      const bits = visionBits(fogScene, this.view.fogTeam, st);
      if (bits) ctx.drawImage(this.fog.get(bits, st, cs, this.dpr), this.ox, this.oy, st.w * cs, st.h * cs);
    } else if (this.view.outlines) {
      ctx.save();
      ctx.translate(this.ox, this.oy);
      st.teams.forEach((team, k) => {
        const bits = visionBits(fogScene, team, st);
        if (!bits) return;
        const style = teamStyle(k);
        ctx.strokeStyle = `rgba(${style.rgb},${match ? 0.32 : 0.5})`;
        ctx.lineWidth = match ? 1 : 1.25;
        if (!style.solid) ctx.setLineDash([4, 3]); else ctx.setLineDash([]);
        ctx.stroke(visionOutline(bits, st, cs, 1.5 + k * 2.5));
      });
      ctx.restore();
    }

    drawObjectives(g, st, a);
    drawFields(g, st, a);
    drawTrails(g, st, a);
    if (match) {
      // wards (and their sight) via the shared helpers; structures come later with hp
      drawStructureRanges(g, st, { structures: [], wards: a.wards });
      drawStructures(g, st, { structures: [], wards: a.wards });
    } else drawStructures(g, st, a);
    drawAbsent(g, this.overlay.absent);
    for (const m of fogScene.remembered) drawGhost(g, st, m, tickNow, this.selected === 'ghost:' + m.id);
    drawRoutes(g, this.overlay.routes);

    // positions: state from the earlier frame, position interpolated toward the later one
    this.pos.clear();
    const draws = [];
    const seen = new Set();
    for (const ub of b.units) {
      seen.add(ub.id);
      const ua = a.byId.get(ub.id);
      if (ua) draws.push({ u: ua, x: lerp(ua.pos[0], ub.pos[0], t), y: lerp(ua.pos[1], ub.pos[1], t), alpha: 1 });
      else draws.push({ u: ub, x: ub.pos[0], y: ub.pos[1], alpha: t });
    }
    for (const ua of a.units) if (!seen.has(ua.id)) draws.push({ u: ua, x: ua.pos[0], y: ua.pos[1], alpha: 1 - t });
    for (const d of draws) { d.sx = g.px(d.x); d.sy = g.py(d.y); if (d.alpha > 0) this.pos.set(d.u.id, [d.sx, d.sy]); }
    for (const s of a.structures) if (s.pos && !this.pos.has(s.id)) this.pos.set(s.id, [g.px(s.pos[0]), g.py(s.pos[1])]);
    const posOf = (id) => this.pos.get(id) || null;

    this.drawFx(g, st, posOf);
    if (match) drawMatchStructures(g, st, a, { selected: this.selected, posOf });

    draws.sort((m, k) => m.y - k.y);
    const buffs = match && a.match ? a.match.buffs : null;
    for (const d of draws) {
      if (d.alpha <= 0) continue;
      const kind = d.u.kind;
      if (kind === 'tower' || kind === 'inhibitor' || kind === 'core') continue;
      if (kind === 'minion') { drawMinion(g, st, d.u, d.sx, d.sy, d.alpha, this.selected === d.u.id); continue; }
      if (kind === 'neutral') { drawNeutral(g, st, d.u, d.sx, d.sy, d.alpha, this.selected === d.u.id); continue; }
    }
    const hg = match ? heroG(g) : g;
    for (const d of draws) {
      const kind = d.u.kind;
      if (d.alpha <= 0 || (kind && kind !== 'hero')) continue;
      if (!d.u.alive) { drawDead(hg, st, d.u, d.sx, d.sy); if (match) drawHeroDecor(g, st, d.u, d.sx, d.sy, { alpha: d.alpha }); continue; }
      const act = d.u.action;
      let targetPos = null;
      if (act && act.target !== undefined && act.target !== null) {
        targetPos = Array.isArray(act.target) ? [g.px(act.target[0]), g.py(act.target[1])] : posOf(act.target);
      }
      if (match) drawHeroAura(g, st, d.u, d.sx, d.sy, buffs);
      drawUnit(hg, st, d.u, d.sx, d.sy, {
        alpha: d.alpha,
        isYou: st.yourUnit === d.u.id,
        selected: this.selected === d.u.id,
        known: d.u.cd ? null : d.u.known_cooldowns || {},
        showSeen: !this.view.fogTeam,
        targetPos,
        labels: this.labels,
      });
      if (match) drawHeroDecor(g, st, d.u, d.sx, d.sy, { alpha: d.alpha, labels: this.labels });
    }
    if (match) drawMatchProjectiles(g, st, a, b, t, posOf); else drawProjectiles(g, st, a, b, t);
    this.labels.flush(ctx);
    drawOverlay(g, st, { ...this.overlay, hover: this.hover }, posOf);
  }

  /** Effects of events within FX_SPAN ticks of the effect clock: shapes now, labels later. */
  drawFx(g, st, posOf) {
    const n = this.scenes.length;
    const fx = clamp(this.fxTime, 0, n - 1 + FX_SPAN);
    const fxTick = this.tickAt(fx);
    const minor = (id) => {
      if (!st.isMatch || !id) return false;
      if (st.isHero(id)) return false;
      const u = this.scenes[Math.min(n - 1, Math.floor(fx))].byId.get(id);
      return u ? u.kind === 'minion' : /m\d/.test(id);
    };
    const isBasic = (src, ability) => {
      if (ability === 'attack') return true;
      const kitId = st.unitKit[src] || ((this.current() || { byId: new Map() }).byId.get(src) || {}).kit;
      const kit = st.kits[kitId];
      const ab = kit && (kit.abilities || []).find((x) => x.id === ability);
      return !!(ab && ab.basic);
    };
    const sitePos = (id) => {
      const s = st.match && (st.match.neutral_sites || []).find((x) => x.id === id);
      return s ? [g.px(s.pos[0]), g.py(s.pos[1])] : null;
    };
    for (let k = Math.min(n - 1, Math.ceil(fx)); k >= 0; k--) {
      const scene = this.scenes[k];
      if (scene.tick < fxTick - FX_SPAN) break;
      const before = this.scenes[k - 1];
      const info = {
        viewerTeam: this.view.fogTeam,
        labels: this.labels,
        isMinor: minor,
        isBasic,
        itemName: (id) => (st.items[id] && st.items[id].name) || id,
        teamOf: (id) => st.unitTeam[id] || (scene.byId.get(id) || (before && before.byId.get(id)) || scene.structures.find((x) => x.id === id) || {}).team,
        posOf: (id) => {
          const live = posOf(id);
          if (live) return live;
          const u = scene.byId.get(id) || (before && before.byId.get(id));
          if (u && u.pos) return [g.px(u.pos[0]), g.py(u.pos[1])];
          const s = scene.structures.find((x) => x.id === id);
          return s && s.pos ? [g.px(s.pos[0]), g.py(s.pos[1])] : null;
        },
        objectiveCenter: (id) => {
          if (st.isMatch) return sitePos(id);
          const o = scene.objectives.find((x) => x.id === id) || scene.objectives[0];
          if (!o || !o.cells || !o.cells.length) return null;
          const sx = o.cells.reduce((s, c) => s + c[0], 0) / o.cells.length;
          const sy = o.cells.reduce((s, c) => s + c[1], 0) / o.cells.length;
          return [g.px(sx), g.py(sy)];
        },
      };
      for (const list of [scene.events, this.spotted(k)]) {
        for (const ev of list) {
          const age = fxTick - (ev.tick ?? scene.tick);
          if (age < 0 || age >= FX_SPAN) continue;
          drawEventFx(g, st, ev, age, info);
        }
      }
    }
  }
}

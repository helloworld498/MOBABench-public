// MOCK simulator for client development only (?mock=1). It is NOT the engine and makes no
// attempt to match its rules exactly; it only produces payloads shaped like the contract so
// that every screen of the client can be exercised offline. All real simulation is in Python.
import { RULES } from './data.js';
import { same, inRange, los, findPath, previewPath, validate } from './grid.js';

export { same, inRange };

const clone = (o) => JSON.parse(JSON.stringify(o));

export function encodeBitmap(bits) {
  let s = '';
  for (let i = 0; i < bits.length; i += 4) {
    s += ((bits[i] << 3) | ((bits[i + 1] | 0) << 2) | ((bits[i + 2] | 0) << 1) | (bits[i + 3] | 0)).toString(16);
  }
  return s;
}

export class MockSim {
  constructor(scenario, kits) {
    this.sc = clone(scenario);
    this.kits = kits;
    this.w = this.sc.map.w;
    this.h = this.sc.map.h;
    this.interval = this.sc.decision_interval_ticks || 10;
    this.wall = new Uint8Array(this.w * this.h);
    this.sc.map.rows.forEach((row, y) => { for (let x = 0; x < this.w; x++) if (row[x] === '#') this.wall[y * this.w + x] = 1; });
    this.tick = 0;
    this.done = false;
    this.result = null;
    this.units = this.sc.units.map((u) => {
      const k = kits[u.kit];
      const cd = {};
      k.abilities.forEach((a) => { cd[a.id] = (u.cooldowns || {})[a.id] || 0; });
      return {
        id: u.id, team: u.team, kit: u.kit, pos: [...u.pos], hp: u.hp ?? k.hp, max_hp: k.hp, shield: 0, shieldTicks: 0,
        alive: true, stun: 0, slow: 0, slowPct: 0, parry: 0, cd, order: null, action: null, lock: 0, budget: 0,
        route: null, wp: 0, blocked: 0, intent: null, seen: {}, deathSeen: {}, killer: null,
      };
    });
    this.byId = new Map(this.units.map((u) => [u.id, u]));
    this.teams = [...new Set(this.units.map((u) => u.team))];
    this.structures = clone(this.sc.structures || []);
    this.objectives = (this.sc.objectives || []).map((o) => ({
      ...clone(o), owner: o.owner ?? null,
      progress: Object.fromEntries(this.teams.map((t) => [t, o.owner === t ? o.capture_ticks : 0])),
    }));
    this.projectiles = [];
    this.fields = [];
    this.wards = [];
    this.reveals = [];
    this.nextId = 1;
    this.vis = {};
    this.visHex = {};
    this.memory = {};
    this.casts = {};
    this.trail = {};
    for (const t of this.teams) { this.memory[t] = {}; this.casts[t] = {}; this.trail[t] = {}; }
    for (const [team, list] of Object.entries(this.sc.known_casts || {})) {
      for (const c of list) if (this.casts[team]) this.casts[team][c.unit + ':' + c.ability] = c.tick;
    }
    this.queue = {};
    this.feedback = {};
    this.outbox = [];
    this.inbox = [];
    this.tickEvents = [];
    this.lastTickEvents = [];
    this.windowEvents = [];
    this.computeVision(false);
    this.updateMemory();
  }

  idx(p) { return p[1] * this.w + p[0]; }
  isWall(x, y) { return x < 0 || y < 0 || x >= this.w || y >= this.h || this.wall[y * this.w + x] === 1; }
  unit(id) { return this.byId.get(id); }
  kit(u) { return this.kits[u.kit]; }
  ability(u, id) { return this.kit(u).abilities.find((a) => a.id === id); }
  basic(u) { return this.kit(u).abilities.find((a) => a.basic); }
  sees(team, pos) { return this.vis[team][this.idx(pos)] === 1; }

  los(a, b) { return los(this, a, b); }
  path(from, to, blocked) { return findPath(this, from, to, blocked); }
  previewPath(unitId, path) { return previewPath(this, unitId, path); }
  validate(u, o) { return validate(this, u, o); }

  emit(ev, { cells = [], teams = [], all = false } = {}) {
    const see = new Set(all ? this.teams : teams);
    for (const t of this.teams) if (cells.some((c) => c && this.vis[t] && this.vis[t][this.idx(c)])) see.add(t);
    this.tickEvents.push({ ev: { tick: this.tick, ...ev }, see });
  }

  submit(unitId, action) {
    const u = this.unit(unitId);
    const fb = [];
    const accepted = [];
    let lastAt = -1;
    ((action && action.orders) || []).forEach((o, i) => {
      let reason = null;
      if (!u || !u.alive) reason = 'unknown_unit';
      else if (i >= RULES.max_orders_per_window) reason = 'too_many_orders';
      else if (!o || !Number.isInteger(o.at) || o.at < 0 || o.at >= this.interval || o.at <= lastAt) reason = 'bad_syntax';
      else reason = this.validate(u, o);
      if (!reason) { lastAt = o.at; accepted.push(o); } else if (o && Number.isInteger(o.at) && o.at > lastAt) accepted.push({ at: o.at, kind: 'hold' });
      fb.push({ tick: this.tick, status: reason ? 'rejected' : 'accepted', order: o, ...(reason ? { reason } : {}) });
      this.emit({ type: reason ? 'order_rejected' : 'order_accepted', unit: unitId, order: o, ...(reason ? { reason } : {}) }, { teams: u ? [u.team] : [] });
    });
    if (u) {
      this.queue[unitId] = accepted;
      this.feedback[unitId] = fb.slice();
      if (action && action.message) {
        const text = String(action.message).slice(0, RULES.message_max_chars);
        this.outbox.push({ tick: this.tick, from: unitId, team: u.team, text });
        this.emit({ type: 'message', from: unitId, text }, { teams: [u.team] });
      }
    }
    return fb;
  }

  advanceWindow(onTick) {
    this.windowEvents = [];
    for (const t of this.teams) this.trail[t] = {};
    this.inbox = this.outbox;
    this.outbox = [];
    for (let i = 0; i < this.interval && !this.done; i++) {
      this.stepTick();
      if (onTick) onTick();
    }
    this.queue = {};
  }

  stepTick() {
    if (this.done) return;
    const off = this.tick % this.interval;
    for (const u of this.units) {
      const o = (this.queue[u.id] || []).find((x) => x.at === off);
      if (!o || !u.alive) continue;
      const { at, ...rest } = o;
      u.order = rest;
      u.wp = 0;
      u.route = null;
      if (u.action && u.action.windup_left > 0) u.action = null;
    }
    this.tick++;
    for (const u of this.units) {
      if (!u.alive) continue;
      for (const k of Object.keys(u.cd)) if (u.cd[k] > 0) u.cd[k]--;
      if (u.lock > 0) u.lock--;
      if (u.stun > 0) u.stun--;
      if (u.slow > 0) u.slow--;
      if (u.parry > 0) u.parry--;
      if (u.shieldTicks > 0 && --u.shieldTicks === 0) u.shield = 0;
      if (u.action && u.action.windup_left === 0) u.action = null;
      u.intent = null;
    }
    this.reveals = this.reveals.filter((r) => r.until > this.tick);
    for (const u of this.units) if (u.alive) this.think(u);
    for (const u of this.units) if (u.alive) this.moveUnit(u);
    this.stepProjectiles();
    this.stepFields();
    this.wards = this.wards.filter((w) => --w.ticks_left > 0);
    for (const u of this.units) {
      if (!u.alive || u.hp > 0) continue;
      u.alive = false; u.action = null; u.order = null;
      for (const t of this.teams) if (t === u.team || this.sees(t, u.pos)) u.deathSeen[t] = true;
      this.emit({ type: 'death', unit: u.id, killer: u.killer }, { cells: [u.pos], teams: [u.team] });
    }
    this.computeVision(true);
    this.updateMemory();
    this.stepObjectives();
    if (this.tick >= this.sc.max_ticks) this.finish();
    for (const t of this.teams) {
      for (const u of this.units) {
        if (!u.alive || (u.team !== t && !u.seen[t])) continue;
        (this.trail[t][u.id] = this.trail[t][u.id] || []).push([...u.pos]);
      }
    }
    this.lastTickEvents = this.tickEvents;
    this.windowEvents.push(...this.tickEvents);
    this.tickEvents = [];
  }

  think(u) {
    if (u.stun > 0) return;
    if (u.action) {
      if (--u.action.windup_left === 0) this.resolve(u, this.ability(u, u.action.ability), u.action.target, null);
      return;
    }
    const o = u.order;
    if (!o || o.kind === 'hold') return;
    if (o.kind === 'move') {
      while (u.wp < o.path.length && same(u.pos, o.path[u.wp])) u.wp++;
      if (u.wp >= o.path.length) { u.order = null; return; }
      u.intent = o.path[u.wp];
      return;
    }
    const a = o.kind === 'attack' ? this.basic(u) : this.ability(u, o.ability);
    if (!a) { u.order = null; return; }
    if (o.kind === 'cast' && typeof o.target !== 'string') {
      if (u.cd[a.id] === 0 && u.lock === 0) this.start(u, a, o.target ?? null);
      u.order = null;
      return;
    }
    const t = this.unit(o.target);
    if (!t || !t.alive) { u.order = null; return; }
    if (t.team !== u.team && !this.sees(u.team, t.pos)) {
      const m = this.memory[u.team][t.id];
      if (m && !same(u.pos, m.last_seen_pos)) { u.intent = m.last_seen_pos; return; }
      this.emit({ type: 'target_lost', unit: u.id, target: t.id }, { teams: [u.team] });
      (this.feedback[u.id] = this.feedback[u.id] || []).push({ tick: this.tick, status: 'target_lost', order: o, reason: 'target_lost' });
      u.order = null;
      return;
    }
    if (inRange(u.pos, t.pos, a.range) && (!a.needs_los || this.los(u.pos, t.pos))) {
      if (u.cd[a.id] === 0 && u.lock === 0) {
        this.start(u, a, t.id);
        if (o.kind === 'cast') u.order = null;
      }
    } else u.intent = t.pos;
  }

  start(u, a, target) {
    u.cd[a.id] = a.cooldown_ticks;
    u.lock = a.lock_ticks || 0;
    u.action = { ability: a.id, target, windup_left: a.windup_ticks || 0 };
    const victim = typeof target === 'string' ? this.unit(target) : null;
    for (const t of this.teams) {
      if (t === u.team) continue;
      const hit = victim && victim.team === t;
      if (hit && !this.sees(t, u.pos)) {
        this.reveals.push({ team: t, pos: [...u.pos], until: this.tick + RULES.reveal_ticks });
        this.emit({ type: 'reveal', team: t, unit: u.id, pos: [...u.pos] }, { teams: [t] });
      }
      if (!a.basic && (hit || this.sees(t, u.pos))) this.casts[t][u.id + ':' + a.id] = this.tick;
    }
    const ev = a.basic ? null : { type: 'cast', src: u.id, ability: a.id, ...(target !== null ? { target } : {}) };
    const from = [...u.pos];
    if (u.action.windup_left === 0) this.resolve(u, a, target, ev);
    if (ev) this.emit(ev, { cells: [from, u.pos], teams: [u.team, ...(victim ? [victim.team] : [])] });
  }

  resolve(u, a, target, ev) {
    const t = typeof target === 'string' ? this.unit(target) : null;
    if (typeof target === 'string' && (!t || !t.alive)) return;
    if (t && t.team !== u.team && a.range > 2 && a.effects.some((e) => e.type === 'damage')) {
      this.projectiles.push({ id: 'p' + this.nextId++, team: u.team, src: u.id, ability: a.id, pos: [u.pos[0], u.pos[1]], target: t.id, dir: [0, 0] });
      return;
    }
    this.apply(u, a, t, Array.isArray(target) ? target : null, ev);
  }

  apply(u, a, t, cell, ev) {
    if (t && t.team !== u.team && t.parry > 0) {
      u.stun = 6;
      this.emit({ type: 'stun', src: t.id, dst: u.id, ability: 'parry', ticks: 6 }, { cells: [u.pos, t.pos], teams: [u.team, t.team] });
      return;
    }
    const pair = t ? { cells: [u.pos, t.pos], teams: [u.team, t.team] } : { cells: [u.pos], teams: [u.team] };
    for (const e of a.effects) {
      if (e.type === 'damage' && t) this.damage(u, t, a, e.amount);
      else if (e.type === 'stun' && t) {
        t.stun = e.ticks;
        if (t.action && t.action.windup_left > 0) {
          this.emit({ type: 'interrupt', unit: t.id, ability: t.action.ability }, pair);
          t.action = null;
        }
        this.emit({ type: 'stun', src: u.id, dst: t.id, ability: a.id, ticks: e.ticks }, pair);
      } else if (e.type === 'shield' && t) {
        t.shield = e.amount; t.shieldTicks = e.ticks;
        this.emit({ type: 'shield', src: u.id, dst: t.id, ability: a.id, amount: e.amount, ticks: e.ticks }, pair);
      } else if (e.type === 'heal' && t) {
        t.hp = Math.min(t.max_hp, t.hp + e.amount);
        this.emit({ type: 'heal', src: u.id, dst: t.id, ability: a.id, amount: e.amount, hp: t.hp }, pair);
      } else if (e.type === 'cleanse' && t) { t.stun = 0; t.slow = 0; } else if (e.type === 'parry') u.parry = e.ticks;
      else if (e.type === 'dash' && cell) {
        const from = [...u.pos];
        for (;;) {
          const nx = u.pos[0] + Math.sign(cell[0] - u.pos[0]);
          const ny = u.pos[1] + Math.sign(cell[1] - u.pos[1]);
          if (same([nx, ny], u.pos) || this.isWall(nx, ny) || this.isWall(nx, u.pos[1]) || this.isWall(u.pos[0], ny)) break;
          if (!inRange(from, [nx, ny], a.range) || this.units.some((o) => o.alive && same(o.pos, [nx, ny]))) break;
          u.pos = [nx, ny];
        }
        u.route = null;
        if (ev) { ev.from = from; ev.to = [...u.pos]; }
      } else if (e.type === 'field' && cell) {
        this.fields.push({
          id: 'f' + this.nextId++, team: u.team, kind: e.damage ? 'damage' : 'slow', center: [...cell], radius: e.radius,
          armed_in: e.delay_ticks || 0, ticks_left: (e.delay_ticks || 0) + (e.ticks || 1), fx: e, src: u.id, ability: a.id, fired: false,
        });
      }
    }
  }

  damage(u, t, a, amount) {
    if (!t.alive) return;
    const absorbed = Math.min(t.shield, amount);
    t.shield -= absorbed;
    t.hp = Math.max(0, t.hp - (amount - absorbed));
    t.killer = u.id;
    this.emit({ type: 'attack_hit', src: u.id, dst: t.id, ability: a.id, amount, hp: t.hp }, { cells: [u.pos, t.pos], teams: [u.team, t.team] });
  }

  moveUnit(u) {
    if (!u.intent || u.stun > 0 || (u.action && u.action.windup_left > 0)) { u.budget = 0; return; }
    if (!u.route || !same(u.route.to, u.intent) || !u.route.cells.length) {
      let blocked = null;
      if (u.blocked >= 5) blocked = new Set(this.units.filter((o) => o.alive && o !== u && (o.team === u.team || o.seen[u.team])).map((o) => this.idx(o.pos)));
      u.route = { to: [...u.intent], cells: this.path(u.pos, u.intent, blocked) || [] };
      u.blocked = 0;
    }
    const next = u.route.cells[0];
    if (!next) return;
    let speed = this.kit(u).speed_mc;
    if (u.slow > 0) speed = Math.floor((speed * (100 - (u.slowPct || 50))) / 100);
    u.budget += speed;
    const cost = next[0] !== u.pos[0] && next[1] !== u.pos[1] ? 1414 : 1000;
    if (u.budget < cost) return;
    if (this.units.some((o) => o.alive && o !== u && same(o.pos, next))) {
      u.budget = cost;
      if (++u.blocked >= 5) u.route = null;
      return;
    }
    u.pos = [...next];
    u.route.cells.shift();
    u.budget -= cost;
    u.blocked = 0;
  }

  stepProjectiles() {
    const speed = 1.6;
    this.projectiles = this.projectiles.filter((p) => {
      const t = this.unit(p.target);
      if (!t || !t.alive) return false;
      const dx = t.pos[0] - p.pos[0];
      const dy = t.pos[1] - p.pos[1];
      const d = Math.hypot(dx, dy);
      if (d <= speed) {
        const src = this.unit(p.src);
        this.apply(src, this.ability(src, p.ability), t, null, null);
        return false;
      }
      p.dir = [Math.round((dx / d) * 100) / 100, Math.round((dy / d) * 100) / 100];
      p.pos = [Math.round((p.pos[0] + (dx / d) * speed) * 100) / 100, Math.round((p.pos[1] + (dy / d) * speed) * 100) / 100];
      return true;
    });
  }

  stepFields() {
    for (const f of this.fields) {
      if (f.armed_in > 0) f.armed_in--;
      if (f.armed_in === 0) {
        const src = this.unit(f.src);
        for (const t of this.units) {
          if (!t.alive || t.team === f.team || !inRange(f.center, t.pos, f.radius)) continue;
          if (f.fx.damage && !f.fired) this.damage(src, t, this.ability(src, f.ability), f.fx.damage);
          if (f.fx.slow_pct) { t.slow = 2; t.slowPct = f.fx.slow_pct; }
        }
        f.fired = true;
      }
      f.ticks_left--;
    }
    this.fields = this.fields.filter((f) => f.ticks_left > 0);
  }

  sources(team) {
    const out = [];
    for (const u of this.units) if (u.alive && u.team === team) out.push({ id: u.id, pos: u.pos, sight: this.kit(u).sight });
    for (const w of this.wards) if (w.team === team) out.push({ id: w.id, pos: w.pos, sight: w.sight });
    for (const s of this.structures) if (s.team === team && s.sight) out.push({ id: s.id, pos: s.pos, sight: s.sight, structure: true });
    return out;
  }

  computeVision(emitEvents) {
    for (const team of this.teams) {
      const bits = new Uint8Array(this.w * this.h);
      const sources = this.sources(team);
      for (const s of sources) {
        const R = Math.ceil(s.sight);
        for (let y = Math.max(0, s.pos[1] - R); y <= Math.min(this.h - 1, s.pos[1] + R); y++) {
          for (let x = Math.max(0, s.pos[0] - R); x <= Math.min(this.w - 1, s.pos[0] + R); x++) {
            if (!bits[y * this.w + x] && inRange(s.pos, [x, y], s.sight) && this.los(s.pos, [x, y])) bits[y * this.w + x] = 1;
          }
        }
      }
      for (const r of this.reveals) if (r.team === team) bits[this.idx(r.pos)] = 1;
      this.vis[team] = bits;
      this.visHex[team] = encodeBitmap(bits);
      for (const e of this.units) {
        if (e.team === team) continue;
        const seen = e.alive && bits[this.idx(e.pos)] === 1;
        if (emitEvents && seen !== !!e.seen[team]) {
          if (seen) {
            const by = sources.find((s) => inRange(s.pos, e.pos, s.sight) && this.los(s.pos, e.pos));
            this.emit({ type: 'sighted', team, unit: e.id, ...(by ? { by: by.id } : {}) }, { teams: by && by.structure ? [team, e.team] : [team] });
          } else if (e.alive) this.emit({ type: 'lost_sight', team, unit: e.id }, { teams: [team] });
        }
        e.seen[team] = seen;
      }
    }
  }

  updateMemory() {
    for (const team of this.teams) {
      for (const e of this.units) {
        if (e.team !== team && e.seen[team]) {
          this.memory[team][e.id] = { last_seen_pos: [...e.pos], last_seen_tick: this.tick, last_seen_hp: e.hp };
        }
      }
    }
  }

  stepObjectives() {
    for (const o of this.objectives) {
      if (o.type !== 'beacon') continue;
      const present = this.teams.filter((t) => this.units.some((u) => u.alive && u.team === t && o.cells.some((c) => same(c, u.pos))));
      if (present.length === 1) {
        const p = present[0];
        const rivals = this.teams.filter((t) => t !== p && o.progress[t] > 0);
        if (rivals.length) rivals.forEach((t) => { o.progress[t] = Math.max(0, o.progress[t] - 2); });
        else if (o.progress[p] < o.capture_ticks) {
          o.progress[p]++;
          if (o.progress[p] % 10 === 0) this.emit({ type: 'objective_progress', objective: o.id, team: p, progress: o.progress[p] }, { all: true });
          if (o.progress[p] >= o.capture_ticks && o.owner !== p) {
            o.owner = p;
            this.emit({ type: 'objective_owner', objective: o.id, owner: p }, { all: true });
          }
        }
      } else if (present.length === 0) {
        for (const t of this.teams) if (t !== o.owner && o.progress[t] > 0) o.progress[t]--;
      }
    }
  }

  finish() {
    const win = this.sc.win || {};
    const obj = this.objectives.find((o) => o.id === win.objective) || this.objectives[0];
    const winner = obj ? obj.owner : null;
    this.done = true;
    this.result = { winner, reason: win.type || 'deadline', tick: this.tick };
    this.emit({ type: 'end', winner, reason: this.result.reason }, { all: true });
  }
}

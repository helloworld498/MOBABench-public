// PLAY: one seat (or none, to watch bots) at a paused decision clock. The board at rest is
// built from the player observation only; during a window it shows the seat team's frames.
import { el, clear, fmtTime, optionList } from '../util.js';
import { normalizeStatic, sceneFromFrame, sceneFromObs } from '../scene.js';
import { Board } from '../board/board.js';
import { FX_SPAN } from '../board/fx.js';
import { renderInspector } from '../ui/inspector.js';
import { EventLog, matchLogFilter } from '../ui/log.js';
import { Roster } from '../ui/roster.js';
import { leadPoint } from '../ui/lead.js';
import { withNames } from '../ui/heroes.js';
import { OrderComposer } from './orders.js';
import { MatchSetup, MatchPanel } from './matchplay.js';

const ANIM_TICKS_PER_SEC = 13;
const SPEEDS = [1, 2, 4, 8, 16, 0]; // playback of each window; 0 = jump straight to its end

export class PlayMode {
  constructor(app) {
    this.app = app;
    this.s = null; // current session
    this.selected = null;
    this.anim = 0;
    this.auto = false;
    this.speed = 1;

    // left: setup + orders
    this.selScenario = el('select', { onchange: () => this.fillSeats() });
    this.selSeat = el('select');
    this.selOpp = el('select');
    this.selAlly = el('select');
    this.selSeatBot = el('select', { title: 'Used only when watching: the policy that drives the seat a player would take' });
    this.btnStart = el('button', { class: 'primary', onclick: () => this.start() }, 'Start', el('span', { class: 'keycap', text: 'R' }));
    this.btnWatch = el('button', { onclick: () => this.start(true) }, 'Watch bot match');
    this.objective = el('div', { class: 'objective' });
    this.resultBox = el('div', { class: 'result-box', hidden: true });
    const ordersHost = el('div', { class: 'orders' });
    this.matchHost = el('div', { class: 'match-panel', hidden: true });
    this.matchSetup = new MatchSetup(app, (body) => this.startMatch(body));
    this.encPanel = el('details', { class: 'panel setup', open: true },
      el('summary', { class: 'panel-title', text: 'Encounter' }),
      el('div', { class: 'form-grid' },
        el('label', { class: 'wide' }, 'Scenario', this.selScenario),
        el('label', {}, 'Seat', this.selSeat), el('label', {}, 'Seat bot (watch)', this.selSeatBot),
        el('label', {}, 'Opponents', this.selOpp), el('label', {}, 'Allies', this.selAlly)),
      el('div', { class: 'btn-row' }, this.btnStart, this.btnWatch));
    this.matchPanelEl = el('details', { class: 'panel setup lane', open: true },
      el('summary', { class: 'panel-title', text: 'Lane match' }), ...[...this.matchSetup.root.childNodes].slice(1));
    this.matchPanelEl.hidden = this.matchSetup.root.hidden;
    this.sessionBox = el('div', { class: 'panel', hidden: true }, this.objective, this.resultBox);
    this.left = el('div', { class: 'mode-root' }, this.encPanel, this.matchPanelEl, this.sessionBox,
      el('div', { class: 'panel grow' }, ordersHost, this.matchHost));

    // stage: board + status strip
    const boardHost = el('div', { class: 'board-host' });
    this.status = el('div', { class: 'status-text' });
    const keys = el('span', { class: 'keys-inline muted', text: 'Space commit · M move · A attack · H hold · 1-9 abilities · Enter queue · Backspace undo · Esc cancel · R restart' });
    this.stage = el('div', { class: 'mode-root stage-play' }, el('div', { class: 'boards one' }, el('div', { class: 'board-frame' }, boardHost)),
      el('div', { class: 'stage-status' }, this.status, keys));
    this.board = new Board(boardHost);
    this.board.placeholder = 'Pick an encounter or a lane match on the left and press Start.';
    this.board.onClick = (pick) => this.onBoardClick(pick);
    this.board.onHover = (pick) => this.onHover(pick);

    // right: inspector + log
    this.inspector = el('div', { class: 'inspector' });
    const logHost = el('div');
    const rosterHost = el('div');
    this.roster = new Roster(rosterHost, (id) => this.pick(id));
    this.right = el('div', { class: 'mode-root' },
      el('div', { class: 'panel insp-panel' }, el('div', { class: 'panel-title', text: 'Units and inspector' }), rosterHost, this.inspector),
      el('div', { class: 'panel grow log-panel' }, el('div', { class: 'panel-title', text: 'Visible events' }), logHost));
    this.log = new EventLog(logHost, { limit: 250 });

    this.composer = new OrderComposer(ordersHost, {
      board: this.board,
      preview: (path) => this.app.api.preview(this.s.id, path),
      onCommit: () => this.commit(),
      onChange: () => { this.refreshOverlay(); this.matchPanel.render(); },
    });
    this.matchPanel = new MatchPanel(this.matchHost, { composer: this.composer });
    this.fillSetup();
    this.composer.setEnabled(false);
  }

  async startMatch(body) {
    this.auto = false;
    try {
      const resp = await this.app.api.createSession(body);
      this.adopt(resp, '', `match-${body.match.map}`, body);
    } catch (err) { this.app.toast(err.message); }
  }

  fillSetup() {
    const meta = this.app.meta || {};
    clear(this.selScenario);
    (meta.scenarios || []).forEach((sc, i) => {
      // blind scenarios are listed by their neutral id only
      const neutral = sc.public_id || `Scenario ${i + 1}`;
      this.selScenario.append(el('option', { value: sc.id }, !sc.blind && sc.title && sc.title !== neutral ? `${neutral} - ${sc.title}` : neutral));
    });
    const fill = (sel, list) => { clear(sel); for (const o of optionList(list)) sel.append(el('option', { value: o.id }, o.title)); };
    fill(this.selOpp, meta.opponents);
    fill(this.selAlly, meta.allies);
    fill(this.selSeatBot, meta.seat_policies);
    this.fillSeats();
  }

  fillSeats() {
    const sc = (this.app.meta.scenarios || []).find((x) => x.id === this.selScenario.value);
    clear(this.selSeat);
    for (const seat of (sc && sc.seats) || []) this.selSeat.append(el('option', { value: seat }, seat));
    this.selSeat.append(el('option', { value: '' }, 'none (watch)'));
  }

  enter(payload) {
    if (payload && payload.session) this.adopt(payload.session, payload.note || '', payload.publicId);
    else this.updateHud();
  }

  leave() { this.auto = false; }

  async start(watch) {
    if (!this.selScenario.value) { this.app.toast('No scenarios available from the server.'); return; }
    const seat = watch ? null : this.selSeat.value || null;
    const body = {
      scenario_id: this.selScenario.value, seat, opponent: this.selOpp.value || null, ally: this.selAlly.value || null,
      seat_policy: seat ? null : this.selSeatBot.value || null,
    };
    const sc = (this.app.meta.scenarios || []).find((x) => x.id === body.scenario_id);
    this.auto = false;
    try {
      this.adopt(await this.app.api.createSession(body), '', sc && sc.public_id);
    } catch (err) { this.app.toast(err.message); }
  }

  adopt(resp, note, publicId, matchBody) {
    cancelAnimationFrame(this.anim);
    const st = normalizeStatic(resp.static || {}, this.app.meta.kits);
    if (!st.yourUnit && resp.seat) { st.yourUnit = resp.seat; st.yourTeam = st.unitTeam[resp.seat] || null; }
    const id = typeof resp.session === 'object' && resp.session ? resp.session.id : resp.session;
    this.s = {
      id, st, obs: resp.obs || null, seat: st.yourUnit, done: !!resp.done, result: resp.result || null, replayId: resp.replay_id || null,
      busy: false, note, label: publicId || st.publicId || '', logged: new Set(), matchBody: matchBody || null,
      points: [], controllers: (matchBody && matchBody.match) || null,
    };
    this.speed = st.isMatch && !st.yourUnit ? 4 : 1;
    this.log.filter = st.isMatch ? matchLogFilter(st) : null;
    this.encPanel.open = false;
    this.matchPanelEl.open = false;
    this.sessionBox.hidden = false;
    this.board.setStatic(st);
    this.board.view = { fogTeam: st.yourTeam, outlines: true };
    this.rest = this.restScene(resp);
    this.board.setTimeline([this.rest]);
    this.board.setPlayhead(0);
    this.log.clear();
    if (resp.obs) this.log.add(resp.obs.events);
    this.selected = st.yourUnit;
    if (!st.isMatch) this.btnStart.firstChild.textContent = 'Restart';
    this.resultBox.hidden = true;
    clear(this.objective).append(el('div', {},
      el('b', { text: 'Objective. ' }), st.objectiveText || 'Not stated.',
      st.yourUnit && st.assignments[st.yourUnit] ? el('div', { text: `Opening position assigned to you: (${st.assignments[st.yourUnit]}).` }) : null,
      st.yourUnit && st.isStrider(st.yourUnit) ? el('div', { text: 'You are the Strider: camps, river and objectives instead of a lane.' }) : null,
      st.isMatch && !st.yourUnit ? el('div', { class: 'muted', text: 'Watching bots: use Auto-run and the speed control under the board.' }) : null,
      note ? el('div', { class: 'note', text: note }) : null));
    this.composer.setContext(st, this.s.obs);
    this.composer.reset();
    this.composer.setFeedback(resp.obs ? resp.obs.feedback : []);
    this.composer.setEnabled(!this.s.done, st.yourUnit ? 'Commit / advance 1 s' : 'Advance 1 s');
    this.matchPanel.setContext(st, this.s.obs);
    if (this.s.done) this.showResult();
    this.refreshAll();
  }

  restScene(resp) {
    const { st } = this.s;
    const frame = resp.frame || {};
    const scene = resp.obs && st.yourUnit ? sceneFromObs(resp.obs, st) : sceneFromFrame(frame, st);
    scene.heroes = frame.heroes || null;
    const p = st.isMatch && leadPoint(scene, st.teams); // only a spectator sees both teams' gold
    if (p) this.s.points.push(p);
    return scene;
  }

  async commit() {
    const s = this.s;
    if (!s || s.busy || s.done) return;
    s.busy = true;
    this.composer.setEnabled(false);
    const action = s.seat ? this.composer.buildAction() : { orders: [], message: null };
    let resp;
    try {
      resp = await this.app.api.act(s.id, action);
    } catch (err) {
      this.app.toast(err.message);
      s.busy = false;
      this.composer.setEnabled(true);
      return;
    }
    if (this.s !== s) return;
    const frames = (resp.frames || []).map((f) => sceneFromFrame(f, s.st));
    const prev = { ...this.rest, events: [], trail: null };
    const scenes = [prev, ...frames];
    this.board.overlay = {};
    this.board.setTimeline(scenes);
    this.board.setPlayhead(0);
    await this.animate(scenes.length - 1);
    if (this.s !== s) return;

    s.obs = resp.obs || null;
    s.done = !!resp.done;
    s.result = resp.result || null;
    s.replayId = resp.replay_id || null;
    this.rest = this.restScene(resp);
    const tail = { ...this.rest, events: frames.length ? frames[frames.length - 1].events : [] };
    scenes[scenes.length - 1] = tail;
    this.board.setTimeline(scenes);
    this.board.setPlayhead(scenes.length - 1);
    this.fxTail(scenes.length - 1);

    const events = resp.obs ? resp.obs.events : frames.flatMap((f) => f.events);
    this.log.add(events);
    const msgKey = (m) => `${m.from}|${m.text}`;
    for (const e of events || []) if (e.type === 'message') s.logged.add(msgKey(e));
    for (const m of (resp.obs && resp.obs.messages) || []) {
      if (s.logged.has(msgKey(m))) continue;
      s.logged.add(msgKey(m));
      this.log.add([{ tick: m.tick, type: 'message', from: m.from, text: m.text }]);
    }
    // The observation carries the final word on this window's orders (timed orders are
    // only "queued" in the immediate reply); fall back to the immediate reply without it.
    const fb = resp.obs && Array.isArray(resp.obs.feedback) && resp.obs.feedback.length ? resp.obs.feedback : resp.feedback || [];
    this.composer.setContext(s.st, s.obs);
    this.composer.reset();
    this.composer.setFeedback(fb);
    s.busy = false;
    this.composer.setEnabled(!s.done);
    this.matchPanel.setContext(s.st, s.obs);
    if (s.done) this.showResult();
    this.refreshAll();
    if (this.auto && !s.done) this.commit();
  }

  animate(to) {
    return new Promise((resolve) => {
      if (to <= 0) { resolve(); return; }
      if (!this.speed) { this.board.setPlayhead(to); resolve(); return; }
      const t0 = performance.now();
      const rate = ANIM_TICKS_PER_SEC * this.speed;
      const step = (now) => {
        const p = Math.min(to, ((now - t0) / 1000) * rate);
        this.board.setPlayhead(p);
        const sc = this.board.scenes[Math.floor(p)];
        if (sc) this.updateHud(sc);
        if (p >= to) { resolve(); return; }
        this.anim = requestAnimationFrame(step);
      };
      this.anim = requestAnimationFrame(step);
    });
  }

  /** Lets effects from the last ticks of a window finish while the player already plans. */
  fxTail(at) {
    const t0 = performance.now();
    const scenes = this.board.scenes;
    const step = (now) => {
      if (this.board.scenes !== scenes) return;
      const extra = ((now - t0) / 1000) * ANIM_TICKS_PER_SEC * Math.max(1, Math.min(4, this.speed || 4));
      this.board.setPlayhead(at, at + extra);
      if (extra < FX_SPAN) this.anim = requestAnimationFrame(step);
    };
    this.anim = requestAnimationFrame(step);
  }

  showResult() {
    const { result, replayId, st } = this.s;
    const winner = result && result.winner;
    const mine = st.yourTeam ? (winner === st.yourTeam ? 'You win. ' : winner ? 'You lose. ' : 'Draw. ') : '';
    this.resultBox.hidden = false;
    clear(this.resultBox).append(el('div', {},
      el('b', { text: `${mine}${winner ? winner + ' wins' : 'No winner'}` }),
      el('div', { class: 'muted', text: result ? `${String(result.reason || '').replace(/_/g, ' ')} at ${fmtTime(result.tick)}` : '' }),
      el('div', { class: 'btn-row' },
        replayId ? el('button', { onclick: () => this.app.switchMode('replay', { replayId }) }, 'Open replay') : null,
        el('button', { onclick: () => this.restart() }, 'Play again'))));
  }

  restart() {
    if (this.s && this.s.matchBody) this.startMatch(this.s.matchBody);
    else this.start(this.s ? !this.s.seat : false);
  }

  selection() {
    const scene = this.rest;
    const id = this.selected;
    if (!scene || !id) return null;
    if (id.startsWith('ghost:')) {
      const ghost = scene.remembered.find((m) => 'ghost:' + m.id === id);
      return ghost ? { ghost } : null;
    }
    const unit = scene.byId.get(id);
    if (unit) return { unit };
    const ghost = scene.remembered.find((m) => m.id === id);
    if (ghost) { this.selected = 'ghost:' + id; return { ghost }; }
    const structure = scene.structures.find((x) => x.id === id);
    return structure ? { structure } : null;
  }

  onBoardClick(pick) {
    if (!this.s) return;
    if (!this.s.busy && this.composer.click(pick)) return;
    if (pick.button !== 0) return;
    this.pick(pick.unit ? pick.unit.id : pick.ghost ? 'ghost:' + pick.ghost.id : pick.structure ? pick.structure.id : null);
  }

  pick(id) { this.selected = id; this.refreshAll(); this.app.heroWindow.pick(id); }

  onHover(pick) {
    if (!this.s) return;
    this.hoverPick = pick;
    this.renderStatus();
  }

  renderStatus() {
    const s = this.s;
    clear(this.status);
    if (!s) return;
    const parts = [];
    const pick = this.hoverPick;
    if (pick) {
      const [x, y] = pick.cell;
      let text = `cell (${x},${y}) ${s.st.isWall(x, y) ? 'wall' : 'floor'}`;
      const me = s.obs && s.obs.you;
      if (me && me.alive) text += ` · ${Math.hypot(x - me.pos[0], y - me.pos[1]).toFixed(1)} cells from ${me.id}`;
      if (pick.unit) text += ` · ${pick.unit.id}`;
      else if (pick.ghost) text += ` · last sighting of ${pick.ghost.id}`;
      parts.push(el('span', { text }));
    } else parts.push(el('span', { class: 'muted', text: s.seat ? `You are ${s.seat} (${s.st.yourTeam}). Fog hides what your team cannot see.` : 'Spectating a bot match: full vision.' }));
    if (!s.seat && !s.done) {
      parts.push(el('button', { class: 'mini' + (this.auto ? ' active' : ''), onclick: () => { this.auto = !this.auto; this.renderStatus(); if (this.auto) this.commit(); } }, this.auto ? 'Stop auto-run' : 'Auto-run'));
    }
    const speed = el('select', { class: 'mini-select', title: 'How fast each window plays back', onchange: () => { this.speed = Number(speed.value); } },
      SPEEDS.map((v) => el('option', { value: v, selected: v === this.speed }, v ? v + 'x' : 'instant')));
    parts.push(el('label', { class: 'muted inline-label' }, 'speed', speed));
    if (s.st.isMatch) {
      const b = this.board;
      parts.push(el('span', { class: 'seg camera' },
        el('button', { class: 'mini', title: 'Zoom out', onclick: () => b.zoomAt(0.8, b.W / 2, b.H / 2) }, '-'),
        el('button', { class: 'mini' + (b.zoom <= 1 && !b.follow ? ' active' : ''), title: 'Fit the whole map', onclick: () => { b.resetCamera(); this.renderStatus(); } }, 'Fit'),
        el('button', { class: 'mini', title: 'Zoom in', onclick: () => b.zoomAt(1.25, b.W / 2, b.H / 2) }, '+'),
        s.seat ? el('button', { class: 'mini' + (b.follow === s.seat ? ' active' : ''), title: 'Keep your hero centred', onclick: () => { b.setFollow(b.follow === s.seat ? null : s.seat); this.renderStatus(); } }, 'Follow ' + s.seat) : null));
    }
    if (s.done) parts.push(el('b', { class: 'result-inline', text: s.result && s.result.winner ? `${s.result.winner} wins` : 'Draw' }));
    this.status.append(...parts);
  }

  refreshOverlay() {
    const s = this.s;
    if (!s) return;
    const ov = this.composer.overlay();
    ov.orderHints = [];
    const me = s.obs && s.obs.you;
    if (me && me.alive && me.order) ov.orderHints.push({ unit: me.id, order: me.order });
    const sel = this.selection();
    if (sel && sel.unit && sel.unit.order && sel.unit.id !== s.seat) ov.orderHints.push({ unit: sel.unit.id, order: sel.unit.order });
    const showAssign = this.rest && (this.rest.tick === 0 || (s.st.isMatch && this.rest.tick < 300));
    ov.assignments = showAssign ? Object.entries(s.st.assignments).filter(([, c]) => Array.isArray(c)).map(([unit, cell]) => ({ unit, cell, label: s.st.isMatch ? unit : null, you: unit === s.seat }))
      .sort((p, q) => Number(p.you) - Number(q.you)) : [];
    this.board.overlay = ov;
    this.board.canvas.style.cursor = this.composer.tool ? 'crosshair' : 'default';
  }

  updateHud(scene) {
    const s = this.s;
    if (!s) { this.app.hud.set({ label: 'No encounter' }); return; }
    const sc = scene || this.rest;
    const info = (s.obs && s.obs.scenario) || {};
    this.app.hud.set({ label: info.public_id || s.label, tick: sc.tick, deadline: info.deadline_tick || s.st.deadline, objectives: sc.objectives, match: sc.match, st: s.st });
  }

  refreshAll() {
    if (!this.s) return;
    const sel = this.selection();
    this.board.selected = this.selected;
    this.roster.render(this.s.st, this.rest, this.selected);
    renderInspector(this.inspector, sel, { st: this.s.st, tick: this.rest.tick, scene: this.rest });
    this.refreshOverlay();
    this.updateHud();
    this.renderStatus();
    this.app.scoreboard.update();
    this.app.heroWindow.update();
  }

  /** What the scoreboard shows, or null without a match. */
  scoreboard() {
    const { s } = this;
    if (!s || !s.st.isMatch || !this.rest) return null;
    return { st: s.st, scene: this.rest, controllers: s.controllers, points: s.points, endTick: this.rest.tick, result: s.result,
      onPick: (id) => { this.app.scoreboard.hide(); this.pick(id); } };
  }

  key(ev) {
    const k = ev.key;
    if (k === ' ') { this.commit(); return true; }
    if (k.toLowerCase() === 'r' && !ev.ctrlKey && !ev.metaKey) { this.restart(); return true; }
    if (this.s && !this.s.busy && this.matchPanel.key(ev)) return true;
    if (k === 'Escape') {
      if (!this.composer.cancel()) { this.selected = null; this.refreshAll(); }
      return true;
    }
    return this.s && !this.s.busy ? this.composer.key(ev) : false;
  }
}

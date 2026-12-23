// REPLAY and PAIRED REPLAY share this class: one transport drives one or two boards.
// Observer-only views: spectator vision or either team's fog (re-fetched per view).
import { el, clear, fmtTime, fmtClock, titleCase } from '../util.js';
import { firstDivergence, sceneFromFrame } from '../scene.js';
import { teamStyle } from '../theme.js';
import { Board } from '../board/board.js';
import { renderInspector } from '../ui/inspector.js';
import { EventLog, matchLogFilter } from '../ui/log.js';
import { Transport } from '../ui/timeline.js';
import { Roster } from '../ui/roster.js';
import { Thoughts } from '../ui/thoughts.js';
import { TeamCards } from '../ui/teamcards.js';
import { KillFeed } from '../ui/killfeed.js';
import { LeadChart } from '../ui/lead.js';
import { withNames } from '../ui/heroes.js';
import { buildSlot, explanationLine, watchMore, markersFor, changedOverlays, mergedEvents, resultText, valueText, laneControllers, loadUntil } from './replaydata.js';

export class ReplayMode {
  constructor(app, { paired }) {
    this.app = app;
    this.paired = paired;
    this.slots = [];
    this.active = 0; // which slot the inspector, HUD and fork use
    this.view = 'spectator';
    this.selected = null;
    this.pos = 0;
    this.cache = new Map();
    this.pair = null;
    this.showChanged = true;
    this.toggleMode = false; // paired: one board at a time
    this.loadSeq = 0;

    // left (single replay only): replay list
    this.list = el('div', { class: 'replay-list' });
    this.cards = new TeamCards((id) => this.pick(id), (id) => this.frames[0].board.setFollow(id));
    this.listPanel = el('details', { class: 'panel list-panel', open: true },
      el('summary', { class: 'panel-title' }, this.listTitle(), el('button', { class: 'mini right', onclick: (ev) => { ev.preventDefault(); this.refreshLists(); } }, 'Refresh')),
      this.list);
    this.left = el('div', { class: 'mode-root' }, this.listPanel, this.cards.root);

    // stage
    this.banner = el('div', { class: 'banner' });
    this.frames = (paired ? ['A', 'B'] : ['']).map((tag, i) => {
      const host = el('div', { class: 'board-host' });
      const head = el('div', { class: 'board-head' });
      const frame = el('div', { class: 'board-frame' + (paired ? ' tagged' : '') }, head, host);
      const board = new Board(host);
      board.placeholder = paired ? 'Pick a pair above.' : this.placeholder();
      board.onClick = (pick) => { if (pick.button === 0) this.select(i, pick); };
      board.onCamera = () => this.renderCamera();
      frame.addEventListener('mousedown', () => this.setActive(i));
      return { tag, frame, head, board };
    });
    this.boards = el('div', { class: 'boards ' + (paired ? 'two' : 'one') }, this.frames.map((f) => f.frame));
    const tpHost = el('div');
    this.transport = new Transport(tpHost, (p) => this.onPos(p));
    this.lead = new LeadChart((tick) => this.transport.seekTick(tick), 46);
    this.transport.above.append(this.lead.root);
    this.feed = new KillFeed();
    if (!paired) this.frames[0].board.host.append(this.feed.root);
    this.controls = el('div', { class: 'replay-controls' });
    this.cameraBox = el('div', { class: 'seg camera' });
    this.stage = el('div', { class: 'mode-root stage-replay' }, this.banner, this.boards, tpHost, this.controls);
    if (paired) {
      new ResizeObserver(() => {
        const narrow = this.boards.clientWidth < 880;
        if (narrow !== this.narrow) { this.narrow = narrow; this.applyLayout(); this.renderControls(); }
      }).observe(this.boards);
    }

    // right
    this.inspector = el('div', { class: 'inspector' });
    this.inspTitle = el('div', { class: 'panel-title', text: 'Inspector' });
    this.explain = el('div', { class: 'explain' });
    const logHost = el('div');
    const rosterHost = el('div');
    this.thoughts = new Thoughts();
    this.roster = new Roster(rosterHost, (id) => this.pick(id));
    this.right = el('div', { class: 'mode-root' },
      el('div', { class: 'panel insp-panel' }, this.inspTitle, rosterHost, this.inspector),
      this.thoughts.panel,
      el('div', { class: 'panel explain-panel' }, el('div', { class: 'panel-title', text: 'Result and decisive events' }), this.explain),
      el('div', { class: 'panel grow log-panel' }, el('div', { class: 'panel-title', text: 'Events' }), logHost));
    this.log = new EventLog(logHost, { onPick: (tick) => this.transport.seekTick(tick) });
    this.renderBanner();
    this.renderControls();
  }

  listTitle() { return 'Saved replays'; }

  placeholder() { return 'Pick a replay on the left.'; }

  async enter(payload) {
    await this.refreshLists();
    if (payload && payload.replayId) await this.loadReplays([payload.replayId], null);
    else if (this.paired && !this.slots.length && this.pairs && this.pairs.length) await this.loadPair(this.pairs[0]);
    this.updateHud();
  }

  leave() { this.transport.pause(); }

  async refreshLists() {
    try {
      if (this.paired) { this.pairs = (await this.app.api.pairs()) || []; this.renderBanner(); } else { this.replays = (await this.app.api.replays()) || []; this.renderList(); }
    } catch (err) { this.app.toast(err.message); }
  }

  renderList() {
    clear(this.list);
    if (!this.replays || !this.replays.length) { this.list.append(el('div', { class: 'muted pad', text: 'No saved replays yet. Finish a match in Play, or run a scripted batch.' })); return; }
    const current = this.slots[0] && this.slots[0].id;
    const lane = (r) => (r.family === 'lane_match' ? 1 : 0);
    for (const r of [...this.replays].sort((p, q) => lane(q) - lane(p))) { // lane matches first
      const res = r.result || {};
      const ctl = r.family === 'lane_match' && r.controllers && typeof r.controllers === 'object' ? laneControllers(r.controllers)
        : r.controllers && typeof r.controllers === 'object'
        ? Object.entries(r.controllers).filter(([, v]) => v !== null && v !== undefined).map(([k, v]) => `${k}: ${typeof v === 'object' ? JSON.stringify(v) : v}`).join(' · ')
        : String(r.controllers || '');
      const lane = r.family === 'lane_match';
      this.list.append(el('button', { class: 'replay-item' + (r.id === current ? ' active' : '') + (lane ? ' lane' : ''), onclick: () => this.loadReplays([r.id], null) },
        el('div', { class: 'ri-top' }, el('b', { text: r.id }), r.pair ? el('span', { class: 'chip', text: `${r.pair}${r.variant ? ' / ' + r.variant : ''}` }) : null,
          lane ? el('span', { class: 'chip lane-chip', text: 'lane match' }) : null),
        el('div', { class: 'ri-mid', text: [r.title || r.public_id || r.scenario, r.label].filter(Boolean).join(' · ') }),
        el('div', { class: 'ri-res', text: res.winner !== undefined ? resultText(res) : 'unfinished' }),
        ctl ? el('div', { class: 'ri-ctl muted', text: ctl }) : null));
    }
  }

  async loadPair(pair) {
    this.pair = pair;
    await this.loadReplays([pair.a, pair.b], pair);
  }

  async fetch(id, view) {
    const key = id + '|' + view;
    if (this.cache.has(key)) return this.cache.get(key);
    const data = await this.app.api.replay(id, view, 0);
    if (data.complete !== false) this.cache.set(key, data); // long matches stay with the server
    return data;
  }

  /** The rest of a long match, while its first part can already be watched. */
  async loadRest(slot, seq) {
    try {
      while (seq === this.loadSeq && slot === this.slots[0]) {
        const data = await this.app.api.replay(slot.id, slot.data.view, slot.scenes.length);
        if (seq !== this.loadSeq || slot !== this.slots[0]) return;
        if (data.frames.length || data.complete) this.append(slot, data);
        if (data.complete) return;
        if (data.frames.length < 200) await new Promise((r) => { setTimeout(r, 1000); });
      }
    } catch (err) { this.app.toast(err.message); }
  }

  /** Later frames of the loaded match. */
  append(slot, data) {
    const scenes = data.frames.map((f) => sceneFromFrame(f, slot.st));
    slot.scenes.push(...scenes);
    Object.assign(slot, { status: data.status || null, result: data.result, complete: data.complete, data: { ...slot.data, markers: data.markers } });
    slot.explanation = (data.explanation || []).map(explanationLine);
    watchMore(slot, scenes);
    this.frames[0].board.setTimeline(slot.scenes);
    this.transport.markers = markersFor(this.slots, null);
    this.transport.extend(slot.scenes.length, data.complete);
    this.log.append(mergedEvents([{ ...slot, scenes }]));
    this.renderHeads();
    this.renderExplain();
    this.renderLead();
  }

  async loadReplays(ids, pair, keepPos) {
    const seq = ++this.loadSeq;
    let datas;
    try {
      datas = await Promise.all(ids.map((id) => this.fetch(id, this.view)));
    } catch (err) {
      this.app.toast(err.message);
      if (this.view !== 'spectator') { this.view = 'spectator'; this.renderControls(); }
      return;
    }
    if (seq !== this.loadSeq) return;
    const tick = keepPos && this.slots.length ? this.currentTick() : null;
    if (tick !== null) await Promise.all(datas.map((d, i) => loadUntil(this.app.api, ids[i], this.view, d, tick)));
    if (seq !== this.loadSeq) return;
    this.pair = pair;
    this.slots = datas.map((d, i) => buildSlot(this.paired ? 'AB'[i] : '', ids[i], d, this.app.meta.kits));
    if (this.active >= this.slots.length) this.active = 0;
    this.divergence = this.slots.length === 2 ? firstDivergence(this.slots[0].scenes, this.slots[1].scenes) : null;
    this.divergeTick = pair && typeof pair.diverge_tick === 'number' ? pair.diverge_tick : null; // server's value wins when given
    const changed = changedOverlays(pair ? pair.changed : [], this.slots);
    this.slots.forEach((s, i) => {
      const f = this.frames[i];
      s.changed = changed[i];
      f.board.setStatic(s.st);
      f.board.setTimeline(s.scenes);
      f.board.view = { fogTeam: this.view === 'spectator' ? null : this.view, outlines: true };
    });
    const main = this.slots[0];
    const n = Math.max(...this.slots.map((s) => s.scenes.length));
    const longest = this.slots.find((s) => s.scenes.length === n) || main;
    const fmt = main.isMatch ? fmtClock : fmtTime;
    this.transport.fmt = this.log.fmt = fmt;
    this.log.naming = main.isMatch ? (text) => withNames(main.st, text) : (text) => text;
    const total = main.complete === false && main.data.final_tick ? Math.ceil(main.data.final_tick / main.frameTicks) + 1 : n;
    this.transport.setFrames(n, (i) => (longest.scenes[i] ? longest.scenes[i].tick : i), main.frameTicks, total);
    if (main.isMatch && tick === null && this.transport.speed < 4) this.transport.setSpeed(4);
    this.log.filter = main.isMatch ? matchLogFilter(main.st) : null;
    if (this.divergeTick === null && this.divergence !== null && this.divergence !== undefined) this.divergeTick = this.transport.tickOf(this.divergence);
    this.transport.setMarkers(markersFor(this.slots, this.divergeTick));
    this.log.setAll(mergedEvents(this.slots));
    this.renderBanner();
    this.renderHeads();
    this.renderExplain();
    this.renderControls();
    this.applyOverlays();
    this.applyLayout();
    if (!this.paired) this.renderList();
    if (tick === null) this.listPanel.open = !main.isMatch; // the teams take its place
    this.renderLead();
    this.lastTick = null;
    this.transport.seek(tick === null ? 0 : this.transport.indexOfTick(tick));
    if (main.complete === false) this.loadRest(main, seq);
  }

  currentTick() { return this.transport.tickOf(Math.round(this.pos)); }

  async setView(view) {
    if (view === this.view || !this.slots.length) return;
    this.view = view;
    this.renderControls();
    await this.loadReplays(this.slots.map((s) => s.id), this.pair, true);
  }

  setActive(i) {
    if (i === this.active || i >= this.slots.length) return;
    this.active = i;
    this.applyLayout();
    this.renderControls();
    this.refreshInspector();
    this.updateHud();
  }

  applyLayout() {
    const single = this.paired && (this.narrow || this.toggleMode);
    this.boards.classList.toggle('toggle', !!single);
    this.frames.forEach((f, i) => {
      f.frame.classList.toggle('active', this.paired && i === this.active);
      f.frame.hidden = !!single && i !== this.active;
    });
  }

  applyOverlays() {
    this.slots.forEach((s, i) => {
      const board = this.frames[i].board;
      board.overlay = this.showChanged && s.changed ? { highlights: s.changed.highlights, absent: s.changed.absent } : {};
      board.selected = this.selected;
    });
  }

  onPos(p) {
    this.pos = p;
    this.slots.forEach((s, i) => this.frames[i].board.setPlayhead(Math.min(p, s.scenes.length - 1)));
    const tick = this.transport.tickOf(Math.floor(p));
    if (tick !== this.lastTick) {
      this.lastTick = tick;
      this.log.setTick(tick);
      this.updateHud();
      this.refreshInspector();
      const slot = this.slots[0];
      if (slot && slot.isMatch) { this.feed.render(slot.st, slot.feed, tick, Math.max(60, 60 * this.transport.speed)); this.lead.setTick(tick); }
      this.app.scoreboard.update();
      this.app.heroWindow.update();
    }
  }

  renderLead() { const s = this.slots[0]; this.lead.set(s.points, s.st.teams, this.endTick(s)); }

  endTick(slot) { return slot.data.final_tick || slot.scenes[slot.scenes.length - 1].tick; }

  /** What the scoreboard shows, or null without a match. */
  scoreboard() {
    const slot = this.slots[this.active];
    const scene = this.sceneOf(this.active);
    if (this.paired || !slot || !slot.isMatch || !scene) return null;
    return { st: slot.st, scene, controllers: slot.header.controllers, points: slot.points, endTick: this.endTick(slot), result: slot.result,
      onSeek: (tick) => this.transport.seekTick(tick), onPick: (id) => { this.app.scoreboard.hide(); this.pick(id); }, onFollow: (id) => this.frames[0].board.setFollow(id) };
  }

  pick(id) { this.selected = id; this.applyOverlays(); this.refreshInspector(); this.app.heroWindow.pick(id); }

  select(i, pick) {
    this.setActive(i);
    this.pick(pick.unit ? pick.unit.id : pick.ghost ? 'ghost:' + pick.ghost.id : pick.structure ? pick.structure.id : null);
  }

  sceneOf(i) {
    const s = this.slots[i];
    return s ? s.scenes[Math.min(Math.round(this.pos), s.scenes.length - 1)] : null;
  }

  refreshInspector() {
    const slot = this.slots[this.active];
    const scene = this.sceneOf(this.active);
    this.inspTitle.textContent = 'Units and inspector' + (this.paired && slot ? ` - world ${slot.tag}` : '');
    const match = !!slot && slot.isMatch;
    this.roster.render(slot && !match ? slot.st : null, scene, this.selected);
    this.cards.render(match ? slot.st : null, scene, this.selected, match ? slot.header.controllers : null);
    this.thoughts.render(slot ? slot.st : null, scene);
    if (!slot || !scene) { renderInspector(this.inspector, null, {}); return; }
    let sel = null;
    const id = this.selected;
    if (id && id.startsWith('ghost:')) {
      const ghost = scene.remembered.find((m) => 'ghost:' + m.id === id);
      const unit = scene.byId.get(id.slice(6));
      sel = unit ? { unit } : ghost ? { ghost } : null;
    } else if (id) {
      const unit = scene.byId.get(id);
      const ghost = scene.remembered.find((m) => m.id === id);
      const structure = scene.structures.find((x) => x.id === id);
      sel = unit ? { unit } : ghost ? { ghost } : structure ? { structure } : null;
    }
    renderInspector(this.inspector, sel, { st: slot.st, tick: scene.tick, scene });
  }

  updateHud() {
    const slot = this.slots[this.active];
    const scene = this.sceneOf(this.active);
    if (!slot || !scene) { this.app.hud.set({ label: this.paired ? 'No pair loaded' : 'No replay loaded' }); return; }
    this.app.hud.set({
      label: (this.paired ? slot.tag + ' · ' : '') + slot.label,
      tick: scene.tick,
      deadline: slot.header.max_ticks || (slot.result && slot.result.tick) || slot.scenes[slot.scenes.length - 1].tick,
      objectives: scene.objectives,
      match: scene.match,
      st: slot.st,
    });
  }

  renderHeads() {
    this.frames.forEach((f, i) => {
      const s = this.slots[i];
      clear(f.head);
      if (!s) return;
      const winner = s.result && s.result.winner;
      const style = teamStyle(s.st.teamIndex(winner));
      f.head.append(...[
        this.paired ? el('span', { class: 'world-tag tag-' + s.tag.toLowerCase(), text: s.tag }) : null,
        el('span', { class: 'head-id', text: s.label }),
        el('span', { class: 'head-result', style: { color: winner ? style.color : '' }, text: resultText(s.result, s.status) }),
        s.result && s.result.tick !== undefined ? el('span', { class: 'muted', text: 'at ' + (s.isMatch ? fmtClock : fmtTime)(s.result.tick) }) : null,
      ].filter(Boolean));
    });
  }

  renderBanner() {
    clear(this.banner);
    if (!this.paired) {
      const s = this.slots[0];
      this.banner.append(s ? el('span', {}, el('b', { text: s.id }), el('span', { class: 'muted', text: s.header.ruleset ? '  ruleset ' + String(typeof s.header.ruleset === 'object' ? s.header.ruleset.hash || '' : s.header.ruleset).slice(0, 16) : '' })) : el('span', { class: 'muted', text: 'No replay loaded.' }));
      return;
    }
    const name = (p) => {
      const ctl = p.controllers && typeof p.controllers === 'object' ? [...new Set(Object.values(p.controllers).map(valueText))].join('/') : '';
      return [p.pair, p.label || ctl].filter(Boolean).join(' - ');
    };
    const groups = new Map();
    (this.pairs || []).forEach((p, i) => { const k = p.pair || 'pairs'; if (!groups.has(k)) groups.set(k, []); groups.get(k).push([p, i]); });
    const option = (p, i) => el('option', { value: i, selected: !!this.pair && p.a === this.pair.a && p.b === this.pair.b },
      groups.get(p.pair || 'pairs').length > 1 ? `${p.pair} - ${p.label || name(p) || 'run ' + (i + 1)}${p.label ? '' : ' (' + p.a.split('__').pop() + ')'}` : name(p));
    const sel = el('select', { title: 'Pair (grouped by pair id; the label is the controller)', class: 'pair-select', onchange: () => { const p = this.pairs[Number(sel.value)]; if (p) this.loadPair(p); } },
      [...groups.entries()].map(([k, list]) => el('optgroup', { label: `${k} (${list.length})` }, list.map(([p, i]) => option(p, i)))));
    this.banner.append(el('label', { class: 'pair-pick' }, 'Pair', sel));
    if (!this.pairs || !this.pairs.length) { this.banner.append(el('span', { class: 'muted', text: 'No pairs available from the server.' })); return; }
    if (!this.pair) return;
    const all = this.pair.changed || [];
    const brief = (v) => { const t = valueText(v); return t.length > 44 ? t.slice(0, 42) + '...' : t; };
    const facts = all.slice(0, 4).map((c) => el('span', { class: 'fact', title: `${c.label}\nA: ${valueText(c.a)}\nB: ${valueText(c.b)}` },
      el('b', { text: c.label }), el('span', { class: 'world-tag tag-a', text: 'A' }), brief(c.a), el('span', { class: 'world-tag tag-b', text: 'B' }), brief(c.b)));
    if (all.length > 4) facts.push(el('span', { class: 'chip', title: all.slice(4).map((c) => `${c.label}: ${valueText(c.a)} / ${valueText(c.b)}`).join('\n'), text: `+${all.length - 4} more` }));
    this.banner.append(el('span', { class: 'changed-label', text: all.length === 1 ? 'One fact differs' : 'What differs' }), ...(facts.length ? facts : [el('span', { class: 'muted', text: 'not reported' })]));
    if (this.slots.length === 2) {
      const d = this.divergeTick;
      this.banner.append(d === null || d === undefined
        ? el('span', { class: 'chip', text: 'timelines identical' })
        : el('button', { class: 'chip-btn', onclick: () => this.transport.seekTick(d) }, 'Timelines diverge at ' + fmtTime(d)));
    }
  }

  renderExplain() {
    clear(this.explain);
    if (!this.slots.length) { this.explain.append(el('div', { class: 'muted', text: 'Nothing loaded.' })); return; }
    for (const s of this.slots) {
      const winner = s.result && s.result.winner;
      this.explain.append(el('div', { class: 'ex-head' },
        this.paired ? el('span', { class: 'world-tag tag-' + s.tag.toLowerCase(), text: s.tag }) : null,
        el('b', { style: { color: winner ? teamStyle(s.st.teamIndex(winner)).color : '' }, text: resultText(s.result, s.status) })));
      if (!s.explanation.length) this.explain.append(el('div', { class: 'muted', text: s.status ? 'Nothing decisive so far.' : 'No explanation lines from the server.' }));
      for (const line of s.explanation) {
        const has = line.tick !== null;
        this.explain.append(el(has ? 'button' : 'div', { class: 'ex-line', onclick: has ? () => this.transport.seekTick(line.tick) : null },
          has ? el('span', { class: 'log-t', text: (s.isMatch ? fmtClock(line.tick) : fmtTime(line.tick).replace(' s', '')) }) : null, s.isMatch ? withNames(s.st, line.text) : line.text));
      }
    }
  }

  renderControls() {
    clear(this.controls);
    const slot = this.slots[this.active];
    const teams = slot ? slot.st.teams : [];
    const views = ['spectator', ...teams];
    this.controls.append(el('div', { class: 'seg', title: 'Vision (V)' }, el('span', { class: 'seg-label', text: 'Vision' }),
      views.map((v) => el('button', { class: v === this.view ? 'active' : '', disabled: !slot, onclick: () => this.setView(v) }, v === 'spectator' ? 'Spectator' : titleCase(v) + ' fog'))));
    if (this.paired) {
      const single = this.narrow || this.toggleMode;
      this.controls.append(el('div', { class: 'seg', title: 'Tab switches A/B' }, el('span', { class: 'seg-label', text: 'Boards' }),
        el('button', { class: !single ? 'active' : '', disabled: !!this.narrow, onclick: () => { this.toggleMode = false; this.applyLayout(); this.renderControls(); } }, 'Side by side'),
        el('button', { class: single && this.active === 0 ? 'active' : '', onclick: () => { this.toggleMode = true; this.active = 0; this.afterToggle(); } }, 'Only A'),
        el('button', { class: single && this.active === 1 ? 'active' : '', onclick: () => { this.toggleMode = true; this.active = 1; this.afterToggle(); } }, 'Only B')));
      this.controls.append(el('label', { class: 'check' },
        el('input', { type: 'checkbox', checked: this.showChanged, onchange: (ev) => { this.showChanged = ev.target.checked; this.applyOverlays(); } }), 'Mark changed fact'));
    }
    if (slot && slot.isMatch) {
      this.controls.append(this.cameraBox);
      this.renderCamera();
    }
    if (slot && !slot.isMatch) {
      const keep = this.forkSeat && slot.st.unitTeam[this.forkSeat.value] ? this.forkSeat.value : slot.seats[0];
      this.forkSeat = el('select', { title: 'Seat to take after forking' },
        Object.keys(slot.st.unitTeam).map((id) => el('option', { value: id, selected: id === keep }, id)));
      this.controls.append(el('div', { class: 'seg fork' },
        el('button', { class: 'primary', title: 'Fork at the decision boundary at or before this tick, then play (F)', onclick: () => this.fork() }, `Fork ${this.paired ? slot.tag + ' ' : ''}here`),
        el('span', { class: 'seg-label', text: 'as' }), this.forkSeat));
    }
    const match = slot && slot.isMatch;
    this.controls.append(el('span', { class: 'muted keys-inline', text: 'Space play · arrows step · [ ] speed · V vision · 1-9 markers' + (this.paired ? ' · Tab A/B' : '') + (match ? ' · Tab scoreboard · click a hero for its abilities · wheel/+/- zoom · drag pan · 0 fit' : ' · F fork') }));
  }

  /** Lane matches: zoom, fit and follow-a-hero for the active board. */
  renderCamera() {
    const slot = this.slots[this.active];
    if (!slot || !slot.isMatch) return;
    const board = this.frames[this.active].board;
    const heroes = Object.keys(slot.st.unitTeam);
    const follow = el('select', { title: 'Keep a hero centred', onchange: () => board.setFollow(follow.value || null) },
      el('option', { value: '' }, 'follow: off'), heroes.map((id) => el('option', { value: id, selected: board.follow === id }, 'follow ' + id)));
    clear(this.cameraBox).append(el('span', { class: 'seg-label', text: 'View' }),
      el('button', { title: 'Zoom out (-)', onclick: () => board.zoomAt(0.8, board.W / 2, board.H / 2) }, '-'),
      el('button', { class: board.zoom <= 1 && !board.follow ? 'active' : '', title: 'Fit the whole map (0)', onclick: () => board.resetCamera() }, 'Fit ' + (board.zoom > 1 ? Math.round(board.zoom * 10) / 10 + 'x' : '')),
      el('button', { title: 'Zoom in (+)', onclick: () => board.zoomAt(1.25, board.W / 2, board.H / 2) }, '+'),
      follow);
  }

  afterToggle() { this.applyLayout(); this.renderControls(); this.refreshInspector(); this.updateHud(); }

  async fork() {
    const slot = this.slots[this.active];
    if (!slot) return;
    const tick = Math.floor(this.currentTick() / slot.interval) * slot.interval;
    const seat = this.forkSeat && this.forkSeat.value ? this.forkSeat.value : null;
    if (!seat) { this.app.toast('Pick a seat to fork into.'); return; }
    try {
      const session = await this.app.api.fork({ replay_id: slot.id, tick, seat });
      this.app.switchMode('play', { session, note: `Forked from replay ${slot.id} at ${fmtTime(tick)}.`, publicId: slot.header.public_id });
    } catch (err) { this.app.toast(err.message); }
  }

  key(ev) {
    const k = ev.key;
    const t = this.transport;
    if (k === ' ') { t.toggle(); return true; }
    if (k === 'ArrowRight') { t.step(ev.shiftKey ? 10 : 1); return true; }
    if (k === 'ArrowLeft') { t.step(ev.shiftKey ? -10 : -1); return true; }
    if (k === 'Home') { t.pause(); t.seek(0); return true; }
    if (k === 'End') { t.pause(); t.seek(t.n - 1); return true; }
    if (k === '[') { t.nudgeSpeed(-1); return true; }
    if (k === ']') { t.nudgeSpeed(1); return true; }
    if (/^[1-9]$/.test(k)) { t.jump(Number(k) - 1); return true; }
    const slot = this.slots[this.active];
    if (slot && slot.isMatch) {
      const board = this.frames[this.active].board;
      if (k === '+' || k === '=') { board.zoomAt(1.25, board.W / 2, board.H / 2); return true; }
      if (k === '-') { board.zoomAt(0.8, board.W / 2, board.H / 2); return true; }
      if (k === '0') { board.resetCamera(); return true; }
    }
    if (k.toLowerCase() === 'f' && !(slot && slot.isMatch)) { this.fork(); return true; }
    if (k.toLowerCase() === 'v' && this.slots.length) {
      const views = ['spectator', ...this.slots[0].st.teams];
      this.setView(views[(views.indexOf(this.view) + 1) % views.length]);
      return true;
    }
    if (k === 'Tab' && this.paired && this.slots.length === 2) {
      this.active = 1 - this.active;
      this.afterToggle();
      return true;
    }
    if (k === 'Escape') { this.pick(null); return true; }
    return false;
  }
}

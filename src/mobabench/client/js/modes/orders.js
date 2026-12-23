// Order composer for the seat's unit: tools, draft, the per-window queue (timed `at`
// offsets), the team message and the feedback from the last submission.
// It never decides whether an order is legal; the server does and its answer is shown.
import { el, clear, fmtTime, orderText, reasonText, inRange, titleCase, debounce, samePos, atRank, rankOf } from '../util.js';

export class OrderComposer {
  /** deps: { board, preview(path) -> Promise, onCommit(), toast(msg) } */
  constructor(host, deps) {
    this.deps = deps;
    this.st = null;
    this.obs = null;
    this.enabled = false;
    this.tool = null; // null | 'move' | 'attack' | 'attack_once' | 'ward' | { cast: abilityId } | { use: itemId }
    this.draft = null; // { kind:'move', path, preview }
    this.queue = []; // [{ at, order, preview? }]
    this.feedback = [];
    this.hint = '';
    this.previewSeq = 0;
    this.requestPreview = debounce(() => this.fetchPreview(), 50);

    this.body = el('div', { class: 'orders-body' });
    this.message = el('input', { type: 'text', class: 'msg-input', placeholder: 'Optional message to allies', maxlength: 140 });
    this.msgCount = el('span', { class: 'muted num', text: '0/140' });
    this.message.addEventListener('input', () => { this.msgCount.textContent = `${this.message.value.length}/${this.message.maxLength}`; });
    this.commitBtn = el('button', { class: 'commit', onclick: () => this.deps.onCommit() }, 'Commit / advance 1 s', el('span', { class: 'keycap', text: 'Space' }));
    this.fbHost = el('div', { class: 'feedback' });
    this.msgRow = el('div', { class: 'msg-row' }, this.message, this.msgCount);
    host.append(this.body, this.msgRow, this.commitBtn, this.fbHost);
  }

  setContext(st, obs) {
    this.st = st;
    this.obs = obs;
    this.message.maxLength = st ? st.messageMax : 140;
    this.msgRow.hidden = !(obs && obs.you);
    this.msgCount.textContent = `${this.message.value.length}/${this.message.maxLength}`;
    this.render();
  }

  /** New decision window: drop the queue and draft. */
  reset() {
    this.tool = null; this.draft = null; this.queue = []; this.hint = '';
    this.message.value = '';
    this.msgCount.textContent = `0/${this.message.maxLength}`;
    this.sync();
  }

  setEnabled(on, label) {
    this.enabled = on;
    this.commitBtn.disabled = !on;
    this.message.disabled = !on || !this.me();
    if (label) this.commitBtn.firstChild.textContent = label;
    this.render();
  }

  me() { return this.obs && this.obs.you && this.obs.you.alive ? this.obs.you : null; }
  abilities() { return this.st && this.obs && this.obs.you ? this.st.abilitiesOf(this.obs.you).filter((a) => !a.basic) : []; }
  basic() { return this.st && this.obs && this.obs.you ? this.st.abilitiesOf(this.obs.you).find((a) => a.basic) : null; }
  full() { return this.queue.length >= (this.st ? this.st.maxOrders : 3); }

  setTool(tool) {
    if (!this.enabled || !this.me()) return;
    if (tool && this.full()) { this.hint = `Queue is full (${this.st.maxOrders} orders per window). Remove one first.`; this.sync(); return; }
    this.tool = tool;
    this.draft = tool === 'move' ? { kind: 'move', path: [], preview: null } : null;
    this.hint = '';
    if (tool && tool.cast) {
      const a = this.abilities().find((x) => x.id === tool.cast);
      const back = ((this.obs.you || {}).recast || {})[tool.cast]; // a second use that takes no target
      if (a && (a.target === 'self' || !a.target || (back && /Cast again, without a target/.test(a.text || '')))) { this.push({ kind: 'cast', ability: a.id }); return; }
    }
    this.sync();
  }

  push(order, preview) {
    if (this.full()) { this.hint = 'Queue is full.'; this.sync(); return; }
    const last = this.queue[this.queue.length - 1];
    this.queue.push({ at: last ? Math.min(this.st.interval - 1, last.at + 1) : 0, order, preview: preview || null });
    this.tool = null; this.draft = null; this.hint = '';
    this.sync();
  }

  finishDraft() {
    if (this.draft && this.draft.kind === 'move' && this.draft.path.length) {
      this.push({ kind: 'move', path: this.draft.path.map((c) => [...c]) }, this.draft.preview);
      return true;
    }
    return false;
  }

  cancel() {
    if (this.tool || this.draft) { this.tool = null; this.draft = null; this.hint = ''; this.sync(); return true; }
    return false;
  }

  async fetchPreview() {
    const d = this.draft;
    if (!d || d.kind !== 'move' || !d.path.length) return;
    const seq = ++this.previewSeq;
    try {
      const res = await this.deps.preview(d.path);
      if (seq !== this.previewSeq || this.draft !== d) return;
      d.preview = res || null;
    } catch (err) {
      if (seq !== this.previewSeq || this.draft !== d) return;
      d.preview = { ok: false, cells: [], ticks: 0, reason: err.message };
    }
    this.sync();
  }

  /** Board click. Returns true when the click was used for an order. */
  click(pick) {
    const me = this.me();
    if (!this.enabled || !me) return false;
    // lane matches: minions, towers, cores and neutral camps are attackable too
    const enemy = pick.unit && pick.unit.alive && pick.unit.team !== me.team ? pick.unit : null;
    const ally = pick.unit && pick.unit.alive && pick.unit.team === me.team && (!pick.unit.kind || pick.unit.kind === 'hero') ? pick.unit : null;
    if (pick.button === 2 && !this.tool) {
      if (enemy) { this.push({ kind: 'attack', target: enemy.id }); return true; }
      this.setTool('move');
      if (!this.draft) return true;
    }
    if (!this.tool) return false;
    if (this.tool === 'move') {
      if (this.st.isWall(pick.cell[0], pick.cell[1])) { this.hint = 'That cell is a wall.'; this.sync(); return true; }
      const d = this.draft;
      if (d.path.length >= this.st.maxWaypoints) { this.hint = `A move order takes at most ${this.st.maxWaypoints} waypoints.`; this.sync(); return true; }
      if (d.path.length && samePos(d.path[d.path.length - 1], pick.cell)) { this.finishDraft(); return true; }
      d.path.push([...pick.cell]);
      d.preview = null;
      this.requestPreview();
      this.sync();
      return true;
    }
    if (this.tool === 'ward') {
      if (this.st.isWall(pick.cell[0], pick.cell[1])) { this.hint = 'That cell is a wall.'; this.sync(); return true; }
      this.push({ kind: 'ward', target: [...pick.cell] });
      return true;
    }
    if (this.tool === 'attack' || this.tool === 'attack_once') {
      if (!enemy) { this.hint = this.st.isMatch ? 'Attack needs a visible enemy hero, minion, tower, core or camp: click one.' : 'Attack needs a visible enemy: click one.'; this.sync(); return true; }
      this.push({ kind: this.tool, target: enemy.id });
      return true;
    }
    if (this.tool.use) {
      if (!enemy || enemy.kind !== 'neutral') { this.hint = 'This item needs a visible neutral creature: click one.'; this.sync(); return true; }
      this.push({ kind: 'use', item: this.tool.use, target: enemy.id });
      return true;
    }
    const a = this.abilities().find((x) => x.id === this.tool.cast);
    if (!a) return false;
    if (a.target === 'enemy') {
      if (!enemy) { this.hint = `${titleCase(a.id)} needs a visible enemy.`; this.sync(); return true; }
      this.push({ kind: 'cast', ability: a.id, target: enemy.id });
    } else if (a.target === 'ally') {
      if (!ally) { this.hint = `${titleCase(a.id)} needs an ally (or yourself).`; this.sync(); return true; }
      this.push({ kind: 'cast', ability: a.id, target: ally.id });
    } else {
      if (this.st.isWall(pick.cell[0], pick.cell[1])) { this.hint = 'That cell is a wall.'; this.sync(); return true; }
      this.push({ kind: 'cast', ability: a.id, target: [...pick.cell] });
    }
    return true;
  }

  /** Keyboard. Returns true when handled. */
  key(ev) {
    if (!this.enabled) return false;
    const k = ev.key.toLowerCase();
    if (k === 'm') { this.setTool('move'); return true; }
    if (k === 'a') { this.setTool('attack'); return true; }
    if (k === 'o' && this.canAttackOnce()) { this.setTool('attack_once'); return true; }
    if (k === 'h') { if (this.me() && !this.full()) this.push({ kind: 'hold' }); return true; }
    if (k === 'enter') return this.finishDraft();
    if (k === 'backspace' && this.draft && this.draft.kind === 'move') {
      this.draft.path.pop(); this.draft.preview = null;
      if (this.draft.path.length) this.requestPreview();
      this.sync();
      return true;
    }
    if (/^[1-9]$/.test(k)) {
      const a = this.abilities()[Number(k) - 1];
      if (a) { this.setTool({ cast: a.id }); return true; }
    }
    return false;
  }

  /** Rules with a farming mode have the single-attack order. */
  canAttackOnce() { return !!((((this.st || {}).match || {}).rules || {}).mechanics || {}).farming; }

  buildAction() {
    this.finishDraft();
    const orders = this.queue.slice().sort((p, q) => p.at - q.at).map((q) => ({ at: q.at, ...q.order }));
    const message = this.message.value.trim();
    return { orders, message: message || null };
  }

  setFeedback(list) { this.feedback = list || []; this.renderFeedback(); }

  /** Overlay pieces for the board. */
  overlay() {
    const me = this.me();
    const out = { routes: [], targets: [], range: null };
    if (!me) return out;
    for (const q of this.queue) {
      const o = q.order;
      if (o.kind === 'move') out.routes.push({ from: me.pos, waypoints: o.path, ...(q.preview || {}), draft: false });
      else if (o.kind === 'attack' || o.kind === 'attack_once') out.targets.push({ unit: o.target, label: `+${q.at} attack` });
      else if (o.kind === 'ward') out.targets.push({ cell: o.target, label: `+${q.at} ward` });
      else if (o.kind === 'cast' && o.target !== undefined) out.targets.push(Array.isArray(o.target) ? { cell: o.target, label: `+${q.at} ${o.ability}` } : { unit: o.target, label: `+${q.at} ${o.ability}` });
    }
    if (this.draft && this.draft.kind === 'move') out.routes.push({ from: me.pos, waypoints: this.draft.path, ...(this.draft.preview || {}), draft: true });
    if ((this.tool === 'attack' || this.tool === 'attack_once') && this.basic()) out.range = { unit: me.id, r: this.basic().range, label: 'attack range ' + this.basic().range };
    if (this.tool && this.tool.cast) {
      const a = this.abilities().find((x) => x.id === this.tool.cast);
      if (a && a.range > 0 || Array.isArray(a.range)) out.range = { unit: me.id, r: atRank(a.range, rankOf(me, a.id)), label: `${a.id} range ${atRank(a.range, rankOf(me, a.id))}` };
    }
    if (this.tool && this.tool.use) {
      const r = ((this.st.items[this.tool.use] || {}).effect || {}).cull_range;
      if (r) out.range = { unit: me.id, r, label: 'cull range ' + r };
    }
    if (this.tool === 'ward') {
      const r = (((this.st.match || {}).rules || {}).wards || {}).place_range || 3;
      out.range = { unit: me.id, r, label: 'ward range ' + r };
    }
    return out;
  }

  sync() { this.render(); if (this.deps.onChange) this.deps.onChange(); }

  toolHint() {
    if (this.hint) return this.hint;
    if (!this.tool) return 'Pick an order, or right-click the map: a cell to move, an enemy to attack.' + (this.st.isMatch ? ' Wheel zooms, drag pans.' : '');
    if (this.tool === 'move') return `Click cells to add waypoints (1-${this.st.maxWaypoints}). Enter or a second click on the last one queues the move.`;
    if (this.tool === 'attack' || this.tool === 'attack_once') return this.st.isMatch ? 'Click a visible enemy: hero, minion, tower, core or neutral camp.' : 'Click a visible enemy.';
    if (this.tool === 'ward') return 'Click a floor cell in range with line of sight to place a ward.';
    if (this.tool.use) return 'Click a neutral creature in range to cull it.';
    const a = this.abilities().find((x) => x.id === this.tool.cast);
    if (!a) return '';
    return a.target === 'ground' ? `Click a target cell (range ${a.range}).` : `Click ${a.target === 'ally' ? 'an ally' : 'a visible enemy'} (range ${a.range}).`;
  }

  render() {
    const host = clear(this.body);
    const me = this.obs && this.obs.you;
    if (!this.st || !me) { host.append(el('div', { class: 'muted', text: this.st ? 'Watching: no seat, so no orders.' : 'Start an encounter to give orders.' })); return; }
    const kit = this.st.kitOf(me) || {};
    host.append(el('div', { class: 'section-label' }, `Orders for ${me.id} `, el('span', { class: 'muted', text: kit.name || '' })));
    host.append(el('div', { class: 'kv' }, el('div', {}, el('span', { text: 'Active' }), el('b', { text: me.alive ? orderText(me.order) : 'eliminated' }))));
    if (!me.alive) { host.append(el('div', { class: 'note', text: 'Your unit is down. You can still advance the clock.' })); return; }
    const on = this.enabled;
    const toolBtn = (label, key, active, fn, extra, cls) => el('button', { class: 'tool ' + (active ? 'active ' : '') + (cls || ''), disabled: !on, onclick: fn },
      el('span', { class: 'keycap', text: key }), label, extra ? el('small', { text: extra }) : null);
    host.append(el('div', { class: 'tools' },
      toolBtn('Move', 'M', this.tool === 'move', () => this.setTool('move')),
      toolBtn('Attack', 'A', this.tool === 'attack', () => this.setTool('attack')),
      toolBtn('Hold', 'H', false, () => { if (!this.full()) this.push({ kind: 'hold' }); })));
    if (this.canAttackOnce()) host.append(el('div', { class: 'tools' }, toolBtn('Attack once', 'O', this.tool === 'attack_once', () => this.setTool('attack_once'))));
    const avail = this.obs.available || {};
    host.append(el('div', { class: 'tools' }, this.abilities().map((a, i) => {
      const cd = me.cd && me.cd[a.id];
      const ready = avail[a.id] !== undefined ? avail[a.id] : !cd;
      return toolBtn(titleCase(a.id), String(i + 1), this.tool && this.tool.cast === a.id, () => this.setTool({ cast: a.id }), ready ? 'ready' : cd ? fmtTime(cd) : 'not ready', ready ? '' : 'cooling');
    })));
    if ((me.can_level || []).length) {
      host.append(el('div', { class: 'section-label', text: `Skill points: ${me.skill_points}` }));
      host.append(el('div', { class: 'tools' }, me.can_level.map((id) => toolBtn('+ ' + titleCase(id).replace(/_/g, ' '), '', false,
        () => { if (!this.full()) this.push({ kind: 'level', ability: id }); }, `rank ${((me.ranks || {})[id] || 0) + 1}`))));
    }
    host.append(el('div', { class: 'hint' + (this.hint ? ' warn' : ''), text: this.toolHint() }));

    host.append(el('div', { class: 'section-label' }, `Queue ${this.queue.length}/${this.st.maxOrders}`, el('span', { class: 'muted', text: ' tick offset 0-' + (this.st.interval - 1) })));
    const list = el('div', { class: 'queue' });
    let prevAt = -1;
    this.queue.forEach((q, i) => {
      const bad = q.at <= prevAt;
      prevAt = q.at;
      const o = q.order;
      let warn = '';
      if (bad) warn = 'offsets must increase';
      else if (o.kind === 'cast' && Array.isArray(o.target)) {
        const a = this.abilities().find((x) => x.id === o.ability);
        if (a && a.range !== 'global' && !inRange(me.pos, o.target, atRank(a.range, rankOf(me, a.id)))) warn = 'beyond range from here';
      }
      const at = el('input', { type: 'number', class: 'at', min: 0, max: this.st.interval - 1, value: q.at, disabled: !on, title: 'Tick offset inside this window' });
      at.addEventListener('change', () => { q.at = Math.max(0, Math.min(this.st.interval - 1, Math.round(Number(at.value) || 0))); this.sync(); });
      list.append(el('div', { class: 'q-row' + (warn ? ' warn' : '') },
        el('span', { class: 'muted', text: '+' }), at,
        el('span', { class: 'q-text', text: orderText(o) }),
        q.preview && q.preview.ok ? el('span', { class: 'num muted', text: fmtTime(q.preview.ticks) }) : null,
        el('button', { class: 'x', title: 'Remove', disabled: !on, onclick: () => { this.queue.splice(i, 1); this.sync(); } }, 'x'),
        warn ? el('div', { class: 'q-warn', text: warn }) : null));
    });
    if (this.draft && this.draft.kind === 'move') {
      const p = this.draft.preview;
      const info = !this.draft.path.length ? 'no waypoints yet' : !p ? 'routing...' : p.ok ? `${fmtTime(p.ticks)} (${p.ticks} ticks, ${p.cells.length} cells)` : reasonText(p.reason);
      list.append(el('div', { class: 'q-row draft' + (p && !p.ok ? ' warn' : '') },
        el('span', { class: 'q-text', text: 'draft: ' + (this.draft.path.length ? orderText(this.draft) : 'move') }),
        el('button', { class: 'mini', disabled: !this.draft.path.length, onclick: () => this.finishDraft() }, 'Queue'),
        el('div', { class: 'q-warn', text: info })));
    }
    if (!this.queue.length && !this.draft) list.append(el('div', { class: 'muted', text: 'Empty: the unit keeps its active order.' }));
    host.append(list);
  }

  renderFeedback() {
    const host = clear(this.fbHost);
    if (!this.feedback.length) return;
    host.append(el('div', { class: 'section-label', text: 'Server feedback' }));
    for (const f of this.feedback) {
      const ok = f.status === 'accepted';
      const pending = f.status === 'queued';
      host.append(el('div', { class: 'fb ' + (ok ? 'ok' : pending ? 'pending' : 'bad') },
        el('b', { text: String(f.status || 'rejected') }),
        ' ' + orderText(f.order) + (f.order && f.order.at ? ` @+${f.order.at}` : ''),
        pending ? el('div', { class: 'fb-reason', text: 'checked when its tick arrives' }) : null,
        ok || pending ? null : el('div', { class: 'fb-reason', text: reasonText(f.reason) + (f.status === 'rejected' ? ' - the unit holds instead.' : '') })));
    }
  }
}

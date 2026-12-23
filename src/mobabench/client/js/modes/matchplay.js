// PLAY, lane matches: the setup form (map, styles, start mode, seat) and, for a hero seat,
// the match panel (gold, level, items, wards, respawn) with Buy / Recall / Ward. Orders go into
// the same per-window queue as moves and casts; the server's verdict comes back as feedback.
import { el, clear, fmtTime } from '../util.js';
import { teamStyle } from '../theme.js';

export class MatchSetup {
  /** onStart(body) receives the POST /api/session body. */
  constructor(app, onStart) {
    this.app = app;
    this.onStart = onStart;
    this.selMap = el('select', { onchange: () => this.fillSeats() });
    this.selWest = el('select');
    this.selEast = el('select');
    this.selStart = el('select', {},
      el('option', { value: 'base' }, 'everyone in base'),
      el('option', { value: 'assigned' }, 'at lane assignments'));
    this.selSeat = el('select');
    this.btn = el('button', { class: 'primary', onclick: () => this.start() }, 'Start lane match');
    this.info = el('div', { class: 'muted small-note' });
    this.root = el('div', { class: 'panel' },
      el('div', { class: 'panel-title', text: 'Lane match' }),
      el('div', { class: 'form-grid' },
        el('label', { class: 'wide' }, 'Map', this.selMap),
        el('label', {}, 'West style', this.selWest), el('label', {}, 'East style', this.selEast),
        el('label', {}, 'Start', this.selStart), el('label', {}, 'Your hero', this.selSeat)),
      el('div', { class: 'btn-row' }, this.btn),
      this.info);
    this.fill();
  }

  maps() { return ((this.app.meta && this.app.meta.match) || {}).maps || []; }

  fill() {
    const m = (this.app.meta && this.app.meta.match) || {};
    clear(this.selMap);
    for (const map of this.maps()) {
      const n = (map.heroes || []).length / 2;
      this.selMap.append(el('option', { value: map.id }, `${map.id} (${(map.size || []).join('x')}, ${n}v${n})`));
    }
    for (const [sel, pick] of [[this.selWest, 'pusher'], [this.selEast, 'rotator']]) {
      clear(sel);
      for (const s of m.styles || []) sel.append(el('option', { value: s, selected: s === pick }, s));
    }
    this.root.hidden = !this.maps().length;
    this.fillSeats();
  }

  fillSeats() {
    const map = this.maps().find((x) => x.id === this.selMap.value);
    clear(this.selSeat);
    this.selSeat.append(el('option', { value: '' }, 'none (watch)'));
    for (const h of (map && map.heroes) || []) this.selSeat.append(el('option', { value: h.id }, `${h.id} (${h.team}, ${h.kit})`));
    this.info.textContent = map ? `Lanes: ${(map.lanes || []).join(', ')}. Time cap ${fmtTime(map.time_cap_ticks)}.` : '';
  }

  start() {
    if (!this.selMap.value) return;
    this.onStart({
      match: { map: this.selMap.value, west: this.selWest.value, east: this.selEast.value, start: this.selStart.value, heavy_lane: null },
      seat: this.selSeat.value || null,
    });
  }
}

/** Gold and used-up components for completing `it` with the items in `held` (same rule as the engine). */
function quote(byId, it, held) {
  const left = [...held];
  let cost = it.cost || 0;
  let used = 0;
  for (const part of it.recipe || []) {
    const i = left.indexOf(part);
    if (i < 0) continue;
    left.splice(i, 1);
    cost -= (byId[part] || {}).cost || 0;
    used += 1;
  }
  return { cost, used, left: [...left, it.id] };
}

export class MatchPanel {
  /** deps: { composer } - Buy/Recall push orders into its queue; Ward arms its 'ward' tool. */
  constructor(host, deps) {
    this.host = host;
    this.deps = deps;
    this.st = null;
    this.obs = null;
  }

  setContext(st, obs) { this.st = st; this.obs = obs; this.render(); }

  render() {
    const host = clear(this.host);
    const st = this.st;
    const you = this.obs && this.obs.you;
    if (!st || !st.isMatch || !you) { host.hidden = true; return; }
    host.hidden = false;
    const c = this.deps.composer;
    const on = c.enabled && you.alive;
    const rules = (st.match && st.match.rules) || {};
    const slots = (st.match && st.match.max_item_slots) || 3;
    const queued = c.queue.map((q) => q.order);
    // what the queued shop orders will leave: held items and gold spent (sales count when they happen)
    let held = [...(you.items || [])];
    let spent = 0;
    for (const o of queued) {
      if (o.kind === 'buy' && st.items[o.item]) { const q = quote(st.items, st.items[o.item], held); spent += q.cost; held = q.left; }
      if (o.kind === 'sell' && held.includes(o.item)) held.splice(held.indexOf(o.item), 1);
    }
    const shop = (rules.mechanics || {}).shop;
    const gold = (you.gold || 0) - spent;
    const items = you.items || [];
    const style = teamStyle(st.teamIndex(you.team));

    host.append(el('div', { class: 'section-label' }, 'Hero ', el('span', { style: { color: style.color }, text: you.id })));
    const xpFrac = you.xp_next ? Math.min(1, (you.xp || 0) / you.xp_next) : 1;
    host.append(el('div', { class: 'mstat' },
      el('div', {}, el('small', { text: 'Gold' }), el('b', { class: 'gold', text: String(you.gold ?? 0) }), spent ? el('span', { class: 'muted', text: ` (-${spent} queued)` }) : null),
      el('div', {}, el('small', { text: 'Level' }), el('b', { text: String(you.level ?? 1) }),
        el('div', { class: 'meter xp', title: `${you.xp ?? 0} / ${you.xp_next ?? 'max'} xp` }, el('i', { style: { width: Math.round(xpFrac * 100) + '%' } }))),
      el('div', {}, el('small', { text: 'Wards' }), el('b', { text: String(you.wards ?? 0) })),
      el('div', {}, el('small', { text: 'Damage' }), el('b', { text: (you.damage_pct ?? 100) + '%' }))));
    host.append(el('div', { class: 'item-slots' },
      Array.from({ length: slots }, (_, i) => {
        const it = items[i] && (st.items[items[i]] || { name: items[i] });
        return el('span', { class: 'slot' + (it ? ' full' : ''), title: it ? `${it.name}: ${it.text || ''}` : 'empty slot' }, it ? it.name : '-');
      })));
    if (you.max_mana !== undefined) host.append(el('div', { class: 'muted', text: `Mana ${you.mana} / ${you.max_mana}` }));
    if (shop && items.length) {
      const cds = you.item_cd || {};
      host.append(el('div', { class: 'tools' },
        ...Object.keys(cds).map((id) => el('button', { class: 'tool', disabled: !on || c.full() || cds[id] > 0, title: (st.items[id] || {}).text || '', onclick: () => (((st.items[id] || {}).effect || {}).cull_range ? c.setTool({ use: id }) : c.push({ kind: 'use', item: id })) }, 'Use ' + ((st.items[id] || {}).name || id), cds[id] > 0 ? el('small', { text: fmtTime(cds[id]) }) : null)),
        ...(you.in_base ? items.map((id) => el('button', { class: 'tool', disabled: !on || c.full() || !held.includes(id), title: 'Sell for ' + Math.floor((((st.items[id] || {}).cost || 0) * shop.sell_pct) / 100) + ' gold', onclick: () => c.push({ kind: 'sell', item: id }) }, 'Sell ' + ((st.items[id] || {}).name || id))) : [])));
    }
    if (!you.alive) {
      host.append(el('div', { class: 'note' }, el('b', { text: 'Down. ' }),
        typeof you.respawn_in === 'number' ? `Respawning in base in ${fmtTime(you.respawn_in)}. Keep advancing.` : 'Waiting to respawn.'));
    } else if (typeof you.recall_left === 'number' && you.recall_left > 0) {
      host.append(el('div', { class: 'note', text: `Recalling: home in ${fmtTime(you.recall_left)} unless you take damage or move.` }));
    }

    // actions: recall + ward
    const wardOn = c.tool === 'ward';
    host.append(el('div', { class: 'tools' },
      el('button', { class: 'tool', disabled: !on || you.in_base || c.full(), title: you.in_base ? 'Already in base' : `Channel ${fmtTime((rules.recall || {}).channel_ticks || 40)}, then appear in base`, onclick: () => c.push({ kind: 'recall' }) },
        el('span', { class: 'keycap', text: 'B' }), 'Recall'),
      el('button', { class: 'tool' + (wardOn ? ' active' : ''), disabled: !on || !(you.wards > 0), title: `Place a ward within ${(rules.wards || {}).place_range || 3} cells: sight ${(rules.wards || {}).sight || 5} for ${fmtTime((rules.wards || {}).ticks || 400)}`, onclick: () => c.setTool(wardOn ? null : 'ward') },
        el('span', { class: 'keycap', text: 'W' }), 'Ward', el('small', { text: `${you.wards ?? 0} left` }))));

    // shop
    host.append(el('div', { class: 'section-label' }, 'Shop ', el('span', { class: 'muted', text: you.in_base ? 'in base' : 'only in base' })));
    const list = el('div', { class: 'shop' });
    for (const it of (st.match && st.match.items) || []) {
      let why = '';
      const q = quote(st.items, it, held);
      if (!you.alive) why = 'down';
      else if (!you.in_base) why = 'not in base';
      else if ((it.effect || {}).cull_range && !st.isStrider(you.id)) why = 'only for the Strider';
      else if ((it.recipe || it.unique) && held.includes(it.id)) why = 'already held';
      else if (held.length - q.used >= slots) why = 'no free slot';
      else if (gold < q.cost) why = `need ${q.cost - gold} more`;
      list.append(el('button', { class: 'shop-item', disabled: !!why || !c.enabled || c.full(), title: `${it.name} (${it.cost} gold): ${it.text || ''}${it.recipe ? '\nComponents: ' + it.recipe.join(', ') : ''}${why ? '\nCannot buy: ' + why : ''}`, onclick: () => c.push({ kind: 'buy', item: it.id }) },
        el('span', { class: 'shop-name', text: it.name }),
        el('span', { class: 'shop-cost', text: q.cost === it.cost ? it.cost + 'g' : `${q.cost}g of ${it.cost}g` }),
        el('span', { class: 'shop-text', text: it.text || '' }),
        why ? el('span', { class: 'shop-why', text: why }) : null));
    }
    host.append(list);
  }

  key(ev) {
    const c = this.deps.composer;
    const you = this.obs && this.obs.you;
    if (!this.st || !this.st.isMatch || !you || !you.alive || !c.enabled) return false;
    const k = ev.key.toLowerCase();
    if (k === 'b') { if (!you.in_base && !c.full()) c.push({ kind: 'recall' }); return true; }
    if (k === 'w') { if (you.wards > 0) c.setTool(c.tool === 'ward' ? null : 'ward'); return true; }
    return false;
  }
}

// The scoreboard over the whole view: hold Tab to look, tap Tab to keep it open.
import { el, clear, fmtClock } from '../util.js';
import { teamStyle } from '../theme.js';
import { heroRecords, heroIcon, kda, bars, itemChips } from './heroes.js';
import { LeadChart } from './lead.js';

const HOLD_MS = 280;
const WIDTHS = [0, 40, 100, 72, 108, 298, 116, 84, 76, 100, 116]; // the first takes the rest
const num = (v) => (v === undefined || v === null ? '-' : Number(v).toLocaleString('en-US'));

export class Scoreboard {
  /** source() -> null, or { st, scene, controllers, points, endTick, result, onSeek, onPick } of the visible match */
  constructor(source) {
    this.source = source;
    this.body = el('div', { class: 'sb-body' });
    this.chart = new LeadChart((tick) => { const s = this.source(); if (s && s.onSeek) s.onSeek(tick); }, 92);
    this.chartBox = el('div', { class: 'sb-chart' }, el('div', { class: 'sb-caption', text: 'Gold lead over the match' }), this.chart.root);
    this.root = el('div', { class: 'scoreboard', hidden: true, role: 'dialog', 'aria-label': 'Scoreboard' },
      el('div', { class: 'sb-card' }, this.body, this.chartBox,
        el('div', { class: 'sb-foot' }, this.note = el('span'), el('span', { class: 'right', text: 'Tab or Esc closes' }))));
    this.root.addEventListener('click', (ev) => { if (ev.target === this.root) this.hide(); });
    this.body.addEventListener('pointerdown', (ev) => { // not click: the rows are redrawn while the match plays
      const row = ev.target.closest('tr[data-pick]');
      const s = this.source();
      if (row && s && ev.button === 0) s.onPick(row.dataset.pick);
    });
    document.body.append(this.root);
  }

  get open() { return !this.root.hidden; }

  /** Tab went down: open, or close one that was kept open. Returns false if there is no match to show. */
  down() {
    if (!this.source()) return false;
    if (this.open) { this.hide(); this.since = 0; } else { this.show(); this.since = performance.now(); }
    return true;
  }

  /** Tab came up: a long press closes, a tap leaves it open. */
  up() { if (this.open && this.since && performance.now() - this.since > HOLD_MS) this.hide(); this.since = 0; }

  toggle() { if (this.open) this.hide(); else this.show(); }

  show() { if (!this.source()) return; this.root.hidden = false; this.update(); }

  hide() { this.root.hidden = true; }

  /** The match moved on (or another one is shown). */
  update() {
    if (!this.open) return;
    const s = this.source();
    if (!s) { this.hide(); return; }
    const { st, scene } = s;
    const all = heroRecords(st, scene, s.controllers);
    const most = Math.max(1, ...st.teams.flatMap((t) => all[t].map((r) => r.tally.hero_damage || 0)));
    clear(this.body).append(this.head(s), ...st.teams.map((t) => this.table(s, t, all[t], most)));
    this.chartBox.hidden = !s.points || s.points.length < 2;
    if (!this.chartBox.hidden) { this.chart.set(s.points, st.teams, s.endTick); this.chart.setTick(scene.tick); }
    const others = st.teams.map((t) => [t, (((scene.match || {}).score || {})[t] || {}).kills - all[t].reduce((n, r) => n + (r.tally.kills || 0), 0)]).filter(([, n]) => n > 0);
    this.note.textContent = others.length ? `Not credited to a hero: ${others.map(([t, n]) => `${n} kills of ${t}`).join(', ')} (final blow by a minion, tower or creature).` : '';
  }

  head({ st, scene, result }) {
    const m = scene.match || {};
    const side = (team, right) => {
      const style = teamStyle(st.teamIndex(team));
      const sc = (m.score || {})[team] || {};
      const got = m.captured;
      const earned = m.stats && m.stats[team] ? m.stats[team].gold_earned : null;
      const facts = [
        ['Gold earned', earned === null ? null : num(earned)], ['Towers', sc.towers], ['Inhibitors', sc.inhibitors],
        ['Nests', got ? got.nests[team] : undefined],
        ['Convergences', got ? (got.convergence[team].join(', ') || '0') : undefined],
        ['Wardens', sc.wardens], ['Sovereigns', sc.sovereigns],
        ['Ascension', got && got.ascension === team ? (got.ascension_effect || 'yes').replace(/_/g, ' ') : undefined],
      ].filter(([, v]) => v !== undefined && v !== null);
      return el('div', { class: 'sb-side' + (right ? ' right-side' : '') },
        el('b', { class: 'sb-team', style: { color: style.color }, text: team }),
        el('div', { class: 'sb-facts' }, facts.map(([k, v]) => el('span', {}, el('small', { text: k }), el('b', { text: String(v) })))));
    };
    const kills = st.teams.map((t) => (((m.score || {})[t] || {}).kills ?? 0));
    const over = result && result.tick !== undefined && scene.tick >= result.tick;
    return el('div', { class: 'sb-head' }, side(st.teams[0]),
      el('div', { class: 'sb-score' }, el('div', { title: 'Hero kills' }, el('b', { text: kills[0] }), el('span', { text: 'kills' }), el('b', { text: kills[1] })),
        el('small', { text: fmtClock(scene.tick) + (over ? ` · ${result.winner ? result.winner + ' wins' : 'draw'}` : '') })),
      side(st.teams[1], true));
  }

  table({ st }, team, rows, most) {
    const style = teamStyle(st.teamIndex(team));
    const slots = (st.match && st.match.max_item_slots) || 3;
    const full = rows.some((r) => r.tally.assists !== undefined);
    const head = ['Hero', 'Lvl', 'K / D / A', 'Last hits', 'Gold', 'Items', 'Hero damage', 'Structures', 'Taken', 'Heals, shields', 'Now'];
    const hints = { 'Last hits': 'Minions and creatures finished', Gold: 'Earned so far (in hand)', 'Hero damage': 'Damage to enemy heroes, including what shields took', Structures: 'Damage to towers, inhibitors and cores', Taken: 'Damage taken, including what shields took', 'Heals, shields': 'Health restored and shields given' };
    return el('table', { class: 'sb-table' + (full ? '' : ' limited'), style: { borderColor: style.color } },
      el('colgroup', {}, WIDTHS.map((w) => el('col', { style: w ? { width: w + 'px' } : {} }))),
      el('thead', {}, el('tr', {}, head.map((h) => el('th', { title: hints[h] || null, text: h })))),
      el('tbody', {}, rows.map((r) => {
        const t = r.tally;
        const u = r.unit;
        const now = u && r.alive ? el('div', { class: 'sb-now' }, bars(u))
          : u ? el('span', { class: 'bad', text: typeof u.respawn_in === 'number' ? `back in ${Math.ceil(u.respawn_in / 10)} s` : 'down' })
            : el('span', { class: 'muted', text: r.agoTicks === null ? 'not seen yet' : `seen ${Math.round(r.agoTicks / 10)} s ago` });
        return el('tr', { class: r.alive === false ? 'down' : '', title: 'Click for abilities and items', dataset: { pick: r.pick } },
          el('td', { class: 'sb-hero' }, heroIcon(r.kit, style, 28, r.alive === false), el('span', {}, el('b', { text: r.name }), el('small', { text: [r.id, r.player].filter(Boolean).join(' · ') }))),
          el('td', { class: 'n', text: r.level ?? '-' }),
          el('td', { class: 'n strong', text: kda(t) }),
          el('td', { class: 'n', text: num(t.last_hits) }),
          el('td', { class: 'n' }, num(t.gold_earned), u && u.gold !== undefined ? el('small', { text: ` (${num(u.gold)})` }) : null),
          el('td', { class: 'sb-items' }, itemChips(st, r.items, slots)),
          el('td', { class: 'n' }, num(t.hero_damage), t.hero_damage === undefined ? null
            : el('div', { class: 'sb-bar' }, el('i', { style: { width: (100 * t.hero_damage) / most + '%', background: style.color } }))),
          el('td', { class: 'n', text: num(t.structure_damage) }),
          el('td', { class: 'n', text: num(t.damage_taken) }),
          el('td', { class: 'n', text: num(t.support) }),
          el('td', {}, now));
      })));
  }
}

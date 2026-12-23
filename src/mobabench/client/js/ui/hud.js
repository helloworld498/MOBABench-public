// Top-bar status: simulated clock, deadline, objective state and (lane matches) the score strip.
import { el, clear, fmtTime, fmtClock } from '../util.js';
import { teamStyle } from '../theme.js';

export class Hud {
  constructor(host) {
    this.host = host;
    this.clock = el('span', { class: 'hud-clock', text: '-' });
    this.deadline = el('span', { class: 'hud-deadline' });
    this.bar = el('i');
    this.objectives = el('div', { class: 'hud-objectives' });
    this.label = el('span', { class: 'hud-label' });
    this.matchBox = el('div', { class: 'hud-match' });
    this.board = el('button', { class: 'mini', hidden: true, title: 'Scoreboard: hold Tab to look, tap it to keep it open', onclick: () => this.onScoreboard && this.onScoreboard() },
      'Scoreboard', el('span', { class: 'keycap', text: 'Tab' }));
    host.append(
      this.board,
      this.label,
      el('div', { class: 'hud-time' }, this.clock, this.deadline, el('div', { class: 'meter clockbar' }, this.bar)),
      this.matchBox,
      this.objectives);
    this.key = '';
    this.matchKey = '';
  }

  /** Lane-match strip: per team kills / towers / wardens / gold, the wave clock and warden buffs. */
  setMatch(m, st, tick) {
    const key = m ? JSON.stringify([m.score, m.captured, m.gold, m.wave, m.next_wave_tick, m.buffs, Math.floor((tick || 0) / 10)]) : '';
    if (key === this.matchKey) return;
    this.matchKey = key;
    clear(this.matchBox);
    if (!m || !st) return;
    const teams = st.teams.length ? st.teams : Object.keys(m.score || {});
    for (const team of teams) {
      const style = teamStyle(st.teamIndex(team));
      const sc = (m.score || {})[team] || {};
      const gold = m.gold && m.gold[team] !== undefined ? m.gold[team] : null;
      const buff = m.buffs && m.buffs[team] > 0 ? m.buffs[team] : 0;
      this.matchBox.append(el('div', { class: 'hud-team', style: { borderColor: style.color } },
        el('span', { class: 'hud-team-name', style: { color: style.color }, text: team }),
        el('span', { title: 'Hero kills' }, el('small', { text: 'K' }), el('b', { text: sc.kills ?? 0 })),
        el('span', { title: 'Enemy towers destroyed' }, el('small', { text: 'T' }), el('b', { text: sc.towers ?? 0 })),
        sc.inhibitors !== undefined ? el('span', { title: 'Enemy inhibitors destroyed' }, el('small', { text: 'I' }), el('b', { text: sc.inhibitors })) : null,
        el('span', { title: 'Wardens taken' }, el('small', { text: 'W' }), el('b', { text: sc.wardens ?? 0 })),
        m.captured && m.captured.convergence[team].length ? el('span', { title: 'Convergences: ' + (m.captured.convergence[team].join(', ') || 'none') + (m.captured.ascension === team ? ' (Ascension' + (m.captured.ascension_effect ? ': ' + m.captured.ascension_effect.replace('_', ' ') : '') + ')' : '') }, el('small', { text: 'C' }), el('b', { text: m.captured.convergence[team].length + (m.captured.ascension === team ? '*' : '') })) : null,
        m.captured && m.captured.nests[team] ? el('span', { title: 'Brood creatures taken' }, el('small', { text: 'N' }), el('b', { text: m.captured.nests[team] })) : null,
        sc.sovereigns ? el('span', { title: 'Sovereigns taken' }, el('small', { text: 'S' }), el('b', { text: sc.sovereigns })) : null,
        gold !== null ? el('span', { class: 'hud-gold', title: 'Unspent team gold' }, el('b', { text: gold }), el('small', { text: 'g' })) : null,
        buff ? el('span', { class: 'hud-buff', title: 'Warden buff: bonus damage' }, 'buff ' + Math.ceil(buff / 10) + 's') : null));
    }
    if (typeof m.next_wave_tick === 'number') {
      const left = Math.max(0, m.next_wave_tick - (tick || 0));
      this.matchBox.append(el('div', { class: 'hud-wave', title: 'Minion waves' }, el('small', { text: 'wave ' + (m.wave || 0) }), el('b', { text: 'next ' + Math.ceil(left / 10) + 's' })));
    }
  }

  /** info: { label, tick, deadline, objectives[], st } - all optional. */
  set(info) {
    const { tick, deadline, st } = info;
    this.label.textContent = info.label || '';
    const fmt = info.match ? fmtClock : fmtTime;
    this.board.hidden = !info.match;
    this.clock.textContent = tick === undefined || tick === null ? '-' : fmt(tick);
    this.deadline.textContent = deadline ? ' / ' + fmt(deadline) : '';
    this.bar.style.width = deadline && tick !== undefined ? Math.min(100, (tick / deadline) * 100) + '%' : '0%';
    this.setMatch(info.match || null, st, tick);
    const objs = info.objectives || [];
    const key = JSON.stringify(objs.map((o) => [o.id, o.owner, o.progress]));
    if (key === this.key) return;
    this.key = key;
    clear(this.objectives);
    for (const o of objs) {
      const owner = teamStyle(st ? st.teamIndex(o.owner) : -1);
      const cap = Math.max(1, o.capture_ticks || 1);
      const teams = Object.keys(o.progress || {});
      this.objectives.append(el('div', { class: 'hud-obj' },
        el('span', { class: 'hud-obj-name', text: o.id || o.type }),
        el('span', { class: 'hud-obj-owner', style: { color: owner.color, borderColor: owner.color }, text: o.owner || 'unowned' }),
        el('div', { class: 'hud-obj-bars' }, teams.map((t) => {
          const s = teamStyle(st ? st.teamIndex(t) : -1);
          const v = o.progress[t] || 0;
          return el('div', { class: 'hud-obj-bar', title: `${t}: ${v} / ${cap} ticks` },
            el('span', { style: { color: s.color }, text: t }),
            el('div', { class: 'meter' }, el('i', { style: { width: Math.min(100, (v / cap) * 100) + '%', background: s.color } })),
            el('span', { class: 'num', text: (v / 10).toFixed(1) }));
        }))));
    }
  }
}

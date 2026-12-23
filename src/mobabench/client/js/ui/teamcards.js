// Both teams at a glance beside the board: level, score, health, mana, ultimate and way back.
import { el, clear, fmtTime } from '../util.js';
import { teamStyle } from '../theme.js';
import { heroRecords, heroIcon, kda, bars } from './heroes.js';

export class TeamCards {
  /** onPick(id), onFollow(id) */
  constructor(onPick, onFollow) {
    this.onPick = onPick;
    this.onFollow = onFollow;
    this.root = el('div', { class: 'team-cards', hidden: true });
    // The cards are redrawn while the match plays, so a pick is the press, not press and release.
    this.root.addEventListener('pointerdown', (ev) => {
      const card = ev.target.closest('.hero-card');
      if (!card || ev.button !== 0) return;
      const twice = this.last === card.dataset.id && ev.timeStamp - this.lastAt < 400;
      this.last = card.dataset.id; this.lastAt = ev.timeStamp;
      this.onPick(card.dataset.pick);
      if (twice) this.onFollow(card.dataset.id);
    });
    this.root.addEventListener('click', (ev) => { const c = ev.target.closest('.hero-card'); if (c && ev.detail === 0) this.onPick(c.dataset.pick); });
  }

  render(st, scene, selected, controllers) {
    this.root.hidden = !(st && st.isMatch && scene);
    if (this.root.hidden) return;
    const all = heroRecords(st, scene, controllers);
    clear(this.root);
    for (const team of st.teams) {
      const style = teamStyle(st.teamIndex(team));
      const players = [...new Set(all[team].map((r) => r.player).filter(Boolean))];
      this.root.append(el('div', { class: 'panel team-panel', style: { borderLeftColor: style.color } },
        el('div', { class: 'panel-title' }, el('span', { style: { color: style.color }, text: team }),
          players.length === 1 ? el('span', { class: 'right plain', text: players[0] }) : null),
        all[team].map((r) => this.card(st, r, style, selected, players.length > 1))));
    }
  }

  card(st, r, style, selected, showPlayer) {
    const u = r.unit;
    let state = '';
    if (u && !r.alive) state = typeof u.respawn_in === 'number' ? 'back in ' + Math.ceil(u.respawn_in / 10) + ' s' : 'down';
    else if (!u) state = r.agoTicks === null ? 'not seen yet' : `seen ${Math.round(r.agoTicks / 10)} s ago`;
    else if (u.recall_left > 0) state = 'recalling';
    const ult = r.ultimate;
    return el('button', {
      class: 'hero-card' + (r.alive === false ? ' down' : '') + (u ? '' : ' unseen') + (selected === r.id || selected === 'ghost:' + r.id ? ' active' : ''),
      title: `${r.name} ${r.id}. Click for abilities and items, double-click to follow on the map.`,
      dataset: { id: r.id, pick: r.pick },
    },
    el('span', { class: 'hc-icon' }, heroIcon(r.kit, style, 30, !u || !r.alive), el('b', { class: 'hc-level', title: 'Level', text: r.level ?? '?' })),
    el('span', { class: 'hc-main' },
      el('span', { class: 'hc-top' }, el('b', { text: r.name }), el('small', { text: [r.id, st.laneOf(r.id), showPlayer && r.player].filter(Boolean).join(' ') }),
        el('span', { class: 'hc-kda', title: 'Kills / deaths / assists', text: kda(r.tally) })),
      u && r.alive ? el('span', { class: 'hc-bars' }, bars(u)) : null,
      st.isStrider(r.id) ? el('span', { class: 'hc-role', title: 'The one hero of this team assigned to the wilds', text: 'Strider' }) : null,
      state ? el('span', { class: 'hc-state', text: state }) : null),
    el('span', {
      class: 'hc-ult' + (ult === 0 ? ' ready' : ''), text: ult === null || ult === 'no' ? '-' : ult === 0 ? 'R' : Math.ceil(ult / 10),
      title: ult === null ? 'Ultimate: not known' : ult === 'no' ? 'Ultimate not learned' : ult === 0 ? 'Ultimate ready' : 'Ultimate ready in ' + fmtTime(ult),
    }));
  }
}

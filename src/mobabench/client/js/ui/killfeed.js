// The last hero kills, fallen structures and objectives, over the corner of the board.
import { el, clear } from '../util.js';
import { teamStyle } from '../theme.js';
import { heroName, heroIcon } from './heroes.js';

const SHOWN = 6;

/** Feed lines of new scenes: [{tick, team, killer, victim, text}] in tick order. */
export function feedItems(scenes, st) {
  const out = [];
  for (const sc of scenes) {
    const culled = new Set(sc.events.filter((e) => e.type === 'item_used' && e.target).map((e) => st.unitTeam[e.unit] + ':' + e.tick));
    for (const ev of sc.events) {
      if (ev.type === 'death' && st.isHero(ev.unit)) {
        const by = ev.killer;
        const s = by && !st.isHero(by) ? (sc.byId.get(by) || sc.structures.find((x) => x.id === by) || {}) : {};
        const what = !by ? 'unseen' : s.kind === 'minion' ? 'minion' : s.kind === 'neutral' ? (st.kits[s.kit] || {}).name || 'creature' : s.kind || s.type || 'minion';
        out.push({ tick: ev.tick, team: st.teams.find((t) => t !== st.unitTeam[ev.unit]), killer: st.isHero(by) ? by : null, by: what, victim: ev.unit });
      } else if (ev.type === 'structure_destroyed') {
        const s = sc.structures.find((x) => x.id === ev.unit) || {};
        out.push({ tick: ev.tick, team: st.teams.find((t) => t !== ev.team), text: `destroys ${ev.team}'s ${[s.lane, s.tier, ev.kind].filter(Boolean).join(' ')}` });
      } else if (ev.type === 'objective_taken' && ev.team) {
        out.push({ tick: ev.tick, team: ev.team, text: `takes the ${[ev.convergence_variant, String(ev.objective).replace(/_\d+$/, '')].filter(Boolean).join(' ')}${culled.has(ev.team + ':' + ev.tick) ? ' with a cull' : ''}` });
      } else if (ev.type === 'ascension') {
        out.push({ tick: ev.tick, team: ev.team, text: `achieves Ascension${ev.effect ? ': ' + ev.effect.replace(/_/g, ' ') : ''}` });
      }
    }
  }
  return out;
}

export class KillFeed {
  constructor() {
    this.root = el('div', { class: 'kill-feed' });
    this.key = '';
  }

  /** Items of the last `span` ticks before `tick`. */
  render(st, items, tick, span) {
    const now = items.filter((x) => x.tick <= tick && x.tick > tick - span).slice(-SHOWN);
    const key = now.map((x) => x.tick + (x.victim || x.text)).join('|');
    if (key === this.key) return;
    this.key = key;
    clear(this.root);
    for (const x of now) {
      const style = teamStyle(st.teamIndex(x.team));
      const hero = (id) => {
        const s = teamStyle(st.teamIndex(st.unitTeam[id]));
        return [heroIcon(st.kits[st.unitKit[id]], s, 20), el('b', { style: { color: s.color }, text: heroName(st, id) })];
      };
      this.root.append(el('div', { class: 'feed-line', style: { borderColor: style.color } }, x.victim
        ? [...(x.killer ? hero(x.killer) : [el('span', { class: 'muted', text: x.by })]), el('span', { class: 'feed-verb', text: 'kills' }), ...hero(x.victim)]
        : [el('b', { style: { color: style.color }, text: x.team }), el('span', { text: x.text })]));
    }
  }
}

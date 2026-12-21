// Roster strip: every unit in the public rosters as a chip, with what the current scene
// says about it (live, remembered sighting, never seen, eliminated). Clicking selects it,
// which is the only way to inspect an enemy that has no position on the board yet.
import { el, clear } from '../util.js';
import { teamStyle, hpColor } from '../theme.js';
import { drawBody } from '../board/units.js';

function chipIcon(kit, style, dim) {
  const c = el('canvas', { class: 'chip-icon', width: 40, height: 40 });
  const ctx = c.getContext('2d');
  ctx.scale(2, 2);
  drawBody(ctx, kit.shape, style, 10, 9.5, 6, dim ? 0.45 : 1);
  return c;
}

export class Roster {
  constructor(host, onPick) {
    this.host = host;
    this.onPick = onPick;
    this.sig = '';
    host.classList.add('roster');
  }

  /** selected: unit id or 'ghost:<id>'. */
  render(st, scene, selected) {
    if (!st || !scene) { clear(this.host); this.sig = ''; return; }
    const rows = [];
    for (const team of st.teams) {
      for (const r of st.rosters[team] || []) {
        const live = scene.byId.get(r.id);
        const ghost = live ? null : scene.remembered.find((m) => m.id === r.id);
        let state = 'unknown';
        if (live) state = live.alive ? 'live' : 'dead';
        else if (ghost) state = Array.isArray(ghost.last_seen_pos) ? 'ghost' : 'never';
        rows.push({ team, id: r.id, kit: st.kits[r.kit] || {}, live, state, pick: live ? r.id : 'ghost:' + r.id });
      }
    }
    const sig = JSON.stringify([selected, rows.map((r) => [r.id, r.state, r.live ? r.live.hp : 0])]);
    if (sig === this.sig) return;
    this.sig = sig;
    clear(this.host);
    for (const team of st.teams) {
      const style = teamStyle(st.teamIndex(team));
      const line = el('div', { class: 'roster-row' });
      for (const r of rows.filter((x) => x.team === team)) {
        const frac = r.live ? Math.max(0, Math.min(1, r.live.hp / Math.max(1, r.live.max_hp || 1))) : 0;
        const titles = { live: 'visible', dead: 'eliminated', ghost: 'not visible: remembered sighting', never: 'never seen', unknown: 'no information' };
        line.append(el('button', {
          class: `roster-chip ${r.state}` + (selected === r.id || selected === 'ghost:' + r.id ? ' active' : ''),
          title: `${r.kit.name || ''} ${r.id} (${team}) - ${titles[r.state]}`,
          disabled: r.state === 'unknown',
          onclick: () => this.onPick(r.pick),
        },
        chipIcon(r.kit, style, r.state !== 'live'),
        el('span', { class: 'chip-id', text: r.id }),
        r.state === 'live' ? el('span', { class: 'chip-hp' }, el('i', { style: { width: Math.round(frac * 100) + '%', background: hpColor(frac) } }))
          : el('span', { class: 'chip-state', text: r.state === 'dead' ? 'down' : r.state === 'ghost' ? 'seen' : '?' })));
      }
      this.host.append(line);
    }
  }
}

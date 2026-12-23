// What each hero last wrote: its message to the team and its private notes. Observer-only;
// a hero never sees another hero's notes. Hidden when the record has none (scripted players).
import { el, clear, fmtTime, fmtClock } from '../util.js';
import { teamStyle } from '../theme.js';

export class Thoughts {
  constructor() {
    this.host = el('div', { class: 'thoughts' });
    this.panel = el('div', { class: 'panel thoughts-panel', hidden: true },
      el('div', { class: 'panel-title', text: 'Messages and private notes' }), this.host);
    this.last = null;
  }

  render(st, scene) {
    const all = (st && scene && scene.thoughts) || null;
    if (all === this.last) return;
    this.last = all;
    this.panel.hidden = !all;
    clear(this.host);
    if (!all) return;
    for (const id of Object.keys(st.unitTeam)) {
      const said = all[id];
      if (!said) continue;
      this.host.append(el('div', { class: 'thought' },
        el('b', { style: { color: teamStyle(st.teamIndex(st.unitTeam[id])).color }, text: id }),
        el('span', { class: 'muted', text: ' ' + (st.isMatch ? fmtClock : fmtTime)(said.tick) }),
        said.message ? el('div', { class: 'thought-msg', text: `"${said.message}"` }) : null,
        said.notes ? el('div', { class: 'thought-notes', text: said.notes }) : null));
    }
  }
}

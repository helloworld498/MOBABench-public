// The hero window: who this is, how it is doing now, and what its kit does in plain words.
// Opened by clicking a hero anywhere. The words are the rules' own descriptions with ticks and
// milli-cells turned into seconds and cells; numbers per rank show which rank the hero has.
import { el, clear, fmtTime, fmtClock, fmtRanks, titleCase, rankOf } from '../util.js';
import { teamStyle } from '../theme.js';
import { effectText, abilityState } from './inspector.js';
import { heroRecords, heroIcon, kda, bars } from './heroes.js';

const NUM = '\\d+(?:\\.\\d+)?(?:/\\d+(?:\\.\\d+)?)*';
const each = (v, f) => v.split('/').map((x) => String(Math.round(f(Number(x)) * 100) / 100)).join('/');
export const nice = (id) => titleCase(String(id).replace(/_/g, ' '));

/** A rule text for people: seconds and cells, names instead of ids. */
export function plain(text, kit) {
  let s = String(text)
    .replace(/ \((?:[a-z]+_)+[a-z]+\)/g, '') // names of order errors
    .replace(new RegExp(`(${NUM}) milli-cells per tick`, 'g'), (_, v) => each(v, (x) => x / 100) + ' cells per second')
    .replace(new RegExp(`(${NUM}) move speed \\(milli-cells per tick\\)`, 'g'), (_, v) => each(v, (x) => x / 100) + ' cells per second of speed')
    .replace(new RegExp(`(${NUM}) speed_mc`, 'g'), (_, v) => each(v, (x) => x / 100) + ' cells per second of speed')
    .replace(new RegExp(`(${NUM}) ticks?\\b`, 'g'), (_, v) => each(v, (x) => x / 10) + ' s')
    .replace(/\bof one tick\b/g, 'at the same moment').replace(/\bon one tick\b/g, 'at the same moment')
    .replace(/\b1 cell\(s\)/g, '1 cell').replace(/cell\(s\)/g, 'cells')
    .replace(/\bhp\b/g, 'health').replace(/\bmax health\b/g, 'maximum health')
    .replace(/\bwith attack or\b/g, 'with a basic attack or');
  const ids = [...(kit.abilities || []).filter((a) => !a.basic).map((a) => a.id), kit.passive && kit.passive.id].filter(Boolean);
  for (const id of ids) s = s.replace(new RegExp(`\\b${id}\\b`, 'g'), nice(id));
  return s;
}

/** "80/130/180" with the hero's rank marked. */
function ranked(text, rank) {
  return text.split(/(\d+(?:\.\d+)?(?:\/\d+(?:\.\d+)?)+)/).map((part, i) => (i % 2 === 0 ? part
    : el('span', { class: 'hw-ranks' }, part.split('/').flatMap((v, k) => [k ? '/' : '', el(k + 1 === rank ? 'b' : 'span', { text: v })]))));
}

const WHO = { self: 'on itself', enemy: 'on an enemy', ally: 'on an ally', ground: 'aimed at a place' };
const WORDS = [
  ['Force', /\bForce\b/, 'Item stat. Every point adds the given share to the number, and one damage to each basic attack.'],
  ['Flux', /\bFlux\b/, 'Item stat for abilities. Every point adds the given share to the number.'],
  ['Tempo', /\bTempo\b/, 'Attack speed. 50 Tempo means 50% more basic attacks in the same time.'],
  ['Plating', /\bPlating\b|kinetic/, 'Reduces kinetic damage. 50 Plating lets two thirds through, 100 half.'],
  ['Insulation', /\bInsulation\b|energy damage/, 'Reduces energy damage in the same way.'],
  ['Precision', /\bPrecision\b/, 'Chance in percent that a basic attack is a critical hit.'],
  ['Breach', /\bBreach\b/, 'Subtracted from the Plating of whoever is hit.'],
  ['Disruption', /\bDisruption\b/, 'Subtracted from the Insulation of whoever is hit.'],
  ['Recovery', /\bRecovery\b/, 'Shortens the cooldowns of abilities: 25 Recovery makes them a fifth shorter.'],
  ['Pure damage', /\bpure damage\b/, 'Not reduced by Plating or Insulation.'],
  ['Bonus maximum health', /bonus maximum health/, 'The part of maximum health that comes from items.'],
  ['Stun', /\bstun/, 'Cannot move or act.'],
  ['Root', /\broot/, 'Cannot walk, dash or blink, but can do everything else.'],
  ['Silence', /\bsilence/, 'Only basic attacks.'],
  ['Shield', /\bshield/, 'Takes damage in place of health while it lasts.'],
];

/** Rules without texts, and basic attacks. */
function sentence(e) {
  if (e.type !== 'damage') return effectText(e);
  const plus = [e.force_pct ? ` + ${e.force_pct}% of Force` : '', e.flux_pct ? ` + ${e.flux_pct}% of Flux` : ''].join('');
  return `deals ${e.amount}${plus} ${plus ? (e.damage_type || 'kinetic') + ' ' : ''}damage`;
}

const fact = (k, v, title) => (v === undefined || v === null ? null : el('div', { title: title || null }, el('span', { text: k }), el('b', { text: String(v) })));
const speed = (mc) => (mc / 100).toFixed(1) + ' cells/s';

export class HeroWindow {
  /** source() -> null, or { st, scene, controllers, onFollow } of the visible match */
  constructor(source, host) {
    this.source = source;
    this.frame = host;
    this.head = el('div', { class: 'hw-head' });
    this.live = el('div', { class: 'hw-live' });
    this.kit = el('div', { class: 'hw-kit' });
    this.items = el('div', { class: 'hw-items' });
    this.follow = el('button', { class: 'mini', title: 'Keep the map centred on this hero', onclick: () => { const s = this.source(); if (s && s.onFollow) s.onFollow(this.id); } }, 'Follow on map');
    this.root = el('section', { class: 'hero-window', hidden: true, 'aria-label': 'Hero' },
      el('div', { class: 'hw-bar' }, this.head, this.follow, el('button', { class: 'mini', title: 'Close (Esc)', 'aria-label': 'Close', onclick: () => this.hide() }, '\u00d7')),
      el('div', { class: 'hw-scroll' }, this.live, this.kit, this.items));
  }

  get open() { return !this.root.hidden; }

  /** A selection was made: a hero of a match opens the window, anything else closes it. */
  pick(sel) {
    const id = String(sel || '').replace(/^ghost:/, '');
    const s = this.source();
    if (!s || !s.st.isHero(id)) { this.hide(); return; }
    if (this.id !== id) this.root.querySelector('.hw-scroll').scrollTop = 0;
    this.id = id;
    this.key = null;
    this.root.hidden = false;
    this.frame.classList.add('hero-open');
    this.update();
  }

  hide() { this.root.hidden = true; this.frame.classList.remove('hero-open'); }

  update() {
    if (!this.open) return;
    const s = this.source();
    const r = s && Object.values(heroRecords(s.st, s.scene, s.controllers)).flat().find((x) => x.id === this.id);
    if (!r) { this.hide(); return; }
    this.follow.hidden = !s.onFollow;
    const u = r.unit || { ...(r.seen || {}), ...((r.seen || {}).last_seen_stats || {}) };
    const key = JSON.stringify([r.id, r.kit.id, !!r.unit, r.items, (r.kit.abilities || []).map((a) => rankOf(u, a.id))]);
    if (key !== this.key) { this.key = key; this.drawKit(s.st, r, u); }
    this.drawLive(s.st, r, u, (s.scene.thoughts || {})[r.id]);
    for (const [a, node] of this.states) {
      const now = abilityState(a, u, s.scene.tick, (t) => 'at ' + fmtClock(t));
      node.className = 'hw-state ' + now.cls;
      node.textContent = now.text;
    }
  }

  drawLive(st, r, u, said) {
    const style = teamStyle(st.teamIndex(r.team));
    const chips = [];
    if (!r.unit) chips.push(r.agoTicks === null ? 'not seen yet' : `out of sight; seen ${Math.round(r.agoTicks / 10)} s ago`);
    if (r.alive === false) chips.push(typeof u.respawn_in === 'number' ? `back in ${Math.ceil(u.respawn_in / 10)} s` : 'down');
    for (const k of ['stun', 'root', 'silence']) if (u[k] > 0) chips.push(`${{ stun: 'stunned', root: 'rooted', silence: 'silenced' }[k]} ${fmtTime(u[k])}`);
    if (u.slow > 0) chips.push(`slowed ${u.slow}%`);
    if (u.shield > 0) chips.push(`shield ${u.shield}`);
    if (u.recall_left > 0) chips.push('recalling');
    for (const b of u.buffs || []) chips.push(nice(b.id) + (b.stacks ? ' x' + b.stacks : '') + (b.ticks_left === undefined ? '' : ' ' + fmtTime(b.ticks_left)));
    const at = u.attributes || {};
    clear(this.live).append(
      el('div', { class: 'hw-bars' }, r.unit ? bars(u) : null),
      el('div', { class: 'hw-facts' },
        fact('Level', r.level ?? '-'), fact('K / D / A', kda(r.tally)), fact('Gold', u.gold),
        fact('Health', r.unit ? `${u.hp} / ${u.max_hp}` : undefined), fact('Mana', u.max_mana === undefined ? undefined : `${u.mana} / ${u.max_mana}`),
        fact('Speed', u.speed_mc === undefined ? undefined : speed(u.speed_mc)),
        fact('Attack', u.basic_attack ? u.basic_attack.damage : undefined, 'Damage of one basic attack before Plating'),
        fact('Attacks every', u.basic_attack ? (u.basic_attack.cooldown_ticks / 10).toFixed(2) + ' s' : undefined),
        fact('Plating', u.plating), fact('Insulation', u.insulation),
        Object.entries(at).filter(([, v]) => v).map(([k, v]) => fact(titleCase(k), v))),
      el('div', { class: 'chips' }, chips.map((t) => el('span', { class: 'chip', text: t }))),
      el('div', {}, said && (said.message || said.notes) ? [el('h3', { text: `Last wrote, ${fmtClock(said.tick)}` }),
        said.message ? el('div', { class: 'thought-msg', text: `"${said.message}"` }) : null,
        said.notes ? el('div', { class: 'thought-notes', text: said.notes }) : null] : null));
    this.root.style.borderLeftColor = style.color;
  }

  drawKit(st, r, u) {
    const { kit } = r;
    const style = teamStyle(st.teamIndex(r.team));
    clear(this.head).append(heroIcon(kit, style, 36), el('div', {}, el('b', { text: r.name }),
      el('small', {}, `${r.id} · `, el('span', { style: { color: style.color }, text: r.team }), [kit.role, st.isStrider(r.id) ? 'Strider' : '', r.player].filter(Boolean).map((t) => ' · ' + t).join(''))));
    this.states = [];
    const said = [];
    const words = (text) => { const t = plain(text, kit); said.push(t); return t; };
    const entry = (cap, name, state, facts, text, rank) => el('div', { class: 'hw-ability' },
      el('div', { class: 'hw-title' }, el('span', { class: 'keycap', text: cap }), el('b', { text: name }), state),
      facts.length ? el('div', { class: 'hw-meta' }, facts.flatMap((f, i) => [i ? ' · ' : '', ...ranked(f, rank)])) : null,
      el('p', {}, ranked(text, rank)));
    clear(this.kit).append(el('h3', { text: 'Abilities' }), el('div', { class: 'muted', text: `"You" in these texts is ${r.name}.${(kit.abilities || []).some((a) => a.slot) ? ' Values are per rank; the bright one is the rank it has now.' : ''}` }));
    if (kit.passive && kit.passive.text) this.kit.append(entry('P', nice(kit.passive.id), el('span', { class: 'hw-state', text: 'passive, always on' }), [], words(kit.passive.text), 0));
    let n = 0;
    const list = [...(kit.abilities || [])].sort((a, b) => (a.basic ? 1 : 0) - (b.basic ? 1 : 0));
    for (const a of list) {
      const rank = rankOf(u, a.id);
      const state = el('span', { class: 'hw-state' });
      this.states.push([a, state]);
      const facts = [];
      const secs = (v) => fmtRanks(v, (x) => String(x / 10)).replace(/ \/ /g, '/') + ' s';
      if (WHO[a.target]) facts.push(WHO[a.target]);
      if (a.range) facts.push(a.range === 'global' ? 'anywhere on the map' : `range ${fmtRanks(a.range).replace(/ \/ /g, '/')} cells`);
      if (a.cooldown_ticks) facts.push((a.basic ? 'one every ' : 'cooldown ') + secs(a.cooldown_ticks));
      if (a.mana) facts.push(fmtRanks(a.mana).replace(/ \/ /g, '/') + ' mana');
      if (a.windup_ticks) facts.push(`${a.windup_ticks / 10} s to cast`);
      let text = a.text ? words(a.text) : titleCase(words((a.effects || []).map(sentence).join(', '))) + '.';
      if (a.added_damage) text += ' ' + words(`Each one that hits a unit other than a tower or core also deals ${a.added_damage.flux_pct}% of Flux energy damage.`);
      if (a.next_attack_damage) text += ' ' + words(`The next basic attack within ${a.next_attack_damage.ticks} ticks also deals ${a.next_attack_damage.flux_pct}% of Flux energy damage.`);
      const cap = a.basic ? 'A' : (a.slot || String(++n)).toUpperCase();
      const label = a.basic ? 'Basic attack' : nice(a.id) + (a.slot === 'r' ? ' (ultimate)' : '');
      this.kit.append(entry(cap, label + (rank ? `, rank ${rank}` : ''), state, facts, text, rank));
    }
    clear(this.items).append(el('h3', { text: r.unit ? 'Items' : 'Items when last seen' }));
    if (!r.items.length) this.items.append(el('div', { class: 'muted', text: 'None.' }));
    for (const id of r.items) {
      const it = st.items[id] || { name: id };
      this.items.append(el('div', { class: 'hw-item' }, el('b', { text: it.name }), el('span', { text: words(it.text || '') })));
    }
    const all = said.join(' ');
    const used = WORDS.filter(([, re]) => re.test(all));
    if (used.length) this.items.append(el('h3', { text: 'Words used here' }), el('dl', { class: 'hw-words' }, used.flatMap(([w, , what]) => [el('dt', { text: w }), el('dd', { text: what })])));
  }
}

// Small shared helpers: DOM, formatting, geometry, bitmap decoding.

export function el(tag, attrs, ...children) {
  const node = document.createElement(tag);
  if (attrs) {
    for (const [k, v] of Object.entries(attrs)) {
      if (v === null || v === undefined || v === false) continue;
      if (k === 'class') node.className = v;
      else if (k === 'text') node.textContent = v;
      else if (k === 'style' && typeof v === 'object') Object.assign(node.style, v);
      else if (k.startsWith('on') && typeof v === 'function') node.addEventListener(k.slice(2), v);
      else if (k === 'dataset') Object.assign(node.dataset, v);
      else node.setAttribute(k, v === true ? '' : String(v));
    }
  }
  for (const c of children.flat()) {
    if (c === null || c === undefined || c === false) continue;
    node.append(c.nodeType ? c : document.createTextNode(String(c)));
  }
  return node;
}

export function clear(node) {
  while (node.firstChild) node.removeChild(node.firstChild);
  return node;
}

export const clamp = (v, lo, hi) => Math.max(lo, Math.min(hi, v));
export const lerp = (a, b, t) => a + (b - a) * t;

/** Ticks -> "12.3 s" (10 ticks = 1 simulated second). */
export function fmtTime(tick) {
  if (tick === null || tick === undefined || Number.isNaN(tick)) return '-';
  return (tick / 10).toFixed(1) + ' s';
}

/** Match clock: ticks -> "12:34". */
export function fmtClock(tick) {
  if (tick === null || tick === undefined || Number.isNaN(tick)) return '-';
  const s = Math.max(0, Math.floor(tick / 10));
  return Math.floor(s / 60) + ':' + String(s % 60).padStart(2, '0');
}

/** A point in match time; ticks before 0 (seeded history) read as "x s before start". */
export function fmtWhen(tick) {
  if (tick === null || tick === undefined) return 'an unknown time';
  return tick < 0 ? `${fmtTime(-tick)} before the start` : `at ${fmtTime(tick)}`;
}

/** Contract range test between cell centres; r may be x.5. */
export function inRange(a, b, r) {
  const dx = a[0] - b[0];
  const dy = a[1] - b[1];
  return 4 * (dx * dx + dy * dy) <= (2 * r) * (2 * r);
}

export const samePos = (a, b) => !!a && !!b && a[0] === b[0] && a[1] === b[1];

// Bitmap: cell i = y*w + x, MSB-first inside each hex digit (contract section 7).
const bitmapCache = new Map();
export function decodeBitmap(hex, n) {
  if (typeof hex !== 'string' || !/^[0-9a-fA-F]*$/.test(hex)) return null;
  const k = n + ':' + hex;
  let out = bitmapCache.get(k);
  if (out) return out;
  out = new Uint8Array(n);
  for (let d = 0; d < hex.length; d++) {
    const v = parseInt(hex[d], 16);
    const base = d * 4;
    if (base >= n) break;
    if (v & 8) out[base] = 1;
    if (v & 4 && base + 1 < n) out[base + 1] = 1;
    if (v & 2 && base + 2 < n) out[base + 2] = 1;
    if (v & 1 && base + 3 < n) out[base + 3] = 1;
  }
  if (bitmapCache.size > 600) bitmapCache.clear();
  bitmapCache.set(k, out);
  return out;
}

const cellText = (c) => (Array.isArray(c) ? `(${c[0]},${c[1]})` : String(c));

/** One-line human description of an order object. */
export function orderText(o) {
  if (!o) return 'none (holding)';
  if (Array.isArray(o)) return `the whole action (${o.length} order${o.length === 1 ? '' : 's'})`;
  if (o.raw !== undefined && !o.kind) return orderText(o.raw);
  switch (o.kind) {
    case 'move': return 'move ' + (o.path || []).map(cellText).join(' > ');
    case 'attack': return 'attack ' + o.target;
    case 'attack_once': return 'attack once ' + o.target;
    case 'cast':
      return 'cast ' + o.ability + (o.target === undefined || o.target === null ? '' : ' on ' + cellText(o.target));
    case 'hold': return 'hold';
    case 'level': return 'learn ' + o.ability;
    case 'buy': case 'sell': case 'use': return `${o.kind} ${o.item || '?'}${o.target ? ' on ' + o.target : ''}`;
    case 'recall': return 'recall to base';
    case 'ward': return 'ward at ' + cellText(o.target);
    default: return o.kind ? String(o.kind) : JSON.stringify(o);
  }
}

const REASONS = {
  unknown_unit: 'no such unit',
  unknown_target: 'no such target',
  bad_at: 'tick offsets must be whole numbers inside the window and strictly increasing',
  no_seat: 'no seat in this session',
  bad_syntax: 'malformed order',
  not_enough_mana: 'not enough mana',
  not_learned: 'this ability is not learned yet',
  no_skill_point: 'no skill point left',
  level_too_low: 'the next rank needs a higher level',
  highest_rank: 'already at the highest rank',
  not_your_role: 'only the Strider of the team can buy this',
  already_held: 'this completed item is already held',
  item_not_held: 'the hero does not hold this item',
  item_has_no_use: 'this item cannot be activated',
  target_not_visible: 'target is not visible',
  out_of_range: 'target is out of range',
  on_cooldown: 'ability is on cooldown',
  unreachable: 'destination cannot be reached',
  too_many_orders: 'too many orders in one window',
  target_lost: 'target was lost from sight',
  target_dead: 'target is already down',
  target_invulnerable: 'target is protected (a structure that guards it stands)',
  level_too_low: 'the hero needs a higher level for this ability',
  unknown_item: 'no such item',
  not_in_base: 'items can only be bought in your base',
  not_enough_gold: 'not enough gold',
  no_free_slot: 'no free item slot',
  already_in_base: 'already in base',
  no_ward_charges: 'no ward charges left',
  blocked_cell: 'that cell is blocked',
  no_line_of_sight: 'no line of sight to that cell',
};
export function reasonText(reason) {
  if (!reason) return '';
  return REASONS[reason] ? `${REASONS[reason]} [${reason}]` : String(reason).replace(/_/g, ' ');
}

/** Accept ["a","b"] or [{id,title}] option lists. */
export function optionList(list) {
  return (list || []).map((o) => (typeof o === 'string' ? { id: o, title: o } : { id: o.id, title: o.title || o.name || o.id }));
}

export function debounce(fn, ms) {
  let t = 0;
  return (...args) => {
    clearTimeout(t);
    t = setTimeout(() => fn(...args), ms);
  };
}

/** A kit number that may be a list of one value per rank; without a rank known, the first. */
export const atRank = (v, rank) => (Array.isArray(v) ? v[Math.max(0, Math.min(v.length, rank || 1) - 1)] : v);
/** Rank of a unit's ability: its own team's from `ranks`, an enemy's as last seen in use. */
export const rankOf = (u, id) => (u.ranks ? u.ranks[id] || 0 : ((u.known_cooldowns || {})[id] || {}).rank || 0);
/** "8 / 7 / 6 s" for a number per rank, "8 s" for one. */
export const fmtRanks = (v, f = String) => (Array.isArray(v) ? v.map(f).join(' / ') : f(v));

export const titleCase = (s) => (s ? String(s).charAt(0).toUpperCase() + String(s).slice(1) : '');

/** Hero ids look like w1 / e3; minions wm0001, towers wt_north_1, cores w_core, camps nw1.1. */
export const isHeroId = (id) => typeof id === 'string' && /^[a-z]\d+$/.test(id);

export function isTyping(ev) {
  const t = ev.target;
  if (!t || !t.tagName) return false;
  if (t.tagName === 'TEXTAREA' || t.isContentEditable) return true;
  if (t.tagName === 'INPUT') return !['range', 'checkbox', 'radio', 'button'].includes(t.type);
  return false;
}

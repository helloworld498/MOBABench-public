// Compact event log. Formats the event types in the contract and falls back to a generic
// line for anything it does not recognise.
import { el, clear, fmtTime, orderText, reasonText, isHeroId } from '../util.js';

const cellOrId = (t) => (Array.isArray(t) ? `(${t[0]},${t[1]})` : t);

export function eventLine(ev) {
  switch (ev.type) {
    case 'order_accepted': return { cls: 'order', text: `${ev.unit}: ${orderText(ev.order)}${ev.order && ev.order.at ? ' @+' + ev.order.at : ''}` };
    case 'order_rejected': return { cls: 'bad', text: `${ev.unit}: REJECTED ${orderText(ev.order)} - ${reasonText(ev.reason)}` };
    case 'cast': return { cls: 'cast', text: `${ev.src} casts ${ev.ability}${ev.target !== undefined ? ' on ' + cellOrId(ev.target) : ''}` };
    case 'attack_hit': return { cls: 'hit', text: `${ev.src} hits ${ev.dst} with ${ev.item || (ev.added_by ? ev.added_by + ' bonus' : ev.ability)} for ${ev.amount}${ev.damage_type ? ' ' + ev.damage_type : ''}${ev.critical ? ' (critical)' : ''}${ev.redirected_from ? ' (taken for ' + ev.redirected_from + ')' : ''}${ev.hp !== undefined ? ' (' + ev.hp + ' hp left)' : ''}` };
    case 'stun': return { cls: 'stun', text: `${ev.dst} stunned by ${ev.src} for ${fmtTime(ev.ticks)}` };
    case 'root': case 'silence': return { cls: 'stun', text: `${ev.dst} ${ev.type === 'root' ? 'rooted' : 'silenced'} by ${ev.src} for ${fmtTime(ev.ticks)}` };
    case 'slow': return { cls: 'dim', text: `${ev.dst} slowed${ev.slow_pct ? ' ' + ev.slow_pct + '%' : ''} by ${ev.src}` };
    case 'displaced': return { cls: 'stun', text: `${ev.unit} is moved by ${ev.src}'s ${ev.ability}` };
    case 'parry': return { cls: 'aid', text: `${ev.unit} parries ${ev.src}'s ${ev.ability}` };
    case 'parry_stance': return { cls: 'dim', text: `${ev.unit} is ready to parry` };
    case 'cleanse': return { cls: 'aid', text: `${ev.src} cleanses ${ev.dst}` };
    case 'rank_up': return { cls: 'aid', text: `${ev.unit} learns ${ev.ability} rank ${ev.rank}` };
    case 'interrupt': return { cls: 'stun', text: `${ev.unit}'s ${ev.ability} was interrupted` };
    case 'shield': return { cls: 'aid', text: `${ev.src} shields ${ev.dst} for ${ev.amount}` };
    case 'heal': return { cls: 'aid', text: `${ev.src} heals ${ev.dst} for ${ev.amount}` };
    case 'death': return { cls: 'death', text: `${ev.unit} eliminated${ev.killer ? ' by ' + ev.killer : ''}` };
    case 'sighted': return { cls: 'sight', text: `${ev.unit} sighted by ${ev.team}${ev.by ? ' (' + ev.by + ')' : ''}` };
    case 'lost_sight': return { cls: 'dim', text: `${ev.team} lost sight of ${ev.unit}` };
    case 'reveal': return { cls: 'sight', text: `${ev.unit} revealed to ${ev.team}` };
    case 'objective_progress': {
      const prog = ev.progress && typeof ev.progress === 'object'
        ? Object.entries(ev.progress).map(([t, v]) => `${t} ${v}`).join(', ')
        : `${ev.team || ''} ${ev.progress ?? ''}`;
      return { cls: 'dim', text: `${ev.objective}: ${ev.state ? ev.state + (ev.team ? ' by ' + ev.team : '') + ' - ' : ''}${prog}` };
    }
    case 'objective_owner': return { cls: 'obj', text: ev.owner ? `${ev.objective} now owned by ${ev.owner}` : `${ev.objective} neutralised: no owner` };
    case 'message': return { cls: 'msg', text: `${ev.from}: "${ev.text}"` };
    case 'target_lost': return { cls: 'bad', text: `${ev.unit} lost its target${ev.target ? ' ' + ev.target : ''}` };
    case 'wave': return { cls: 'dim', text: `Minion wave ${ev.wave} spawns` };
    case 'buy': return { cls: 'aid', text: `${ev.unit} buys ${ev.item}${ev.gold !== undefined ? ' (' + ev.gold + ' gold left)' : ''}` };
    case 'sell': return { cls: 'aid', text: `${ev.unit} sells ${ev.item} for ${ev.received}` };
    case 'item_used': return { cls: 'cast', text: ev.target ? `${ev.unit} culls ${ev.target} (${ev.item})` : `${ev.unit} uses ${ev.item} (${fmtTime(ev.ticks)})` };
    case 'camp_cleared': return { cls: 'aid', text: `${ev.team || 'nobody'} clears ${ev.kind} (${ev.camp})` };
    case 'beacon': return { cls: 'sight', text: `Beacon at ${cellOrId(ev.pos)} (${fmtTime(ev.ticks)})` };
    case 'ward_placed': return { cls: 'sight', text: `${ev.unit} places a ward at ${cellOrId(ev.pos)}` };
    case 'recall': return { cls: 'dim', text: `${ev.unit} recalls to base` };
    case 'respawn': return { cls: 'aid', text: `${ev.unit} respawns` };
    case 'level_up': return { cls: 'aid', text: `${ev.unit} reaches level ${ev.level}` };
    case 'structure_destroyed': return { cls: 'obj', text: `${ev.team} ${ev.kind || 'structure'} ${ev.unit} destroyed` };
    case 'structure_restored': return { cls: 'obj', text: `${ev.team} ${ev.kind || 'structure'} ${ev.unit} stands again` };
    case 'objective_spawned': return { cls: 'obj', text: `${ev.convergence_variant ? ev.convergence_variant + ' ' : ''}${ev.objective} spawns${ev.pos ? ' at ' + cellOrId(ev.pos) : ''}` };
    case 'objective_taken': return { cls: 'obj', text: `${ev.team} takes the ${ev.convergence_variant ? ev.convergence_variant + ' ' : ''}${ev.objective}${ev.buff_ticks ? ' (buff ' + fmtTime(ev.buff_ticks) + ')' : ''}` };
    case 'objective_announced': return { cls: 'obj', text: `${ev.convergence_variant} ${ev.objective} will spawn` };
    case 'objective_despawned': return { cls: 'dim', text: `${ev.objective} was not taken and disappears` };
    case 'ascension': return { cls: 'obj', text: `${ev.team} achieves Ascension${ev.effect ? ' ' + ev.effect.replace('_', ' ') : ''} (${(ev.variants || []).join(' + ')})` };
    case 'ability_blocked': return { cls: 'aid', text: `${ev.unit} blocks ${ev.src}'s ${ev.ability}` };
    case 'executed': return { cls: 'hit', text: `${ev.src} executes ${ev.dst}` };
    case 'boss_ability': return { cls: 'dim', text: `${ev.unit} uses ${ev.ability}` };
    case 'bounty': return { cls: 'dim', text: `${ev.unit} +${ev.gold} gold${ev.xp ? ', +' + ev.xp + ' xp' : ''} (${ev.source})` };
    case 'miss': return { cls: 'dim', text: `${ev.src}'s ${ev.ability} missed ${ev.target || ''} (${String(ev.reason || '').replace(/_/g, ' ')})` };
    case 'end': return { cls: 'obj', text: `End: ${ev.winner ? ev.winner + ' wins' : 'draw'} (${String(ev.reason || '').replace(/_/g, ' ')})` };
    default: {
      const { tick, type, ...rest } = ev;
      const extra = Object.keys(rest).length ? ' ' + JSON.stringify(rest) : '';
      return { cls: 'dim', text: String(type) + extra.slice(0, 80) };
    }
  }
}

/**
 * Lane matches produce thousands of minion and tower swings. This keeps what a viewer follows:
 * hero deaths, hero ability use, structures, objectives, economy milestones and messages.
 */
export function matchLogFilter(st) {
  const hero = (id) => (st && st.isHero ? st.isHero(id) : isHeroId(id));
  return (ev) => {
    switch (ev.type) {
      case 'order_accepted': return !!(st && st.yourUnit && ev.unit === st.yourUnit);
      case 'projectile': case 'bounty': case 'miss': case 'lost_sight': return false;
      case 'order_rejected': return !!(st && st.yourUnit && ev.unit === st.yourUnit);
      case 'cast': return hero(ev.src) && ev.ability !== 'attack';
      case 'attack_hit': return hero(ev.src) && hero(ev.dst) && ev.ability !== 'attack';
      case 'death': return hero(ev.unit);
      case 'sighted': case 'reveal': return hero(ev.unit);
      case 'interrupt': return hero(ev.unit) && !(ev.ability === 'attack' && ev.cause === 'order');
      case 'stun': case 'root': case 'silence': case 'slow': case 'cleanse': case 'shield': case 'heal': return ev.amount !== 0 && (hero(ev.dst) || hero(ev.src));
      default: return true;
    }
  };
}

export class EventLog {
  /** opts.onPick(tick): rows become clickable (replay). opts.limit: rows kept. */
  constructor(host, opts = {}) {
    this.host = host;
    this.opts = opts;
    this.filter = null; // optional predicate (lane matches)
    this.fmt = fmtTime;
    this.naming = (text) => text;
    this.rows = [];
    this.cursor = -1;
    this.lastOrder = {};
    this.lastReveal = {};
    host.classList.add('log');
  }

  clear() { clear(this.host); this.rows = []; this.cursor = -1; this.lastOrder = {}; this.lastReveal = {}; }

  /** A unit re-issuing the order it already has is not news: keep the first, drop repeats. */
  fresh(ev, tag) {
    if (this.filter && !this.filter(ev)) return false;
    if (ev.type === 'reveal') {
      // a unit that keeps acting is revealed every tick: log the first of each run only
      const key = (tag || '') + ':' + ev.unit + '>' + ev.team;
      const last = this.lastReveal[key];
      this.lastReveal[key] = ev.tick;
      if (last !== undefined && ev.tick - last <= 10) return false;
    }
    if ((ev.type || ev.event) !== 'order_accepted' || !ev.unit) return true;
    const key = (tag || '') + ':' + ev.unit;
    const text = eventLine(ev).text;
    if (this.lastOrder[key] === text) return false;
    this.lastOrder[key] = text;
    return true;
  }

  row(ev, tag) {
    const line = eventLine(ev);
    const node = el('div', { class: 'log-row ' + line.cls },
      el('span', { class: 'log-t', text: this.fmt(ev.tick).replace(' s', '') }),
      tag ? el('span', { class: 'log-tag tag-' + tag.toLowerCase(), text: tag }) : null,
      el('span', { class: 'log-x', text: this.naming(line.text) }));
    if (this.opts.onPick) node.addEventListener('click', () => this.opts.onPick(ev.tick));
    return node;
  }

  /** Append new events and keep the view pinned to the newest row (PLAY). */
  add(events, tag) {
    for (const ev of events || []) {
      if (!this.fresh(ev, tag)) continue;
      const node = this.row(ev, tag);
      this.host.append(node);
      this.rows.push({ tick: ev.tick, node });
    }
    const limit = this.opts.limit || 300;
    while (this.rows.length > limit) this.rows.shift().node.remove();
    this.host.scrollTop = this.host.scrollHeight;
  }

  /** Replace everything with a full, tick-sorted list (REPLAY). items: [{ev, tag}] */
  setAll(items) { this.clear(); this.append(items); }

  /** Later events of a match that is still being played. */
  append(items) {
    const frag = document.createDocumentFragment();
    for (const it of items) {
      if (!this.fresh(it.ev, it.tag)) continue;
      const node = this.row(it.ev, it.tag);
      node.classList.add('future');
      frag.append(node);
      this.rows.push({ tick: it.ev.tick, node });
    }
    this.host.append(frag);
  }

  /** Dim rows after `tick` and keep the latest past row in view (REPLAY). */
  setTick(tick) {
    let idx = -1;
    let lo = 0;
    let hi = this.rows.length - 1;
    while (lo <= hi) {
      const mid = (lo + hi) >> 1;
      if (this.rows[mid].tick <= tick) { idx = mid; lo = mid + 1; } else hi = mid - 1;
    }
    if (idx === this.cursor) return;
    const from = Math.min(idx, this.cursor) + 1;
    const to = Math.max(idx, this.cursor);
    for (let i = Math.max(0, from); i <= to && i < this.rows.length; i++) this.rows[i].node.classList.toggle('future', i > idx);
    if (this.cursor >= 0 && this.rows[this.cursor]) this.rows[this.cursor].node.classList.remove('now');
    this.cursor = idx;
    if (idx >= 0) {
      const node = this.rows[idx].node;
      node.classList.add('now');
      const top = node.offsetTop;
      if (top < this.host.scrollTop || top + node.offsetHeight > this.host.scrollTop + this.host.clientHeight) {
        this.host.scrollTop = Math.max(0, top - this.host.clientHeight + node.offsetHeight + 24);
      }
    } else this.host.scrollTop = 0;
  }
}

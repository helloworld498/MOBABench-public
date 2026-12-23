// Inspector panel: kit, hp, statuses, cooldowns and (when known) the current order.
// It prints what the selected object carries and nothing else: an enemy taken from an
// observation has no `cd` or `order`, so none is shown.
import { el, clear, fmtTime, fmtWhen, orderText, titleCase, atRank, rankOf, fmtRanks } from '../util.js';
import { teamStyle, hpColor } from '../theme.js';
import { drawBody } from '../board/units.js';

// Item attributes that add to an ability's number (rules with a shop).
const scaling = (e) => (e.force_pct ? ` +${e.force_pct}% Force` : '') + (e.flux_pct ? ` +${e.flux_pct}% Flux` : '');

export function effectText(e) {
  const kind = e.damage_type ? e.damage_type + ' ' : '';
  switch (e.type) {
    case 'damage': return `${e.amount}${scaling(e)} ${kind}damage`;
    case 'stun': return `stun ${fmtTime(e.ticks)}`;
    case 'shield': return `shield ${e.amount}${scaling(e)} for ${fmtTime(e.ticks)}`;
    case 'heal': return `heal ${e.amount}${scaling(e)}`;
    case 'dash': return 'dash';
    case 'cleanse': return 'cleanse';
    case 'parry': return `parry ${fmtTime(e.ticks)}`;
    case 'field': {
      const what = e.damage ? `${e.damage}${scaling(e)} ${kind}damage` : e.slow_pct ? `slow ${e.slow_pct}%` : 'field';
      const delay = e.delay_ticks ? ` after ${fmtTime(e.delay_ticks)}` : '';
      const dur = e.ticks > 1 ? ` for ${fmtTime(e.ticks)}` : '';
      return `area r${e.radius}: ${what}${delay}${dur}`;
    }
    default: return String(e.type || 'effect');
  }
}

function abilityMeta(a) {
  const parts = [];
  if (a.target) parts.push(a.target);
  if (a.slot) parts.unshift(a.slot.toUpperCase());
  if (a.range) parts.push('range ' + fmtRanks(a.range));
  if (a.windup_ticks) parts.push('windup ' + fmtTime(a.windup_ticks));
  if (a.lock_ticks) parts.push('lock ' + fmtTime(a.lock_ticks));
  if (a.cooldown_ticks) parts.push('cd ' + fmtRanks(a.cooldown_ticks, fmtTime));
  if (a.mana) parts.push(a.mana + ' mana');
  if (a.added_damage) parts.push(`+${a.added_damage.flux_pct}% Flux energy damage`);
  if (a.next_attack_damage) parts.push(`next attack within ${fmtTime(a.next_attack_damage.ticks)}: +${a.next_attack_damage.flux_pct}% Flux energy damage`);
  return parts.join(' · ');
}

function icon(kit, style) {
  const c = el('canvas', { class: 'kit-icon', width: 72, height: 72 });
  const ctx = c.getContext('2d');
  ctx.scale(2, 2);
  drawBody(ctx, kit.shape, style, 18, 17, 11);
  return c;
}

export function abilityState(a, u, tick, when = fmtWhen) {
  if (a.slot && u.ranks && !u.ranks[a.id]) return { cls: 'unknown', text: 'not learned', frac: null };
  const cooldown = Math.max(1, atRank(a.cooldown_ticks, rankOf(u, a.id)) || 1);
  if (u.cd && typeof u.cd[a.id] === 'number') {
    const left = u.cd[a.id];
    return left > 0
      ? { cls: 'cooling', text: 'ready in ' + fmtTime(left), frac: 1 - left / cooldown }
      : { cls: 'ready', text: 'ready', frac: 1 };
  }
  const k = u.known_cooldowns && u.known_cooldowns[a.id];
  if (k && k.basis === 'observed') {
    const seen = `cast seen ${when(k.last_seen_cast_tick)}`;
    const left = k.ready_in_ticks;
    if (typeof left === 'number' && left > 0) return { cls: 'cooling', text: `ready in ${fmtTime(left)} (${seen})`, frac: 1 - left / cooldown };
    return { cls: 'ready', text: `ready (${seen})`, frac: 1 };
  }
  if (a.basic) return { cls: 'unknown', text: '', frac: null };
  return { cls: 'unknown', text: 'cooldown not observed', frac: null };
}

function abilityRows(st, u, tick) {
  const abilities = st.abilitiesOf(u);
  if (!abilities.length) return [el('div', { class: 'muted', text: 'Kit details not provided.' })];
  let n = 0;
  return abilities.map((a) => {
    const state = abilityState(a, u, tick);
    const key = a.basic ? 'A' : String(++n);
    return el('div', { class: 'ability ' + state.cls },
      el('div', { class: 'ability-head' },
        el('span', { class: 'keycap', text: key }),
        el('span', { class: 'ability-name', text: titleCase(a.id).replace(/_/g, ' ') + (rankOf(u, a.id) ? ` · rank ${rankOf(u, a.id)}` : '') }),
        el('span', { class: 'ability-state', text: state.text })),
      state.frac === null ? null : el('div', { class: 'meter' }, el('i', { style: { width: Math.round(state.frac * 100) + '%' } })),
      el('div', { class: 'ability-meta', text: abilityMeta(a) }),
      el('div', { class: 'ability-fx', text: a.text || (a.effects || []).map(effectText).join(', ') }));
  });
}

function relation(st, team, id) {
  if (!st.yourTeam) return '';
  if (id && id === st.yourUnit) return 'you';
  return team === st.yourTeam ? 'ally' : 'enemy';
}

export function renderInspector(host, sel, ctx) {
  clear(host);
  const { st, tick } = ctx;
  if (!sel || !st) {
    host.append(el('div', { class: 'muted pad', text: 'Click a unit, a remembered sighting or a structure to inspect it.' }));
    return;
  }
  const scene = ctx.scene || null;
  if (sel.unit && ['tower', 'inhibitor', 'core'].includes(sel.unit.kind)) {
    const s = (scene && scene.structures.find((x) => x.id === sel.unit.id)) || { id: sel.unit.id, type: sel.unit.kind, team: sel.unit.team, pos: sel.unit.pos };
    sel = { structure: s, unit: sel.unit };
  }
  if (sel.structure && st.isMatch) { matchStructure(host, st, sel.structure, sel.unit || (scene && scene.byId.get(sel.structure.id))); return; }
  if (sel.unit && st.isMatch && (sel.unit.kind === 'minion' || sel.unit.kind === 'neutral')) { matchCreep(host, st, sel.unit); return; }
  if (sel.structure) {
    const s = sel.structure;
    const style = teamStyle(st.teamIndex(s.team));
    host.append(
      el('div', { class: 'insp-head' },
        el('div', { class: 'insp-title' }, el('b', { text: titleCase(s.type || 'structure') }), ' ', el('span', { class: 'unit-id', text: s.id || '' })),
        el('div', { class: 'insp-sub' }, el('span', { class: 'team-tag', style: { color: style.color }, text: s.team || 'neutral' }), s.pos ? ` · at (${s.pos[0]},${s.pos[1]})` : '')),
      el('div', { class: 'kv' }, s.sight ? el('div', {}, el('span', { text: 'Sight' }), el('b', { text: s.sight + ' cells, needs line of sight' })) : null),
      el('div', { class: 'muted', text: s.team ? `Shares what it sees with ${s.team}.` : '' }));
    return;
  }
  const ghost = sel.ghost;
  const u = sel.unit || { ...ghost, team: ghost.team || st.unitTeam[ghost.id] };
  const kit = st.kitOf(u) || { name: u.kit || '?', abilities: [] };
  const style = teamStyle(st.teamIndex(u.team));
  const rel = relation(st, u.team, u.id);
  host.append(el('div', { class: 'insp-head with-icon' },
    icon(kit, style),
    el('div', {},
      el('div', { class: 'insp-title' }, el('b', { text: kit.name || u.kit }), ' ', el('span', { class: 'unit-id', text: u.id })),
      el('div', { class: 'insp-sub' },
        el('span', { class: 'team-tag', style: { color: style.color }, text: u.team || '?' }),
        kit.role ? ' · ' + kit.role : '', st.isStrider(u.id) ? ' · Strider' : '', rel ? ' · ' + rel : ''))));

  if (ghost) {
    if (!Array.isArray(ghost.last_seen_pos)) {
      host.append(el('div', { class: 'note stale' }, el('b', { text: 'Never seen this match. ' }), 'Its position and state are unknown; only its kit and any observed casts are known.'));
    } else {
      const age = Math.max(0, tick - (ghost.last_seen_tick ?? tick));
      host.append(el('div', { class: 'note stale' },
        el('b', { text: 'Not visible now. ' }),
        `Last seen ${fmtTime(age)} ago (${fmtWhen(ghost.last_seen_tick)}) on cell (${ghost.last_seen_pos[0]},${ghost.last_seen_pos[1]})`,
        ghost.last_seen_hp !== undefined && ghost.last_seen_hp !== null ? ` with ${ghost.last_seen_hp} hp.` : '.',
        ' Its position and state since then are unknown.'));
    }
  } else {
    const max = Math.max(1, u.max_hp || 1);
    const frac = Math.max(0, Math.min(1, u.hp / max));
    host.append(el('div', { class: 'hp-row' },
      el('div', { class: 'meter big' }, el('i', { style: { width: Math.round(frac * 100) + '%', background: hpColor(frac) } })),
      el('span', { class: 'num', text: `${u.hp} / ${max}` }),
      u.shield > 0 ? el('span', { class: 'chip shield', text: '+' + u.shield + ' shield' }) : null));
    const chips = [];
    if (!u.alive) chips.push(el('span', { class: 'chip bad', text: 'eliminated' }));
    if (u.stun > 0) chips.push(el('span', { class: 'chip stun', text: 'stunned ' + fmtTime(u.stun) }));
    if (u.root > 0) chips.push(el('span', { class: 'chip stun', text: 'rooted ' + fmtTime(u.root) }));
    if (u.silence > 0) chips.push(el('span', { class: 'chip stun', text: 'silenced ' + fmtTime(u.silence) }));
    for (const m of u.marks || []) chips.push(el('span', { class: 'chip bad', text: `${m.ability} of ${m.by} ${fmtTime(m.ticks_left)}` }));
    if (u.slow > 0) chips.push(el('span', { class: 'chip slow', text: `slowed ${u.slow}%` }));
    if (u.action) {
      const tgt = u.action.target === undefined || u.action.target === null ? '' : ' on ' + (Array.isArray(u.action.target) ? `(${u.action.target})` : u.action.target);
      chips.push(el('span', { class: 'chip', text: `${u.action.ability}${tgt}${u.action.windup_left > 0 ? ', lands in ' + fmtTime(u.action.windup_left) : u.action.channel_left > 0 ? ', channels ' + fmtTime(u.action.channel_left) : ''}` }));
    }
    if (Array.isArray(u.seen_by) && u.seen_by.length) chips.push(el('span', { class: 'chip', text: 'seen by ' + u.seen_by.join(', ') }));
    if (chips.length) host.append(el('div', { class: 'chips' }, chips));
    if (u.order !== undefined) {
      host.append(el('div', { class: 'kv' }, el('div', {}, el('span', { text: 'Order' }), el('b', { text: orderText(u.order) }))));
    } else if (rel === 'enemy') {
      host.append(el('div', { class: 'muted', text: 'Orders and unobserved cooldowns of enemies are not known.' }));
    }
  }
  if (st.isMatch && !ghost && u.kind === 'hero') heroMatchRows(host, st, u);
  if (ghost && ghost.last_seen_stats) {
    host.append(el('div', { class: 'section-label', text: 'When last seen' }));
    heroMatchRows(host, st, { ...ghost.last_seen_stats, level: ghost.last_seen_level, items: ghost.last_seen_items || [] });
  }
  host.append(el('div', { class: 'section-label', text: 'Kit' }));
  host.append(el('div', { class: 'kv row3' },
    el('div', {}, el('span', { text: 'HP' }), el('b', { text: kit.hp ?? '-' })),
    el('div', {}, el('span', { text: 'Speed' }), el('b', { text: kit.speed_mc ? (kit.speed_mc / 100).toFixed(1) + ' c/s' : '-' })),
    el('div', {}, el('span', { text: 'Sight' }), el('b', { text: kit.sight ?? '-' }))));
  if (kit.passive && kit.passive.text) {
    host.append(el('div', { class: 'ability' }, el('div', { class: 'ability-head' }, el('span', { class: 'keycap', text: 'P' }),
      el('span', { class: 'ability-name', text: titleCase(kit.passive.id).replace(/_/g, ' ') })), el('div', { class: 'ability-fx', text: kit.passive.text })));
  }
  host.append(...abilityRows(st, u, tick));
}

// ---- lane-match additions ----
const row = (k, v) => el('div', {}, el('span', { text: k }), el('b', { text: v }));

function hpLine(u) {
  const max = Math.max(1, u.max_hp || u.hp || 1);
  const frac = Math.max(0, Math.min(1, (u.hp || 0) / max));
  return el('div', { class: 'hp-row' },
    el('div', { class: 'meter big' }, el('i', { style: { width: Math.round(frac * 100) + '%', background: hpColor(frac) } })),
    el('span', { class: 'num', text: `${u.hp} / ${max}` }));
}

function heroMatchRows(host, st, u) {
  const items = (u.items || []).map((id) => (st.items[id] ? st.items[id].name : id));
  const slots = (st.match && st.match.max_item_slots) || items.length;
  const chips = [];
  if (typeof u.respawn_in === 'number' && u.respawn_in > 0) chips.push(el('span', { class: 'chip bad', text: 'respawns in ' + fmtTime(u.respawn_in) }));
  if (typeof u.recall_left === 'number' && u.recall_left > 0) chips.push(el('span', { class: 'chip', text: 'recalling, ' + fmtTime(u.recall_left) + ' left' }));
  if (u.in_base) chips.push(el('span', { class: 'chip', text: 'in base' }));
  if (chips.length) host.append(el('div', { class: 'chips' }, chips));
  host.append(el('div', { class: 'kv' },
    row('Level', u.level === undefined ? '-' : `${u.level}` + (u.xp !== undefined ? `  (${u.xp} / ${u.xp_next ?? 'max'} xp)` : '')),
    u.skill_points ? row('Skill points', String(u.skill_points)) : null,
    u.gold !== undefined ? row('Gold', String(u.gold)) : null,
    row('Items', items.length ? `${items.join(', ')} (${items.length}/${slots})` : `none (0/${slots})`),
    u.wards !== undefined ? row('Wards', String(u.wards)) : null,
    u.damage_pct !== undefined ? row('Damage', u.damage_pct + '%') : null,
    u.max_mana !== undefined ? row('Mana', `${u.mana} / ${u.max_mana}`) : null,
    u.plating !== undefined ? row('Resists', `${u.plating} plating, ${u.insulation} insulation`) : null,
    u.attributes ? row('Stats', Object.entries(u.attributes).filter(([, v]) => v).map(([k, v]) => `${v} ${k}`).join(', ') || 'none from items') : null,
    u.basic_attack ? row('Attack', `${u.basic_attack.damage} every ${(u.basic_attack.cooldown_ticks / 10).toFixed(2)} s`) : null,
    u.speed_mc !== undefined ? row('Speed', (u.speed_mc / 100).toFixed(2) + ' c/s') : null,
    u.damage_dealt_pct ? row('Damage dealt', `${u.damage_dealt_pct.units}% (structures ${u.damage_dealt_pct.structures}%)`) : null,
    u.buffs && u.buffs.length ? row('Buffs', u.buffs.map((b) => b.id.replace(/_/g, ' ') + (b.stacks ? ' x' + b.stacks : '') + (b.ticks_left === undefined ? '' : ` ${(b.ticks_left / 10).toFixed(1)} s`)).join(', ')) : null));
}

function matchStructure(host, st, s, u) {
  const style = teamStyle(st.teamIndex(s.team));
  const type = s.type || (u && u.kind) || 'structure';
  host.append(el('div', { class: 'insp-head' },
    el('div', { class: 'insp-title' }, el('b', { text: titleCase(s.tier ? s.tier + ' ' + type : type) }), ' ', el('span', { class: 'unit-id', text: s.id })),
    el('div', { class: 'insp-sub' }, el('span', { class: 'team-tag', style: { color: style.color }, text: s.team || 'neutral' }),
      s.lane ? ` · ${s.lane} lane` : '', s.pos ? ` · at (${s.pos[0]},${s.pos[1]})` : '')));
  const dead = s.alive === false || (u && u.alive === false);
  if (dead) {
    const back = typeof s.respawn_in === 'number' ? ' · returns in ' + fmtTime(s.respawn_in) : '';
    host.append(el('div', { class: 'chips' }, el('span', { class: 'chip bad', text: 'destroyed' + back })));
    return;
  }
  if (u && typeof u.hp === 'number') host.append(hpLine(u));
  else host.append(el('div', { class: 'muted', text: 'Health not visible from this view.' }));
  const guards = (st.match && st.match.guards && st.match.guards[s.id]) || [];
  const chips = [];
  if (s.vulnerable === false) chips.push(el('span', { class: 'chip shield', text: 'protected: cannot be damaged' }));
  else if (s.vulnerable === true) chips.push(el('span', { class: 'chip', text: 'vulnerable' }));
  if (u && u.target) chips.push(el('span', { class: 'chip bad', text: 'shooting ' + u.target }));
  if (chips.length) host.append(el('div', { class: 'chips' }, chips));
  if (guards.length) {
    host.append(el('div', { class: 'muted', text: 'Protected until any one of these groups is destroyed: ' + guards.map((g) => g.join(' + ')).join(' or ') + '.' }));
  }
  const kit = st.kits[s.kit || (u && u.kit)] || {};
  const basic = (kit.abilities || []).find((a) => a.basic);
  host.append(el('div', { class: 'kv' },
    kit.hp ? row('Max hp', String(kit.hp)) : null,
    typeof s.plating === 'number' ? row('Plating / Insulation', `${s.plating} / ${s.insulation}`) : null,
    s.sight ? row('Sight', s.sight + ' cells') : null,
    basic ? row('Attack', `${(basic.effects || []).map(effectText).join(', ')} · range ${basic.range} · every ${fmtTime(basic.cooldown_ticks)}`) : null,
    u && u.damage !== undefined ? row('Base damage now', String(u.damage)) : null,
    u && u.next_hit ? row('Next hit on ' + (u.next_hit.unit || 'a hero'), `${u.next_hit.damage_pct}%` + (u.next_hit.ticks_left ? ` · count ends in ${(u.next_hit.ticks_left / 10).toFixed(1)} s` : '')) : null,
    u && typeof u.ready_in === 'number' ? row('Next attack', u.windup_left ? `launches in ${(u.windup_left / 10).toFixed(1)} s` : u.ready_in ? `ready in ${(u.ready_in / 10).toFixed(1)} s` : 'ready') : null));
}

function matchCreep(host, st, u) {
  const kit = st.kits[u.kit] || {};
  const style = teamStyle(st.teamIndex(u.team));
  host.append(el('div', { class: 'insp-head' },
    el('div', { class: 'insp-title' }, el('b', { text: kit.name || u.kit }), ' ', el('span', { class: 'unit-id', text: u.id })),
    el('div', { class: 'insp-sub' }, el('span', { class: 'team-tag', style: { color: style.color }, text: u.team || 'neutral' }), ' · ' + (u.kind || ''))));
  if (u.alive === false) host.append(el('div', { class: 'chips' }, el('span', { class: 'chip bad', text: 'down' })));
  else host.append(hpLine(u));
  if (u.target) host.append(el('div', { class: 'chips' }, el('span', { class: 'chip', text: 'attacking ' + u.target })));
  const basic = (kit.abilities || []).find((a) => a.basic);
  host.append(el('div', { class: 'kv' },
    kit.speed_mc ? row('Speed', (kit.speed_mc / 100).toFixed(1) + ' c/s') : null,
    u.gold !== undefined ? row('Worth', u.gold + ' gold') : null,
    u.damage_pct !== undefined ? row('Damage', u.damage_pct + '%') : null,
    basic ? row('Attack', `${(basic.effects || []).map(effectText).join(', ')} · range ${basic.range}`) : null,
    typeof u.ready_in === 'number' ? row('Next attack', u.windup_left ? `lands or launches in ${(u.windup_left / 10).toFixed(1)} s` : u.ready_in ? `ready in ${(u.ready_in / 10).toFixed(1)} s` : 'ready') : null));
}

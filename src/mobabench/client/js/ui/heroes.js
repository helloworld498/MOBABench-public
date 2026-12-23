// What the current scene says about every hero, in one record per hero: the scoreboard and the
// team cards print these. An enemy out of sight has only what was last seen of it.
import { el } from '../util.js';
import { hpColor } from '../theme.js';
import { drawBody } from '../board/units.js';

/** "Quill w2": the kit alone can be in both teams. */
export function heroName(st, id) {
  const kit = st && st.kits[st.unitKit[id]];
  return kit ? `${kit.name || kit.id} ${id}` : String(id);
}

/** Ids of heroes in a sentence -> their names. */
export const withNames = (st, text) => String(text).replace(/\b[a-z]\d+\b/g, (id) => (st.unitTeam[id] ? heroName(st, id) : id));

export const playerName = (v) => String(v || '').replace(/^(bot|script|baseline|model):/, '');

/** Hero icon; `px` is its size on the page. */
export function heroIcon(kit, style, px, dim) {
  const c = el('canvas', { class: 'hero-icon', width: px * 2, height: px * 2, style: { width: px + 'px', height: px + 'px' } });
  const ctx = c.getContext('2d');
  ctx.scale(2, 2);
  drawBody(ctx, (kit || {}).shape, style, px / 2, px * 0.48, px * 0.3, dim ? 0.4 : 1);
  return c;
}

export function heroRecords(st, scene, controllers) {
  const out = {};
  const tally = scene.heroes || {};
  const by = controllers || {};
  for (const team of st.teams) {
    out[team] = (st.rosters[team] || []).map((r) => {
      const unit = scene.byId.get(r.id) || null;
      const seen = unit ? null : scene.remembered.find((m) => m.id === r.id) || null;
      const t = tally[r.id] || {};
      const kit = st.kits[r.kit] || {};
      const last = (kit.abilities || []).find((a) => a.slot === 'r');
      return {
        id: r.id, team, kit, unit, seen, tally: t,
        pick: unit ? r.id : 'ghost:' + r.id,
        name: kit.name || r.kit,
        player: r.id === st.yourUnit ? 'you' : playerName(by[r.id] || by[team]),
        alive: unit ? unit.alive !== false : null,
        level: unit ? unit.level : seen ? seen.last_seen_level : null,
        items: (unit ? unit.items : seen && seen.last_seen_items) || [],
        // the ultimate: null = not known, otherwise ticks until it is ready, or 'no' when not learned
        ultimate: !last || !unit || !unit.cd ? null : unit.ranks && !unit.ranks[last.id] ? 'no' : unit.cd[last.id] || 0,
        agoTicks: seen && typeof seen.last_seen_tick === 'number' ? Math.max(0, scene.tick - seen.last_seen_tick) : null,
      };
    });
  }
  return out;
}

export const kda = (t) => (t.kills === undefined ? '-' : `${t.kills} / ${t.deaths} / ${t.assists === undefined ? '-' : t.assists}`);

export function bars(u) {
  const part = (v, max, cls, color) => el('div', { class: 'meter ' + cls, title: `${v} / ${max}` },
    el('i', { style: { width: Math.round(Math.max(0, Math.min(1, v / Math.max(1, max))) * 100) + '%', ...(color ? { background: color } : {}) } }));
  return [part(u.hp, u.max_hp, 'hero-hp', hpColor(u.hp / Math.max(1, u.max_hp))),
    u.max_mana !== undefined ? part(u.mana, u.max_mana, 'hero-mana') : null];
}

export function itemChips(st, ids, slots) {
  const chips = (ids || []).map((id) => {
    const it = st.items[id] || { name: id };
    return el('span', { class: 'item-chip' + (it.recipe || !st.hasRecipes ? ' done' : ''), title: `${it.name}${it.cost ? ` (${it.cost} gold)` : ''}${it.text ? ': ' + it.text : ''}`, text: it.name });
  });
  while (chips.length < slots) chips.push(el('span', { class: 'item-chip none', text: '\u00a0' }));
  return el('div', { class: 'item-chips' }, chips);
}

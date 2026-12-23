// Pure helpers for the replay modes: loading/normalising a replay, markers, the mapping of a
// pair's `changed` facts onto board objects, and the merged event list.
import { normalizeStatic, sceneFromFrame } from '../scene.js';
import { leadPoint } from '../ui/lead.js';
import { feedItems } from '../ui/killfeed.js';

const MARKERS = [
  ['first_sighting', 'Sighting', 'First sighting'],
  ['first_cast', 'Cast', 'First cast'],
  ['first_death', 'Elim', 'First elimination'],
  ['capture', 'Capture', 'Objective capture'],
];
const MATCH_MARKERS = [
  ['first_death', 'Hero kill', 'First hero elimination'],
  ['first_tower', 'Tower', 'First tower destroyed'],
  ['warden', 'Warden', 'First warden taken'],
  ['core', 'Core', 'A core destroyed'],
];

export function buildSlot(tag, id, data, fallbackKits) {
  const st = normalizeStatic(data.static || {}, fallbackKits);
  const scenes = (data.frames || []).map((f) => sceneFromFrame(f, st));
  const header = data.header || {};
  return watchMore({
    complete: data.complete, points: [], feed: [],
    tag, id, data, st, scenes, header,
    isMatch: header.mode === 'match' || st.isMatch,
    frameTicks: header.frame_interval_ticks || 1,
    interval: header.decision_interval_ticks || st.interval || 10,
    label: header.public_id || header.scenario_id || header.scenario || id,
    seats: Array.isArray(header.seats) ? header.seats : [],
    result: data.result || null,
    status: data.status || null, // live matches only
    explanation: (data.explanation || []).map(explanationLine),
  }, scenes);
}

/** Lane matches: what the gold graph and the kill feed need from new scenes. */
export function watchMore(slot, scenes) {
  if (!slot.isMatch) return slot;
  for (const sc of scenes) { const p = leadPoint(sc, slot.st.teams); if (p) slot.points.push(p); }
  slot.feed.push(...feedItems(scenes, slot.st));
  return slot;
}

/** Lines are strings such as "12.3s  e2 is eliminated." (leading time optional) or {tick, text}. */
export function explanationLine(e) {
  if (e && typeof e === 'object') return { tick: e.tick ?? null, text: e.text || '' };
  const m = /^\s*(\d+(?:\.\d+)?)\s*s\s+(.*)$/.exec(String(e));
  return m ? { tick: Math.round(parseFloat(m[1]) * 10), text: m[2] } : { tick: null, text: String(e) };
}

export function valueText(v) {
  if (v === undefined || v === null) return 'none';
  return typeof v === 'object' ? JSON.stringify(v) : String(v);
}

const tickOrNull = (v) => (typeof v === 'number' ? v : v && typeof v.tick === 'number' ? v.tick : null);

export function markersFor(slots, divergenceTick) {
  const out = [];
  if (slots.length === 2) out.push({ id: 'diverge', label: 'Diverge', title: 'First tick at which the two timelines differ', tick: divergenceTick, cls: 'mk-div' });
  for (const [key, label, title] of slots[0] && slots[0].isMatch ? MATCH_MARKERS : MARKERS) {
    const ticks = slots.map((s) => tickOrNull((s.data.markers || {})[key]));
    if (slots.length === 2 && ticks[0] !== ticks[1]) {
      slots.forEach((s, i) => out.push({ id: key + s.tag, label: `${label} ${s.tag}`, title: `${title} in ${s.tag}`, tick: ticks[i], cls: 'mk-' + s.tag.toLowerCase() }));
    } else {
      out.push({ id: key, label: slots.length === 2 ? `${label} A+B` : label, title, tick: ticks[0], cls: 'mk-' + key });
    }
  }
  return out;
}

/** Map `changed` entries to things on each board: present -> highlight, missing -> "absent here". */
export function changedOverlays(changed, slots) {
  const res = slots.map(() => ({ highlights: [], absent: [] }));
  const lookup = (slot, id) => {
    const s0 = slot.scenes[0];
    if (!s0) return null;
    const u = s0.byId.get(id);
    if (u) return { kind: 'unit', pos: u.pos };
    const s = s0.structures.find((x) => x.id === id);
    if (s) return { kind: 'structure', pos: s.pos };
    return null;
  };
  for (const c of changed || []) {
    const explicit = c.unit || c.structure || c.target || c.id;
    const tokens = explicit ? [explicit] : String(c.label || '').split(/[^A-Za-z0-9_-]+/).filter(Boolean);
    for (const token of tokens) {
      const found = slots.map((s) => lookup(s, token));
      if (!found.some(Boolean)) continue;
      slots.forEach((s, i) => {
        const value = i === 0 ? c.a : c.b;
        const short = value === undefined || value === null ? '' : ': ' + valueText(value).slice(0, 26);
        if (found[i]) res[i].highlights.push({ [found[i].kind]: token, label: 'CHANGED' + short });
        else {
          const other = found.find(Boolean);
          res[i].absent.push({ cell: other.pos, label: `${token}: absent here` });
        }
      });
      break;
    }
    // `cells`: where the changed thing stands in A and in B (e.g. a moved watchtower)
    if (Array.isArray(c.cells) && c.cells.length === slots.length && slots.length === 2) {
      const tags = slots.map((s) => s.tag || '?');
      // trust where the named thing actually stands in each world; fall back to the listed cells
      const id = c.unit || c.structure || c.id;
      const real = slots.map((s) => (id ? lookup(s, id) : null));
      const cells = real.every((r) => r && Array.isArray(r.pos)) ? real.map((r) => r.pos) : c.cells;
      slots.forEach((s, i) => {
        const here = cells[i];
        const there = cells[1 - i];
        if (Array.isArray(here) && !res[i].highlights.some((h) => h.unit || h.structure)) res[i].highlights.push({ cell: here, label: 'CHANGED' });
        if (Array.isArray(there) && !(here && here[0] === there[0] && here[1] === there[1])) res[i].absent.push({ cell: there, label: `${tags[1 - i]} has it here` });
      });
    }
  }
  return res;
}

export function mergedEvents(slots) {
  const items = [];
  slots.forEach((s, order) => {
    for (const sc of s.scenes) for (const ev of sc.events) items.push({ ev, tag: slots.length === 2 ? s.tag : null, order });
  });
  items.sort((p, q) => (p.ev.tick - q.ev.tick) || (p.order - q.order));
  return items;
}

export function resultText(result, status) {
  if (!result) return { live: 'being played', stalled: 'no news from the match' }[status] || 'no result';
  const reason = String(result.reason || '').replace(/_/g, ' ');
  return `${result.winner ? result.winner + ' wins' : 'draw'}${reason ? ' - ' + reason : ''}`;
}

/** Another view of a long match: fetch on until `tick` is there. */
export async function loadUntil(api, id, view, data, tick) {
  while (data.complete === false && data.frames.length && data.frames[data.frames.length - 1].tick < tick) {
    const more = await api.replay(id, view, data.frames.length).catch(() => ({ frames: [] }));
    if (!more.frames.length) return;
    data.frames.push(...more.frames);
    Object.assign(data, { complete: more.complete, markers: more.markers, explanation: more.explanation });
  }
}

/** "west: pusher · east: skirmisher" from per-hero controller labels such as "bot:pusher". */
export function laneControllers(ctl) {
  const teams = {};
  for (const [id, v] of Object.entries(ctl).sort((a, b) => (a[0] < b[0] ? 1 : -1))) { // west first
    const team = id[0] === 'w' ? 'west' : id[0] === 'e' ? 'east' : id;
    const name = String(v || '').replace(/^bot:/, '');
    (teams[team] = teams[team] || new Set()).add(name);
  }
  return Object.entries(teams).map(([t, set]) => `${t}: ${[...set].join('/')}`).join(' · ');
}

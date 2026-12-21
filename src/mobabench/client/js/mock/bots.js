// MOCK only: tiny scripted policies so the offline demo has something to play against.
// They read the same observation a player gets. The real policies live in mobabench.eval.
import { inRange, same } from './sim.js';

const d2 = (a, b) => (a[0] - b[0]) ** 2 + (a[1] - b[1]) ** 2;

function nearest(obs, from, maxDist) {
  let best = null;
  for (const e of obs.enemies_visible) {
    if (!e.alive) continue;
    if (maxDist && d2(e.pos, from) > maxDist * maxDist) continue;
    if (!best || d2(e.pos, obs.you.pos) < d2(best.pos, obs.you.pos)) best = e;
  }
  return best;
}

function fight(obs, kits, e) {
  const me = obs.you;
  const orders = [];
  let at = 0;
  for (const a of kits[me.kit].abilities) {
    if (a.basic || !obs.available[a.id] || orders.length >= 2) continue;
    if (a.target === 'enemy' && inRange(me.pos, e.pos, a.range)) orders.push({ at: at++, kind: 'cast', ability: a.id, target: e.id });
    else if (a.target === 'ground' && a.effects.some((x) => x.type === 'field') && inRange(me.pos, e.pos, a.range)) {
      orders.push({ at: at++, kind: 'cast', ability: a.id, target: [...e.pos] });
    } else if (a.target === 'self' && inRange(me.pos, e.pos, 2)) orders.push({ at: at++, kind: 'cast', ability: a.id });
    else if (a.target === 'ally') {
      const hurt = [me, ...obs.allies].filter((x) => x.alive && x.hp < x.max_hp * 0.7 && inRange(me.pos, x.pos, a.range)).sort((x, y) => x.hp - y.hp)[0];
      if (hurt) orders.push({ at: at++, kind: 'cast', ability: a.id, target: hurt.id });
    }
  }
  const cur = me.order;
  if (orders.length || !cur || cur.kind !== 'attack' || cur.target !== e.id) orders.push({ at, kind: 'attack', target: e.id });
  return { orders };
}

function moveTo(obs, cell) {
  const cur = obs.you.order;
  if (same(obs.you.pos, cell)) return { orders: [] };
  if (cur && cur.kind === 'move' && same(cur.path[cur.path.length - 1], cell)) return { orders: [] };
  return { orders: [{ at: 0, kind: 'move', path: [[...cell]] }] };
}

function rush(obs, kits) {
  const e = nearest(obs, obs.you.pos, 0);
  if (e) return fight(obs, kits, e);
  const obj = obs.objectives[0];
  if (!obj) return { orders: [] };
  if (obj.cells.some((c) => same(c, obs.you.pos))) return { orders: [] };
  const n = parseInt(obs.you.id.replace(/\D/g, ''), 10) || 0;
  return moveTo(obs, obj.cells[(n * 4) % obj.cells.length]);
}

export const POLICIES = {
  hold: () => (obs) => ({ orders: obs.you.order ? [{ at: 0, kind: 'hold' }] : [] }),
  defend: (kits) => {
    let anchor = null;
    return (obs) => {
      anchor = anchor || [...obs.you.pos];
      const e = nearest(obs, anchor, 9);
      return e ? fight(obs, kits, e) : moveTo(obs, anchor);
    };
  },
  rush: (kits) => (obs) => rush(obs, kits),
  // Follows a tick-keyed script, then engages what it can see.
  flank: (kits, script) => (obs) => {
    if (script && script[obs.tick]) return JSON.parse(JSON.stringify(script[obs.tick]));
    const e = nearest(obs, obs.you.pos, 6);
    if (e && obs.tick > 0) return fight(obs, kits, e);
    return obs.you.order ? { orders: [] } : rush(obs, kits);
  },
};

export const OPPONENTS = ['defend', 'rush', 'hold'];
export const ALLIES = ['rush', 'defend', 'hold'];

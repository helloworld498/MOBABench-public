// Gold lead over match time: above the middle line the first team is ahead, below it the second.
import { el, clear, fmtClock } from '../util.js';

const NS = 'http://www.w3.org/2000/svg';
const COLORS = ['#c9822a', '#2f95cc']; // the team hues, one step darker for areas
let serial = 0;

/** One point per scene that knows both teams' earnings (a spectator's do). */
export function leadPoint(scene, teams) {
  const s = scene.match && scene.match.stats;
  if (!s || !s[teams[0]] || !s[teams[1]]) return null;
  return { tick: scene.tick, lead: s[teams[0]].gold_earned - s[teams[1]].gold_earned, gold: teams.map((t) => s[t].gold_earned), kills: teams.map((t) => s[t].kills) };
}

function svg(tag, attrs, ...children) {
  const n = document.createElementNS(NS, tag);
  for (const [k, v] of Object.entries(attrs)) n.setAttribute(k, v);
  n.append(...children);
  return n;
}

const round = (v) => { const p = 10 ** Math.floor(Math.log10(Math.max(1, v))); return Math.ceil(v / p) * p; };
const short = (v) => (v >= 10000 ? (v / 1000).toFixed(v % 1000 ? 1 : 0) + 'K' : v.toLocaleString('en-US'));

export class LeadChart {
  /** onSeek(tick) */
  constructor(onSeek, height) {
    this.height = height;
    this.id = 'lead' + (++serial);
    this.plot = el('div', { class: 'lead-plot', style: { height: height + 'px' } });
    this.tip = el('div', { class: 'lead-tip', hidden: true });
    this.root = el('div', { class: 'lead', hidden: true }, this.plot, this.tip);
    this.points = [];
    this.plot.addEventListener('pointermove', (ev) => this.hover(ev));
    this.plot.addEventListener('pointerleave', () => { this.tip.hidden = true; if (this.cross) this.cross.setAttribute('visibility', 'hidden'); });
    this.plot.addEventListener('click', (ev) => { const p = this.at(ev); if (p) onSeek(p.tick); });
    new ResizeObserver(() => { if (this.plot.clientWidth !== this.w) this.draw(); }).observe(this.plot);
  }

  /** points in tick order; endTick is where the time axis ends. */
  set(points, teams, endTick) {
    this.root.hidden = points.length < 2;
    if (this.root.hidden) return;
    const key = points.length + ':' + points[points.length - 1].tick + ':' + endTick;
    if (key === this.key && points === this.points) return;
    Object.assign(this, { key, points, teams, end: Math.max(endTick || 0, points[points.length - 1].tick) });
    this.draw();
  }

  x(tick) { return (tick / Math.max(1, this.end)) * this.w; }

  draw() {
    this.w = this.plot.clientWidth;
    if (!this.w || this.points.length < 2) return;
    const h = this.height;
    const top = round(Math.max(200, ...this.points.map((p) => Math.abs(p.lead))));
    const mid = h / 2;
    const y = (v) => mid - (v / top) * (mid - 3);
    const every = Math.max(1, Math.floor(this.points.length / this.w));
    const pts = this.points.filter((_, i) => i % every === 0 || i === this.points.length - 1);
    const line = pts.map((p) => `${this.x(p.tick).toFixed(1)},${y(p.lead).toFixed(1)}`).join('L');
    const area = `M${this.x(pts[0].tick).toFixed(1)},${mid}L${line}L${this.x(pts[pts.length - 1].tick).toFixed(1)},${mid}Z`;
    const clips = [0, 1].map((i) => svg('clipPath', { id: this.id + i }, svg('rect', { x: 0, y: i ? mid : 0, width: this.w, height: mid })));
    this.cross = svg('line', { y1: 0, y2: h, stroke: '#8a95a3', 'stroke-width': 1, visibility: 'hidden' });
    this.now = svg('line', { y1: 0, y2: h, stroke: '#dfe5ec', 'stroke-width': 1.5 });
    clear(this.plot).append(svg('svg', { width: this.w, height: h, role: 'img', 'aria-label': `Gold lead over time, up to ${top} gold` },
      ...clips,
      ...[0, 1].flatMap((i) => [
        svg('path', { d: area, fill: COLORS[i], 'fill-opacity': 0.22, 'clip-path': `url(#${this.id + i})` }),
        svg('path', { d: 'M' + line, fill: 'none', stroke: COLORS[i], 'stroke-width': 2, 'stroke-linejoin': 'round', 'clip-path': `url(#${this.id + i})` })]),
      svg('line', { x1: 0, x2: this.w, y1: mid, y2: mid, stroke: '#343d49', 'stroke-width': 1 }),
      this.now, this.cross),
    el('span', { class: 'lead-label up', text: `${this.teams[0]} +${short(top)} gold` }), el('span', { class: 'lead-label low', text: `${this.teams[1]} +${short(top)} gold` }));
    this.setTick(this.tick || 0);
  }

  setTick(tick) {
    this.tick = tick;
    if (this.now && this.w) for (const k of ['x1', 'x2']) this.now.setAttribute(k, this.x(tick));
  }

  at(ev) {
    if (this.points.length < 2) return null;
    const box = this.plot.getBoundingClientRect();
    const tick = ((ev.clientX - box.left) / Math.max(1, box.width)) * this.end;
    let best = this.points[0];
    for (const p of this.points) { if (Math.abs(p.tick - tick) > Math.abs(best.tick - tick)) break; best = p; }
    return best;
  }

  hover(ev) {
    const p = this.at(ev);
    if (!p || !this.cross) return;
    const x = this.x(p.tick);
    for (const k of ['x1', 'x2']) this.cross.setAttribute(k, x);
    this.cross.setAttribute('visibility', 'visible');
    const ahead = p.lead === 0 ? 'even' : `${this.teams[p.lead > 0 ? 0 : 1]} +${Math.abs(p.lead).toLocaleString('en-US')} gold`;
    clear(this.tip).append(el('b', { text: ahead }), el('span', { text: `${fmtClock(p.tick)} · kills ${p.kills.join(' to ')}` }));
    this.tip.hidden = false;
    this.tip.style.left = Math.max(0, Math.min(this.w - this.tip.offsetWidth, x + 10)) + 'px';
  }
}

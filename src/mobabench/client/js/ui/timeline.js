// Replay transport: play/pause, step, scrub, speed and marker jumps. One instance can drive
// any number of boards; it only reports a fractional frame position through onChange.
import { el, clear, clamp, fmtTime } from '../util.js';

const SPEEDS = [0.25, 0.5, 1, 2, 4, 8, 16, 32];

export class Transport {
  constructor(host, onChange) {
    this.onChange = onChange;
    this.n = 1;
    this.tickOf = (i) => i;
    this.pos = 0;
    this.playing = false;
    this.speed = 1;
    this.ticksPerFrame = 1; // lane-match replays are served every 5 or 10 ticks
    this.markers = [];
    this.last = 0;

    this.btnPlay = el('button', { class: 'tp-btn primary', title: 'Play / pause (Space)', onclick: () => this.toggle() }, 'Play');
    this.range = el('input', { type: 'range', min: 0, max: 0, step: 1, value: 0, class: 'tp-range', 'aria-label': 'Scrub' });
    this.range.addEventListener('input', () => { this.pause(); this.seek(Number(this.range.value)); });
    this.marks = el('div', { class: 'tp-marks' });
    this.time = el('div', { class: 'tp-time' });
    this.jumps = el('div', { class: 'tp-jumps' });
    this.speedSel = el('select', { class: 'tp-speed', title: 'Playback speed ([ and ])', onchange: () => this.setSpeed(Number(this.speedSel.value)) },
      SPEEDS.map((s) => el('option', { value: s, selected: s === 1 }, s + 'x')));
    host.append(el('div', { class: 'transport' },
      el('div', { class: 'tp-buttons' },
        el('button', { class: 'tp-btn', title: 'To start (Home)', onclick: () => { this.pause(); this.seek(0); } }, '|<'),
        el('button', { class: 'tp-btn', title: 'Back one frame (Left)', onclick: () => this.step(-1) }, '<'),
        this.btnPlay,
        el('button', { class: 'tp-btn', title: 'Forward one frame (Right)', onclick: () => this.step(1) }, '>'),
        el('button', { class: 'tp-btn', title: 'To end (End)', onclick: () => { this.pause(); this.seek(this.n - 1); } }, '>|'),
        this.speedSel),
      el('div', { class: 'tp-track' }, this.range, this.marks),
      this.time,
      this.jumps));
    this.refresh();
  }

  setFrames(n, tickOf, ticksPerFrame) {
    this.pause();
    this.n = Math.max(1, n);
    this.tickOf = tickOf || ((i) => i);
    this.ticksPerFrame = Math.max(1, ticksPerFrame || 1);
    this.range.max = this.n - 1;
    this.pos = 0;
    this.renderMarkers();
    this.refresh();
  }

  /** markers: [{id, label, tick, cls, title}] - entries with a null tick are shown disabled. */
  setMarkers(markers) { this.markers = markers || []; this.renderMarkers(); }

  /** First frame at or after `tick` (frames are in tick order). */
  indexOfTick(tick) {
    let lo = 0;
    let hi = this.n - 1;
    if (this.tickOf(hi) < tick) return hi;
    while (lo < hi) {
      const mid = (lo + hi) >> 1;
      if (this.tickOf(mid) >= tick) hi = mid; else lo = mid + 1;
    }
    return lo;
  }

  renderMarkers() {
    clear(this.marks);
    clear(this.jumps);
    this.markers.forEach((m, i) => {
      const has = m.tick !== null && m.tick !== undefined;
      const btn = el('button', {
        class: 'tp-jump ' + (m.cls || ''), disabled: !has,
        title: (m.title || m.label) + (has ? ' at ' + fmtTime(m.tick) : ': did not happen') + (i < 9 ? ` (key ${i + 1})` : ''),
        onclick: () => this.jump(i),
      }, el('i', { class: 'dot' }), m.label, has ? el('small', { text: fmtTime(m.tick).replace(' s', '') }) : null);
      this.jumps.append(btn);
      if (has && this.n > 1) {
        this.marks.append(el('i', { class: 'tp-mark ' + (m.cls || ''), title: m.label, style: { left: (this.indexOfTick(m.tick) / (this.n - 1)) * 100 + '%' } }));
      }
    });
  }

  jump(i) {
    const m = this.markers[i];
    if (!m || m.tick === null || m.tick === undefined) return;
    this.pause();
    this.seek(this.indexOfTick(m.tick));
  }

  seekTick(tick) { this.pause(); this.seek(this.indexOfTick(tick)); }

  seek(p) {
    this.pos = clamp(p, 0, this.n - 1);
    this.refresh();
    this.onChange(this.pos);
  }

  step(d) { this.pause(); this.seek(Math.round(this.pos) + d); }

  setSpeed(s) { this.speed = s; this.speedSel.value = String(s); }

  nudgeSpeed(d) {
    const i = clamp(SPEEDS.indexOf(this.speed) + d, 0, SPEEDS.length - 1);
    this.setSpeed(SPEEDS[i]);
  }

  toggle() { if (this.playing) this.pause(); else this.play(); }

  pause() {
    if (!this.playing) return;
    this.playing = false;
    this.btnPlay.textContent = 'Play';
    this.seek(Math.round(this.pos));
  }

  play() {
    if (this.playing || this.n < 2) return;
    if (this.pos >= this.n - 1) this.pos = 0;
    this.playing = true;
    this.btnPlay.textContent = 'Pause';
    this.last = performance.now();
    const loop = (now) => {
      if (!this.playing) return;
      const dt = Math.min(0.5, (now - this.last) / 1000); // a throttled tab still plays in real time
      this.last = now;
      this.pos = Math.min(this.n - 1, this.pos + (dt * 10 * this.speed) / this.ticksPerFrame);
      this.refresh();
      this.onChange(this.pos);
      if (this.pos >= this.n - 1) { this.pause(); return; }
      requestAnimationFrame(loop);
    };
    requestAnimationFrame(loop);
  }

  refresh() {
    const i = Math.floor(this.pos);
    this.range.value = String(i);
    const tick = this.tickOf(Math.min(this.n - 1, i));
    clear(this.time).append(el('b', { text: fmtTime(tick) }), el('small', { text: ` tick ${tick} / ${this.tickOf(this.n - 1)}` }));
  }
}

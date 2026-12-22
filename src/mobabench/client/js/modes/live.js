// LIVE: a replay that is still growing. Polls the server for new frames, stays with the newest
// one until the viewer scrubs back, and moves on to the next match of a series by itself.
import { el, clear, fmtTime } from '../util.js';
import { sceneFromFrame } from '../scene.js';
import { ReplayMode, laneControllers } from './replay.js';
import { explanationLine, markersFor, mergedEvents, resultText } from './replaydata.js';

const POLL_MS = 1000;
const LIST_EVERY = 3; // polls
const CHIP = { live: 'LIVE', stalled: 'no news', stopped: 'stopped', finished: 'finished' };

export class LiveMode extends ReplayMode {
  constructor(app) {
    super(app, { paired: false });
    this.matches = [];
    this.info = null; // status of the loaded match
    this.polls = 0;
  }

  listTitle() { return 'Matches being played'; }

  placeholder() { return 'Waiting for a match to start.'; }

  async enter() {
    this.shown = true;
    await this.refreshLists();
    if (!this.shown) return;
    if (this.slots.length && this.wasFollowing) this.transport.follow();
    this.updateHud();
    this.schedule();
  }

  leave() {
    this.shown = false;
    clearTimeout(this.timer);
    this.wasFollowing = this.transport.following;
    super.leave();
  }

  schedule() {
    clearTimeout(this.timer);
    if (this.shown) this.timer = setTimeout(() => this.poll(), POLL_MS);
  }

  async poll() {
    try {
      this.polls += 1;
      if (this.polls % LIST_EVERY === 0) await this.refreshLists();
      if (this.info && !this.ended()) await this.loadNew();
      this.failed = false;
    } catch (err) {
      if (!this.failed) this.app.toast(err.message); // once, not every second
      this.failed = true;
    }
    this.schedule();
  }

  ended() { return !!this.info && (this.info.status === 'finished' || this.info.status === 'stopped'); }

  async refreshLists() {
    this.matches = (await this.app.api.liveList()) || [];
    this.renderList();
    const next = this.matches.find((m) => m.status === 'live');
    // nothing loaded yet, or the match being followed is over and the next one has begun
    if (next && (!this.slots.length || (this.ended() && this.transport.following && next.id !== this.slots[0].id))) {
      await this.loadReplays([next.id], null);
    }
  }

  async fetch(id, view) {
    this.info = await this.app.api.live(id, view, 0);
    return this.info;
  }

  async loadReplays(ids, pair, keepPos) {
    const follow = keepPos ? this.transport.following : true;
    await super.loadReplays(ids, pair, keepPos);
    if (!this.slots.length || !follow) return;
    if (this.ended() && !keepPos) return; // an old match starts from the beginning
    this.transport.seek(this.transport.n - 1);
    this.transport.follow();
  }

  /** Append what the server has that this viewer has not. */
  async loadNew() {
    const slot = this.slots[0];
    const seq = this.loadSeq;
    const data = await this.app.api.live(slot.id, this.view, slot.scenes.length);
    if (seq !== this.loadSeq || slot !== this.slots[0] || data.view !== this.view) return; // another match or view meanwhile
    this.info = data;
    const changed = data.frames.length || data.status !== slot.status;
    if (changed) {
      const scenes = data.frames.map((f) => sceneFromFrame(f, slot.st));
      slot.scenes.push(...scenes);
      Object.assign(slot, { status: data.status, result: data.result, data: { ...slot.data, markers: data.markers } });
      slot.explanation = (data.explanation || []).map(explanationLine);
      this.frames[0].board.setTimeline(slot.scenes);
      this.transport.markers = markersFor(this.slots, null);
      this.transport.extend(slot.scenes.length);
      this.log.append(mergedEvents([{ ...slot, scenes }]));
      this.renderHeads();
      this.renderExplain();
    }
    this.renderBanner();
  }

  renderList() {
    clear(this.list);
    if (!this.matches || !this.matches.length) {
      this.list.append(el('div', { class: 'muted pad' }, 'No match is being played. Start one in a terminal, for example a free scripted one:',
        el('code', { class: 'cmd', text: 'python scripts/mb.py match --live' })));
      return;
    }
    const current = this.slots[0] && this.slots[0].id;
    for (const m of this.matches) {
      this.list.append(el('button', { class: 'replay-item lane' + (m.id === current ? ' active' : ''), onclick: () => this.loadReplays([m.id], null) },
        el('div', { class: 'ri-top' }, el('b', { text: m.id }), el('span', { class: 'chip live-' + m.status, text: CHIP[m.status] || m.status })),
        el('div', { class: 'ri-mid', text: laneControllers(m.controllers || {}) }),
        el('div', { class: 'ri-res', text: m.result ? resultText(m.result) : `${fmtTime(m.tick || 0)} of at most ${fmtTime(m.max_ticks || 0)}` })));
    }
  }

  renderBanner() {
    if (!this.banner) return;
    clear(this.banner);
    const slot = this.slots[0];
    if (!slot || !this.info) { this.banner.append(el('span', { class: 'muted', text: 'No match loaded.' })); return; }
    const { status, age_s: age, replay } = this.info;
    const newest = slot.scenes[slot.scenes.length - 1];
    const text = status === 'live' ? `Played up to ${fmtTime(newest.tick)}. The game waits for the next decisions (${Math.round(age)} s so far).`
      : status === 'stalled' ? `No new decision for ${Math.round(age / 60)} min at ${fmtTime(newest.tick)}. The run may have been stopped.`
        : status === 'stopped' ? 'The run was stopped before the match was decided.' : resultText(slot.result);
    this.banner.append(el('span', { class: 'chip live-' + status, text: CHIP[status] || status }), el('b', { text: slot.id }), el('span', { class: 'muted', text }));
    if (!this.ended()) this.banner.append(el('button', { class: 'chip-btn', title: 'Stay with the newest moment (L or End)', onclick: () => this.transport.follow() }, 'Go to live'));
    if (replay) this.banner.append(el('button', { class: 'chip-btn', onclick: () => this.app.switchMode('replay', { replayId: replay }) }, 'Open the saved replay'));
  }

  key(ev) {
    if (!this.ended() && this.slots.length && (ev.key === 'End' || ev.key.toLowerCase() === 'l')) { this.transport.follow(); return true; }
    return super.key(ev);
  }
}

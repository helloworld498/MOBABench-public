// Entry point: picks the transport, loads /api/meta, builds the modes and routes
// tabs and keyboard shortcuts to the active one.
import { createApi } from './api.js';
import { el, isTyping } from './util.js';
import { Hud } from './ui/hud.js';
import { PlayMode } from './modes/play.js';
import { ReplayMode } from './modes/replay.js';
import { LiveMode } from './modes/live.js';
import { Scoreboard } from './ui/scoreboard.js';
import { HeroWindow } from './ui/herowindow.js';

const $ = (id) => document.getElementById(id);

async function boot() {
  const toastEl = $('toast');
  let toastTimer = 0;
  const app = {
    api: null,
    mock: false,
    meta: {},
    hud: new Hud($('hud')),
    toast(msg, sticky) {
      toastEl.textContent = msg;
      toastEl.hidden = false;
      clearTimeout(toastTimer);
      if (!sticky) toastTimer = setTimeout(() => { toastEl.hidden = true; }, 5200);
    },
    switchMode: null,
  };
  toastEl.addEventListener('click', () => { toastEl.hidden = true; });

  const made = await createApi();
  app.api = made.api;
  app.mock = made.mock;
  if (made.mock) {
    const tag = $('transport-tag');
    tag.hidden = false;
    tag.textContent = 'mock data';
    tag.title = 'Offline demo: an in-browser stand-in, not the real engine.';
  }
  try {
    app.meta = (await app.api.meta()) || {};
  } catch (err) {
    app.toast(err.message, true);
  }

  const modes = {
    play: new PlayMode(app),
    live: new LiveMode(app),
    replay: new ReplayMode(app, { paired: false }),
    paired: new ReplayMode(app, { paired: true }),
  };
  for (const m of Object.values(modes)) {
    for (const part of ['left', 'stage', 'right']) { m[part].hidden = true; $(part).append(m[part]); }
  }
  let current = null;
  const watched = () => (current && modes[current].scoreboard ? modes[current].scoreboard() : null);
  app.scoreboard = new Scoreboard(watched);
  app.heroWindow = new HeroWindow(watched, $('app'));
  $('right').append(app.heroWindow.root);
  app.hud.onScoreboard = () => app.scoreboard.toggle();
  app.switchMode = (name, payload) => {
    if (!modes[name]) return;
    if (current && current !== name) { modes[current].leave(); app.scoreboard.hide(); app.heroWindow.hide(); }
    current = name;
    for (const [key, m] of Object.entries(modes)) for (const part of ['left', 'stage', 'right']) m[part].hidden = key !== name;
    $('app').classList.toggle('no-left', name === 'paired');
    for (const b of document.querySelectorAll('#tabs button')) b.classList.toggle('active', b.dataset.mode === name);
    if (window.location.hash !== '#' + name) window.history.replaceState(null, '', '#' + name);
    modes[name].enter(payload);
  };
  for (const b of document.querySelectorAll('#tabs button')) b.addEventListener('click', () => app.switchMode(b.dataset.mode));

  // Keep keyboard focus on the page so shortcuts keep working after clicking controls.
  document.addEventListener('click', (ev) => {
    const b = ev.target.closest && ev.target.closest('button');
    if (b) b.blur();
  });
  document.addEventListener('change', (ev) => { if (ev.target.tagName === 'SELECT') ev.target.blur(); });
  document.addEventListener('keydown', (ev) => {
    if (ev.altKey || ev.ctrlKey || ev.metaKey) return;
    if (isTyping(ev) || ev.target.tagName === 'SELECT') {
      if (ev.key === 'Escape') ev.target.blur();
      return;
    }
    if (ev.key === 'Tab' && !ev.shiftKey && (ev.repeat ? app.scoreboard.open : app.scoreboard.down())) { ev.preventDefault(); return; }
    if (ev.key === 'Escape' && app.scoreboard.open) { app.scoreboard.hide(); return; }
    if (ev.key === 'Escape' && app.heroWindow.open) { app.heroWindow.hide(); return; }
    if (current && modes[current].key(ev)) ev.preventDefault();
  });
  document.addEventListener('keyup', (ev) => { if (ev.key === 'Tab') app.scoreboard.up(); });

  const wanted = window.location.hash.replace('#', '');
  app.switchMode(modes[wanted] ? wanted : 'play');
  window.mobabench = { app, modes }; // handy in the console; not used by the client itself
}

boot().catch((err) => {
  document.body.append(el('pre', { class: 'fatal', text: 'Client failed to start: ' + (err && err.stack ? err.stack : err) }));
});

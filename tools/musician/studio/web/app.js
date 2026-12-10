// Fingering Studio: the app (docs/MUSICIAN.md "Fingering studio"; server tools/musician/studio/server.mjs).
// State lives in the URL hash (player, score, window, frame, camera, preset, A/B) so a link reproduces the exact view; params live
// on the server (presets, auto-saved 700 ms after the last change, pushed to every open device over server-sent events).
import { Viewport } from '/web/viewport.js';
import { mountPanel } from '/web/panel.js';
import { LAYERS, KIND_OF, resolveKey, effective, emptyParams, ROOTS } from '/params/schema.mjs';

const $ = (id) => document.getElementById(id);
const el = (tag, attrs = {}, ...kids) => {
  const e = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) { if (k.startsWith('on')) e.addEventListener(k.slice(2), v); else if (v === true) e.setAttribute(k, ''); else if (v !== false && v != null) e.setAttribute(k, v); }
  for (const k of kids.flat()) if (k != null) e.append(k.nodeType ? k : document.createTextNode(String(k)));
  return e;
};
const CLIENT = Math.random().toString(36).slice(2, 10);
const SAVE_AFTER_MS = 700, SOLVE_AFTER_MS = 220;
const toast = (t, ms = 2400) => { const x = $('toast'); x.textContent = t; x.classList.add('on'); clearTimeout(x._t); x._t = setTimeout(() => x.classList.remove('on'), ms); };

// ------------------------------------------------------------------------------------------------ state
const S = {
  info: null, player: 'violin_right', score: null, t0: 9, t1: 12, draft: false, cam: 'LeftHand', ab: 'A',
  preset: 'default', doc: emptyParams('default'), scope: 'all', speed: 1, loop: true, sound: true,
  cur: null, prev: null, k: null, preview: localStorage.getItem('studio:preview') !== '0', playing: false, dirty: false, saving: null, rig: null,
};
function readHash() {
  const h = new URLSearchParams(location.hash.slice(1));
  if (h.get('p') && KIND_OF[h.get('p')]) S.player = h.get('p');
  if (h.get('s')) S.score = h.get('s').includes('/') ? h.get('s') : `tools/musician/scores/${h.get('s')}.json`;
  if (h.get('t0')) S.t0 = +h.get('t0'); if (h.get('t1')) S.t1 = +h.get('t1');
  if (h.get('cam')) S.cam = h.get('cam'); if (h.get('ab')) S.ab = h.get('ab');
  if (h.get('f')) S.wantFrame = +h.get('f');
  if (h.get('preset')) S.wantPreset = h.get('preset');
  if (h.get('scope')) S.scope = h.get('scope');
}
const scoreShort = (s) => (s || '').replace(/^tools\/musician\/scores\//, '').replace(/\.json$/, '');
function stateURL(withFrame = true) {
  const h = new URLSearchParams({ p: S.player, s: scoreShort(S.score), t0: S.t0, t1: S.t1, cam: S.cam, preset: S.preset });
  if (withFrame && curFrame()) h.set('f', curFrame().info.k);
  if (S.ab !== 'A') h.set('ab', S.ab);
  return `${location.origin}/#${h}`;
}
let hashTimer = null;
const writeHash = () => { clearTimeout(hashTimer); hashTimer = setTimeout(() => history.replaceState(null, '', stateURL()), 300); };

const kind = () => KIND_OF[S.player];
const api = async (url, opts = {}) => { const r = await fetch(url, { ...opts, headers: { 'Content-Type': 'application/json', ...(opts.headers || {}) } }); const j = await r.json(); if (!r.ok) throw new Error(j.error || r.statusText); return j; };

// ------------------------------------------------------------------------------------------------ boot
const vp = new Viewport($('view'), $('stage'));
vp.clipNear = localStorage.getItem('studio:clip') !== '0';
vp.hideRightArm = localStorage.getItem('studio:hideArm') === '1';
window.studio = { S, vp };            // for scripted checks and agents (tools/musician/studio/README.md)
vp.onCamChange = (c) => { S.cam = c; renderCams(); writeHash(); };

function fillScores() {
  const sel = $('score'); sel.innerHTML = '';
  const k = kind();
  const ok = S.info.scores.filter((s) => s.players.some((p) => p.name === S.player || p.instrument === k));
  for (const s of ok) sel.append(el('option', { value: s.file }, scoreShort(s.file)));
  if (!S.score || !ok.some((s) => s.file === S.score)) S.score = ok.find((s) => s.file.endsWith(`${k}_demo.json`))?.file || ok[0]?.file;
  sel.value = S.score;
}
async function loadPlayer() {
  const [rig, spec] = await Promise.all([api(`/api/rig/${S.player}`), api(`/api/spec/${kind()}`)]);
  rig.index = Object.fromEntries(rig.bones.map((b, i) => [b.n, i]));
  S.rig = rig; S.spec = spec;
  setStatus('loading meshes…', true);
  await vp.setPlayer(S.player, kind(), rig, spec);
  setStatus('');
  renderCams();
}

// ------------------------------------------------------------------------------------------------ presets (server-side)
async function setPreset(name, activate = true) {
  S.doc = await api(`/api/presets/${name}`);
  S.doc.global ||= { values: {}, layers: {}, env: {} }; S.doc.players ||= {};
  S.preset = name; S.dirty = false;
  if (activate) { await api('/api/active', { method: 'POST', body: JSON.stringify({ name, client: CLIENT }) }); }
  writeHash();
}
async function refreshPresetList() { const r = await api('/api/presets'); S.info.presets = r.presets; S.info.active = r.active; }
function scheduleSave() {
  S.dirty = true; setSaveState('…');
  clearTimeout(S.saveTimer); S.saveTimer = setTimeout(saveNow, SAVE_AFTER_MS);
}
async function saveNow() {
  clearTimeout(S.saveTimer);
  if (!S.dirty) return;
  if (S.preset === 'default') {
    // default = the code constants, read-only: the first change makes a new preset from it (and makes it active)
    const name = `tuning-${new Date().toISOString().slice(5, 16).replace(/[-T:]/g, '')}`;
    S.preset = name; S.doc.name = name; S.doc.note = `from default, ${new Date().toISOString().slice(0, 16).replace('T', ' ')}`; delete S.doc.label;
    toast(`“default” is the code’s constants (read-only): your changes are saved as “${name}”`, 4000);
    await api(`/api/presets/${name}`, { method: 'PUT', body: JSON.stringify({ ...S.doc, client: CLIENT }) });
    await api('/api/active', { method: 'POST', body: JSON.stringify({ name, client: CLIENT }) });
    S.dirty = false; await refreshPresetList(); renderPresetCard(); setSaveState('saved'); writeHash(); return;
  }
  S.dirty = false;
  const doc = structuredClone(S.doc);
  try { const r = await api(`/api/presets/${S.preset}`, { method: 'PUT', body: JSON.stringify({ ...doc, client: CLIENT }) }); S.doc.rev = r.rev; setSaveState('saved'); }
  catch (e) { S.dirty = true; setSaveState(e.message, true); }
}
function setSaveState(t, err = false) { const x = document.querySelector('.save-state'); if (x) { x.textContent = t; x.classList.toggle('error', err); } }

// a param edit from the panel
function onParam(ev) {
  const tgt = S.scope === 'player' ? (S.doc.players[S.player] ||= { values: {}, layers: {}, env: {} }) : S.doc.global;
  tgt.values ||= {}; tgt.layers ||= {}; tgt.env ||= {};
  if (ev.type === 'value') {
    const code = S.codeVals[ev.key];
    if (ev.value === undefined || (S.scope === 'all' && typeof code === 'number' && Math.abs(ev.value - code) <= Math.abs(code) * 1e-9)) delete tgt.values[ev.key];
    else tgt.values[ev.key] = ev.value;
    if (ev.value === undefined) panel?.sync(S.doc, S.scope); else panel?.sync(S.doc, S.scope);
  } else if (ev.type === 'layer') {
    if (ev.on && S.scope === 'all') delete tgt.layers[ev.id]; else tgt.layers[ev.id] = ev.on;
    panel?.sync(S.doc, S.scope);
  } else if (ev.type === 'env') {
    if (ev.on) S.doc.global.env = { ...(S.doc.global.env || {}), [ev.name]: '1' }; else { delete S.doc.global.env?.[ev.name]; }
  }
  scheduleSave();
  updateDiffChips();
  if (ev.last !== false) scheduleSolve(); else scheduleSolve(600);
}

// ------------------------------------------------------------------------------------------------ solving (streamed)
// A change starts the full solve and (Fast preview) a draft in a second worker at the same time: draft frames (0.3 s warm-up, every
// 2nd frame) show until the exact frames catch up. Playback runs on take frames k (S.k) over the window k0..k1.
let solveTimer = null, abortCtls = [];
const K0 = () => Math.round(S.t0 * 30), K1 = () => Math.round(S.t1 * 30);
function scheduleSolve(ms = SOLVE_AFTER_MS) { clearTimeout(solveTimer); solveTimer = setTimeout(solve, ms); }
function newRes(draft) { return { frames: [], byK: new Map(), info: null, done: null, draft, first: null, T0: performance.now() }; }
async function solve() {
  clearTimeout(solveTimer);
  for (const c of abortCtls) c.abort();
  abortCtls = [];
  const eff = effective(S.doc, S.player);
  const res = { ...newRes(false), eff, player: S.player, score: S.score, t0: S.t0, t1: S.t1, preset: S.preset, preview: null };
  if (S.cur?.done && S.cur.player === S.player && !S.cur.bake) S.prev = S.cur;      // keep the previous COMPLETE result as "Before"
  else if (S.cur?.player !== S.player) S.prev = null;
  S.cur = res;
  if (S.k == null || S.k < K0() || S.k > K1()) S.k = K0();
  setStatus('');
  progress(res, 'queued');
  updateDiffChips();
  if (S.preview) { res.preview = newRes(true); stream(res.preview, res, true); }
  await stream(res, res, false);
}
async function stream(target, res, draft) {
  const ctl = new AbortController(); abortCtls.push(ctl);
  let reader;
  try {
    const r = await fetch('/api/solve', { method: 'POST', signal: ctl.signal, headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ player: S.player, score: S.score, t0: S.t0, t1: S.t1, warm: 1, draft, params: S.doc, client: CLIENT }) });
    reader = r.body.getReader();
  } catch (e) { if (e.name !== 'AbortError') setStatus(`solve failed: ${e.message}`, false, true); return; }
  let buf = new Uint8Array(0);
  const dec = new TextDecoder();
  try {
    for (;;) {
      const { done, value } = await reader.read();
      if (done) break;
      if (S.cur !== res) { ctl.abort(); return; }
      const nb = new Uint8Array(buf.length + value.length); nb.set(buf); nb.set(value, buf.length); buf = nb;
      let off = 0;
      for (;;) {
        if (buf.length - off < 9) break;
        const dv = new DataView(buf.buffer, buf.byteOffset + off, 9);
        const type = dv.getUint8(0), jl = dv.getUint32(1, true), bl = dv.getUint32(5, true);
        if (buf.length - off < 9 + jl + bl) break;
        const j = JSON.parse(dec.decode(buf.subarray(off + 9, off + 9 + jl)));
        if (type === 2) {
          const data = new Float32Array(buf.slice(off + 9 + jl, off + 9 + jl + bl).buffer);
          target.byK.set(j.k, target.frames.length); target.frames.push({ info: j, data });
          if (target.first === null) { target.first = performance.now() - res.T0; if (!res.firstAny) { res.firstAny = target.first; onFirstFrame(); } }
          if (target.frames.length % 6 === 0) drawLanes();
          maybeCams(res);
          if (!target.draft) progress(res, 'frames');
          if (!S.playing && Math.abs(j.k - S.k) <= 1) showFrame();
        } else onMsg(target, j, res);
        off += 9 + jl + bl;
      }
      buf = buf.slice(off);
    }
  } catch (e) { if (e.name !== 'AbortError') setStatus(`stream error: ${e.message}`, false, true); return; }
  if (S.cur === res && target.done) (draft ? onDraftDone(res) : onDone(res));
}
function onMsg(target, m, res) {
  if (m.type === 'start') { target.info = m; if (m.audio) setAudio(m.audio); if (!target.draft) progress(res, 'start'); }
  else if (m.type === 'phase') { if (!target.draft) { res.phase = m; progress(res, m.phase); } else if (m.phase === 'once-wait') res.draftWait = true; }
  else if (m.type === 'progress') { if (!target.draft) { res.warmK = m; progress(res, 'warm'); } }
  else if (m.type === 'restart') { target.frames = []; target.byK = new Map(); target.first = null; if (!target.draft) toast('engine changed: re-solving with the new code'); }
  else if (m.type === 'done') target.done = m;
  else if (m.type === 'error') { setStatus(`engine error: ${m.message.split('\n').slice(0, 3).join('\n')}`, false, true); console.error(m.message); }
}
// the frame shown at take frame k: the exact one, else the draft's nearest at or before k
function frameAtK(res, k) {
  if (!res) return null;
  const i = res.byK.get(k); if (i != null) return res.frames[i];
  const p = res.preview; if (!p) return null;
  const j = p.byK.get(k) ?? p.byK.get(k - 1); return j != null ? p.frames[j] : null;
}
function lastK(res) { if (!res) return -1; return Math.max(res.frames.at(-1)?.info.k ?? -1, res.preview?.frames.at(-1)?.info.k ?? -1); }
const curFrame = () => frameAtK(S.cur, S.k);
function onFirstFrame() {
  if (S.wantFrame != null) S.k = Math.max(K0(), Math.min(K1(), S.wantFrame));
  showFrame();
}
function onDraftDone(res) { if (!res.done) { vp.prepareCams(res.preview.frames, false); res.camN = res.preview.frames.length; showFrame(); } }
// cameras from the frames so far (the draft's while it leads), refreshed as frames arrive; final ones when the window is complete
function maybeCams(res) {
  if (res.done) return;
  const fr = res.frames.length * 2 >= (res.preview?.frames.length || 0) ? res.frames : res.preview.frames;
  const n = fr.length;
  if (n && (res.camN == null || n >= res.camN + 15 || (res.camN < 4 && n > res.camN))) { res.camN = n; vp.prepareCams(fr, false); showFrame(); }
}
// the stage's progress bar: what the solver is doing, how far, how long
let progTimer = null;
function progress(res, what) {
  const box = $('progress'), bar = box.querySelector('.bar'), txt = box.querySelector('span');
  if (S.cur !== res) return;
  const el = () => ((performance.now() - res.T0) / 1000).toFixed(0);
  const total = (res.info ? Math.floor((res.info.k1 - res.info.k0) / (res.info.stride || 1)) + 1 : Math.round((S.t1 - S.t0) * 30) + 1);
  let frac = 0, label = '';
  const ph = res.phase?.phase;
  if (what === 'done') { box.hidden = true; clearInterval(progTimer); progTimer = null; return; }
  if (res.frames.length) { frac = 0.35 + 0.65 * res.frames.length / total; label = `frames ${res.frames.length} / ${total}`; }
  else if (res.warmK) { const w = res.warmK; frac = 0.15 + 0.2 * (w.k - w.kW) / Math.max(1, w.k0 - w.kW); label = `warm-up ${w.k - w.kW} / ${w.k0 - w.kW} frames`; }
  else if (ph === 'once') { frac = 0.1; label = `once-per-take solves (bow grip table, hold)${res.phase.why ? ' — engine changed: ' + res.phase.why.map((f) => f.split('/').pop()).join(', ') : ''}: ~15 s violin, 1-3 min cello`; }
  else if (ph === 'lhtable') { frac = 0.12; label = 'left-hand seed table (motion r8: rebuilt after a left-hand change or a lefthand.js edit; the draft shows meanwhile)'; }
  else if (ph === 'plan') { frac = 0.05; label = 'planning (brain)'; }
  else if (res.info) { frac = 0.08; label = 'starting the window'; }
  else { frac = 0.02; label = 'waiting for the solver'; }
  const draftN = res.preview?.frames.length || 0;
  txt.textContent = `${label}${draftN && !res.frames.length ? ` · draft ${draftN} frames` : ''} · ${el()} s`;
  bar.style.width = `${Math.round(Math.min(1, frac) * 100)}%`;
  box.hidden = false;
  if (!progTimer) progTimer = setInterval(() => { if (!S.cur || S.cur.done) { clearInterval(progTimer); progTimer = null; $('progress').hidden = true; return; } progress(S.cur, 'tick'); }, 1000);
}
function onDone(res) {
  const t = (performance.now() - res.T0) / 1000;
  const lt = res.done?.lh_table;
  setStatus(`${lt?.built ? `left-hand table ${lt.ms ? (lt.ms / 1000).toFixed(1) + ' s' : 'built'} · ` : ''}${res.frames.length} frames · first ${((res.firstAny ?? res.first) / 1000).toFixed(2)} s${res.preview?.first != null ? ' (draft)' : ''} · exact ${(res.first / 1000).toFixed(2)} s · all ${t.toFixed(2)} s`);
  setTimeout(() => { if (S.cur === res) setStatus(''); }, 6000);
  res.preview = null;                                   // exact frames everywhere now
  progress(res, 'done');
  vp.prepareCams(res.frames, true); renderCamInfo();
  S.wantFrame = null;
  showFrame(); drawLanes(); renderMetrics(); updateDiffChips();
}

// ------------------------------------------------------------------------------------------------ playback
const audio = new Audio(); audio.preload = 'auto';
function setAudio(file) { const src = `/api/audio?file=${encodeURIComponent(file)}`; if (audio._src !== src) { audio._src = src; audio.src = src; } }
function showFrame() {
  const c = S.cur; if (!c) return;
  S.k = Math.max(K0(), Math.min(K1(), S.k ?? K0()));
  let fA = frameAtK(c, S.k);
  if (!fA) { const lk = lastK(c); if (lk < 0) return; fA = frameAtK(c, Math.min(S.k, lk)); if (!fA) return; }
  const fB = S.prev ? (S.prev.byK.has(fA.info.k) ? S.prev.frames[S.prev.byK.get(fA.info.k)] : null) : null;
  vp.show(fA, fB);
  updateHud(fA); placePlayhead();
  $('tcode').textContent = `f ${fA.info.k} · ${fA.info.t.toFixed(2)} s${c.byK.has(fA.info.k) ? '' : ' · draft'}`;
  $('abLabel').hidden = S.ab !== 'split' || !fB;
  writeHash();
}
let lastT = performance.now(), acc = 0;
function loop(now) {
  const dt = Math.min(0.1, (now - lastT) / 1000); lastT = now;
  if (S.playing && S.cur) {
    acc += dt * 30 * S.speed;
    const adv = Math.floor(acc); acc -= adv;
    if (adv > 0) {
      let k = S.k + adv;
      const avail = S.cur.done ? K1() : lastK(S.cur);
      if (k > avail) {
        if (S.cur.done && S.loop) { k = K0(); if (S.sound) syncAudio(true); }
        else { k = Math.max(K0(), avail); if (S.cur.done) { togglePlay(false); } }
      }
      S.k = k; showFrame();
      if (S.sound && audio.src) syncAudio();
    }
  }
  vp.tick();
  requestAnimationFrame(loop);
}
function syncAudio(force = false) {
  if (!S.cur || S.k == null) return;
  if (S.speed < 0.5 || !S.sound) { audio.pause(); return; }
  const t = S.k / 30;
  audio.playbackRate = S.speed;
  if (force || Math.abs(audio.currentTime - t) > 0.08) audio.currentTime = t;
  if (audio.paused) audio.play().catch(() => {});
}
function togglePlay(on = !S.playing) {
  S.playing = on; $('play').textContent = on ? '❚❚' : '▶';
  if (on && S.cur?.done && S.k >= K1()) S.k = K0();
  if (on && S.sound) syncAudio(true); else audio.pause();
}
function step(d) { togglePlay(false); S.k = Math.max(K0(), Math.min(K1(), (S.k ?? K0()) + d)); showFrame(); }

// ------------------------------------------------------------------------------------------------ timeline lanes + scrub
function setupTimeline() {
  $('play').onclick = () => togglePlay();
  $('stepB').onclick = () => step(-1);
  $('stepF').onclick = () => step(1);
  $('speed').onchange = (e) => { S.speed = +e.target.value; if (S.playing) syncAudio(true); };
  $('loop').onclick = (e) => { S.loop = !S.loop; e.target.setAttribute('aria-pressed', S.loop); };
  $('sound').onclick = (e) => { S.sound = !S.sound; e.target.setAttribute('aria-pressed', S.sound); if (!S.sound) audio.pause(); else if (S.playing) syncAudio(true); };
  const sc = $('scrub');
  const seek = (e) => {
    const c = S.cur; if (!c) return;
    const r = sc.getBoundingClientRect(), x = Math.max(0, Math.min(1, (e.clientX - r.left) / r.width));
    S.k = Math.round(K0() + x * (K1() - K0())); showFrame(); if (S.playing && S.sound) syncAudio(true);
  };
  sc.addEventListener('pointerdown', (e) => { sc.setPointerCapture(e.pointerId); seek(e); sc.onpointermove = seek; });
  sc.addEventListener('pointerup', () => { sc.onpointermove = null; });
  new ResizeObserver(drawLanes).observe(sc);
}
function placePlayhead() {
  $('playhead').style.left = `${((S.k - K0()) / Math.max(1, K1() - K0())) * 100}%`;
}
// lanes: fingers 1-4 down (colour = finger), bow on the string, vibrato; the previous result's lanes faint underneath
function drawLanes() {
  const cv = $('lanes'), r = cv.getBoundingClientRect(), dpr = devicePixelRatio || 1;
  cv.width = r.width * dpr; cv.height = r.height * dpr;
  const g = cv.getContext('2d'); g.scale(dpr, dpr);
  const W = r.width, H = r.height, k0 = Math.round(S.t0 * 30), k1 = Math.round(S.t1 * 30), xs = (k) => ((k - k0) / Math.max(1, k1 - k0)) * W;
  const cols = ['#c05a4a', '#4f7fbf', '#5d9a62', '#8a5fb0'];
  const lanes = 6, lh = (H - 4) / lanes;
  const draw = (res, alpha) => {
    if (!res) return;
    g.globalAlpha = alpha;
    const w = Math.max(1, W / Math.max(1, k1 - k0) * (res.draft ? 2 : 1) + 0.5);
    for (const f of res.frames) {
      const x = xs(f.info.k);
      f.info.fingers.forEach((q, i) => { if (q.d > 0.05) { g.fillStyle = cols[i]; g.globalAlpha = alpha * Math.min(1, q.d); g.fillRect(x, 2 + i * lh, w, lh - 1); } });
      g.globalAlpha = alpha;
      if (f.info.bow?.c > 0.3) { g.fillStyle = '#bc654f'; g.fillRect(x, 2 + 4 * lh, w, lh - 1); }
      if (f.info.vib > 0.5) { g.fillStyle = '#d7a13a'; g.globalAlpha = alpha * Math.min(1, f.info.vib / 30); g.fillRect(x, 2 + 5 * lh, w, lh - 1); }
    }
    g.globalAlpha = 1;
  };
  if (S.prev && S.ab !== 'A') draw(S.prev, 0.25);
  if (S.cur?.preview) draw(S.cur.preview, 0.4);
  draw(S.cur, 0.85);
  g.fillStyle = '#a3a797'; g.font = '9px DM Sans'; ['1', '2', '3', '4', 'bow', 'vib'].forEach((t, i) => g.fillText(t, 3, 2 + i * lh + lh - 2));
  // streaming progress
  if (S.cur && !S.cur.done) { const last = Math.max(k0, lastK(S.cur)); g.fillStyle = 'rgba(188,101,79,.10)'; g.fillRect(xs(last), 0, W - xs(last), H); }
}

// ------------------------------------------------------------------------------------------------ HUD
const NAMES = ['C', 'C♯', 'D', 'E♭', 'E', 'F', 'F♯', 'G', 'A♭', 'A', 'B♭', 'B'];
const noteName = (m) => (m == null ? '–' : `${NAMES[m % 12]}${Math.floor(m / 12) - 1}`);
function updateHud(fr) {
  const i = fr.info, str = S.spec?.strings || [];
  const fing = i.fingers.map((f, n) => `${n + 1}${f.d > 0.5 ? '●' : '○'}${f.r[0]}${f.d > 0.5 ? ' ' + (str[Math.round(f.s)]?.name || '') + (+f.n).toFixed(1) : ''}`).join('  ');
  $('hud').textContent = `${S.player} · t ${i.t.toFixed(2)} s · f ${i.k} · note ${noteName(i.note)} · pos ${i.pos} · str ${i.str}${i.thumb && i.thumb !== 'neck' ? ' · thumb ' + i.thumb : ''}\n${fing}\nbow ${i.bow.ph} u ${i.bow.u} on ${i.bow.c}${i.vib ? ' · vib ' + i.vib + '¢' : ''}${i.wristL ? ` · L wrist ${i.wristL[0]}° / ${i.wristL[1]}°` : ''}${S.ab !== 'A' && S.prev ? `\n${S.ab === 'split' ? 'left: before · right: now' : S.ab === 'ghost' ? 'ghost: before' : 'showing: before'}` : ''}`;
}
function setStatus(t, busy = false, err = false) { const x = $('status'); x.textContent = t; x.classList.toggle('busy', busy); x.classList.toggle('err', err); }

// ------------------------------------------------------------------------------------------------ toolbar, cams, tabs, splitter
function setupToolbar() {
  $('player').onchange = async (e) => { S.player = e.target.value; S.prev = null; S.cur = null; fillScores(); await loadPlayer(); renderParams(); renderMetrics(); writeHash(); solve(); };
  $('score').onchange = (e) => { S.score = e.target.value; S.prev = null; writeHash(); solve(); };
  const win = () => { const a = +$('t0').value, b = +$('t1').value; if (b > a) { S.t0 = a; S.t1 = b; S.prev = null; writeHash(); scheduleSolve(400); } };
  $('t0').onchange = win; $('t1').onchange = win;
  $('draft').setAttribute('aria-pressed', S.preview); $('draft').textContent = 'Fast preview';
  $('draft').title = 'Fast preview: a draft (0.3 s warm-up, every 2nd frame) runs in a second worker beside the exact solve and shows until the exact frames arrive';
  $('draft').onclick = (e) => { S.preview = !S.preview; e.target.setAttribute('aria-pressed', S.preview); localStorage.setItem('studio:preview', S.preview ? '1' : '0'); };
  $('solve').onclick = () => solve();
  for (const b of $('ab').querySelectorAll('button')) b.onclick = () => setAB(b.dataset.ab);
  $('noteBtn').onclick = () => openNote(false);
  $('promptBtn').onclick = () => openNote(true);
  setAB(S.ab);
}
function setAB(m) {
  S.ab = m; vp.setAB(m);
  for (const b of $('ab').querySelectorAll('button')) b.setAttribute('aria-pressed', b.dataset.ab === m);
  $('abLabel').innerHTML = '<span>before</span><span>now</span>';
  showFrame(); drawLanes(); writeHash();
}
const CAMS = ['LeftHand', 'Fingerboard', 'LeftHandThumb', 'BowContact', 'BowHand', 'Wide', 'Side', 'Free'];
function renderCams() {
  const box = $('cams'); box.innerHTML = '';
  CAMS.forEach((c, i) => box.append(el('button', { 'aria-pressed': String(S.cam === c), title: `${c} (key ${i + 1})`, onclick: () => setCam(c) }, c === 'LeftHandThumb' ? 'Thumb' : c)));
  vp.setCamMode(S.cam);
}
function setCam(c) { S.cam = c; renderCams(); showFrame(); writeHash(); }
function setupTabs() {
  for (const t of document.querySelectorAll('.prop-tab')) t.onclick = () => {
    for (const x of document.querySelectorAll('.prop-tab')) x.setAttribute('aria-selected', x === t);
    for (const p of document.querySelectorAll('.prop-panel')) p.hidden = p.id !== `tab-${t.dataset.tab}`;
    localStorage.setItem('studio:tab', t.dataset.tab);
  };
  const last = localStorage.getItem('studio:tab'); if (last) document.querySelector(`.prop-tab[data-tab="${last}"]`)?.click();
}
function setupSplitter() {
  const sp = $('split'), app = $('app');
  const w0 = localStorage.getItem('studio:propsWidth'); if (w0) app.style.setProperty('--props-width', `${w0}px`);
  sp.addEventListener('pointerdown', (e) => {
    sp.setPointerCapture(e.pointerId); app.classList.add('resizing');
    sp.onpointermove = (ev) => { const w = Math.max(300, Math.min(window.innerWidth - 360, window.innerWidth - ev.clientX)); app.style.setProperty('--props-width', `${w}px`); localStorage.setItem('studio:propsWidth', w); };
  });
  sp.addEventListener('pointerup', () => { sp.onpointermove = null; app.classList.remove('resizing'); });
}
function setupKeys() {
  addEventListener('keydown', (e) => {
    if (e.target.closest('input,textarea,select,dialog')) return;
    if (e.key === ' ') { e.preventDefault(); togglePlay(); }
    else if (e.key === 'ArrowLeft') step(-1);
    else if (e.key === 'ArrowRight') step(1);
    else if (/^[1-8]$/.test(e.key)) setCam(CAMS[+e.key - 1]);
    else if (e.key === 'b') setAB(S.ab === 'A' ? 'B' : 'A');
    else if (e.key === 's') setAB(S.ab === 'split' ? 'A' : 'split');
    else if (e.key === 'h') { vp.setHideRightArm(!vp.hideRightArm); renderView(); }
    else if (e.key === 'Enter') solve();
  });
}

// ------------------------------------------------------------------------------------------------ server events (other devices, engine reloads)
function setupEvents() {
  const es = new EventSource('/api/events');
  es.addEventListener('preset', async (e) => {
    const m = JSON.parse(e.data);
    if (m.by === CLIENT || m.name !== S.preset) { if (m.by !== CLIENT) { await refreshPresetList(); renderPresetCard(); } return; }
    if (S.dirty) return;                       // local edits win; they save in a moment
    S.doc = await api(`/api/presets/${S.preset}`); panel?.sync(S.doc, S.scope); updateDiffChips();
    toast('preset updated from another device'); scheduleSolve();
  });
  es.addEventListener('active', async (e) => { const m = JSON.parse(e.data); if (m.by === CLIENT || m.name === S.preset) return; await setPreset(m.name, false); await refreshPresetList(); renderParams(); toast(`another device switched to “${m.name}”`); scheduleSolve(); });
  es.addEventListener('presets', async () => { await refreshPresetList(); renderPresetCard(); });
  es.addEventListener('engine', (e) => {
    const m = JSON.parse(e.data);
    toast(`engine code changed (${m.files.map((f) => f.split('/').pop()).join(', ')}): ${S.autoReload !== false ? 're-solving' : 'press Solve'}`, 3500);
    if (S.autoReload !== false && !(S.cur && !S.cur.done)) scheduleSolve(300);
    api('/api/info').then((i) => { S.info.roots = i.roots; computeCode(); });
  });
  es.addEventListener('run', (e) => { const r = JSON.parse(e.data); runs.set(r.name, r); renderRuns(); if (r.status !== 'running') toast(`${r.mode === 'ue' ? 'Unreal' : 'Blender'} run ${r.status}: ${r.name}`); });
  es.addEventListener('note', () => renderInbox());
}

// ------------------------------------------------------------------------------------------------ Params tab
let panel = null;
function computeCode() {
  S.codeVals = {}; S.comments = {};
  for (const leaves of Object.values(S.info.roots)) for (const l of leaves) { S.codeVals[l.k] = l.v; S.comments[l.k] = l.h; }
  S.labels = {};
  for (const L of LAYERS) for (const it of L.items) S.labels[resolveKey(it.k, kind())] = { l: it.l, layer: L.name, u: it.u, s: it.s || 1 };
}
function renderParams() {
  computeCode();
  const tab = $('tab-params'); tab.innerHTML = '';
  const wrap = el('div', { class: 'sectioned' });
  wrap.append(el('section', { class: 'panel', id: 'presetCard' }));
  const layersCard = el('section', { class: 'panel' }, el('h3', {}, el('span', {}, 'Layers ', el('span', { class: 'muted' }, `${S.player} · ${kind()}`))), el('div', { class: 'legend' }, el('b', { class: 'g' }, '•'), ' all players  ', el('b', { class: 'a' }, '•'), ' this player only  ⏱ slow re-solve (grip / hold)  ', el('span', {}, 'hover a name for its meaning')));
  const box = el('div');
  layersCard.append(box);
  wrap.append(layersCard);
  tab.append(wrap);
  renderPresetCard();
  panel?.dispose();
  panel = mountPanel({ container: box, kind: kind(), player: S.player, scope: S.scope, doc: S.doc, code: S.codeVals, comments: S.comments, roots: S.info.roots, onChange: onParam });
  updateDiffChips();
}
function renderPresetCard() {
  const card = $('presetCard'); if (!card) return;
  const locked = S.preset === 'default';
  const nameEl = el('h2', { class: `style-name${locked ? ' locked' : ''}`, title: locked ? 'default = the engine’s code constants (read-only). Change anything to start a new preset.' : 'Click to rename' }, S.doc.label || S.preset);
  if (!locked) nameEl.onclick = () => {
    const input = el('input', { type: 'text', class: 'style-rename', value: S.preset, maxlength: 60, spellcheck: 'false', 'aria-label': 'Preset name' });
    let done = false;
    const finish = async (keep) => { if (done) return; done = true; const to = input.value.trim(); if (keep && to && to !== S.preset) { try { await saveNow(); const r = await api(`/api/presets/${S.preset}/rename`, { method: 'POST', body: JSON.stringify({ to }) }); S.preset = r.name; S.doc.name = r.name; await refreshPresetList(); writeHash(); } catch (e) { toast(e.message); } } renderPresetCard(); };
    input.onkeydown = (e) => { e.stopPropagation(); if (e.key === 'Enter') finish(true); if (e.key === 'Escape') finish(false); };
    input.onblur = () => finish(true);
    nameEl.replaceWith(input); input.focus(); input.select();
  };
  const sel = el('select', { class: 'pick', 'aria-label': 'Preset' }, ...S.info.presets.map((p) => el('option', { value: p.name, selected: p.name === S.preset }, `${p.name}${p.locked ? ' (code constants)' : ` · ${p.overrides}`}`)));
  sel.onchange = async () => { await saveNow(); await setPreset(sel.value); renderParams(); solve(); };
  const opened = structuredClone(S.doc);
  card.replaceChildren(
    el('h3', {}, el('span', {}, 'Preset ', el('span', { class: 'muted' }, 'saved on the server · used by bake.mjs --params active')), el('span', { class: 'save-state' }, '')),
    el('div', { class: 'style-info-head' }, nameEl),
    el('div', { class: 'row' }, sel,
      el('button', { class: 'btn small', title: 'A copy of this preset under a new name', onclick: async () => { const n = prompt('New preset name', `${S.preset === 'default' ? 'tuning' : S.preset}-copy`); if (!n) return; await saveNow(); const r = await api(`/api/presets/${encodeURIComponent(n.toLowerCase().replace(/[^a-z0-9_-]+/g, '-'))}`, { method: 'PUT', body: JSON.stringify({ ...S.doc, label: n, client: CLIENT }) }); await setPreset(r.name); await refreshPresetList(); renderParams(); } }, 'Save as…'),
      el('button', { class: 'btn small', disabled: locked, title: 'Back to the preset as it was when you opened it', onclick: () => { S.doc = structuredClone(opened); panel.sync(S.doc, S.scope); scheduleSave(); scheduleSolve(); } }, 'Reset'),
      el('button', { class: 'btn small', disabled: locked, title: 'Remove every override (= the code constants), keep the name', onclick: () => { if (!confirm('Clear every override in this preset?')) return; S.doc.global = { values: {}, layers: {}, env: {} }; S.doc.players = {}; panel.sync(S.doc, S.scope); scheduleSave(); scheduleSolve(); renderParams(); } }, 'Clear'),
      el('button', { class: 'btn small danger', disabled: locked, onclick: async () => { if (!confirm(`Delete preset “${S.preset}”?`)) return; await api(`/api/presets/${S.preset}`, { method: 'DELETE' }); await refreshPresetList(); await setPreset(S.info.active); renderParams(); solve(); } }, 'Delete')),
    el('div', { class: 'scope' }, el('small', {}, 'Edit for'),
      el('span', { class: 'seg' }, ...[['all', 'All players'], ['player', S.player]].map(([v, l]) => el('button', { 'aria-pressed': String(S.scope === v), onclick: () => { S.scope = v; renderParams(); writeHash(); } }, l)))),
    el('div', { class: 'chips', id: 'diffChips' }),
  );
  updateDiffChips();
}
// overrides vs the code (chips; accent = changed since the previous result)
function diffList() {
  const out = [];
  const add = (scope, src) => {
    for (const [k, v] of Object.entries(src.values || {})) out.push({ scope, k, v, code: S.codeVals[k] });
    for (const [id, on] of Object.entries(src.layers || {})) if (on === false) out.push({ scope, layer: id });
    for (const [n, v] of Object.entries(src.env || {})) if (v) out.push({ scope, env: n });
  };
  add('all', S.doc.global || {});
  for (const [p, src] of Object.entries(S.doc.players || {})) add(p, src);
  return out;
}
function changedSincePrev() {
  const a = S.cur?.eff?.values || {}, b = S.prev?.eff?.values || {};
  return new Set([...new Set([...Object.keys(a), ...Object.keys(b)])].filter((k) => a[k] !== b[k]));
}
function updateDiffChips() {
  const box = $('diffChips');
  const ch = changedSincePrev();
  panel?.highlight(ch);
  if (!box) return;
  const d = diffList();
  box.replaceChildren(...(d.length ? d.slice(0, 40).map((x) => {
    const lab = x.layer ? `${LAYERS.find((L) => L.id === x.layer)?.name || x.layer}: off` : x.env ? `${x.env}` : `${S.labels[x.k]?.l || x.k} ${fmtV(x.v, x.k)}`;
    return el('span', { class: `chip${ch.has(x.k) ? '' : ' g'}`, title: x.k ? `${x.k}: code ${fmtV(x.code, x.k)} → ${fmtV(x.v, x.k)} (${x.scope === 'all' ? 'all players' : x.scope})` : '' }, `${x.scope !== 'all' ? x.scope + ': ' : ''}${lab}`);
  }) : [el('span', { class: 'muted small' }, 'no overrides: the code constants')]));
}
const fmtV = (v, k) => { const L = S.labels[k]; return typeof v === 'number' ? `${+(v * (L?.s || 1)).toPrecision(4)}${L?.u ? ' ' + L.u : ''}` : String(v); };

// ------------------------------------------------------------------------------------------------ Metrics tab
const MET = [
  ['Left hand', [['stop_err_sounding_mm.p95', 'stop error p95', 'mm', -1], ['stop_err_sounding_mm.max', 'stop error max', 'mm', -1], ['frames_with_crossed_fingers', 'crossed-finger frames', '', -1], ['pops.left', 'left pops', '', -1], ['finger_deg_per_frame.p95', 'finger speed p95', '°/f', -1], ['finger_overlap_mm.p95', 'finger overlap p95', 'mm', -1], ['thumb_contact_err_mm.p95', 'thumb contact p95', 'mm', -1], ['skin_into_board_mm.max', 'skin into board max', 'mm', -1]]],
  ['Wrist and hand shape', [['wrist_left_deg.flex.mean', 'L wrist flexion mean', '°', -1], ['wrist_left_deg.flex.p95', 'L wrist flexion p95', '°', -1], ['wrist_left_deg.dev.mean', 'L wrist deviation mean', '°', -1], ['lifted_finger_string_clearance_mm.p50', 'lifted finger clearance p50', 'mm', 0], ['high_position.knuckle_height_mm.mean', 'high pos knuckle height', 'mm', 0], ['high_position.lifted_pip_deg.mean', 'high pos lifted PIP', '°', 0], ['contact_style_angle_err_deg.mean', 'contact angle error', '°', -1], ['contact_from_tip_mm.mean', 'contact behind tip', 'mm', 0]]],
  ['Bow', [['bow_gap_mm.max', 'hair–string gap max', 'mm', -1], ['bow_contact_from_bridge_mm.mean', 'contact from bridge', 'mm', 0], ['bow_sounding_point_err_mm.max', 'sounding point error max', 'mm', -1], ['bow_grip_err_mm.p95', 'bow grip error p95', 'mm', -1], ['wrist_right_deg.flex.mean', 'R wrist flexion mean', '°', -1], ['bow_to_body_mm.p50', 'bow to body p50', 'mm', 0]]],
];
const headline = (res) => res?.done?.metrics?.headline || res?.done?.metrics || null;     // Metrics.summary(): { headline: {...}, worst, ... }
const getP = (o, p) => p.split('.').reduce((a, k) => (a == null ? a : a[k]), o);
function renderMetrics() {
  const tab = $('tab-metrics'); tab.innerHTML = '';
  const wrap = el('div', { class: 'sectioned' });
  const A = headline(S.cur), B = headline(S.prev);
  const card = el('section', { class: 'panel' }, el('h3', {}, el('span', {}, 'Window metrics ', el('span', { class: 'muted' }, `${S.player} ${S.t0}–${S.t1} s`))));
  if (!A) card.append(el('p', {}, S.cur?.draft ? 'Draft results have no metrics: the full solve follows.' : 'Metrics appear when the window is solved.'));
  else {
    const t = el('table', { class: 'mtable' }, el('tr', {}, el('th', {}, ''), el('th', {}, 'now'), el('th', {}, 'before'), el('th', {}, 'Δ')));
    for (const [g, rows] of MET) {
      t.append(el('tr', { class: 'group' }, el('td', { colspan: 4 }, g)));
      for (const [p, l, u, dir] of rows) {
        const a = getP(A, p), b = B ? getP(B, p) : null;
        if (a == null && b == null) continue;
        const d = a != null && b != null ? a - b : null;
        const cls = d == null || dir === 0 || Math.abs(d) < 1e-6 ? '' : (d * dir > 0 ? 'better' : 'worse');
        const f = (x) => (x == null ? '–' : Math.abs(x) >= 100 ? x.toFixed(0) : Math.abs(x) >= 10 ? x.toFixed(1) : x.toFixed(2));
        t.append(el('tr', {}, el('td', { title: p }, `${l}${u ? ' (' + u + ')' : ''}`), el('td', {}, f(a)), el('td', {}, f(b)), el('td', { class: cls }, d == null ? '' : (d > 0 ? '+' : '') + f(d))));
      }
    }
    card.append(t);
  }
  const d = S.cur?.done;
  if (d) card.append(el('div', { class: 'timing' }, `change → first frame ${(S.cur.first / 1000).toFixed(2)} s · window ${(d.server_total_ms / 1000).toFixed(2)} s server · ${d.ms_per_frame} ms/frame${d.planned ? ' · re-planned' : ''}${d.once_hit ? '' : ' · once-solves'}`));
  wrap.append(card);
  const ch = [...changedSincePrev()];
  wrap.append(el('section', { class: 'panel' }, el('h3', {}, 'Changed since “before”'), el('div', { class: 'chips' }, ...(ch.length ? ch.map((k) => el('span', { class: 'chip', title: k }, `${S.labels[k]?.l || k}: ${fmtV(S.prev?.eff?.values?.[k] ?? S.codeVals[k], k)} → ${fmtV(S.cur?.eff?.values?.[k] ?? S.codeVals[k], k)}`)) : [el('span', { class: 'muted small' }, S.prev ? 'same params (code or window changed)' : 'no previous result yet')]))));
  if (A) wrap.append(el('section', { class: 'panel' }, el('h3', {}, 'All metrics (JSON)'), el('details', {}, el('summary', { class: 'small' }, 'show'), el('pre', { class: 'inbox' }, JSON.stringify(S.cur.done.metrics, null, 1)))));
  tab.append(wrap);
}

// ------------------------------------------------------------------------------------------------ notes for agents, prompts
async function openNote(asPrompt) {
  togglePlay(false);
  const dlg = $('noteDlg');
  const shotA = vp.screenshot(), shotB = S.prev && S.ab !== 'A' ? vp.screenshotOf('B') : null;
  let point = null;
  const comment = el('textarea', { placeholder: 'What is wrong / what should change? e.g. “the ring finger hooks at its end joint while lifted; it should stay rounded and higher”' });
  const pointInfo = el('span', { class: 'small muted' }, 'no point');
  const pickBtn = el('button', { class: 'btn small', onclick: () => {
    dlg.close(); $('stage').classList.add('picking'); toast('Click a point on the hand / body / instrument', 2500);
    const h = (e) => { $('view').removeEventListener('pointerdown', h, true); $('stage').classList.remove('picking'); e.stopPropagation(); point = vp.pick(e.clientX, e.clientY); pointInfo.textContent = point ? `${point.what}${point.bone ? ' · ' + point.bone : ''} at ${point.rig_m.join(', ')} m` : 'nothing there'; dlg.showModal(); };
    $('view').addEventListener('pointerdown', h, true);
  } }, 'Click a point');
  const out = el('div');
  const save = async (copy) => {
    const state = currentState();
    const prompt = buildPrompt(comment.value, state, point, null);
    const r = await api('/api/note', { method: 'POST', body: JSON.stringify({ comment: comment.value, state, point, diff: diffList(), metrics: S.cur?.done?.metrics || null, params: S.doc, png: shotA, pngB: shotB, prompt }) });
    const full = buildPrompt(comment.value, state, point, r);
    if (copy) {
      const ok = await copyText(full);
      out.replaceChildren(el('p', {}, ok ? 'Copied to the clipboard. Paste it to an agent.' : 'Copy the text below (this browser does not allow clipboard access here):'), el('textarea', { class: 'prompt', readonly: true }, full));
      if (!ok) out.querySelector('textarea').select();
    } else out.replaceChildren(el('p', {}, `Saved: ${r.dir}`), el('p', { class: 'small' }, 'Pointer added to NOTES_INBOX.md for the agents.'));
    vp.clearPick(); renderInbox();
  };
  dlg.replaceChildren(
    el('h2', {}, asPrompt ? 'Copy prompt for an agent' : 'Note for agents'),
    el('p', {}, `${S.player} · ${scoreShort(S.score)} · ${S.t0}–${S.t1} s · frame ${curFrame()?.info.k ?? '–'} · camera ${S.cam} · preset ${S.preset}`),
    el('img', { src: shotA, alt: 'screenshot' }),
    comment,
    el('div', { class: 'row' }, pickBtn, pointInfo),
    out,
    el('div', { class: 'row' }, el('span', { class: 'spacer' }), el('button', { class: 'btn', onclick: () => { vp.clearPick(); dlg.close(); } }, 'Close'),
      el('button', { class: 'btn', onclick: () => save(false) }, 'Save note'),
      el('button', { class: 'btn primary', onclick: () => save(true) }, 'Save + copy prompt')),
  );
  dlg.showModal(); comment.focus();
}
function currentState() {
  const fr = curFrame();
  return { player: S.player, kind: kind(), score: S.score, t0: S.t0, t1: S.t1, frame: fr?.info.k ?? null, time: fr?.info.t ?? null, camera: S.cam, ab: S.ab, preset: S.preset, url: stateURL(), engineRev: S.info.engineRev,
    frame_state: fr?.info ? { note: fr.info.note, pos: fr.info.pos, string: fr.info.str, thumb: fr.info.thumb, fingers: fr.info.fingers, bow: fr.info.bow, wristL: fr.info.wristL, vib: fr.info.vib } : null };
}
function buildPrompt(comment, st, point, saved) {
  const k0 = Math.round(st.t0 * 30), k1 = Math.round(st.t1 * 30);
  const d = diffList();
  const dl = d.length ? d.map((x) => x.layer ? `  - layer "${LAYERS.find((L) => L.id === x.layer)?.name}" switched OFF (${x.scope === 'all' ? 'all players' : x.scope})` : x.env ? `  - engine switch ${x.env}=1` : `  - ${x.k}: ${fmtV(x.code, x.k)} -> ${fmtV(x.v, x.k)}${S.labels[x.k] ? ` (${S.labels[x.k].layer} › ${S.labels[x.k].l})` : ''}${x.scope !== 'all' ? ` [${x.scope} only]` : ''}`).join('\n') : '  (none: the code constants)';
  const m = headline(S.cur);
  const ml = m ? `stop error p95 ${getP(m, 'stop_err_sounding_mm.p95')} mm (max ${getP(m, 'stop_err_sounding_mm.max')}), crossed-finger frames ${m.frames_with_crossed_fingers}, left pops ${getP(m, 'pops.left')}, L wrist flexion mean ${getP(m, 'wrist_left_deg.flex.mean')}° (p95 ${getP(m, 'wrist_left_deg.flex.p95')}), lifted-finger clearance p50 ${getP(m, 'lifted_finger_string_clearance_mm.p50')} mm, bow gap max ${getP(m, 'bow_gap_mm.max')} mm` : '(not solved)';
  const fs = st.frame_state;
  const fing = fs ? fs.fingers.map((f, i) => `${i + 1}:${f.r}${f.d > 0.5 ? ` down on string ${f.s} at ${f.n} semis` : ` up (d ${f.d})`}`).join(', ') : '';
  const pfile = saved ? saved.files?.params : null;
  return `[fingering-studio note] ${comment || '(no comment)'}

Where: ${st.player} (${st.kind}), score ${st.score}, window ${st.t0}-${st.t1} s (take frames ${k0}-${k1}), frame ${st.frame} (t ${st.time} s), camera ${st.camera}.
${point ? `Clicked: ${point.what}${point.bone ? ` - bone ${point.bone}` : ''} at rig ${point.rig_m.join(', ')} m (UE component ${point.ue_cm.join(', ')} cm).\n` : ''}At that frame: note ${noteName(fs?.note)}, hand position ${fs?.pos}, string ${fs?.string}${fs?.thumb ? ', thumb ' + fs.thumb : ''}; fingers ${fing}; bow ${fs ? `${fs.bow.ph} u ${fs.bow.u} contact ${fs.bow.c}` : ''}${fs?.wristL ? `; left wrist flex/dev ${fs.wristL[0]}/${fs.wristL[1]} deg` : ''}.
Params: preset "${st.preset}" (tools/musician/params/presets/${st.preset}.json); differences from the engine's code constants:
${dl}
Window metrics: ${ml}
${saved ? `Saved note: ${saved.dir} (note.json, shot.png${saved.files?.png_previous ? ', shot_previous.png' : ''}, params.json)\n` : ''}
Reproduce:
  studio: ${st.url}
  bake:   node tools/musician/bake.mjs --player ${st.player} --kind ${st.kind} --score ${st.score} --f0 ${k0} --f1 ${k1} --warm 1 --cache --params ${pfile ? pfile.replace(/\\/g, '/') : st.preset}
  quick:  tools/musician/quick.sh ${st.player} ${st.score} ${st.t0} ${st.t1} -- --params ${pfile ? pfile.replace(/\\/g, '/') : st.preset}
Note: a window is a valid realisation, not a frame-exact replica of the whole take (left-hand path dependence, docs/MUSICIAN.md "Fast iteration"); confirm fixes on the whole take.`;
}
async function copyText(t) {
  try { if (navigator.clipboard && isSecureContext) { await navigator.clipboard.writeText(t); return true; } } catch {}
  try { const ta = el('textarea', { style: 'position:fixed;left:-9999px' }, t); document.body.append(ta); ta.select(); const ok = document.execCommand('copy'); ta.remove(); return ok; } catch { return false; }
}

// ------------------------------------------------------------------------------------------------ Agents tab: notes inbox, runs
const runs = new Map();
function renderAgents() {
  const tab = $('tab-agents'); tab.innerHTML = '';
  const wrap = el('div', { class: 'sectioned' });
  wrap.append(el('section', { class: 'panel' }, el('h3', {}, 'Talk to the agents'),
    el('p', {}, '“Note for agents” saves this exact state (player, score, window, frame, camera, params diff, metrics, screenshot, your comment, a clicked point) and adds a line to NOTES_INBOX.md, which the [motion] and [brain] agents read. “Copy prompt” also puts a ready-to-paste brief on the clipboard.'),
    el('div', { class: 'row' }, el('button', { class: 'btn primary small', onclick: () => openNote(false) }, 'Note for agents'), el('button', { class: 'btn small', onclick: () => openNote(true) }, 'Copy prompt'), el('button', { class: 'btn small', onclick: async () => { const ok = await copyText(stateURL()); toast(ok ? 'link copied' : stateURL(), 4000); } }, 'Copy link')),
    el('div', { class: 'inbox', id: 'inbox' }, '…')));
  wrap.append(el('section', { class: 'panel' }, el('h3', {}, 'Send to Unreal / Blender'),
    el('p', {}, 'Bakes this window with the current params (bake.mjs --params) and renders it in the background: Unreal = the hands-lab quick render (handslab.ps1 -Project lab -Quick, LeftHand + Fingerboard, 960×540, takes the GPU lock), Blender = QA views. The video shows here when done.'),
    el('div', { class: 'row' }, el('button', { class: 'btn small', onclick: () => startRun('ue') }, 'Send to Unreal'), el('button', { class: 'btn small', onclick: () => startRun('blender') }, 'Blender QA')),
    el('div', { id: 'runs' })));
  tab.append(wrap);
  renderInbox(); api('/api/runs').then((r) => { for (const x of r.runs) runs.set(x.name, x); renderRuns(); });
}
async function renderInbox() { const b = $('inbox'); if (!b) return; const r = await api('/api/notes'); b.textContent = r.lines.length ? r.lines.slice(-12).join('\n') : `No notes yet. Inbox: ${r.inbox}`; }
async function startRun(mode) { await saveNow(); const r = await api('/api/run', { method: 'POST', body: JSON.stringify({ player: S.player, score: S.score, t0: S.t0, t1: S.t1, mode, params: S.doc }) }); runs.set(r.name, r); renderRuns(); toast(`${mode === 'ue' ? 'Unreal' : 'Blender'} run started: ${r.name}`); }
function renderRuns() {
  const b = $('runs'); if (!b) return;
  b.replaceChildren(...[...runs.values()].reverse().slice(0, 8).map((r) => el('div', { class: 'run' },
    el('div', {}, el('span', { class: `st ${r.status}` }, r.status), ` · ${r.mode === 'ue' ? 'Unreal' : 'Blender'} · ${r.player} ${r.t0}–${r.t1} s${r.ms ? ` · ${(r.ms / 1000).toFixed(0)} s` : ''}`),
    el('div', { class: 'small muted' }, r.out),
    ...(r.videos || []).slice(0, 3).map((v) => el('video', { src: `/api/video?file=${encodeURIComponent(v)}`, controls: true, playsinline: true, muted: true, loop: true })),
    r.status === 'failed' && r.tail ? el('pre', { class: 'inbox' }, r.tail) : null)));
}

// ------------------------------------------------------------------------------------------------ View tab
function renderView() {
  const tab = $('tab-view'); tab.innerHTML = '';
  const wrap = el('div', { class: 'sectioned' });
  const tog = (label, get, set) => { const i = el('input', { type: 'checkbox' }); i.checked = get(); i.onchange = () => set(i.checked); return el('label', { class: 'row small' }, i, label); };
  wrap.append(el('section', { class: 'panel' }, el('h3', {}, 'Viewport'),
    tog('Overlays: finger contacts (dots, bright = pressing), planned stops (rings), pressed strings, bow contact', () => vp.showOverlays, (v) => { vp.showOverlays = v; showFrame(); }),
    tog('Re-solve automatically when an agent changes the engine code', () => S.autoReload !== false, (v) => { S.autoReload = v; }),
    tog('Clip in front of the target (close-up cameras: anything nearer the camera than 15 cm before the target is cut away)', () => vp.clipNear, (v) => { vp.clipNear = v; localStorage.setItem('studio:clip', v ? '1' : '0'); showFrame(); }),
    tog('Hide the right arm and the bow (key h): a clear view of the left hand', () => vp.hideRightArm, (v) => { vp.setHideRightArm(v); localStorage.setItem('studio:hideArm', v ? '1' : '0'); }),
    el('div', { class: 'small muted', id: 'camInfo' }),
    el('p', {}, 'Cameras follow the hands-lab presets (tools/musician/unreal/handslab.json: targets, offsets, focal lengths, smoothing) and, like the lab, choose each close-up’s direction per window so the target stays visible past the arms, the bow and the neck. Drag to orbit (switches to Free). Keys: space play, ← → frame, 1–8 cameras, b before/now, s split, h hide right arm, Enter solve.')));
  setTimeout(renderCamInfo);
  const dir = el('input', { class: 'pick', style: 'max-width:100%;width:100%', placeholder: 'T:/unreal/musician/motion/bake/musicians_r10f', value: localStorage.getItem('studio:bakeDir') || 'T:/unreal/musician/motion/bake/musicians_r10f' });
  const lab = el('input', { class: 'pick', style: 'width:140px', value: S.player === 'cellist' ? 'cello' : S.player });
  wrap.append(el('section', { class: 'panel' }, el('h3', {}, 'Compare with a bake'),
    el('p', {}, 'Load an existing bake (e.g. the whole take of the current round) as “Before”, at the same take frames as this window. Uses the bake’s anim JSON (Unreal local transforms) converted back to the rig frame.'),
    el('div', { class: 'row' }, dir), el('div', { class: 'row' }, el('span', { class: 'small muted' }, 'label'), lab, el('button', { class: 'btn small', onclick: () => { localStorage.setItem('studio:bakeDir', dir.value); loadBakeAsB(dir.value, lab.value); } }, 'Load as Before'))));
  tab.append(wrap);
}
// which offset rotation each preset chose and how often it sees its target (hl_cams-style visibility search)
function renderCamInfo() {
  const box = $('camInfo'); if (!box || !vp.camReport) return;
  box.textContent = 'Camera choice for this window: ' + Object.entries(vp.camReport).filter(([, r]) => r.visible != null).map(([n, r]) => `${n} ${r.yaw || r.pitch ? `turned ${r.yaw}° / ${r.pitch}°` : 'as configured'}, target visible ${Math.round(r.visible * 100)} %`).join(' · ');
}
// a bake's anim JSON (UE locals, cm, quat xyzw) -> rig-frame world matrices per frame (rig.js: UE = (x,-y,z) x 100, quat (-x,y,-z,w))
async function loadBakeAsB(dir, label) {
  try {
    setStatus('loading bake…', true);
    const [anim, props] = await Promise.all([fetch(`/api/bake?dir=${encodeURIComponent(dir)}&label=${encodeURIComponent(label)}`).then((r) => r.json()), fetch(`/api/bake?dir=${encodeURIComponent(dir)}&label=${encodeURIComponent(label)}&part=props`).then((r) => r.json())]);
    const t0b = props.audio_t0 || 0, rig = S.rig, NB = rig.bones.length;
    const qm = (q) => { const [x, y, z, w] = [-q[0], q[1], -q[2], q[3]]; return [1 - 2 * (y * y + z * z), 2 * (x * y + z * w), 2 * (x * z - y * w), 2 * (x * y - z * w), 1 - 2 * (x * x + z * z), 2 * (y * z + x * w), 2 * (x * z + y * w), 2 * (y * z - x * w), 1 - 2 * (x * x + y * y)]; };   // column-major
    const mul = (A, B) => { const C = new Array(9); for (let c = 0; c < 3; c++) for (let r = 0; r < 3; r++) C[c * 3 + r] = A[r] * B[c * 3] + A[3 + r] * B[c * 3 + 1] + A[6 + r] * B[c * 3 + 2]; return C; };
    const mv = (A, v) => [A[0] * v[0] + A[3] * v[1] + A[6] * v[2], A[1] * v[0] + A[4] * v[1] + A[7] * v[2], A[2] * v[0] + A[5] * v[1] + A[8] * v[2]];
    const tmv = (A, v) => [A[0] * v[0] + A[1] * v[1] + A[2] * v[2], A[3] * v[0] + A[4] * v[1] + A[5] * v[2], A[6] * v[0] + A[7] * v[1] + A[8] * v[2]];
    const tm = (A, B) => { const C = new Array(9); for (let c = 0; c < 3; c++) for (let r = 0; r < 3; r++) C[c * 3 + r] = A[r * 3] * B[c * 3] + A[r * 3 + 1] * B[c * 3 + 1] + A[r * 3 + 2] * B[c * 3 + 2]; return C; };
    const restW = rig.bones.map((b) => ({ R: [b.R[0][0], b.R[1][0], b.R[2][0], b.R[0][1], b.R[1][1], b.R[2][1], b.R[0][2], b.R[1][2], b.R[2][2]], p: b.t }));
    const idx = rig.index;
    const res = { frames: [], byK: new Map(), done: { metrics: null }, draft: false, player: S.player, eff: { values: {} }, bake: dir };
    for (let i = 0; i < anim.frames; i++) {
      const k = Math.round((t0b + i / anim.fps) * 30);
      const W = new Array(NB);
      const data = new Float32Array(NB * 12 + 24);
      for (let bi = 0; bi < NB; bi++) {
        const b = rig.bones[bi], par = b.p != null ? idx[b.p] : null, key = anim.bones[b.n];
        let lR, lp;
        if (key) { lR = qm(key.q[i]); const p = key.p[i]; lp = [p[0] / 100, -p[1] / 100, p[2] / 100]; }
        else if (par != null) { lR = tm(restW[par].R, restW[bi].R); lp = tmv(restW[par].R, restW[bi].p.map((x, j) => x - restW[par].p[j])); }
        else { lR = restW[bi].R; lp = restW[bi].p; }
        W[bi] = par != null && W[par] ? { R: mul(W[par].R, lR), p: mv(W[par].R, lp).map((x, j) => x + W[par].p[j]) } : { R: lR, p: lp };
        data.set([...W[bi].R, ...W[bi].p], bi * 12);
      }
      // props: if_to_component / bf_to_component (column-major 4x4, IF/BF m -> component cm, with the y mirror) -> rig
      const prop = (m) => { if (!m) return null; const S3 = [m[0], -m[1], m[2], m[4], -m[5], m[6], m[8], -m[9], m[10]].map((x) => x / 100); return [...S3, m[12] / 100, -m[13] / 100, m[14] / 100]; };
      const pi = prop(props.props.instrument.if_to_component[i]), pb = prop(props.props.bow.bf_to_component?.[i]);
      if (pi) data.set(pi, NB * 12); if (pb) data.set(pb, NB * 12 + 12); else data[NB * 12 + 12] = NaN;
      res.byK.set(k, res.frames.length);
      res.frames.push({ info: { k, t: k / 30, fingers: [], bow: {} }, data });
    }
    S.prev = res; setAB(S.ab === 'A' ? 'split' : S.ab); setStatus(`Before = bake ${dir.split('/').pop()} (${label}, ${anim.frames} frames)`);
  } catch (e) { setStatus(`could not load the bake: ${e.message}`, false, true); }
}

// ------------------------------------------------------------------------------------------------ boot (last: every const above is initialised)
async function boot() {
  readHash();
  S.info = await api('/api/info');
  vp.setCams(S.info.cams);
  for (const p of S.info.players) $('player').append(el('option', { value: p.name }, `${p.name} · ${p.kind}`));
  $('player').value = S.player;
  await setPreset(S.wantPreset && S.info.presets.some((p) => p.name === S.wantPreset) ? S.wantPreset : S.info.active, false);
  fillScores();
  $('t0').value = S.t0; $('t1').value = S.t1;
  setupTabs(); setupSplitter(); setupTimeline(); setupToolbar(); setupEvents(); setupKeys();
  await loadPlayer();
  renderParams(); renderAgents(); renderView(); renderMetrics();
  solve();
  requestAnimationFrame(loop);
}
boot().catch((e) => { console.error(e); setStatus(`start failed: ${e.message}`, false, true); });

// window.studio.sheet(['LeftHand', ...]) -> a PNG data URL with the given cameras at the current frame, 2 x 2 (checks, agents)
window.studio.sheet = async (cams = ['LeftHand', 'Fingerboard', 'LeftHandThumb', 'Wide'], W = 480, H = 300) => {
  const c = document.createElement('canvas'); c.width = W * 2; c.height = H * Math.ceil(cams.length / 2);
  const g = c.getContext('2d'); const was = S.cam;
  for (let i = 0; i < cams.length; i++) {
    setCam(cams[i]); await new Promise((r) => setTimeout(r, 60));
    const img = new Image(); img.src = vp.screenshot(); await img.decode();
    const x = (i % 2) * W, y = Math.floor(i / 2) * H, s = Math.max(W / img.width, H / img.height);
    g.save(); g.beginPath(); g.rect(x, y, W, H); g.clip(); g.drawImage(img, x + (W - img.width * s) / 2, y + (H - img.height * s) / 2, img.width * s, img.height * s); g.restore();
    g.fillStyle = 'rgba(255,255,255,.85)'; g.fillRect(x, y, 250, 22); g.fillStyle = '#333'; g.font = '14px sans-serif'; g.fillText(`${S.player} ${cams[i]} f${S.k}`, x + 6, y + 16);
  }
  setCam(was);
  return c.toDataURL('image/png');
};

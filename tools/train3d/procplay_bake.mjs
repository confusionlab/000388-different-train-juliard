// Headless bake of the procedural playing engine (src/train/procplay.js): the single source of the animation for Unreal.
//
//   node tools/train3d/procplay_bake.mjs [--url http://localhost:3880/train.html] [--params params.json] [--out T:/dt-work/quartet3d/procplay/bake]
//        [--frames 1700] [--players a,b] [--live 40]
//
// Headless Chrome opens the web scene in procedural mode (the very code the browser and the Quest run), takes the parameter
// object (--params: a file saved with the panel's Download JSON; default: the defaults), and for every source frame k
// (segment time k x 1001 / 30000 s, the clip and Unreal key k) calls procplay.update(t) and reads every bone's local
// transform (three.js / glTF frame of the character GLBs: position m, quaternion xyzw). Per player it writes
//   <out>/<player>.json  { player, fps, frames, params, notes, bones: [names], parents: [names], p: {bone: [[x,y,z] per frame] | [x,y,z]},
//                          q: {bone: [[x,y,z,w] per frame]} }          (constant positions stored once)
//   <out>/<player>_clipcheck.json   the captured clip (<player>_play) at a few frames, for checking the Blender conversion
// and <out>/bake_report.json: bake vs live (the page's own per-frame update at the same times, --live random frames:
// the largest joint rotation difference), timings.
// Post-layers (applied after the procedural pose every frame, in the bake as live; e.g. the train-motion passenger response):
//   --post auto (default) | none | <adapter.js>. auto: every entry of window.__bakePostLayers and q3d.postLayers, plus
//   q3d.trainshake if the scene has it. A layer is a function (t, ctx) or an object { name, apply(t, ctx), carBody?(t) }; ctx =
//   { q3d, procplay, players, params, frame }. carBody(t) -> { p: [x, y, z], q: [x, y, z, w] } (coach frame) is written per frame
//   to <out>/car_body.json. An adapter file is evaluated in the page before the bake and may push layers onto
//   window.__bakePostLayers (so a layer's own call signature, e.g. applyTrainShake(pose, t, params), is bridged in 3 lines).
// Next: blender --background --python tools/unreal/blender_procplay_keys.py (keys the *_anim.blend armatures) -> dt.ps1 export
// -Clip procplay -> build -> render; and tools/unreal/metahuman/bl_retarget.py --action <player>_procplay for the MetaHuman.
import { chromium } from 'playwright';
import fs from 'fs';
import path from 'path';

const argv = process.argv.slice(2);
const opt = (k, d) => { const i = argv.indexOf(k); return i >= 0 ? argv[i + 1] : d; };
const URL = opt('--url', 'http://localhost:3880/train.html');
const OUT = opt('--out', 'T:/dt-work/quartet3d/procplay/bake');
const FRAMES = +opt('--frames', 1700);
const NLIVE = +opt('--live', 40);
const params = opt('--params', null) ? JSON.parse(fs.readFileSync(opt('--params'), 'utf8')) : null;
const only = opt('--players', null)?.split(',') || null;
const POST = opt('--post', 'auto');
fs.mkdirSync(OUT, { recursive: true });
const T0 = Date.now();
const log = (...a) => console.log(`[bake ${((Date.now() - T0) / 1000).toFixed(1)}s]`, ...a);

const b = await chromium.launch({ channel: 'chrome', args: ['--ignore-gpu-blocklist', '--use-angle=d3d11', '--autoplay-policy=no-user-gesture-required'] });
const p = await b.newPage({ viewport: { width: 640, height: 400 } });
const errs = []; p.on('pageerror', (e) => errs.push(String(e))); p.on('console', (m) => (m.type() === 'error') && errs.push(m.text().slice(0, 300)));
// (a Vite HMR reload from another session's edit would restart the page mid-bake: stub its socket)
await p.addInitScript(() => { const W = window.WebSocket; window.WebSocket = function (u, pr) { if (/vite|hmr|\?token=/.test(String(u)) || /vite-hmr/.test(String(pr))) return { addEventListener() {}, removeEventListener() {}, send() {}, close() {}, readyState: 3 }; return new W(u, pr); }; window.WebSocket.prototype = W.prototype; });
// (--post none: the live train-motion layer off as well, so the bake-vs-live check compares the same thing)
await p.goto(`${URL}?quartet=3d&lens=0&anim=procedural${POST === 'none' ? '&shake=0' : ''}`);
await p.waitForFunction(() => window.__train && window.__train.loaded && window.__train.q3d.ready, null, { timeout: 300000 });
await new Promise((r) => setTimeout(r, 1500));
const info = await p.evaluate((params) => {
  const T = window.__train, q = T.q3d, pp = q.procplay;
  T.media().pause();
  if (params) { pp.reset(); pp.importParams(params); }
  pp.params.enabled = true;
  return { players: pp.players, fps: q.meta.fps, params: pp.exportParams(), T: pp.T };
}, params);
log('players', info.players.join(','), 'segment', info.T.toFixed(3), 's');
if (POST !== 'none' && POST !== 'auto') await p.evaluate(fs.readFileSync(POST, 'utf8'));
const postInfo = await p.evaluate((POST) => {
  const q = window.__train.q3d;
  const L = POST === 'none' ? [] : [...(window.__bakePostLayers || []), ...(q.postLayers || [])];
  const ts = q.trainshake;
  if (POST !== 'none' && ts && !L.includes(ts)) L.push(ts);
  window.__bakeLayers = L;
  return L.map((x) => x.name || (typeof x === 'function' ? x.name || 'fn' : 'layer'));
}, POST);
log('post-layers', postInfo.length ? postInfo.join(',') : 'none');
const players = only || info.players;
const report = { url: URL, frames: FRAMES, fps: info.fps, params: info.params, players: {}, errors: errs };

// one pass over all frames: bones of every player, chunked so the page never holds everything twice
const CH = 100;
const store = {};
for (const name of players) store[name] = null;
for (let f0 = 0; f0 < FRAMES; f0 += CH) {
  const chunk = await p.evaluate(({ f0, n, players }) => {
    const q = window.__train.q3d, pp = q.procplay, fps = q.meta.fps[0] / q.meta.fps[1];
    const out = {};
    const bones = {};
    for (const name of players) { const pl = pp._players.find((x) => x.name === name); const list = []; pl.root.traverse((o) => { if (o.isBone) list.push(o); }); bones[name] = list; out[name] = { names: list.map((o) => o.name), parents: list.map((o) => (o.parent && o.parent.isBone ? o.parent.name : null)), p: [], q: [] }; }
    const layers = window.__bakeLayers || [];
    const car = (window.__bakeCar ||= []);
    for (let f = f0; f < f0 + n; f++) {
      pp.update(f / fps);
      // post-layers after the pose (as the live update applies them last), then their car-body transform if they have one
      const ctx = { q3d: q, procplay: pp, players: pp._players, params: pp.params, frame: f };
      let cb = null;
      for (const L of layers) {
        if (typeof L === 'function') L(f / fps, ctx);
        else { (L.apply || L.update)?.call(L, f / fps, ctx); const c = (L.carBody || L.getCarBody)?.call(L, f / fps, ctx); if (c) cb = c; }
      }
      if (cb) car[f] = { p: Array.from(cb.p || cb.position || [0, 0, 0]), q: Array.from(cb.q || cb.quaternion || [0, 0, 0, 1]) };
      for (const name of players) {
        const P = [], Q = [];
        for (const o of bones[name]) { P.push(+o.position.x.toFixed(6), +o.position.y.toFixed(6), +o.position.z.toFixed(6)); Q.push(+o.quaternion.x.toFixed(7), +o.quaternion.y.toFixed(7), +o.quaternion.z.toFixed(7), +o.quaternion.w.toFixed(7)); }
        out[name].p.push(P); out[name].q.push(Q);
      }
    }
    return out;
  }, { f0, n: Math.min(CH, FRAMES - f0), players });
  for (const name of players) {
    const c = chunk[name];
    if (!store[name]) store[name] = { names: c.names, parents: c.parents, p: [], q: [] };
    store[name].p.push(...c.p); store[name].q.push(...c.q);
  }
  if ((f0 / CH) % 4 === 0) log('frames', f0 + CH);
}
// write per player: per-bone tracks, constant positions once
for (const name of players) {
  const S = store[name], nb = S.names.length;
  const P = {}, Q = {};
  for (let j = 0; j < nb; j++) {
    const n = S.names[j];
    const pj = S.p.map((r) => [r[j * 3], r[j * 3 + 1], r[j * 3 + 2]]), qj = [];
    let prev = null;
    for (const r of S.q) { let v = [r[j * 4], r[j * 4 + 1], r[j * 4 + 2], r[j * 4 + 3]]; const nv = Math.hypot(...v); v = v.map((x) => +(x / nv).toFixed(7)); if (prev && v[0] * prev[0] + v[1] * prev[1] + v[2] * prev[2] + v[3] * prev[3] < 0) v = v.map((x) => -x); qj.push(v); prev = v; }
    const varies = pj.some((v) => Math.abs(v[0] - pj[0][0]) + Math.abs(v[1] - pj[0][1]) + Math.abs(v[2] - pj[0][2]) > 1e-6);
    P[n] = varies ? pj : pj[0]; Q[n] = qj;
  }
  const file = path.join(OUT, `${name}.json`);
  fs.writeFileSync(file, JSON.stringify({ player: name, fps: info.fps, frames: FRAMES, key_time: 'segment s = k * fps[1] / fps[0]', frame: 'three.js / glTF bone locals of the character GLB (m, quaternion xyzw)', params: info.params, bones: S.names, parents: S.parents, p: P, q: Q }));
  report.players[name] = { bones: nb, file, mb: +(fs.statSync(file).size / 1e6).toFixed(2) };
  log('wrote', file, report.players[name].mb, 'MB');
}
// the car-body track, when a post-layer provides one
const carTrack = await p.evaluate(() => window.__bakeCar || []);
if (carTrack.filter(Boolean).length) {
  fs.writeFileSync(path.join(OUT, 'car_body.json'), JSON.stringify({ fps: info.fps, frames: FRAMES, frame: 'coach (three.js scene) frame: p m, q xyzw', p: carTrack.map((c) => c?.p || null), q: carTrack.map((c) => c?.q || null) }));
  report.car_body = { frames: carTrack.filter(Boolean).length, file: path.join(OUT, 'car_body.json') };
}
report.post_layers = postInfo;
// the captured clip at a few frames (for the Blender conversion check): the mixers alone, clip time = k / 30
const CLIPF = [100, 700, 1300];
const clip = await p.evaluate(({ players, CLIPF }) => {
  const q = window.__train.q3d, out = {};
  for (const name of players) {
    const P = q.players.find((x) => x.name === name), list = []; P.root.traverse((o) => { if (o.isBone) list.push(o); });
    const tracked = new Set(P.clip.tracks.map((t) => t.name.split('.')[0]));
    out[name] = { frames: CLIPF, names: list.filter((o) => tracked.has(o.name)).map((o) => o.name), p: [], q: [] };
    for (const f of CLIPF) {
      P.mixer.setTime(f / 30);
      const sel = list.filter((o) => tracked.has(o.name));
      out[name].p.push(sel.map((o) => [o.position.x, o.position.y, o.position.z])); out[name].q.push(sel.map((o) => [o.quaternion.x, o.quaternion.y, o.quaternion.z, o.quaternion.w]));
    }
  }
  return out;
}, { players, CLIPF });
for (const name of players) fs.writeFileSync(path.join(OUT, `${name}_clipcheck.json`), JSON.stringify({ player: name, clip: `${name}_play`, ...clip[name] }));
// bake vs live: the page's own update loop (segment time from the audio clock), random frames
const live = await p.evaluate(async ({ players, NLIVE, FRAMES }) => {
  const T = window.__train, q = T.q3d, pp = q.procplay, a = T.media(), fps = q.meta.fps[0] / q.meta.fps[1];
  const raf = () => new Promise((r) => requestAnimationFrame(() => r()));
  const res = [];
  let seed = 7; const rnd = () => { seed = (seed * 16807) % 2147483647; return seed / 2147483647; };
  for (let i = 0; i < NLIVE; i++) {
    const f = Math.floor(rnd() * (FRAMES - 1));
    a.currentTime = f / fps;
    await raf(); await raf(); await raf();
    const row = { f, t: a.currentTime, players: {} };
    for (const name of players) {
      const pl = pp._players.find((x) => x.name === name), Q = [];
      pl.root.traverse((o) => { if (o.isBone) Q.push([o.quaternion.x, o.quaternion.y, o.quaternion.z, o.quaternion.w]); });
      row.players[name] = Q;
    }
    res.push(row);
  }
  return res;
}, { players, NLIVE, FRAMES });
// rotation angle between two (not necessarily exactly unit) quaternions: 2 atan2(|vector part of a^-1 b|, |scalar part|)
const ang = (a, b) => {
  const na = Math.hypot(...a), nb = Math.hypot(...b), [ax, ay, az, aw] = a.map((x) => x / na), [bx, by, bz, bw] = b.map((x) => x / nb);
  const w = aw * bw + ax * bx + ay * by + az * bz, x = aw * bx - ax * bw - ay * bz + az * by, y = aw * by + ax * bz - ay * bw - az * bx, z = aw * bz - ax * by + ay * bx - az * bw;
  return 2 * Math.atan2(Math.hypot(x, y, z), Math.abs(w)) * 180 / Math.PI;
};
for (const name of players) {
  const S = store[name]; let worst = 0, sum = 0, n = 0, wb = '';
  for (const row of live) {
    const Lq = row.players[name], Bq = S.q[row.f];
    for (let j = 0; j < Lq.length; j++) { const e = ang(Lq[j], [Bq[j * 4], Bq[j * 4 + 1], Bq[j * 4 + 2], Bq[j * 4 + 3]]); sum += e; n++; if (e > worst) { worst = e; wb = `${S.names[j]} @${row.f}`; } }
  }
  report.players[name].bake_vs_live_deg = { max: +worst.toFixed(4), mean: +(sum / n).toFixed(5), worst: wb, frames: live.length, audio_clock_dt_ms: +(Math.max(...live.map((r) => Math.abs(r.t - r.f * info.fps[1] / info.fps[0]))) * 1000).toFixed(3) };
}
report.errors = errs; report.seconds = (Date.now() - T0) / 1000;
fs.writeFileSync(path.join(OUT, 'bake_report.json'), JSON.stringify(report, null, 1));
log('bake vs live', JSON.stringify(Object.fromEntries(Object.entries(report.players).map(([k, v]) => [k, v.bake_vs_live_deg]))));
if (errs.length) log('page errors', errs.slice(0, 3));
await b.close();

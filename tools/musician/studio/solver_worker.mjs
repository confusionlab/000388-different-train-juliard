// fingering-studio solver: one worker thread per player, the engine warm in memory (tools/musician/studio/server.mjs starts it).
// A solve = the bake.mjs window loop (same Performer options, same priming of frame 0, same warm-up), with the params applied
// through tools/musician/params/apply.mjs, streaming every frame to the main thread as it is computed.
//
// Kept warm between solves: the engine modules, rig, skin, instrument points, specs, base anim, the metrics worker, the brain's
// tracks per brain-params key (re-planned only when a brain parameter or the score changes) and the once-per-take solves (grip
// table, holds: once_cache.mjs with the studio's own key, which only covers what those solves read - see ONCE_ROOTS in schema.mjs).
// Engine source edits: the server restarts this worker (ES modules cannot be re-imported), the disk once-cache survives it.
import fs from 'node:fs';
import path from 'node:path';
import crypto from 'node:crypto';
import v8 from 'node:v8';
import { parentPort, workerData } from 'node:worker_threads';
import { pathToFileURL } from 'node:url';

const { player, kind, repo, cacheDir, gen } = workerData;
const R = (p) => pathToFileURL(path.join(repo, p)).href;
const T_START = Date.now();
const { Rig } = await import(R('src/musician/motion/rig.js'));
const { loadSpec } = await import(R('src/musician/motion/spec.js'));
const { Performer } = await import(R('src/musician/motion/performer.js'));
const { Skin, PointCloud } = await import(R('src/musician/motion/collide.js'));
const { forBake } = await import(R('src/musician/tracks.js'));
const ap = await import(R('tools/musician/params/apply.mjs'));
const { ONCE_ROOTS } = await import(R('tools/musician/params/schema.mjs'));
const onceCache = await import(R('tools/musician/fast/once_cache.mjs'));
const metricsPipe = await import(R('tools/musician/fast/metrics_pipe.mjs'));
await ap.loadRoots(repo);

const rigPath = path.join(repo, `tools/musician/rigs/${player}.json`);
const skinPath = rigPath.replace(/\.json$/, '_skin.json');
const ptsPath = path.join(repo, `tools/musician/motion_data/${kind}_points.json`);
const basePath = `T:/unreal/metahuman/anim/${player}_body_anim.json`;
const rig = new Rig(JSON.parse(fs.readFileSync(rigPath, 'utf8')));
const baseAnim = JSON.parse(fs.readFileSync(basePath, 'utf8'));
const specs = loadSpec(kind);
const skin = fs.existsSync(skinPath) ? new Skin(rig, JSON.parse(fs.readFileSync(skinPath, 'utf8'))) : null;
const cloud = fs.existsSync(ptsPath) ? (() => { const j = JSON.parse(fs.readFileSync(ptsPath, 'utf8')); return new PointCloud(j.pts, j.nrm); })() : null;
const MW = await metricsPipe.start({ rigPath, kind, skinPath, ptsPath });
const boneNames = rig.bones.map((b) => b.name);
const NB = boneNames.length;
const fps = 30;
const tracksCache = new Map();     // brainKey -> forBake result
const sha = (s) => crypto.createHash('sha1').update(s).digest('hex');

// the engine sources the once-per-take solves can depend on (everything but the left hand, metrics, contacts and the brain)
function onceSrcHash() {
  const h = crypto.createHash('sha1');
  const dir = path.join(repo, 'src/musician/motion');
  for (const f of fs.readdirSync(dir).sort()) if (f.endsWith('.js') && !['lefthand.js', 'metrics.js', 'contacts.js', 'demo_state.js'].includes(f)) h.update(f).update(fs.readFileSync(path.join(dir, f)));
  for (const f of ['src/musician/instrument.js', 'src/train/procplay_rigs.js']) h.update(f).update(fs.readFileSync(path.join(repo, f)));
  return h.digest('hex');
}
const SRC_ONCE = onceSrcHash();
const LH_ONCE = ['_hfTab'];        // left-hand fields once_cache.mjs stores (LH_FIELDS there)
const LH_SRC = () => sha(fs.readFileSync(path.join(repo, 'src/musician/motion/lefthand.js')));

parentPort.postMessage({ type: 'ready', player, kind, ms: Date.now() - T_START, bones: NB });

let busy = Promise.resolve();
parentPort.on('message', (m) => { if (m.type === 'solve') busy = busy.then(() => solve(m)).catch((e) => parentPort.postMessage({ type: 'error', job: m.job, message: e.stack || String(e) })); });

const cancelled = (m) => Atomics.load(gen, 0) !== m.gen;

async function solve(m) {
  const T0 = Date.now();
  if (cancelled(m)) return parentPort.postMessage({ type: 'cancelled', job: m.job });
  // 1. params
  ap.reset();
  const bad = ap.applyValues(m.values || {});
  // 2. brain (re-plan only if a brain param or the score changed)
  const scoreAbs = path.resolve(repo, m.score);
  const brainKey = sha(JSON.stringify([m.brainValues, scoreAbs, fs.statSync(scoreAbs).mtimeMs]));
  let fb = tracksCache.get(brainKey), planned = false;
  if (!fb) {
    fb = await forBake({ player, kind, spec: specs.spec.provisional ? null : specs.spec, bow: specs.bow.provisional ? null : specs.bow, argv: ['--score', scoreAbs] });
    tracksCache.set(brainKey, fb); planned = true;
    if (tracksCache.size > 4) tracksCache.delete(tracksCache.keys().next().value);
  }
  const tPlan = Date.now();
  const stateFn = (t) => fb.stateFn(t);
  const nF = Math.floor(fb.duration * fps) + 1;
  const k0 = Math.max(0, Math.min(nF - 1, Math.round(m.t0 * fps))), k1 = Math.max(k0, Math.min(nF - 1, Math.round(m.t1 * fps)));
  const stride = m.draft ? 2 : 1;
  const kW = Math.max(0, k0 - Math.round((m.draft ? Math.min(m.warm, 0.3) : m.warm) * fps));
  // 3. engine instance + once-per-take solves
  const P = new Performer(rig, kind, specs, baseAnim, { baseFrame: 200, skin, cloud, basePose: null, carryHold: false });
  const onceKey = sha(JSON.stringify(['studio-once-1', SRC_ONCE, player, kind, scoreAbs, fs.statSync(scoreAbs).mtimeMs, m.onceValues, m.env]));
  const once = await onceCache.attach(P, { repo, argv: [], files: [], dir: cacheDir, key: onceKey });
  // the left hand's once-per-take table (lefthand.js hfBuild, motion round 8, stored by once_cache in snap.lh) depends on the left
  // hand's style and source, which the once key above leaves out on purpose: keep it under its own key, else let the engine rebuild it
  const lhKey = sha(JSON.stringify(['studio-lh-1', onceKey, LH_SRC(), m.lhValues]));
  for (const f of LH_ONCE) {
    const file = path.join(cacheDir, `lh_${f}_${lhKey}.v8`);
    if (fs.existsSync(file)) { try { P.lh[f] = v8.deserialize(fs.readFileSync(file)); continue; } catch {} }
    delete P.lh[f];
  }
  const saveLh = () => { for (const f of LH_ONCE) { const file = path.join(cacheDir, `lh_${f}_${lhKey}.v8`); if (P.lh[f] && !fs.existsSync(file)) { try { fs.writeFileSync(file, v8.serialize(P.lh[f])); } catch {} } } };
  parentPort.postMessage({ type: 'start', job: m.job, k0, k1, kW, stride, nF, duration: fb.duration, audio: fb.audio, scorePlayer: fb.scorePlayer, planned, plan_ms: tPlan - T0, once_hit: once.hit, unknown: bad });
  const tOnce0 = Date.now();
  if (kW > 0) { P.frame(stateFn(0), 0, stateFn); once.save(); }
  const metrics = m.draft ? null : MW.create(), warmMetrics = m.draft ? null : MW.create();
  let first = null, nOut = 0;
  for (let k = kW; k <= k1; k += stride) {
    if (cancelled(m)) return parentPort.postMessage({ type: 'cancelled', job: m.job, at: k });
    const t = k / fps;
    const S = stateFn(t);
    const fr = P.frame(S, t, stateFn);
    if (k === kW) once.save();
    if (metrics) {
      if (k < k0) { if (k >= k0 - 2) warmMetrics.add(k, t, S, fr); if (k === k0 - 1) { metrics.prev = warmMetrics.prev; metrics.prevDown = warmMetrics.prevDown; } }
      else metrics.add(k, t, S, fr);
    }
    if (k < k0) continue;
    // pose: per bone column-major 3x3 + position (rig frame, metres); props: IF / BF -> rig
    const buf = new Float32Array(NB * 12 + 24);
    for (let i = 0; i < NB; i++) {
      const Rm = fr.pose.R.get(boneNames[i]), p = fr.pose.p.get(boneNames[i]);
      if (!Rm) { buf[i * 12] = NaN; continue; }
      buf.set([...Rm[0], ...Rm[1], ...Rm[2], ...p], i * 12);
    }
    const TI = fr.props.instrument, TB = fr.props.bow;
    buf.set([...TI.R[0], ...TI.R[1], ...TI.R[2], ...TI.p], NB * 12);
    if (TB) buf.set([...TB.R[0], ...TB.R[1], ...TB.R[2], ...TB.p], NB * 12 + 12); else buf[NB * 12 + 12] = NaN;
    const d = fr.report?.debug || {};
    const info = {
      k, t: +t.toFixed(4),
      fingers: S.left.fingers.map((f) => ({ s: +(+f.string).toFixed(3), n: +(+f.semis).toFixed(2), d: +f.down.toFixed(2), r: f.role })),
      pos: +S.left.pos.toFixed(2), str: +S.left.string.toFixed(2), thumb: S.left.thumb?.mode,
      bow: { u: +S.bow.u.toFixed(3), c: +S.bow.contact.toFixed(2), lv: +S.bow.level.toFixed(2), ph: S.bow.phase, sp: +S.bow.sound_point.toFixed(3) },
      note: S.note?.midi ?? null, vib: +(S.left.vibrato?.cents || 0).toFixed(1), posture: S.posture?.blend,
      contacts: (d.contacts || []).map((c) => (c ? c.map((x) => +x.toFixed(5)) : null)),
      targets: (d.targets || []).map((c) => (c ? c.map((x) => +x.toFixed(5)) : null)),
      wristL: d.wristLdeg?.map((x) => +x.toFixed(1)), right: d.right,
    };
    parentPort.postMessage({ type: 'frame', job: m.job, info, buf }, [buf.buffer]);
    nOut++;
    if (first === null) first = Date.now() - T0;
  }
  saveLh();
  let summary = null;
  if (metrics) { await MW.finish(metrics); summary = metrics.summary(); }
  const total = Date.now() - T0;
  parentPort.postMessage({ type: 'done', job: m.job, frames: nOut, first_ms: first, total_ms: total, solve_ms: Date.now() - tOnce0,
    ms_per_frame: +((Date.now() - tOnce0) / Math.max(1, (k1 - kW) / stride + 1)).toFixed(1), metrics: summary, planned, once_hit: once.hit, once_saved: once.saved, draft: !!m.draft });
}

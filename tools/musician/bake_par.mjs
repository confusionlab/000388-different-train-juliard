// Parallel bakes: split takes into time chunks, bake every chunk of every player in its own process (tools/musician/bake.mjs with
// --f0 / --f1 / --warm), and splice the chunks back into exactly the files bake.mjs writes (anim, props, qa, metrics).
//
//   node tools/musician/bake_par.mjs --out <dir> [--set demo4 | --job "label:player:kind:score.json" ...] [--chunk 8] [--overlap 2]
//        [--warm 2] [--tol 0.5] [--procs n] [--t0 a --t1 b] [--keep] [-- <extra bake.mjs args, e.g. --base-follow ...>]
//   --set demo4   the four demo players (cello = cellist on cello_demo, violin_right / violin_left on violin_demo, viola_right on viola_demo)
//   --job         one take: <label> names the output files (<out>/<label>_anim.json ...), as in the motion bake folders
//   --chunk s     0 (default) = one process per take (all takes in parallel, the once-per-take cache on: bit-identical to bake.mjs);
//                 s > 0 = time chunks of s seconds (written frames per chunk before the overlap); --overlap s: frames both neighbours
//                 bake; --warm s: engine warm-up before a chunk's first written frame (not written). See the caveat below: with the
//                 round 5/6 engine chunk seams rarely converge, so chunking mostly falls back to merged (serial) re-bakes.
//   --procs n     parallel processes (default: cores - 4, at most one per 1.5 GB of free memory, at most 24)
//   -> <out>/<label>_{anim,props,qa,metrics}.json  +  <out>/bake_par.json (timing, chunks, seam report)
//
// Why seams are checked and not assumed: the engine is temporally coherent (the left hand's frame and fingers are regularised towards
// the previous frame and warm-started from it), so in passages with several valid solutions (high positions) a bake's state
// depends on where it started, for seconds. Every seam is therefore baked twice over --overlap: the earlier chunk keeps going, the
// later chunk starts --warm before it. The splice goes at the first overlap frame from which both agree within --tol degrees (max
// over all bones) and props within 0.05 cm / --tol deg to the end of the overlap. A seam without such a frame is re-baked by
// merging the two chunks into one process (recursively; worst case = the serial bake). Metrics count each frame once (chunk j
// counts from its nominal start); the merged metrics.json is the summary of the concatenated per-frame records, so it equals a
// serial bake's up to the frames whose solutions differ within the tolerance.
import fs from 'node:fs';
import path from 'node:path';
import os from 'node:os';
import { spawn, execFile } from 'node:child_process';
import { fileURLToPath } from 'node:url';
import { Metrics } from '../../src/musician/motion/metrics.js';

const HERE = path.dirname(fileURLToPath(import.meta.url));
const REPO = path.resolve(HERE, '../..');
const argvAll = process.argv.slice(2);
const dd = argvAll.indexOf('--');
const argv = dd >= 0 ? argvAll.slice(0, dd) : argvAll, extra = dd >= 0 ? argvAll.slice(dd + 1) : [];
const opt = (k, d = null) => { const i = argv.indexOf(k); return i >= 0 ? argv[i + 1] : d; };
const opts = (k) => argv.flatMap((a, i) => (a === k ? [argv[i + 1]] : []));
const has = (k) => argv.includes(k);
const outDir = opt('--out');
if (!outDir) { console.error('usage: bake_par.mjs --out <dir> [--set demo4 | --job label:player:kind:score] ...'); process.exit(2); }
const CHUNK = +opt('--chunk', 0), OVER = +opt('--overlap', 2), WARM = +opt('--warm', 2), TOL = +opt('--tol', 0.5), POS_TOL = 0.05;
const PROCS = +opt('--procs', Math.max(2, Math.min(os.cpus().length - 4, Math.floor(os.freemem() / 1.5e9), 24)));
const SETS = {
  demo4: ['cello:cellist:cello:tools/musician/scores/cello_demo.json', 'violin_right:violin_right:violin:tools/musician/scores/violin_demo.json',
    'violin_left:violin_left:violin:tools/musician/scores/violin_demo.json', 'viola_right:viola_right:viola:tools/musician/scores/viola_demo.json'],
};
const jobs = [...(opt('--set') ? SETS[opt('--set')] : []), ...opts('--job')].map((s) => { const [label, player, kind, score] = s.split(':'); return { label, player, kind, score }; });
if (!jobs.length) { console.error('no jobs (--set demo4 or --job label:player:kind:score)'); process.exit(2); }
const tmp = path.join(outDir, '_chunks');
fs.mkdirSync(tmp, { recursive: true });
const T0 = Date.now();
const log = (s) => console.log(`[${((Date.now() - T0) / 1000).toFixed(0).padStart(4)} s] ${s}`);
const bakeArgs = (j) => ['tools/musician/bake.mjs', '--player', j.player, '--kind', j.kind, ...(j.score ? ['--score', j.score] : []), ...(opt('--t0') ? ['--t0', opt('--t0')] : []), ...(opt('--t1') ? ['--t1', opt('--t1')] : []), '--cache', '--metrics-worker', ...extra];

// ---- frame counts (bake.mjs --count: the brain's duration on the same grid)
await Promise.all(jobs.map((j) => new Promise((res, rej) => execFile(process.execPath, [...bakeArgs(j), '--count'], { cwd: REPO, encoding: 'utf8' }, (e, out) => {
  if (e) return rej(e);
  const r = JSON.parse(out.trim().split('\n').pop());
  Object.assign(j, { frames: r.frames, fps: r.fps }); res();
}))));
// ---- chunk plan: nominal starts b_0 = 0 < b_1 < ...; chunk c writes [b_c - overlap, b_{c+1} - 1] (chunk 0 from 0), warms up before
const plan = (j, s, e) => ({ job: j, s, e, f0: s === 0 ? 0 : Math.max(0, s - Math.round(OVER * j.fps)), id: `${j.label}_${String(s).padStart(5, '0')}_${e}` });
for (const j of jobs) {
  const C = CHUNK > 0 ? Math.max(30, Math.round(CHUNK * j.fps)) : j.frames;
  const n = Math.max(1, Math.round(j.frames / C));
  j.chunks = Array.from({ length: n }, (_, c) => plan(j, Math.round(c * j.frames / n), Math.round((c + 1) * j.frames / n) - 1));
}
log(`${jobs.length} take(s): ${jobs.map((j) => `${j.label} ${j.frames} fr / ${j.chunks.length} chunks`).join(', ')}; ${PROCS} processes; chunk ${CHUNK} s, overlap ${OVER} s, warm ${WARM} s, tol ${TOL} deg`);

// ---- process pool
let running = 0; const queue = [];
const runChunk = (ch) => new Promise((resolve, reject) => {
  const go = () => {
    running++;
    const dir = path.join(tmp, ch.id);
    const args = [...bakeArgs(ch.job), '--f0', ch.f0, '--f1', ch.e, '--warm', ch.s === 0 ? 0 : WARM, '--metrics-from', ch.s, '--raw-metrics', '--out', dir].map(String);
    const t = Date.now();
    const p = spawn(process.execPath, args, { cwd: REPO, stdio: ['ignore', 'pipe', 'pipe'] });
    let err = '';
    p.stdout.on('data', () => {}); p.stderr.on('data', (d) => { err += d; });
    p.on('close', (code) => {
      running--; ch.sec = (Date.now() - t) / 1000;
      if (queue.length) queue.shift()();
      if (code) reject(new Error(`chunk ${ch.id} failed (${code}): ${err.slice(-2000)}`)); else { ch.dir = dir; resolve(ch); }
    });
  };
  if (running < PROCS) go(); else queue.push(go);
});

// ---- reading / comparing chunk outputs
// raw metrics carry Infinity / NaN as '#Infinity' / '#NaN' (bake.mjs --raw-metrics)
const rd = (ch, s) => JSON.parse(fs.readFileSync(path.join(ch.dir, `${ch.job.kind}_${s}.json`), 'utf8'), s === 'metrics_raw' ? (k, v) => (typeof v === 'string' && /^#(-?Infinity|NaN)$/.test(v) ? Number(v.slice(1)) : v) : undefined);
const qang = (a, b) => { const dm = Math.hypot(a[0] - b[0], a[1] - b[1], a[2] - b[2], a[3] - b[3]), dp = Math.hypot(a[0] + b[0], a[1] + b[1], a[2] + b[2], a[3] + b[3]); return 4 * Math.asin(Math.min(1, Math.min(dm, dp) / 2)) * 180 / Math.PI; };
const dist = (a, b) => Math.hypot(a[0] - b[0], a[1] - b[1], a[2] - b[2]);
function frameDiff(A, ia, B, ib) {
  let deg = 0, bone = '', cm = 0;
  for (const n of Object.keys(A.anim.bones)) { const d = qang(A.anim.bones[n].q[ia], B.anim.bones[n].q[ib]); if (d > deg) { deg = d; bone = n; } }
  for (const pr of ['instrument', 'bow']) {
    const a = A.props.props[pr], b = B.props.props[pr];
    if (!a.p[ia] || !b.p[ib]) continue;
    cm = Math.max(cm, dist(a.p[ia], b.p[ib])); deg = Math.max(deg, qang(a.q[ia], b.q[ib]));
  }
  return { deg, bone, cm };
}
// seam between chunk A (earlier) and B: overlap = [B.f0, A.e]; splice = first frame m with agreement from m to A.e (>= 3 frames)
function seam(A, B) {
  const ov = [];
  for (let k = B.f0; k <= A.e; k++) ov.push({ k, ...frameDiff(A.data, k - A.f0, B.data, k - B.f0) });
  const ok = (o) => o.deg <= TOL && o.cm <= POS_TOL;
  let m = null;
  for (let x = ov.length - 1; x >= 0 && ok(ov[x]); x--) m = ov[x].k;
  if (m !== null && A.e - m < 2) m = null;           // at least 3 agreeing frames
  return { at: m, overlap: [B.f0, A.e], first_deg: +ov[0].deg.toFixed(2), first_bone: ov[0].bone, last_deg: +ov[ov.length - 1].deg.toFixed(3), max_deg: +Math.max(...ov.map((o) => o.deg)).toFixed(2) };
}
const load = (ch) => { ch.data = { anim: rd(ch, 'anim'), props: rd(ch, 'props'), qa: rd(ch, 'qa'), raw: rd(ch, 'metrics_raw'), metrics: rd(ch, 'metrics') }; return ch; };

// ---- bake all chunks; resolve seams (re-bake merged chunks where a seam did not converge)
async function bakeTake(j) {
  let chunks = await Promise.all(j.chunks.map((c) => runChunk(c).then(load)));
  const seams = [];
  for (let c = 1; c < chunks.length; c++) {
    const A = chunks[c - 1], B = chunks[c], r = seam(A, B);
    if (r.at === null) {
      log(`${j.label}: seam at ${B.s} did not converge (overlap ${r.overlap.join('-')}, first ${r.first_deg} deg ${r.first_bone}, last ${r.last_deg} deg); re-baking ${A.s}-${B.e} in one process`);
      const M = load(await runChunk(plan(j, A.s, B.e)));
      M.f0 = A.f0;            // plan() recomputes f0 from s; keep the earlier chunk's own written start for its seam with c-2
      chunks.splice(c - 1, 2, M); seams.push({ at_nominal: B.s, merged: true, ...r });
      c = Math.max(0, c - 2); continue;      // recheck the seam before the merged chunk
    }
    seams.push({ at_nominal: B.s, ...r });
  }
  return { chunks, seams };
}

// ---- splice into the bake.mjs formats
function splice(j, chunks, seams) {
  // frame ranges taken from each chunk: [from, to] in grid frames
  const cuts = chunks.map((c, i) => ({ c, from: i === 0 ? c.f0 : null, to: c.e }));
  for (let i = 1; i < cuts.length; i++) {
    const r = seam(chunks[i - 1], chunks[i]);
    cuts[i - 1].to = r.at - 1; cuts[i].from = r.at; cuts[i].seam = r;
  }
  const first = chunks[0].data;
  const anim = { ...first.anim, bones: {} }, props = JSON.parse(JSON.stringify({ ...first.props, checks: [] }));
  for (const pr of ['instrument', 'bow']) for (const k of ['p', 'q', 'if_to_component', 'bf_to_component']) if (props.props[pr][k]) props.props[pr][k] = [];
  const qa = { ...first.qa, blender: {}, instrument: [], bowT: [], debug: [] };
  const names = Object.keys(first.anim.bones);
  for (const n of names) anim.bones[n] = { q: [], p: [] };
  const blenderNames = [...new Set(chunks.flatMap((c) => Object.keys(c.data.qa.blender)))];
  for (const n of blenderNames) qa.blender[n] = [];
  const flipQ = (dst, src) => {          // keep each quaternion track in one hemisphere across the splice (flip the whole incoming slice)
    if (!dst.length || !src.length) return src;
    const a = dst[dst.length - 1], b = src[0];
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2] + a[3] * b[3] < 0 ? src.map((q) => q.map((x) => -x)) : src;
  };
  const kStart = cuts[0].from;
  for (const { c, from, to } of cuts) {
    const a = from - c.f0, b = to - c.f0 + 1, D = c.data;
    if (D.anim.frames !== c.e - c.f0 + 1) throw new Error(`${c.id}: ${D.anim.frames} frames, expected ${c.e - c.f0 + 1}`);
    for (const n of names) { anim.bones[n].q.push(...flipQ(anim.bones[n].q, D.anim.bones[n].q.slice(a, b))); anim.bones[n].p.push(...D.anim.bones[n].p.slice(a, b)); }
    for (const pr of ['instrument', 'bow']) {
      const s = D.props.props[pr], d = props.props[pr];
      if (s.p.length && s.p.length !== D.anim.frames) throw new Error(`${c.id}: ${pr} has ${s.p.length} keys for ${D.anim.frames} frames`);
      if (s.q.length) d.q.push(...flipQ(d.q, s.q.slice(a, b)));
      if (s.p.length) d.p.push(...s.p.slice(a, b));
      for (const k of ['if_to_component', 'bf_to_component']) if (s[k]) d[k].push(...s[k].slice(a, b));
    }
    for (const ck of D.props.checks) { const g = c.f0 + ck.frame; if (g % 150 === 0 && g >= from && g <= to) props.checks.push({ ...ck, frame: g - kStart }); }
    for (const k of ['instrument', 'bowT', 'debug']) qa[k].push(...D.qa[k].slice(a, b));
    for (const n of blenderNames) qa.blender[n].push(...(D.qa.blender[n] ? D.qa.blender[n].slice(a, b) : Array.from({ length: b - a }, () => [1, 0, 0, 0, 0, 0, 0])));
  }
  const nOut = cuts[cuts.length - 1].to - kStart + 1;
  anim.frames = nOut; props.frames = nOut; qa.frames = nOut;
  // metrics: each chunk counted from its nominal start (--metrics-from); concatenated in time order = a serial bake's records
  const M = Object.create(Metrics.prototype);
  M.d = {}; M.crossFrames = 0; M.crossLifted = 0; M.crossPressed = 0; M.pops = { left: 0, right: 0, leftMusical: 0, bones: {} }; M.worst = [];
  for (const c of chunks) {
    const R = c.data.raw;
    for (const [k, v] of Object.entries(R.d)) {
      if (Array.isArray(v[0]) && k === 'penStringFinger') { M.d[k] = M.d[k] || v.map(() => []); v.forEach((a, f) => M.d[k][f].push(...a)); }
      else (M.d[k] = M.d[k] || []).push(...v);
    }
    M.crossFrames += R.crossFrames; M.crossLifted += R.crossLifted; M.crossPressed += R.crossPressed;
    for (const k of ['left', 'right', 'leftMusical']) M.pops[k] += R.pops[k];
    for (const [b, n] of Object.entries(R.pops.bones)) M.pops.bones[b] = (M.pops.bones[b] || 0) + n;
    M.worst.push(...R.worst);
  }
  const rep = M.summary();
  const cpu = chunks.reduce((a, c) => a + c.sec, 0);
  rep.ms_per_frame = +(chunks.reduce((a, c) => a + c.data.metrics.ms_per_frame * (c.e - c.f0 + 1 + (c.s ? Math.round(WARM * j.fps) : 0)), 0) / nOut).toFixed(2);
  rep.bake_par = { chunks: chunks.length, cpu_s: +cpu.toFixed(0), seams: cuts.slice(1).map((x) => x.seam) };
  return { anim, props, qa, rep, cuts };
}

const results = await Promise.all(jobs.map(async (j) => {
  const { chunks, seams } = await bakeTake(j);
  const { anim, props, qa, rep, cuts } = splice(j, chunks, seams);
  for (const [s, v] of [['anim', anim], ['props', props], ['qa', qa]]) fs.writeFileSync(path.join(outDir, `${j.label}_${s}.json`), JSON.stringify(v));
  fs.writeFileSync(path.join(outDir, `${j.label}_metrics.json`), JSON.stringify(rep, null, 1));
  const merged = seams.filter((s) => s.merged).length;
  log(`${j.label}: ${anim.frames} frames from ${chunks.length} chunks (${merged} seams re-baked), seams spliced at ${cuts.slice(1).map((c) => c.from).join(', ') || '-'}`);
  return { label: j.label, frames: anim.frames, chunks: chunks.map((c) => ({ id: c.id, f0: c.f0, s: c.s, e: c.e, sec: +c.sec.toFixed(1) })), seams, cuts: cuts.map((c) => [c.from, c.to]) };
}));
const wall = (Date.now() - T0) / 1000;
fs.writeFileSync(path.join(outDir, 'bake_par.json'), JSON.stringify({ wall_s: +wall.toFixed(1), procs: PROCS, chunk_s: CHUNK, overlap_s: OVER, warm_s: WARM, tol_deg: TOL, extra, results }, null, 1));
if (!has('--keep')) fs.rmSync(tmp, { recursive: true, force: true });
log(`done in ${wall.toFixed(0)} s -> ${outDir}`);

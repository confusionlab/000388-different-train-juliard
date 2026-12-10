// How well does a short window bake reproduce a whole-take bake? Bakes windows of --len s spread over the take, each with each
// --warm value, in parallel (bake.mjs --f0/--f1/--warm --cache), and compares every frame with the whole-take bake (bake_diff.mjs).
//
//   node tools/musician/fast/window_check.mjs --ref <whole-take bake dir> --label violin_right --player violin_right --kind violin
//        --score tools/musician/scores/violin_demo.json [--name violin] [--every 4] [--len 2] [--warm 1,3] [--procs 24] [--out <dir>]
//   -> <out>/window_check_<label>.json: per window and warm-up: max / p50 bone angle difference (deg), frames after which the
//      difference stays under 0.5 / 2 deg, and the worst bone.
import fs from 'node:fs';
import path from 'node:path';
import os from 'node:os';
import { spawn } from 'node:child_process';
import { fileURLToPath } from 'node:url';
import { loadBake, diffBakes } from './bake_diff.mjs';

const REPO = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../../..');
const argv = process.argv.slice(2);
const opt = (k, d = null) => { const i = argv.indexOf(k); return i >= 0 ? argv[i + 1] : d; };
const ref = opt('--ref'), label = opt('--label'), player = opt('--player'), kind = opt('--kind'), score = opt('--score');
const name = opt('--name', kind), every = +opt('--every', 4), len = +opt('--len', 2), warms = opt('--warm', '1,3').split(',').map(Number);
const out = opt('--out', path.join(ref, '_window_check')), procs = +opt('--procs', Math.min(os.cpus().length - 4, 28));
const R = loadBake(ref, fs.existsSync(path.join(ref, `${label}_anim.json`)) ? label : name);
const fps = R.fps, N = R.anim.frames;
const jobs = [];
for (let s = Math.round(every * fps); s + len * fps < N; s += Math.round(every * fps)) for (const w of warms) jobs.push({ f0: s, f1: s + Math.round(len * fps) - 1, warm: w });
fs.mkdirSync(out, { recursive: true });
let running = 0; const q = [];
const run = (j) => new Promise((res, rej) => {
  const go = () => {
    running++;
    j.dir = path.join(out, `${label}_${j.f0}_w${j.warm}`);
    const a = ['tools/musician/bake.mjs', '--player', player, '--kind', kind, '--score', score, '--f0', j.f0, '--f1', j.f1, '--warm', j.warm, '--cache', '--out', j.dir].map(String);
    const t = Date.now(), p = spawn(process.execPath, a, { cwd: REPO, stdio: ['ignore', 'ignore', 'pipe'] });
    let e = ''; p.stderr.on('data', (d) => { e += d; });
    p.on('close', (c) => { running--; j.sec = (Date.now() - t) / 1000; if (q.length) q.shift()(); c ? rej(new Error(e.slice(-1500))) : res(j); });
  };
  running < procs ? go() : q.push(go);
});
const T0 = Date.now();
// one process first so the once-per-take cache is filled before the others start
await run(jobs[0]);
await Promise.all(jobs.slice(1).map(run));
const rows = jobs.map((j) => {
  const d = diffBakes(R, loadBake(j.dir, name));
  const pf = d.per_frame_max_deg, settle = (tol) => { let k = pf.length; while (k > 0 && pf[k - 1] <= tol) k--; return k; };
  return { f0: j.f0, t0: +(j.f0 / fps).toFixed(2), warm: j.warm, sec: +j.sec.toFixed(1), max_deg: d.bone_deg.max, p50_deg: d.bone_deg.p50, worst_bone: d.bone_deg.worst.bone,
    props_cm: d.props.pos_cm_max, frames_until_05: settle(0.5), frames_until_2: settle(2), frames: pf.length };
});
const summ = Object.fromEntries(warms.map((w) => { const r = rows.filter((x) => x.warm === w); return [`warm_${w}`, { windows: r.length, exact_05: r.filter((x) => x.max_deg <= 0.5).length, settles_in_window_05: r.filter((x) => x.frames_until_05 < x.frames).length, median_max_deg: r.map((x) => x.max_deg).sort((a, b) => a - b)[r.length >> 1] }]; }));
fs.writeFileSync(path.join(out, `window_check_${label}.json`), JSON.stringify({ ref, label, len, warms, wall_s: (Date.now() - T0) / 1000, summary: summ, rows }, null, 1));
console.log(label, JSON.stringify(summ));
for (const r of rows) console.log(`  t0 ${String(r.t0).padStart(6)} warm ${r.warm}: max ${String(r.max_deg).padStart(8)} deg (${r.worst_bone}), p50 ${r.p50_deg}, under 0.5 deg after ${r.frames_until_05}/${r.frames} fr, ${r.sec} s`);

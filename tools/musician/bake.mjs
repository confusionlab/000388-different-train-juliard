// Bake a musician performance to the MetaHuman: MusicianState(t) -> bone locals per frame -> Unreal anim JSON (the format of
// T:/unreal/metahuman/anim/<player>_body_anim.json, imported by tools/unreal/metahuman/ue_anim.py) + props.json (instrument
// and bow transforms) + metrics + a QA file for tools/musician/bl_qa.py (Blender close-ups without Unreal).
//
//   node tools/musician/bake.mjs [--demo] [--player cellist] [--kind cello] [--fps 30] [--t0 0] [--t1 <end>]
//        [--rig tools/musician/rigs/<player>.json] [--base T:/unreal/metahuman/anim/<player>_body_anim.json] [--base-frame 200]
//        [--out T:/unreal/musician/motion/bake/<name>] [--name <name>]
//        [--base-follow [--base-fps 30] [--ref-frame k] [--carry-hold]]   follow the base anim's frames (frame = t * base-fps, no
//        synthetic sway; the once-per-take solves use frame k; violin / viola hold carried by spine_05) - the engine API used for
//        real performances (docs/MUSICIAN.md "Motion: engine API")
//
// State source: src/musician/tracks.js (the brain) if it exists and --demo is not given, else the demo stand-in
// (src/musician/motion/demo_state.js).
import fs from 'node:fs';
import path from 'node:path';
import { Rig, toUEPos, toUEQuat, toUEMatrix } from '../../src/musician/motion/rig.js';
import { loadSpec } from '../../src/musician/motion/spec.js';
import { Performer } from '../../src/musician/motion/performer.js';
import { makeDemoState } from '../../src/musician/motion/demo_state.js';
import { m3, v3, quat } from '../../src/musician/motion/math.js';
import { Metrics } from '../../src/musician/motion/metrics.js';
import { Skin, PointCloud } from '../../src/musician/motion/collide.js';
import { BasePose } from '../../src/musician/motion/body.js';

const argv = process.argv.slice(2);
const opt = (k, d = null) => { const i = argv.indexOf(k); return i >= 0 ? argv[i + 1] : d; };
const has = (k) => argv.includes(k);
const player = opt('--player', 'cellist');
const kind = opt('--kind', 'cello');
const fps = +opt('--fps', 30);
const name = opt('--name', `${player}_${has('--demo') ? 'demo' : 'perf'}`);
const outDir = opt('--out', `T:/unreal/musician/motion/bake/${name}`);
const rigPath = opt('--rig', `tools/musician/rigs/${player}.json`);
const basePath = opt('--base', `T:/unreal/metahuman/anim/${player}_body_anim.json`);
fs.mkdirSync(outDir, { recursive: true });
// --params <file | preset name | active>: tuned parameters (tools/musician/params, the fingering studio) patched into the engine's
// config objects before planning; without it the code's constants (byte-identical output)
const paramsInfo = opt('--params') ? await (await import('./params/apply.mjs')).applyParamsFile(opt('--params'), { player, kind }) : null;

const rig = new Rig(JSON.parse(fs.readFileSync(rigPath, 'utf8')));
const baseAnim = JSON.parse(fs.readFileSync(basePath, 'utf8'));
const specs = loadSpec(kind);
let stateFn, duration, audio = null, scorePlayer = null;
if (!has('--demo')) {
  // the brain: score -> plan -> tracks (src/musician/tracks.js forBake: --score, --score-player; audio of the same score if rendered)
  const { forBake } = await import('../../src/musician/tracks.js');
  const fb = await forBake({ player, kind, spec: specs.spec.provisional ? null : specs.spec, bow: specs.bow.provisional ? null : specs.bow, argv });
  stateFn = (t) => fb.stateFn(t);
  duration = fb.duration; audio = fb.audio; scorePlayer = fb.scorePlayer;
} else {
  stateFn = makeDemoState(kind, { hairLength: specs.bowGeo.L });
  duration = stateFn(0)._duration;
}
const t0 = +opt('--t0', 0), t1 = +opt('--t1', duration);
const nF = Math.floor((t1 - t0) * fps) + 1;
// Window / chunk options (the fast loop: tools/musician/quick.sh, tools/musician/bake_par.mjs; the defaults = the whole take as before):
//   --f0 k0 --f1 k1  write only frames k0..k1 of the grid t = t0 + k / fps (output frame 0 = grid frame k0; metrics "worst" frame
//                    numbers stay grid frames)
//   --warm s         first run the engine, not written, over the s seconds of grid frames before k0, so its temporal state (warm
//                    starts, coherent steps, bow-hand memory) converges the way it does in a whole-take bake
//                    (before the warm-up, grid frame 0 is evaluated once, not written: the engine captures a few values on the first
//                    frame it sees - the bow tip side, the leg / violin hold solves, the bow-hand table, the rest bow - and they must be
//                    the whole take's; --no-prime skips it)
//   --metrics-from k metrics only from grid frame k on (default k0; bake_par.mjs: chunk overlap frames are written but counted once)
//   --raw-metrics    also write <kind>_metrics_raw.json (the per-frame metric arrays) so chunks can be merged
//   --cache [--cache-dir d]  restore / store the once-per-take solves (grip table, holds; tools/musician/fast/once_cache.mjs):
//                    ~14-19 s less per process, results bit-identical
//   --count          print {"frames", "duration", "fps", "t0"} and exit
const k0 = Math.max(0, +opt('--f0', 0)), k1 = Math.min(nF - 1, +opt('--f1', nF - 1)), nOut = k1 - k0 + 1;
const kW = Math.max(0, k0 - Math.round(+opt('--warm', 0) * fps)), kM = Math.max(k0, +opt('--metrics-from', k0));
if (has('--count')) { console.log(JSON.stringify({ frames: nF, duration, fps, t0 })); process.exit(0); }
const skinPath = opt('--skin', rigPath.replace(/\.json$/, '_skin.json'));
const ptsPath = opt('--points', `tools/musician/motion_data/${kind}_points.json`);
const skin = fs.existsSync(skinPath) ? new Skin(rig, JSON.parse(fs.readFileSync(skinPath, 'utf8'))) : null;
const cloud = fs.existsSync(ptsPath) ? (() => { const j = JSON.parse(fs.readFileSync(ptsPath, 'utf8')); return new PointCloud(j.pts, j.nrm); })() : null;
let basePose = null;
if (has('--base-follow')) {
  // follow the frames: at(t) = frame t * base-fps; ref() = the reference frame (once-per-take solves)
  const bfps = +opt('--base-fps', baseAnim.fps || 30), ref = +opt('--ref-frame', +opt('--base-frame', 200)), cel = kind === 'cello';
  const bp = new BasePose(rig, baseAnim, { frame: null, sway: 0, lean: cel ? 7 : 0, neutralHead: !cel });
  bp.fps = bfps;
  basePose = { at: (t) => bp.at(t), ref: () => { const f = bp.frame; bp.frame = ref; const r = bp.at(0); bp.frame = f; return r; } };
}
const P = new Performer(rig, kind, specs, baseAnim, { baseFrame: +opt('--base-frame', 200), skin, cloud, basePose, carryHold: has('--carry-hold') });
const keyed = P.keyedBones();
// --metrics-worker: the metrics run in a worker thread on the same inputs (tools/musician/fast/metrics_pipe.mjs; identical results)
const MW = has('--metrics-worker') ? await (await import('./fast/metrics_pipe.mjs')).start({ rigPath, kind, skinPath, ptsPath }) : null;
const metrics = MW ? MW.create() : new Metrics(rig, specs, P);

const bones = Object.fromEntries(keyed.map((n) => [n, { q: [], p: [] }]));
const props = { instrument: { static_mesh: specs.spec.unreal?.static_mesh || null, p: [], q: [], if_to_component: [] }, bow: { static_mesh: specs.bow.unreal?.static_mesh || null, p: [], q: [], bf_to_component: [] } };
// actor transform of a static mesh: component cm <- (IF / BF m <- mesh local cm). M = 100 S R_T A must be a proper rotation.
const actorTf = (T, meshTo) => {
  if (!meshTo) return null;
  const A = [[meshTo[0], meshTo[1], meshTo[2]], [meshTo[4], meshTo[5], meshTo[6]], [meshTo[8], meshTo[9], meshTo[10]]];   // columns
  const a = [meshTo[12], meshTo[13], meshTo[14]];
  const S = (v) => [v[0], -v[1], v[2]];
  const Mc = A.map((col) => S(m3.mulv(T.R, col)).map((x) => x * 100));
  const p = S(v3.add(m3.mulv(T.R, a), T.p)).map((x) => x * 100);
  // normalise (A carries the 0.01 cm -> m scale)
  const Mn = Mc.map((c) => v3.norm(c));
  return { p, q: quat.fromM3(Mn), det: v3.dot(v3.cross(Mn[0], Mn[1]), Mn[2]) };
};
const checks = [];
let holdInfo = null;
const qa = { rig: rigPath, fbx: rig.json.fbx, hold: null, fps, t0: t0 + k0 / fps, frames: nOut, spec: specs.spec, bow: specs.bow, blender: {}, instrument: [], bowT: [], debug: [] };
const blenderBones = new Set();
const blender = {};
const T0 = Date.now();
let prevQ = {};
const once = has('--cache') ? await (await import('./fast/once_cache.mjs')).attach(P, { repo: process.cwd(), argv, files: [rigPath, skinPath, ptsPath, basePath, `tools/musician/instruments/${kind}.json`, `tools/musician/instruments/${kind}_bow.json`, ...(paramsInfo ? [paramsInfo.file] : [])], ...(opt('--cache-dir') ? { dir: opt('--cache-dir') } : {}) }) : null;
if (kW > 0 && !has('--no-prime')) { P.frame(stateFn(t0), t0, stateFn); once?.save(); }
const warmMetrics = kM > kW ? (MW ? MW.create() : new Metrics(rig, specs, P)) : null;     // the two frames before kM prime the per-frame velocity / pop metrics
for (let k = kW; k <= k1; k++) {
  const i = k - k0;
  const t = t0 + k / fps;
  const S = stateFn(t);
  const fr = P.frame(S, t, stateFn);
  if (k < kM) {
    if (k >= kM - 2) warmMetrics.add(k, t, S, fr);
    if (k === kM - 1) { metrics.prev = warmMetrics.prev; metrics.prevDown = warmMetrics.prevDown; }
  } else metrics.add(k, t, S, fr);
  if (k === kW) once?.save();
  if (i < 0) continue;
  // Unreal locals
  const pose = fr.pose;
  for (const n of keyed) {
    const b = rig.bone(n);
    const Rl = b.parent ? m3.tmul(pose.R.get(b.parent), pose.R.get(n)) : pose.R.get(n);
    const pl = b.parent ? m3.tmulv(pose.R.get(b.parent), v3.sub(pose.p.get(n), pose.p.get(b.parent))) : pose.p.get(n);
    let q = toUEQuat(Rl);
    if (prevQ[n] && q[0] * prevQ[n][0] + q[1] * prevQ[n][1] + q[2] * prevQ[n][2] + q[3] * prevQ[n][3] < 0) q = q.map((x) => -x);
    prevQ[n] = q;
    bones[n].q.push(q.map((x) => +x.toFixed(6)));
    bones[n].p.push(toUEPos(pl).map((x) => +x.toFixed(4)));
  }
  // Blender pose basis for QA (all bones whose local differs from rest: keyed + half helpers)
  for (const b of rig.bones) {
    const R = pose.R.get(b.name);
    if (!R) continue;
    const Rl = b.parent ? m3.tmul(pose.R.get(b.parent), R) : R;
    const pl = b.parent ? m3.tmulv(pose.R.get(b.parent), v3.sub(pose.p.get(b.name), pose.p.get(b.parent))) : pose.p.get(b.name);
    const basisR = m3.tmul(b.lR, Rl);
    const basisP = m3.tmulv(b.lR, v3.sub(pl, b.lp));
    if (m3.angle(basisR, m3.I()) < 1e-5 && v3.len(basisP) < 1e-6 && !blenderBones.has(b.name)) continue;
    if (!blenderBones.has(b.name)) { blenderBones.add(b.name); blender[b.name] = new Array(i).fill(null); }
  }
  for (const n of blenderBones) {
    const b = rig.bone(n), R = pose.R.get(n);
    const Rl = b.parent ? m3.tmul(pose.R.get(b.parent), R) : R;
    const pl = b.parent ? m3.tmulv(pose.R.get(b.parent), v3.sub(pose.p.get(n), pose.p.get(b.parent))) : pose.p.get(n);
    const q = quat.fromM3(m3.tmul(b.lR, Rl));
    const lp = m3.tmulv(b.lR, v3.sub(pl, b.lp)).map((x) => x * 100);       // armature units (cm)
    blender[n].push([q[3], q[0], q[1], q[2], ...lp].map((x) => +x.toFixed(6)));
  }
  // props
  const TI = fr.props.instrument;
  if (!holdInfo && P._vh) holdInfo = { violin: true, shoulder_rest_gap_m: +P._vh.collarGap.toFixed(4), head_turn_deg: +P._vh.head.turn.toFixed(1), head_nod_deg: +P._vh.head.nod.toFixed(1), head_tilt_deg: +P._vh.head.tilt.toFixed(1), scroll_az_deg: +P._vh.az.toFixed(1), scroll_el_deg: +P._vh.el.toFixed(1), roll_deg: +P._vh.roll.toFixed(1), collar_err_mm: P._vh.collar_mm, jaw_err_mm: P._vh.jaw_mm };
  else if (!holdInfo && P._hold && P.cello) holdInfo = { endpin_length_m: +P._hold.endpinLength.toFixed(4), endpin_tip_if: P._hold.endpinTipIF.map((x) => +x.toFixed(5)), endpin_button_if: P._hold.endpinButtonIF, lean_deg: +P._hold.lean.toFixed(2), side_deg: +P._hold.side.toFixed(2), spec_endpin_tip_if: specs.spec.body.endpin };
  props.instrument.if_to_component.push(toUEMatrix(TI).map((x) => +x.toFixed(5)));
  const ai = actorTf(TI, specs.spec.unreal?.mesh_to_if);
  if (ai) { props.instrument.p.push(ai.p.map((x) => +x.toFixed(4))); props.instrument.q.push(ai.q.map((x) => +x.toFixed(6))); }
  if (fr.props.bow) { const ab = actorTf(fr.props.bow, specs.bow.unreal?.mesh_to_bf); if (ab) { props.bow.p.push(ab.p.map((x) => +x.toFixed(4))); props.bow.q.push(ab.q.map((x) => +x.toFixed(6))); } }
  if (i % 150 === 0 || (k0 > 0 && k % 150 === 0)) checks.push({ frame: i, component: Object.fromEntries(['hand_l', 'index_03_l', 'middle_03_l', 'hand_r', 'index_02_r', 'head'].map((n) => [n, toUEPos(pose.p.get(n)).map((x) => +x.toFixed(3))])),
    instrument_bridge_top: toUEPos(TI.p).map((x) => +x.toFixed(3)), bow_hair_start: fr.props.bow ? toUEPos(fr.props.bow.p).map((x) => +x.toFixed(3)) : null });
  qa.instrument.push([...TI.R.flat(), ...TI.p].map((x) => +x.toFixed(6)));
  if (fr.props.bow) {
    props.bow.bf_to_component.push(toUEMatrix(fr.props.bow).map((x) => +x.toFixed(5)));
    qa.bowT.push([...fr.props.bow.R.flat(), ...fr.props.bow.p].map((x) => +x.toFixed(6)));
  }
  qa.debug.push(fr.report.debug);
}
for (const n of blenderBones) blender[n] = blender[n].map((v, i, a) => v || a.find((x) => x));
qa.blender = blender;
qa.hold = holdInfo;
if (MW) { await MW.finish(metrics); MW.close(); }     // the worker's last frames (included in ms_per_frame)
const ms = (Date.now() - T0) / (k1 - kW + 1);

const anim = { fps, frames: nOut, first_frame: 0, player, scale: 1.0, source: 'musician engine (tools/musician/bake.mjs)', bones, bone_scale: {},
  rest: Object.fromEntries(rig.bones.map((b) => [b.name, { parent: b.parent, p: toUEPos(b.p).map((x) => +x.toFixed(4)), q: toUEQuat(b.R).map((x) => +x.toFixed(6)) }])) };
fs.writeFileSync(path.join(outDir, `${kind}_anim.json`), JSON.stringify(anim));
const propsOut = { fps, frames: nOut, units: 'cm, Unreal component space of the MetaHuman (actor at the origin)', instrument_spec: specs.spec.provisional ? 'provisional' : `tools/musician/instruments/${kind}.json`,
  note: 'if_to_component / bf_to_component: column-major 4x4 taking IF / BF metres to component cm (includes the y mirror). Actor transforms p/q need the spec unreal.mesh_to_if.',
  player, score_player: scorePlayer, audio, audio_t0: t0 + k0 / fps, props, checks, hold: holdInfo, markers: { instrument: { bridge_top_if: [0, 0, 0] }, bow: { hair_start_bf: [0, 0, 0], hair_end_bf: [specs.bowGeo.L, 0, 0] } } };
fs.writeFileSync(path.join(outDir, `${kind}_props.json`), JSON.stringify(propsOut));
fs.writeFileSync(path.join(outDir, `${kind}_qa.json`), JSON.stringify(qa));
const rep = metrics.summary();
rep.ms_per_frame = +ms.toFixed(2);
if (once) rep.once_cache = { hit: once.hit, saved: once.saved, key: once.key };
if (paramsInfo) rep.params = { file: paramsInfo.file, overrides: Object.keys(paramsInfo.values).length, env: paramsInfo.env, unknown: paramsInfo.bad };
fs.writeFileSync(path.join(outDir, `${kind}_metrics.json`), JSON.stringify(rep, null, 1));
if (has('--raw-metrics')) fs.writeFileSync(path.join(outDir, `${kind}_metrics_raw.json`), JSON.stringify({ k0, k1, warm_from: kW, metrics_from: kM, d: metrics.d, crossFrames: metrics.crossFrames, crossLifted: metrics.crossLifted, crossPressed: metrics.crossPressed, pops: metrics.pops, worst: metrics.worst }, (k, v) => (typeof v === 'number' && !Number.isFinite(v) ? `#${v}` : v)));     // Infinity / NaN kept as '#Infinity' ...
console.log(`baked ${nOut} frames (${ms.toFixed(1)} ms/frame) -> ${outDir}`);
console.log(JSON.stringify(rep.headline, null, 1));

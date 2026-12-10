// The musician engine on the REAL carriage performance: one player, the 56.7 s segment, on that player's real seated body motion.
// Mirrors tools/musician/bake.mjs (same outputs, same formats) with three differences:
//  * time base: frame k is at segment time k * 1001 / 30000 s (the scene's 29.97 clock: the 1700-frame anim JSONs in DT_Main are
//    keyed one per source frame and played at 0.999), and the score's notes are in segment seconds;
//  * body base pose: torso, head (cello) and legs follow the deployed carriage animation frame by frame (the procplay retarget
//    with the train-motion passenger layer, T:/unreal/metahuman/anim/<player>_body_anim[_procplayE].json, read-only), with no
//    synthetic breathing / sway (the source already has them); the holds (cello hold, violin hold) are solved once on a
//    reference PLAYING frame of that motion (`--ref-frame`, default: the playing frame whose upper body is closest to the mean);
//  * the violin / viola hold rides with the upper body: the instrument and the head's hold rotation are carried by spine_05's
//    motion relative to the reference frame (the cello already rocks about its endpin with the chest, performer.js).
// Uses the engine API [motion] added for this (Performer opts.basePose / ref() / carryHold, commit a662dba); the engine itself is
// unchanged. (Before that API this script swapped Performer.base and wrapped the violin hold in a Proxy.)
//
//   node tools/musician/perf/bake_perf.mjs --player violin_right --kind violin --score <score.json> --out <dir> [--label violin_right]
//        [--base <anim json>] [--frames 1700] [--f0 0 --f1 1699] [--ref-frame <k>] [--audio <wav>]
//   -> <out>/<label>_anim.json, _props.json, _metrics.json, _qa.json, _joints.json (component-space joints per frame, for the
//      cross-player checks in check_perf.mjs)
import fs from 'node:fs';
import path from 'node:path';
import { Rig, toUEPos, toUEQuat, toUEMatrix } from '../../../src/musician/motion/rig.js';
import { loadSpec } from '../../../src/musician/motion/spec.js';
import { Performer } from '../../../src/musician/motion/performer.js';
import { VIOLIN_STYLE } from '../../../src/musician/motion/hold.js';
import { BasePose } from '../../../src/musician/motion/body.js';
import { m3, v3, quat } from '../../../src/musician/motion/math.js';
import { Metrics } from '../../../src/musician/motion/metrics.js';
import { Skin, PointCloud } from '../../../src/musician/motion/collide.js';
import { forBake } from '../../../src/musician/tracks.js';

const argv = process.argv.slice(2);
const opt = (k, d = null) => { const i = argv.indexOf(k); return i >= 0 ? argv[i + 1] : d; };
const player = opt('--player', 'cellist');
const kind = opt('--kind', player === 'cellist' ? 'cello' : player.startsWith('viola') ? 'viola' : 'violin');
const label = opt('--label', kind === 'cello' ? 'cello' : player);
const outDir = opt('--out', 'T:/unreal/musician/integration/bake/carriage');
const rigPath = opt('--rig', `tools/musician/rigs/${player}.json`);
const DEPLOYED = { cellist: 'T:/unreal/metahuman/anim/cellist_body_anim_procplayE.json' };
const basePath = opt('--base', DEPLOYED[player] || `T:/unreal/metahuman/anim/${player}_body_anim.json`);
const audio = opt('--audio', 'T:/unreal/metahuman/src/audio/quartet.wav');
const SRC_FPS = 30000 / 1001;                     // source frames per second (the segment's clock)
fs.mkdirSync(outDir, { recursive: true });

const rig = new Rig(JSON.parse(fs.readFileSync(rigPath, 'utf8')));
const baseAnim = JSON.parse(fs.readFileSync(basePath, 'utf8'));
const nAll = +opt('--frames', baseAnim.frames);
const f0 = +opt('--f0', 0), f1 = Math.min(nAll - 1, +opt('--f1', nAll - 1));
const specs = loadSpec(kind);
// --style "az=50,azSd=2": per-player overrides of the violin / viola hold's style priors (src/musician/motion/hold.js VIOLIN_STYLE) for
// this process only - a player in a tight seat angles the instrument (the carriage: violin_right sits 37 cm from viola_right)
const styleOv = Object.fromEntries((opt('--style', '') || '').split(',').filter(Boolean).map((kv) => { const [k, v] = kv.split('='); return [k, +v]; }));
Object.assign(VIOLIN_STYLE, styleOv);
const fb = await forBake({ player, kind, spec: specs.spec.provisional ? null : specs.spec, bow: specs.bow.provisional ? null : specs.bow, argv });
const stateFn = (t) => fb.stateFn(t);

// reference playing frame: within the player's notes (a sounding frame), the one whose spine_05 / head are closest to the mean
function chooseRef() {
  if (opt('--ref-frame') !== null) return +opt('--ref-frame');
  const notes = fb.plan.notes, playing = [];
  for (let k = 0; k < nAll; k += 3) { const t = k / SRC_FPS; if (notes.some((n) => t >= n.t0 && t < n.t1)) playing.push(k); }
  const tmp = new BasePose(rig, baseAnim, { frame: 0, sway: 0, lean: 0 });
  const feat = playing.map((k) => { tmp.frame = k; const b = tmp.at(0); const ps = rig.fk(b.R, { pelvis: b.P.pelvis }); return [...ps.p.get('spine_05'), ...ps.p.get('head'), ...ps.p.get('neck_01')]; });
  const mean = feat[0].map((_, j) => feat.reduce((a, f) => a + f[j], 0) / feat.length);
  let best = 0, bd = Infinity;
  feat.forEach((f, i) => { const d = f.reduce((a, x, j) => a + (x - mean[j]) ** 2, 0); if (d < bd) { bd = d; best = i; } });
  return playing[best] ?? 200;
}
const refFrame = chooseRef();

const skinPath = opt('--skin', rigPath.replace(/\.json$/, '_skin.json'));
const ptsPath = opt('--points', `tools/musician/motion_data/${kind}_points.json`);
const skin = fs.existsSync(skinPath) ? new Skin(rig, JSON.parse(fs.readFileSync(skinPath, 'utf8'))) : null;
const cloud = fs.existsSync(ptsPath) ? (() => { const j = JSON.parse(fs.readFileSync(ptsPath, 'utf8')); return new PointCloud(j.pts, j.nrm); })() : null;
// the engine API for real performances (src/musician/motion/performer.js, docs/MUSICIAN.md "Motion: engine API"): basePose.at(t)
// follows the frames (frame = t x 30000/1001, no synthetic sway; cello lean 7 deg over the instrument, violin / viola head neutral
// for the hold to turn), basePose.ref() = the reference playing frame of the once-per-take solves, carryHold for the violin family
const cello = kind === 'cello';
const follow = new BasePose(rig, baseAnim, { frame: null, sway: 0, lean: cello ? 7 : 0, neutralHead: !cello });
follow.fps = SRC_FPS;
const basePose = { at: (t) => follow.at(t), ref: () => { const f = follow.frame; follow.frame = refFrame; const r = follow.at(0); follow.frame = f; return r; } };
const P = new Performer(rig, kind, specs, baseAnim, { skin, cloud, basePose, carryHold: !cello });
const EPS = 0;
const keyed = P.keyedBones();
const metrics = new Metrics(rig, specs, P);
const bones = Object.fromEntries(keyed.map((n) => [n, { q: [], p: [] }]));
const props = { instrument: { static_mesh: specs.spec.unreal?.static_mesh || null, p: [], q: [], if_to_component: [] }, bow: { static_mesh: specs.bow.unreal?.static_mesh || null, p: [], q: [], bf_to_component: [] } };
const actorTf = (T, meshTo) => {
  if (!meshTo) return null;
  const A = [[meshTo[0], meshTo[1], meshTo[2]], [meshTo[4], meshTo[5], meshTo[6]], [meshTo[8], meshTo[9], meshTo[10]]];
  const a = [meshTo[12], meshTo[13], meshTo[14]];
  const S = (v) => [v[0], -v[1], v[2]];
  const Mc = A.map((col) => S(m3.mulv(T.R, col)).map((x) => x * 100));
  const p = S(v3.add(m3.mulv(T.R, a), T.p)).map((x) => x * 100);
  const Mn = Mc.map((c) => v3.norm(c));
  return { p, q: quat.fromM3(Mn) };
};
const JOINTS = ['pelvis', 'spine_03', 'spine_05', 'neck_01', 'head', 'clavicle_l', 'clavicle_r', 'upperarm_l', 'upperarm_r', 'lowerarm_l', 'lowerarm_r', 'hand_l', 'hand_r', 'thigh_l', 'thigh_r', 'calf_l', 'calf_r',
  ...['thumb', 'index', 'middle', 'ring', 'pinky'].flatMap((f) => [`${f}_02_l`, `${f}_02_r`, `${f}_03_l`, `${f}_03_r`])];
const joints = Object.fromEntries(JOINTS.map((n) => [n, []]));
const checks = [];
let holdInfo = null;
const chinHead = [];                // violin / viola: the chin cup's centre in the head bone's frame per frame (hold slip check)
const nF = f1 - f0 + 1;
const qa = { rig: rigPath, fbx: rig.json.fbx, hold: null, fps: 30, t0: f0 / SRC_FPS, time_base: 'segment; frame k at k*1001/30000 s', frames: nF, spec: specs.spec, bow: specs.bow, blender: {}, instrument: [], bowT: [], debug: [] };
const blenderBones = new Set(), blender = {};
const T0 = Date.now();
let prevQ = {};
const local = (pose, b, n) => {
  const R = pose.R.get(n);
  const Rl = b.parent ? m3.tmul(pose.R.get(b.parent), R) : R;
  const pl = b.parent ? m3.tmulv(pose.R.get(b.parent), v3.sub(pose.p.get(n), pose.p.get(b.parent))) : pose.p.get(n);
  return { Rl, pl };
};
for (let i = 0; i < nF; i++) {
  const k = f0 + i, t = k / SRC_FPS + EPS;
  const S = stateFn(t);
  const fr = P.frame(S, t, stateFn);
  metrics.add(i, t, S, fr);
  const pose = fr.pose;
  for (const n of keyed) {
    const { Rl, pl } = local(pose, rig.bone(n), n);
    let q = toUEQuat(Rl);
    if (prevQ[n] && q[0] * prevQ[n][0] + q[1] * prevQ[n][1] + q[2] * prevQ[n][2] + q[3] * prevQ[n][3] < 0) q = q.map((x) => -x);
    prevQ[n] = q;
    bones[n].q.push(q.map((x) => +x.toFixed(6)));
    bones[n].p.push(toUEPos(pl).map((x) => +x.toFixed(4)));
  }
  for (const b of rig.bones) {
    if (!pose.R.get(b.name) || blenderBones.has(b.name)) continue;
    const { Rl, pl } = local(pose, b, b.name);
    if (m3.angle(m3.tmul(b.lR, Rl), m3.I()) < 1e-5 && v3.len(m3.tmulv(b.lR, v3.sub(pl, b.lp))) < 1e-6) continue;
    blenderBones.add(b.name); blender[b.name] = new Array(i).fill(null);
  }
  for (const n of blenderBones) {
    const b = rig.bone(n), { Rl, pl } = local(pose, b, n);
    const q = quat.fromM3(m3.tmul(b.lR, Rl));
    const lp = m3.tmulv(b.lR, v3.sub(pl, b.lp)).map((x) => x * 100);
    blender[n].push([q[3], q[0], q[1], q[2], ...lp].map((x) => +x.toFixed(6)));
  }
  if (!cello && specs.spec.body?.chinrest) { const TI_ = fr.props.instrument, cw = v3.add(m3.mulv(TI_.R, specs.spec.body.chinrest), TI_.p); chinHead.push(m3.tmulv(pose.R.get('head'), v3.sub(cw, pose.p.get('head')))); }
  for (const n of JOINTS) joints[n].push(toUEPos(pose.p.get(n)).map((x) => +x.toFixed(2)));
  const TI = fr.props.instrument;
  if (!holdInfo && P._vh) { const vh = P._vh; holdInfo = { violin: true, ref_frame: refFrame, shoulder_rest_gap_m: +vh.collarGap.toFixed(4), head_turn_deg: +vh.head.turn.toFixed(1), head_nod_deg: +vh.head.nod.toFixed(1), head_tilt_deg: +vh.head.tilt.toFixed(1), scroll_az_deg: +vh.az.toFixed(1), scroll_el_deg: +vh.el.toFixed(1), roll_deg: +vh.roll.toFixed(1), collar_err_mm: vh.collar_mm, jaw_err_mm: vh.jaw_mm }; }
  else if (!holdInfo && P._hold && cello) holdInfo = { ref_frame: refFrame, endpin_length_m: +P._hold.endpinLength.toFixed(4), endpin_tip_if: P._hold.endpinTipIF.map((x) => +x.toFixed(5)), endpin_button_if: P._hold.endpinButtonIF, lean_deg: +P._hold.lean.toFixed(2), side_deg: +P._hold.side.toFixed(2), spec_endpin_tip_if: specs.spec.body.endpin };
  props.instrument.if_to_component.push(toUEMatrix(TI).map((x) => +x.toFixed(5)));
  const ai = actorTf(TI, specs.spec.unreal?.mesh_to_if);
  if (ai) { props.instrument.p.push(ai.p.map((x) => +x.toFixed(4))); props.instrument.q.push(ai.q.map((x) => +x.toFixed(6))); }
  if (fr.props.bow) { const ab = actorTf(fr.props.bow, specs.bow.unreal?.mesh_to_bf); if (ab) { props.bow.p.push(ab.p.map((x) => +x.toFixed(4))); props.bow.q.push(ab.q.map((x) => +x.toFixed(6))); } }
  if (i % 150 === 0 || i === nF - 1) checks.push({ frame: i, component: Object.fromEntries(['hand_l', 'index_03_l', 'middle_03_l', 'hand_r', 'index_02_r', 'head'].map((n) => [n, toUEPos(pose.p.get(n)).map((x) => +x.toFixed(3))])),
    instrument_bridge_top: toUEPos(TI.p).map((x) => +x.toFixed(3)), bow_hair_start: fr.props.bow ? toUEPos(fr.props.bow.p).map((x) => +x.toFixed(3)) : null });
  qa.instrument.push([...TI.R.flat(), ...TI.p].map((x) => +x.toFixed(6)));
  if (fr.props.bow) { props.bow.bf_to_component.push(toUEMatrix(fr.props.bow).map((x) => +x.toFixed(5))); qa.bowT.push([...fr.props.bow.R.flat(), ...fr.props.bow.p].map((x) => +x.toFixed(6))); }
  qa.debug.push(fr.report.debug);
  if (i % 100 === 0) console.log(`${label} frame ${k} (${((Date.now() - T0) / (i + 1)).toFixed(0)} ms/frame)`);
}
for (const n of blenderBones) blender[n] = blender[n].map((v, i, a) => v || a.find((x) => x));
qa.blender = blender; qa.hold = holdInfo;
const ms = (Date.now() - T0) / nF;
const anim = { fps: 30, frames: nF, first_frame: f0, player, scale: 1.0, source: `musician engine on the carriage performance (tools/musician/perf/bake_perf.mjs; base ${basePath})`, time_base: 'frame k at k*1001/30000 s (sequences play 30 fps keys at 0.999)', bones, bone_scale: {},
  rest: Object.fromEntries(rig.bones.map((b) => [b.name, { parent: b.parent, p: toUEPos(b.p).map((x) => +x.toFixed(4)), q: toUEQuat(b.R).map((x) => +x.toFixed(6)) }])) };
fs.writeFileSync(path.join(outDir, `${label}_anim.json`), JSON.stringify(anim));
const propsOut = { fps: 30, frames: nF, units: 'cm, Unreal component space of the MetaHuman (actor at the origin)', instrument_spec: `tools/musician/instruments/${kind}.json`,
  note: 'if_to_component / bf_to_component: column-major 4x4 taking IF / BF metres to component cm (includes the y mirror). Actor transforms p/q need the spec unreal.mesh_to_if.',
  player, kind, score_player: fb.scorePlayer, audio, audio_t0: f0 / SRC_FPS, time_base: 'segment; frame k at k*1001/30000 s', base_anim: basePath, ref_frame: refFrame,
  props, checks, hold: holdInfo, markers: { instrument: { bridge_top_if: [0, 0, 0] }, bow: { hair_start_bf: [0, 0, 0], hair_end_bf: [specs.bowGeo.L, 0, 0] } } };
fs.writeFileSync(path.join(outDir, `${label}_props.json`), JSON.stringify(propsOut));
fs.writeFileSync(path.join(outDir, `${label}_qa.json`), JSON.stringify(qa));
fs.writeFileSync(path.join(outDir, `${label}_joints.json`), JSON.stringify({ player, frames: nF, first_frame: f0, units: 'cm component', joints }));
const rep = metrics.summary();
if (chinHead.length) {
  // how far the chin cup moves against the head over the take (0 = the hold rides rigidly with the head)
  const med = [0, 1, 2].map((j) => chinHead.map((c) => c[j]).sort((a, b) => a - b)[chinHead.length >> 1]);
  const d = chinHead.map((c) => v3.dist(c, med) * 1000).sort((a, b) => a - b);
  rep.chin_slip_vs_head_mm = { mean: +(d.reduce((a, b) => a + b, 0) / d.length).toFixed(2), p95: +d[Math.floor(0.95 * (d.length - 1))].toFixed(2), max: +d[d.length - 1].toFixed(2) };
}
rep.ms_per_frame = +ms.toFixed(2); rep.ref_frame = refFrame; rep.style_overrides = styleOv; rep.base_anim = basePath; rep.score = opt('--score');
fs.writeFileSync(path.join(outDir, `${label}_metrics.json`), JSON.stringify(rep, null, 1));
console.log(`baked ${nF} frames (${ms.toFixed(1)} ms/frame, ref frame ${refFrame}) -> ${outDir}`);
console.log(JSON.stringify(rep.headline, null, 1));

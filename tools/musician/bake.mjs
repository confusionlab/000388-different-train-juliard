// Bake a musician performance to the MetaHuman: MusicianState(t) -> bone locals per frame -> Unreal anim JSON (the format of
// T:/unreal/metahuman/anim/<player>_body_anim.json, imported by tools/unreal/metahuman/ue_anim.py) + props.json (instrument
// and bow transforms) + metrics + a QA file for tools/musician/bl_qa.py (Blender close-ups without Unreal).
//
//   node tools/musician/bake.mjs [--demo] [--player cellist] [--kind cello] [--fps 30] [--t0 0] [--t1 <end>]
//        [--rig tools/musician/rigs/<player>.json] [--base T:/unreal/metahuman/anim/<player>_body_anim.json] [--base-frame 200]
//        [--out T:/unreal/musician/motion/bake/<name>] [--name <name>]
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

const rig = new Rig(JSON.parse(fs.readFileSync(rigPath, 'utf8')));
const baseAnim = JSON.parse(fs.readFileSync(basePath, 'utf8'));
const specs = loadSpec(kind);
let stateFn, duration;
if (!has('--demo')) {
  // the brain: score -> plan -> tracks (src/musician/plan, src/musician/tracks.js)
  const { planPlayer } = await import('../../src/musician/plan/index.js');
  const { createTracks } = await import('../../src/musician/tracks.js');
  const score = JSON.parse(fs.readFileSync(opt('--score', 'tools/musician/scores/cello_demo.json'), 'utf8'));
  const scorePlayer = opt('--score-player', Object.keys(score.players).find((k) => score.players[k].instrument === kind));
  const plan = planPlayer(score, scorePlayer, { spec: specs.spec.provisional ? undefined : specs.spec, bowSpec: specs.bow.provisional ? undefined : specs.bow });
  const tr = createTracks(plan);
  stateFn = (t) => tr.state(t);
  duration = tr.duration;
} else {
  stateFn = makeDemoState(kind, { hairLength: specs.bowGeo.L });
  duration = stateFn(0)._duration;
}
const t0 = +opt('--t0', 0), t1 = +opt('--t1', duration);
const nF = Math.floor((t1 - t0) * fps) + 1;
const P = new Performer(rig, kind, specs, baseAnim, { baseFrame: +opt('--base-frame', 200) });
const keyed = P.keyedBones();
const metrics = new Metrics(rig, specs, P);

const bones = Object.fromEntries(keyed.map((n) => [n, { q: [], p: [] }]));
const props = { instrument: { p: [], q: [], if_to_component: [] }, bow: { p: [], q: [], bf_to_component: [] } };
const qa = { rig: rigPath, fbx: rig.json.fbx, fps, t0, frames: nF, spec: specs.spec, bow: specs.bow, blender: {}, instrument: [], bowT: [], debug: [] };
const blenderBones = new Set();
const blender = {};
const T0 = Date.now();
let prevQ = {};
for (let i = 0; i < nF; i++) {
  const t = t0 + i / fps;
  const S = stateFn(t);
  const fr = P.frame(S, t);
  metrics.add(i, t, S, fr);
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
  props.instrument.if_to_component.push(toUEMatrix(TI).map((x) => +x.toFixed(5)));
  qa.instrument.push([...TI.R.flat(), ...TI.p].map((x) => +x.toFixed(6)));
  if (fr.props.bow) {
    props.bow.bf_to_component.push(toUEMatrix(fr.props.bow).map((x) => +x.toFixed(5)));
    qa.bowT.push([...fr.props.bow.R.flat(), ...fr.props.bow.p].map((x) => +x.toFixed(6)));
  }
  qa.debug.push(fr.report.debug);
}
for (const n of blenderBones) blender[n] = blender[n].map((v, i, a) => v || a.find((x) => x));
qa.blender = blender;
const ms = (Date.now() - T0) / nF;

const anim = { fps, frames: nF, first_frame: 0, player, scale: 1.0, source: 'musician engine (tools/musician/bake.mjs)', bones, bone_scale: {},
  rest: Object.fromEntries(rig.bones.map((b) => [b.name, { parent: b.parent, p: toUEPos(b.p).map((x) => +x.toFixed(4)), q: toUEQuat(b.R).map((x) => +x.toFixed(6)) }])) };
fs.writeFileSync(path.join(outDir, `${player}_body_anim.json`), JSON.stringify(anim));
const propsOut = { fps, frames: nF, units: 'cm, Unreal component space of the MetaHuman (actor at the origin)', instrument_spec: specs.spec.provisional ? 'provisional' : `tools/musician/instruments/${kind}.json`,
  note: 'if_to_component / bf_to_component: column-major 4x4 taking IF / BF metres to component cm (includes the y mirror). Actor transforms p/q need the spec unreal.mesh_to_if.',
  props };
fs.writeFileSync(path.join(outDir, `${player}_props.json`), JSON.stringify(propsOut));
fs.writeFileSync(path.join(outDir, `${player}_qa.json`), JSON.stringify(qa));
const rep = metrics.summary();
rep.ms_per_frame = +ms.toFixed(2);
fs.writeFileSync(path.join(outDir, `${player}_metrics.json`), JSON.stringify(rep, null, 1));
console.log(`baked ${nF} frames (${ms.toFixed(1)} ms/frame) -> ${outDir}`);
console.log(JSON.stringify(rep.headline, null, 1));

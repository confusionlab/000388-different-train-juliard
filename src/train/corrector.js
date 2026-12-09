// Live posture corrector for the 3D quartet: the third animation layer, after the clip and the humanizer.
//
//   base clip (<person>_play, or _human when Baked)  ->  humanizer (humanize.js, live life)  ->  corrector (this, last)
//
// What the capture keeps: WHAT is played and how the body moves (stroke position along the bow, bow changes and
// direction, which string, sounding point (partly), on / off the string, body sway, cues and breaths). What this module
// replaces, every frame, with logic: HOW the instrument is held. Being last, nothing after it can open a contact again.
//
// Violin / viola (pedagogy: Galamian, Flesch, Fischer "Basics"; see docs/TRAIN.md "Live corrector"):
//   instrument  long axis from the chest frame: `instAz` left of the chest's forward, `instEl` above the horizon, rolled
//               `instRoll` about its axis (top towards the bow arm); its back on the left collarbone, the end button
//               against the neck (`endGap`)
//   head        posed relative to the chest (`headTurn` left, `headNod` down, `headTilt` left), then neck + head close
//               the jaw towards the chinrest (at most `headClose` deg, never pitching back); the rest the instrument takes:
//               up / down (`shoulderLift`, `shoulderDrop`; the vertical gap from the jaw's real skin, `chinGap`) and a
//               slide (`chinSlide`); each round ends with skinPush (below); the offset is smoothed (`chinSmooth`)
//   left hand   at a position along the neck (from the capture's hand place, quantised to positions with eased shifts,
//               or `lhPosition`); the neck between the thumb pad (bass side, opposite fingers 1-2: `lhThumb`) and the base
//               of the index finger (treble side); the stopping finger (from the capture) and those below it on the
//               bowed string at their notes, the others hovering (`lhHover`); straight wrist (`lhWrist`); elbow under the
//               instrument; vibrato on held notes (drivers `vib`)
//   bow         the hair on the bowed string at the sounding point (`soundPoint`, `spFollow` of the capture's), square
//               to the string (`bowSkew`), tilted about the strings for the string being played, stick leaning towards
//               the fingerboard (`stickTilt`); off the string the capture's bow; out of reach it slides along itself and
//               the shoulder girdle reaches; keep-out against the neighbours (`keepOut`)
//   right hand  bow hold: bent thumb tip at the frog under the stick, middle and ring fingers draped over the far side
//               opposite it, index on the stick at its middle joint, curved pinky on top near the screw (`bowKnuckle`:
//               the hand comes nearer if the thumb could not reach)
// Cello: endpin on the floor between the knees, the upper back on the sternum (contact `chestX` off the centre line so the
//   neck passes the left side of the head), out of the thighs (`celloPush`, endpin re-planted), the knees to the sides of
//   the lower bout (`kneeHold`, `kneeGap`), feet set apart once (`feetApart`); left hand: knuckles above the fingerboard
//   (`lhKnuckleX/Y`), thumb behind the neck, arched fingers, elbow out; bow and bow hold as above.
// Everyone: feet planted where the clip has them (legs by IK).
// Out of the body (skinPush): skin samples near the instrument against its height field (all its meshes), a continuous
//   push (soft choice of the way out, 4-norm over samples).
//
// Rests: an instrument lowered in the capture (end button well below the collarbone, or steeper than ~45 deg) blends back
// to the capture (smoothed 0.35 s); a bow off the string is the capture's bow (on-string weight smoothed 50 ms).
//
// Pure core: three.js maths only, no DOM, no renderer: it can run in Node or headless Chromium and produce bone
// transforms per frame. Rigs, anchors, instruments are data (corrector_rigs.js); every tunable is in one
// JSON-serialisable object (`params`, exportParams / importParams).
//
// API: const c = createCorrector(drivers, userParams); c.attach(name, gltfRoot, { instrument: 'violin' });
//   per frame: c.restore(); [humanizer restore; mixers]; c.captureBase(); [humanizer.update]; c.update(seg, dt, { hz });
//   c.measure() -> per-player contact metrics of the current pose (for checks); c.stats (cost); c.debugPoints(name).
//   Params: c.params / exportParams() / importParams(obj) / reset() / set(key, value, scope) / get(key, scope).
import * as THREE from 'three';
import { RIGS, INSTRUMENTS } from './corrector_rigs.js';
import { STROKE_PARAMS, buildStrokeTrack, sampleStroke, strokeStale, newStrokeSample } from './bowstroke.js';

const D2R = Math.PI / 180;
const NONE = Object.freeze({});
const sstep = (x) => { x = x < 0 ? 0 : x > 1 ? 1 : x; return x * x * (3 - 2 * x); };
const quintic01 = (x) => { x = x < 0 ? 0 : x > 1 ? 1 : x; return x * x * x * (x * (x * 6 - 15) + 10); };
const clamp = (x, a, b) => (x < a ? a : x > b ? b : x);
const REACH = 0.985;                // bow-stroke model: safety, the hand within this share of the arm's length (elbow never locks)
const PRON_U = 12;                  // bow-stroke model: extra pronation onto the index from the middle of the bow to the tip, deg

// ------------------------------------------------------------------------------------------------ parameters
// groups: 'chin' (violin, viola) and 'cello'. def: value, or { chin, cello }; KIND_DEFAULTS refine per instrument.
export const CORRECTOR_PARAMS = [
  { key: 'instAz', group: 'chin', min: 0, max: 80, step: 1, def: 42, label: 'instrument azimuth, deg left of the chest' },
  { key: 'instEl', group: 'chin', min: -20, max: 30, step: 1, def: 6, label: 'instrument elevation, deg (scroll up)' },
  { key: 'instRoll', group: 'chin', min: 0, max: 60, step: 1, def: 32, label: 'instrument roll, deg (top towards the bow arm)' },
  { key: 'chinGap', group: 'chin', min: -0.01, max: 0.03, step: 0.001, def: 0, label: 'chinrest to jaw gap, m' },
  { key: 'headClose', group: 'chin', min: 0, max: 50, step: 1, def: 25, label: 'neck + head may turn further to close the jaw, deg' },
  { key: 'headTurn', group: 'chin', min: 0, max: 60, step: 1, def: 36, label: 'head turned left (vs the chest), deg' },
  { key: 'headTilt', group: 'chin', min: -10, max: 30, step: 1, def: 10, label: 'head tilted left (vs the chest), deg' },
  { key: 'headNod', group: 'chin', min: -10, max: 40, step: 1, def: 14, label: 'head nodded down (vs the chest), deg' },
  { key: 'shoulderDrop', group: 'chin', min: 0, max: 0.08, step: 0.002, def: 0.05, label: 'instrument may sit lower than the collarbone anchor (the skin is the floor), m' },
  { key: 'chinSlide', group: 'chin', min: 0, max: 0.06, step: 0.002, def: 0.03, label: 'instrument may slide on the collarbone to meet the jaw, m' },
  { key: 'shoulderLift', group: 'chin', min: 0, max: 0.05, step: 0.001, def: 0.035, label: 'instrument may rise off the collarbone (shoulder rest + shoulder), m' },
  { key: 'shoulderHeight', group: 'chin', min: -0.01, max: 0.04, step: 0.001, def: 0, label: 'instrument back above the collarbone, m' },
  { key: 'endGap', group: 'chin', min: -0.01, max: 0.04, step: 0.001, def: 0.004, label: 'end button to the neck, m' },
  { key: 'endpinX', group: 'cello', min: -0.15, max: 0.15, step: 0.005, def: 0.0, label: 'endpin left of the middle between the knees, m' },
  { key: 'chestX', group: 'cello', min: -0.15, max: 0.15, step: 0.005, def: -0.07, label: 'chest contact off the centre (bass side -), m' },
  { key: 'celloRoll', group: 'cello', min: -30, max: 30, step: 1, def: 0, label: 'cello turned, deg (top to the right +)' },
  { key: 'kneeHold', group: 'cello', min: 0, max: 1, step: 0.05, def: 1, label: 'knees close on the lower bout' },
  { key: 'celloPush', group: 'cello', min: 0, max: 0.1, step: 0.005, def: 0.03, label: 'cello may move out of the thighs, m' },
  { key: 'feetApart', group: 'cello', min: 0, max: 1, step: 0.05, def: 0.85, label: 'feet follow the knees apart (share)' },
  { key: 'kneeGap', group: 'cello', min: -0.02, max: 0.05, step: 0.001, def: 0.01, label: 'knee to cello gap, m' },
  { key: 'lhPosition', group: 'both', min: 0, max: 7, step: 1, def: 0, label: 'left-hand position (0 = from the capture)' },
  { key: 'lhThumb', group: 'both', min: 0, max: 1, step: 0.05, def: 0.5, label: 'thumb opposite finger 1 (0) .. 2 (1)' },
  { key: 'lhPitch', group: 'both', min: -20, max: 50, step: 1, def: { chin: 24, cello: 6 }, label: 'left hand turned towards the scroll, deg' },
  { key: 'lhLean', group: 'both', min: -10, max: 60, step: 1, def: { chin: 14, cello: 34 }, label: 'fingers over the fingerboard, deg' },
  { key: 'lhKnuckleX', group: 'cello', min: -0.02, max: 0.05, step: 0.001, def: 0.012, label: 'cello: knuckles out from the A-string edge, m' },
  { key: 'lhKnuckleY', group: 'cello', min: -0.02, max: 0.06, step: 0.001, def: 0.024, label: 'cello: knuckles above the fingerboard, m' },
  { key: 'lhHover', group: 'both', min: 0, max: 0.03, step: 0.001, def: 0.009, label: 'free fingers above the string, m' },
  { key: 'lhWrist', group: 'both', min: 0, max: 1, step: 0.05, def: 0.6, label: 'left wrist straightness' },
  { key: 'lhElbow', group: 'both', min: -1, max: 1, step: 0.05, def: 0, label: 'left elbow (- in, + out)' },
  { key: 'vibrato', group: 'both', min: 0, max: 0.008, step: 0.0005, def: 0.0025, label: 'vibrato amplitude, m' },
  { key: 'soundPoint', group: 'both', min: 0, max: 1, step: 0.02, def: 0.4, label: 'sounding point (0 bridge .. 1 fingerboard)' },
  { key: 'spFollow', group: 'both', min: 0, max: 1, step: 0.05, def: 0.5, label: 'sounding point: share of the capture' },
  { key: 'stickTilt', group: 'both', min: -10, max: 40, step: 1, def: { chin: 12, cello: 8 }, label: 'stick tilted to the fingerboard, deg' },
  { key: 'bowSkew', group: 'both', min: -15, max: 15, step: 0.5, def: 0, label: 'bow off square to the string, deg' },
  { key: 'bowKnuckle', group: 'both', min: 0.01, max: 0.06, step: 0.001, def: 0.03, label: 'bow hold: middle knuckle above the stick, m' },
  { key: 'bowKnuckleMin', group: 'both', min: 0.005, max: 0.04, step: 0.001, def: 0.015, label: 'bow hold: the knuckles at least this far above the stick, m' },
  { key: 'bowCurl', group: 'both', min: 0, max: 1, step: 0.05, def: 0.55, label: 'bow-hold finger curl' },
  { key: 'bowSlant', group: 'both', min: 0, max: 60, step: 1, def: 32, label: 'fingers slanted to the tip, deg' },
  { key: 'bowPronate', group: 'both', min: -30, max: 40, step: 1, def: 14, label: 'hand pronation onto the index, deg' },
  { key: 'rhElbow', group: 'both', min: -1, max: 1, step: 0.05, def: 0, label: 'right elbow (- low, + high)' },
  { key: 'keepOut', group: 'both', min: 0, max: 0.15, step: 0.005, def: 0.09, label: 'bow clearance to neighbours, m' },
  { key: 'chinSmooth', group: 'chin', min: 0, max: 0.3, step: 0.005, def: 0.12, label: 'jaw / body contact smoothing, s' },
  { key: 'smooth', group: 'both', min: 0, max: 0.3, step: 0.005, def: 0.08, label: 'instrument smoothing, s' },
  // the bow-stroke model (bowstroke.js): the bow's travel and the bow arm from the capture's events
  ...STROKE_PARAMS.map((p) => ({ ...p, group: 'both' })),
];
const KIND_DEFAULTS = { viola: { instEl: 4, instRoll: 30, instAz: 40, crossTime: 0.233, vibRate: 6.0, vibWidth: 0.0054 }, violin: {}, cello: {} };
export const CORRECTOR_KEYS = CORRECTOR_PARAMS.map((p) => p.key);
function groupDefaults(group) {
  const o = {};
  for (const p of CORRECTOR_PARAMS) if (p.group === 'both' || p.group === group) o[p.key] = typeof p.def === 'object' ? p.def[group] : p.def;
  return o;
}
export function correctorDefaults() {
  return { version: 1, enabled: true, amount: 1, chin: groupDefaults('chin'), cello: groupDefaults('cello'), players: {} };
}

// ------------------------------------------------------------------------------------------------ the corrector
// opts.strokes: public/train/quartet3d/strokes.json (bow-stroke events, tools/train3d/perf_strokes.py); without it the
// bow follows the capture frame by frame (strokeModel has no effect)
export function createCorrector(drivers, userParams = {}, opts = {}) {
  const strokes = opts.strokes || null;
  const params = correctorDefaults();
  importInto(params, userParams);
  const fps = drivers?.fps || 30000 / 1001, N = drivers?.frames || 1700;
  const players = [];
  const stats = { ms: 0, msAvg: 0, players: 0, fade: 1, reachFrames: 0 };
  let fade = params.enabled ? 1 : 0, lastSeg = -1e9;

  // scratch (no allocation per frame)
  const V = []; for (let i = 0; i < 48; i++) V.push(new THREE.Vector3());
  const Q = []; for (let i = 0; i < 16; i++) Q.push(new THREE.Quaternion());
  const M = []; for (let i = 0; i < 8; i++) M.push(new THREE.Matrix4());
  const S1 = new THREE.Vector3();
  const MX = [new THREE.Matrix4(), new THREE.Matrix4()];
  const QI = new THREE.Quaternion();
  const ONE = new THREE.Vector3(1, 1, 1);
  const sample = (arr, f) => { if (!arr) return 0; const i = Math.min(Math.max(f, 0), arr.length - 1); const a = Math.floor(i), b = Math.min(a + 1, arr.length - 1); return arr[a] + (arr[b] - arr[a]) * (i - a); };

  // ---------------------------------------------------------------- small helpers
  function worldQ(out, obj) { obj.matrixWorld.decompose(S1, out, V[47]); return out; }
  function worldP(out, obj) { return out.setFromMatrixPosition(obj.matrixWorld); }
  function basisQ(out, x, y, z) { M[7].makeBasis(x, y, z); return out.setFromRotationMatrix(M[7]); }
  // distance from p to segment ab; t returned in SEG.t
  const SEG = { t: 0 };
  function segDist(p, a, b) {
    const abx = b.x - a.x, aby = b.y - a.y, abz = b.z - a.z;
    const l2 = abx * abx + aby * aby + abz * abz;
    let t = l2 > 1e-12 ? ((p.x - a.x) * abx + (p.y - a.y) * aby + (p.z - a.z) * abz) / l2 : 0;
    t = t < 0 ? 0 : t > 1 ? 1 : t; SEG.t = t;
    const dx = p.x - (a.x + abx * t), dy = p.y - (a.y + aby * t), dz = p.z - (a.z + abz * t);
    return Math.sqrt(dx * dx + dy * dy + dz * dz);
  }
  // write a world-space rotation into a bone (parent's world quaternion known)
  function setWorldQ(bone, qWorld, qParent) { bone.quaternion.copy(qParent).invert().multiply(qWorld); }
  // write a world matrix into an object's local position / quaternion (scale left alone)
  function setWorldM(obj, Mw) {
    M[6].copy(obj.parent.matrixWorld).invert().multiply(Mw);
    M[6].decompose(obj.position, obj.quaternion, S1);
  }
  // linear blend skinning of an anchor (mean of a few skinned vertices)
  function lbs(out, anc) {
    out.set(0, 0, 0);
    const vs = anc.verts;
    for (let i = 0; i < vs.length; i++) {
      const v = vs[i];
      for (let k = 0; k < v.n; k++) {
        const t = V[46].copy(v.loc[k]).applyMatrix4(v.bone[k].matrixWorld);
        out.addScaledVector(t, v.w[k]);
      }
    }
    return out.multiplyScalar(1 / vs.length);
  }
  function lbsVert(out, v) {
    out.set(0, 0, 0);
    for (let k = 0; k < v.n; k++) out.addScaledVector(V[46].copy(v.loc[k]).applyMatrix4(v.bone[k].matrixWorld), v.w[k]);
    return out;
  }
  function capEnds(pl, c, A, B) {           // world end points of a capsule
    worldP(A, c.ba); worldP(B, c.bb);
    if (c.shrinkB) B.lerp(A, c.shrinkB);
    return c.r * pl.ws;
  }
  // signed distance of p to capsule c (also the outward normal into `nrm` if given)
  function capSD(pl, c, p, nrm) {
    const A = V[44], B = V[45];
    const r = capEnds(pl, c, A, B);
    const d = segDist(p, A, B);
    if (nrm) { nrm.copy(A).lerp(B, SEG.t).sub(p).multiplyScalar(-1); const l = nrm.length(); if (l > 1e-9) nrm.multiplyScalar(1 / l); else nrm.set(0, 1, 0); }
    return d - r;
  }

  // ---------------------------------------------------------------- attach (once per character)
  function attach(name, root, info = {}) {
    const kind = info.instrument;
    const I = INSTRUMENTS[kind];
    if (!I) return null;
    const group = kind === 'cello' ? 'cello' : 'chin';
    let rig = null, rigName = null;
    root.traverse((o) => { if (!rig && o.isBone) for (const [k, r] of Object.entries(RIGS)) if (r.match.test(o.name)) { rig = r; rigName = k; } });
    if (!rig) { console.warn('corrector: no rig matches', name); return null; }
    const byName = {};
    root.traverse((o) => { if (o.isBone || o.isObject3D) byName[o.name.replace(rig.strip, '')] = byName[o.name.replace(rig.strip, '')] || o; });
    const b = {};
    for (const [k, n] of Object.entries(rig.bones)) { b[k] = byName[n]; if (!b[k]) { console.warn('corrector: bone missing', name, n); return null; } }
    let body = null;
    root.traverse((o) => { if (o.isSkinnedMesh && o.layers.mask === 1 && !o.userData.lookShell && (!body || o.geometry.attributes.position.count > body.geometry.attributes.position.count)) body = o; });
    if (!body) { console.warn('corrector: no skinned mesh', name); return null; }
    root.updateMatrixWorld(true);
    const sk = body.skeleton;
    const bindW = new Map();                  // bone -> bind matrix in character space
    const bindOf = (bone) => {
      if (bindW.has(bone)) return bindW.get(bone);
      const i = sk.bones.indexOf(bone);
      let m;
      if (i >= 0) m = new THREE.Matrix4().copy(sk.boneInverses[i]).invert();
      else m = new THREE.Matrix4().copy(bindOf(bone.parent)).multiply(new THREE.Matrix4().compose(bone.position, bone.quaternion, bone.scale));
      bindW.set(bone, m);
      return m;
    };
    const bp = (bone) => new THREE.Vector3().setFromMatrixPosition(bindOf(bone));
    const bq = (bone) => { const q = new THREE.Quaternion(); bindOf(bone).decompose(new THREE.Vector3(), q, new THREE.Vector3()); return q; };
    const pos = body.geometry.attributes.position, nor = body.geometry.attributes.normal;
    const si = body.geometry.attributes.skinIndex, sw = body.geometry.attributes.skinWeight;
    const boneIndex = (bone) => sk.bones.indexOf(bone);

    // anchors on the skin
    const anchors = {};
    const tv = new THREE.Vector3(), tn = new THREE.Vector3();
    for (const [an, A] of Object.entries(rig.anchors)) {
      const ref = bp(b[A.ref]);
      const nrm = new THREE.Vector3(...A.nrm).normalize();
      const ids = A.bones.map((k) => boneIndex(b[k])).filter((i) => i >= 0);
      const cand = [];
      for (let i = 0; i < pos.count; i++) {
        tv.fromBufferAttribute(pos, i);
        const dx = tv.x - ref.x, dy = tv.y - ref.y, dz = tv.z - ref.z;
        if (dx < A.lat[0] || dx > A.lat[1] || dy < A.up[0] || dy > A.up[1] || dz < A.fwd[0] || dz > A.fwd[1]) continue;
        if (nor) { tn.fromBufferAttribute(nor, i); if (tn.dot(nrm) < A.minDot) continue; }
        let ws = 0; for (let k = 0; k < 4; k++) if (ids.includes(si.getComponent(i, k))) ws += sw.getComponent(i, k);
        if (ws < 0.5) continue;
        cand.push(i);
      }
      let pick = cand;
      if (cand.length > A.k) {
        const P = (i) => tv.fromBufferAttribute(pos, i).clone();
        if (A.pick === 'centre') {
          const c = new THREE.Vector3(); for (const i of cand) c.add(P(i)); c.multiplyScalar(1 / cand.length);
          pick = cand.slice().sort((x, y) => P(x).distanceTo(c) - P(y).distanceTo(c)).slice(0, A.k);
        } else {
          const key = { up: (p) => p.y, fwd: (p) => p.z, lat: (p) => p.x, '-lat': (p) => -p.x }[A.pick] || ((p) => p.y);
          pick = cand.slice().sort((x, y) => key(P(y)) - key(P(x))).slice(0, A.k);
        }
      }
      const verts = [];
      for (const i of pick) {
        tv.fromBufferAttribute(pos, i);
        const v = { n: 0, w: [], bone: [], loc: [] };
        for (let k = 0; k < 4; k++) {
          const w = sw.getComponent(i, k); if (w <= 0) continue;
          const bi = si.getComponent(i, k);
          v.w.push(w); v.bone.push(sk.bones[bi]);
          v.loc.push(tv.clone().applyMatrix4(body.bindMatrix).applyMatrix4(sk.boneInverses[bi])); v.n++;
        }
        const s = v.w.reduce((a, c) => a + c, 0); v.w = v.w.map((w) => w / s);
        verts.push(v);
      }
      if (!verts.length) {                    // fallback: the box centre, rigid on the reference bone
        console.warn('corrector: no skin found for anchor', name, an);
        const c = ref.clone().add(new THREE.Vector3((A.lat[0] + A.lat[1]) / 2, (A.up[0] + A.up[1]) / 2, (A.fwd[0] + A.fwd[1]) / 2));
        verts.push({ n: 1, w: [1], bone: [b[A.ref]], loc: [c.applyMatrix4(new THREE.Matrix4().copy(bindOf(b[A.ref])).invert())] });
      }
      const bindPos = new THREE.Vector3(); for (const i of pick) bindPos.add(tv.fromBufferAttribute(pos, i)); if (pick.length) bindPos.multiplyScalar(1 / pick.length);
      anchors[an] = { verts, n: cand.length, bindPos };
    }
    // capsules
    const capsules = {};
    for (const [cn, C] of Object.entries(rig.capsules)) {
      const A = bp(b[C.a]), B = bp(b[C.b]); if (C.shrinkB) B.lerp(A, C.shrinkB);
      const ids = C.bones.map((k) => boneIndex(b[k])).filter((i) => i >= 0);
      const ds = [];
      for (let i = 0; i < pos.count; i += 2) {
        let ws = 0; for (let k = 0; k < 4; k++) if (ids.includes(si.getComponent(i, k))) ws += sw.getComponent(i, k);
        if (ws < 0.6) continue;
        tv.fromBufferAttribute(pos, i);
        ds.push(segDist(tv, A, B));
      }
      ds.sort((x, y) => x - y);
      capsules[cn] = { ba: b[C.a], bb: b[C.b], shrinkB: C.shrinkB || 0, r: ds.length ? ds[Math.floor(ds.length * C.pct)] : 0.04, name: cn };
    }
    // frames in bone space: chest (left, up, fwd of the character), head (character axes)
    const L0 = new THREE.Vector3(1, 0, 0), U0 = new THREE.Vector3(0, 1, 0), F0 = new THREE.Vector3(0, 0, 1);
    const chestLeft = bp(b.armL).sub(bp(b.armR)).normalize();
    const chestUp = bp(b.neck).sub(bp(b.spine1)); chestUp.addScaledVector(chestLeft, -chestUp.dot(chestLeft)).normalize();
    const chestFwd = new THREE.Vector3().crossVectors(chestLeft, chestUp);
    const qChestF = bq(b.chest).invert().multiply(basisQ(new THREE.Quaternion(), chestLeft, chestUp, chestFwd));
    const qHeadF = bq(b.head).invert();
    // hands
    const hands = {};
    for (const side of ['L', 'R']) {
      const hb = side === 'L' ? b.handL : b.handR;
      const ch = {}; for (const [fn, names] of Object.entries(rig.fingers[side])) { ch[fn] = names.map((n) => byName[n]); if (ch[fn].some((x) => !x)) { console.warn('corrector: finger missing', name, fn); return null; } }
      const H = bp(hb), I1 = bp(ch.index[0]), M1 = bp(ch.middle[0]), P1 = bp(ch.pinky[0]);
      const f = M1.clone().sub(H).normalize();
      const a = I1.clone().sub(P1); a.addScaledVector(f, -a.dot(f)).normalize();
      const p = side === 'L' ? new THREE.Vector3().crossVectors(f, a) : new THREE.Vector3().crossVectors(a, f);
      const qHandF = bq(hb).invert().multiply(basisQ(new THREE.Quaternion(), f, a, new THREE.Vector3().crossVectors(f, a)));
      const fingers = {};
      for (const [fn, chain] of Object.entries(ch)) {
        const thumb = fn === 'thumb';
        const J = chain.map((x) => bp(x));
        const qbw = chain.map((x) => bq(x));
        const qpar = bq(chain[0].parent);
        const fz = { name: fn, bones: chain, pos: chain.map((x) => x.position.clone()), qb: [], flex: [], abd: null, ang: [0, 0, 0], abdAng: 0, lim: [], cap: [new THREE.Quaternion(), new THREE.Quaternion(), new THREE.Quaternion()],
          P: [new THREE.Vector3(), new THREE.Vector3(), new THREE.Vector3(), new THREE.Vector3()], W: [new THREE.Quaternion(), new THREE.Quaternion(), new THREE.Quaternion()], ql: [new THREE.Quaternion(), new THREE.Quaternion(), new THREE.Quaternion()] };
        const curl = thumb ? p.clone().multiplyScalar(0.55).addScaledVector(a, -0.85).normalize() : p;
        for (let j = 0; j < 3; j++) {
          const par = j === 0 ? qpar : qbw[j - 1];
          fz.qb.push(par.clone().invert().multiply(qbw[j]));
          const dir = J[j + 1].clone().sub(J[j]).normalize();
          const k = new THREE.Vector3().crossVectors(dir, curl).normalize();
          fz.flex.push(k.applyQuaternion(qbw[j].clone().invert()));
          if (j === 0) {
            const m = thumb ? new THREE.Vector3().crossVectors(dir, new THREE.Vector3().crossVectors(dir, curl)).normalize() : p.clone();
            fz.abd = m.applyQuaternion(qbw[0].clone().invert());
          }
        }
        fz.lim = thumb ? [[-0.5, 1.1], [-0.25, 1.1], [-0.2, 1.4]] : [[-0.25, 1.65], [0.0, 1.95], [0.0, 1.45]];
        fz.abdLim = thumb ? [-0.9, 0.9] : [-0.3, 0.3];
        fingers[fn] = fz;
      }
      const fore = side === 'L' ? b.foreL : b.foreR;
      hands[side] = { hand: hb, fore, arm: side === 'L' ? b.armL : b.armR, qHandF, fingers, iPos: ch.index[0].position.clone(), mPos: ch.middle[0].position.clone(),
        la: fore.position.length(), lf: hb.position.length(), twistAx: hb.position.clone().normalize(), pole: new THREE.Vector3(), poleOk: false,
        W: new THREE.Vector3(), qT: new THREE.Quaternion(), capP: new THREE.Vector3(), capQ: new THREE.Quaternion(), capE: new THREE.Vector3(), capS: new THREE.Vector3(), wc: new THREE.Vector3(),
        tgt: [0, 1, 2, 3, 4].map(() => new THREE.Vector3()), list: Object.values(fingers), thumbLen: fingers.thumb.pos[1].length() + fingers.thumb.pos[2].length() + fingers.thumb.pos[3].length() };
    }
    // instrument and bow: meshes, markers and strings in the bone's frame
    const meshOf = (bone) => { let m = null; bone.traverse((o) => { if (o.isMesh && o.layers.mask === 1 && (!m || o.geometry.attributes.position.count > m.geometry.attributes.position.count)) m = o; }); return m; };
    const instMesh = meshOf(b.instrument), bowMesh = meshOf(b.bow);
    if (!instMesh || !bowMesh) { console.warn('corrector: instrument / bow mesh missing', name); return null; }
    const relI = new THREE.Matrix4().copy(b.instrument.matrixWorld).invert().multiply(instMesh.matrixWorld);
    const relB = new THREE.Matrix4().copy(b.bow.matrixWorld).invert().multiply(bowMesh.matrixWorld);
    { const sc = new THREE.Vector3(), q = new THREE.Quaternion(), t = new THREE.Vector3(); relI.decompose(t, q, sc); relI.compose(t, q, ONE); relB.decompose(t, q, sc); relB.compose(t, q, ONE); }
    const g = (p) => new THREE.Vector3(p[0], p[2], -p[1]);          // Blender instrument space -> glTF mesh space
    const mk = {}; for (const [k, p] of Object.entries(I.markers)) mk[k] = g(p);
    const st = I.strings, mm = 1e-3;
    const strings = [];
    const bridge = I.markers.bridge_top, nut = I.markers.nut;
    for (let i = 0; i < 4; i++) {
      const xb = (i - 1.5) * st.bridgeSp, xn = (i - 1.5) * st.nutSp;
      const zb = bridge[2] - (st.bridgeR - Math.sqrt(st.bridgeR ** 2 - xb ** 2)) * mm + 0.0004;
      const zn = nut[2] - (st.fbR - Math.sqrt(st.fbR ** 2 - xn ** 2)) * mm + 0.0006;
      strings.push({ B: g([xb * mm, bridge[1], zb]), N: g([xn * mm, nut[1], zn]) });
    }
    const yFbEnd = nut[1] - st.fbLen * mm;                          // along (Blender y) where the fingerboard ends
    const strLen = nut[1] - bridge[1];
    // neck profile (from the mesh): half widths and back / top along the neck
    const gp = instMesh.geometry.attributes.position;
    const sScale = kind === 'cello' ? 755 / 355 : kind === 'viola' ? 410 / 355 : 1;
    const neckLen = (kind === 'cello' ? 0.28 : 0.13 * sScale);
    // height field of the whole instrument (all its meshes, in the main mesh's space): per (x, along) cell the lowest and
    // highest surface, and the cell's distance to the outline; a point is inside when between them (depth = nearest way out)
    const hf = buildHF(b.instrument, instMesh, kind === 'cello' ? 0.008 : 0.004);
    // neck profile from it (every mesh of the instrument: neck, fingerboard, strings): bass / treble half widths, back, top
    const neck = [];
    for (let k = 0; k <= 8; k++) {
      const y = nut[1] - 0.9 * neckLen * k / 8;               // (short of the heel: the body's upper bout is not the neck)
      const iz = Math.floor((-y - hf.z0) / hf.cell);
      let xn = 0, xf = 0, lo = 1, hi = -1;
      for (let ix = 0; ix < hf.nx; ix++) {
        const x = hf.x0 + (ix + 0.5) * hf.cell; if (Math.abs(x) > 0.05 * sScale) continue;
        const i = iz * hf.nx + ix; if (!(hf.lo[i] < 1e8)) continue;
        xn = Math.min(xn, x - 0.5 * hf.cell); xf = Math.max(xf, x + 0.5 * hf.cell); lo = Math.min(lo, hf.lo[i]); hi = Math.max(hi, hf.hi[i]);
      }
      neck.push({ y, hwN: -xn || 0.011 * sScale, hwF: xf || 0.012 * sScale, lo: lo < 1 ? lo : -0.01, hi: hi > -1 ? hi : 0.012 });
    }
    // body sample points for penetration (outline-first voxel subsample) and, for the cello, the neck and scroll
    const yHeel = nut[1] - neckLen;
    const pick = (sel, cell, max) => {
      const cells = new Map();
      for (let i = 0; i < gp.count; i += 1) {
        tv.fromBufferAttribute(gp, i);
        if (!sel(tv)) continue;
        const key = `${Math.floor(tv.x / cell)},${Math.floor(tv.y / cell)},${Math.floor(tv.z / cell)}`;
        const r = tv.x * tv.x + tv.y * tv.y * 0.3;
        const c = cells.get(key);
        if (!c || r > c.r) cells.set(key, { p: tv.clone(), r });
      }
      let pts = [...cells.values()].map((c) => c.p);
      while (pts.length > max) pts = pts.filter((_, i) => i % 2 === 0);
      return pts;
    };
    const bodyPts = pick((p) => -p.z < yHeel, kind === 'cello' ? 0.06 : 0.025, 72);
    const neckPts = pick((p) => -p.z >= yHeel, kind === 'cello' ? 0.04 : 0.02, 24);
    const backPts = [mk.shoulder || mk.end, ...(mk.shoulder ? [g([0.03, 0.03, I.markers.shoulder[2] * 0.9]), g([-0.03, 0.03, I.markers.shoulder[2] * 0.9]), g([0, 0.075, I.markers.shoulder[2]])] : [])];
    // cello: the back surface across the instrument at the chest marker (for the off-centre chest contact)
    // skin samples (a voxel subsample of the skin on these bones): all of them for the penetration metric; those that can
    // touch the instrument (`near`) also every frame, to keep the instrument out of the body
    const skin = [];
    {
      const keys = ['head', 'neck', 'chest', 'spine1', 'clavL', 'clavR', 'armL', 'armR', 'thighL', 'thighR', 'kneeL', 'kneeR'];
      const ids = keys.map((k) => boneIndex(b[k]));
      const cells = new Map();
      for (let i = 0; i < pos.count; i++) {
        let best = -1, bw = 0;
        for (let k = 0; k < 4; k++) { const j = ids.indexOf(si.getComponent(i, k)); if (j >= 0 && sw.getComponent(i, k) > bw) { bw = sw.getComponent(i, k); best = j; } }
        if (best < 0 || bw < 0.5) continue;
        tv.fromBufferAttribute(pos, i).applyMatrix4(body.bindMatrix);
        const key = `${Math.floor(tv.x / 0.02)},${Math.floor(tv.y / 0.02)},${Math.floor(tv.z / 0.02)}`;
        if (!cells.has(key)) cells.set(key, { i, tag: keys[best] });
      }
      for (const { i, tag } of cells.values()) {
        tv.fromBufferAttribute(pos, i);
        const v = { n: 0, w: [], bone: [], loc: [], tag, bind: tv.clone().applyMatrix4(body.bindMatrix) };
        for (let k = 0; k < 4; k++) {
          const w = sw.getComponent(i, k); if (w <= 0) continue;
          const bi = si.getComponent(i, k);
          v.w.push(w); v.bone.push(sk.bones[bi]); v.loc.push(tv.clone().applyMatrix4(body.bindMatrix).applyMatrix4(sk.boneInverses[bi])); v.n++;
        }
        const sum = v.w.reduce((a, c) => a + c, 0); v.w = v.w.map((w) => w / sum);
        skin.push(v);
      }
    }
    // loose cloth (a skirt between the knees, a sleeve): samples far outside their limb's capsule are not the body
    const limbCap = { thighL: 'thighL', thighR: 'thighR', kneeL: 'thighL', kneeR: 'thighR', armL: 'upperArmL', armR: 'upperArmR' };
    for (const v of skin) {
      const cn = limbCap[v.tag]; if (!cn || !capsules[cn]) continue;
      v.limb = cn;
      const C = capsules[cn], A = bp(C.ba), B = bp(C.bb);
      if (segDist(v.bind, A, B) > 1.7 * C.r) v.cloth = true;
    }
    // per frame (violin, viola): the skin round the left collarbone, the neck and the lower left face only
    const clavA = anchors.clavL.bindPos, jawA = anchors.jawL.bindPos;
    const near = kind === 'cello' ? skin.filter((v) => v.limb && /^(thigh|knee)/.test(v.tag) && segDist(v.bind, bp(capsules[v.limb].ba), bp(capsules[v.limb].bb)) < 1.25 * capsules[v.limb].r) : skin.filter((v) => !v.cloth && (
      (v.tag === 'head' && v.bind.distanceTo(jawA) < 0.075) || v.tag === 'neck' ||
      (['chest', 'spine1', 'clavL'].includes(v.tag) && v.bind.distanceTo(clavA) < 0.15)));
    const nearW = near.map(() => new THREE.Vector3());
    const backAt = [];
    if (kind === 'cello') {
      for (let k = 0; k <= 30; k++) {
        const x = -0.15 + k * 0.01; let lo = 0;
        for (let i = 0; i < gp.count; i++) { tv.fromBufferAttribute(gp, i); if (Math.abs(tv.x - x) < 0.008 && Math.abs(-tv.z - I.markers.chest[1]) < 0.02) lo = Math.min(lo, tv.y); }
        backAt.push(lo || mk.chest.y);
      }
    }
    // bow
    const bw = I.bow;
    const bow = { hairFrog: g(bw.hairFrog), hairTip: g(bw.hairTip), tip: g(bw.tip), stickY: bw.stickZ, screw: bw.screw };
    bow.hairLen = bow.hairFrog.distanceTo(bow.hairTip);

    const pl = {
      name, kind, group, rigName, root, b, body, d: drivers?.players?.[name] || null, anchors, capsules, hands, qChestF, qHeadF,
      inst: { mesh: instMesh, rel: relI, relInv: relI.clone().invert(), mk, strings, neck, yFbEnd, strLen, bodyPts, neckPts, backPts, backAt, I, hf, d: kind === 'cello' ? 1 : -1, tilt: I.tilt }, skin, near, nearW,
      bow: { mesh: bowMesh, rel: relB, relInv: relB.clone().invert(), ...bow },
      ws: 1, keep: [], saved: [], dirty: false,
      state: { init: false, footInit: false, footOff: [new THREE.Vector3(), new THREE.Vector3()], up: 1, upInit: false, on: 1, onInit: false, knee: [0, 0], acc: new THREE.Vector3(), blk: new THREE.Vector3(), M0: new THREE.Matrix4(), accInit: false, Mf: new THREE.Matrix4(), WA: new THREE.Vector3(), girdDir: new THREE.Vector3(1, 0, 0), gird: 0, shift: 0, scale: 1, pF: new THREE.Vector3(), qF: new THREE.Quaternion(), pos: 1, posFrom: 1, posT0: -1, lastSeg: -1, vibPh: 0, hPos: 0 },
      P: {}, base: { footP: [new THREE.Vector3(), new THREE.Vector3()], footQ: [new THREE.Quaternion(), new THREE.Quaternion()], kneeP: [new THREE.Vector3(), new THREE.Vector3()], ok: false },
      cap: { inst: new THREE.Matrix4(), bow: new THREE.Matrix4(), s: 1.5, u: 0.5, sp: 0.4, stop: 0, posD: 0, up: 1, on: 0 },
      out: { inst: new THREE.Matrix4(), bow: new THREE.Matrix4(), w: 0, up: 0, J: new THREE.Vector3(), T: new THREE.Vector3(), s: 1.5, u: 0.5, sp: 0.4, stop: 0, pos: 1, lift: 0, headDeg: 0, stopStr: 1, contact: new THREE.Vector3() },
    };
    for (let i = 0; i < 6; i++) pl.keep.push({ c: new THREE.Vector3(), r: 0 });
    // the bones this module writes: put back before the clip / humanizer pose the next frame
    const writes = ['neck', 'head', 'clavL', 'clavR', 'armL', 'foreL', 'handL', 'armR', 'foreR', 'handR', 'thighL', 'kneeL', 'footL', 'thighR', 'kneeR', 'footR', 'instrument', 'bow'].map((k) => b[k]);
    for (const s of ['L', 'R']) for (const fz of Object.values(hands[s].fingers)) writes.push(fz.bones[0], fz.bones[1], fz.bones[2]);
    pl.saved = writes.map((bone) => ({ bone, q: new THREE.Quaternion(), p: new THREE.Vector3() }));
    pl.ws = new THREE.Vector3().setFromMatrixColumn(root.matrixWorld, 0).length();
    kindDefaults(pl, userParams?.[group]);
    // bow-stroke model: events of this player, the track built from them (rebuilt when one of its parameters changes)
    pl.ev = strokes?.players?.[name] || null; pl.stroke = null; pl.SS = newStrokeSample();
    pl.seed = pl.d?.seed || players.length + 1;
    if (pl.ev) { resolveParams(pl); buildStroke(pl); }
    pl.rb = info.clip ? restBowTrack(info.clip, b.bow.name) : null;
    players.push(pl);
    return pl;
  }

  // ---------------------------------------------------------------- per-frame plumbing
  function restore() {
    for (const pl of players) {
      if (!pl.dirty) continue;
      for (const s of pl.saved) { s.bone.quaternion.copy(s.q); s.bone.position.copy(s.p); }
      pl.dirty = false;
    }
  }
  // after the mixers, before the humanizer: where the clip has the feet (the humanizer turns the hips)
  function captureBase() {
    if (!(params.enabled || fade > 0)) return;
    for (const pl of players) {
      const b = pl.b;
      b.toeL.updateWorldMatrix(true, false); b.toeR.updateWorldMatrix(true, false);
      worldP(pl.base.footP[0], b.footL); worldP(pl.base.footP[1], b.footR);
      worldQ(pl.base.footQ[0], b.footL); worldQ(pl.base.footQ[1], b.footR);
      worldP(pl.base.kneeP[0], b.kneeL); worldP(pl.base.kneeP[1], b.kneeR);
      pl.base.ok = true;
    }
  }
  // the clip's own bow track (key per frame, local to the root), raw and smoothed zero-phase (sigma 6 frames): off the
  // string the model takes the smoothed one, so a bow going to rest or coming back from it never snaps
  function restBowTrack(clip, boneName) {
    const tp = clip.tracks.find((t) => t.name === boneName + '.position'), tq = clip.tracks.find((t) => t.name === boneName + '.quaternion');
    if (!tp || !tq || tp.times.length !== tq.times.length) return null;
    const n = tp.times.length, P0 = Float32Array.from(tp.values), Q0 = Float32Array.from(tq.values);
    for (let i = 1; i < n; i++) {                                   // one hemisphere
      const d = Q0[4 * i] * Q0[4 * i - 4] + Q0[4 * i + 1] * Q0[4 * i - 3] + Q0[4 * i + 2] * Q0[4 * i - 2] + Q0[4 * i + 3] * Q0[4 * i - 1];
      if (d < 0) for (let k = 0; k < 4; k++) Q0[4 * i + k] = -Q0[4 * i + k];
    }
    const sm = (src, w) => {
      const out = new Float32Array(src.length), sg = 6, r = 18, wt = [];
      let ws = 0; for (let k = -r; k <= r; k++) { const v = Math.exp(-0.5 * (k / sg) ** 2); wt.push(v); ws += v; }
      for (let i = 0; i < n; i++) for (let c = 0; c < w; c++) { let acc = 0; for (let k = -r; k <= r; k++) acc += wt[k + r] * src[w * clamp(i + k, 0, n - 1) + c]; out[w * i + c] = acc / ws; }
      if (w === 4) for (let i = 0; i < n; i++) { const l = Math.hypot(out[4 * i], out[4 * i + 1], out[4 * i + 2], out[4 * i + 3]) || 1; for (let c = 0; c < 4; c++) out[4 * i + c] /= l; }
      return out;
    };
    return { n, t0: tp.times[0], dtk: n > 1 ? (tp.times[n - 1] - tp.times[0]) / (n - 1) : 1, P0, Q0, P1: sm(P0, 3), Q1: sm(Q0, 4) };
  }
  // local matrix of a track pair at key position k (linear / normalised-linear between keys)
  function trackM(out, Pa, Qa, k, n) {
    const i = clamp(Math.floor(k), 0, n - 1), j = Math.min(i + 1, n - 1), f = clamp(k - i, 0, 1);
    V[44].set(Pa[3 * i] + (Pa[3 * j] - Pa[3 * i]) * f, Pa[3 * i + 1] + (Pa[3 * j + 1] - Pa[3 * i + 1]) * f, Pa[3 * i + 2] + (Pa[3 * j + 2] - Pa[3 * i + 2]) * f);
    Q[12].set(Qa[4 * i] + (Qa[4 * j] - Qa[4 * i]) * f, Qa[4 * i + 1] + (Qa[4 * j + 1] - Qa[4 * i + 1]) * f, Qa[4 * i + 2] + (Qa[4 * j + 2] - Qa[4 * i + 2]) * f, Qa[4 * i + 3] + (Qa[4 * j + 3] - Qa[4 * i + 3]) * f).normalize();
    return out.compose(V[44], Q[12], ONE);
  }
  function buildStroke(pl) {
    pl.stroke = buildStrokeTrack(pl.ev, pl.P, { fps, frames: N, hairLen: pl.bow.hairLen, level: drivers?.level || null, seed: pl.seed, kind: pl.kind });
  }
  function resolveParams(pl) {
    const grp = params[pl.group], own = params.players[pl.name] || NONE;
    for (const p of CORRECTOR_PARAMS) {
      if (p.group !== 'both' && p.group !== pl.group) continue;
      let v = grp[p.key];
      if (own[p.key] !== undefined) v = own[p.key];
      pl.P[p.key] = Number.isFinite(v) ? v : (typeof p.def === 'object' ? p.def[pl.group] : p.def);
    }
  }

  // ---------------------------------------------------------------- geometry of the instrument (world)
  // instrument frame from its mesh's world matrix: origin O, X treble, Y top normal, Z towards the end (scroll is -Z)
  const IO = new THREE.Vector3(), IX = new THREE.Vector3(), IY = new THREE.Vector3(), IZ = new THREE.Vector3();
  function instFrame(pl, Mbone, O = IO, X = IX, Y = IY, Z = IZ) {
    M[5].multiplyMatrices(Mbone, pl.inst.rel);
    O.setFromMatrixPosition(M[5]);
    X.setFromMatrixColumn(M[5], 0).normalize(); Y.setFromMatrixColumn(M[5], 1).normalize(); Z.setFromMatrixColumn(M[5], 2).normalize();
    return M[5];
  }
  const toW = (out, Mmesh, p) => out.copy(p).applyMatrix4(Mmesh);
  // the point of string s (0..3, fractional between strings) at along-coordinate y (Blender y, metres), canonical coords
  function stringPoint(out, pl, s, y) {
    const S = pl.inst.strings, i0 = clamp(Math.floor(s), 0, 3), i1 = Math.min(i0 + 1, 3), f = clamp(s - i0, 0, 1);
    const t0 = (y - pl.inst.I.markers.nut[1]) / (pl.inst.I.markers.bridge_top[1] - pl.inst.I.markers.nut[1]);
    const a = V[40].copy(S[i0].N).lerp(S[i0].B, t0), c = V[41].copy(S[i1].N).lerp(S[i1].B, t0);
    return out.copy(a).lerp(c, f);
  }
  function neckAt(pl, y) {                    // neck profile at along y (interpolated)
    const nk = pl.inst.neck, k = clamp((nk[0].y - y) / (nk[0].y - nk[nk.length - 1].y) * (nk.length - 1), 0, nk.length - 1);
    const i = Math.floor(k), j = Math.min(i + 1, nk.length - 1), f = k - i, A = nk[i], B = nk[j];
    NK.hwN = A.hwN + (B.hwN - A.hwN) * f; NK.hwF = A.hwF + (B.hwF - A.hwF) * f; NK.lo = A.lo + (B.lo - A.lo) * f; NK.hi = A.hi + (B.hi - A.hi) * f;
    return NK;
  }
  const NK = { hwN: 0, hwF: 0, lo: 0, hi: 0 };
  // tilt of the bow about the strings for string coordinate s (deg), and the inverse
  function tiltOf(pl, s) { const T = pl.inst.tilt, i = clamp(Math.floor(s), 0, 2), f = clamp(s - i, -0.5, 1.5); return T[i] + (T[i + 1] - T[i]) * f; }   // linear past the outer strings
  function sOfTilt(pl, th) {
    const T = pl.inst.tilt, dir = T[3] > T[0] ? 1 : -1, x = th * dir;
    if (x <= T[0] * dir) return clamp((x - T[0] * dir) / ((T[1] - T[0]) * dir), -0.4, 0);
    for (let i = 0; i < 3; i++) if (x <= T[i + 1] * dir) return i + (x - T[i] * dir) / ((T[i + 1] - T[i]) * dir);
    return 3 + clamp((x - T[3] * dir) / ((T[3] - T[2]) * dir), 0, 0.4);
  }
  const semis = (pl) => (pl.kind === 'cello' ? [0, 1, 2, 3] : [0, 2, 3, 5]);
  const POS_SEMI = { chin: [2, 3.5, 5, 7, 8.5, 10, 12], cello: [2, 3, 4, 5, 7, 9, 11] };
  const alongOfSemi = (pl, n) => pl.inst.I.markers.nut[1] - pl.inst.strLen * (1 - Math.pow(2, -n / 12));

  // ---------------------------------------------------------------- capture analysis (what is played)
  function analyse(pl, f) {
    const b = pl.b, C = pl.cap, d = pl.d;
    C.inst.copy(b.instrument.matrixWorld); C.bow.copy(b.bow.matrixWorld);
    const Mi = instFrame(pl, C.inst);
    M[4].copy(Mi).invert();                                       // world -> canonical (scaled)
    // bow in the instrument's canonical frame
    M[3].multiplyMatrices(C.bow, pl.bow.rel);
    const hf = V[0].copy(pl.bow.hairFrog).applyMatrix4(M[3]).applyMatrix4(M[4]);
    const ht = V[1].copy(pl.bow.hairTip).applyMatrix4(M[3]).applyMatrix4(M[4]);
    const ax = V[2].copy(ht).sub(hf); const hl = ax.length(); ax.multiplyScalar(1 / Math.max(hl, 1e-6));
    // tilt about the strings: angle of the bow in the cross-section (x across, y normal)
    const th = Math.atan2(ax.y, pl.inst.d * ax.x) / D2R;
    C.s = clamp(sOfTilt(pl, th), 0, 3);
    // the hair's point nearest the string line at the bowed string: stroke position and sounding point
    const sp0 = stringPoint(V[3], pl, Math.round(C.s), pl.inst.I.markers.bridge_top[1] + 0.03);
    const t = clamp(V[4].copy(sp0).sub(hf).dot(ax) / hl, 0, 1);
    C.u = d?.u ? clamp(0.03 + 0.92 * sample(d.u, f), 0, 1) * 0 + t : t;
    const cpt = V[5].copy(hf).addScaledVector(ax, t * hl);       // contact point (canonical)
    const along = -cpt.z;
    const by = pl.inst.I.markers.bridge_top[1];
    C.sp = clamp((along - by) / Math.max(pl.inst.yFbEnd - by, 1e-3), 0, 1);
    C.on = d ? sample(d.on, f) : 1;
    // left hand: index base along the neck -> semitone of the index finger; stopping finger: nearest tip to a string
    const H = pl.hands.L;
    const i1 = worldP(V[6], H.fingers.index.bones[0]).applyMatrix4(M[4]);
    const nutY = pl.inst.I.markers.nut[1];
    const dn = clamp(nutY - (-i1.z), 0, pl.inst.strLen * 0.7);
    C.posSemi = -12 * Math.log2(1 - dn / pl.inst.strLen);
    let best = 1e9, bi = 0;
    const fn = ['index', 'middle', 'ring', 'pinky'];
    for (let k = 0; k < 4; k++) {
      const tip = worldP(V[7], H.fingers[fn[k]].bones[3]).applyMatrix4(M[4]);
      for (let s = 0; s < 4; s++) {
        const y = -tip.z; if (y > nutY || y < pl.inst.yFbEnd) continue;
        const p = stringPoint(V[8], pl, s, y), dd = p.distanceTo(tip);
        if (dd < best) { best = dd; bi = k + 1; }
      }
    }
    C.stop = best < 0.02 ? bi : 0;
    // instrument up at the jaw (violin, viola) or on the lap: chinrest to jaw, and elevation of the long axis
    // instrument up (at the shoulder) or lowered (a rest): lowered when the capture has its end button well below the left
    // collarbone or the instrument steeper than ~45 deg (held upright, or hanging down); smoothed in update()
    if (pl.group === 'chin') {
      const up = V[11].setFromMatrixColumn(pl.root.matrixWorld, 1).normalize();
      const el = Math.asin(clamp(-IZ.dot(up), -1, 1)) / D2R;     // scroll direction is -Z
      const drop = (worldP(V[10], b.clavL).dot(up) - V[9].copy(pl.inst.mk.end).applyMatrix4(Mi).dot(up)) / pl.ws;
      C.up = 1 - Math.max(sstep((drop - 0.14) / 0.1), sstep((Math.abs(el) - 40) / 20));
    } else C.up = 1;
  }

  // ---------------------------------------------------------------- two-bone IK (arm or leg), allocation free
  // S shoulder world, target W, pole direction, target end orientation qT (world). Writes the three bones' quaternions.
  function twoBone(upper, lower, end, la, lf, W, pole, qT, twist, outWc) {
    const S = worldP(V[20], upper), E0 = worldP(V[21], lower), H0 = worldP(V[22], end);
    const d = V[23].copy(W).sub(S); const dist = d.length(); d.multiplyScalar(1 / Math.max(dist, 1e-6));
    const L = clamp(dist, Math.abs(la - lf) + 1e-3, (la + lf) * 0.999);
    const p = V[24].copy(pole); p.addScaledVector(d, -p.dot(d));
    if (p.lengthSq() < 1e-10) p.copy(E0).sub(S).addScaledVector(d, -V[25].copy(E0).sub(S).dot(d));
    p.normalize();
    const a = (la * la - lf * lf + L * L) / (2 * L), h = Math.sqrt(Math.max(la * la - a * a, 0));
    const E = V[25].copy(S).addScaledVector(d, a).addScaledVector(p, h);
    const Wc = outWc.copy(S).addScaledVector(d, L);
    const qA = worldQ(Q[0], upper), qF = worldQ(Q[1], lower), qP = worldQ(Q[2], upper.parent);
    const u0 = V[26].copy(E0).sub(S).normalize(), u1 = V[27].copy(E).sub(S).normalize();
    const R1 = Q[3].setFromUnitVectors(u0, u1);
    const qA2 = Q[4].copy(R1).multiply(qA);
    const f0 = V[28].copy(H0).sub(E0).normalize().applyQuaternion(R1);
    const f1 = V[29].copy(Wc).sub(E).normalize();
    const R2 = Q[5].setFromUnitVectors(f0, f1);
    const qF2 = Q[6].copy(R2).multiply(R1).multiply(qF);
    if (twist && qT) {                        // give part of the hand's twist to the forearm (no candy-wrapper wrist)
      const rel = Q[7].copy(qF2).invert().multiply(qT);
      const ax = twist.axis;
      const proj = rel.x * ax.x + rel.y * ax.y + rel.z * ax.z;
      if (twist.st) {
        // the twist angle kept continuous from frame to frame (no 360-degree flip when the hand turns far, e.g. while
        // the bow lands from or lifts to a rest): the forearm takes its share of the unwrapped angle
        let ang = 2 * Math.atan2(proj, rel.w);
        if (twist.st.tw !== undefined && !twist.st.seekNow) { while (ang - twist.st.tw > Math.PI) ang -= 2 * Math.PI; while (ang - twist.st.tw < -Math.PI) ang += 2 * Math.PI; }
        twist.st.tw = ang;
        qF2.multiply(Q[8].setFromAxisAngle(ax, ang * twist.share));
      } else {
        const tw = Q[8].set(ax.x * proj, ax.y * proj, ax.z * proj, rel.w);
        const l = Math.sqrt(tw.x * tw.x + tw.y * tw.y + tw.z * tw.z + tw.w * tw.w);
        if (l > 1e-6) { tw.x /= l; tw.y /= l; tw.z /= l; tw.w /= l; qF2.multiply(QI.identity().slerp(tw, twist.share)); }
      }
    }
    upper.quaternion.copy(qP).invert().multiply(qA2);
    lower.quaternion.copy(qA2).invert().multiply(qF2);
    if (qT) end.quaternion.copy(qF2).invert().multiply(qT);
    return E;
  }

  // ---------------------------------------------------------------- fingers: own FK and CCD on hinge joints
  function fingerFK(fz, Hp, Hq, ws, qOut) {
    let qp = Hq;
    for (let j = 0; j < 3; j++) {
      const ql = fz.ql[j];
      ql.copy(fz.qb[j]);
      if (j === 0) ql.multiply(Q[9].setFromAxisAngle(fz.abd, fz.abdAng));
      ql.multiply(Q[9].setFromAxisAngle(fz.flex[j], fz.ang[j]));
      const P = fz.P[j];
      if (j === 0) P.copy(fz.pos[0]).multiplyScalar(ws).applyQuaternion(Hq).add(Hp);
      fz.W[j].copy(qp).multiply(ql);
      qp = fz.W[j];
      fz.P[j + 1].copy(fz.pos[j + 1]).multiplyScalar(ws).applyQuaternion(qp).add(fz.P[j]);
    }
    if (qOut) qOut.copy(fz.W[2]);
  }
  // effector: point on segment seg (0..2: joint seg -> seg+1) at fraction t, plus `off` (world) ; joints solved: 0..last
  function effector(out, fz, seg, t) { return out.copy(fz.P[seg]).lerp(fz.P[seg + 1], t); }
  function ccdFinger(fz, Hp, Hq, ws, T, seg, t, last, iters, gain = 1) {
    const E = V[30], P = V[31], a = V[32], c = V[33], k = V[34], cr = V[35];
    for (let it = 0; it < iters; it++) {
      for (let j = last; j >= 0; j--) {
        fingerFK(fz, Hp, Hq, ws);
        effector(E, fz, seg, t);
        P.copy(fz.P[j]);
        // flexion axis in world: parent world * qb * (abd) * axis
        const qpar = j === 0 ? Hq : fz.W[j - 1];
        Q[10].copy(qpar).multiply(fz.qb[j]);
        if (j === 0) Q[10].multiply(Q[11].setFromAxisAngle(fz.abd, fz.abdAng));
        k.copy(fz.flex[j]).applyQuaternion(Q[10]);
        a.copy(E).sub(P); a.addScaledVector(k, -a.dot(k));
        c.copy(T).sub(P); c.addScaledVector(k, -c.dot(k));
        if (a.lengthSq() > 1e-10 && c.lengthSq() > 1e-10) {
          const ang = Math.atan2(cr.crossVectors(a, c).dot(k), a.dot(c));
          fz.ang[j] = clamp(fz.ang[j] + ang * gain, fz.lim[j][0], fz.lim[j][1]);
        }
        if (j === 0) {                        // abduction at the base joint
          fingerFK(fz, Hp, Hq, ws); effector(E, fz, seg, t);
          k.copy(fz.abd).applyQuaternion(Q[12].copy(Hq).multiply(fz.qb[0]));
          a.copy(E).sub(P); a.addScaledVector(k, -a.dot(k));
          c.copy(T).sub(P); c.addScaledVector(k, -c.dot(k));
          if (a.lengthSq() > 1e-10 && c.lengthSq() > 1e-10) {
            const ang = Math.atan2(cr.crossVectors(a, c).dot(k), a.dot(c));
            fz.abdAng = clamp(fz.abdAng + ang * 0.7 * gain, fz.abdLim[0], fz.abdLim[1]);
          }
        }
      }
    }
    fingerFK(fz, Hp, Hq, ws);
    return effector(E, fz, seg, t).distanceTo(T);
  }
  function writeFinger(fz, w) {               // local quaternions, blended with the capture's by w
    for (let j = 0; j < 3; j++) {
      const bone = fz.bones[j];
      if (w >= 0.999) bone.quaternion.copy(fz.ql[j]);
      else bone.quaternion.copy(fz.cap[j]).slerp(fz.ql[j], w);
    }
  }

  // ---------------------------------------------------------------- the solve for one player
  const UPw = new THREE.Vector3(), FWw = new THREE.Vector3(), LFw = new THREE.Vector3();
  const cF = new THREE.Vector3(), cL = new THREE.Vector3(), cU = new THREE.Vector3();
  const nrm = new THREE.Vector3();

  function chinInstrument(pl, P, out) {       // target instrument bone world matrix (violin, viola), before smoothing
    const b = pl.b;
    // chest frame
    const qc = worldQ(Q[0], b.chest).multiply(pl.qChestF);
    cL.set(1, 0, 0).applyQuaternion(qc); cU.set(0, 1, 0).applyQuaternion(qc); cF.set(0, 0, 1).applyQuaternion(qc);
    const fh = V[0].copy(cF).addScaledVector(UPw, -cF.dot(UPw)); if (fh.lengthSq() < 1e-6) fh.copy(FWw); fh.normalize();
    const lh = V[1].crossVectors(UPw, fh);
    const pitch = Math.asin(clamp(cF.dot(UPw), -1, 1));
    const az = P.instAz * D2R, el = P.instEl * D2R + 0.2 * pitch;
    const a = V[2].copy(fh).multiplyScalar(Math.cos(az)).addScaledVector(lh, Math.sin(az)).normalize();
    a.multiplyScalar(Math.cos(el)).addScaledVector(UPw, Math.sin(el)).normalize();              // towards the scroll
    const n0 = V[3].copy(UPw).addScaledVector(a, -UPw.dot(a)).normalize();
    const x0 = V[4].crossVectors(a, n0);                                                        // treble side
    const r = P.instRoll * D2R;
    const n = V[5].copy(n0).multiplyScalar(Math.cos(r)).addScaledVector(x0, Math.sin(r)).normalize();
    const x = V[6].crossVectors(a, n);
    const z = V[7].copy(a).negate();
    const qm = basisQ(Q[1], x, n, z);                                                           // mesh frame
    // position: the back's contact point on the collarbone
    const ws = pl.ws;
    const clav = lbs(V[8], pl.anchors.clavL);
    const shoulder = V[9].copy(pl.inst.mk.shoulder).multiplyScalar(ws).applyQuaternion(qm);
    const O = V[10].copy(clav).sub(shoulder).addScaledVector(n, P.shoulderHeight * ws);
    // the end button into the nook of the neck: towards / away from the neck, square to its axis
    const capN = pl.capsules.neck;
    for (let it = 0; it < 2; it++) {
      const endP = V[11].copy(pl.inst.mk.end).multiplyScalar(ws).applyQuaternion(qm).add(O);
      const sd = capSD(pl, capN, endP, nrm);
      nrm.addScaledVector(UPw, -nrm.dot(UPw)); if (nrm.lengthSq() > 1e-8) nrm.normalize();
      O.addScaledVector(nrm, clamp(P.endGap * ws - sd, -0.05, 0.05));
      // the back rests on the collarbone (clavicle capsule): along the top normal
      let minSd = 1e9;
      for (const bpt of pl.inst.backPts) {
        const p = V[12].copy(bpt).multiplyScalar(ws).applyQuaternion(qm).add(O);
        minSd = Math.min(minSd, capSD(pl, pl.capsules.clavL, p));
      }
      O.addScaledVector(n, clamp(P.shoulderHeight * ws - minSd, -0.04, 0.04));
    }
    // (nothing inside the body: done against the real skin after the jaw closure, see skinPush)
    M[0].compose(O, qm, V[13].set(ws, ws, ws));
    return out.multiplyMatrices(M[0], pl.inst.relInv);
  }
  function pushOut(pl, qm, O, ws, caps, pts, maxIt = 2) {
    for (let it = 0; it < maxIt; it++) {
      let worst = 0; const wn = V[14];
      for (let ci = 0; ci < caps.length; ci++) {
        const c = pl.capsules[caps[ci]]; if (!c) continue;
        for (let i = 0; i < pts.length; i++) {
          const p = V[15].copy(pts[i]).multiplyScalar(ws).applyQuaternion(qm).add(O);
          const sd = capSD(pl, c, p, nrm);
          if (sd < worst) { worst = sd; wn.copy(nrm); }
        }
      }
      if (worst > -1e-4) break;
      O.addScaledVector(wn, -worst + 0.001);
    }
  }
  // keep the instrument out of the body: the skin samples that can touch it, against its height field; each one inside
  // asks for the shortest way out (through the back, the top or the outline); the largest asks per direction win (in the
  // instrument's frame). Moves Mi (the mesh's world matrix) and returns the world translation in `out`.
  function skinPush(pl, Mi, out, iters) {
    const near = pl.near, W = pl.nearW, h = pl.inst.hf;
    out.set(0, 0, 0);
    const Minv = M[3], c = V[26], t = V[27];
    for (let it = 0; it < iters; it++) {
      Minv.copy(Mi).invert();
      // continuous in the pose: each sample's way out is a soft choice between back, top and outline (weights from the
      // depths, 3 mm wide), and the samples add up as a 4-norm per direction (an entering sample adds from zero)
      let xp = 0, xn = 0, yp = 0, yn = 0, zp = 0, zn = 0;
      const tau = 0.003;
      for (let i = 0; i < near.length; i++) {
        c.copy(W[i]).applyMatrix4(Minv);
        const ix = Math.floor((c.x - h.x0) / h.cell), iz = Math.floor((c.z - h.z0) / h.cell);
        if (ix < 1 || iz < 1 || ix >= h.nx - 1 || iz >= h.nz - 1) continue;
        const k = iz * h.nx + ix, lo = h.lo[k], hi = h.hi[k];
        if (!(c.y > lo && c.y < hi)) continue;
        const dl = c.y - lo, dh = hi - c.y, de = h.ed[k];
        if (near[i].tag === 'head') { yn += dh ** 4; continue; }        // the jaw, the cheek: only ever from above
        const m = Math.min(dl, dh, de);
        let wl = Math.exp((m - dl) / tau), wh = Math.exp((m - dh) / tau), we = Math.exp((m - de) / tau);
        let gx = h.ed[k + 1] - h.ed[k - 1], gz = h.ed[k + h.nx] - h.ed[k - h.nx];
        const gl = Math.sqrt(gx * gx + gz * gz); if (gl < 1e-9) we = 0; else { gx /= gl; gz /= gl; }
        const sw = wl + wh + we; wl /= sw; wh /= sw; we /= sw;
        yp += (wl * dl) ** 4; yn += (wh * dh) ** 4;
        const ex = we * de * gx, ez = we * de * gz;
        if (ex > 0) xp += ex ** 4; else xn += ex ** 4;
        if (ez > 0) zp += ez ** 4; else zn += ez ** 4;
      }
      xp = Math.sqrt(Math.sqrt(xp)); xn = Math.sqrt(Math.sqrt(xn)); yp = Math.sqrt(Math.sqrt(yp)); yn = Math.sqrt(Math.sqrt(yn)); zp = Math.sqrt(Math.sqrt(zp)); zn = Math.sqrt(Math.sqrt(zn));
      t.set(xp - xn, yp - yn, zp - zn);
      if (t.lengthSq() < 1e-8) break;
      const tl = t.length() * 1.05 * V[28].setFromMatrixColumn(Mi, 0).length();     // canonical -> world (+5 %)
      t.transformDirection(Mi).multiplyScalar(tl);
      Mi.premultiply(M[4].makeTranslation(t.x, t.y, t.z));
      out.add(t);
    }
    return out;
  }
  // the head's skin above the instrument (the samples over its outline): smallest clearance to the top surface, world
  // metres (negative: inside); 1e9 when no head sample is over the instrument
  function headGap(pl, Mi) {
    const near = pl.near, W = pl.nearW, h = pl.inst.hf, Minv = M[3].copy(Mi).invert(), c = V[26];
    const sc = V[28].setFromMatrixColumn(Mi, 0).length();
    let g = 1e9;
    for (let i = 0; i < near.length; i++) {
      if (near[i].tag !== 'head') continue;
      lbsVert(W[i], near[i]);
      c.copy(W[i]).applyMatrix4(Minv);
      const ix = Math.floor((c.x - h.x0) / h.cell), iz = Math.floor((c.z - h.z0) / h.cell);
      if (ix < 0 || iz < 0 || ix >= h.nx || iz >= h.nz) continue;
      const k = iz * h.nx + ix; if (!(h.lo[k] < 1e8) || c.y < h.lo[k]) continue;
      const d = c.y - h.hi[k]; if (d < g) g = d;
    }
    return g < 1e8 ? g * sc : g;
  }
  function skinNear(pl) { const near = pl.near, W = pl.nearW; for (let i = 0; i < near.length; i++) lbsVert(W[i], near[i]); }
  function celloInstrument(pl, P, out) {
    const b = pl.b, ws = pl.ws;
    const qc = worldQ(Q[0], b.chest).multiply(pl.qChestF);
    cF.set(0, 0, 1).applyQuaternion(qc);
    const fh = V[0].copy(cF).addScaledVector(UPw, -cF.dot(UPw)); if (fh.lengthSq() < 1e-6) fh.copy(FWw); fh.normalize();
    const lh = V[1].crossVectors(UPw, fh);
    const S = lbs(V[2], pl.anchors.sternum);
    // the contact point on the cello's back, `chestX` off the centre line (back surface from the mesh)
    const bx = clamp(P.chestX, -0.15, 0.15), k = (bx + 0.15) / 0.01, i = clamp(Math.floor(k), 0, 29), fr = k - i;
    const backY = pl.inst.backAt.length ? pl.inst.backAt[i] + (pl.inst.backAt[i + 1] - pl.inst.backAt[i]) * fr : pl.inst.mk.chest.y;
    const mc = V[3].set(bx, backY, pl.inst.mk.chest.z);                       // canonical (glTF mesh) coords
    const mLen = mc.length() * ws;
    // endpin on the floor, `endpinX` left of the middle between the knees (as the clip has them), as far forward of the
    // sternum as the chest contact's distance from the endpin allows
    const kc = V[4].copy(pl.base.kneeP[0]).add(pl.base.kneeP[1]).multiplyScalar(0.5);
    if (!pl.base.ok) worldP(kc, b.hips);
    const floorY = worldP(V[5], pl.root).dot(UPw);
    const E = V[6].copy(kc).addScaledVector(UPw, floorY - kc.dot(UPw)).addScaledVector(lh, P.endpinX * ws);
    const rel = V[7].copy(S).sub(E);
    const hv = rel.dot(UPw), lat = rel.dot(lh);
    const h2 = mLen * mLen - hv * hv - lat * lat;
    const ahead = h2 > 0 ? Math.sqrt(h2) : 0;
    E.addScaledVector(fh, rel.dot(fh) + ahead);                                   // E is `ahead` in front of S
    // orientation: canonical mc -> (S - E); top facing forward (away from the player), turned by celloRoll
    const v = V[8].copy(S).sub(E).normalize();
    const aGuess = V[9].copy(v);
    const n = V[10], x = V[11], z = V[12];
    for (let it = 0; it < 3; it++) {
      n.copy(fh).addScaledVector(aGuess, -fh.dot(aGuess)).normalize();
      const r = -P.celloRoll * D2R;
      x.crossVectors(aGuess, n);
      n.multiplyScalar(Math.cos(r)).addScaledVector(x, Math.sin(r)).normalize();
      x.crossVectors(aGuess, n); z.copy(aGuess).negate();
      const qm = basisQ(Q[1], x, n, z);
      const mw = V[13].copy(mc).normalize().applyQuaternion(qm);
      Q[2].setFromUnitVectors(mw, v);
      aGuess.applyQuaternion(Q[2]);
    }
    n.copy(fh).addScaledVector(aGuess, -fh.dot(aGuess)).normalize();
    x.crossVectors(aGuess, n);
    const r = -P.celloRoll * D2R;
    n.multiplyScalar(Math.cos(r)).addScaledVector(x, Math.sin(r)).normalize();
    x.crossVectors(aGuess, n); z.copy(aGuess).negate();
    const qm = basisQ(Q[1], x, n, z);
    // the neck clear of the head: turn about the endpin (yaw) until the neck and scroll points are out of the head
    const capH = pl.capsules.head;
    if (capH) {
      let worst = 0;
      for (const p0 of pl.inst.neckPts) {
        const p = V[14].copy(p0).multiplyScalar(ws).applyQuaternion(qm).add(E);
        worst = Math.min(worst, capSD(pl, capH, p) - 0.01 * ws);
      }
      if (worst < 0) {                                       // lean the cello to the player's left about the endpin
        const ang = clamp(-worst / (1.2 * ws), 0, 0.25);
        Q[3].setFromAxisAngle(fh, -ang);
        qm.premultiply(Q[3]);
      }
    }
    M[0].compose(E, qm, V[15].set(ws, ws, ws));
    return out.multiplyMatrices(M[0], pl.inst.relInv);
  }

  // head: turn and tilt, then close the jaw onto T (neck share, then head); returns the residual (world vector)
  function rotateBone(bone, R) {              // world rotation R about the bone's own joint
    const qb = worldQ(Q[13], bone), qp = worldQ(Q[14], bone.parent);
    Q[15].copy(R).multiply(qb);
    setWorldQ(bone, Q[15], qp);
    bone.updateMatrixWorld(true);
  }
  // turn bone so that J (moving with it) goes towards T: `share` of the way, at most maxRad; never pitching back (the
  // component about the character's left axis that lifts the face is removed)
  function aim(pl, bone, J, T, maxRad, share) {
    const piv = worldP(V[16], bone);
    const a = V[17].copy(J).sub(piv), c = V[18].copy(T).sub(piv);
    if (a.lengthSq() < 1e-10 || c.lengthSq() < 1e-10) return 0;
    a.normalize(); c.normalize();
    const ax = V[19].crossVectors(a, c); const sn = ax.length();
    let ang = Math.atan2(sn, a.dot(c));
    if (sn < 1e-9 || ang < 1e-6) return 0;
    ax.multiplyScalar(ang / sn);                               // rotation vector
    const back = ax.dot(LFw); if (back < 0) ax.addScaledVector(LFw, -back);
    ang = ax.length(); if (ang < 1e-6) return 0;
    const lim = Math.min(ang * share, maxRad);
    rotateBone(bone, Q[12].setFromAxisAngle(ax.multiplyScalar(1 / ang), lim));
    return lim;
  }
  const CHIN_CAPS = ['neck', 'chest', 'clavL', 'clavR'];
  // preference: the head's pose relative to the chest: turned left by headTurn, nodded down by headNod, tilted left by
  // headTilt (85 % of the way: some of the incoming motion stays, so the head still lives); neck 35 %, head the rest
  function headPrefer(pl, P, w) {
    const b = pl.b;
    const qd = worldQ(Q[0], b.chest).multiply(pl.qChestF);
    qd.multiply(Q[1].setFromAxisAngle(V[0].set(0, 1, 0), P.headTurn * D2R));
    qd.multiply(Q[1].setFromAxisAngle(V[0].set(1, 0, 0), P.headNod * D2R));
    qd.multiply(Q[1].setFromAxisAngle(V[0].set(0, 0, 1), -P.headTilt * D2R));
    const k = 0.85 * w;
    for (let pass = 0; pass < 2; pass++) {
      const bone = pass ? b.head : b.neck;
      const qh = worldQ(Q[2], b.head).multiply(pl.qHeadF);
      const R = Q[3].copy(qd).multiply(qh.invert());                 // world rotation that takes the head to the target
      rotateBone(bone, QI.identity().slerp(R, pass ? k : 0.35 * k));
    }
  }
  // close the jaw towards T: neck (up to 40 % of the budget) then head; returns the angle used (rad)
  function headClose(pl, P, T, w, used, it) {
    const b = pl.b, J = pl.out.J, lim = P.headClose * D2R * w;
    let u = 0;
    lbs(J, pl.anchors.jawL);
    u += aim(pl, b.neck, J, T, Math.max(lim * 0.4 - (used + u) * 0.4, 0) + 1e-5, 0.4 * w);
    lbs(J, pl.anchors.jawL);
    u += aim(pl, b.head, J, T, Math.max(lim - used - u, 0) + 1e-5, 0.9 * w);
    return u;
  }

  // the bow on the string: hair at fraction u on string s at the sounding point; returns the bow bone world matrix
  function lockedBow(pl, P, Mi, s, u, sp, out, sIncl = s) {
    const ws = pl.ws, I = pl.inst;
    const by = I.I.markers.bridge_top[1];
    const y = by + sp * (I.yFbEnd - by);
    const c = stringPoint(V[0], pl, s, y);                  // canonical
    // string direction (towards the bridge) and the cross-section frame, canonical
    const i0 = clamp(Math.round(s), 0, 3);
    const t = V[1].copy(I.strings[i0].B).sub(I.strings[i0].N).normalize();
    const xp = V[2].set(1, 0, 0); xp.addScaledVector(t, -xp.dot(t)).normalize();
    const nc = V[3].crossVectors(t, xp);
    const th = tiltOf(pl, clamp(sIncl, -0.4, 3.4)) * D2R;    // the inclination may wander / overshoot past the string
    const a = V[4].copy(xp).multiplyScalar(I.d * Math.cos(th)).addScaledVector(nc, Math.sin(th)).normalize();
    const np = V[5].copy(nc).addScaledVector(a, -nc.dot(a)).normalize();
    if (P.bowSkew) { Q[0].setFromAxisAngle(np, P.bowSkew * D2R); a.applyQuaternion(Q[0]); }
    const tilt = (P.stickTilt + pl.SS.tilt * (pl.state.mdl || 0)) * D2R;
    const ub = V[6].copy(np).multiplyScalar(Math.cos(tilt)).addScaledVector(t, -Math.sin(tilt)).normalize();
    // to world (instrument mesh rotation)
    Mi.decompose(V[7], Q[1], V[8]);
    const cw = V[9].copy(c).applyMatrix4(Mi).addScaledVector(V[10].copy(np).applyQuaternion(Q[1]), (pl.state.mdl > 0 ? 0.0002 : 0.0004) * ws);
    a.applyQuaternion(Q[1]); ub.applyQuaternion(Q[1]);
    const zb = V[11].copy(a).negate();
    const xb = V[12].crossVectors(ub, zb);
    const qb = basisQ(Q[2], xb, ub, zb);
    const hp = V[13].copy(pl.bow.hairFrog).lerp(pl.bow.hairTip, u).multiplyScalar(ws).applyQuaternion(qb);
    const O = V[14].copy(cw).sub(hp);
    pl.out.contact.copy(cw);
    M[1].compose(O, qb, V[15].set(ws, ws, ws));
    return out.multiplyMatrices(M[1], pl.bow.relInv);
  }
  // interpolate rigid transforms (position lerp, rotation slerp; scale kept from a)
  function blendM(out, A, B, t) {
    if (t <= 0) return out.copy(A);
    if (t >= 1) return out.copy(B);
    A.decompose(V[36], Q[0], V[37]); B.decompose(V[38], Q[1], V[39]);
    V[36].lerp(V[38], t); Q[0].slerp(Q[1], t);
    return out.compose(V[36], Q[0], V[37]);
  }

  function keepOutBow(pl, P, Mb, pivot, others) {
    const ws = pl.ws;
    const Mm = M[2].multiplyMatrices(Mb, pl.bow.rel);
    const frog = V[0].set(0, pl.bow.stickY, 0).applyMatrix4(Mm), tip = V[1].copy(pl.bow.tip).applyMatrix4(Mm);
    let worst = -1e-4, wc = null, wr = 0, wt = 0;
    for (const o of others) {
      if (o === pl) continue;
      for (let k = 0; k < o.keep.length; k++) {
        const s = o.keep[k]; if (!s.r) continue;
        for (let ti = 0; ti < 5; ti++) {
          const tt = 0.45 + ti * 0.1375;
          const p = V[2].copy(frog).lerp(tip, tt);
          const dd = p.distanceTo(s.c) - s.r - P.keepOut * ws;
          if (dd < worst) { worst = dd; wc = s.c; wr = s.r; wt = tt; }
        }
      }
    }
    pl.out.clamp = 0;
    if (!wc) return Mb;
    const p = V[3].copy(frog).lerp(tip, wt), arm = V[4].copy(p).sub(pivot), gdir = V[5].copy(p).sub(wc).normalize();
    const ax = V[6].crossVectors(arm, gdir);
    const al = arm.length();
    if (al > 0.05 && ax.lengthSq() > 1e-10) {
      const ang = Math.min(-worst * 1.1 / al, 20 * D2R);
      Q[0].setFromAxisAngle(ax.normalize(), ang);
      M[3].makeTranslation(-pivot.x, -pivot.y, -pivot.z).premultiply(M[4].makeRotationFromQuaternion(Q[0])).premultiply(M[5].makeTranslation(pivot.x, pivot.y, pivot.z));
      Mb.premultiply(M[3]);
      pl.out.clamp = ang / D2R;
    }
    return Mb;
  }
  function spheres(pl) {
    const b = pl.b, K = pl.keep, ws = pl.ws;
    worldP(K[0].c, b.head); K[1].c.copy(K[0].c); K[0].c.addScaledVector(UPw, 0.09 * ws); K[0].r = 0.13 * ws; K[1].r = 0.12 * ws;
    worldP(K[2].c, b.neck); K[2].r = 0.08 * ws;
    worldP(K[3].c, b.armL); K[3].r = 0.08 * ws;
    worldP(K[4].c, b.armR); K[4].r = 0.08 * ws;
    K[5].c.copy(K[3].c).lerp(K[2].c, 0.5); K[5].r = 0.08 * ws;
  }

  // left hand on the neck: returns the wrist target / hand orientation into H.W / H.qT and sets finger targets
  const fingerNames = ['index', 'middle', 'ring', 'pinky'];
  function leftHand(pl, P, Mi, seg, dt, w) {
    const H = pl.hands.L, I = pl.inst, ws = pl.ws, st = pl.state, C = pl.cap, o = pl.out, tgt = H.tgt;
    // position along the neck: from the capture (quantised, hysteresis, eased shifts) or fixed
    const PS = POS_SEMI[pl.group];
    let want;
    if (P.lhPosition >= 1) want = clamp(Math.round(P.lhPosition), 1, PS.length);
    else {
      want = st.pos;
      const cur = PS[st.pos - 1];
      if (Math.abs(C.posSemi - cur) > (pl.group === 'cello' ? 0.9 : 1.2)) {
        let bi = 1, bd = 1e9; for (let k = 0; k < Math.min(PS.length, 5); k++) { const dd = Math.abs(C.posSemi - PS[k]); if (dd < bd) { bd = dd; bi = k + 1; } }
        want = bi;
      }
    }
    if (want !== st.pos) { st.posFrom = st.hPos || PS[st.pos - 1]; st.pos = want; st.posT0 = seg; }
    // shifts: the model a minimum-jerk S with the measured 10-90 % time (`shiftTime`; 10-90 % is 0.52 of a quintic)
    const shiftDur = (st.mdl || 0) > 0 ? P.shiftTime / 0.52 : pl.group === 'cello' ? 0.2 : 0.14;
    const ts = st.posT0 < 0 ? 1 : (st.mdl || 0) > 0 ? quintic01((seg - st.posT0) / shiftDur) : sstep((seg - st.posT0) / shiftDur);
    const n1 = (st.posFrom || PS[st.pos - 1]) + (PS[st.pos - 1] - (st.posFrom || PS[st.pos - 1])) * ts;
    st.hPos = n1; o.pos = st.pos;
    // string the left hand stops: the bowed one (nearest whole string); with the bow-stroke model the stopping finger
    // and the string come from the events (eased placements, fingers cross with the bow, a little ahead)
    const mdl = st.mdl || 0, SS = pl.SS;
    const sStr = clamp(Math.round(o.s), 0, 3); o.stopStr = sStr;
    const sFing = mdl > 0 ? clamp(sStr + (clamp(SS.sFing, 0, 3) - sStr) * mdl, 0, 3) : sStr;
    const stop = mdl > 0 ? ((o.on ?? C.on) > 0.3 ? SS.stop : 0) : C.on > 0.3 ? C.stop : 0; o.stop = stop;
    const onW = mdl > 0 ? sstep(((o.on ?? 1) - 0.2) / 0.5) : 1;
    // the frame at the neck (world): a towards the scroll, x treble, n top
    Mi.decompose(V[0], Q[0], V[1]);
    const ax = V[2].set(0, 0, -1).applyQuaternion(Q[0]), xw = V[3].set(1, 0, 0).applyQuaternion(Q[0]), nw = V[4].set(0, 1, 0).applyQuaternion(Q[0]);
    // hand frame: fingers up the treble side (f = n), index towards the scroll (a), palm towards the neck; then pitch and lean
    const f = V[5].copy(nw), a = V[6].copy(ax);
    const pitch = P.lhPitch * D2R, lean = P.lhLean * D2R;
    // pitch: f towards the scroll, a away from the top (index lower)
    f.multiplyScalar(Math.cos(pitch)).addScaledVector(ax, Math.sin(pitch));
    a.multiplyScalar(Math.cos(pitch)).addScaledVector(nw, -Math.sin(pitch));
    // lean: fingers over the fingerboard (f towards the bass side, -x)
    f.multiplyScalar(Math.cos(lean)).addScaledVector(xw, -Math.sin(lean)).normalize();
    a.addScaledVector(f, -a.dot(f)).normalize();
    const pz = V[7].crossVectors(f, a);
    const qHand = basisQ(Q[1], f, a, pz).multiply(Q[2].copy(H.qHandF).invert());
    // index base at the treble edge of the neck, at the index finger's note
    const SM = semis(pl);
    const yIdx = alongOfSemi(pl, n1);
    const yMcp = yIdx - (pl.group === 'cello' ? 0.004 : 0.004) * (pl.kind === 'cello' ? 2 : 1);
    const nkI = neckAt(pl, yMcp);
    // violin, viola: the index base against the treble edge of the neck, a little below the fingerboard; cello: the knuckles
    // above the string plane at the A-string edge, so the fingers arch down onto the strings
    const cel = pl.group === 'cello';
    const mcpC = V[8].set(nkI.hwF + (cel ? P.lhKnuckleX : 0.009), nkI.hi + (cel ? P.lhKnuckleY : -0.006), -yMcp);
    const mcpW = mcpC.applyMatrix4(Mi);
    // vibrato: the hand rocks along the neck (the stopping fingertip stays)
    const vib = (pl.d ? sample(pl.d.vib, seg * fps) : 0) * (stop ? 1 : 0);
    st.vibPh += dt * 2 * Math.PI * (pl.group === 'cello' ? 5.3 : 5.9);
    // the model: the bow-stroke track's vibrato (measured rate, width, onset, fade; metres of hand travel along the
    // string, the stopping fingertip stays)
    mcpW.addScaledVector(ax, (1 - mdl) * Math.sin(st.vibPh) * vib * P.vibrato * ws + mdl * SS.vib * SS.fdn[0] * onW * ws);
    const W = H.W.copy(mcpW).sub(V[9].copy(H.iPos).multiplyScalar(ws).applyQuaternion(qHand));
    H.qT.copy(qHand);
    // fingertip targets: stopping finger and those below it on the string, the others hovering; thumb opposite 1..2
    for (let k = 0; k < 4; k++) {
      let yk = alongOfSemi(pl, n1 + SM[k]) + 0.006 * (pl.group === 'cello' ? 1.6 : 1);     // just behind the note
      if (mdl > 0) yk += SS.vib * SS.fdn[k] * onW * mdl;                                // vibrato: the stopping pad rolls along the string
      const sp = stringPoint(V[10], pl, sFing, yk);
      const down = stop && k + 1 <= stop;
      let lift = down ? 0.0045 : 0.0045 + P.lhHover / ws;
      if (mdl > 0) lift += (0.0045 + (1 - SS.fdn[k] * onW) * P.lhHover / ws - lift) * mdl;
      tgt[k].copy(sp).add(V[11].set(0, lift, 0)).applyMatrix4(Mi);
    }
    const yTh = alongOfSemi(pl, n1 + SM[1] * P.lhThumb) + 0.004;
    const nkT = neckAt(pl, yTh);
    if (pl.group === 'cello') tgt[4].set(0, nkT.lo - 0.012, -yTh).applyMatrix4(Mi);                    // behind the neck
    else tgt[4].set(-(nkT.hwN + 0.008), (nkT.lo + nkT.hi) * 0.5 - 0.003, -yTh).applyMatrix4(Mi);       // bass side
    // elbow: under the instrument (violin, viola) or out to the side (cello)
    const pole = H.pole;
    if (pl.group === 'cello') pole.copy(LFw).multiplyScalar(1).addScaledVector(UPw, -0.25 + 0.4 * P.lhElbow).addScaledVector(FWw, -0.2);
    else {
      const bc = V[12].copy(I.mk.body_center).applyMatrix4(Mi);
      pole.copy(bc).addScaledVector(nw, -0.3 * ws).sub(worldP(V[13], H.arm)).normalize();
      pole.addScaledVector(LFw, 0.4 * P.lhElbow).addScaledVector(UPw, -0.3);
    }
    return W;
  }
  function solveFingersL(pl, P, w) {
    const H = pl.hands.L, ws = pl.ws, Hp = H.wc, Hq = H.qT, tgt = H.tgt;
    const warm = H.warm && !pl.state.seekNow;
    for (let k = 0; k < 4; k++) {
      const fz = H.fingers[fingerNames[k]];
      if (!warm) { fz.ang[0] = 0.55; fz.ang[1] = 1.05; fz.ang[2] = 0.6; fz.abdAng = 0; }    // else from the last frame
      ccdFinger(fz, Hp, Hq, ws, tgt[k], 2, 1, 2, warm ? 2 : 4);
      if (fz.ang[2] < 0.25) fz.ang[2] = 0.25;   // curved fingers, never a flat last joint
      fingerFK(fz, Hp, Hq, ws);
      writeFinger(fz, w);
    }
    const th = H.fingers.thumb;
    if (!warm) { th.ang[0] = 0.2; th.ang[1] = 0.3; th.ang[2] = 0.35; th.abdAng = 0; }
    ccdFinger(th, Hp, Hq, ws, tgt[4], 2, 0.6, 2, warm ? 2 : 4);
    writeFinger(th, w);
    H.warm = true;
  }
  // bow hold: hand frame from the bow, wrist target; finger targets in `tgt`
  const holdSpec = {                          // [along (towards the tip +), far side (+), down (towards the palm, +)] metres
    thumb: [-0.004, -0.008, 0.007], middle: [0.003, 0.011, 0.001], ring: [-0.013, 0.011, -0.002], index: [0.036, 0.004, -0.009], pinky: [-0.034, -0.002, -0.011],
  };
  // the bow's frog -> tip axis in the world from its bone matrix
  function bowAxis(out, Mb, pl) {
    return out.set(0, 0, -1).transformDirection(M[2].multiplyMatrices(Mb, pl.bow.rel));
  }
  // the elbow's share of the bow's travel by bow position (reference.json bow_arm.joint_share_by_bow_position, R_Elbow_FE:
  // 0.05 / 0.13 / 0.29 / 0.50 in the bins centred at 0.3 / 0.5 / 0.7 / 0.9 of the hair), piecewise cubic
  const ES_U = [0, 0.3, 0.5, 0.7, 0.9, 1.0], ES_V = [0.03, 0.05, 0.13, 0.29, 0.5, 0.56];
  function elbowShare(u) {
    u = clamp(u, 0, 1);
    let i = 0; while (i < ES_U.length - 2 && u > ES_U[i + 1]) i++;
    const x = sstep((u - ES_U[i]) / (ES_U[i + 1] - ES_U[i]));
    return ES_V[i] + (ES_V[i + 1] - ES_V[i]) * x;
  }
  // elbow of a two-bone arm (shoulder S, wrist W, lengths, pole direction) without writing bones
  function elbowAt(S, W, la, lf, pole, out) {
    const d = V[30].copy(W).sub(S); const dist = d.length(); d.multiplyScalar(1 / Math.max(dist, 1e-6));
    const L = clamp(dist, Math.abs(la - lf) + 1e-3, (la + lf) * 0.999);
    const p = V[31].copy(pole).addScaledVector(d, -pole.dot(d)); if (p.lengthSq() < 1e-10) p.set(0, -1, 0); p.normalize();
    const a = (la * la - lf * lf + L * L) / (2 * L), h = Math.sqrt(Math.max(la * la - a * a, 0));
    return out.copy(S).addScaledVector(d, a).addScaledVector(p, h);
  }
  // bow hold. mdl > 0 (the bow-stroke model): pronation follows the bow region, the arm leads the stick at bow changes
  // (the hand turns about the fingers on the stick: wrist and fingers absorb the turn), the elbow follows the smoothed,
  // anticipated string level, and the arm splits the stroke (lower half from the upper arm, upper half from the forearm)
  function bowHold(pl, P, Mb, mdl = 0, WA = null, fin = false) {
    const H = pl.hands.R, ws = pl.ws, tgt = H.tgt, SS = pl.SS, uB = pl.out.uB ?? pl.out.u;
    const Mm = M[2].multiplyMatrices(Mb, pl.bow.rel);
    Mm.decompose(V[0], Q[0], V[1]);
    const A = V[2].set(0, 0, -1).applyQuaternion(Q[0]);                       // frog -> tip
    const ub = V[3].set(0, 1, 0).applyQuaternion(Q[0]);                       // hair -> stick
    const stick0 = V[4].set(0, pl.bow.stickY, 0).applyMatrix4(Mm);            // thumb position on the stick
    const c = pl.group === 'cello' ? 0.35 : 1.0;
    const D = V[5].copy(UPw).negate().addScaledVector(ub, -c); D.addScaledVector(A, -D.dot(A));
    if (mdl > 0) {
      // a bow standing up (a rest) leaves "down" along the stick: then the palm faces the stick from where the
      // capture's hand is (carried with the bow), so the hold never flips
      const dl = D.length(), wq = 1 - sstep((dl - 0.15) / 0.35);
      if (wq > 0) {
        MX[0].copy(pl.cap.bow).invert().premultiply(Mb);
        const cw = V[29].copy(H.capP).applyMatrix4(MX[0]);
        const D2 = cw.sub(stick0).negate(); D2.addScaledVector(A, -D2.dot(A));
        if (D2.lengthSq() > 1e-10) D.multiplyScalar(1 - wq).addScaledVector(D2.normalize(), wq * Math.max(dl, 0.3));
      }
    }
    D.normalize();                                                            // palm faces the stick
    const F = V[6].crossVectors(D, A);                                        // fingers' side (far)
    // hand frame: fingers slanted towards the tip, pronated onto the index (more towards the tip with the model)
    const k = P.bowSlant * D2R, r = (P.bowPronate + mdl * PRON_U * (uB - 0.5)) * D2R;
    const f = V[7].copy(F).multiplyScalar(Math.cos(k)).addScaledVector(A, Math.sin(k));
    const a = V[8].copy(A).multiplyScalar(Math.cos(k)).addScaledVector(F, -Math.sin(k));
    Q[1].setFromAxisAngle(a, r); f.applyQuaternion(Q[1]);
    const qHand = basisQ(Q[2], f, a, V[9].crossVectors(f, a)).multiply(Q[3].copy(H.qHandF).invert());
    // the middle finger's base knuckle above the stick, a little to the near side
    const h0 = P.bowKnuckle * ws;
    const mcp = V[10].copy(stick0).addScaledVector(D, -h0).addScaledVector(F, -0.012 * ws).addScaledVector(A, 0.006 * ws);
    H.W.copy(mcp).sub(V[11].copy(H.mPos).multiplyScalar(ws).applyQuaternion(qHand));
    H.qT.copy(qHand);
    const set = (i, s) => tgt[i].copy(stick0).addScaledVector(A, s[0] * ws).addScaledVector(F, s[1] * ws).addScaledVector(D, s[2] * ws);
    set(0, holdSpec.index); set(1, holdSpec.middle); set(2, holdSpec.ring); set(3, holdSpec.pinky); set(4, holdSpec.thumb);
    // the bent thumb must reach under the frog: if its base is too far from its place, the hand comes closer (the stick
    // deeper in the fingers), never with the knuckles lower than `bowKnuckleMin` above the stick
    const th1 = V[12].copy(H.fingers.thumb.pos[0]).multiplyScalar(ws).applyQuaternion(qHand).add(H.W);
    const tv = V[13].copy(tgt[4]).sub(th1); const tl = tv.length(), want = 0.78 * H.thumbLen * ws;
    if (tl > want) {
      tv.multiplyScalar((tl - want) / tl);
      const dn = tv.dot(D), room = h0 - P.bowKnuckleMin * ws;
      if (dn > room) tv.addScaledVector(D, room - dn);
      H.W.add(tv);
    }
    // elbow: in the plane of the stroke, below the stick, out to the side
    const pole = H.pole;
    let ue = ub;
    if (mdl > 0) {
      // the arm's plane from the string level the elbow follows (smoothed, `crossLead` ahead), not the bow's own tilt
      // the arm's plane from the instrument at the middle string level; the elbow's height per string is set below
      ue = V[32].copy(bowUpAt(pl, P, 1.5, V[33])).lerp(ub, 1 - mdl).normalize();
    }
    pole.copy(ue).negate().addScaledVector(LFw, -0.5).addScaledVector(UPw, -0.4 + 0.5 * P.rhElbow);
    if (pl.group === 'cello') pole.addScaledVector(FWw, -0.5);
    pole.normalize();
    if (mdl > 0) {
      const on = clamp(pl.out.on ?? 1, 0, 1);
      (H.W0 ||= new THREE.Vector3()).copy(H.W);                                // the wrist where the stick puts it
      if (WA) {                                      // fast crossings (see the right-hand block): the hand turns about the
        const k = clamp(P.wristCross, 0, 1) * mdl * on;   // middle finger's contact, the wrist towards the arm-level place
        const piv = tgt[1], r0 = V[34].copy(H.W).sub(piv), len = r0.length();
        const r1 = V[35].copy(H.W).lerp(WA, k).sub(piv).setLength(len);
        Q[4].setFromUnitVectors(r0.multiplyScalar(1 / len), r1.multiplyScalar(1 / len));
        H.qT.premultiply(Q[4]); H.W.copy(piv).addScaledVector(r1, len);
      }
      // follow-through: the arm is where the stroke will be `handLead` later; the fingers stay on the stick, so the hand
      // turns about the middle finger's contact and the wrist travels by the difference (soft limit 1.5 cm)
      const lim = 0.015 * ws;
      const dRaw = mdl * on * P.wristFlex * SS.hl * pl.bow.hairLen * ws;
      const dl = lim * Math.tanh(dRaw / lim);
      if (Math.abs(dl) > 1e-6) {
        const piv = tgt[1], r0 = V[34].copy(H.W).sub(piv), len = r0.length();
        const r1 = V[35].copy(r0).addScaledVector(A, -dl).setLength(len);
        Q[4].setFromUnitVectors(r0.multiplyScalar(1 / len), r1.multiplyScalar(1 / len));
        H.qT.premultiply(Q[4]);
        H.W.copy(piv).addScaledVector(r1, len);
      }
      // the arm's share by bow position, a gradual crossfade (measured, violin section leaders): the elbow takes
      // 0.05 / 0.13 / 0.29 / 0.50 of the bow's travel frog -> tip, the upper arm the rest. The elbow target travels with
      // the wrist by (1 - share) about its place at the middle of the bow; it leads the stick by `elbowLead` (the hand by
      // `handLead`: proximal before distal) and sits `elbowString` higher per lower string
      if (P.armSplit > 0 && on > 0.01) {
        const S = worldP(V[36], H.arm), la = H.la * ws, lf = H.lf * ws, Lh = pl.bow.hairLen * ws;
        const Wm = V[37].copy(H.W0).addScaledVector(A, (uB - 0.5) * Lh);
        const Em = elbowAt(S, Wm, la, lf, pole, V[38]);
        const uEl = uB + (SS.uE - SS.u);
        const kap = 1 - elbowShare(uEl);
        const Et = V[39].copy(H.W0).addScaledVector(A, -(uEl - uB) * Lh).sub(Wm).multiplyScalar(kap).add(Em);
        const dd = V[30].copy(H.W).sub(S).normalize();
        const pe = V[31].copy(Et).sub(S); pe.addScaledVector(dd, -pe.dot(dd));
        const pb = V[32].copy(pole).addScaledVector(dd, -pole.dot(dd));
        // only where the target elbow is well off the shoulder-wrist line (else its direction is ill-conditioned)
        const cond = sstep((pe.length() / Math.max(lf, 1e-4) - 0.2) / 0.3);
        if (cond > 0 && pb.lengthSq() > 1e-10) { pe.normalize(); pb.normalize(); pole.copy(pb.lerp(pe, P.armSplit * mdl * cond * on)).normalize(); }
      }
      // elbow height follows the string level (`elbowString` per string, higher for the lower strings; the level is
      // smoothed and `crossLead` ahead): the arm turns about the shoulder-wrist line until its elbow is that much higher
      if (P.elbowString > 0) {
        const S = worldP(V[36], H.arm), la = H.la * ws, lf = H.lf * ws;
        const dv = V[30].copy(H.W).sub(S); const dist = dv.length(); dv.multiplyScalar(1 / Math.max(dist, 1e-6));
        const L = clamp(dist, Math.abs(la - lf) + 1e-3, (la + lf) * 0.999), a0 = (la * la - lf * lf + L * L) / (2 * L), r = Math.sqrt(Math.max(la * la - a0 * a0, 0));
        const pp = V[31].copy(pole).addScaledVector(dv, -pole.dot(dv));
        if (pp.lengthSq() > 1e-10 && r > 0.02 * ws) {
          pp.normalize();
          const qq = V[32].crossVectors(dv, pp), pu = pp.dot(UPw), qu = qq.dot(UPw);
          // on the elbow's circle its height is R cos(theta - phi) (theta: turn of the pole from pp towards qq): solve for
          // the height change; of the two roots take the nearer one, the outward one (away from the body) when they tie
          const R = Math.hypot(pu, qu), dh = P.elbowString * ws * (1.5 - clamp(SS.sArm, -0.5, 3.5)) * mdl * on;
          let th = 0;
          if (R > 0.05 && Math.abs(dh) > 1e-5) {
            const phi = Math.atan2(qu, pu), cp = clamp(Math.cos(phi) + dh / (r * R), -1, 1), ac = Math.acos(cp);
            const wrap = (x) => Math.atan2(Math.sin(x), Math.cos(x));
            const t1 = wrap(phi + ac), t2 = wrap(phi - ac), out = -qq.dot(LFw);          // the arm's outward side: the player's right
            const st = pl.state, prev = st.elbTh;
            if (prev === undefined || st.seekNow) th = Math.abs(Math.abs(t1) - Math.abs(t2)) < 0.3 ? (Math.sign(t1) === Math.sign(out) ? t1 : t2) : Math.abs(t1) < Math.abs(t2) ? t1 : t2;
            else th = Math.abs(t1 - prev) < Math.abs(t2 - prev) ? t1 : t2;              // the root nearest last frame's: continuous
            th = clamp(th, -0.8, 0.8);
          }
          if (fin) pl.state.elbTh = th;
          pole.copy(pp).multiplyScalar(Math.cos(th)).addScaledVector(qq, Math.sin(th));
        }
      }
    }
  }
  // the stick-side normal of a bow on string level s (world): the arm's plane for the elbow
  function bowUpAt(pl, P, s, out) {
    const I = pl.inst, i0 = clamp(Math.round(s), 0, 3);
    const t = V[40].copy(I.strings[i0].B).sub(I.strings[i0].N).normalize();
    const xp = V[41].set(1, 0, 0); xp.addScaledVector(t, -xp.dot(t)).normalize();
    const nc = V[42].crossVectors(t, xp);
    const th = tiltOf(pl, s) * D2R;
    const a = V[43].copy(xp).multiplyScalar(I.d * Math.cos(th)).addScaledVector(nc, Math.sin(th)).normalize();
    out.copy(nc).addScaledVector(a, -nc.dot(a)).normalize();
    return out.transformDirection(M[0]);           // M[0]: the instrument mesh's world matrix during update()
  }
  const HOLD_FINGERS = [['index', 1, 0.2, 0], ['middle', 1, 0.5, 1], ['ring', 1, 0.5, 1], ['pinky', 2, 1, 2]];   // finger, effector segment, t, last joint
  function solveFingersR(pl, P, w) {
    const H = pl.hands.R, ws = pl.ws, Hp = H.wc, Hq = H.qT, curl = P.bowCurl, tgt = H.tgt;
    const spec = HOLD_FINGERS;
    const warm = H.warm && !pl.state.seekNow;
    for (let k = 0; k < 4; k++) {
      const sp = spec[k], fn = sp[0], seg = sp[1], t = sp[2], last = sp[3];
      const fz = H.fingers[fn];
      if (!warm) { fz.ang[0] = 0.6; fz.ang[1] = 0.6 + 0.7 * curl; fz.ang[2] = 0.35 + 0.6 * curl; fz.abdAng = 0; }
      ccdFinger(fz, Hp, Hq, ws, tgt[k], seg, t, last, warm ? 2 : 4);
      if (fn === 'pinky') { fz.ang[1] = Math.max(fz.ang[1], 0.5 + 0.5 * curl); fz.ang[2] = Math.max(fz.ang[2], 0.35 + 0.4 * curl); }
      fingerFK(fz, Hp, Hq, ws);
      writeFinger(fz, w);
    }
    const th = H.fingers.thumb;
    if (!warm) { th.ang[0] = 0.2; th.ang[1] = 0.35; th.ang[2] = 0.5; th.abdAng = 0; }
    ccdFinger(th, Hp, Hq, ws, tgt[4], 2, 1, 2, warm ? 2 : 4);
    H.warm = true;
    th.ang[2] = Math.max(th.ang[2], 0.45);    // the thumb stays bent
    fingerFK(th, Hp, Hq, ws);
    writeFinger(th, w);
  }

  // feet planted where the clip has them; cello: the knees hold the lower bout from both sides (each knee to its own side
  // of the cello, `kneeGap` off it), the feet set apart under the knees (a slow, smoothed shift: they never slide)
  function legs(pl, P, Mi, dt, seek) {
    if (!pl.base.ok) return;
    const b = pl.b, ws = pl.ws, st = pl.state;
    const cello = pl.group === 'cello' && P.kneeHold > 0;
    let ka = null, kb = null, xc = null;
    if (cello) {
      ka = V[32].copy(pl.inst.mk.knee_a).applyMatrix4(Mi); kb = V[33].copy(pl.inst.mk.knee_b).applyMatrix4(Mi);
      if (ka.dot(LFw) > kb.dot(LFw)) { const t = ka; ka = kb; kb = t; }        // ka: the player's right side, kb: left
      xc = V[34].copy(kb).sub(ka); xc.addScaledVector(UPw, -xc.dot(UPw)).normalize();   // across the cello (level), to the left
    }
    for (let i = 0; i < 2; i++) {
      const up = i ? b.thighR : b.thighL, lo = i ? b.kneeR : b.kneeL, ft = i ? b.footR : b.footL;
      const hip = worldP(V[40], up);
      const pole = V[30].copy(pl.base.kneeP[i]).sub(hip);
      const foot = V[41].copy(pl.base.footP[i]);
      if (cello) {
        // where the knee joint should be across the cello: the side marker, out by the gap and the knee's own half width
        const side = i ? ka : kb, sgn = i ? -1 : 1;
        const half = Math.abs(V[35].copy(lbs(V[36], i ? pl.anchors.kneeInR : pl.anchors.kneeInL)).sub(pl.base.kneeP[i]).dot(xc));
        const want = side.dot(xc) + sgn * (P.kneeGap * ws + Math.min(half, 0.07 * ws));
        const have = pl.base.kneeP[i].dot(xc);
        let need = (want - have) * sgn; need = need > 0 ? need * P.kneeHold : 0;        // only ever outwards
        // the knee follows the cello (smoothed 0.5 s); the foot keeps its place
        const k = seek || !st.footInit ? 1 : 1 - Math.exp(-dt / 0.5);
        st.knee[i] += (need - st.knee[i]) * k;
        const sh = st.knee[i] * sgn;
        const kneeW = V[37].copy(pl.base.kneeP[i]).addScaledVector(xc, sh);
        // the foot goes most of the way under the knee, set once (start, seek) in the player's own frame: planted
        if (seek || !st.footInit) { const fo = st.footOff[i]; V[38].copy(xc).multiplyScalar(sh * P.feetApart); fo.set(V[38].dot(LFw), V[38].dot(UPw), V[38].dot(FWw)); }
        const fo = st.footOff[i];
        foot.addScaledVector(LFw, fo.x).addScaledVector(UPw, fo.y).addScaledVector(FWw, fo.z);
        pole.copy(kneeW).sub(hip);
      }
      const la = lo.position.length() * ws, lf = ft.position.length() * ws;
      twoBone(up, lo, ft, la, lf, foot, pole, pl.base.footQ[i], null, V[44]);
    }
    if (cello) st.footInit = true;
    b.thighL.updateMatrixWorld(true); b.thighR.updateMatrixWorld(true);
  }

  // ---------------------------------------------------------------- update
  const SIDES = ['L', 'R'];
  const PROF = {}; let ptT = 0, ptL = null;
  const PT = (l) => { if (!params.profile) return; const n = performance.now(); if (ptL) PROF[ptL] = (PROF[ptL] || 0) + n - ptT; ptL = l; ptT = n; };
  function update(segSeconds, dt, opt = {}) {
    const t0 = performance.now();
    dt = clamp(dt || 0, 0, 0.1);
    const target = params.enabled ? 1 : 0;
    fade = target > fade ? Math.min(target, fade + dt / 0.35) : Math.max(target, fade - dt / 0.35);
    stats.fade = fade;
    if (fade <= 0) { stats.ms = 0; return stats; }
    const seek = Math.abs(segSeconds - lastSeg) > 0.5;
    lastSeg = segSeconds;
    const f = segSeconds * fps;
    const hz = opt.hz || null;
    for (const pl of players) {
      const b = pl.b, P = pl.P, o = pl.out, st = pl.state;
      st.seekNow = seek;
      resolveParams(pl);
      const wAll = fade * clamp(params.amount, 0, 1);
      // save what the clip / humanizer left (restored before the next frame)
      for (const s of pl.saved) { s.q.copy(s.bone.quaternion); s.p.copy(s.bone.position); }
      pl.dirty = true;
      pl.ws = V[0].setFromMatrixColumn(pl.root.matrixWorld, 0).length();
      UPw.setFromMatrixColumn(pl.root.matrixWorld, 1).normalize();
      FWw.setFromMatrixColumn(pl.root.matrixWorld, 2).normalize();
      LFw.setFromMatrixColumn(pl.root.matrixWorld, 0).normalize();
      b.hips.updateMatrixWorld(true); b.instrument.updateMatrixWorld(true); b.bow.updateMatrixWorld(true);
      for (const s of SIDES) {                    // the capture's hands and fingers (for blends)
        const H = pl.hands[s];
        worldP(H.capP, H.hand); worldQ(H.capQ, H.hand); worldP(H.capE, H.fore); worldP(H.capS, H.arm);
        const FL = H.list; for (let i = 0; i < FL.length; i++) { const fz = FL[i]; for (let j = 0; j < 3; j++) fz.cap[j].copy(fz.bones[j].quaternion); }
      }
      PT('pre');
      analyse(pl, f);
      const C = pl.cap;
      // bow-stroke model (bowstroke.js): stroke, string, on-string weight, sounding point from the capture's events
      // (zero-phase tracks built once), blended with the capture's per-frame values by `strokeModel`
      let mdl = 0; const SS = pl.SS;
      if (pl.ev && P.strokeModel > 0) {
        if (strokeStale(pl.stroke, P)) buildStroke(pl);
        sampleStroke(pl.stroke, f, P, SS);
        mdl = clamp(P.strokeModel, 0, 1);
      }
      st.mdl = mdl;
      // the contact stays on its string; the bow's inclination (s) lives around it. A bow touches a string over about a
      // third of the angle to the next one each side, so the contact sits on the nearest string and only passes over
      // in the middle third of a crossing (quick alternations rock the bow about the double stop, each string touched)
      const sc0 = Math.floor(SS.sC), scf = SS.sC - sc0;
      o.s = C.s + (sc0 + sstep((scf - 0.35) / 0.3) - C.s) * mdl; o.sIncl = C.s + (SS.s - C.s) * mdl; o.u = C.u + (SS.u - C.u) * mdl;
      if (!st.spInit || seek) { st.spC = C.sp; st.spInit = true; } else st.spC += (C.sp - st.spC) * (1 - Math.exp(-dt / 0.6));
      const spCap = C.sp + (st.spC - C.sp) * mdl;                 // the model takes only the capture's slow trend
      o.sp = clamp(P.soundPoint + SS.sp * mdl + (spCap - P.soundPoint) * P.spFollow, 0.06, 0.94);
      if (!st.upInit || seek) { st.up = C.up; st.upInit = true; } else st.up += (C.up - st.up) * (1 - Math.exp(-dt / 0.35));
      C.up = st.up;
      const w = wAll * C.up;                      // instrument held as it should be
      o.w = w; o.up = C.up;
      // instrument target, smoothed, plus the humanizer's own instrument life
      const Mt = M[1];
      PT('analyse');
      if (pl.group === 'chin') chinInstrument(pl, P, Mt); else celloInstrument(pl, P, Mt);
      Mt.decompose(V[1], Q[3], V[2]);
      if (!st.init || seek || P.smooth <= 0) { st.pF.copy(V[1]); st.qF.copy(Q[3]); st.init = true; }
      else { const k = 1 - Math.exp(-dt / P.smooth); st.pF.lerp(V[1], k); st.qF.slerp(Q[3], k); }
      Mt.compose(st.pF, st.qF, V[2]);
      if (hz?.instLife) {
        const life = hz.instLife(pl.name);
        if (life) {
          const piv = V[3].copy(pl.group === 'chin' ? pl.inst.mk.chin : pl.inst.mk.end).applyMatrix4(instFrame(pl, Mt, V[4], V[5], V[6], V[7]));
          M[2].makeTranslation(-piv.x, -piv.y, -piv.z).premultiply(M[3].makeRotationFromQuaternion(life)).premultiply(M[4].makeTranslation(piv.x, piv.y, piv.z));
          Mt.premultiply(M[2]);
        }
      }
      const Mout = blendM(o.inst, C.inst, Mt, w);
      setWorldM(b.instrument, Mout);
      b.instrument.updateMatrixWorld(true);
      const Mi = M[0].copy(instFrame(pl, Mout));                   // instrument mesh world matrix
      // cello: out of the thighs (their flesh, not the skirt), smoothed like the violins' contacts
      if (pl.group === 'cello' && w > 0.001 && pl.near.length) {
        skinNear(pl);
        const dp = skinPush(pl, Mi, V[20], 2);
        const dl = dp.length(), cap = P.celloPush * pl.ws; if (dl > cap) dp.multiplyScalar(cap / dl);
        // the endpin back on the floor: slide the cello down its own axis (the chest contact slides along its back)
        { const ax = V[21].setFromMatrixColumn(M[4].extractRotation(Mi), 2).negate();       // towards the scroll
          const ay = ax.dot(UPw); if (ay > 0.2) dp.addScaledVector(ax, -dp.dot(UPw) / ay); }
        const ks = !st.accInit || seek ? 1 : 1 - Math.exp(-dt / Math.max(P.smooth, 1e-3));
        st.acc.lerp(dp, ks); st.accInit = true;
        Mout.premultiply(M[2].makeTranslation(st.acc.x - dp.x, st.acc.y - dp.y, st.acc.z - dp.z)).premultiply(M[3].makeTranslation(dp.x, dp.y, dp.z));
        Mi.copy(instFrame(pl, Mout));
        setWorldM(b.instrument, Mout); b.instrument.updateMatrixWorld(true);
      }
      // jaw onto the chinrest: the head turns and tilts as it likes, then neck and head close towards the chinrest within
      // `headClose`; what is left the instrument takes: up off the collarbone (a shoulder rest's height, `shoulderLift`, part
      // of it as a raised shoulder) and sliding a little on it (`chinSlide`). Three rounds; then nothing inside the body.
      o.lift = 0; o.slide = 0;
      PT('instTarget');
      if (pl.group === 'chin' && w > 0.001) {
        Mi.decompose(V[9], Q[4], V[10]);
        const nTop = V[11].set(0, 1, 0).applyQuaternion(Q[4]);
        headPrefer(pl, P, w);
        skinNear(pl);                            // the body's samples once; the head's again whenever the head moved (headGap)
        const T = o.T, J = o.J, acc = V[12].set(0, 0, 0), blk = st.blk.set(0, 0, 0);
        st.M0.copy(Mout);
        let used = 0;
        const liftMax = P.shoulderLift * pl.ws, slideMax = P.chinSlide * pl.ws;
        for (let it = 0; it < 2; it++) {
          T.copy(pl.inst.mk.chin).applyMatrix4(Mi).addScaledVector(nTop, P.chinGap * pl.ws);
          if (pl.dbgOn) { lbs(J, pl.anchors.jawL); (pl.dbgIt ||= []).push(['pre', it, T.distanceTo(J) * 1000, V[30].copy(J).sub(T).dot(nTop) * 1000]); }
          used += headClose(pl, P, T, w, used, it);
          lbs(J, pl.anchors.jawL);
          if (pl.dbgOn) pl.dbgIt.push(['post', it, T.distanceTo(J) * 1000, V[30].copy(J).sub(T).dot(nTop) * 1000, used / D2R]);
          // the rest: move the instrument (soft limits) so the chinrest meets the jaw
          const r = V[13].copy(J).sub(T).multiplyScalar(w);
          // across: the jaw anchor over the chinrest; up / down: the real skin of the jaw onto the instrument (gap = 0)
          const hg = headGap(pl, Mi);
          const rn = (hg < 1e8 ? hg - P.chinGap * pl.ws : r.dot(nTop)) * w;
          r.addScaledVector(nTop, rn - r.dot(nTop));
          const nNew = clamp(acc.dot(nTop) + rn, -P.shoulderDrop * pl.ws, liftMax);
          const pl0 = V[14].copy(acc).addScaledVector(nTop, -acc.dot(nTop)).add(r).addScaledVector(nTop, -rn);
          const sl = pl0.length(); if (sl > slideMax) pl0.multiplyScalar(slideMax / sl);
          const d = V[15].copy(pl0).addScaledVector(nTop, nNew).sub(acc);
          if (blk.lengthSq() > 1e-12) { const bn = V[16].copy(blk).normalize(), dd = d.dot(bn); if (dd < 0) d.addScaledVector(bn, -dd); }   // never back into the skin
          acc.add(d);
          Mout.premultiply(M[2].makeTranslation(d.x, d.y, d.z)); Mi.premultiply(M[2]);
          // and out of the body (collarbone, chest, neck from below and the side; the jaw and cheek only from above)
          {
            const dp = skinPush(pl, Mi, V[20], 2);
            if (pl.dbgOn) pl.dbgIt.push(['push', it, dp.length() * 1000, dp.dot(nTop) * 1000]);
            if (dp.lengthSq() > 1e-12) { acc.add(dp); blk.add(dp); Mout.premultiply(M[2].makeTranslation(dp.x, dp.y, dp.z)); }
          }
        }
        // the offset is smoothed (contacts switch between skin samples: no jitter); the head follows the result exactly
        const ks = !st.accInit || seek ? 1 : 1 - Math.exp(-dt / Math.max(P.chinSmooth, 1e-3));
        st.acc.lerp(acc, ks); st.accInit = true; acc.copy(st.acc);
        Mout.copy(st.M0).premultiply(M[2].makeTranslation(acc.x, acc.y, acc.z));
        Mi.copy(instFrame(pl, Mout));
        setWorldM(b.instrument, Mout); b.instrument.updateMatrixWorld(true);
        T.copy(pl.inst.mk.chin).applyMatrix4(Mi).addScaledVector(nTop, P.chinGap * pl.ws);
        used += headClose(pl, P, T, w, used, 3);
        lbs(J, pl.anchors.jawL);
        pl.out.headDeg = used / D2R;
        o.lift = Math.max(acc.dot(nTop), 0); o.slide = V[13].copy(acc).addScaledVector(nTop, -acc.dot(nTop)).length();
        // the shoulder comes up with part of the lift
        const sh = Math.min(o.lift * 0.5, 0.015 * pl.ws);
        if (sh > 1e-4) {
          const clav = b.clavL, cs = worldP(V[13], clav), ca = worldP(V[14], b.armL);
          const lever = V[15].copy(ca).sub(cs); const ll = lever.length();
          if (ll > 1e-4) rotateBone(clav, Q[6].setFromAxisAngle(V[16].crossVectors(lever, UPw).normalize(), Math.asin(clamp(sh / ll, 0, 0.5))));
        }
      }
      PT('chin');
      // bow: on the string (locked), or the capture's (re-anchored to the moved instrument), blended by `on`
      if (!st.onInit || seek) { st.on = C.on; st.onInit = true; } else st.on += (C.on - st.on) * (1 - Math.exp(-dt / 0.05));   // bow lifts: no single-frame jumps
      const on = st.on + (SS.on - st.on) * mdl;                  // the model: eased landings and lifts from the play runs
      o.on = on;
      M[4].copy(C.inst).invert();
      const D = M[5].multiplyMatrices(Mout, M[4]);                 // instrument delta
      const Mbc = M[6].copy(C.bow);                                // off the string: where the capture's hand has it
      if (mdl > 0 && pl.rb) {
        // the model: the clip's bow smoothed zero-phase (the humanizer's live offset kept: C.bow * raw^-1 * smoothed)
        const rb = pl.rb, k = (segSeconds * (fps / 30) - rb.t0) / rb.dtk;
        trackM(MX[1], rb.P1, rb.Q1, k, rb.n); trackM(MX[0], rb.P0, rb.Q0, k, rb.n);
        MX[1].premultiply(MX[0].invert());
        Mbc.multiply(MX[0].copy(MX[1]));
        if (mdl < 1) blendM(Mbc, C.bow, M[6], mdl);
      }
      const wBow = wAll * clamp(on, 0, 1) * (pl.group === 'chin' ? C.up : 1);
      o.uB = o.u;
      let Mbl = lockedBow(pl, P, Mi, o.s, o.u, o.sp, M[7], o.sIncl);
      let Mb = blendM(o.bow, Mbc, Mbl, wBow);
      // out of the arm's reach (towards the tip): the bow slides along itself (the hair stays on the string), so the
      // frog comes back within reach; continuous in the pose, so no pops
      o.uOff = 0;
      if (wAll > 0.001 && mdl > 0) {
        // the model: the stroke within what the arm reaches (`REACH` of its length): as u grows the hand travels with the
        // frog along -A, so the reachable band of u is between a quadratic's roots
        const HR0 = pl.hands.R;
        // the keep-out (below) turns the bow about its contact: reckon the reach with the turned bow, else a turn can
        // carry the frog out of reach after the fact (the elbow snapping straight at string crossings near a neighbour)
        keepOutBow(pl, P, Mb, on > 0.5 ? o.contact : V[17].setFromMatrixPosition(Mb), players);
        bowHold(pl, P, Mb, 0);
        const A = bowAxis(V[25], Mb, pl);
        const Sh = worldP(V[21], HR0.arm);
        // reach: REACH of the arm, less what the follow-through may add
        const L = pl.bow.hairLen * pl.ws, Rr = ((HR0.la + HR0.lf) * REACH - 0.015 * P.wristFlex * mdl) * pl.ws;
        // with anthropometric arms (tools/train3d/arm_lengthen.py) the captured strokes are within reach: no girdle reach,
        // no region shift, no shortened strokes. A soft safety limit stays (the elbow never locks straight); it should
        // seldom act (o.uOff, `stats.reachFrames`).
        // natural scapular protraction towards the tip (bow position driven, not reach driven): the shoulder comes
        // towards the hand by up to `scapula` in the upper half
        const scapD = P.scapula * pl.ws * sstep((o.u - 0.45) / 0.5) * mdl * wBow;
        if (scapD > 1e-5) Sh.addScaledVector(V[23].copy(HR0.W).sub(Sh).normalize(), scapD);
        st.scapD = scapD;
        const c = V[22].copy(HR0.W).sub(Sh);
        const cA = c.dot(A), disc = cA * cA - c.lengthSq() + Rr * Rr, sq = disc > 0 ? Math.sqrt(disc) : 0;
        const uMax = disc > 0 ? o.u + (cA + sq) / L : 2, uMin = disc > 0 ? o.u + (cA - sq) / L : -1;
        // the limit itself wobbles with the keep-out turn and the bow's tilt: low-passed (a safety needs no zero lag)
        if (!st.lmInit || seek) { st.uMaxS = uMax; st.uMinS = uMin; st.lmInit = true; }
        else { const kk = 1 - Math.exp(-dt / 0.1); st.uMaxS += (Math.min(uMax, 2) - st.uMaxS) * kk; st.uMinS += (Math.max(uMin, -1) - st.uMinS) * kk; }
        o.uMax = uMax; o.uMin = uMin; o.dPerp = Math.sqrt(Math.max(c.lengthSq() - cA * cA, 0)) / pl.ws; o.uNear = o.u + cA / L; o.reachR = Rr / pl.ws;
        const k = 0.02;
        let uE = o.u;
        { const m = st.uMaxS, z = (uE - m) / k; uE = z > 30 ? m : uE - k * Math.log1p(Math.exp(z)); }    // soft minimum (tip end)
        { const m = st.uMinS, z = (m - uE) / k; uE = z > 30 ? m : uE + k * Math.log1p(Math.exp(z)); }    // soft maximum (frog end)
        if (o.u - uE > 0.01 || uE - o.u > 0.01) stats.reachFrames++;
        o.uOff = (o.u - uE) * wBow;
        o.uB = clamp(o.u - o.uOff, 0.02, 0.98);
        if (o.uOff > 1e-5) { Mbl = lockedBow(pl, P, Mi, o.s, o.uB, o.sp, M[7], o.sIncl); Mb = blendM(o.bow, Mbc, Mbl, wBow); }
        // off the string (the capture's bow) and still out of reach: the bow comes nearer as a whole
        if (wBow < 1) {
          bowHold(pl, P, Mb, 0);
          const toS = V[22].copy(Sh).sub(HR0.W), need = toS.length(), reach = (HR0.la + HR0.lf) * pl.ws * 0.975;
          if (need > reach) { const kk = (need - reach) * (1 - wBow) / need; Mb.premultiply(M[2].makeTranslation(toS.x * kk, toS.y * kk, toS.z * kk)); }
        }
      } else if (wAll > 0.001) {
        const HR0 = pl.hands.R;
        bowHold(pl, P, Mb);
        const Sh = worldP(V[21], HR0.arm), toS = V[22].copy(Sh).sub(HR0.W);
        const need = toS.length(), reach = (HR0.la + HR0.lf) * pl.ws * 0.975;
        if (need > reach) {
          toS.multiplyScalar(1 / need);
          Mb.decompose(V[23], Q[6], V[24]);
          const A = V[25].set(0, 0, -1).applyQuaternion(Q[6].multiply(Q[7].setFromRotationMatrix(M[1].extractRotation(pl.bow.rel))));
          // on the string: slide along the stick (signed: whichever way brings the frog nearer); off it: the bow comes
          // nearer as a whole
          const ad = A.dot(toS), ex = need - reach;
          const sl = clamp(ex * ad / (ad * ad + 0.09), -0.25 * pl.ws, 0.25 * pl.ws);          // continuous through ad = 0
          o.uOff = sl / (pl.ws * pl.bow.hairLen) * wBow;
          Mbl = lockedBow(pl, P, Mi, o.s, clamp(o.u - o.uOff, 0.02, 0.98), o.sp, M[7]);
          Mb = blendM(o.bow, Mbc, Mbl, wBow);
          if (wBow < 1) { const k = ex * (1 - wBow); Mb.premultiply(M[2].makeTranslation(toS.x * k, toS.y * k, toS.z * k)); }
        }
      }
      // keep-out against the neighbours (about the contact on the string, or the frog off it)
      const pivot = on > 0.5 ? o.contact : V[17].setFromMatrixPosition(Mb);
      keepOutBow(pl, P, Mb, pivot, players);
      setWorldM(b.bow, Mb); b.bow.updateMatrixWorld(true);
      PT('bow');
      // left hand on the neck
      const HL = pl.hands.L;
      if (w > 0.001) {
        leftHand(pl, P, Mi, segSeconds, dt, w);
        // the capture's hand, carried by the instrument delta, for the blend
        const cp = V[18].copy(HL.capP).applyMatrix4(D);
        D.decompose(V[19], Q[6], V[20]);
        const cq = Q[7].copy(Q[6]).multiply(HL.capQ);
        HL.W.lerpVectors(cp, HL.W, w); HL.qT.copy(cq.slerp(HL.qT, w));
        // wrist straightness: turn the hand towards the forearm, keeping the index base where it is
        for (let it = 0; it < 2; it++) {
          twoBone(HL.arm, HL.fore, HL.hand, HL.la * pl.ws, HL.lf * pl.ws, HL.W, HL.pole, HL.qT, { axis: HL.twistAx, share: 0.5 }, HL.wc);
          if (it === 1 || P.lhWrist <= 0) break;
          HL.arm.updateMatrixWorld(true);
          const fore = V[21].copy(HL.wc).sub(worldP(V[22], HL.fore)).normalize();
          const fh = V[23].set(1, 0, 0).applyQuaternion(Q[8].copy(HL.qT).multiply(HL.qHandF));
          const R = Q[9].setFromUnitVectors(fh, fore);
          const Rp = QI.identity().slerp(R, P.lhWrist * 0.5 * w);
          const mcp = V[24].copy(HL.iPos).multiplyScalar(pl.ws).applyQuaternion(HL.qT).add(HL.W);
          HL.qT.premultiply(Rp);
          HL.W.copy(mcp).sub(V[25].copy(HL.iPos).multiplyScalar(pl.ws).applyQuaternion(HL.qT));
        }
        solveFingersL(pl, P, w);
      }
      PT('lhand');
      // right hand on the bow
      const HR = pl.hands.R;
      if (wAll > 0.001) {
        // fast string crossings: the wrist stays where a bow at the smoothed string level would put it; the hand turns
        // about the fingers' contact to reach the real stick (wrist and fingers take `wristCross` of the crossing)
        let WA = null;
        if (mdl > 0 && P.wristCross > 0 && wBow > 0.01 && Math.abs(pl.SS.sHand - o.s) > 0.005) {
          V[17].copy(o.contact);
          const MbA = lockedBow(pl, P, Mi, clamp(pl.SS.sHand, 0, 3), o.uB, o.sp, MX[1]);
          o.contact.copy(V[17]);
          if (wBow < 1) blendM(MbA, Mbc, MbA, wBow);
          bowHold(pl, P, MbA, 0);
          WA = st.WA.copy(HR.W);
        }
        bowHold(pl, P, Mb, mdl, WA, true);
        const Mbr = M[2].copy(Mb).multiply(M[3].copy(C.bow).invert());   // the capture's hand carried by the bow's move
        const cp = V[18].copy(HR.capP).applyMatrix4(Mbr);
        Mbr.decompose(V[19], Q[6], V[20]);
        const cq = Q[7].copy(Q[6]).multiply(HR.capQ);
        HR.W.lerpVectors(cp, HR.W, wAll); HR.qT.copy(cq.slerp(HR.qT, wAll));
        // the scapula (bow block): the collarbone turns the shoulder towards the wrist by st.scapD
        if (mdl > 0 && st.scapD > 1e-5) {
          const Sh = worldP(V[21], HR.arm), cs = worldP(V[23], b.clavR), lever = V[24].copy(Sh).sub(cs), ll = lever.length();
          const dir = V[26].copy(HR.W).sub(Sh).normalize(), ax = V[25].crossVectors(lever, dir), al = ax.length();
          if (ll > 1e-4 && al > 1e-8) rotateBone(b.clavR, Q[8].setFromAxisAngle(ax.multiplyScalar(1 / al), Math.asin(clamp(st.scapD * al / ll / ll, 0, 0.5))));
        }
        // a last resort if the wrist is still out of reach: the collarbone turns the shoulder towards the wrist (<= 5 cm)
        {
          const Sh = worldP(V[21], HR.arm), d = V[22].copy(HR.W).sub(Sh), dl = d.length(), reach = (HR.la + HR.lf) * pl.ws * (mdl > 0 ? 0.998 : 0.985);
          if (dl > reach) {
            const cs = worldP(V[23], b.clavR), lever = V[24].copy(Sh).sub(cs), ll = lever.length();
            const mv = Math.min(dl - reach, 0.05 * pl.ws);
            const ax = V[25].crossVectors(lever, d); const al = ax.length();
            if (ll > 1e-4 && al > 1e-8) rotateBone(b.clavR, Q[8].setFromAxisAngle(ax.multiplyScalar(1 / al), Math.asin(clamp(mv / ll, 0, 0.6))));
          }
        }
        twoBone(HR.arm, HR.fore, HR.hand, HR.la * pl.ws, HR.lf * pl.ws, HR.W, HR.pole, HR.qT, mdl > 0 ? (HR.twistM ||= { axis: HR.twistAx, share: 0.5, st }) : { axis: HR.twistAx, share: 0.5 }, HR.wc);
        solveFingersR(pl, P, wAll);
      }
      PT('rhand');
      // feet planted (the humanizer's hip turns), knees on the cello
      if (wAll > 0.001) legs(pl, P, Mi, dt, seek);
      PT('legs');
      spheres(pl);
      PT(null); ptL = null;
    }
    const ms = performance.now() - t0;
    stats.ms = ms; stats.msAvg = stats.msAvg ? stats.msAvg * 0.98 + ms * 0.02 : ms; stats.players = players.length;
    return stats;
  }

  // ---------------------------------------------------------------- metrics of the current pose (checks; not per frame)
  function measure() {
    const out = {};
    for (const pl of players) {
      const b = pl.b, ws = pl.ws, m = {};
      pl.root.updateMatrixWorld(true);
      UPw.setFromMatrixColumn(pl.root.matrixWorld, 1).normalize();
      const Mi = M[0].copy(instFrame(pl, b.instrument.matrixWorld));
      Mi.decompose(V[0], Q[0], V[1]);
      const nTop = V[2].set(0, 1, 0).applyQuaternion(Q[0]);
      const Minv = M[1].copy(Mi).invert();
      const mmS = 1000 / ws;                  // world -> mm at character size
      m.up = pl.group === 'chin' ? pl.cap.up : 1;
      m.on = pl.cap.on;
      if (pl.group === 'chin') {
        const chin = V[3].copy(pl.inst.mk.chin).applyMatrix4(Mi), jaw = lbs(V[4], pl.anchors.jawL);
        m.chinGap = V[5].copy(jaw).sub(chin).dot(nTop) * mmS;
        m.chinDist = jaw.distanceTo(chin) * mmS;
        const end = V[6].copy(pl.inst.mk.end).applyMatrix4(Mi), clav = lbs(V[7], pl.anchors.clavL);
        m.endClav = end.distanceTo(clav) * mmS;
        m.endNeck = capSD(pl, pl.capsules.neck, end) * mmS;
        const scroll = V[8].copy(pl.inst.mk.scroll).applyMatrix4(Mi), chinA = lbs(V[9], pl.anchors.chin);
        m.scrollVsChin = (scroll.dot(UPw) - chinA.dot(UPw)) * mmS;
        // the real contact: the jaw's skin over the instrument (gap > 0, inside < 0), and how far the jaw anchor is from
        // the chinrest across the instrument
        const hg = headGap(pl, Mi); m.chinSkin = hg < 1e8 ? hg * mmS : 999;
        m.chinOff = V[10].copy(jaw).sub(chin).addScaledVector(nTop, -V[10].dot(nTop)).length() * mmS;
      } else {
        const end = V[3].copy(pl.inst.mk.end).applyMatrix4(Mi);
        const floorY = V[4].setFromMatrixPosition(pl.root.matrixWorld).dot(UPw);
        m.endpinFloor = (end.dot(UPw) - floorY) * mmS;
        const ka = V[5].copy(pl.inst.mk.knee_a).applyMatrix4(Mi), kb = V[6].copy(pl.inst.mk.knee_b).applyMatrix4(Mi);
        // knees: the gap across from each inner knee to the cello's outline at the knee's place along it (999: the knee
        // is above / below the body)
        const kl = lbs(V[7], pl.anchors.kneeInL).applyMatrix4(Minv), kr = lbs(V[8], pl.anchors.kneeInR).applyMatrix4(Minv);
        m.kneeL = hfDist(pl.inst.hf, kl) * 1000; m.kneeR = hfDist(pl.inst.hf, kr) * 1000;
        const st = lbs(V[9], pl.anchors.sternum);
        let best = 1e9; for (const p0 of pl.inst.bodyPts) best = Math.min(best, V[10].copy(p0).applyMatrix4(Mi).distanceTo(st));
        m.chestContact = best * mmS;
      }
      // penetration: the deepest skin sample inside the instrument (height field), and the bow's stick through the skin
      let pen = 0, penAt = '', bpen = 0, bpenAt = '', cloth = 0;
      const MbS = M[2].multiplyMatrices(b.bow.matrixWorld, pl.bow.rel);
      const bf = V[44].set(0, pl.bow.stickY, 0.02).applyMatrix4(MbS), bt = V[45].copy(pl.bow.tip).applyMatrix4(MbS);
      for (const sv of pl.skin) {
        const wp = lbsVert(V[11], sv);
        const cp = V[10].copy(wp).applyMatrix4(Minv);
        const dd = hfDepth(pl.inst.hf, cp);
        let isCloth = sv.cloth;
        if (!isCloth && sv.limb) { const C = pl.capsules[sv.limb]; isCloth = segDist(wp, worldP(V[40], C.ba), worldP(V[41], C.bb)) > 1.7 * C.r * ws; }   // loose cloth (a skirt between the knees), live
        if (isCloth) { if (dd > cloth) cloth = dd; }
        else if (dd > pen) { pen = dd; penAt = sv.tag; }
        const bd = 0.005 * ws - segDist(wp, bf, bt);
        if (bd > bpen) { bpen = bd; bpenAt = sv.tag; }
      }
      m.penetration = pen * 1000; m.penAt = penAt; m.cloth = cloth * 1000; m.bowBody = bpen * mmS; m.bowBodyAt = bpenAt;
      // left hand: thumb pad to the neck surface, stopping fingertip to the string
      const H = pl.hands.L;
      const t3 = worldP(V[12], H.fingers.thumb.bones[2]), t4 = worldP(V[13], H.fingers.thumb.bones[3]);
      const pad = V[14].copy(t3).lerp(t4, 0.6).applyMatrix4(Minv);
      const nk = neckAt(pl, -pad.z);
      const inNeck = -pad.z <= pl.inst.I.markers.nut[1] + 0.01 && -pad.z >= pl.inst.neck[pl.inst.neck.length - 1].y - 0.02;
      if (inNeck) {
        const cy = (nk.lo + nk.hi) * 0.5, hy = (nk.hi - nk.lo) * 0.5, hx = nk.hwN;
        const dx = pad.x, dy = pad.y - cy, rr = Math.hypot(dx, dy);
        const ang = Math.atan2(dy, dx), re = hx * hy / Math.hypot(hy * Math.cos(ang), hx * Math.sin(ang));
        m.thumbNeck = (rr - re - 0.008) * 1000;   // pad surface to the neck surface (thumb half thickness 8 mm); character mm
      } else m.thumbNeck = 999;
      const fn = ['index', 'middle', 'ring', 'pinky'];
      let best = 1e9;
      for (let k = 0; k < 4; k++) {
        const tip = worldP(V[15], H.fingers[fn[k]].bones[3]).applyMatrix4(Minv);
        for (let s = 0; s < 4; s++) { const y = -tip.z; if (y > pl.inst.I.markers.nut[1] || y < pl.inst.yFbEnd) continue; best = Math.min(best, stringPoint(V[16], pl, s, y).distanceTo(tip)); }
      }
      m.tipString = best < 1 ? (best - 0.0045) * 1000 : 999;
      // right hand on the bow: thumb tip and middle finger to the stick
      const R = pl.hands.R;
      const Mb = M[2].multiplyMatrices(b.bow.matrixWorld, pl.bow.rel);
      const s0 = V[17].set(0, pl.bow.stickY, 0.03).applyMatrix4(Mb), s1 = V[18].set(0, pl.bow.stickY, -0.12).applyMatrix4(Mb);
      const th = worldP(V[19], R.fingers.thumb.bones[3]);
      m.thumbStick = (segDist(th, s0, s1) - 0.004 * ws - 0.0075 * ws) * mmS;
      const mid = V[20].copy(worldP(V[21], R.fingers.middle.bones[1])).lerp(worldP(V[22], R.fingers.middle.bones[2]), 0.5);
      m.middleStick = (segDist(mid, s0, s1) - 0.004 * ws - 0.0075 * ws) * mmS;
      // bow on the string: hair to the nearest string (at the hair), angle to the string
      const hf = V[23].copy(pl.bow.hairFrog).applyMatrix4(Mb).applyMatrix4(Minv), ht = V[24].copy(pl.bow.hairTip).applyMatrix4(Mb).applyMatrix4(Minv);
      let hb = 1e9, ang = 0;
      for (let s = 0; s < 4; s++) {
        const S = pl.inst.strings[s];
        // closest points between the hair segment and the string segment
        const d = segSegDist(hf, ht, S.N, S.B);
        if (d < hb) { hb = d; const u = V[25].copy(ht).sub(hf).normalize(), t = V[26].copy(S.B).sub(S.N).normalize(); ang = Math.acos(clamp(Math.abs(u.dot(t)), 0, 1)) / D2R; }
      }
      m.hairString = hb * 1000; m.bowAngle = ang;
      // own body vs the bow
      // joints: wrists and elbows
      const lim = (side) => {
        const Hh = pl.hands[side];
        const E = worldP(V[27], Hh.fore), Wr = worldP(V[28], Hh.hand), Sh = worldP(V[29], Hh.arm);
        const ua = V[30].copy(Sh).sub(E).normalize(), fa = V[31].copy(Wr).sub(E).normalize();
        const elbow = Math.acos(clamp(ua.dot(fa), -1, 1)) / D2R;          // 180 = straight
        const fwd = V[32].copy(Wr).sub(E).normalize();
        const qh = worldQ(Q[1], Hh.hand).multiply(Hh.qHandF);
        const fh = V[33].set(1, 0, 0).applyQuaternion(qh), ah = V[34].set(0, 1, 0).applyQuaternion(qh), ph = V[35].set(0, 0, 1).applyQuaternion(qh);
        const flex = Math.atan2(fwd.dot(ph), fwd.dot(fh)) / D2R;          // + : hand bent towards the back of the hand
        const dev = Math.atan2(fwd.dot(ah), fwd.dot(fh)) / D2R;
        let fingerBad = 0;
        for (const fz of Object.values(Hh.fingers)) for (let j = 0; j < 3; j++) {
          const rel = Q[2].copy(fz.qb[j]).invert().multiply(fz.bones[j].quaternion);
          const angJ = 2 * Math.acos(clamp(Math.abs(rel.w), 0, 1));
          if (angJ > 2.0) fingerBad++;
        }
        return { elbow, wristFlex: flex, wristDev: dev, fingerBad };
      };
      const jl = lim('L'), jr = lim('R');
      m.elbowL = jl.elbow; m.elbowR = jr.elbow; m.wristL = jl.wristFlex; m.wristR = jr.wristFlex; m.wristDevL = jl.wristDev; m.wristDevR = jr.wristDev;
      m.jointBad = (jl.elbow > 178 ? 1 : 0) + (jr.elbow > 178 ? 1 : 0) + (jl.elbow < 25 ? 1 : 0) + (jr.elbow < 25 ? 1 : 0)
        + (Math.abs(jl.wristFlex) > 75 ? 1 : 0) + (Math.abs(jr.wristFlex) > 75 ? 1 : 0) + (Math.abs(jl.wristDev) > 40 ? 1 : 0) + (Math.abs(jr.wristDev) > 40 ? 1 : 0) + jl.fingerBad + jr.fingerBad;
      // feet (world, for slide between frames)
      m.footL = worldP(new THREE.Vector3(), b.toeL).toArray(); m.footR = worldP(new THREE.Vector3(), b.toeR).toArray();
      // bow clearance to neighbours' spheres (head, neck, shoulders)
      const Mm = M[3].multiplyMatrices(b.bow.matrixWorld, pl.bow.rel);
      const frog = V[36].set(0, pl.bow.stickY, 0).applyMatrix4(Mm), tip = V[37].copy(pl.bow.tip).applyMatrix4(Mm);
      let clr = 9;
      for (const o2 of players) {
        if (o2 === pl) continue;
        const K = []; const bb = o2.b;
        K.push([worldP(new THREE.Vector3(), bb.head).addScaledVector(UPw, 0.09 * ws), 0.13 * ws], [worldP(new THREE.Vector3(), bb.head), 0.12 * ws], [worldP(new THREE.Vector3(), bb.neck), 0.08 * ws], [worldP(new THREE.Vector3(), bb.armL), 0.08 * ws], [worldP(new THREE.Vector3(), bb.armR), 0.08 * ws]);
        for (let ti = 0; ti <= 10; ti++) { const p = V[38].copy(frog).lerp(tip, ti / 10); for (const [c, r] of K) clr = Math.min(clr, (p.distanceTo(c) - r) / ws); }
      }
      m.bowClear = clr * 1000;
      m.s = pl.out.s; m.u = pl.out.u; m.stop = pl.out.stop; m.pos = pl.out.pos; m.lift = pl.out.lift / ws * 1000; m.headDeg = pl.out.headDeg;
      for (const k in m) if (typeof m[k] === 'number' && !Number.isFinite(m[k])) m.nonFinite = (m.nonFinite || 0) + 1;
      out[pl.name] = m;
    }
    return out;
  }
  function segSegDist(p1, q1, p2, q2) {       // closest distance between two segments (canonical, metres)
    const d1 = V[39].copy(q1).sub(p1), d2 = V[40].copy(q2).sub(p2), r = V[41].copy(p1).sub(p2);
    const a = d1.dot(d1), e = d2.dot(d2), f = d2.dot(r);
    let s, t;
    const c = d1.dot(r), bb = d1.dot(d2), den = a * e - bb * bb;
    s = den > 1e-12 ? clamp((bb * f - c * e) / den, 0, 1) : 0;
    t = (bb * s + f) / e;
    if (t < 0) { t = 0; s = clamp(-c / a, 0, 1); } else if (t > 1) { t = 1; s = clamp((bb - c) / a, 0, 1); }
    return V[42].copy(p1).addScaledVector(d1, s).distanceTo(V[43].copy(p2).addScaledVector(d2, t));
  }

  // debug: world positions of anchors and targets (for overlays)
  function debugPoints(name) {
    const pl = players.find((p) => p.name === name); if (!pl) return null;
    pl.root.updateMatrixWorld(true);
    const o = {};
    for (const [k, a] of Object.entries(pl.anchors)) o[k] = lbs(new THREE.Vector3(), a).toArray();
    const Mi = instFrame(pl, pl.b.instrument.matrixWorld);
    for (const k of Object.keys(pl.inst.mk)) o['mk_' + k] = pl.inst.mk[k].clone().applyMatrix4(Mi).toArray();
    o.tgt = pl.hands.L.tgt.concat(pl.hands.R.tgt).map((t) => t.toArray());
    o.capsules = Object.fromEntries(Object.entries(pl.capsules).map(([k, c]) => [k, c.r]));
    o.anchorCounts = Object.fromEntries(Object.entries(pl.anchors).map(([k, a]) => [k, a.n]));
    return o;
  }

  // the parameters: one JSON object { version, enabled, amount, chin: {...}, cello: {...}, players: { <name>: {...} } };
  // a player's own entries win over its group's (the viola's own defaults are such entries, written at attach)
  function exportParams() { return JSON.parse(JSON.stringify(params)); }
  function importParams(obj) { importInto(params, obj); }
  function kindDefaults(pl, userGroup) {
    const kd = KIND_DEFAULTS[pl.kind]; if (!kd) return;
    for (const [k, v] of Object.entries(kd)) if (!(userGroup && k in userGroup) && params.players[pl.name]?.[k] === undefined) (params.players[pl.name] ||= {})[k] = v;
  }
  function reset() {                            // the defaults (keeps enabled)
    const en = params.enabled, d = correctorDefaults();
    params.amount = d.amount; params.chin = d.chin; params.cello = d.cello; params.players = {}; params.enabled = en;
    for (const pl of players) kindDefaults(pl, null);
  }
  function set(key, value, scope = 'all') {     // scope: 'all' | 'chin' | 'cello' | <player name>
    if (key === 'enabled') { params.enabled = !!value; return; }
    if (key === 'amount') { params.amount = +value; return; }
    const spec = CORRECTOR_PARAMS.find((p) => p.key === key); if (!spec) return;
    const groups = scope === 'all' ? ['chin', 'cello'] : scope === 'chin' || scope === 'cello' ? [scope] : null;
    if (groups) {                               // group-wide: the group's value, and no player of it keeps its own
      for (const g of groups) if (spec.group === 'both' || spec.group === g) params[g][key] = +value;
      for (const pl of players) if (groups.includes(pl.group) && params.players[pl.name]) delete params.players[pl.name][key];
    }
    else (params.players[scope] ||= {})[key] = +value;
  }
  function get(key, scope = 'chin') {
    if (key === 'enabled' || key === 'amount') return params[key];
    const pl = players.find((p) => p.name === scope);
    if (pl) { resolveParams(pl); return pl.P[key]; }
    const g = scope === 'cello' ? 'cello' : 'chin';
    return params[g][key];
  }

  return { PROF, params, stats, attach, restore, captureBase, update, measure, debugPoints, exportParams, importParams, reset, set, get,
    get players() { return players.map((p) => p.name); }, _players: players };
}

// height field of an instrument (see attach)
function buildHF(bone, main, cell) {
  const inv = new THREE.Matrix4().copy(main.matrixWorld).invert();
  const tris = [];
  const box = new THREE.Box3();
  bone.traverse((o) => {
    if (!o.isMesh || o.layers.mask !== 1 || o.userData.lookShell) return;
    const g = o.geometry, P = g.attributes.position, rel = new THREE.Matrix4().multiplyMatrices(inv, o.matrixWorld);
    const pts = []; for (let i = 0; i < P.count; i++) { const v = new THREE.Vector3().fromBufferAttribute(P, i).applyMatrix4(rel); pts.push(v); box.expandByPoint(v); }
    const idx = g.index ? g.index.array : null, n = idx ? idx.length : P.count;
    for (let i = 0; i < n; i += 3) tris.push([pts[idx ? idx[i] : i], pts[idx ? idx[i + 1] : i + 1], pts[idx ? idx[i + 2] : i + 2]]);
  });
  const x0 = box.min.x - cell, z0 = box.min.z - cell, nx = Math.ceil((box.max.x - x0) / cell) + 2, nz = Math.ceil((box.max.z - z0) / cell) + 2;
  const lo = new Float32Array(nx * nz).fill(1e9), hi = new Float32Array(nx * nz).fill(-1e9);
  const p = new THREE.Vector3();
  for (const [a, b, c] of tris) {
    const e = Math.max(a.distanceTo(b), b.distanceTo(c), c.distanceTo(a));
    const k = Math.min(Math.ceil(e / (cell * 0.7)), 60);
    for (let i = 0; i <= k; i++) for (let j = 0; j <= k - i; j++) {
      const u = i / k || 0, v = j / k || 0;
      p.copy(a).multiplyScalar(1 - u - v).addScaledVector(b, u).addScaledVector(c, v);
      const ix = Math.floor((p.x - x0) / cell), iz = Math.floor((p.z - z0) / cell), id = iz * nx + ix;
      if (p.y < lo[id]) lo[id] = p.y; if (p.y > hi[id]) hi[id] = p.y;
    }
  }
  // distance (cells) to the nearest empty cell: two-pass chamfer
  const ed = new Float32Array(nx * nz);
  for (let i = 0; i < ed.length; i++) ed[i] = lo[i] < 1e8 ? 1e6 : 0;
  for (let z = 0; z < nz; z++) for (let x = 0; x < nx; x++) { const i = z * nx + x; if (!ed[i]) continue; let d = ed[i]; if (x) d = Math.min(d, ed[i - 1] + 1); if (z) d = Math.min(d, ed[i - nx] + 1); if (x && z) d = Math.min(d, ed[i - nx - 1] + 1.414); if (z && x < nx - 1) d = Math.min(d, ed[i - nx + 1] + 1.414); ed[i] = d; }
  for (let z = nz - 1; z >= 0; z--) for (let x = nx - 1; x >= 0; x--) { const i = z * nx + x; if (!ed[i]) continue; let d = ed[i]; if (x < nx - 1) d = Math.min(d, ed[i + 1] + 1); if (z < nz - 1) d = Math.min(d, ed[i + nx] + 1); if (x < nx - 1 && z < nz - 1) d = Math.min(d, ed[i + nx + 1] + 1.414); if (x && z < nz - 1) d = Math.min(d, ed[i + nx - 1] + 1.414); ed[i] = d; }
  for (let i = 0; i < ed.length; i++) ed[i] = Math.max(ed[i] - 0.5, 0) * cell;
  return { x0, z0, nx, nz, cell, lo, hi, ed };
}
function hfAcross(h, p) {                     // distance across (x) from p to the outline in p's row (canonical)
  const iz = Math.floor((p.z - h.z0) / h.cell); if (iz < 0 || iz >= h.nz) return 0.999;
  let best = 0.999;
  for (let ix = 0; ix < h.nx; ix++) { const i = iz * h.nx + ix; if (!(h.lo[i] < 1e8)) continue; const d = Math.abs(h.x0 + (ix + 0.5) * h.cell - p.x) - 0.5 * h.cell; if (d < best) best = d; }
  return Math.max(best, 0);
}
function hfDist(h, p) {                       // approximate distance from p to the instrument's surface (0 inside)
  const ix = Math.floor((p.x - h.x0) / h.cell), iz = Math.floor((p.z - h.z0) / h.cell);
  if (ix >= 0 && iz >= 0 && ix < h.nx && iz < h.nz) { const i = iz * h.nx + ix; if (h.lo[i] < 1e8) return Math.max(h.lo[i] - p.y, p.y - h.hi[i], 0); }
  return hfAcross(h, p);
}
function hfDepth(h, p) {
  const ix = Math.floor((p.x - h.x0) / h.cell), iz = Math.floor((p.z - h.z0) / h.cell);
  if (ix < 0 || iz < 0 || ix >= h.nx || iz >= h.nz) return 0;
  const i = iz * h.nx + ix, lo = h.lo[i], hi = h.hi[i];
  if (!(p.y > lo && p.y < hi)) return 0;
  return Math.min(p.y - lo, hi - p.y, h.ed[i]);
}

function importInto(params, src) {
  if (!src || typeof src !== 'object') return;
  if ('enabled' in src) params.enabled = !!src.enabled;
  if ('amount' in src) params.amount = +src.amount;
  for (const g of ['chin', 'cello']) if (src[g]) for (const [k, v] of Object.entries(src[g])) if (k in params[g] && Number.isFinite(+v)) params[g][k] = +v;
  if (src.players) for (const [n, o] of Object.entries(src.players)) for (const [k, v] of Object.entries(o || {})) if (CORRECTOR_KEYS.includes(k) && Number.isFinite(+v)) (params.players[n] ||= {})[k] = +v;
}

// Live humanizer for the 3D quartet (the second animation layer; the live corrector, corrector.js, runs after it and
// holds the instruments by logic: see instLife below).
//
// Layer 1, CORRECTION, is baked into the GLBs (clip <person>_play): the performance as captured from the footage with all
// constraints closed (seat and feet, instrument pose, bow on the string, left hand on the neck, right arm from the frog,
// fingering and vibrato). Layer 2, this module, adds the string-player "life" every frame, procedurally and tweakably:
//
//   breath   chest and shoulders at each player's own wandering rate, inhale quicker than exhale
//   cue      before an entry a sharper in-breath, the head lifts and nods into the note; the desk partner answers
//   glance   head to the desk partner before entries and as phrases end; `viewer`: some of those go to the viewer's head
//   sway     torso turns and tips with the slow part of the stroke, leans in with the loudness; the head counter-turns
//   nod      small nod on strong down-bow changes
//   scapula  bow-arm shoulder reaches towards the tip and lifts for the low strings
//   follow   the hand lags the stick at bow changes; the instrument gives a little with each change and with vibrato
//   shifts   weight shifts on the seat every 5 to 11 s and after a phrase ends, with an out-breath (settling)
//   asym     fixed small asymmetries per player
//   drift    1/f postural noise (sums of slow sines with 1/f amplitudes), stronger while resting: never still
//   tremor   8 to 11 Hz physiological tremor on the instrument and on the resting bow
//
// What needs the whole performance to compute comes as per-frame driver tracks (public/train/quartet3d/drivers.json,
// written by tools/train3d/perf_solve.py): on-string weight, slow stroke position, reach, string level, hand lag, the
// instrument's kick, nod impulses, vibrato, loudness, entries and exits. Breath, noise, shifts and glances are generated
// here on a running clock, so every loop of the segment is different (and `seed` changes all of it).
//
// Contacts. Body offsets would pull hands off the instruments, so after the offsets, each frame:
//   * violin / viola ride on the body: the instrument's end is carried by the head (jaw), its direction turns with the
//     chest; the cello stays on its endpin (it only gets its own tiny motion);
//   * the bow keeps its baked place relative to the instrument while on the string (so hair-to-string distance, stroke
//     position, string and sounding point are exactly the capture's); a resting bow stays where the capture has it;
//   * both arms are re-solved with analytic two-bone IK to the wrists' baked places relative to instrument / bow, the
//     pole taken from the baked elbow (no flips), the reach clamped; fingers keep their baked poses on the moved hand;
//   * keep-out: the correction layer keeps every bow 8 cm clear of the neighbours' heads, necks and shoulders; live
//     offsets move bodies by a centimetre or two, so the bow is checked against the neighbours again (spheres on
//     their live joints) and, if it comes nearer than KEEP_OUT, turned away about its point on the string.
//
// API: const hz = createHumanizer(drivers, params); hz.attach(name, gltfRoot); per frame: hz.restore() (puts the baked
// values back), then the mixers pose the players, then hz.update(segmentSeconds, dtSeconds, cameraWorldPosition). hz.params is live (amount, seed, per-layer
// gains); hz.stats has the cost and the stability numbers of the last update.
import * as THREE from 'three';

export const HUMANIZE_DEFAULTS = {
  amount: 1, seed: 1,
  breath: 1, cue: 1, glance: 1, viewer: 0.35, sway: 1, nod: 1, scapula: 1, follow: 1, shifts: 1, asym: 1, drift: 1, tremor: 1,
};
export const HUMANIZE_LAYERS = ['breath', 'cue', 'glance', 'viewer', 'sway', 'nod', 'scapula', 'follow', 'shifts', 'asym', 'drift', 'tremor'];

const D2R = Math.PI / 180;
const KEEP_OUT = 0.07;                               // metres between the stick and a neighbour's head / neck / shoulder spheres
const LEFT = new THREE.Vector3(1, 0, 0), UP = new THREE.Vector3(0, 1, 0), FWD = new THREE.Vector3(0, 0, 1);   // glTF root: faces +z
const sstep = (x) => { x = Math.min(Math.max(x, 0), 1); return x * x * (3 - 2 * x); };
const bump = (t, c, rise, fall) => (t < c ? sstep((t - (c - rise)) / rise) : 1 - sstep((t - c) / fall));
function rng(seed) {                                 // mulberry32
  let a = (seed >>> 0) + 0x6d2b79f5;
  return () => { a |= 0; a = (a + 0x6d2b79f5) | 0; let t = Math.imul(a ^ (a >>> 15), 1 | a); t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t; return ((t ^ (t >>> 14)) >>> 0) / 4294967296; };
}
const hash = (a, b, c) => rng((a * 73856093) ^ (b * 19349663) ^ (c * 83492791))();
// unit-variance noise with a 1/f spectrum between lo and hi Hz: a few sines, log-spaced, random phases
function makeNoise(r, lo, hi, n = 5, slope = 1) {
  const f = [], a = [], p = [];
  let s = 0;
  for (let i = 0; i < n; i++) {
    const fi = lo * Math.pow(hi / lo, (i + r()) / n);
    const ai = 1 / Math.pow(fi, slope / 2);
    f.push(fi * 2 * Math.PI); a.push(ai); p.push(r() * 2 * Math.PI); s += ai * ai * 0.5;
  }
  const k = 1 / Math.sqrt(s);
  return (t) => { let v = 0; for (let i = 0; i < n; i++) v += a[i] * Math.sin(f[i] * t + p[i]); return v * k; };
}

// zero-phase Gaussian of a per-frame track (edges held); a new array
function gsmooth(a, sigma) {
  if (!a || !(sigma > 0)) return a;
  const n = a.length, r = Math.ceil(3 * sigma), w = [];
  let ws = 0; for (let k = -r; k <= r; k++) { const v = Math.exp(-0.5 * (k / sigma) ** 2); w.push(v); ws += v; }
  const out = new Float32Array(n);
  for (let i = 0; i < n; i++) { let s = 0; for (let k = -r; k <= r; k++) s += w[k + r] * a[Math.min(n - 1, Math.max(0, i + k))]; out[i] = s / ws; }
  return out;
}

export function createHumanizer(drivers, userParams = {}) {
  const params = { ...HUMANIZE_DEFAULTS, ...userParams };
  const P = drivers.params;                           // tuned amplitudes (degrees), from perf_config.json via the solver
  const fps = drivers.fps, N = drivers.frames;
  const players = [];
  const stats = { ms: 0, msAvg: 0, wristMissMm: 0, elbowDeg: 0, bowDriftMm: 0, handDriftMm: 0, clamps: 0, clearMm: null };
  let runT = 0, loop = 0, lastSeg = 0, builtSeed = null;

  // scratch
  const q1 = new THREE.Quaternion(), q2 = new THREE.Quaternion(), q3 = new THREE.Quaternion(), qR = new THREE.Quaternion();
  const v1 = new THREE.Vector3(), v2 = new THREE.Vector3(), v3 = new THREE.Vector3(), v4 = new THREE.Vector3(), v5 = new THREE.Vector3();
  const m1 = new THREE.Matrix4(), m2 = new THREE.Matrix4(), sc = new THREE.Vector3();
  const sample = (arr, f) => { const i = Math.min(Math.max(f, 0), N - 1); const a = Math.floor(i), b = Math.min(a + 1, N - 1); return arr[a] + (arr[b] - arr[a]) * (i - a); };
  // (pitch forward, roll to the left, yaw to the left) in degrees -> rotation in the player's root frame
  const rv = (out, pitch, roll, yaw) => out.setFromAxisAngle(UP, yaw * D2R).multiply(q3.setFromAxisAngle(LEFT, pitch * D2R)).multiply(q3.setFromAxisAngle(FWD, -roll * D2R));

  function buildNoise(pl) {
    const r = rng(1000 + pl.d.seed * 7919 + Math.round(params.seed) * 104729);
    const n3 = (lo, hi) => [makeNoise(r, lo, hi), makeNoise(r, lo, hi), makeNoise(r, lo, hi)];
    pl.nz = {
      rate: makeNoise(r, 0.02, 0.15, 3), depth: makeNoise(r, 0.02, 0.2, 3), base: 0.24 + 0.06 * r(), phase0: r() * 6.28,
      spine: n3(0.05, 0.6), hips: n3(0.03, 0.3), head: n3(0.05, 1.2), inst: n3(0.1, 2.0), rest: n3(0.15, 1.5),
      tr: [makeNoise(r, 8, 11, 2, 0), makeNoise(r, 8, 11, 2, 0), makeNoise(r, 8, 11, 2, 0)], trAmp: makeNoise(r, 0.1, 1.0, 3),
      asym: [r() * 2 - 1, r() * 2 - 1, r() * 2 - 1, r() * 2 - 1, r() * 2 - 1],
    };
    pl.breathPhase = pl.nz.phase0;
    pl.shift = { val: r() - 0.5, from: 0, to: 0, t0: -10, dur: 1, next: 2 + 4 * r(), r };
    pl.shift.from = pl.shift.to = pl.shift.val;
    pl.lastF = 0;
  }

  function attach(name, root) {
    const d0 = drivers.players[name];
    if (!d0) return;
    // the bow-arm layers get only low-frequency variation: the per-frame driver tracks they read are smoothed
    // zero-phase once (reach and string level sigma 3 frames, hand lag and the instrument's kick 1.5 frames: < 6 Hz)
    const d = params.bowLF === 0 ? d0 : { ...d0, reach: gsmooth(d0.reach, 3), low: gsmooth(d0.low, 3), lag: gsmooth(d0.lag, 1.5), kick: gsmooth(d0.kick, 1.5) };
    const bones = {};
    root.traverse((o) => { if (o.isBone) bones[o.name.replace(/^mixamorig:?/, '')] = o; });
    const need = ['Hips', 'Spine', 'Spine1', 'Spine2', 'Neck', 'Head', 'LeftShoulder', 'RightShoulder', 'LeftArm', 'LeftForeArm', 'LeftHand', 'RightArm', 'RightForeArm', 'RightHand', 'instrument', 'bow'];
    if (need.some((n) => !bones[n])) { console.warn('humanizer: bones missing for', name); return; }
    const pl = { name, root, d, b: bones, partner: drivers.players[d.partner] || null,
      A: { S: [new THREE.Vector3(), new THREE.Vector3()], E: [new THREE.Vector3(), new THREE.Vector3()], H: [new THREE.Vector3(), new THREE.Vector3()], qH: [new THREE.Quaternion(), new THREE.Quaternion()],
        inst: new THREE.Matrix4(), bow: new THREE.Matrix4(), head: new THREE.Matrix4(), qChest: new THREE.Quaternion() },
      rootQ: new THREE.Quaternion(), rootQi: new THREE.Quaternion(), wq: new Map(), pole: [new THREE.Vector3(0, -1, 0), new THREE.Vector3(0, -1, 0)] };
    // the bones this module writes: their baked values are kept and put back before the mixer poses the next frame
    // (three's mixer only rewrites a property when its animated value changed, so an offset would otherwise pile up)
    // the bow in its bone's frame: the stick runs along the mesh's long axis from the frog (bone origin) to the tip
    let mesh = null; bones.bow.traverse((o) => { if (o.isMesh && !mesh) mesh = o; });
    pl.tipL = new THREE.Vector3(0, 0, -0.68);
    if (mesh) {
      mesh.geometry.computeBoundingBox(); const bb = mesh.geometry.boundingBox;
      bones.bow.updateWorldMatrix(true, false); mesh.updateWorldMatrix(true, false);
      const rel = new THREE.Matrix4().copy(bones.bow.matrixWorld).invert().multiply(mesh.matrixWorld);
      const size = bb.getSize(new THREE.Vector3()); const ax = size.x > size.y && size.x > size.z ? 'x' : size.y > size.z ? 'y' : 'z';
      const a = bb.getCenter(new THREE.Vector3()), b2 = a.clone(); a[ax] = bb.min[ax]; b2[ax] = bb.max[ax];
      a.applyMatrix4(rel); b2.applyMatrix4(rel);
      pl.tipL.copy(a.length() > b2.length() ? a : b2);  // the end far from the frog
    }
    pl.keep = [];                                      // this player's keep-out spheres (world), refreshed every frame
    pl.keepA = [];                                     // the same on the baked pose
    for (let i = 0; i < 6; i++) { pl.keep.push({ c: new THREE.Vector3(), r: 0 }); pl.keepA.push({ c: new THREE.Vector3(), r: 0 }); }
    pl.saved = [...need].map((n) => ({ bone: bones[n], q: new THREE.Quaternion(), p: new THREE.Vector3() }));
    pl.dirty = false;
    pl.life = new THREE.Quaternion(); pl.lifeOn = false;     // the instrument's own motion this frame (world), for the corrector
    buildNoise(pl);
    players.push(pl);
  }

  function restore() {
    for (const pl of players) {
      pl.lifeOn = false;
      if (!pl.dirty) continue;
      for (const s of pl.saved) { s.bone.quaternion.copy(s.q); s.bone.position.copy(s.p); }
      pl.dirty = false;
    }
  }

  // rotate bone b by R (given in the root frame), with its parent's new world quaternion known
  function turn(pl, name, R) {
    const b = pl.b[name];
    const qp = pl.wq.get(b.parent) || b.parent.getWorldQuaternion(new THREE.Quaternion());
    if (!pl.wq.has(b.parent)) pl.wq.set(b.parent, qp);
    // world rotation = rootQ R rootQ^-1 ; local' = qp^-1 Rw qp local
    q1.copy(pl.rootQ).multiply(R).multiply(pl.rootQi);
    q2.copy(qp).invert().multiply(q1).multiply(qp);
    b.quaternion.premultiply(q2);
    let w = pl.wq.get(b);
    if (!w) { w = new THREE.Quaternion(); pl.wq.set(b, w); }
    w.copy(qp).multiply(b.quaternion);
  }

  function setWorld(bone, M) {                         // write a world matrix into a bone's local position / quaternion
    m2.copy(bone.parent.matrixWorld).invert().multiply(M);
    m2.decompose(bone.position, bone.quaternion, sc);
  }

  function ik(pl, i, side, W, qTarget, st) {
    const b = pl.b, A = pl.A;
    const arm = b[side + 'Arm'], fore = b[side + 'ForeArm'], hand = b[side + 'Hand'];
    const S = v1.setFromMatrixPosition(arm.matrixWorld), E0 = v2.setFromMatrixPosition(fore.matrixWorld), H0 = v3.setFromMatrixPosition(hand.matrixWorld);
    const la = S.distanceTo(E0), lf = E0.distanceTo(H0);
    const d = v4.copy(W).sub(S); const dist = d.length(); d.multiplyScalar(1 / Math.max(dist, 1e-6));
    const L = Math.min(Math.max(dist, Math.abs(la - lf) + 1e-3), (la + lf) * 0.999);
    st.wristMissMm = Math.max(st.wristMissMm, Math.abs(dist - L) * 1000);
    // pole: the baked elbow, square to the new shoulder-wrist line (kept from the last frame if degenerate)
    const p = v5.copy(A.E[i]).sub(A.S[i]); p.addScaledVector(d, -p.dot(d));
    if (p.lengthSq() > 1e-8) pl.pole[i].copy(p.normalize());
    const a = (la * la - lf * lf + L * L) / (2 * L), h = Math.sqrt(Math.max(la * la - a * a, 0));
    const E = v5.copy(S).addScaledVector(d, a).addScaledVector(pl.pole[i], h);
    // stability: how far the elbow direction is from the baked one
    q3.set(0, 0, 0, 1);
    const eb = A.E[i].clone().sub(A.S[i]).normalize(), en = E.clone().sub(S).normalize();
    st.elbowDeg = Math.max(st.elbowDeg, Math.acos(Math.min(1, eb.dot(en))) / D2R);
    // upper arm, forearm: shortest turns from where they are; hand: the target orientation
    const qA = arm.getWorldQuaternion(new THREE.Quaternion()), qF = fore.getWorldQuaternion(new THREE.Quaternion());
    const qP = arm.parent.getWorldQuaternion(new THREE.Quaternion());
    const R1 = q1.setFromUnitVectors(E0.clone().sub(S).normalize(), en);
    const qA2 = R1.clone().multiply(qA);
    const dirF = H0.clone().sub(E0).normalize().applyQuaternion(R1);
    const Wc = S.clone().addScaledVector(d, L);
    const R2 = q2.setFromUnitVectors(dirF, Wc.sub(E).normalize());
    const qF2 = R2.clone().multiply(R1).multiply(qF);
    arm.quaternion.copy(qP.invert().multiply(qA2));
    fore.quaternion.copy(qA2.clone().invert().multiply(qF2));
    hand.quaternion.copy(qF2.invert().multiply(qTarget));
  }

  function spheres(pl, K) {                            // head (two), neck, shoulders
    const b = pl.b, wsc = pl.root.getWorldScale(v5).x;
    K[0].c.setFromMatrixPosition(b.Head.matrixWorld); K[1].c.copy(K[0].c); K[0].c.y += 0.09 * wsc; K[0].r = 0.13 * wsc; K[1].r = 0.12 * wsc;
    K[2].c.setFromMatrixPosition(b.Neck.matrixWorld); K[2].r = 0.08 * wsc;
    K[3].c.setFromMatrixPosition(b.LeftArm.matrixWorld); K[3].r = 0.08 * wsc;
    K[4].c.setFromMatrixPosition(b.RightArm.matrixWorld); K[4].r = 0.08 * wsc;
    K[5].c.copy(K[3].c).lerp(K[2].c, 0.5); K[5].r = 0.08 * wsc;
  }

  const off = { hips: [0, 0, 0], spine: [0, 0, 0], neck: [0, 0, 0], head: [0, 0, 0], shL: [0, 0], shR: [0, 0], inst: [0, 0, 0], rest: [0, 0, 0], lag: 0 };
  function layers(pl, f, dt, cam) {
    const d = pl.d, nz = pl.nz, g = (k) => params.amount * params[k], chin = d.chin, cello = d.cello;
    for (const k of ['hips', 'spine', 'neck', 'head', 'inst', 'rest']) off[k][0] = off[k][1] = off[k][2] = 0;
    off.shL[0] = off.shL[1] = off.shR[0] = off.shR[1] = 0;
    const t = runT, on = sample(d.on, f), rest = sample(d.rest, f), play = sample(d.play, f);
    // breath
    pl.breathPhase += 2 * Math.PI * nz.base * (1 + 0.08 * nz.rate(t)) * dt;
    const x = (pl.breathPhase / (2 * Math.PI)) % 1;
    const br = (x < 0.4 ? Math.sin(0.5 * Math.PI * x / 0.4) ** 2 : Math.cos(0.5 * Math.PI * (x - 0.4) / 0.6) ** 2) - 0.45;
    const breath = br * (1 + 0.25 * nz.depth(t)) * g('breath');
    // cue and glances around entries / exits (events of this loop: random choices are per loop)
    let cue = 0, cueHead = 0, gl = 0, glView = 0;
    const ev = (e, k) => hash(d.seed * 31 + k, loop + Math.round(params.seed) * 7, e);
    for (const e of d.entries) {
      if (Math.abs(f - e) > 3 * fps) continue;
      const c = e - 0.22 * fps;
      cue += bump(f, c, 0.55 * fps, 0.45 * fps);
      cueHead += bump(f, c, 0.5 * fps, 0.22 * fps) - 0.8 * bump(f, e + 0.06 * fps, 0.2 * fps, 0.45 * fps);
      gl += bump(f, e - 0.55 * fps, 0.4 * fps, 0.4 * fps) * (0.7 + 0.3 * ev(e, 1));
    }
    for (const e of d.exits) {
      if (Math.abs(f - e) > 4 * fps) continue;
      const b = 0.5 * bump(f, e + 0.5 * fps, 0.45 * fps, 0.6 * fps);
      if (ev(e, 2) < 0.6 * (1 - 0.5 * params.viewer)) gl += b; else if (ev(e, 2) > 1 - 0.45 * params.viewer) glView += 2 * b;
    }
    if (pl.partner) for (const e of pl.partner.entries) {
      if (Math.abs(f - e) > 3 * fps) continue;
      if (sample(d.play, e) > 0.05) {
        const c = e - 0.22 * fps;
        cue += 0.35 * bump(f, c, 0.55 * fps, 0.45 * fps);
        cueHead += 0.35 * (bump(f, c, 0.5 * fps, 0.22 * fps) - 0.8 * bump(f, e + 0.06 * fps, 0.2 * fps, 0.45 * fps));
      }
      if (ev(e, 3) < 0.5) gl += 0.45 * bump(f, e - 0.35 * fps, 0.35 * fps, 0.45 * fps);
    }
    cue *= g('cue'); cueHead *= g('cue');
    off.spine[0] += -P.breath_chest_deg * breath - P.cue_chest_deg * cue;
    const lift = P.breath_shoulder_deg * breath + 1.25 * P.cue_chest_deg * cue;
    off.shL[0] += lift; off.shR[0] += lift * 0.9;
    off.head[0] += -P.cue_head_deg * cueHead * (chin ? 0.6 : 1);
    off.neck[0] += 0.25 * P.breath_chest_deg * breath;
    gl = Math.min(gl, 1.2) * g('glance');
    const gd = chin ? P.glance_chin_deg : P.glance_deg;
    off.head[2] += d.side * gd * gl * 0.7; off.neck[2] += d.side * gd * gl * 0.3; off.spine[2] += d.side * gd * gl * 0.12; off.head[0] += -0.12 * gd * gl;
    if (glView > 0 && cam) {                            // a look at the viewer: yaw / pitch towards the camera, clamped
      const hw = v1.setFromMatrixPosition(pl.b.Head.matrixWorld);
      const dir = v2.copy(cam).sub(hw).applyQuaternion(pl.rootQi);
      const yaw = Math.max(-38, Math.min(38, Math.atan2(dir.x, dir.z) / D2R)), pitch = Math.max(-12, Math.min(12, -Math.atan2(dir.y, Math.hypot(dir.x, dir.z)) / D2R));
      const w = Math.min(glView, 1) * g('glance') * (chin ? 0.3 : 1);
      off.head[2] += yaw * 0.65 * w; off.neck[2] += yaw * 0.3 * w; off.head[0] += pitch * 0.6 * w;
    }
    // sway with the stroke and the phrase
    const sway = sample(d.sway, f) * g('sway');
    const sy = P.sway_yaw_deg * sway * (cello ? 0.7 : 1), sr = P.sway_roll_deg * sway * (cello ? 1 : -1);
    off.spine[2] += sy; off.spine[1] += sr; off.spine[0] += P.lean_deg * sample(drivers.level, f) * play * g('sway');
    off.hips[2] += 0.2 * sy; off.head[2] += -0.55 * sy; off.head[1] += -0.5 * sr;
    // nod, scapula
    const nod = sample(d.nod, f) * g('nod');
    off.head[0] += P.nod_deg * nod * (chin ? 0.6 : 1); off.neck[0] += 0.4 * P.nod_deg * nod;
    off.shR[1] += P.scapula_reach_deg * sample(d.reach, f) * g('scapula'); off.shR[0] += P.scapula_lift_deg * sample(d.low, f) * g('scapula');
    // follow-through
    const gf = g('follow');
    off.lag = sample(d.lag, f) * gf;
    off.inst[0] += ((cello ? 0.06 : 0.30) * sample(d.kick, f) + (cello ? 0.03 : 0.12) * sample(d.vib, f)) * gf;
    off.inst[2] += (cello ? 0.04 : 0.20) * sample(d.vel, f) * gf;
    // weight shifts (running clock; a phrase end triggers one) and settling
    const sh = pl.shift;
    let trig = t >= sh.next;
    for (const e of d.exits) if (pl.lastF < e + 0.4 * fps && f >= e + 0.4 * fps && f - pl.lastF < fps) trig = true;
    if (trig) {
      sh.from = sh.from + (sh.to - sh.from) * sstep((t - sh.t0) / sh.dur);
      sh.to = Math.max(-1, Math.min(1, -sh.from * (0.3 + 0.7 * sh.r()) + sh.r() - 0.5));
      sh.t0 = t; sh.dur = 0.9 + 0.7 * sh.r(); sh.next = t + 5 + 6 * sh.r();
    }
    const shv = (sh.from + (sh.to - sh.from) * sstep((t - sh.t0) / sh.dur)) * g('shifts');
    off.hips[1] += P.shift_deg * shv; off.spine[1] += -0.6 * P.shift_deg * shv; off.head[1] += -0.25 * P.shift_deg * shv; off.hips[0] += 0.4 * P.shift_deg * shv * 0.5;
    let settle = 0;
    for (const e of d.exits) if (f > e && f - e < 4 * fps) settle += bump(f, e + 0.9 * fps, 0.8 * fps, 2.5 * fps);
    settle *= g('shifts');
    off.spine[0] += settle; off.shL[0] += -1.4 * settle; off.shR[0] += -1.6 * settle;
    // fixed asymmetries
    const ga = P.asym_deg * g('asym'), as = nz.asym;
    off.spine[1] += as[0] * 0.6 * ga; off.head[1] += as[1] * ga; off.head[2] += as[2] * 0.5 * ga; off.shL[0] += as[3] * 0.7 * ga; off.shR[0] += as[4] * 0.7 * ga;
    // drift and tremor
    const gain = (1 + (P.rest_gain - 1) * rest) * g('drift');
    const ws = [1, 0.8, 0.8], wh = [0.6, 1, 0.7], wd = [1, 0.7, 1];
    const trA = 1 + 0.4 * nz.trAmp(t), gt = g('tremor');
    for (let k = 0; k < 3; k++) {
      off.spine[k] += P.drift_spine_deg * gain * nz.spine[k](t) * ws[k];
      off.hips[k] += P.drift_hips_deg * gain * nz.hips[k](t) * wh[k];
      const hd = nz.head[k](t) * wd[k];
      off.head[k] += P.drift_head_deg * gain * hd * (chin ? 0.55 : 1); off.neck[k] += 0.35 * P.drift_head_deg * gain * hd;
      const tr = nz.tr[k](t) * trA;
      off.inst[k] += (P.tremor_deg * tr + 0.18 * nz.inst[k](t)) * gt * (cello ? 0.25 : 1);
      off.rest[k] += (2.5 * P.tremor_deg * tr + 0.9 * nz.rest[k](t)) * gt;
    }
    pl.lastF = f;
    return on;
  }

  const Dm = new THREE.Matrix4(), Db = new THREE.Matrix4(), dR = new THREE.Quaternion(), dRb = new THREE.Quaternion(), c0 = new THREE.Vector3(), c1 = new THREE.Vector3(), cb = new THREE.Vector3();
  const W = new THREE.Vector3(), qT = new THREE.Quaternion(), ID = new THREE.Quaternion(), ONE = new THREE.Vector3(1, 1, 1);
  const relA = new THREE.Matrix4(), relB = new THREE.Matrix4(), pa = new THREE.Vector3(), pb = new THREE.Vector3();

  function update(segSeconds, dt, cam, measure = false) {
    const t0 = performance.now();
    if (builtSeed !== params.seed) { for (const pl of players) buildNoise(pl); builtSeed = params.seed; }
    dt = Math.min(Math.max(dt, 0), 0.1);
    runT += dt;
    if (segSeconds < lastSeg - 1) loop++;               // the segment wrapped: new random choices
    lastSeg = segSeconds;
    const f = segSeconds * fps;
    const st = { wristMissMm: 0, elbowDeg: 0, bowDriftMm: 0, handDriftMm: 0 };
    for (const pl of players) {
      const b = pl.b, A = pl.A, cello = pl.d.cello;
      // A: the baked pose
      if (!pl.dirty) for (const s of pl.saved) { s.q.copy(s.bone.quaternion); s.p.copy(s.bone.position); }
      else for (const s of pl.saved) { s.bone.quaternion.copy(s.q); s.bone.position.copy(s.p); }     // update() twice without the mixer in between
      pl.dirty = true;
      b.Hips.parent.updateWorldMatrix(true, false);
      b.Hips.updateMatrixWorld(true); b.instrument.updateMatrixWorld(true); b.bow.updateMatrixWorld(true);
      pl.root.getWorldQuaternion(pl.rootQ); pl.rootQi.copy(pl.rootQ).invert();
      for (let i = 0; i < 2; i++) {
        const s = i ? 'Right' : 'Left';
        A.S[i].setFromMatrixPosition(b[s + 'Arm'].matrixWorld); A.E[i].setFromMatrixPosition(b[s + 'ForeArm'].matrixWorld);
        A.H[i].setFromMatrixPosition(b[s + 'Hand'].matrixWorld); b[s + 'Hand'].getWorldQuaternion(A.qH[i]);
      }
      spheres(pl, pl.keepA);
      A.inst.copy(b.instrument.matrixWorld); A.bow.copy(b.bow.matrixWorld); A.head.copy(b.Head.matrixWorld); b.Spine2.getWorldQuaternion(A.qChest);
      if (measure) { relA.copy(A.inst).invert().multiply(A.bow); pa.copy(A.H[0]).applyMatrix4(m1.copy(A.inst).invert()); }
      // the layers, as offsets in degrees
      const on = layers(pl, f, dt, cam);
      // B: body offsets down the chain
      pl.wq.clear();
      turn(pl, 'Hips', rv(qR, off.hips[0], off.hips[1], off.hips[2]));
      for (const [n, w] of [['Spine', 0.30], ['Spine1', 0.35], ['Spine2', 0.35]]) turn(pl, n, rv(qR, off.spine[0] * w, off.spine[1] * w, off.spine[2] * w));
      turn(pl, 'Neck', rv(qR, off.neck[0], off.neck[1], off.neck[2]));
      turn(pl, 'Head', rv(qR, off.head[0], off.head[1], off.head[2]));
      pl.wq.delete(b.Neck); pl.wq.delete(b.Head);
      turn(pl, 'LeftShoulder', qR.setFromAxisAngle(UP, -off.shL[1] * D2R).multiply(q3.setFromAxisAngle(FWD, off.shL[0] * D2R)));
      turn(pl, 'RightShoulder', qR.setFromAxisAngle(UP, off.shR[1] * D2R).multiply(q3.setFromAxisAngle(FWD, -off.shR[0] * D2R)));
      b.Hips.updateMatrixWorld(true);
      // instrument: carried by the jaw and turned with the chest (violin, viola); plus its own small motion
      c0.setFromMatrixPosition(A.inst);
      rv(qR, off.inst[0], off.inst[1], off.inst[2]);
      q1.copy(pl.rootQ).multiply(qR).multiply(pl.rootQi);                     // own motion, world
      pl.life.copy(q1); pl.lifeOn = true;
      if (cello) { c1.copy(c0); dR.copy(q1); }
      else {
        c1.copy(c0).applyMatrix4(m1.copy(A.head).invert()).applyMatrix4(b.Head.matrixWorld);
        b.Spine2.getWorldQuaternion(dR).multiply(q2.copy(A.qChest).invert()); dR.premultiply(q1);
      }
      // D = T(c1) R(dR) T(-c0)
      Dm.compose(c1, dR, ONE).multiply(m1.makeTranslation(-c0.x, -c0.y, -c0.z));
      setWorld(b.instrument, m1.copy(Dm).multiply(A.inst));
      // bow: with the instrument while on the string, where the capture has it while resting (with a little life)
      cb.copy(c0).lerp(c1, on); dRb.copy(ID).slerp(dR, on);
      Db.compose(cb, dRb, ONE).multiply(m1.makeTranslation(-c0.x, -c0.y, -c0.z));
      if (on < 1) {
        rv(qR, off.rest[0] * (1 - on), off.rest[1] * (1 - on), off.rest[2] * (1 - on));
        q1.copy(pl.rootQ).multiply(qR).multiply(pl.rootQi);
        v1.setFromMatrixPosition(A.bow).applyMatrix4(Db);                    // wobble about the frog
        Db.premultiply(m1.makeTranslation(-v1.x, -v1.y, -v1.z)).premultiply(m2.makeRotationFromQuaternion(q1)).premultiply(m1.makeTranslation(v1.x, v1.y, v1.z));
        dRb.premultiply(q1);
      }
      // keep-out against the neighbours (their spheres as of their last update)
      {
        const wsc = pl.root.getWorldScale(v5).x;
        m1.copy(Db).multiply(A.bow);
        const frog = v1.setFromMatrixPosition(m1), tip = v2.copy(pl.tipL).applyMatrix4(m1);
        const u = sample(pl.d.u || pl.d.on, f);
        const piv = v3.copy(frog).lerp(tip, on > 0.5 ? 0.03 + 0.92 * u : 0);
        // only what the live offsets take away is given back: the limit is the smaller of KEEP_OUT and the clearance the
        // baked bow has to the same sphere on the baked pose (the correction layer already keeps 8 cm to the real surface)
        const frogA = c0.setFromMatrixPosition(A.bow), tipA = c1.copy(pl.tipL).applyMatrix4(A.bow);
        let worst = -1e-4, wk = null, wt = 0;
        for (const o of players) {
          if (o === pl) continue;
          for (let ki = 0; ki < o.keep.length; ki++) {
            const k = o.keep[ki], kA = o.keepA[ki];
            if (!k.r) continue;
            for (const tt of [1, 0.85, 0.7, 0.5]) {
              const lim = Math.min(KEEP_OUT * wsc, Math.max(v4.copy(frogA).lerp(tipA, tt).distanceTo(kA.c) - kA.r - 0.015 * wsc, 0.02 * wsc));   // 1.5 cm of give
              const d = v4.copy(frog).lerp(tip, tt).distanceTo(k.c) - k.r - lim;
              if (d < worst) { worst = d; wk = k; wt = tt; }
            }
          }
        }
        if (wk) {
          const p = v4.copy(frog).lerp(tip, wt), arm = p.clone().sub(piv), g = p.clone().sub(wk.c).normalize();
          const ax = arm.clone().cross(g);
          if (arm.length() > 0.05 && ax.lengthSq() > 1e-10) {
            q1.setFromAxisAngle(ax.normalize(), Math.min(-worst * 1.1 / arm.length(), 14 * D2R));
            Db.premultiply(m1.makeTranslation(-piv.x, -piv.y, -piv.z)).premultiply(m2.makeRotationFromQuaternion(q1)).premultiply(m1.makeTranslation(piv.x, piv.y, piv.z));
            dRb.premultiply(q1);
            st.clamps = (st.clamps || 0) + 1;
          }
        }
        st.clearMm = Math.min(st.clearMm ?? 0, worst * 1000);   // how far inside the limit the live bow was before clamping (mm, <= 0)
      }
      setWorld(b.bow, m1.copy(Db).multiply(A.bow));
      // arms back onto instrument and bow
      W.copy(A.H[0]).applyMatrix4(Dm); qT.copy(dR).multiply(A.qH[0]);
      ik(pl, 0, 'Left', W, qT, st);
      W.copy(A.H[1]).applyMatrix4(Db); qT.copy(dRb).multiply(A.qH[1]);
      if (off.lag) {                                     // the hand lags the stick: a small turn about the stick's cross axis
        v2.setFromMatrixColumn(b.bow.matrixWorld, 0).normalize();
        qT.premultiply(q1.setFromAxisAngle(v2, 4 * off.lag * D2R));
      }
      ik(pl, 1, 'Right', W, qT, st);
      spheres(pl, pl.keep);                               // for the others' keep-out
      if (measure) {                                     // stability: bow against instrument, left hand against instrument
        b.Hips.updateMatrixWorld(true); b.instrument.updateMatrixWorld(true); b.bow.updateMatrixWorld(true);
        relB.copy(b.instrument.matrixWorld).invert().multiply(b.bow.matrixWorld);
        if (on >= 0.999) st.bowDriftMm = Math.max(st.bowDriftMm, v1.setFromMatrixPosition(relA).distanceTo(v2.setFromMatrixPosition(relB)) * 1000);
        pb.setFromMatrixPosition(b.LeftHand.matrixWorld).applyMatrix4(m1.copy(b.instrument.matrixWorld).invert());
        st.handDriftMm = Math.max(st.handDriftMm, pa.distanceTo(pb) * 1000);
      }
    }
    const ms = performance.now() - t0;
    stats.ms = ms; stats.msAvg = stats.msAvg ? stats.msAvg * 0.98 + ms * 0.02 : ms;
    stats.wristMissMm = st.wristMissMm; stats.elbowDeg = st.elbowDeg; stats.bowDriftMm = st.bowDriftMm; stats.handDriftMm = st.handDriftMm;
    stats.clamps = st.clamps || 0; stats.clearMm = st.clearMm ?? null;      // keep-out: clamps this frame, smallest clearance before clamping
    return stats;
  }

  // the instrument's own small motion (tremor, kick, vibrato give) of this frame as a world rotation, or null when the
  // humanizer did not run this frame: the live corrector (corrector.js) holds the instrument by logic and adds only this
  const instLife = (name) => { const pl = players.find((p) => p.name === name); return pl && pl.lifeOn ? pl.life : null; };

  return { params, stats, attach, update, restore, instLife, get loop() { return loop; }, get players() { return players.map((p) => p.name); } };
}

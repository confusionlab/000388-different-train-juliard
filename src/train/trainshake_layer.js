// Train motion in the three.js scene: the coach rides on the model of trainshake.js (pure maths, shared with the bakes),
// the land outside stays on the track, the players get a passenger-response POST-PROCESSING layer on top of their
// final animation, and VR keeps the viewer comfortable. See docs/TRAIN.md, "Train motion".
//
//   const motion = createTrainMotion({ world, coach, q3d, addGrade, VIEW, getSpeed: () => params.speed })
//   per frame, after VR recentring and before world.updateMatrixWorld():   motion.update(dt, presenting)
//   q3d post-layer (registered here): motion.layer = q3d.trainshake = { name, apply(t, ctx), restore(), carBody(t) }
//   motion.applyVideo(peopleGroup)      video quartet: the planes ride with their seats, with the trunk's small lag
//   motion.button / motion.toggle()     VR floor switch "Train motion On | Off"
//
// Frames. The model gives the car body's motion q_B (6-vector: x, y, z, rotation vector about the car's centre of mass),
// relative to the track. What is drawn is relative to the VIEWER's frame q_V:
//   coach = q_B - q_V, land outside (the track) = -q_V   (linearised: every motion here is millimetres and tenths of a degree)
//   * desktop: the camera rides in the coach (q_V = q_B), plus the camera operator's own sway (a seated passenger at the
//     camera, `camShake`); `camFrame` 1 puts the camera on the track instead (q_V = 0: the coach rocks in view);
//   * VR: the viewer is a passenger, so the coach rides with the head: only a `vrComfort`-dependent share of the
//     low-frequency car-body motion and a trace of the >5 Hz knocks move relative to the head (default: none and 25 %),
//     the land outside moves by 60 % of its true relative motion; the head is NEVER moved: only the world group.
// `world` (main.js) is the coach: its pose = base (VR recentre) x coach motion; the land is drawn by the glass shader
// in the track frame (coach.trackInv), so the windows move past it correctly.
import * as THREE from 'three';
import { createTrainShake, trainshakeDefaults, TRAINSHAKE_KEYS, GEOM, SEAT } from './trainshake.js';
import { RIGS } from './corrector_rigs.js';

export function createTrainMotion({ world, coach, q3d, addGrade, VIEW, getSpeed, query = new URLSearchParams(location.search) }) {
  // ---------------------------------------------------------------- parameters: defaults, ?shake_json, ?shake_<key>, ?shake
  const init = {};
  for (const [k, v] of query) { const m = /^shake_([A-Za-z]+)$/.exec(k); if (m && (TRAINSHAKE_KEYS.includes(m[1]) || m[1] in trainshakeDefaults())) init[m[1]] = +v; }
  if (query.has('shake')) init.enabled = !/^(0|off|false)$/.test(query.get('shake'));
  const ts = createTrainShake(init);
  if (query.get('shake_json')) {
    fetch(query.get('shake_json')).then((r) => (r.ok ? r.json() : null)).then((o) => { if (o) { ts.importParams(o); ts.importParams(init); } }).catch(() => {});
  }
  const P = ts.params;
  const opSeat = ts.addSeat('operator', [VIEW.x, 0.465, VIEW.z], 'operator');
  const vFront = ts.addSeat('video_front', [0.9, 0.465, 0.66], 'passenger');
  const vBack = ts.addSeat('video_back', [0.9, 0.465, 1.06], 'passenger');
  const stats = { ms: 0, msAvg: 0, msLayer: 0, msLayerAvg: 0, v: 0, s: 0, knocksPerS: 0 };

  // ---------------------------------------------------------------- live clock: the train's own (not the music's)
  let s = 0, vS = getSpeed ? getSpeed() : 22, knockCount = 0, knockT = 0;
  const qB = new Float64Array(6), qC = new Float64Array(6), qT = new Float64Array(6), qV = new Float64Array(6), qOp = new Float64Array(6);
  const tmpP = [0, 0, 0], tmpQ = [0, 0, 0, 1];
  const basePos = new THREE.Vector3(), baseQuat = new THREE.Quaternion(), lastPos = new THREE.Vector3(NaN), lastQuat = new THREE.Quaternion(NaN, 0, 0, 0);
  const mBase = new THREE.Matrix4(), mX = new THREE.Matrix4(), mOut = new THREE.Matrix4(), ONE = new THREE.Vector3(1, 1, 1);
  const V1 = new THREE.Vector3(), Q1 = new THREE.Quaternion(), S1 = new THREE.Vector3();
  const EYE = [VIEW.x, VIEW.y, VIEW.z];
  function xform(q, out, pivot) { ts.bodyTransform(q, tmpP, tmpQ, pivot); return out.compose(V1.set(tmpP[0], tmpP[1], tmpP[2]), Q1.set(tmpQ[0], tmpQ[1], tmpQ[2], tmpQ[3]), ONE); }
  // the camera operator's head relative to the coach, as a motion about the car's pivot (rotation about the eye -> + theta x (pivot - eye))
  function operator(st, out) {
    const o = st.seats[opSeat], he = 0.72;
    const rx = o[SEAT.lean] + o[SEAT.headRoll], rz = o[SEAT.pitch] + o[SEAT.headNod];
    out[0] = -he * o[SEAT.pitch]; out[1] = o[SEAT.compress] + o[SEAT.hfY] * 0.6; out[2] = he * o[SEAT.lean];
    out[3] = rx; out[4] = 0; out[5] = rz;
    const [px, py, pz] = GEOM.pivot, dx = px - EYE[0], dy = py - EYE[1], dz = pz - EYE[2];
    out[0] += 0 * dz - rz * dy; out[1] += rz * dx - rx * dz; out[2] += rx * dy - 0 * dx;
    return out;
  }
  let presentingNow = false;
  const NOOP = () => {};
  function update(dt, presenting) {
    const t0 = performance.now();
    presentingNow = presenting;
    const target = Math.max(0, getSpeed ? +getSpeed() || 0 : 22);
    vS += (target - vS) * (1 - Math.exp(-Math.min(dt, 0.1) / 1.2));   // a train does not change speed at once
    if (Math.abs(vS - target) < 1e-3) vS = target;
    const s0 = s;
    s += vS * Math.min(dt, 0.1);
    if (s > 1e7) s -= Math.floor(s / ts.L) * ts.L;
    const st = ts.sample(s, vS);
    if (P.enabled !== false && P.joints > 0 && s > s0) knockCount += ts.events(s0, s, vS, NOOP);
    knockT += dt;
    if (knockT > 2) { stats.knocksPerS = knockCount / knockT; knockCount = 0; knockT = 0; }
    stats.v = vS; stats.s = s;
    for (let k = 0; k < 6; k++) qB[k] = st.body[k];
    if (presenting) {
      const c = Math.min(1, Math.max(0, P.vrComfort)), lf = 1 - c, hf = 0.25 + 0.75 * (1 - c), ext = 0.6 + 0.4 * (1 - c);
      for (let k = 0; k < 6; k++) { qC[k] = lf * (qB[k] - st.hf[k]) + hf * st.hf[k]; qV[k] = qB[k] - qC[k]; qT[k] = -ext * qV[k]; }
    } else {
      operator(st, qOp);
      const ride = 1 - Math.min(1, Math.max(0, P.camFrame)), cs = P.camShake;
      for (let k = 0; k < 6; k++) { qV[k] = ride * (qB[k] + cs * qOp[k]); qC[k] = qB[k] - qV[k]; qT[k] = -qV[k]; }
    }
    // the coach: world = base x X(qC); base is whatever main.js set (VR recentre), noticed by comparing with our last write
    if (!world.position.equals(lastPos) || !world.quaternion.equals(lastQuat)) { basePos.copy(world.position); baseQuat.copy(world.quaternion); }
    mBase.compose(basePos, baseQuat, ONE);
    mOut.multiplyMatrices(mBase, xform(qC, mX));
    mOut.decompose(world.position, world.quaternion, S1);
    lastPos.copy(world.position); lastQuat.copy(world.quaternion);   // (main.js updates the world matrices right after)
    // the track frame for the land outside: base x X(qT)
    if (coach?.trackInv) coach.trackInv.multiplyMatrices(mBase, xform(qT, mX)).invert();
    const ms = performance.now() - t0;
    stats.ms = ms; stats.msAvg = stats.msAvg ? stats.msAvg * 0.97 + ms * 0.03 : ms;
  }

  // ---------------------------------------------------------------- passenger response on the 3D players (post-layer)
  const R = RIGS.mixamo;
  const players = [];
  let attached = false;
  const NEED = ['hips', 'spine', 'spine1', 'chest', 'neck', 'head', 'clavL', 'armL', 'foreL', 'handL', 'clavR', 'armR', 'foreR', 'handR', 'instrument', 'bow'];
  const MOD = ['spine', 'head', 'armL', 'foreL', 'handL', 'armR', 'foreR', 'handR', 'instrument', 'bow'];
  function attach() {
    const meta = q3d.meta;
    if (!meta || !q3d.players?.length) return false;
    for (const p of q3d.players) {
      const info = meta.players[p.name];
      const kind = info.instrument === 'cello' ? 'cello' : 'chin';
      const si = ts.addSeat(p.name, [info.seat[0], meta.cushion_top ?? 0.465, info.seat[1]], kind);
      const b = {};
      p.root.traverse((o) => {
        if (!o.isBone && !/^(instrument|bow)$/.test(o.name)) return;
        const n = o.name.replace(R.strip, '').replace(/^:/, '');
        for (const [k, v] of Object.entries(R.bones)) if (v === n && !b[k]) b[k] = o;
      });
      if (NEED.some((k) => !b[k])) { console.warn('trainshake: missing bones for', p.name, NEED.filter((k) => !b[k])); continue; }
      const base = {}, wr = {};
      for (const k of MOD) { base[k] = { p: new THREE.Vector3(), q: new THREE.Quaternion() }; wr[k] = { p: new THREE.Vector3(NaN), q: new THREE.Quaternion(NaN, 0, 0, 0) }; }
      const arms = ['L', 'R'].map((sd) => ({ arm: b['arm' + sd], fore: b['fore' + sd], hand: b['hand' + sd], clav: b['clav' + sd] }));
      players.push({ name: p.name, root: p.root, kind, si, b, base, wr, arms, chain: NEED.map((k) => b[k]) });
    }
    attached = true;
    return true;
  }
  function takeBase(pl) {             // the animation's pose of the bones we change (a bone not rewritten since our write -> our base)
    for (const k of MOD) {
      const bone = pl.b[k], B = pl.base[k], Wd = pl.wr[k];
      if (bone.quaternion.equals(Wd.q) && bone.position.equals(Wd.p)) { bone.quaternion.copy(B.q); bone.position.copy(B.p); }
      else { B.q.copy(bone.quaternion); B.p.copy(bone.position); }
    }
  }
  function restore() {
    for (const pl of players) for (const k of MOD) {
      const bone = pl.b[k], Wd = pl.wr[k];
      if (bone.quaternion.equals(Wd.q) && bone.position.equals(Wd.p)) { bone.quaternion.copy(pl.base[k].q); bone.position.copy(pl.base[k].p); }
    }
  }
  function written(pl) { for (const k of MOD) { pl.wr[k].q.copy(pl.b[k].quaternion); pl.wr[k].p.copy(pl.b[k].position); } }

  // scratch (no allocation per frame)
  const qW = new THREE.Quaternion(), qWi = new THREE.Quaternion();
  const Rt = new THREE.Quaternion(), Rh = new THREE.Quaternion(), Ri = new THREE.Quaternion(), Rti = new THREE.Quaternion();
  const Ra = new THREE.Quaternion(), Rf = new THREE.Quaternion(), qa = new THREE.Quaternion(), qb = new THREE.Quaternion(), qc = new THREE.Quaternion();
  const tUp = new THREE.Vector3(), axis = new THREE.Vector3(), pS = new THREE.Vector3(), pH = new THREE.Vector3(), pH1 = new THREE.Vector3();
  const e0 = new THREE.Vector3(), c0 = new THREE.Vector3(), c1 = new THREE.Vector3(), va = new THREE.Vector3(), vb = new THREE.Vector3();
  const Sx = new THREE.Vector3(), Ex = new THREE.Vector3(), Wx = new THREE.Vector3(), S1v = new THREE.Vector3(), E1v = new THREE.Vector3(), W1v = new THREE.Vector3(), Wt = new THREE.Vector3(), Et = new THREE.Vector3();
  const nn = new THREE.Vector3(), mm = new THREE.Vector3(), M1 = new THREE.Matrix4(), M2 = new THREE.Matrix4(), M3 = new THREE.Matrix4(), SC = new THREE.Vector3();
  const qHand0 = new THREE.Quaternion(), qArm0 = new THREE.Quaternion(), qFore0 = new THREE.Quaternion(), qClav0 = new THREE.Quaternion();
  const posI = new THREE.Vector3(), quatI = new THREE.Quaternion(), posB = new THREE.Vector3(), quatB = new THREE.Quaternion();
  const UPc = new THREE.Vector3(0, 1, 0);
  const wq = (o, out) => { o.matrixWorld.decompose(SC, out, SC); return out; };   // (decompose writes position into SC first, then scale)
  const wp = (o, out) => out.setFromMatrixPosition(o.matrixWorld);
  // rotation vector given in coach axes -> world quaternion
  function rotC(rx, ry, rz, out) {
    axis.set(rx, ry, rz).applyQuaternion(qW);
    const a = axis.length();
    return a < 1e-12 ? out.identity() : out.setFromAxisAngle(axis.multiplyScalar(1 / a), a);
  }
  // D_t: rotation Rt about pS then + tUp ; D_h: rotation Rh about pH1 ; chin instrument: D_h(D_t(x)) ; cello: Ri about e0
  function dT(x, out) { return out.copy(x).sub(pS).applyQuaternion(Rt).add(pS).add(tUp); }
  function dI(pl, x, out) {
    if (pl.kind === 'cello') return out.copy(x).sub(e0).applyQuaternion(Ri).add(e0);
    dT(x, out); return out.sub(pH1).applyQuaternion(Rh).add(pH1);
  }
  function setLocalQ(bone, qParentW, qNewW) { bone.quaternion.copy(qParentW).invert().multiply(qNewW).normalize(); }
  function setWorldTR(bone, pos, quat) {          // bone whose parent is the character root: local = parent^-1 x world
    M1.compose(pos, quat, SC.setScalar(1));
    M2.copy(bone.parent.matrixWorld).invert().multiply(M1);
    M2.decompose(bone.position, bone.quaternion, SC);
    bone.scale.set(1, 1, 1);
  }
  function minRot(from, to, out) { return out.setFromUnitVectors(va.copy(from).normalize(), vb.copy(to).normalize()); }

  function applyPlayer(pl, o) {
    const b = pl.b;
    takeBase(pl);
    pl.root.updateWorldMatrix(true, false);
    for (const bone of pl.chain) bone.updateWorldMatrix(false, false);
    // original world pose of what we need
    wp(b.spine, pS); wp(b.head, pH);
    posI.setFromMatrixPosition(b.instrument.matrixWorld); wq(b.instrument, quatI);
    posB.setFromMatrixPosition(b.bow.matrixWorld); wq(b.bow, quatB);
    // the deltas, in coach axes (the players face +x: lean is about x, fore-aft about z)
    rotC(o[SEAT.lean], 0, o[SEAT.pitch], Rt);
    tUp.copy(UPc).applyQuaternion(qW).multiplyScalar(o[SEAT.compress] * 0.5);
    rotC(o[SEAT.headRoll], 0, o[SEAT.headNod], Rh);
    dT(pH, pH1);
    if (pl.kind === 'cello') {
      // endpin = the instrument bone's origin (the mesh's endpin tip); the cello turns about it to follow the sternum
      e0.copy(posI);
      wp(b.chest, c0); dT(c0, c1);
      minRot(va.copy(c0).sub(e0), vb.copy(c1).sub(e0), Ri);
    } else Ri.copy(Rh).multiply(Rt);
    // 1. trunk: spine rotated about its own joint (carries chest, neck, head, shoulders, arms), compressed a little
    wq(b.spine.parent, qa); wq(b.spine, qb);
    setLocalQ(b.spine, qa, qc.copy(Rt).multiply(qb));
    M1.copy(b.spine.parent.matrixWorld).invert();
    va.copy(pS).applyMatrix4(M1); vb.copy(pS).add(tUp).applyMatrix4(M1);
    b.spine.position.add(vb.sub(va));
    // 2. head about its joint (after the trunk): local' = qNeckW0^-1 Rt^-1 Rh Rt qHeadW0
    wq(b.neck, qa); wq(b.head, qb);
    Rti.copy(Rt).invert();
    b.head.quaternion.copy(qa).invert().multiply(Rti).multiply(Rh).multiply(Rt).multiply(qb).normalize();
    // 3. instrument and bow ride together (the bow stays on its string): world' = D_i(world)
    dI(pl, posI, Sx); setWorldTR(b.instrument, Sx, qa.copy(Ri).multiply(quatI));
    dI(pl, posB, Sx); setWorldTR(b.bow, Sx, qa.copy(Ri).multiply(quatB));
    // 4. both arms re-closed onto the instrument / bow: shoulders carried by the trunk, hands by D_i; two-bone IK
    for (let ai = 0; ai < 2; ai++) {
      const { arm, fore, hand, clav } = pl.arms[ai];
      wp(arm, Sx); wp(fore, Ex); wp(hand, Wx);
      wq(clav, qClav0); wq(arm, qArm0); wq(fore, qFore0); wq(hand, qHand0);
      const la = Sx.distanceTo(Ex), lf = Ex.distanceTo(Wx);
      dT(Sx, S1v); dT(Ex, E1v); dI(pl, Wx, Wt);
      let d = Wt.distanceTo(S1v);
      d = Math.min(Math.max(d, Math.abs(la - lf) + 1e-4), la + lf - 1e-4);
      nn.copy(Wt).sub(S1v).normalize();
      mm.copy(E1v).sub(S1v); mm.addScaledVector(nn, -mm.dot(nn));
      if (mm.lengthSq() < 1e-12) continue;
      mm.normalize();
      const x = (la * la - lf * lf + d * d) / (2 * d), y = Math.sqrt(Math.max(0, la * la - x * x));
      Et.copy(S1v).addScaledVector(nn, x).addScaledVector(mm, y);
      minRot(va.copy(E1v).sub(S1v), vb.copy(Et).sub(S1v), Ra);
      // arm world' = Ra Rt qArm0 ; parent (clavicle) world' = Rt qClav0
      qa.copy(Ra).multiply(Rt).multiply(qArm0);
      setLocalQ(arm, qc.copy(Rt).multiply(qClav0), qa);
      // forearm: its direction after the arm turn, onto the target wrist
      M3.makeRotationFromQuaternion(qb.copy(Ra).multiply(Rt));
      va.copy(Wx).sub(Ex).applyMatrix4(M3);
      minRot(va, vb.copy(Wt).sub(Et), Rf);
      qb.copy(Rf).multiply(Ra).multiply(Rt).multiply(qFore0);
      setLocalQ(fore, qa, qb);
      // hand: exactly D_i's rotation of its original world rotation
      setLocalQ(hand, qb, qc.copy(Ri).multiply(qHand0));
    }
    written(pl);
  }
  const layer = {
    name: 'trainshake',
    // t: segment seconds. Live (ctx.live): the motion of this frame (train clock, main.js). Bake: a pure function of t.
    apply(t, ctx) {
      const t0 = performance.now();
      if (!attached && !attach()) return;
      let st = ts.state;
      if (!ctx || !ctx.live) st = ts.sampleTime(t, P.bakeSpeed);
      if (P.enabled === false || !(P.amount > 0) || !(P.passenger > 0)) { restore(); return; }
      world.updateWorldMatrix(true, false);
      world.matrixWorld.decompose(SC, qW, SC);
      qWi.copy(qW).invert();
      for (const pl of players) applyPlayer(pl, st.seats[pl.si]);
      const ms = performance.now() - t0;
      stats.msLayer = ms; stats.msLayerAvg = stats.msLayerAvg ? stats.msLayerAvg * 0.97 + ms * 0.03 : ms;
    },
    restore,
    // the car body for a bake: coach-frame transform of the coach origin at segment time t
    carBody(t) {
      const st = ts.sampleTime(t, P.bakeSpeed);
      ts.bodyTransform(st.body, tmpP, tmpQ);
      return { p: [tmpP[0], tmpP[1], tmpP[2]], q: [tmpQ[0], tmpQ[1], tmpQ[2], tmpQ[3]] };
    },
    setBake(o) { ts.importParams(o); },
  };

  // ---------------------------------------------------------------- video quartet: the planes ride with their seats
  function applyVideo(group) {
    if (!group || !group.visible) return;
    const on = P.enabled !== false && P.amount > 0 && P.passenger > 0;
    const st = ts.state;
    for (const m of group.children) {
      const base = (m.userData.tsBase ||= m.position.clone());
      if (!on) { m.position.copy(base); continue; }
      const o = st.seats[m.renderOrder === 5 ? vBack : vFront];
      // a picture of the whole player: about half the trunk's sway at mid height, its vertical compression
      const h = 0.3;
      m.position.set(base.x - h * o[SEAT.pitch], base.y + o[SEAT.compress], base.z + h * o[SEAT.lean]);
    }
  }

  // ---------------------------------------------------------------- VR floor switch "Train motion On | Off"
  const cv = document.createElement('canvas');
  cv.width = 512; cv.height = 160;
  const tex = new THREE.CanvasTexture(cv);
  tex.colorSpace = THREE.SRGBColorSpace;
  const button = new THREE.Mesh(new THREE.PlaneGeometry(0.32, 0.1), addGrade(new THREE.MeshBasicMaterial({ map: tex })));
  button.name = 'train motion switch';
  button.position.set(2.03, 0.16, 0.34);
  button.rotation.set(-Math.PI * 0.32, Math.PI, 0, 'YXZ');
  button.visible = false;
  world.add(button);
  function drawButton() {
    const g = cv.getContext('2d'), on = P.enabled !== false;
    g.fillStyle = '#14130f'; g.fillRect(0, 0, 512, 160);
    g.strokeStyle = '#6f6a58'; g.lineWidth = 6; g.strokeRect(3, 3, 506, 154);
    g.font = '600 30px system-ui, sans-serif'; g.textBaseline = 'middle'; g.textAlign = 'center';
    g.fillStyle = '#a9a48f'; g.fillText('Train motion', 256, 34);
    g.font = '600 40px system-ui, sans-serif';
    for (const [label, x, sel] of [['On', 140, on], ['Off', 372, !on]]) {
      if (sel) { g.fillStyle = '#d8c79a'; g.fillRect(x - 100, 60, 200, 84); }
      g.fillStyle = sel ? '#14130f' : '#a9a48f';
      g.fillText(label, x, 103);
    }
    tex.needsUpdate = true;
  }
  drawButton();
  const listeners = [];
  function setEnabled(on) {
    P.enabled = !!on;
    ts.touch();
    if (!P.enabled) restore();
    drawButton();
    for (const f of listeners) f(P.enabled);
  }

  return {
    ts, params: P, stats, layer, players, update, applyVideo, button,
    get enabled() { return P.enabled !== false; },
    setEnabled, toggle() { setEnabled(!(P.enabled !== false)); }, onChange(f) { listeners.push(f); },
    set(key, v) { ts.set(key, v); if (key === 'enabled') drawButton(); },
    exportParams: () => ts.exportParams(),
    importParams: (o) => { ts.importParams(o); drawButton(); },
    reset: () => { ts.reset(); drawButton(); },
    get qC() { return qC; }, get qT() { return qT; }, get qB() { return qB; },
    get presenting() { return presentingNow; },
  };
}

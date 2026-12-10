// Instrument holds from the body and the instrument, as players hold them, solved against the REAL surfaces (the character's
// skin from tools/musician/bl_skin_extract.py and the built instrument mesh from tools/musician/bl_instrument_points.py).
//
// Cello (round 2). What a teacher checks (Mantel, Cello Technique ch. 1; Potter, The Art of Cello Playing, "Posture"; Bunting):
//  * the endpin on the floor in front of the chair, roughly in line with the player's centre, the lower bout between the knees;
//  * the back's upper rim against the sternum (through the clothes), the cello leaning back towards the player;
//  * the neck passing by the LEFT side of the head, the C-string peg near / just behind the left ear (never in front of the
//    face), the head free to stay upright;
//  * the instrument turned a little about its long axis so the top faces slightly to the player's right: the C string comes
//    within easy reach of the bow arm while the A-string side stays open (the bow on the A string clears the left knee and
//    the lower bout);
//  * the knees lightly holding the lower bout's sides (legs adapt, see Performer.legsToCello).
// Unknowns: endpin length, floor point (x, y), lean (string line from vertical), side (neck towards the player's left), turn.
// Residuals: the back's upper rim touching the sternum target (the contact may slide across the rim), head clearance >= 15 mm
// to the neck / pegbox / pegs / scroll (soft barrier on the real head skin), the C peg's end near the left ear, priors.
import { v3, m3, DEG, clamp, quat } from './math.js';
const quatOf = (R) => quat.fromM3(R), quatTo = (q) => quat.toM3(q);
import { solveLin } from './chain.js';
import { carry } from './body.js';
import { clearance } from './collide.js';

export const CELLO_STYLE = {
  lean: 28,            // deg, prior: the string line from vertical (straight endpin, seated)
  leanSd: 6,
  floorY: -0.44,       // m (rig y, - = forward), prior for the endpin's floor point
  floorSd: 0.06,
  side: 10, sideSd: 10,  // deg: the neck towards the player's left
  turn: -7, turnSd: 4,   // deg about the instrument's axis; - turns the top towards the player's right
  endpin: 0.20, endpinSd: 0.12,
  chestGap: 0.018,     // m: clothes and soft tissue between the sternum skin and the back
  backContactY: null,  // IF y of the back's rim at the chest (null: the spec's chest_contact)
  headClear: 0.015,    // m: minimum head skin to instrument clearance
  earGap: 0.03,        // m: C peg end to the left ear
};

// the instrument's upper part (neck, pegbox, pegs, scroll) and the C peg's outer end from the surface points
export function celloLandmarks(cloud, spec) {
  const heel = spec.neck.heel_y;
  const upper = cloud.filter((p) => p[1] > heel - 0.02);
  const pegC = spec.strings[0].peg;
  let cpeg = null;
  cloud.P.forEach((p) => {
    if (Math.abs(p[1] - pegC[1]) < 0.02 && Math.abs(p[2] - pegC[2]) < 0.02 && (!cpeg || p[0] * (spec.treble_side === '-x' ? -1 : 1) < cpeg[0] * (spec.treble_side === '-x' ? -1 : 1))) cpeg = p;
  });
  return { upper, cpeg };
}

// IF -> world transform of the cello, given a posed body. ctx: { skin, cloud } (collision proxies; optional)
export function celloHold(rig, pose, inst, style = CELLO_STYLE, ctx = {}) {
  const L = rig.body.landmarks;
  const sternum = carry(rig, pose, 'spine_05', L.sternum);
  const chestFwd = v3.norm(m3.mulv(pose.R.get('spine_05'), m3.tmulv(rig.bone('spine_05').R, [0, -1, 0])));
  const target = v3.madd(sternum, chestFwd, style.chestGap);
  const kneeL = carry(rig, pose, 'calf_l', L.knee_inner_l), kneeR = carry(rig, pose, 'calf_r', L.knee_inner_r);
  const footL = pose.p.get('foot_l'), footR = pose.p.get('foot_r');
  const spec = inst.spec;
  const button = spec.body.end_button, pin0 = spec.body.endpin;
  const pinDir = v3.norm(v3.sub(pin0, button));
  const cc = spec.body.chest_contact;
  const yB = style.backContactY ?? cc[1];
  // the back's rim across the instrument at yB (the contact slides along it): a line in IF
  const rimP = [0, yB, cc[2] + 0.004], rimD = [1, 0, 0];
  // head skin and the instrument's upper part
  const lm = ctx.cloud ? celloLandmarks(ctx.cloud, spec) : null;
  const headBones = ['head', 'neck_02', 'neck_01'];
  const headPts = ctx.skin ? ctx.skin.world(pose, headBones).filter((q) => q.bone === 'head' || q.p[2] > pose.p.get('neck_02')[2]) : [];
  // the left ear: the head skin point farthest to the character's left (+x rig) in the upper half of the head
  const hp = pose.p.get('head');
  let ear = null;
  for (const q of headPts) if (q.bone === 'head' && q.p[2] > hp[2] + 0.01 && (!ear || q.p[0] > ear[0])) ear = q.p;
  const head = carry(rig, pose, 'head', v3.add(rig.bone('head').p, [0, -0.025, 0.075]));
  const rot = (side, leanDeg, turn) => {
    const lean = leanDeg * DEG, sd = side * DEG;
    const yW = v3.norm([Math.sin(sd), Math.sin(lean), Math.cos(lean)]);
    const z0 = v3.norm(v3.perp([0, -1, 0], yW));
    const R0 = m3.frameYZ(yW, z0);
    return m3.mul(m3.axisAngle(yW, turn * DEG), R0);
  };
  // x = [endpin length, floor x, floor y, lean, side, turn]
  const place = (x) => {
    const R = rot(x[4], x[3], x[5]);
    const tipIF = v3.madd(button, pinDir, x[0]);
    const p = v3.sub([x[1], x[2], 0], m3.mulv(R, tipIF));
    return { R, p };
  };
  const feetX = (footL[0] + footR[0]) / 2;
  const resid = (x, full = true) => {
    const T = place(x);
    const tq = m3.tmulv(T.R, v3.sub(target, T.p));
    // distance of the chest target from the rim line (perpendicular part), in cm
    const rel = v3.sub(tq, rimP);
    const perp = v3.sub(rel, v3.scale(rimD, v3.dot(rel, rimD)));
    const r = [perp[1] * 100, perp[2] * 100];
    // the contact across the rim: within the bass half of the back (the chest is right of the neck), soft
    const cx = rel[0];
    r.push(cx > 0.0 ? cx / 0.01 : cx < -0.12 ? (cx + 0.12) / 0.01 : 0);
    if (full && headPts.length && lm) {
      const cl = clearance(headPts, lm.upper, T, 0.04, 0.003);
      r.push(cl.soft < style.headClear ? (style.headClear - cl.soft) / 0.002 : 0);
      if (ear && lm.cpeg) {
        const cw = v3.add(m3.mulv(T.R, lm.cpeg), T.p);
        r.push((v3.dist(cw, ear) - style.earGap) / 0.02);
      }
    } else {
      // no skin: the head centre to the bass side of the neck
      const hIF = m3.tmulv(T.R, v3.sub(head, T.p));
      r.push((hIF[0] + 0.13) * 50);
    }
    r.push((x[0] - style.endpin) / style.endpinSd, (x[1] - feetX) / 0.04, (x[2] - style.floorY) / style.floorSd, (x[3] - style.lean) / style.leanSd, (x[4] - style.side) / style.sideSd, (x[5] - style.turn) / style.turnSd);
    return r;
  };
  let x = [style.endpin, feetX, style.floorY, style.lean, style.side, style.turn];
  const steps = [1e-4, 1e-4, 1e-4, 0.02, 0.02, 0.02];
  let r = resid(x), e = r.reduce((a, b) => a + b * b, 0);
  for (let it = 0; it < 60; it++) {
    const J = steps.map((h, j) => { const x2 = x.slice(); x2[j] += h; return resid(x2).map((v, i) => (v - r[i]) / h); });
    const A = J.map((a) => J.map((b) => a.reduce((s, v, i) => s + v * b[i], 0)));
    for (let k = 0; k < 6; k++) A[k][k] += 1e-6 + A[k][k] * 1e-3;
    const g = J.map((a) => -a.reduce((s, v, i) => s + v * r[i], 0));
    const dx = solveLin(A, g);
    if (!dx) break;
    let ok = false, step = 1;
    for (let ls = 0; ls < 8; ls++) {
      const x2 = x.map((v, i) => v + dx[i] * step);
      const r2 = resid(x2), e2 = r2.reduce((a, b) => a + b * b, 0);
      if (e2 < e) { x = x2; r = r2; e = e2; ok = true; break; }
      step *= 0.5;
    }
    if (!ok || Math.hypot(...dx) * step < 1e-8) break;
  }
  const T = place(x);
  const toIF = (w) => m3.tmulv(T.R, v3.sub(w, T.p));
  const kneeGap = [kneeL, kneeR].map((k) => { const q = toIF(k); const hw = inst.halfBodyWidth(q[1]); return +(Math.abs(q[0]) - hw).toFixed(4); });
  const out = { T, endpinLength: x[0], endpinTipIF: v3.madd(button, pinDir, x[0]), endpinButtonIF: button, floor: [x[1], x[2]], lean: x[3], side: x[4], turn: x[5], kneeGap,
    headIF: toIF(head), residual: r.map((v) => +v.toFixed(3)), energy: e };
  if (headPts.length && lm) {
    const cl = clearance(headPts, lm.upper, T, 0.08, 0.003);
    out.headClear_mm = +(cl.min * 1000).toFixed(1);
    out.headClearBone = cl.worst?.bone;
    if (ear && lm.cpeg) out.earDist_mm = +(v3.dist(v3.add(m3.mulv(T.R, lm.cpeg), T.p), ear) * 1000).toFixed(1);
  }
  out.landmarks = lm; out.headPtsBones = headBones;
  return out;
}

// ------------------------------------------------------------------------------------------------------------ violin / viola
// Violin and viola (Galamian, Principles of Violin Playing and Teaching, "The holding of the violin"; Flesch, The Art of Violin
// Playing I; Fischer, Basics): the back near the end button rests on the left collarbone (through the shirt), the jaw (not the
// chin's point) on the chinrest, the head turned only a little; the scroll points ~40 deg left of straight ahead, about level
// with the chin or a little higher; the instrument rolled ~30 deg so the top faces up and towards the bow (E side lower). The
// six contact equations (collarbone, jaw) and these three style priors fix the 6-DOF placement.
export const VIOLIN_STYLE = {
  az: 40, azSd: 10,          // deg: the neck's direction left of straight ahead (horizontal plane)
  el: 5, elSd: 5,            // deg: scroll above the horizontal (about level with the chin; higher lifts the left arm)
  roll: 30, rollSd: 8,       // deg: the E side lower (top towards the bow arm)
  collarGap: 0.035, collarGapSd: 0.015,  // m: shirt + shoulder rest between the collarbone and the back (solved per player: longer necks, taller rests)
  jawGap: 0.003,             // m: skin to the chin cup
};

// skin landmarks of a posed body for the violin: the left jaw's underside and the top of the left collarbone
export function violinLandmarks(rig, skin, pose) {
  const hb = rig.bone('head'), Hp = pose.p.get('head'), HR = pose.R.get('head');
  // in the head's rest frame relative to the head joint (rest rig axes: +x left, -y forward, +z up)
  const loc = skin.local('head');
  let jaw = [];
  loc.pts.forEach((q, i) => {
    const r = m3.mulv(hb.R, q);                         // rest offset from the joint, rig axes
    if (r[0] > 0.03 && r[0] < 0.055 && r[1] > -0.07 && r[1] < -0.03) jaw.push({ r, i });
  });
  jaw.sort((a, b) => a.r[2] - b.r[2]);
  jaw = jaw.slice(0, 4);
  const jr = jaw.reduce((s, j) => v3.add(s, j.r), [0, 0, 0]).map((v) => v / Math.max(1, jaw.length));
  const jawW = v3.add(Hp, m3.mulv(HR, m3.tmulv(hb.R, jr)));
  const jawN = v3.norm(m3.mulv(HR, m3.tmulv(hb.R, [0, 0, -1])));     // the jaw's underside faces down (head frame)
  // collarbone top: clavicle_l skin, 5-10 cm left of the midline (sternum), the highest point
  const st = carry(rig, pose, 'spine_05', rig.body.landmarks.sternum);
  const cl = skin.world(pose, [...skin.of(['clavicle_l', 'spine_05']), 'clavicle_pec_l']);
  let best = null;
  const side = v3.norm(m3.mulv(pose.R.get('spine_05'), m3.tmulv(rig.bone('spine_05').R, [1, 0, 0])));
  const front = v3.norm(m3.mulv(pose.R.get('spine_05'), m3.tmulv(rig.bone('spine_05').R, [0, -1, 0])));
  const neckBase = pose.p.get('neck_01');
  for (const q of cl) {
    const dx = v3.dot(v3.sub(q.p, st), side), df = v3.dot(v3.sub(q.p, neckBase), front);
    if (dx > 0.03 && dx < 0.07 && df > 0.0 && q.p[2] < neckBase[2] + 0.01 && (!best || q.p[2] > best.p[2])) best = q;
  }
  const collar = best ? best.p : carry(rig, pose, 'clavicle_l', rig.body.landmarks.clavicle_top_l);
  return { jaw: jawW, jawN, collar, collarN: best ? best.n : [0, 0, 1] };
}

// head on the chinrest: a rotation of the head about the neck base (split over neck_01 / neck_02 / head per frame): turn to
// the left, nod down, tilt to the left; returned as a world rotation in the body frame
export function headTurn(fH, left, h) {
  const up = [0, 0, 1];
  return m3.mul(m3.axisAngle(up, h[0] * DEG), m3.mul(m3.axisAngle(fH, -h[2] * DEG), m3.axisAngle(left, h[1] * DEG)));
}

export function violinHold(rig, pose, inst, style = VIOLIN_STYLE, ctx = {}) {
  const spec = inst.spec;
  const lm0 = violinLandmarks(rig, ctx.skin, pose);
  const cc = spec.body.collarbone_contact, ch = spec.body.chinrest;
  const fwd = v3.norm(m3.mulv(pose.R.get('pelvis'), m3.tmulv(rig.bone('pelvis').R, [0, -1, 0])));
  const fH = v3.norm([fwd[0], fwd[1], 0]), left = v3.cross([0, 0, 1], fH);
  const piv = pose.p.get('neck_01');
  const headPts0 = ctx.skin ? ctx.skin.world(pose, ctx.skin.of(['head', 'neck_02'])).filter((_, i) => i % 3 === 0) : [];
  const torso = ctx.skin ? ctx.skin.world(pose, [...ctx.skin.of(['spine_05', 'clavicle_l']), 'clavicle_pec_l']).filter((_, i) => i % 2 === 0) : [];
  const cloud = ctx.cloud;
  const torsoFree = torso.filter((q) => v3.dist(q.p, lm0.collar) > 0.04);     // around the contact the shoulder rest takes it
  const rotOf = (x) => m3.mul(m3.axisAngle([1, 0, 0], x[3]), m3.mul(m3.axisAngle([0, 1, 0], x[4]), m3.axisAngle([0, 0, 1], x[5])));
  const az = style.az * DEG, el = style.el * DEG, rl = style.roll * DEG;
  const yW = v3.norm(v3.add(v3.add(v3.scale(fH, Math.cos(az) * Math.cos(el)), v3.scale(left, Math.sin(az) * Math.cos(el))), [0, 0, Math.sin(el)]));
  const xFlat = v3.norm(v3.cross(yW, [0, 0, 1]));
  const xW = v3.norm(v3.add(v3.scale(xFlat, Math.cos(rl)), [0, 0, -Math.sin(rl)]));
  const Rinit = m3.frameXZ(xW, v3.cross(xW, yW));
  // x = [p (3), rotation (3), collarbone gap, head turn, nod, tilt (deg)]
  const place = (x) => ({ R: m3.mul(rotOf(x), Rinit), p: x.slice(0, 3) });
  const HP = { turn: 25, turnSd: 15, nod: 15, nodSd: 10, tilt: 8, tiltSd: 8 };
  const rotHead = (x, p) => v3.add(piv, m3.mulv(headTurn(fH, left, x.slice(7, 10)), v3.sub(p, piv)));
  const resid = (x, full = true) => {
    const T = place(x);
    const Rh = headTurn(fH, left, x.slice(7, 10));
    const jaw = rotHead(x, lm0.jaw), jawN = m3.mulv(Rh, lm0.jawN);
    const c = v3.add(m3.mulv(T.R, cc), T.p), j = v3.add(m3.mulv(T.R, ch), T.p);
    const nBack = m3.mulv(T.R, [0, 0, -1]);
    const r = [...v3.sub(v3.madd(c, nBack, x[6]), lm0.collar).map((v) => v * 300), ...v3.sub(j, v3.madd(jaw, jawN, style.jawGap)).map((v) => v * 300)];     // contacts stiff (3.3 mm)
    r.push((x[6] - style.collarGap) / style.collarGapSd, x[6] < 0.004 ? (0.004 - x[6]) / 0.001 : 0);
    const y = m3.mulv(T.R, [0, 1, 0]), xx = m3.mulv(T.R, [1, 0, 0]);
    const yaz = Math.atan2(v3.dot(y, left), v3.dot(y, fH)), yel = Math.asin(clamp(y[2], -1, 1)), xrl = Math.asin(clamp(-xx[2], -1, 1));
    r.push((yaz / DEG - style.az) / style.azSd, (yel / DEG - style.el) / style.elSd, (xrl / DEG - style.roll) / style.rollSd);
    r.push((x[7] - HP.turn) / HP.turnSd, (x[8] - HP.nod) / HP.nodSd, (x[9] - HP.tilt) / HP.tiltSd);
    if (full && cloud && !process.env.NOBAR) {
      // head (except around the jaw's contact) and chest stay clear of the instrument
      const hp = headPts0.filter((q) => v3.dist(q.p, lm0.jaw) > 0.04).map((q) => ({ p: rotHead(x, q.p) }));
      const ch1 = clearance(hp, cloud, T, 0.03, 0.002), ch2 = clearance(torsoFree, cloud, T, 0.03, 0.002);
      r.push(ch1.soft < 0 ? -ch1.soft / 0.002 : 0, ch2.soft < 0 ? -ch2.soft / 0.002 : 0);
    }
    return r;
  };
  let x = [...v3.sub(lm0.collar, m3.mulv(Rinit, cc)), 0, 0, 0, style.collarGap, HP.turn, HP.nod, HP.tilt];
  const steps = [1e-4, 1e-4, 1e-4, 1e-3, 1e-3, 1e-3, 1e-4, 0.05, 0.05, 0.05];
  const n = x.length;
  let r = resid(x), e = r.reduce((a, b) => a + b * b, 0);
  for (let it = 0; it < 80; it++) {
    const J = steps.map((h, k) => { const x2 = x.slice(); x2[k] += h; return resid(x2).map((v, i) => (v - r[i]) / h); });
    const A = J.map((a) => J.map((b) => a.reduce((s2, v, i) => s2 + v * b[i], 0)));
    for (let k = 0; k < n; k++) A[k][k] += 1e-6 + A[k][k] * 1e-3;
    const g = J.map((a) => -a.reduce((s2, v, i) => s2 + v * r[i], 0));
    const dx = solveLin(A, g);
    if (!dx) break;
    let ok = false, step = 1;
    for (let ls = 0; ls < 8; ls++) { const x2 = x.map((v, i) => v + dx[i] * step); const r2 = resid(x2), e2 = r2.reduce((a, b) => a + b * b, 0); if (e2 < e) { x = x2; r = r2; e = e2; ok = true; break; } step *= 0.5; }
    if (!ok) break;
  }
  const T = place(x);
  const y = m3.mulv(T.R, [0, 1, 0]), xx = m3.mulv(T.R, [1, 0, 0]);
  return { T, landmarks: lm0, collarGap: x[6], head: { turn: x[7], nod: x[8], tilt: x[9], R: headTurn(fH, left, x.slice(7, 10)), fH, left }, residual: r.map((v) => +v.toFixed(3)),
    az: Math.atan2(v3.dot(y, left), v3.dot(y, fH)) / DEG, el: Math.asin(y[2]) / DEG, roll: Math.asin(-xx[2]) / DEG,
    collar_mm: +(v3.len(r.slice(0, 3)) / 0.3).toFixed(1), jaw_mm: +(v3.len(r.slice(3, 6)) / 0.3).toFixed(1) };
}

// rest position (violin / viola) on the lap: standing on the left thigh near the knee, scroll up, the top towards the player's
// right (the left hand holds the neck), tilted back towards the player a little
export function violinRest(rig, pose, inst) {
  const H = pose.p.get('thigh_l'), K = pose.p.get('calf_l');
  const fwd = v3.norm(m3.mulv(pose.R.get('pelvis'), m3.tmulv(rig.bone('pelvis').R, [0, -1, 0])));
  const fH = v3.norm([fwd[0], fwd[1], 0]), left = v3.cross([0, 0, 1], fH);
  const seat = v3.add(v3.lerp(H, K, 0.72), [0, 0, 0.075]);          // on top of the thigh (its radius) near the knee
  const yW = v3.norm(v3.add(v3.add([0, 0, 1], v3.scale(fH, 0.30)), v3.scale(left, 0.15)));   // scroll up, a little forward and out
  const zW = v3.norm(v3.perp(v3.scale(left, -1), yW));                // top towards the player's right
  const R = m3.frameYZ(yW, zW);
  const eb = inst.spec.body.end_button;
  return { R, p: v3.sub(seat, m3.mulv(R, eb)) };
}

// rest <-> play: rotation slerp; position along an arc that first lifts away from the body (forward / out), never through it
export function blendHold(Trest, Tplay, s, fwd) {
  const k = smoothT(s);
  const R = slerpRot(Trest.R, Tplay.R, k);
  const lift = v3.add(v3.scale(fwd, 0.10), [0, 0, 0.06]);
  const a = Trest.p, d = Tplay.p, b = v3.add(v3.lerp(a, d, 0.33), lift), c = v3.add(v3.lerp(a, d, 0.66), v3.scale(lift, 0.8));
  const u = k, mu = 1 - u;
  const p = [0, 1, 2].map((i) => mu * mu * mu * a[i] + 3 * mu * mu * u * b[i] + 3 * mu * u * u * c[i] + u * u * u * d[i]);
  return { R, p };
}
const smoothT = (x) => { x = clamp(x, 0, 1); return x * x * x * (x * (x * 6 - 15) + 10); };
const slerpRot = (A, B, t) => { const q = quatOf(A), w = quatOf(B); let d = q.reduce((s, v, i) => s + v * w[i], 0); const w2 = d < 0 ? w.map((v) => -v) : w; d = Math.abs(d);
  if (d > 0.9995) { const r = q.map((v, i) => v + (w2[i] - v) * t); const l = Math.hypot(...r); return quatTo(r.map((v) => v / l)); }
  const th = Math.acos(d), s = Math.sin(th); return quatTo(q.map((v, i) => (v * Math.sin((1 - t) * th) + w2[i] * Math.sin(t * th)) / s)); };

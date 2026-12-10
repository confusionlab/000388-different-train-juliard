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
  az: 40, azSd: 4,           // deg: the neck's direction left of straight ahead (horizontal plane)
  el: 5, elSd: 3,            // deg: scroll above the horizontal (about level with the chin; higher lifts the left arm)
  // deg: the E side lower (top towards the bow arm). Round 4: measured ~20 deg (the instrument's lateral axis against the
  // player's horizontal plane, Frontiers in Psychology 2022, doi 10.3389/fpsyg.2022.1017039); round 3's 35 put the bow on the
  // E string 61 deg tip-up and the G-string elbow above the shoulder
  roll: +(process.env.VROLL || 20), rollSd: 4,
  rollMin: 14, rollMax: 30,
  // m: shoulder rest / pad (+ shirt) between the shoulder / collarbone skin and the back. Teachers' 2-4 cm presumes a jaw
  // 8-10 cm above the collarbone; the MetaHumans here have 4-6 cm (measured on the skin), so the rest is solved per body
  // from a 2 cm prior down to a thin pad.
  // (negative = the trapezius / collarbone tissue and the clothes compressed under the instrument)
  // round 4: a player without a shoulder rest (the back on the collarbone over a thin cloth): tissue give at most 4 mm
  // (round 3 ended at -8.5 mm, a visible dent), the chin may lift a little (nodMin -4). A pad >= 3 mm or a shoulder lift
  // (shoulderLift: the left clavicle raised about its root) were tried: the support contact on these bodies is carried by
  // spine_04, so the lift stays ~0, and a pad pushes the jaw 11-13 mm off the chin cup (the jaw sits only 4-6 cm above the
  // collarbone ridge on these MetaHumans; teachers' numbers presume 8-10 cm)
  collarGap: 0.012, collarGapSd: 0.008, collarGapMin: -0.004, collarGapMax: 0.045,
  shoulderLift: 0, shoulderLiftSd: 3, shoulderLiftMax: 8,     // deg: the left clavicle raised about its root
  sink: 0.004,               // m: soft tissue (trapezius, collarbone pad, clothes) may give this much under the instrument
  buttonLat: 0.025, buttonLatSd: 0.02,   // m: the end button left of the throat's midline
  jawGap: -0.004,            // m: jaw skin to the chin cup's centre (- = the jaw sits into the cup and its soft tissue gives)
};

// per-body adjustments (round 5). violin_right: the jaw contact pulled the roll to 27 deg (others 20 / 15.5); on the E string
// the bow then stood 54 deg tip-up and at the tip the bow hand dropped to hip height (hands lab m6). A firm roll prior keeps
// 20 deg; the jaw sits a little deeper in the cup's soft tissue (jaw error 8.8 mm against the target, 8.0 before; the body has
// 4-6 cm between jawbone and collarbone, see open problems)
export const VIOLIN_STYLE_BY_BODY = { violin_right: { rollSd: 1.5, jawGap: -0.007 } };

// skin landmarks of a posed body for the violin: the left jaw's underside and the top of the left collarbone
export function violinLandmarks(rig, skin, pose) {
  const hb = rig.bone('head'), Hp = pose.p.get('head'), HR = pose.R.get('head');
  // in the head's rest frame relative to the head joint (rest rig axes: +x left, -y forward, +z up)
  // The JAWBONE (not the chin) goes on the chinrest: the left mandible's lower edge 4-5 cm from the chin's centre, towards the
  // angle of the jaw. Round 2 took the lowest points 3-5.5 cm left of the head joint, which on these heads is still the chin
  // (~2 cm lower than the jawbone), and so needed a taller instrument stack.
  const loc = skin.local('head');
  const under = [];
  loc.pts.forEach((q, i) => {
    const r = m3.mulv(hb.R, q), n = m3.mulv(hb.R, loc.nrm[i]);     // rest offset from the joint / normal, rig axes
    if (r[1] < -0.02 && n[2] < -0.3) under.push({ r, i });         // in front of the joint, facing down
  });
  const chin = under.filter((u) => Math.abs(u.r[0]) < 0.03).sort((a, b) => a.r[2] - b.r[2]).slice(0, 6);
  const chinX = chin.length ? chin.reduce((s, u) => s + u.r[0], 0) / chin.length : 0;
  let jaw = under.filter((u) => u.r[0] > chinX + 0.040 && u.r[0] < chinX + 0.050);
  if (jaw.length < 3) jaw = under.filter((u) => u.r[0] > 0.03 && u.r[0] < 0.055);
  jaw.sort((a, b) => a.r[2] - b.r[2]);
  jaw = jaw.slice(0, 4);
  const jr = jaw.reduce((s, j) => v3.add(s, j.r), [0, 0, 0]).map((v) => v / Math.max(1, jaw.length));
  const jawW = v3.add(Hp, m3.mulv(HR, m3.tmulv(hb.R, jr)));
  const jawN = v3.norm(m3.mulv(HR, m3.tmulv(hb.R, [0, 0, -1])));     // the jaw's underside faces down (head frame)
  // collarbone top: the front ridge of the left collarbone 4-8 cm left of the midline (sternum), in front of the trapezius:
  // the highest skin point of the torso there (the skin's collar comes from the head mesh, see bl_skin_extract.py; round 2
  // only searched clavicle_l / spine_05 points and, without the head mesh's collar, found the chest 8-10 cm lower)
  const st = carry(rig, pose, 'spine_05', rig.body.landmarks.sternum);
  const cl = skin.world(pose, skin.of(['clavicle_l', 'spine_05', 'spine_04', 'spine_03']));
  let best = null;
  const side = v3.norm(m3.mulv(pose.R.get('spine_05'), m3.tmulv(rig.bone('spine_05').R, [1, 0, 0])));
  const front = v3.norm(m3.mulv(pose.R.get('spine_05'), m3.tmulv(rig.bone('spine_05').R, [0, -1, 0])));
  const neckBase = pose.p.get('neck_01');
  const frontOf = v3.dot(v3.sub(st, neckBase), front);       // the sternum skin's distance in front of the neck base
  for (const q of cl) {
    const dx = v3.dot(v3.sub(q.p, st), side), df = v3.dot(v3.sub(q.p, neckBase), front);
    if (dx > 0.04 && dx < 0.08 && df > frontOf - 0.04 && q.n[2] > 0.3 && q.p[2] < neckBase[2] + 0.01 && (!best || q.p[2] > best.p[2])) best = q;
  }
  const collar = best ? best.p : carry(rig, pose, 'clavicle_l', rig.body.landmarks.clavicle_top_l);
  // the collarbone ridge as a polyline (1 cm bins 2-9 cm left of the sternum): the violin's back may rest anywhere along it
  const ridge = [];
  for (let a = 0.02; a < 0.0899; a += 0.01) {
    let bq = null;
    for (const q of cl) {
      const dx = v3.dot(v3.sub(q.p, st), side), df = v3.dot(v3.sub(q.p, neckBase), front);
      if (dx > a && dx < a + 0.01 && df > frontOf - 0.04 && q.n[2] > 0.3 && q.p[2] < neckBase[2] + 0.01 && (!bq || q.p[2] > bq.p[2])) bq = q;
    }
    if (bq) ridge.push({ p: bq.p, dx: a + 0.005 });
  }
  return { jaw: jawW, jawN, collar, collarN: best ? best.n : [0, 0, 1], ridge };
}

// head on the chinrest: a rotation of the head about the neck base (split over neck_01 / neck_02 / head per frame): turn to
// the left, nod down, tilt to the left; returned as a world rotation in the body frame
export function headTurn(fH, left, h) {
  const up = [0, 0, 1];
  return m3.mul(m3.axisAngle(up, h[0] * DEG), m3.mul(m3.axisAngle(fH, -h[2] * DEG), m3.axisAngle(left, h[1] * DEG)));
}

export function violinHold(rig, pose, inst, style = VIOLIN_STYLE, ctx = {}) {
  const spec = inst.spec;
  if (process.env.VH_STYLE) style = { ...style, ...JSON.parse(process.env.VH_STYLE) };     // experiments
  if (process.env.VPROBE && !style.probe) { const v = process.env.VPROBE.split(',').map(Number); style = { ...style, az: v[0], el: v[1], roll: v[2], probe: v.slice(3) }; }
  const lm0 = violinLandmarks(rig, ctx.skin, pose);
  const cc = spec.body.collarbone_contact, ch = spec.body.chinrest;
  const fwd = v3.norm(m3.mulv(pose.R.get('pelvis'), m3.tmulv(rig.bone('pelvis').R, [0, -1, 0])));
  const fH = v3.norm([fwd[0], fwd[1], 0]), left = v3.cross([0, 0, 1], fH);
  const piv = pose.p.get('neck_01');
  const headPts0 = ctx.skin ? ctx.skin.world(pose, ctx.skin.of(['head', 'neck_02', 'neck_01'])).filter((_, i) => i % 3 === 0) : [];
  // nearest point on the collarbone ridge (the contact slides along it); without a ridge the single landmark
  const ridge = lm0.ridge && lm0.ridge.length >= 2 ? lm0.ridge.map((r) => r.p) : null;
  const onRidge = (q) => {
    if (!ridge) return lm0.collar;
    let best = null, bd = Infinity;
    for (let i = 0; i + 1 < ridge.length; i++) {
      const a = ridge[i], d = v3.sub(ridge[i + 1], a), t = clamp(v3.dot(v3.sub(q, a), d) / v3.dot(d, d), 0, 1), p = v3.madd(a, d, t), e = v3.dist(p, q);
      if (e < bd) { bd = e; best = p; }
    }
    return best;
  };
  // Support (round 3): the back's lower bout (with its shoulder rest) rests on the left collarbone / shoulder: the smallest
  // distance between the left upper-torso skin (from the head mesh's collar down to the upper chest) and the back's lower
  // half equals the rest's height x[6]. Round 2 pinned one back point to one collarbone point, which with a wrong landmark
  // forced a 6.7 cm rest and the scroll 20 deg up.
  const st = carry(rig, pose, 'spine_05', rig.body.landmarks.sternum);
  const torsoAll = ctx.skin ? ctx.skin.world(pose, ctx.skin.of(['spine_05', 'spine_04', 'spine_03', 'clavicle_l', 'clavicle_r'])) : [];
  // shoulder lift: points carried by the left clavicle turn up about its root (deg)
  const clavC = pose.p.get('clavicle_l');
  const liftR = (a) => { const R1 = m3.axisAngle(fH, a * DEG); return v3.dot(m3.mulv(R1, left), [0, 0, 1]) > 0 ? R1 : m3.axisAngle(fH, -a * DEG); };
  const lifted = (q, a) => (a && (q.bone === 'clavicle_l' || q.bone === 'clavicle_out_l') ? { ...q, p: v3.add(clavC, m3.mulv(liftR(a), v3.sub(q.p, clavC))) } : q);
  const support = torsoAll.filter((q, i) => i % 2 === 0 && v3.dot(v3.sub(q.p, piv), left) > 0.01 && q.p[2] > st[2] + 0.06 && q.n[2] > 0.2);
  const torsoFree = torsoAll.filter((q, i) => i % 3 === 0);
  const cloud = ctx.cloud;
  const backCloud = cloud ? cloud.filter((p) => p[2] < -0.07 && p[1] < 0.0) : null;
  // the back plate as a height field over IF (x, y) (5 mm cells, the lowest surface point): the support gap of a skin point
  // under the back is (back z - skin z) along the instrument's -z
  const backH = new Map(), HC = 0.005;
  if (backCloud) backCloud.P.forEach((q, i) => { if (backCloud.N[i][2] < -0.5) { const k = Math.floor(q[0] / HC) + ',' + Math.floor(q[1] / HC); const o = backH.get(k); if (o === undefined || q[2] < o) backH.set(k, q[2]); } });
  const backZ = (xq, yq) => backH.get(Math.floor(xq / HC) + ',' + Math.floor(yq / HC));
  const supportGap = (T, dbg = null, lift = 0) => {
    const ds = [];
    for (const q0 of support) {
      const q = lifted(q0, lift);
      const l = m3.tmulv(T.R, v3.sub(q.p, T.p));
      const bz = backZ(l[0], l[1]);
      if (bz === undefined || l[2] > bz + 0.03) continue;           // not under the back (or far above it: the clearance terms see that)
      ds.push(bz - l[2]);
      if (dbg && (!dbg.w || bz - l[2] < dbg.w.d)) dbg.w = { d: bz - l[2], p: q.p, l, bone: q.bone };
    }
    return ds.length ? softmin(ds, 0.002) : null;
  };
  const rotOf = (x) => m3.mul(m3.axisAngle([1, 0, 0], x[3]), m3.mul(m3.axisAngle([0, 1, 0], x[4]), m3.axisAngle([0, 0, 1], x[5])));
  const az = style.az * DEG, el = style.el * DEG, rl = style.roll * DEG;
  const yW = v3.norm(v3.add(v3.add(v3.scale(fH, Math.cos(az) * Math.cos(el)), v3.scale(left, Math.sin(az) * Math.cos(el))), [0, 0, Math.sin(el)]));
  const xFlat = v3.norm(v3.cross(yW, [0, 0, 1]));
  const xW = v3.norm(v3.add(v3.scale(xFlat, Math.cos(rl)), [0, 0, -Math.sin(rl)]));
  const Rinit = m3.frameXZ(xW, v3.cross(xW, yW));
  // x = [p (3), rotation (3), collarbone gap, head turn, nod, tilt (deg)]
  const place = (x) => ({ R: m3.mul(rotOf(x), Rinit), p: x.slice(0, 3) });
  const HP = style.head || { turn: 30, turnSd: 5, nod: 6, nodSd: 3, nodMin: -4, nodMax: 11, tilt: 7, tiltSd: 4 };
  const rotHead = (x, p) => v3.add(piv, m3.mulv(headTurn(fH, left, x.slice(7, 10)), v3.sub(p, piv)));
  const resid = (x, full = true) => {
    const T = place(x);
    const Rh = headTurn(fH, left, x.slice(7, 10));
    const jaw = rotHead(x, lm0.jaw), jawN = m3.mulv(Rh, lm0.jawN);
    const c = v3.add(m3.mulv(T.R, cc), T.p), j = v3.add(m3.mulv(T.R, ch), T.p);
    const nBack = m3.mulv(T.R, [0, 0, -1]);
    let r;
    if (backCloud && support.length) {
      const d = supportGap(T, null, x[10] || 0);
      r = [d === null ? 30 : (d - x[6]) * 600, 0, 0];                       // the rest touches (1.7 mm)
    } else {
      const cq = v3.madd(c, nBack, x[6]);
      r = [...v3.sub(cq, onRidge(cq)).map((v) => v * 300)];
    }
    r.push(...v3.sub(j, v3.madd(jaw, jawN, style.jawGap)).map((v) => v * 300));     // jaw contact stiff (3.3 mm)
    r.push((x[6] - style.collarGap) / style.collarGapSd, x[6] < style.collarGapMin ? (style.collarGapMin - x[6]) / 0.001 : x[6] > style.collarGapMax ? (x[6] - style.collarGapMax) / 0.001 : 0);
    {
      const eb = v3.add(m3.mulv(T.R, spec.body.end_button), T.p);
      r.push((v3.dot(v3.sub(eb, piv), left) - style.buttonLat) / style.buttonLatSd);
    }
    const y = m3.mulv(T.R, [0, 1, 0]), xx = m3.mulv(T.R, [1, 0, 0]);
    const yaz = Math.atan2(v3.dot(y, left), v3.dot(y, fH)), yel = Math.asin(clamp(y[2], -1, 1)), xrl = Math.asin(clamp(-xx[2], -1, 1));
    r.push((yaz / DEG - style.az) / style.azSd, (yel / DEG - style.el) / style.elSd, (xrl / DEG - style.roll) / style.rollSd);
    r.push((x[7] - HP.turn) / HP.turnSd, (x[8] - HP.nod) / HP.nodSd, (x[9] - HP.tilt) / HP.tiltSd);
    r.push(((x[10] || 0) - style.shoulderLift) / style.shoulderLiftSd, (x[10] || 0) < 0 ? -(x[10]) / 0.3 : (x[10] || 0) > style.shoulderLiftMax ? ((x[10]) - style.shoulderLiftMax) / 0.3 : 0);
    r.push(x[8] > HP.nodMax ? (x[8] - HP.nodMax) / 0.5 : x[8] < HP.nodMin ? (x[8] - HP.nodMin) / 0.5 : 0);
    r.push(xrl / DEG < style.rollMin ? (xrl / DEG - style.rollMin) / 0.5 : xrl / DEG > style.rollMax ? (xrl / DEG - style.rollMax) / 0.5 : 0);     // a teacher's limit: the head rests on the chinrest, it does not hang over it
    if (full && cloud && !process.env.NOBAR) {
      // head (except around the jaw's contact) and chest stay clear of the instrument
      // (neck_01 skin included: the end button and the chinrest's front must not cut into the neck)
      const hp = headPts0.filter((q) => v3.dist(q.p, lm0.jaw) > 0.035).map((q) => ({ p: rotHead(x, q.p) }));
      const ch1 = clearance(hp, cloud, T, 0.03, 0.002), ch2 = clearance(torsoFree.map((q) => lifted(q, x[10] || 0)), cloud, T, 0.03, 0.002);
      r.push(ch1.soft < -style.sink ? (-style.sink - ch1.soft) / 0.004 : 0, ch2.soft < -style.sink ? (-style.sink - ch2.soft) / 0.004 : 0);
    }
    return r;
  };
  // start: the chin cup under the turned jaw, style orientation
  const jaw0 = rotHead([0, 0, 0, 0, 0, 0, 0, HP.turn, HP.nod, HP.tilt], lm0.jaw);
  let x = [...v3.sub(v3.add(jaw0, [0, 0, -style.jawGap]), m3.mulv(Rinit, ch)), 0, 0, 0, style.collarGap, HP.turn, HP.nod, HP.tilt, style.shoulderLift + 1];
  const steps = [1e-4, 1e-4, 1e-4, 1e-3, 1e-3, 1e-3, 1e-4, 0.05, 0.05, 0.05, 0.05];
  const n = x.length;
  if (style.probe) { x = [...v3.sub(v3.add(rotHead([0, 0, 0, 0, 0, 0, 0, ...style.probe], lm0.jaw), [0, 0, -style.jawGap]), m3.mulv(Rinit, ch)), 0, 0, 0, style.collarGap, ...style.probe]; style = { ...style, maxIt: 0 }; }
  let r = resid(x), e = r.reduce((a, b) => a + b * b, 0);
  for (let it = 0; it < (style.maxIt ?? 80); it++) {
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
  if (process.env.VHDBG) {
    const toB = (w) => { const d = v3.sub(w, piv); return [v3.dot(d, left), v3.dot(d, fH), d[2]].map((v) => +v.toFixed(3)); };
    const c1 = clearance(torsoFree, cloud, T, 0.03, 0.002), hp = headPts0.filter((q) => v3.dist(q.p, lm0.jaw) > 0.035).map((q) => ({ p: rotHead(x, q.p), bone: q.bone })), c2 = clearance(hp, cloud, T, 0.03, 0.002);
    console.log('VHDBG torso worst', c1.min, c1.worst && c1.worst.bone, c1.worst && toB(c1.worst.p), 'IF', c1.worst && m3.tmulv(T.R, v3.sub(c1.worst.p, T.p)).map((v) => +v.toFixed(3)));
    console.log('VHDBG head worst', c2.min, c2.worst && c2.worst.bone, c2.worst && toB(c2.worst.p), 'IF', c2.worst && m3.tmulv(T.R, v3.sub(c2.worst.p, T.p)).map((v) => +v.toFixed(3)));
    const sdbg = {}; supportGap(T, sdbg); console.log('VHDBG support', supportGap(T), 'worst', sdbg.w && sdbg.w.bone, sdbg.w && toB(sdbg.w.p), 'IF', sdbg.w && sdbg.w.l.map((v) => +v.toFixed(3)), 'button', toB(v3.add(m3.mulv(T.R, spec.body.end_button), T.p)), 'chin', toB(v3.add(m3.mulv(T.R, ch), T.p)), 'jaw', toB(rotHead(x, lm0.jaw)));
  }
  return { T, landmarks: lm0, collarGap: x[6], shoulderLift: x[10] || 0, shoulderLiftR: liftR(x[10] || 0), head: { turn: x[7], nod: x[8], tilt: x[9], R: headTurn(fH, left, x.slice(7, 10)), fH, left }, residual: r.map((v) => +v.toFixed(3)),
    az: Math.atan2(v3.dot(y, left), v3.dot(y, fH)) / DEG, el: Math.asin(y[2]) / DEG, roll: Math.asin(-xx[2]) / DEG,
    collar_mm: +(Math.abs(r[0]) / 0.6).toFixed(1), supportGap: supportGap(T), jaw_mm: +(v3.len(r.slice(3, 6)) / 0.3).toFixed(1) };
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
const softmin = (ds, tau) => { const m = Math.min(...ds); let a = 0; for (const d of ds) a += Math.exp(-(d - m) / tau); return m - tau * Math.log(a); };
const smoothT = (x) => { x = clamp(x, 0, 1); return x * x * x * (x * (x * 6 - 15) + 10); };
const slerpRot = (A, B, t) => { const q = quatOf(A), w = quatOf(B); let d = q.reduce((s, v, i) => s + v * w[i], 0); const w2 = d < 0 ? w.map((v) => -v) : w; d = Math.abs(d);
  if (d > 0.9995) { const r = q.map((v, i) => v + (w2[i] - v) * t); const l = Math.hypot(...r); return quatTo(r.map((v) => v / l)); }
  const th = Math.acos(d), s = Math.sin(th); return quatTo(q.map((v, i) => (v * Math.sin((1 - t) * th) + w2[i] * Math.sin(t * th)) / s)); };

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
import { v3, m3, DEG, clamp } from './math.js';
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

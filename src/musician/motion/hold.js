// Instrument holds from body landmarks and the instrument spec, as players hold them.
//
// Cello: the endpin on the floor in front of the chair between the feet, the back's upper edge against the sternum (through
// the clothes), the lower bout between the knees, the neck passing the left side of the head (the C peg behind the left
// ear), the instrument leaning back towards the player (style: `lean` from vertical) and turned a little (`turn`) so the
// C side faces the bow. The endpin length and its place on the floor are solved so the back meets the chest.
import { v3, m3, DEG } from './math.js';
import { solveLin } from './chain.js';
import { carry } from './body.js';

export const CELLO_STYLE = {
  lean: 34,           // deg: initial value; the lean is solved so the back meets the chest with the endpin at floorY
  floorY: -0.44,      // m (rig y, - = forward): where the endpin stands on the floor in front of the player
  side: 9,            // deg: the neck towards the player's left (the scroll passes the left side of the head)
  turn: -6,           // deg: rotation about the instrument's axis; + turns the top towards the player's left
  chestGap: 0.018,    // m: clothes and soft tissue between the sternum skin and the cello's back
  backContactY: 0.39, // m (IF y): where the back meets the chest (upper bout, below the neck button)
  backContactX: -0.07, // m (IF x, towards the bass side): the chest touches the back off its centre line (neck left of the head)
  headClear: 0.105,   // m: the head's centre this far to the bass side of the neck's centre line (IF x)
};

// IF -> world transform of the cello, given a posed body
export function celloHold(rig, pose, inst, style = CELLO_STYLE) {
  const L = rig.body.landmarks;
  const sternum = carry(rig, pose, 'spine_05', L.sternum);
  const chestFwd = v3.norm(m3.mulv(pose.R.get('spine_05'), m3.tmulv(rig.bone('spine_05').R, [0, -1, 0])));
  const target = v3.madd(sternum, chestFwd, style.chestGap);
  const kneeL = carry(rig, pose, 'calf_l', L.knee_inner_l), kneeR = carry(rig, pose, 'calf_r', L.knee_inner_r);
  const spec = inst.spec;
  const button = spec.body.end_button, pin0 = spec.body.endpin;
  const pinDir = v3.norm(v3.sub(pin0, button));
  const yB = style.backContactY;
  const head = carry(rig, pose, 'head', v3.add(rig.bone('head').p, [0, -0.025, 0.075]));   // skull centre: 7.5 cm above, 2.5 cm in front of the head joint (rest)
  const cc = spec.body.chest_contact;
  const back = cc ? [style.backContactX, cc[1], cc[2] + 0.004] : [style.backContactX, yB, inst.topPlateZ(0, yB) - (spec.body.ribs || 0.12) - (spec.body.top_plate?.arch || 0.02) * 0.4];
  // rotation from the style angles; unknowns: endpin length, floor point (x, y)
  const rot = (side, leanDeg) => {
    const lean = leanDeg * DEG, sd = side * DEG;
    // instrument +y (up the neck) leans back (+y of the rig = towards the player's back) and to the player's left (+x)
    const yW = v3.norm([Math.sin(sd), Math.sin(lean), Math.cos(lean)]);
    // +z (out of the top) faces forward (-y), made perpendicular; then the turn about +y
    const z0 = v3.norm(v3.perp([0, -1, 0], yW));
    const R0 = m3.frameYZ(yW, z0);
    return m3.mul(m3.axisAngle(yW, style.turn * DEG), R0);
  };
  const place = (x) => {
    // x = [endpin length, floor x, lean, side angle]; the floor point's y is the style's (the player sets the endpin length)
    const R = rot(x[3], x[2]);
    const tipIF = v3.madd(button, pinDir, x[0]);
    const p = v3.sub([x[1], style.floorY, 0], m3.mulv(R, tipIF));
    return { R, p };
  };
  const resid = (x) => {
    const T = place(x);
    const b = v3.add(m3.mulv(T.R, back), T.p);
    // the back point on the chest target; the floor point midway between the knees in x
    const hIF = m3.tmulv(T.R, v3.sub(head, T.p));
    return [...v3.sub(b, target).map((v) => v * 100), (hIF[0] + style.headClear) * 100];
  };
  let x = [v3.dist(pin0, button) * 0.5, (kneeL[0] + kneeR[0]) / 2, style.lean, style.side];
  for (let it = 0; it < 30; it++) {
    const r = resid(x), J = [];
    for (let j = 0; j < 4; j++) { const x2 = x.slice(); x2[j] += 1e-5 * (j >= 2 ? 100 : 1); J.push(resid(x2).map((v, i) => (v - r[i]) / (1e-5 * (j >= 2 ? 100 : 1)))); }
    const A = J.map((a) => J.map((b) => a.reduce((s, v, i) => s + v * b[i], 0)));
    for (let k = 0; k < 4; k++) A[k][k] += 1e-6;
    const g = J.map((a) => -a.reduce((s, v, i) => s + v * r[i], 0));
    const dx = solveLin(A, g);
    if (!dx) break;
    x = x.map((v, i) => v + dx[i]);
    if (Math.hypot(...dx) < 1e-9) break;
  }
  const T = place(x);
  // diagnostics: knee clearance against the body outline (signed: + = gap), head clearance to the neck / pegbox
  const toIF = (w) => m3.tmulv(T.R, v3.sub(w, T.p));
  const kneeGap = [kneeL, kneeR].map((k) => {
    const q = toIF(k);
    const hw = inst.halfBodyWidth(q[1]);
    return +(Math.abs(q[0]) - hw).toFixed(4);
  });
  const hq = toIF(head);
  return { T, endpinLength: x[0], endpinTipIF: v3.madd(button, pinDir, x[0]), endpinButtonIF: button, floor: [x[1], style.floorY], lean: x[2], side: x[3], kneeGap, headIF: hq, residual_mm: resid(x).slice(0, 3).map((v) => +(v * 10).toFixed(2)) };
}

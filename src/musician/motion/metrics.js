// Metrics over all frames of a bake (docs/MUSICIAN.md quality bar): stop error of the sounding finger and of every pressing
// finger vs the instrument spec, skin penetration into strings and board (real skinned hand vertices), wrist angles, reach
// shortfall, finger angular velocity per frame and jerk, bow contact (gap / penetration, sounding point, skew, slip).
import { v3, m3, DEG } from './math.js';
import { handInstrument, fingerOverlap, bodyInstrument, bowBody } from './contacts.js';

const stats = (a) => {
  if (!a.length) return { n: 0 };
  const s = a.slice().sort((x, y) => x - y);
  const q = (p) => s[Math.min(s.length - 1, Math.floor(p * (s.length - 1)))];
  return { n: a.length, mean: +(a.reduce((x, y) => x + y, 0) / a.length).toFixed(3), p50: +q(0.5).toFixed(3), p95: +q(0.95).toFixed(3), max: +s[s.length - 1].toFixed(3) };
};

// mean contact distance from the fingertip per band of the brain's requested flatness (shows the contact sliding tip -> pad)
const flatBins = (a) => { const B = [[0, 0.2], [0.2, 0.4], [0.4, 0.6], [0.6, 0.8], [0.8, 1.01]]; return B.map(([lo, hi]) => { const v = a.filter(([f]) => f >= lo && f < hi).map(([, c]) => c); return { flat: `${lo}-${Math.min(hi, 1)}`, n: v.length, cft_mm: v.length ? +(v.reduce((x, y) => x + y, 0) / v.length).toFixed(2) : null }; }); };

export class Metrics {
  constructor(rig, specs, performer) {
    this.rig = rig; this.specs = specs; this.P = performer;
    this.d = { stopSounding: [], stopPressing: [], alongSounding: [], penString: [], penBoard: [], wristFlex: [], wristDev: [], wristTwist: [], shortL: [], shortR: [],
      fingerVel: [], fingerJerk: [], fingerOverlap: [], liftClear: [], armLInst: [], armRInst: [], legsInst: [], torsoInst: [], bowBody: [], penStringFinger: [[], [], [], [], []], thumbErr: [], bowGap: [], bowSP: [], bowSkew: [], bowSlip: [], bowTilt: [], bowBridge: [], wristFlexR: [], wristDevR: [], gripErr: [] };
    this.prev = [];
    this.worst = [];
    this.pops = { left: 0, right: 0, leftMusical: 0, bones: {} };
    this.prevDown = null;
    this.d.cross = []; this.d.thumbInst = []; this.d.cft = []; this.d.apprErr = []; this.d.cftFlat = []; this.d.ntc = []; this.crossFrames = 0; this.d.hiKnH = []; this.d.hiKnOut = []; this.d.hiLiftPip = []; this.d.hiLift = []; this.d.hiPressPip = []; this.crossLifted = 0; this.crossPressed = 0;
  }
  add(i, t, S, fr) {
    const L = fr.report.left;
    if (L) {
      for (const f of L.fingers) {
        if (f.f === 0) { this.d.thumbErr.push(f.err); if (Number.isFinite(f.inst)) this.d.thumbInst.push(f.inst); continue; }
        if (f.down >= 0.99) {
          this.d.stopPressing.push(f.err);
          // round 6: where on the fingertip the string is (mm behind the tip along the end phalanx), the realised end-phalanx angle vs the
          // brain's contact style, and the clearance to the neighbouring strings
          if (Number.isFinite(f.cft)) { this.d.cft.push(f.cft); this.d.apprErr.push(Math.abs(f.appr - f.apprT)); if (Number.isFinite(f.flat)) this.d.cftFlat.push([f.flat, f.cft]); }
          if (Number.isFinite(f.ntc)) this.d.ntc.push(f.ntc);
          if (f.role === 'stop') { this.d.stopSounding.push(f.err); this.d.alongSounding.push(Math.abs(f.along)); if (f.err > 1) this.worst.push({ frame: i, t: +t.toFixed(3), finger: f.f, err_mm: +f.err.toFixed(2) }); }
        }
      }
      // round 5: finger order (crossing) per frame: the worst order violation of a finger against the previous one along the string
      // split: a lifted finger crossing its neighbour (motion) vs two pressing fingers whose stops are out of order (fingering)
      { const fs2 = L.fingers.filter((f) => f.f > 0); let cr = 0, crL = 0, crP = 0;
        // measured on the real skin in the hand's frame (lefthand.js sepViol): lateral order violated by > 0.5 mm, or a neighbour's
        // skin more than 3.5 mm in (3 mm skin give allowed between pressing fingers)
        fs2.forEach((f, k) => { const c = Math.max(f.cross || 0, (f.sepPen || 0) > 3.5 ? f.sepPen : 0); cr = Math.max(cr, c); if ((f.cross || 0) > 0.5 || (f.sepPen || 0) > 3.5) { if (k > 0 && f.down > 0.45 && fs2[k - 1].down > 0.45) crP = 1; else crL = 1; } });
        this.d.cross.push(cr); if (crL || crP) this.crossFrames++; this.crossLifted += crL; this.crossPressed += crP;
        if (crL || crP) this.worst.push({ frame: i, t: +t.toFixed(3), crossed_mm: +cr.toFixed(1), kind: crL ? 'lifted' : 'pressed', order: fs2.map((f) => +(f.cross || 0).toFixed(1)), pen: fs2.map((f) => +(f.sepPen || 0).toFixed(1)) }); }
      // round 7: high positions (violin / viola from 6th position): base knuckles above the board's top / beyond its treble edge (mm),
      // the PIP flexion of lifted and of pressing fingers (an open hand vs a curled clump)
      if (L.hiW > 0.5 && L.knuckles) {
        this.d.hiKnH.push(L.knuckles.reduce((a, q) => a + q[0], 0) / 4); this.d.hiKnOut.push(Math.max(...L.knuckles.map((q) => q[1])));
        for (const f of L.fingers) if (f.f > 0) (f.down < 0.3 ? this.d.hiLiftPip : f.down > 0.99 ? this.d.hiPressPip : []).push(f.anat.pipFlex);
        this._hi = true;
      } else this._hi = false;
      this.d.wristFlex.push(Math.abs(L.wrist_deg.flex)); this.d.wristDev.push(Math.abs(L.wrist_deg.dev)); this.d.wristTwist.push(Math.abs(L.wrist_deg.twist));
      this.d.shortL.push(L.short_mm);
    }
    const R = fr.report.right;
    if (R) {
      this.d.shortR.push(R.short_mm);
      this.d.wristFlexR.push(Math.abs(R.wrist_deg.flex)); this.d.wristDevR.push(Math.abs(R.wrist_deg.dev));
      if (R.grip_mm !== undefined) this.d.gripErr.push(R.grip_mm);
    }
    const B = fr.report.bow;
    if (B && B.contact > 0.99) {
      if (B.gap_mm !== null && B.gap_mm !== undefined) { this.d.bowGap.push(B.gap_mm); this.d.bowSP.push(Math.abs(B.sp_err_mm)); this.d.bowBridge.push(B.bridge_mm); if (B.bridge_mm < 5) this.worst.push({ frame: i, t: +t.toFixed(3), bow_from_bridge_mm: B.bridge_mm }); } this.d.bowSkew.push(Math.abs(B.skew_deg)); if (B.slip !== undefined) this.d.bowSlip.push(Math.abs(B.slip));
    }
    // finger angular velocity (deg / frame) from the local rotations of all finger bones
    const cur = {};
    for (const n of Object.keys(fr.locals)) if (/^(thumb|index|middle|ring|pinky)_0[123]_[lr]$/.test(n)) cur[n] = fr.locals[n];
    if (this.prev.length) {
      const p1 = this.prev[this.prev.length - 1];
      let mx = 0, mxj = 0, mxn = '';
      for (const n of Object.keys(cur)) {
        if (!p1[n]) continue;
        const v = m3.angle(p1[n], cur[n]) / DEG;
        if (v > mx) { mx = v; mxn = n; }
        if (this.prev.length > 1) { const p0 = this.prev[this.prev.length - 2]; const v0 = m3.angle(p0[n], p1[n]) / DEG; mxj = Math.max(mxj, Math.abs(v - v0)); }
      }
      this.d.fingerVel.push(mx); this.d.fingerJerk.push(mxj);
      // pops per hand: a left finger dropping onto / lifting off the string within the frame (down changes by > 0.25, a fast
      // musical drop) is allowed; everything else over 15 deg/frame counts
      const FI = { thumb: 0, index: 1, middle: 2, ring: 3, pinky: 4 };
      // the fingers' down as the motion realised it (round 5: a held finger yielding to its neighbour lifts off), else the brain's
      const downs = [1, 2, 3, 4].map((f) => { const r = process.env.METRIC_BRAIN_DOWN ? null : fr.report.left?.fingers?.find((q) => q.f === f); return r && Number.isFinite(r.down) ? r.down : S.left.fingers[f - 1].down; });
      let popL = false, popR = false, musical = false;
      for (const n of Object.keys(cur)) {
        if (!p1[n]) continue;
        const v = m3.angle(p1[n], cur[n]) / DEG;
        if (v <= 15) continue;
        const m = /^(\w+?)_0\d_([lr])$/.exec(n);
        if (m[2] === 'l') {
          const k = FI[m[1]];
          const dd = k > 0 && this.prevDown ? Math.abs(downs[k - 1] - this.prevDown[k - 1]) : 0;
          if (dd > 0.25) musical = true; else popL = true;
        } else popR = true;
        if (!(m[2] === 'l' && musical && !popL)) this.pops.bones[n] = (this.pops.bones[n] || 0) + 1;
      }
      if (popL) this.pops.left++; else if (musical) this.pops.leftMusical++;
      if (popR) this.pops.right++;
      if (popL || popR) this.worst.push({ frame: i, t: +t.toFixed(3), finger_pop_deg: +mx.toFixed(1), bone: mxn, hand: popL && popR ? 'both' : popL ? 'l' : 'r' });
    }
    this.prevDown = S.left ? [1, 2, 3, 4].map((f) => { const r = fr.report.left?.fingers?.find((q) => q.f === f); return r && Number.isFinite(r.down) ? r.down : S.left.fingers[f - 1].down; }) : null;
    this.prev.push(cur);
    if (this.prev.length > 2) this.prev.shift();
    // skin collisions of the left hand (real skinned MetaHuman hand vertices) with the strings / board, between fingers, and the
    // clearance of lifted fingers above the strings
    if (S.left && fr.pose && fr.props?.instrument && this.specs.instrument.fb) {
      const c = handInstrument(this.rig, fr.pose, 'l', fr.props.instrument, this.specs.instrument, S.left);
      this.d.penString.push(c.string * 1000); this.d.penBoard.push(c.board * 1000);
      c.stringByFinger.forEach((v, f) => this.d.penStringFinger[f].push(v * 1000));
      if (isFinite(c.liftClear)) { this.d.liftClear.push(c.liftClear * 1000); if (this._hi) this.d.hiLift.push(c.liftClear * 1000); }
      const o = fingerOverlap(this.rig, fr.pose, 'l');
      this.d.fingerOverlap.push(o.depth * 1000);
      if (o.depth > 0.002) this.worst.push({ frame: i, t: +t.toFixed(3), overlap_mm: +(o.depth * 1000).toFixed(1), pair: o.pair, phal: o.phal });
      if (this.P.skin && this.P.cloud && i % 3 === 0) {
        const bi = bodyInstrument(this.P.skin, fr.pose, fr.props.instrument, this.P.cloud, { armL: ['upperarm_l', 'lowerarm_l'], armR: ['upperarm_r', 'lowerarm_r'], legs: ['thigh_l', 'calf_l', 'thigh_r', 'calf_r'], torso: ['spine_03', 'spine_04', 'spine_05', 'clavicle_l', 'clavicle_r', 'head', 'neck_01', 'neck_02'] });
        this.d.armLInst.push(bi.armL * 1000); this.d.armRInst.push(bi.armR * 1000); this.d.legsInst.push(bi.legs * 1000); this.d.torsoInst.push(bi.torso * 1000);
        if (fr.props.bow) { const bb = bowBody(this.specs.bowGeo, fr.props.bow, this.P.skin, fr.pose, ['thigh_l', 'calf_l', 'thigh_r', 'calf_r', 'spine_03', 'spine_04', 'spine_05', 'upperarm_l', 'lowerarm_l']); this.d.bowBody.push(bb.min * 1000); if (bb.min < 0.008) this.worst.push({ frame: i, t: +t.toFixed(3), bow_body_mm: +(bb.min * 1000).toFixed(1), bone: bb.bone }); }
      }
      if (c.string > 0.0015 || c.board > 0.0015) this.worst.push({ frame: i, t: +t.toFixed(3), skin_string_mm: +(c.string * 1000).toFixed(2), skin_board_mm: +(c.board * 1000).toFixed(2), byFinger: c.stringByFinger.map((v) => +(v * 1000).toFixed(1)), boardByFinger: c.boardByFinger.map((v) => +(v * 1000).toFixed(1)) });
    }
  }
  summary() {
    const s = Object.fromEntries(Object.entries(this.d).map(([k, v]) => [k, Array.isArray(v[0]) ? v : stats(v)]));
    const headline = {
      stop_err_sounding_mm: s.stopSounding, stop_err_all_pressing_mm: s.stopPressing, thumb_contact_err_mm: s.thumbErr,
      skin_into_strings_mm: s.penString, skin_into_board_mm: s.penBoard, skin_into_strings_by_finger_mm: s.penStringFinger.map((a) => stats(a)),
      finger_overlap_mm: s.fingerOverlap, finger_order_violation_mm: s.cross, frames_with_crossed_fingers: this.crossFrames, crossed_lifted_frames: this.crossLifted, crossed_pressed_frames: this.crossPressed, lifted_finger_string_clearance_mm: s.liftClear,
      clearance_to_instrument_mm: { arm_left: s.armLInst, arm_right: s.armRInst, legs: s.legsInst, torso_head: s.torsoInst }, bow_to_body_mm: s.bowBody,
      wrist_left_deg: { flex: s.wristFlex, dev: s.wristDev, twist: s.wristTwist }, reach_short_left_mm: s.shortL,
      finger_deg_per_frame: s.fingerVel, finger_jerk: s.fingerJerk, frames_with_finger_pops: this.worst.filter((w) => w.finger_pop_deg).length,
      pops: { left: this.pops.left, right: this.pops.right, left_musical_drops: this.pops.leftMusical, by_bone: Object.fromEntries(Object.entries(this.pops.bones).sort((a, b) => b[1] - a[1]).slice(0, 12)) },
      bow_gap_mm: s.bowGap, bow_contact_from_bridge_mm: s.bowBridge, bow_frames_within_5mm_of_bridge: this.d.bowBridge.filter((v) => v < 5).length, bow_sounding_point_err_mm: s.bowSP, bow_skew_deg: s.bowSkew, bow_slip_mps: s.bowSlip,
      wrist_right_deg: { flex: s.wristFlexR, dev: s.wristDevR },
      thumb_to_instrument_high_mm: s.thumbInst, high_position: { knuckle_height_mm: s.hiKnH, knuckle_out_mm: s.hiKnOut, lifted_pip_deg: s.hiLiftPip, pressed_pip_deg: s.hiPressPip, lifted_clearance_mm: s.hiLift }, contact_from_tip_mm: s.cft, contact_style_angle_err_deg: s.apprErr, neighbour_string_clearance_mm: s.ntc, contact_vs_flat: flatBins(this.d.cftFlat), reach_short_right_mm: s.shortR, bow_grip_err_mm: s.gripErr,
    };
    return { headline, worst: this.worst.slice(0, 400) };
  }
}

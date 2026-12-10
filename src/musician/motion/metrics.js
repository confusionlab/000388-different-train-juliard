// Metrics over all frames of a bake (docs/MUSICIAN.md quality bar): stop error of the sounding finger and of every pressing
// finger vs the instrument spec, skin penetration into strings and board (real skinned hand vertices), wrist angles, reach
// shortfall, finger angular velocity per frame and jerk, bow contact (gap / penetration, sounding point, skew, slip).
import { v3, m3, DEG } from './math.js';

const stats = (a) => {
  if (!a.length) return { n: 0 };
  const s = a.slice().sort((x, y) => x - y);
  const q = (p) => s[Math.min(s.length - 1, Math.floor(p * (s.length - 1)))];
  return { n: a.length, mean: +(a.reduce((x, y) => x + y, 0) / a.length).toFixed(3), p50: +q(0.5).toFixed(3), p95: +q(0.95).toFixed(3), max: +s[s.length - 1].toFixed(3) };
};

export class Metrics {
  constructor(rig, specs, performer) {
    this.rig = rig; this.specs = specs; this.P = performer;
    this.d = { stopSounding: [], stopPressing: [], alongSounding: [], penString: [], penBoard: [], wristFlex: [], wristDev: [], wristTwist: [], shortL: [], shortR: [],
      fingerVel: [], fingerJerk: [], thumbErr: [], bowGap: [], bowSP: [], bowSkew: [], bowSlip: [], bowTilt: [], wristFlexR: [], wristDevR: [], gripErr: [] };
    this.prev = [];
    this.worst = [];
    this.pops = { left: 0, right: 0, leftMusical: 0, bones: {} };
    this.prevDown = null;
  }
  add(i, t, S, fr) {
    const L = fr.report.left;
    if (L) {
      for (const f of L.fingers) {
        if (f.f === 0) { this.d.thumbErr.push(f.err); continue; }
        if (f.down >= 0.99) {
          this.d.stopPressing.push(f.err);
          if (f.role === 'stop') { this.d.stopSounding.push(f.err); this.d.alongSounding.push(Math.abs(f.along)); if (f.err > 1) this.worst.push({ frame: i, t: +t.toFixed(3), finger: f.f, err_mm: +f.err.toFixed(2) }); }
        }
      }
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
      this.d.bowGap.push(B.gap_mm); this.d.bowSP.push(Math.abs(B.sp_err_mm)); this.d.bowSkew.push(Math.abs(B.skew_deg)); if (B.slip !== undefined) this.d.bowSlip.push(Math.abs(B.slip));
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
      let popL = false, popR = false, musical = false;
      for (const n of Object.keys(cur)) {
        if (!p1[n]) continue;
        const v = m3.angle(p1[n], cur[n]) / DEG;
        if (v <= 15) continue;
        const m = /^(\w+?)_0\d_([lr])$/.exec(n);
        if (m[2] === 'l') {
          const k = FI[m[1]];
          const dd = k > 0 && this.prevDown ? Math.abs(S.left.fingers[k - 1].down - this.prevDown[k - 1]) : 0;
          if (dd > 0.25) musical = true; else popL = true;
        } else popR = true;
        if (!(m[2] === 'l' && musical && !popL)) this.pops.bones[n] = (this.pops.bones[n] || 0) + 1;
      }
      if (popL) this.pops.left++; else if (musical) this.pops.leftMusical++;
      if (popR) this.pops.right++;
      if (popL || popR) this.worst.push({ frame: i, t: +t.toFixed(3), finger_pop_deg: +mx.toFixed(1), bone: mxn, hand: popL && popR ? 'both' : popL ? 'l' : 'r' });
    }
    this.prevDown = S.left ? S.left.fingers.map((f) => f.down) : null;
    this.prev.push(cur);
    if (this.prev.length > 2) this.prev.shift();
    if (fr.report.pen) { this.d.penString.push(fr.report.pen.string_mm); this.d.penBoard.push(fr.report.pen.board_mm); }
  }
  summary() {
    const s = Object.fromEntries(Object.entries(this.d).map(([k, v]) => [k, stats(v)]));
    const headline = {
      stop_err_sounding_mm: s.stopSounding, stop_err_all_pressing_mm: s.stopPressing, thumb_contact_err_mm: s.thumbErr,
      skin_into_strings_mm: s.penString, skin_into_board_mm: s.penBoard,
      wrist_left_deg: { flex: s.wristFlex, dev: s.wristDev, twist: s.wristTwist }, reach_short_left_mm: s.shortL,
      finger_deg_per_frame: s.fingerVel, finger_jerk: s.fingerJerk, frames_with_finger_pops: this.worst.filter((w) => w.finger_pop_deg).length,
      pops: { left: this.pops.left, right: this.pops.right, left_musical_drops: this.pops.leftMusical, by_bone: Object.fromEntries(Object.entries(this.pops.bones).sort((a, b) => b[1] - a[1]).slice(0, 12)) },
      bow_gap_mm: s.bowGap, bow_sounding_point_err_mm: s.bowSP, bow_skew_deg: s.bowSkew, bow_slip_mps: s.bowSlip,
      wrist_right_deg: { flex: s.wristFlexR, dev: s.wristDevR }, reach_short_right_mm: s.shortR, bow_grip_err_mm: s.gripErr,
    };
    return { headline, worst: this.worst.slice(0, 400) };
  }
}

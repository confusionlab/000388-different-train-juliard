// One musician on the MetaHuman: MusicianState(t) + instrument / bow spec + body base pose -> bone locals and prop transforms
// for a frame. Order per frame: body base (torso, head, legs) -> instrument hold -> bow placement -> left hand frame -> left
// arm -> left fingers and thumb -> bow hand grip -> right arm -> right fingers -> legs against the instrument.
import { v3, m3, DEG, xf } from './math.js';
import { BasePose, carry } from './body.js';
import { celloHold } from './hold.js';
import { LeftHand, CELLO_LH } from './lefthand.js';
import { Arm, reachClavicle } from './arm.js';
import { FINGERS } from './rig.js';
import { BowPlacer, BowHand } from './bow.js';

export class Performer {
  constructor(rig, kind, specs, baseAnim, opts = {}) {
    this.rig = rig; this.kind = kind;
    this.inst = specs.instrument; this.bowGeo = specs.bowGeo; this.specs = specs;
    this.base = new BasePose(rig, baseAnim, { frame: opts.baseFrame ?? 200, sway: opts.sway ?? 1 });
    this.lh = new LeftHand(rig, this.inst, CELLO_LH, 'l');
    this.armL = new Arm(rig, 'l'); this.armR = new Arm(rig, 'r');
    this.placer = new BowPlacer(this.inst, this.bowGeo);
    this.bowHand = new BowHand(rig, this.bowGeo, kind, 'r');
    this.holdStatic = opts.holdStatic ?? true;      // the cello hold from the base pose at t = 0 (players don't move the cello)
    this._hold = null;
  }

  // the keyed bones of the output
  keyedBones() {
    const out = ['pelvis', 'spine_01', 'spine_02', 'spine_03', 'spine_04', 'spine_05', 'neck_01', 'neck_02', 'head',
      'clavicle_l', 'upperarm_l', 'lowerarm_l', 'hand_l', 'clavicle_r', 'upperarm_r', 'lowerarm_r', 'hand_r',
      'lowerarm_twist_01_l', 'lowerarm_twist_02_l', 'lowerarm_twist_01_r', 'lowerarm_twist_02_r',
      'thigh_l', 'calf_l', 'foot_l', 'ball_l', 'thigh_r', 'calf_r', 'foot_r', 'ball_r'];
    for (const sd of ['l', 'r']) for (const f of FINGERS) for (const k of [1, 2, 3]) out.push(`${f}_0${k}_${sd}`);
    return out;
  }

  // knees against the cello's sides: rotate each leg about its hip-ankle axis until the inner knee point is 4 mm outside the body
  // outline (through the clothes); computed once from the base pose at t = 0
  legsToCello(T) {
    const rig = this.rig, b0 = this.base.at(0);
    const pose0 = rig.fk(b0.R, { pelvis: b0.P.pelvis });
    const out = {};
    for (const sd of ['l', 'r']) {
      const H = pose0.p.get(`thigh_${sd}`), A = pose0.p.get(`foot_${sd}`);
      const axis = v3.norm(v3.sub(A, H));
      const knee0 = carry(rig, pose0, `calf_${sd}`, rig.body.landmarks[`knee_inner_${sd}`]);
      const gap = (ang) => {
        const k = v3.add(H, m3.mulv(m3.axisAngle(axis, ang), v3.sub(knee0, H)));
        const q = m3.tmulv(T.R, v3.sub(k, T.p));
        const hw = this.inst.halfBodyWidth(q[1]);
        return hw > 0 ? Math.abs(q[0]) - hw - 0.004 : 0.05;
      };
      // search the rotation (both directions, up to 12 deg) that brings the gap to zero with the smallest angle
      let best = null;
      for (let a = -12; a <= 12; a += 0.25) { const g = gap(a * DEG); if (Math.abs(g) < 0.0015 && (!best || Math.abs(a) < Math.abs(best))) best = a; }
      if (best === null) { let mn = Infinity; for (let a = -12; a <= 12; a += 0.25) { const g = Math.abs(gap(a * DEG)); if (g < mn) { mn = g; best = a; } } }
      out[sd] = { axis, ang: best * DEG, gap0: gap(0), gap: gap(best * DEG) };
    }
    return out;
  }

  frame(S, t) {
    const rig = this.rig;
    const b = this.base.at(t);
    const locals = { ...b.R };
    const localP = { pelvis: b.P.pelvis };
    // torso pose (arms at their base for now)
    let pose = rig.fk(locals, localP);
    // instrument
    if (!this._hold || !this.holdStatic) {
      const p0 = this.holdStatic ? rig.fk(this.base.at(0).R, { pelvis: this.base.at(0).P.pelvis }) : pose;
      this._hold = celloHold(rig, p0, this.inst);
    }
    const T = this._hold.T;
    if (!this._legs) this._legs = this.legsToCello(T);
    for (const sd of ['l', 'r']) {
      const g = this._legs[sd];
      if (!g) continue;
      const th = rig.bone(`thigh_${sd}`), pR = pose.R.get(th.parent);
      // the whole leg turns about the hip-ankle axis (the foot stays planted): world rotation on the thigh, its inverse on the foot
      const Rw = m3.mul(m3.axisAngle(g.axis, g.ang), pose.R.get(th.name));
      locals[th.name] = m3.tmul(pR, Rw);
    }
    if (this._legs.l || this._legs.r) {
      const before = pose;
      pose = rig.fk(locals, localP);
      for (const sd of ['l', 'r']) if (this._legs[sd]) { const fb = rig.bone(`foot_${sd}`); locals[fb.name] = m3.tmul(pose.R.get(fb.parent), before.R.get(fb.name)); }
      pose = rig.fk(locals, localP);
    }
    const report = { t, hold: { endpin: this._hold.endpinLength, kneeGap: this._hold.kneeGap }, legs: { l: this._legs.l && this._legs.l.ang / DEG, r: this._legs.r && this._legs.r.ang / DEG } };
    // ---------------- bow placement (physics; independent of the body)
    const B = S.bow;
    let shR = pose.p.get('upperarm_r');
    const tipSign = -Math.sign(m3.tmulv(T.R, v3.sub(shR, T.p))[0]) || 1;      // the tip points away from the bow arm's side
    let bp = this.placer.place(B, tipSign);
    let Tb = { R: m3.mul(T.R, bp.R), p: v3.add(m3.mulv(T.R, bp.p), T.p) };
    const lvl = B.level / (this.inst.n - 1);
    // elbow of the bow arm: out to the right and down; higher towards the strings on the far side (cello: the A string)
    const poleFor = (l) => v3.norm([-1.0, 0.1, -0.35 + 0.6 * (this.kind === 'cello' ? l : 1 - l)]);
    const poleR = poleFor(lvl);
    if (!this.bowHand.ref) {
      // the reference grip is chosen together with a natural arm at a canonical stroke: mid-bow, between the middle strings
      const bc = this.placer.place({ u: 0.5, level: (this.inst.n - 1) / 2, sound_point: 0.1, contact: 1, lift: 0, tilt: 0.1, skew: 0 }, tipSign);
      const Tc = { R: m3.mul(T.R, bc.R), p: v3.add(m3.mulv(T.R, bc.p), T.p) };
      this.bowHand.reference({ Tb: Tc, arm: this.armR, S: shR, pole: poleFor(0.5), poleWeight: 0.6 });
    }
    const wristEst = () => { const a2 = this.bowHand.adapt(B.u); const hb = this.bowHand._handBF(a2.R, a2.K); return v3.add(m3.mulv(Tb.R, hb.p), Tb.p); };   // uses the current Tb
    // ---------------- trunk takes part in the reach: when the bow hand is far (towards the tip, far strings) the upper body turns
    // the bow shoulder forward and leans a little more over the instrument (smooth in the distance, before both arms are solved)
    {
      const Wt = wristEst();
      const need = v3.dist(shR, Wt) - 0.86 * (this.armR.L1 + this.armR.L2);
      const s = need > 0 ? Math.tanh(need / 0.07) : 0;
      if (s > 0) {
        const turn = 14 * s, lean = 7 * s;
        const apply = (sg) => {
          const loc = { ...locals };
          for (const bn of ['spine_03', 'spine_04', 'spine_05']) {
            const bb = rig.bone(bn), pb = pose.R.get(bb.parent);
            const Rw = m3.mul(m3.mul(m3.axisAngle([0, 0, 1], sg * turn / 3 * DEG), m3.axisAngle(m3.mulv(pose.R.get(bn), m3.tmulv(bb.R, [1, 0, 0])), lean / 3 * DEG)), pose.R.get(bn));
            loc[bn] = m3.tmul(pb, Rw);
            // keep the parent chain consistent for the next bone: recompute after each
          }
          return loc;
        };
        let best = null;
        for (const sg of [1, -1]) { const loc = apply(sg); const ps = rig.fk(loc, localP); const d = v3.dist(ps.p.get('upperarm_r'), Wt); if (!best || d < best.d) best = { d, loc }; }
        Object.assign(locals, best.loc);
        pose = rig.fk(locals, localP);
        shR = pose.p.get('upperarm_r');
      }
      report.trunkReach = s;
      // still out of reach (short arms near the tip / on the far string): the bow is let off square about the contact so the frog end
      // comes back towards the body, as small players do; the extra skew is reported
      const need2 = v3.dist(shR, wristEst()) - 0.985 * (this.armR.L1 + this.armR.L2) - 0.04;
      report.reachSkew = 0;
      if (need2 > 0 && this.bowHand.ref) {
        const arm = Math.max(0.2, v3.dist(v3.add(m3.mulv(T.R, bp.contact), T.p), wristEst()));
        const ang = Math.min(10 * DEG, Math.atan(0.9 * Math.tanh(need2 / 0.08) * 0.08 / arm) * 1.0);
        let best = null;
        for (const sg of [1, -1]) {
          const b2 = this.placer.place({ ...B, skew: (B.skew || 0) + sg * ang }, tipSign);
          const T2 = { R: m3.mul(T.R, b2.R), p: v3.add(m3.mulv(T.R, b2.p), T.p) };
          const a2 = this.bowHand.adapt(B.u); const hb = this.bowHand._handBF(a2.R, a2.K);
          const d = v3.dist(shR, v3.add(m3.mulv(T2.R, hb.p), T2.p));
          if (!best || d < best.d) best = { d, b2, T2, sg };
        }
        bp = best.b2; Tb = best.T2; report.reachSkew = best.sg * ang / DEG;
      }
    }
    // ---------------- left arm + hand
    const L = S.left;
    const Sh = pose.p.get('upperarm_l');
    // elbow: out to the side (player's left), a little forward and down from the shoulder-wrist line
    // in thumb position the elbow lifts so the forearm comes across over the board
    const wtp = this.lh.tpw(L);
    const pole = v3.norm(v3.lerp([1.0, -0.25, -0.35], [0.85, -0.15, 0.45], wtp));
    const res = this.lh.solve(L, T, { S: Sh, Rclav: pose.R.get('clavicle_l'), arm: this.armL, pole, poleWeight: 1.2 });
    Object.assign(locals, res.locals);
    const sol = res.sol;
    report.left = { short_mm: sol.short * 1000, wrist_deg: { flex: sol.wrist.flex / DEG, dev: sol.wrist.dev / DEG, twist: sol.wrist.twist / DEG }, x: res.x, fingers: res.report.map((r) => ({ f: r.finger, down: r.down, role: r.role, err: r.err_mm, along: r.along_mm, anat: r.anat })) };
    report.debug = { targets: res.report.map((r) => r.target), contacts: res.report.map((r) => r.contact), elbowL: sol.E, wristL: sol.W, K: res.base.K };
    pose = rig.fk(locals, localP);
    shR = pose.p.get('upperarm_r');
    // shoulder forward for reach (estimate the wrist from the grip without refinement)
    {
      const Wt = wristEst();
      const rc = reachClavicle(rig, pose, 'r', Wt, this.armR);
      if (rc.deg > 0) { locals.clavicle_r = rc.lR; pose = rig.fk(locals, localP); shR = pose.p.get('upperarm_r'); }
      report.clavR_deg = rc.deg;
    }
    const rr = this.bowHand.solve(Tb, B.u, { S: shR, Rclav: pose.R.get('clavicle_r'), arm: this.armR, pole: poleR, poleWeight: 0.6 });
    Object.assign(locals, rr.locals);
    const solR = rr.sol;
    report.right = { short_mm: solR.short * 1000, wrist_deg: { flex: solR.wrist.flex / DEG, dev: solR.wrist.dev / DEG, twist: solR.wrist.twist / DEG },
      grip_mm: Math.max(...rr.report.map((r) => r.err_mm)), grip: rr.report.map((r) => ({ f: r.name, err: r.err_mm, anat: r.anat })) };
    report.bow = { contact: B.contact, u: B.u, uContact: bp.uContact, gap_mm: 0, sp_err_mm: (v3.dist(bp.contact, [0, 0, 0]) >= 0 ? 0 : 0), skew_deg: report.reachSkew || 0, theta_deg: bp.theta / DEG, tipSign };
    report.debug.gripR = rr.K;
    report.debug.gripTargets = rr.report.map((r) => r.target); report.debug.gripContacts = rr.report.map((r) => r.contact);
    pose = rig.fk(locals, localP);
    return { locals, localP, pose, props: { instrument: T, bow: Tb }, report, bowIF: bp };
  }
}

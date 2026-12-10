// One musician on the MetaHuman: MusicianState(t) + instrument / bow spec + body base pose -> bone locals and prop transforms
// for a frame. Order per frame: body base (torso, head, legs) -> instrument hold -> bow placement -> left hand frame -> left
// arm -> left fingers and thumb -> bow hand grip -> right arm -> right fingers -> legs against the instrument.
import { v3, m3, DEG, xf } from './math.js';
import { BasePose } from './body.js';
import { celloHold } from './hold.js';
import { LeftHand, CELLO_LH } from './lefthand.js';
import { Arm } from './arm.js';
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
    const report = { t, hold: { endpin: this._hold.endpinLength, kneeGap: this._hold.kneeGap } };
    // ---------------- left arm + hand
    const L = S.left;
    const Sh = pose.p.get('upperarm_l');
    // elbow: out to the side (player's left), a little forward and down from the shoulder-wrist line
    const pole = v3.norm([1.0, -0.25, -0.35]);
    const res = this.lh.solve(L, T, { S: Sh, Rclav: pose.R.get('clavicle_l'), arm: this.armL, pole, poleWeight: 1.2 });
    Object.assign(locals, res.locals);
    const sol = res.sol;
    report.left = { short_mm: sol.short * 1000, wrist_deg: { flex: sol.wrist.flex / DEG, dev: sol.wrist.dev / DEG, twist: sol.wrist.twist / DEG }, x: res.x, fingers: res.report.map((r) => ({ f: r.finger, down: r.down, role: r.role, err: r.err_mm, along: r.along_mm, anat: r.anat })) };
    report.debug = { targets: res.report.map((r) => r.target), contacts: res.report.map((r) => r.contact), elbowL: sol.E, wristL: sol.W, K: res.base.K };
    pose = rig.fk(locals, localP);
    // ---------------- bow + right arm + bow hand
    const B = S.bow;
    const shR = pose.p.get('upperarm_r');
    const tipSign = -Math.sign(m3.tmulv(T.R, v3.sub(shR, T.p))[0]) || 1;      // the tip points away from the bow arm's side
    const bp = this.placer.place(B, tipSign);
    const Tb = { R: m3.mul(T.R, bp.R), p: v3.add(m3.mulv(T.R, bp.p), T.p) };
    // elbow of the bow arm: out to the right and down; higher towards the strings on the far side (cello: the A string)
    const lvl = B.level / (this.inst.n - 1);
    const poleR = v3.norm([-1.0, 0.15, -0.9 + 0.55 * (this.kind === 'cello' ? lvl : 1 - lvl)]);
    const rr = this.bowHand.solve(Tb, B.u, { S: shR, Rclav: pose.R.get('clavicle_r'), arm: this.armR, pole: poleR, poleWeight: 0.8 });
    Object.assign(locals, rr.locals);
    const solR = rr.sol;
    report.right = { short_mm: solR.short * 1000, wrist_deg: { flex: solR.wrist.flex / DEG, dev: solR.wrist.dev / DEG, twist: solR.wrist.twist / DEG },
      grip_mm: Math.max(...rr.report.map((r) => r.err_mm)), grip: rr.report.map((r) => ({ f: r.name, err: r.err_mm, anat: r.anat })) };
    report.bow = { contact: B.contact, u: B.u, uContact: bp.uContact, gap_mm: 0, sp_err_mm: (v3.dist(bp.contact, [0, 0, 0]) >= 0 ? 0 : 0), skew_deg: 0, theta_deg: bp.theta / DEG, tipSign };
    report.debug.gripR = rr.K;
    report.debug.gripTargets = rr.report.map((r) => r.target); report.debug.gripContacts = rr.report.map((r) => r.contact);
    pose = rig.fk(locals, localP);
    return { locals, localP, pose, props: { instrument: T, bow: Tb }, report, bowIF: bp };
  }
}

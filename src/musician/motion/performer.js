// One musician on the MetaHuman: MusicianState(t) + instrument / bow spec + body base pose -> bone locals and prop transforms
// for a frame. Order per frame: body base (torso, head, legs) -> instrument hold -> bow placement -> left hand frame -> left
// arm -> left fingers and thumb -> bow hand grip -> right arm -> right fingers -> legs against the instrument.
import { v3, m3, DEG, xf, smooth, slerpM3 } from './math.js';
import { BasePose, carry } from './body.js';
import { celloHold, CELLO_STYLE, violinHold, violinRest, blendHold, VIOLIN_STYLE } from './hold.js';
import { clearance } from './collide.js';
import { LeftHand, CELLO_LH, VIOLIN_LH } from './lefthand.js';
import { Arm, reachClavicle } from './arm.js';
import { FINGERS } from './rig.js';
import { BowPlacer, BowHand } from './bow.js';

export class Performer {
  constructor(rig, kind, specs, baseAnim, opts = {}) {
    this.rig = rig; this.kind = kind;
    this.inst = specs.instrument; this.bowGeo = specs.bowGeo; this.specs = specs;
    this.cello = kind === 'cello';
    // violin / viola: no forward lean over the instrument; the head starts neutral (the hold turns it onto the chinrest)
    this.base = new BasePose(rig, baseAnim, { frame: opts.baseFrame ?? 200, sway: opts.sway ?? 1, lean: this.cello ? 7 : 0, neutralHead: !this.cello });
    this.lh = new LeftHand(rig, this.inst, this.cello ? CELLO_LH : VIOLIN_LH, 'l');
    this.armL = new Arm(rig, 'l'); this.armR = new Arm(rig, 'r');
    this.placer = new BowPlacer(this.inst, this.bowGeo);
    this.bowHand = new BowHand(rig, this.bowGeo, kind, 'r');
    this.skin = opts.skin || null; this.cloud = opts.cloud || null;     // collision proxies (collide.js)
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

  // knees against the cello's sides: each leg turns about its hip-ankle axis (the foot stays planted) until the knee's real skin
  // (thigh + calf + knee helpers) is KNEE_CONTACT outside the cello's body surface (trousers: light contact). Computed once from
  // the base pose at t = 0. Without a skin: the inner knee landmark against the spec's body outline.
  legsToCello(T) {
    const rig = this.rig, b0 = this.base.at(0);
    const locals0 = { ...b0.R };
    const pose0 = rig.fk(locals0, { pelvis: b0.P.pelvis });
    const out = {};
    const KNEE_CONTACT = 0.004, MAX = 25;
    const body = this.cloud ? this.cloud.filter((p) => p[1] > this.inst.spec.body.end_button[1] + 0.01 && p[1] < (this.inst.spec.neck.heel_y || 0.4)) : null;
    for (const sd of ['l', 'r']) {
      const H = pose0.p.get(`thigh_${sd}`), A = pose0.p.get(`foot_${sd}`);
      const axis = v3.norm(v3.sub(A, H));
      let gap;
      if (this.skin && body) {
        const pts = this.skin.world(pose0, this.skin.of([`thigh_${sd}`, `calf_${sd}`])).filter((q) => q.p[2] > 0.25);   // above the shin's middle
        gap = (ang) => {
          const Rr = m3.axisAngle(axis, ang);
          const moved = pts.map((q) => v3.add(H, m3.mulv(Rr, v3.sub(q.p, H))));
          const c = clearance(moved, body, T, 0.06, 0.002);
          return c.n ? c.soft - KNEE_CONTACT : 0.05;
        };
      } else {
        const knee0 = carry(rig, pose0, `calf_${sd}`, rig.body.landmarks[`knee_inner_${sd}`]);
        gap = (ang) => {
          const k = v3.add(H, m3.mulv(m3.axisAngle(axis, ang), v3.sub(knee0, H)));
          const q = m3.tmulv(T.R, v3.sub(k, T.p));
          const hw = this.inst.halfBodyWidth(q[1]);
          return hw > 0 ? Math.abs(q[0]) - hw - 0.004 : 0.05;
        };
      }
      // the knee moves towards the instrument if there is a gap, away if it is inside: f(a) = gap at a degrees in that direction
      const g0 = gap(0);
      const towards = gap(2 * DEG) < g0 ? 1 : -1;
      const dir = g0 > 0 ? towards : -towards;
      const f = (a) => gap(dir * a * DEG);
      let lo = 0, hi = null;
      for (let a = 1; a <= MAX; a += 1) { if ((f(a) > 0) !== (g0 > 0)) { hi = a; break; } lo = a; }
      let mag = MAX;
      if (hi !== null) { for (let it = 0; it < 14; it++) { const m = (lo + hi) / 2; if ((f(m) > 0) === (g0 > 0)) lo = m; else hi = m; } mag = (lo + hi) / 2; }
      const ang = dir * mag;
      out[sd] = { axis, ang: ang * DEG, gap0: g0, gap: gap(ang * DEG) };
    }
    return out;
  }

  // stateAt (optional): the state function, for the measured motion leads of the bow arm (bow changes, crossings)
  frame(S, t, stateAt = null) {
    const rig = this.rig;
    const b = this.base.at(t);
    const locals = { ...b.R };
    const localP = { pelvis: b.P.pelvis };
    // torso pose (arms at their base for now)
    let pose = rig.fk(locals, localP);
    // instrument
    let T;
    const blendP = S.posture?.blend ?? 1;
    if (this.cello) {
      if (!this._hold || !this.holdStatic) {
        const p0 = this.holdStatic ? rig.fk(this.base.at(0).R, { pelvis: this.base.at(0).P.pelvis }) : pose;
        this._hold = celloHold(rig, p0, this.inst, CELLO_STYLE, { skin: this.skin, cloud: this.cloud });
      }
      T = this._hold.T;
      if (!this._legs) this._legs = this.legsToCello(T);
    } else {
      // violin / viola: the playing hold (collarbone, jaw on the chinrest, head turned onto it) and the rest position on the left
      // thigh, both from the body at t = 0; between them an arc away from the body. The head comes down onto the chinrest in the
      // last part of the rise (and leaves it first on the way down).
      if (!this._vh) {
        const p0 = rig.fk(this.base.at(0).R, { pelvis: this.base.at(0).P.pelvis });
        this._vh = violinHold(rig, p0, this.inst, VIOLIN_STYLE, { skin: this.skin, cloud: this.cloud });
        this._vrest = violinRest(rig, p0, this.inst);
        this._fwd = this._vh.head.fH;
        this._hold = { T: this._vh.T, violin: true, landmarks: null };
      }
      const hw = smooth((blendP - 0.55) / 0.45);
      if (hw > 0) {
        const nb = rig.bone('neck_01'), pb = pose.R.get(nb.parent);
        locals.neck_01 = m3.tmul(pb, m3.mul(slerpM3(m3.I(), this._vh.head.R, hw), pose.R.get('neck_01')));
        pose = rig.fk(locals, localP);
      }
      T = blendP >= 0.999 ? this._vh.T : blendHold(this._vrest, this._vh.T, blendP, this._fwd);
      this._legs = this._legs || {};
    }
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
    const report = { t, posture: blendP, hold: this.cello ? { endpin: this._hold.endpinLength, kneeGap: this._hold.kneeGap } : { violin: true, az: this._vh.az, el: this._vh.el, roll: this._vh.roll }, legs: { l: this._legs.l && this._legs.l.ang / DEG, r: this._legs.r && this._legs.r.ang / DEG } };
    // ---------------- bow placement (physics; independent of the body)
    const B = S.bow;
    let shR = pose.p.get('upperarm_r');
    const tipSign = -Math.sign(m3.tmulv(T.R, v3.sub(shR, T.p))[0]) || 1;      // the tip points away from the bow arm's side
    let bp = this.placer.place(B, tipSign);
    let Tb = { R: m3.mul(T.R, bp.R), p: v3.add(m3.mulv(T.R, bp.p), T.p) };
    if (!this.cello && blendP < 0.999) {
      // the bow in rest position: the frog over the right thigh near the knee, the tip up and forward; between rest and the
      // string an arc (blendHold) - it follows the posture blend, coming over the string as the instrument arrives
      if (!this._bowRest) {
        const p0 = rig.fk(this.base.at(0).R, { pelvis: this.base.at(0).P.pelvis });
        const fH = this._fwd, left = v3.cross([0, 0, 1], fH);
        const frog = v3.add(v3.lerp(p0.p.get('thigh_r'), p0.p.get('calf_r'), 0.72), [0, 0, 0.09]);
        const xb = v3.norm(v3.add(v3.add(v3.scale(fH, 0.80), [0, 0, 0.45]), v3.scale(left, -0.40)));     // tip forward, up and out to the right (away from the face)
        const zb = v3.norm(v3.perp(v3.scale(left, -1), xb));
        this._bowRest = { R: m3.frameXZ(xb, zb), p: frog };
      }
      Tb = blendHold(this._bowRest, Tb, smooth((blendP - 0.15) / 0.85), this._fwd);
    }
    const lvl = B.level / (this.inst.n - 1);
    // elbow of the bow arm: out to the right and down; higher towards the strings on the far side (cello: the A string)
    // bow-arm elbow: cello out to the right and down, higher towards the A string; violin / viola out to the right about the
    // hand's height, higher for the lower strings (Galamian: the elbow on the plane of the string)
    const poleFor = (l) => this.cello ? v3.norm([-1.0, 0.1, -0.35 + 0.6 * l]) : v3.norm([-1.0, 0.25, -0.45 + 0.35 * (1 - l)]);
    const poleWR = this.cello ? 0.6 : 3.0;
    const poleR = poleFor(lvl);
    if (!this.bowHand.ref) {
      // the reference grip is chosen together with a natural arm at a canonical stroke: mid-bow, between the middle strings
      const bc = this.placer.place({ u: 0.5, level: (this.inst.n - 1) / 2, sound_point: 0.1, contact: 1, lift: 0, tilt: 0.1, skew: 0 }, tipSign);
      const Tc = { R: m3.mul(T.R, bc.R), p: v3.add(m3.mulv(T.R, bc.p), T.p) };
      this.bowHand.reference({ Tb: Tc, arm: this.armR, S: shR, pole: poleFor(0.5), poleWeight: 0.6 });
    }
    if (!this.bowHand.table) {
      // the grip table over bow position x string level on the body at t = 0 (bow.js buildTable)
      const T0 = Date.now();
      const S0 = pose.p.get('upperarm_r'), Rc0 = pose.R.get('clavicle_r');
      this.bowHand.buildTable((u, level) => {
        const bc = this.placer.place({ u, level, sound_point: 0.1, contact: 1, lift: 0, tilt: 0.1, skew: 0 }, tipSign);
        return { Tb: { R: m3.mul(T.R, bc.R), p: v3.add(m3.mulv(T.R, bc.p), T.p) }, S: S0, Rclav: Rc0, arm: this.armR, pole: poleFor(level / (this.inst.n - 1)), poleWeight: poleWR };
      }, this.inst.n);
      this.tableMs = Date.now() - T0;
    }
    const wristEst = () => { const a2 = this.bowHand.adapt(B.u); const hb = this.bowHand._handBF(a2.R, a2.K); return v3.add(m3.mulv(Tb.R, hb.p), Tb.p); };   // uses the current Tb
    // ---------------- trunk takes part in the reach: when the bow hand is far (towards the tip, far strings) the upper body turns
    // the bow shoulder forward and leans a little more over the instrument (smooth in the distance, before both arms are solved)
    {
      const Wt = wristEst();
      const need = v3.dist(shR, Wt) - 0.86 * (this.armR.L1 + this.armR.L2);
      const s = need > 0 ? Math.tanh(need / 0.07) : 0;
      if (s > 0) {
        const turn = 12 * s, lean = 4 * s;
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
    // ---------------- head guard: the head stays clear of the neck / pegbox / pegs (the trunk's reach and sway move it; the cello
    // does not move). If the real head skin comes within headClear of the instrument, the neck joints tilt the head away along
    // the surface normal (shared 60 / 40 by neck_01 / neck_02), smooth in the shortfall.
    report.headClear_mm = null;
    if (this.cello && this.skin && this._hold.landmarks) {
      const up = this._hold.landmarks.upper, need = CELLO_STYLE.headClear;
      for (let it = 0; it < 3; it++) {
        const pts = this.skin.world(pose, ['head']).filter((_, i) => i % 2 === 0);
        const cl = clearance(pts, up, T, 0.04, 0.002);
        report.headClear_mm = +(cl.min * 1000).toFixed(1);
        if (!cl.worst || cl.soft >= need) break;
        const ql = m3.tmulv(T.R, v3.sub(cl.worst.p, T.p)), nb = up.nearest(ql, 0.05);
        const nW = nb ? m3.mulv(T.R, up.N[nb.i]) : v3.norm(v3.sub(pose.p.get('head'), cl.worst.p));
        const piv = pose.p.get('neck_01'), lever = v3.dist(cl.worst.p, piv);
        const ax = v3.norm(v3.cross(v3.sub(cl.worst.p, piv), nW));
        const ang = Math.min(12 * DEG, (need - cl.soft + 0.002) / Math.max(lever, 0.08));
        for (const [bn, share] of [['neck_01', 0.6], ['neck_02', 0.4]]) {
          const bb = rig.bone(bn), pb = pose.R.get(bb.parent);
          locals[bn] = m3.tmul(pb, m3.mul(m3.axisAngle(ax, ang * share), pose.R.get(bn)));
          pose = rig.fk(locals, localP);
        }
      }
    }
    // ---------------- left arm + hand
    const L = S.left;
    const Sh = pose.p.get('upperarm_l');
    // elbow: out to the side (player's left), a little forward and down from the shoulder-wrist line
    // in thumb position the elbow lifts so the forearm comes across over the board
    const wtp = this.lh.tpw(L);
    let pole = v3.norm(v3.lerp([1.0, -0.25, -0.35], this.lh.style.tpPole, wtp));      // thumb position: elbow raised and forward
    if (!this.cello) {
      // violin / viola: the elbow under the instrument, swinging further under (to the player's right) for the lower strings
      const lo = 1 - Math.min(1, Math.max(0, L.string / (this.inst.n - 1)));
      pole = v3.norm(v3.lerp([-0.15, -0.15, -1.0], [-0.75, -0.1, -0.65], lo));
    }
    const res = this.lh.solve(L, T, { S: Sh, Rclav: pose.R.get('clavicle_l'), arm: this.armL, pole, poleWeight: this.cello ? 1.2 : 4.0 });
    Object.assign(locals, res.locals);
    const sol = res.sol;
    report.left = { short_mm: sol.short * 1000, wrist_deg: { flex: sol.wrist.flex / DEG, dev: sol.wrist.dev / DEG, twist: sol.wrist.twist / DEG }, x: res.x, fingers: res.report.map((r) => ({ f: r.finger, down: r.down, role: r.role, err: r.err_mm, along: r.along_mm, anat: r.anat })) };
    report.debug = { targets: res.report.map((r) => r.target), contacts: res.report.map((r) => r.contact), elbowL: sol.E, wristL: sol.W, K: res.base.K, wristLdeg: [sol.wrist.flex / DEG, sol.wrist.dev / DEG, sol.wrist.twist / DEG] };
    pose = rig.fk(locals, localP);
    shR = pose.p.get('upperarm_r');
    // shoulder forward for reach (estimate the wrist from the grip without refinement)
    {
      const Wt = wristEst();
      const rc = reachClavicle(rig, pose, 'r', Wt, this.armR);
      if (rc.deg > 0) { locals.clavicle_r = rc.lR; pose = rig.fk(locals, localP); shR = pose.p.get('upperarm_r'); }
      report.clavR_deg = rc.deg;
    }
    // measured leads (src/train/procplay_rigs.js PP_KINDS lead, mocap): knuckles before the frog, wrist joint before them, the
    // elbow's height before a string crossing. The hand / wrist offsets are capped (finger and wrist give is a few millimetres).
    const LEAD = this.kind === 'cello' ? { hand: 0.025, wrist: 0.055, cross: 0.071 } : { hand: 0.006, wrist: 0.014, cross: 0.017 };
    const mod = { force: B.force || 0 };
    let poleUse = poleR;
    if (stateAt && B.contact > 0 && !process.env.MOTION_NOLEAD) {
      const ahead = (dt, cap) => {
        const Bx = stateAt(t + dt).bow;
        const b2 = this.placer.place({ ...Bx, skew: (Bx.skew || 0) + (report.reachSkew || 0) * DEG }, tipSign);
        const p2 = v3.add(m3.mulv(T.R, b2.p), T.p), ax = m3.mulv(Tb.R, [1, 0, 0]);
        const d = v3.scale(ax, v3.dot(v3.sub(p2, Tb.p), ax)), L = v3.len(d);          // along the stick only (fingers roll on it)
        const k = L > 1e-9 ? cap * Math.tanh(L / cap) / L : 0;
        return { R: Tb.R, p: v3.madd(Tb.p, d, k), lvl: Bx.level / (this.inst.n - 1) };
      };
      const H = ahead(LEAD.hand, 0.005), Wl = ahead(LEAD.wrist, 0.010);
      mod.TbHand = H; mod.TbWrist = Wl;
      poleUse = poleFor(stateAt(t + LEAD.cross).bow.level / (this.inst.n - 1));
      report.lead_mm = { hand: +(v3.dist(H.p, Tb.p) * 1000).toFixed(1), wrist: +(v3.dist(Wl.p, Tb.p) * 1000).toFixed(1) };
    }
    const rr = this.bowHand.solveTable(Tb, B.u, B.level, { S: shR, Rclav: pose.R.get('clavicle_r'), arm: this.armR, pole: poleUse, poleWeight: poleWR }, mod);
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

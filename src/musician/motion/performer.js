// One musician on the MetaHuman: MusicianState(t) + instrument / bow spec + body base pose -> bone locals and prop transforms
// for a frame. Order per frame: body base (torso, head, legs) -> instrument hold -> bow placement -> left hand frame -> left
// arm -> left fingers and thumb -> bow hand grip -> right arm -> right fingers -> legs against the instrument.
import { v3, m3, DEG, xf, smooth, slerpM3, lerp } from './math.js';
import { BasePose, carry } from './body.js';
import { celloHold, CELLO_STYLE, violinHold, violinRest, blendHold, VIOLIN_STYLE, VIOLIN_STYLE_BY_BODY } from './hold.js';
import { clearance } from './collide.js';
import { LeftHand, CELLO_LH, VIOLIN_LH, VIOLA_LH } from './lefthand.js';
import { Arm, reachClavicle } from './arm.js';
import { FINGERS } from './rig.js';
import { solveLin } from './chain.js';
import { BowPlacer, BowHand } from './bow.js';

const clamp01 = (v) => Math.max(0, Math.min(1, v));

export class Performer {
  constructor(rig, kind, specs, baseAnim, opts = {}) {
    this.rig = rig; this.kind = kind;
    this.inst = specs.instrument; this.bowGeo = specs.bowGeo; this.specs = specs;
    this.cello = kind === 'cello';
    // violin / viola: no forward lean over the instrument; the head starts neutral (the hold turns it onto the chinrest)
    // Body base pose (engine API, round 5): opts.basePose = any object with at(t) -> { R: {bone: rig-local 3x3}, P: { pelvis } }
    // (e.g. a BasePose following a performance's frames) and optionally ref() -> the same for the reference body the once-per-take
    // solves use (instrument holds, knees, grip table, rest bow); default ref = at(0). Without it: one seated frame of baseAnim
    // (opts.baseFrame) with synthetic breathing / sway (the demo). opts.carryHold (violin / viola): the playing hold (instrument
    // and the head's turn onto it) rides with spine_05's motion relative to the reference body (a real performance moves).
    this.base = opts.basePose || new BasePose(rig, baseAnim, { frame: opts.baseFrame ?? 200, sway: opts.sway ?? 1, lean: this.cello ? 7 : 0, neutralHead: !this.cello });
    this.carryHold = !!opts.carryHold;
    this.holdStyle = opts.holdStyle || null;        // violin / viola hold style overrides (hold.js VIOLIN_STYLE fields)
    this.lh = new LeftHand(rig, this.inst, this.cello ? CELLO_LH : kind === 'viola' ? VIOLA_LH : VIOLIN_LH, 'l');
    this.armL = new Arm(rig, 'l'); this.armR = new Arm(rig, 'r');
    this.placer = new BowPlacer(this.inst, this.bowGeo);
    this.bowHand = new BowHand(rig, this.bowGeo, kind, 'r');
    this.skin = opts.skin || null; this.cloud = opts.cloud || null;     // collision proxies (collide.js)
    if (this.cloud && !this.cello) this.lh.instCloud = this.cloud.filter((q) => q[1] > (this.inst.spec.neck?.heel_y ?? 0.13) - 0.04);   // rest position: the neck and the upper bout
    this.holdStatic = opts.holdStatic ?? true;      // the cello hold from the base pose at t = 0 (players don't move the cello)
    this._hold = null;
  }

  // the reference body (rig-local locals) of the once-per-take solves
  baseRef() { return this._ref || (this._ref = this.base.ref ? this.base.ref() : this.base.at(0)); }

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
    const rig = this.rig, b0 = this.baseRef();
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

  // The bow in rest position, derived from a relaxed hand (round 3): the forearm lies on the right thigh, the wrist neutral, the
  // hand keeps its Franco-Belgian hold (the grip at the rest's bow position), so the bow goes wherever the hold puts it. The
  // forearm's twist is chosen so the tip stands up and forward, clear of the head and the legs. (Round 2 placed the bow by a
  // fixed frame and the hand followed it: wrist 40 deg deviated + 55 deg twisted, the "pencil" pinch in the lab.)
  bowRestFromHand(uRest = 0.74, level = 0) {
    const rig = this.rig, p0 = rig.fk(this.baseRef().R, { pelvis: this.baseRef().P.pelvis });
    const fH = this._fwd, left = v3.cross([0, 0, 1], fH);
    const S = p0.p.get('upperarm_r');
    const W = v3.add(v3.lerp(p0.p.get('thigh_r'), p0.p.get('calf_r'), 0.62), [0, 0, 0.085]);      // on top of the thigh
    this._restPole = v3.norm(v3.add(v3.scale(left, -1), [0, 0, -0.6]));
    const sol = this.armR.solve(S, W, m3.I(), this._restPole, { poleWeight: 2, free: false });
    const a = this.armR, Rrest = m3.mul(sol.Rl, m3.tmul(a.la.R, a.ha.R));                         // neutral wrist on this forearm
    const fore = v3.norm(v3.sub(sol.W, sol.E));
    const ad = this.bowHand.adapt(uRest, this.bowHand.table ? this.bowHand.lookup(uRest, level).x : undefined), hb = this.bowHand._handBF(ad.R, ad.K);
    const head = p0.p.get('head');
    let best = null;
    for (let tw = -100; tw <= 100; tw += 5) {
      const Rh = m3.mul(m3.axisAngle(fore, tw * DEG), Rrest);
      const R = m3.mul(Rh, m3.T(hb.R)), p = v3.sub(sol.W, m3.mulv(R, hb.p));
      const ax = m3.mulv(R, [1, 0, 0]), tip = v3.madd(p, ax, this.bowGeo.L);
      let sc = tip[2] + 0.3 * v3.dot(v3.sub(tip, p), fH) - 0.004 * Math.abs(tw);
      sc -= 6 * Math.max(0, 0.40 - v3.dist(tip, head)) + 6 * Math.max(0, 0.30 - v3.dist(v3.lerp(p, tip, 0.5), head));
      if (tip[2] < p[2]) sc -= 2;                                                                    // never tip-down into the floor
      if (!best || sc > best.sc) best = { sc, R, p, tw };
    }
    this._bowRestInfo = { twist_deg: best.tw, wrist: W };
    { const Rh = m3.mul(best.R, hb.R); this._restArm = { W: sol.W, E: sol.E, D: m3.tmul(sol.Rl, Rh) }; }
    return { R: best.R, p: best.p };
  }

  // The trunk takes part in the bow arm's reach: when the bow hand is far (towards the tip, far strings) the upper body turns the
  // bow shoulder forward and leans a little more over the instrument, smooth in the distance. Shared by the frames and the grip
  // table (round 4: the table was built on the body without it, so at the tip of the A string its cells were solved with the
  // arm out of reach and kept a 13 mm / 60 deg off grip).
  trunkReach(locals, localP, pose, Wt) {
    const rig = this.rig, shR = pose.p.get('upperarm_r');
    const need = v3.dist(shR, Wt) - 0.86 * (this.armR.L1 + this.armR.L2);
    const s = need > 0 ? Math.tanh(need / 0.07) : 0;
    if (!(s > 0)) return { s: 0, locals, pose };
    const turn = (this.cello ? 15 : 12) * s, lean = (this.cello ? 8 : 4) * s;     // cello round 4: players lean in at the tip
    const apply = (sg) => {
      const loc = { ...locals };
      for (const bn of ['spine_03', 'spine_04', 'spine_05']) {
        const bb = rig.bone(bn), pb = pose.R.get(bb.parent);
        const Rw = m3.mul(m3.mul(m3.axisAngle([0, 0, 1], sg * turn / 3 * DEG), m3.axisAngle(m3.mulv(pose.R.get(bn), m3.tmulv(bb.R, [1, 0, 0])), lean / 3 * DEG)), pose.R.get(bn));
        loc[bn] = m3.tmul(pb, Rw);
      }
      return loc;
    };
    let best = null;
    for (const sg of [1, -1]) { const loc = apply(sg); const ps = rig.fk(loc, localP); const d = v3.dist(ps.p.get('upperarm_r'), Wt); if (!best || d < best.d) best = { d, loc, ps }; }
    return { s, locals: best.loc, pose: best.ps };
  }

  // Independent check of the final bow against the strings (round 3; the hands lab's BowContact camera made the bow look as if
  // it sat on the bridge): the hair's string-facing surface line (the touching ribbon edge) against each played string's axis.
  // gap_mm = hair surface to string surface at the crossing (0 = touching, - = pressing in); bridge_mm = the crossing's distance
  // from the bridge along the string (+ = fingerboard side); sp_err_mm = bridge_mm - the planned sounding point (sound_point x L).
  bowCheck(T, Tb, B, bp) {
    if (!(B.contact > 0.99)) return { gap_mm: null, sp_err_mm: null, bridge_mm: null };
    const R = m3.tmul(T.R, Tb.R), P = m3.tmulv(T.R, v3.sub(Tb.p, T.p));
    const hx = m3.mulv(R, [1, 0, 0]), h0 = v3.add(P, m3.mulv(R, [0, bp.ribbonEdge || 0, -(this.bowGeo.thickness || 0) / 2]));
    const lv = Math.max(0, Math.min(this.inst.n - 1, B.level));
    const played = Math.abs(lv - Math.round(lv)) < 0.25 ? [Math.round(lv)] : [Math.floor(lv), Math.ceil(lv)];
    let gap = -Infinity, br = Infinity, sp = 0;
    for (const i of played) {
      const st = this.inst._str(i), d = st.dir, w0 = v3.sub(h0, st.bridge);
      const a = v3.dot(hx, hx), b = v3.dot(hx, d), c = v3.dot(d, d), dd = v3.dot(hx, w0), e = v3.dot(d, w0), den = a * c - b * b;
      const sh = den > 1e-12 ? (b * e - c * dd) / den : 0, ss = den > 1e-12 ? (a * e - b * dd) / den : e / c;
      const ph = v3.madd(h0, hx, sh), ps = v3.madd(st.bridge, d, ss);
      const g = v3.dist(ph, ps) - st.radius;
      gap = Math.max(gap, g); br = Math.min(br, ss);
      const err = ss - Math.max(0.02, Math.min(0.45, B.sound_point)) * this.inst._str(lv).L;
      if (Math.abs(err) >= Math.abs(sp)) sp = err;
    }
    return { gap_mm: +(gap * 1000).toFixed(3), bridge_mm: +(br * 1000).toFixed(2), sp_err_mm: +(sp * 1000).toFixed(2) };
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
        const p0 = this.holdStatic ? rig.fk(this.baseRef().R, { pelvis: this.baseRef().P.pelvis }) : pose;
        this._hold = celloHold(rig, p0, this.inst, CELLO_STYLE, { skin: this.skin, cloud: this.cloud });
      }
      T = this._hold.T;
      if (!this._legs) this._legs = this.legsToCello(T);
    } else {
      // violin / viola: the playing hold (collarbone, jaw on the chinrest, head turned onto it) and the rest position on the left
      // thigh, both from the body at t = 0; between them an arc away from the body. The head comes down onto the chinrest in the
      // last part of the rise (and leaves it first on the way down).
      if (!this._vh) {
        const p0 = rig.fk(this.baseRef().R, { pelvis: this.baseRef().P.pelvis });
        this._vh = violinHold(rig, p0, this.inst, { ...VIOLIN_STYLE, ...(VIOLIN_STYLE_BY_BODY[rig.json.character] || {}), ...(this.holdStyle || {}) }, { skin: this.skin, cloud: this.cloud });
        this._vrest = violinRest(rig, p0, this.inst);
        this._fwd = this._vh.head.fH;
        this._hold = { T: this._vh.T, violin: true, landmarks: null };
      }
      // carried hold (opts.carryHold): world motion D of spine_05 since the reference body; the hold and the head's turn ride with it
      let D = null;
      if (this.carryHold) {
        if (!this._chestRefW) { const p0 = rig.fk(this.baseRef().R, { pelvis: this.baseRef().P.pelvis }); this._chestRefW = { R: p0.R.get('spine_05'), p: p0.p.get('spine_05') }; }
        const R = m3.mul(pose.R.get('spine_05'), m3.T(this._chestRefW.R));
        D = { R, p: v3.sub(pose.p.get('spine_05'), m3.mulv(R, this._chestRefW.p)) };
      }
      const carryT = (X) => (D ? { R: m3.mul(D.R, X.R), p: v3.add(m3.mulv(D.R, X.p), D.p) } : X);
      const headR = D ? m3.mul(m3.mul(D.R, this._vh.head.R), m3.T(D.R)) : this._vh.head.R;
      const hw = smooth((blendP - 0.55) / 0.45);
      if (hw > 0) {
        const nb = rig.bone('neck_01'), pb = pose.R.get(nb.parent);
        locals.neck_01 = m3.tmul(pb, m3.mul(slerpM3(m3.I(), headR, hw), pose.R.get('neck_01')));
        pose = rig.fk(locals, localP);
      }
      const Tplay = carryT(this._vh.T);
      T = blendP >= 0.999 ? Tplay : blendHold(carryT(this._vrest), Tplay, blendP, this._fwd);
      this._Tplay = Tplay; this._Trest = carryT(this._vrest);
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
    // the tip points away from the bow arm's side, judged on the PLAYING hold (the violin in rest / on the way there turns over: the
    // sign flipped mid-transition and reversed the bow)
    const Tsg = this._vh ? (this._Tplay || this._vh.T) : T;
    const tipSign = this._tipSign ?? (this._tipSign = -Math.sign(m3.tmulv(Tsg.R, v3.sub(shR, Tsg.p))[0]) || 1);
    let bp = this.placer.place(B, tipSign);
    let Tb = { R: m3.mul(T.R, bp.R), p: v3.add(m3.mulv(T.R, bp.p), T.p) }, TbPlay = null;
    const lvl = B.level / (this.inst.n - 1);
    // elbow of the bow arm: out to the right and down; higher towards the strings on the far side (cello: the A string)
    // bow-arm elbow: cello out to the right and down, higher towards the A string; violin / viola out to the right about the
    // hand's height, higher for the lower strings (Galamian: the elbow on the plane of the string)
    // violin / viola: z of the elbow pole per level, weight (round 4 tried lower / stiffer poles: the elbow came down 2-5 cm but
    // the wrist flexed 40-50 deg at the tip; kept)
    const VP = (process.env.VPOLE || '-0.45,0.35,1.2').split(',').map(Number);
    const poleFor = (l) => this.cello ? v3.norm([-1.0, 0.1, -0.35 + 0.6 * l]) : v3.norm([-1.0, 0.25, VP[0] + VP[1] * (1 - l)]);
    const poleWR = this.cello ? 0.6 : VP[2];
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
        const Tbc = { R: m3.mul(T.R, bc.R), p: v3.add(m3.mulv(T.R, bc.p), T.p) };
        let S1 = S0, Rc1 = Rc0;
        if (!process.env.MOTION_TABLE_NOREACH) {
          // the same trunk turn and shoulder protraction the frames will use at this bow place
          const a2 = this.bowHand.adapt(u), hb = this.bowHand._handBF(a2.R, a2.K), Wt = v3.add(m3.mulv(Tbc.R, hb.p), Tbc.p);
          const tr = this.trunkReach(locals, localP, pose, Wt);
          let ps = tr.pose;
          const rc = reachClavicle(rig, ps, 'r', Wt, this.armR);
          if (rc.deg > 0) ps = rig.fk({ ...tr.locals, clavicle_r: rc.lR }, localP);
          S1 = ps.p.get('upperarm_r'); Rc1 = ps.R.get('clavicle_r');
        }
        return { Tb: Tbc, S: S1, Rclav: Rc1, arm: this.armR, pole: poleFor(level / (this.inst.n - 1)), poleWeight: poleWR };
      }, this.inst.n);
      this.tableMs = Date.now() - T0;
    }
    if (!this.cello && blendP < 0.999) {
      // the bow in rest position: the forearm on the right thigh, the hand in its hold (bowRestFromHand); between rest and the
      // string an arc (blendHold) - it follows the posture blend, coming over the string as the instrument arrives
      if (!this._bowRest) {
        // round 8: from a fixed bow place (the brain's rest u, the lowest level), not from the bow state of whichever rest the engine
        // meets first - that made the rest pose depend on where a bake started (windows vs the whole take: 60-128 deg at 26-29 s)
        this._bowRest = process.env.BOW_REST_FIRST ? this.bowRestFromHand(B.u, B.level) : this.bowRestFromHand(0.74, 0);
      }
      this._kRest = smooth((blendP - 0.15) / 0.85);
      TbPlay = Tb;
      Tb = blendHold(this._bowRest, Tb, this._kRest, this._fwd);       // estimate only (trunk / shoulder reach); the arm path below
    }
    const wristEst = () => { const a2 = this.bowHand.adapt(B.u); const hb = this.bowHand._handBF(a2.R, a2.K); return v3.add(m3.mulv(Tb.R, hb.p), Tb.p); };   // uses the current Tb
    // ---------------- trunk takes part in the reach: when the bow hand is far (towards the tip, far strings) the upper body turns
    // the bow shoulder forward and leans a little more over the instrument (smooth in the distance, before both arms are solved)
    {
      const tr = this.trunkReach(locals, localP, pose, wristEst());
      if (tr.s > 0) { Object.assign(locals, tr.locals); pose = tr.pose; shR = pose.p.get('upperarm_r'); }
      const s = tr.s;
      report.trunkReach = s;
      // (round 1-2 let the bow off square by up to 10 deg where cellist_C's short arms could not reach; dropped in round 3 with
      // the rebuilt body E: the bow stays square to the string + the planned skew)
      report.reachSkew = 0;
    }
    // ---------------- the cello rocks with the player (round 4): its back rests on the chest and its endpin on the floor, so when the
    // trunk sways or leans in / turns for the tip, the instrument turns about the endpin tip with the chest contact (the hold
    // solved at t = 0 stays the reference). Without this the chest went up to 15 mm into the static cello's back in the tip
    // passages, and any lean towards the tip made it worse.
    if (this.cello && !process.env.MOTION_CELLO_STATIC) {
      const L0 = rig.body.landmarks, chestPt = (ps) => {
        const st = carry(rig, ps, 'spine_05', L0.sternum);
        const fw = v3.norm(m3.mulv(ps.R.get('spine_05'), m3.tmulv(rig.bone('spine_05').R, [0, -1, 0])));
        return v3.madd(st, fw, CELLO_STYLE.chestGap);
      };
      if (!this._chest0) { const p0 = rig.fk(this.baseRef().R, { pelvis: this.baseRef().P.pelvis }); this._chest0 = chestPt(p0); this._pinW = v3.add(m3.mulv(T.R, this._hold.endpinTipIF), T.p); }
      const c1 = chestPt(pose), E = this._pinW;
      const Rd = m3.between(v3.sub(this._chest0, E), v3.sub(c1, E));
      T = { R: m3.mul(Rd, this._hold.T.R), p: v3.add(E, m3.mulv(Rd, v3.sub(this._hold.T.p, E))) };
      report.celloRock_deg = +(m3.angle(Rd, m3.I()) / DEG).toFixed(2);
      bp = this.placer.place(B, tipSign);
      Tb = { R: m3.mul(T.R, bp.R), p: v3.add(m3.mulv(T.R, bp.p), T.p) };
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
    let L = S.left;
    // round 6: the cello thumb anticipates the move into thumb position (the brain's slide rises in 3-4 frames; the thumb swung 40
    // deg per frame round the board's edge): the motion's slide is the larger of the brain's and its mean over the next 0.25 s, so it
    // starts earlier and still arrives when the brain's does (the way out keeps the brain's timing)
    if (this.cello && stateAt && L && !process.env.MOTION_NOTPANT) {
      let m = 0, stop = null, down = 0; const TPA = +(process.env.TP_ANT ?? 0.25);
      for (let k2 = 1; k2 <= 6; k2++) { const th = stateAt(t + TPA * k2 / 6).left?.thumb; const sl = th?.stop ? clamp01(th.slide ?? (th.mode === 'thumbpos' ? 1 : 0)) : 0; m += sl; if (th?.stop && !stop) { stop = th.stop; down = th.down ?? 0; } }
      m /= 6;
      const cur = L.thumb?.stop ? clamp01(L.thumb.slide ?? (L.thumb.mode === 'thumbpos' ? 1 : 0)) : 0;
      if (m > cur + 1e-3 && stop) L = { ...L, thumb: { ...(L.thumb || {}), stop: L.thumb?.stop || stop, slide: m, down: L.thumb?.stop ? L.thumb.down : Math.min(down, 0.5) } };
      // leaving: it starts earlier the same way (slide = the smaller of the brain's and the mean ahead), on the stop it holds now
      else if (m < cur - 1e-3 && L.thumb?.stop) { const sl = Math.max(m, cur - 0.18); L = { ...L, thumb: { ...L.thumb, slide: sl, down: Math.min(L.thumb.down ?? 0, sl) } }; }
    }
    const Sh = pose.p.get('upperarm_l');
    // elbow: out to the side (player's left), a little forward and down from the shoulder-wrist line
    // in thumb position the elbow lifts so the forearm comes across over the board
    const lPoleFor = (L) => {
    const wtp = this.lh.tpw(L);
    let pole = v3.norm(v3.lerp([1.0, -0.25, -0.35], this.lh.style.tpPole, wtp));      // thumb position: elbow raised and forward
    if (!this.cello) {
      // violin / viola: the elbow under the instrument, swinging further under (to the player's right) for the lower strings
      const lo = 1 - Math.min(1, Math.max(0, L.string / (this.inst.n - 1)));
      pole = v3.norm(v3.lerp([-0.15, -0.15, -1.0], [-0.75, -0.1, -0.65], lo));
      // round 7: in high positions the elbow swings further under the instrument towards the player's right, so the forearm comes
      // from the treble side and the hand can go over the shoulder (Galamian; Flesch) instead of curling beside the neck
      const HP = this.lh.style.highPole;
      if (HP && L.pos > HP.from) { const k = smooth(clamp01((L.pos - HP.from) / (HP.to - HP.from))) * (1 - lo * (HP.loStr ?? 0.5)); pole = v3.norm(v3.lerp(pole, HP.dir, k)); }
    }
    return pole;
    };
    const pole = lPoleFor(L);
    if (this.cloud && !this._bodyCloud) {
      // the instrument's BODY (ribs, plates, below the neck heel) without the fingerboard's overhang and the space under it: the
      // fingers and knuckles work right above the board (round 3's first version included it and pushed the violin hand off the
      // stops)
      const inst = this.inst, hy = inst.spec.neck.heel_y, fb = inst.fb;
      this._bodyCloud = this.cloud.filter((q) => {
        if (q[1] >= hy - 0.005) return false;
        if (q[1] > fb.end_y - 0.003 && Math.abs(q[0]) < inst.boardHalfWidth(Math.min(q[1], fb.nut_y)) + 0.004 && q[2] > inst.boardZ(0, q[1]) - 0.035) return false;
        return true;
      });
    }
    const res = this.lh.solve(L, T, { S: Sh, Rclav: pose.R.get('clavicle_l'), arm: this.armL, pole, poleFor: lPoleFor, Tplay: this.cello ? T : this._Tplay, Trest: this.cello ? null : this._Trest, fwd: this._fwd, blendP, poleWeight: this.cello ? 1.2 : 4.0, bodyCloud: this._bodyCloud, rest: this.cello ? 0 : 1 - smooth(blendP) });
    Object.assign(locals, res.locals);
    const sol = res.sol;
    report.left = { pos: L.pos, hiW: this.lh._hiW || 0, knuckles: this.lh._knuck ? this.lh._knuck.map((q) => [+(q.h * 1000).toFixed(1), +(q.out * 1000).toFixed(1)]) : null, heel_mm:res.heel === null || res.heel === undefined ? null : +(res.heel * 1000).toFixed(1), short_mm: sol.short * 1000, wrist_deg: { flex: sol.wrist.flex / DEG, dev: sol.wrist.dev / DEG, twist: sol.wrist.twist / DEG }, x: res.x, fingers: res.report.map((r) => ({ f: r.finger, down: r.down, role: r.role, err: r.err_mm, along: r.along_mm, anat: r.anat, cross: r.cross_mm, sepPen: r.sep_pen_mm, ovl: r.ovl_mm, cft: r.cft_mm, appr: r.appr_deg, apprT: r.appr_target, flat: r.flat, ntc: r.ntc_mm, yielded: r.yielded, inst: r.inst_mm })) };
    report.debug = { hook_mm: res.report.find((q) => q.finger === 0)?.hook_mm, heel_mm: report.left.heel_mm, heelDbg: this.lh._heelDbg, targets: res.report.map((r) => r.target), contacts: res.report.map((r) => r.contact), elbowL: sol.E, wristL: sol.W, K: res.base.K, wristLdeg: [sol.wrist.flex / DEG, sol.wrist.dev / DEG, sol.wrist.twist / DEG] };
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
    const ctxR = { S: shR, Rclav: pose.R.get('clavicle_r'), arm: this.armR, pole: poleUse, poleWeight: poleWR,
      // round 8: in rest / the rise (TbPlay) the playing arm is solved without the previous frame's swivel: it is not shown there, and
      // carrying it through the rest made the rise depend on where the bake started
      phi0: this._phiR && Math.abs(t - this._phiR.t) < 0.1 && !(TbPlay && !process.env.BOW_REST_PHI0) ? this._phiR.phi : null,
      dx0: this._phiR && Math.abs(t - this._phiR.t) < 0.1 ? this._phiR.dx : null };
    let rr = this.bowHand.solveTable(TbPlay || Tb, B.u, B.level, ctxR, TbPlay ? { force: 0 } : mod);
    this._phiR = { t, phi: rr.sol.phi, dx: TbPlay ? null : this.bowHand.lastDx };
    // ---------------- pizzicato (round 4; right.* from the brain): the bow is carried in the hand with its frog over the end of
    // the fingerboard above the plucked string and its tip turned up out of the way; the plucking finger's real pad goes to
    // the pluck point (reach: 0 = hovering 15 mm above .. 1 = on the string; pull: the string drawn sideways by depth at the
    // release); violin / viola: the thumb leaves the frog and braces on the fingerboard's treble corner (the bow then rests in
    // the other fingers). Arco <-> pizz follows right.blend: the wrist on an arc lifted away from the strings, the hand's
    // rotation slerped, the bow carried by the hand.
    // round 5: the hand anticipates the arco -> pizz switch (the brain's blend rises in ~0.1 s; the fingers popped): the motion's
    // blend is the larger of the brain's and its mean over the next 0.2 s, so it starts earlier and still arrives exactly when the
    // brain's does (the exit keeps the brain's timing)
    const pzRaw = (St) => (St?.right && !process.env.MOTION_NOPIZZ ? St.right.blend || 0 : 0);
    let pzb = pzRaw(S);
    if (stateAt) { let m = 0; for (let k2 = 1; k2 <= 6; k2++) m += pzRaw(stateAt(t + 0.2 * k2 / 6)); pzb = Math.max(pzb, m / 6); }
    const RT0 = S.right, RT = RT0 && pzb > 0.001 && !(RT0.blend > 0.001) && stateAt ? (() => { for (let k2 = 1; k2 <= 6; k2++) { const R2 = stateAt(t + 0.2 * k2 / 6).right; if (R2 && R2.blend > 0.001) return { ...R2, pluck: R2.pluck ? { ...R2.pluck, reach: 0, pull: 0 } : R2.pluck }; } return RT0; })() : RT0;
    const pzk = RT && pzb > 0.001 && !TbPlay ? smooth(pzb) : 0;
    report.pizz = pzk;
    let pizzFix = null;
    if (pzk > 0) {
      const n1 = this.inst.n - 1, pl = RT.pluck || { finger: 1, string: B.level, sound_point: 0.21, reach: 0, pull: 0, depth: 0.004, anchor: 'none' };
      const lvP = Math.max(0, Math.min(n1, pl.string));
      const bz = this.placer.place({ u: 0, level: lvP, sound_point: Math.max(0.05, pl.sound_point - 0.05), contact: 0, lift: 0.04, tilt: 0, skew: 0 }, tipSign);
      let TbZ = { R: m3.mul(T.R, bz.R), p: v3.add(m3.mulv(T.R, bz.p), T.p) };
      { // the tip turned up 35 deg about the string direction through the frog
        const ax = m3.mulv(T.R, [0, 1, 0]);
        const UPD = +(process.env.PZ_UP ?? 0);
        let Ru = m3.axisAngle(ax, UPD * DEG);
        if (m3.mulv(m3.mul(Ru, TbZ.R), [1, 0, 0])[2] < m3.mulv(m3.mul(m3.axisAngle(ax, -UPD * DEG), TbZ.R), [1, 0, 0])[2]) Ru = m3.axisAngle(ax, -UPD * DEG);
        TbZ = { R: m3.mul(Ru, TbZ.R), p: TbZ.p };
      }
      const bh = this.bowHand, fi = pl.finger === 2 ? 'middle' : 'index', ch = bh.chains[fi];
      const z0 = bh.solveTable(TbZ, 0, lvP, { ...ctxR, phi0: null, dx0: null }, { force: 0 });
      // the pluck point on the string (IF): sound_point x the open string from the bridge, above it by the reach, drawn sideways
      const st = this.inst._str(lvP), Pif = this.inst.stringPoint(lvP, pl.sound_point * st.L);
      const nI = this.inst.boardNormal(Pif[0], Pif[1]), across = v3.norm(v3.perp([this.inst.trebleSign, 0, 0], nI));
      const Pt = v3.add(m3.mulv(T.R, v3.add(Pif, v3.add(v3.scale(nI, st.radius + 0.004 + (1 - (pl.reach || 0)) * 0.015), v3.scale(across, -(pl.pull || 0) * (pl.depth || 0))))), T.p);
      const nW = m3.mulv(T.R, nI);
      const thPl = ch.fromAnat({ mcpFlex: 40, mcpAbd: 0, pipFlex: 35, dipFlex: 15 });
      const sp0 = ch.support(ch.fk(bh.metaFrom({ R: z0.Rh, p: z0.sol.W }, fi), thPl)[2], ch.seg3, v3.neg(nW));
      const d = v3.sub(Pt, sp0);
      let Wp = v3.add(z0.sol.W, d), Rp = z0.Rh;
      let Cw = null;
      if (pl.anchor === 'board_corner') {
        const fb = this.inst.fb, yC = fb.end_y + 0.004, xC = this.inst.trebleSign * (this.inst.boardHalfWidth(yC) - 0.002);
        Cw = v3.add(m3.mulv(T.R, [xC, yC, this.inst.boardZ(xC, yC)]), T.p);
      }
      const thA = bh.chains.thumb.fromAnat({ cmcFlex: 15, cmcAbd: 30, mcpFlex: 15, ipFlex: 15, cmcRoll: 0 });
      // round 6 (lab m7c): violin / viola pizz - the elbow stays low and out to the right, the hand comes to the end of the board
      // from below / outside; the bow-arm pole had put the elbow 26-30 cm above the shoulder and the forearm across the face.
      // round 7: the pole further out to the right and less down, the elbow no higher than the shoulder - the forearm comes in from
      // the side, more horizontal, instead of rising in front of the face from a low elbow
      const pzArm = !this.cello && !process.env.PZ_OLDARM;
      const polePz = pzArm ? v3.norm(process.env.PZ_POLE ? JSON.parse(process.env.PZ_POLE) : [-0.85, 0.1, -0.45]) : poleUse, poleWPz = pzArm ? Math.max(poleWR, 3) : poleWR;
      const headC = v3.add(pose.p.get('head'), [0, -0.02, 0.08]), shZ = shR[2];
      const segD = (q, a2, b2) => { const ab = v3.sub(b2, a2); const u2 = Math.max(0, Math.min(1, v3.dot(v3.sub(q, a2), ab) / v3.dot(ab, ab))); return v3.dist(q, v3.madd(a2, ab, u2)); };
      // round 7 (coordinator: in pizz the carried bow lay along the violin's neck, the plucking hand in front of the chin): violin / viola
      // - the bow, carried rigidly in the hand, points its tip up and not along the neck towards the scroll; the hand's knuckles stay
      // PZ_CHIN m away from the face above the chinrest
      const bowLoc = m3.tmulv(z0.Rh, m3.mulv(TbZ.R, [1, 0, 0])), neckW = m3.mulv(T.R, [0, 1, 0]);
      const chinRest = this.inst.spec.body?.chinrest, chinW = pzArm && chinRest ? v3.add(m3.mulv(T.R, v3.add(chinRest, [0, 0, 0.04])), T.p) : null;
      const PZB = { neck: +(process.env.PZ_BN ?? -0.1), up: +(process.env.PZ_BZ ?? 0.6), chin: +(process.env.PZ_CHIN ?? 0.11) };
      const pzLook = (R, hand) => {
        if (!pzArm || process.env.PZ_NOLOOK) return [0, 0, 0];
        const bw = m3.mulv(R, bowLoc), mc = bh.metaFrom(hand, fi).p;
        return [Math.max(0, v3.dot(bw, neckW) - PZB.neck) / 0.1, Math.max(0, PZB.up - bw[2]) / 0.15, chinW ? Math.max(0, PZB.chin - v3.dist(mc, chinW)) / 0.01 : 0];
      };
      const armTerms = (so) => pzArm ? [Math.max(0, so.E[2] - (shZ + (+(process.env.PZ_EZ ?? 0.0)))) / 0.02, Math.max(0, (+(process.env.PZ_HC ?? 0.17)) - segD(headC, so.E, so.W)) / 0.01] : [0, 0];
      const prevPz = this._pz && Math.abs(t - this._pz.t) < 0.1 ? this._pz : null;
      if (prevPz) {
        // continuing pizz: start from the previous frame's hand, carried with the pluck point (no new discrete turn search)
        Wp = v3.add(prevPz.W, v3.sub(Pt, prevPz.Pt)); Rp = prevPz.R;
      } else {
        // the hand (with the bow) turns about the plucking finger's pad so the forearm is not over-supinated (the frog grip
        // carried to the fingerboard end left it 95-130 deg supinated): pick the turn about the forearm axis with the most
        // natural twist (near the bow hold's -50 deg)
        const fa = v3.norm(v3.sub(z0.sol.W, z0.sol.E));
        // violin / viola: the thumb's anchor on the board corner counts too (its tip with a braced posture)
        let best = null;
        for (let a = -90; a <= 90; a += 5) {
          const Rr = m3.axisAngle(fa, a * DEG), R2 = m3.mul(Rr, Rp), W2 = v3.add(Pt, m3.mulv(Rr, v3.sub(Wp, Pt)));
          const so = this.armR.solve(shR, W2, R2, polePz, { ...this.bowHand.armSd, poleWeight: poleWPz, coarse: true });
          let c = armTerms(so).reduce((q2, v) => q2 + v * v, 0) + pzLook(R2, { R: R2, p: so.W }).reduce((q2, v) => q2 + v * v, 0) + ((so.wrist.twist / DEG + 50) / 25) ** 2 + (so.wrist.flex / (25 * DEG)) ** 2 + (so.wrist.dev / (20 * DEG)) ** 2 + (so.short * 1000 / 3) ** 2 + (a / 60) ** 2;
          if (Cw) { const tc = bh.chains.thumb, tip = tc.support(tc.fk({ R: R2, p: W2 }, thA)[2], tc.seg3, v3.neg(nW)); c += (v3.dist(tip, Cw) / 0.012) ** 2; }
          if (!best || c < best.c) best = { c, R2, W2, a };
        }
        Rp = best.R2; Wp = best.W2; report.pizzTurn = best.a;
      }
      {
        // round 5: a 6-DOF hand solve around that start with both contacts - the plucking pad on the pluck point and (violin /
        // viola) the thumb braced on the board's corner - the wrist and forearm twist comfortable, near the start (temporal
        // coherence). The turn-only placement left the violin's pad 13 mm and the thumb 9-18 mm off and popped between turn steps.
        const tc = bh.chains.thumb, W0 = Wp, R0 = Rp;
        const padRes = (fk) => v3.sub(ch.support(fk[2], ch.seg3, v3.neg(nW)), Pt);
        const thRes = (fk) => v3.sub(tc.support(fk[2], tc.seg3, v3.neg(nW)), Cw);
        const evalX = (x, it = 6) => {
          const rv = x.slice(3, 6), ang = v3.len(rv), R = ang > 1e-12 ? m3.mul(m3.axisAngle(rv, ang), R0) : R0;
          const so = this.armR.solve(shR, v3.add(W0, x.slice(0, 3)), R, polePz, { ...this.bowHand.armSd, poleWeight: poleWPz, coarse: true });
          const hand = { R, p: so.W };
          const fs1 = ch.solve(bh.metaFrom(hand, fi), thPl, (fk, th) => { const r = padRes(fk).map((v) => v * 2000); for (let j = 0; j < th.length; j++) r.push((th[j] - thPl[j]) * 0.15); return r; }, it);
          const r = padRes(ch.fk(bh.metaFrom(hand, fi), fs1.th)).map((v) => v / 0.0005);
          for (let j = 0; j < 4; j++) r.push((fs1.th[j] - thPl[j]) / (25 * DEG));
          if (Cw) { const ts1 = tc.solve(hand, thA, (fk, th) => { const rr2 = thRes(fk).map((v) => v * 2000); for (let j = 0; j < th.length; j++) rr2.push((th[j] - thA[j]) * 0.15); return rr2; }, it); r.push(...thRes(tc.fk(hand, ts1.th)).map((v) => v / 0.001)); }
          r.push((so.wrist.twist / DEG + 50) / 25, so.wrist.flex / (25 * DEG), so.wrist.dev / (20 * DEG), so.short * 1000 / 2);
          r.push(...armTerms(so), ...pzLook(R, hand));
          r.push(...x.slice(0, 3).map((v) => v / (prevPz ? 0.006 : 0.04)), ...rv.map((v) => v / ((prevPz ? 6 : 35) * DEG)));
          return { r, R, W: so.W };
        };
        let x = [0, 0, 0, 0, 0, 0], cur = evalX(x), e = cur.r.reduce((a2, b2) => a2 + b2 * b2, 0);
        for (let it = 0; it < (prevPz ? 4 : 8); it++) {
          const J = [];
          for (let j = 0; j < 6; j++) { const x2 = x.slice(); x2[j] += j < 3 ? 0.0005 : 0.008; J.push(evalX(x2).r.map((v, i) => (v - cur.r[i]) / (j < 3 ? 0.0005 : 0.008))); }
          const A = J.map((a2) => J.map((b2) => a2.reduce((s2, v, i) => s2 + v * b2[i], 0)));
          for (let q = 0; q < 6; q++) A[q][q] += 1e-3 + A[q][q] * 0.05;
          const g = J.map((a2) => -a2.reduce((s2, v, i) => s2 + v * cur.r[i], 0));
          const dx = solveLin(A, g);
          if (!dx) break;
          let ok = false, step = 1;
          for (let ls = 0; ls < 4; ls++) { const x2 = x.map((v, i) => v + dx[i] * step); const c2 = evalX(x2), e2 = c2.r.reduce((a2, b2) => a2 + b2 * b2, 0); if (e2 < e) { x = x2; cur = c2; e = e2; ok = true; break; } step *= 0.5; }
          if (!ok) break;
        }
        Wp = cur.W; Rp = cur.R;
        this._pz = { t, W: Wp, R: Rp, Pt };
      }
      // blend from the arco hand: wrist on an arc lifted along the board normal, rotation slerped
      const Wa = rr.sol.W, Ra = rr.Rh, k = pzk;
      const lift = v3.scale(nW, 0.06);
      const b0 = v3.add(v3.lerp(Wa, Wp, 0.33), lift), c0 = v3.add(v3.lerp(Wa, Wp, 0.66), v3.scale(lift, 0.8)), mu = 1 - k;
      const W = [0, 1, 2].map((i) => mu * mu * mu * Wa[i] + 3 * mu * mu * k * b0[i] + 3 * mu * k * k * c0[i] + k * k * k * Wp[i]);
      const Rh = slerpM3(Ra, Rp, k);
      const sol = this.armR.solve(shR, W, Rh, pzArm ? v3.norm(v3.lerp(poleUse, polePz, k)) : poleUse, { ...bh.armSd, poleWeight: pzArm ? lerp(poleWR, poleWPz, k) : poleWR });
      const uB = B.u * (1 - k), lvB = B.level + (lvP - B.level) * k;
      rr = bh.holdFromHand({ R: Rh, p: sol.W }, sol, uB, lvB, ctxR);
      Tb = rr.Tb;
      bp = { ...bp, R: m3.tmul(T.R, Tb.R), p: m3.tmulv(T.R, v3.sub(Tb.p, T.p)) };
      // the plucking finger to the pluck point, the violin thumb to the board corner (blended by k from the grip)
      const handW = { R: Rh, p: sol.W };
      const fixF = (name, parent, target, nrm, pref) => {
        const c2 = bh.chains[name];
        const th0 = rr.th?.[name] || pref;
        const start = this._pzTh?.[name] && this._pz && Math.abs(t - this._pz.t) < 0.1 ? this._pzTh[name] : pref;
        const sol2 = c2.solve(parent, start, (fk, th) => { const r = v3.sub(c2.support(fk[2], c2.seg3, v3.neg(nrm)), target).map((v) => v * 2000); for (let j = 0; j < th.length; j++) r.push((th[j] - pref[j]) * 0.15); return r; }, 20);
        (this._pzTh = this._pzTh || {})[name] = sol2.th;
        const th = th0.map((v, j) => v + (sol2.th[j] - v) * k);
        const lr = c2.locals(th); const out = {}; c2.c.names.forEach((nm, j) => { out[nm] = lr[j]; });
        return { out, err: v3.dist(c2.support(c2.fk(parent, sol2.th)[2], c2.seg3, v3.neg(nrm)), target) * 1000 };
      };
      const fp = fixF(fi, bh.metaFrom(handW, fi), Pt, nW, thPl);
      Object.assign(rr.locals, fp.out);
      pizzFix = { pluck_err_mm: +fp.err.toFixed(2), reach: pl.reach, finger: fi, k: +k.toFixed(3) };
      if (pl.anchor === 'board_corner') {
        const fb = this.inst.fb, yC = fb.end_y + 0.004, xC = this.inst.trebleSign * (this.inst.boardHalfWidth(yC) - 0.002);
        const Cw = v3.add(m3.mulv(T.R, [xC, yC, this.inst.boardZ(xC, yC)]), T.p);
        const tp = fixF('thumb', handW, Cw, nW, bh.chains.thumb.fromAnat({ cmcFlex: 15, cmcAbd: 30, mcpFlex: 15, ipFlex: 15, cmcRoll: 0 }));
        Object.assign(rr.locals, tp.out);
        pizzFix.thumb_anchor_err_mm = +tp.err.toFixed(2);
      }
    }
    report.pizzFix = pizzFix; report.debug.pizz = pizzFix;
    if (TbPlay) {
      // rest <-> play (round 3): interpolated in ARM space - the wrist on an arc lifted forward / up, the elbow's direction, and the
      // hand's rotation relative to the forearm (small at both ends) - and the bow follows the hand. Slerping the bow itself made
      // the rigidly held hand turn ~180 deg against the forearm in 0.2 s.
      const k = this._kRest, Rr = this._restArm, arm = this.armR;
      const Wp = rr.sol.W, Ep = rr.sol.E, Dp = m3.tmul(rr.sol.Rl, rr.Rh);
      const lift = v3.add(v3.scale(this._fwd, 0.08), [0, 0, 0.05]);
      const a0 = Rr.W, d0 = Wp, b0 = v3.add(v3.lerp(a0, d0, 0.33), lift), c0 = v3.add(v3.lerp(a0, d0, 0.66), v3.scale(lift, 0.8)), mu = 1 - k;
      const W = [0, 1, 2].map((i) => mu * mu * mu * a0[i] + 3 * mu * mu * k * b0[i] + 3 * mu * k * k * c0[i] + k * k * k * d0[i]);
      const elbowDir = (E, Wx) => v3.norm(v3.perp(v3.sub(E, shR), v3.sub(Wx, shR)));
      const pole = v3.norm(v3.lerp(elbowDir(Rr.E, Rr.W), elbowDir(Ep, Wp), k));
      const sol = arm.solve(shR, W, m3.I(), pole, { free: false });
      // the hand turns near the thigh (late on the way down, early on the way up), not at the height of the face
      const kRot = 1 - (1 - k) ** 2.5;
      const Rh = m3.mul(sol.Rl, slerpM3(Rr.D, Dp, kRot));
      const hs = arm.solve(shR, sol.W, Rh, pole, { free: false });          // the same arm, with the wrist angles of this hand
      rr = this.bowHand.holdFromHand({ R: Rh, p: hs.W }, hs, B.u, B.level, ctxR);
      Tb = rr.Tb;
      bp = { ...bp, R: m3.tmul(T.R, Tb.R), p: m3.tmulv(T.R, v3.sub(Tb.p, T.p)) };
    }
    // round 5: around pizz the bow fingers come from another solve (holdFromHand / the pluck fix) than the grip table's, so they
    // switched branches at the start and end of a switch: there each right finger joint turns at most 12 deg per frame
    const pzNear = pzk > 0 || (this._pzLast !== undefined && t - this._pzLast < 0.3);
    if (pzk > 0) this._pzLast = t;
    if (pzNear && this._prevR && Math.abs(t - this._prevR.t) < 0.1) {
      for (const [n, R] of Object.entries(rr.locals)) {
        if (!/_0[123]_r$/.test(n) || !this._prevR.L[n]) continue;
        const a2 = m3.angle(this._prevR.L[n], R), lim = 12 * DEG;
        if (a2 > lim) rr.locals[n] = slerpM3(this._prevR.L[n], R, lim / a2);
      }
    }
    this._prevR = { t, L: Object.fromEntries(Object.entries(rr.locals).filter(([n]) => /_0[123]_r$/.test(n))) };
    Object.assign(locals, rr.locals);
    const solR = rr.sol;
    report.right = { short_mm: solR.short * 1000, wrist_deg: { flex: solR.wrist.flex / DEG, dev: solR.wrist.dev / DEG, twist: solR.wrist.twist / DEG },
      grip_mm: Math.max(...rr.report.map((r) => r.err_mm)), grip: rr.report.map((r) => ({ f: r.name, err: r.err_mm, anat: r.anat })) };
    report.bow = { contact: B.contact, u: B.u, uContact: bp.uContact, ...this.bowCheck(T, Tb, B, bp), skew_deg: report.reachSkew || 0, theta_deg: bp.theta / DEG, tipSign };
    report.debug.gripR = rr.K;
    report.debug.right = [solR.short * 1000, solR.wrist.flex / DEG, solR.wrist.dev / DEG, solR.wrist.twist / DEG, report.right.grip_mm].map((v) => +v.toFixed(1));
    report.debug.gripTargets = rr.report.map((r) => r.target); report.debug.gripContacts = rr.report.map((r) => r.contact); report.debug.gripErr = rr.report.map((r) => +r.err_mm.toFixed(2));
    pose = rig.fk(locals, localP);
    return { locals, localP, pose, props: { instrument: T, bow: Tb }, report, bowIF: bp };
  }
}

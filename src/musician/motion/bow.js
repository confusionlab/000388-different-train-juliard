// The bow, placed by physics, and the hand that holds it.
//
// Placement (BowPlacer): at the sounding point (distance from the bridge = sound_point x vibrating length) the strings'
// cross-section gives the circles of the strings. The bow's crossing angle in that plane follows the string level along the
// bridge arc (integer level = tangent to the arc at that string, half levels = the chord of a double stop, smooth in between);
// the hair line is then pushed out until it TOUCHES the outermost string circle (support function), so it can never cut a
// neighbour string. The hair ribbon's tilt turns it about its axis and its lower edge is the contact. The bow is square to the
// string (+ the planned skew about the contact normal). The contact sits at hair coordinate u: BF origin = contact - u x hair
// length along the hair, so the hair runs over the string exactly as u(t) says (no slip by construction). Lift moves the bow
// out along the contact normal.
//
// Hold (BowHand): the grip points on the stick / frog (thumb tip in the corner of the frog and the stick, middle finger
// opposite, ring and pinky draped over the frog (cello) / pinky curved on top of the stick (violin, viola), index on the stick
// ahead with its middle phalanx) are reached by the real finger pads; the hand frame relative to the bow is refined like the
// left hand's (pads on the grip, comfortable joints, neutral wrist with the arm solved inside). Grip flexibility: at the frog the
// fingers flex and the hand sits over the stick, towards the tip the fingers extend and the hand pronates (index pressure).
import { v3, m3, DEG, clamp, lerp, smooth, smoother } from './math.js';
import { Chain, solveLin } from './chain.js';

export class BowPlacer {
  constructor(inst, bowGeo) {
    this.inst = inst; this.bow = bowGeo;
  }
  // string circles at the sounding point: [{c: [x, y, z], r}] in IF
  circles(dsp) { return this.inst.strings.map((s, i) => ({ c: this.inst.stringPoint(i, Math.min(dsp, s.L * 0.6)), r: s.radius })); }
  // crossing angle (rad, in the x-z plane, the hair direction (cos, sin) with cos > 0) for a level
  theta(level, C) {
    const n = C.length;
    const ang = (a, b) => Math.atan2(b.c[2] - a.c[2], b.c[0] - a.c[0]);
    const knots = [];
    for (let i = 0; i < n; i++) {
      let t;
      if (i === 0) t = ang(C[0], C[1]) - (ang(C[1], C[2]) - ang(C[0], C[1])) * 0.5;
      else if (i === n - 1) t = ang(C[n - 2], C[n - 1]) + (ang(C[n - 2], C[n - 1]) - ang(C[n - 3], C[n - 2])) * 0.5;
      else t = ang(C[i - 1], C[i + 1]);
      knots.push([i, t]);
      if (i < n - 1) knots.push([i + 0.5, ang(C[i], C[i + 1])]);
    }
    // normalise the direction so cos > 0 (x increasing)
    const fix = (t) => { while (t > Math.PI / 2) t -= Math.PI; while (t < -Math.PI / 2) t += Math.PI; return t; };
    const k = knots.map(([l, t]) => [l, fix(t)]);
    const lv = clamp(level, 0, n - 1);
    for (let j = 1; j < k.length; j++) if (lv <= k[j][0] + 1e-9) { const a = k[j - 1], b = k[j]; const s = smoother((lv - a[0]) / (b[0] - a[0])); return lerp(a[1], b[1], s); }
    return k[k.length - 1][1];
  }
  // place the bow: returns BF -> IF transform and diagnostics. tipSign: +1 if the tip points to +x of the IF
  place(B, tipSign) {
    const inst = this.inst, L = this.bow.L, w = this.bow.width;
    const lv = clamp(B.level, 0, inst.n - 1);
    const Ls = inst._str(lv).L;
    const dsp = clamp(B.sound_point, 0.02, 0.45) * Ls;
    const C = this.circles(dsp);
    const th = this.theta(lv, C);
    const hd = [Math.cos(th), 0, Math.sin(th)];                     // hair line direction in the cross-section (x increasing)
    let m = [-Math.sin(th), 0, Math.cos(th)];                       // outward normal (+z side, where the bow is)
    if (m[2] < 0) m = v3.neg(m);
    const ys = C.map((c) => c.c[1]);
    const y0 = ys.reduce((a, b) => a + b, 0) / ys.length;
    // support: the hair line touches the outermost circle
    const h = C.map((c) => v3.dot(m, [c.c[0], 0, c.c[2]]) + c.r);
    const h0 = Math.max(...h);
    const tau = 0.00012;
    let wsum = 0, cx = 0, cz = 0, cy = 0;
    C.forEach((c, i) => { const e = Math.exp((h[i] - h0) / tau); wsum += e; cx += e * (c.c[0] + m[0] * c.r); cz += e * (c.c[2] + m[2] * c.r); cy += e * c.c[1]; });
    cx /= wsum; cz /= wsum; cy /= wsum;
    // contact point exactly on the support line
    const q = [cx, cy, cz];
    const off = h0 - v3.dot(m, [cx, 0, cz]);
    let contact = v3.madd(q, m, off);
    // lift: out along the normal
    const lift = (B.lift || 0) + (1 - clamp(B.contact ?? 1, 0, 1)) * 0.0;
    contact = v3.madd(contact, m, lift);
    // bow axes: x along the hair towards the tip, skewed about m; z = hair -> stick (= m) tilted about x; y = z x x
    let ax = v3.scale(hd, tipSign);
    if (B.skew) ax = m3.mulv(m3.axisAngle(m, B.skew * tipSign * (tipSign > 0 ? 1 : 1)), ax);
    let zb = v3.norm(v3.perp(m, ax));
    // tilt: stick towards the fingerboard (+y of the IF) for positive tilt
    const ybTmp = v3.cross(zb, ax);
    const sgnT = Math.sign(v3.dot(ybTmp, [0, 1, 0])) || 1;
    zb = m3.mulv(m3.axisAngle(ax, -(B.tilt || 0) * sgnT), zb);
    const R = m3.frameXZ(ax, zb);
    // ribbon edge that touches: the edge with the lower m-component
    const e1 = v3.dot(m, m3.mulv(R, [0, w / 2, 0])), e2 = -e1;
    const ey = e1 < e2 ? w / 2 : -w / 2;
    // u is the bow position at the instrument's centre line (x = 0 of the cross-section): the hair coordinate of the contact is
    // u + s / L, s = signed distance from that reference to the contact along the hair. Crossings are then pure rotations: the
    // hair never slides along its own axis except by the planned bow speed.
    const ref = v3.madd(contact, ax, -contact[0] / (ax[0] || 1e-9));
    const s = v3.dot(v3.sub(contact, ref), ax);
    const uc = B.u + s / L;
    const p = v3.sub(contact, m3.mulv(R, [uc * L, ey, 0]));
    return { R, p, contact, m, theta: th, dsp, ribbonEdge: ey, uContact: uc, s };
  }
}

// grip contacts on the bow in BF: { x, psi (deg around the stick from +z (away from the hair) towards +y), surface: 'stick' |
// 'frog', seg: which phalanx surface touches, inset (m) }
export const GRIP = {
  cello: {
    thumb: { x: 0.006, psi: 180, seg: 3, side: -1 },
    index: { x: 0.052, psi: 35, seg: 3 },
    middle: { x: 0.010, psi: 20, seg: 3 },
    ring: { x: -0.012, psi: 40, seg: 3, frog: true },
    pinky: { x: -0.030, psi: 55, seg: 3, frog: true },
  },
  violin: {
    thumb: { x: 0.004, psi: 190, seg: 3 },
    index: { x: 0.050, psi: 60, seg: 3 },
    middle: { x: 0.008, psi: 70, seg: 3 },
    ring: { x: -0.010, psi: 75, seg: 3, frog: true },
    pinky: { x: -0.026, psi: 0, seg: 3 },
  },
};

export class BowHand {
  constructor(rig, bowGeo, kind, sd = 'r') {
    this.rig = rig; this.bow = bowGeo; this.kind = kind; this.sd = sd;
    this.grip = GRIP[kind] || GRIP.violin;
    this.chains = { thumb: new Chain(rig, sd, 'thumb'), index: new Chain(rig, sd, 'index'), middle: new Chain(rig, sd, 'middle'), ring: new Chain(rig, sd, 'ring'), pinky: new Chain(rig, sd, 'pinky') };
    const b = (n) => rig.bone(`${n}_${sd}`);
    this.hand = b('hand');
    const i1 = b('index_01').p, p1 = b('pinky_01').p;
    this.Kr = v3.lerp(i1, p1, 0.5);
    this.Br = m3.frameXY(v3.norm(v3.sub(this.Kr, this.hand.p)), v3.norm(v3.sub(p1, i1)));
    this.wristFromK = m3.tmulv(this.hand.R, v3.sub(this.hand.p, this.Kr));
    this.prev = null; this.prevX = null;
  }
  // grip target in BF: point on the stick / frog surface and its outward normal
  gripTarget(name) {
    const g = this.grip[name];
    const st = this.bow.stickAt(g.x);
    const ps = g.psi * DEG;
    const nrm = [0, Math.sin(ps), Math.cos(ps)];
    if (g.frog && g.x < 0) {
      // the frog: a block under the stick, half width ~ 8 mm (cello) / 6.5 mm (violin); the pad lies on its outer side
      const hw = this.kind === 'cello' ? 0.0085 : 0.0068;
      const zc = st.p[2] - st.r - 0.006;
      return { p: [g.x, Math.sin(ps) > 0 ? hw : -hw, zc + 0.004 * Math.cos(ps)], n: [0, Math.sign(Math.sin(ps)) || 1, 0] };
    }
    return { p: v3.madd(st.p, nrm, st.r), n: nrm };
  }
  // the hand frame relative to the bow (BF): knuckles above the stick, knuckle line along the stick (slanted), hand axis
  // hanging down over the stick; flexes at the frog / extends and pronates towards the tip (u)
  baseFrame(u) {
    const cello = this.kind === 'cello';
    const flex = 1 - u;                                       // 1 at the frog
    const K = cello ? [0.022, 0.050 - 0.006 * flex, 0.020] : [0.020, -0.04, 0.035];
    const slant = (cello ? 22 : 42) * DEG + (cello ? 6 : 10) * DEG * (u - 0.5);
    const kl = m3.mulv(m3.axisAngle([0, 0, 1], 0), [-Math.cos(slant), 0, -Math.sin(slant)]);   // index -> pinky: towards the frog
    const axis = cello ? v3.norm([0.25, -0.75, 0.6]) : v3.norm([0.3, 0.6, -0.7]);
    return { K, kl, axis };
  }
  // world pose of the hand for a bow transform (BF -> world) and delta x
  handPose(Tb, u, x) {
    const F = this.baseFrame(u);
    const K = v3.add(v3.add(m3.mulv(Tb.R, F.K), Tb.p), x.slice(0, 3));
    const Bt = m3.frameXY(m3.mulv(Tb.R, F.axis), m3.mulv(Tb.R, F.kl));
    let Rh = m3.mul(m3.mul(Bt, m3.T(this.Br)), this.hand.R);
    const dr = x.slice(3, 6);
    if (v3.len(dr) > 1e-12) Rh = m3.mul(m3.axisAngle(dr, v3.len(dr)), Rh);
    return { Rh, W: v3.add(K, m3.mulv(Rh, this.wristFromK)), K };
  }
  metaFrom(handW, f) {
    const b = this.rig.bone(`${f}_metacarpal_${this.sd}`);
    return { R: m3.mul(handW.R, b.lR), p: v3.add(handW.p, m3.mulv(handW.R, b.lp)) };
  }
  solveFingers(Tb, handW, iters, commit) {
    const out = { locals: {}, report: [] };
    for (const name of ['thumb', 'index', 'middle', 'ring', 'pinky']) {
      const ch = this.chains[name];
      const g = this.gripTarget(name);
      const tgt = v3.add(m3.mulv(Tb.R, g.p), Tb.p), nw = m3.mulv(Tb.R, g.n);
      const parent = name === 'thumb' ? handW : this.metaFrom(handW, name);
      const pref = name === 'thumb' ? ch.fromAnat({ cmcFlex: 15, cmcAbd: 20, mcpFlex: 30, ipFlex: 40, cmcRoll: 0 })
        : ch.fromAnat({ mcpFlex: 45, mcpAbd: 0, pipFlex: 55, dipFlex: 25 });
      const resid = (fk, th) => {
        const sp = ch.support(fk[2], ch.seg3, v3.neg(nw));
        const r = v3.sub(sp, tgt).map((v) => v * 4000);
        for (let j = 0; j < ch.nP; j++) r.push((th[j] - pref[j]) * 0.1);
        return r;
      };
      const th0 = this.prev?.[name] || pref;
      const sol = ch.solve(parent, th0, resid, iters);
      const fk = ch.fk(parent, sol.th);
      const lr = ch.locals(sol.th);
      ch.c.names.forEach((n, j) => { out.locals[n] = lr[j]; });
      const sp = ch.support(fk[2], ch.seg3, v3.neg(nw));
      out.report.push({ name, err_mm: v3.dist(sp, tgt) * 1000, anat: ch.anat(sol.th), th: sol.th, contact: sp, target: tgt });
    }
    if (commit) this.prev = Object.fromEntries(out.report.map((r) => [r.name, r.th]));
    return out;
  }
  solve(Tb, u, ctx) {
    const evalX = (x, iters, commit) => {
      const hp = this.handPose(Tb, u, x);
      const sol = ctx.arm.solve(ctx.S, hp.W, hp.Rh, ctx.pole, { poleWeight: ctx.poleWeight ?? 1.0, coarse: !commit, range: 80 * DEG });
      const handW = { R: hp.Rh, p: sol.W };
      const fin = this.solveFingers(Tb, handW, iters, commit);
      const r = [];
      for (const f of fin.report) {
        r.push(f.err_mm / (f.name === 'thumb' || f.name === 'middle' ? 0.5 : 1.5));
        const a = f.anat;
        if (f.name !== 'thumb') { const band = (v, lo, hi, s) => (v < lo ? (lo - v) / s : v > hi ? (v - hi) / s : 0); r.push(band(a.mcpFlex, 15, 75, 12), band(a.pipFlex, 20, 95, 12), band(a.dipFlex, 0, 55, 12), band(Math.abs(a.mcpAbd), 0, 18, 8)); }
      }
      const w = sol.wrist;
      r.push(w.flex / (35 * DEG), w.dev / (18 * DEG), Math.max(0, Math.abs(w.twist) - 70 * DEG) / (15 * DEG), sol.short * 1000 / 2);
      r.push(...x.slice(0, 3).map((v) => v / 0.03), ...x.slice(3, 6).map((v) => v / (30 * DEG)));
      return { r, sol, fin, hp };
    };
    let x = this.prevX ? this.prevX.slice() : [0, 0, 0, 0, 0, 0];
    let cur = evalX(x, 10, false), e = cur.r.reduce((a, b) => a + b * b, 0);
    for (let it = 0; it < (this.prevX ? 6 : 25); it++) {
      const J = [];
      for (let j = 0; j < 6; j++) { const hh = j < 3 ? 0.0005 : 0.008; const x2 = x.slice(); x2[j] += hh; J.push(evalX(x2, 6, false).r.map((v, i) => (v - cur.r[i]) / hh)); }
      const A = J.map((a) => J.map((b) => a.reduce((s2, v, i) => s2 + v * b[i], 0)));
      for (let k = 0; k < 6; k++) A[k][k] += 1e-3 + A[k][k] * 0.05;
      const g = J.map((a) => -a.reduce((s2, v, i) => s2 + v * cur.r[i], 0));
      const dx = solveLin(A, g);
      if (!dx) break;
      let step = 1, ok = false;
      for (let ls = 0; ls < 4; ls++) { const x2 = x.map((v, i) => v + dx[i] * step); const c2 = evalX(x2, 10, false), e2 = c2.r.reduce((a, b) => a + b * b, 0); if (e2 < e) { x = x2; cur = c2; e = e2; ok = true; break; } step *= 0.5; }
      if (!ok) break;
    }
    this.prevX = x;
    const fin = evalX(x, 30, true);
    return { locals: { ...ctx.arm.locals(ctx.Rclav, fin.sol, fin.hp.Rh), ...fin.fin.locals }, report: fin.fin.report, sol: fin.sol, K: fin.hp.K, x };
  }
}

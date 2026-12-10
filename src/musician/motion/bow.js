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
import { Chain, solveLin, coherentStep } from './chain.js';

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
    // the ribbon's string-facing surface (hair_thickness / 2 below its centre line) touches the string
    let contact = v3.madd(q, m, off + (this.bow.thickness || 0) / 2);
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

// Grip contacts on the bow in BF: x along the hair from the hair start, psi = angle around the stick from +z (away from the
// hair) towards +y; frog: the pad rests on the frog's +y / -y face. seg: the phalanx whose skin touches (index: the middle
// phalanx, 2). Postures (deg) are the hold's natural joint angles, used as strong priors.
// Cello hold (cello BF: +y = up the strings, +z = away from the player): fingers hang over the stick from above, the stick lies
// across the index's middle phalanx and the other fingers' end joints, ring finger on the frog's upper face, pinky over the
// stick (not on top as on the violin), thumb bent with its tip in the corner of the frog and the stick from below.
// (C. Mantel, Cello Technique, ch. "The bow hold"; L. Potter, The Art of Cello Playing; G. Bunting, Cello Technique)
export const GRIP = {
  cello: {
    thumb: { x: 0.006, psi: 215, seg: 3, pose: { cmcFlex: 15, cmcAbd: 20, mcpFlex: 25, ipFlex: 40, cmcRoll: 0 } },
    index: { x: 0.046, psi: 55, seg: 2, pose: { mcpFlex: 30, mcpAbd: 6, pipFlex: 45, dipFlex: 25 } },
    middle: { x: 0.014, psi: 80, seg: 2, pose: { mcpFlex: 35, mcpAbd: 0, pipFlex: 60, dipFlex: 45 } },
    ring: { x: -0.006, psi: 95, seg: 2, pose: { mcpFlex: 38, mcpAbd: -4, pipFlex: 62, dipFlex: 45 } },
    pinky: { x: -0.018, psi: 62, seg: 3, pose: { mcpFlex: 40, mcpAbd: -8, pipFlex: 60, dipFlex: 35 } },
  },
  // violin BF: +z = up (away from the strings), +y = towards the player: fingers drape over the far side (-y), pinky curved on top
  violin: {
    thumb: { x: 0.004, psi: 150, seg: 3, pose: { cmcFlex: 15, cmcAbd: 20, mcpFlex: 25, ipFlex: 40, cmcRoll: 0 } },
    index: { x: 0.048, psi: -70, seg: 2, pose: { mcpFlex: 35, mcpAbd: 8, pipFlex: 45, dipFlex: 20 } },
    middle: { x: 0.012, psi: -85, seg: 3, pose: { mcpFlex: 45, mcpAbd: 0, pipFlex: 60, dipFlex: 30 } },
    ring: { x: -0.006, psi: -90, seg: 3, frog: true, pose: { mcpFlex: 45, mcpAbd: -4, pipFlex: 60, dipFlex: 30 } },
    pinky: { x: -0.022, psi: 0, seg: 3, pose: { mcpFlex: 40, mcpAbd: -8, pipFlex: 70, dipFlex: 35 } },
  },
};
GRIP.viola = GRIP.violin;

const NAMES = ['thumb', 'index', 'middle', 'ring', 'pinky'];
const rotv = (dr) => (v3.len(dr) > 1e-12 ? m3.axisAngle(dr, v3.len(dr)) : m3.I());

export class BowHand {
  constructor(rig, bowGeo, kind, sd = 'r') {
    this.rig = rig; this.bow = bowGeo; this.kind = kind; this.sd = sd;
    this.grip = GRIP[kind] || GRIP.violin;
    this.chains = Object.fromEntries(NAMES.map((f) => [f, new Chain(rig, sd, f)]));
    this.seg = Object.fromEntries(NAMES.map((f) => [f, this.grip[f].seg === 2 ? rig.segmentLoose(sd, f, 2) : this.chains[f].seg3]));
    const b = (n) => rig.bone(`${n}_${sd}`);
    this.hand = b('hand');
    const i1 = b('index_01').p, p1 = b('pinky_01').p;
    this.Kr = v3.lerp(i1, p1, 0.5);
    this.Br = m3.frameXY(v3.norm(v3.sub(this.Kr, this.hand.p)), v3.norm(v3.sub(p1, i1)));
    this.wristFromK = m3.tmulv(this.hand.R, v3.sub(this.hand.p, this.Kr));
    this.palmarH = m3.tmulv(this.hand.R, rig.hands[sd].palmar);
    this.prev = null; this.prevX = null; this.ref = null;
    this.drape = true;
    // the bow arm's elbow swivel weighs wrist flexion like deviation (round 4: with the arm's default 55 deg flexion scale the
    // violin's elbow rose above the shoulder and the wrist flexed 60-80 deg once the instrument's roll was set to 20 deg)
    this.armSd = process.env.ARMSD0 ? {} : { flexSd: 25, devSd: 20 };
    // violin / viola (round 5): violin_right's bow wrist stood 25-44 deg sideways (ulnar) for long stretches (p95 35); the elbow
    // swivel now weighs deviation more (arm devSd 10), the grip table's wrist deviation 6 deg and the hand may turn 35 deg within
    // the hold: deviation 30 -> 10 deg mean, flexion 11 -> 22 (a hand dropped from the wrist, as players' is at the frog), grip
    // contacts 2.4 -> 0.9 mm (test window 0-6 s). BOWVAR (JSON) overrides for experiments.
    this.var = { ...(kind !== 'cello' ? { rotSd: 35, armDevSd: 10, devSd: 6 } : {}), ...(process.env.BOWVAR ? JSON.parse(process.env.BOWVAR) : {}) };
    if (this.var.armDevSd) this.armSd = { ...this.armSd, devSd: this.var.armDevSd };
    // violin / viola: the pinky stands curved ON TOP of the stick over the frog's back half (Galamian; Flesch): an explicit place,
    // not a drape (draped, it hung below the stick in the hands lab)
    // cello: the pinky curved over the stick on its far side (Mantel; Potter), not hanging beside the frog: the GRIP place below
    this.fixed = new Set(process.env.CELLO_PINKY_DRAPE && kind === 'cello' ? [] : ['pinky']);
    // explicit hold frames in BF (see reference()); cello: hand axis down the strings (-y) slanted to the tip (+x) and a little
    // outward (+z); knuckles 4 cm above, 1.5 cm outside the stick at the ferrule
    this.explicit = kind === 'cello' ? { axis: [0.30, -0.90, 0.25], K: [0.014, 0.040, 0.020] } : { axis: [0.45, -0.75, -0.45], K: [0.016, 0.030, 0.035] };
  }
  gripTarget(name) {
    const g = this.grip[name];
    // explicit contact places from the bow spec ([instrument] frog.contacts) for fingers that do not drape
    const sc = this.fixed?.has(name) && this.kind !== 'cello' && this.bow.frog?.contacts?.[name];
    if (sc) return { p: sc.p, n: sc.n };
    const st = this.bow.stickAt(g.x);
    const ps = g.psi * DEG;
    if (g.frog && g.x < 0.002) {
      // the frog block under the stick: half width (along BF y) ~ 8.5 mm cello / 6.8 mm violin; the pad on its +-y face, a little
      // below the stick
      const hw = this.bow.frog?.half_width || (this.kind === 'cello' ? 0.0085 : 0.0068);
      const sy = Math.sin(ps) >= 0 ? 1 : -1;
      return { p: [g.x, sy * hw, st.p[2] - st.r - 0.004], n: [0, sy, 0] };
    }
    const nrm = [0, Math.sin(ps), Math.cos(ps)];
    return { p: v3.madd(st.p, nrm, st.r), n: nrm };
  }
  // hand (rotation + wrist position) in BF from a hand-in-BF transform {R, K}
  _handBF(R, K) { return { R, p: v3.add(K, m3.mulv(R, this.wristFromK)) }; }
  metaFrom(handW, f) {
    const b = this.rig.bone(`${f}_metacarpal_${this.sd}`);
    return { R: m3.mul(handW.R, b.lR), p: v3.add(handW.p, m3.mulv(handW.R, b.lp)) };
  }
  // fingers on the grip from a hand transform; Tb = BF -> world (identity for the reference solve)
  solveFingers(Tb, handW, iters, commit, flex = 0) {
    const out = { locals: {}, report: [] };
    let capsPrev = null;
    for (const name of NAMES) {
      const ch = this.chains[name], g = this.grip[name];
      const gt = this.gripTarget(name);
      const tgt = v3.add(m3.mulv(Tb.R, gt.p), Tb.p), nw = m3.mulv(Tb.R, gt.n);
      const parent = name === 'thumb' ? handW : this.metaFrom(handW, name);
      // posture prior: flexed more at the frog (flex > 0), extended towards the tip (flex < 0)
      const pz = { ...g.pose };
      if (name !== 'thumb') { pz.mcpFlex += 8 * flex; pz.pipFlex += 14 * flex; pz.dipFlex += 6 * flex; } else { pz.mcpFlex += 6 * flex; pz.ipFlex += 12 * flex; }
      const pref = ch.fromAnat(pz);
      const seg = this.seg[name];
      const k = g.seg === 2 ? 1 : 2;
      // the stick's axis near this finger (world)
      const st = this.bow.stickAt(g.x);
      const a0 = v3.add(m3.mulv(Tb.R, st.p), Tb.p), ad = m3.mulv(Tb.R, [1, 0, 0]);
      const drape = name !== 'thumb' && this.drape && !this.fixed.has(name);
      const resid = (fk, th) => {
        let r;
        if (drape) {
          // the finger falls onto the stick wherever it meets it: soft-min over the contact phalanx's skin of the distance to the
          // stick's surface = 0, and the contact near its usual place along the stick (weak)
          const T = fk[k];
          let mn = Infinity, sx = 0, sw = 0, best = null;
          const ds = seg.pts.map((q) => { const w = v3.add(T.p, m3.mulv(T.R, q)); const rel = v3.sub(w, a0); const al = v3.dot(rel, ad); const d = v3.len(v3.sub(rel, v3.scale(ad, al))) - st.r; if (d < mn) mn = d; return [d, al]; });
          for (const [d, al] of ds) { const e = Math.exp(-(d - mn) / 0.0004); sw += e; sx += e * al; }
          const dmin = mn - 0.0004 * Math.log(sw / 1);
          r = [dmin * 3000, (sx / sw) * 120];
        } else {
          const sp = ch.support(fk[k], seg, v3.neg(nw));
          r = v3.sub(sp, tgt).map((v) => v * 3000);
        }
        for (let j = 0; j < ch.nP; j++) r.push((th[j] - pref[j]) * 0.35);
        if (this.prev?.[name]) for (let j = 0; j < ch.nP; j++) r.push((th[j] - this.prev[name][j]) / (3 * DEG) * (this.proxW ?? 0.05));
        if (capsPrev && name !== 'thumb' && name !== 'index') r.push(ch.overlap(fk, capsPrev) / 0.003);     // not into the neighbour
        return r;
      };
      const th0 = this.prev?.[name] || pref;
      const sol = ch.solve(parent, th0, resid, iters);
      // temporal coherence: no jumps between solution branches of the grip (re-solved near the previous frame if the contact
      // with the stick / frog holds within 0.3 mm)
      if (this.prev?.[name]) {
        const err = (fk2) => {
          if (!drape) return v3.dist(ch.support(fk2[k], seg, v3.neg(nw)), tgt);
          let mn = Infinity;
          for (const q of seg.pts) { const w = v3.add(fk2[k].p, m3.mulv(fk2[k].R, q)); const rel = v3.sub(w, a0); const al = v3.dot(rel, ad); mn = Math.min(mn, v3.len(v3.sub(rel, v3.scale(ad, al))) - st.r); }
          return Math.abs(mn);
        };
        sol.th = coherentStep(ch, parent, sol.th, this.prev[name], resid, true, 10 * DEG, iters, err);
      }
      const fk = ch.fk(parent, sol.th);
      if (name !== 'thumb') capsPrev = ch.capsules(fk);
      ch.locals(sol.th).forEach((lr, j) => { out.locals[ch.c.names[j]] = lr; });
      let sp = ch.support(fk[k], seg, v3.neg(nw)), err = v3.dist(sp, tgt) * 1000;
      if (drape) {
        // report the gap / penetration to the stick surface of the closest skin point
        let mn = Infinity, bp = sp;
        for (const q of seg.pts) { const w = v3.add(fk[k].p, m3.mulv(fk[k].R, q)); const rel = v3.sub(w, a0); const al = v3.dot(rel, ad); const d = v3.len(v3.sub(rel, v3.scale(ad, al))) - st.r; if (d < mn) { mn = d; bp = w; } }
        sp = bp; err = Math.abs(mn) * 1000;
      }
      out.report.push({ name, err_mm: err, anat: ch.anat(sol.th), th: sol.th, contact: sp, target: tgt, dev: sol.th.reduce((a2, v, j) => a2 + ((v - pref[j]) / DEG) ** 2, 0) ** 0.5 });
    }
    if (commit) this.prev = Object.fromEntries(out.report.map((r) => [r.name, r.th]));
    return out;
  }
  // one-time reference grip in BF: the hand pose that puts the pads on the grip with the hold's natural finger postures
  reference(ctx = null) {
    if (this.ref) return this.ref;
    if (this.explicit) {
      // the hold placed by pedagogy: knuckles above / outside the stick, the hand hanging along its axis, the knuckle line along
      // the stick (index towards the tip); the fingers then fall onto the stick
      const H = this.explicit;
      const axis = v3.norm(H.axis), kl = v3.norm(v3.perp([-1, 0, 0], axis));
      const B = m3.frameXY(axis, kl);
      const R = m3.mul(m3.mul(B, m3.T(this.Br)), this.hand.R);
      const I = { R: m3.I(), p: [0, 0, 0] };
      this.prev = null;
      const axR = m3.mulv(R, m3.tmulv(this.hand.R, v3.norm(v3.sub(this.Kr, this.hand.p))));
      const cost = (x) => {
        const R2 = m3.mul(rotv(x.slice(3, 6)), R), K2 = v3.add(H.K, x.slice(0, 3));
        const fin = this.solveFingers(I, this._handBF(R2, K2), 16, false);
        const r = [];
        for (const f of fin.report) { r.push(f.err_mm / (f.name === 'thumb' ? 0.5 : 0.4)); r.push(f.dev / 15); }
        // round 4: the cello too (body E's longer arm made the pedagogical frame alone leave the wrist 30-45 deg deviated
        // towards the tip; a good cello bow arm keeps the hand in line with the forearm, pronation does the work)
        const armed = !!ctx;
        r.push(...x.slice(0, 3).map((v) => v / 0.008), ...x.slice(3, 6).map((v) => v / ((armed ? 30 : 14) * DEG)));
        if (armed) {
          // violin / viola (round 3): the hold's frame from pedagogy alone left the wrist 40-46 deg deviated with this arm (the
          // "pencil" look in the hands lab); the reference now also asks for a natural wrist at the canonical stroke
          const Rh = m3.mul(ctx.Tb.R, R2), hb = this._handBF(R2, K2), W = v3.add(m3.mulv(ctx.Tb.R, hb.p), ctx.Tb.p);
          const sol = ctx.arm.solve(ctx.S, W, Rh, ctx.pole, { ...this.armSd, poleWeight: ctx.poleWeight ?? 0.6, coarse: true, range: 80 * DEG });
          r.push(sol.wrist.flex / (18 * DEG), sol.wrist.dev / (10 * DEG), Math.max(0, Math.abs(sol.wrist.twist) - 50 * DEG) / (12 * DEG), sol.short * 1000 / 3);
        }
        return { r, fin, R: R2, K: K2 };
      };
      let x = [0, 0, 0, 0, 0, 0], cur = cost(x), e = cur.r.reduce((a2, b2) => a2 + b2 * b2, 0);
      for (let it = 0; it < 30; it++) {
        const J = [];
        for (let j = 0; j < 6; j++) { const h = j < 3 ? 0.0004 : 0.008; const x2 = x.slice(); x2[j] += h; J.push(cost(x2).r.map((v, i) => (v - cur.r[i]) / h)); }
        const A = J.map((a2) => J.map((b2) => a2.reduce((s2, v, i) => s2 + v * b2[i], 0)));
        for (let k2 = 0; k2 < 6; k2++) A[k2][k2] += 1e-3 + A[k2][k2] * 0.1;
        const g = J.map((a2) => -a2.reduce((s2, v, i) => s2 + v * cur.r[i], 0));
        const dx = solveLin(A, g);
        if (!dx) break;
        let ok = false, step = 1;
        for (let ls = 0; ls < 5; ls++) { const x2 = x.map((v, i) => v + dx[i] * step); const c2 = cost(x2), e2 = c2.r.reduce((a2, b2) => a2 + b2 * b2, 0); if (e2 < e) { x = x2; cur = c2; e = e2; ok = true; break; } step *= 0.5; }
        if (!ok) break;
      }
      this.prev = null;
      const fin = this.solveFingers(I, this._handBF(cur.R, cur.K), 40, true);
      this.ref = { R: cur.R, K: cur.K, fin, e, x };
      return this.ref;
    }
    if (!ctx && this.refCtx) ctx = this.refCtx;
    const I = { R: m3.I(), p: [0, 0, 0] };
    const cello = this.kind === 'cello';
    const cost = (x) => {
      const R = m3.mul(rotv(x.slice(3, 6)), this.R0);
      const K = v3.add(this.K0, x.slice(0, 3));
      const hw = this._handBF(R, K);
      const fin = this.solveFingers(I, hw, 14, false);
      const r = [];
      for (const f of fin.report) { r.push(f.err_mm / 0.4); r.push(f.dev / 12); }
      // the fingers cross the stick, slanted towards the tip: the proximal phalanx (MCP -> PIP) has an along-stick share sin(slant)
      const slant = (cello ? 25 : 45) * DEG;
      for (const name of ['index', 'middle', 'ring', 'pinky']) {
        const ch = this.chains[name], rep = fin.report.find((q) => q.name === name);
        const fk = ch.fk(this.metaFrom(hw, name), rep.th);
        const d1 = v3.norm(v3.sub(fk[1].p, fk[0].p));
        r.push((d1[0] - Math.sin(slant)) / 0.12);
      }
      // the hand hangs over the stick: its axis (wrist -> knuckles) in BF. Cello: down the strings (-y), over the outer side (+z),
      // slanted a little towards the tip (+x). Violin: over the far side (-y) and down onto the stick (-z), slanted to the tip.
      const axW = v3.norm(m3.mulv(R, m3.tmulv(this.hand.R, v3.norm(v3.sub(this.Kr, this.hand.p)))));
      const axPref = cello ? v3.norm([0.30, -0.90, 0.30]) : v3.norm([0.45, -0.75, -0.45]);
      r.push((1 - v3.dot(axW, axPref)) / 0.03);
      if (ctx) {
        // a natural arm at the canonical bow pose: neutral wrist with the elbow near its preferred place
        const Rh = m3.mul(ctx.Tb.R, hw.R), W = v3.add(m3.mulv(ctx.Tb.R, hw.p), ctx.Tb.p);
        const sol = ctx.arm.solve(ctx.S, W, Rh, ctx.pole, { ...this.armSd, poleWeight: ctx.poleWeight ?? 0.6, coarse: true, range: 80 * DEG });
        r.push(sol.wrist.flex / (20 * DEG), sol.wrist.dev / (12 * DEG), Math.max(0, Math.abs(sol.wrist.twist) - 60 * DEG) / (15 * DEG), sol.short * 1000 / 3);
      }
      return { r, fin, R, K };
    };
    let best = null;
    // candidates: knuckles above the stick (+y cello / +z violin), palm towards the stick, several rolls about the stick
    for (const roll of [-120, -90, -60, -30, 0, 30, 60, 90]) for (const yaw of [-25, 0, 25]) {
      const up = cello ? [0, 1, 0] : [0, 0, 1];
      const palm0 = v3.neg(up);
      let pal = m3.mulv(m3.axisAngle([1, 0, 0], roll * DEG), palm0);
      const kl0 = m3.mulv(m3.axisAngle(pal, yaw * DEG), [-1, 0, 0]);
      // hand axis from palmar x knuckle line; rest relation: B = [axis, kl], palmar = sign * axis x kl
      const axis = v3.norm(v3.cross(kl0, pal));
      const B = m3.frameXY(axis, kl0);
      this.R0 = m3.mul(m3.mul(B, m3.T(this.Br)), this.hand.R);
      // check palmar direction; flip the axis if the rig's hand is the other handedness
      const palNow = m3.mulv(this.R0, this.palmarH);
      if (v3.dot(palNow, pal) < 0) { const B2 = m3.frameXY(v3.neg(axis), kl0); this.R0 = m3.mul(m3.mul(B2, m3.T(this.Br)), this.hand.R); }
      this.K0 = v3.add([0.012, 0, 0.0], v3.scale(up, 0.042));
      let x = [0, 0, 0, 0, 0, 0];
      let cur = cost(x), e = cur.r.reduce((a2, b2) => a2 + b2 * b2, 0);
      for (let it = 0; it < 30; it++) {
        const J = [];
        for (let j = 0; j < 6; j++) { const h = j < 3 ? 0.0005 : 0.01; const x2 = x.slice(); x2[j] += h; J.push(cost(x2).r.map((v, i) => (v - cur.r[i]) / h)); }
        const A = J.map((a2) => J.map((b2) => a2.reduce((s2, v, i) => s2 + v * b2[i], 0)));
        for (let k2 = 0; k2 < 6; k2++) A[k2][k2] += 1e-3 + A[k2][k2] * 0.1;
        const g = J.map((a2) => -a2.reduce((s2, v, i) => s2 + v * cur.r[i], 0));
        const dx = solveLin(A, g);
        if (!dx) break;
        let ok = false, step = 1;
        for (let ls = 0; ls < 5; ls++) { const x2 = x.map((v, i) => v + dx[i] * step); const c2 = cost(x2), e2 = c2.r.reduce((a2, b2) => a2 + b2 * b2, 0); if (e2 < e) { x = x2; cur = c2; e = e2; ok = true; break; } step *= 0.5; }
        if (!ok) break;
      }
      if (!best || e < best.e) best = { e, R: cur.R, K: cur.K, fin: cur.fin, roll, yaw };
    }
    this.prev = Object.fromEntries(best.fin.report.map((r) => [r.name, r.th]));
    this.ref = best;
    return best;
  }
  // grip flexibility over the stroke: at the frog the fingers flex, the knuckles rise and the hand turns towards the frog
  // (supination); towards the tip the fingers extend and the hand pronates onto the index. Returns {R, K} in BF.
  // force: contact force (N): the hand pronates onto the index to put weight into the string (cello 2.5, violin 3.5 deg / N)
  adapt(u, extra = [0, 0, 0, 0, 0, 0], force = 0) {
    const ref = this.reference();
    const f = clamp((0.5 - u) * 2, -1, 1);                  // +1 frog, -1 tip
    const cello = this.kind === 'cello';
    const pron = (cello ? 7 : 10) * DEG * -f + (cello ? 2.5 : 3.5) * DEG * clamp(force, 0, 4);   // about the stick axis (+x)
    const R = m3.mul(rotv(v3.add([pron, 0, 0], extra.slice(3, 6))), ref.R);
    const up = cello ? [0, 1, 0] : [0, 0, 1];
    const K = v3.add(v3.add(ref.K, v3.scale(up, 0.004 * f)), extra.slice(0, 3));
    return { R, K, flex: f };
  }
  // ---------------------------------------------------------------------------------------------- grip table (no pops)
  // The grip as a smooth function of the bow position u and the string level: solved once per bake on a canonical body by
  // continuation (each cell warm-started from its neighbour, so neighbouring cells sit on the same solution branch), then
  // interpolated per frame. ctxAt(u, level) -> { Tb, S, Rclav, arm, pole, poleWeight }.
  buildTable(ctxAt, nStrings, nu = 21) {
    const us = Array.from({ length: nu }, (_, i) => i / (nu - 1));
    const levels = Array.from({ length: (nStrings - 1) * 2 + 1 }, (_, i) => i / 2);
    const X = levels.map(() => new Array(nu)), TH = levels.map(() => new Array(nu));
    const cell = (il, iu, warm) => {
      this.prevX = warm ? warm.x.slice() : null;
      this.prev = warm ? Object.fromEntries(Object.entries(warm.th).map(([k, v]) => [k, v.slice()])) : (this.ref?.fin ? Object.fromEntries(this.ref.fin.report.map((q) => [q.name, q.th.slice()])) : null);
      const c = ctxAt(us[iu], levels[il]);
      this.proxW = warm ? 0.6 : 0.05;            // neighbouring cells stay on the same drape branch
      const r = this.solve(c.Tb, us[iu], c, 12, true);
      this.proxW = 0.05;
      X[il][iu] = r.x.slice(); TH[il][iu] = Object.fromEntries(r.report.map((q) => [q.name, q.th.slice()]));
      return { x: X[il][iu], th: TH[il][iu] };
    };
    const il0 = Math.floor((levels.length - 1) / 2), iu0 = Math.round((nu - 1) / 2);
    const start = cell(il0, iu0, null);
    let w = start; for (let iu = iu0 + 1; iu < nu; iu++) w = cell(il0, iu, w);
    w = start; for (let iu = iu0 - 1; iu >= 0; iu--) w = cell(il0, iu, w);
    for (const dir of [1, -1]) for (let il = il0 + dir; il >= 0 && il < levels.length; il += dir) for (let iu = 0; iu < nu; iu++) cell(il, iu, { x: X[il - dir][iu], th: TH[il - dir][iu] });
    this.table = { us, levels, X, TH };
    this.prevX = null; this.prev = null;
    return this.table;
  }
  // bilinear lookup of the grip table
  lookup(u, level) {
    const T = this.table, nu = T.us.length, nl = T.levels.length;
    const fu = clamp(u, 0, 1) * (nu - 1), fl = clamp(level, 0, T.levels[nl - 1]) * 2;
    const u0 = Math.min(nu - 2, Math.floor(fu)), l0 = Math.min(nl - 2, Math.floor(fl)), a = fu - u0, b = fl - l0;
    const mix = (A, B, C, D) => A.map((v, i) => (1 - a) * (1 - b) * v + a * (1 - b) * B[i] + (1 - a) * b * C[i] + a * b * D[i]);
    const x = mix(T.X[l0][u0], T.X[l0][u0 + 1], T.X[l0 + 1][u0], T.X[l0 + 1][u0 + 1]);
    const th = Object.fromEntries(NAMES.map((n) => [n, mix(T.TH[l0][u0][n], T.TH[l0][u0 + 1][n], T.TH[l0 + 1][u0][n], T.TH[l0 + 1][u0 + 1][n])]));
    return { x, th };
  }
  // per frame from the table: hand in BF and finger postures interpolated (smooth in u and level), the arm by IK, the fingers
  // refined a few iterations towards the stick with a strong pull to the table's posture (keeps them on one branch).
  // mod: { flex (extra finger flex share), dx: [6] extra hand-in-BF offset } for the bow-change give etc.
  // mod.TbHand / mod.TbWrist: the bow's transform a little ahead in time (measured leads): the knuckles are placed where the
  // bow will be, the arm's wrist further ahead, and the fingers on the actual stick absorb the difference (finger and wrist give
  // at bow changes). mod.force: contact force (pronation).
  solveTable(Tb, u, level, ctx, mod = {}) {
    const { x: x0, th } = this.lookup(u, level);
    const xT = mod.dx ? x0.map((v, i) => v + mod.dx[i]) : x0;
    const place = (x) => {
      const a = this.adapt(u, x, mod.force || 0);
      const hb = this._handBF(a.R, a.K);
      const Th = mod.TbHand || Tb;
      let Rh = m3.mul(Th.R, hb.R), W = v3.add(m3.mulv(Th.R, hb.p), Th.p);
      if (mod.TbWrist) {
        // the wrist leads the knuckles: the forearm end is where the bow's frog will be a little later; the hand turns about the
        // wrist so the knuckles stay at their own (less advanced) place
        const Kh = v3.add(m3.mulv(Th.R, a.K), Th.p);
        const W2 = v3.add(m3.mulv(mod.TbWrist.R, hb.p), mod.TbWrist.p);
        Rh = m3.mul(m3.between(v3.sub(Kh, W), v3.sub(Kh, W2)), Rh); W = W2;
      }
      return { a, hb, Rh, W };
    };
    const armOpts = (coarse) => ({ ...this.armSd, poleWeight: ctx.poleWeight ?? 1.0, range: ctx.phi0 != null ? 35 * DEG : 80 * DEG, center: ctx.phi0, centerW: +(process.env.BH_CW ?? this.centerW ?? 1), coarse });
    // round 4: a small per-frame refinement of the hand within the hold (6 DOF, regularised 5 mm / 10 deg to the table and
    // 1 mm / 1.5 deg to the previous frame). The table is solved on the body at the first frame; near full extension (the tip,
    // the far string) a few cm of trunk sway changed the wrist by 40-60 deg (cello on body E: dev -61, short 23 mm). Now the
    // hand gives within the grip so the wrist stays near neutral and the arm in reach; the fingers follow on the stick.
    let dx = [0, 0, 0, 0, 0, 0];
    const vl = this.kind !== 'cello';
    // the hand turns about the fingers' contacts on the stick (the grip's centre, BF), not about the knuckles: d = [pos, rot]
    // -> the hand-in-BF offset that rotates the hand by rot about the pivot and moves it by pos
    const piv = v3.lerp(this.gripTarget('thumb').p, this.gripTarget('middle').p, 0), K0 = this.adapt(u, xT, mod.force || 0).K;
    const toX = (d) => { const rv = d.slice(3, 6), Rr = rotv(rv), kc = v3.sub(K0, piv); const sh = v3.sub(m3.mulv(Rr, kc), kc); return [d[0] + sh[0], d[1] + sh[1], d[2] + sh[2], ...rv]; };
    if (this.refine !== false && !process.env.NOREFINE) {
      const prevDx = ctx.dx0 || null;
      // round 8: centerW (the swivel's pull to the previous frame, arm.js) 4 -> 1: at 4 the bow arm kept its history (cello windows 1-3 deg off the take)
    const PSC = +(process.env.BH_PREV ?? this.prevScale ?? 1), RIT = +(process.env.BH_RIT ?? this.refineIt ?? 3);
      if (prevDx) dx = prevDx.slice();
      const res = (d) => {
        const dd = toX(d), pl = place(xT.map((v, i) => v + dd[i]));
        const so = ctx.arm.solve(ctx.S, pl.W, pl.Rh, ctx.pole, armOpts(true));
        const w = so.wrist;
        const r = [w.flex / ((vl ? 22 : 24) * DEG), w.dev / ((vl ? 9 : 7) * DEG), Math.max(0, Math.abs(w.twist) - 70 * DEG) / (15 * DEG), so.short * 1000 / 1.5];
        // the thumb (and the placed pinky) stay on their places with the table's finger posture: the hand turns around them
        for (const f of ['thumb', ...(this.fixed.has('pinky') ? ['pinky'] : [])]) {
          const ch = this.chains[f], gt = this.gripTarget(f), hw = { R: pl.Rh, p: pl.W };
          const fk = ch.fk(f === 'thumb' ? hw : this.metaFrom(hw, f), th[f]);
          const sp = ch.support(fk[this.grip[f].seg === 2 ? 1 : 2], this.seg[f], v3.neg(m3.mulv(Tb.R, gt.n)));
          r.push(v3.dist(sp, v3.add(m3.mulv(Tb.R, gt.p), Tb.p)) * 1000 / (f === 'thumb' ? 1.5 : 3));
        }
        {
          // the index stays on the stick (its middle phalanx: distance of its nearest skin to the stick surface)
          const ch = this.chains.index, hw = { R: pl.Rh, p: pl.W }, fk = ch.fk(this.metaFrom(hw, 'index'), th.index), T2 = fk[this.grip.index.seg === 2 ? 1 : 2];
          const st = this.bow.stickAt(this.grip.index.x), a0 = v3.add(m3.mulv(Tb.R, st.p), Tb.p), ad = m3.mulv(Tb.R, [1, 0, 0]);
          let mn = Infinity;
          for (const q of this.seg.index.pts) { const rel = v3.sub(v3.add(T2.p, m3.mulv(T2.R, q)), a0); mn = Math.min(mn, v3.len(v3.sub(rel, v3.scale(ad, v3.dot(rel, ad)))) - st.r); }
          r.push(mn * 1000 / 3);
        }
        for (let i = 0; i < 6; i++) r.push(d[i] / (i < 3 ? 0.005 : 10 * DEG));
        // round 8: prevScale (style / BH_PREV) softens the pull to the previous frame's give so the hand forgets its history in ~1 s
        if (prevDx) for (let i = 0; i < 6; i++) r.push((d[i] - prevDx[i]) / ((i < 3 ? 0.001 : 1.5 * DEG) * PSC));
        return r;
      };
      let cur = res(dx), e = cur.reduce((q, v) => q + v * v, 0);
      for (let it = 0; it < RIT; it++) {
        const J = [];
        for (let j = 0; j < 6; j++) { const h = j < 3 ? 0.0004 : 0.006; const d2 = dx.slice(); d2[j] += h; J.push(res(d2).map((v, i) => (v - cur[i]) / h)); }
        const A2 = J.map((a2) => J.map((b2) => a2.reduce((q, v, i) => q + v * b2[i], 0)));
        for (let k = 0; k < 6; k++) A2[k][k] += 1e-3 + A2[k][k] * 0.05;
        const g = J.map((a2) => -a2.reduce((q, v, i) => q + v * cur[i], 0));
        const st = solveLin(A2, g);
        if (!st) break;
        let ok = false, step = 1;
        for (let ls = 0; ls < 3; ls++) { const d2 = dx.map((v, i) => v + st[i] * step); const c2 = res(d2), e2 = c2.reduce((q, v) => q + v * v, 0); if (e2 < e) { dx = d2; cur = c2; e = e2; ok = true; break; } step *= 0.5; }
        if (!ok) break;
      }
    }
    const dX = toX(dx), x = xT.map((v, i) => v + dX[i]);
    const { a, hb, Rh, W } = place(x);
    const sol = ctx.arm.solve(ctx.S, W, Rh, ctx.pole, armOpts(false));
    this.lastDx = dx;
    const handW = { R: Rh, p: sol.W };
    // where the arm falls short the fingers keep the table's grip shape (continuously: the pull to it grows with the shortfall)
    this.prev = th; this.proxW = 4 + 60 * smooth(sol.short / 0.012);
    const fin = this.solveFingers(Tb, handW, 4, false, a.flex + (mod.flex || 0));
    // frame to frame: no bow finger turns more than 12 deg per frame (round 4: with the per-frame hand give the violin's ring
    // finger on the frog face flipped between drape branches, 27-35 pop frames per take)
    if (ctx.dx0 && this.lastFrameTh) {
      for (const rep of fin.report) {
        const pv = this.lastFrameTh[rep.name]; if (!pv) continue;
        const d = rep.th.map((v, i) => v - pv[i]), big = Math.max(...d.map(Math.abs)), lim = 12 * DEG;
        if (big > lim) {
          const ch = this.chains[rep.name]; rep.th = ch.clampP(pv.map((v, i) => v + d[i] * lim / big));
          ch.locals(rep.th).forEach((lr, j) => { fin.locals[ch.c.names[j]] = lr; });
        }
      }
    }
    this.lastFrameTh = Object.fromEntries(fin.report.map((q) => [q.name, q.th.slice()]));
    this.proxW = 0.05;
    const K = v3.add(m3.mulv(Tb.R, a.K), Tb.p);
    return { locals: { ...ctx.arm.locals(ctx.Rclav, sol, Rh), ...fin.locals }, report: fin.report, sol, K, x, Rh, hb, th, flex: a.flex + (mod.flex || 0) };
  }

  // The hand placed directly (rest <-> play transitions, Performer): fingers on the bow from the grip table's posture at (u,
  // level); the bow transform follows from the hand: Tb = hand o (hand in BF)^-1.
  holdFromHand(handW, sol, u, level, ctx) {
    const { x, th } = this.lookup(u, level);
    const a = this.adapt(u, x), hb = this._handBF(a.R, a.K);
    const R = m3.mul(handW.R, m3.T(hb.R)), Tb = { R, p: v3.sub(handW.p, m3.mulv(R, hb.p)) };
    this.prev = th; this.proxW = 60;
    const fin = this.solveFingers(Tb, handW, 4, false, a.flex);
    this.proxW = 0.05;
    return { Tb, locals: { ...ctx.arm.locals(ctx.Rclav, sol, handW.R), ...fin.locals }, report: fin.report, sol, K: v3.add(m3.mulv(Tb.R, a.K), Tb.p), x, Rh: handW.R };
  }

  // virtual: the fingers are solved at the hand's intended place on the bow even where the arm falls short (grip table)
  solve(Tb, u, ctx, itersMax = null, virtual = false) {
    this.reference();
    const evalX = (x, iters, commit) => {
      const a = this.adapt(u, x);
      const hb = this._handBF(a.R, a.K);
      const Rh = m3.mul(Tb.R, hb.R), W = v3.add(m3.mulv(Tb.R, hb.p), Tb.p);
      const sol = ctx.arm.solve(ctx.S, W, Rh, ctx.pole, { ...this.armSd, poleWeight: ctx.poleWeight ?? 1.0, coarse: !commit, range: 80 * DEG });
      const handW = { R: Rh, p: virtual ? W : sol.W };
      const fin = this.solveFingers(Tb, handW, iters, commit, a.flex);
      const r = [];
      for (const f of fin.report) { r.push(f.err_mm / (f.name === 'thumb' || f.name === 'middle' ? 0.5 : 1.0)); r.push(f.dev / 15); }
      const w = sol.wrist, vl = this.kind !== 'cello';
      // the wrist counts more and the hand may turn further within the hold (violin round 3: the deviation was 40 deg; cello
      // round 4 on body E: 37 deg p95 towards the tip). The hand-stick angle really changes over the stroke (the fingers' slant
      // on the stick opens towards the tip), so the hand turns within the hold rather than the wrist breaking.
      r.push(w.flex / ((vl ? 22 : 24) * DEG), w.dev / ((this.var.devSd ?? (vl ? 9 : 5)) * DEG), Math.max(0, Math.abs(w.twist) - 70 * DEG) / (15 * DEG), sol.short * 1000 / 2);
      r.push(...x.slice(0, 3).map((v) => v / 0.008), ...x.slice(3, 6).map((v) => v / ((this.var.rotSd ?? (vl ? 20 : 35)) * DEG)));
      if (this.prevX) r.push(...x.slice(0, 3).map((v, i) => (v - this.prevX[i]) / 0.004), ...x.slice(3, 6).map((v, i) => (v - this.prevX[i + 3]) / (4 * DEG)));
      return { r, sol, fin, Rh };
    };
    let x = this.prevX ? this.prevX.slice() : [0, 0, 0, 0, 0, 0];
    let cur = evalX(x, 10, false), e = cur.r.reduce((a2, b2) => a2 + b2 * b2, 0);
    for (let it = 0; it < (itersMax ?? (this.prevX ? 5 : 20)); it++) {
      const J = [];
      for (let j = 0; j < 6; j++) { const hh = j < 3 ? 0.0004 : 0.006; const x2 = x.slice(); x2[j] += hh; J.push(evalX(x2, 6, false).r.map((v, i) => (v - cur.r[i]) / hh)); }
      const A = J.map((a2) => J.map((b2) => a2.reduce((s2, v, i) => s2 + v * b2[i], 0)));
      for (let k = 0; k < 6; k++) A[k][k] += 1e-3 + A[k][k] * 0.05;
      const g = J.map((a2) => -a2.reduce((s2, v, i) => s2 + v * cur.r[i], 0));
      const dx = solveLin(A, g);
      if (!dx) break;
      let step = 1, ok = false;
      for (let ls = 0; ls < 4; ls++) { const x2 = x.map((v, i) => v + dx[i] * step); const c2 = evalX(x2, 10, false), e2 = c2.r.reduce((a2, b2) => a2 + b2 * b2, 0); if (e2 < e) { x = x2; cur = c2; e = e2; ok = true; break; } step *= 0.5; }
      if (!ok) break;
    }
    this.prevX = x;
    const fin = evalX(x, 30, true);
    const K = v3.add(m3.mulv(Tb.R, this.adapt(u, x).K), Tb.p);
    return { locals: { ...ctx.arm.locals(ctx.Rclav, fin.sol, fin.Rh), ...fin.fin.locals }, report: fin.fin.report, sol: fin.sol, K, x };
  }
}

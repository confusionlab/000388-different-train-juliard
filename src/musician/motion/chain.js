// Finger and thumb chains on the MetaHuman hand: anatomical joint parameters, FK, contact points on the REAL skin
// (the phalanx's skinned vertices), and a damped least-squares solver with joint limits.
//
// Parameters per chain (radians, relative to the MetaHuman rest pose; anatomical angle = rest angle + parameter):
//   fingers: [mcpFlex, mcpAbd, pipFlex, dipFlex]       thumb: [cmcFlex, cmcAbd, mcpFlex, ipFlex, cmcRoll]
import { v3, m3, DEG, clamp } from './math.js';

// anatomical limits (degrees from a straight finger; abduction from the rest spread). Sources: Hume et al. 1990 (functional
// ranges), Kapandji, The Physiology of the Joints vol. 1; DIP slight hyperextension allowed for pressing pads (string players).
export const LIMITS = {
  finger: { mcpFlex: [-15, 90], mcpAbd: [-25, 25], pipFlex: [0, 105], dipFlex: [-12, 80] },
  // per-finger abduction ranges (deg, + = towards the thumb side for that hand's frame is resolved by the axis sign)
  abd: { index: [-28, 28], middle: [-18, 18], ring: [-20, 20], pinky: [-32, 32] },
  thumb: { cmcFlex: [-25, 45], cmcAbd: [-25, 45], mcpFlex: [-10, 60], ipFlex: [-15, 80], cmcRoll: [-30, 30] },
};

export class Chain {
  constructor(rig, sd, f) {
    this.rig = rig; this.sd = sd; this.f = f;
    this.c = rig.chain(sd, f);
    this.thumb = f === 'thumb';
    this.bones = this.c.names.map((n) => rig.bone(n));
    this.seg3 = rig.segmentLocal(sd, `${f}3`);
    this.seg2 = rig.segmentLocal(sd, `${f}2`);
    this.seg1 = rig.segmentLocal(sd, `${f}1`);
    this.nP = this.thumb ? 5 : 4;
    const L = this.thumb ? LIMITS.thumb : LIMITS.finger;
    const rf = this.c.restFlex;
    // limits in parameter space (relative to rest)
    if (this.thumb) this.lim = [[L.cmcFlex[0] * DEG, L.cmcFlex[1] * DEG], [L.cmcAbd[0] * DEG, L.cmcAbd[1] * DEG], [L.mcpFlex[0] * DEG - rf[1], L.mcpFlex[1] * DEG - rf[1]], [L.ipFlex[0] * DEG - rf[2], L.ipFlex[1] * DEG - rf[2]], [L.cmcRoll[0] * DEG, L.cmcRoll[1] * DEG]];
    else this.lim = [[L.mcpFlex[0] * DEG - rf[0], L.mcpFlex[1] * DEG - rf[0]], [LIMITS.abd[f][0] * DEG, LIMITS.abd[f][1] * DEG], [L.pipFlex[0] * DEG - rf[1], L.pipFlex[1] * DEG - rf[1]], [L.dipFlex[0] * DEG - rf[2], L.dipFlex[1] * DEG - rf[2]]];
    // collision proxies from the real skin: per phalanx a subsample of its skin points (bone rest frame) and a capsule radius
    // (median distance of its skin from the joint-to-joint axis)
    this.samples = [1, 2, 3].map((k) => { const pts = rig.segmentLoose(sd, f, k, 0.5).pts; const step = Math.max(1, Math.floor(pts.length / 14)); return pts.filter((_, i) => i % step === 0); });
    this.radius = [1, 2, 3].map((k, j) => {
      const pts = rig.segmentLoose(sd, f, k, 0.5).pts, len = this.c.lengths[j];
      const ax = m3.tmulv(this.bones[j].R, this.c.joints[j].dirW);
      const d = pts.map((q) => { const t = clamp(v3.dot(q, ax), 0, len); return v3.len(v3.sub(q, v3.scale(ax, t))); }).sort((a, b) => a - b);
      return d.length ? d[Math.floor(d.length / 2)] : 0.007;
    });
    this.axisL = [0, 1, 2].map((j) => m3.tmulv(this.bones[j].R, this.c.joints[j].dirW));
  }
  // world skin sample points of all three phalanges for an FK result
  skinPoints(fk) { const out = []; for (let j = 0; j < 3; j++) for (const q of this.samples[j]) out.push(v3.add(fk[j].p, m3.mulv(fk[j].R, q))); return out; }
  // capsules (joint -> next joint / tip, radius) for an FK result
  capsules(fk) { return [0, 1, 2].map((j) => ({ a: fk[j].p, b: v3.add(fk[j].p, v3.scale(m3.mulv(fk[j].R, this.axisL[j]), this.c.lengths[j])), r: this.radius[j] })); }
  // deepest penetration (m, >= 0) of this chain's middle / end phalanx skin into a set of capsules
  overlap(fk, caps, shrink = 0.0008) {
    let worst = 0;
    for (let j = 1; j < 3; j++) for (const q of this.samples[j]) {
      const p = v3.add(fk[j].p, m3.mulv(fk[j].R, q));
      for (const c of caps) {
        const ab = v3.sub(c.b, c.a), t = clamp(v3.dot(v3.sub(p, c.a), ab) / v3.dot(ab, ab), 0, 1);
        const d = v3.dist(p, v3.madd(c.a, ab, t)) - (c.r - shrink);
        if (-d > worst) worst = -d;
      }
    }
    return worst;
  }

  // anatomical angles (deg) of a parameter vector, for reports
  anat(th) {
    const rf = this.c.restFlex;
    if (this.thumb) return { cmcFlex: th[0] / DEG, cmcAbd: th[1] / DEG, mcpFlex: (rf[1] + th[2]) / DEG, ipFlex: (rf[2] + th[3]) / DEG, cmcRoll: th[4] / DEG };
    return { mcpFlex: (rf[0] + th[0]) / DEG, mcpAbd: th[1] / DEG, pipFlex: (rf[1] + th[2]) / DEG, dipFlex: (rf[2] + th[3]) / DEG };
  }
  // parameters from anatomical angles (deg)
  fromAnat(a) {
    const rf = this.c.restFlex;
    if (this.thumb) return [a.cmcFlex * DEG, a.cmcAbd * DEG, a.mcpFlex * DEG - rf[1], a.ipFlex * DEG - rf[2], (a.cmcRoll || 0) * DEG];
    return [a.mcpFlex * DEG - rf[0], a.mcpAbd * DEG, a.pipFlex * DEG - rf[1], a.dipFlex * DEG - rf[2]];
  }
  clampP(th) { return th.map((x, i) => clamp(x, this.lim[i][0], this.lim[i][1])); }

  // local rotations of the three bones for parameters th
  locals(th) {
    const L = this.c.local, b = this.bones;
    if (this.thumb) {
      // CMC: flexion (across the palm), abduction (away from the palm) and a small axial roll (opposition)
      const r0 = m3.mul(m3.axisAngle(L[0].dir, th[4]), m3.mul(m3.axisAngle(L[0].abd, th[1]), m3.axisAngle(L[0].flex, th[0])));
      return [m3.mul(r0, b[0].lR), m3.mul(m3.axisAngle(L[1].flex, th[2]), b[1].lR), m3.mul(m3.axisAngle(L[2].flex, th[3]), b[2].lR)];
    }
    return [m3.mul(m3.mul(m3.axisAngle(L[0].abd, th[1]), m3.axisAngle(L[0].flex, th[0])), b[0].lR), m3.mul(m3.axisAngle(L[1].flex, th[2]), b[1].lR), m3.mul(m3.axisAngle(L[2].flex, th[3]), b[2].lR)];
  }
  // world transforms of the three bones given the parent's world transform {R, p}
  fk(parent, th) {
    const lr = this.locals(th), out = [];
    let R = parent.R, p = parent.p;
    for (let k = 0; k < 3; k++) {
      p = v3.add(p, m3.mulv(R, this.bones[k].lp));
      R = m3.mul(R, lr[k]);
      out.push({ R, p });
    }
    return out;
  }
  // smooth support point of a phalanx's skin in world direction d (the skin point farthest along d, soft-max over the
  // rigid vertices with a 0.35 mm temperature so it moves continuously across the mesh)
  support(T, seg, d, tau = 0.00035) {
    const dl = m3.tmulv(T.R, d);
    let mx = -Infinity;
    const s = seg.pts.map((q) => { const v = q[0] * dl[0] + q[1] * dl[1] + q[2] * dl[2]; if (v > mx) mx = v; return v; });
    let w = 0, x = 0, y = 0, z = 0;
    for (let i = 0; i < s.length; i++) {
      const e = Math.exp((s[i] - mx) / tau);
      if (e < 1e-6) continue;
      w += e; x += e * seg.pts[i][0]; y += e * seg.pts[i][1]; z += e * seg.pts[i][2];
    }
    return v3.add(T.p, m3.mulv(T.R, [x / w, y / w, z / w]));
  }
  tip(T3) { return v3.add(T3.p, m3.mulv(T3.R, this.rig.hands[this.sd].segments[`${this.f}3`].tip)); }
  // direction of the end phalanx (DIP -> tip) in world
  axis3(T3) { return v3.norm(v3.sub(this.tip(T3), T3.p)); }

  // damped least squares: residual(fk, th) -> array; returns the best parameters
  solve(parent, th0, residual, iters = 18, lambda = 1e-4) {
    let th = this.clampP(th0.slice());
    let r = residual(this.fk(parent, th), th), e = r.reduce((a, b) => a + b * b, 0);
    const n = this.nP, h = 1e-4;
    for (let it = 0; it < iters; it++) {
      const J = [];
      for (let j = 0; j < n; j++) {
        const t2 = th.slice(); t2[j] += h;
        const r2 = residual(this.fk(parent, t2), t2);
        J.push(r2.map((v, i) => (v - r[i]) / h));
      }
      // (J^T J + lambda I) dx = -J^T r
      const A = Array.from({ length: n }, (_, a) => Array.from({ length: n }, (_, b) => J[a].reduce((s, v, i) => s + v * J[b][i], 0) + (a === b ? lambda * (1 + J[a].reduce((s, v) => s + v * v, 0) * 1e-3) : 0)));
      const g = J.map((col) => -col.reduce((s, v, i) => s + v * r[i], 0));
      const dx = solveLin(A, g);
      if (!dx) break;
      let step = 1, ok = false;
      for (let ls = 0; ls < 6; ls++) {
        const t2 = this.clampP(th.map((v, i) => v + dx[i] * step));
        const r2 = residual(this.fk(parent, t2), t2), e2 = r2.reduce((a, b) => a + b * b, 0);
        if (e2 < e) { th = t2; r = r2; e = e2; ok = true; break; }
        step *= 0.5;
      }
      if (!ok || e < 1e-14) break;
    }
    return { th, err: e, res: r };
  }
}

// Temporal coherence for a chain's solution th against the previous frame's prev: if any joint moves more than `lim` (rad) in
// one frame, a contact-bearing chain is re-solved from prev with a strong proximal term (kept if its contact error stays within
// 0.3 mm, else the target itself jumped and the jump stands), a free chain is velocity-limited per joint.
export function coherentStep(ch, parent, th, prev, resid, contact, lim, iters, contactErr) {
  const dd = th.map((v, i) => v - prev[i]);
  const dmax = Math.max(ch.thumb ? Math.hypot(dd[0], dd[1], dd[4]) : Math.hypot(dd[0], dd[1]), ...dd.slice(2, 4).map(Math.abs));
  if (dmax <= lim) return th;
  if (contact) {
    // round 4: a ladder of weaker pulls to the previous frame; the first (= nearest to it) that still holds the contact within
    // 0.3 mm wins. One strong pull alone often missed the contact and the full branch jump was taken (the cello's pressed
    // index / pinky popped 25-58 deg in a frame when the hand frame moved with an extension or a vibrato).
    let start = prev;
    for (const wp of [0.6, 0.3, 0.15, 0.07]) {
      const prox = (fk, t2) => { const r = resid(fk, t2); for (let i = 0; i < t2.length; i++) r.push((t2[i] - prev[i]) / lim * wp); return r; };
      const s2 = ch.solve(parent, start, prox, iters);
      if (contactErr(ch.fk(parent, s2.th)) < 0.0003) return s2.th;
      start = s2.th;
    }
    return th;
  }
  // velocity limit: the whole step scaled so no joint (the thumb's CMC: its three parameters together) turns more than lim
  const d = th.map((v, i) => v - prev[i]);
  const cmc = ch.thumb ? Math.hypot(d[0], d[1], d[4]) : Math.hypot(d[0], d[1]);
  const big = Math.max(cmc, ...d.slice(2, 4).map(Math.abs));
  const k = big > lim ? lim / big : 1;
  return ch.clampP(prev.map((v, i) => v + d[i] * k));
}

export function solveLin(A, b) {
  const n = b.length, M = A.map((row, i) => [...row, b[i]]);
  for (let c = 0; c < n; c++) {
    let p = c;
    for (let r = c + 1; r < n; r++) if (Math.abs(M[r][c]) > Math.abs(M[p][c])) p = r;
    if (Math.abs(M[p][c]) < 1e-14) return null;
    [M[c], M[p]] = [M[p], M[c]];
    for (let r = 0; r < n; r++) {
      if (r === c) continue;
      const f = M[r][c] / M[c][c];
      for (let k = c; k <= n; k++) M[r][k] -= f * M[c][k];
    }
  }
  return M.map((row, i) => row[n] / row[i]);
}

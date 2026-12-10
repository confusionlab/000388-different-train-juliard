// Arms by analytic two-bone IK with an anatomical elbow: the elbow is a hinge (no twist between upper arm and forearm; the
// hinge axis is the MetaHuman's, measured from the rest pose), the swivel (elbow position around the shoulder-wrist line) is
// chosen to keep the wrist close to neutral while honouring a style preference and staying out of the torso, and the
// forearm's pronation / supination is taken by the lowerarm twist bones (as the MetaHuman's rig logic does).
import { v3, m3, DEG, clamp } from './math.js';

export class Arm {
  constructor(rig, sd) {
    this.rig = rig; this.sd = sd;
    const ua = rig.bone(`upperarm_${sd}`), la = rig.bone(`lowerarm_${sd}`), ha = rig.bone(`hand_${sd}`);
    this.ua = ua; this.la = la; this.ha = ha;
    this.L1 = v3.dist(ua.p, la.p); this.L2 = v3.dist(la.p, ha.p);
    const n = v3.norm(v3.cross(v3.sub(la.p, ua.p), v3.sub(ha.p, la.p)));     // hinge axis (world, rest)
    this.hingeU = m3.tmulv(ua.R, n); this.hingeL = m3.tmulv(la.R, n);
    this.dirU = m3.tmulv(ua.R, v3.norm(v3.sub(la.p, ua.p))); this.dirL = m3.tmulv(la.R, v3.norm(v3.sub(ha.p, la.p)));
    // hand frame at rest relative to the forearm: long axis (wrist -> middle MCP), palmar direction
    const mid = rig.bone(`middle_01_${sd}`).p;
    this.handAxisH = m3.tmulv(ha.R, v3.norm(v3.sub(mid, ha.p)));
    this.palmarH = m3.tmulv(ha.R, rig.hands[sd].palmar);
    this.twist = [`lowerarm_twist_01_${sd}`, `lowerarm_twist_02_${sd}`].map((n2) => rig.bone(n2));
    this.twistShare = [0.66, 0.33];                  // twist_01 is near the wrist, twist_02 near the elbow
  }

  // world rotation of a bone whose local direction `dirLocal` must point along `d` and local hinge `hLocal` along `h`
  static aim(dirLocal, hLocal, d, h) {
    const Bl = m3.frameXY(dirLocal, v3.cross(hLocal, dirLocal));
    const Bw = m3.frameXY(d, v3.cross(h, d));
    return m3.mul(Bw, m3.T(Bl));
  }

  // solve for shoulder position S (world), wrist target W, hand world rotation Rh, elbow swivel preference: `pole` (a world
  // direction the elbow should point to, from the shoulder-wrist line), `avoid` (optional function(elbowPos) -> penalty)
  solve(S, W, Rh, pole, opts = {}) {
    const L1 = this.L1, L2 = this.L2;
    let d = v3.sub(W, S), dist = v3.len(d);
    const maxR = (L1 + L2) * 0.9995, minR = Math.abs(L1 - L2) + 0.02;
    const short = Math.max(0, dist - maxR);
    const dc = clamp(dist, minR, maxR);
    const u = v3.norm(d);
    const a = (L1 * L1 - L2 * L2 + dc * dc) / (2 * dc);
    const r = Math.sqrt(Math.max(0, L1 * L1 - a * a));
    const C = v3.madd(S, u, a);
    // basis around the axis: e1 = pole made perpendicular, e2 = u x e1
    const e1 = v3.norm(v3.perp(pole, u)), e2 = v3.cross(u, e1);
    const elbowAt = (phi) => v3.add(C, v3.add(v3.scale(e1, r * Math.cos(phi)), v3.scale(e2, r * Math.sin(phi))));
    const wristCost = (phi) => {
      const E = elbowAt(phi);
      const Wc = v3.madd(S, u, dc);
      const res = this._bones(S, E, Wc, Rh);
      const w = this.wrist(res.Rl, Rh);
      let c = (w.flex / ((opts.flexSd ?? 55) * DEG)) ** 2 + (w.dev / ((opts.devSd ?? 22) * DEG)) ** 2 + (w.twist / (80 * DEG)) ** 2 * 0.5;
      c += (opts.poleWeight ?? 1.5) * (phi / (40 * DEG)) ** 2;
      if (opts.center !== undefined && opts.center !== null) c += (opts.centerW ?? 4) * ((phi - opts.center) / (12 * DEG)) ** 2;     // stay on the previous frame's branch (round 8: centerW)
      if (opts.avoid) c += opts.avoid(E);
      return c;
    };
    let phi = 0;
    if (Number.isFinite(opts.phi)) phi = opts.phi;          // round 6: the swivel given (a variable of the left hand's joint solve)
    else if (opts.free !== false) {
      // coarse scan then golden-section refinement around the best sample
      const c0 = opts.center ?? 0;
      let best = c0, bc = wristCost(c0);
      const range = opts.range ?? 70 * DEG;
      const NS = opts.coarse ? 6 : 14;
      for (let k = -NS; k <= NS; k++) { const p = c0 + (k / NS) * range; const c = wristCost(p); if (c < bc) { bc = c; best = p; } }
      let lo = best - range / NS, hi = best + range / NS;
      for (let it = 0; it < (opts.coarse ? 10 : 24); it++) { const m1 = lo + (hi - lo) * 0.382, m2 = lo + (hi - lo) * 0.618; if (wristCost(m1) < wristCost(m2)) hi = m2; else lo = m1; }
      phi = (lo + hi) / 2;
    }
    const E = elbowAt(phi);
    const Wc = v3.madd(S, u, dc);
    const res = this._bones(S, E, Wc, Rh);
    const w = this.wrist(res.Rl, Rh);
    return { ...res, E, W: Wc, short, phi, wrist: w };
  }

  _bones(S, E, W, Rh) {
    const h = v3.norm(v3.cross(v3.sub(E, S), v3.sub(W, E)));
    let hh = h;
    if (!isFinite(h[0]) || v3.len(v3.cross(v3.sub(E, S), v3.sub(W, E))) < 1e-8) hh = m3.mulv(this.ua.R, this.hingeU);
    const Ru = Arm.aim(this.dirU, this.hingeU, v3.sub(E, S), hh);
    const Rl = Arm.aim(this.dirL, this.hingeL, v3.sub(W, E), hh);
    return { Ru, Rl };
  }

  // wrist angles of the hand rotation Rh relative to the forearm rotation Rl: flexion (+ palmar), deviation, twist
  // (pronation +) relative to the MetaHuman rest relation
  wrist(Rl, Rh) {
    const Rrest = m3.mul(Rl, this.la.R ? m3.tmul(this.la.R, this.ha.R) : m3.I());   // hand at the rest wrist
    const D = m3.tmul(Rrest, Rh);                                                  // in the rest hand frame
    const ax = this.handAxisH, pal = this.palmarH, side = v3.norm(v3.cross(pal, ax));
    // swing-twist about the hand's long axis
    const a2 = m3.mulv(D, ax);
    const swingAx = v3.cross(ax, a2), s = v3.len(swingAx);
    const swingAng = Math.atan2(s, v3.dot(ax, a2));
    const Sw = s > 1e-9 ? m3.axisAngle(swingAx, swingAng) : m3.I();
    const Tw = m3.tmul(Sw, D);
    const p2 = m3.mulv(Tw, pal);
    const twist = Math.atan2(v3.dot(v3.cross(pal, p2), ax), v3.dot(pal, p2));
    // flexion: the axis tilting towards the palmar side; deviation: towards `side`
    const flex = Math.atan2(v3.dot(a2, pal), v3.dot(a2, ax));
    const dev = Math.atan2(v3.dot(a2, side), v3.dot(a2, ax));
    return { flex, dev, twist, swing: swingAng };
  }

  // locals for upper arm, forearm, hand and the twist bones, given the clavicle's world rotation
  locals(Rclav, sol, Rh) {
    const out = {};
    out[this.ua.name] = m3.tmul(Rclav, sol.Ru);
    out[this.la.name] = m3.tmul(sol.Ru, sol.Rl);
    out[this.ha.name] = m3.tmul(sol.Rl, Rh);
    // twist bones: a share of the forearm twist about the forearm's axis (their rest local times the twist)
    const tw = sol.wrist.twist;
    this.twist.forEach((b, i) => { out[b.name] = m3.mul(m3.axisAngle(this.dirL, tw * this.twistShare[i]), b.lR); });
    return out;
  }
}

// Shoulder girdle for reach: when the wrist target lies beyond a comfortable reach (share of the arm's length), the clavicle
// protracts / elevates towards it (up to maxDeg), the way a player brings the shoulder forward at the tip of the bow. Smooth in
// the target. Returns the clavicle's new local rotation (or the given one).
export function reachClavicle(rig, pose, sd, W, arm, comfort = 0.93, maxDeg = 20, travelMax = 0.06) {
  const clav = rig.bone(`clavicle_${sd}`), S = pose.p.get(`upperarm_${sd}`), C = pose.p.get(clav.name);
  const L = (arm.L1 + arm.L2);
  const need = v3.dist(S, W) - comfort * L;
  const Rc = pose.R.get(clav.name), Rp = pose.R.get(clav.parent);
  const lR = m3.tmul(Rp, Rc);
  if (need <= 0) return { lR, deg: 0 };
  // soft saturation of the shoulder travel (m) and the rotation that moves the shoulder towards the target about the clavicle root
  const len = v3.dist(C, S);
  const travel = travelMax * Math.tanh(need / travelMax);
  const ang = Math.min(maxDeg * DEG, Math.asin(Math.min(1, travel / len)));
  const d1 = v3.norm(v3.sub(S, C)), d2 = v3.norm(v3.sub(W, C));
  const ax = v3.cross(d1, d2);
  if (v3.len(ax) < 1e-9) return { lR, deg: 0 };
  const Rw = m3.mul(m3.axisAngle(ax, ang), Rc);
  return { lR: m3.tmul(Rp, Rw), deg: ang / DEG };
}

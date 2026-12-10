// Collision proxies on real surfaces: the character's body / head skin (tools/musician/bl_skin_extract.py: voxel-thinned skin
// points carried rigidly by their dominant bone) and the instrument's built mesh (tools/musician/bl_instrument_points.py:
// surface points in IF). Signed distances are point-to-nearest-surface-point along that point's normal (+ outside), good to
// about the voxel size (5 mm instrument, 5 mm head, 8 mm body), which is what clearances of 1-2 cm need.
import { v3, m3 } from './math.js';

// integer cell keys (|index| < GRID_LIM = 500 cells, 10 m at 2 cm) and the gap from x to the cell [lo, lo + c] along one axis, made
// 1e-6 cell smaller so that a point Math.floor() put in the cell is never outside its box by rounding
const GRID_LIM = 500;
const nkey = (i, j, k) => ((i + 512) * 1024 + (j + 512)) * 1024 + (k + 512);
const boxGap = (x, lo, c) => Math.max(0, (x < lo ? lo - x : x > lo + c ? x - lo - c : 0) - c * 1e-6);

// uniform grid over a point cloud with normals
export class PointCloud {
  constructor(pts, nrm, cell = 0.02) {
    this.P = pts; this.N = nrm; this.cell = cell;
    this.grid = new Map();
    // the same cells (the same index arrays) under integer keys: no string per looked-up cell ([speed], docs/MUSICIAN.md "Fast
    // iteration"); a cloud or a query beyond +-GRID_LIM cells uses the string keys
    this.cells = new Map(); this.numOk = true;
    pts.forEach((p, i) => {
      const ci = Math.floor(p[0] / cell), cj = Math.floor(p[1] / cell), ck = Math.floor(p[2] / cell);
      const k = this.key(ci, cj, ck);
      let L = this.grid.get(k);
      if (!L) { L = []; this.grid.set(k, L); }
      L.push(i);
      if (Math.abs(ci) >= GRID_LIM || Math.abs(cj) >= GRID_LIM || Math.abs(ck) >= GRID_LIM) this.numOk = false; else this.cells.set(nkey(ci, cj, ck), L);
    });
  }
  key(i, j, k) { return `${i},${j},${k}`; }
  // nearest surface point within maxR (m): { d (signed along the surface normal, + outside), dist, i } or null.
  // Exactly the full (2n+1)^3 cell scan's answer: the same cells in the same order, minus the cells whose box is farther than the best
  // point so far (none of their points can pass the strict d2 < bd test); integer keys instead of strings.
  nearest(q, maxR = 0.03) {
    const c = this.cell, n = Math.ceil(maxR / c);
    const ci = Math.floor(q[0] / c), cj = Math.floor(q[1] / c), ck = Math.floor(q[2] / c);
    if (!this.numOk || Math.abs(ci) + n >= GRID_LIM || Math.abs(cj) + n >= GRID_LIM || Math.abs(ck) + n >= GRID_LIM) return this.nearestStr(q, maxR);
    let best = -1, bd = maxR * maxR;
    const P = this.P, q0 = q[0], q1 = q[1], q2 = q[2];
    for (let a = -n; a <= n; a++) {
      const da = boxGap(q0, (ci + a) * c, c), da2 = da * da;
      if (da2 > bd) continue;
      for (let b = -n; b <= n; b++) {
        const db = boxGap(q1, (cj + b) * c, c), dab2 = da2 + db * db;
        if (dab2 > bd) continue;
        for (let e = -n; e <= n; e++) {
          const de = boxGap(q2, (ck + e) * c, c);
          if (dab2 + de * de > bd) continue;
          const L = this.cells.get(nkey(ci + a, cj + b, ck + e));
          if (!L) continue;
          for (let t = 0; t < L.length; t++) {
            const i = L[t], p = P[i], dx = q0 - p[0], dy = q1 - p[1], dz = q2 - p[2], d2 = dx * dx + dy * dy + dz * dz;
            if (d2 < bd) { bd = d2; best = i; }
          }
        }
      }
    }
    if (best < 0) return null;
    const p = this.P[best], nn = this.N[best];
    const dist = Math.sqrt(bd);
    const s = (q[0] - p[0]) * nn[0] + (q[1] - p[1]) * nn[1] + (q[2] - p[2]) * nn[2];
    return { d: s >= 0 ? dist : -dist, dist, i: best };
  }
  // the original full scan with string keys (clouds / queries beyond GRID_LIM)
  nearestStr(q, maxR = 0.03) {
    const c = this.cell, n = Math.ceil(maxR / c);
    const ci = Math.floor(q[0] / c), cj = Math.floor(q[1] / c), ck = Math.floor(q[2] / c);
    let best = -1, bd = maxR * maxR;
    for (let a = -n; a <= n; a++) for (let b = -n; b <= n; b++) for (let e = -n; e <= n; e++) {
      const L = this.grid.get(this.key(ci + a, cj + b, ck + e));
      if (!L) continue;
      for (const i of L) {
        const p = this.P[i], dx = q[0] - p[0], dy = q[1] - p[1], dz = q[2] - p[2], d2 = dx * dx + dy * dy + dz * dz;
        if (d2 < bd) { bd = d2; best = i; }
      }
    }
    if (best < 0) return null;
    const p = this.P[best], nn = this.N[best];
    const dist = Math.sqrt(bd);
    const s = (q[0] - p[0]) * nn[0] + (q[1] - p[1]) * nn[1] + (q[2] - p[2]) * nn[2];
    // inside a thin part the normal test is unreliable far from the surface; trust it near the surface
    return { d: s >= 0 ? dist : -dist, dist, i: best };
  }
  // smooth signed distance (m, + outside) for solvers (round 6): a Gaussian-weighted mean of the plane distances to the surface
  // points within R (moving-least-squares surface), continuous in q - nearest() flips sign between neighbouring surface points,
  // which stalled the left hand's least-squares steps. null when no point is within R.
  sdf(q, R = 0.01, sig = 0.003) {
    const c = this.cell, n = Math.ceil(R / c);
    const ci = Math.floor(q[0] / c), cj = Math.floor(q[1] / c), ck = Math.floor(q[2] / c);
    let w = 0, s = 0; const R2 = R * R, k2 = 1 / (sig * sig);
    const num = this.numOk && Math.abs(ci) + n < GRID_LIM && Math.abs(cj) + n < GRID_LIM && Math.abs(ck) + n < GRID_LIM;
    for (let a = -n; a <= n; a++) for (let b = -n; b <= n; b++) for (let e = -n; e <= n; e++) {
      // integer keys; a cell whose box is farther than R adds nothing (all its points fail d2 <= R2), so it is not looked up
      if (num) { const da = boxGap(q[0], (ci + a) * c, c), db = boxGap(q[1], (cj + b) * c, c), de = boxGap(q[2], (ck + e) * c, c); if (da * da + db * db + de * de > R2) continue; }
      const L = num ? this.cells.get(nkey(ci + a, cj + b, ck + e)) : this.grid.get(this.key(ci + a, cj + b, ck + e));
      if (!L) continue;
      for (const i of L) {
        const p = this.P[i], dx = q[0] - p[0], dy = q[1] - p[1], dz = q[2] - p[2], d2 = dx * dx + dy * dy + dz * dz;
        if (d2 > R2) continue;
        const wi = Math.exp(-d2 * k2) * (1 - d2 / R2) ** 2, nn = this.N[i];
        w += wi; s += wi * (dx * nn[0] + dy * nn[1] + dz * nn[2]);
      }
    }
    return w > 1e-12 ? s / w : null;
  }
  // subset by a predicate on the point (e.g. only the neck and the pegbox)
  filter(pred) {
    const P = [], N = [];
    this.P.forEach((p, i) => { if (pred(p, this.N[i])) { P.push(p); N.push(this.N[i]); } });
    return new PointCloud(P, N, this.cell);
  }
}

export class Skin {
  constructor(rig, json) {
    this.rig = rig; this.json = json;
    this.bones = json.bones;
    // segment of every skin bone: the first ancestor (or itself) among the main segments (helpers / twist bones follow them)
    const SEG = new Set(['head', 'neck_01', 'neck_02', 'pelvis', 'spine_01', 'spine_02', 'spine_03', 'spine_04', 'spine_05',
      ...['clavicle', 'upperarm', 'lowerarm', 'hand', 'thigh', 'calf', 'foot'].flatMap((n) => [`${n}_l`, `${n}_r`])]);
    this.groups = {};
    for (const bn of Object.keys(this.bones)) {
      let n = bn;
      while (n && !SEG.has(n)) n = rig.bone(n)?.parent;
      (this.groups[n || bn] = this.groups[n || bn] || []).push(bn);
    }
  }
  // skin bones of the given segments (e.g. ['thigh_l', 'calf_l'])
  of(segs) { return segs.flatMap((s) => this.groups[s] || []); }
  has(b) { return !!this.bones[b]; }
  // world points of the listed bones for a pose: [{p, n, bone}]
  world(pose, bones) {
    const out = [];
    for (const b of bones) {
      const s = this.bones[b]; if (!s) continue;
      const R = pose.R.get(b), P0 = pose.p.get(b);
      if (!R) continue;
      // rest frame -> world: the rig's bone frames are the rest frames rotated by the pose
      s.pts.forEach((q, i) => out.push({ p: v3.add(P0, m3.mulv(R, q)), n: m3.mulv(R, s.nrm[i]), bone: b }));
    }
    return out;
  }
  // points of a bone in the bone's rest frame
  local(b) { return this.bones[b]; }
}

// smooth minimum of values (temperature tau): close to the min, differentiable
export function softmin(vals, tau) {
  let mn = Infinity;
  for (const v of vals) if (v < mn) mn = v;
  if (!isFinite(mn)) return mn;
  let s = 0;
  for (const v of vals) s += Math.exp(-(v - mn) / tau);
  return mn - tau * Math.log(s);
}

// clearance of world points against a point cloud held by the rigid transform T (cloud frame -> world): the smallest signed
// distances; returns { min, soft, worst: {p, d} }
export function clearance(points, cloud, T, maxR = 0.05, tau = 0.002) {
  const ds = [];
  let worst = null;
  for (const q of points) {
    const ql = m3.tmulv(T.R, v3.sub(q.p || q, T.p));
    const r = cloud.nearest(ql, maxR);
    if (!r) continue;
    ds.push(r.d);
    if (!worst || r.d < worst.d) worst = { p: q.p || q, d: r.d, bone: q.bone };
  }
  return { min: worst ? worst.d : maxR, soft: ds.length ? softmin(ds, tau) : maxR, worst, n: ds.length };
}

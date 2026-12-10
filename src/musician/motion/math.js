// Small linear algebra for the motion layer: 3-vectors as [x, y, z], 3x3 matrices as arrays of 3 COLUMNS
// (m[0] = x axis, m[1] = y axis, m[2] = z axis), quaternions [x, y, z, w]. Pure functions, no allocation tricks.

export const v3 = {
  add: (a, b) => [a[0] + b[0], a[1] + b[1], a[2] + b[2]],
  sub: (a, b) => [a[0] - b[0], a[1] - b[1], a[2] - b[2]],
  scale: (a, s) => [a[0] * s, a[1] * s, a[2] * s],
  madd: (a, b, s) => [a[0] + b[0] * s, a[1] + b[1] * s, a[2] + b[2] * s],
  dot: (a, b) => a[0] * b[0] + a[1] * b[1] + a[2] * b[2],
  cross: (a, b) => [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]],
  len: (a) => Math.hypot(a[0], a[1], a[2]),
  dist: (a, b) => Math.hypot(a[0] - b[0], a[1] - b[1], a[2] - b[2]),
  norm: (a) => { const l = Math.hypot(a[0], a[1], a[2]) || 1e-12; return [a[0] / l, a[1] / l, a[2] / l]; },
  lerp: (a, b, t) => [a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t, a[2] + (b[2] - a[2]) * t],
  neg: (a) => [-a[0], -a[1], -a[2]],
  // a made perpendicular to unit n
  perp: (a, n) => { const d = a[0] * n[0] + a[1] * n[1] + a[2] * n[2]; return [a[0] - n[0] * d, a[1] - n[1] * d, a[2] - n[2] * d]; },
};

export const m3 = {
  I: () => [[1, 0, 0], [0, 1, 0], [0, 0, 1]],
  // from rows (as stored in the rig file: R[i][j] = row i, column j)
  fromRows: (r) => [[r[0][0], r[1][0], r[2][0]], [r[0][1], r[1][1], r[2][1]], [r[0][2], r[1][2], r[2][2]]],
  toRows: (m) => [[m[0][0], m[1][0], m[2][0]], [m[0][1], m[1][1], m[2][1]], [m[0][2], m[1][2], m[2][2]]],
  cols: (x, y, z) => [x.slice(), y.slice(), z.slice()],
  mulv: (m, v) => [m[0][0] * v[0] + m[1][0] * v[1] + m[2][0] * v[2], m[0][1] * v[0] + m[1][1] * v[1] + m[2][1] * v[2], m[0][2] * v[0] + m[1][2] * v[1] + m[2][2] * v[2]],
  // transpose times v (inverse rotation)
  tmulv: (m, v) => [m[0][0] * v[0] + m[0][1] * v[1] + m[0][2] * v[2], m[1][0] * v[0] + m[1][1] * v[1] + m[1][2] * v[2], m[2][0] * v[0] + m[2][1] * v[1] + m[2][2] * v[2]],
  mul: (a, b) => [m3.mulv(a, b[0]), m3.mulv(a, b[1]), m3.mulv(a, b[2])],
  T: (m) => [[m[0][0], m[1][0], m[2][0]], [m[0][1], m[1][1], m[2][1]], [m[0][2], m[1][2], m[2][2]]],
  // a^T b
  tmul: (a, b) => [m3.tmulv(a, b[0]), m3.tmulv(a, b[1]), m3.tmulv(a, b[2])],
  // rotation about unit axis by angle (Rodrigues)
  axisAngle: (ax, ang) => {
    const [x, y, z] = v3.norm(ax), c = Math.cos(ang), s = Math.sin(ang), t = 1 - c;
    return [[t * x * x + c, t * x * y + s * z, t * x * z - s * y], [t * x * y - s * z, t * y * y + c, t * y * z + s * x], [t * x * z + s * y, t * y * z - s * x, t * z * z + c]];
  },
  // minimal rotation taking unit a to unit b
  between: (a, b) => {
    a = v3.norm(a); b = v3.norm(b);
    const c = v3.dot(a, b), ax = v3.cross(a, b), s = v3.len(ax);
    if (s < 1e-10) {
      if (c > 0) return m3.I();
      const p = Math.abs(a[0]) < 0.9 ? [1, 0, 0] : [0, 1, 0];
      return m3.axisAngle(v3.cross(a, p), Math.PI);
    }
    return m3.axisAngle(ax, Math.atan2(s, c));
  },
  // right-handed frame with x = a, y = b made perpendicular to a
  frameXY: (a, b) => { const x = v3.norm(a), y = v3.norm(v3.perp(b, x)); return [x, y, v3.cross(x, y)]; },
  frameYZ: (b, c) => { const y = v3.norm(b), z = v3.norm(v3.perp(c, y)); return [v3.cross(y, z), y, z]; },
  frameXZ: (a, c) => { const x = v3.norm(a), z = v3.norm(v3.perp(c, x)); return [x, v3.cross(z, x), z]; },
  frameZX: (c, a) => { const z = v3.norm(c), x = v3.norm(v3.perp(a, z)); return [x, v3.cross(z, x), z]; },
  // re-orthonormalise (Gram-Schmidt on x, y)
  ortho: (m) => m3.frameXY(m[0], m[1]),
  angle: (a, b) => { const r = m3.tmul(a, b); const tr = r[0][0] + r[1][1] + r[2][2]; return Math.acos(Math.max(-1, Math.min(1, (tr - 1) / 2))); },
};

export const quat = {
  fromM3: (m) => {
    // m columns; element (row i, col j) = m[j][i]
    const r00 = m[0][0], r11 = m[1][1], r22 = m[2][2], r01 = m[1][0], r10 = m[0][1], r02 = m[2][0], r20 = m[0][2], r12 = m[2][1], r21 = m[1][2];
    const tr = r00 + r11 + r22;
    let x, y, z, w;
    if (tr > 0) { const s = Math.sqrt(tr + 1) * 2; w = 0.25 * s; x = (r21 - r12) / s; y = (r02 - r20) / s; z = (r10 - r01) / s; }
    else if (r00 > r11 && r00 > r22) { const s = Math.sqrt(1 + r00 - r11 - r22) * 2; w = (r21 - r12) / s; x = 0.25 * s; y = (r01 + r10) / s; z = (r02 + r20) / s; }
    else if (r11 > r22) { const s = Math.sqrt(1 + r11 - r00 - r22) * 2; w = (r02 - r20) / s; x = (r01 + r10) / s; y = 0.25 * s; z = (r12 + r21) / s; }
    else { const s = Math.sqrt(1 + r22 - r00 - r11) * 2; w = (r10 - r01) / s; x = (r02 + r20) / s; y = (r12 + r21) / s; z = 0.25 * s; }
    const l = Math.hypot(x, y, z, w);
    return [x / l, y / l, z / l, w / l];
  },
  toM3: (q) => {
    const [x, y, z, w] = q;
    return [[1 - 2 * (y * y + z * z), 2 * (x * y + z * w), 2 * (x * z - y * w)], [2 * (x * y - z * w), 1 - 2 * (x * x + z * z), 2 * (y * z + x * w)], [2 * (x * z + y * w), 2 * (y * z - x * w), 1 - 2 * (x * x + y * y)]];
  },
  slerp: (a, b, t) => {
    let d = a[0] * b[0] + a[1] * b[1] + a[2] * b[2] + a[3] * b[3];
    let bb = b;
    if (d < 0) { d = -d; bb = b.map((v) => -v); }
    if (d > 0.9995) { const r = a.map((v, i) => v + (bb[i] - v) * t); const l = Math.hypot(...r); return r.map((v) => v / l); }
    const th = Math.acos(d), s = Math.sin(th), wa = Math.sin((1 - t) * th) / s, wb = Math.sin(t * th) / s;
    return a.map((v, i) => v * wa + bb[i] * wb);
  },
};

export const slerpM3 = (a, b, t) => quat.toM3(quat.slerp(quat.fromM3(a), quat.fromM3(b), t));

export const clamp = (x, a, b) => (x < a ? a : x > b ? b : x);
export const smooth = (x) => { x = clamp(x, 0, 1); return x * x * (3 - 2 * x); };
export const smoother = (x) => { x = clamp(x, 0, 1); return x * x * x * (x * (x * 6 - 15) + 10); };
export const lerp = (a, b, t) => a + (b - a) * t;
export const DEG = Math.PI / 180;

// rigid transform {R, p}: x_world = R x_local + p
export const xf = {
  apply: (T, v) => v3.add(m3.mulv(T.R, v), T.p),
  applyDir: (T, v) => m3.mulv(T.R, v),
  inv: (T) => ({ R: m3.T(T.R), p: v3.neg(m3.tmulv(T.R, T.p)) }),
  invApply: (T, v) => m3.tmulv(T.R, v3.sub(v, T.p)),
  mul: (A, B) => ({ R: m3.mul(A.R, B.R), p: v3.add(m3.mulv(A.R, B.p), A.p) }),
  I: () => ({ R: m3.I(), p: [0, 0, 0] }),
};

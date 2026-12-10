// Skin contacts of a hand with the instrument and with itself, on the REAL MetaHuman hand surface (rig.js linear-blend skinning
// of the 5.5k hand vertices): penetration into the strings (each string as it lies: nut -> its highest pressing stop on the
// board -> bridge, else straight), into the fingerboard, between neighbouring fingers, and the clearance of lifted fingers above
// the strings they do not play. Used by metrics.js (every frame) and by the hand solvers (subsampled phalanx skin).
import { v3, m3, clamp } from './math.js';

const FINGERS = ['thumb', 'index', 'middle', 'ring', 'pinky'];

// per vertex: finger id (0 thumb .. 4 pinky, -1 palm / wrist) and phalanx (1..3, 0 metacarpal / palm) of the dominant bone
export function vertexLabels(rig, sd) {
  const key = `_vl_${sd}`;
  if (rig[key]) return rig[key];
  const h = rig.hands[sd];
  const lab = new Int8Array(h.n * 2).fill(-1);
  const boneFinger = rig.bones.map((b) => {
    let n = b.name;
    while (n) {
      const m = /^(thumb|index|middle|ring|pinky)_(0[123]|metacarpal)/.exec(n);
      if (m) return [FINGERS.indexOf(m[1]), m[2] === 'metacarpal' ? 0 : +m[2][1]];
      n = rig.bone(n)?.parent;
    }
    return [-1, 0];
  });
  for (let i = 0; i < h.n; i++) {
    let best = -1, bw = 0;
    for (let j = 0; j < 4; j++) { const bi = h.B[i * 4 + j]; if (bi >= 0 && h.W[i * 4 + j] > bw) { bw = h.W[i * 4 + j]; best = bi; } }
    const [f, k] = best >= 0 ? boneFinger[best] : [-1, 0];
    lab[i * 2] = f; lab[i * 2 + 1] = k;
  }
  return (rig[key] = lab);
}

// string paths in IF for the left-hand state: [{ pts: [nut, (stop), bridge], r }]; a pressing finger (down >= 0.99, not a
// harmonic touch) bends its string to the board at its stop; the stop nearest the bridge decides.
export function stringPaths(inst, L) {
  const paths = inst.strings.map((s) => ({ pts: [s.nut, s.bridge], r: s.radius, stop: null }));
  const press = (si, semis) => {
    const st = inst.stop(si, semis, 0);
    const P = paths[si];
    if (!P.stop || st.centre[1] < P.stop[1]) { P.stop = st.centre; P.pts = [inst.strings[si].nut, st.centre, inst.strings[si].bridge]; }
  };
  const fs = L ? [...L.fingers] : [];
  for (const f of fs) {
    if (!f || f.down < 0.99 || (f.touch ?? 0) > 0.5) continue;
    const a = Math.floor(f.string + 1e-6), t = f.string - a;
    if (t < 0.25) press(clamp(a, 0, inst.n - 1), f.semis);
    else if (t > 0.75) press(clamp(a + 1, 0, inst.n - 1), f.semis);
    else { press(clamp(a, 0, inst.n - 1), f.semis); press(clamp(a + 1, 0, inst.n - 1), f.semis); }   // flat across two strings
  }
  if (L?.thumb?.stop && (L.thumb.down ?? 0) >= 0.99 && (L.thumb.slide ?? 0) > 0.5) { const s = L.thumb.stop.string; press(clamp(s, 0, inst.n - 1), L.thumb.stop.semis); press(clamp(s + 1, 0, inst.n - 1), L.thumb.stop.semis); }
  return paths;
}

// distance from point q to a polyline (and the closest point)
function distPoly(q, pts) {
  let best = Infinity;
  for (let i = 0; i + 1 < pts.length; i++) {
    const a = pts[i], b = pts[i + 1], ab = v3.sub(b, a), t = clamp(v3.dot(v3.sub(q, a), ab) / v3.dot(ab, ab), 0, 1);
    const d = v3.dist(q, v3.madd(a, ab, t));
    if (d < best) best = d;
  }
  return best;
}

// hand skin vs instrument for a posed skeleton: returns penetrations (m, positive = into) and lifted-finger clearances
export function handInstrument(rig, pose, sd, T, inst, L, opts = {}) {
  const mats = rig.skinMats(pose);
  const sk = rig.skinHand(sd, mats);
  const lab = vertexLabels(rig, sd);
  const paths = stringPaths(inst, L);
  const tol = opts.tol ?? 0.0002;
  const out = { string: 0, board: 0, stringByFinger: [0, 0, 0, 0, 0], boardByFinger: [0, 0, 0, 0, 0], liftClear: Infinity, liftClearFinger: -1 };
  const lifted = new Set(), pressing = new Set();
  if (L) L.fingers.forEach((f, k) => { if (f.down >= 0.99) { const a = Math.floor(f.string + 1e-6), t = f.string - a; if (t < 0.75) pressing.add(`${k + 1}:${a}`); if (t > 0.25) pressing.add(`${k + 1}:${a + 1}`); } });
  if (L) L.fingers.forEach((f, k) => { if (f.down < 0.3) lifted.add(k + 1); });
  for (let i = 0; i < sk.ids.length; i++) {
    const w = [sk.P[i * 3], sk.P[i * 3 + 1], sk.P[i * 3 + 2]];
    const q = m3.tmulv(T.R, v3.sub(w, T.p));
    if (q[1] < inst.fb.end_y - 0.12 || q[1] > inst.fb.nut_y + 0.03 || Math.abs(q[0]) > 0.06 || q[2] < -0.03 || q[2] > 0.04) continue;
    const f = lab[sk.ids[i] * 2], ph = lab[sk.ids[i] * 2 + 1];
    for (let si = 0; si < paths.length; si++) {
      const P = paths[si];
      const d = distPoly(q, P.pts) - P.r;
      // a stopping pad indents its own string (~0.5-1 mm in reality): not a collision
      if (P.stop && ph === 3 && f >= 1 && pressing.has(`${f}:${si}`) && d > -0.0012) continue;
      if (d < -tol) { const pen = -d; if (pen > out.string) out.string = pen; if (f >= 0 && pen > out.stringByFinger[f]) out.stringByFinger[f] = pen; }
      if (f >= 1 && lifted.has(f) && lab[sk.ids[i] * 2 + 1] >= 2 && d < out.liftClear) { out.liftClear = d; out.liftClearFinger = f; }
    }
    // the board (within its width and length)
    if (q[1] >= inst.fb.end_y && q[1] <= inst.fb.nut_y && Math.abs(q[0]) <= inst.boardHalfWidth(q[1])) {
      const pen = inst.boardZ(q[0], q[1]) - q[2];
      // within the board's thickness (~7 mm); deeper is the neck under it (thumb) or the air under the overhang
      if (pen > tol && pen < 0.007) { if (pen > out.board) out.board = pen; if (f >= 0 && pen > out.boardByFinger[f]) out.boardByFinger[f] = pen; }
    }
  }
  return out;
}

// neighbouring fingers through each other: for each adjacent pair (A, B) the deepest vertex of A behind B's surface (nearest
// vertex of B along its normal). Only the middle and end phalanges (the knuckles' skin overlaps by design of the mesh).
export function fingerOverlap(rig, pose, sd) {
  const mats = rig.skinMats(pose);
  const sk = rig.skinHand(sd, mats, null, true);
  const lab = vertexLabels(rig, sd);
  const by = [[], [], [], [], []];
  for (let i = 0; i < sk.ids.length; i++) { const f = lab[sk.ids[i] * 2], k = lab[sk.ids[i] * 2 + 1]; if (f >= 1 && k >= 2) by[f].push(i); }
  let worst = 0, pair = null, worstPh = null;
  for (let f = 1; f < 4; f++) {
    const A = by[f], B = by[f + 1];
    for (const [X, Y] of [[A, B], [B, A]]) {
      for (const i of X) {
        const p = [sk.P[i * 3], sk.P[i * 3 + 1], sk.P[i * 3 + 2]];
        let bd = Infinity, bj = -1;
        for (const j of Y) { const dx = p[0] - sk.P[j * 3], dy = p[1] - sk.P[j * 3 + 1], dz = p[2] - sk.P[j * 3 + 2]; const d2 = dx * dx + dy * dy + dz * dz; if (d2 < bd) { bd = d2; bj = j; } }
        if (bj < 0 || bd > 0.004 * 0.004) continue;
        const n = [sk.N[bj * 3], sk.N[bj * 3 + 1], sk.N[bj * 3 + 2]];
        const s = (p[0] - sk.P[bj * 3]) * n[0] + (p[1] - sk.P[bj * 3 + 1]) * n[1] + (p[2] - sk.P[bj * 3 + 2]) * n[2];
        if (-s > worst) { worst = -s; pair = [f, f + 1]; worstPh = lab[sk.ids[i] * 2 + 1]; }
      }
    }
  }
  return { depth: worst, pair, phal: worstPh };
}

// body skin (collide.js Skin) vs the instrument's surface points: per segment group the smallest signed clearance (m)
export function bodyInstrument(skin, pose, T, cloud, groups) {
  const out = {};
  for (const [name, segs] of Object.entries(groups)) {
    const pts = skin.world(pose, skin.of(segs));
    let mn = Infinity;
    for (const q of pts) { const r = cloud.nearest(m3.tmulv(T.R, v3.sub(q.p, T.p)), 0.03); if (r && r.d < mn) mn = r.d; }
    out[name] = mn;
  }
  return out;
}
// the bow (hair and stick sampled in BF) vs body skin groups: smallest distance to a skin point minus nothing (m)
export function bowBody(bowGeo, Tb, skin, pose, segs) {
  const pts = skin.world(pose, skin.of(segs));
  let mn = Infinity, where = null;
  for (let k = 0; k <= 40; k++) {
    const x = -0.04 + (bowGeo.L + 0.06) * k / 40;
    for (const z of [0, bowGeo.stickAt(Math.max(0, Math.min(bowGeo.L, x))).p[2]]) {
      const w = v3.add(m3.mulv(Tb.R, [x, 0, z]), Tb.p);
      for (const q of pts) { const d = v3.dist(w, q.p); if (d < mn) { mn = d; where = q.bone; } }
    }
  }
  return { min: mn, bone: where };
}

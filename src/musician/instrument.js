// Instrument geometry queries on the instrument-frame (IF) spec of docs/MUSICIAN.md ("Instruments").
//
// Pure functions of a spec object (tools/musician/instruments/<kind>.json, written by build_specs.mjs). Node and browser,
// no I/O, no dependencies. Metres, IF axes: origin on the string plane at the bridge midway between the two middle strings'
// notches, +y along the strings to the nut, +z out of the top plate, +x = y x z (the treble side, `treble_side: "+x"`).
//
// The geometry the motion layer needs:
//  * stringPoint(spec, i, f)            point on the open (unpressed) string i at fraction f of its vibrating length from the
//                                       nut (f = 0) to the bridge (f = 1)
//  * stopPoint(spec, i, semis, opts)    where string i is stopped for a note `semis` semitones above the open string: the
//                                       string pressed onto the board so that the length from the board contact to the bridge
//                                       notch is L * 2^(-semis/12); or (opts.hover) the point on the unpressed string above it
//  * fingerboard(spec, x, y)            board surface height, normal, and whether (x, y) is on the board
//  * bridgeLevelFrame(spec, level, sp)  the bow contact frame for a string level (0 = lowest string, 0.5 = double stop of
//                                       strings 0 and 1, ...) at sounding point sp (share of the vibrating length from the
//                                       bridge)
//  * neckSection(spec, y), neckPoint(spec, y, s)  neck cross-section and a point on the back of the neck (for the thumb)
//  * semisToFraction / fractionToSemis  equal temperament on an ideal string (1 - 2^(-n/12))
//  * stringVibration(spec, i, state)     the string shader's parameters for a playing state (amplitude, stop, press depth)
//  * endpinTip(spec, length), endpinRelativeCm(spec, length)   the cello's endpin part (spec body.endpin_part)
//
// All points are arrays [x, y, z] in IF metres.

export const VERSION = 2;

// ---------------------------------------------------------------------------------------------------------- vectors
const add = (a, b) => [a[0] + b[0], a[1] + b[1], a[2] + b[2]];
const sub = (a, b) => [a[0] - b[0], a[1] - b[1], a[2] - b[2]];
const mul = (a, s) => [a[0] * s, a[1] * s, a[2] * s];
const dot = (a, b) => a[0] * b[0] + a[1] * b[1] + a[2] * b[2];
const cross = (a, b) => [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]];
const len = (a) => Math.hypot(a[0], a[1], a[2]);
const norm = (a) => mul(a, 1 / (len(a) || 1));
const lerp3 = (a, b, t) => [a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t, a[2] + (b[2] - a[2]) * t];
const clamp = (v, a, b) => Math.min(b, Math.max(a, v));
export const vec = { add, sub, mul, dot, cross, len, norm, lerp3 };

// piecewise-linear over rows [[key, v1, v2, ...], ...] sorted by key; clamped at the ends
function interpRows(rows, k) {
  if (k <= rows[0][0]) return rows[0].slice(1);
  const n = rows.length;
  if (k >= rows[n - 1][0]) return rows[n - 1].slice(1);
  let lo = 0, hi = n - 1;
  while (hi - lo > 1) { const m = (lo + hi) >> 1; if (rows[m][0] <= k) lo = m; else hi = m; }
  const a = rows[lo], b = rows[hi], t = (k - a[0]) / (b[0] - a[0]);
  return a.slice(1).map((v, j) => v + (b[j + 1] - v) * t);
}

// ------------------------------------------------------------------------------------------------- equal temperament
export const semisToFraction = (n) => 1 - Math.pow(2, -n / 12);
export const fractionToSemis = (f) => -12 * Math.log2(1 - f);

// --------------------------------------------------------------------------------------------------------- strings
export function stringIndex(spec, s) {
  if (typeof s === 'number') return s;
  const i = spec.strings.findIndex((t) => t.name === s);
  if (i < 0) throw new Error(`no string ${s} on ${spec.kind}`);
  return i;
}

/** Point on the open string i at fraction f (0 = nut contact, 1 = bridge notch) of its vibrating length (string axis). */
export function stringPoint(spec, i, f) {
  const s = spec.strings[stringIndex(spec, i)];
  return lerp3(s.nut, s.bridge, f);
}

/** Unit vector along string i from the bridge towards the nut. */
export function stringDir(spec, i) {
  const s = spec.strings[stringIndex(spec, i)];
  return norm(sub(s.nut, s.bridge));
}

// ----------------------------------------------------------------------------------------------------- fingerboard
// Analytic board, defined in the instrument MESH frame (spec.fingerboard.model, frame "mesh"; the mesh is the corrected
// Meshy instrument as exported, Blender axes: x across, y up the neck, z out of the top). Along the centre the top is a
// straight edge z = z_ref + slope * (y - y_ref) minus a relief (scoop) relief * sin(pi * s), s = 0 at the nut (nut_y) .. 1 at
// the end (end_y); across, a cylinder of radius R: z(x, y) = zc(y) - (R - sqrt(R^2 - x^2)), sections at constant mesh y.
// spec.mesh_to_if is a rotation about x plus a translation, so x is the same in both frames.
const INV = new WeakMap();                                   // cached inverses of mesh_to_if arrays
function boardMesh(m, x, ym) {
  const span = m.nut_y - m.end_y;
  const s = (m.nut_y - ym) / span;
  const inside = s > 0 && s < 1;
  const R = m.radius;
  const xx = clamp(x, -0.98 * R, 0.98 * R);
  const sq = Math.sqrt(R * R - xx * xx);
  const z = m.z_ref + m.slope * (ym - m.y_ref) - (inside ? m.relief * Math.sin(Math.PI * s) : 0) - (R - sq);
  const dzdy = m.slope + (inside ? m.relief * Math.PI * Math.cos(Math.PI * s) / span : 0);
  const dzdx = -xx / sq;
  return { z, normal: norm([-dzdx, -dzdy, 1]), s };
}

/** Board surface in the mesh frame at (x, y_mesh): { z, normal, s } (s = 0 at the nut .. 1 at the end of the board). */
export function boardSurfaceMesh(spec, x, ym) { return boardMesh(spec.fingerboard.model, x, ym); }

export function boardHalfWidth(spec, y) {
  const fb = spec.fingerboard;
  const s = clamp((fb.nut_y - y) / (fb.nut_y - fb.end_y), 0, 1);
  return 0.5 * (fb.width_nut + (fb.width_end - fb.width_nut) * s);
}

/** Board surface at IF (x, y): { z, normal (IF), onBoard, halfWidth }. Off the board the surface is extended analytically. */
export function fingerboard(spec, x, y) {
  const fb = spec.fingerboard, m = fb.model, M = spec.mesh_to_if;
  let Mi = INV.get(M);
  if (!Mi) { Mi = invertRigid(M); INV.set(M, Mi); }
  // find the mesh y whose board point maps to IF y (rotation about x: x is shared)
  let ym = applyMat4(Mi, [x, y, 0])[1], q = null, pi = null;
  for (let it = 0; it < 8; it++) {
    q = boardMesh(m, x, ym);
    pi = applyMat4(M, [x, ym, q.z]);
    const err = y - pi[1];
    if (Math.abs(err) < 1e-10) break;
    ym += err / M[5];                                         // d(y_IF)/d(y_mesh) ~ cos(tilt)
  }
  const n = q.normal;
  const normal = [M[0] * n[0] + M[4] * n[1] + M[8] * n[2], M[1] * n[0] + M[5] * n[1] + M[9] * n[2], M[2] * n[0] + M[6] * n[1] + M[10] * n[2]];
  const hw = boardHalfWidth(spec, y);
  return { z: pi[2], normal, halfWidth: hw, onBoard: y <= fb.nut_y + 1e-9 && y >= fb.end_y - 1e-9 && Math.abs(x) <= hw };
}

// ------------------------------------------------------------------------------------------------------------ stops
/**
 * Where string i is stopped for `semis` semitones above the open string.
 * pressed (default): the string is pushed onto the board; returns the string axis point at the board contact on the bridge
 *   side of the finger (the point where the sounding length starts), with |bridge - p| = L * 2^(-semis/12).
 * opts.hover = h (metres): the point h above the unpressed string at the same place (along the board normal).
 * opts.pad = d (metres): move the returned point d towards the nut along the string (e.g. the centre of a pad whose bridge-side
 *   edge is the contact; a fingertip pad is ~8-12 mm long on the cello, ~6-8 mm on the violin).
 * Returns { p, board, normal, dir, y, fraction, semis, onBoard, sounding_length }:
 *   p      string axis point (pressed: resting on the board; hover: above the open string)
 *   board  the board surface point under p, normal the board normal there, dir the unit string direction towards the nut.
 */
export function stopPoint(spec, i, semis, opts = {}) {
  const k = stringIndex(spec, i);
  const s = spec.strings[k];
  const r = s.radius, L = s.vibrating_length;
  const target = L * Math.pow(2, -semis / 12);
  const fb = spec.fingerboard;
  const xAt = (y) => s.nut[0] + (s.bridge[0] - s.nut[0]) * (s.nut[1] - y) / (s.nut[1] - s.bridge[1]);
  const pressedAt = (y) => {
    const x = xAt(y);
    const b = fingerboard(spec, x, y);
    return { p: add([x, y, b.z], mul(b.normal, r)), b, x };
  };
  let res;
  if (semis <= 0) {
    const b = fingerboard(spec, s.nut[0], s.nut[1]);
    res = { p: s.nut.slice(), board: [s.nut[0], s.nut[1], b.z], normal: b.normal, y: s.nut[1], onBoard: true };
  } else {
    // bisection on y: sounding length grows with y (towards the nut)
    let lo = fb.end_y, hi = s.nut[1];
    const f = (y) => len(sub(pressedAt(y).p, s.bridge)) - target;
    let onBoard = true;
    if (f(lo) > 0) { onBoard = false; }                      // the note is beyond the end of the board
    if (onBoard) {
      for (let it = 0; it < 60; it++) { const m = 0.5 * (lo + hi); if (f(m) > 0) hi = m; else lo = m; }
      const y = 0.5 * (lo + hi), q = pressedAt(y);
      res = { p: q.p, board: [q.x, y, q.b.z], normal: q.b.normal, y, onBoard: true };
    } else {
      // off the board: the string is stopped in the air on its own line
      const p = stringPoint(spec, k, 1 - target / L);
      const b = fingerboard(spec, p[0], p[1]);
      res = { p, board: [p[0], p[1], b.z], normal: b.normal, y: p[1], onBoard: false };
    }
  }
  const dir = norm(sub(s.nut, res.p));                       // pressed nut-side segment direction
  if (opts.hover !== undefined && opts.hover !== null && opts.pressed !== true) {
    // the unpressed string at the same y, then up along the board normal
    const f = (s.nut[1] - res.y) / (s.nut[1] - s.bridge[1]);
    const q = stringPoint(spec, k, f);
    res.p = add(q, mul(res.normal, opts.hover));
  } else if (opts.pressed === false) {
    const f = (s.nut[1] - res.y) / (s.nut[1] - s.bridge[1]);
    res.p = stringPoint(spec, k, f);
  }
  if (opts.pad) res.p = add(res.p, mul(norm(sub(s.nut, s.bridge)), opts.pad));
  res.dir = dir;
  res.semis = semis;
  res.fraction = (s.nut[1] - res.y) / (s.nut[1] - s.bridge[1]);
  res.sounding_length = len(sub(s.bridge, res.p));
  return res;
}

/** Highest whole semitone that can still be stopped on the board on string i. */
export function maxSemisOnBoard(spec, i) {
  let n = 0;
  while (n < 60 && stopPoint(spec, i, n + 1).onBoard) n++;
  return n;
}

// ----------------------------------------------------------------------------------------------------------- bowing
// The bow plane for a string level at sounding point sp (share of the vibrating length from the bridge, 0.02..0.4).
// Cross-section of the strings at that place; the contact normal of a double stop (k, k+1) is perpendicular to the line
// joining the two strings (towards +z); the normal for a single string k is the mean of the normals of its two neighbouring
// pairs (the bow tilted halfway between the double stops, the most clearance on both sides), the outer strings mirror the
// step of their inner neighbour. Fractional levels interpolate the tilt; the hair touches string k for level in
// (k-0.5, k+0.5) and both strings at k + 0.5.
function crossSection(spec, sp) {
  return spec.strings.map((s) => lerp3(s.bridge, s.nut, sp));
}

export function levelAngles(spec, sp = 0.1) {
  const Q = crossSection(spec, sp);
  const n = Q.length;
  const pairAngle = (a, b) => {
    // the contact normal of the line tangent to both string circles (on the +z side), as a tilt about +y: atan2(nx, nz)
    const ra = spec.strings[a].radius, rb = spec.strings[b].radius;
    const d = sub(Q[b], Q[a]);
    const dx = d[0], dz = d[2], D = Math.hypot(dx, dz);
    // n = [-sin a, 0, cos a] with n . (Qb - Qa) = ra - rb (the line touching both circles on the +z side)
    return Math.atan2(dz, dx) - Math.asin(clamp((ra - rb) / D, -1, 1));
  };
  const pairs = [];
  for (let k = 0; k < n - 1; k++) pairs.push(pairAngle(k, k + 1));
  const single = [];
  for (let k = 0; k < n; k++) {
    if (k === 0) single.push(2 * pairs[0] - 0.5 * (pairs[0] + pairs[1]));
    else if (k === n - 1) single.push(2 * pairs[n - 2] - 0.5 * (pairs[n - 3] + pairs[n - 2]));
    else single.push(0.5 * (pairs[k - 1] + pairs[k]));
  }
  // sequence at levels 0, 0.5, 1, ..., n-1
  const seq = [];
  for (let k = 0; k < n; k++) { seq.push(single[k]); if (k < n - 1) seq.push(pairs[k]); }
  return { single, pairs, seq };
}

/**
 * Bow contact frame for a level at sounding point sp:
 * { origin: the hair's contact point (IF; for a double stop the middle of the two contacts), n: contact normal (string ->
 *   hair), t: unit along the strings towards the nut, b: unit along the hair across the strings towards +x (= t x n),
 *   angle a: n = [-sin a, 0, cos a] in the cross-section (a > 0 tilts the normal towards -x), strings: indices touched,
 *   clearance: smallest gap between the hair plane and an untouched string's surface (m; > 0 = free) }
 */
export function bridgeLevelFrame(spec, level, sp = 0.1) {
  const n = spec.strings.length;
  const L = clamp(level, 0, n - 1);
  const { seq } = levelAngles(spec, sp);
  const u = L * 2, k0 = Math.min(Math.floor(u), seq.length - 2), t = u - k0;
  const a = seq[k0] + (seq[k0 + 1] - seq[k0]) * t;
  const Q = crossSection(spec, sp);
  const tdir = norm(sub(lerp3(spec.strings[1].nut, spec.strings[2].nut, 0.5), lerp3(spec.strings[1].bridge, spec.strings[2].bridge, 0.5)));
  // normal in the plane perpendicular to the strings: rotate [-sin a, 0, cos a] to be perpendicular to tdir
  let nrm = [-Math.sin(a), 0, Math.cos(a)];
  nrm = norm(sub(nrm, mul(tdir, dot(nrm, tdir))));
  const touched = [];
  const half = Math.abs(L - Math.round(L * 2) / 2) < 1e-9 && Math.round(L * 2) % 2 === 1;
  if (half) touched.push(Math.floor(L), Math.floor(L) + 1);
  else touched.push(Math.round(L));
  // the hair plane: the highest contact of the touched strings along the normal
  let h = -Infinity, origin = null;
  for (const k of touched) {
    const c = add(Q[k], mul(nrm, spec.strings[k].radius));
    const hk = dot(c, nrm);
    if (hk > h) h = hk;
  }
  origin = touched.length === 2 ? lerp3(add(Q[touched[0]], mul(nrm, spec.strings[touched[0]].radius)), add(Q[touched[1]], mul(nrm, spec.strings[touched[1]].radius)), 0.5)
    : add(Q[touched[0]], mul(nrm, spec.strings[touched[0]].radius));
  origin = add(origin, mul(nrm, h - dot(origin, nrm)));
  let clearance = Infinity;
  for (let k = 0; k < n; k++) {
    if (touched.includes(k)) continue;
    clearance = Math.min(clearance, h - (dot(Q[k], nrm) + spec.strings[k].radius));
  }
  const b = norm(cross(tdir, nrm));
  return { origin, n: nrm, t: tdir, b, angle: a, strings: touched, clearance, sound_point: sp };
}

// -------------------------------------------------------------------------------------------------------------- neck
// spec.neck.sections: [{ y, top_z, outline: [[x, z], ...] }] in IF: the outer outline of the neck (with the board) at that y,
// from the treble board edge over the back of the neck to the bass board edge (x from +w/2 to -w/2). neckPoint walks it.
export function neckSection(spec, y) {
  const S = spec.neck.sections;
  let i = 0;
  while (i < S.length - 2 && S[i + 1].y < y) i++;
  const a = S[i], b = S[i + 1];
  const t = clamp((y - a.y) / (b.y - a.y), 0, 1);
  const m = Math.min(a.outline.length, b.outline.length);
  const outline = [];
  for (let k = 0; k < m; k++) outline.push([a.outline[k][0] + (b.outline[k][0] - a.outline[k][0]) * t, a.outline[k][1] + (b.outline[k][1] - a.outline[k][1]) * t]);
  const prof = interpRows(spec.neck.back_profile, y);
  return { y, outline, depth: prof[0], width: prof[1] };
}

/**
 * Point on the neck surface at y: s = -1 the bass edge of the board, 0 the middle of the back, +1 the treble edge (by arc
 * length along the outline). Returns { p, normal } (normal outwards, in the section plane).
 */
export function neckPoint(spec, y, s) {
  const { outline } = neckSection(spec, y);
  const seg = [];
  let tot = 0;
  for (let k = 1; k < outline.length; k++) { const l = Math.hypot(outline[k][0] - outline[k - 1][0], outline[k][1] - outline[k - 1][1]); seg.push(l); tot += l; }
  // outline runs treble (+x) -> bass (-x): s = +1 at index 0
  let want = (1 - clamp(s, -1, 1)) / 2 * tot;
  let k = 0;
  while (k < seg.length - 1 && want > seg[k]) { want -= seg[k]; k++; }
  const t = seg[k] > 0 ? clamp(want / seg[k], 0, 1) : 0;
  const A = outline[k], B = outline[k + 1];
  const x = A[0] + (B[0] - A[0]) * t, z = A[1] + (B[1] - A[1]) * t;
  // outward normal: the outline goes treble -> bass around the back (clockwise seen from the nut): rotate the tangent
  const tx = B[0] - A[0], tz = B[1] - A[1], tl = Math.hypot(tx, tz) || 1;
  const nrm = [-tz / tl, 0, tx / tl];
  return { p: [x, y, z], normal: nrm };
}

// ----------------------------------------------------------------------------------------------------------- frames
/** Apply a column-major 4x4 (e.g. spec.mesh_to_if) to a point. */
export function applyMat4(m, p) {
  return [m[0] * p[0] + m[4] * p[1] + m[8] * p[2] + m[12], m[1] * p[0] + m[5] * p[1] + m[9] * p[2] + m[13], m[2] * p[0] + m[6] * p[1] + m[10] * p[2] + m[14]];
}

/** Inverse of a rigid column-major 4x4. */
export function invertRigid(m) {
  // inverse rotation = transpose: its column j is the rotation's row j; translation -R^T t
  const t = [m[12], m[13], m[14]];
  const it = [0, 1, 2].map((i) => -(m[4 * i] * t[0] + m[4 * i + 1] * t[1] + m[4 * i + 2] * t[2]));
  return [m[0], m[4], m[8], 0, m[1], m[5], m[9], 0, m[2], m[6], m[10], 0, it[0], it[1], it[2], 1];
}

// -------------------------------------------------------------------------------------------------------------- bow
/** Point on the bow hair ribbon's centre line at u (0 = frog / hair start, 1 = tip), in BF. */
export function hairPoint(bow, u) {
  const pts = bow.hair_line;                                  // [[x, y, z], ...] BF, from the frog to the tip
  const x = clamp(u, 0, 1) * bow.hair_length;
  let k = 0;
  while (k < pts.length - 2 && pts[k + 1][0] < x) k++;
  const A = pts[k], B = pts[k + 1];
  const t = (x - A[0]) / ((B[0] - A[0]) || 1);
  return lerp3(A, B, clamp(t, 0, 1));
}

// ------------------------------------------------------------------------------------------------- string vibration (v2)
/** Shader parameters of string i for a playing state (docs/MUSICIAN.md "String vibration"; the Unreal string material
 *  M_MI_String reads them per frame from props.json `strings`):
 *    state = { semis (0 = open; null / undefined = not sounding), pressed = true, bowSpeed m/s (|v|), soundPoint (share of the
 *              OPEN string length from the bridge, the brain's bow.sound_point), amp (m, overrides the estimate: pizz, harmonics) }
 *  returns { amp (m: peak displacement at the middle of the sounding segment), stop (StopF: the stop as a share of nut -> bridge
 *  along the unpressed string; 0 = open), press (m: from the unpressed string's axis to the pressed one at the stop), freq (Hz) }.
 *  amp: Helmholtz motion; the envelope over the sounding segment is 4 t (1 - t) with its peak  v / (8 f beta), beta = the bow's
 *  distance from the bridge as a share of the SOUNDING length; capped at 1/60 of the sounding length. */
export function stringVibration(spec, i, state = {}) {
  const k = stringIndex(spec, i);
  const s = spec.strings[k];
  const semis = state.semis;
  if (semis === null || semis === undefined) return { amp: 0, stop: 0, press: 0, freq: 0 };
  let stop = 0, press = 0, Ls = s.vibrating_length;
  if (semis > 0 && state.pressed !== false) {
    const sp = stopPoint(spec, k, semis);
    const nb = sub(s.bridge, s.nut), L2 = dot(nb, nb);
    stop = clamp(dot(sub(sp.p, s.nut), nb) / L2, 0, 1);
    const q = add(s.nut, mul(nb, stop));
    press = len(sub(sp.p, q));
    Ls = sp.sounding_length;
  } else if (semis > 0) {
    stop = clamp(1 - Math.pow(2, -semis / 12), 0, 1);           // touched, not pressed (harmonic-like): the node only
    Ls = s.vibrating_length * (1 - stop);
  }
  const freq = 440 * Math.pow(2, (s.midi + semis - 69) / 12);
  let amp = state.amp;
  if (amp === undefined || amp === null) {
    const v = Math.abs(state.bowSpeed || 0);
    const beta = clamp(((state.soundPoint ?? 0.1) * s.vibrating_length) / Ls, 0.01, 0.5);
    amp = v > 0 ? v / (8 * freq * beta) : 0;
  }
  amp = Math.min(amp, Ls / 60);
  return { amp, stop, press, freq };
}

// -------------------------------------------------------------------------------------------------- cello endpin (v2)
/** IF point of the endpin's tip for an endpin length (m, from body.end_button along body.endpin_part.axis). */
export function endpinTip(spec, length) {
  const e = spec.body.endpin_part;
  return add(e.button, mul(e.axis, length));
}

/** Relative location (cm) of the SM_CelloEndpin actor attached to the SM_Cello actor (no relative rotation). */
export function endpinRelativeCm(spec, length) {
  const u = spec.body.endpin_part.unreal;
  return add(u.u_button, mul(u.u_axis, length * 100));
}

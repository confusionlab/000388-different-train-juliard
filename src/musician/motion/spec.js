// Instrument and bow geometry for the motion layer, on the instrument-frame (IF) spec of docs/MUSICIAN.md
// (tools/musician/instruments/<kind>.json and <kind>_bow.json, written by the [instrument] agent).
//
// IF: metres; origin on the string plane at the bridge between the two middle strings; +y along the strings to the nut;
// +z out of the top plate; +x = y x z. BF (bow): origin at the hair start (frog), +x along the hair to the tip, +z hair -> stick.
//
// `provisionalSpec(kind)` builds a spec in the same format from published dimensions (real cello / violin sizes, the string
// spacings and radii of src/train/corrector_rigs.js and procplay_rigs.js) so the motion layer runs before the real spec exists.
// It is replaced by the instrument agent's files as soon as they are loaded (loadSpec prefers them).
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { v3, clamp, lerp } from './math.js';
import * as IJ from '../instrument.js';

const lin = (pts, y) => {
  // piecewise-linear interpolation over [[y, value...], ...] (any order of y), clamped at the ends
  const a = pts.slice().sort((p, q) => p[0] - q[0]);
  if (y <= a[0][0]) return a[0].slice(1);
  if (y >= a[a.length - 1][0]) return a[a.length - 1].slice(1);
  for (let i = 1; i < a.length; i++) if (y <= a[i][0]) { const t = (y - a[i - 1][0]) / (a[i][0] - a[i - 1][0]); return a[i].slice(1).map((v, k) => lerp(a[i - 1][k + 1], v, t)); }
  return a[a.length - 1].slice(1);
};

// ------------------------------------------------------------------------------------------------ provisional specs
const KINDS = {
  // L = vibrating length; bridge / nut spacing between adjacent strings; bridge arc radius; fingerboard radius; action at nut /
  // board end; board length and widths; neck depth (board top to the back of the neck) at the nut and the heel; body outline
  cello: { names: ['C', 'G', 'D', 'A'], midi: [36, 43, 50, 57], radius: [0.00085, 0.00072, 0.0006, 0.0005], L: 0.69, bridgeSp: 0.016, nutSp: 0.0073,
    bridgeR: 0.068, fbR: 0.065, actionNut: 0.0008, actionEnd: 0.0055, fbLen: 0.58, wNut: 0.031, wEnd: 0.044, fbThick: 0.006,
    neckDepthNut: 0.034, neckDepthHeel: 0.043, neckWNut: 0.031, neckWHeel: 0.039, heelFromNut: 0.28,
    topAtBridge: -0.088, topSlope: 0.139, ribs: 0.12, arch: 0.025, bottomY: -0.345, endpinLen: 0.36,
    outline: [[-0.345, 0.0], [-0.30, 0.17], [-0.17, 0.22], [-0.04, 0.19], [0.08, 0.115], [0.17, 0.15], [0.27, 0.17], [0.36, 0.135], [0.41, 0.03]] },
  violin: { names: ['G', 'D', 'A', 'E'], midi: [55, 62, 69, 76], radius: [0.0004, 0.00035, 0.0003, 0.00013], L: 0.328, bridgeSp: 0.0113, nutSp: 0.0055,
    bridgeR: 0.042, fbR: 0.042, actionNut: 0.0005, actionEnd: 0.0035, fbLen: 0.27, wNut: 0.0235, wEnd: 0.042, fbThick: 0.005,
    neckDepthNut: 0.019, neckDepthHeel: 0.0215, neckWNut: 0.0235, neckWHeel: 0.027, heelFromNut: 0.13,
    topAtBridge: -0.033, topSlope: 0.08, ribs: 0.031, arch: 0.016, bottomY: -0.195, endpinLen: 0,
    outline: [[-0.195, 0.0], [-0.17, 0.08], [-0.10, 0.103], [-0.03, 0.09], [0.03, 0.055], [0.07, 0.07], [0.12, 0.083], [0.17, 0.065], [0.16, 0.02]] },
};
KINDS.viola = { ...KINDS.violin, names: ['C', 'G', 'D', 'A'], midi: [48, 55, 62, 69], radius: [0.0005, 0.0004, 0.00033, 0.00028], L: 0.37, bridgeSp: 0.01305, nutSp: 0.00635,
  bridgeR: 0.0485, fbR: 0.0485, actionNut: 0.0006, actionEnd: 0.004, fbLen: 0.312, wNut: 0.025, wEnd: 0.045, neckDepthNut: 0.021, neckDepthHeel: 0.024, heelFromNut: 0.145,
  topAtBridge: -0.036, ribs: 0.037, bottomY: -0.22 };

export function provisionalSpec(kind) {
  const K = KINDS[kind];
  // treble side: by construction (seen from the top with the scroll up, the bass strings are on the left) the treble is on +x
  // of the IF for every instrument of the family. Held: the violin's E is on the player's right; the cello faces away from the
  // player, so its C string is on the player's RIGHT and the A on her left (the bow arm is low on the C, high on the A).
  const sgn = 1;                                             // treble towards +x
  const n = K.names.length, mid = (n - 1) / 2;
  const sagB = (x) => (x * x) / (2 * K.bridgeR), sagN = (x) => (x * x) / (2 * K.fbR);
  const zB0 = -sagB(K.bridgeSp / 2), zN0 = -sagN(K.nutSp / 2);
  const strings = K.names.map((name, i) => {
    const xb = -sgn * (mid - i) * K.bridgeSp * 1, xn = -sgn * (mid - i) * K.nutSp;
    const bridge = [xb, 0, -sagB(xb) - zB0];
    const nut = [xn, K.L, -sagN(xn) - zN0];
    return { name, midi: K.midi[i], radius: K.radius[i], bridge, nut, vibrating_length: v3.dist(bridge, nut),
      tailpiece: [xb * 0.8, -0.11 * K.L / 0.69, bridge[2] - 0.05 * K.L / 0.69], peg: [xn, K.L + 0.08 * K.L / 0.69, -0.02] };
  });
  const endY = K.L - K.fbLen;
  // board centre line: the string plane minus the action and the middle string's radius
  const zc = (y) => { const t = clamp((K.L - y) / K.fbLen, 0, 1); return -(lerp(K.actionNut, K.actionEnd, t) + K.radius[Math.round(mid)]); };
  const surface = [];
  for (let k = 0; k <= 12; k++) { const y = endY + (K.fbLen * k) / 12; surface.push([+y.toFixed(5), +zc(y).toFixed(6)]); }
  const heelY = K.L - K.heelFromNut;
  const back = [];
  for (let k = 0; k <= 8; k++) { const y = heelY + (K.heelFromNut * k) / 8; const t = (K.L - y) / K.heelFromNut; back.push([+y.toFixed(5), +lerp(K.neckDepthNut, K.neckDepthHeel, t).toFixed(5), +lerp(K.neckWNut, K.neckWHeel, t).toFixed(5)]); }
  const topZ = (y) => K.topAtBridge + K.topSlope * y;
  const spec = {
    kind, version: 0, provisional: true, treble_side: sgn < 0 ? '-x' : '+x', mesh: null, mesh_to_if: null, unreal: null,
    strings,
    fingerboard: { nut_y: K.L, end_y: endY, width_nut: K.wNut, width_end: K.wEnd, radius_across: K.fbR, thickness: K.fbThick, surface },
    bridge: { arc: strings.map((s) => [s.bridge[0], s.bridge[2]]) },
    neck: { back_profile: back, heel_y: heelY, thumb_rest: 'opposite finger 2' },
    body: { top_plate: { z_at_bridge: K.topAtBridge, slope: K.topSlope, arch: K.arch }, ribs: K.ribs, outline: K.outline, bottom_y: K.bottomY,
      upper_bout_y: K.outline[6][0], c_bout_y: K.outline[4][0],
      endpin: kind === 'cello' ? [0, K.bottomY - K.endpinLen * 0.985, topZ(K.bottomY) - K.arch * 0.3 - K.ribs * 0.5 - K.endpinLen * 0.17] : null,
      end_button: [0, K.bottomY, topZ(K.bottomY) - K.ribs * 0.5],
      chinrest: kind !== 'cello' ? [0.025, K.bottomY + 0.04, topZ(K.bottomY) + 0.022] : null,
      collarbone_contact: kind !== 'cello' ? [0.0, K.bottomY + 0.045, topZ(K.bottomY) - K.ribs - 0.008] : null },
  };
  return spec;
}

const BOWS = {
  cello: { hair_length: 0.6, hair_width: 0.012, frogH: 0.0215, tipH: 0.0155, rFrog: 0.0050, rTip: 0.0034, camber: 0.0085, balance: 0.185, mass: 0.081, frogLen: 0.047 },
  violin: { hair_length: 0.65, hair_width: 0.0095, frogH: 0.0175, tipH: 0.0125, rFrog: 0.0043, rTip: 0.0028, camber: 0.0075, balance: 0.20, mass: 0.061, frogLen: 0.040 },
  viola: { hair_length: 0.64, hair_width: 0.010, frogH: 0.0185, tipH: 0.013, rFrog: 0.0045, rTip: 0.003, camber: 0.008, balance: 0.195, mass: 0.071, frogLen: 0.042 },
};
export function provisionalBow(kind) {
  const B = BOWS[kind];
  const L = B.hair_length;
  const stick = [];
  for (let k = 0; k <= 16; k++) {
    const x = -0.03 + (L + 0.05) * (k / 16), t = clamp(x / L, 0, 1);
    const straight = lerp(B.frogH, B.tipH, t), sag = B.camber * Math.sin(Math.PI * clamp((x + 0.02) / (L + 0.02), 0, 1)) ** 1.2;
    stick.push([+x.toFixed(4), +(straight - sag * 0.55).toFixed(5), +lerp(B.rFrog, B.rTip, t).toFixed(5)]);
  }
  return {
    kind, version: 0, provisional: true, hair_length: L, hair_width: B.hair_width, hair_start: [0, 0, 0], hair_end: [L, 0, 0],
    stick,
    // frog contact places: thumb tip in the corner of the frog's front and the stick; middle finger opposite; index ahead on
    // the stick (winding); pinky on top (violin) / over the stick (cello)
    frog: { length: B.frogLen, thumb: [0.008, 0.0, B.frogH - B.rFrog - 0.001], ferrule: [0, 0, 0.004], index: [0.06, 0, B.frogH], pinky: [-0.025, 0, B.frogH + B.rFrog] },
    balance_x: B.balance, mass: B.mass, mesh_to_bf: null, unreal: null,
  };
}

// ------------------------------------------------------------------------------------------------ loader
export function loadSpec(kind, dir = null) {
  const d = dir || path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../../../tools/musician/instruments');
  const read = (f) => { try { return JSON.parse(fs.readFileSync(path.join(d, f), 'utf8')); } catch { return null; } };
  const spec = read(`${kind}.json`) || provisionalSpec(kind);
  const bow = read(`${kind}_bow.json`) || provisionalBow(kind);
  return { spec, bow, instrument: new Instrument(spec), bowGeo: new Bow(bow) };
}

// ------------------------------------------------------------------------------------------------ geometry
export class Instrument {
  constructor(spec) {
    this.spec = spec;
    this.kind = spec.kind;
    this.strings = spec.strings.map((s) => ({ ...s, L: s.vibrating_length || v3.dist(s.nut, s.bridge), dir: v3.norm(v3.sub(s.nut, s.bridge)) }));
    this.n = this.strings.length;
    this.trebleSign = spec.treble_side === '-x' ? -1 : 1;
    const fb = spec.fingerboard;
    this.fb = fb;
    this.real = !spec.provisional;           // the instrument agent's spec: geometry through src/musician/instrument.js
    if (this.real) this._derive();
  }
  // body outline and top plate for specs that give bouts instead of an outline (collisions, QA geometry)
  _derive() {
    const b = this.spec.body;
    if (!b.outline && b.lower_bout_y !== undefined) {
      const yb = b.end_button ? b.end_button[1] : b.lower_bout_y - 0.16, yt = (this.spec.neck.heel_y || b.upper_bout_y + 0.13) + 0.012;
      const lw = b.lower_bout_width / 2, cw = b.c_bout_width / 2, uw = b.upper_bout_width / 2;
      b.outline = [[yb, 0.0], [yb + 0.03, lw * 0.62], [yb + 0.08, lw * 0.88], [b.lower_bout_y, lw], [(b.lower_bout_y + b.c_bout_y) / 2, (lw + cw) / 2 * 0.98], [b.c_bout_y - 0.03, cw * 1.03], [b.c_bout_y, cw],
        [b.c_bout_y + 0.05, (cw + uw) / 2], [b.upper_bout_y, uw], [yt - 0.06, uw * 0.78], [yt - 0.02, uw * 0.4], [yt, 0.03]];
      this.derivedOutline = true;
    }
    if (!b.top_plate && b.top_plate_at_bridge) {
      // plate edge plane: from the bridge foot level to the neck root (where the board's underside meets the body)
      const zb = b.top_plate_at_bridge[2], yh = this.spec.neck.heel_y || 0.41;
      const zh = (b.chest_contact ? b.chest_contact[2] : zb - 0.12) + (this.kind === 'cello' ? 0.125 : 0.035);
      b.top_plate = { z_at_bridge: zb, slope: (zh - zb) / yh, arch: this.kind === 'cello' ? 0.022 : 0.015 };
      b.ribs = b.ribs || (this.kind === 'cello' ? 0.12 : 0.031);
    }
  }

  // point on string i (fractional i interpolates between strings) at distance d from the bridge along it (unpressed)
  stringPoint(i, d) {
    const a = this._str(i);
    return v3.madd(a.bridge, a.dir, d);
  }
  _stopReal(i, semis, pad) {
    const st = IJ.stopPoint(this.spec, i, semis, pad ? { pad } : {});
    const free = IJ.stopPoint(this.spec, i, semis, { pressed: false, ...(pad ? { pad } : {}) }).p;
    return { centre: st.p, n: st.normal, dir: st.dir, free, d: st.sounding_length, onBoard: st.onBoard };
  }
  _str(i) {
    if (Number.isInteger(i)) return this.strings[clamp(i, 0, this.n - 1)];
    const i0 = clamp(Math.floor(i), 0, this.n - 1), i1 = clamp(i0 + 1, 0, this.n - 1), t = i - i0;
    const s0 = this.strings[i0], s1 = this.strings[i1];
    const bridge = v3.lerp(s0.bridge, s1.bridge, t), nut = v3.lerp(s0.nut, s1.nut, t);
    return { bridge, nut, L: v3.dist(bridge, nut), dir: v3.norm(v3.sub(nut, bridge)), radius: lerp(s0.radius, s1.radius, t) };
  }
  // distance from the bridge of the stop `semis` semitones above the open string (equal temperament on the vibrating length)
  stopDist(i, semis) { return this._str(i).L * Math.pow(2, -semis / 12); }
  // heel of the neck (thumb limit before thumb position)
  get heelY() { return this.spec.neck.heel_y; }
  // y (IF) of a stop on string i
  stopPoint(i, semis) { return this.stringPoint(i, this.stopDist(i, semis)); }

  // fingerboard surface height at (x, y) (cylindrical across, centre line from the spec's samples)
  boardZ(x, y) {
    if (this.real) return IJ.fingerboard(this.spec, x, y).z;
    const zc = lin(this.fb.surface, y)[0];
    const R = this.fb.radius_across;
    return zc - (R - Math.sqrt(Math.max(R * R - x * x, 0)));
  }
  boardNormal(x, y) {
    if (this.real) return IJ.fingerboard(this.spec, x, y).normal;
    const e = 0.001;
    const gx = (this.boardZ(x + e, y) - this.boardZ(x - e, y)) / (2 * e), gy = (this.boardZ(x, y + e) - this.boardZ(x, y - e)) / (2 * e);
    return v3.norm([-gx, -gy, 1]);
  }
  boardHalfWidth(y) {
    const t = clamp((this.fb.nut_y - y) / (this.fb.nut_y - this.fb.end_y), 0, 1);
    return lerp(this.fb.width_nut, this.fb.width_end, t) / 2;
  }
  // the stop as the finger makes it: the string pressed onto the board under the pad. Returns the string centre on the board
  // (`centre`), the top of the pressed string where the pad touches (`top`), the board normal there (`n`), the string's
  // direction (`dir`) and its radius.
  stop(i, semis, pad = 0) {
    i = clamp(i, 0, this.n - 1);            // the brain's interpolated string can be -1e-22 (floor -> -1)
    if (this.real) {
      const i0 = Math.floor(i), t = i - i0;
      const a = this._stopReal(Math.min(i0, this.n - 1), semis, pad);
      const b = t > 1e-6 ? this._stopReal(Math.min(i0 + 1, this.n - 1), semis, pad) : a;
      const L3 = (u, v) => v3.lerp(u, v, t);
      const r = lerp(this.strings[Math.min(i0, this.n - 1)].radius, this.strings[Math.min(i0 + 1, this.n - 1)].radius, t);
      const centre = L3(a.centre, b.centre), n = v3.norm(L3(a.n, b.n));
      return { centre, top: v3.madd(centre, n, r), n, dir: v3.norm(L3(a.dir, b.dir)), radius: r, free: L3(a.free, b.free), d: lerp(a.d, b.d, t), onBoard: a.onBoard };
    }
    const s = this._str(i);
    const d = this.stopDist(i, semis);
    const p = v3.madd(s.bridge, s.dir, d);
    const zb = this.boardZ(p[0], p[1]);
    const n = this.boardNormal(p[0], p[1]);
    const centre = [p[0], p[1], zb + s.radius];
    return { centre, top: v3.madd(centre, n, s.radius), n, dir: s.dir, radius: s.radius, free: p, d };
  }
  // how far the pressed string sits below its free line at the stop (for hover targets etc.)
  // neck cross-section below the board at y: half-ellipse of the neck's width, from the board's underside to the back
  neckAt(y) {
    const bp = this.spec.neck.back_profile;
    const [depth, width] = lin(bp, y);
    const ztop = lin(this.fb.surface, y)[0];
    return { depth, width, ztop, zback: ztop - depth, thick: this.fb.thickness || 0.005 };
  }
  // point on the neck's surface at y and angle phi (0 = the back centre, +pi/2 = the +x side), with its outward normal
  neckSurface(y, phi) {
    if (this.real) { const q = IJ.neckPoint(this.spec, y, clamp(phi / (Math.PI / 2), -1, 1)); return { p: q.p, n: q.normal }; }
    const { depth, width, ztop, thick } = this.neckAt(y);
    const a = width / 2, b = depth - thick;           // semi-axes of the half-ellipse below the board's underside
    const zc = ztop - thick;
    const p = [a * Math.sin(phi), y, zc - b * Math.cos(phi)];
    const n = v3.norm([Math.sin(phi) / a, 0, -Math.cos(phi) / b]);
    return { p, n };
  }
  // signed distance (m, + outside) of an IF point from the neck's surface (the measured section at its y: board edges and the
  // back of the neck, in the section plane); null outside the measured sections. Round 5: the violin's index base on the neck.
  neckDist(q) {
    const S = this.spec.neck?.sections;
    if (!this.real || !S || q[1] < S[0].y || q[1] > S[S.length - 1].y) return null;
    const ol = IJ.neckSection(this.spec, q[1]).outline;
    let best = Infinity, sg = 1;
    for (let k = 0; k + 1 < ol.length; k++) {
      const a = ol[k], b = ol[k + 1], ex = b[0] - a[0], ez = b[1] - a[1], L2 = ex * ex + ez * ez || 1e-12;
      const t = clamp(((q[0] - a[0]) * ex + (q[2] - a[1]) * ez) / L2, 0, 1);
      const dx = q[0] - (a[0] + ex * t), dz = q[2] - (a[1] + ez * t), d = Math.hypot(dx, dz);
      if (d < best) { best = d; sg = Math.sign(dx * ez - dz * ex) || 1; }
    }
    // the outline runs treble edge -> back -> bass edge; its interior (the neck) is on one consistent side: check with the centre
    if (this._neckSide === undefined) {
      const ys = (S[0].y + S[S.length - 1].y) / 2, o2 = IJ.neckSection(this.spec, ys).outline, m = o2[o2.length >> 1];
      const c = [0, ys, (m[1] + this.boardZ(0, ys)) / 2];
      const a = o2[(o2.length >> 1) - 1], b = m, ex = b[0] - a[0], ez = b[1] - a[1];
      this._neckSide = -Math.sign((c[0] - a[0]) * ez - (c[2] - a[1]) * ex) || 1;
    }
    // above the board's top (between the edges) counts as outside
    if (Math.abs(q[0]) < this.boardHalfWidth(q[1]) && q[2] > this.boardZ(q[0], q[1])) return q[2] - this.boardZ(q[0], q[1]);
    return best * sg * this._neckSide;
  }
  topPlateZ(x, y) {
    const tp = this.spec.body.top_plate || { z_at_bridge: -0.088, slope: 0.139, arch: 0.025 };
    const w = this.halfBodyWidth(y) || 0.001;
    const a = clamp(1 - (x / w) ** 2, 0, 1);
    return tp.z_at_bridge + tp.slope * y + tp.arch * Math.sqrt(a);
  }
  halfBodyWidth(y) { const o = this.spec.body.outline; if (!o) return 0; if (y < o[0][0] || y > o[o.length - 1][0]) return 0; return lin(o, y)[0]; }
  bridgeArc() { return this.strings.map((s) => [s.bridge[0], s.bridge[2]]); }
}

export class Bow {
  constructor(b) {
    this.b = b;
    this.L = b.hair_length;
    this.width = b.hair_width;
    this.thickness = b.hair_thickness || 0.0008;
    this.frog = b.frog || {};
  }
  // stick centre (BF) at x
  stickAt(x) { const [z, r] = lin(this.b.stick, x); return { p: [x, 0, z], r }; }
  hairPoint(u) { return [u * this.L, 0, 0]; }
}

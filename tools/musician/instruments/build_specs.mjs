// Instrument and bow specs for the musician engine (docs/MUSICIAN.md, "Instruments").
//
//   node tools/musician/instruments/build_specs.mjs [cello|violin|viola ...]
//
// Writes tools/musician/instruments/<kind>.json (+ <kind>_bow.json). The design is done in the corrected MESH frame of the
// instrument (the Meshy model after the corrections below, Blender axes, metres: x across with the treble side at +x, y up
// the neck, z out of the top): lutherie standards (string length, spacings, actions, board, projection, gauges) are fitted
// to the anchors measured on the Meshy model (tools/musician/instruments/measure/<kind>.json, from measure_meshy.py: where
// the bridge stands, the height of the top plate there, the board's height at the nut, the neck, the pegs, the tailpiece).
// The instrument frame (IF) then follows from the strings; build_instrument.py (Blender) builds the board, nut, bridge,
// pegs and strings from the spec, so the mesh and the spec agree by construction.
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { stopPoint, maxSemisOnBoard, boardSurfaceMesh, applyMat4, bridgeLevelFrame, vec } from '../../../src/musician/instrument.js';

const HERE = path.dirname(fileURLToPath(import.meta.url));
const { add, sub, mul, dot, cross, len, norm } = vec;
const r6 = (v) => Math.round(v * 1e6) / 1e6;
const R6 = (a) => a.map(r6);

// ---------------------------------------------------------------------------------------------------------- designs
// Units: metres. Mesh-frame anchors (y, z) are measured on the Meshy GLB (as imported in Blender); x values are after the
// body's x scale. Sources for the lutherie numbers: standard full-size dimensions (Strad / luthier set-up tables, e.g.
// string length cello 690-695, violin 328-330, viola 370-380 mm; spacings at the nut and the bridge; board radii; actions
// at the end of the board for steel-core strings; gauges of common synthetic / steel sets: cello Larsen/Spirocore class,
// violin Dominant class, viola Dominant class).
export const DESIGNS = {
  cello: {
    source: 'T:/dt-work/chars/instruments/cello_v2.glb',
    names: ['C', 'G', 'D', 'A'], midi: [36, 43, 50, 57],
    diameter: [0.00170, 0.00135, 0.00108, 0.00085],
    wound: [true, true, true, true],                         // all four steel-core, wound (Larsen / Spirocore class)
    silk: ['#7a2f7a', '#7a2f7a', '#7a2f7a', '#7a2f7a'],
    L: 0.690,
    // corrections of the Meshy model: the body is ~5% too wide (bouts 455/363/250 mm vs 440/345/235), the neck too wide
    // for a 33 mm board at the nut (39 mm): x scaled by scale_x everywhere and the neck narrowed to the board's width
    scale_x: 0.955,
    bridge: { y: 0.684, spacing: 0.0160, top_thick: 0.0021, feet_thick: 0.0052, top_halfwidth: 0.046, feet_halfspan: 0.0455, foot_width: 0.020 },
    nut: { spacing: 0.0075, action: [0.0009, 0.0008, 0.0007, 0.0006], thick: 0.010, y_ref: 1.370, z_ref: 0.0530 },
    // the Meshy pegbox opens 15 mm behind our nut (its own nut sat 8 mm too far from the bridge: 699 mm strings): the scroll
    // and pegbox are moved down the neck by dy (dz follows the neck's slope), blended over [from, to]
    scroll_shift: { dy: -0.0045, dz: 0.00073, from: 1.345, to: 1.368 },
    board: { length: 0.580, w_nut: 0.033, w_end: 0.063, radius: 0.065, relief: 0.0008, projection: 0.082, cut: 0.009, t_end: 0.016 },
    action_end: [0.0068, 0.0062, 0.0055, 0.0048],           // bottom of the string above the board at its end
    neck: { heel_y: 1.090, ramp: 0.015, pegbox_ramp: 0.014, top_end_y: 1.345 },
    tail: { y: 0.567, z: 0.1420, x: [-0.0245, -0.0080, 0.0080, 0.0245], tuners: [true, true, true, true] },
    // peg shaft axes (along x) through (y, z); the strings: lower pegs C (bass) and A (treble), upper pegs G and D
    // wall: the pegbox's inner half-width at the peg (measured: ray across from the centre to the far cheek)
    pegs: [{ side: -1, y: 1.3903, z: 0.0199, wall: 0.0210 }, { side: -1, y: 1.4481, z: -0.0282, wall: 0.0161 }, { side: 1, y: 1.4683, z: -0.0469, wall: 0.0146 }, { side: 1, y: 1.4134, z: 0.0081, wall: 0.0187 }],
    peg: { shaft_r: 0.0045, inner_hw: 0.0165, turns: 3.0 },
    pegbox: { y_end: 1.486, wall: 0.007 },                   // the cavity is rebuilt: floor 7 mm above the back, ends at the scroll
    body: { end_button_y: 0.3266, endpin: [0, 0, 0], chest_y: 1.043 },
    // round 2: the endpin is its own static mesh (SM_CelloEndpin) so the player's length can be set (props.hold.endpin_length_m).
    // Axis: the Meshy rod's axis (mesh x = z = 0, along -y). Rod 10 mm steel, tungsten point, rubber cap slid up the rod.
    // round 2 close-up parts (build_instrument.py + parts.py): tailpiece (French model, ebony, fret at tail.y), saddle, tail gut,
    // Hill-style fine tuners (size 1), French cello bridge; endpin socket (plug + collar + thumb screw)
    parts: { bridge_style: 'cello', bevel: 0.00035, fill: 0.0012,
      tailpiece: { length: 0.236, top_ext: 0.006, w_top: 0.064, w_bot: 0.030, thick_top: 0.012, thick_bot: 0.010, gap_bot: 0.010, fret_h: 0.003,
        fret_depth: 0.006, crown: 0.0025, re: 0.003, hole_r: 0.0, gut_dx: 0.0085, gut_dy: 0.013 },
      saddle: { hw: 0.026, depth: 0.011, h: 0.004 }, gut_r: 0.0019, tuner_s: 1.0, tuner_hook_dy: 0.0055, end: 'socket', cut_rib_x: 0.026 },
    endpin_part: { rod_d: 0.010, rod_length: 0.45, point_length: 0.024, length_default: 0.3266, length_range: [0.0, 0.40],
      collar_length: 0.024 },
  },
  violin: {
    source: 'T:/dt-work/chars/instruments/violin_v2.glb',
    names: ['G', 'D', 'A', 'E'], midi: [55, 62, 69, 76],
    diameter: [0.00080, 0.00079, 0.00069, 0.00026],
    wound: [true, true, true, false],
    silk: ['#3c5a8c', '#2f7d58', '#b8923c', '#d9d2c0'],
    L: 0.328,
    // body bouts 215/175/119 mm vs 207/168/111: x 0.96; the board at the nut 26 mm wide vs 24: the neck narrowed
    scale_x: 0.96,
    // the Meshy bridge stands at its f-hole notches (y 0.166); 328 mm puts the nut where the Meshy nut is. The neck stop is
    // then ~136 mm (standard 130): the Meshy body is 6 mm short at the neck end; left as it is (f-holes and bridge agree)
    // round 2: the body's upper edge (centre line, measured from the plan widths: 0.3597) is moved up the neck so the neck stop
    // (nut to the edge) is 130 mm instead of 132; the upper bout is stretched from y0 and the neck compressed back to the nut
    // (body_warp; the bridge, f-holes, nut, pegbox and scroll do not move)
    body_warp: { y0: 0.215, edge: 0.3597, neck_stop: 0.130, top_gap: 0.012 },
    bridge: { y: 0.166, spacing: 0.0113, top_thick: 0.0013, feet_thick: 0.0046, top_halfwidth: 0.0208, feet_halfspan: 0.0215, foot_width: 0.0112 },
    nut: { spacing: 0.0055, action: [0.0005, 0.00045, 0.0004, 0.0003], thick: 0.006, y_ref: 0.478, z_ref: 0.0169 },
    board: { length: 0.270, w_nut: 0.024, w_end: 0.0425, radius: 0.042, relief: 0.0005, projection: 0.0275, cut: 0.0055, t_end: 0.0095 },
    action_end: [0.0052, 0.0046, 0.0040, 0.0033],
    neck: { heel_y: 0.356, ramp: 0.008, pegbox_ramp: 0.007, top_end_y: 0.482 },
    tail: { y: 0.114, z: 0.0480, x: [-0.0160, -0.0055, 0.0055, 0.0160], tuners: [false, false, false, true], dive: [-0.0045, -0.0035] },
    parts: { bridge_style: 'violin', bevel: 0.0002, fill: 0.0006,
      tailpiece: { length: 0.111, top_ext: 0.0035, w_top: 0.041, w_bot: 0.017, thick_top: 0.0075, thick_bot: 0.0055, gap_bot: 0.0045, fret_h: 0.0018,
        fret_depth: 0.0035, crown: 0.0012, re: 0.0016, hole_r: 0.0013, gut_dx: 0.0042, gut_dy: 0.0065 },
      saddle: { hw: 0.0165, depth: 0.0068, h: 0.0022 }, gut_r: 0.0011, tuner_s: 0.66, end: 'button', button_s: 1.0, cut_rib_x: 0.009, chin_cut_y: 0.036, edge_overhang: 0.0025 },
    pegs: [{ side: -1, y: 0.5046, z: -0.0057, wall: 0.0136 }, { side: -1, y: 0.5382, z: -0.0258, wall: 0.0126 }, { side: 1, y: 0.5482, z: -0.0318, wall: 0.0113 }, { side: 1, y: 0.5154, z: -0.0114, wall: 0.0128 }],
    peg: { shaft_r: 0.0029, inner_hw: 0.0085, turns: 3.5 },
    pegbox: { y_end: 0.555, wall: 0.004 },
    body: { end_button_y: -0.0111, chinrest: [-0.0574, 0.0364, 0.031], collarbone_y: 0.025 },
  },
  viola: {
    source: 'T:/dt-work/chars/instruments/viola_v2.glb',
    names: ['C', 'G', 'D', 'A'], midi: [48, 55, 62, 69],
    diameter: [0.00120, 0.00098, 0.00084, 0.00068],
    wound: [true, true, true, true],
    silk: ['#5a3c8c', '#5a3c8c', '#5a3c8c', '#5a3c8c'],
    L: 0.375,                                                 // a 16.5" (419 mm) viola: the Meshy body is 420 mm
    // bouts 246/202/140 mm vs ~245/200/133: x 0.985; the board at the nut 29 mm wide vs 24.5: the neck narrowed
    scale_x: 0.985,
    bridge: { y: 0.190, spacing: 0.0127, top_thick: 0.0015, feet_thick: 0.0046, top_halfwidth: 0.0228, feet_halfspan: 0.0228, foot_width: 0.0110 },
    nut: { spacing: 0.0058, action: [0.0006, 0.00055, 0.0005, 0.0004], thick: 0.0065, y_ref: 0.540, z_ref: 0.0122 },
    board: { length: 0.305, w_nut: 0.0245, w_end: 0.046, radius: 0.046, relief: 0.0006, projection: 0.029, cut: 0.006, t_end: 0.0105 },
    action_end: [0.0060, 0.0053, 0.0047, 0.0040],
    neck: { heel_y: 0.416, ramp: 0.008, pegbox_ramp: 0.007, top_end_y: 0.556 },
    // round 2: the Meshy neck is 18-20 mm deep (board top to back); 20-22 is usual: the back of the neck is moved down by add
    // (scaled below the glue line), ramped out over ramp_heel at the heel and ramp_top before the nut
    neck_deepen: { add: 0.0020, ramp_heel: 0.022, ramp_top: 0.008 },
    tail: { y: 0.131, z: 0.0520, x: [-0.0183, -0.0063, 0.0063, 0.0183], tuners: [false, false, false, true], dive: [-0.005, -0.004] },
    parts: { bridge_style: 'violin', bevel: 0.00022, fill: 0.00065,
      tailpiece: { length: 0.126, top_ext: 0.004, w_top: 0.046, w_bot: 0.019, thick_top: 0.008, thick_bot: 0.006, gap_bot: 0.005, fret_h: 0.002,
        fret_depth: 0.004, crown: 0.0013, re: 0.0018, hole_r: 0.0014, gut_dx: 0.0047, gut_dy: 0.0072 },
      saddle: { hw: 0.018, depth: 0.0072, h: 0.0024 }, gut_r: 0.0012, tuner_s: 0.74, end: 'button', button_s: 1.1, cut_rib_x: 0.010, chin_cut_y: 0.040, edge_overhang: 0.0028 },
    pegs: [{ side: -1, y: 0.5779, z: -0.0083, wall: 0.0162 }, { side: -1, y: 0.6126, z: -0.0327, wall: 0.0150 }, { side: 1, y: 0.6245, z: -0.0387, wall: 0.0139 }, { side: 1, y: 0.5900, z: -0.0127, wall: 0.0146 }],
    peg: { shaft_r: 0.0031, inner_hw: 0.0095, turns: 3.2 },
    pegbox: { y_end: 0.636, wall: 0.0045 },
    body: { end_button_y: -0.0103, chinrest: [-0.0628, 0.0422, 0.036], collarbone_y: 0.028 },
  },
};

// ------------------------------------------------------------------------------------------------------------ build
function lin(rows, k) {
  if (k <= rows[0][0]) return rows[0].slice(1);
  if (k >= rows[rows.length - 1][0]) return rows[rows.length - 1].slice(1);
  let i = 1;
  while (rows[i][0] < k) i++;
  const a = rows[i - 1], b = rows[i], t = (k - a[0]) / (b[0] - a[0]);
  return a.slice(1).map((v, j) => v + (b[j + 1] - v) * t);
}

function median(a) { const b = a.slice().sort((p, q) => p - q); return b[b.length >> 1]; }

export function buildSpec(kind) {
  const D = DESIGNS[kind];
  const meas = JSON.parse(fs.readFileSync(path.join(HERE, 'measure', `${kind}.json`), 'utf8'));
  const n = D.names.length, mid = (n - 1) / 2;
  const radius = D.diameter.map((d) => d / 2);
  const sx = D.scale_x;

  // top plate across the bridge (strings removed: outliers above the median)
  const plate = meas.plate_at_bridge.filter((p) => Math.abs(p[0]) < 0.08);
  const med = median(plate.map((p) => p[1]));
  const plateRows = plate.filter((p) => p[1] < med + 0.004).map((p) => [p[0] * sx, p[1]]);
  const plateZ = (x) => lin(plateRows, x)[0];
  const plate0 = plateZ(0);

  // board: straight edge through the Meshy board's height at the nut and the projection over the plate at the bridge
  const B = D.board, yb = D.bridge.y;
  const slope = (plate0 + B.projection - D.nut.z_ref) / (yb - D.nut.y_ref);
  const model = { frame: 'mesh', y_ref: D.nut.y_ref, z_ref: D.nut.z_ref, slope, relief: B.relief, radius: B.radius, nut_y: 0, end_y: 0 };
  const dyBoard = B.length / Math.sqrt(1 + slope * slope);
  const fbz = (x, y) => boardSurfaceMesh({ fingerboard: { model } }, x, y).z;

  const xn = (i) => (i - mid) * D.nut.spacing * 1;
  const xb = (i) => (i - mid) * D.bridge.spacing;
  const strings = (yn) => {
    model.nut_y = yn; model.end_y = yn - dyBoard;
    const ye = model.end_y;
    return D.names.map((name, i) => {
      const r = radius[i];
      const N = [xn(i), yn, fbz(xn(i), yn) + D.nut.action[i] + r];
      const xe = xn(i) + (xb(i) - xn(i)) * (yn - ye) / (yn - yb);
      const E = [xe, ye, fbz(xe, ye) + D.action_end[i] + r];
      const t = (yn - yb) / (yn - ye);
      const Bp = [xb(i), yb, N[2] + (E[2] - N[2]) * t];
      return { name, N, E, B: Bp, L: len(sub(Bp, N)) };
    });
  };
  // nut position: the middle strings' vibrating length = L
  let lo = yb + D.L * 0.95, hi = yb + D.L * 1.05;
  for (let it = 0; it < 80; it++) {
    const m = 0.5 * (lo + hi), S = strings(m);
    if (0.5 * (S[1].L + S[2].L) > D.L) hi = m; else lo = m;
  }
  const yn = 0.5 * (lo + hi);
  const S = strings(yn);

  // round 2 body warp (violin: neck stop 130 mm): y -> y + dy * w(y), w rising (smoothstep) from y0 to the body's upper edge, then
  // falling back to 0 just before the nut (the neck is compressed); the bridge, strings, board, nut and pegbox do not move
  const BW = D.body_warp;
  const warp = BW ? (() => {
    const y0 = BW.y0, y1 = BW.edge, y2 = yn - BW.top_gap, dy = (yn - BW.neck_stop) - BW.edge;
    const ss = (t) => { t = Math.min(1, Math.max(0, t)); return t * t * (3 - 2 * t); };
    const w = (y) => (y <= y0 || y >= y2 ? 0 : (y <= y1 ? ss((y - y0) / (y1 - y0)) : 1 - ss((y - y1) / (y2 - y1))));
    return { y0, y1, y2, dy, f: (y) => y + dy * w(y) };
  })() : null;
  const wy = (y) => (warp ? warp.f(y) : y);

  // instrument frame
  const O = mul(add(S[1].B, S[2].B), 0.5);
  const Nm = mul(add(S[1].N, S[2].N), 0.5);
  let ey = norm(sub(Nm, O)); ey = norm([0, ey[1], ey[2]]);
  const ez = norm(sub([0, 0, 1], mul(ey, ey[2])));
  const ex = cross(ey, ez);
  const toIF = (p) => { const d = sub(p, O); return [dot(ex, d), dot(ey, d), dot(ez, d)]; };
  const dirIF = (v) => [dot(ex, v), dot(ey, v), dot(ez, v)];
  const t0 = [-dot(ex, O), -dot(ey, O), -dot(ez, O)];
  const mesh_to_if = [ex[0], ey[0], ez[0], 0, ex[1], ey[1], ez[1], 0, ex[2], ey[2], ez[2], 0, t0[0], t0[1], t0[2], 1];

  // ---------------------------------------------------------------- string paths (mesh frame): peg winding, nut, bridge, tail
  const tailX = D.tail.x.map((x) => x * sx);
  const paths = S.map((s, i) => {
    const r = radius[i];
    const T = [tailX[i], D.tail.y, D.tail.z + r];
    // over the nut: the string follows the nut's top to its back edge, then down to the peg
    const nutBack = [s.N[0], yn + D.nut.thick, s.N[2] - 0.0012];
    const sh = D.scroll_shift || { dy: 0, dz: 0 };
    const pg = { ...D.pegs[i], y: D.pegs[i].y + sh.dy, z: D.pegs[i].z + sh.dz };
    const rho = D.peg.shaft_r + r;
    // landing on the shaft: outer strings near their cheek, inner strings nearer the middle; winding towards the peg's head
    const outer = i === 0 || i === n - 1;
    const pitch = 1.08 * D.diameter[i];
    const span = pitch * D.peg.turns;
    const wall = pg.wall ?? D.peg.inner_hw;
    const xEnd = pg.side * (outer ? wall - 0.0010 - r : wall * 0.60);
    const xLand = xEnd - pg.side * span;
    // tangent from the nut's back edge (in the y-z plane) to the shaft circle, on the upper side
    const P = [nutBack[1], nutBack[2]], C = [pg.y, pg.z];
    const dP = [P[0] - C[0], P[1] - C[1]], dl = Math.hypot(dP[0], dP[1]);
    const base = Math.atan2(dP[1], dP[0]), off = Math.acos(rho / dl);
    const cand = [base + off, base - off].map((a) => ({ a, z: C[1] + rho * Math.sin(a) }));
    const tan = cand[0].z > cand[1].z ? cand[0] : cand[1];
    // direction of travel when arriving: from P towards the tangent point; the wrap continues with the same sense
    const Tp = [C[0] + rho * Math.cos(tan.a), C[1] + rho * Math.sin(tan.a)];
    const v = [Tp[0] - P[0], Tp[1] - P[1]];
    const rad = [Tp[0] - C[0], Tp[1] - C[1]];
    const sense = Math.sign(rad[0] * v[1] - rad[1] * v[0]) || 1;  // + = counter-clockwise in (y, z)
    const helix = [];
    const steps = Math.ceil(D.peg.turns * 24);
    for (let k = 0; k <= steps; k++) {
      const f = k / steps, a = tan.a + sense * f * D.peg.turns * 2 * Math.PI;
      helix.push([xLand + (xEnd - xLand) * f, C[0] + rho * Math.cos(a), C[1] + rho * Math.sin(a)]);
    }
    helix.reverse();                                         // from the wound end to the landing
    // over the tailpiece's fret and down into its hole (violin, viola); the cello's strings end in fine tuners
    const dive = D.tail.dive && !D.tail.tuners[i] ? [[T[0], T[1] + D.tail.dive[0], T[2] + D.tail.dive[1]]] : [];
    const pts = [...helix, nutBack, s.N, s.B, T, ...dive];
    return { pts, nutIndex: helix.length + 1, bridgeIndex: helix.length + 2, peg: [0.5 * (xLand + xEnd), pg.y, pg.z], T };
  });

  // ---------------------------------------------------------------- neck: narrowing table and sections
  const N = D.neck;
  const boardHW = (ym) => {
    const s = Math.min(1, Math.max(0, (yn - ym) / (yn - model.end_y)));
    return 0.5 * (B.w_nut + (B.w_end - B.w_nut) * s);
  };
  const cutIdx = Math.round(B.cut * 1000) + 1;               // Meshy half-width 1 mm below the cut (glue) line
  const neckScale = [];
  for (const row of meas.neck) {
    if (row.y > N.top_end_y + 0.03) continue;
    const hwM = row.halfwidth_by_depth_mm[cutIdx];
    if (!hwM) continue;
    let s = Math.min(1, boardHW(wy(row.y)) / (sx * hwM));
    // ramps: into the body at the heel, into the pegbox past the nut
    const rampIn = Math.min(1, Math.max(0, (row.y - (N.heel_y - N.ramp)) / N.ramp));
    const rampOut = Math.min(1, Math.max(0, (yn + N.pegbox_ramp - row.y) / N.pegbox_ramp));
    s = 1 + (s - 1) * Math.min(rampIn, rampOut);
    neckScale.push([r6(row.y), r6(s)]);
  }
  const nsc = (y) => lin(neckScale, y)[0];
  // the cut (glue) line: Meshy board top - cut, on the neck; my board's top is above the Meshy one by dz(y)
  const sections = [], back = [];
  for (const row of meas.neck) {
    if (row.y < N.heel_y + 0.029 || row.y > N.top_end_y || row.top - row.back > 0.06) continue;
    const ym = wy(row.y), f = sx * nsc(row.y);
    const hw = boardHW(ym), top = fbz(0, ym), edge = fbz(hw, ym);
    const glue = row.top - B.cut;
    const outline = [[hw, edge], [hw, glue]];
    const hwd = row.halfwidth_by_depth_mm;
    const below = [];
    for (let k = cutIdx; k < hwd.length; k++) {
      const z = row.top - k / 1000;
      if (z < row.back + 0.0005) break;
      if (hwd[k] === null) break;
      below.push([hwd[k] * f, z]);
    }
    for (const p of below) outline.push(p);
    outline.push([0, row.back]);
    for (const p of below.slice().reverse()) outline.push([-p[0], p[1]]);
    outline.push([-hw, glue], [-hw, edge]);
    const oIF = outline.map(([x, z]) => { const q = toIF([x, ym, z]); return [r6(q[0]), r6(q[2])]; });
    const yIF = toIF([0, ym, row.back])[1];
    sections.push({ y: r6(yIF), y_mesh: r6(ym), top_z: r6(toIF([0, ym, top])[2]), outline: oIF });
    const maxW = Math.max(...below.map((p) => p[0]), hw);
    back.push([r6(yIF), r6(top - row.back), r6(2 * maxW)]);
  }
  // measured on the built mesh (second pass): replaces the estimate from the Meshy half-widths
  const secF = path.join(HERE, 'measure', `${kind}_sections.json`);
  if (fs.existsSync(secF)) {
    sections.length = 0; back.length = 0;
    for (const sec of JSON.parse(fs.readFileSync(secF, 'utf8')).sections) {
      const ym = sec.y_mesh, top = fbz(0, ym);
      const o = sec.outline_mesh;
      const zmin = Math.min(...o.map((p) => p[1])), xs = o.map((p) => p[0]);
      const yIF = toIF([0, ym, zmin])[1];
      sections.push({ y: r6(yIF), y_mesh: r6(ym), top_z: r6(toIF([0, ym, top])[2]), outline: o.map(([x, z]) => { const q = toIF([x, ym, z]); return [r6(q[0]), r6(q[2])]; }) });
      back.push([r6(yIF), r6(top - zmin), r6(Math.max(...xs) - Math.min(...xs))]);
    }
  }
  sections.sort((a, b) => a.y - b.y); back.sort((a, b) => a[0] - b[0]);

  // ---------------------------------------------------------------- bridge arc (top of the bridge: string bottoms, grooves 1/3 d)
  const arcPts = S.map((s, i) => [s.B[0], s.B[2] - radius[i] + D.diameter[i] / 3]);
  // quadratic least squares through the four notch heights, sampled across the bridge top
  const fit = (() => {
    let A = [[0, 0, 0], [0, 0, 0], [0, 0, 0]], bb = [0, 0, 0];
    for (const [x, z] of arcPts) { const r = [1, x, x * x]; for (let a = 0; a < 3; a++) { bb[a] += r[a] * z; for (let c = 0; c < 3; c++) A[a][c] += r[a] * r[c]; } }
    // solve 3x3
    const M = A.map((row, i) => [...row, bb[i]]);
    for (let c = 0; c < 3; c++) { let p = c; for (let r = c + 1; r < 3; r++) if (Math.abs(M[r][c]) > Math.abs(M[p][c])) p = r; [M[c], M[p]] = [M[p], M[c]]; for (let r = 0; r < 3; r++) if (r !== c) { const f = M[r][c] / M[c][c]; for (let k = c; k < 4; k++) M[r][k] -= f * M[c][k]; } }
    return [M[0][3] / M[0][0], M[1][3] / M[1][1], M[2][3] / M[2][2]];
  })();
  const arcZ = (x) => fit[0] + fit[1] * x + fit[2] * x * x;
  const bw = D.bridge.top_halfwidth;
  const arcMesh = [];
  for (let k = 0; k <= 40; k++) { const x = -bw + (2 * bw * k) / 40; arcMesh.push([x, arcZ(x)]); }

  // ---------------------------------------------------------------- body markers (mesh frame)
  const W = meas.widths.map(([y, x0, x1, ztop, zbot]) => [wy(y), (x1 - x0) * sx]);
  const argExt = (y0, y1, better) => W.filter(([y]) => y >= y0 && y <= y1).reduce((a, b) => (better(b[1], a[1]) ? b : a));
  const lower = argExt(D.body.end_button_y + 0.02, yb, (a, b) => a > b);
  const upper = argExt(yb + 0.1, wy(D.neck.heel_y), (a, b) => a > b);
  const cbout = argExt(lower[0], upper[0], (a, b) => a < b);
  const backAt = (y) => { const w = meas.widths.find((r) => Math.abs(r[0] - y) < 0.003); return w ? w[4] : null; };

  const spec = {
    kind, version: 2, treble_side: '+x',
    generator: 'tools/musician/instruments/build_specs.mjs',
    mesh: D.source,
    mesh_note: 'mesh_to_if maps the CORRECTED instrument mesh (build.mesh_fix applied: x scaled, neck narrowed; Blender axes, metres) as exported by build_instrument.py',
    mesh_to_if: R6(mesh_to_if),
    // Unreal: the FBX import (-Z forward, Y up) puts a mesh vertex b (m, Blender axes) at u = 100 * diag(1, -1, 1) * b (cm) in the
    // static mesh; checked by ue_instruments.py (imported bounds vs Blender bounds < 0.05 mm)
    unreal: { static_mesh: `/Game/Musician/Instruments/SM_${kind[0].toUpperCase() + kind.slice(1)}`,
      mesh_to_if: mesh_to_if.map((v, k) => Number((k < 12 ? v * (Math.floor(k / 4) === 1 ? -0.01 : 0.01) : v).toPrecision(10))),
      note: 'static mesh local (cm, Unreal axes) -> IF (m)' },
    strings: S.map((s, i) => ({
      name: s.name, midi: D.midi[i], radius: r6(radius[i]), wound: D.wound[i],
      nut: R6(toIF(s.N)), bridge: R6(toIF(s.B)), tailpiece: R6(toIF(paths[i].T)), peg: R6(toIF(paths[i].peg)),
      vibrating_length: r6(s.L), afterlength: r6(len(sub(paths[i].T, s.B))),
      action_nut: D.nut.action[i], action_end: D.action_end[i],
      path: paths[i].pts.map((p) => R6(toIF(p))), path_nut_index: paths[i].nutIndex, path_bridge_index: paths[i].bridgeIndex,
    })),
    fingerboard: {
      nut_y: r6(toIF([0, yn, fbz(0, yn)])[1]), end_y: r6(toIF([0, model.end_y, fbz(0, model.end_y)])[1]),
      width_nut: B.w_nut, width_end: B.w_end, radius_across: B.radius, relief: B.relief, length: B.length,
      model: Object.fromEntries(Object.entries(model).map(([k, v]) => [k, typeof v === 'number' ? Number(v.toPrecision(10)) : v])),
      surface: [],
    },
    nut: { thickness: D.nut.thick, spacing: D.nut.spacing },
    bridge: {
      spacing: D.bridge.spacing,
      arc: arcMesh.map(([x, z]) => { const q = toIF([x, yb, z]); return [r6(q[0]), r6(q[2])]; }),
      notches: S.map((s, i) => R6(toIF(s.B))),
      // bridge height above the plate: under the lowest string's notch, at the centre, under the highest string's notch
      height_centre: r6(arcZ(0) - plate0), height_bass: r6(arcZ(xb(0)) - plateZ(xb(0))), height_treble: r6(arcZ(xb(n - 1)) - plateZ(xb(n - 1))),
      top_thickness: D.bridge.top_thick, feet_thickness: D.bridge.feet_thick, feet_halfspan: D.bridge.feet_halfspan,
      projection: B.projection,
    },
    neck: { back_profile: back, sections, heel_y: r6(toIF([0, wy(N.heel_y), fbz(0, wy(N.heel_y))])[1]),
      thumb_rest: 'back of the neck; neckPoint(spec, y, s): s = 0 the middle of the back, -1 / +1 the bass / treble board edges' },
    body: {
      lower_bout_y: r6(toIF([0, lower[0], 0])[1]), lower_bout_width: r6(lower[1]),
      c_bout_y: r6(toIF([0, cbout[0], 0])[1]), c_bout_width: r6(cbout[1]),
      upper_bout_y: r6(toIF([0, upper[0], 0])[1]), upper_bout_width: r6(upper[1]),
      top_plate_at_bridge: R6(toIF([0, yb, plate0])),
    },
    build: {
      mesh_fix: { scale_x: sx, neck_scale: neckScale, note: 'x *= scale_x * neck_scale(y) on the Meshy GLB as imported (Blender axes); then neck_deepen (z below the glue line, Meshy y), scroll shift, body_warp (y)',
        body_warp: warp ? { y0: r6(warp.y0), y1: r6(warp.y1), y2: r6(warp.y2), dy: r6(warp.dy) } : null,
        neck_deepen: D.neck_deepen ? { ...D.neck_deepen, heel_y: N.heel_y, nut_y: r6(yn), cut: B.cut,
          rows: meas.neck.filter((r) => r.y <= yn + 0.01).map((r) => [r6(r.y), r6(r.top), r6(r.back)]) } : null },
      design: D,
      mesh: {
        nut_y: r6(yn), end_y: r6(model.end_y), bridge_y: yb, heel_y: r6(wy(N.heel_y)), plate_z_bridge: r6(plate0), board_cut: B.cut,
        strings: S.map((s, i) => ({ N: R6(s.N), B: R6(s.B), T: R6(paths[i].T), path: paths[i].pts.map(R6) })),
        bridge_arc: arcMesh.map(R6), bridge_fit: fit,
      },
    },
    positions_reference: {},
  };
  if (kind === 'cello') {
    spec.body.endpin = R6(toIF(D.body.endpin));
    spec.body.end_button = R6(toIF([0, D.body.end_button_y, 0]));
    const zb = backAt(D.body.chest_y);
    spec.body.chest_contact = R6(toIF([0, D.body.chest_y, zb ?? -0.07]));
    // the endpin as its own part: SM_CelloEndpin is modelled in SM_Cello's axes with its origin at the TIP (the point); place it as a
    // child of the cello actor at u_button + u_axis * length * 100 (cm), no rotation; length = |tip - end_button| (props.hold.endpin_length_m)
    const EP = D.endpin_part, bMesh = [0, D.body.end_button_y, 0], tMesh = D.body.endpin;
    const axM = norm(sub(tMesh, bMesh)), axIF = norm(sub(toIF(tMesh), toIF(bMesh)));
    spec.body.endpin_part = {
      static_mesh: '/Game/Musician/Instruments/SM_CelloEndpin', pivot: 'tip',
      button: R6(toIF(bMesh)), axis: R6(axIF), length_default: EP.length_default, length_range: EP.length_range,
      rod_length: EP.rod_length, rod_diameter: EP.rod_d, point_length: EP.point_length, collar_length: EP.collar_length,
      mesh_to_if: R6(mesh_to_if),
      unreal: { u_button: bMesh.map((v, k) => r6(100 * (k === 1 ? -v : v))), u_axis: R6([axM[0], -axM[1], axM[2]]),
        relative_rotation: [0, 0, 0, 1],
        note: 'child of the SM_Cello actor: relative location (cm) = u_button + u_axis * length_m * 100, no rotation; SM_CelloEndpin local = SM_Cello local - that location' },
      note: 'tip(L) = button + axis * L (IF); mesh_to_if is shared with the cello (the endpin mesh is in the cello mesh axes, translated so the tip is at its origin)',
    };
  } else {
    spec.body.end_button = R6(toIF([0, D.body.end_button_y, 0]));
    spec.body.chinrest = R6(toIF([D.body.chinrest[0] * sx, D.body.chinrest[1], D.body.chinrest[2]]));
    const zb = backAt(D.body.collarbone_y);
    spec.body.collarbone_contact = R6(toIF([0, D.body.collarbone_y, zb ?? -0.03]));
    spec.body.note = 'chinrest: the chin cup (centre of the raised chinrest surface); collarbone_contact: the back plate near the end button on the centre line';
  }
  // board surface samples along the centre (IF)
  for (let k = 0; k <= 40; k++) {
    const ym = yn + (model.end_y - yn) * k / 40;
    const q = toIF([0, ym, fbz(0, ym)]);
    spec.fingerboard.surface.push([r6(q[1]), r6(q[2])]);
  }
  // reference stops: every semitone on the board, pressed (string axis at the board contact)
  for (let i = 0; i < n; i++) {
    const top = maxSemisOnBoard(spec, i);
    spec.positions_reference[D.names[i]] = Array.from({ length: top + 1 }, (_, k) => R6(stopPoint(spec, i, k).p));
  }
  spec.levels = [0, 0.5, 1, 1.5, 2, 2.5, 3].map((lv) => { const f = bridgeLevelFrame(spec, lv, 0.1); return { level: lv, angle_deg: Math.round(f.angle * 180 / Math.PI * 100) / 100, clearance_mm: Number.isFinite(f.clearance) ? Math.round(f.clearance * 1e5) / 100 : null }; });
  return spec;
}

// --------------------------------------------------------------------------------------------------------------- main
if (process.argv[1] && fileURLToPath(import.meta.url) === path.resolve(process.argv[1])) {
  const kinds = process.argv.slice(2).length ? process.argv.slice(2) : Object.keys(DESIGNS);
  for (const kind of kinds) {
    const spec = buildSpec(kind);
    const f = path.join(HERE, `${kind}.json`);
    fs.writeFileSync(f, JSON.stringify(spec, null, 1) + '\n');
    const s = spec.strings;
    console.log(kind, 'written', f);
    console.log('  vibrating lengths', s.map((t) => (t.vibrating_length * 1000).toFixed(2)).join(' '), 'mm; afterlengths', s.map((t) => (t.afterlength * 1000).toFixed(1)).join(' '));
    console.log('  bridge heights (mm) bass/centre/treble', [spec.bridge.height_bass, spec.bridge.height_centre, spec.bridge.height_treble].map((v) => (v * 1000).toFixed(1)).join(' '));
    console.log('  levels', spec.levels.map((l) => `${l.level}:${l.angle_deg}deg/${l.clearance_mm}mm`).join(' '));
    console.log('  stops on board', Object.entries(spec.positions_reference).map(([k, v]) => `${k}:${v.length - 1}`).join(' '));
  }
}

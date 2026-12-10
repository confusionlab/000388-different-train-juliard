// Train motion: a physical model of an older steel passenger coach running on 1940s jointed track, and of the people
// seated in it. Pure maths: no DOM, no renderer, no three.js. The same file runs in the browser (web / Quest, live), in
// headless Chrome (the procedural engine's bake, tools/train3d/procplay_bake.mjs) and in Node (the car-body bake for Unreal,
// tools/train3d/trainshake_bake.mjs). See docs/TRAIN.md, "Train motion".
//
// Coach frame (the web scene's): x along the track (+x = direction of travel), y up, z across (+z = the quartet's window
// side, the right-hand side going forward). Metres, radians, seconds. Floor at y = 0, coach centre at x = 0.
//
// The model, in the order the motion travels:
//   1. TRACK. Vertical profile, alignment and cross-level of each rail: random, from the FRA track-geometry spectra
//      (Federal Railroad Administration classes 1-6; Garg & Dukkipati, Dynamics of Railway Vehicle Systems, 1984:
//      S(W) = k A Wc^2 / (W^2 (W^2 + Wc^2)), cross-level 4 k Av Wc^2 / ((W^2 + Wc^2)(W^2 + Ws^2)), cm^2 / (rad/m)), plus
//      JOINTED RAIL: 39 ft (11.89 m) rails with battered joints (a cusp-shaped dip at each joint), staggered (US practice:
//      the joints of one rail at the middle of the other's rails) or opposite (square joints), a random severity per joint.
//      Gentle curves with superelevation (cant set for a balance speed below the line speed: the coach leans in, the
//      passengers feel the unbalanced rest). Bogie hunting: the kinematic (Klingel) oscillation of worn wheels, a narrow
//      band at speed / 19 m, growing with speed.
//   2. RUNNING GEAR. Two bogies 13 m apart (centres at x = +-6.5 m), two axles each, 2.5 m apart: each axle reads the rail
//      where it is, each bogie averages its two axles; the car body is driven at the two bogie centres (bounce + pitch from
//      the vertical, lateral + yaw from alignment and hunting, roll from cross-level). The wheel-rail geometry is exact:
//      the delays between axles and bogies give the "clickety-clack" rhythm (two knocks 0.11 s apart per bogie, the
//      other bogie 0.59 s later, per joint, at 22 m/s).
//   3. CAR BODY: a rigid body on its secondary suspension (bolster springs, swing hangers, friction / hydraulic dampers),
//      as five base-driven modes with the frequencies and damping of a heavyweight coach (bounce 1.15 Hz, pitch 1.4 Hz,
//      lateral swing-hanger sway 0.72 Hz, yaw 0.95 Hz, roll 1.05 Hz; damping ratios 0.12-0.15: worn dampers), the bogie
//      frames on their primary springs as a low-pass on the rail input (6 Hz vertical, 4 Hz lateral), lower-sway
//      coupling (lateral motion rolls the body about a centre below it), longitudinal surge in the couplers, and the first
//      vertical bending mode of the body shell (9.2 Hz, 4 % damping) rung by each wheel's joint impact.
//   4. PASSENGERS: a seated person driven by the felt acceleration at the seat (specific force: acceleration minus gravity,
//      so a rolled coach is felt as lateral push): the trunk as an actively stiffened inverted pendulum on the pelvis
//      (lateral 1.3 Hz, fore-aft 1.15 Hz), the spine / buttocks compliance (vertical whole-body resonance 5 Hz), the head
//      on the neck (3.0 Hz roll, 2.6 Hz nod) with a reflex that keeps the gaze level (vestibulo-collic, ~60 ms delay), and
//      a slower active correction of the trunk towards upright. Every response is linear: computed per spectral component.
//
// Everything is CLOSED FORM: the track is a sum of sinusoids in distance (on a grid that repeats exactly every `trackLoop`
// metres: the 1700-frame segment at the loop speed, so the Unreal bake loops seamlessly), so each output is a sum of
// sinusoids with the transfer functions applied; the joint knocks are sums of damped sinusoids from the recent crossings.
// Hence a pure function of (track position s, speed v): no state, exactly seekable, deterministic per seed, never
// non-finite. Live, s accumulates from the speed (so speed changes are smooth); for a constant speed s = v t.
//
// API: const ts = createTrainShake(params)
//   ts.addSeat(name, [x, y, z], kind)  -> seat index (x, z of the seat in the coach, y the cushion top); kind 'chin' (violin,
//                                         viola: head and instrument locked to the trunk), 'cello', 'passenger', 'operator' (a camera
//                                         operator: the desktop "camera in the coach" shake)
//   ts.sample(s, v) -> ts.state         ts.sampleTime(t, v) = ts.sample(v t, v)
//   ts.state: { s, v, body[6], hf[6], acc[6], aLat (centripetal, m/s^2), seats: [Float64Array(SEAT_N)], knocks, lastKnock }
//     body = car-body displacement about PIVOT, relative to the straight level track: [x, y, z, rx, ry, rz] (m, rad,
//            rotation vector), hf = its high-frequency part (structural vibration, knocks: > 5 Hz), acc = d2/dt2 of body
//     seats[i] = [lean, pitch, compress, headRoll, headNod, fx, fy, fz, rollAbs, hfY]: trunk lean about x and fore-aft tilt
//            about z (rad, coach axes, relative to the coach), vertical compression (m), head roll / nod relative to the
//            trunk (rad), felt specific force at the seat (m/s^2, dynamic part: static gravity removed), the coach's roll
//            against gravity (rad), the floor's high-frequency vertical motion at the seat (m)
//   ts.feltAt(x, y, z, out3)            felt acceleration (m/s^2, dynamic) at any coach point, for the last sample
//   ts.events(s0, s1, v, cb)            joint crossings in (s0, s1]: cb(sCross, axle 0..3, rail 0 = left 1 = right, strength)
//   ts.bodyTransform(q6, pos3, quat4)   rigid transform of the coach origin for a body displacement about PIVOT
//   ts.params / set / get / exportParams / importParams / reset
const TAU = Math.PI * 2;
const G = 9.81;
const clamp = (x, a, b) => (x < a ? a : x > b ? b : x);
const sstep = (x) => { x = clamp(x, 0, 1); return x * x * (3 - 2 * x); };
const fin = (x) => (Number.isFinite(x) ? x : 0);

// ---------------------------------------------------------------- data (real-world numbers)
// FRA track classes 1..6 (index 0..5): roughness Av (vertical profile, cross-level), Aa (alignment), cm^2 rad/m
export const FRA = { Av: [1.2107, 1.0181, 0.6816, 0.5376, 0.2095, 0.0339], Aa: [3.3634, 1.2107, 0.4128, 0.3027, 0.0762, 0.0339], Wc: 0.8245, Ws: 0.4380, k: 0.25 };
export const GEOM = {
  bogie: 6.5,          // bogie centres at x = +-6.5 m (13 m apart)
  axle: 1.25,          // axles at +-1.25 m from the bogie centre (2.5 m wheelbase)
  gauge: 1.5,          // distance of the wheel-rail contacts (m)
  pivot: [0, 0.9, 0],  // car-body centre of mass, coach frame (0.9 m above the floor)
  swayCentre: 1.2,     // lower-sway roll centre this far below the centre of mass (m)
  swayShare: 0.6,      // share of the lateral suspension travel that is a roll about that centre
  rail: 11.887,        // 39 ft rails
  dipDepth: 0.0025,    // battered joint: 2.5 mm deep ...
  dipWidth: 0.5,       // ... cusp with this decay length each side (m)
  balance: 17,         // cant set for 17 m/s (38 mph): a faster train has cant deficiency on the curves
  curvature: 1 / 1800, // peak curvature of the gentle curves (radius 1.8 km)
  rollCoef: 0.3,       // suspension roll coefficient: body roll outwards per cant deficiency (rad / rad)
  hunting: 19,         // hunting wavelength of worn wheels on these bogies (m)
  huntAmp: 0.002,      // bogie lateral hunting amplitude at full development (m)
  surge: 0.0015,       // coupler surge (m RMS at 22 m/s)
};
export const MODES = {   // car body on its secondary suspension: frequency (Hz), damping ratio
  bounce: [1.15, 0.15], pitch: [1.4, 0.15], lateral: [0.72, 0.15], yaw: [0.95, 0.12], roll: [1.05, 0.12],
  primaryV: [6.0, 0.3],  // bogie frame on its primary springs (+ damper series stiffness): low-pass on the vertical input
  primaryL: [4.0, 0.3],  // ... and on the lateral and roll inputs
  bend: [9.2, 0.04],     // first vertical bending mode of the body shell
  rock: [6.5, 0.06],     // torsion / rocking rung by a one-sided joint impact
};
export const PASSENGER = {
  trunkLat: [1.3, 0.35, 0.45],    // trunk lateral sway: Hz, damping, height of its centre of mass above the hips (m)
  trunkFwd: [1.15, 0.4, 0.45, 0.3], // trunk fore-aft: Hz, damping, height, lean share (a forward-leaning player nods with vertical motion)
  vertical: [5.0, 0.4],           // seated whole-body vertical resonance (Hz, damping)
  headRoll: [3.0, 0.35, 0.15],    // head on the neck, roll: Hz, damping, lever (m)
  headNod: [2.6, 0.35, 0.15, 0.25],
  trunkCtl: [0.4, 0.25, 0.10],    // active trunk correction towards upright: share, time constant (s), delay (s)
  headCtl: [0.12, 0.06],          // gaze-level reflex of the head: time constant, delay (share = params.headLevel)
  chinHead: 0,                    // violin / viola: the head is locked to the instrument, which rides on the collarbone: head,
                                  // instrument, bow and both hands move with the trunk as one (no relative head motion)
};
export const SEAT_N = 10;
export const SEAT = { lean: 0, pitch: 1, compress: 2, headRoll: 3, headNod: 4, fx: 5, fy: 6, fz: 7, rollAbs: 8, hfY: 9 };

// ---------------------------------------------------------------- parameters (one JSON object)
export const TRAINSHAKE_PARAMS = [
  { key: 'amount', min: 0, max: 2, step: 0.05, def: 1, label: 'overall amount (1 = an older steel coach at line speed: gentle but definitely felt)' },
  { key: 'trackClass', min: 1, max: 6, step: 0.1, def: 4.5, label: 'track quality: FRA class (1 = poor, 6 = excellent; 4.5 = a well-kept 1940s main line, jointed rail)' },
  { key: 'joints', min: 0, max: 3, step: 0.05, def: 1, label: 'rail joints: dip depth and knock strength (1 = battered 39 ft jointed rail, 2.5 mm dips)' },
  { key: 'jointStagger', min: 0, max: 1, step: 0.05, def: 1, label: 'joint layout: 1 = staggered (US practice), 0 = opposite / square joints' },
  { key: 'damping', min: 0.3, max: 3, step: 0.05, def: 1, label: 'suspension damping (x: 1 = worn dampers, bounce 12 % of critical)' },
  { key: 'hunting', min: 0, max: 3, step: 0.05, def: 1, label: 'bogie hunting (worn wheels, lateral at speed / 19 m)' },
  { key: 'vibration', min: 0, max: 3, step: 0.05, def: 1, label: 'car-body structural vibration (9 Hz bending, rung by the joints)' },
  { key: 'curves', min: 0, max: 3, step: 0.05, def: 1, label: 'gentle curves with superelevation (lean, slow sway)' },
  { key: 'passenger', min: 0, max: 3, step: 0.05, def: 1, label: 'passenger response: trunk sway, head lag and nod (post-processing layer on the players)' },
  { key: 'headLevel', min: 0, max: 1, step: 0.05, def: 0.7, label: 'heads keep the gaze level (share of the roll compensated)' },
  { key: 'camShake', min: 0, max: 3, step: 0.05, def: 0.3, label: 'desktop camera: shake of a camera operator riding in the coach (0 = rigid tripod)' },
  { key: 'camFrame', min: 0, max: 1, step: 0.05, def: 0, label: 'desktop camera: 0 = rides in the coach, 1 = stands still beside the track (the coach rocks in view)' },
  { key: 'vrComfort', min: 0, max: 1, step: 0.05, def: 1, label: 'VR comfort: 1 = the coach rides with your head (only players, land and a trace of the knocks move), 0 = full car-body motion' },
  { key: 'seed', min: 1, max: 99, step: 1, def: 7, label: 'random track (seed)' },
];
export const TRAINSHAKE_KEYS = TRAINSHAKE_PARAMS.map((p) => p.key);
export const SEGMENT_S = 1700 * 1001 / 30000;           // the captured segment (the Unreal sequences loop over it)
export function trainshakeDefaults() {
  const o = { enabled: true };
  for (const p of TRAINSHAKE_PARAMS) o[p.key] = p.def;
  o.loopSeconds = SEGMENT_S;   // the track repeats every loopSeconds x loopSpeed metres
  o.loopSpeed = 22;
  o.bakeSpeed = 22;            // speed for sampleTime() in a bake (Unreal: dt_config.json train_speed_mps)
  return o;
}

// ---------------------------------------------------------------- small helpers
function rng(seed) {                                    // mulberry32
  let a = (seed * 2654435761) >>> 0;
  return () => { a = (a + 0x6d2b79f5) >>> 0; let t = a; t = Math.imul(t ^ (t >>> 15), t | 1); t ^= t + Math.imul(t ^ (t >>> 7), t | 61); return ((t ^ (t >>> 14)) >>> 0) / 4294967296; };
}
function hash3(a, b, c) {                              // deterministic 0..1
  let h = Math.imul(a | 0, 374761393) + Math.imul(b | 0, 668265263) + Math.imul(c | 0, 2147483647);
  h = Math.imul(h ^ (h >>> 13), 1274126177); h ^= h >>> 16;
  return (h >>> 0) / 4294967296;
}
// rotation vector -> quaternion [x, y, z, w]
export function quatFromRotVec(rx, ry, rz, out = [0, 0, 0, 1]) {
  const a = Math.hypot(rx, ry, rz);
  if (a < 1e-12) { out[0] = rx / 2; out[1] = ry / 2; out[2] = rz / 2; out[3] = 1; }
  else { const s = Math.sin(a / 2) / a; out[0] = rx * s; out[1] = ry * s; out[2] = rz * s; out[3] = Math.cos(a / 2); }
  const n = Math.hypot(out[0], out[1], out[2], out[3]); for (let i = 0; i < 4; i++) out[i] /= n;
  return out;
}
// rotate v by quaternion q (into out)
function qrot(q, x, y, z, out) {
  const [qx, qy, qz, qw] = q;
  const tx = 2 * (qy * z - qz * y), ty = 2 * (qz * x - qx * z), tz = 2 * (qx * y - qy * x);
  out[0] = x + qw * tx + (qy * tz - qz * ty); out[1] = y + qw * ty + (qz * tx - qx * tz); out[2] = z + qw * tz + (qx * ty - qy * tx);
  return out;
}

// ---------------------------------------------------------------- the model
export function createTrainShake(userParams = {}) {
  const params = trainshakeDefaults();
  importInto(params, userParams);
  let version = 0;

  // components: spatial frequency W (rad/m) on the loop grid, kind, and complex input amplitudes (re, im) at the bogies
  const MAXC = 160;
  const W = new Float64Array(MAXC), KIND = new Uint8Array(MAXC);
  const IN = new Float64Array(MAXC * 16);   // per component: VF, VR, AF, AR, CF, CR, X, K (complex)
  let NC = 0, L = 1, P = GEOM.rail, NJ = 1, built = -1;
  const K_TRACK = 0, K_JOINT = 1, K_HUNT = 2, K_SURGE = 3, K_CURVE = 4;

  function build() {
    L = params.loopSeconds * params.loopSpeed;
    NJ = Math.max(1, Math.round(L / GEOM.rail)); P = L / NJ;       // a whole number of rails per loop
    const rnd = rng(params.seed | 0);
    const ph = () => rnd() * TAU;
    NC = 0;
    const add = (w, kind) => { if (NC >= MAXC) return -1; W[NC] = w; KIND[NC] = kind; IN.fill(0, NC * 16, NC * 16 + 16); return NC++; };
    const set = (c, slot, amp, phase) => { IN[c * 16 + slot * 2] += amp * Math.cos(phase); IN[c * 16 + slot * 2 + 1] += amp * Math.sin(phase); };
    const cls = clamp(params.trackClass, 1, 6) - 1, i0 = Math.min(4, Math.floor(cls)), f = cls - i0;
    const lerpLog = (a) => Math.exp(Math.log(a[i0]) * (1 - f) + Math.log(a[i0 + 1]) * f);
    const Av = lerpLog(FRA.Av), Aa = lerpLog(FRA.Aa), Wc2 = FRA.Wc * FRA.Wc, Ws2 = FRA.Ws * FRA.Ws, k = FRA.k;
    const a = GEOM.bogie, b = GEOM.axle;
    // 1. random track: wavelengths 50 m .. 1.2 m, log-spaced on the loop grid (W = 2 pi n / L)
    const nLo = Math.max(1, Math.round(L / 50)), nHi = Math.round(L / 1.2), NT = 64;
    const ns = [];
    for (let i = 0; i < NT; i++) { const n = Math.round(nLo * Math.pow(nHi / nLo, i / (NT - 1))); if (!ns.length || n > ns[ns.length - 1]) ns.push(n); }
    for (let i = 0; i < ns.length; i++) {
      const n = ns[i], w = TAU * n / L;
      const nPrev = i ? ns[i - 1] : n - (ns[1] - n), nNext = i < ns.length - 1 ? ns[i + 1] : n + (n - ns[i - 1]);
      const dW = TAU * Math.max(1, (nNext - nPrev) / 2) / L;
      const w2 = w * w;
      const Sv = k * Av * Wc2 / (w2 * (w2 + Wc2)) * 1e-4, Sa = k * Aa * Wc2 / (w2 * (w2 + Wc2)) * 1e-4;   // cm^2 -> m^2
      const Sc = 4 * k * Av * Wc2 / ((w2 + Wc2) * (w2 + Ws2)) * 1e-4;
      const av = Math.sqrt(2 * Sv * dW), aa = Math.sqrt(2 * Sa * dW), ac = Math.sqrt(2 * Sc * dW);
      const c = add(w, K_TRACK);
      const axleF = Math.cos(w * b);                                   // each bogie averages its two axles
      const pv = ph(), pa = ph(), pc = ph();
      set(c, 0, av * axleF, pv + w * a); set(c, 1, av * axleF, pv - w * a);    // vertical at front / rear bogie
      set(c, 2, aa * axleF, pa + w * a); set(c, 3, aa * axleF, pa - w * a);    // alignment
      set(c, 4, ac * axleF, pc + w * a); set(c, 5, ac * axleF, pc - w * a);    // cross-level (right rail minus left)
    }
    // 2. jointed rail, its low-frequency part (the knocks are in the time domain below): the periodic cusp dips as a
    //    Fourier series over the rail length; left rail joints at n P, right rail at n P + stagger P / 2
    const d = GEOM.dipDepth * params.joints, wd = GEOM.dipWidth, off = params.jointStagger * P / 2;
    for (let j = 1; j <= 14; j++) {
      const w = TAU * j / P, cj = -2 * d * wd / (P * (1 + w * w * wd * wd));     // coefficient of e^{iWx} (x2 for cos)
      const c = add(w, K_JOINT); if (c < 0) break;
      const axleF = Math.cos(w * b);
      // left rail 2cj cos(Wx), right rail 2cj cos(W(x - off)): average and difference (right - left)
      for (const [slotF, slotR, sgnL, sgnR] of [[0, 1, 0.5, 0.5], [4, 5, -1, 1]]) {
        const re = 2 * cj * (sgnL + sgnR * Math.cos(-w * off)), im = 2 * cj * sgnR * Math.sin(-w * off);
        const amp = Math.hypot(re, im) * axleF, p0 = Math.atan2(im, re);
        set(c, slotF, amp, p0 + w * a); set(c, slotR, amp, p0 - w * a);
      }
    }
    // 3. hunting: a narrow band around W = 2 pi / 19 m, the two bogies independent (amplitude scaled by speed later)
    const nH = L / GEOM.hunting, wts = [0.35, 0.7, 1, 0.8, 0.5, 0.3, 0.2];
    let wsum = 0; for (const x of wts) wsum += x * x;
    for (let i = 0; i < wts.length; i++) {
      const n = Math.round(nH * (1 + (i - 2.5) * 0.022));
      const c = add(TAU * n / L, K_HUNT); if (c < 0) break;
      const amp = GEOM.huntAmp * wts[i] / Math.sqrt(wsum);
      set(c, 2, amp, ph()); set(c, 3, amp, ph());
    }
    // 4. coupler surge: narrow band near 0.8 Hz at 22 m/s
    const sw = [0.4, 0.8, 1, 0.8, 0.4]; let ssum = 0; for (const x of sw) ssum += x * x;
    for (let i = 0; i < sw.length; i++) {
      const fHz = 0.8 * (1 + (i - 2) * 0.12), n = Math.max(1, Math.round(L * fHz / 22));
      const c = add(TAU * n / L, K_SURGE); if (c < 0) break;
      set(c, 6, GEOM.surge * Math.SQRT2 * sw[i] / Math.sqrt(ssum), ph());
    }
    // 5. gentle curves: curvature as three long waves (L, L/2, L/3), scaled so the peak is GEOM.curvature
    const cc = [], cp = [];
    for (let m = 1; m <= 3; m++) { cc.push(1 / m); cp.push(ph()); }
    let peak = 0;
    for (let i = 0; i < 400; i++) { let x = 0; for (let m = 0; m < 3; m++) x += cc[m] * Math.cos(TAU * (m + 1) * i / 400 + cp[m]); peak = Math.max(peak, Math.abs(x)); }
    for (let m = 0; m < 3; m++) { const c = add(TAU * (m + 1) / L, K_CURVE); if (c < 0) break; set(c, 7, GEOM.curvature * cc[m] / peak, cp[m]); }
    built = version;
    vCoef = -1;
  }

  // ---------------------------------------------------------------- coefficients for a speed (recomputed when it changes)
  const seats = [];
  const NB = 7;                                      // body channels: x, y, z, rx, ry, rz, centripetal acceleration
  let NCH = NB;
  const MAXCH = NB + 12 * 5;
  const ZR = new Float64Array(MAXCH * MAXC), ZI = new Float64Array(MAXCH * MAXC), W2 = new Float64Array(MAXC), HFC = new Uint8Array(MAXC);
  let vCoef = -1, pvCoef = -1;
  // complex helpers on scratch
  const cx = { r: 0, i: 0 };
  function h2(w, f, z, out) {                        // 1 / (wn^2 - w^2 + 2 i z wn w)
    const wn = TAU * f, re = wn * wn - w * w, im = 2 * z * wn * w, d = re * re + im * im;
    out.r = re / d; out.i = -im / d; return out;
  }
  function trans(w, f, z, out) {                     // displacement transmissibility (wn^2 + 2 i z wn w) / (wn^2 - w^2 + 2 i z wn w)
    const wn = TAU * f, nr = wn * wn, ni = 2 * z * wn * w, dr = wn * wn - w * w, di = ni, d = dr * dr + di * di;
    out.r = (nr * dr + ni * di) / d; out.i = (ni * dr - nr * di) / d; return out;
  }
  function lp2(w, f, z, out) {                       // 1 / (1 - r^2 + 2 i z r)
    const r = w / (TAU * f), re = 1 - r * r, im = 2 * z * r, d = re * re + im * im;
    out.r = re / d; out.i = -im / d; return out;
  }
  function lp(w, tau, delay, out) {                  // e^{-i w delay} / (1 + i w tau)
    const d = 1 + w * w * tau * tau, r = 1 / d, i = -w * tau / d, c = Math.cos(w * delay), s = -Math.sin(w * delay);
    out.r = r * c - i * s; out.i = r * s + i * c; return out;
  }
  const T1 = { r: 0, i: 0 }, T2 = { r: 0, i: 0 }, T3 = { r: 0, i: 0 }, PV2 = { r: 1, i: 0 }, PL2 = { r: 1, i: 0 }, Q2 = { r: 0, i: 0 };
  const cmul = (a, r, i, out) => { out.r = a.r * r - a.i * i; out.i = a.r * i + a.i * r; return out; };
  const D = new Float64Array(14);                     // body displacement (complex) for one component: 7 x (re, im)
  function coeffs(v) {
    vCoef = v; pvCoef = version;
    NCH = NB + seats.length * 5;
    const damp = params.damping, a = GEOM.bogie;
    const hunt = params.hunting * sstep((v - 12) / 14);
    const surge = v / 22;
    const vb2 = GEOM.balance * GEOM.balance, curv = params.curves;
    const [px, py, pz] = GEOM.pivot;
    for (let c = 0; c < NC; c++) {
      const o = c * 16, w = v * W[c], kind = KIND[c];
      W2[c] = w * w;
      HFC[c] = 0;
      const g = kind === K_HUNT ? hunt : kind === K_SURGE ? surge : 1;
      // the primary stage filters what the rails give the bogie frames (not hunting / surge / curves: no rail input)
      const rail = kind === K_TRACK || kind === K_JOINT;
      if (rail) { lp2(w, MODES.primaryV[0], MODES.primaryV[1], PV2); lp2(w, MODES.primaryL[0], MODES.primaryL[1], PL2); }
      else { PV2.r = 1; PV2.i = 0; PL2.r = 1; PL2.i = 0; }
      // inputs: average and difference of the bogies
      const bR = (IN[o] + IN[o + 2]) / 2 * g, bI = (IN[o + 1] + IN[o + 3]) / 2 * g;                 // bounce
      const pR = (IN[o] - IN[o + 2]) / (2 * a) * g, pI = (IN[o + 1] - IN[o + 3]) / (2 * a) * g;     // pitch (rz: front up > 0)
      const lR = (IN[o + 4] + IN[o + 6]) / 2 * g, lI = (IN[o + 5] + IN[o + 7]) / 2 * g;             // lateral
      const yR = -(IN[o + 4] - IN[o + 6]) / (2 * a) * g, yI = -(IN[o + 5] - IN[o + 7]) / (2 * a) * g; // yaw (ry)
      const rR = -(IN[o + 8] + IN[o + 10]) / 2 / GEOM.gauge * g, rI = -(IN[o + 9] + IN[o + 11]) / 2 / GEOM.gauge * g; // roll (rx: right side up < 0)
      D.fill(0);
      cmul(PV2, bR, bI, Q2); const bR2 = Q2.r, bI2 = Q2.i; cmul(PV2, pR, pI, Q2); const pR2 = Q2.r, pI2 = Q2.i;
      cmul(PL2, lR, lI, Q2); const lR2 = Q2.r, lI2 = Q2.i; cmul(PL2, yR, yI, Q2); const yR2 = Q2.r, yI2 = Q2.i; cmul(PL2, rR, rI, Q2); const rR2 = Q2.r, rI2 = Q2.i;
      trans(w, MODES.bounce[0], MODES.bounce[1] * damp, T1); D[2] = T1.r * bR2 - T1.i * bI2; D[3] = T1.r * bI2 + T1.i * bR2;
      trans(w, MODES.pitch[0], MODES.pitch[1] * damp, T1); D[10] = T1.r * pR2 - T1.i * pI2; D[11] = T1.r * pI2 + T1.i * pR2;
      trans(w, MODES.lateral[0], MODES.lateral[1] * damp, T1); D[4] = T1.r * lR2 - T1.i * lI2; D[5] = T1.r * lI2 + T1.i * lR2;
      trans(w, MODES.yaw[0], MODES.yaw[1] * damp, T1); D[8] = T1.r * yR2 - T1.i * yI2; D[9] = T1.r * yI2 + T1.i * yR2;
      trans(w, MODES.roll[0], MODES.roll[1] * damp, T1); D[6] = T1.r * rR2 - T1.i * rI2; D[7] = T1.r * rI2 + T1.i * rR2;
      // lower sway: the lateral suspension travel (body minus input) is partly a roll about a centre below the body
      D[6] += GEOM.swayShare * (D[4] - lR2) / GEOM.swayCentre; D[7] += GEOM.swayShare * (D[5] - lI2) / GEOM.swayCentre;
      D[0] = IN[o + 12] * g; D[1] = IN[o + 13] * g;                                                  // surge
      if (kind === K_CURVE) {                       // quasi-static: cant, unbalanced lateral acceleration, body lean
        const kR = IN[o + 14] * curv, kI = IN[o + 15] * curv, au = v * v - vb2;
        const wl = TAU * MODES.lateral[0];
        D[4] += kR * au / (wl * wl); D[5] += kI * au / (wl * wl);
        D[6] += kR * (vb2 - GEOM.rollCoef * au) / G; D[7] += kI * (vb2 - GEOM.rollCoef * au) / G;
        D[12] = kR * v * v; D[13] = kI * v * v;                                                      // centripetal (m/s^2)
      }
      for (let ch = 0; ch < NB; ch++) { ZR[ch * MAXC + c] = fin(D[ch * 2]); ZI[ch * MAXC + c] = fin(D[ch * 2 + 1]); }
      // passengers: felt acceleration at each seat, then the body's transfer functions
      const w2 = w * w;
      for (let si = 0; si < seats.length; si++) {
        const S = seats[si], rx = S.r[0] - px, ry = S.r[1] - py, rz = S.r[2] - pz;
        // accelerations (complex) of the body DOFs: -w^2 D
        const A = (k) => -w2 * D[k];
        const ax_r = A(0) + A(8) * rz - A(10) * ry, ax_i = A(1) + A(9) * rz - A(11) * ry;
        const ay_r = A(2) + A(10) * rx - A(6) * rz, ay_i = A(3) + A(11) * rx - A(7) * rz;
        const az_r = A(4) + A(6) * ry - A(8) * rx, az_i = A(5) + A(7) * ry - A(9) * rx;
        // (a camera operator: only the dynamic shake reaches the camera, not the slow lean on curves, and no levelling)
        const op = S.kind === 'operator' ? 0 : 1;
        const fx_r = ax_r + op * G * D[10], fx_i = ax_i + op * G * D[11];
        const fy_r = ay_r, fy_i = ay_i;
        const fz_r = az_r + op * (D[12] - G * D[6]), fz_i = az_i + op * (D[13] - G * D[7]);
        const pg = params.passenger;
        const hg = S.kind === 'chin' ? PASSENGER.chinHead : 1;
        const [ftl, ztl, htl] = PASSENGER.trunkLat, [ftf, ztf, htf, beta] = PASSENGER.trunkFwd;
        const [ctl0, ctau, cdel] = PASSENGER.trunkCtl, [htau, hdel] = PASSENGER.headCtl, ctl = ctl0 * op;
        lp(w, ctau, cdel, T3);
        // lean = -fz / h H2 - c LP rollAbs
        h2(w, ftl, ztl, T1);
        let r = -(fz_r * T1.r - fz_i * T1.i) / htl - ctl * (T3.r * D[6] - T3.i * D[7]);
        let i = -(fz_r * T1.i + fz_i * T1.r) / htl - ctl * (T3.r * D[7] + T3.i * D[6]);
        const leanR = r * pg, leanI = i * pg;
        // pitch = (fx - beta fy) / h H2 - c LP rz
        h2(w, ftf, ztf, T1);
        const qr = fx_r - beta * fy_r, qi = fx_i - beta * fy_i;
        r = (qr * T1.r - qi * T1.i) / htf - ctl * (T3.r * D[10] - T3.i * D[11]);
        i = (qr * T1.i + qi * T1.r) / htf - ctl * (T3.r * D[11] + T3.i * D[10]);
        const pitR = r * pg, pitI = i * pg;
        // compression = -fy H2
        h2(w, PASSENGER.vertical[0], PASSENGER.vertical[1], T1);
        const cmR = -(fy_r * T1.r - fy_i * T1.i) * pg, cmI = -(fy_r * T1.i + fy_i * T1.r) * pg;
        // head roll = -fz / l H2 - c LPh (rollAbs + lean)
        lp(w, htau, hdel, T2);
        const [fhr, zhr, lhr] = PASSENGER.headRoll, [fhn, zhn, lhn, bh] = PASSENGER.headNod;
        const ch = params.headLevel * op;
        h2(w, fhr, zhr, T1);
        const sR = D[6] + leanR, sI = D[7] + leanI;
        r = -(fz_r * T1.r - fz_i * T1.i) / lhr * pg - ch * (T2.r * sR - T2.i * sI);
        i = -(fz_r * T1.i + fz_i * T1.r) / lhr * pg - ch * (T2.r * sI + T2.i * sR);
        const hrR = r * hg, hrI = i * hg;
        // head nod = (fx - bh fy) / l H2 - c LPh (rz + pitch)
        h2(w, fhn, zhn, T1);
        const nr = fx_r - bh * fy_r, ni = fx_i - bh * fy_i, tR = D[10] + pitR, tI = D[11] + pitI;
        r = (nr * T1.r - ni * T1.i) / lhn * pg - ch * (T2.r * tR - T2.i * tI);
        i = (nr * T1.i + ni * T1.r) / lhn * pg - ch * (T2.r * tI + T2.i * tR);
        const hnR = r * hg, hnI = i * hg;
        const base = NB + si * 5, vals = [leanR, leanI, pitR, pitI, cmR, cmI, hrR, hrI, hnR, hnI];
        for (let k = 0; k < 5; k++) { ZR[(base + k) * MAXC + c] = fin(vals[k * 2]); ZI[(base + k) * MAXC + c] = fin(vals[k * 2 + 1]); }
      }
    }
  }

  // ---------------------------------------------------------------- per sample
  const state = {
    s: 0, v: 0, body: new Float64Array(6), hf: new Float64Array(6), acc: new Float64Array(6), aLat: 0,
    seats: [], knocks: 0, lastKnock: -1,
  };
  const disp = new Float64Array(MAXCH), acc = new Float64Array(NB);
  const AXLES = [GEOM.bogie + GEOM.axle, GEOM.bogie - GEOM.axle, -GEOM.bogie + GEOM.axle, -GEOM.bogie - GEOM.axle];
  const shapeBend = (x) => Math.cos(Math.PI * x / 7.8);   // first bending mode of the 14 m shell: nodes at +-3.9 m
  const X_REF = 1.0;                                        // the quartet's bay: the rigid coach carries the bending there
  function severity(n, r) {
    const j = ((n % NJ) + NJ) % NJ, h = hash3(j, r, params.seed | 0);
    return (0.55 + 0.9 * h) * (hash3(j, r + 7, params.seed | 0) > 0.88 ? 1.6 : 1);
  }
  function sample(s, v) {
    if (built !== version) build();
    if (!Number.isFinite(s)) s = 0;
    v = Number.isFinite(v) ? Math.max(0, v) : 0;
    if (pvCoef !== version || Math.abs(v - vCoef) > 0.05) coeffs(v);
    state.s = s; state.v = v;
    const amt = params.enabled === false ? 0 : params.amount * sstep(v / 4);
    const sw = ((s % L) + L) % L;
    disp.fill(0); acc.fill(0);
    if (amt > 0) {
      for (let c = 0; c < NC; c++) {
        const ph = W[c] * sw, cs = Math.cos(ph), sn = Math.sin(ph), w2 = W2[c];
        for (let ch = 0; ch < NCH; ch++) {
          const k = ch * MAXC + c, d = ZR[k] * cs - ZI[k] * sn;
          disp[ch] += d;
          if (ch < 6) acc[ch] -= w2 * d;
        }
        acc[6] += ZR[6 * MAXC + c] * cs - ZI[6 * MAXC + c] * sn;
      }
    }
    // joint knocks: the recent wheel crossings ring the shell's bending and rocking modes and jolt the passengers
    let qb = 0, qbA = 0, qr = 0, qrA = 0, uK = 0, nK = 0, nKn = 0;
    if (amt > 0 && v > 0.5 && params.joints > 0) {
      const wb = TAU * MODES.bend[0], zb = MODES.bend[1], wbd = wb * Math.sqrt(1 - zb * zb);
      const wr = TAU * MODES.rock[0], zr = MODES.rock[1], wrd = wr * Math.sqrt(1 - zr * zr);
      const Tw = Math.min(1.2, 6 / (zb * wb)), ds = v * Tw;
      const aPeak = 0.35 * params.joints * params.vibration * (v / 22);           // m/s^2 at the floor per axle hit
      const A0 = aPeak / (wb * wb), Ar = 0.3 * A0 / (GEOM.gauge / 2);
      const [fv, zv] = PASSENGER.vertical, wv = TAU * fv, wvd = wv * Math.sqrt(1 - zv * zv);
      const [fn, zn, ln, bn] = PASSENGER.headNod, wn = TAU * fn, wnd = wn * Math.sqrt(1 - zn * zn);
      const tdip = 2 * GEOM.dipWidth / v;
      const off = params.jointStagger * P / 2;
      for (let rail = 0; rail < 2; rail++) {
        const o = rail ? off : 0, sg = rail ? -1 : 1;
        for (let ax = 0; ax < 4; ax++) {
          const xa = AXLES[ax];
          const n1 = Math.floor((sw - o + xa) / P), n0 = Math.ceil((sw - ds - o + xa) / P);
          for (let n = n0; n <= n1; n++) {
            const sc = n * P + o - xa, tau = (sw - sc) / v;
            if (tau < 0) continue;
            const A = A0 * severity(n, rail);
            const eb = Math.exp(-zb * wb * tau), sb = Math.sin(wbd * tau);
            qb += A * eb * sb; qbA -= wb * wb * A * eb * sb;
            const er = Math.exp(-zr * wr * tau), sr = Math.sin(wrd * tau);
            qr += sg * Ar * (A / A0) * er * sr; qrA -= sg * wr * wr * Ar * (A / A0) * er * sr;
            // passengers: the dip is a down-up velocity doublet of the floor (dv = A wb); base-impulse responses
            const dv = A * wb;
            for (let pass = 0; pass < 2; pass++) {
              const tt = pass ? tau - tdip : tau, sgn = pass ? -1 : 1;
              if (tt < 0) continue;
              uK -= sgn * dv * Math.exp(-zv * wv * tt) * Math.sin(wvd * tt) / wvd;
              nK += sgn * (bn * dv / ln) * Math.exp(-zn * wn * tt) * Math.sin(wnd * tt) / wnd;
            }
            nKn++;
            if (tau < 1 / 60) state.lastKnock = sc;
          }
        }
      }
    }
    state.knocks = nKn;
    // outputs
    const sb = shapeBend(X_REF);
    for (let k = 0; k < 6; k++) { state.body[k] = fin(disp[k] * amt); state.acc[k] = fin(acc[k] * amt); state.hf[k] = 0; }
    state.hf[1] = fin(qb * sb * amt); state.hf[3] = fin(qr * amt);
    state.body[1] += state.hf[1]; state.body[3] += state.hf[3];
    state.acc[1] += fin(qbA * sb * amt); state.acc[3] += fin(qrA * amt);
    state.aLat = fin(acc[6] * amt);
    const pk = params.passenger;
    for (let si = 0; si < seats.length; si++) {
      const S = seats[si], o = state.seats[si], base = NB + si * 5, hg = S.kind === 'chin' ? PASSENGER.chinHead : 1;
      for (let k = 0; k < 5; k++) o[k] = fin(disp[base + k] * amt);
      o[2] += fin(uK * shapeBend(S.r[0]) * pk * amt);
      o[4] += fin(nK * shapeBend(S.r[0]) * pk * hg * amt);
      feltAt(S.r[0], S.r[1], S.r[2], F3);
      o[5] = F3[0]; o[6] = F3[1]; o[7] = F3[2];
      o[8] = state.body[3];
      o[9] = fin(qb * shapeBend(S.r[0]) * amt);
    }
    return state;
  }
  const F3 = [0, 0, 0];
  // felt (specific-force) acceleration at a coach point, dynamic part, for the last sample: rigid body + bending
  function feltAt(x, y, z, out = [0, 0, 0]) {
    const [px, py, pz] = GEOM.pivot, rx = x - px, ry = y - py, rz = z - pz, A = state.acc, B = state.body;
    out[0] = fin(A[0] + A[4] * rz - A[5] * ry + G * B[5]);
    out[1] = fin(A[1] + A[5] * rx - A[3] * rz);
    out[2] = fin(A[2] + A[3] * ry - A[4] * rx + state.aLat - G * B[3]);
    return out;
  }
  function addSeat(name, r, kind = 'passenger') {
    const i = seats.findIndex((x) => x.name === name);
    const S = { name, r: [r[0], r[1], r[2]], kind };
    if (i >= 0) { seats[i] = S; pvCoef = -1; return i; }
    if (seats.length >= 12) return -1;
    seats.push(S); state.seats.push(new Float64Array(SEAT_N)); pvCoef = -1;
    return seats.length - 1;
  }
  function events(s0, s1, v, cb) {
    if (built !== version) build();
    if (!(s1 > s0) || params.joints <= 0) return 0;
    let count = 0;
    const off = params.jointStagger * P / 2;
    for (let rail = 0; rail < 2; rail++) for (let ax = 0; ax < 4; ax++) {
      const o = rail ? off : 0, xa = AXLES[ax];
      for (let n = Math.ceil((s0 - o + xa) / P + 1e-12); n * P + o - xa <= s1; n++) {
        const sc = n * P + o - xa;
        if (sc <= s0) continue;
        cb(sc, ax, rail, severity(n, rail) * params.joints * (v / 22)); count++;
      }
    }
    return count;
  }
  const PV = [0, 0, 0], QV = [0, 0, 0, 1];
  function bodyTransform(q, pos = [0, 0, 0], quat = [0, 0, 0, 1], pivot = GEOM.pivot) {
    quatFromRotVec(q[3], q[4], q[5], quat);
    const [px, py, pz] = pivot;
    qrot(quat, -px, -py, -pz, PV);
    pos[0] = px + q[0] + PV[0]; pos[1] = py + q[1] + PV[1]; pos[2] = pz + q[2] + PV[2];
    return { pos, quat };
  }

  function importInto(dst, o) {
    if (!o) return;
    for (const [k, v] of Object.entries(o)) {
      if (k === 'enabled') dst.enabled = v !== false && v !== 0 && v !== '0' && v !== 'off';
      else if (k in dst && Number.isFinite(+v)) dst[k] = +v;
    }
  }
  return {
    params, state, seats, sample, feltAt, addSeat, events, bodyTransform,
    sampleTime(t, v = params.bakeSpeed) { return sample(v * t, v); },
    get L() { if (built !== version) build(); return L; },
    get P() { if (built !== version) build(); return P; },
    get components() { if (built !== version) build(); return NC; },
    set(key, value) { if (key in params) { params[key] = key === 'enabled' ? !!value : +value; version++; } },
    get(key) { return params[key]; },
    exportParams() { return JSON.parse(JSON.stringify(params)); },
    importParams(o) { importInto(params, o); version++; },
    reset() { const en = params.enabled; Object.assign(params, trainshakeDefaults()); params.enabled = en; version++; },
    touch() { version++; },
  };
}

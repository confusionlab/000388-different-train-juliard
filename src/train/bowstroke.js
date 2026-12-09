// Bow-stroke model for the live corrector: the bow's travel, the bow level and the left hand's vibrato synthesised from
// captured EVENTS, not from the captured per-frame curve, shaped after real string-player motion capture
// (T:\dt-work\mocap_ref\reference.json: EEP quartet bowing, violin section leaders, mdw cellists; see docs/TRAIN.md).
//
// The capture is good at WHEN the bow turns, WHERE on the hair each stroke starts and ends, WHICH string and WHEN the
// bow is on the string; it is noisy frame to frame. The corrector takes only the events (public/train/quartet3d/
// strokes.json, written by tools/train3d/perf_strokes.py) and builds smooth tracks from them once at load (again when
// one of the model's parameters changes). Every track is computed with the whole performance known: zero-phase, nothing
// lags the footage. Sampling costs a few multiplies.
//
//   u     stroke position (hair fraction, frog 0 .. tip 1) through every turning point at its time and place. Inside a
//         stroke the measured speed template (short strokes: a sine-like swell; sustained: a fast rise, a plateau, a
//         swell before the end; blended by duration, sharpened by `strokeSharp` to the real peak / mean of ~1.75). At
//         a turn the speed passes through zero at a constant acceleration `bowAccel` (real: ~10 m/s2 violin and viola,
//         ~5 cello): the bow holds its speed until shortly before the change, then reverses in a short steep ramp.
//   sC    string level of the contact (0 = lowest string): crossings with the measured 10-90 % times (`crossTime`:
//         violin 204, viola 233, cello 271 ms), each varied by tempo and its own context (+-`crossVar`); a crossing on
//         a bow change is centred `crossBefore` before it (violin / viola 20-45 ms, cello ~70 ms)
//   s     the bow's inclination level: sC, plus a small lead-in towards the next string (`crossRide`), an overshoot that
//         settles (`crossOvershoot`), a slow wander of the bow plane (`levelLife` deg, mostly below 1 Hz) and an
//         arm-weight sag over long strokes (`armSag`). Never exactly constant, never jittery; the contact stays on its
//         string (the inclination turns about it).
//   sArm  the level the elbow follows: s smoothed (`armLevel`), sampled `crossLead` ahead
//   on    on the string: eased landings (`restIn`, done when the first note starts) and lifts (`restOut`)
//   sp    sounding-point offset (`spDrift`: slow, loud strokes nearer the bridge) and a slow wander
//   tilt  stick tilt offset, deg: wander (`tiltVar`), more tilt at the frog (`tiltBow`), flatter when loud (`tiltDyn`)
//   hl    follow-through: where the stroke will be `handLead` later minus where it is (the hand leads the stick)
//   uE    the stroke `elbowLead` ahead (the elbow leads the hand)
//   fdn   per finger 1..4: down weight (eased placements just before the note); stop = stopping finger
//   vib   vibrato, metres of hand travel along the string: per note (by length, `vibShare`), rate `vibRate` +-6 % per
//         note and +-10 % within it, width `vibWidth` peak-to-peak +-15 % per note and +-22 % within it, half width
//         after 30-95 ms, full by a quarter of the note, faded over its last fifth
//
// Pure: no three.js, no DOM. buildStrokeTrack(events, params, info) -> track; sampleStroke(track, frame, P, out) -> out.
const TAU = Math.PI * 2;
const clamp = (x, a, b) => (x < a ? a : x > b ? b : x);
const quintic = (x) => { x = clamp(x, 0, 1); return x * x * x * (x * (x * 6 - 15) + 10); };
const sstep = (x) => { x = clamp(x, 0, 1); return x * x * (3 - 2 * x); };
// standard normal CDF (Abramowitz-Stegun 7.1.26 via erf), smooth to the eye at any scale
function ncdf(z) {
  const x = Math.abs(z) / Math.SQRT2, t = 1 / (1 + 0.3275911 * x);
  const e = 1 - ((((1.061405429 * t - 1.453152027) * t + 1.421413741) * t - 0.284496736) * t + 0.254829592) * t * Math.exp(-x * x);
  return z >= 0 ? 0.5 * (1 + e) : 0.5 * (1 - e);
}
const hash = (a, b = 0) => { let h = Math.imul((a | 0) ^ 0x9e3779b9, 0x85ebca6b) ^ Math.imul((b | 0) + 0x632be5ab, 0xc2b2ae35); h ^= h >>> 15; h = Math.imul(h, 0x27d4eb2d); h ^= h >>> 13; return ((h >>> 0) % 100000) / 100000; };

// measured speed templates (mean speed = 1 over the stroke, 51 points), reference.json engine_targets.<inst>.stroke
const TEMPLATES = {"violin":{"short":[0.027,0.147,0.289,0.427,0.556,0.674,0.781,0.877,0.965,1.044,1.115,1.177,1.231,1.278,1.317,1.35,1.377,1.398,1.414,1.424,1.429,1.43,1.426,1.418,1.406,1.391,1.373,1.352,1.329,1.304,1.278,1.25,1.22,1.188,1.154,1.12,1.085,1.049,1.012,0.975,0.935,0.892,0.842,0.784,0.715,0.632,0.534,0.42,0.29,0.149,0.028],"sustained":[0.032,0.545,0.796,0.918,0.997,1.046,1.08,1.133,1.207,1.26,1.278,1.263,1.247,1.237,1.201,1.184,1.168,1.158,1.157,1.157,1.163,1.149,1.142,1.152,1.127,1.097,1.073,1.063,1.05,1.041,1.028,1.015,0.991,0.972,0.962,0.964,0.966,0.954,0.945,0.975,1.005,1.01,1.023,1.054,1.101,1.162,1.24,1.262,1.191,0.862,0.037]},"viola":{"short":[0.023,0.12,0.238,0.355,0.466,0.569,0.663,0.749,0.826,0.898,0.968,1.036,1.103,1.168,1.229,1.286,1.338,1.384,1.424,1.458,1.485,1.506,1.52,1.527,1.526,1.519,1.505,1.486,1.462,1.435,1.407,1.375,1.34,1.302,1.259,1.214,1.165,1.115,1.061,1.004,0.945,0.882,0.815,0.744,0.665,0.578,0.482,0.375,0.257,0.131,0.026],"sustained":[0.034,0.613,0.853,0.942,0.984,1.016,1.044,1.08,1.12,1.151,1.157,1.147,1.134,1.122,1.119,1.119,1.105,1.085,1.072,1.065,1.074,1.084,1.093,1.105,1.098,1.058,1.017,1.002,1.005,1.021,1.037,1.043,1.047,1.046,1.046,1.046,1.028,1.005,0.989,0.99,1.0,1.033,1.103,1.153,1.166,1.164,1.137,1.131,1.043,0.739,0.033]},"cello":{"short":[0.02,0.102,0.194,0.278,0.361,0.452,0.552,0.658,0.768,0.878,0.985,1.089,1.188,1.282,1.369,1.448,1.516,1.571,1.613,1.64,1.656,1.659,1.653,1.639,1.616,1.587,1.552,1.51,1.463,1.414,1.363,1.311,1.258,1.205,1.149,1.093,1.036,0.98,0.924,0.87,0.814,0.757,0.697,0.633,0.565,0.491,0.411,0.321,0.221,0.112,0.021],"sustained":[0.022,0.418,0.595,0.735,0.847,0.94,1.028,1.088,1.13,1.167,1.184,1.188,1.187,1.183,1.175,1.171,1.172,1.175,1.176,1.171,1.172,1.168,1.155,1.154,1.149,1.14,1.131,1.121,1.119,1.128,1.131,1.13,1.125,1.123,1.119,1.118,1.113,1.102,1.1,1.134,1.172,1.19,1.173,1.135,1.08,1.046,1.082,0.967,0.766,0.451,0.021]}};
// share of notes with vibrato by length (0.3-0.5, 0.5-1, >= 1 s), reference.json engine_targets.<inst>.vibrato
const VIB_SHARE = { violin: [0.47, 0.67, 0.71], viola: [0.25, 0.58, 0.44], cello: [0.17, 0.46, 0.55] };

// def: number, or { chin, cello } (per group); the corrector's KIND_DEFAULTS refine the viola
export const STROKE_PARAMS = [
  { key: 'strokeModel', min: 0, max: 1, step: 0.05, def: 1, label: 'bow-stroke model (0 = the capture per frame, 1 = synthesised from its events)' },
  { key: 'strokeSharp', min: 0.5, max: 2.5, step: 0.05, def: 1.6, label: 'stroke speed profile sharpening (1 = the measured mean template)' },
  { key: 'bowAccel', min: 2, max: 30, step: 0.5, def: { chin: 10, cello: 5 }, label: 'bow change: acceleration through zero, m/s2' },
  { key: 'strokeSmooth', min: 0, max: 0.04, step: 0.002, def: 0.008, label: 'stroke smoothing, s (zero-phase, on the synthesised stroke)' },
  { key: 'wristFlex', min: 0, max: 1, step: 0.05, def: 0.6, label: 'wrist / finger flexibility at bow changes (follow-through)' },
  { key: 'handLead', min: 0, max: 0.12, step: 0.005, def: { chin: 0.03, cello: 0.025 }, label: 'hand leads the stick by, s' },
  { key: 'elbowLead', min: 0, max: 0.15, step: 0.005, def: { chin: 0, cello: 0.055 }, label: 'elbow leads the stick by, s' },
  { key: 'crossTime', min: 0.05, max: 0.5, step: 0.005, def: { chin: 0.204, cello: 0.271 }, label: 'string crossing, 10-90 % time, s' },
  { key: 'crossVar', min: 0, max: 0.5, step: 0.01, def: 0.25, label: 'string crossing: variation by tempo and context (share)' },
  { key: 'crossBefore', min: 0, max: 0.12, step: 0.005, def: { chin: 0.032, cello: 0.07 }, label: 'string crossing on a bow change: centred before it by, s' },
  { key: 'crossRide', min: 0, max: 0.3, step: 0.01, def: 0.12, label: 'bow leans towards the next string before a crossing (share)' },
  { key: 'crossOvershoot', min: 0, max: 0.3, step: 0.01, def: 0.08, label: 'bow overshoots a crossing and settles (share)' },
  { key: 'levelLife', min: 0, max: 6, step: 0.1, def: 2.2, label: 'bow plane wanders within a string, deg' },
  { key: 'armSag', min: 0, max: 0.2, step: 0.01, def: 0.07, label: 'arm weight sags over long strokes (string levels)' },
  { key: 'crossLead', min: 0, max: 0.15, step: 0.005, def: { chin: 0.015, cello: 0.07 }, label: 'elbow height leads the bow angle by, s' },
  { key: 'armLevel', min: 0, max: 0.3, step: 0.01, def: 0.15, label: 'elbow follows the string level smoothed over, s' },
  { key: 'elbowString', min: 0, max: 0.3, step: 0.005, def: { chin: 0.03, cello: 0.2 }, label: 'elbow height per string: control gain, m (added to what the bow geometry gives)' },
  { key: 'scapula', min: 0, max: 0.05, step: 0.001, def: 0.01, label: 'shoulder blade protracts towards the tip of the bow, m' },
  { key: 'wristCross', min: 0, max: 1, step: 0.05, def: 0.35, label: 'fast string crossings taken by wrist and fingers (share)' },
  { key: 'armSplit', min: 0, max: 1, step: 0.05, def: 1, label: 'arm share by bow position (measured crossfade; 0 = IK only)' },
  { key: 'spDrift', min: 0, max: 0.3, step: 0.01, def: 0.12, label: 'sounding point drifts to the bridge on slow, loud strokes' },
  { key: 'tiltVar', min: 0, max: 5, step: 0.1, def: 1.5, label: 'stick tilt wander, deg' },
  { key: 'tiltBow', min: 0, max: 15, step: 0.5, def: 6, label: 'stick tilt: more at the frog than at the tip, deg' },
  { key: 'tiltDyn', min: 0, max: 10, step: 0.5, def: 3, label: 'stick tilt: flatter when loud, deg' },
  { key: 'restIn', min: 0.1, max: 0.8, step: 0.02, def: 0.36, label: 'bow lands on the string over, s' },
  { key: 'restOut', min: 0.1, max: 0.8, step: 0.02, def: 0.3, label: 'bow lifts off the string over, s' },
  { key: 'vibRate', min: 3, max: 8, step: 0.1, def: { chin: 5.7, cello: 5.5 }, label: 'vibrato rate, Hz' },
  { key: 'vibWidth', min: 0, max: 0.015, step: 0.0002, def: { chin: 0.006, cello: 0.0076 }, label: 'vibrato width, peak-to-peak hand travel, m' },
  { key: 'vibShare', min: 0, max: 1.5, step: 0.05, def: 1, label: 'share of notes with vibrato (x the measured share)' },
  { key: 'shiftTime', min: 0.05, max: 0.4, step: 0.005, def: 0.14, label: 'left-hand shift, 10-90 % time, s' },
];
// the parameters a track depends on (a change rebuilds it)
const BUILD_KEYS = ['strokeSharp', 'bowAccel', 'strokeSmooth', 'crossTime', 'crossVar', 'crossBefore', 'crossRide', 'crossOvershoot', 'levelLife',
  'armSag', 'armLevel', 'spDrift', 'tiltVar', 'tiltBow', 'tiltDyn', 'restIn', 'restOut', 'handLead', 'vibRate', 'vibWidth', 'vibShare'];
// true when the track was built with other values of the parameters it depends on (no allocation: checked every frame)
export function strokeStale(T, P) { if (!T) return true; for (let i = 0; i < BUILD_KEYS.length; i++) if (T.pv[i] !== P[BUILD_KEYS[i]]) return true; return false; }

// a zero-phase Gaussian, in place (edges held)
function gauss(a, sigma, tmp) {
  if (!(sigma > 0.3)) return a;
  const n = a.length, r = Math.ceil(sigma * 3), w = new Float32Array(2 * r + 1);
  let ws = 0; for (let k = -r; k <= r; k++) { w[k + r] = Math.exp(-0.5 * (k / sigma) ** 2); ws += w[k + r]; }
  for (let k = 0; k < w.length; k++) w[k] /= ws;
  tmp.set(a);
  for (let i = 0; i < n; i++) {
    let s = 0;
    for (let k = -r; k <= r; k++) { const j = i + k < 0 ? 0 : i + k >= n ? n - 1 : i + k; s += w[k + r] * tmp[j]; }
    a[i] = s;
  }
  return a;
}
// band-limited wander: sum of a few sines with seeded frequencies in [lo, hi] Hz, RMS ~0.7, peak ~1
function wander(seed, lo, hi, n = 5) {
  const f = [], p = [], a = [];
  let s = 0;
  for (let i = 0; i < n; i++) { const r = hash(seed, i); f.push(TAU * lo * Math.pow(hi / lo, (i + r) / n)); p.push(TAU * hash(seed, i + 50)); const ai = 1 / (1 + i * 0.6); a.push(ai); s += ai * ai / 2; }
  const k = 0.7 / Math.sqrt(s);
  return (t) => { let v = 0; for (let i = 0; i < n; i++) v += a[i] * Math.sin(f[i] * t + p[i]); return v * k; };
}

// cumulative position shape G(x) (G(0) = 0, G(1) = 1) of one stroke: the measured speed template (short / sustained,
// blended by duration), sharpened, capped near a turn by the constant-acceleration ramp v = a * (time to the turn)
const GM = 64;
const tplAt = (arr, x) => { const k = clamp(x, 0, 1) * 50, i = Math.min(Math.floor(k), 49); return arr[i] + (arr[i + 1] - arr[i]) * (k - i); };
function strokeShape(G, tpl, durS, distM, accel, sharp, turnA, turnB) {
  const wS = clamp((durS - 0.3) / 0.45, 0, 1);
  const g = new Float64Array(GM);
  let sum = 0;
  for (let m = 0; m < GM; m++) { const x = (m + 0.5) / GM; g[m] = Math.pow(Math.max(1e-4, (1 - wS) * tplAt(tpl.short, x) + wS * tplAt(tpl.sustained, x)), sharp); sum += g[m]; }
  // the ramp cap: speed (m/s) never above accel x (time to the nearest turn); renormalised a few times (the cap
  // lowers the area, the rest of the stroke scales up). Too fast for the given acceleration: the acceleration rises.
  const meanV = distM / Math.max(durS, 1e-3);
  const a = Math.max(accel, 4.6 * meanV / Math.max(durS, 1e-3));
  let scale = GM / sum;
  for (let it = 0; it < 4; it++) {
    let s2 = 0;
    for (let m = 0; m < GM; m++) {
      const x = (m + 0.5) / GM, tA = x * durS, tB = (1 - x) * durS;
      let v = g[m] * scale * meanV;
      const cap = Math.min(turnA ? a * tA : 1e9, turnB ? a * tB : 1e9);
      if (v > cap) v = cap;
      g[m] = v / (scale * meanV); s2 += g[m];
    }
    scale = GM / s2;
  }
  let acc = 0; G[0] = 0;
  for (let m = 0; m < GM; m++) { acc += g[m]; G[m + 1] = acc; }
  for (let m = 1; m <= GM; m++) G[m] /= acc;
  return G;
}
const lerpG = (G, x) => { const k = clamp(x, 0, 1) * GM, i = Math.min(Math.floor(k), GM - 1); return G[i] + (G[i + 1] - G[i]) * (k - i); };

// events: strokes.json players[name]; P: resolved parameters; info: { fps, frames, hairLen (m), level (array, 0..1), seed,
// kind: 'violin' | 'viola' | 'cello' }
export function buildStrokeTrack(ev, P, info) {
  const fps = info.fps, N = info.frames, R = 4, n = N * R;          // 4 samples per frame
  const kind = info.kind || 'violin', tpl = TEMPLATES[kind] || TEMPLATES.violin, seed = info.seed || 1;
  const T = { R, n, N, fps, pv: BUILD_KEYS.map((k) => P[k]),
    u: new Float32Array(n), uHi: new Float32Array(n), uLo: new Float32Array(n), hl: new Float32Array(n), s: new Float32Array(n), sC: new Float32Array(n),
    sArm: new Float32Array(n), on: new Float32Array(n), sp: new Float32Array(n), tilt: new Float32Array(n), vib: new Float32Array(n),
    fdn: [new Float32Array(n), new Float32Array(n), new Float32Array(n), new Float32Array(n)], stop: new Uint8Array(n), turns: [] };
  const tmp = new Float32Array(n), G = new Float32Array(GM + 1);
  const runs = ev.runs || [];
  const u = T.u, hairLen = info.hairLen || 0.65, level = info.level;
  const lv95 = level ? Math.max(1e-3, [...level].sort((a, b) => a - b)[Math.floor(level.length * 0.95)]) : 1;
  const loudAt = (f) => (level ? clamp(level[clamp(Math.round(f), 0, N - 1)] / lv95, 0, 1.2) : 0.7);
  const spSeg = new Float32Array(n), sag = new Float32Array(n);
  // ---- u: through the knots of every run; between runs eased from one run's end to the next run's start
  let lastI = 0, lastU = runs.length ? runs[0].knots[0][1] : 0.5;
  const strokeDurAt = [];                                            // [t mid, duration s] for the crossings' tempo
  for (const r of runs) {
    const K = r.knots;
    const i0 = Math.max(0, Math.ceil(K[0][0] * R));
    for (let i = lastI; i < i0 && i < n; i++) u[i] = lastU + (K[0][1] - lastU) * quintic((i - lastI) / Math.max(1, i0 - lastI));
    for (let k = 0; k + 1 < K.length; k++) {
      const tA = K[k][0], tB = K[k + 1][0], uA = K[k][1], uB = K[k + 1][1];
      const dur = Math.max(tB - tA, 1e-3), durS = dur / fps;
      strokeShape(G, tpl, durS, Math.abs(uB - uA) * hairLen, P.bowAccel, P.strokeSharp, k > 0, k + 2 < K.length);
      const a = Math.max(0, Math.ceil(tA * R)), b = Math.min(n - 1, Math.floor(tB * R));
      for (let i = a; i <= b; i++) u[i] = uA + (uB - uA) * lerpG(G, (i / R - tA) / dur);
      const speed = Math.abs(uB - uA) * hairLen / durS;
      const v = -P.spDrift * clamp(1 - speed / 0.35, 0, 1) * (0.4 + 0.6 * loudAt((tA + tB) / 2));
      const sagW = P.armSag * sstep((durS - 0.3) / 0.6) * Math.min(durS, 1.5) / 1.5;
      for (let i = a; i <= b; i++) { spSeg[i] = v; const x = (i / R - tA) / dur; sag[i] = sagW * Math.sin(Math.PI * clamp(x, 0, 1)); }
      if (k > 0) T.turns.push(tA);
      strokeDurAt.push([(tA + tB) / 2, durS]);
    }
    lastI = Math.min(n, Math.floor(K[K.length - 1][0] * R) + 1); lastU = K[K.length - 1][1];
  }
  for (let i = lastI; i < n; i++) u[i] = lastU;
  const loopI = (N - 20) * R;                                        // the clip loops: the last 20 frames ease into the first
  const loopEase = (arr) => { for (let i = loopI; i < n; i++) arr[i] += (arr[0] - arr[i]) * quintic((i - loopI) / (n - loopI)); };
  loopEase(u);
  gauss(u, P.strokeSmooth * fps * R, tmp);
  // the stroke's local range (0.35 s each way, smoothed): diagnostics and the reach safety
  { const w = Math.round(0.35 * fps * R);
    for (let i = 0; i < n; i++) { let hi = -1, lo = 2; for (let j = Math.max(0, i - w); j <= Math.min(n - 1, i + w); j += 2) { const x = u[j]; if (x > hi) hi = x; if (x < lo) lo = x; } T.uHi[i] = hi; T.uLo[i] = lo; }
    gauss(T.uHi, 0.15 * fps * R, tmp); gauss(T.uLo, 0.15 * fps * R, tmp); }
  // follow-through: the stroke `handLead` later minus now, lightly smoothed (the hand's own lead, ~3 Hz and below)
  { const L = Math.round(P.handLead * fps * R);
    for (let i = 0; i < n; i++) T.hl[i] = u[Math.min(n - 1, i + L)] - u[i];
    gauss(T.hl, Math.max(0.03, 0.8 * P.handLead) * fps * R, tmp); }
  // ---- strings: Gaussian-CDF steps with the measured 10-90 % times, varied, centred before a bow change
  const S = ev.strings || [[0, 2]], sC = T.sC, s = T.s;
  for (let i = 0; i < n; i++) { sC[i] = S[0][1]; s[i] = S[0][1]; }
  const after = new Float32Array(n);
  const turnSet = T.turns;
  const nearTurn = (t) => { let lo = 0, hi = turnSet.length - 1, best = 1e9; while (lo <= hi) { const m = (lo + hi) >> 1; const d = turnSet[m] - t; if (Math.abs(d) < Math.abs(best)) best = d; if (d < 0) lo = m + 1; else hi = m - 1; } return best; };
  const durNear = (t) => { let best = 0.25, bd = 1e9; for (const [tm, d] of strokeDurAt) { const dd = Math.abs(tm - t); if (dd < bd) { bd = dd; best = d; } } return best; };
  for (let j = 1; j < S.length; j++) {
    const t = S[j][0], d = S[j][1] - S[j - 1][1];
    if (!d) continue;
    const onChange = Math.abs(nearTurn(t)) < 0.05;
    const tempo = clamp(Math.pow(durNear(t) / 0.25, 0.25), 1 - P.crossVar, 1 + P.crossVar);   // quick passages cross quicker
    const D = P.crossTime * clamp(tempo * (1 + 0.5 * P.crossVar * (2 * hash(seed, j) - 1)), 1 - P.crossVar, 1 + P.crossVar);
    const sig = D / 2.563 * fps;                                     // 10-90 % of a Gaussian CDF = 2.563 sigma (frames)
    const before = onChange ? P.crossBefore * (0.65 + 0.7 * hash(seed, j + 999)) : 0.3 * P.crossBefore;
    const c = t - before * fps;
    const ride = P.crossRide, ov = P.crossOvershoot;
    const a = Math.max(0, Math.floor((c - 6 * sig) * R)), b = Math.min(n - 1, Math.ceil((c + 8 * sig) * R));
    if (b + 1 < n) after[b + 1] += d;                                // the full step after the window (prefix sum below)
    for (let i = a; i <= b; i++) {
      const x = i / R;
      const main = ncdf((x - c) / sig);
      sC[i] += d * main;
      // the inclination: a slower lead-in (riding towards the next string), the main turn, an overshoot that settles
      s[i] += d * ((1 - ride) * main + ride * ncdf((x - (c - 1.6 * sig)) / (2.4 * sig)) + ov * (main - ncdf((x - (c + 2.2 * sig)) / (1.6 * sig))));
    }
  }
  { let acc = 0; for (let i = 0; i < n; i++) { acc += after[i]; sC[i] += acc; s[i] += acc; } }
  const lifeW = wander(seed * 7 + 3, 0.12, 1.1, 5), deg2s = 1 / 17;   // ~17 deg between neighbouring strings
  for (let i = 0; i < n; i++) s[i] += P.levelLife * deg2s * lifeW(i / R / fps) + sag[i];
  loopEase(sC); loopEase(s);
  T.sArm.set(s); gauss(T.sArm, P.armLevel * fps * R, tmp);
  // ---- on: eased landings (done at the first note) and lifts
  const on = T.on;
  for (let q = 0; q < runs.length; q++) {
    const r = runs[q], gapB = q ? r.t0 - runs[q - 1].t1 : 1e9, gapA = q + 1 < runs.length ? runs[q + 1].t0 - r.t1 : 1e9;
    const dIn = Math.min(P.restIn * fps, 0.45 * gapB), dOut = Math.min(P.restOut * fps, 0.45 * gapA);
    const a = Math.max(0, Math.floor((r.t0 - dIn) * R)), b = Math.min(n - 1, Math.ceil((r.t1 + dOut) * R));
    for (let i = a; i <= b; i++) {
      const t = i / R;
      const w = t < r.t0 ? (r.t0 <= 0 ? 1 : quintic((t - (r.t0 - dIn)) / Math.max(dIn, 1e-3))) : t > r.t1 ? (r.t1 >= N - 1 ? 1 : 1 - quintic((t - r.t1) / Math.max(dOut, 1e-3))) : 1;
      if (w > on[i]) on[i] = w;
    }
  }
  // ---- sounding point and stick tilt: slow values (phrase scale), zero-phase
  const sd = seed * 1.618;
  T.sp.set(spSeg); gauss(T.sp, 0.25 * fps * R, tmp);
  const tiltLoud = new Float32Array(n);
  for (let i = 0; i < n; i++) tiltLoud[i] = loudAt(i / R);
  gauss(tiltLoud, 0.3 * fps * R, tmp);
  for (let i = 0; i < n; i++) {
    const t = i / R / fps;
    T.sp[i] += (P.spDrift / 0.12) * 0.035 * (Math.sin(TAU * 0.071 * t + sd) + 0.6 * Math.sin(TAU * 0.13 * t + 2.1 * sd));
    T.tilt[i] = P.tiltVar * (0.7 * Math.sin(TAU * 0.09 * t + 3.3 * sd) + 0.3 * Math.sin(TAU * 0.21 * t + 1.7 * sd))
      + P.tiltBow * (0.45 - u[i]) - P.tiltDyn * (tiltLoud[i] - 0.6);
  }
  // ---- left hand: the stopping finger, eased placements (a finger lands just before its note, lifts at it)
  const F = ev.fingers || [[0, 0]];
  for (let j = 0; j < F.length; j++) {
    const a = Math.max(0, Math.ceil(F[j][0] * R)), b = Math.min(n, j + 1 < F.length ? Math.ceil(F[j + 1][0] * R) : n);
    for (let i = a; i < b; i++) T.stop[i] = F[j][1];
  }
  const fw = 0.05 * fps * R;                                         // 50 ms placements
  for (let k = 0; k < 4; k++) {
    const d = T.fdn[k];
    for (let i = 0; i < n; i++) d[i] = T.stop[Math.min(n - 1, i + Math.round(0.6 * fw))] >= k + 1 ? 1 : 0;
    gauss(d, fw / 2.5, tmp);
  }
  // ---- vibrato per stopped note (the finger runs while on the string)
  const share = VIB_SHARE[kind] || VIB_SHARE.violin;
  let ph = TAU * hash(seed, 7);
  for (let j = 0; j < F.length; j++) {
    const t0 = F[j][0], t1 = j + 1 < F.length ? F[j + 1][0] : N - 1, durS = (t1 - t0) / fps;
    if (!F[j][1] || durS < 0.3) continue;
    const mid = clamp(Math.round((t0 + t1) / 2 * R), 0, n - 1);
    if (on[mid] < 0.5) continue;
    const sh = (durS < 0.5 ? share[0] : durS < 1 ? share[1] : share[2]) * P.vibShare;
    if (hash(seed + 11, j) >= sh) continue;
    const rate0 = P.vibRate * (1 + 0.06 * (2 * hash(seed + 12, j) - 1)), w0 = P.vibWidth * (1 + 0.15 * (2 * hash(seed + 13, j) - 1));
    const rw = wander(seed * 31 + j, 0.4, 1.5, 3), ww = wander(seed * 37 + j, 0.3, 1.2, 3);
    const delay = 0.03 + 0.065 * hash(seed + 14, j);                 // to half width, s
    const a = Math.max(0, Math.ceil(t0 * R)), b = Math.min(n - 1, Math.floor(t1 * R));
    for (let i = a; i <= b; i++) {
      const tt = (i / R - t0) / fps, x = tt / durS;
      ph += TAU * rate0 * (1 + 0.1 * rw(tt)) / (fps * R);
      const rise = quintic(tt / Math.max(2 * delay, 0.25 * durS));
      const fade = 1 - 0.65 * quintic((x - 0.8) / 0.2);
      const edge = quintic((durS - tt) / 0.04);                    // a short taper into the next note
      T.vib[i] = 0.5 * w0 * (1 + 0.22 * ww(tt)) * rise * fade * edge * Math.sin(ph);
    }
  }
  return T;
}

// sample at frame f (fractional)
export function sampleStroke(T, f, P, out) {
  const at = (arr, ff) => { const x = clamp(ff * T.R, 0, T.n - 1), i = Math.floor(x), j = Math.min(i + 1, T.n - 1); return arr[i] + (arr[j] - arr[i]) * (x - i); };
  out.u = at(T.u, f);
  out.v = (at(T.u, f + 0.25) - at(T.u, f - 0.25)) * 2 * T.fps;
  out.hl = at(T.hl, f);
  out.uE = at(T.u, f + P.elbowLead * T.fps);
  out.uHi = at(T.uHi, f); out.uLo = at(T.uLo, f);
  out.s = at(T.s, f);
  out.sC = at(T.sC, f);
  out.sArm = at(T.sArm, f + P.crossLead * T.fps);
  out.sHand = at(T.sArm, f);
  out.sFing = at(T.sC, f + 0.03 * T.fps);
  out.on = at(T.on, f);
  out.sp = at(T.sp, f);
  out.tilt = at(T.tilt, f);
  out.vib = at(T.vib, f);
  for (let k = 0; k < 4; k++) out.fdn[k] = at(T.fdn[k], f);
  out.stop = T.stop[clamp(Math.round((f + 0.03 * T.fps) * T.R), 0, T.n - 1)];
  return out;
}
export const newStrokeSample = () => ({ u: 0, v: 0, hl: 0, uE: 0, uHi: 0, uLo: 0, s: 0, sC: 0, sArm: 0, sHand: 0, sFing: 0, on: 0, sp: 0, tilt: 0, vib: 0, fdn: [0, 0, 0, 0], stop: 0 });

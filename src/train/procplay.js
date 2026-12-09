// Procedural playing engine for the 3D quartet: the alternative to the captured pipeline (clip -> humanizer -> corrector).
//
// Nothing is copied frame by frame from the capture. The capture and the sound give EVENTS and PARAMETERS only
// (public/train/quartet3d/procplay.json, written by tools/train3d/procplay_events.py): when the bow changes and where on
// the hair each stroke starts and ends, which string, when the bow is on the string, left-hand notes and positions,
// loudness, entries, rests; and, read from the clip once at load, the body's slow sway (low-passed below ~0.3 Hz) and a
// static seated base pose (the clip's average: hips, legs, spine). From these the engine synthesises every joint every
// frame:
//
//   events ──(once, at load / on a parameter change)──> smooth tracks at 120 Hz, built with the whole performance known
//            (zero-phase: nothing lags the music; a pure function of time: no state, no popping on seek or loop)
//   tracks ──(every frame)──> pose: base pose + spine / head layers -> instrument from the calibrated hold -> bow from
//            (string, stroke position, sounding point, lift, rest) -> right arm from the bow hold (IK) -> left hand
//            frame on the neck (IK) -> fingers from precomputed angle tables
//
// Tracks per player: u (stroke position: through every bow change at its time and place, speed plateau with rounded
// changes), uS (its slow part: what the upper arm does), s (string level, smooth crossings), sArm (the level the elbow
// follows: smoothed, sampled ahead), on / rest (on the string, bow at rest), sp (sounding point), dyn (dynamics), pos
// (left-hand position with eased shifts), fdn[1..4] (finger down weights), vib (vibrato signal), breath, nod, glance,
// lean, shift (weight shifts), rel (head off the chinrest in rests), instLift (instrument gestures), noise layers, and
// the captured slow sway of chest and head.
//
// Holds are calibrated ONCE per player at attach on the base pose (the corrector's logic: instrument from the chest
// frame onto collarbone and neck, head turned onto the chinrest, jaw closed, out of the skin; cello on the floor
// between the knees against the sternum, knees to the bout) and then carried rigidly by the chest frame; small head
// motions are shared by the instrument and the jaw is closed again by a tiny head correction each frame.
//
// Pure core: three.js maths only (no DOM, no renderer). Rig and instrument data in procplay_rigs.js (shared rig data in
// corrector_rigs.js). All parameters in one JSON-serialisable object (timing in ms, angles in degrees, lengths in m).
//
// API: const pp = createProcPlay(events, userParams);
//      pp.attach(name, gltfRoot, { instrument: 'violin', sample: (s) => mixer.setTime(...), duration })
//      per frame: pp.update(segSeconds)      (writes all bones of every attached player)
//      pp.params / exportParams() / importParams(o) / reset() / set(key, v [, player]) / get(key [, player]); pp.stats
//      pp.debug(name) -> current internal values (u, s, sp, pos, ...); pp.bowU(name) -> stroke position read off the pose
import * as THREE from 'three';
import { RIGS, INSTRUMENTS, PP_KINDS, PP_PLAYERS, HOLD_SPEC, HOLD, PP_MEASURED } from './procplay_rigs.js';

const D2R = Math.PI / 180;
const TAU = Math.PI * 2;
const RATE = 120;                                   // track samples per second
const clamp = (x, a, b) => (x < a ? a : x > b ? b : x);
const sstep = (x) => { x = clamp(x, 0, 1); return x * x * (3 - 2 * x); };
const mjerk = (x) => { x = clamp(x, 0, 1); return x * x * x * (x * (x * 6 - 15) + 10); };   // minimum-jerk / quintic 0..1

// ---------------------------------------------------------------- parameters (one JSON object; timing ms, angles deg)
export const PROCPLAY_PARAMS = [
  // bow stroke
  { key: 'strokeEase', min: 0, max: 1, step: 0.05, def: 0.25, label: 'stroke ease: bow speed swells mid-stroke (0 = even speed)' },
  { key: 'bowChange', min: 20, max: 160, step: 5, def: 65, label: 'bow-change roundness, ms (time the bow speed takes through zero)' },
  { key: 'strokeSmooth', min: 0, max: 30, step: 1, def: 8, label: 'stroke smoothing, ms (zero-phase)' },
  { key: 'fingerAbsorb', min: 0, max: 0.6, step: 0.05, def: 0.15, label: 'bow-hand fingers absorb this share of fast strokes' },
  { key: 'strokeShape', min: 0, max: 1, step: 0.05, def: 1, label: 'stroke speed profile: 1 = measured from real players (short / sustained strokes), 0 = parametric (strokeEase, bowChange)' },
  { key: 'fingerLead', min: 0, max: 3, step: 0.05, def: 1, label: 'hand (knuckles) leads the stick at bow changes (x measured: violin, viola 6 ms; cello 25 ms); the fingers flex' },
  { key: 'wristFlex', min: 0, max: 1, step: 0.05, def: 0.35, label: 'wrist flexibility: the wrist absorbs this share of fast strokes' },
  { key: 'handLead', min: 0, max: 3, step: 0.05, def: 1, label: 'wrist joint and elbow lead the stick at bow changes (x measured: violin, viola 14 ms; cello 55 ms); the wrist flexes' },
  { key: 'crossTime', min: 0.2, max: 2, step: 0.05, def: 1, label: 'string crossing duration (x measured 10-90 %: violin 204, viola 233, cello 271 ms; midpoint 21-46 ms before the change)' },
  { key: 'crossOvershoot', min: 0, max: 0.3, step: 0.01, def: 0.08, label: 'the bow angle overshoots a string crossing by this share of the step and settles' },
  { key: 'crossLead', min: 0, max: 3, step: 0.05, def: 1, label: 'elbow anticipates string crossings (x measured: violin, viola 17 ms; cello 71 ms)' },
  { key: 'armLevel', min: 0, max: 400, step: 10, def: 150, label: 'elbow follows the string level smoothed over, ms' },
  { key: 'armSplit', min: 0, max: 1, step: 0.05, def: 0.8, label: 'lower half from the upper arm, upper half from the forearm' },
  { key: 'slowStroke', min: 60, max: 400, step: 10, def: 160, label: 'slow part of the stroke (what the upper arm follows), ms' },
  { key: 'spFollow', min: 0, max: 1, step: 0.05, def: 0.4, label: 'sounding point: share taken from the capture' },
  { key: 'spDrift', min: 0, max: 0.4, step: 0.01, def: 0.15, label: 'sounding point drifts to the bridge when loud' },
  { key: 'tiltVar', min: 0, max: 5, step: 0.1, def: 1.5, label: 'bow tilt wander, deg' },
  { key: 'bowSkew', min: 0, max: 5, step: 0.1, def: 0.8, label: 'bow off square with the stroke direction, deg' },
  { key: 'posture', min: 0, max: 1, step: 0.05, def: 0.7, label: 'seated posture: share of the way from the captured average torso to upright (chest 4 deg forward, square to the hips)' },
  { key: 'scapula', min: 0, max: 2, step: 0.05, def: 1, label: 'bow-arm shoulder blade: reach to the tip, lift for low strings' },
  { key: 'keepOut', min: 0, max: 0.15, step: 0.005, def: 0.1, label: 'bow clearance to the neighbours (head, neck, shoulders), m' },
  { key: 'armClear', min: 0, max: 1, step: 0.05, def: 1, label: 'elbow swings out so the arm stays out of the instrument' },
  // on / off the string
  { key: 'liftHeight', min: 0, max: 0.08, step: 0.005, def: 0.025, label: 'bow lift above the string between notes, m' },
  { key: 'land', min: 40, max: 400, step: 10, def: 130, label: 'bow lands on the string over, ms' },
  { key: 'restIn', min: 200, max: 1500, step: 50, def: 800, label: 'bow comes up from rest over, ms' },
  { key: 'restOut', min: 200, max: 1500, step: 50, def: 700, label: 'bow goes to rest over, ms' },
  { key: 'restMin', min: 500, max: 4000, step: 100, def: 1500, label: 'rests longer than this put the bow down, ms' },
  // left hand
  { key: 'fingerDrop', min: 15, max: 150, step: 5, def: 45, label: 'left finger drop time, ms' },
  { key: 'fingerLift', min: 15, max: 150, step: 5, def: 60, label: 'left finger lift time, ms' },
  { key: 'noteLead', min: 0, max: 80, step: 2, def: 20, label: 'left fingers lead the bow change by, ms' },
  { key: 'shiftTime', min: 60, max: 500, step: 10, def: 240, label: 'shift time, ms (whole move; measured 10-90 %: 142 ms)' },
  { key: 'vibRate', min: 0.6, max: 1.4, step: 0.02, def: 1, label: 'vibrato rate (x measured: violin 5.66, viola 6.01, cello 5.52 Hz)' },
  { key: 'vibWidth', min: 0, max: 2.5, step: 0.05, def: 1, label: 'vibrato width (x measured: violin 35, viola 27, cello 21 cents peak to peak)' },
  { key: 'vibDelay', min: 0, max: 4, step: 0.1, def: 1, label: 'vibrato onset (x measured: violin 30, viola 95, cello 70 ms)' },
  { key: 'vibMin', min: 100, max: 800, step: 10, def: 300, label: 'vibrato on notes held at least, ms' },
  // body
  { key: 'sway', min: 0, max: 3, step: 0.05, def: 1, label: 'procedural sway (phrase lean, stroke-coupled turn, 1/f drift)' },
  { key: 'swayCapture', min: 0, max: 2, step: 0.05, def: 0.8, label: 'the capture\'s slow body sway (below ~0.3 Hz)' },
  { key: 'lean', min: 0, max: 3, step: 0.05, def: 1, label: 'lean into loud passages and entries' },
  { key: 'breath', min: 0, max: 3, step: 0.05, def: 1, label: 'breathing (deeper before entries)' },
  { key: 'nod', min: 0, max: 3, step: 0.05, def: 1, label: 'nods at entries and cues' },
  { key: 'glance', min: 0, max: 2, step: 0.05, def: 1, label: 'glances to the partner (amount)' },
  { key: 'glanceFreq', min: 0, max: 3, step: 0.05, def: 1, label: 'glances: how often' },
  { key: 'headLife', min: 0, max: 3, step: 0.05, def: 1, label: 'head micro-motion' },
  { key: 'shifts', min: 0, max: 3, step: 0.05, def: 1, label: 'weight shifts on the seat' },
  { key: 'instLife', min: 0, max: 3, step: 0.05, def: 1, label: 'instrument gestures (scroll lifts at entries, drops at phrase ends)' },
  { key: 'seed', min: 1, max: 99, step: 1, def: 1, label: 'random seed of the organic layers' },
];
export const PROCPLAY_KEYS = PROCPLAY_PARAMS.map((p) => p.key);
export function procplayDefaults() {
  const o = { version: 1, enabled: false };
  for (const p of PROCPLAY_PARAMS) o[p.key] = p.def;
  o.players = {};
  return o;
}
function importInto(params, src) {
  if (!src || typeof src !== 'object') return;
  if ('enabled' in src) params.enabled = !!src.enabled;
  for (const k of PROCPLAY_KEYS) if (Number.isFinite(+src[k]) && src[k] !== null && src[k] !== '') params[k] = +src[k];
  if (src.players && typeof src.players === 'object') for (const [n, o] of Object.entries(src.players)) {
    const d = (params.players[n] ||= {});
    for (const k of PROCPLAY_KEYS) if (o && Number.isFinite(+o[k])) d[k] = +o[k];
  }
}

// ---------------------------------------------------------------- tracks (pure: no three.js)
function rng(seed) {                                 // mulberry32
  let a = (seed * 2654435761) >>> 0;
  return () => { a = (a + 0x6D2B79F5) >>> 0; let t = a; t = Math.imul(t ^ (t >>> 15), t | 1); t ^= t + Math.imul(t ^ (t >>> 7), t | 61); return ((t ^ (t >>> 14)) >>> 0) / 4294967296; };
}
// 1/f-ish noise, periodic over the segment (frequencies are whole multiples of 1/T: it loops seamlessly); rms = amp
function noiseTrack(L, T, rand, amp, f0, f1, n = 7) {
  const a = new Float32Array(L);
  if (!(amp > 0)) return a;
  const parts = [];
  for (let i = 0; i < n; i++) {
    const f = f0 * Math.pow(f1 / f0, (i + rand() * 0.8) / n);
    const k = Math.max(1, Math.round(f * T));
    parts.push([TAU * k / T, rand() * TAU, Math.pow(k / T, -0.8)]);
  }
  let ss = 0;
  for (let i = 0; i < L; i++) { const t = i / RATE; let v = 0; for (const [w, ph, g] of parts) v += g * Math.sin(w * t + ph); a[i] = v; ss += v * v; }
  const s = amp / Math.sqrt(ss / L || 1);
  for (let i = 0; i < L; i++) a[i] *= s;
  return a;
}
function gaussInPlace(a, sigma) {                    // zero-phase Gaussian, sigma in samples, edges held
  if (!(sigma > 0.3)) return a;
  const n = a.length, r = Math.ceil(sigma * 3), w = new Float32Array(2 * r + 1);
  let ws = 0; for (let k = -r; k <= r; k++) { w[k + r] = Math.exp(-0.5 * (k / sigma) ** 2); ws += w[k + r]; }
  for (let k = 0; k < w.length; k++) w[k] /= ws;
  const tmp = Float32Array.from(a);
  for (let i = 0; i < n; i++) {
    let s = 0;
    for (let k = -r; k <= r; k++) { const j = i + k < 0 ? 0 : i + k >= n ? n - 1 : i + k; s += w[k + r] * tmp[j]; }
    a[i] = s;
  }
  return a;
}
const bump = (t, c, w) => Math.exp(-(((t - c) / w) ** 2));
// a step track from [[t, v], ...] (events in seconds) with eased transitions of `dur` (s), placed `lead` before the event
function easedSteps(L, list, dur, lead, ease = mjerk) {
  const a = new Float32Array(L);
  if (!list.length) return a;
  let v = list[0][1];
  for (let i = 0; i < L; i++) a[i] = v;
  for (let e = 1; e < list.length; e++) {
    const [t, nv] = list[e], pv = list[e - 1][1];
    if (nv === pv) continue;
    const prev = list[e - 1][0], next = e + 1 < list.length ? list[e + 1][0] : 1e9;
    const d = Math.min(dur, 0.9 * (t - prev), 0.9 * (next - t));
    const t0 = t - lead - d * 0.5, i0 = Math.max(0, Math.floor(t0 * RATE));
    for (let i = i0; i < L; i++) {
      const x = d > 1e-4 ? (i / RATE - t0) / d : 1;
      a[i] = x >= 1 ? nv : pv + (nv - pv) * ease(x);
      if (x >= 1 && i / RATE > t + d) break;
    }
    for (let i = Math.max(0, Math.floor((t + d) * RATE)); i < L; i++) a[i] = nv;
  }
  return a;
}
// normalised stroke position profile 0..1 over x 0..1: speed ramps up over rho (sine: velocity passes through zero
// linearly at the change, so acceleration is continuous), plateau, ramps down; `ease` swells the plateau
const PROF_N = 48;
const curve = (a, x) => { const n = a.length - 1, k = clamp(x, 0, 1) * n, i = Math.min(k | 0, n - 1), f = k - i; return a[i] + (a[i + 1] - a[i]) * f; };
function strokeProfile(out, rho, ease, D = 0.3, meas = null, shape = 0) {
  let acc = 0; out[0] = 0;
  const wS = sstep((D - 0.3) / 0.4);                  // short (0.15-0.5 s) -> sustained (>= 0.5 s) measured shapes
  const spd = (x) => {
    const r = Math.min(rho, 0.5); const a = x < r ? Math.sin(0.5 * Math.PI * x / r) : 1; const b = 1 - x < r ? Math.sin(0.5 * Math.PI * (1 - x) / r) : 1;
    const par = Math.min(a, b) * (1 + ease * Math.sin(Math.PI * x));
    if (!meas || shape <= 0) return par;
    const m = curve(meas.short, x) * (1 - wS) + curve(meas.sustained, x) * wS;
    return par * (1 - shape) + m * 0.7 * shape;
  };
  let prev = spd(0);
  for (let i = 1; i <= PROF_N; i++) { const s = spd(i / PROF_N); acc += 0.5 * (prev + s); prev = s; out[i] = acc; }
  for (let i = 1; i <= PROF_N; i++) out[i] /= acc || 1;
  return out;
}

// all the tracks of one player
function buildTracks(ev, glob, P, info) {
  const T = info.T, L = Math.ceil(T * RATE) + 2;
  const rand = rng((P.seed | 0) * 7919 + info.seed * 104729);
  const tr = { L, T };
  const ms = (k) => P[k] / 1000;
  const runs = ev?.runs || [];
  const turns = ev?.turns || [];
  // ---- stroke position u (frog 0 .. tip 1) and dynamics per stroke
  const u = new Float32Array(L), dynS = new Float32Array(L).fill(0.3);
  const prof = new Float32Array(PROF_N + 1);
  let si = 0, lastEnd = null;
  const firstU = turns.length ? turns[0][0][1] : 0.5;
  for (let i = 0; i < L; i++) u[i] = firstU;
  for (let r = 0; r < turns.length; r++) {
    const K = turns[r];
    for (let k = 0; k + 1 < K.length; k++) {
      const [t0, u0] = K[k], [t1, u1] = K[k + 1];
      const D = Math.max(t1 - t0, 1e-3);
      strokeProfile(prof, ms('bowChange') / D, P.strokeEase, D, info.meas?.profile, P.strokeShape);
      const d = ev.dyn?.[si++] ?? 0.4;
      const i0 = Math.max(0, Math.ceil(t0 * RATE)), i1 = Math.min(L - 1, Math.floor(t1 * RATE));
      for (let i = i0; i <= i1; i++) {
        const x = clamp((i / RATE - t0) / D, 0, 1) * PROF_N, j = Math.min(Math.floor(x), PROF_N - 1), f = x - j;
        u[i] = u0 + (u1 - u0) * (prof[j] + (prof[j + 1] - prof[j]) * f);
        dynS[i] = d;
      }
    }
    // in the air between runs: hold, then move to the next run's first place (a retake), eased over the gap
    const endT = K[K.length - 1][0], endU = K[K.length - 1][1];
    const nx = turns[r + 1] || null;
    const i0 = Math.min(L - 1, Math.floor(endT * RATE) + 1);
    if (nx) {
      const [nt, nu] = nx[0];
      const a = endT + 0.15, b = nt - 0.12;
      for (let i = i0; i < Math.min(L, Math.ceil(nt * RATE)); i++) { const t = i / RATE; u[i] = b > a ? endU + (nu - endU) * mjerk((t - a) / (b - a)) : (t < (endT + nt) / 2 ? endU : nu); }
    } else for (let i = i0; i < L; i++) u[i] = endU;
    lastEnd = endT;
  }
  void lastEnd;
  gaussInPlace(u, ms('strokeSmooth') * RATE);
  tr.u = u;
  tr.uS = gaussInPlace(Float32Array.from(u), ms('slowStroke') * RATE * 0.5);
  tr.dyn = gaussInPlace(dynS, 0.2 * RATE);
  // ---- on the string, at rest
  const on = new Float32Array(L), rest = new Float32Array(L);
  const land = ms('land'), lift = land * 0.8, rIn = ms('restIn'), rOut = ms('restOut'), rMin = ms('restMin');
  for (const [t0, t1] of runs) {
    for (let i = Math.max(0, Math.floor((t0 - land) * RATE)); i < Math.min(L, Math.ceil((t1 + lift) * RATE)); i++) {
      const t = i / RATE;
      const v = t < t0 ? mjerk((t - (t0 - land)) / land) : t > t1 ? 1 - mjerk((t - t1) / lift) : 1;
      if (v > on[i]) on[i] = v;
    }
  }
  // gaps: before the first run, between runs, after the last
  const gaps = [];
  if (runs.length) {
    gaps.push([-1e9, runs[0][0]]);
    for (let r = 0; r + 1 < runs.length; r++) gaps.push([runs[r][1], runs[r + 1][0]]);
    gaps.push([runs[runs.length - 1][1], 1e9]);
  } else gaps.push([-1e9, 1e9]);
  tr.restGaps = [];
  for (const [g0, g1] of gaps) {
    const len = Math.min(g1, T) - Math.max(g0, 0);
    if (len < rMin || g1 - g0 < rOut + rIn + 0.3) continue;
    const a0 = g0 + lift + 0.05, a1 = a0 + rOut, b1 = g1 - land, b0 = b1 - rIn;
    tr.restGaps.push([g0, g1]);
    for (let i = Math.max(0, Math.floor(a0 * RATE)); i < Math.min(L, Math.ceil(b1 * RATE)); i++) {
      const t = i / RATE;
      const v = Math.min(g0 < -1e8 ? 1 : mjerk((t - a0) / (a1 - a0)), g1 > 1e8 ? 1 : 1 - mjerk((t - b0) / (b1 - b0)));
      if (v > rest[i]) rest[i] = v;
    }
  }
  tr.on = on; tr.rest = rest;
  // ---- string level: smooth crossings centred a little before the event
  const sList = (ev?.strings || [[0, 1.5]]).map(([t, s]) => [t, s]);
  const cr = info.meas?.cross || { t1090: 150, mid: -20 };
  // a zero-phase Gaussian of the string steps, centred at the measured midpoint: an isolated crossing takes the measured
  // 10-90 % time; quick alternations become a partial rocking between the strings (as in real bariolage), never a whip
  {
    const st = new Float32Array(L);
    let e = 0;
    for (let i = 0; i < L; i++) { const t = i / RATE - cr.mid / 1000; while (e + 1 < sList.length && sList[e + 1][0] <= t) e++; st[i] = sList[e][1]; }
    tr.s = gaussInPlace(st, cr.t1090 / 2.563 / 1000 * P.crossTime * RATE);
  }
  tr.sArm = gaussInPlace(Float32Array.from(tr.s), ms('armLevel') * RATE * 0.5);
  // the bow angle overshoots a crossing a little and settles (deg, added to the tilt): never an exactly locked angle
  tr.tiltOS = new Float32Array(L);
  {
    const TT = info.tilt || [-24, -8, 8, 24], tiltAt = (s) => { const i = clamp(Math.floor(s), 0, 2), f = clamp(s - i, 0, 1); return TT[i] + (TT[i + 1] - TT[i]) * f; };
    const half = 0.64 * cr.t1090 / 1000 * P.crossTime, tp = 0.08;
    for (let e = 1; e < sList.length; e++) {
      const dT = tiltAt(sList[e][1]) - tiltAt(sList[e - 1][1]); if (!dT) continue;
      // isolated crossings only (quick ones never reach the new string fully, so nothing to overshoot)
      if (sList[e][0] - sList[e - 1][0] < 0.45 || (e + 1 < sList.length && sList[e + 1][0] - sList[e][0] < 0.45)) continue;
      const tEnd = sList[e][0] + cr.mid / 1000 + half;
      const amp = dT * P.crossOvershoot * (0.7 + 0.6 * rand());
      for (let i = Math.max(0, Math.floor((tEnd - 0.05) * RATE)); i < Math.min(L, Math.ceil((tEnd + 0.6) * RATE)); i++) {
        const tau = (i / RATE - tEnd + 0.05) / tp;
        if (tau > 0) tr.tiltOS[i] += amp * tau * tau * Math.exp(2 - 2 * tau) * (1 - 0.6 * Math.exp(-tau));
      }
    }
  }
  // ---- sounding point (0 bridge .. 1 end of the fingerboard)
  const sp = new Float32Array(L), spN = noiseTrack(L, T, rand, 0.025, 0.05, 0.4, 5);
  const spk = ev?.sp || [];
  for (let i = 0; i < L; i++) {
    const t = i / RATE;
    let cap = info.soundPoint;
    if (spk.length) { const x = clamp(t * 2, 0, spk.length - 1), j = Math.min(Math.floor(x), spk.length - 2), f = x - j; cap = spk.length > 1 ? spk[j][1] + (spk[j + 1][1] - spk[j][1]) * f : spk[0][1]; }
    sp[i] = clamp(info.soundPoint + (cap - info.soundPoint) * P.spFollow - P.spDrift * (tr.dyn[i] - 0.45) + spN[i], 0.12, 0.85);
  }
  tr.sp = sp;
  // ---- left-hand position (semitone of the first finger), eased shifts that arrive as the new note starts
  tr.pos = easedSteps(L, ev?.pos || [[0, 2]], ms('shiftTime'), ms('shiftTime') * 0.35);
  tr.shift = new Float32Array(L);                   // 0..1 while shifting (fingers lighten)
  for (let i = 1; i < L - 1; i++) tr.shift[i] = clamp(Math.abs(tr.pos[i + 1] - tr.pos[i - 1]) * RATE / 30, 0, 1);
  gaussInPlace(tr.shift, 4);
  // ---- left fingers down (finger k+1 and those below it), drops lead the note, lifts follow
  const notes = ev?.notes || [[0, 0]];
  tr.fdn = [];
  const drop = ms('fingerDrop'), liftF = ms('fingerLift'), nlead = ms('noteLead');
  for (let k = 0; k < 4; k++) {
    const a = new Float32Array(L);
    let cur = notes[0][1] >= k + 1 ? 1 : 0;
    for (let i = 0; i < L; i++) a[i] = cur;
    const tr0 = [];
    for (let e = 1; e < notes.length; e++) {
      const t = notes[e][0], v = notes[e][1] >= k + 1 ? 1 : 0;
      if (v === cur) continue;
      const d = v ? drop : liftF;
      tr0.push([v ? t - nlead - d : t - nlead * 0.5, d, cur, v]); cur = v;
    }
    for (let e = 0; e < tr0.length; e++) {
      const [t0, d, c0, v] = tr0[e], iEnd = e + 1 < tr0.length ? Math.max(0, Math.floor(tr0[e + 1][0] * RATE)) : L;
      for (let i = Math.max(0, Math.floor(t0 * RATE)); i < Math.min(L, iEnd); i++) { const xx = (i / RATE - t0) / d; a[i] = xx >= 1 ? v : c0 + (v - c0) * mjerk(xx); }
    }
    for (let i = 0; i < L; i++) a[i] *= (1 - 0.85 * rest[i]) * (1 - 0.35 * tr.shift[i]);
    tr.fdn.push(a);
  }
  // the stopping finger (for the vibrato pivot)
  tr.stop = new Uint8Array(L);
  { let e = 0; for (let i = 0; i < L; i++) { const t = i / RATE; while (e + 1 < notes.length && notes[e + 1][0] <= t) e++; tr.stop[i] = notes[e][1]; } }
  // ---- vibrato: on held, stopped, sounding notes; organic rate (per note and a slow drift), delayed onset, fade out
  const vib = new Float32Array(L), env = new Float32Array(L);
  const vDelay = ms('vibDelay'), vMin = ms('vibMin');
  // local stroke length (fast detache: lighter vibrato)
  const strokeLen = new Float32Array(L).fill(1);
  for (const K of turns) for (let k = 0; k + 1 < K.length; k++) {
    const D = K[k + 1][0] - K[k][0];
    for (let i = Math.max(0, Math.floor(K[k][0] * RATE)); i <= Math.min(L - 1, Math.ceil(K[k + 1][0] * RATE)); i++) strokeLen[i] = D;
  }
  const MV = info.meas?.vib || { rate: 5.7, cents: 30, onset: 60, share: [0.4, 0.6, 0.7], rateCv: 0.1, extentCv: 0.25, rateSd: 0.6 };
  const vEnvC = info.meas?.vibEnv || [0.5, 1, 1, 0.5];
  const aN = noiseTrack(L, T, rand, MV.extentCv, 0.3, 2.0, 5);               // the extent breathes within a note
  for (let e = 0; e < notes.length; e++) {
    const t0 = notes[e][0], t1 = e + 1 < notes.length ? notes[e + 1][0] : T, f = notes[e][1], len = t1 - t0;
    if (f < 1 || len < vMin) continue;
    if (rand() > (len < 0.5 ? MV.share[0] : len < 1 ? MV.share[1] : MV.share[2]) * 1.15) continue;      // not every note vibrates
    const amp = 0.85 + 0.3 * rand();
    const d = MV.onset / 1000 * P.vibDelay * (0.5 + rand()), ramp = 0.06 + 0.05 * rand();
    for (let i = Math.max(0, Math.floor(t0 * RATE)); i < Math.min(L, Math.ceil(t1 * RATE)); i++) {
      const t = i / RATE;
      const a = sstep((t - t0 - d) / ramp) * (1 - sstep((t - (t1 - 0.07)) / 0.06)) * curve(vEnvC, (t - t0) / len);
      const light = 0.45 + 0.55 * sstep((strokeLen[i] - 0.12) / 0.4);
      env[i] = Math.max(env[i], a * amp * light * (0.8 + 0.4 * tr.dyn[i]) * on[i] * (1 + aN[i]));
    }
  }
  gaussInPlace(env, 3);
  {
    const rN = noiseTrack(L, T, rand, MV.rateCv * 0.7, 0.3, 2.0, 5);
    let ph = rand() * TAU, perNote = 1, e = 0;
    const rateSd = MV.rateSd / MV.rate;
    for (let i = 0; i < L; i++) {
      const t = i / RATE;
      if (e < notes.length && notes[e][0] <= t) { perNote = 1 + rateSd * 1.7 * (rand() + rand() + rand() - 1.5); e++; }
      const rate = info.vibRate * P.vibRate * perNote * (1 + rN[i]) * (0.97 + 0.06 * tr.dyn[i]);
      ph += TAU * rate / RATE;
      vib[i] = env[i] * Math.sin(ph);
    }
  }
  tr.vib = vib; tr.vibEnv = env;
  // ---- breathing: a natural cycle (organic rate), deeper and timed before entries
  const breath = new Float32Array(L);
  {
    const rN = noiseTrack(L, T, rand, 0.12, 0.02, 0.2, 4);
    let ph = rand() * TAU;
    const per = 3.6 + rand() * 0.8;
    for (let i = 0; i < L; i++) {
      ph += TAU / (per * (1 + rN[i]) * (on[i] > 0.5 ? 0.9 : 1.1)) / RATE;
      // inhale ~40 % of the cycle: a skewed sine
      const x = (ph / TAU) % 1;
      breath[i] = (x < 0.4 ? Math.sin(Math.PI * x / 0.4 - Math.PI / 2) : Math.cos(Math.PI * (x - 0.4) / 0.6)) * (on[i] > 0.5 ? 0.7 : 1);
    }
    for (const te of ev?.entries || []) {
      for (let i = Math.max(0, Math.floor((te - 1.5) * RATE)); i < Math.min(L, Math.ceil((te + 1.2) * RATE)); i++) {
        const t = i / RATE;
        const w = bump(t, te - 0.3, 0.6);
        breath[i] = breath[i] * (1 - 0.8 * w) + 1.5 * bump(t, te - 0.25, 0.28) - 0.4 * bump(t, te + 0.5, 0.4);
      }
    }
  }
  tr.breath = breath;
  // ---- head: nods (lift then nod into the entry), answers to the partner's entries, accents
  const nod = new Float32Array(L);
  const addNod = (tc, a) => { for (let i = Math.max(0, Math.floor((tc - 1.2) * RATE)); i < Math.min(L, Math.ceil((tc + 1.2) * RATE)); i++) { const t = i / RATE; nod[i] += a * (bump(t, tc + 0.06, 0.2) - 0.45 * bump(t, tc - 0.38, 0.22)); } };
  for (const te of ev?.entries || []) addNod(te, 3.2 * (0.85 + 0.3 * rand()));
  for (const te of info.partnerEntries || []) addNod(te, 1.2 * (0.7 + 0.6 * rand()));
  // accents: a loud stroke after quieter ones
  for (let i = RATE; i < L; i += 6) if (tr.dyn[i] - tr.dyn[i - RATE / 2] > 0.18 && on[i] > 0.9 && rand() < 0.35) { addNod(i / RATE, 1.1); i += RATE; }
  tr.nod = nod;
  // ---- glances to the partner: before own entries, at the partner's entries, now and then in long rests
  const glance = new Float32Array(L);
  const addGlance = (tPeak, hold, a) => {
    const up = 0.32 + 0.1 * rand(), dn = 0.42 + 0.12 * rand(), t0 = tPeak - up;
    for (let i = Math.max(0, Math.floor(t0 * RATE)); i < Math.min(L, Math.ceil((tPeak + hold + dn) * RATE)); i++) {
      const t = i / RATE;
      const v = a * (t < tPeak ? mjerk((t - t0) / up) : t < tPeak + hold ? 1 : 1 - mjerk((t - tPeak - hold) / dn));
      if (v > glance[i]) glance[i] = v;
    }
  };
  const gf = P.glanceFreq;
  for (const te of ev?.entries || []) if (rand() < 0.9 * gf) addGlance(te - 0.75, 0.45 + 0.3 * rand(), 0.8 + 0.2 * rand());
  for (const te of info.partnerEntries || []) if (rand() < 0.55 * gf) addGlance(te - 0.2, 0.5 + 0.4 * rand(), 0.55 + 0.3 * rand());
  for (const [g0, g1] of tr.restGaps) {
    const a = Math.max(g0, 0) + 1.5, b = Math.min(g1, T) - 1.8;
    for (let t = a + rand() * 3; t < b; t += (4 + 5 * rand()) / Math.max(gf, 0.05)) addGlance(t, 0.6 + 0.8 * rand(), 0.5 + 0.4 * rand());
  }
  tr.glance = glance;
  // ---- lean into loud passages and entries; back a little in rests
  const lean = new Float32Array(L);
  {
    const dl = gaussInPlace(Float32Array.from(tr.dyn), 0.9 * RATE);
    for (let i = 0; i < L; i++) lean[i] = 3.2 * (dl[i] - 0.4) * on[i] - 1.0 * rest[i];
    for (const te of ev?.entries || []) for (let i = Math.max(0, Math.floor((te - 1) * RATE)); i < Math.min(L, Math.ceil((te + 2) * RATE)); i++) lean[i] += 1.4 * bump(i / RATE, te + 0.2, 0.55);
    gaussInPlace(lean, 0.25 * RATE);
  }
  tr.lean = lean;
  // ---- weight shifts: slow moves between seat positions (more in rests), each 1.5 to 2.5 s
  const shiftR = new Float32Array(L), shiftY = new Float32Array(L);
  {
    let t = rand() * 4, r0 = 0, y0 = 0;
    const segs = [];
    while (t < T) {
      const dur = 1.5 + rand();
      const restAt = rest[Math.min(L - 1, Math.floor(t * RATE))];
      const r1 = (rand() * 2 - 1) * (restAt > 0.5 ? 1.6 : 0.9), y1 = (rand() * 2 - 1) * (restAt > 0.5 ? 1.2 : 0.6);
      segs.push([t, dur, r0, r1, y0, y1]); r0 = r1; y0 = y1;
      t += dur + (restAt > 0.5 ? 2.5 + 3 * rand() : 5 + 6 * rand());
    }
    let s = 0, cr = 0, cy = 0;
    for (let i = 0; i < L; i++) {
      const tt = i / RATE;
      while (s < segs.length && segs[s][0] + segs[s][1] <= tt) { cr = segs[s][3]; cy = segs[s][5]; s++; }
      if (s < segs.length && segs[s][0] <= tt) { const g = segs[s], x = mjerk((tt - g[0]) / g[1]); shiftR[i] = g[2] + (g[3] - g[2]) * x; shiftY[i] = g[4] + (g[5] - g[4]) * x; }
      else { shiftR[i] = cr; shiftY[i] = cy; }
    }
  }
  tr.shiftR = shiftR; tr.shiftY = shiftY;
  // ---- head off the chinrest in long rests (chin players), back on well before the entry
  const rel = new Float32Array(L);
  for (const [g0, g1] of tr.restGaps) {
    if (Math.min(g1, T) - Math.max(g0, 0) < 2.6) continue;
    const a0 = g0 + 0.6, b1 = g1 - 0.7;
    for (let i = Math.max(0, Math.floor(a0 * RATE)); i < Math.min(L, Math.ceil(b1 * RATE)); i++) {
      const t = i / RATE;
      rel[i] = Math.min(g0 < -1e8 ? 1 : mjerk((t - a0) / 0.8), g1 > 1e8 ? 1 : 1 - mjerk((t - (b1 - 0.8)) / 0.8));
    }
  }
  tr.rel = rel;
  // ---- instrument gestures: scroll up into entries and loud passages, down at phrase ends; slow drift
  const instLift = noiseTrack(L, T, rand, 0.5, 0.04, 0.35, 5);
  for (const te of ev?.entries || []) for (let i = Math.max(0, Math.floor((te - 1) * RATE)); i < Math.min(L, Math.ceil((te + 2) * RATE)); i++) instLift[i] += 2.2 * bump(i / RATE, te - 0.1, 0.5);
  for (const tx of ev?.exits || []) for (let i = Math.max(0, Math.floor((tx - 1) * RATE)); i < Math.min(L, Math.ceil((tx + 2) * RATE)); i++) instLift[i] -= 2.0 * bump(i / RATE, tx + 0.3, 0.6);
  for (let i = 0; i < L; i++) instLift[i] += 1.4 * (tr.dyn[i] - 0.4) * on[i];
  tr.instLift = instLift;
  // ---- organic body motion (deg): 1/f layers over 0.03-1 Hz (the real players' head sway sits 43 % below 0.1 Hz, 36 %
  // 0.1-0.3 Hz, 19 % 0.3-1 Hz), stronger when loud and in phrases (head speed follows loudness), a little 1-3 Hz nodding
  const mod = gaussInPlace(Float32Array.from(tr.dyn), 1.0 * RATE);
  for (let i = 0; i < L; i++) mod[i] = (0.6 + 0.8 * mod[i]) * (1 - 0.25 * rest[i]);
  const layer = (amp, f0, f1, n) => { const a = noiseTrack(L, T, rand, amp, f0, f1, n); for (let i = 0; i < L; i++) a[i] *= mod[i]; return a; };
  const add = (a, b) => { for (let i = 0; i < L; i++) a[i] += b[i]; return a; };
  const sw = info.cello ? 1.25 : 1.45;
  tr.nTorso = [add(layer(1.6 * sw, 0.03, 0.3, 6), layer(0.8 * sw, 0.3, 1.0, 5)), add(layer(1.1 * sw, 0.03, 0.3, 6), layer(0.55 * sw, 0.3, 1.0, 5)), add(layer(1.5 * sw, 0.03, 0.3, 6), layer(0.75 * sw, 0.3, 1.0, 5))];
  add(tr.nTorso[0], layer(0.45, 1.0, 2.6, 5));
  tr.nHead = [add(layer(1.2, 0.05, 0.9, 7), layer(info.cello ? 1.6 : 1.1, 1.0, 2.8, 6)), layer(1.5, 0.05, 0.8, 7), layer(0.9, 0.05, 0.9, 7)];
  tr.nTilt = noiseTrack(L, T, rand, P.tiltVar, 0.08, 0.6, 5);
  // ---- loop: the last 0.5 s ease into the first sample, so the loop point does not jump
  const all = [tr.u, tr.uS, tr.dyn, tr.on, tr.rest, tr.s, tr.sArm, tr.sp, tr.pos, tr.shift, ...tr.fdn, tr.vib, tr.vibEnv, tr.breath, tr.nod, tr.glance, tr.lean, tr.shiftR, tr.shiftY, tr.rel, tr.instLift, tr.tiltOS];
  const nb = Math.round(0.5 * RATE), iT = Math.floor(T * RATE);
  for (const a of all) {
    for (let k = 0; k <= nb; k++) { const i = iT - nb + k; if (i < 0 || i >= L) continue; const w = mjerk(k / nb); a[i] = a[i] * (1 - w) + a[0] * w; }
    for (let i = iT + 1; i < L; i++) a[i] = a[0];
  }
  return tr;
}

// ---------------------------------------------------------------- the engine
export function createProcPlay(events, userParams = {}) {
  const params = procplayDefaults();
  importInto(params, userParams);
  const T = events?.duration || (events?.frames || 1700) / (events?.fps || 30000 / 1001);
  const players = [];
  const stats = { ms: 0, msAvg: 0, builds: 0, nonFinite: 0 };
  let version = 1;

  // scratch (no allocation per frame)
  const V = []; for (let i = 0; i < 64; i++) V.push(new THREE.Vector3());
  const Q = []; for (let i = 0; i < 24; i++) Q.push(new THREE.Quaternion());
  const M = []; for (let i = 0; i < 10; i++) M.push(new THREE.Matrix4());
  const S1 = new THREE.Vector3(), QI = new THREE.Quaternion(), ONE = new THREE.Vector3(1, 1, 1);
  const UPw = new THREE.Vector3(), FWw = new THREE.Vector3(), LFw = new THREE.Vector3();

  function worldQ(out, obj) { obj.matrixWorld.decompose(S1, out, V[63]); return out; }
  function worldP(out, obj) { return out.setFromMatrixPosition(obj.matrixWorld); }
  function basisQ(out, x, y, z) { M[9].makeBasis(x, y, z); return out.setFromRotationMatrix(M[9]); }
  const SEG = { t: 0 };
  function segDist(p, a, b) {
    const abx = b.x - a.x, aby = b.y - a.y, abz = b.z - a.z;
    const l2 = abx * abx + aby * aby + abz * abz;
    let t = l2 > 1e-12 ? ((p.x - a.x) * abx + (p.y - a.y) * aby + (p.z - a.z) * abz) / l2 : 0;
    t = t < 0 ? 0 : t > 1 ? 1 : t; SEG.t = t;
    const dx = p.x - (a.x + abx * t), dy = p.y - (a.y + aby * t), dz = p.z - (a.z + abz * t);
    return Math.sqrt(dx * dx + dy * dy + dz * dz);
  }
  function setWorldM(obj, Mw) { M[8].copy(obj.parent.matrixWorld).invert().multiply(Mw); M[8].decompose(obj.position, obj.quaternion, S1); }
  function lbs(out, anc) {
    out.set(0, 0, 0);
    const vs = anc.verts;
    for (let i = 0; i < vs.length; i++) { const v = vs[i]; for (let k = 0; k < v.n; k++) out.addScaledVector(V[62].copy(v.loc[k]).applyMatrix4(v.bone[k].matrixWorld), v.w[k]); }
    return out.multiplyScalar(1 / vs.length);
  }
  function lbsVert(out, v) { out.set(0, 0, 0); for (let k = 0; k < v.n; k++) out.addScaledVector(V[62].copy(v.loc[k]).applyMatrix4(v.bone[k].matrixWorld), v.w[k]); return out; }
  function capSD(pl, c, p, nrm) {
    const A = worldP(V[60], c.ba), B = worldP(V[61], c.bb); if (c.shrinkB) B.lerp(A, c.shrinkB);
    const d = segDist(p, A, B);
    if (nrm) { nrm.copy(A).lerp(B, SEG.t).sub(p).multiplyScalar(-1); const l = nrm.length(); if (l > 1e-9) nrm.multiplyScalar(1 / l); else nrm.set(0, 1, 0); }
    return d - c.r * pl.ws;
  }
  function rotateBone(bone, R) {              // world rotation R about the bone's own joint
    const qb = worldQ(Q[20], bone), qp = worldQ(Q[21], bone.parent);
    Q[22].copy(R).multiply(qb);
    bone.quaternion.copy(qp).invert().multiply(Q[22]);
    bone.updateMatrixWorld(true);
  }
  // turn `bone` so that J (moving with it) goes towards T, `share` of the way, at most maxRad
  function aim(bone, J, T, maxRad, share) {
    const piv = worldP(V[50], bone);
    const a = V[51].copy(J).sub(piv), c = V[52].copy(T).sub(piv);
    if (a.lengthSq() < 1e-10 || c.lengthSq() < 1e-10) return 0;
    a.normalize(); c.normalize();
    const ax = V[53].crossVectors(a, c); const sn = ax.length();
    const ang = Math.atan2(sn, a.dot(c));
    if (sn < 1e-9 || ang < 1e-7) return 0;
    const lim = Math.min(ang * share, maxRad);
    rotateBone(bone, Q[19].setFromAxisAngle(ax.multiplyScalar(1 / sn), lim));
    return lim;
  }

  // two-bone IK (arm or leg), allocation free: writes the three bones' local quaternions; returns the elbow (world)
  // soft: near full extension the reach is eased (soft IK) so the elbow does not swing at the singularity: from soft x the
  // arm's length the hand approaches the target asymptotically (it stays short of it by a few mm)
  function twoBone(upper, lower, end, la, lf, W, pole, qT, twist, outWc, soft = 0) {
    const S = worldP(V[20], upper), E0 = worldP(V[21], lower), H0 = worldP(V[22], end);
    const d = V[23].copy(W).sub(S); const dist = d.length(); d.multiplyScalar(1 / Math.max(dist, 1e-6));
    let L = clamp(dist, Math.abs(la - lf) + 1e-3, (la + lf) * 0.999);
    if (soft > 0) { const ds = soft * (la + lf), dm = (la + lf) * 0.995 - ds; if (dist > ds) L = ds + dm * (1 - Math.exp(-(dist - ds) / dm)); }
    const p = V[24].copy(pole); p.addScaledVector(d, -p.dot(d));
    if (p.lengthSq() < 1e-10) p.copy(E0).sub(S).addScaledVector(d, -V[25].copy(E0).sub(S).dot(d));
    p.normalize();
    const a = (la * la - lf * lf + L * L) / (2 * L), h = Math.sqrt(Math.max(la * la - a * a, 0));
    const E = V[25].copy(S).addScaledVector(d, a).addScaledVector(p, h);
    outWc.copy(S).addScaledVector(d, L);
    const qA = worldQ(Q[0], upper), qF = worldQ(Q[1], lower), qP = worldQ(Q[2], upper.parent);
    const u0 = V[26].copy(E0).sub(S).normalize(), u1 = V[27].copy(E).sub(S).normalize();
    const R1 = Q[3].setFromUnitVectors(u0, u1);
    const qA2 = Q[4].copy(R1).multiply(qA);
    const f0 = V[28].copy(H0).sub(E0).normalize().applyQuaternion(R1);
    const f1 = V[29].copy(outWc).sub(E).normalize();
    const R2 = Q[5].setFromUnitVectors(f0, f1);
    const qF2 = Q[6].copy(R2).multiply(R1).multiply(qF);
    if (twist && qT) {                        // part of the hand's twist on the forearm (no candy-wrapper wrist)
      const rel = Q[7].copy(qF2).invert().multiply(qT);
      const ax = twist.axis;
      const proj = rel.x * ax.x + rel.y * ax.y + rel.z * ax.z;
      const tw = Q[8].set(ax.x * proj, ax.y * proj, ax.z * proj, rel.w);
      const l = Math.sqrt(tw.x * tw.x + tw.y * tw.y + tw.z * tw.z + tw.w * tw.w);
      if (l > 1e-6) { tw.x /= l; tw.y /= l; tw.z /= l; tw.w /= l; qF2.multiply(QI.identity().slerp(tw, twist.share)); }
    }
    upper.quaternion.copy(qP).invert().multiply(qA2);
    lower.quaternion.copy(qA2).invert().multiply(qF2);
    if (qT) end.quaternion.copy(qF2).invert().multiply(qT);
    return E;
  }

  // fingers: own FK and CCD on hinge joints (used at attach to fill the angle tables)
  function fingerFK(fz, Hp, Hq, ws) {
    let qp = Hq;
    for (let j = 0; j < 3; j++) {
      const ql = fz.ql[j];
      ql.copy(fz.qb[j]);
      if (j === 0) ql.multiply(Q[9].setFromAxisAngle(fz.abd, fz.abdAng));
      ql.multiply(Q[9].setFromAxisAngle(fz.flex[j], fz.ang[j]));
      if (j === 0) fz.P[0].copy(fz.pos[0]).multiplyScalar(ws).applyQuaternion(Hq).add(Hp);
      fz.W[j].copy(qp).multiply(ql);
      qp = fz.W[j];
      fz.P[j + 1].copy(fz.pos[j + 1]).multiplyScalar(ws).applyQuaternion(qp).add(fz.P[j]);
    }
  }
  function ccdFinger(fz, Hp, Hq, ws, T, seg, t, last, iters) {
    const E = V[30], Pp = V[31], a = V[32], c = V[33], k = V[34], cr = V[35];
    for (let it = 0; it < iters; it++) {
      for (let j = last; j >= 0; j--) {
        fingerFK(fz, Hp, Hq, ws);
        E.copy(fz.P[seg]).lerp(fz.P[seg + 1], t);
        Pp.copy(fz.P[j]);
        const qpar = j === 0 ? Hq : fz.W[j - 1];
        Q[10].copy(qpar).multiply(fz.qb[j]);
        if (j === 0) Q[10].multiply(Q[11].setFromAxisAngle(fz.abd, fz.abdAng));
        k.copy(fz.flex[j]).applyQuaternion(Q[10]);
        a.copy(E).sub(Pp); a.addScaledVector(k, -a.dot(k));
        c.copy(T).sub(Pp); c.addScaledVector(k, -c.dot(k));
        if (a.lengthSq() > 1e-10 && c.lengthSq() > 1e-10) fz.ang[j] = clamp(fz.ang[j] + Math.atan2(cr.crossVectors(a, c).dot(k), a.dot(c)), fz.lim[j][0], fz.lim[j][1]);
        if (j === 0) {
          fingerFK(fz, Hp, Hq, ws); E.copy(fz.P[seg]).lerp(fz.P[seg + 1], t);
          k.copy(fz.abd).applyQuaternion(Q[12].copy(Hq).multiply(fz.qb[0]));
          a.copy(E).sub(Pp); a.addScaledVector(k, -a.dot(k));
          c.copy(T).sub(Pp); c.addScaledVector(k, -c.dot(k));
          if (a.lengthSq() > 1e-10 && c.lengthSq() > 1e-10) fz.abdAng = clamp(fz.abdAng + 0.7 * Math.atan2(cr.crossVectors(a, c).dot(k), a.dot(c)), fz.abdLim[0], fz.abdLim[1]);
        }
      }
    }
    fingerFK(fz, Hp, Hq, ws);
    return E.copy(fz.P[seg]).lerp(fz.P[seg + 1], t).distanceTo(T);
  }
  // write a finger from 4 angles (3 flexions + abduction) into its bones' local quaternions
  function writeFingerAngles(fz, a0, a1, a2, ab) {
    for (let j = 0; j < 3; j++) {
      const q = fz.bones[j].quaternion.copy(fz.qb[j]);
      if (j === 0) q.multiply(Q[13].setFromAxisAngle(fz.abd, ab));
      q.multiply(Q[13].setFromAxisAngle(fz.flex[j], j === 0 ? a0 : j === 1 ? a1 : a2));
    }
  }

  // ---------------------------------------------------------------- instrument geometry helpers (canonical = mesh space)
  function stringPoint(out, pl, s, y) {
    const S = pl.inst.strings, i0 = clamp(Math.floor(s), 0, 3), i1 = Math.min(i0 + 1, 3), f = clamp(s - i0, 0, 1);
    const t0 = (y - pl.inst.I.markers.nut[1]) / (pl.inst.I.markers.bridge_top[1] - pl.inst.I.markers.nut[1]);
    const a = V[40].copy(S[i0].N).lerp(S[i0].B, t0), c = V[41].copy(S[i1].N).lerp(S[i1].B, t0);
    return out.copy(a).lerp(c, f);
  }
  const NK = { hwN: 0, hwF: 0, lo: 0, hi: 0 };
  function neckAt(pl, y) {
    const nk = pl.inst.neck, k = clamp((nk[0].y - y) / (nk[0].y - nk[nk.length - 1].y) * (nk.length - 1), 0, nk.length - 1);
    const i = Math.floor(k), j = Math.min(i + 1, nk.length - 1), f = k - i, A = nk[i], B = nk[j];
    NK.hwN = A.hwN + (B.hwN - A.hwN) * f; NK.hwF = A.hwF + (B.hwF - A.hwF) * f; NK.lo = A.lo + (B.lo - A.lo) * f; NK.hi = A.hi + (B.hi - A.hi) * f;
    return NK;
  }
  // direction of string level s (fractional: interpolated between the strings, so crossings are continuous), canonical
  function stringDir(out, pl, s) {
    const S = pl.inst.strings, sc = clamp(s, 0, 3), i0 = Math.min(sc | 0, 2), f = sc - i0;
    const ax = S[i0].B.x - S[i0].N.x, ay = S[i0].B.y - S[i0].N.y, az = S[i0].B.z - S[i0].N.z;
    const bx = S[i0 + 1].B.x - S[i0 + 1].N.x, by = S[i0 + 1].B.y - S[i0 + 1].N.y, bz = S[i0 + 1].B.z - S[i0 + 1].N.z;
    return out.set(ax + (bx - ax) * f, ay + (by - ay) * f, az + (bz - az) * f).normalize();
  }
  function tiltOf(pl, s) { const Tt = pl.inst.tilt, i = clamp(Math.floor(s), 0, 2), f = clamp(s - i, 0, 1); return Tt[i] + (Tt[i + 1] - Tt[i]) * f; }
  const alongOfSemi = (pl, n) => pl.inst.I.markers.nut[1] - pl.inst.strLen * (1 - Math.pow(2, -n / 12));
  function instMesh(out, pl) { return out.multiplyMatrices(pl.b.instrument.matrixWorld, pl.inst.rel); }

  // the bow on the string: hair at fraction u on string level s at the sounding point sp; bow BONE world matrix
  function lockedBow(pl, Mi, s, u, sp, tiltDeg, skewDeg, lift, out) {
    const ws = pl.ws, I = pl.inst;
    const by = I.I.markers.bridge_top[1];
    const y = by + sp * (I.yFbEnd - by);
    const c = stringPoint(V[0], pl, s, y);
    const t = stringDir(V[1], pl, s);
    const xp = V[2].set(1, 0, 0); xp.addScaledVector(t, -xp.dot(t)).normalize();
    const nc = V[3].crossVectors(t, xp);
    const th = (tiltOf(pl, s) + tiltDeg) * D2R;
    const a = V[4].copy(xp).multiplyScalar(I.d * Math.cos(th)).addScaledVector(nc, Math.sin(th)).normalize();
    const np = V[5].copy(nc).addScaledVector(a, -nc.dot(a)).normalize();
    if (skewDeg) { Q[0].setFromAxisAngle(np, skewDeg * D2R); a.applyQuaternion(Q[0]); }
    const tilt = pl.kp.bow.stickTilt * D2R;
    const ub = V[6].copy(np).multiplyScalar(Math.cos(tilt)).addScaledVector(t, -Math.sin(tilt)).normalize();
    Mi.decompose(V[7], Q[1], V[8]);
    const npw = V[10].copy(np).applyQuaternion(Q[1]);
    const cw = V[9].copy(c).applyMatrix4(Mi).addScaledVector(npw, (0.0004 + lift) * ws);
    a.applyQuaternion(Q[1]); ub.applyQuaternion(Q[1]);
    const zb = V[11].copy(a).negate();
    const xb = V[12].crossVectors(ub, zb);
    const qb = basisQ(Q[2], xb, ub, zb);
    const hp = V[13].copy(pl.bow.hairFrog).lerp(pl.bow.hairTip, u).multiplyScalar(ws).applyQuaternion(qb);
    const O = V[14].copy(cw).sub(hp);
    M[1].compose(O, qb, V[15].set(ws, ws, ws));
    pl.cur.np.copy(npw); pl.cur.contact.copy(cw);
    return out.multiplyMatrices(M[1], pl.bow.relInv);
  }

  // ---------------------------------------------------------------- attach (once per player: base pose, holds, tables)
  function attach(name, root, opts = {}) {
    const kind = opts.instrument, I = INSTRUMENTS[kind], kp0 = PP_KINDS[kind];
    // per-player adjustments of the kind's hold (procplay_rigs.js PP_PLAYERS: e.g. a desk partner's head in the bow's way)
    const pov = PP_PLAYERS[name] || {};
    const kp = kp0 ? { ...kp0, hold: { ...kp0.hold, ...(pov.hold || {}) } } : null;
    if (!I || !kp) return null;
    let rig = null;
    root.traverse((o) => { if (!rig && o.isBone) for (const r of Object.values(RIGS)) if (r.match.test(o.name)) rig = r; });
    if (!rig) { console.warn('procplay: no rig matches', name); return null; }
    const byName = {};
    root.traverse((o) => { const k = o.name.replace(rig.strip, ''); if (!byName[k]) byName[k] = o; });
    const b = {};
    for (const [k, n] of Object.entries(rig.bones)) { b[k] = byName[n]; if (!b[k]) { console.warn('procplay: bone missing', name, n); return null; } }
    let body = null;
    root.traverse((o) => { if (o.isSkinnedMesh && o.layers.mask === 1 && !o.userData.lookShell && (!body || o.geometry.attributes.position.count > body.geometry.attributes.position.count)) body = o; });
    if (!body) return null;
    const bonesAll = []; root.traverse((o) => { if (o.isBone && o !== b.instrument && o !== b.bow) bonesAll.push(o); });

    // ---- base pose: the clip's average (quaternions per bone, hips position), and its slow chest / head motion
    root.updateMatrixWorld(true);
    const ws = new THREE.Vector3().setFromMatrixColumn(root.matrixWorld, 0).length();
    const sk = body.skeleton;
    const bindW = new Map();
    const bindOf = (bone) => {
      if (bindW.has(bone)) return bindW.get(bone);
      const i = sk.bones.indexOf(bone);
      const m = i >= 0 ? new THREE.Matrix4().copy(sk.boneInverses[i]).invert() : new THREE.Matrix4().copy(bindOf(bone.parent)).multiply(new THREE.Matrix4().compose(bone.position, bone.quaternion, bone.scale));
      bindW.set(bone, m); return m;
    };
    const bp = (bone) => new THREE.Vector3().setFromMatrixPosition(bindOf(bone));
    const bq = (bone) => { const q = new THREE.Quaternion(); bindOf(bone).decompose(new THREE.Vector3(), q, new THREE.Vector3()); return q; };
    const chestLeft = bp(b.armL).sub(bp(b.armR)).normalize();
    const chestUp = bp(b.neck).sub(bp(b.spine1)); chestUp.addScaledVector(chestLeft, -chestUp.dot(chestLeft)).normalize();
    const chestFwd = new THREE.Vector3().crossVectors(chestLeft, chestUp);
    const qChestF = bq(b.chest).invert().multiply(basisQ(new THREE.Quaternion(), chestLeft, chestUp, chestFwd));
    const qHeadF = bq(b.head).invert();
    const rootQ = new THREE.Quaternion(); root.matrixWorld.decompose(new THREE.Vector3(), rootQ, new THREE.Vector3());
    const rootQi = rootQ.clone().invert();
    const base = new Map();
    const capSway = { chest: null, head: null };
    const nB = bonesAll.length;
    if (opts.sample && opts.duration > 1) {
      const K = Math.max(60, Math.round(opts.duration * 4)), dtS = opts.duration / K;
      const acc = bonesAll.map(() => new THREE.Vector4()), first = bonesAll.map(() => null);
      const hipsP = new THREE.Vector3();
      const qc = new Float32Array(K * 4), qh = new Float32Array(K * 4);
      const tq = new THREE.Quaternion(), tq2 = new THREE.Quaternion();
      const pruns = events?.players?.[name]?.runs || [];
      const playing = (t) => !pruns.length || pruns.some(([a, c]) => t >= a && t <= c);
      let nAvg = 0;
      for (let k = 0; k < K; k++) {
        opts.sample(k * dtS);
        root.updateMatrixWorld(true);
        if (playing(k * dtS)) {
          nAvg++;
          for (let i = 0; i < nB; i++) {
            const q = bonesAll[i].quaternion;
            if (!first[i]) first[i] = q.clone();
            const s = first[i].dot(q) < 0 ? -1 : 1;
            acc[i].x += s * q.x; acc[i].y += s * q.y; acc[i].z += s * q.z; acc[i].w += s * q.w;
          }
          hipsP.add(b.hips.position);
        }
        // chest (anatomical) and head (relative to the chest) in the character frame
        worldQ(tq, b.chest).multiply(qChestF); tq.premultiply(rootQi);
        qc.set([tq.x, tq.y, tq.z, tq.w], k * 4);
        worldQ(tq2, b.head).multiply(qHeadF); tq2.premultiply(rootQi);
        tq.invert().multiply(tq2);
        qh.set([tq.x, tq.y, tq.z, tq.w], k * 4);
      }
      for (let i = 0; i < nB; i++) { const a = acc[i]; base.set(bonesAll[i], new THREE.Quaternion(a.x, a.y, a.z, a.w).normalize()); }
      base.hips = hipsP.multiplyScalar(1 / Math.max(nAvg, 1));
      // slow motion: rotation vectors relative to the average, smoothed (sigma 0.7 s, wrapped), resampled to RATE
      const sway = (qs) => {
        const avg = new THREE.Vector4(); const q0 = new THREE.Quaternion(qs[0], qs[1], qs[2], qs[3]);
        for (let k = 0; k < K; k++) { const s = q0.x * qs[k * 4] + q0.y * qs[k * 4 + 1] + q0.z * qs[k * 4 + 2] + q0.w * qs[k * 4 + 3] < 0 ? -1 : 1; avg.x += s * qs[k * 4]; avg.y += s * qs[k * 4 + 1]; avg.z += s * qs[k * 4 + 2]; avg.w += s * qs[k * 4 + 3]; }
        const qa = new THREE.Quaternion(avg.x, avg.y, avg.z, avg.w).normalize().invert();
        const rv = [new Float32Array(K), new Float32Array(K), new Float32Array(K)];
        const q = new THREE.Quaternion();
        for (let k = 0; k < K; k++) {
          q.set(qs[k * 4], qs[k * 4 + 1], qs[k * 4 + 2], qs[k * 4 + 3]).premultiply(qa);
          if (q.w < 0) { q.x = -q.x; q.y = -q.y; q.z = -q.z; q.w = -q.w; }
          const ang = 2 * Math.acos(clamp(q.w, -1, 1)), sn = Math.sqrt(Math.max(1 - q.w * q.w, 1e-12));
          rv[0][k] = q.x / sn * ang; rv[1][k] = q.y / sn * ang; rv[2][k] = q.z / sn * ang;
        }
        const sig = 0.35 / dtS, r = Math.ceil(sig * 3);
        const L = Math.ceil(T * RATE) + 2;
        return rv.map((a) => {
          const sm = new Float32Array(K);
          for (let k = 0; k < K; k++) { let s = 0, w = 0; for (let j = -r; j <= r; j++) { const g = Math.exp(-0.5 * (j / sig) ** 2); s += g * a[((k + j) % K + K) % K]; w += g; } sm[k] = s / w; }
          const out = new Float32Array(L);
          for (let i = 0; i < L; i++) { const x = clamp((i / RATE) / dtS, 0, K - 1), j = Math.min(Math.floor(x), K - 2), f = x - j; out[i] = sm[j] + (sm[j + 1] - sm[j]) * f; }
          return out;
        });
      };
      capSway.chest = sway(qc); capSway.head = sway(qh);
    } else {
      for (const bone of bonesAll) base.set(bone, bone.quaternion.clone());
      base.hips = b.hips.position.clone();
    }
    const applyBase = () => { for (const [bone, q] of base) bone.quaternion.copy(q); b.hips.position.copy(base.hips); };
    applyBase();
    root.updateMatrixWorld(true);
    UPw.setFromMatrixColumn(root.matrixWorld, 1).normalize(); FWw.setFromMatrixColumn(root.matrixWorld, 2).normalize(); LFw.setFromMatrixColumn(root.matrixWorld, 0).normalize();

    // ---- skin anchors, capsules, skin samples (as the corrector, corrector_rigs.js rules)
    const pos = body.geometry.attributes.position, nor = body.geometry.attributes.normal;
    const si = body.geometry.attributes.skinIndex, sw = body.geometry.attributes.skinWeight;
    const boneIndex = (bone) => sk.bones.indexOf(bone);
    const tv = new THREE.Vector3(), tn = new THREE.Vector3();
    const skinV = (i) => {
      tv.fromBufferAttribute(pos, i);
      const v = { n: 0, w: [], bone: [], loc: [] };
      for (let k = 0; k < 4; k++) {
        const w = sw.getComponent(i, k); if (w <= 0) continue;
        const bi = si.getComponent(i, k);
        v.w.push(w); v.bone.push(sk.bones[bi]); v.loc.push(tv.clone().applyMatrix4(body.bindMatrix).applyMatrix4(sk.boneInverses[bi])); v.n++;
      }
      const s = v.w.reduce((x, c) => x + c, 0); v.w = v.w.map((w) => w / s);
      return v;
    };
    const anchors = {};
    for (const [an, A] of Object.entries(rig.anchors)) {
      const ref = bp(b[A.ref]);
      const nrm = new THREE.Vector3(...A.nrm).normalize();
      const ids = A.bones.map((k) => boneIndex(b[k])).filter((i) => i >= 0);
      const cand = [];
      for (let i = 0; i < pos.count; i++) {
        tv.fromBufferAttribute(pos, i);
        const dx = tv.x - ref.x, dy = tv.y - ref.y, dz = tv.z - ref.z;
        if (dx < A.lat[0] || dx > A.lat[1] || dy < A.up[0] || dy > A.up[1] || dz < A.fwd[0] || dz > A.fwd[1]) continue;
        if (nor) { tn.fromBufferAttribute(nor, i); if (tn.dot(nrm) < A.minDot) continue; }
        let wsum = 0; for (let k = 0; k < 4; k++) if (ids.includes(si.getComponent(i, k))) wsum += sw.getComponent(i, k);
        if (wsum < 0.5) continue;
        cand.push(i);
      }
      let pick = cand;
      if (cand.length > A.k) {
        const Pp = (i) => tv.fromBufferAttribute(pos, i).clone();
        if (A.pick === 'centre') { const c = new THREE.Vector3(); for (const i of cand) c.add(Pp(i)); c.multiplyScalar(1 / cand.length); pick = cand.slice().sort((x, y) => Pp(x).distanceTo(c) - Pp(y).distanceTo(c)).slice(0, A.k); }
        else { const key = { up: (p) => p.y, fwd: (p) => p.z, lat: (p) => p.x, '-lat': (p) => -p.x }[A.pick] || ((p) => p.y); pick = cand.slice().sort((x, y) => key(Pp(y)) - key(Pp(x))).slice(0, A.k); }
      }
      const verts = pick.map(skinV);
      if (!verts.length) { const c = ref.clone().add(new THREE.Vector3((A.lat[0] + A.lat[1]) / 2, (A.up[0] + A.up[1]) / 2, (A.fwd[0] + A.fwd[1]) / 2)); verts.push({ n: 1, w: [1], bone: [b[A.ref]], loc: [c.applyMatrix4(new THREE.Matrix4().copy(bindOf(b[A.ref])).invert())] }); }
      const bindPos = new THREE.Vector3(); for (const i of pick) bindPos.add(tv.fromBufferAttribute(pos, i)); if (pick.length) bindPos.multiplyScalar(1 / pick.length);
      anchors[an] = { verts, n: cand.length, bindPos };
    }
    const capsules = {};
    for (const [cn, C] of Object.entries(rig.capsules)) {
      const A = bp(b[C.a]), B = bp(b[C.b]); if (C.shrinkB) B.lerp(A, C.shrinkB);
      const ids = C.bones.map((k) => boneIndex(b[k])).filter((i) => i >= 0);
      const ds = [];
      for (let i = 0; i < pos.count; i += 2) {
        let wsum = 0; for (let k = 0; k < 4; k++) if (ids.includes(si.getComponent(i, k))) wsum += sw.getComponent(i, k);
        if (wsum < 0.6) continue;
        ds.push(segDist(tv.fromBufferAttribute(pos, i), A, B));
      }
      ds.sort((x, y) => x - y);
      capsules[cn] = { ba: b[C.a], bb: b[C.b], shrinkB: C.shrinkB || 0, r: ds.length ? ds[Math.floor(ds.length * C.pct)] : 0.04 };
    }

    // ---- hands and fingers
    const hands = {};
    for (const side of ['L', 'R']) {
      const hb = side === 'L' ? b.handL : b.handR;
      const ch = {}; for (const [fn, names] of Object.entries(rig.fingers[side])) { ch[fn] = names.map((n) => byName[n]); if (ch[fn].some((x) => !x)) { console.warn('procplay: finger missing', name, fn); return null; } }
      const H = bp(hb), I1 = bp(ch.index[0]), M1 = bp(ch.middle[0]), P1 = bp(ch.pinky[0]);
      const f = M1.clone().sub(H).normalize();
      const a = I1.clone().sub(P1); a.addScaledVector(f, -a.dot(f)).normalize();
      const p = side === 'L' ? new THREE.Vector3().crossVectors(f, a) : new THREE.Vector3().crossVectors(a, f);
      const qHandF = bq(hb).invert().multiply(basisQ(new THREE.Quaternion(), f, a, new THREE.Vector3().crossVectors(f, a)));
      const fingers = {};
      for (const [fn, chain] of Object.entries(ch)) {
        const thumb = fn === 'thumb';
        const J = chain.map((x) => bp(x)), qbw = chain.map((x) => bq(x)), qpar = bq(chain[0].parent);
        const fz = { name: fn, bones: chain, pos: chain.map((x) => x.position.clone()), qb: [], flex: [], abd: null, ang: [0, 0, 0], abdAng: 0,
          P: [0, 1, 2, 3].map(() => new THREE.Vector3()), W: [0, 1, 2].map(() => new THREE.Quaternion()), ql: [0, 1, 2].map(() => new THREE.Quaternion()) };
        const curl = thumb ? p.clone().multiplyScalar(0.55).addScaledVector(a, -0.85).normalize() : p;
        for (let j = 0; j < 3; j++) {
          fz.qb.push((j === 0 ? qpar : qbw[j - 1]).clone().invert().multiply(qbw[j]));
          const dir = J[j + 1].clone().sub(J[j]).normalize();
          fz.flex.push(new THREE.Vector3().crossVectors(dir, curl).normalize().applyQuaternion(qbw[j].clone().invert()));
          if (j === 0) fz.abd = (thumb ? new THREE.Vector3().crossVectors(dir, new THREE.Vector3().crossVectors(dir, curl)).normalize() : p.clone()).applyQuaternion(qbw[0].clone().invert());
        }
        fz.lim = thumb ? [[-0.5, 1.1], [-0.25, 1.1], [-0.2, 1.4]] : [[-0.25, 1.65], [0.0, 1.95], [0.0, 1.45]];
        fz.abdLim = thumb ? [-0.9, 0.9] : [-0.3, 0.3];
        fingers[fn] = fz;
      }
      const fore = side === 'L' ? b.foreL : b.foreR;
      hands[side] = { hand: hb, fore, arm: side === 'L' ? b.armL : b.armR, qHandF, fingers, list: ['index', 'middle', 'ring', 'pinky', 'thumb'].map((n) => fingers[n]),
        iPos: ch.index[0].position.clone(), mPos: ch.middle[0].position.clone(), la: fore.position.length() * ws, lf: hb.position.length() * ws,
        twist: { axis: hb.position.clone().normalize(), share: 0.5 }, thumbLen: fingers.thumb.pos[1].length() + fingers.thumb.pos[2].length() + fingers.thumb.pos[3].length(),
        W: new THREE.Vector3(), qT: new THREE.Quaternion(), wc: new THREE.Vector3(), pole: new THREE.Vector3() };
    }

    // ---- instrument and bow
    const meshOf = (bone) => { let m = null; bone.traverse((o) => { if (o.isMesh && o.layers.mask === 1 && (!m || o.geometry.attributes.position.count > m.geometry.attributes.position.count)) m = o; }); return m; };
    const instM = meshOf(b.instrument), bowM = meshOf(b.bow);
    if (!instM || !bowM) return null;
    const relI = new THREE.Matrix4().copy(b.instrument.matrixWorld).invert().multiply(instM.matrixWorld);
    const relB = new THREE.Matrix4().copy(b.bow.matrixWorld).invert().multiply(bowM.matrixWorld);
    { const sc = new THREE.Vector3(), q = new THREE.Quaternion(), t = new THREE.Vector3(); relI.decompose(t, q, sc); relI.compose(t, q, ONE); relB.decompose(t, q, sc); relB.compose(t, q, ONE); }
    const g = (p) => new THREE.Vector3(p[0], p[2], -p[1]);
    const mk = {}; for (const [k, p] of Object.entries(I.markers)) mk[k] = g(p);
    const st = I.strings, mm = 1e-3, bridge = I.markers.bridge_top, nut = I.markers.nut;
    const strings = [];
    for (let i = 0; i < 4; i++) {
      const xb = (i - 1.5) * st.bridgeSp, xn = (i - 1.5) * st.nutSp;
      const zb = bridge[2] - (st.bridgeR - Math.sqrt(st.bridgeR ** 2 - xb ** 2)) * mm + 0.0004;
      const zn = nut[2] - (st.fbR - Math.sqrt(st.fbR ** 2 - xn ** 2)) * mm + 0.0006;
      strings.push({ B: g([xb * mm, bridge[1], zb]), N: g([xn * mm, nut[1], zn]) });
    }
    const yFbEnd = nut[1] - st.fbLen * mm, strLen = nut[1] - bridge[1];
    const sScale = kind === 'cello' ? 755 / 355 : kind === 'viola' ? 410 / 355 : 1;
    const neckLen = kind === 'cello' ? 0.28 : 0.13 * sScale;
    const hf = buildHF(b.instrument, instM, kind === 'cello' ? 0.008 : 0.004);
    const neck = [];
    for (let k = 0; k <= 8; k++) {
      const y = nut[1] - 0.9 * neckLen * k / 8;
      const iz = Math.floor((-y - hf.z0) / hf.cell);
      let xn = 0, xf = 0, lo = 1, hi = -1;
      for (let ix = 0; ix < hf.nx; ix++) {
        const x = hf.x0 + (ix + 0.5) * hf.cell; if (Math.abs(x) > 0.05 * sScale) continue;
        const i = iz * hf.nx + ix; if (!(hf.lo[i] < 1e8)) continue;
        xn = Math.min(xn, x - 0.5 * hf.cell); xf = Math.max(xf, x + 0.5 * hf.cell); lo = Math.min(lo, hf.lo[i]); hi = Math.max(hi, hf.hi[i]);
      }
      neck.push({ y, hwN: -xn || 0.011 * sScale, hwF: xf || 0.012 * sScale, lo: lo < 1 ? lo : -0.01, hi: hi > -1 ? hi : 0.012 });
    }
    // body ellipsoid (canonical): across, through the plates, along (the body only, not the neck)
    const ell = (() => {
      const yHeelB = nut[1] - neckLen;
      let xm = 0, lo = 1e9, hi = -1e9, zmin = 1e9, zmax = -1e9;
      for (let iz = 0; iz < hf.nz; iz++) for (let ix = 0; ix < hf.nx; ix++) {
        const k = iz * hf.nx + ix; if (!(hf.lo[k] < 1e8)) continue;
        const z = hf.z0 + (iz + 0.5) * hf.cell; if (-z > yHeelB) continue;
        const x = hf.x0 + (ix + 0.5) * hf.cell;
        xm = Math.max(xm, Math.abs(x)); lo = Math.min(lo, hf.lo[k]); hi = Math.max(hi, hf.hi[k]); zmin = Math.min(zmin, z); zmax = Math.max(zmax, z);
      }
      return { c: [0, (lo + hi) / 2, (zmin + zmax) / 2], r: [xm * 0.92, Math.max((hi - lo) / 2, 0.02), (zmax - zmin) / 2 * 0.95] };
    })();
    const backPts = [mk.shoulder || mk.end, ...(mk.shoulder ? [g([0.03, 0.03, I.markers.shoulder[2] * 0.9]), g([-0.03, 0.03, I.markers.shoulder[2] * 0.9]), g([0, 0.075, I.markers.shoulder[2]])] : [])];
    const backAt = [];
    if (kind === 'cello') {
      const gp = instM.geometry.attributes.position;
      for (let k = 0; k <= 30; k++) {
        const x = -0.15 + k * 0.01; let lo = 0;
        for (let i = 0; i < gp.count; i++) { tv.fromBufferAttribute(gp, i); if (Math.abs(tv.x - x) < 0.008 && Math.abs(-tv.z - I.markers.chest[1]) < 0.02) lo = Math.min(lo, tv.y); }
        backAt.push(lo || mk.chest.y);
      }
    }
    // skin samples near the instrument (for the calibration push)
    const near = [];
    {
      const clavA = anchors.clavL.bindPos, jawA = anchors.jawL.bindPos;
      const keys = kind === 'cello' ? ['thighL', 'thighR', 'kneeL', 'kneeR'] : ['head', 'neck', 'chest', 'spine1', 'clavL'];
      const ids = keys.map((k) => boneIndex(b[k]));
      const cells = new Map();
      for (let i = 0; i < pos.count; i++) {
        let best = -1, bw = 0;
        for (let k = 0; k < 4; k++) { const j = ids.indexOf(si.getComponent(i, k)); if (j >= 0 && sw.getComponent(i, k) > bw) { bw = sw.getComponent(i, k); best = j; } }
        if (best < 0 || bw < 0.5) continue;
        tv.fromBufferAttribute(pos, i).applyMatrix4(body.bindMatrix);
        const tag = keys[best];
        if (kind !== 'cello') { if (tag === 'head' && tv.distanceTo(jawA) > 0.075) continue; if (['chest', 'spine1', 'clavL'].includes(tag) && tv.distanceTo(clavA) > 0.15) continue; }
        else {
          const cn = /L$/.test(tag) ? 'thighL' : 'thighR', C = capsules[cn];
          if (segDist(tv, bp(C.ba), bp(C.bb)) > 1.25 * C.r) continue;       // not the skirt
        }
        const key = `${Math.floor(tv.x / 0.02)},${Math.floor(tv.y / 0.02)},${Math.floor(tv.z / 0.02)}`;
        if (!cells.has(key)) cells.set(key, { i, tag });
      }
      for (const { i, tag } of cells.values()) { const v = skinV(i); v.tag = tag; near.push(v); }
    }
    const bw = I.bow;
    const bow = { hairFrog: g(bw.hairFrog), hairTip: g(bw.hairTip), tip: g(bw.tip), stickY: bw.stickZ };
    bow.hairLen = bow.hairFrog.distanceTo(bow.hairTip);

    const pl = {
      name, kind, kp, group: kp.group, root, b, ws, body, anchors, capsules, hands, qChestF, qHeadF, near, nearW: near.map(() => new THREE.Vector3()),
      inst: { rel: relI, relInv: relI.clone().invert(), mk, strings, neck, ell, yFbEnd, strLen, backPts, backAt, I, hf, d: kind === 'cello' ? 1 : -1, tilt: I.tilt },
      bow: { rel: relB, relInv: relB.clone().invert(), ...bow },
      ev: events?.players?.[name] || null, seed: players.length + 1, base, capSway, bonesAll, baseList: [...base.entries()],
      hold: {}, tr: null, pv: -1, P: null,
      cur: { np: new THREE.Vector3(), contact: new THREE.Vector3(), u: 0, s: 0, sp: 0, pos: 0, on: 0, rest: 0 },
      out: { Mb: new THREE.Matrix4(), Mi: new THREE.Matrix4(), Mr: new THREE.Matrix4(), Ms: new THREE.Matrix4(), Ws: new THREE.Vector3(), Minv: new THREE.Matrix4(), Mt: new THREE.Matrix4() },
    };
    resolve(pl);
    uprightPosture(pl, pl.P.posture);
    calibrate(pl);
    // layer axes: the character's axes in each animated bone's local frame (calibrated base pose), for rotations about them
    pl.axes = new Map();
    const qw = new THREE.Quaternion();
    for (const k of ['spine', 'spine1', 'chest', 'neck', 'head', 'clavL', 'clavR']) {
      const bone = b[k];
      worldQ(qw, bone); const inv = qw.clone().invert();
      pl.axes.set(k, [LFw.clone().applyQuaternion(inv), UPw.clone().applyQuaternion(inv), FWw.clone().applyQuaternion(inv)]);
    }
    players.push(pl);
    // partner entries for the cues (all players attached so far)
    for (const p of players) p.pv = -1;
    return pl;
  }

  function resolve(pl) { pl.P = { ...params, ...(params.players[pl.name] || {}) }; return pl.P; }

  // ---------------------------------------------------------------- calibration of the holds (on the base pose)
  const cF = new THREE.Vector3(), cL = new THREE.Vector3(), cU = new THREE.Vector3(), nrm = new THREE.Vector3();
  function chestFrame(pl, out) { return worldQ(out, pl.b.chest).multiply(pl.qChestF); }
  function headPrefer(pl, H) {
    const b = pl.b;
    const qd = chestFrame(pl, Q[0]);
    qd.multiply(Q[1].setFromAxisAngle(V[0].set(0, 1, 0), H.headTurn * D2R));
    qd.multiply(Q[1].setFromAxisAngle(V[0].set(1, 0, 0), H.headNod * D2R));
    qd.multiply(Q[1].setFromAxisAngle(V[0].set(0, 0, 1), -H.headTilt * D2R));
    for (let pass = 0; pass < 2; pass++) {
      const qh = worldQ(Q[2], b.head).multiply(pl.qHeadF);
      const R = Q[3].copy(qd).multiply(qh.invert());
      rotateBone(pass ? b.head : b.neck, QI.identity().slerp(R, pass ? 1 : 0.35));
    }
  }
  function chinInstrument(pl, H, outMesh) {
    const b = pl.b, ws = pl.ws;
    const qc = chestFrame(pl, Q[0]);
    cF.set(0, 0, 1).applyQuaternion(qc);
    const fh = V[0].copy(cF).addScaledVector(UPw, -cF.dot(UPw)); if (fh.lengthSq() < 1e-6) fh.copy(FWw); fh.normalize();
    const lh = V[1].crossVectors(UPw, fh);
    const pitch = Math.asin(clamp(cF.dot(UPw), -1, 1));
    const az = H.instAz * D2R, el = H.instEl * D2R + 0.2 * pitch;
    const a = V[2].copy(fh).multiplyScalar(Math.cos(az)).addScaledVector(lh, Math.sin(az)).normalize();
    a.multiplyScalar(Math.cos(el)).addScaledVector(UPw, Math.sin(el)).normalize();
    const n0 = V[3].copy(UPw).addScaledVector(a, -UPw.dot(a)).normalize();
    const x0 = V[4].crossVectors(a, n0);
    const r = H.instRoll * D2R;
    const n = V[5].copy(n0).multiplyScalar(Math.cos(r)).addScaledVector(x0, Math.sin(r)).normalize();
    const x = V[6].crossVectors(a, n), z = V[7].copy(a).negate();
    const qm = basisQ(Q[1], x, n, z);
    const clav = lbs(V[8], pl.anchors.clavL);
    const shoulder = V[9].copy(pl.inst.mk.shoulder).multiplyScalar(ws).applyQuaternion(qm);
    const O = V[10].copy(clav).sub(shoulder).addScaledVector(n, H.shoulderHeight * ws);
    for (let it = 0; it < 2; it++) {
      const endP = V[11].copy(pl.inst.mk.end).multiplyScalar(ws).applyQuaternion(qm).add(O);
      const sd = capSD(pl, pl.capsules.neck, endP, nrm);
      nrm.addScaledVector(UPw, -nrm.dot(UPw)); if (nrm.lengthSq() > 1e-8) nrm.normalize();
      O.addScaledVector(nrm, clamp(H.endGap * ws - sd, -0.05, 0.05));
      let minSd = 1e9;
      for (const bpt of pl.inst.backPts) minSd = Math.min(minSd, capSD(pl, pl.capsules.clavL, V[12].copy(bpt).multiplyScalar(ws).applyQuaternion(qm).add(O)));
      O.addScaledVector(n, clamp(H.shoulderHeight * ws - minSd, -0.04, 0.04));
    }
    return outMesh.compose(O, qm, V[13].set(ws, ws, ws));
  }
  // skin samples inside the instrument's height field push it out (soft choice of the way out, 4-norm); Mi = mesh world
  function skinPush(pl, Mi, iters) {
    const near = pl.near, W = pl.nearW, h = pl.inst.hf;
    for (let i = 0; i < near.length; i++) lbsVert(W[i], near[i]);
    const Minv = M[3], c = V[26], t = V[27];
    for (let it = 0; it < iters; it++) {
      Minv.copy(Mi).invert();
      let xp = 0, xn = 0, yp = 0, yn = 0, zp = 0, zn = 0;
      const tau = 0.003;
      for (let i = 0; i < near.length; i++) {
        c.copy(W[i]).applyMatrix4(Minv);
        const ix = Math.floor((c.x - h.x0) / h.cell), iz = Math.floor((c.z - h.z0) / h.cell);
        if (ix < 1 || iz < 1 || ix >= h.nx - 1 || iz >= h.nz - 1) continue;
        const k = iz * h.nx + ix, lo = h.lo[k], hi = h.hi[k];
        if (!(c.y > lo && c.y < hi)) continue;
        const dl = c.y - lo, dh = hi - c.y, de = h.ed[k];
        if (near[i].tag === 'head') { yn += dh ** 4; continue; }
        const m = Math.min(dl, dh, de);
        let wl = Math.exp((m - dl) / tau), wh = Math.exp((m - dh) / tau), we = Math.exp((m - de) / tau);
        let gx = h.ed[k + 1] - h.ed[k - 1], gz = h.ed[k + h.nx] - h.ed[k - h.nx];
        const gl = Math.sqrt(gx * gx + gz * gz); if (gl < 1e-9) we = 0; else { gx /= gl; gz /= gl; }
        const swt = wl + wh + we; wl /= swt; wh /= swt; we /= swt;
        yp += (wl * dl) ** 4; yn += (wh * dh) ** 4;
        const ex = we * de * gx, ez = we * de * gz;
        if (ex > 0) xp += ex ** 4; else xn += ex ** 4;
        if (ez > 0) zp += ez ** 4; else zn += ez ** 4;
      }
      const r4 = (x) => Math.sqrt(Math.sqrt(x));
      t.set(r4(xp) - r4(xn), r4(yp) - r4(yn), r4(zp) - r4(zn));
      if (t.lengthSq() < 1e-8) break;
      const tl = t.length() * 1.05 * V[28].setFromMatrixColumn(Mi, 0).length();
      t.transformDirection(Mi).multiplyScalar(tl);
      Mi.premultiply(M[4].makeTranslation(t.x, t.y, t.z));
    }
  }
  // seated playing posture: the base torso (the capture's average) is brought `share` of the way to upright (chest 4 deg
  // forward, square to the hips' facing), spread over the spine; the capture's slow sway still varies around it
  function uprightPosture(pl, share) {
    if (!(share > 0)) return;
    const b = pl.b;
    pl.root.updateMatrixWorld(true);
    const qc = chestFrame(pl, Q[0]);
    const f = V[0].set(0, 0, 1).applyQuaternion(qc), u = V[1].set(0, 1, 0).applyQuaternion(qc);
    // target: up tilted 4 deg forward, facing the root's forward
    const fw = V[2].copy(FWw), up = V[3].copy(UPw).multiplyScalar(Math.cos(4 * D2R)).addScaledVector(FWw, Math.sin(4 * D2R)).normalize();
    fw.addScaledVector(up, -fw.dot(up)).normalize();
    const lt = V[4].crossVectors(up, fw), lc = V[5].crossVectors(u, f);
    const qT = basisQ(Q[1], lt, up, fw), qC = basisQ(Q[2], lc, u, f);
    const R = Q[3].copy(qT).multiply(qC.invert());                  // world rotation chest -> target
    const Rs = QI.identity().slerp(R, share);
    // spread: each spine bone takes a third of the (partial) correction
    const step = Q[4].identity().slerp(Rs, 1 / 3);
    for (const k of ['spine', 'spine1', 'chest']) { rotateBone(b[k], step); pl.base.set(b[k], b[k].quaternion.clone()); }
    pl.baseList = [...pl.base.entries()];
    pl.root.updateMatrixWorld(true);
  }
  // calibration on the base pose: the hold, the bow hold, the resting bow, the finger tables. No reach workarounds: the
  // rigs are assumed to have anatomically long arms (upper arm ~0.186, forearm ~0.146 x height); reach0 / uMax are only
  // read-outs (the shoulder-to-wrist distance at mid-bow / the furthest reachable stroke position per string)
  function calibrate(pl) {
    const Hr = pl.hands.R;
    calibrateHold(pl);
    bowHoldFrame(pl);
    pl.reach0 = reachDist(pl, 0.5) / (Hr.la + Hr.lf);
    pl.baseList = [...pl.base.entries()];
    restBowLocal(pl);
    tables(pl);
  }
  function reachDist(pl, u) {
    const Hr = pl.hands.R;
    pl.root.updateMatrixWorld(true);
    lockedBow(pl, instMesh(M[4], pl), 1.5, u, pl.kp.bow.soundPoint, 0, 0, 0, M[3]);
    handWorld(pl, M[3], 0, 0, 0, V[48], Q[13]);
    return V[48].distanceTo(worldP(V[47], Hr.arm));
  }
  function calibrateHold(pl) {
    const b = pl.b, ws = pl.ws, H = pl.kp.hold, hold = pl.hold;
    pl.root.updateMatrixWorld(true);
    const Mi = M[0];
    if (pl.group === 'chin') {
      headPrefer(pl, H);
      chinInstrument(pl, H, Mi);
      // close the jaw onto the chinrest: head and neck first (within headClose), the rest by moving the instrument
      let used = 0;
      for (let round = 0; round < 4; round++) {
        const n = V[30].setFromMatrixColumn(Mi, 1).normalize();
        const C = V[31].copy(pl.inst.mk.chin).applyMatrix4(Mi).addScaledVector(n, H.chinGap * ws);
        const J = lbs(V[32], pl.anchors.jawL);
        const lim = H.headClose * D2R;
        used += aim(b.neck, J, C, Math.max(lim * 0.4 - used * 0.4, 0) + 1e-5, 0.4);
        lbs(J, pl.anchors.jawL);
        used += aim(b.head, J, C, Math.max(lim - used, 0) + 1e-5, 0.9);
        lbs(J, pl.anchors.jawL);
        // residual: the instrument comes to the jaw (up to shoulderLift / down to shoulderDrop, slide chinSlide)
        const r = V[33].copy(J).sub(C);
        const rn = r.dot(n);
        const vert = clamp(rn, -H.shoulderDrop * ws, H.shoulderLift * ws);
        const sl = V[34].copy(r).addScaledVector(n, -rn); const sLen = sl.length(); if (sLen > H.chinSlide * ws) sl.multiplyScalar(H.chinSlide * ws / sLen);
        Mi.premultiply(M[4].makeTranslation(n.x * vert + sl.x, n.y * vert + sl.y, n.z * vert + sl.z));
        b.instrument.updateMatrixWorld(true);
        skinPush(pl, Mi, 4);
      }
    } else {
      // cello: endpin on the floor between the knees, back on the sternum (chestX off the centre), top away
      const qc = chestFrame(pl, Q[0]);
      cF.set(0, 0, 1).applyQuaternion(qc);
      const fh = V[0].copy(cF).addScaledVector(UPw, -cF.dot(UPw)); if (fh.lengthSq() < 1e-6) fh.copy(FWw); fh.normalize();
      const lh = V[1].crossVectors(UPw, fh);
      const S = lbs(V[2], pl.anchors.sternum);
      const bx = clamp(H.chestX, -0.15, 0.15), k = (bx + 0.15) / 0.01, i = clamp(Math.floor(k), 0, 29), fr = k - i;
      const backY = pl.inst.backAt.length ? pl.inst.backAt[i] + (pl.inst.backAt[i + 1] - pl.inst.backAt[i]) * fr : pl.inst.mk.chest.y;
      const mc = V[3].set(bx, backY, pl.inst.mk.chest.z);
      const mLen = mc.length() * ws;
      const kc = V[4].copy(worldP(V[5], b.kneeL)).add(worldP(V[6], b.kneeR)).multiplyScalar(0.5);
      const floorY = worldP(V[5], pl.root).dot(UPw);
      const E = V[6].copy(kc).addScaledVector(UPw, floorY - kc.dot(UPw)).addScaledVector(lh, H.endpinX * ws);
      const rel = V[7].copy(S).sub(E);
      const hv = rel.dot(UPw), lat = rel.dot(lh);
      const h2 = mLen * mLen - hv * hv - lat * lat;
      E.addScaledVector(fh, rel.dot(fh) + (h2 > 0 ? Math.sqrt(h2) : 0));
      const v = V[8].copy(S).sub(E).normalize();
      const aG = V[9].copy(v), n = V[10], x = V[11], z = V[12];
      const r = -H.celloRoll * D2R;
      const frame = () => { n.copy(fh).addScaledVector(aG, -fh.dot(aG)).normalize(); x.crossVectors(aG, n); n.multiplyScalar(Math.cos(r)).addScaledVector(x, Math.sin(r)).normalize(); x.crossVectors(aG, n); z.copy(aG).negate(); return basisQ(Q[1], x, n, z); };
      for (let it = 0; it < 3; it++) { const qm = frame(); Q[2].setFromUnitVectors(V[13].copy(mc).normalize().applyQuaternion(qm), v); aG.applyQuaternion(Q[2]); }
      const qm = frame();
      // neck clear of the head: lean to the player's left about the endpin
      const capH = pl.capsules.head;
      let worst = 0;
      const nkPts = [pl.inst.mk.nut, pl.inst.mk.scroll, pl.inst.mk.grip_neck];
      for (const p0 of nkPts) worst = Math.min(worst, capSD(pl, capH, V[14].copy(p0).multiplyScalar(ws).applyQuaternion(qm).add(E)) - 0.02 * ws);
      if (worst < 0) qm.premultiply(Q[3].setFromAxisAngle(fh, -clamp(-worst / (1.2 * ws), 0, 0.25)));
      Mi.compose(E, qm, V[15].set(ws, ws, ws));
      // the knees to the sides of the lower bout (leg IK once; feet follow most of the way: planted from then on)
      const ka0 = V[16].copy(pl.inst.mk.knee_a).applyMatrix4(Mi), kb0 = V[17].copy(pl.inst.mk.knee_b).applyMatrix4(Mi);
      let ka = ka0, kb = kb0; if (ka.dot(LFw) > kb.dot(LFw)) { ka = kb0; kb = ka0; }
      const xc = V[18].copy(kb).sub(ka); xc.addScaledVector(UPw, -xc.dot(UPw)).normalize();
      for (let i2 = 0; i2 < 2; i2++) {
        const up = i2 ? b.thighR : b.thighL, lo = i2 ? b.kneeR : b.kneeL, ft = i2 ? b.footR : b.footL;
        const kneeP = worldP(V[19], lo).clone();
        const side = i2 ? ka : kb, sgn = i2 ? -1 : 1;
        const half = Math.abs(V[35].copy(lbs(V[36], i2 ? pl.anchors.kneeInR : pl.anchors.kneeInL)).sub(kneeP).dot(xc));
        const want = side.dot(xc) + sgn * (H.kneeGap * ws + Math.min(half, 0.07 * ws));
        let need = (want - kneeP.dot(xc)) * sgn; need = need > 0 ? need : 0;
        const footP = worldP(V[37], ft).clone().addScaledVector(xc, sgn * need * H.feetApart);
        const footQ = worldQ(new THREE.Quaternion(), ft);
        const pole = kneeP.clone().addScaledVector(xc, sgn * need).sub(worldP(V[38], up));
        twoBone(up, lo, ft, lo.position.length() * ws, ft.position.length() * ws, footP, pole, footQ, null, V[39]);
        up.updateMatrixWorld(true);
      }
      b.instrument.updateMatrixWorld(true);
      skinPush(pl, Mi, 6);
      // the endpin back on the floor (slide along the cello)
      const Ew = V[20].setFromMatrixPosition(Mi), ax = V[21].setFromMatrixColumn(Mi, 2).normalize().negate();
      const dy = floorY - Ew.dot(UPw);
      if (Math.abs(ax.dot(UPw)) > 0.2) { const s = dy / ax.dot(UPw); Mi.premultiply(M[4].makeTranslation(ax.x * s, ax.y * s, ax.z * s)); }
      hold.endpin = new THREE.Vector3().setFromMatrixPosition(Mi);
      // the chest contact (in the chest frame) the cello leans on
      hold.contactW = V[22].copy(mc).applyMatrix4(Mi).clone();
    }
    // the hold, in the chest frame: instrument BONE world = chestFrameWorld * relChest
    const qcF = chestFrame(pl, Q[5]);
    const Mc = M[5].compose(worldP(V[40], pl.b.chest), qcF, ONE);
    const Mbone = M[6].multiplyMatrices(Mi, pl.inst.relInv);
    hold.relChest = new THREE.Matrix4().copy(Mc).invert().multiply(Mbone);
    hold.Mbone0 = Mbone.clone();
    if (hold.contactW) hold.contactC = hold.contactW.clone().applyMatrix4(M[7].copy(Mc).invert());
    // pivot of the instrument's own motion (violin, viola: the back on the collarbone; cello: the endpin), mesh coords
    hold.pivot = pl.group === 'chin' ? pl.inst.mk.shoulder.clone() : new THREE.Vector3();
    // the neck / head / legs as calibrated become part of the base pose
    for (const k of ['neck', 'head', 'thighL', 'kneeL', 'footL', 'thighR', 'kneeR', 'footR']) pl.base.set(b[k], b[k].quaternion.clone());
    pl.baseList = [...pl.base.entries()];
    setWorldM(b.instrument, Mbone);
    pl.root.updateMatrixWorld(true);
    // the jaw's place on the chinrest (mesh coords) as calibrated: the per-frame closure keeps it there
    if (pl.group === 'chin') {
      const Mi2 = instMesh(M[7], pl);
      hold.jawC = lbs(new THREE.Vector3(), pl.anchors.jawL).applyMatrix4(M[8].copy(Mi2).invert());
    }
  }
  // the resting bow: frog over the right thigh, tip up; stored in the root's frame
  function restBowLocal(pl) {
    const b = pl.b, R = pl.kp.rest, ws = pl.ws;
    const hip = worldP(V[0], b.thighR), knee = worldP(V[1], b.kneeR);
    const P0 = V[2].copy(hip).lerp(knee, R.along).addScaledVector(UPw, R.up * ws).addScaledVector(LFw, R.out * ws);
    const A = V[3].set(0, 0, 0).addScaledVector(LFw, R.axis[0]).addScaledVector(UPw, R.axis[1]).addScaledVector(FWw, R.axis[2]).normalize();
    const ub = V[4].copy(FWw).negate(); ub.addScaledVector(A, -ub.dot(A)).normalize();
    const zb = V[5].copy(A).negate(), xb = V[6].crossVectors(ub, zb);
    const qb = basisQ(Q[0], xb, ub, zb);
    const Mmesh = M[0].compose(P0, qb, V[7].set(ws, ws, ws));
    const Mbone = M[1].multiplyMatrices(Mmesh, pl.bow.relInv);
    pl.hold.restRoot = new THREE.Matrix4().copy(pl.root.matrixWorld).invert().multiply(Mbone);
  }

  // ---------------------------------------------------------------- precomputed finger tables
  // left hand: frame on the neck at position p (semitones), in the instrument mesh's frame (canonical)
  function lhFrameCanon(pl, p, outP, outQ) {
    const L = pl.kp.lh, cel = pl.group === 'cello';
    const f = V[5].set(0, 1, 0), a = V[6].set(0, 0, -1);
    const pitch = L.pitch * D2R, lean = L.lean * D2R;
    f.multiplyScalar(Math.cos(pitch)).addScaledVector(V[7].set(0, 0, -1), Math.sin(pitch));
    a.multiplyScalar(Math.cos(pitch)).addScaledVector(V[7].set(0, 1, 0), -Math.sin(pitch));
    f.multiplyScalar(Math.cos(lean)).addScaledVector(V[7].set(1, 0, 0), -Math.sin(lean)).normalize();
    a.addScaledVector(f, -a.dot(f)).normalize();
    const pz = V[8].crossVectors(f, a);
    const H = pl.hands.L;
    outQ.copy(basisQ(Q[14], f, a, pz)).multiply(Q[15].copy(H.qHandF).invert());     // hand bone orientation (canonical)
    const yIdx = alongOfSemi(pl, p), yMcp = yIdx - (cel ? 0.008 : 0.004);
    const nk = neckAt(pl, yMcp);
    const mcp = V[9].set(nk.hwF + (cel ? L.knuckleX : L.mcpOut), nk.hi + (cel ? L.knuckleY : L.mcpUp), -yMcp);
    // hand bone origin = mcp - iPos (rotated; canonical units are metres of the instrument; bone offsets scaled ws/ws_inst=1)
    outP.copy(mcp).sub(V[10].copy(H.iPos).applyQuaternion(outQ));
    return outP;
  }
  function lhTargetCanon(pl, out, p, k, s, down) {
    const L = pl.kp.lh, cel = pl.group === 'cello';
    if (k < 4) {
      const yk = alongOfSemi(pl, p + L.semis[k]) + 0.006 * (cel ? 1.6 : 1);
      stringPoint(out, pl, s, yk);
      out.y += down ? 0.0045 : 0.0045 + L.hover;
      if (!down) out.z += 0.004;
      return out;
    }
    const yTh = alongOfSemi(pl, p + L.semis[1] * L.thumb) + 0.004;
    const nk = neckAt(pl, yTh);
    return cel ? out.set(0, nk.lo - 0.012, -yTh) : out.set(-(nk.hwN + 0.008), (nk.lo + nk.hi) * 0.5 - 0.003, -yTh);
  }
  function tables(pl) {
    const ws = pl.ws, Hl = pl.hands.L, Hr = pl.hands.R;
    // --- left: per grid position, per string, per finger: [down a0 a1 a2 abd, up a0 a1 a2 abd]; thumb per position
    const grid = pl.kp.lh.posGrid, NG = grid.length;
    const lt = new Float32Array(NG * 4 * 4 * 8), th = new Float32Array(NG * 4);
    // solve in a canonical world: instrument mesh at the origin with scale ws (fingers' bone offsets are scaled by ws)
    const Mi = M[2].compose(V[45].set(0, 0, 0), QI.identity(), V[46].set(ws, ws, ws));
    const hP = new THREE.Vector3(), hQ = new THREE.Quaternion(), tgt = new THREE.Vector3();
    for (let gi = 0; gi < NG; gi++) {
      lhFrameCanon(pl, grid[gi], hP, hQ);
      hP.multiplyScalar(ws);                                   // canonical -> the scaled frame (hand bone offsets x ws)
      for (let s = 0; s < 4; s++) for (let k = 0; k < 4; k++) for (let dn = 0; dn < 2; dn++) {
        const fz = Hl.list[k];
        fz.ang[0] = 0.55; fz.ang[1] = 1.05; fz.ang[2] = 0.6; fz.abdAng = 0;
        lhTargetCanon(pl, tgt, grid[gi], k, s, dn === 0).applyMatrix4(Mi);
        ccdFinger(fz, hP, hQ, ws, tgt, 2, 1, 2, 14);
        if (fz.ang[2] < 0.25) fz.ang[2] = 0.25;
        const o = ((gi * 4 + s) * 4 + k) * 8 + dn * 4;
        lt[o] = fz.ang[0]; lt[o + 1] = fz.ang[1]; lt[o + 2] = fz.ang[2]; lt[o + 3] = fz.abdAng;
      }
      const fz = Hl.fingers.thumb;
      fz.ang[0] = 0.2; fz.ang[1] = 0.3; fz.ang[2] = 0.35; fz.abdAng = 0;
      lhTargetCanon(pl, tgt, grid[gi], 4, 0, true).applyMatrix4(Mi);
      ccdFinger(fz, hP, hQ, ws, tgt, 2, 0.6, 2, 14);
      th.set([fz.ang[0], fz.ang[1], fz.ang[2], fz.abdAng], gi * 4);
    }
    pl.lt = lt; pl.lth = th;
    rightTables(pl);
  }
  // the bow hold: the hand's frame in the bow mesh's frame, from a playing bow (palm towards the stick, fingers slanted
  // to the tip, pronated onto the index, the middle knuckle above the stick, the thumb able to reach under the frog)
  function bowHoldFrame(pl) {
    const Hr = pl.hands.R, bow = pl.bow;
    // "down" of the world at the calibration pose, in bow coords, for the palm direction: from a playing bow
    const Mb = M[3];
    pl.root.updateMatrixWorld(true);
    lockedBow(pl, instMesh(M[4], pl), 1.5, 0.5, pl.kp.bow.soundPoint, 0, 0, 0, Mb);
    const A = V[0].set(0, 0, -1), ub = V[1].set(0, 1, 0);
    const Mm = M[5].multiplyMatrices(Mb, bow.rel), Mmi = M[6].copy(Mm).invert();
    const downB = V[2].copy(UPw).negate().transformDirection(Mmi);       // world down in bow coords
    const c = pl.group === 'cello' ? 0.35 : 1.0;
    const D = V[3].copy(downB).addScaledVector(ub, -c); D.addScaledVector(A, -D.dot(A)).normalize();
    const F = V[4].crossVectors(D, A);
    const k = HOLD.slant * D2R, r = HOLD.pronate * D2R;
    const f = V[5].copy(F).multiplyScalar(Math.cos(k)).addScaledVector(A, Math.sin(k));
    const a = V[6].copy(A).multiplyScalar(Math.cos(k)).addScaledVector(F, -Math.sin(k));
    f.applyQuaternion(Q[0].setFromAxisAngle(a, r));
    const qHandB = basisQ(new THREE.Quaternion(), f, a, V[7].crossVectors(f, a)).multiply(Q[1].copy(Hr.qHandF).invert());
    const stick0 = new THREE.Vector3(0, bow.stickY, 0);
    const h0 = HOLD.knuckle;
    const mcp = V[8].copy(stick0).addScaledVector(D, -h0).addScaledVector(F, -0.012).addScaledVector(A, 0.006);
    const handPB = mcp.clone().sub(V[9].copy(Hr.mPos).applyQuaternion(qHandB));       // (bow coords are metres of the bow; bone offsets x 1)
    const tgtB = {};
    for (const [fn, s] of Object.entries(HOLD_SPEC)) tgtB[fn] = stick0.clone().addScaledVector(A, s[0]).addScaledVector(F, s[1]).addScaledVector(D, s[2]);
    // the thumb must reach under the frog: the hand comes nearer, never lower than knuckleMin above the stick
    const th1 = V[10].copy(Hr.fingers.thumb.pos[0]).applyQuaternion(qHandB).add(handPB);
    const tvv = V[11].copy(tgtB.thumb).sub(th1); const tl = tvv.length(), want = 0.78 * Hr.thumbLen;
    if (tl > want) { tvv.multiplyScalar((tl - want) / tl); const dn = tvv.dot(D), room = h0 - HOLD.knuckleMin; if (dn > room) tvv.addScaledVector(D, room - dn); handPB.add(tvv); }
    pl.hold.handPB = handPB; pl.hold.handQB = qHandB; pl.hold.pivotB = tgtB.middle.clone();
    pl.hold.A = A.clone(); pl.hold.D = D.clone(); pl.hold.F = F.clone(); pl.hold.tgtB = tgtB;
  }
  function rightTables(pl) {
    const Hr = pl.hands.R, ws = pl.ws, tgtB = pl.hold.tgtB, Mb = M[3];
    // finger tables: hand displaced by delta along A and turned by phi about the pivot (axis (W - pivot) x A)
    const DEL = [-0.015, 0, 0.015], PHI = [-0.2, 0, 0.2];
    pl.rtD = DEL; pl.rtP = PHI;
    const rt = new Float32Array(3 * 3 * 5 * 4);
    const hp = new THREE.Vector3(), hq = new THREE.Quaternion(), T0 = new THREE.Vector3();
    const SPEC = [['index', 1, 0.2, 0], ['middle', 1, 0.5, 1], ['ring', 1, 0.5, 1], ['pinky', 2, 1, 2], ['thumb', 2, 1, 2]];
    for (let di = 0; di < 3; di++) for (let pi = 0; pi < 3; pi++) {
      handInBow(pl, DEL[di], PHI[pi], 0, hp, hq);
      for (let fi = 0; fi < 5; fi++) {
        const [fn, seg, t, last] = SPEC[fi];
        const fz = Hr.fingers[fn];
        if (fn === 'thumb') { fz.ang[0] = 0.2; fz.ang[1] = 0.35; fz.ang[2] = 0.5; } else { fz.ang[0] = 0.6; fz.ang[1] = 0.6 + 0.7 * HOLD.curl; fz.ang[2] = 0.35 + 0.6 * HOLD.curl; }
        fz.abdAng = 0;
        ccdFinger(fz, hp, hq, 1, T0.copy(tgtB[fn]), seg, t, last, 14);
        if (fn === 'pinky') { fz.ang[1] = Math.max(fz.ang[1], 0.5 + 0.5 * HOLD.curl); fz.ang[2] = Math.max(fz.ang[2], 0.35 + 0.4 * HOLD.curl); }
        if (fn === 'thumb') fz.ang[2] = Math.max(fz.ang[2], 0.45);
        rt.set([fz.ang[0], fz.ang[1], fz.ang[2], fz.abdAng], ((di * 3 + pi) * 5 + fi) * 4);
      }
    }
    pl.rt = rt;
    // read-out: the furthest stroke position the straight-ish arm (97 %) reaches per string at the calibration pose
    pl.uMax = [1, 1, 1, 1];
    const S = worldP(new THREE.Vector3(), Hr.arm), lim = (Hr.la + Hr.lf) * 0.97;
    const Wt = new THREE.Vector3(), Qt = new THREE.Quaternion();
    for (let s = 0; s < 4; s++) {
      for (let u = 0.35; u <= 1.0001; u += 0.025) {
        lockedBow(pl, instMesh(M[4], pl), s, u, pl.kp.bow.soundPoint, 0, 0, 0, Mb);
        handWorld(pl, Mb, 0, 0, 0, Wt, Qt);
        if (Wt.distanceTo(S) > lim) { pl.uMax[s] = Math.max(0.4, u - 0.025); break; }
      }
    }
  }
  // the hand in bow-mesh coords displaced by delta (along the stick) and turned by phi about the pivot; pron: extra
  // pronation about the stick axis (rad)
  function handInBow(pl, delta, phi, pron, outP, outQ) {
    const h = pl.hold;
    outP.copy(h.handPB).addScaledVector(h.A, -delta);
    outQ.copy(h.handQB);
    if (phi) {
      const piv = V[56].copy(h.pivotB).addScaledVector(h.A, -delta);
      const r0 = V[57].copy(outP).sub(piv);
      const ax = V[58].crossVectors(r0, h.A).normalize();
      Q[16].setFromAxisAngle(ax, phi);
      outP.copy(r0.applyQuaternion(Q[16])).add(piv);
      outQ.premultiply(Q[16]);
    }
    if (pron) {
      Q[17].setFromAxisAngle(h.A, pron);
      outP.y -= pl.bow.stickY; outP.applyQuaternion(Q[17]); outP.y += pl.bow.stickY;
      outQ.premultiply(Q[17]);
    }
    return outP;
  }
  function handWorld(pl, Mb, delta, phi, pron, outW, outQ) {
    const Mm = M[7].multiplyMatrices(Mb, pl.bow.rel);
    handInBow(pl, delta, phi, pron, outW, outQ);
    outW.applyMatrix4(Mm);
    Mm.decompose(V[59], Q[18], S1);
    outQ.premultiply(Q[18]);
    return outW;
  }

  // ---------------------------------------------------------------- per-frame pose
  const TS = { i: 0, f: 0 };
  function sampleAt(a, x) { const n = a.length - 1; if (x <= 0) return a[0]; if (x >= n) return a[n]; const i = x | 0; return a[i] + (a[i + 1] - a[i]) * (x - i); }
  // a rotation about the character's axes (rotation vector in degrees, char frame) on a bone, as a local post-rotation
  function rotLocal(pl, key, bone, rx, ry, rz, share) {
    const ax = pl.axes.get(key);
    const x = rx * share * D2R, y = ry * share * D2R, z = rz * share * D2R;
    const vx = ax[0].x * x + ax[1].x * y + ax[2].x * z, vy = ax[0].y * x + ax[1].y * y + ax[2].y * z, vz = ax[0].z * x + ax[1].z * y + ax[2].z * z;
    const ang = Math.sqrt(vx * vx + vy * vy + vz * vz);
    if (ang < 1e-9) return;
    Q[23].setFromAxisAngle(V[49].set(vx / ang, vy / ang, vz / ang), ang);
    bone.quaternion.multiply(Q[23]);
  }
  function buildPlayer(pl) {
    resolve(pl);
    const ev = pl.ev;
    const partner = ev?.partner ? events.players?.[ev.partner] : null;
    const meas = PP_MEASURED[pl.kind] || null;
    pl.tr = buildTracks(ev, events.global, pl.P, { T, seed: pl.seed, soundPoint: pl.kp.bow.soundPoint, vibRate: meas?.vib?.rate || pl.kp.vib.rate, partnerEntries: partner?.entries || [], meas, cello: pl.group === 'cello', tilt: pl.inst.tilt });
    pl.pv = version; stats.builds++;
  }

  function pose(pl, t) {
    const b = pl.b, P = pl.P, tr = pl.tr, ws = pl.ws, cello = pl.group === 'cello';
    const x = t * RATE;
    const u0 = sampleAt(tr.u, x), uS = sampleAt(tr.uS, x), s = sampleAt(tr.s, x), on = sampleAt(tr.on, x), rest = sampleAt(tr.rest, x);
    const sp = sampleAt(tr.sp, x), dyn = sampleAt(tr.dyn, x), posS = sampleAt(tr.pos, x), rel = cello ? 0 : sampleAt(tr.rel, x);
    const LD = pl.kp.lead;
    const sArm = sampleAt(tr.sArm, x + LD.cross * P.crossLead * 1e-3 * RATE);
    // ---- base pose
    const bl = pl.baseList;
    for (let i = 0; i < bl.length; i++) bl[i][0].quaternion.copy(bl[i][1]);
    b.hips.position.copy(pl.base.hips);
    // ---- torso: captured slow sway + lean + stroke-coupled turn + weight shifts + 1/f drift + breath
    const cs = pl.capSway.chest, sg = P.swayCapture / D2R;
    const vel = (sampleAt(tr.u, x + 2) - sampleAt(tr.u, x - 2)) * RATE / 4;           // hair fraction per second
    const br = sampleAt(tr.breath, x) * P.breath;
    let lx = (cs ? cs[0][Math.min(cs[0].length - 1, x | 0)] * sg : 0) + sampleAt(tr.lean, x) * P.lean + sampleAt(tr.nTorso[0], x) * P.sway - 0.5 * br;
    let ly = (cs ? cs[1][Math.min(cs[1].length - 1, x | 0)] * sg : 0) + sampleAt(tr.shiftY, x) * P.shifts + sampleAt(tr.nTorso[1], x) * P.sway + (uS - 0.5) * (cello ? -2.5 : 3.0) * P.sway * on;
    lx += cello ? (uS - 0.35) * 3.0 * P.sway * on : 0;
    // towards the tip the upper body turns a little into the stroke (violin, viola), beyond the comfortable reach
    if (!cello) {
      const sI = clamp(sArm, 0, 3), sF = Math.min(sI | 0, 2), uC = pl.uMax[sF] + (pl.uMax[sF + 1] - pl.uMax[sF]) * (sI - sF) - 0.15;
      ly += 7 * sstep((uS - uC) / 0.25) * on * (1 - rest);
    }
    let lz = (cs ? cs[2][Math.min(cs[2].length - 1, x | 0)] * sg : 0) + sampleAt(tr.shiftR, x) * P.shifts + sampleAt(tr.nTorso[2], x) * P.sway;
    rotLocal(pl, 'spine', b.spine, lx, ly, lz, 0.3);
    rotLocal(pl, 'spine1', b.spine1, lx, ly, lz, 0.35);
    rotLocal(pl, 'chest', b.chest, lx, ly, lz, 0.35);
    // shoulders: breath lifts both; bow arm reaches to the tip and lifts for the low strings (scapula)
    rotLocal(pl, 'clavL', b.clavL, 0, 0, -0.9 * br, 1);
    const reach = (u0 - 0.45) * 7 * P.scapula * on, lift = (1.5 - sArm) * 2.2 * P.scapula * on;
    rotLocal(pl, 'clavR', b.clavR, 0, cello ? -reach * 0.6 : reach * 0.4, 0.9 * br + lift, 1);
    // ---- head: nods, glances, release from the chinrest, captured slow motion (free head: cello), micro-motion
    const ch = pl.capSway.head, hg = P.swayCapture / D2R * (cello ? 1 : 0.25);
    const gl = sampleAt(tr.glance, x) * P.glance;
    const nodv = sampleAt(tr.nod, x) * P.nod;
    const hl = P.headLife * (cello ? 1 : 0.6);
    const hx = nodv * (cello ? 1 : 0.6) + sampleAt(tr.nHead[0], x) * hl + (ch ? ch[0][Math.min(ch[0].length - 1, x | 0)] * hg : 0) - rel * 7 + 0.4 * br;
    const hy = gl * pl.glanceYaw * (cello ? 1 : 0.35) + sampleAt(tr.nHead[1], x) * hl + (ch ? ch[1][Math.min(ch[1].length - 1, x | 0)] * hg : 0) - (cello ? 0 : rel * pl.kp.hold.headTurn * 0.3);
    const hz = sampleAt(tr.nHead[2], x) * hl + (ch ? ch[2][Math.min(ch[2].length - 1, x | 0)] * hg : 0) + rel * (cello ? 0 : -4);
    rotLocal(pl, 'neck', b.neck, hx, hy, hz, 0.35);
    rotLocal(pl, 'head', b.head, hx, hy, hz, 0.65);
    pl.root.updateWorldMatrix(true, true);
    // ---- instrument
    const qcF = chestFrame(pl, Q[4]);
    const Mc = M[0].compose(worldP(V[0], b.chest), qcF, ONE);
    const Mbone = M[1].multiplyMatrices(Mc, pl.hold.relChest);
    if (!cello) {
      // own motion about the collarbone contact: scroll gestures, and a share of the head's layers (nod, glance)
      const Mi0 = M[2].multiplyMatrices(Mbone, pl.inst.rel);
      const piv = V[1].copy(pl.hold.pivot).applyMatrix4(Mi0);
      const xw = V[2].setFromMatrixColumn(Mi0, 0).normalize();
      const il = (sampleAt(tr.instLift, x) * P.instLife - rel * 5) * D2R;
      Q[5].setFromAxisAngle(xw, -il);
      Q[6].setFromAxisAngle(UPw, (hy * 0.45 * (1 - rel)) * D2R);
      Q[5].premultiply(Q[6]).multiply(Q[7].setFromAxisAngle(xw, -(hx * 0.7 * (1 - rel)) * D2R));
      M[3].makeRotationFromQuaternion(Q[5]);
      M[4].makeTranslation(piv.x, piv.y, piv.z).multiply(M[3]).multiply(M[5].makeTranslation(-piv.x, -piv.y, -piv.z));
      Mbone.premultiply(M[4]);
    } else {
      // endpin fixed; the cello leans with the chest contact (the chest moves, the endpin stays)
      const E = pl.hold.endpin;
      const C1 = V[1].copy(pl.hold.contactC).applyMatrix4(Mc);
      const v0 = V[2].copy(pl.hold.contactW).sub(E).normalize(), v1 = V[3].copy(C1).sub(E).normalize();
      Q[5].setFromUnitVectors(v0, v1);
      const M0 = pl.hold.Mbone0;
      M0.decompose(V[4], Q[6], V[5]);
      Q[6].premultiply(Q[5]);
      // the bone origin rotates about the endpin
      const Mi0 = M[2].multiplyMatrices(M0, pl.inst.rel);
      const e0 = V[6].setFromMatrixPosition(Mi0);
      V[4].sub(e0).applyQuaternion(Q[5]).add(e0);
      Mbone.compose(V[4], Q[6], V[5]);
    }
    setWorldM(b.instrument, Mbone);
    b.instrument.updateMatrixWorld(true);
    const Mi = instMesh(M[6], pl);
    // chin: the jaw back onto its place on the chinrest (a small head correction; less when released)
    if (!cello && rel < 0.999) {
      const J = lbs(V[10], pl.anchors.jawL), Tg = V[11].copy(pl.hold.jawC).applyMatrix4(Mi);
      Tg.lerp(J, rel);
      aim(b.head, J, Tg, 8 * D2R, 0.95);
      lbs(J, pl.anchors.jawL); aim(b.head, J, Tg, 3 * D2R, 0.95);
    }
    // ---- bow
    const u = u0;
    const tilt = sampleAt(tr.nTilt, x) + sampleAt(tr.tiltOS, x);
    const skew = P.bowSkew * Math.tanh(vel / 3) * on;          // gentle: near-linear in the bow speed (no square wave)
    const liftH = (1 - on) * P.liftHeight;
    // the slow part of the stroke: where the shoulder girdle reaches to (the stroke itself is arm, wrist and fingers)
    lockedBow(pl, Mi, s, uS, sp, tilt, 0, liftH, pl.out.Ms);
    handWorld(pl, pl.out.Ms, 0, 0, 0, pl.out.Ws, Q[14]);
    const Mb = pl.out.Mb;
    lockedBow(pl, Mi, s, u, sp, tilt, skew, liftH, Mb);
    if (rest > 1e-4) {
      const Mr = pl.out.Mr.multiplyMatrices(pl.root.matrixWorld, pl.hold.restRoot);
      Mr.decompose(V[14], Q[9], V[15]);
      const w = rest;
      for (let k = 0; k < 2; k++) {
        const Mx = k ? pl.out.Ms : Mb;
        Mx.decompose(V[12], Q[8], V[13]);
        V[12].lerp(V[14], w).addScaledVector(FWw, Math.sin(Math.PI * w) * 0.07 * ws).addScaledVector(LFw, -Math.sin(Math.PI * w) * 0.05 * ws);
        Q[8].slerp(Q[9], w);
        Mx.compose(V[12], Q[8], V[13]);
      }
    }
    keepOutBow(pl, Mb, pl.out.Ms, on, P.keepOut);
    setWorldM(b.bow, Mb);
    // ---- right arm: hand on the bow (fingers lead / absorb, wrist leads), elbow in the plane of the stroke
    const Hr = pl.hands.R, hairL = pl.bow.hairLen * ws;
    const fa = P.fingerAbsorb, fw = P.wristFlex;
    const xF = x + LD.hand * P.fingerLead * 1e-3 * RATE, xW = x + LD.wrist * P.handLead * 1e-3 * RATE;
    const uF = sampleAt(tr.u, xF), uSF = sampleAt(tr.uS, xF);
    const uW = sampleAt(tr.u, xW), uSW = sampleAt(tr.uS, xW);
    const playW = on * (1 - rest);
    const uH = uSF + (1 - fa) * (uF - uSF), uWr = uSW + (1 - fw) * (uW - uSW);
    const lim = 0.014;
    const delta = playW * lim * Math.tanh((uH - u0) * pl.bow.hairLen / lim);
    const rP = 0.075;
    const phi = playW * clamp(((uWr - uH) * pl.bow.hairLen) / rP, -0.2, 0.2);
    const pron = (HOLD.pronate * 0 + 12 * (uS - 0.5)) * D2R * playW;
    handWorld(pl, Mb, delta, phi, pron, Hr.W, Hr.qT);
    const pole = Hr.pole;
    {
      // the arm's plane from the string level the elbow follows (anticipated), not the bow's own tilt
      const I = pl.inst;
      const tS = stringDir(V[16], pl, sArm);
      const xp = V[17].set(1, 0, 0); xp.addScaledVector(tS, -xp.dot(tS)).normalize();
      const nc = V[18].crossVectors(tS, xp);
      const th = tiltOf(pl, sArm) * D2R;
      const aa = V[19].copy(xp).multiplyScalar(I.d * Math.cos(th)).addScaledVector(nc, Math.sin(th)).normalize();
      const ue = V[30].copy(nc).addScaledVector(aa, -nc.dot(aa)).normalize().transformDirection(Mi);
      pole.copy(ue).negate().addScaledVector(LFw, -0.5).addScaledVector(UPw, -0.4);
      if (cello) pole.addScaledVector(FWw, -0.5);
      pole.normalize();
      // rest: elbow out and back
      if (rest > 0) pole.lerp(V[31].copy(LFw).multiplyScalar(-0.6).addScaledVector(FWw, -0.5).addScaledVector(UPw, -0.4).normalize(), rest).normalize();
      // the stroke split (slow part of the stroke only): near the frog the elbow sits low and the upper arm carries the
      // stroke; towards the tip the elbow comes up to the level of the bow and the forearm opens. A rotation of the
      // elbow about the shoulder-wrist axis, smooth in the slow stroke position (robust also near full reach)
      if (P.armSplit > 0 && playW > 0) {
        const S = worldP(V[32], Hr.arm), dd = V[37].copy(pl.out.Ws).sub(S).normalize();
        const upP = V[38].copy(UPw).addScaledVector(dd, -UPw.dot(dd));
        if (upP.lengthSq() > 1e-6) {
          upP.normalize();
          const pp0 = V[39].copy(pole).addScaledVector(dd, -pole.dot(dd)).normalize();
          const toUp = Math.atan2(V[36].crossVectors(pp0, upP).dot(dd), pp0.dot(upP));
          const alpha = P.armSplit * playW * 0.35 * (sstep((uS - 0.15) / 0.7) - 0.5) * 2;   // -1 .. 1 over the bow
          pole.copy(pp0).applyQuaternion(Q[15].setFromAxisAngle(dd, clamp(toUp, -1.2, 1.2) * 0.25 * alpha));
        }
      }
    }
    {
      // the shoulder girdle reaches when the hand goes far (smooth: protraction grows softly from 88 % of the arm's length)
      const C = worldP(V[40], b.clavR), Sh = worldP(V[41], Hr.arm);
      const Wsl = pl.out.Ws;
      const ex = Wsl.distanceTo(Sh) - 0.85 * (Hr.la + Hr.lf);
      const sp = playW * 0.03 * Math.log1p(Math.exp(ex / 0.03));          // softplus, metres still missing
      if (sp > 1e-5) {
        const r0 = V[42].copy(Sh).sub(C), r1 = V[43].copy(Wsl).sub(C);
        const ax = V[44].crossVectors(r0, r1); const al = ax.length();
        if (al > 1e-9) rotateBone(b.clavR, Q[12].setFromAxisAngle(ax.multiplyScalar(1 / al), Math.min(sp / r0.length(), 0.45)));
      }
    }
    b.clavR.updateMatrixWorld(true);
    if (P.armClear > 0) armClear(pl, Hr, pole, Mi, P.armClear * (1 - rest));
    twoBone(Hr.arm, Hr.fore, Hr.hand, Hr.la, Hr.lf, Hr.W, pole, Hr.qT, Hr.twist, Hr.wc, 0.93);
    // fingers from the table (bilinear in delta, phi); what the soft reach left short, the fingers reach along the stick
    {
      const Ab = V[45].set(0, 0, -1).transformDirection(M[7].multiplyMatrices(Mb, pl.bow.rel));
      const short = V[46].copy(Hr.W).sub(Hr.wc).dot(Ab) / ws;
      const dI = clamp((delta + short + 0.015) / 0.015, 0, 1.9999), pI = clamp((phi + 0.2) / 0.2, 0, 1.9999);
      const d0 = dI | 0, p0 = pI | 0, fd = dI - d0, fp = pI - p0, rt = pl.rt;
      for (let fi = 0; fi < 5; fi++) {
        const o00 = ((d0 * 3 + p0) * 5 + fi) * 4, o01 = ((d0 * 3 + p0 + 1) * 5 + fi) * 4, o10 = (((d0 + 1) * 3 + p0) * 5 + fi) * 4, o11 = (((d0 + 1) * 3 + p0 + 1) * 5 + fi) * 4;
        const w00 = (1 - fd) * (1 - fp), w01 = (1 - fd) * fp, w10 = fd * (1 - fp), w11 = fd * fp;
        const A0 = rt[o00] * w00 + rt[o01] * w01 + rt[o10] * w10 + rt[o11] * w11;
        const A1 = rt[o00 + 1] * w00 + rt[o01 + 1] * w01 + rt[o10 + 1] * w10 + rt[o11 + 1] * w11;
        const A2 = rt[o00 + 2] * w00 + rt[o01 + 2] * w01 + rt[o10 + 2] * w10 + rt[o11 + 2] * w11;
        const AB = rt[o00 + 3] * w00 + rt[o01 + 3] * w01 + rt[o10 + 3] * w10 + rt[o11 + 3] * w11;
        writeFingerAngles(Hr.list[fi], A0, A1, A2, AB);
      }
    }
    // ---- left hand: frame on the neck at the position, vibrato (rock about the stopping fingertip / arm), IK
    const Hl = pl.hands.L, L = pl.kp.lh;
    const hP = V[54], hQ = Q[10];
    lhFrameCanon(pl, posS, hP, hQ);
    Mi.decompose(V[41], Q[11], V[42]);
    hP.multiplyScalar(1).applyMatrix4(Mi);                 // canonical -> world (instrument scale ws applies)
    hQ.premultiply(Q[11]);
    const sL = clamp(sampleAt(tr.s, x + 0.04 * RATE), 0, 3);
    // the hand travel that gives the measured pitch extent at this position: stopped length x (2^(cents/2 / 1200) - 1)
    const cents = (PP_MEASURED[pl.kind]?.vib?.cents || 30) * P.vibWidth;
    const vib = sampleAt(tr.vib, x) * pl.inst.strLen * Math.pow(2, -(posS + 2) / 12) * (Math.pow(2, cents / 2400) - 1) * ws;
    if (Math.abs(vib) > 1e-7) {
      const ax = V[43].set(0, 0, -1).transformDirection(Mi);           // along the neck towards the scroll
      if (cello) hP.addScaledVector(ax, vib);
      else {
        const k = clamp(tr.stop[Math.min(tr.stop.length - 1, x | 0)], 1, 4) - 1;
        const piv = stringPoint(V[44], pl, sL, alongOfSemi(pl, posS + L.semis[k])).applyMatrix4(Mi);
        const r0 = V[45].copy(hP).sub(piv); const rl = Math.max(r0.length(), 0.03 * ws);
        const across = V[46].set(1, 0, 0).transformDirection(Mi);
        Q[12].setFromAxisAngle(across, vib / rl);
        hP.copy(r0.applyQuaternion(Q[12])).add(piv);
        hQ.premultiply(Q[12]);
      }
    }
    Hl.W.copy(hP); Hl.qT.copy(hQ);
    const poleL = Hl.pole;
    if (cello) poleL.copy(LFw).multiplyScalar(pl.kp.elbowL.out).addScaledVector(UPw, pl.kp.elbowL.down).addScaledVector(FWw, pl.kp.elbowL.back).normalize();
    else {
      const bc = V[47].copy(pl.inst.mk.body_center).applyMatrix4(Mi);
      const nw = V[48].setFromMatrixColumn(Mi, 1).normalize();
      poleL.copy(bc).addScaledVector(nw, -pl.kp.elbowL.under * ws).sub(worldP(V[49], Hl.arm)).normalize().addScaledVector(UPw, pl.kp.elbowL.down);
      poleL.addScaledVector(LFw, (sL - 1.5) * 0.08).normalize();         // elbow swings under for the low strings
    }
    b.clavL.updateMatrixWorld(true);
    twoBone(Hl.arm, Hl.fore, Hl.hand, Hl.la, Hl.lf, Hl.W, poleL, Hl.qT, Hl.twist, Hl.wc);
    // fingers: trilinear in position, string, down
    {
      const grid = L.posGrid, NG = grid.length;
      let gi = 0; while (gi < NG - 2 && posS > grid[gi + 1]) gi++;
      const fg = clamp((posS - grid[gi]) / (grid[gi + 1] - grid[gi]), 0, 1);
      const s0 = Math.min(sL | 0, 2), fs = sL - s0, lt = pl.lt;
      for (let k = 0; k < 4; k++) {
        const dn = sampleAt(tr.fdn[k], x);
        let A0 = 0, A1 = 0, A2 = 0, AB = 0;
        for (let c = 0; c < 4; c++) {
          const g = gi + (c & 1), ss = s0 + (c >> 1), w = ((c & 1) ? fg : 1 - fg) * ((c >> 1) ? fs : 1 - fs);
          if (w < 1e-6) continue;
          const o = ((g * 4 + ss) * 4 + k) * 8;
          A0 += w * (lt[o] * dn + lt[o + 4] * (1 - dn)); A1 += w * (lt[o + 1] * dn + lt[o + 5] * (1 - dn));
          A2 += w * (lt[o + 2] * dn + lt[o + 6] * (1 - dn)); AB += w * (lt[o + 3] * dn + lt[o + 7] * (1 - dn));
        }
        writeFingerAngles(Hl.list[k], A0, A1, A2, AB);
      }
      const th = pl.lth, o0 = gi * 4, o1 = (gi + 1) * 4;
      writeFingerAngles(Hl.fingers.thumb, th[o0] + (th[o1] - th[o0]) * fg, th[o0 + 1] + (th[o1 + 1] - th[o0 + 1]) * fg, th[o0 + 2] + (th[o1 + 2] - th[o0 + 2]) * fg, th[o0 + 3] + (th[o1 + 3] - th[o0 + 3]) * fg);
    }
    const c = pl.cur; c.u = u; c.s = s; c.sp = sp; c.pos = posS; c.on = on; c.rest = rest; c.dyn = dyn; c.vib = vib / ws;
  }
  // the upper arm and forearm out of the instrument: the elbow's pole swings (up and out) by the arm's depth in the
  // instrument's height field (continuous in the pose: no popping)
  // the instrument's body as an ellipsoid (fitted to its height field at attach): a smooth signed distance (approximate,
  // continuous everywhere), so the arm's clearance never jumps
  const ARM_T = [[0, 0.4], [0, 0.65], [0, 0.9], [1, 0.25], [1, 0.5]];
  function armDepth(pl, S, E, W, Minv) {
    const el = pl.inst.ell, r = (pl.group === 'cello' ? 0.045 : 0.035) + 0.05;     // arm radius + an anticipation margin
    let worst = 0;
    for (let i = 0; i < ARM_T.length; i++) {
      const [seg, t] = ARM_T[i];
      const p = seg ? V[55].copy(E).lerp(W, t) : V[55].copy(S).lerp(E, t);
      p.applyMatrix4(Minv);
      const x = (p.x - el.c[0]) / el.r[0], y = (p.y - el.c[1]) / el.r[1], z = (p.z - el.c[2]) / el.r[2];
      const k0 = Math.sqrt(x * x + y * y + z * z), k1 = Math.sqrt((x / el.r[0]) ** 2 + (y / el.r[1]) ** 2 + (z / el.r[2]) ** 2);
      const sd = k1 > 1e-9 ? k0 * (k0 - 1) / k1 : -Math.min(...el.r);
      const d = r - sd;
      if (d > worst) worst = d;
    }
    return worst * pl.ws;
  }
  function armClear(pl, H, pole, Mi, gain) {
    const Minv = pl.out.Minv.copy(Mi).invert();
    const S = worldP(V[32], H.arm), Wsl = pl.out.Ws;          // the slow wrist: the swing changes slowly
    const e = V[33];
    if (pl.group === 'cello') e.copy(LFw).multiplyScalar(-1).addScaledVector(UPw, 0.6).normalize(); else e.copy(UPw).addScaledVector(LFw, -0.5).normalize();
    // one smooth evaluation (no iteration): the depth at the plain pole sets how far the pole turns to the escape side
    const E = elbowAt(S, Wsl, H.la, H.lf, pole, V[34]);
    const d = armDepth(pl, S, E, Wsl, Minv);
    if (d > 1e-6) {
      const dd = V[35].copy(Wsl).sub(S).normalize();
      e.addScaledVector(dd, -e.dot(dd)); const el = e.length(); if (el < 1e-4) return; e.multiplyScalar(1 / el);
      // (fades out where the escape direction runs along the arm: its sideways part would swing)
      const w = gain * 0.85 * sstep(d / (0.12 * pl.ws)) * sstep((el - 0.25) / 0.5);
      pole.addScaledVector(dd, -pole.dot(dd)).normalize();
      const ang = Math.atan2(V[36].crossVectors(pole, e).dot(dd), pole.dot(e));      // signed, about the shoulder-wrist axis
      // (near opposition the way round is ambiguous: fade out instead of choosing)
      pole.applyQuaternion(Q[15].setFromAxisAngle(dd, ang * w * sstep((Math.PI - Math.abs(ang)) / 1.2)));
    }
  }
  // the bow clear of the neighbours (head, neck, shoulders): it turns about its contact point on the string (about the
  // frog when resting)
  function keepOutBow(pl, Mb, Ms, on, keep) {
    // continuous: every point of the (slow) bow near a neighbour's head, neck or shoulder asks for a turn about the
    // contact point (smooth in its distance and its side), the asks combine as 4-norms per direction: no switching
    const K = keep * pl.ws, w = 0.012 * pl.ws;
    if (!(K > 0)) return;
    const Mm = M[7].multiplyMatrices(Ms, pl.bow.rel);           // the slow bow, extended past the tip by the stroke's reach
    const piv = V[29].setFromMatrixPosition(M[8].multiplyMatrices(Mb, pl.bow.rel)).lerp(pl.cur.contact, on);
    const ax = V[30].copy(UPw).lerp(pl.cur.np, on).normalize();
    const frog = V[20].set(0, pl.bow.stickY, 0).applyMatrix4(Mm), tip = V[21].copy(pl.bow.tip).applyMatrix4(Mm);
    tip.sub(frog).multiplyScalar(1.15).add(frog);
    let ap = 0, an = 0;
    for (const o of players) {
      if (o === pl) continue;
      const ob = o.b, up = V[22].setFromMatrixColumn(o.root.matrixWorld, 1).normalize();
      for (let k = 0; k < 5; k++) {
        const c = k === 0 ? worldP(V[23], ob.head).addScaledVector(up, 0.09 * pl.ws) : k === 1 ? worldP(V[23], ob.head) : worldP(V[23], k === 2 ? ob.neck : k === 3 ? ob.armL : ob.armR);
        const r = (k === 0 ? 0.13 : k === 1 ? 0.12 : 0.08) * pl.ws;
        for (let ti = 0; ti <= 10; ti++) {
          const p = V[24].copy(frog).lerp(tip, ti / 10);
          const d = p.distanceTo(c) - r;
          const z = (K - d) / w; if (z < -4) continue;
          const need = w * (z > 20 ? z : Math.log1p(Math.exp(z)));
          const arm = V[25].copy(p).sub(piv); arm.addScaledVector(ax, -arm.dot(ax));
          const lever = Math.max(arm.length(), 0.05 * pl.ws);
          const away = V[26].copy(p).sub(c).normalize();
          const g = V[27].crossVectors(arm.multiplyScalar(1 / lever), away).dot(ax);     // which way round moves p away (-1..1)
          const q = 3.2 * need / lever * g;
          if (q > 0) ap += q ** 4; else an += q ** 4;
        }
      }
    }
    const ang = clamp(Math.sqrt(Math.sqrt(ap)) - Math.sqrt(Math.sqrt(an)), -20 * D2R, 20 * D2R);
    if (Math.abs(ang) < 1e-5) return;
    Q[15].setFromAxisAngle(ax, ang); M[8].makeRotationFromQuaternion(Q[15]);
    M[9].makeTranslation(piv.x, piv.y, piv.z).multiply(M[8]).multiply(M[2].makeTranslation(-piv.x, -piv.y, -piv.z));
    Mb.premultiply(M[9]);
  }

  function elbowAt(S, W, la, lf, pole, out) {
    const d = V[50].copy(W).sub(S); const dist = d.length(); d.multiplyScalar(1 / Math.max(dist, 1e-6));
    const L = clamp(dist, Math.abs(la - lf) + 1e-3, (la + lf) * 0.999);
    const p = V[51].copy(pole).addScaledVector(d, -pole.dot(d)); if (p.lengthSq() < 1e-10) p.set(0, -1, 0); p.normalize();
    const a = (la * la - lf * lf + L * L) / (2 * L), h = Math.sqrt(Math.max(la * la - a * a, 0));
    return out.copy(S).addScaledVector(d, a).addScaledVector(p, h);
  }

  // glance direction: yaw (deg, character frame) from the player's head to the partner's head
  function glanceSetup() {
    for (const pl of players) {
      const pn = pl.ev?.partner, o = players.find((p) => p.name === pn);
      if (!o) { pl.glanceYaw = 0; continue; }
      pl.root.updateMatrixWorld(true); o.root.updateMatrixWorld(true);
      const d = worldP(V[0], o.b.head).sub(worldP(V[1], pl.b.head));
      const lf = V[2].setFromMatrixColumn(pl.root.matrixWorld, 0).normalize(), fw = V[3].setFromMatrixColumn(pl.root.matrixWorld, 2).normalize();
      const yaw = Math.atan2(d.dot(lf), d.dot(fw)) / D2R;
      const lim = pl.group === 'cello' ? 28 : 16;
      pl.glanceYaw = clamp(yaw * 0.55, -lim, lim);
    }
  }

  let glanceDone = false;
  function update(segSeconds) {
    if (!params.enabled || !players.length) return;
    const t0 = performance.now();
    if (!glanceDone) { glanceSetup(); glanceDone = true; }
    let t = segSeconds % T; if (t < 0) t += T;
    for (const pl of players) {
      if (pl.pv !== version || !pl.tr) buildPlayer(pl);
      UPw.setFromMatrixColumn(pl.root.matrixWorld, 1).normalize(); FWw.setFromMatrixColumn(pl.root.matrixWorld, 2).normalize(); LFw.setFromMatrixColumn(pl.root.matrixWorld, 0).normalize();
      pose(pl, t);
    }
    const ms = performance.now() - t0;
    stats.ms = ms; stats.msAvg = stats.msAvg ? stats.msAvg * 0.97 + ms * 0.03 : ms;
  }

  // ---------------------------------------------------------------- read-outs (checks)
  function debug(name) { const pl = players.find((p) => p.name === name); return pl ? { ...pl.cur, np: undefined, contact: undefined, uMax: pl.uMax.slice(), reach0: pl.reach0, glanceYaw: pl.glanceYaw } : null; }
  // stroke position read off the current pose of ANY mode: the hair point nearest the played string, frog 0 .. tip 1
  function bowU(name) {
    const pl = players.find((p) => p.name === name); if (!pl) return null;
    pl.root.updateMatrixWorld(true);
    const Mi = instMesh(M[0], pl), Minv = M[1].copy(Mi).invert();
    const Mm = M[2].multiplyMatrices(pl.b.bow.matrixWorld, pl.bow.rel);
    const hf = V[0].copy(pl.bow.hairFrog).applyMatrix4(Mm).applyMatrix4(Minv), ht = V[1].copy(pl.bow.hairTip).applyMatrix4(Mm).applyMatrix4(Minv);
    const ax = V[2].copy(ht).sub(hf); const hl = ax.length(); ax.multiplyScalar(1 / hl);
    // nearest string line to the hair
    let best = 1e9, bu = 0, bs = 0;
    for (let s = 0; s < 4; s++) {
      const S = pl.inst.strings[s];
      const d2 = V[3].copy(S.B).sub(S.N), r = V[4].copy(hf).sub(S.N);
      const a = 1, e = d2.dot(d2), f = d2.dot(r), c = ax.dot(r), bb = ax.dot(d2), den = a * e - bb * bb;
      let sc = den > 1e-12 ? (bb * f - c * e) / den : 0; sc = clamp(sc, 0, hl);
      let tt = clamp((bb * sc + f) / e, 0, 1);
      const p1 = V[5].copy(hf).addScaledVector(ax, sc), p2 = V[6].copy(S.N).addScaledVector(d2, tt);
      const dd = p1.distanceTo(p2);
      if (dd < best) { best = dd; bu = sc / hl; bs = s; }
    }
    return { u: bu, s: bs, dist: best * 1000 };
  }

  // ---------------------------------------------------------------- parameters
  function exportParams() { return JSON.parse(JSON.stringify(params)); }
  function importParams(o) { importInto(params, o); version++; }
  function reset() { const en = params.enabled; const d = procplayDefaults(); for (const k of Object.keys(params)) delete params[k]; Object.assign(params, d); params.enabled = en; version++; }
  function set(key, value, player) {
    if (key === 'enabled') { params.enabled = !!value; return; }
    if (!PROCPLAY_KEYS.includes(key)) return;
    if (player && player !== 'all') (params.players[player] ||= {})[key] = +value;
    else { params[key] = +value; for (const o of Object.values(params.players)) delete o[key]; }
    version++;
  }
  function get(key, player) { const pl = players.find((p) => p.name === player); return pl ? resolve(pl)[key] : params[key]; }

  return { params, stats, attach, update, debug, bowU, exportParams, importParams, reset, set, get, T,
    get players() { return players.map((p) => p.name); }, _players: players };
}

// height field of an instrument (all its meshes, in the main mesh's space): per (x, along) cell the lowest and highest
// surface and the distance to the outline (same as the corrector's)
function buildHF(bone, main, cell) {
  const inv = new THREE.Matrix4().copy(main.matrixWorld).invert();
  const tris = [];
  const box = new THREE.Box3();
  bone.traverse((o) => {
    if (!o.isMesh || o.layers.mask !== 1 || o.userData.lookShell) return;
    const g = o.geometry, P = g.attributes.position, rel = new THREE.Matrix4().multiplyMatrices(inv, o.matrixWorld);
    const pts = []; for (let i = 0; i < P.count; i++) { const v = new THREE.Vector3().fromBufferAttribute(P, i).applyMatrix4(rel); pts.push(v); box.expandByPoint(v); }
    const idx = g.index ? g.index.array : null, n = idx ? idx.length : P.count;
    for (let i = 0; i < n; i += 3) tris.push([pts[idx ? idx[i] : i], pts[idx ? idx[i + 1] : i + 1], pts[idx ? idx[i + 2] : i + 2]]);
  });
  const x0 = box.min.x - cell, z0 = box.min.z - cell, nx = Math.ceil((box.max.x - x0) / cell) + 2, nz = Math.ceil((box.max.z - z0) / cell) + 2;
  const lo = new Float32Array(nx * nz).fill(1e9), hi = new Float32Array(nx * nz).fill(-1e9);
  const p = new THREE.Vector3();
  for (const [a, b, c] of tris) {
    const e = Math.max(a.distanceTo(b), b.distanceTo(c), c.distanceTo(a));
    const k = Math.min(Math.ceil(e / (cell * 0.7)), 60);
    for (let i = 0; i <= k; i++) for (let j = 0; j <= k - i; j++) {
      const u = i / k || 0, v = j / k || 0;
      p.copy(a).multiplyScalar(1 - u - v).addScaledVector(b, u).addScaledVector(c, v);
      const ix = Math.floor((p.x - x0) / cell), iz = Math.floor((p.z - z0) / cell), id = iz * nx + ix;
      if (p.y < lo[id]) lo[id] = p.y; if (p.y > hi[id]) hi[id] = p.y;
    }
  }
  const ed = new Float32Array(nx * nz);
  for (let i = 0; i < ed.length; i++) ed[i] = lo[i] < 1e8 ? 1e6 : 0;
  for (let z = 0; z < nz; z++) for (let x = 0; x < nx; x++) { const i = z * nx + x; if (!ed[i]) continue; let d = ed[i]; if (x) d = Math.min(d, ed[i - 1] + 1); if (z) d = Math.min(d, ed[i - nx] + 1); if (x && z) d = Math.min(d, ed[i - nx - 1] + 1.414); if (z && x < nx - 1) d = Math.min(d, ed[i - nx + 1] + 1.414); ed[i] = d; }
  for (let z = nz - 1; z >= 0; z--) for (let x = nx - 1; x >= 0; x--) { const i = z * nx + x; if (!ed[i]) continue; let d = ed[i]; if (x < nx - 1) d = Math.min(d, ed[i + 1] + 1); if (z < nz - 1) d = Math.min(d, ed[i + nx] + 1); if (x < nx - 1 && z < nz - 1) d = Math.min(d, ed[i + nx + 1] + 1.414); if (x && z < nz - 1) d = Math.min(d, ed[i + nx - 1] + 1.414); ed[i] = d; }
  for (let i = 0; i < ed.length; i++) ed[i] = Math.max(ed[i] - 0.5, 0) * cell;
  return { x0, z0, nx, nz, cell, lo, hi, ed };
}

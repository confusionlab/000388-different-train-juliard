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
import { RIGS, INSTRUMENTS, PP_KINDS, PP_PLAYERS, HOLD_SPEC, HOLD, PP_MEASURED, HOLD_KIND, LH_HAND } from './procplay_rigs.js';
import { solveFingering, fingeringStats, OPEN } from './procplay_fingering.js';

const D2R = Math.PI / 180;
const TAU = Math.PI * 2;
const RATE = 120;                                   // track samples per second
const clamp = (x, a, b) => (x < a ? a : x > b ? b : x);
const sstep = (x) => { x = clamp(x, 0, 1); return x * x * (3 - 2 * x); };
const mjerk = (x) => { x = clamp(x, 0, 1); return x * x * x * (x * (x * 6 - 15) + 10); };   // minimum-jerk / quintic 0..1
const PAD_T = 0.72;                                  // the fingertip pad: this far along the end phalanx, on its palm side
const TIP_DOWN = 0.94, TIP_SIDE = 0.34;              // a stopping fingertip comes down at ~70 deg to the fingerboard
const TIP_W = 0.012, TIP_WC = 0.006;
const BOWFIT_W = [0.15, 0.25, 0.1, 0.15, 0.35];       // the bow hand's fit to its contacts: index, middle, ring, pinky, thumb                 // weight of that direction (m per unit) and of the DIP-PIP coupling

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
  // notes, fingering and hands (procplay_notes.json / score_notes.json -> procplay_fingering.js -> per-frame finger IK)
  { key: 'fingering', min: 0, max: 1, step: 1, def: 1, label: 'left hand from the notes and the fingering solver (0 = from the capture\'s finger estimate)' },
  { key: 'noteConf', min: 0, max: 1, step: 0.05, def: 0.35, label: 'notes read with less confidence than this get a plausible fingering (capture string and finger) instead of their pitch' },
  { key: 'bowString', min: 0, max: 1, step: 1, def: 1, label: 'the bow plays the string the fingering chose (0 = the capture\'s string estimate)' },
  { key: 'fingerCurve', min: 0.3, max: 1.2, step: 0.05, def: 0.8, label: 'finger curvature: end joint bend as a share of the middle joint\'s' },
  { key: 'prePlace', min: 0, max: 120, step: 5, def: 35, label: 'a finger is down this long before its note sounds, ms (measured 20-50)' },
  { key: 'keepDown', min: 0, max: 1, step: 1, def: 1, label: 'lower fingers stay down while higher ones play on the same string (and across strings in figures)' },
  { key: 'guide', min: 0, max: 1, step: 1, def: 1, label: 'shifts: the last finger slides along the string as a guide' },
  { key: 'handFit', min: 0, max: 1, step: 0.05, def: 1, label: 'hands placed so the down fingers reach their stops and the bow thumb / middle their contacts' },
  { key: 'collide', min: 0, max: 1, step: 1, def: 1, label: 'fingers kept out of the fingerboard and clear of the strings they do not stop' },
  { key: 'hover', min: 0.3, max: 2.5, step: 0.05, def: 1, label: 'lifted fingers hover this high (x 9 mm violin / viola, 12 mm cello)' },
  { key: 'bowFingerFlex', min: 0, max: 2, step: 0.05, def: 1, label: 'bow-hand fingers flex at the frog and extend at the tip' },
  { key: 'pinkyLight', min: 0, max: 2, step: 0.05, def: 1, label: 'bow pinky lightens (lifts, straightens) towards the tip' },
  { key: 'indexAccent', min: 0, max: 2, step: 0.05, def: 1, label: 'bow index presses into accents (pronation)' },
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

// natural finger offsets from finger 1 (semitones) in a position: violin / viola; cello by hand shape (closed, forward and
// backward extension)
const NAT_CHIN = [0, 2, 3, 5], NAT_CELLO = [[0, 1, 2, 3], [0, 2, 3, 4], [-1, 1, 2, 3]];
const LH_ADJ0 = { x: 0, y: 0, pitch: 0, lean: 0, roll: 0, ls: 0, xs: 0, ys: 0 };
const NAT_MCP = 0.8, NAT_PIP = 1.1, NATW = 6;          // natural left-hand finger posture the calibration prefers (rad)
// the left hand from the fingering: hand position with shifts (arriving prePlace before the note), the cello's hand shape,
// and per finger its string, its stop (semitones above the open string) and how far down it is, every 1/120 s
//   * the stopping finger is down prePlace before its note (dropping over fingerDrop) and stays down while idiomatic
//     (keepDown): while higher fingers play on the same string, across strings in quick figures, for repeated notes; it lifts
//     before a lower note sounds on its string, when it is needed elsewhere, at a shift, in a rest
//   * at a shift the finger that played the note before slides with the hand as a guide (lightly down), the new finger drops
//   * free fingers hover over their natural places in the position, over the (smoothed) sounding string
function handTracks(tr, fing, P, info, L, rest) {
  const cel = info.cello, pre = P.prePlace / 1000, drop = P.fingerDrop / 1000, lift = P.fingerLift / 1000, shiftDur = P.shiftTime / 1000;
  const N = fing.length;
  const shiftOf = new Array(N).fill(null);
  for (let k = 1; k < N; k++) {
    const a = fing[k - 1], b = fing[k];
    if (b.pos === a.pos) continue;
    const tE = b.t0 - pre, gap = b.t0 - a.t1;
    const D = gap > 0.3 ? Math.min(shiftDur, gap * 0.8) : clamp(Math.min(shiftDur, 0.7 * Math.max(b.t0 - a.t0, 0.06)), 0.05, shiftDur);
    shiftOf[k] = [tE - D, tE, a.pos, b.pos];
  }
  const stepTrack = (key, dflt) => {
    const a = new Float32Array(L).fill(fing[0][key] ?? dflt);
    for (let k = 1; k < N; k++) {
      const v0 = fing[k - 1][key] ?? dflt, v1 = fing[k][key] ?? dflt;
      if (v0 === v1) continue;
      const [tS, tE] = shiftOf[k] || [fing[k].t0 - pre - 0.08, fing[k].t0 - pre];
      const iE = Math.min(L, Math.ceil(tE * RATE) + 1);
      for (let i = Math.max(0, Math.floor(tS * RATE)); i < iE; i++) a[i] = v0 + (v1 - v0) * mjerk((i / RATE - tS) / Math.max(tE - tS, 1e-3));
      for (let i = Math.max(0, iE); i < L; i++) a[i] = v1;
    }
    return a;
  };
  tr.pos = stepTrack('pos', 2);
  tr.ext = cel ? stepTrack('ext', 0) : null;
  tr.shift = new Float32Array(L);
  for (let i = 1; i < L - 1; i++) tr.shift[i] = clamp(Math.abs(tr.pos[i + 1] - tr.pos[i - 1]) * RATE / 30, 0, 1);
  gaussInPlace(tr.shift, 4);
  // the hand frame's place is the position (anatomical hands span the pattern: no pivoting), except that the hand opens around
  // a stretch: for a stopping finger off its natural place in the position (low 1, extended 4, ...) the frame moves half the
  // stretch towards it for that note (eased as the finger drops); open strings keep it
  {
    const natOf = (x) => (cel ? NAT_CELLO[x.ext > 0 ? 1 : x.ext < 0 ? 2 : 0] : NAT_CHIN)[x.f - 1];
    const keys = [];
    for (let k = 0; k < N; k++) {
      const x = fing[k];
      const h = x.f > 0 ? x.pos + 0.5 * clamp(x.n - x.pos - natOf(x), -1.5, 1.5) : (keys.length ? keys[keys.length - 1][1] : x.pos);
      if (!keys.length || Math.abs(h - keys[keys.length - 1][1]) > 1e-3) keys.push([x.t0, h, shiftOf[k]]);
    }
    const a = new Float32Array(L).fill(keys.length ? keys[0][1] : 2);
    for (let e = 1; e < keys.length; e++) {
      const [t, v1, sh] = keys[e], v0 = keys[e - 1][1];
      const tE = t - pre, tS = sh ? sh[0] : tE - Math.min(drop + 0.04, 0.6 * Math.max(t - keys[e - 1][0], 0.05));
      const iE = Math.min(L, Math.ceil(tE * RATE) + 1);
      for (let i = Math.max(0, Math.floor(tS * RATE)); i < iE; i++) a[i] = v0 + (v1 - v0) * mjerk((i / RATE - tS) / Math.max(tE - tS, 1e-3));
      for (let i = Math.max(0, iE); i < L; i++) a[i] = v1;
    }
    tr.hpos = a;
  }
  const nat = (k, i) => tr.pos[i] + (cel ? NAT_CELLO[tr.ext[i] > 0.5 ? 1 : tr.ext[i] < -0.5 ? 2 : 0][k] : NAT_CHIN[k]);
  // the sounding note per sample (finger, string, stop) and the smoothed string the free fingers hover over
  tr.stop = new Uint8Array(L); tr.sn = new Float32Array(L);
  const sFree = new Float32Array(L);
  {
    let e = 0;
    for (let i = 0; i < L; i++) {
      const t = i / RATE; while (e + 1 < N && fing[e + 1].t0 - pre <= t) e++;
      const x = fing[e], inNote = t >= x.t0 - pre && t <= x.t1 + 0.02;
      tr.stop[i] = inNote ? x.f : 0; tr.sn[i] = x.n; sFree[i] = x.s;
    }
    gaussInPlace(sFree, 0.25 * RATE);
    tr.sHand = sFree;
  }
  // which finger is sounding, as four continuous weights (eased over ~25 ms): the hand placement leans on them
  tr.sw = [0, 1, 2, 3].map((k) => { const a = new Float32Array(L); for (let i = 0; i < L; i++) a[i] = tr.stop[i] === k + 1 ? 1 : 0; return gaussInPlace(a, 3); });
  // down intervals per finger
  const IV = [[], [], [], []];
  for (let i = 0; i < N; i++) {
    const x = fing[i], k = x.f - 1;
    if (k < 0) continue;
    const a = x.t0 - pre;
    let b = x.t1, guide = null;
    for (let j = i + 1; j < N; j++) {
      const y = fing[j], prev = fing[j - 1];
      if (y.t0 - prev.t1 > 0.4) { b = prev.t1; break; }                              // a rest
      if (shiftOf[j]) {                                                                // a shift: lift, or guide
        b = Math.max(shiftOf[j][0], a + 0.02);
        if (P.guide > 0 && prev.f === x.f && prev.s === x.s && prev.n === x.n) guide = shiftOf[j];
        break;
      }
      if (y.f === x.f) { if (y.s === x.s && y.n === x.n) { b = y.t1; continue; } b = y.t0 - pre - drop * 0.6; break; }   // needed elsewhere
      if (y.s === x.s && (y.n <= x.n || y.f < x.f)) { b = y.t0 - pre * 0.5 - 0.01; break; }                            // a lower note on its string
      if (P.keepDown < 0.5) { b = Math.min(b, prev.t1); break; }
      if (y.s !== x.s && (j - i > 6 || y.t0 - x.t1 > 0.6)) { b = y.t0; break; }
      if (y.t0 - x.t0 > 2.5) { b = y.t0; break; }
      b = y.t1;
    }
    const list = IV[k], last = list[list.length - 1];
    if (last && last.s === x.s && last.n === x.n && last.b >= a - 0.02 && !last.guide) { last.b = Math.max(last.b, b); last.guide = guide; continue; }
    list.push({ a, b: Math.max(b, a + 0.02), s: x.s, n: x.n, pos: x.pos, guide });
  }
  tr.fS = []; tr.fN = []; tr.fD = [];
  for (let k = 0; k < 4; k++) {
    const S = new Float32Array(L), Nn = new Float32Array(L), Dd = new Float32Array(L), list = IV[k];
    let m = -1;
    for (let i = 0; i < L; i++) {
      const t = i / RATE;
      while (m + 1 < list.length && list[m + 1].a - drop <= t) m++;
      const natN = nat(k, i), natS = sFree[i];
      let s = natS, n = natN, d = 0;
      const I = m >= 0 ? list[m] : null, gEnd = I ? (I.guide ? I.guide[1] : I.b) : -1;
      if (I && t <= gEnd + lift) {
        s = I.s; n = I.n;
        const gi = I.guide && t > I.b;
        if (gi) n = I.n + (tr.pos[i] - I.pos);                                         // the guide slides with the hand
        if (t < I.a) d = mjerk((t - (I.a - drop)) / drop);
        else if (t <= I.b) d = 1;
        else if (gi && t <= gEnd) d = 0.8;
        else d = (I.guide ? 0.8 : 1) * (1 - mjerk((t - gEnd) / lift));
      } else {
        // free: from where it was lifted to its natural place, then to its next note's place in the last 0.2 s
        if (I) { const w = 1 - mjerk((t - gEnd - lift) / 0.15); if (w > 0) { const pn = I.guide ? I.n + (I.guide[3] - I.pos) : I.n; s = natS + (I.s - natS) * w; n = natN + (pn - natN) * w; } }
        const J = list[m + 1];
        if (J) { const w = mjerk((t - (J.a - drop - 0.2)) / 0.2); if (w > 0) { s += (J.s - s) * w; n += (J.n - n) * w; } }
      }
      const r = rest[i];
      S[i] = s + (natS - s) * r; Nn[i] = n + (natN - n) * r; Dd[i] = d * (1 - 0.85 * r);
    }
    tr.fS.push(gaussInPlace(S, 2)); tr.fN.push(gaussInPlace(Nn, 2)); tr.fD.push(Dd);
  }
  tr.iv = IV;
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
  tr.uL = gaussInPlace(Float32Array.from(u), 0.06 * RATE);          // (for the hand's lead over the stick)
  tr.dyn = gaussInPlace(dynS, 0.2 * RATE);
  // accents (the bow index presses into the stick): a stroke clearly louder than the one before, and the first stroke of a
  // run; quick attack, ~150 ms decay
  tr.acc = new Float32Array(L);
  {
    let sj = 0, prevD = 0.4;
    for (const K of turns) for (let k = 0; k + 1 < K.length; k++) {
      const d = ev.dyn?.[sj++] ?? 0.4, a = Math.min(clamp((d - prevD - 0.06) / 0.25, 0, 1) + (k === 0 ? 0.5 : 0), 1); prevD = d;
      if (a <= 0) continue;
      const t0 = K[k][0];
      for (let i = Math.max(0, Math.floor((t0 - 0.03) * RATE)); i < Math.min(L, Math.ceil((t0 + 0.6) * RATE)); i++) {
        const t = i / RATE - t0, v = a * (t < 0 ? 1 + t / 0.03 : Math.exp(-t / 0.15));
        if (v > tr.acc[i]) tr.acc[i] = v;
      }
    }
  }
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
  tr.playS = new Float32Array(L); for (let i = 0; i < L; i++) tr.playS[i] = on[i] * (1 - rest[i]); gaussInPlace(tr.playS, 0.08 * RATE);
  // ---- string level: smooth crossings centred a little before the event. With the fingering on, the bow plays the strings
  // the fingering chose for the notes (bow and left hand agree by construction; the solver keeps them near the capture's)
  const fing = info.fing, useF = !!(fing && fing.length && P.fingering > 0);
  let sList = (ev?.strings || [[0, 1.5]]).map(([t, s]) => [t, s]);
  if (useF && P.bowString > 0) {
    sList = [[0, fing[0].s]];
    for (let k = 1; k < fing.length; k++) if (fing[k].s !== sList[sList.length - 1][1]) sList.push([fing[k].t0, fing[k].s]);
  }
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
  // ---- left hand from the notes and the fingering (procplay_fingering.js): hand position with shifts, every finger's
  // string / stop / down track, the stopping finger; else from the capture's finger estimate (below)
  let notes = ev?.notes || [[0, 0]];
  if (useF) {
    handTracks(tr, fing, P, info, L, rest);
    notes = [];
    for (let k = 0; k < fing.length; k++) {
      notes.push([fing[k].t0, fing[k].f]);
      if (k + 1 < fing.length && fing[k + 1].t0 - fing[k].t1 > 0.05) notes.push([fing[k].t1, 0]);
    }
    if (!notes.length || notes[0][0] > 0) notes.unshift([0, 0]);
  } else {
  // ---- left-hand position (semitone of the first finger), eased shifts that arrive as the new note starts
  tr.pos = easedSteps(L, ev?.pos || [[0, 2]], ms('shiftTime'), ms('shiftTime') * 0.35);
  tr.shift = new Float32Array(L);                   // 0..1 while shifting (fingers lighten)
  for (let i = 1; i < L - 1; i++) tr.shift[i] = clamp(Math.abs(tr.pos[i + 1] - tr.pos[i - 1]) * RATE / 30, 0, 1);
  gaussInPlace(tr.shift, 4);
  // ---- left fingers down (finger k+1 and those below it), drops lead the note, lifts follow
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
  }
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
  const all = [tr.u, tr.uS, tr.uL, tr.playS, tr.dyn, tr.on, tr.rest, tr.s, tr.sArm, tr.sp, tr.pos, tr.shift, ...(tr.fdn || []), ...(tr.fS || []), ...(tr.fN || []), ...(tr.fD || []), ...(tr.ext ? [tr.ext] : []), ...(tr.sHand ? [tr.sHand, tr.hpos] : []), ...(tr.sw || []), tr.acc, tr.vib, tr.vibEnv, tr.breath, tr.nod, tr.glance, tr.lean, tr.shiftR, tr.shiftY, tr.rel, tr.instLift, tr.tiltOS];
  const nb = Math.round(0.5 * RATE), iT = Math.floor(T * RATE);
  for (const a of all) {
    for (let k = 0; k <= nb; k++) { const i = iT - nb + k; if (i < 0 || i >= L) continue; const w = mjerk(k / nb); a[i] = a[i] * (1 - w) + a[0] * w; }
    for (let i = iT + 1; i < L; i++) a[i] = a[0];
  }
  return tr;
}

// ---------------------------------------------------------------- the engine
export function createProcPlay(events, userParams = {}, opts = {}) {
  // opts.notes: note events per player (score_notes.json, else procplay_notes.json): fingering and hands follow them
  const notesData = opts.notes || null;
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
    bone.quaternion.copy(qp).invert().multiply(Q[22]).normalize();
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
    upper.quaternion.copy(qP).invert().multiply(qA2).normalize();
    lower.quaternion.copy(qA2).invert().multiply(qF2).normalize();
    if (qT) end.quaternion.copy(qF2).invert().multiply(qT).normalize();
    return E;
  }

  // fingers: own FK and CCD on hinge joints (used at attach to fill the angle tables)
  // the chain's base frame: the hand, or the hand x its metacarpal (at its current local pose; MetaHuman rigs)
  function fingerFK(fz, Hp, Hq, ws) {
    const QB = fz.QB || (fz.QB = new THREE.Quaternion());
    if (fz.meta) QB.copy(Hq).multiply(fz.meta.quaternion); else QB.copy(Hq);
    let qp = QB;
    for (let j = 0; j < 3; j++) {
      const ql = fz.ql[j];
      ql.copy(fz.qb[j]);
      if (j === 0) ql.multiply(Q[9].setFromAxisAngle(fz.abd, fz.abdAng));
      ql.multiply(Q[9].setFromAxisAngle(fz.flex[j], fz.ang[j]));
      if (j === 0) {
        fz.P[0].copy(fz.pos[0]).multiplyScalar(ws).applyQuaternion(QB);
        if (fz.meta) fz.P[0].add(V[29].copy(fz.meta.position).multiplyScalar(ws).applyQuaternion(Hq));
        fz.P[0].add(Hp);
      }
      fz.W[j].copy(qp).multiply(ql);
      qp = fz.W[j];
      fz.P[j + 1].copy(fz.pos[j + 1]).multiplyScalar(ws).applyQuaternion(qp).add(fz.P[j]);
    }
  }
  // a point of the finger after fingerFK: on segment `seg` at fraction t, `pad` (m, character size) towards the palm side
  function fingerPoint(fz, seg, t, pad, out) {
    out.copy(fz.P[seg]).lerp(fz.P[seg + 1], t);
    if (pad) {
      const d = V[27].copy(fz.P[seg + 1]).sub(fz.P[seg]).normalize(), k = V[28].copy(fz.flex[seg]).applyQuaternion(fz.W[seg]);
      out.addScaledVector(k.cross(d).normalize(), pad);
    }
    return out;
  }
  // per-frame finger IK on a contact point (the pad, or a point of the middle phalanx): damped least squares on MCP flexion,
  // MCP abduction and PIP flexion, the end joint coupled to the PIP (curve: natural finger curvature), joint limits; a few
  // iterations from the current angles (a good guess from the tables) put the contact on its target to a fraction of a mm
  // unknowns: MCP flexion, PIP flexion, DIP flexion, MCP abduction. Rows: the contact point onto T (m); optionally the end
  // phalanx's direction onto dirT (weight wo, m per unit: fingertips coming down onto the string, not lying flat across the
  // board); the DIP coupled to the PIP (curve: natural curvature; weight wc, stiff unless a direction is asked for)
  // a small dense solve (n x n+1 augmented, in place, partial pivoting) -> out; false if singular
  const NE6 = new Float64Array(42), XS6 = new Float64Array(6), ROW6 = new Float64Array(18), E3 = new Float64Array(3);
  function solveN(A, n, out) {
    const m = n + 1;
    for (let c = 0; c < n; c++) {
      let pr = c; for (let r = c + 1; r < n; r++) if (Math.abs(A[r * m + c]) > Math.abs(A[pr * m + c])) pr = r;
      if (Math.abs(A[pr * m + c]) < 1e-30) return false;
      if (pr !== c) for (let q = 0; q < m; q++) { const t = A[c * m + q]; A[c * m + q] = A[pr * m + q]; A[pr * m + q] = t; }
      for (let r = c + 1; r < n; r++) { const f = A[r * m + c] / A[c * m + c]; for (let q = c; q < m; q++) A[r * m + q] -= f * A[c * m + q]; }
    }
    for (let c = n - 1; c >= 0; c--) { let v = A[c * m + n]; for (let q = c + 1; q < n; q++) v -= A[c * m + q] * out[q]; out[c] = v / A[c * m + c]; }
    return true;
  }
  const NE = new Float64Array(20), CX = new Float64Array(4), CY = new Float64Array(4), CZ = new Float64Array(4), OX = new Float64Array(4), OY = new Float64Array(4), OZ = new Float64Array(4), XS = new Float64Array(4);
  const A0R = new Float64Array(4);
  let SOLVE_REG = 0.004;
  const ABD_REG = 100;                                 // (x SOLVE_REG^2 for abduction: 10 x the pull)                                // m per rad: pulls every finger solve towards its (smooth) starting guess
  function solvePad(fz, Hp, Hq, ws, T, seg, t, pad, curve, iters, minPip = 0, dirT = null, wo = 0, wc = 0) {
    const E = V[30], r = V[34], k = V[35], d3 = V[26];
    const wcc = (wc || 0.05) * ws, rg2 = (SOLVE_REG * ws) ** 2;
    A0R[0] = fz.ang[0]; A0R[1] = fz.ang[1]; A0R[2] = fz.ang[2]; A0R[3] = fz.abdAng;
    if (!dirT && curve > 0) fz.ang[2] = clamp(fz.ang[1] * curve, fz.lim[2][0], fz.lim[2][1]);
    let err = 0;
    for (let it = 0; it <= iters; it++) {
      // (the direction shapes the first iterations; the last ones put the contact exactly on its target)
      const woo = dirT && it < iters - 1 ? wo * ws : 0;
      fingerFK(fz, Hp, Hq, ws);
      fingerPoint(fz, seg, t, pad, E);
      const ex = T.x - E.x, ey = T.y - E.y, ez = T.z - E.z;
      err = Math.sqrt(ex * ex + ey * ey + ez * ez);
      if (it === iters || (woo === 0 && err < 2e-5 * ws)) break;
      // position columns: axis x (E - joint), for the joints proximal to the contact's segment
      for (let j = 0; j < 4; j++) {
        if (j < 3 && j > seg) { CX[j] = CY[j] = CZ[j] = OX[j] = OY[j] = OZ[j] = 0; continue; }
        if (j < 3) k.copy(fz.flex[j]).applyQuaternion(fz.W[j]); else k.copy(fz.abd).applyQuaternion(Q[12].copy(fz.QB).multiply(fz.qb[0]));
        r.copy(E).sub(fz.P[j < 3 ? j : 0]);
        CX[j] = k.y * r.z - k.z * r.y; CY[j] = k.z * r.x - k.x * r.z; CZ[j] = k.x * r.y - k.y * r.x;
        if (dirT && woo > 0) { d3.copy(fz.P[3]).sub(fz.P[2]).normalize(); OX[j] = k.y * d3.z - k.z * d3.y; OY[j] = k.z * d3.x - k.x * d3.z; OZ[j] = k.x * d3.y - k.y * d3.x; }
      }
      let eox = 0, eoy = 0, eoz = 0;
      if (dirT && woo > 0) { d3.copy(fz.P[3]).sub(fz.P[2]).normalize(); const dd = d3.dot(dirT); eox = dirT.x - d3.x * dd; eoy = dirT.y - d3.y * dd; eoz = dirT.z - d3.z * dd; }
      const rc = curve * fz.ang[1] - fz.ang[2];
      const lam = 1e-6 * ws * ws + 0.02 * err * err;
      // normal equations (4 x 5, augmented), coupling row C = [0, -curve, 1, 0]
      for (let a = 0; a < 4; a++) {
        const Ca = a === 1 ? -curve : a === 2 ? 1 : 0;
        for (let b = 0; b < 4; b++) {
          const Cb = b === 1 ? -curve : b === 2 ? 1 : 0;
          NE[a * 5 + b] = CX[a] * CX[b] + CY[a] * CY[b] + CZ[a] * CZ[b] + woo * woo * (OX[a] * OX[b] + OY[a] * OY[b] + OZ[a] * OZ[b]) + wcc * wcc * Ca * Cb + (a === b ? lam + rg2 * (a === 3 ? ABD_REG : 1) : 0);
        }
        // (abduction barely moves a contact: ill-conditioned, so it is held much closer to its guess)
        const cur = a === 0 ? fz.ang[0] : a === 1 ? fz.ang[1] : a === 2 ? fz.ang[2] : fz.abdAng;
        NE[a * 5 + 4] = CX[a] * ex + CY[a] * ey + CZ[a] * ez + woo * woo * (OX[a] * eox + OY[a] * eoy + OZ[a] * eoz) + wcc * wcc * Ca * rc + rg2 * (a === 3 ? ABD_REG : 1) * (A0R[a] - cur);
      }
      // Gaussian elimination with partial pivoting
      let ok = true;
      for (let c = 0; c < 4 && ok; c++) {
        let pr = c; for (let rr = c + 1; rr < 4; rr++) if (Math.abs(NE[rr * 5 + c]) > Math.abs(NE[pr * 5 + c])) pr = rr;
        if (Math.abs(NE[pr * 5 + c]) < 1e-30) { ok = false; break; }
        if (pr !== c) for (let q = 0; q < 5; q++) { const tmp = NE[c * 5 + q]; NE[c * 5 + q] = NE[pr * 5 + q]; NE[pr * 5 + q] = tmp; }
        for (let rr = c + 1; rr < 4; rr++) { const f = NE[rr * 5 + c] / NE[c * 5 + c]; for (let q = c; q < 5; q++) NE[rr * 5 + q] -= f * NE[c * 5 + q]; }
      }
      if (!ok) break;
      for (let c = 3; c >= 0; c--) { let v = NE[c * 5 + 4]; for (let q = c + 1; q < 4; q++) v -= NE[c * 5 + q] * XS[q]; XS[c] = v / NE[c * 5 + c]; }
      const st = Math.min(1, 0.5 / Math.max(Math.abs(XS[0]), Math.abs(XS[1]), Math.abs(XS[2]), Math.abs(XS[3]), 1e-9));
      const a0 = fz.ang[0] + XS[0] * st, a1 = fz.ang[1] + XS[1] * st, a2 = fz.ang[2] + XS[2] * st, ab = fz.abdAng + XS[3] * st;
      fz.ang[0] = clamp(a0, fz.lim[0][0], fz.lim[0][1]); fz.ang[1] = clamp(a1, Math.max(fz.lim[1][0], minPip), fz.lim[1][1]);
      fz.ang[2] = clamp(a2, fz.lim[2][0], fz.lim[2][1]); fz.abdAng = clamp(ab, fz.abdLim[0], fz.abdLim[1]);
      if (fz.ang[0] !== a0 || fz.ang[1] !== a1 || fz.ang[2] !== a2 || fz.abdAng !== ab) fz.sat++;
    }
    return err;
  }
  // collision pass after the pad solve, per finger (instrument frame, bind units): the fingerboard's surface (the string plane
  // minus the action) and the strings as capsules (radius strR). Sample points of the middle and end phalanx (skin radius
  // tapering over the fingertip) must stay above the surface and clear every string by CLEAR, except the stopping pad on its
  // own string; the worst point is pushed out by a least-squares joint step that keeps the pad where it is (weighted rows).
  const CLEAR = 0.001, COL_T = [[1, 0.0], [1, 0.5], [2, 0.0], [2, 0.4], [2, PAD_T], [2, 0.88]];
  const PJ = new Float64Array(12), DJ = new Float64Array(12);
  const NBT = [[1, 0.0], [1, 0.5], [2, 0.0], [2, 0.4], [2, PAD_T]], NBP = NBT.map(() => new THREE.Vector3());
  // every violating point adds its rows (pushed out by its depth along V[43]; point V[44]): the step is continuous in the
  // depths, never a switch between points
  function collRows(fz, ws, Mi, seg, need) {
    const pw = V[44], dirW = V[46], q = V[48], k = V[49];
    dirW.copy(V[43]).transformDirection(Mi).multiplyScalar(need * ws * 1.05);
    for (let j = 0; j < 4; j++) {
      if (j < 3) k.copy(fz.flex[j]).applyQuaternion(fz.W[j]); else k.copy(fz.abd).applyQuaternion(Q[12].copy(fz.QB).multiply(fz.qb[0]));
      const P0 = fz.P[j < 3 ? j : 0], prox = j === 3 || j <= seg;
      q.crossVectors(k, V[39].copy(pw).sub(P0));
      PJ[j * 3] = prox ? q.x : 0; PJ[j * 3 + 1] = prox ? q.y : 0; PJ[j * 3 + 2] = prox ? q.z : 0;
    }
    for (let a = 0; a < 4; a++) {
      for (let b = 0; b < 4; b++) NE[a * 5 + b] += PJ[a * 3] * PJ[b * 3] + PJ[a * 3 + 1] * PJ[b * 3 + 1] + PJ[a * 3 + 2] * PJ[b * 3 + 2];
      NE[a * 5 + 4] += PJ[a * 3] * dirW.x + PJ[a * 3 + 1] * dirW.y + PJ[a * 3 + 2] * dirW.z;
    }
  }
  function collideFinger(pl, fz, Hp, Hq, ws, Mi, Minv, ownS, pressing, passes = 4, padT = null, nb = null) {
    // (the neighbouring finger solved before this one: its points, world)
    if (nb) for (let c = 0; c < NBT.length; c++) fingerPoint(nb, NBT[c][0], NBT[c][1], 0, NBP[c]);
    const LH = LH_HAND[pl.kind], nut = pl.inst.I.markers.nut[1], I = pl.inst;
    const pw = V[44], pc = V[45], dirW = V[46], pad = V[47], q = V[48], k = V[49], best = V[43];
    let worst = 0;
    for (let pass = 0; pass < passes; pass++) {
      fingerFK(fz, Hp, Hq, ws);
      fingerPoint(fz, 2, PAD_T, 0, pad);
      for (let i = 0; i < 20; i++) NE[i] = 0;
      worst = 0; let nv = 0;
      for (let c = 0; c < COL_T.length; c++) {
        const seg = COL_T[c][0], t = COL_T[c][1];
        const r = seg === 2 && t > PAD_T ? fz.padR[2] * Math.sqrt(Math.max(0, 1 - ((t - PAD_T) / (1 - PAD_T)) ** 2)) : fz.padR[seg];
        fingerPoint(fz, seg, t, 0, pw); pc.copy(pw).applyMatrix4(Minv);
        const yy = -pc.z;
        if (yy >= I.yFbEnd && yy <= nut) {
          const s0 = stringPoint(V[40], pl, 0, yy), x0 = s0.x, y0 = s0.y, s3 = stringPoint(V[42], pl, 3, yy), x3 = s3.x, y3 = s3.y;
          const fr = clamp((nut - yy) / I.fbLen, 0, 1), act = LH.actionNut + (LH.actionEnd - LH.actionNut) * fr;
          if (pc.x > Math.min(x0, x3) - 0.003 && pc.x < Math.max(x0, x3) + 0.003) {
            const w = clamp((pc.x - x0) / (x3 - x0 || 1e-9), 0, 1), top = y0 + (y3 - y0) * w - act - LH.strR;
            const need = top + r + 0.0003 - pc.y;
            if (need > 0) { best.set(0, 1, 0); collRows(fz, ws, Mi, seg, need); nv++; if (need > worst) worst = need; }
          }
          for (let s2 = 0; s2 < 4; s2++) {
            if (pressing && s2 === ownS && seg === 2 && t >= 0.4) continue;      // the stopping pad sits on its own string
            const sp = stringPoint(V[42], pl, s2, yy), dx = pc.x - sp.x, dy = pc.y - sp.y, dd = Math.sqrt(dx * dx + dy * dy);
            const need = r + LH.strR + CLEAR - dd;
            if (need > 0) { if (dd > 1e-6) best.set(dx / dd, dy / dd, 0); else best.set(0, 1, 0); collRows(fz, ws, Mi, seg, need); nv++; if (need > worst) worst = need; }
          }
        }
        if (nb) for (let c2 = 0; c2 < NBT.length; c2++) {                  // side by side with the neighbouring finger, not inside it
          const qn = NBP[c2], dx = pw.x - qn.x, dy = pw.y - qn.y, dz = pw.z - qn.z, dd = Math.sqrt(dx * dx + dy * dy + dz * dz) / ws;
          const need = 0.92 * (r + nb.padR[NBT[c2][0]]) - dd;
          if (need > 0) { if (dd > 1e-6) best.set(dx, dy, dz).transformDirection(Minv); else best.set(0, 1, 0); collRows(fz, ws, Mi, seg, need); nv++; if (need > worst) worst = need; }
        }
      }
      if (worst <= 2e-5) break;
      // the pad held (weighted rows), damping
      const wp = pressing ? 10 : 0.3;
      for (let j = 0; j < 4; j++) {
        if (j < 3) k.copy(fz.flex[j]).applyQuaternion(fz.W[j]); else k.copy(fz.abd).applyQuaternion(Q[12].copy(fz.QB).multiply(fz.qb[0]));
        q.crossVectors(k, V[39].copy(pad).sub(fz.P[j < 3 ? j : 0]));
        DJ[j * 3] = q.x; DJ[j * 3 + 1] = q.y; DJ[j * 3 + 2] = q.z;
      }
      const lam = (1e-6 + SOLVE_REG * SOLVE_REG) * ws * ws;
      for (let a = 0; a < 4; a++) for (let b = 0; b < 4; b++) NE[a * 5 + b] += wp * wp * (DJ[a * 3] * DJ[b * 3] + DJ[a * 3 + 1] * DJ[b * 3 + 1] + DJ[a * 3 + 2] * DJ[b * 3 + 2]) + (a === b ? lam : 0);
      if (!solveN(NE, 4, XS)) break;
      const st = Math.min(1, 0.3 / Math.max(Math.abs(XS[0]), Math.abs(XS[1]), Math.abs(XS[2]), Math.abs(XS[3]), 1e-9));
      fz.ang[0] = clamp(fz.ang[0] + XS[0] * st, fz.lim[0][0], fz.lim[0][1]); fz.ang[1] = clamp(fz.ang[1] + XS[1] * st, fz.lim[1][0], fz.lim[1][1]);
      fz.ang[2] = clamp(fz.ang[2] + XS[2] * st, fz.lim[2][0], fz.lim[2][1]); fz.abdAng = clamp(fz.abdAng + XS[3] * st, fz.abdLim[0], fz.abdLim[1]);
      // (the stopping pad back exactly onto its stop: a short position-only solve from here, DIP free)
      if (pressing && padT) solvePad(fz, Hp, Hq, ws, padT, 2, PAD_T, 0, 0.8, 2, 0, null, 0, 0.01);
    }
    return worst;
  }
  // the direction a left fingertip should come down in (world): into the fingerboard, from the side its knuckle is on
  const DIRW = new THREE.Vector3();
  function tipDir(fz, T, Mi, out) {
    const up = V[25].setFromMatrixColumn(Mi, 1).normalize();
    const side = V[24].copy(T).sub(fz.P[0]); side.addScaledVector(up, -side.dot(up));
    const sl = side.length(); if (sl > 1e-9) side.multiplyScalar(1 / sl);
    return out.copy(up).multiplyScalar(-TIP_DOWN).addScaledVector(side, TIP_SIDE).normalize();
  }
  function ccdFinger(fz, Hp, Hq, ws, T, seg, t, last, iters) {
    const E = V[30], Pp = V[31], a = V[32], c = V[33], k = V[34], cr = V[35];
    for (let it = 0; it < iters; it++) {
      for (let j = last; j >= 0; j--) {
        fingerFK(fz, Hp, Hq, ws);
        E.copy(fz.P[seg]).lerp(fz.P[seg + 1], t);
        Pp.copy(fz.P[j]);
        const qpar = j === 0 ? fz.QB : fz.W[j - 1];
        Q[10].copy(qpar).multiply(fz.qb[j]);
        if (j === 0) Q[10].multiply(Q[11].setFromAxisAngle(fz.abd, fz.abdAng));
        k.copy(fz.flex[j]).applyQuaternion(Q[10]);
        a.copy(E).sub(Pp); a.addScaledVector(k, -a.dot(k));
        c.copy(T).sub(Pp); c.addScaledVector(k, -c.dot(k));
        if (a.lengthSq() > 1e-10 && c.lengthSq() > 1e-10) fz.ang[j] = clamp(fz.ang[j] + Math.atan2(cr.crossVectors(a, c).dot(k), a.dot(c)), fz.lim[j][0], fz.lim[j][1]);
        if (j === 0) {
          fingerFK(fz, Hp, Hq, ws); E.copy(fz.P[seg]).lerp(fz.P[seg + 1], t);
          k.copy(fz.abd).applyQuaternion(Q[12].copy(fz.QB).multiply(fz.qb[0]));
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
      const qHi = bq(hb).invert();
      // vertices skinned mostly to a bone (bind space), for fingertips of 3-joint chains and the pads' depth
      const vertsOf = (bone) => { const bi = boneIndex(bone), out = []; for (let i = 0; i < pos.count; i++) for (let k = 0; k < 4; k++) if (si.getComponent(i, k) === bi && sw.getComponent(i, k) > 0.5) { out.push(new THREE.Vector3().fromBufferAttribute(pos, i).applyMatrix4(body.bindMatrix)); break; } return out; };
      for (const [fn, chain0] of Object.entries(ch)) {
        const thumb = fn === 'thumb';
        const chain = chain0.slice(0, 3);
        const J = chain.map((x) => bp(x)), qbw = chain.map((x) => bq(x)), qpar = bq(chain[0].parent);
        const distal = vertsOf(chain[2]);
        // the tip: the chain's end bone, or (3-joint chains, e.g. a MetaHuman) the farthest skinned vertex along the last phalanx
        let J3;
        if (chain0[3]) J3 = bp(chain0[3]);
        else {
          const d = J[2].clone().sub(J[1]).normalize();
          let ext = 0; for (const v of distal) ext = Math.max(ext, v.clone().sub(J[2]).dot(d));
          J3 = J[2].clone().addScaledVector(d, Math.max(ext - 0.004, 0.012));
        }
        J.push(J3);
        const pos3 = J3.clone().sub(J[2]).applyQuaternion(qbw[2].clone().invert());
        // the chain's parent (the hand, or a metacarpal) in the hand's frame: the finger's FK starts from the hand bone
        const meta = chain[0].parent !== hb ? chain[0].parent : null;
        const fz = { name: fn, bones: chain, pos: [chain[0].position.clone(), chain[1].position.clone(), chain[2].position.clone(), pos3], qb: [], flex: [], abd: null, ang: [0, 0, 0], abdAng: 0,
          meta, P: [0, 1, 2, 3].map(() => new THREE.Vector3()), W: [0, 1, 2].map(() => new THREE.Quaternion()), ql: [0, 1, 2].map(() => new THREE.Quaternion()) };
        const curl = thumb ? p.clone().multiplyScalar(0.55).addScaledVector(a, -0.85).normalize() : p;
        for (let j = 0; j < 3; j++) {
          fz.qb.push((j === 0 ? qpar : qbw[j - 1]).clone().invert().multiply(qbw[j]));
          const dir = J[j + 1].clone().sub(J[j]).normalize();
          fz.flex.push(new THREE.Vector3().crossVectors(dir, curl).normalize().applyQuaternion(qbw[j].clone().invert()));
          if (j === 0) fz.abd = (thumb ? new THREE.Vector3().crossVectors(dir, new THREE.Vector3().crossVectors(dir, curl)).normalize() : p.clone()).applyQuaternion(qbw[0].clone().invert());
        }
        // pad depth (palmar skin to the bone axis) of the middle and end phalanx: anthropometric, from the phalanx length (the
        // auto-rigged meshes' finger skinning is too loose to measure it from the skin)
        fz.padR = [0, clamp(0.33 * J[2].distanceTo(J[1]), 0.005, 0.008), clamp(0.3 * J[3].distanceTo(J[2]), 0.0045, 0.0075)];
        // joint limits (rad): MCP flexion, PIP flexion, DIP flexion; MCP abduction (fingers fan out on the cello's long stops)
        fz.lim = thumb ? [[-0.5, 1.1], [-0.25, 1.1], [-0.2, 1.4]] : [[-0.35, 1.65], [0.0, 1.95], [0.0, 1.45]];
        fz.abdLim = thumb ? [-0.9, 0.9] : side === 'R' ? [-0.25, 0.25] : [-0.55, 0.55];     // (bow-hold fingers splay little)
        fz.sat = 0;                                             // how often a joint limit was reached (read-out)
        fingers[fn] = fz;
      }
      const fore = side === 'L' ? b.foreL : b.foreR;
      // knuckle offsets in the hand bone's frame (for a metacarpal rig the bone's own position is relative to its metacarpal)
      const handRel = (bone) => bp(bone).sub(H).applyQuaternion(qHi);
      hands[side] = { hand: hb, fore, arm: side === 'L' ? b.armL : b.armR, qHandF, fingers, list: ['index', 'middle', 'ring', 'pinky', 'thumb'].map((n) => fingers[n]),
        iPos: handRel(ch.index[0]), mPos: handRel(ch.middle[0]), la: fore.position.length() * ws, lf: hb.position.length() * ws,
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
      inst: { rel: relI, relInv: relI.clone().invert(), mk, strings, neck, ell, yFbEnd, strLen, fbLen: st.fbLen * mm, backPts, backAt, I, hf, d: kind === 'cello' ? 1 : -1, tilt: I.tilt },
      dbgL: new Float32Array(32),
      st: { x: 0, u0: 0, uS: 0, s: 0, on: 0, rest: 0, sp: 0, dyn: 0, posS: 0, sArm: 0, vel: 0, shL: new THREE.Vector3(), shR: new THREE.Vector3() },
      bow: { rel: relB, relInv: relB.clone().invert(), ...bow },
      ev: events?.players?.[name] || null, seed: players.length + 1, base, capSway, bonesAll, baseList: [...base.entries()],
      hold: {}, tr: null, pv: -1, P: null,
      cur: { np: new THREE.Vector3(), contact: new THREE.Vector3(), u: 0, s: 0, sp: 0, pos: 0, on: 0, rest: 0 },
      out: { MiL: new THREE.Matrix4(), Mb: new THREE.Matrix4(), Mi: new THREE.Matrix4(), Mr: new THREE.Matrix4(), Ms: new THREE.Matrix4(), Ws: new THREE.Vector3(), Minv: new THREE.Matrix4(), Mt: new THREE.Matrix4() },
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
  // left hand: frame on the neck at position p (semitones) over string level s, in the instrument mesh's frame (canonical);
  // pl.lhAdj = the per-player calibration (calibrateLH: knuckle place, pitch and lean of the hand, and how they change
  // across the strings: the hand comes further over the fingerboard for the low strings)
  function lhFrameCanon(pl, p, outP, outQ, s = 1.5) {
    const L = pl.kp.lh, cel = pl.group === 'cello', A = pl.lhAdj || LH_ADJ0, ds = s - 1.5;
    const f = V[5].set(0, 1, 0), a = V[6].set(0, 0, -1);
    const pitch = (L.pitch + A.pitch) * D2R, lean = (L.lean + A.lean + A.ls * ds) * D2R;
    f.multiplyScalar(Math.cos(pitch)).addScaledVector(V[7].set(0, 0, -1), Math.sin(pitch));
    a.multiplyScalar(Math.cos(pitch)).addScaledVector(V[7].set(0, 1, 0), -Math.sin(pitch));
    f.multiplyScalar(Math.cos(lean)).addScaledVector(V[7].set(1, 0, 0), -Math.sin(lean)).normalize();
    a.addScaledVector(f, -a.dot(f)).normalize();
    if (A.roll) a.applyAxisAngle(f, A.roll * D2R);                       // the knuckle line turned about the fingers' direction
    const pz = V[8].crossVectors(f, a);
    const H = pl.hands.L;
    outQ.copy(basisQ(Q[14], f, a, pz)).multiply(Q[15].copy(H.qHandF).invert());     // hand bone orientation (canonical)
    const yIdx = alongOfSemi(pl, p), yMcp = yIdx - (cel ? 0.008 : 0.004);
    const nk = neckAt(pl, yMcp);
    const mcp = V[9].set(nk.hwF + (cel ? L.knuckleX : L.mcpOut) + A.x + A.xs * ds, nk.hi + (cel ? L.knuckleY : L.mcpUp) + A.y + A.ys * ds, -yMcp);
    // hand bone origin = mcp - iPos (rotated; canonical units are metres of the instrument; bone offsets scaled ws/ws_inst=1)
    outP.copy(mcp).sub(V[10].copy(H.iPos).applyQuaternion(outQ));
    return outP;
  }
  // the pad target of a stop (canonical): string s at n semitones above the open string (the place from the string length
  // and the pitch), the string pressed to the fingerboard by dn (0..1: hovering `hov` above it when lifted)
  function stopCanon(pl, out, s, n, dn, hov) {
    const LH = LH_HAND[pl.kind], y = alongOfSemi(pl, n), fr = clamp((pl.inst.I.markers.nut[1] - y) / pl.inst.fbLen, 0, 1);
    stringPoint(out, pl, s, y);
    out.y += LH.strR - dn * (LH.actionNut + (LH.actionEnd - LH.actionNut) * fr) + (1 - dn) * hov;
    return out;
  }
  // calibration of the left hand's frame (once per player, on its own hand): coordinate descent on the knuckle place
  // (across, height), the hand's pitch and lean and their change across the strings, so that all four pads reach their
  // natural stops (first and a middle position, every string) with joints well inside their limits, and the thumb reaches
  // its place under / behind the neck
  function calibrateLH(pl) {
    const ws = pl.ws, Hl = pl.hands.L, cel = pl.group === 'cello';
    const nat = cel ? NAT_CELLO[0] : NAT_CHIN, grid = pl.kp.lh.posGrid;
    const ps = cel ? [grid[1], grid[4]] : [grid[1], grid[3]];
    const Mi = new THREE.Matrix4().compose(new THREE.Vector3(), new THREE.Quaternion(), new THREE.Vector3(ws, ws, ws)), MiI = Mi.clone().invert();
    const hP = new THREE.Vector3(), hQ = new THREE.Quaternion(), tgt = new THREE.Vector3();
    const pen = (fz) => { let c = 0; for (let j = 0; j < 2; j++) { const [lo, hi] = fz.lim[j]; c += Math.max(0, fz.ang[j] - (hi - 0.2)) ** 2 + Math.max(0, lo + 0.15 - fz.ang[j]) ** 2; } const [alo, ahi] = fz.abdLim; c += Math.max(0, fz.abdAng - (ahi - 0.1)) ** 2 + Math.max(0, alo + 0.1 - fz.abdAng) ** 2; return c; };
    const cost = (A) => {
      pl.lhAdj = A; let c = 0;
      for (const p of ps) for (let s = 0; s < 4; s++) {
        lhFrameCanon(pl, p, hP, hQ, s); hP.multiplyScalar(ws);
        for (let k = 0; k < 4; k++) {
          const fz = Hl.list[k]; fz.ang[0] = 0.5; fz.ang[1] = 0.9; fz.ang[2] = 0.7; fz.abdAng = 0;
          stopCanon(pl, tgt, s, p + nat[k], 1, 0); tgt.y += fz.padR[2]; tgt.applyMatrix4(Mi);
          fingerFK(fz, hP, hQ, ws);
          const e = solvePad(fz, hP, hQ, ws, tgt, 2, PAD_T, 0, 0.8, 8, 0.15, tipDir(fz, tgt, Mi, DIRW), TIP_W, TIP_WC) / ws;
          // + a natural, arched finger (MCP ~45 deg, PIP ~65 deg: knuckles above the board, fingertips coming down on the string)
          // + what the collision pass cannot clear (fingers in the board or through other strings)
          const col = collideFinger(pl, fz, hP, hQ, ws, Mi, MiI, s, true, 3);
          fingerFK(fz, hP, hQ, ws); const e2 = fingerPoint(fz, 2, PAD_T, 0, V[38]).distanceTo(tgt) / ws;
          c += (Math.max(e, e2) / 0.0015) ** 2 + 40 * pen(fz) + NATW * ((fz.ang[0] - NAT_MCP) ** 2 + (fz.ang[1] - NAT_PIP) ** 2 + 1.5 * fz.abdAng ** 2) + (col / 0.001) ** 2;
        }
        const tz = Hl.fingers.thumb; tz.ang[0] = 0.2; tz.ang[1] = 0.3; tz.ang[2] = 0.35; tz.abdAng = 0;
        lhTargetCanon(pl, tgt, p, 4, 0, true, true).applyMatrix4(Mi);
        const et = solvePad(tz, hP, hQ, ws, tgt, 2, PAD_T, tz.padR[2] * ws, 0.9, 8, 0.1) / ws;
        c += 0.5 * (et / 0.003) ** 2;
      }
      return c;
    };
    // bounds: the knuckles stay beside the fingerboard (chin: up to 10 mm above / 8 mm below its top; cello: 15 mm), the hand
    // never turns past 40 deg from the kind's frame
    const BND = cel ? { x: [-0.04, 0.02], y: [-0.02, 0.015] } : { x: [-0.008, 0.02], y: [-0.008, 0.01] };
    const inB = (B) => B.x >= BND.x[0] && B.x <= BND.x[1] && B.y >= BND.y[0] && B.y <= BND.y[1] && Math.abs(B.pitch) <= 40 && Math.abs(B.lean) <= 40 && Math.abs(B.roll) <= 40;
    let A = { ...LH_ADJ0 }, best = cost(A);
    const steps = { x: 0.008, y: 0.008, pitch: 12, lean: 12, roll: 12, ls: 4, xs: 0.003, ys: 0.003 };
    for (let round = 0; round < 6; round++) {
      for (const k of Object.keys(steps)) for (const sg of [1, -1]) {
        for (let tries = 0; tries < 4; tries++) {
          const B = { ...A, [k]: A[k] + sg * steps[k] };
          if (!inB(B)) break;
          const cb = cost(B);
          if (cb < best) { best = cb; A = B; } else break;
        }
      }
      for (const k of Object.keys(steps)) steps[k] *= 0.5;
    }
    pl.lhAdj = A; pl.lhCalib = { cost: best, adj: A };
    // each finger's comfortable stop relative to the hand frame (semitones in first position): its natural offset, clamped
    // into what this hand reaches (pad within 0.8 mm, joints inside their limits). Small hands (the rigs' fingers are 45-65 %
    // of a real player's) reach less than a cello's first-position span: the hand then pivots towards the stopping finger
    const cOff = [0, 0, 0, 0];
    for (let k = 0; k < 4; k++) {
      let lo = 1e9, hi = -1e9;
      for (const s of [1, 2]) {
        lhFrameCanon(pl, ps[0], hP, hQ, s); hP.multiplyScalar(ws);
        for (let dn = -3; dn <= 1.5001; dn += 0.125) {
          const fz = Hl.list[k]; fz.ang[0] = 0.5; fz.ang[1] = 0.9; fz.ang[2] = 0.7; fz.abdAng = 0;
          stopCanon(pl, tgt, s, ps[0] + nat[k] + dn, 1, 0); tgt.y += fz.padR[2]; tgt.applyMatrix4(Mi);
          fingerFK(fz, hP, hQ, ws);
          const e = solvePad(fz, hP, hQ, ws, tgt, 2, PAD_T, 0, 0.8, 10, 0.15, tipDir(fz, tgt, Mi, DIRW), TIP_W, TIP_WC) / ws;
          if (e < 0.0008 && pen(fz) < 0.01) { lo = Math.min(lo, nat[k] + dn); hi = Math.max(hi, nat[k] + dn); }
        }
      }
      cOff[k] = lo > hi ? nat[k] : clamp(nat[k], lo, hi);
    }
    for (let k = 1; k < 4; k++) cOff[k] = Math.max(cOff[k], cOff[k - 1] + 0.3);
    pl.cOff = cOff; pl.lhCalib.cOff = cOff;
  }
  function lhTargetCanon(pl, out, p, k, s, down, pad = false) {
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
    if (pad) return cel ? out.set(0.004, nk.lo - 0.0015, -yTh) : out.set(-(nk.hwN + 0.0012), (nk.lo + nk.hi) * 0.5 - 0.002, -yTh);   // the pad on the neck's surface
    return cel ? out.set(0, nk.lo - 0.012, -yTh) : out.set(-(nk.hwN + 0.008), (nk.lo + nk.hi) * 0.5 - 0.003, -yTh);
  }
  function tables(pl) {
    const ws = pl.ws, Hl = pl.hands.L, cel = pl.group === 'cello';
    calibrateLH(pl);
    // --- left: per grid position, per string, per finger: [down a0 a1 a2 abd, up a0 a1 a2 abd] onto the natural stops; thumb
    // per position. Only the per-frame solve's starting guess (it then puts every pad exactly on its own place)
    const grid = pl.kp.lh.posGrid, NG = grid.length, nat = cel ? NAT_CELLO[0] : NAT_CHIN, hov = pl.kp.lh.hover;
    const lt = new Float32Array(NG * 4 * 4 * 8), th = new Float32Array(NG * 4);
    // solve in a canonical world: instrument mesh at the origin with scale ws (fingers' bone offsets are scaled by ws)
    const Mi = M[2].compose(V[45].set(0, 0, 0), QI.identity(), V[46].set(ws, ws, ws));
    const hP = new THREE.Vector3(), hQ = new THREE.Quaternion(), tgt = new THREE.Vector3();
    // (continuation: each finger / state starts from its solution in the previous cell, positions and strings in order, so the
    // table is smooth)
    const prevA = new Float64Array(4 * 2 * 4);
    for (let i = 0; i < 8; i++) prevA.set([0.5, 0.9, 0.7, 0], i * 4);
    for (let gi = 0; gi < NG; gi++) {
      for (let s = 0; s < 4; s++) {
        lhFrameCanon(pl, grid[gi], hP, hQ, s);
        hP.multiplyScalar(ws);                                 // canonical -> the scaled frame (hand bone offsets x ws)
        for (let k = 0; k < 4; k++) for (let dn = 0; dn < 2; dn++) {
          const fz = Hl.list[k], pa = (k * 2 + dn) * 4;
          fz.ang[0] = prevA[pa]; fz.ang[1] = prevA[pa + 1]; fz.ang[2] = prevA[pa + 2]; fz.abdAng = prevA[pa + 3];
          stopCanon(pl, tgt, s, grid[gi] + nat[k], dn === 0 ? 1 : 0, hov); tgt.y += fz.padR[2]; tgt.applyMatrix4(Mi);
          fingerFK(fz, hP, hQ, ws);
          solvePad(fz, hP, hQ, ws, tgt, 2, PAD_T, 0, 0.8, 10, 0.15, tipDir(fz, tgt, Mi, DIRW), TIP_W, TIP_WC);
          prevA.set([fz.ang[0], fz.ang[1], fz.ang[2], fz.abdAng], pa);
          const o = ((gi * 4 + s) * 4 + k) * 8 + dn * 4;
          lt[o] = fz.ang[0]; lt[o + 1] = fz.ang[1]; lt[o + 2] = fz.ang[2]; lt[o + 3] = fz.abdAng;
        }
      }
      lhFrameCanon(pl, grid[gi], hP, hQ, 1.5); hP.multiplyScalar(ws);
      const fz = Hl.fingers.thumb;
      fz.ang[0] = 0.2; fz.ang[1] = 0.3; fz.ang[2] = 0.35; fz.abdAng = 0;
      lhTargetCanon(pl, tgt, grid[gi], 4, 0, true, true).applyMatrix4(Mi);
      solvePad(fz, hP, hQ, ws, tgt, 2, PAD_T, fz.padR[2] * ws, 0.9, 10, 0.1);
      th.set([fz.ang[0], fz.ang[1], fz.ang[2], fz.abdAng], gi * 4);
    }
    for (const fz of Hl.list) fz.sat = 0;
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
    const HK = { ...HOLD, ...(HOLD_KIND[pl.kind] || {}) };
    const k = HK.slant * D2R, r = HK.pronate * D2R;
    const f = V[5].copy(F).multiplyScalar(Math.cos(k)).addScaledVector(A, Math.sin(k));
    const a = V[6].copy(A).multiplyScalar(Math.cos(k)).addScaledVector(F, -Math.sin(k));
    f.applyQuaternion(Q[0].setFromAxisAngle(a, r));
    const qHandB = basisQ(new THREE.Quaternion(), f, a, V[7].crossVectors(f, a)).multiply(Q[1].copy(Hr.qHandF).invert());
    const stick0 = new THREE.Vector3(0, bow.stickY, 0);
    const h0 = HK.knuckle;
    const mcp = V[8].copy(stick0).addScaledVector(D, -h0).addScaledVector(F, -0.012).addScaledVector(A, 0.006);
    const handPB = mcp.clone().sub(V[9].copy(Hr.mPos).applyQuaternion(qHandB));       // (bow coords are metres of the bow; bone offsets x 1)
    const tgtB = {};
    for (const [fn, s] of Object.entries(HOLD_SPEC)) tgtB[fn] = stick0.clone().addScaledVector(A, s[0]).addScaledVector(F, s[1]).addScaledVector(D, s[2]);
    // the thumb must reach under the frog: the hand comes nearer, never lower than knuckleMin above the stick
    const th1 = V[10].copy(Hr.fingers.thumb.pos[0]).applyQuaternion(qHandB).add(handPB);
    const tvv = V[11].copy(tgtB.thumb).sub(th1); const tl = tvv.length(), want = 0.78 * Hr.thumbLen;
    if (tl > want) { tvv.multiplyScalar((tl - want) / tl); const dn = tvv.dot(D), room = h0 - HK.knuckleMin; if (dn > room) tvv.addScaledVector(D, room - dn); handPB.add(tvv); }
    pl.hold.handPB = handPB; pl.hold.handQB = qHandB; pl.hold.pivotB = tgtB.middle.clone();
    pl.hold.A = A.clone(); pl.hold.D = D.clone(); pl.hold.F = F.clone(); pl.hold.tgtB = tgtB;
    // the contacts of the finger pads on the stick's surface (per frame): the spec's direction around the stick (far side /
    // down), at the stick's radius; which part of the finger touches (segment, fraction): index at its middle joint,
    // middle and ring draped over at the end joint, pinky's pad on top, thumb's pad bent under the frog
    const R = HK.stickR, deep = HK.deep || 1;
    const CON = { index: [1, 0.22], middle: [1, 0.85], ring: [1, 0.85], pinky: [2, PAD_T], thumb: [2, 0.62] };
    pl.hold.pad = ['index', 'middle', 'ring', 'pinky', 'thumb'].map((fn) => {
      const sp = HOLD_SPEC[fn];
      const nrm = new THREE.Vector3().addScaledVector(F, sp[1] * (fn === 'middle' || fn === 'ring' ? deep : 1)).addScaledVector(D, sp[2]);
      if (nrm.lengthSq() < 1e-10) nrm.copy(D).negate();
      nrm.normalize();
      return { p: stick0.clone().addScaledVector(A, sp[0]).addScaledVector(nrm, R), n: nrm, seg: CON[fn][0], t: CON[fn][1] };
    });
  }
  function rightTables(pl) {
    const Hr = pl.hands.R, ws = pl.ws, tgtB = pl.hold.tgtB, Mb = M[3];
    // finger tables: hand displaced by delta along A and turned by phi about the pivot (axis (W - pivot) x A)
    const DEL = [-0.015, 0, 0.015], PHI = [-0.2, 0, 0.2];
    pl.rtD = DEL; pl.rtP = PHI;
    const rt = new Float32Array(3 * 3 * 5 * 4);
    const hp = new THREE.Vector3(), hq = new THREE.Quaternion(), T0 = new THREE.Vector3();
    calibrateBowHand(pl);
    // (bow-mesh coordinates are metres of the bow, the hand's offsets x 1: the solves run at scale 1)
    // (continuation: the centre cell from the rest guess, every other cell from the centre's solution, regularised towards
    // it, so the table is smooth and interpolating it never swings between solution branches)
    const centre = new Float64Array(20);
    const cellOrder = [[1, 1], [0, 1], [2, 1], [1, 0], [1, 2], [0, 0], [0, 2], [2, 0], [2, 2]];
    const reg0 = SOLVE_REG;
    for (const [di, pi] of cellOrder) {
      handInBow(pl, DEL[di], PHI[pi], 0, hp, hq);
      SOLVE_REG = di === 1 && pi === 1 ? 0.001 : 0.006;
      for (let fi = 0; fi < 5; fi++) {
        const fz = Hr.list[fi], c = pl.hold.pad[fi];
        if (di === 1 && pi === 1) bowGuess(fz, fi); else { fz.ang[0] = centre[fi * 4]; fz.ang[1] = centre[fi * 4 + 1]; fz.ang[2] = centre[fi * 4 + 2]; fz.abdAng = centre[fi * 4 + 3]; }
        solvePad(fz, hp, hq, 1, T0.copy(c.p), c.seg, c.t, fz.padR[c.seg], fi === 4 ? 0.9 : 0.8, 12, fi === 4 ? 0.35 : fi === 3 ? 0.35 : 0);
        rt.set([fz.ang[0], fz.ang[1], fz.ang[2], fz.abdAng], ((di * 3 + pi) * 5 + fi) * 4);
        if (di === 1 && pi === 1) centre.set([fz.ang[0], fz.ang[1], fz.ang[2], fz.abdAng], fi * 4);
      }
    }
    SOLVE_REG = reg0;
    for (const fz of Hr.list) fz.sat = 0;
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
  // table guesses (smooth in their inputs): bow finger fi at hand displacement delta (along the stick) and turn phi; left finger k
  // at hand position hp over string level sK, down dn. They are the starting point (and the regularisation's anchor) of every solve
  function bowTable(pl, fz, fi, delta, phi) {
    const dI = clamp((delta + 0.015) / 0.015, 0, 1.9999), pI = clamp((phi + 0.2) / 0.2, 0, 1.9999);
    const d0 = dI | 0, p0 = pI | 0, fd = dI - d0, fp = pI - p0, rt = pl.rt;
    const o00 = ((d0 * 3 + p0) * 5 + fi) * 4, o01 = ((d0 * 3 + p0 + 1) * 5 + fi) * 4, o10 = (((d0 + 1) * 3 + p0) * 5 + fi) * 4, o11 = (((d0 + 1) * 3 + p0 + 1) * 5 + fi) * 4;
    const w00 = (1 - fd) * (1 - fp), w01 = (1 - fd) * fp, w10 = fd * (1 - fp), w11 = fd * fp;
    fz.ang[0] = rt[o00] * w00 + rt[o01] * w01 + rt[o10] * w10 + rt[o11] * w11;
    fz.ang[1] = rt[o00 + 1] * w00 + rt[o01 + 1] * w01 + rt[o10 + 1] * w10 + rt[o11 + 1] * w11;
    fz.ang[2] = rt[o00 + 2] * w00 + rt[o01 + 2] * w01 + rt[o10 + 2] * w10 + rt[o11 + 2] * w11;
    fz.abdAng = rt[o00 + 3] * w00 + rt[o01 + 3] * w01 + rt[o10 + 3] * w10 + rt[o11 + 3] * w11;
  }
  function lhTable(pl, fz, k, hp, sK, dn) {
    const grid = pl.kp.lh.posGrid, NG = grid.length, lt = pl.lt;
    let gi = 0; while (gi < NG - 2 && hp > grid[gi + 1]) gi++;
    const fg = clamp((hp - grid[gi]) / (grid[gi + 1] - grid[gi]), 0, 1), s0 = Math.min(sK | 0, 2), fs = sK - s0;
    let A0 = 0, A1 = 0, A2 = 0, AB = 0;
    for (let c = 0; c < 4; c++) {
      const g = gi + (c & 1), ss = s0 + (c >> 1), w = ((c & 1) ? fg : 1 - fg) * ((c >> 1) ? fs : 1 - fs);
      if (w < 1e-6) continue;
      const o = ((g * 4 + ss) * 4 + k) * 8;
      A0 += w * (lt[o] * dn + lt[o + 4] * (1 - dn)); A1 += w * (lt[o + 1] * dn + lt[o + 5] * (1 - dn));
      A2 += w * (lt[o + 2] * dn + lt[o + 6] * (1 - dn)); AB += w * (lt[o + 3] * dn + lt[o + 7] * (1 - dn));
    }
    fz.ang[0] = A0; fz.ang[1] = A1; fz.ang[2] = A2; fz.abdAng = AB;
  }
  function bowGuess(fz, fi) { if (fi === 4) { fz.ang[0] = 0.2; fz.ang[1] = 0.45; fz.ang[2] = 0.5; } else { fz.ang[0] = 0.6; fz.ang[1] = 0.6 + 0.7 * HOLD.curl; fz.ang[2] = 0.35 + 0.6 * HOLD.curl; } fz.abdAng = 0; }
  // the hand's place on the bow (once per player, on its own hand): coordinate descent on its offset along / down onto /
  // across the stick and its turn about the stick (pronation) and about the palm normal (slant), so that the five contacts
  // (thumb bent under the frog, middle and ring draped, index at its middle joint, pinky curved on top) are reached with a
  // relaxed hand: knuckles flexed ~35 deg, middle joints ~55 deg, the thumb's end joint bent
  function calibrateBowHand(pl) {
    const Hr = pl.hands.R, h = pl.hold, P0 = h.handPB.clone(), Q0 = h.handQB.clone();
    const hp = new THREE.Vector3(), hq = new THREE.Quaternion(), T0 = new THREE.Vector3();
    const apply = (X) => {
      h.handQB.copy(Q0).premultiply(Q[18].setFromAxisAngle(h.A, X.pr * D2R)).premultiply(Q[18].setFromAxisAngle(h.D, X.sl * D2R));
      h.handPB.copy(P0).addScaledVector(h.A, X.a).addScaledVector(h.D, X.d).addScaledVector(h.F, X.f);
    };
    const cost = (X) => {
      apply(X); handInBow(pl, 0, 0, 0, hp, hq);
      let c = 0;
      for (let fi = 0; fi < 5; fi++) {
        const fz = Hr.list[fi], cc = h.pad[fi];
        bowGuess(fz, fi);
        const e = solvePad(fz, hp, hq, 1, T0.copy(cc.p), cc.seg, cc.t, fz.padR[cc.seg], fi === 4 ? 0.9 : 0.8, 8, fi >= 3 ? 0.35 : 0);
        c += (e / 0.0015) ** 2;
        if (fi < 4) c += 3 * ((fz.ang[0] - 0.6) ** 2 + (fz.ang[1] - 0.95) ** 2 + 0.8 * fz.abdAng ** 2);
        else c += 3 * Math.max(0, 0.5 - fz.ang[2]) ** 2;
      }
      return c;
    };
    let X = { a: 0, d: 0, f: 0, pr: 0, sl: 0 }, best = cost(X);
    const steps = { a: 0.008, d: 0.008, f: 0.008, pr: 12, sl: 12 }, bnd = { a: 0.03, d: 0.025, f: 0.025, pr: 35, sl: 35 };
    for (let round = 0; round < 6; round++) {
      for (const k of Object.keys(steps)) for (const sg of [1, -1]) for (let tries = 0; tries < 4; tries++) {
        const Y = { ...X, [k]: X[k] + sg * steps[k] }; if (Math.abs(Y[k]) > bnd[k]) break;
        const cy = cost(Y); if (cy < best) { best = cy; X = Y; } else break;
      }
      for (const k of Object.keys(steps)) steps[k] *= 0.5;
    }
    apply(X); h.pivotB = h.pad[1].p.clone();
    pl.bowCalib = { cost: best, adj: X };
  }
  // the hand in bow-mesh coords displaced by delta (along the stick) and turned by phi about the pivot; pron: extra
  // pronation about the stick axis (rad)
  function handInBow(pl, delta, phi, pron, outP, outQ, lift = 0) {
    const h = pl.hold;
    outP.copy(h.handPB).addScaledVector(h.A, -delta).addScaledVector(h.D, -lift);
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
  function handWorld(pl, Mb, delta, phi, pron, outW, outQ, lift = 0) {
    const Mm = M[7].multiplyMatrices(Mb, pl.bow.rel);
    handInBow(pl, delta, phi, pron, outW, outQ, lift);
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
    // fingering (procplay_fingering.js) of this player's notes, with the capture's string / finger / position as priors
    const nd = notesData?.players?.[pl.name];
    pl.fing = null;
    if (nd?.notes?.length && pl.P.fingering > 0) {
      const at = (list) => (list && list.length ? (t) => { let v = list[0][1]; for (let i = 0; i < list.length && list[i][0] <= t + 1e-6; i++) v = list[i][1]; return v; } : null);
      const capPos = at(ev?.pos);
      pl.fing = solveFingering(pl.kind, nd.notes, { captureString: at(ev?.strings), captureFinger: at(ev?.notes), capturePos: capPos ? (t) => Math.round(capPos(t)) : null, noteConf: pl.P.noteConf });
      pl.fingStats = fingeringStats(pl.fing);
    }
    pl.tr = buildTracks(ev, events.global, pl.P, { T, seed: pl.seed, soundPoint: pl.kp.bow.soundPoint, vibRate: meas?.vib?.rate || pl.kp.vib.rate, partnerEntries: partner?.entries || [], meas, cello: pl.group === 'cello', tilt: pl.inst.tilt, fing: pl.fing, cOff: pl.cOff });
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
    // (phase 1 ends here: every player's body, head and instrument are posed before any bow, so the bows' keep-out from the
    // neighbours sees them at the same time whatever the order: the motion stays a pure function of time)
    const st = pl.st; st.x = x; st.u0 = u0; st.uS = uS; st.s = s; st.on = on; st.rest = rest; st.sp = sp; st.dyn = dyn; st.posS = posS; st.sArm = sArm; st.vel = vel;
    pl.root.updateWorldMatrix(true, true);
    worldP(st.shL, b.armL); worldP(st.shR, b.armR);
  }
  // phase 2: bow, bow arm and hand, left arm and hand
  function poseArms(pl) {
    const b = pl.b, P = pl.P, tr = pl.tr, ws = pl.ws, cello = pl.group === 'cello', LD = pl.kp.lead;
    const { x, u0, uS, s, on, rest, sp, dyn, posS, sArm, vel } = pl.st;
    const Mi = instMesh(M[6], pl);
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
    // the hand's lead over the stick (finger stroke `delta` along the stick, wrist turn `phi`), from the stroke smoothed over ~40 ms
    // and softly saturated: it passes smoothly through every bow change (a hard clamp of the raw lead made a square wave)
    const uF = sampleAt(tr.uL, xF), uSF = sampleAt(tr.uS, xF);
    const uW = sampleAt(tr.uL, xW), uSW = sampleAt(tr.uS, xW), uL0 = sampleAt(tr.uL, x);
    const playW = on * (1 - rest);
    const uH = uSF + (1 - fa) * (uF - uSF), uWr = uSW + (1 - fw) * (uW - uSW);
    const lim = cello ? 0.005 : 0.008;
    const delta = playW * lim * Math.tanh((uH - uL0) * pl.bow.hairLen / (2.5 * lim));
    const rP = 0.075;
    const phi = playW * 0.15 * Math.tanh(((uWr - uH) * pl.bow.hairLen) / rP / 0.4);
    // bow hold through the stroke: the knuckles ride higher at the frog (fingers flexed) and lower at the tip (fingers
    // extended); pronation grows towards the tip and with accents (the index presses into the stick)
    const acc = sampleAt(tr.acc, x) * P.indexAccent * playW;
    const pron = (12 * (uS - 0.5) + 4 * acc) * D2R * playW;
    const bowLift = P.bowFingerFlex * playW * (0.0065 * (1 - u) - 0.0035) * (cello ? 0.7 : 1);
    handWorld(pl, Mb, delta, phi, pron, Hr.W, Hr.qT, bowLift);
    if (P.fingering > 0 && P.handFit > 0 && playW > 0.02) {
      // the hand fitted to its contacts: every finger pre-solved from this hand pose, then the small rotation (about the hand)
      // and translation that best close what they miss (weighted linear least squares on omega x (p - c) + t), twice
      const MmB = M[7].multiplyMatrices(Mb, pl.bow.rel);
      for (let pass = 0; pass < 1; pass++) {
        for (let i = 0; i < 42; i++) NE6[i] = 0;
        const c0 = Hr.W;
        for (let fi = 0; fi < 5; fi++) {
          const fz = Hr.list[fi], c = pl.hold.pad[fi], T = V[57].copy(c.p).applyMatrix4(MmB);
          bowTable(pl, fz, fi, delta, phi);
          solvePad(fz, Hr.W, Hr.qT, ws, T, c.seg, c.t, fz.padR[c.seg] * ws, fi === 4 ? 0.9 : P.fingerCurve, 3, fi >= 3 ? 0.35 : 0);
          const p0 = fingerPoint(fz, c.seg, c.t, fz.padR[c.seg] * ws, V[56]), e = V[58].copy(T).sub(p0), r = p0.sub(c0), w = BOWFIT_W[fi];
          // rows: e = omega x r + t  ->  [ -[r]x | I ] [omega; t]
          ROW6.fill(0); ROW6[1] = r.z; ROW6[2] = -r.y; ROW6[3] = 1; ROW6[6] = -r.z; ROW6[8] = r.x; ROW6[10] = 1; ROW6[12] = r.y; ROW6[13] = -r.x; ROW6[17] = 1; E3[0] = e.x; E3[1] = e.y; E3[2] = e.z;
          for (let k = 0; k < 3; k++) for (let a = 0; a < 6; a++) { const ra = ROW6[k * 6 + a]; if (!ra) continue; NE6[a * 7 + 6] += w * ra * E3[k]; for (let b = 0; b < 6; b++) NE6[a * 7 + b] += w * ra * ROW6[k * 6 + b]; }
        }
        for (let a = 0; a < 6; a++) NE6[a * 7 + a] += (a < 3 ? 4e-3 : 2e-4) * ws * ws;          // (damped: never a big jump)
        if (!solveN(NE6, 6, XS6)) break;
        const g = playW * P.handFit, wx = XS6[0] * g, wy = XS6[1] * g, wz = XS6[2] * g, an = Math.sqrt(wx * wx + wy * wy + wz * wz);
        if (an > 1e-7) { Q[13].setFromAxisAngle(V[55].set(wx / an, wy / an, wz / an), 0.15 * Math.tanh(an / 0.15)); Hr.qT.premultiply(Q[13]); }
        const tl = Math.sqrt(XS6[3] * XS6[3] + XS6[4] * XS6[4] + XS6[5] * XS6[5]) * g, ts = tl > 1e-9 ? g * 0.012 * ws * Math.tanh(tl / (0.012 * ws)) / tl : g;
        Hr.W.x += XS6[3] * ts; Hr.W.y += XS6[4] * ts; Hr.W.z += XS6[5] * ts;
      }
    }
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
    if (P.fingering > 0) Hr.arm.updateMatrixWorld(true);                 // the hand's world pose for the finger contacts
    // bow-hand fingers: a guess from the table (bilinear in delta, phi; what the soft reach left short, the fingers reach
    // along the stick), then each finger's contact solved onto the stick (thumb bent under the frog, middle and ring
    // draped over, index at its middle joint, pinky curved on top), the pinky lightening towards the tip
    {
      const MmB = M[7].multiplyMatrices(Mb, pl.bow.rel);
      const Ab = V[45].set(0, 0, -1).transformDirection(MmB);
      const short = V[46].copy(Hr.W).sub(Hr.wc).dot(Ab) / ws;
      pl.cur.delta = delta; pl.cur.phi = phi; pl.cur.short = short;
      const shortW = Hr.W.distanceTo(worldP(V[55], Hr.hand)) / ws;          // the arm's shortfall, m
      const dI = clamp((delta + short + 0.015) / 0.015, 0, 1.9999), pI = clamp((phi + 0.2) / 0.2, 0, 1.9999);
      const d0 = dI | 0, p0 = pI | 0, fd = dI - d0, fp = pI - p0, rt = pl.rt;
      const solve = P.fingering > 0 || pl.contactsAlways;
      const Hp = solve ? worldP(V[56], Hr.hand) : null, Hq = solve ? worldQ(Q[16], Hr.hand) : null;
      const light = P.pinkyLight * playW * sstep((u - 0.45) / 0.5);
      for (let fi = 0; fi < 5; fi++) {
        const o00 = ((d0 * 3 + p0) * 5 + fi) * 4, o01 = ((d0 * 3 + p0 + 1) * 5 + fi) * 4, o10 = (((d0 + 1) * 3 + p0) * 5 + fi) * 4, o11 = (((d0 + 1) * 3 + p0 + 1) * 5 + fi) * 4;
        const w00 = (1 - fd) * (1 - fp), w01 = (1 - fd) * fp, w10 = fd * (1 - fp), w11 = fd * fp;
        const A0 = rt[o00] * w00 + rt[o01] * w01 + rt[o10] * w10 + rt[o11] * w11;
        const A1 = rt[o00 + 1] * w00 + rt[o01 + 1] * w01 + rt[o10 + 1] * w10 + rt[o11 + 1] * w11;
        const A2 = rt[o00 + 2] * w00 + rt[o01 + 2] * w01 + rt[o10 + 2] * w10 + rt[o11 + 2] * w11;
        const AB = rt[o00 + 3] * w00 + rt[o01 + 3] * w01 + rt[o10 + 3] * w10 + rt[o11 + 3] * w11;
        const fz = Hr.list[fi];
        if (solve && playW > 0.02) {
          fz.ang[0] = A0; fz.ang[1] = A1; fz.ang[2] = A2; fz.abdAng = AB;
          const c = pl.hold.pad[fi];
          const T = V[57].copy(c.p);
          if (fi === 3 && light > 0) T.addScaledVector(pl.hold.D, -0.006 * light);                    // pinky lifts off
          if (fi === 0 && acc > 0) T.addScaledVector(pl.hold.D, 0.0015 * acc);                       // index presses in
          T.applyMatrix4(MmB);
          const curve = fi === 4 ? 0.9 : fi === 3 ? 0.75 * (1 - 0.4 * light) : P.fingerCurve;
          // (where the arm falls short of the hand's place the contacts cannot be reached: the fingers then stay near their
          // smooth guess instead of straining between saturated poses)
          const reg0 = SOLVE_REG; SOLVE_REG = reg0 + 0.6 * shortW;
          solvePad(fz, Hp, Hq, ws, T, c.seg, c.t, fz.padR[c.seg] * ws, curve, 6, fi === 4 ? 0.35 : fi === 3 ? 0.35 * (1 - light) : 0);
          SOLVE_REG = reg0;
          // (blend back to the table pose as the bow leaves the string: on a smoothed play weight, never within a frame)
          const w = clamp(sampleAt(tr.playS, x), 0, 1);
          writeFingerAngles(fz, A0 + (fz.ang[0] - A0) * w, A1 + (fz.ang[1] - A1) * w, A2 + (fz.ang[2] - A2) * w, AB + (fz.abdAng - AB) * w);
        } else writeFingerAngles(fz, A0, A1, A2, AB);
      }
    }
    // ---- left hand: frame on the neck at the position, vibrato (rock about the stopping fingertip / arm), IK
    const Hl = pl.hands.L, L = pl.kp.lh;
    const hP = V[54], hQ = Q[10];
    const useF = !!(tr.fS && P.fingering > 0);
    const extS = useF && tr.ext ? sampleAt(tr.ext, x) : 0;
    const sHand = useF ? sampleAt(tr.sHand, x) : 1.5, hPos = useF ? sampleAt(tr.hpos, x) : posS;
    lhFrameCanon(pl, hPos, hP, hQ, sHand);
    Mi.decompose(V[41], Q[11], V[42]);
    hP.multiplyScalar(1).applyMatrix4(Mi);                 // canonical -> world (instrument scale ws applies)
    hQ.premultiply(Q[11]);
    // the hand placed so that the fingers that are down (above all the sounding one) reach their stops exactly: each is pre-solved
    // from this hand frame and the hand moves by their weighted miss (the arm then puts it there; continuous weights)
    if (useF && P.handFit > 0) {
      const sh = V[59].set(0, 0, 0); let wsum = 0;
      for (let k = 0; k < 4; k++) {
        const dk = sampleAt(tr.fD[k], x); if (dk < 0.05) continue;
        const w = dk * (0.03 + sampleAt(tr.sw[k], x)); if (w < 0.02) continue;
        const sKk = clamp(sampleAt(tr.fS[k], x), 0, 3), fz = Hl.list[k], T = stopCanon(pl, V[57], sKk, sampleAt(tr.fN[k], x), dk, L.hover * P.hover); T.y += fz.padR[2]; T.applyMatrix4(Mi);
        lhTable(pl, fz, k, hPos, sKk, dk);
        fingerFK(fz, hP, hQ, ws);
        solvePad(fz, hP, hQ, ws, T, 2, PAD_T, 0, P.fingerCurve, 4, 0.15, tipDir(fz, T, Mi, DIRW), TIP_W, TIP_WC);
        sh.addScaledVector(V[58].copy(T).sub(fingerPoint(fz, 2, PAD_T, 0, V[56])), w); wsum += w;
      }
      if (wsum > 0) hP.addScaledVector(sh, P.handFit / Math.max(wsum, 0.3));
    }
    const sL = clamp(sampleAt(tr.s, x + 0.04 * RATE), 0, 3);
    // the hand travel that gives the measured pitch extent at this position: stopped length x (2^(cents/2 / 1200) - 1)
    const cents = (PP_MEASURED[pl.kind]?.vib?.cents || 30) * P.vibWidth;
    const nStop = useF ? sampleAt(tr.sn, x) : posS + 2;
    const vib = sampleAt(tr.vib, x) * pl.inst.strLen * Math.pow(2, -nStop / 12) * (Math.pow(2, cents / 2400) - 1) * ws;
    if (Math.abs(vib) > 1e-7) {
      const ax = V[43].set(0, 0, -1).transformDirection(Mi);           // along the neck towards the scroll
      if (cello) hP.addScaledVector(ax, vib);
      else {
        const k = clamp(tr.stop[Math.min(tr.stop.length - 1, x | 0)], 1, 4) - 1;
        const piv = useF ? stringPoint(V[44], pl, clamp(sampleAt(tr.fS[k], x), 0, 3), alongOfSemi(pl, sampleAt(tr.fN[k], x))).applyMatrix4(Mi)
          : stringPoint(V[44], pl, sL, alongOfSemi(pl, posS + L.semis[k])).applyMatrix4(Mi);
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
    if (useF) Hl.arm.updateMatrixWorld(true);
    // fingers: a guess trilinear in position, string, down (tables), then (fingering on) every finger's pad solved onto its
    // place: the stop of its note on its string (pressed to the fingerboard by its down weight) or hovering over it
    {
      const grid = L.posGrid, NG = grid.length;
      let gi = 0; while (gi < NG - 2 && hPos > grid[gi + 1]) gi++;
      const fg = clamp((hPos - grid[gi]) / (grid[gi + 1] - grid[gi]), 0, 1);
      let s0 = Math.min(sL | 0, 2), fs = sL - s0;
      const lt = pl.lt;
      const Hp = useF ? worldP(V[56], Hl.hand) : null, Hq = useF ? worldQ(Q[16], Hl.hand) : null;
      const hov = L.hover * P.hover, dbg = pl.dbgL, MiInvL = useF ? pl.out.MiL.copy(Mi).invert() : null;
      for (let k = 0; k < 4; k++) {
        let dn, sK = sL, nK = 0;
        if (useF) {
          sK = clamp(sampleAt(tr.fS[k], x), 0, 3); nK = sampleAt(tr.fN[k], x); dn = sampleAt(tr.fD[k], x);
          s0 = Math.min(sK | 0, 2); fs = sK - s0;
        } else dn = sampleAt(tr.fdn[k], x);
        let A0 = 0, A1 = 0, A2 = 0, AB = 0;
        for (let c = 0; c < 4; c++) {
          const g = gi + (c & 1), ss = s0 + (c >> 1), w = ((c & 1) ? fg : 1 - fg) * ((c >> 1) ? fs : 1 - fs);
          if (w < 1e-6) continue;
          const o = ((g * 4 + ss) * 4 + k) * 8;
          A0 += w * (lt[o] * dn + lt[o + 4] * (1 - dn)); A1 += w * (lt[o + 1] * dn + lt[o + 5] * (1 - dn));
          A2 += w * (lt[o + 2] * dn + lt[o + 6] * (1 - dn)); AB += w * (lt[o + 3] * dn + lt[o + 7] * (1 - dn));
        }
        const fz = Hl.list[k];
        if (useF) {
          fz.ang[0] = A0; fz.ang[1] = A1; fz.ang[2] = A2; fz.abdAng = AB;
          // the stop: string length and pitch give the place (y), the string pressed to the fingerboard (action) under the pad
          const T = stopCanon(pl, V[57], sK, nK, dn, hov); T.y += fz.padR[2];          // the fingertip's centre straight above the stop
          if (dbg) { const o = k * 8; dbg[o] = T.x; dbg[o + 1] = T.y; dbg[o + 2] = T.z; dbg[o + 3] = dn; dbg[o + 4] = nK; dbg[o + 5] = sK; }
          T.applyMatrix4(Mi);
          fingerFK(fz, Hp, Hq, ws);
          const e = solvePad(fz, Hp, Hq, ws, T, 2, PAD_T, 0, P.fingerCurve, 4, 0.15, tipDir(fz, T, Mi, DIRW), TIP_W, TIP_WC) / ws;
          if (dbg) dbg[k * 8 + 6] = e;
          // no finger through the fingerboard or a string it does not stop (the stopping pad stays on its own string)
          if (P.collide > 0) collideFinger(pl, fz, Hp, Hq, ws, Mi, MiInvL, Math.round(sK), dn > 0.5, 3, T, k > 0 ? Hl.list[k - 1] : null);
          writeFingerAngles(fz, fz.ang[0], fz.ang[1], fz.ang[2], fz.abdAng);
        } else writeFingerAngles(fz, A0, A1, A2, AB);
      }
      const th = pl.lth, o0 = gi * 4, o1 = (gi + 1) * 4, tz = Hl.fingers.thumb;
      const t0 = th[o0] + (th[o1] - th[o0]) * fg, t1 = th[o0 + 1] + (th[o1 + 1] - th[o0 + 1]) * fg, t2 = th[o0 + 2] + (th[o1 + 2] - th[o0 + 2]) * fg, t3 = th[o0 + 3] + (th[o1 + 3] - th[o0 + 3]) * fg;
      if (useF) {
        // the thumb opposite fingers 1-2: under the neck's bass side (violin, viola), behind the neck (cello)
        tz.ang[0] = t0; tz.ang[1] = t1; tz.ang[2] = t2; tz.abdAng = t3;
        const T = lhTargetCanon(pl, V[57], hPos, 4, 0, true, true).applyMatrix4(Mi);
        solvePad(tz, Hp, Hq, ws, T, 2, PAD_T, tz.padR[2] * ws, 0.9, 3, 0.1);
        writeFingerAngles(tz, tz.ang[0], tz.ang[1], tz.ang[2], tz.abdAng);
      } else writeFingerAngles(tz, t0, t1, t2, t3);
    }
    const c = pl.cur; c.u = u; c.s = s; c.sp = sp; c.pos = posS; c.on = on; c.rest = rest; c.dyn = dyn; c.vib = vib / ws; c.x = x; c.playW = playW;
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
        const c = k === 0 ? worldP(V[23], ob.head).addScaledVector(up, 0.09 * pl.ws) : k === 1 ? worldP(V[23], ob.head) : k === 2 ? worldP(V[23], ob.neck) : V[23].copy(k === 3 ? o.st.shL : o.st.shR);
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
    for (const pl of players) {
      UPw.setFromMatrixColumn(pl.root.matrixWorld, 1).normalize(); FWw.setFromMatrixColumn(pl.root.matrixWorld, 2).normalize(); LFw.setFromMatrixColumn(pl.root.matrixWorld, 0).normalize();
      poseArms(pl);
    }
    const ms = performance.now() - t0;
    stats.ms = ms; stats.msAvg = stats.msAvg ? stats.msAvg * 0.97 + ms * 0.03 : ms;
  }

  // ---------------------------------------------------------------- hand checks (not per frame: allocates)
  // the current pose of a player's hands against what they should do: the sounding finger's pad against the theoretical
  // stop of its note (mm along the string, cents) and the pressed string; the thumb's place; fingers inside the fingerboard,
  // strings through fingers, fingers inside each other; joint limits reached; bow-hold contacts on the stick
  function measure(name) {
    const pl = players.find((p) => p.name === name); if (!pl || !pl.tr) return null;
    const tr = pl.tr, x = pl.cur.x, ws = pl.ws, P = pl.P, Hl = pl.hands.L, Hr = pl.hands.R;
    pl.root.updateMatrixWorld(true);
    const Mi = instMesh(new THREE.Matrix4(), pl), Minv = Mi.clone().invert();
    const out = { on: pl.cur.on, rest: pl.cur.rest };
    const useF = !!(tr.fS && P.fingering > 0);
    const toC = (v) => v.clone().applyMatrix4(Minv);
    const pts = (fz) => { const a = []; for (let j = 0; j < 3; j++) for (let q = 0; q < 4; q++) a.push(fz.P[j].clone().lerp(fz.P[j + 1], q / 4)); a.push(fz.P[3].clone()); return a; };
    // FK of every finger from its bones' current state (the angles the engine wrote)
    const Hp = worldP(new THREE.Vector3(), Hl.hand), Hq = worldQ(new THREE.Quaternion(), Hl.hand);
    for (const fz of Hl.list) { fingerFK(fz, Hp, Hq, ws); }
    const nut = pl.inst.I.markers.nut[1], L0 = pl.inst.strLen;
    if (useF) {
      const k = tr.stop[Math.min(tr.stop.length - 1, x | 0)];
      const dK = k > 0 ? sampleAt(tr.fD[k - 1], x) : 0;
      out.stopFinger = k;
      if (k > 0 && dK > 0.95 && pl.cur.on > 0.95 && pl.cur.rest < 0.05) {
        const fz = Hl.list[k - 1];
        const pad = toC(fingerPoint(fz, 2, PAD_T, 0, new THREE.Vector3())); pad.y -= fz.padR[2];      // the fingertip's lowest skin
        const nNote = sampleAt(tr.sn, x), sK = clamp(sampleAt(tr.fS[k - 1], x), 0, 3), nK = sampleAt(tr.fN[k - 1], x);
        // the pad's place along its string: project onto the string line
        const S = stringPoint(new THREE.Vector3(), pl, sK, nut), Sb = stringPoint(new THREE.Vector3(), pl, sK, pl.inst.I.markers.bridge_top[1]);
        const dir = Sb.clone().sub(S), len = dir.length(); dir.multiplyScalar(1 / len);
        // the pad's place along its string as a fraction of the string (nut 0 .. bridge 1) against the note's (1 - 2^(-n/12));
        // in mm along the real string (it is slanted against the instrument's axis)
        const along = pad.clone().sub(S).dot(dir) / len;
        const tTh = 1 - Math.pow(2, -nNote / 12), tK = 1 - Math.pow(2, -nK / 12);
        const nPad = -12 * Math.log2(Math.max(1 - along, 1e-6));
        out.stopErr_mm = (along - tTh) * len * 1000;
        out.cents = (nPad - nNote) * 100;
        out.targetVsNote_mm = (tK - tTh) * len * 1000;                             // the finger's own target vs the note (guides)
        const press = stopCanon(pl, new THREE.Vector3(), sK, nNote, 1, 0);
        out.padToString_mm = pad.distanceTo(press) * 1000;
        out.note = nNote; out.string = sK;
      }
      // thumb
      const tz = Hl.fingers.thumb; fingerFK(tz, Hp, Hq, ws);
      const tp = toC(fingerPoint(tz, 2, PAD_T, tz.padR[2] * ws, new THREE.Vector3()));
      const nk = neckAt(pl, -tp.z);
      const f1 = Hl.list[0], f2 = Hl.list[1];
      const mid = toC(fingerPoint(f1, 2, PAD_T, 0, new THREE.Vector3())).add(toC(fingerPoint(f2, 2, PAD_T, 0, new THREE.Vector3()))).multiplyScalar(0.5);
      out.thumb = pl.group === 'cello' ? { behind_mm: (nk.lo - tp.y) * 1000, side_mm: tp.x * 1000, alongVsF12_mm: (-tp.z + mid.z) * 1000 }
        : { side_mm: (-tp.x - nk.hwN) * 1000, height_mm: (tp.y - (nk.lo + nk.hi) / 2) * 1000, alongVsF12_mm: (-tp.z + mid.z) * 1000 };
      // collisions (canonical, mm): finger surface below the fingerboard top inside its width; strings inside fingers
      // (except the stopping pad on its own string); fingers inside each other
      // (the fingerboard's surface from the strings: string height minus the action and the string radius at that place;
      // the neck height field also holds nut and pegbox, so it is not used here)
      let fb = 0, str = 0, ff = 0;
      const all = Hl.list.map((fz) => pts(fz).map(toC));
      const LH = LH_HAND[pl.kind], downOn = Hl.list.map((fz, f) => (f < 4 && sampleAt(tr.fD[f], x) > 0.5 ? Math.round(sampleAt(tr.fS[f], x)) : -1));
      for (let f = 0; f < 5; f++) {
        const fz = Hl.list[f], r0 = fz.padR[2], ptsC = all[f];
        for (let q = 0; q < ptsC.length; q++) {
          // (the end phalanx rounds off beyond the pad: the radius tapers to the tip like a cap)
          const tq = q >= 8 ? (q - 8) / 4 : 0, r = tq > PAD_T ? r0 * Math.sqrt(Math.max(0, 1 - ((tq - PAD_T) / (1 - PAD_T)) ** 2)) : r0;
          const pc = ptsC[q], yy = -pc.z;
          if (yy < pl.inst.yFbEnd || yy > nut) continue;
          const s0p = stringPoint(new THREE.Vector3(), pl, 0, yy), s3p = stringPoint(new THREE.Vector3(), pl, 3, yy);
          const fr = clamp((nut - yy) / pl.inst.fbLen, 0, 1), act = LH.actionNut + (LH.actionEnd - LH.actionNut) * fr + LH.strR;
          const xa = Math.min(s0p.x, s3p.x) - 0.003, xb = Math.max(s0p.x, s3p.x) + 0.003;
          if (f < 4 && q >= 4 && pc.x > xa && pc.x < xb) {               // (middle and end phalanx: the index base rests on the neck)
            const w = clamp((pc.x - s0p.x) / (s3p.x - s0p.x || 1e-9), 0, 1), top = s0p.y + (s3p.y - s0p.y) * w - act;
            const dep = (top - (pc.y - r)) * 1000 - 1.0;                                // skin below the board (1 mm pad compression)
            if (dep > fb) { fb = dep; out.fbWorst = [f, q]; }
          }
          for (let s2 = 0; s2 < 4; s2++) {
            if (q >= 9 && downOn[f] === s2) continue;                                   // its own string under a pressing pad
            const sp2 = stringPoint(new THREE.Vector3(), pl, s2, yy);
            const dd = Math.hypot(pc.x - sp2.x, pc.y - sp2.y);
            const dep = (r + LH.strR - dd) * 1000 - 0.5;                                // a string inside the finger's skin
            if (dep > str) { str = dep; out.strWorst = [f, q, s2]; }
          }
        }
        for (let g = f + 1; g < 4; g++) for (const a of ptsC.slice(4)) for (const b2 of all[g].slice(4)) ff = Math.max(ff, (1.6 * r0 - a.distanceTo(b2)) * 1000 - 2);
      }
      out.fbPen_mm = Math.max(fb, 0); out.stringThrough_mm = str; out.fingerFinger_mm = Math.max(ff, 0);
    }
    // joint limits: angles at a limit now (left and right)
    let atLim = 0;
    for (const H of [Hl, Hr]) for (const fz of H.list) { for (let j = 0; j < 3; j++) if (fz.ang[j] <= fz.lim[j][0] + 1e-4 || fz.ang[j] >= fz.lim[j][1] - 1e-4) atLim++; if (Math.abs(fz.abdAng) >= fz.abdLim[1] - 1e-4) atLim++; }
    out.atLimit = atLim;
    // bow hold: contact points on the stick
    if (pl.cur.playW > 0.95 && P.fingering > 0) {
      const Mm = new THREE.Matrix4().multiplyMatrices(pl.b.bow.matrixWorld, pl.bow.rel), Mmi = Mm.clone().invert();
      const Hp2 = worldP(new THREE.Vector3(), Hr.hand), Hq2 = worldQ(new THREE.Quaternion(), Hr.hand);
      out.bow = {};
      ['index', 'middle', 'ring', 'pinky', 'thumb'].forEach((fn, fi) => {
        const fz = Hr.list[fi], c = pl.hold.pad[fi];
        fingerFK(fz, Hp2, Hq2, ws);
        const cp = fingerPoint(fz, c.seg, c.t, fz.padR[c.seg] * ws, new THREE.Vector3()).applyMatrix4(Mmi);          // bow coords (m)
        const stick = new THREE.Vector3(0, pl.bow.stickY, cp.z);
        out.bow[fn] = { toTarget_mm: cp.distanceTo(c.p) * 1000, toStickSurface_mm: (cp.distanceTo(stick) - (HOLD_KIND[pl.kind]?.stickR || 0.0043)) * 1000 };
      });
    }
    return out;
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

  return { params, stats, attach, update, debug, bowU, measure, exportParams, importParams, reset, set, get, T,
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

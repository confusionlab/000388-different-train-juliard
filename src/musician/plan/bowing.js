// The bow's plan: strokes (which notes share a bow), bow direction, bow distribution (where in the bow each stroke starts
// and ends), and per note the sounding point, the force, the speed profile, contact / lift windows and the string level.
// Pure. The velocity shapes defined here are the single source: tracks.js integrates exactly these.
//
// Physics (why the numbers hang together):
//  * Helmholtz motion: the string's amplitude (and so the loudness) grows with bow speed v over the relative bow-bridge
//    distance beta (amplitude ~ v / beta; Cremer, The Physics of the Violin, 1984). So a dynamic is a target A = v / beta:
//    with a slow bow (a long note) the player moves closer to the bridge, with a fast bow (short notes, a fast up-bow)
//    further out - which is what string players are taught ("speed, weight and sounding point"). Askenfelt (1989) found
//    bow speed and bow-bridge distance to be the main loudness controls, with force rising with the dynamic but mostly
//    shaping the timbre.
//  * Schelleng (1973, JASA 53:26): Helmholtz motion only exists for a bow force between
//      F_max = 2 Z0 v / (dmu beta)            (above: raucous, the string sticks too long)
//      F_min ~ Z0^2 / (2 R dmu beta^2)        (below: "surface sound", double slipping)
//    Z0 = the string's wave impedance (instrument.js), dmu = static - dynamic rosin friction (0.4), R = the bridge's
//    resistance (R = 47 Z0). Schelleng's F_min also grows with v; Schoonderwaldt, Guettler & Askenfelt (Acta Acustica 94,
//    2008, bowing machine, 5-20 cm/s) measured it independent of bow speed and ~ 1/beta^2, so (round 2) F_min uses a fixed
//    reference speed V_FMIN = 0.2 m/s: the calibration is unchanged at 0.2 m/s (violin A string, beta 0.1: 0.1 - 1.9 N,
//    inside Askenfelt's performance range), stricter for slow bows and looser for fast ones. The planner picks the force at a
//    dynamic-dependent share of the window in log space (louder: more weight, nearer F_max).
//  * beta here is relative to the STOPPED (vibrating) length. In high positions the string is shorter, so for the same beta
//    the bow moves towards the bridge: `sp` (MusicianState.bow.sound_point) is the distance from the bridge as a share of the
//    OPEN string length, which is where the motion layer must put the hair.
//  * Measured ranges this stays inside: violin bow-bridge distance 11-55 mm in normal playing (6-65 mm at the extremes),
//    force 0.5-1.5 N typical (Askenfelt 1986/1989); cello whole-bow legato 6-32 cm/s (mean 16.6), bow-bridge distance
//    24-112 mm (mean 59), detache mean 40 cm/s, max 90 cm/s (Chudy, Dixon & Perez, ICA 2013, 6 cellists).
//
// Bowing practice (Galamian, Principles of Violin Playing and Teaching; Flesch, The Art of Violin Playing; Fischer, Basics;
// Adler, The Study of Orchestration, ch. 2):
//  * slurred notes share one bow; otherwise the bow changes on every note;
//  * down-bow on the downbeat / strong accents (more weight is available at the frog: Askenfelt's data, via Moody 2016),
//    up-bow for an upbeat (anacrusis); a retake or a hooked bowing restores the "right" bow when the alternation would put
//    the downbeat on an up-bow; crescendo on a long note sits naturally in an up-bow (the arm's weight grows towards the frog);
//  * bow distribution: each stroke gets bow in proportion to its duration and dynamic, and the bow is steered (with
//    longer / shorter strokes and retakes) so the next passage starts in the right part of the bow: spiccato around the
//    balance point, martele in the upper half, fast detache in the middle / upper half, loud accents and chords at the
//    frog, the long notes with as much bow as the dynamic allows;
//  * a note (or slur) longer than the bow: the player changes bow inaudibly at a sensible place (on a beat, at a note
//    change inside the slur, not right after the attack or just before the end) - see splitStroke; when one bow is
//    enough but only from one end, the bow distribution DP plans the previous strokes so the long one starts there.
// The direction and distribution are solved together by dynamic programming over strokes (state = direction and the bow
// position at the end of the stroke), so retakes, hooks and long-short compensations come out of one cost.

import { PP_MEASURED } from '../../train/procplay_rigs.js';
import { beatStrength } from './score.js';

// amp: the Helmholtz amplitude target v / beta (m/s) at pp .. ff. Round 2: ff lowered (violin 12 -> 8, viola 11 -> 7.5,
// cello 9 -> 6.5) so a sustained ff is a whole bow of ~3-4 s, as players do: violin ff at ~0.2 m/s and beta 1/30 is 6-7
// (Askenfelt's ranges); cello whole-bow legato 6-32 cm/s at 24-112 mm from the bridge (Chudy et al. 2013) gives at most ~9
// at the extremes. Short loud strokes reach the same amplitude with a fast bow further from the bridge.
export const BOW = {
  violin: { vLeg: [0.07, 0.42], vDet: [0.12, 0.6], amp: [0.8, 8], beta: [0.025, 0.2], sp: [0.02, 0.165], fCap: 3.2,
    lift: 0.02, spicLift: [0.004, 0.012], sautLift: 0.0025, tilt: 0.21 },
  viola: { vLeg: [0.065, 0.4], vDet: [0.11, 0.56], amp: [0.75, 7.5], beta: [0.025, 0.2], sp: [0.02, 0.16], fCap: 4,
    lift: 0.022, spicLift: [0.004, 0.012], sautLift: 0.0025, tilt: 0.2 },
  cello: { vLeg: [0.06, 0.36], vDet: [0.1, 0.5], amp: [0.6, 6.5], beta: [0.025, 0.2], sp: [0.02, 0.155], fCap: 8,
    lift: 0.03, spicLift: [0.005, 0.015], sautLift: 0.003, tilt: 0.14 },
};
export const DMU = 0.4, RK = 47, V_FMIN = 0.2;
export const U_MIN = 0.02, U_MAX = 0.98;
const USABLE = U_MAX - U_MIN;
// staccato dots on separate notes faster than this (s between onsets) are played off the string (spiccato); slower ones
// on the string (Galamian: on-string staccato / martele in slow tempi, spiccato from moderate tempi up)
export const SPIC_IOI = 0.17;
// splitting: a stroke is split when its minimum (Schelleng-feasible) bow exceeds SPLIT.min of the hair, or when playing
// it in one bow would slow the bow to less than 1 / SPLIT.slow of the speed its dynamic wants
export const SPLIT = { min: 0.88, slow: 1.6, minPart: 0.35 };
// optional per-note `bowU` [u0, u1] (score input: where on the hair a recording played the stroke, e.g. the carriage capture's bow
// changes, tools/musician/perf/score_from_capture.mjs): the stroke's start / end are pulled towards it, weight per (du / sd)^2.
// Physics (Schelleng, the stroke's wanted length) still decides; the hint only chooses between plausible distributions.
export const BOW_U_HINT = { w: 1.0, sd: 0.08 };
const NBIN = 49;                                          // bow-position grid for the DP (2 % of the hair)
const binU = (b) => U_MIN + (U_MAX - U_MIN) * (b / (NBIN - 1));
const uBin = (u) => Math.max(0, Math.min(NBIN - 1, Math.round(((u - U_MIN) / (U_MAX - U_MIN)) * (NBIN - 1))));

const lerp = (a, b, x) => a + (b - a) * x;
const clamp = (x, a, b) => (x < a ? a : x > b ? b : x);
const sstep = (x) => { x = clamp(x, 0, 1); return x * x * (3 - 2 * x); };
const dynX = (d) => clamp((d - 0.15) / 0.75, 0, 1);       // pp -> 0, ff -> 1
// the dynamic of a note at time t (a hairpin inside the note is linear in time)
export const dynAt = (nt, t) => (nt.dynEnd == null ? nt.dyn : lerp(nt.dyn, nt.dynEnd, clamp((t - nt.t0) / (nt.t1 - nt.t0), 0, 1)));

export function schelleng(z0, v, beta) {
  const fmax = (2 * z0 * Math.abs(v)) / (DMU * beta);
  const fmin = (z0 * V_FMIN) / (2 * RK * DMU * beta * beta);
  return { fmin, fmax };
}
export function ampTarget(kind, dyn) {
  const [a0, a1] = BOW[kind].amp;
  return a0 * Math.pow(a1 / a0, dynX(dyn));
}

// articulation families
const OFF_STRING = new Set(['spiccato', 'sautille']);
const STOPPED = new Set(['martele', 'staccato']);           // the bow stops on the string after the attack

// ---------------------------------------------------------------------------------------------------------------------
// velocity shapes. All are >= 0 weights over time; every one reaches exactly 0 at its window's ends, so the bow position
// is C1 through every bow change (the bow reverses with continuous velocity, as in the measured profiles).

// the measured speed profile over a stroke (|v| / mean, 51 points), blended short (0.15-0.5 s) / sustained (>= 0.5 s) by
// duration and with its end values pulled to 0 (the reversal itself)
export function measuredProfile(kind, dur) {
  const P = PP_MEASURED[kind].profile;
  const w = sstep((dur - 0.3) / 0.4);
  const n = P.short.length, out = new Float64Array(n);
  for (let i = 0; i < n; i++) out[i] = lerp(P.short[i], P.sustained[i], w);
  const a = out[0], b = out[n - 1];
  for (let i = 0; i < n; i++) out[i] -= lerp(a, b, i / (n - 1));
  return out;
}
function sampleProfile(p, x) {
  if (x <= 0 || x >= 1) return 0;
  const f = x * (p.length - 1), i = Math.floor(f), r = f - i;
  return Math.max(0, lerp(p[i], p[Math.min(p.length - 1, i + 1)], r));
}
// martele: the bite (pressure before the motion), a fast start and a stop (Galamian): front-loaded bell
const marteleShape = (x) => (x <= 0 || x >= 1 ? 0 : Math.pow(x, 0.55) * Math.pow(1 - x, 1.6));
// on-string staccato: a short, rounder push
const staccatoShape = (x) => (x <= 0 || x >= 1 ? 0 : Math.pow(Math.sin(Math.PI * x), 1.3));
// off-string strokes: horizontal speed peaks at the contact (the bottom of the bow's arc) and reverses in the air
const bell = (x, peak) => (x <= 0 || x >= 1 ? 0 : x < peak ? 0.5 - 0.5 * Math.cos(Math.PI * (x / peak)) : 0.5 + 0.5 * Math.cos(Math.PI * ((x - peak) / (1 - peak))));
// portato (loure): notes in one bow, each gently re-articulated by a slowing of the bow between them (never stopping)
const portatoShape = (x) => 0.4 + 0.6 * Math.pow(Math.sin(Math.PI * clamp(x, 0, 1)), 0.7);

// One velocity-weight function per stroke: w(t) >= 0 on [stroke.ts, stroke.te]; the note segments' areas are their bow.
// A segment's gain may change linearly over it (gain -> gain1): a hairpin inside the note speeds the bow up / slows it.
export function strokeWeight(kind, st, notes) {
  const segs = st.segs;                                   // per note piece: { k, a, b, shape, peak, gain, gain1 }
  return (t) => {
    let w = 0;
    for (const s of segs) {
      if (t <= s.a || t >= s.b) continue;
      const x = (t - s.a) / (s.b - s.a);
      let v;
      switch (s.shape) {
        case 'martele': v = marteleShape(x); break;
        case 'staccato': v = staccatoShape(x); break;
        case 'bell': v = bell(x, s.peak); break;
        case 'portato': v = portatoShape(x); break;
        default: v = 1;
      }
      w += v * (s.gain1 == null ? s.gain : lerp(s.gain, s.gain1, x));
    }
    if (st.legatoProfile) {
      // a connected stroke: the measured profile over the whole stroke, times the notes' own gains (dynamics)
      const x = (t - st.ts) / (st.te - st.ts);
      w *= sampleProfile(st.legatoProfile, x);
    }
    return w;
  };
}

// integral of w over [a, b] (Simpson, 1 ms steps)
export function integrate(w, a, b) {
  if (b <= a) return 0;
  const n = Math.max(2, Math.ceil((b - a) / 0.001) & ~1), h = (b - a) / n;
  let s = w(a) + w(b);
  for (let i = 1; i < n; i++) s += (i & 1 ? 4 : 2) * w(a + i * h);
  return (s * h) / 3;
}

// ---------------------------------------------------------------------------------------------------------------------

function noteArtic(nt) {
  let a = nt.artic;
  if (nt.pizz) return 'pizz';
  // marcato (^): a heavy accent; separate and not long, a player makes it a martele at the frog, otherwise an accent
  if (a === 'marcato') a = nt.slur == null && nt.dur <= 0.6 ? 'martele' : 'accent';
  // staccato dots on quick separate notes are played off the string
  if (a === 'staccato' && nt.slur == null && nt.ioi < SPIC_IOI) a = 'spiccato';
  // spiccato that is too fast for a controlled throw becomes sautille (the stick bounces by itself near the middle), about
  // 9 notes a second and faster; and sautille that is too slow can only be spiccato
  if (a === 'spiccato' && nt.ioi < 0.11) a = 'sautille';
  if (a === 'sautille' && nt.ioi > 0.16) a = 'spiccato';
  return a;
}

// Strokes: slur groups of bowed notes (pizzicato notes leave the bow). Each stroke lists its note pieces { k, a, b }: a
// whole note, or the part of a long note between hidden bow changes (after splitStroke).
function buildStrokes(notes) {
  const strokes = [];
  for (const nt of notes) {
    if (nt.art === 'pizz') continue;
    const last = strokes[strokes.length - 1];
    if (last && last.group === nt.group) { last.ks.push(nt.i); last.pieces.push({ k: nt.i, a: nt.t0, b: nt.t1 }); }
    else strokes.push({ group: nt.group, ks: [nt.i], pieces: [{ k: nt.i, a: nt.t0, b: nt.t1 }] });
  }
  return strokes;
}

// the Schelleng-feasible beta range of a note (bridge limit .. end of the fingerboard), as beta of the vibrating length
function betaRange(inst, f) {
  const B = BOW[inst.kind];
  const Lopen = inst.lengths[f.s], Lstop = Lopen * Math.pow(2, -(f.nBow ?? f.n) / 12);
  return { Lopen, Lstop, bLo: Math.max(B.beta[0], (B.sp[0] * Lopen) / Lstop), bHi: Math.min(B.beta[1], (B.sp[1] * Lopen) / Lstop) };
}

// How much bow (share of the hair) a stroke wants, and the limits (Schelleng-feasible speeds for its dynamic)
function strokeNeeds(inst, st, notes, fing) {
  const B = BOW[inst.kind], H = inst.hair;
  let Lmin = 0, Lmax = 0, Lpref = 0, D = 0;
  let regionT = null, regionW = 0;
  const kind0 = notes[st.pieces[0].k].art;
  for (const pc of st.pieces) {
    const nt = notes[pc.k], art = nt.art, f = fing[pc.k];
    const dur = pc.b - pc.a, dm = 0.5 * (dynAt(nt, pc.a) + dynAt(nt, pc.b)), d = dynX(dm);
    const A = ampTarget(inst.kind, dm);
    const { bLo, bHi } = betaRange(inst, f);
    D += dur;
    if (OFF_STRING.has(art)) {
      const ln = art === 'sautille' ? lerp(0.02, 0.035, d) : lerp(0.035, 0.08, d);
      Lpref += ln; Lmin += ln * 0.5; Lmax += ln * 1.8;
      regionT = inst.balance + (art === 'sautille' ? 0.06 : -0.02); regionW = 3;
    } else if (STOPPED.has(art)) {
      const ln = art === 'martele' ? lerp(0.16, 0.3, d) : lerp(0.05, 0.12, d);
      Lpref += ln; Lmin += ln * 0.45; Lmax += Math.min(0.55, ln * 1.8);
      if (art === 'martele') { regionT = 0.66; regionW = 2; }
      else if (regionT == null) { regionT = 0.55; regionW = 0.6; }
    } else {
      // separate (detache / accent) strokes are quick only when the notes are short: a long separate note is a sustained
      // stroke and wants the legato speed (blend 0.4 .. 1 s)
      const vLeg = lerp(B.vLeg[0], B.vLeg[1], d), vDet = lerp(B.vDet[0], B.vDet[1], d);
      const vp = art === 'detache' || art === 'accent' ? lerp(vDet, vLeg, sstep((dur - 0.4) / 0.6)) : vLeg;
      // Schelleng-feasible speed range for this dynamic: v = A beta, beta in [bLo, bHi]
      const vmin = A * bLo, vmax = A * bHi;
      // harmonics speak with a faster, lighter bow (teachers' advice: Violin Lounge, violinist.com; no measured study)
      let v = clamp(vp * (art === 'accent' ? 1.2 : 1) * (nt.harmonic ? 1.2 : 1), vmin, vmax);
      Lpref += (v * dur) / H; Lmin += (vmin * dur) / H; Lmax += (vmax * dur) / H;
      // short detache: soft in the upper half (the bow's own weight is less there), loud towards the lower half; bowed
      // tremolo lives in the upper half near the tip
      if (art === 'detache' && dur < 0.5 && regionT == null) { regionT = nt.tremolo ? 0.78 : lerp(0.68, 0.38, d); regionW = nt.tremolo ? 2 : 0.8; }
      if ((art === 'accent' || nt.double || nt.accent || nt.attack === 'fp') && dm >= 0.75) { regionT = 0.28; regionW = 1.2; }
    }
  }
  const LprefRaw = Lpref;
  Lpref = clamp(Lpref, 0.01, USABLE * 0.92);
  Lmin = clamp(Math.min(Lmin, Lpref), 0.006, USABLE * 0.95);
  Lmax = clamp(Math.max(Lmax, Lpref), Lpref, USABLE);
  // a long sustained note should use most of the bow if the dynamic allows: pull the preference up towards the max
  if (!OFF_STRING.has(kind0) && !STOPPED.has(kind0) && D > 1.2) Lpref = clamp(Math.max(Lpref, Math.min(Lmax, 0.75 * USABLE)), Lmin, Lmax);
  return { D, Lmin, Lmax, Lpref, LprefRaw, LminRaw: Lmin, regionT, regionW };
}

// A stroke that needs more bow than there is: hidden bow changes. Where a player puts them: at a note change inside the
// slur if one is near the right place, else on a beat inside the long note; never in the first or last SPLIT.minPart s of
// a note piece (the attack and the end of the note are heard). The parts get roughly equal shares of the time.
function splitStroke(inst, st, notes) {
  if (st.pieces.some((pc) => OFF_STRING.has(notes[pc.k].art) || STOPPED.has(notes[pc.k].art))) return null;
  const need = Math.max(st.minRaw / SPLIT.min, st.LprefRaw / SPLIT.slow);
  if (need <= USABLE) return null;
  const parts = Math.min(8, Math.ceil(need / USABLE));
  const ta = st.pieces[0].a, tb = st.pieces.at(-1).b, D = tb - ta;
  const cands = [];
  st.pieces.forEach((pc, q) => {
    const nt = notes[pc.k];
    if (q > 0) cands.push({ t: pc.a, boundary: true, strength: nt.strength });
    const bs = nt.beatSec || 0.5;
    for (let m = 1; pc.a + m * bs <= pc.b - SPLIT.minPart + 1e-9; m++) {
      const t = pc.a + m * bs;
      if (t - pc.a < SPLIT.minPart) continue;
      cands.push({ t, boundary: false, strength: beatStrength((nt.inBar ?? 0) + m, nt.barBeats ?? 4, nt.beatUnit ?? 4) });
    }
  });
  const cuts = [];
  let lo = ta + SPLIT.minPart;
  for (let j = 1; j < parts; j++) {
    const target = ta + (D * j) / parts, span = D / parts;
    let best = null, bc = Infinity;
    for (const c of cands) {
      if (c.t < lo || c.t > tb - SPLIT.minPart * (parts - j)) continue;
      const cost = 2 * Math.abs(c.t - target) / span - 0.25 * c.strength - (c.boundary ? 0.35 : 0);
      if (cost < bc) { bc = cost; best = c; }
    }
    const t = best ? best.t : clamp(target, lo, tb - SPLIT.minPart);
    cuts.push(t); lo = t + SPLIT.minPart;
  }
  // cut the pieces
  const out = [];
  let cur = { group: st.group, ks: [], pieces: [] }, ci = 0;
  const flush = () => { if (cur.pieces.length) out.push(cur); cur = { group: st.group, ks: [], pieces: [] }; };
  for (const pc of st.pieces) {
    let a = pc.a;
    while (ci < cuts.length && cuts[ci] <= a + 1e-9) { flush(); ci++; }
    while (ci < cuts.length && cuts[ci] < pc.b - 1e-9) {
      cur.pieces.push({ k: pc.k, a, b: cuts[ci] }); if (!cur.ks.includes(pc.k)) cur.ks.push(pc.k);
      flush(); a = cuts[ci]; ci++;
    }
    cur.pieces.push({ k: pc.k, a, b: pc.b }); if (!cur.ks.includes(pc.k)) cur.ks.push(pc.k);
  }
  flush();
  for (const s of out) s.hidden = s.pieces[0].a > notes[s.pieces[0].k].t0 + 1e-6;    // starts inside a note: inaudible change
  return out.length > 1 ? out : null;
}

// can stroke st follow prev without leaving the string? (connected bow change)
function connected(notes, prev, st) {
  const pa = prev.pieces.at(-1), pb = st.pieces[0];
  const a = notes[pa.k], b = notes[pb.k];
  const gap = pb.a - pa.b;
  if (OFF_STRING.has(a.art) || OFF_STRING.has(b.art)) return gap < 0.03;   // off-string strokes connect through the air
  return gap < 0.1;
}

export function planBowing(inst, notes, fing, opts = {}) {
  for (const nt of notes) nt.art = noteArtic(nt);
  let strokes = buildStrokes(notes);
  for (const st of strokes) Object.assign(st, strokeNeeds(inst, st, notes, fing));
  // split strokes that cannot be played in one bow (hidden bow changes)
  const expanded = [];
  for (const st of strokes) {
    st.minRaw = st.Lmin;
    // the unclamped minimum: recompute from the pieces (strokeNeeds clamps it to the hair)
    let raw = 0;
    for (const pc of st.pieces) {
      const nt = notes[pc.k];
      if (OFF_STRING.has(nt.art) || STOPPED.has(nt.art)) { raw = 0; break; }
      const dm = 0.5 * (dynAt(nt, pc.a) + dynAt(nt, pc.b));
      raw += (ampTarget(inst.kind, dm) * betaRange(inst, fing[pc.k]).bLo * (pc.b - pc.a)) / inst.hair;
    }
    st.minRaw = raw;
    const parts = splitStroke(inst, st, notes);
    if (!parts) { expanded.push(st); continue; }
    for (const p of parts) { Object.assign(p, strokeNeeds(inst, p, notes, fing)); p.splitOf = parts.length; expanded.push(p); }
  }
  strokes = expanded;
  const S = strokes.length;
  if (!S) return { strokes: [], notes: notes.map((nt) => pizzBow(inst, nt, fing[nt.i])) };
  // ---- DP over strokes: state (dir, end bin)
  const INF = 1e18;
  const cost = [], back = [], choice = [];
  for (let j = 0; j < S; j++) {
    const st = strokes[j], first = notes[st.pieces[0].k];
    const fresh = !st.hidden;                              // the stroke starts a note (not a hidden change inside one)
    const Ls = [];
    for (let q = 0; q < 9; q++) Ls.push(lerp(st.Lmin, st.Lmax, q / 8));
    Ls.push(st.Lpref);
    const cj = new Float64Array(2 * NBIN).fill(INF), bj = new Int32Array(2 * NBIN).fill(-1), chj = new Array(2 * NBIN);
    const conn = j > 0 && connected(notes, strokes[j - 1], st);
    const gap = j > 0 ? st.pieces[0].a - strokes[j - 1].pieces.at(-1).b : Infinity;
    const lastNote = notes[st.pieces.at(-1).k];
    for (let di = 0; di < 2; di++) {
      const dir = di === 0 ? 1 : -1;                     // +1 down-bow (frog -> tip, u grows), -1 up-bow
      // direction costs
      let cd = 0;
      if (fresh) {
        if (first.bowHint && first.bowHint !== dir) cd += 60;
        const strong = first.strength * (first.phraseStart || !conn ? 1 : 0.35);
        if (dir < 0) cd += 0.9 * strong + 0.5 * strong * (first.art === 'accent' || first.art === 'martele' || first.accent ? 1 : 0) * dynX(first.dyn);
        if (dir < 0 && first.attack === 'fp') cd += 0.4;  // fp: the weight of the frog for the loud attack
      }
      // an upbeat into a strong note likes an up-bow
      const nextFirst = strokes[j + 1] && !strokes[j + 1].hidden ? notes[strokes[j + 1].pieces[0].k] : null;
      // (a pickup: a phrase starting on a weaker beat than the note it leads to)
      if (fresh && dir > 0 && nextFirst && nextFirst.strength >= 0.6 && nextFirst.strength > first.strength + 0.3 && (first.phraseStart || !conn) && st.ks.length === 1) cd += 0.7;
      // crescendo into the next note over a long stroke: up-bow; diminuendo: down-bow; the same for a hairpin inside it
      if (nextFirst && st.D > 0.8) { const dd = nextFirst.dyn - lastNote.dyn; if (dd > 0.1 && dir > 0) cd += 0.2; if (dd < -0.1 && dir < 0) cd += 0.15; }
      {
        const pa = st.pieces[0], pb = st.pieces.at(-1);
        const dd = dynAt(notes[pb.k], pb.b) - dynAt(notes[pa.k], pa.a);
        if (st.D > 0.5 && dd > 0.1 && dir > 0) cd += 0.25;
        if (st.D > 0.5 && dd < -0.1 && dir < 0) cd += 0.2;
      }
      if (j === S - 1 && st.D > 0.8 && dir < 0) cd += 0.25;  // a final long note: down-bow
      for (const L of Ls) {
        // L cost: how far from the wanted amount of bow (relative)
        // (log ratio: too little bow forces the sounding point onto the bridge, too much makes the sound thin - both bad)
        const cl = 2.5 * Math.pow(Math.log(Math.max(L, 0.004) / Math.max(st.Lpref, 0.004)), 2);
        for (let b0 = 0; b0 < NBIN; b0++) {
          const u0 = binU(b0), u1 = u0 + dir * L;
          if (u1 < U_MIN - 1e-9 || u1 > U_MAX + 1e-9) continue;
          const b1 = uBin(u1);
          // region preference on the stroke's middle; avoid ending at the very extremes unless the stroke is long
          const um = 0.5 * (u0 + u1);
          let cr = st.regionT != null ? st.regionW * Math.pow((um - st.regionT) / 0.15, 2) : 0;
          if (L < 0.4) cr += 0.6 * (sstep((0.08 - Math.min(u1 - U_MIN, U_MAX - u1)) / 0.06));
          if (fresh && first.bowU && lastNote.bowU) cr += BOW_U_HINT.w * (((u0 - first.bowU[0]) / BOW_U_HINT.sd) ** 2 + ((u1 - lastNote.bowU[1]) / BOW_U_HINT.sd) ** 2);
          const unary = cd + cl + cr;
          let best = INF, bi = -1;
          if (j === 0) {
            // the first stroke: bow brought to its start in the air beforehand; mild preference to start low for a
            // down-bow and high for an up-bow
            best = 0.3 * (dir > 0 ? u0 : 1 - u0);
          } else {
            for (let pd = 0; pd < 2; pd++) {
              const pdir = pd === 0 ? 1 : -1;
              for (let pb = 0; pb < NBIN; pb++) {
                const pc = cost[j - 1][pd * NBIN + pb];
                if (pc >= INF) continue;
                const pu = binU(pb);
                let c = pc;
                if (conn) {
                  if (pb !== b0) continue;                 // the bow continues from where it is
                  if (pdir === dir) {
                    // same direction without leaving the string: a hooked bowing (stop, continue) - fine after a short
                    // stopped or dotted note, otherwise unidiomatic; inside a held note it would be heard: never
                    const pa = notes[strokes[j - 1].pieces.at(-1).k];
                    c += !fresh ? 50 : STOPPED.has(pa.art) || gap > 0.03 ? 0.7 : 1.6;
                  }
                } else {
                  // lifted: the bow may travel through the air (a retake / circle) if there is time
                  const du = Math.abs(u0 - pu);
                  const tAir = Math.max(0, gap);
                  if (du * inst.hair > 1.4 * tAir + 0.01) continue;              // ~1.4 m/s through the air at most
                  // retaking in a rest is ordinary; a little effort per distance, a circle in the same direction a bit more
                  c += 0.25 * du + (pdir === dir ? 0.3 : 0) + (du > 0.02 ? 0.08 : 0);
                }
                if (c < best) { best = c; bi = pd * NBIN + pb; }
              }
            }
          }
          if (best >= INF) continue;
          const tot = best + unary, idx = di * NBIN + b1;
          if (tot < cj[idx]) { cj[idx] = tot; bj[idx] = bi; chj[idx] = { dir, u0, u1, L }; }
        }
      }
    }
    cost.push(cj); back.push(bj); choice.push(chj);
  }
  // backtrack
  let idx = -1;
  { let b = INF; for (let i = 0; i < 2 * NBIN; i++) if (cost[S - 1][i] < b) { b = cost[S - 1][i]; idx = i; } }
  if (idx < 0) throw new Error('bowing: no feasible bow distribution');
  for (let j = S - 1; j >= 0; j--) {
    const ch = choice[j][idx];
    Object.assign(strokes[j], ch);
    idx = back[j][idx];
  }
  // connected strokes continue exactly where the last one ended (the DP works on a 2 % grid)
  for (let j = 1; j < S; j++) {
    const st = strokes[j];
    if (!connected(notes, strokes[j - 1], st)) continue;
    st.u0 = strokes[j - 1].u1;
    st.u1 = clamp(st.u0 + st.dir * st.L, U_MIN, U_MAX);
  }
  // ---- per stroke: timing windows, velocity segments, and the notes' bow parameters
  for (let j = 0; j < S; j++) shapeStroke(inst, strokes, j, notes, fing);
  const perNote = notes.map((nt) => (nt.art === 'pizz' ? pizzBow(inst, nt, fing[nt.i]) : null));
  for (const st of strokes) {
    for (const k of st.ks) {
      const nb = st.noteBow[k];
      if (!perNote[k]) perNote[k] = { ...nb, pieces: [] };
      perNote[k].pieces.push({ stroke: nb.stroke, dir: nb.dir, u0: nb.u0, u1: nb.u1, active: nb.active, hidden: !!st.hidden && st.ks[0] === k });
    }
  }
  for (const b of perNote) if (b && b.pieces) { if (b.pieces.length < 2) delete b.pieces; else b.split = b.pieces.length; }
  // string levels (with crossing timing) are made in tracks from the per-note `level`
  return { strokes: strokes.map(stripStroke), notes: perNote };
}

// a pizzicato note's "bow" entry: no stroke; the level is the plucked string(s), sp where the finger plucks
export const PIZZ = { sp: [0.26, 0.18] };      // pluck point (share of the open string from the bridge): soft .. loud
function pizzBow(inst, nt, f) {
  const chord = f.chord.map((c) => c.s);
  const level = chord.length > 1 ? (Math.min(...chord) + Math.max(...chord)) / 2 : f.s;
  return { stroke: -1, pizz: true, snap: nt.pizz === 'snap', dir: 0, u0: null, u1: null, active: [nt.t0, nt.t0], speed: 0,
    beta: null, sp: +lerp(PIZZ.sp[0], PIZZ.sp[1], dynX(nt.dyn)).toFixed(4), force: 0, fmin: 0, fmax: 0, level, art: 'pizz',
    amp: 0, off: false, stopped: false, lift: 0 };
}

function stripStroke(st) {
  return { ks: st.ks, pieces: st.pieces, hidden: !!st.hidden, dir: st.dir, u0: st.u0, u1: st.u1, ts: st.ts, te: st.te, conn: st.conn,
    legato: !!st.legatoProfile, segs: st.segs, Lpref: +st.Lpref.toFixed(4), Lmin: +st.Lmin.toFixed(4), Lmax: +st.Lmax.toFixed(4),
    profileDur: st.profileDur, splitOf: st.splitOf ?? 1 };
}

// the sound of a note at a given bow speed and dynamic: beta (Helmholtz amplitude target, inside the feasible range),
// the sounding point and the force (a dynamic-dependent share of the Schelleng window)
function soundFor(inst, nt, f, speed, dyn) {
  const B = BOW[inst.kind];
  const { Lopen, Lstop, bLo, bHi } = betaRange(inst, f);
  const A = ampTarget(inst.kind, dyn);
  let beta = clamp(speed / A, bLo, bHi);
  // off-string and stopped strokes: the speed at the contact is the bell's peak, the sounding point is set for it but
  // these strokes are played a little further from the bridge (lighter, more ring)
  if (OFF_STRING.has(nt.art) || STOPPED.has(nt.art)) beta = clamp(beta * 1.1, bLo, bHi);
  let phi = clamp(0.3 + 0.38 * dynX(dyn), 0.2, 0.75);
  if (nt.art === 'accent' || nt.art === 'martele' || nt.accent) phi = Math.min(0.85, phi + 0.12);
  if (OFF_STRING.has(nt.art)) phi = Math.max(0.2, phi - 0.1);
  // harmonics: lighter and a little nearer the bridge; sul ponticello: at the bridge limit, light (glassy, the upper
  // partials); sul tasto: over the end of the fingerboard, light (flautando)
  if (nt.harmonic) { beta = clamp(beta * 0.85, bLo, bHi); phi = Math.max(0.15, phi - 0.1); }
  if (nt.spHint === 'pont') { beta = clamp(bLo * 1.1, bLo, bHi); phi = Math.max(0.15, phi - 0.12); }
  if (nt.spHint === 'tasto') { beta = bHi; phi = Math.max(0.15, phi - 0.15); }
  const z0 = inst.z0[f.s];
  const vRef = Math.max(speed, 0.02);
  const { fmin, fmax } = schelleng(z0, vRef, beta);
  let force = Math.exp(lerp(Math.log(fmin), Math.log(fmax), phi));
  force = Math.min(force, B.fCap, 0.92 * fmax);
  force = Math.max(force, 1.15 * fmin);
  return { beta, sp: (beta * Lstop) / Lopen, force, fmin, fmax, A };
}

// timing windows and per-note values of one stroke
function shapeStroke(inst, strokes, j, notes, fing) {
  const st = strokes[j], B = BOW[inst.kind], H = inst.hair;
  const prev = strokes[j - 1];
  st.conn = j > 0 ? connected(notes, prev, st) : false;
  st.segs = [];
  const P = st.pieces;
  const allOn = P.every((pc) => !OFF_STRING.has(notes[pc.k].art) && !STOPPED.has(notes[pc.k].art));
  st.ts = P[0].a; st.te = P.at(-1).b;
  const gainOf = (nt, d) => lerp(0.75, 1.25, dynX(d)) * (nt.art === 'accent' ? 1.1 : 1);
  if (allOn) {
    // a connected stroke (detache, legato slur, accent, tenuto, portato): one measured profile over the whole stroke;
    // within it each note's share follows its duration and dynamic (louder: faster). A hairpin inside a note changes the
    // bow speed along with it (gain -> gain1; the sounding point and force follow in the note's bow values below).
    st.legatoProfile = measuredProfile(inst.kind, st.te - st.ts);
    st.profileDur = st.te - st.ts;
    P.forEach((pc, q) => {
      const nt = notes[pc.k];
      const a = q === 0 ? st.ts : pc.a, b = q === P.length - 1 ? st.te : P[q + 1].a;
      const seg = { k: pc.k, a, b, shape: nt.art === 'portato' && P.length > 1 ? 'portato' : 'flat', gain: gainOf(nt, dynAt(nt, a)) };
      if (nt.dynEnd != null) {
        const A0 = ampTarget(inst.kind, dynAt(nt, a)), A1 = ampTarget(inst.kind, dynAt(nt, b));
        seg.gain1 = +(seg.gain * Math.pow(A1 / A0, 0.4)).toFixed(4);
      }
      st.segs.push(seg);
    });
  } else {
    for (const pc of P) {
      const k = pc.k, nt = notes[k], art = nt.art;
      if (OFF_STRING.has(art)) {
        // window between the turning points in the air: half way to the neighbouring onsets
        const pn = notes[k - 1], nn = notes[k + 1];
        const prevOff = pn && OFF_STRING.has(pn.art) && nt.t0 - pn.t1 < 0.05;
        const nextOff = nn && OFF_STRING.has(nn.art) && nn.t0 - nt.t1 < 0.05;
        const a = prevOff ? nt.t0 - 0.5 * (nt.t0 - pn.t0) : Math.max(pn ? pn.t1 : nt.t0 - 0.2, nt.t0 - Math.min(0.12, 0.5 * nt.ioi));
        const b = nextOff ? nt.t0 + 0.5 * (nn.t0 - nt.t0) : Math.min(nt.t1 + 0.06, nt.t0 + Math.max(nt.dur, 0.08));
        const peak = clamp((nt.t0 + 0.004 - a) / (b - a), 0.05, 0.7);
        st.segs.push({ k, a, b, shape: 'bell', peak, gain: 1 });
      } else if (STOPPED.has(art)) {
        const act = art === 'martele' ? Math.min(0.6 * nt.dur, 0.26) : Math.min(0.55 * nt.dur, 0.2);
        st.segs.push({ k, a: nt.t0, b: nt.t0 + act, shape: art, gain: 1 });
      } else {
        st.segs.push({ k, a: nt.t0, b: nt.t1, shape: 'staccato', gain: 1 });
      }
    }
    st.ts = Math.min(st.ts, st.segs[0].a); st.te = Math.max(...st.segs.map((s) => s.b));
  }
  // each note's share of the stroke's bow: the integral of the shape over its segment (the same function tracks.js uses)
  const w = strokeWeight(inst.kind, st, notes);
  const areas = st.segs.map((s) => integrate(w, s.a, s.b));
  const tot = areas.reduce((x, y) => x + y, 0) || 1;
  st.noteBow = {};
  let u = st.u0;
  st.segs.forEach((s, q) => {
    const nt = notes[s.k], f = fing[s.k];
    const du = (st.u1 - st.u0) * (areas[q] / tot);
    const actDur = s.b - s.a;
    const speed = Math.abs(du) * H / Math.max(actDur, 1e-3);                 // mean speed over the active window (m/s)
    const dm = 0.5 * (dynAt(nt, s.a) + dynAt(nt, s.b));
    const snd = soundFor(inst, nt, f, speed, dm);
    const chord = f.chord.map((c) => c.s);
    const level = chord.length > 1 ? (Math.min(...chord) + Math.max(...chord)) / 2 : f.s;
    const nb = {
      stroke: j, dir: st.dir, u0: +u.toFixed(4), u1: +(u + du).toFixed(4), active: [s.a, s.b], speed: +speed.toFixed(4),
      beta: +snd.beta.toFixed(4), sp: +snd.sp.toFixed(4), force: +snd.force.toFixed(3),
      fmin: +snd.fmin.toFixed(3), fmax: +snd.fmax.toFixed(3), level, art: nt.art, amp: +snd.A.toFixed(3),
      off: OFF_STRING.has(nt.art), stopped: STOPPED.has(nt.art),
      lift: OFF_STRING.has(nt.art) ? (nt.art === 'sautille' ? B.sautLift : lerp(B.spicLift[0], B.spicLift[1], dynX(nt.dyn))) : 0,
    };
    if (nt.dynEnd != null && allOn) {
      // a hairpin: the sound at the start and the end of the note (speed, sounding point and force move together). The
      // speeds are the segment's mean scaled by its gain at either end (not the stroke's reversal ramps)
      const g0 = s.gain, g1 = s.gain1 ?? s.gain, gm = 0.5 * (g0 + g1);
      const s0 = soundFor(inst, nt, f, (speed * g0) / gm, dynAt(nt, s.a)), s1 = soundFor(inst, nt, f, (speed * g1) / gm, dynAt(nt, s.b));
      Object.assign(nb, { sp0: +s0.sp.toFixed(4), sp1: +s1.sp.toFixed(4), force0: +s0.force.toFixed(3), force1: +s1.force.toFixed(3) });
    }
    st.noteBow[s.k] = nb;
    u += du;
  });
}

export function bowingStats(bow) {
  let down = 0, up = 0, retakes = 0, hooks = 0, hidden = 0;
  bow.strokes.forEach((st, j) => {
    if (st.dir > 0) down++; else up++;
    if (st.hidden) hidden++;
    const p = bow.strokes[j - 1];
    if (p && p.dir === st.dir) { if (st.conn) hooks++; else retakes++; }
  });
  const pizz = bow.notes.filter((b) => b && b.pizz).length;
  const split = bow.notes.filter((b) => b && b.split).length;
  return { strokes: bow.strokes.length, down, up, retakes, hooks, hiddenChanges: hidden, splitNotes: split, pizz };
}

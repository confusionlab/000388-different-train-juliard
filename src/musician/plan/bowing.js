// The bow's plan: strokes (which notes share a bow), bow direction, bow distribution (where in the bow each stroke starts
// and ends), and per note the sounding point, the force, the speed profile, contact / lift windows and the string level.
// Pure. The velocity shapes defined here are the single source: tracks.js integrates exactly these.
//
// Physics (why the numbers hang together):
//  * Helmholtz motion: the string's amplitude (and so the loudness) grows with bow speed v over the relative bow-bridge
//    distance beta (amplitude ~ v / beta; Cremer, The Physics of the Violin, 1984). So a dynamic is a target A = v / beta:
//    with a slow bow (a long note) the player moves closer to the bridge, with a fast bow (short notes, a fast up-bow)
//    further out - which is what string players are taught ("speed, weight and sounding point").
//  * Schelleng (1973, JASA 53:26): Helmholtz motion only exists for a bow force between
//      F_max = 2 Z0 v / (dmu beta)            (above: raucous, the string sticks too long)
//      F_min = Z0^2 v / (2 R dmu beta^2)      (below: "surface sound", double slipping)
//    Z0 = the string's wave impedance (instrument.js), dmu = static - dynamic rosin friction (0.4), R = the bridge's
//    resistance (here R = 47 Z0, calibrated so a violin A string at v = 0.2 m/s, beta = 0.1 has a window of 0.1 - 1.9 N,
//    the range Askenfelt measured in performance, 1986/1989). Schoonderwaldt, Guettler & Askenfelt (Acta Acustica 2008)
//    found the real F_min much less speed-dependent than Schelleng's formula; we keep the formula (it is conservative at
//    slow speeds) and stay well inside the window. The planner picks the force at a dynamic-dependent share of the window
//    in log space (louder: more weight, nearer F_max).
//  * beta here is relative to the STOPPED (vibrating) length. In high positions the string is shorter, so for the same beta
//    the bow moves towards the bridge: `sp` (MusicianState.bow.sound_point) is the distance from the bridge as a share of the
//    OPEN string length, which is where the motion layer must put the hair.
//
// Bowing practice (Galamian, Principles of Violin Playing and Teaching; Flesch, The Art of Violin Playing; Fischer, Basics):
//  * slurred notes share one bow; otherwise the bow changes on every note;
//  * down-bow on the downbeat / strong accents, up-bow for an upbeat (anacrusis); a retake (lift and circle back) or a
//    hooked bowing (two notes in one direction with a stop) restores the "right" bow when the alternation would put the
//    downbeat on an up-bow; crescendo on a long note sits naturally in an up-bow (the arm's weight grows towards the frog);
//  * bow distribution: each stroke gets bow in proportion to its duration and dynamic, and the bow is steered (with
//    longer / shorter strokes and retakes) so the next passage starts in the right part of the bow: spiccato around the
//    balance point, martele in the upper half, fast detache in the middle / upper half, loud accents and chords at the
//    frog, the long notes with as much bow as the dynamic allows.
// The direction and distribution are solved together by dynamic programming over strokes (state = direction and the bow
// position at the end of the stroke), so retakes, hooks and long-short compensations come out of one cost.

import { PP_MEASURED } from '../../train/procplay_rigs.js';

export const BOW = {
  violin: { vLeg: [0.07, 0.42], vDet: [0.12, 0.6], amp: [0.8, 12], beta: [0.025, 0.2], sp: [0.02, 0.165], fCap: 3.2,
    lift: 0.02, spicLift: [0.004, 0.012], sautLift: 0.0025, tilt: 0.21 },
  viola: { vLeg: [0.065, 0.4], vDet: [0.11, 0.56], amp: [0.75, 11], beta: [0.025, 0.2], sp: [0.02, 0.16], fCap: 4,
    lift: 0.022, spicLift: [0.004, 0.012], sautLift: 0.0025, tilt: 0.2 },
  cello: { vLeg: [0.06, 0.36], vDet: [0.1, 0.5], amp: [0.6, 9], beta: [0.025, 0.2], sp: [0.02, 0.155], fCap: 8,
    lift: 0.03, spicLift: [0.005, 0.015], sautLift: 0.003, tilt: 0.14 },
};
export const DMU = 0.4, RK = 47;
export const U_MIN = 0.02, U_MAX = 0.98;
const NBIN = 49;                                          // bow-position grid for the DP (2 % of the hair)
const binU = (b) => U_MIN + (U_MAX - U_MIN) * (b / (NBIN - 1));
const uBin = (u) => Math.max(0, Math.min(NBIN - 1, Math.round(((u - U_MIN) / (U_MAX - U_MIN)) * (NBIN - 1))));

const lerp = (a, b, x) => a + (b - a) * x;
const clamp = (x, a, b) => (x < a ? a : x > b ? b : x);
const sstep = (x) => { x = clamp(x, 0, 1); return x * x * (3 - 2 * x); };
const dynX = (d) => clamp((d - 0.15) / 0.75, 0, 1);       // pp -> 0, ff -> 1

export function schelleng(z0, v, beta) {
  const fmax = (2 * z0 * Math.abs(v)) / (DMU * beta);
  const fmin = (z0 * Math.abs(v)) / (2 * RK * DMU * beta * beta);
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

// One velocity-weight function per stroke: w(t) >= 0 on [stroke.ts, stroke.te]; the note segments' areas are their bow.
export function strokeWeight(kind, st, notes) {
  const segs = st.segs;                                   // per note: { k, a, b, shape, peak, gain }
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
        default: v = 1;
      }
      w += v * s.gain;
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

function noteArtic(nt, notes) {
  let a = nt.artic;
  // spiccato that is too fast for a controlled throw becomes sautille (the stick bounces by itself near the middle), about
  // 9 notes a second and faster; and sautille that is too slow can only be spiccato
  if (a === 'spiccato' && nt.ioi < 0.11) a = 'sautille';
  if (a === 'sautille' && nt.ioi > 0.16) a = 'spiccato';
  return a;
}

// Strokes: slur groups. A long note that needs more bow than there is gets a hidden bow change (split in two strokes).
function buildStrokes(inst, notes, fing) {
  const groups = [];
  for (const nt of notes) {
    if (!groups.length || groups[groups.length - 1].group !== nt.group) groups.push({ group: nt.group, ks: [] });
    groups[groups.length - 1].ks.push(nt.i);
  }
  const strokes = [];
  for (const g of groups) strokes.push({ ks: g.ks, sub: null });
  return strokes;
}

// How much bow (share of the hair) a stroke wants, and the limits (Schelleng-feasible speeds for its dynamic)
function strokeNeeds(inst, st, notes, fing) {
  const B = BOW[inst.kind], H = inst.hair;
  let Lmin = 0, Lmax = 0, Lpref = 0, D = 0;
  let regionT = null, regionW = 0;
  const arts = st.ks.map((k) => notes[k].art);
  const kind0 = arts[0];
  for (const k of st.ks) {
    const nt = notes[k], art = nt.art, d = dynX(nt.dyn), f = fing[k];
    const Lstop = inst.lengths[f.s] * Math.pow(2, -f.n / 12), Lopen = inst.lengths[f.s];
    const A = ampTarget(inst.kind, nt.dyn);
    // the note's sounding point may range between the bridge limit and the end of the fingerboard (both as beta of the
    // stopped length)
    const bLo = Math.max(B.beta[0], (B.sp[0] * Lopen) / Lstop), bHi = Math.min(B.beta[1], (B.sp[1] * Lopen) / Lstop);
    const dur = nt.dur;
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
      const vp = art === 'detache' || art === 'accent' ? lerp(B.vDet[0], B.vDet[1], d) : lerp(B.vLeg[0], B.vLeg[1], d);
      // Schelleng-feasible speed range for this dynamic: v = A beta, beta in [bLo, bHi]
      const vmin = A * bLo, vmax = A * bHi;
      let v = clamp(vp * (art === 'accent' ? 1.2 : 1), vmin, vmax);
      Lpref += (v * dur) / H; Lmin += (vmin * dur) / H; Lmax += (vmax * dur) / H;
      // short detache: soft in the upper half (the bow's own weight is less there), loud towards the lower half
      if (art === 'detache' && dur < 0.5 && regionT == null) { regionT = lerp(0.68, 0.38, d); regionW = 0.8; }
      if ((art === 'accent' || nt.double) && nt.dyn >= 0.75) { regionT = 0.28; regionW = 1.2; }
    }
  }
  // a long note in pp likes the upper half (light), a long ff the lower (weight) - weakly
  const usable = U_MAX - U_MIN;
  Lpref = clamp(Lpref, 0.01, usable * 0.92);
  Lmin = clamp(Math.min(Lmin, Lpref), 0.006, usable * 0.95);
  Lmax = clamp(Math.max(Lmax, Lpref), Lpref, usable);
  // a long sustained note should use most of the bow if the dynamic allows: pull the preference up towards the max
  if (!OFF_STRING.has(kind0) && !STOPPED.has(kind0) && D > 1.2) Lpref = clamp(Math.max(Lpref, Math.min(Lmax, 0.75 * usable)), Lmin, Lmax);
  return { D, Lmin, Lmax, Lpref, regionT, regionW };
}

// can stroke j follow stroke j-1 without leaving the string? (connected bow change)
function connected(notes, prev, st) {
  const a = notes[prev.ks[prev.ks.length - 1]], b = notes[st.ks[0]];
  const gap = b.t0 - a.t1;
  if (OFF_STRING.has(a.art) || OFF_STRING.has(b.art)) return gap < 0.03;   // off-string strokes connect through the air
  return gap < 0.1;
}

export function planBowing(inst, notes, fing, opts = {}) {
  const B = BOW[inst.kind], H = inst.hair;
  for (const nt of notes) nt.art = noteArtic(nt, notes);
  const strokes = buildStrokes(inst, notes, fing);
  for (const st of strokes) Object.assign(st, strokeNeeds(inst, st, notes, fing));
  // split strokes that cannot be played in one bow (a long ff note): hidden bow changes at equal shares
  for (let j = 0; j < strokes.length; j++) {
    const st = strokes[j];
    if (st.Lmin <= 0.9 * (U_MAX - U_MIN) || st.ks.length > 1) continue;
    const parts = Math.ceil(st.Lmin / (0.85 * (U_MAX - U_MIN)));
    st.split = parts;
  }
  const S = strokes.length;
  // ---- DP over strokes: state (dir, end bin)
  const INF = 1e18;
  const cost = [], back = [], choice = [];
  for (let j = 0; j < S; j++) {
    const st = strokes[j], first = notes[st.ks[0]];
    const Ls = [];
    for (let q = 0; q < 9; q++) Ls.push(lerp(st.Lmin, st.Lmax, q / 8));
    Ls.push(st.Lpref);
    const cj = new Float64Array(2 * NBIN).fill(INF), bj = new Int32Array(2 * NBIN).fill(-1), chj = new Array(2 * NBIN);
    const conn = j > 0 && connected(notes, strokes[j - 1], st);
    const gap = j > 0 ? first.t0 - notes[strokes[j - 1].ks.at(-1)].t1 : Infinity;
    const lastNote = notes[st.ks.at(-1)];
    for (let di = 0; di < 2; di++) {
      const dir = di === 0 ? 1 : -1;                     // +1 down-bow (frog -> tip, u grows), -1 up-bow
      // direction costs
      let cd = 0;
      if (first.bowHint && first.bowHint !== dir) cd += 60;
      const strong = first.strength * (first.phraseStart || !conn ? 1 : 0.35);
      if (dir < 0) cd += 0.9 * strong + 0.5 * strong * (first.art === 'accent' || first.art === 'martele' ? 1 : 0) * dynX(first.dyn);
      // an upbeat into a strong note likes an up-bow
      const nextFirst = strokes[j + 1] ? notes[strokes[j + 1].ks[0]] : null;
      // (a pickup: a phrase starting on a weaker beat than the note it leads to)
      if (dir > 0 && nextFirst && nextFirst.strength >= 0.6 && nextFirst.strength > first.strength + 0.3 && (first.phraseStart || !conn) && st.ks.length === 1) cd += 0.7;
      // crescendo into the next note over a long stroke: up-bow; diminuendo: down-bow
      if (nextFirst && st.D > 0.8) { const dd = nextFirst.dyn - lastNote.dyn; if (dd > 0.1 && dir > 0) cd += 0.2; if (dd < -0.1 && dir < 0) cd += 0.15; }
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
                    // stopped or dotted note, otherwise unidiomatic
                    const pa = notes[strokes[j - 1].ks.at(-1)];
                    c += STOPPED.has(pa.art) || gap > 0.03 ? 0.7 : 1.6;
                  }
                } else {
                  // lifted: the bow may travel through the air (a retake / circle) if there is time
                  const du = Math.abs(u0 - pu);
                  const tAir = Math.max(0, gap);
                  if (du * H > 1.4 * tAir + 0.01) continue;                     // ~1.4 m/s through the air at most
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
  const perNote = notes.map(() => null);
  for (const st of strokes) for (const k of st.ks) perNote[k] = st.noteBow[k];
  // string levels (with crossing timing) are made in tracks from the per-note `level`
  return { strokes: strokes.map(stripStroke), notes: perNote };
}

function stripStroke(st) {
  return { ks: st.ks, dir: st.dir, u0: st.u0, u1: st.u1, ts: st.ts, te: st.te, conn: st.conn,
    legato: !!st.legatoProfile, segs: st.segs, Lpref: +st.Lpref.toFixed(4), Lmin: +st.Lmin.toFixed(4), Lmax: +st.Lmax.toFixed(4),
    profileDur: st.profileDur };
}

// timing windows and per-note values of one stroke
function shapeStroke(inst, strokes, j, notes, fing) {
  const st = strokes[j], B = BOW[inst.kind], H = inst.hair;
  const prev = strokes[j - 1], next = strokes[j + 1];
  st.conn = j > 0 ? connected(notes, prev, st) : false;
  const first = notes[st.ks[0]], last = notes[st.ks.at(-1)];
  st.segs = [];
  const art0 = first.art;
  const allOn = st.ks.every((k) => !OFF_STRING.has(notes[k].art) && !STOPPED.has(notes[k].art));
  st.ts = first.t0; st.te = last.t1;
  if (allOn) {
    // a connected stroke (detache, legato slur, accent, tenuto): one measured profile over the whole stroke; within it each
    // note's share follows its duration and dynamic (louder: faster)
    st.legatoProfile = measuredProfile(inst.kind, st.te - st.ts);
    st.profileDur = st.te - st.ts;
    for (const k of st.ks) {
      const nt = notes[k];
      const a = k === st.ks[0] ? st.ts : nt.t0, b = k === st.ks.at(-1) ? st.te : notes[k + 1].t0;
      st.segs.push({ k, a, b, shape: 'flat', gain: lerp(0.75, 1.25, dynX(nt.dyn)) * (nt.art === 'accent' ? 1.1 : 1) });
    }
  } else {
    for (const k of st.ks) {
      const nt = notes[k], art = nt.art;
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
  // planned distribution: the spiccato / staccato notes each get their own small share, legato by the shape
  st.noteBow = {};
  let u = st.u0;
  st.segs.forEach((s, q) => {
    const nt = notes[s.k], f = fing[s.k];
    const du = (st.u1 - st.u0) * (areas[q] / tot);
    const actDur = s.b - s.a;
    const speed = Math.abs(du) * H / Math.max(actDur, 1e-3);                 // mean speed over the active window (m/s)
    const Lopen = inst.lengths[f.s], Lstop = Lopen * Math.pow(2, -f.n / 12);
    const A = ampTarget(inst.kind, nt.dyn);
    const bLo = Math.max(B.beta[0], (B.sp[0] * Lopen) / Lstop), bHi = Math.min(B.beta[1], (B.sp[1] * Lopen) / Lstop);
    let beta = clamp(speed / A, bLo, bHi);
    // off-string and stopped strokes: the speed at the contact is the bell's peak, the sounding point is set for it but
    // these strokes are played a little further from the bridge (lighter, more ring)
    if (OFF_STRING.has(nt.art) || STOPPED.has(nt.art)) beta = clamp(beta * 1.1, bLo, bHi);
    const z0 = inst.z0[f.s];
    const vRef = Math.max(speed, 0.02);
    const { fmin, fmax } = schelleng(z0, vRef, beta);
    let phi = clamp(0.3 + 0.38 * dynX(nt.dyn), 0.2, 0.75);
    if (nt.art === 'accent' || nt.art === 'martele') phi = Math.min(0.85, phi + 0.12);
    if (OFF_STRING.has(nt.art)) phi = Math.max(0.2, phi - 0.1);
    let force = Math.exp(lerp(Math.log(fmin), Math.log(fmax), phi));
    force = Math.min(force, B.fCap, 0.92 * fmax);
    force = Math.max(force, 1.15 * fmin);
    const chord = f.chord.map((c) => c.s);
    const level = chord.length > 1 ? (Math.min(...chord) + Math.max(...chord)) / 2 : f.s;
    st.noteBow[s.k] = {
      stroke: j, dir: st.dir, u0: +u.toFixed(4), u1: +(u + du).toFixed(4), active: [s.a, s.b], speed: +speed.toFixed(4),
      beta: +beta.toFixed(4), sp: +((beta * Lstop) / Lopen).toFixed(4), force: +force.toFixed(3),
      fmin: +fmin.toFixed(3), fmax: +fmax.toFixed(3), level, art: nt.art, amp: +A.toFixed(3),
      off: OFF_STRING.has(nt.art), stopped: STOPPED.has(nt.art),
      lift: OFF_STRING.has(nt.art) ? (nt.art === 'sautille' ? B.sautLift : lerp(B.spicLift[0], B.spicLift[1], dynX(nt.dyn))) : 0,
    };
    u += du;
  });
}

export function bowingStats(bow) {
  let down = 0, up = 0, retakes = 0, hooks = 0;
  bow.strokes.forEach((st, j) => {
    if (st.dir > 0) down++; else up++;
    const p = bow.strokes[j - 1];
    if (p && p.dir === st.dir) { if (st.conn) hooks++; else retakes++; }
  });
  return { strokes: bow.strokes.length, down, up, retakes, hooks };
}

// plan -> MusicianState(t): a pure, continuous function of time (docs/MUSICIAN.md, "MusicianState(t)"). Every musical
// decision was made in plan/*.js; this file only times and shapes it, with the anticipation a player has:
//  * the stopping finger is down `prePlace` (35 ms) before its note sounds, after dropping for `fingerDrop` (45 ms); it
//    lifts over `fingerLift` (60 ms) (procplay.js defaults; the 20-50 ms lead is from the mocap reference);
//  * fingers stay down while idiomatic (Galamian's "keep fingers down": lower fingers under higher ones on the same string,
//    across strings in quick figures when the finger is needed again) and lift exactly at the onset of a lower note on their
//    string (descending: the lower finger is placed first, the upper lifts on the beat);
//  * lifted fingers prepare over their next stop (role "prep") or hover over their natural place in the position ("free");
//  * shifts follow plan.left.shiftIn (start, arrival, kind, guide finger): the hand position moves with a minimum-jerk
//    profile, the guide finger slides lightly on its string, the other fingers lift for the shift and the new finger
//    drops as the hand arrives;
//  * vibrato with the measured rate / width / onset / envelope (PP_MEASURED from the mocap reference);
//  * the bow follows plan.strokes: the bow position integrates the strokes' velocity shapes (bowing.js), the level crosses
//    strings with the measured timing (10-90 % 204 / 233 / 271 ms violin / viola / cello, midpoint 21 / 22 / 46 ms before
//    the bow change), lifts and lands, spiccato arcs, force with attack / release shapes, sounding point and its skew.
// Internally everything is sampled at 120 Hz and state(t) interpolates (cubic Hermite: C1); discrete fields (roles,
// modes, phase) take the nearest sample.
//
// Sign conventions: bow.u 0 at the frog .. 1 at the tip; bow.vel = d(u)/dt x hair length (m/s): + = down-bow (towards the
// tip), - = up-bow. bow.skew + = tip towards the fingerboard. Finger `string` / `semis` are fractional only while the finger
// is lifted and travelling (or sliding as a guide); `semis` of a pressed finger is exact (equal temperament).

import { PP_MEASURED } from '../train/procplay_rigs.js';
import { BOW, strokeWeight, schelleng, measuredProfile } from './plan/bowing.js';
import { planPlayer } from './plan/index.js';
import { CONTACT, neutralContact, approachOf } from './plan/contact.js';

export const RATE = 120;
export const TIMING = {
  prePlace: 0.035, fingerDrop: 0.045, fingerLift: 0.06, travelMin: 0.03,
  // round 5 (user feedback with photos of a real left hand): a free finger 1.5-3 cm above the strings at the tip, a prepared one
  // lower over its next note (was 0.9-1.2 cm free / ~0.5 cm prepared: it was not obvious which finger pressed)
  hover: { violin: 0.022, viola: 0.024, cello: 0.025 }, hoverPrep: 0.45, hoverFast: 0.75, hoverRest: 1.2,
  guideDown: 0.35, keepAcrossIoi: 0.4, keepLookahead: 4, keepMax: 2.0,
  vibMin: 0.3, vibGate: 0.06,
  land: 0.13, liftRise: 0.12, bowAway: 0.07, changeWin: 0.04,
  // pizzicato (right hand): the hand changes from the bow hold to the pizz hold (bow held by the other fingers against the
  // palm, index free: Adler, The Study of Orchestration) over pizzIn before the first pluck and back over pizzOut after
  // the last; when there is no time it is quicker (minimum pizzMin: "keep the bow in hand, extend the index and pluck").
  // No measured switching times exist (Adler only says time must be allowed); these are parameters.
  pizzIn: 0.4, pizzOut: 0.45, pizzMin: 0.12, pluckApproach: 0.12, pluckTouch: 0.03, pluckFollow: 0.09, pluckRelease: 0.03,
  pluckDepth: { violin: [0.0015, 0.0045], viola: [0.0018, 0.005], cello: [0.0025, 0.007] },
  // trills: cycles per second of the trilling finger (one cycle = two notes). No measured string-player trill rate was
  // found (round-2 search); 6-7 cycles (12-14 notes) a second is the rate players aim for in a fast trill, a little slower
  // on the cello where the finger travels further. The trill starts on the main note (modern practice) after trillStart.
  trillRate: { violin: 6.8, viola: 6.5, cello: 6.2 }, trillStart: 0.07, trillEnd: 0.06,
  // a guide / substitution shift while the old note sounds: the bow is lightened a little (common teaching to keep the
  // slide discreet; no measured study found)
  shiftLighten: 0.85,
};
const ROLES = ['free', 'stop', 'keep', 'prep', 'guide', 'trill'];
const PHASES = ['stroke', 'change', 'lift', 'retake', 'rest', 'pizz'];
const clamp = (x, a, b) => (x < a ? a : x > b ? b : x);
const lerp = (a, b, x) => a + (b - a) * x;
const mj = (x) => { x = clamp(x, 0, 1); return x * x * x * (10 + x * (-15 + 6 * x)); };
const mjd = (x) => (x <= 0 || x >= 1 ? 0 : 30 * x * x * (1 - x) * (1 - x));
const sstep = (x) => { x = clamp(x, 0, 1); return x * x * (3 - 2 * x); };
const mjInv = (p) => { let lo = 0, hi = 1; for (let i = 0; i < 40; i++) { const m = 0.5 * (lo + hi); if (mj(m) < p) lo = m; else hi = m; } return 0.5 * (lo + hi); };

// ----------------------------------------------------------------------------------------------------- channel helpers
function mkSteps(L, v0) { return { L, v0, list: [] }; }
// superposition of minimum-jerk steps: C2 whatever the overlaps
function renderSteps(st) {
  const a = new Float64Array(st.L).fill(st.v0);
  for (const s of st.list) {
    if (!s.dv) continue;
    const t0 = s.t0, t1 = Math.max(s.t1, s.t0 + 1e-3);
    const i0 = Math.max(0, Math.floor(t0 * RATE)), i1 = Math.min(st.L - 1, Math.ceil(t1 * RATE));
    for (let i = i0; i <= i1; i++) a[i] += s.dv * mj((i / RATE - t0) / (t1 - t0));
    for (let i = i1 + 1; i < st.L; i++) a[i] += s.dv;
  }
  return a;
}
// piecewise minimum-jerk between keys [t, v] (zero slope at every key): C2 holds / moves
function renderKeys(L, keys, v0) {
  const a = new Float64Array(L);
  const ks = keys.filter((k) => Number.isFinite(k[0])).sort((x, y) => x[0] - y[0]);
  // merge keys closer than 1 ms (keep the later)
  const K = [];
  for (const k of ks) { if (K.length && k[0] - K[K.length - 1][0] < 1e-3) K[K.length - 1] = k; else K.push(k); }
  if (!K.length) return a.fill(v0);
  let j = 0;
  for (let i = 0; i < L; i++) {
    const t = i / RATE;
    while (j < K.length && K[j][0] <= t) j++;
    if (j === 0) a[i] = K[0][1];
    else if (j >= K.length) a[i] = K[K.length - 1][1];
    else { const p = K[j - 1], q = K[j]; a[i] = p[1] + (q[1] - p[1]) * mj((t - p[0]) / (q[0] - p[0])); }
  }
  return a;
}
function gauss(a, sigmaS) {
  const s = sigmaS * RATE; if (s < 0.3) return a;
  const r = Math.ceil(3 * s), w = [];
  for (let k = -r; k <= r; k++) w.push(Math.exp(-0.5 * (k / s) ** 2));
  const out = new Float64Array(a.length);
  for (let i = 0; i < a.length; i++) {
    let acc = 0, ws = 0;
    for (let k = -r; k <= r; k++) { const j = i + k; if (j < 0 || j >= a.length) continue; acc += a[j] * w[k + r]; ws += w[k + r]; }
    out[i] = acc / ws;
  }
  return out;
}
function sample(arr, t, tang = null, tangScale = 1) {
  const L = arr.length, f = clamp(t * RATE, 0, L - 1), i = Math.min(L - 2, Math.floor(f)), x = f - i;
  const p0 = arr[i], p1 = arr[i + 1];
  let m0, m1;
  if (tang) { m0 = (tang[i] * tangScale) / RATE; m1 = (tang[i + 1] * tangScale) / RATE; }
  else { m0 = 0.5 * (p1 - arr[Math.max(0, i - 1)]); m1 = 0.5 * (arr[Math.min(L - 1, i + 2)] - p0); }
  const x2 = x * x, x3 = x2 * x;
  return (2 * x3 - 3 * x2 + 1) * p0 + (x3 - 2 * x2 + x) * m0 + (-2 * x3 + 3 * x2) * p1 + (x3 - x2) * m1;
}

// ------------------------------------------------------------------------------------------------------------ the build
export function createTracks(plan, opts = {}) {
  const T = { ...TIMING, ...(opts.timing || {}) };
  const kind = plan.kind, inst = plan.instrument, notes = plan.notes, N = notes.length;
  const meas = PP_MEASURED[kind];
  const B = BOW[kind];
  const end = plan.end;
  const L = Math.ceil(end * RATE) + 2;
  const ch = {};

  // per-note timing of the left hand (fast notes: everything a little quicker)
  const pre = notes.map((n) => Math.min(T.prePlace, 0.3 * n.ioi, n.restBefore < Infinity ? Math.max(0.012, n.restBefore + T.prePlace) : T.prePlace));
  const drop = notes.map((n) => clamp(Math.min(T.fingerDrop, 0.35 * Math.max(n.ioi, n.restBefore < 1 ? n.restBefore + n.ioi : n.ioi)), 0.022, T.fingerDrop));

  // ---- posture
  const pm = plan.posture;
  const startBlend = pm.moves.length && pm.moves[0].from === 0 ? 0 : 1;
  const pst = mkSteps(L, startBlend);
  for (const m of pm.moves) pst.list.push({ t0: m.t0, t1: m.t1, dv: m.to - m.from });
  ch.blend = renderSteps(pst).map((v) => clamp(v, 0, 1));

  // ---- hand position, thumb position, hand string, extension
  {
    const firstPos = notes[0]?.left.pos ?? 2;
    const ps = mkSteps(L, firstPos), th = mkSteps(L, notes[0]?.left.thumb ? 1 : 0);
    for (const n of notes) {
      const s = n.left.shiftIn; if (!s) continue;
      ps.list.push({ t0: s.t0, t1: s.t1, dv: s.to - s.from });
      // the thumb comes out onto the string a little before the hand arrives / goes back under the neck as it leaves
      if (s.toThumb !== s.fromThumb) th.list.push({ t0: s.t0 - 0.04, t1: s.t1 - 0.01, dv: s.toThumb ? 1 : -1 });
    }
    ch.pos = renderSteps(ps);
    ch.thumbSlide = renderSteps(th).map((v) => clamp(v, 0, 1));
    // the hand is set over the strings it is using: stopped notes only (an open string leaves the hand where it is, or
    // already moving to the next stopped note)
    const handS = (n) => { const ss = n.left.chord.filter((c) => c.f > 0).map((c) => c.s); return ss.length ? (Math.min(...ss) + Math.max(...ss)) / 2 : null; };
    const stopped = notes.filter((n) => handS(n) != null);
    const hs = mkSteps(L, stopped.length ? handS(stopped[0]) : 1.5);
    const ex = mkSteps(L, 0);
    for (let q = 1; q < stopped.length; q++) {
      const a = stopped[q - 1], b = stopped[q];
      const t1 = b.t0 - pre[b.i] - 0.5 * drop[b.i];
      // the hand moves over to the new string at the end of the old note (as the fingers prepare there)
      const t0 = t1 - clamp(0.6 * (b.t0 - a.t0), 0.09, 0.16 + 0.06 * Math.abs(handS(b) - handS(a)));
      hs.list.push({ t0, t1, dv: handS(b) - handS(a) });
    }
    const extOf = (n) => {
      const l = n.left;
      if (kind === 'cello') return l.ext === 'fwd' ? 1 : l.ext === 'back' ? -1 : 0;
      if (l.f === 1 && l.off === -1) return -1;
      if (l.f === 4 && l.off === 6) return 1;
      return 0;
    };
    let pe = stopped.length ? extOf(stopped[0]) : 0; ex.v0 = pe;
    for (let q = 1; q < stopped.length; q++) {
      const b = stopped[q], e = extOf(b);
      if (e !== pe) { const t1 = b.t0 - pre[b.i]; ex.list.push({ t0: t1 - drop[b.i] - 0.05, t1, dv: e - pe }); pe = e; }
    }
    ch.handString = renderSteps(hs);
    ch.ext = renderSteps(ex);
  }

  // ---- fingers: engagements (a finger down on a stop over a time span) per finger 1..4 and the thumb (5, cello)
  const eng = [[], [], [], [], [], []];
  const shiftAt = notes.map((n) => n.left.shiftIn);
  const lifts = [];
  {
    // which finger plays what in each note
    const uses = notes.map((n) => n.left.chord.filter((c) => c.f >= 1));
    for (let k = 0; k < N; k++) {
      const n = notes[k];
      for (const c of uses[k]) {
        const f = c.f;
        const tDown = n.t0 - pre[k], tDrop = tDown - drop[k];
        const list = eng[f];
        const E = list[list.length - 1];
        if (E && !E.closed && covers(E, c.s) && Math.abs(E.n - c.n) < 1e-6 && !!E.touch === !!c.touch && !(shiftAt[k] && shiftAt[k].guide !== f)) {
          E.sounds.push(k); E.last = k; continue;                    // the same stop again (repeated note / kept finger)
        }
        // a fifth with one finger (the same stop on the neighbouring string, no shift): the finger lies flat across both
        // strings for the figure instead of hopping (the usual way to play an alternating fifth); fingers[].string is then
        // the half-way value between the two strings while it is pressed
        if (E && !E.closed && !E.barre && !c.touch && !E.touch && f <= 4 && Math.abs(E.s - c.s) === 1 && Math.abs(E.n - c.n) < 1e-6 && !shiftAt[k] && n.t0 - notes[E.last].t0 <= 0.8
          && !notes.slice(E.first, k).some((m) => m.left.chord.some((x) => x.s === c.s && x.n < c.n))) {   // nothing lower on the new string meanwhile
          E.barre = true; E.sA = Math.min(E.s, c.s); E.sB = Math.max(E.s, c.s); E.s = 0.5 * (E.sA + E.sB);
          E.sounds.push(k); E.last = k; continue;
        }
        if (E && !E.closed) closeEng(E, k, tDrop);
        list.push({ f, s: c.s, n: c.n, tDrop, tDown, first: k, last: k, sounds: [k], closed: false, guideIn: null, touch: !!c.touch });
      }
      // after this note: close engagements that cannot be kept into the next note
      for (let f = 1; f <= 5; f++) {
        const E = eng[f][eng[f].length - 1];
        if (!E || E.closed || E.last !== k && !E.keepOpen) continue;
        decideKeep(E, k);
      }
    }
    for (let f = 1; f <= 5; f++) for (const E of eng[f]) if (!E.closed) { E.tUp = notes[E.last].t1 + 0.08; E.closed = true; }

    function covers(E, s) { return E.barre ? s === E.sA || s === E.sB : s === E.s; }
    // keep or release after note k (E last sounded at or before k)
    function decideKeep(E, k) {
      const n = notes[k], nxt = notes[k + 1];
      if (!nxt) return;
      // a shift into the next note: lift at its start, unless this finger is the guide
      const sh = shiftAt[k + 1];
      if (sh && sh.kind === 'subst' && notes[k].left.f === E.f && covers(E, nxt.left.s) && Math.abs(nxt.left.n - E.n) < 1e-6) {
        // substitution: the old finger holds the note while the hand moves and leaves when the new finger is down on it
        E.tUp = nxt.t0 - pre[k + 1]; E.closed = true; return;
      }
      if (sh) {
        if (sh.guide === E.f && E.s === sh.guideString && sh.kind !== 'silent' && sh.kind !== 'open') {
          E.guideOut = sh; E.tUp = sh.t1; E.closed = true; return;
        }
        E.tUp = Math.max(notes[E.last].t0 + 0.03, sh.t0 - 0.015); E.closed = true; return;
      }
      if (nxt.restBefore >= 0.25) { E.tUp = Math.min(n.t1 + 0.05, nxt.t0 - 0.1); E.closed = true; return; }
      // the next note decides: lower note on this string (or its open string) -> lift on its onset
      // (a natural harmonic on this string needs it free under the touching finger: like a lower note)
      const lowerHere = nxt.left.chord.some((c) => covers(E, c.s) && c.f !== E.f && (c.n < E.n - 1e-6 || (c.touch && nxt.left.harm?.kind === 'natural')));
      const usesMe = nxt.left.chord.find((c) => c.f === E.f);
      // the lift is the articulation of the lower note: the finger leaves the string (down passes 0.5) on its onset
      if (lowerHere) { E.tUp = nxt.t0 - 0.5 * Math.min(T.fingerLift, Math.max(0.025, 0.5 * nxt.ioi)) - 0.004; E.closed = true; return; }
      if (usesMe && (!covers(E, usesMe.s) || Math.abs(usesMe.n - E.n) > 1e-6) && !(Math.abs(usesMe.s - E.s) === 1 && Math.abs(usesMe.n - E.n) < 1e-6 && !E.barre && !shiftAt[k + 1])) { closeEng(E, k + 1, nxt.t0 - pre[k + 1] - drop[k + 1]); return; }
      const sameString = nxt.left.chord.some((c) => covers(E, c.s) || (c.f === E.f && Math.abs(c.s - E.s) === 1 && Math.abs(c.n - E.n) < 1e-6));
      if (sameString) { E.keepOpen = true; return keepThrough(E, k + 1); }
      // another string: keep across strings in a quick figure when this stop is needed again soon; otherwise lift as
      // the bow leaves the string
      if (nxt.ioi <= T.keepAcrossIoi || n.ioi <= T.keepAcrossIoi) {
        for (let m = k + 2; m < Math.min(N, k + 2 + T.keepLookahead); m++) {
          if (shiftAt[m] || notes[m].restBefore >= 0.25) break;
          const c = notes[m].left.chord.find((x) => covers(E, x.s));
          if (c) { if (c.f === E.f && Math.abs(c.n - E.n) < 1e-6) { E.keepOpen = true; return keepThrough(E, k + 1); } if (c.n < E.n) break; }
        }
      }
      E.tUp = nxt.t0 - 0.01; E.closed = true;
    }
    // E stays down (not sounding) through note m; look at the note after
    function keepThrough(E, m) {
      if (notes[m].t0 - notes[E.last].t1 > T.keepMax) { E.tUp = notes[m].t0 - 0.01; E.closed = true; return; }
      // nothing else to do now: the loop calls decideKeep for E at note m again (keepOpen)
      E.keptTo = m;
    }
    function closeEng(E, k, tNeed) {
      // the finger is needed elsewhere at note k: lift early enough to travel (at least travelMin)
      const travel = clamp(0.3 * (notes[k].t0 - notes[E.last].t0), T.travelMin, 0.08);
      E.tUp = Math.max(notes[E.last].t0 + 0.02, Math.min(notes[k].t0 - 0.012, tNeed - travel));
      E.closed = true;
    }
  }
  // decideKeep for kept-open engagements must also run when a later note does not use the finger: redo cleanly in order
  // (the loop above only closes engagements whose last note is k; kept ones carry keepOpen and are revisited here)
  for (let f = 1; f <= 5; f++) for (const E of eng[f]) if (!E.closed) E.closed = true;

  const fingerCh = [];
  const hov = T.hover[kind];
  for (let f = 1; f <= 4; f++) {
    const list = eng[f];
    const down = mkSteps(L, 0), tch = mkSteps(L, 0);
    const sKeys = [], nKeys = [], hKeys = [];
    const role = new Int8Array(L);
    let prevEnd = -Infinity, prev = null;
    for (const E of list) {
      const tUp = Math.max(E.tUp, E.tDown + 0.01);
      const liftD = Math.min(T.fingerLift, Math.max(0.025, 0.5 * (notes[Math.min(N - 1, E.last + 1)].ioi || T.fingerLift)));
      E.tUp = tUp; E.liftD = liftD;
      // travel while lifted: from the previous stop to this one, between the previous lift and this drop
      if (prev) {
        const a = prev.tUp + 0.4 * prev.liftD, b = Math.max(a + 0.01, E.tDrop + 0.3 * (E.tDown - E.tDrop));
        // long gap: first back to the natural place over the hand's string (free), then prepare 0.3 s before
        sKeys.push([a, prev.s], [b, E.s]); nKeys.push([a, prev.guideOut ? (prev.guideOut.guideTo ?? prev.n) : prev.n], [b, E.n]);
      } else { sKeys.push([E.tDrop, E.s]); nKeys.push([E.tDrop, E.n]); }
      down.list.push({ t0: E.tDrop, t1: E.tDown, dv: 1 });
      if (E.touch) tch.list.push({ t0: E.tDrop - 0.01, t1: E.tDown, dv: 1 });
      if (E.guideOut) {
        // the guide: pressure eases off as the hand starts the shift, the finger slides to its place in the new position,
        // then lifts as the new finger lands (or presses again if it plays the next note: then the next engagement drops it)
        const g = E.guideOut;
        down.list.push({ t0: g.t0 - 0.01, t1: g.t0 + 0.04, dv: T.guideDown - 1 });
        const gTo = g.guideTo ?? E.n;
        nKeys.push([g.t0, E.n], [g.t1, gTo]); sKeys.push([g.t0, E.s], [g.t1, E.s]);
        down.list.push({ t0: g.t1 - 0.005, t1: g.t1 + liftD, dv: -T.guideDown });
        E.tUp = g.t1;
        for (let i = Math.floor(g.t0 * RATE); i <= Math.min(L - 1, Math.ceil(g.t1 * RATE)); i++) if (i >= 0) role[i] = 4;
        E.nEnd = gTo;
      } else {
        down.list.push({ t0: tUp, t1: tUp + liftD, dv: -1 });
        nKeys.push([tUp, E.n]); sKeys.push([tUp, E.s]);
        E.nEnd = E.n;
      }
      if (E.touch) tch.list.push({ t0: E.tUp, t1: E.tUp + liftD, dv: -1 });
      // roles: prep during the drop, stop while one of its notes sounds, keep otherwise while down
      const i0 = Math.max(0, Math.floor(E.tDrop * RATE)), i1 = Math.min(L - 1, Math.ceil((E.guideOut ? E.guideOut.t0 : tUp + liftD) * RATE));
      for (let i = i0; i <= i1; i++) {
        const t = i / RATE;
        if (role[i] === 4) continue;
        const sounding = E.sounds.some((k) => t >= notes[k].t0 - pre[k] && t < (notes[k + 1] ? Math.min(notes[k].t1, notes[k + 1].t0) : notes[k].t1));
        role[i] = sounding ? 1 : t < E.tDown ? 3 : 2;
      }
      prev = E;
    }
    // prep roles while lifted and already over the next stop
    const dn = renderSteps(down).map((v) => clamp(v, 0, 1));
    const sa = renderKeys(L, sKeys, 0), na = renderKeys(L, nKeys, 0);
    // fingers with no engagements at all: natural place in the position over the hand's string
    for (let i = 0; i < L; i++) {
      if (!list.length || role[i] === 0) {
        // free or prepping: if the next engagement's drop is within 0.35 s, it is preparing (over its stop, low hover)
        const t = i / RATE;
        const nx = list.find((E) => E.tDrop >= t);
        const pv = [...list].reverse().find((E) => E.tUp + E.liftD <= t);
        if (nx && nx.tDrop - t < 0.35 && (!pv || t - (pv.tUp + pv.liftD) >= 0 )) role[i] = 3;
        else role[i] = 0;
      }
    }
    // free fingers: over the natural place of the finger in the current position and the hand's string, blended in when
    // the finger has been free for a while (> 0.4 s each side)
    const natOff = (t) => naturalOffset(kind, f, ch, t);
    const freeW = new Float64Array(L);
    for (let i = 0; i < L; i++) {
      const t = i / RATE;
      const nx = list.find((E) => E.tDrop >= t), pv = [...list].reverse().find((E) => E.tUp + E.liftD <= t);
      const dPrev = pv ? t - (pv.tUp + pv.liftD) : Infinity, dNext = nx ? nx.tDrop - t : Infinity;
      const inside = list.some((E) => t > E.tDrop && t < E.tUp + E.liftD);
      freeW[i] = inside ? 0 : sstep(Math.min(dPrev, dNext) / 0.4 - 0.25);
    }
    const fw = gauss(freeW, 0.05);
    const S = new Float64Array(L), Nn = new Float64Array(L), Hh = new Float64Array(L);
    for (let i = 0; i < L; i++) {
      const t = i / RATE, w = list.length ? fw[i] : 1;
      const natS = ch.handString[i], natN = ch.pos[i] + natOff(t);
      S[i] = lerp(list.length ? sa[i] : natS, natS, w);
      Nn[i] = lerp(list.length ? na[i] : natN, natN, w);
      const fast = 1;
      Hh[i] = hov * lerp(role[i] === 3 ? T.hoverPrep : 1, T.hoverRest, 1 - ch.blend[i]) * fast;
    }
    fingerCh.push({ down: dn, string: gauss(S, 0.012), semis: gauss(Nn, 0.012), hover: gauss(Hh, 0.06), role,
      touch: renderSteps(tch).map((v) => clamp(v, 0, 1)) });
  }
  // the hover while down is irrelevant; while lifted in fast passages lower (economy of motion)
  {
    const fastness = new Float64Array(L);
    for (const n of notes) { const v = sstep((0.25 - n.ioi) / 0.15); for (let i = Math.floor(n.t0 * RATE); i < Math.min(L, Math.ceil(n.t1 * RATE)); i++) if (i >= 0) fastness[i] = v; }
    const fs = gauss(fastness, 0.15);
    for (const F of fingerCh) for (let i = 0; i < L; i++) F.hover[i] *= lerp(1, T.hoverFast, fs[i]);
  }
  // ---- trills: the trilling finger (plan left.trill: finger, string, stop) comes over its stop as the main note starts
  // and oscillates on and off the string at the trill rate, starting and ending lifted (a whole number of cycles, so the
  // trill ends on the main note); the rate eases in over the first 150 ms
  ch.trill = new Int32Array(L).fill(-1);
  for (const n of notes) {
    const tr = n.left.trill; if (!tr) continue;
    const F = fingerCh[tr.f - 1]; if (!F) continue;
    const tA = n.t0 + Math.min(T.trillStart, 0.25 * n.dur);
    // the trilling finger's own engagements before / after: it must have left the last and must reach the next in time
    const nextE = eng[tr.f].find((E) => E.tDrop >= n.t0), prevE = [...eng[tr.f]].reverse().find((E) => E.tDrop < n.t0);
    const outEnd = nextE ? Math.min(n.t1 - Math.min(T.trillEnd, 0.15 * n.dur) + 0.13, nextE.tDrop - 0.005) : n.t1 + 0.07;
    const tB = Math.min(n.t1 - Math.min(T.trillEnd, 0.15 * n.dur), outEnd - 0.06);
    const inStart = prevE ? Math.max(tA - 0.15, prevE.tUp + (prevE.liftD || 0.05)) : tA - 0.15;
    if (tB - tA < 0.12 || tA - 0.03 - inStart < 0.02) continue;
    const rate = T.trillRate[kind];
    // phase(t) = 2 pi * c * integral of the eased rate; c scales it to a whole number of cycles
    const eased = (t) => 0.65 + 0.35 * sstep((t - tA) / 0.15);
    const iA = Math.max(0, Math.floor(inStart * RATE)), iB = Math.min(L - 1, Math.ceil(outEnd * RATE));
    let tot = 0; const cum = new Float64Array(iB - iA + 1);
    for (let i = iA; i <= iB; i++) { const t = i / RATE; if (t > tA && t <= tB) tot += eased(t) / RATE; cum[i - iA] = tot; }
    const cycles = Math.max(1, Math.round(tot * rate)), c = cycles / tot;
    for (let i = iA; i <= iB; i++) {
      const t = i / RATE;
      const w = sstep((t - inStart) / (tA - 0.03 - inStart)) * sstep((outEnd - t) / (outEnd - tB));
      F.string[i] = lerp(F.string[i], tr.s, w); F.semis[i] = lerp(F.semis[i], tr.n, w);
      if (t >= tA && t <= tB) {
        F.down[i] = Math.max(F.down[i], 0.5 - 0.5 * Math.cos(2 * Math.PI * c * cum[i - iA]));
        F.role[i] = 5; ch.trill[i] = n.i;
      }
      F.hover[i] = lerp(F.hover[i], hov * 0.45, w);
    }
  }

  // in rest position (violin / viola) the fingers come off the strings: a relaxed hover, nothing pressed
  for (const F of fingerCh) for (let i = 0; i < L; i++) F.down[i] *= sstep((ch.blend[i] - 0.5) / 0.5);

  // ---- thumb stop (cello thumb position): across the hand's string pair, a whole tone (offset -2) below finger 1 unless
  // the thumb itself stops a note (then its own semitone)
  // In thumb position the thumb always lies on its two strings (lightly, thumb.down 0.5) and presses (1) while it stops a
  // note; between its own notes it rides with the hand at a whole tone below finger 1; it moves exactly like a finger
  // (prepared before, pressed prePlace before the onset, lifted to light contact after).
  {
    const tStops = eng[5];
    const semK = [], strK = [], dn = mkSteps(L, 0);
    const restS = (i) => clamp(Math.floor(ch.handString[i] - 0.5), 0, 2);
    for (const E of tStops) {
      const s2 = Math.min(2, E.s);
      semK.push([E.tDrop - 0.06, E.n], [E.tUp, E.n]); strK.push([E.tDrop - 0.06, s2], [E.tUp, s2]);
      dn.list.push({ t0: E.tDrop, t1: E.tDown, dv: 0.5 }, { t0: E.tUp, t1: E.tUp + 0.05, dv: -0.5 });
    }
    // between thumb notes: follow the hand (keys every 50 ms where no engagement is near)
    for (let i = 0; i < L; i += 6) {
      const t = i / RATE;
      if (tStops.some((E) => t > E.tDrop - 0.15 && t < E.tUp + 0.12)) continue;
      semK.push([t, ch.pos[i] - 2]); strK.push([t, restS(i)]);
    }
    ch.thumbSemis = renderKeys(L, semK, notes[0] ? notes[0].left.pos - 2 : 0);
    ch.thumbString = renderKeys(L, strK, 2);
    const press = renderSteps(dn);
    ch.thumbDown = new Float64Array(L);
    for (let i = 0; i < L; i++) ch.thumbDown[i] = clamp(0.5 * ch.thumbSlide[i] + press[i], 0, 1);
  }

  // ---- vibrato
  {
    const V = meas.vib, env = meas.vibEnv;
    const share = (d) => (d < 0.5 ? 0.6 : 1);
    const cents = new Float64Array(L), finger = new Int8Array(L);
    const vibOf = notes.map((n) => {
      if (n.vibrato === false || n.vibrato === 0) return 0;
      const f = n.left.f;
      if (f < 1) return 0;                                                   // open string: no vibrato
      if (['staccato', 'spiccato', 'sautille', 'martele'].includes(n.art || n.artic)) return 0;
      if (n.left.trill || (n.left.harm && n.left.harm.kind === 'natural')) return 0;      // a trill / a natural harmonic: none
      if (n.dur < T.vibMin || n.ioi < 0.25) return n.vibrato ? 0.5 : 0;
      const w = typeof n.vibrato === 'number' ? n.vibrato : share(n.dur);
      return w * (0.75 + 0.5 * n.dyn);
    });
    for (let k = 0; k < N; k++) {
      const w = vibOf[k]; if (!w) continue;
      const n = notes[k];
      const on = n.t0 + (V.onset / 1000) * (opts.vibDelay ?? 1);
      const prevV = k > 0 && vibOf[k - 1] && n.restBefore < 0.05, nextV = k + 1 < N && vibOf[k + 1] && n.restAfter < 0.05;
      const g = T.vibGate;
      for (let i = Math.max(0, Math.floor((n.t0 - g) * RATE)); i < Math.min(L, Math.ceil((n.t1 + g) * RATE)); i++) {
        const t = i / RATE, x = clamp((t - n.t0) / n.dur, 0, 1);
        const e = sampleArr(env, x) / 1;
        // onset: continuous vibrato from a vibrated legato neighbour; otherwise it grows from the measured onset
        const rise = prevV ? 1 : sstep((t - on) / 0.18 + 0.2);
        const fall = nextV ? 1 : sstep((n.t1 + g * 0.3 - t) / g);
        const inN = t >= n.t0 - g && t < n.t1 + g;
        if (!inN) continue;
        const v = V.cents * w * e * rise * fall;
        if (v > cents[i]) { cents[i] = v; finger[i] = n.left.f; }
      }
    }
    ch.vibCents = gauss(cents, 0.02);
    ch.vibFinger = finger;
    // phase: the measured rate with its slow within-note wander (rateCv), always running (continuous)
    const ph = new Float64Array(L);
    let p = 0;
    for (let i = 0; i < L; i++) {
      const t = i / RATE;
      const r = V.rate * (opts.vibRate ?? 1) * (1 + 0.5 * V.rateCv * Math.sin(2 * Math.PI * 0.23 * t + 1.3) + 0.3 * V.rateCv * Math.sin(2 * Math.PI * 0.61 * t));
      ph[i] = p; p += (2 * Math.PI * r) / RATE;
    }
    ch.vibPhase = ph;
  }

  // ---- finger contact style (round 3; plan/contact.js decides it per note, docs/MUSICIAN.md "Finger contact"). Timing as a
  // player does it: a finger keeps its style while it is down (it does not re-shape on the string: the engagement's style is
  // the duration-weighted mean of the notes it sounds), changes while it is lifted and travelling (from its lift to its
  // landing, with the same minimum-jerk shape as its travel), drifts to the neutral style of its place when free for a
  // while, and the vibrating finger rolls flatter onto the pad as its vibrato develops (vibDevelop x extent / measured
  // extent, first-order lag vibTau: wide, mature vibrato = more pad, Fischer). A fifth (barre) lies flat across both
  // strings; the trilling finger is upright. The hand tilt changes with the hand's string moves (end of the old note).
  {
    const C = CONTACT, V = meas.vib;
    const styleOf = (k, f) => notes[k].left.contact?.fingers.find((c) => c.f === f) || null;
    for (let f = 1; f <= 4; f++) {
      const F = fingerCh[f - 1], list = eng[f], nc = neutralContact(kind, f);
      const kf = [], kl = [], ks = [];
      for (const E of list) {
        let w = 0, fl = 0, le = 0, sl = 0;
        for (const k of E.sounds) { const c = styleOf(k, f); if (!c) continue; const d = notes[k].dur; w += d; fl += d * c.flat; le += d * c.lean; sl += d * c.slant; }
        const st = w ? { flat: fl / w, lean: le / w, slant: sl / w } : { ...nc };
        if (E.barre) { st.flat = 0.92; st.lean = 0; }
        E.contact = st;
        // hold from the landing (down reached) to the lift; the change happens between the previous lift and this landing
        const a = E.tDrop + 0.6 * (E.tDown - E.tDrop), b = E.tUp;
        kf.push([a, st.flat], [b, st.flat]); kl.push([a, st.lean], [b, st.lean]); ks.push([a, st.slant], [b, st.slant]);
      }
      let fa = list.length ? renderKeys(L, kf, nc.flat) : new Float64Array(L).fill(nc.flat);
      let la = list.length ? renderKeys(L, kl, 0) : new Float64Array(L);
      let sa = list.length ? renderKeys(L, ks, nc.slant) : new Float64Array(L).fill(nc.slant);
      // free for a while: the neutral style of the finger's place (same weight as its position uses)
      const fw = new Float64Array(L);
      for (let i = 0; i < L; i++) {
        const t = i / RATE;
        const nx = list.find((E) => E.tDrop >= t), pv = [...list].reverse().find((E) => E.tUp + E.liftD <= t);
        const inside = list.some((E) => t > E.tDrop && t < E.tUp + E.liftD);
        fw[i] = inside ? 0 : sstep(Math.min(pv ? t - (pv.tUp + pv.liftD) : Infinity, nx ? nx.tDrop - t : Infinity) / 0.5 - 0.3);
      }
      const fws = gauss(fw, 0.06);
      for (let i = 0; i < L; i++) { fa[i] = lerp(fa[i], nc.flat, fws[i]); la[i] = lerp(la[i], 0, fws[i]); sa[i] = lerp(sa[i], nc.slant, fws[i]); }
      // vibrato development: the vibrating finger's share of the vibrato, lagged
      const vw = new Float64Array(L);
      for (let i = 0; i < L; i++) vw[i] = ch.vibFinger[i] === f ? clamp(ch.vibCents[i] / V.cents, 0, 1.2) : 0;
      // (grows with vibTau as the vibrato matures; relaxes quicker, vibRelax, when it stops or the finger lifts)
      const vs = gauss(vw, 0.04), dev = new Float64Array(L), a1 = 1 - Math.exp(-1 / (RATE * C.vibTau)), a2 = 1 - Math.exp(-1 / (RATE * C.vibRelax));
      for (let i = 1; i < L; i++) dev[i] = dev[i - 1] + (vs[i] > dev[i - 1] ? a1 : a2) * (vs[i] - dev[i - 1]);
      const devS = gauss(dev, 0.05);
      for (let i = 0; i < L; i++) fa[i] += C.vibDevelop * devS[i];
      F.flat = gauss(fa, 0.015).map((v) => clamp(v, C.min, C.max));
      F.lean = gauss(la, 0.015).map((v) => clamp(v, -1, 1));
      F.slant = gauss(sa, 0.015).map((v) => clamp(v, -1, 1));
    }
    // the trilling finger: upright and quick while it trills (the plan's trill style), eased with the trill's window
    for (let i = 0; i < L; i++) {
      const k = ch.trill[i]; if (k < 0) continue;
      const tr = notes[k].left.trill, F = fingerCh[tr.f - 1], c = styleOf(k, tr.f);
      if (c) { F.flat[i] = Math.min(F.flat[i], c.flat + 0.04); }
    }
    for (const F of fingerCh) F.flat = gauss(F.flat, 0.01);
    // hand tilt: per stopped note, moving with the hand at the end of the old note; in rest position it relaxes to 0
    const stopped = notes.filter((n) => n.left.contact && n.left.contact.fingers.length);
    const tl = mkSteps(L, stopped.length ? stopped[0].left.contact.tilt : 0);
    for (let q = 1; q < stopped.length; q++) {
      const a = stopped[q - 1], b = stopped[q], d = b.left.contact.tilt - a.left.contact.tilt;
      if (!d) continue;
      const t1 = b.t0 - pre[b.i] - 0.5 * drop[b.i], t0 = t1 - clamp(0.6 * (b.t0 - a.t0), 0.08, 0.2);
      tl.list.push({ t0, t1, dv: d });
    }
    ch.handTilt = gauss(renderSteps(tl), 0.03).map((v, i) => v * ch.blend[i]);
  }

  // ---- bow position and velocity
  const H = inst.hair, strokes = plan.strokes;
  {
    const u = new Float64Array(L).fill(strokes[0]?.u0 ?? 0.5), vel = new Float64Array(L);
    const SUB = 8;
    for (let j = 0; j < strokes.length; j++) {
      const st = strokes[j];
      const w = strokeWeight(kind, { ...st, legatoProfile: st.legato ? legatoProfileFor(kind, st) : null }, notes);
      // cumulative integral on the sample grid
      const i0 = Math.max(0, Math.floor(st.ts * RATE)), i1 = Math.min(L - 1, Math.ceil(st.te * RATE));
      const cum = new Float64Array(i1 - i0 + 1);
      let acc = 0;
      for (let i = i0; i < i1; i++) {
        const a = Math.max(st.ts, i / RATE), b = Math.min(st.te, (i + 1) / RATE);
        if (b > a) { const h = (b - a) / SUB; for (let q = 0; q < SUB; q++) acc += w(a + (q + 0.5) * h) * h; }
        cum[i - i0 + 1] = acc;
      }
      const tot = acc || 1, du = st.u1 - st.u0;
      for (let i = i0; i <= i1; i++) {
        u[i] += du * (cum[i - i0] / tot);
        vel[i] += (du * H * w(i / RATE)) / tot;
      }
      for (let i = i1 + 1; i < L; i++) u[i] += du;
      // through the air to the next stroke's start (retake / repositioning) between lift and landing
      const nx = strokes[j + 1];
      if (nx && Math.abs(nx.u0 - st.u1) > 1e-6) {
        const gap = nx.ts - st.te;
        let a = st.te + Math.min(T.liftRise, 0.3 * gap), b = nx.ts - Math.min(T.land, 0.35 * gap);
        if (b - a < 0.03) { a = st.te; b = Math.max(nx.ts, a + 0.02); }
        const dd = nx.u0 - st.u1;
        for (let i = Math.max(0, Math.floor(a * RATE)); i < L; i++) {
          const x = (i / RATE - a) / (b - a);
          u[i] += dd * mj(x); vel[i] += (dd * H * mjd(x)) / (b - a);
        }
      }
    }
    ch.u = u; ch.vel = vel;
  }

  // ---- pizzicato: the right hand. Runs of pizz notes: the hand goes to the pizz hold before the run and back to the bow
  // hold after it (ch.pblend 0 bow .. 1 pizz). Each pluck: the finger approaches over its string (reach -> 1), touches it
  // pluckTouch before the note, pulls it sideways (pull -> 1 at the onset = the release, when the string speaks), flicks
  // past and recoils (pull -> 0 over pluckRelease), then hovers near the strings (reach 0.35) or goes back.
  {
    const pz = notes.filter((n) => n.bow && n.bow.pizz);
    const runs = [];
    for (const n of pz) {
      const r = runs[runs.length - 1];
      if (r && !notes.slice(r.last + 1, n.i).some((m) => !m.bow.pizz)) { r.last = n.i; r.ks.push(n.i); }
      else runs.push({ first: n.i, last: n.i, ks: [n.i] });
    }
    const pb = mkSteps(L, 0);
    for (const r of runs) {
      const a = notes[r.first], b = notes[r.last];
      const prevArco = notes.slice(0, r.first).reverse().find((m) => !m.bow.pizz);
      const nextArco = notes.slice(r.last + 1).find((m) => !m.bow.pizz);
      const inEnd = a.t0 - T.pluckApproach, inStart0 = inEnd - T.pizzIn;
      // a pizz entry after a long silence: the right hand comes up 2-3 beats early (Eastman School: "bring right hand up
      // two or three beats early" for pizzicato entrances)
      const quiet = !prevArco || a.t0 - prevArco.t1 > 3;
      const inStart = quiet ? Math.min(inStart0, a.t0 - 2.5 * clamp(a.beatSec || 0.6, 0.3, 1.0)) : Math.max(inStart0, Math.min(prevArco.t1 + 0.02, inEnd - T.pizzMin));
      pb.list.push({ t0: inStart, t1: inEnd, dv: 1 });
      const outStart = b.t0 + T.pluckFollow;
      let outEnd = outStart + T.pizzOut;
      if (nextArco) outEnd = Math.min(outEnd, Math.max(outStart + T.pizzMin, nextArco.t0 - T.land - 0.03));
      pb.list.push({ t0: outStart, t1: outEnd, dv: -1 });
      r.inStart = inStart; r.outEnd = outEnd;
    }
    ch.pblend = renderSteps(pb).map((v) => clamp(v, 0, 1));
    const reachK = [], pullK = [], strK = [], spK = [];
    const fingerK = new Int8Array(L).fill(1), pidx = new Int32Array(L).fill(-1), pphase = new Int8Array(L);
    for (const r of runs) {
      reachK.push([r.inStart, 0]);
      r.ks.forEach((k, q) => {
        const n = notes[k], nx = notes[r.ks[q + 1]];
        const app = Math.min(T.pluckApproach, q ? 0.6 * (n.t0 - notes[r.ks[q - 1]].t0) : T.pluckApproach);
        const touch = Math.min(T.pluckTouch, 0.4 * app);
        reachK.push([n.t0 - app, q ? 0.35 : 0.1], [n.t0 - touch, 1], [n.t0 + Math.min(T.pluckFollow, nx ? 0.5 * (nx.t0 - n.t0) : T.pluckFollow), 0.35]);
        pullK.push([n.t0 - touch, 0], [n.t0 - 0.004, 1], [n.t0 - 0.004 + T.pluckRelease, 0]);
        strK.push([n.t0 - app, n.bow.level], [n.t0, n.bow.level]);
        spK.push([n.t0 - app, n.bow.sp], [n.t0, n.bow.sp]);
        // index finger; in a quick run index and middle alternate (Adler)
        const alt = r.ks.length > 2 && (nx ? nx.t0 - n.t0 : n.t0 - notes[r.ks[q - 1]]?.t0) < 0.2;
        const fin = alt && q % 2 ? 2 : 1;
        for (let i = Math.max(0, Math.floor((n.t0 - app) * RATE)); i < Math.min(L, Math.ceil((nx ? nx.t0 - 0.6 * (nx.t0 - n.t0) : n.t0 + 0.3) * RATE)); i++) {
          fingerK[i] = fin; pidx[i] = k;
          const t = i / RATE;
          pphase[i] = t < n.t0 - touch ? 1 : t < n.t0 ? 2 : t < n.t0 + T.pluckFollow ? 3 : 4;
        }
      });
      reachK.push([r.outEnd - 0.05, 0]);
    }
    ch.reach = renderKeys(L, reachK, 0).map((v) => clamp(v, 0, 1));
    ch.pull = renderKeys(L, pullK, 0).map((v) => clamp(v, 0, 1));
    ch.pstring = renderKeys(L, strK, notes[0]?.bow.level ?? 1.5);
    ch.psp = renderKeys(L, spK, 0.22);
    ch.pfinger = fingerK; ch.pidx = pidx; ch.pphase = pphase;
    const dp = T.pluckDepth[kind];
    ch.pdepth = new Float64Array(L);
    for (let i = 0; i < L; i++) { const k = pidx[i]; ch.pdepth[i] = k >= 0 ? lerp(dp[0], dp[1], clamp((notes[k].dyn - 0.15) / 0.75, 0, 1)) : dp[0]; }
    ch.pdepth = gauss(ch.pdepth, 0.03);
  }

  // ---- bow lift / contact
  {
    const keys = [];
    const away = T.bowAway;
    const keyLiftAt = (ks, t) => { let v = B.lift, bt = -Infinity; for (const k of ks) if (k[0] <= t && k[0] >= bt) { bt = k[0]; v = k[1]; } return v; };
    const first = strokes[0];
    if (first) {
      // (a score that starts at once: the bow is already set on the string at t = 0, its preparation lies before 0)
      keys.push([Math.min(0, first.ts - 0.5), notes[0].t0 > 1 ? away : B.lift]);
    }
    for (let j = 0; j < strokes.length; j++) {
      const st = strokes[j], nx = strokes[j + 1], pv = strokes[j - 1];
      const fn = notes[st.ks[0]], ln = notes[st.ks.at(-1)];
      // landing before the first note of a non-connected stroke
      if (!st.conn) {
        const gap = pv ? st.ts - pv.te : 2;
        const land = Math.min(T.land, 0.4 * gap);
        if (!fn.bow.off) keys.push([st.ts - land, Math.min(B.lift, keyLiftAt(keys, st.ts - land))], [st.ts - 0.008, 0]);
      }
      // off-string notes: arcs
      for (const k of st.ks) {
        const nb = notes[k].bow; if (!nb.off) continue;
        const n = notes[k], seg = st.segs.find((s) => s.k === k);
        // contact: spiccato ~30 ms of build-up, then the bow leaves the string (Guettler & Askenfelt 1998, via Guettler's
        // KTH thesis 2002); sautille stays half the note
        const cd = n.art === 'sautille' ? 0.5 * n.ioi : Math.min(0.035, 0.35 * n.ioi);
        const pk = notes[k - 1], nk = notes[k + 1];
        const apexL = pk && pk.bow.off && n.t0 - pk.t1 < 0.05 ? 0.5 * (nb.lift + pk.bow.lift) : (st.conn ? 0 : nb.lift * 1.5);
        const apexR = nk && nk.bow.off && nk.t0 - n.t1 < 0.05 ? 0.5 * (nb.lift + nk.bow.lift) : nb.lift * 1.2;
        keys.push([seg.a, apexL], [n.t0 - 0.003, 0], [n.t0 + cd, 0], [seg.b, apexR]);
      }
      // release into a gap
      if (!nx || !nx.conn) {
        const gap = nx ? nx.ts - st.te : 3;
        if (!ln.bow.off) {
          const rise = Math.min(T.liftRise, 0.35 * gap);
          keys.push([st.te, 0], [st.te + rise, gap >= plan.posture.params.bowAwayMin ? away : B.lift]);
        }
        // after a long rest the bow comes back over the string one beat before the entry, "in rhythm" (Eastman School,
        // Jedi Orchestral Skills: "bring bow up one beat before entrance")
        if (nx && gap >= plan.posture.params.bowAwayMin) keys.push([nx.ts - Math.min(clamp(notes[nx.ks[0]].beatSec || 0.6, 0.3, 1.0), 0.4 * gap), B.lift]);
      } else if (!ln.bow.off && !notes[nx.ks[0]].bow.off) keys.push([st.te, 0]);
    }
    let lift = renderKeys(L, keys, away);
    for (let i = 0; i < L; i++) lift[i] = Math.max(0, lift[i]);
    // long rests / rest position: the bow is away (motion places it from posture + phase "rest")
    for (let i = 0; i < L; i++) lift[i] = lerp(Math.max(lift[i], away), lift[i], ch.blend[i]);
    // pizzicato: the bow is held away from the strings in the pizz hold
    for (let i = 0; i < L; i++) lift[i] = Math.max(lift[i], away * sstep(ch.pblend[i] * 1.6));
    ch.lift = lift;
    ch.contact = lift.map((h) => 1 - sstep(h / 0.0015));
  }

  // ---- string level (crossing timing measured) and dynamics
  {
    const cr = meas.cross, full = cr.t1090 / 1000 / 0.58, mid = cr.mid / 1000;
    const lv = mkSteps(L, notes[0]?.bow.level ?? 1.5);
    for (let k = 1; k < N; k++) {
      const a = notes[k - 1], b = notes[k], d = b.bow.level - a.bow.level;
      if (!d) continue;
      let c, dur;
      const gap = b.t0 - a.t1;
      if (gap > 0.15) { dur = Math.min(full, 0.7 * gap); c = b.t0 - 0.06 - dur / 2; }
      else if (a.group === b.group) { dur = clamp(0.7 * Math.min(a.dur, b.dur), 0.03, 0.12) * Math.max(1, Math.abs(d) * 0.7); c = b.t0 - 0.004; }
      else {
        dur = clamp(Math.min(full, 0.85 * Math.min(a.dur, b.dur) * Math.max(1, Math.abs(d))), 0.03, full);
        c = b.t0 + mid;
      }
      // at the onset the bow must be on the new string: at most 0.3 of a string level left to go
      const pReq = clamp(1 - 0.3 / Math.abs(d), 0.5, 0.97);
      c = Math.min(c, b.t0 - (mjInv(pReq) - 0.5) * dur);
      lv.list.push({ t0: c - dur / 2, t1: c + dur / 2, dv: d });
    }
    ch.level = renderSteps(lv);
    const dk = [];
    for (const n of notes) dk.push([n.t0 - 0.03, n.dyn], [n.t1 - 0.03, n.dynEnd ?? n.dyn]);
    ch.dyn = renderKeys(L, dk, notes[0]?.dyn ?? 0.5);
  }

  // ---- the sounding note per sample (needed by the force rule)
  ch.note = new Int32Array(L).fill(-1);
  for (let k = 0; k < N; k++) { const n = notes[k]; for (let i = Math.max(0, Math.ceil(n.t0 * RATE)); i < Math.min(L, Math.ceil(n.t1 * RATE)); i++) ch.note[i] = k; }

  // ---- sounding point, force, tilt, skew
  {
    const spk = [];
    for (let k = 0; k < N; k++) {
      const n = notes[k], b = n.bow;
      if (b.pizz) continue;                                            // the bow is away; the pluck point is pluck.sound_point
      const into = k > 0 && notes[k - 1].bow.sp !== b.sp ? Math.min(0.05, 0.3 * n.dur) : 0;
      // a hairpin: the sounding point moves with it (towards the bridge in a crescendo)
      spk.push([n.t0 + into, b.sp0 ?? b.sp], [n.t1 - Math.min(0.05, 0.3 * n.dur), b.sp1 ?? b.sp]);
    }
    ch.sp = renderKeys(L, spk, notes[0]?.bow.sp ?? 0.1);
    // force: per note piece with its articulation's envelope (only where the piece starts its note; a hidden bow change
    // inside a long note has no articulation and a smaller dip), times contact. A hairpin ramps the force (force0 -> force1).
    const F = new Float64Array(L);
    for (const st of strokes) {
      const P = st.pieces || st.ks.map((k) => ({ k, a: notes[k].t0, b: notes[k].t1 }));
      P.forEach((pc, q) => {
        const k = pc.k, n = notes[k], b = n.bow;
        const isFirst = q === 0, isLast = q === P.length - 1;
        const fresh = pc.a <= n.t0 + 1e-6;
        const a = isFirst ? Math.min(st.ts, pc.a) : pc.a, e = isLast ? Math.max(st.te, pc.b) : P[q + 1].a;
        for (let i = Math.max(0, Math.floor((a - 0.06) * RATE)); i < Math.min(L, Math.ceil((e + 0.06) * RATE)); i++) {
          const t = i / RATE;
          if (t < a - 0.05 || t > e) continue;
          let g = 1;
          const x = t - n.t0;
          if (fresh) {
            switch (b.art) {
              case 'martele': g = t < n.t0 ? lerp(0.3, 1.45, sstep((t - (n.t0 - 0.05)) / 0.05)) : lerp(1.45, 0.45, sstep(x / Math.max(0.05, b.active[1] - b.active[0])));
                if (t > b.active[1]) g = 0.25; break;                      // after the stroke: the bow rests on the string, light
              case 'staccato': g = t < n.t0 ? lerp(0.3, 1.15, sstep((t - (n.t0 - 0.04)) / 0.04)) : lerp(1.15, 0.6, sstep(x / 0.12));
                if (t > b.active[1]) g = 0.3; break;
              case 'accent': g = 1 + 0.45 * Math.exp(-Math.max(0, x) / 0.09); break;
              default: g = 1;
            }
            if (n.accent && b.art !== 'accent' && b.art !== 'martele') g *= 1 + 0.35 * Math.exp(-Math.max(0, x) / 0.09);
            if (n.attack === 'fp') g *= 1 + 1.3 * Math.exp(-Math.max(0, x) / 0.07);          // forte attack, then piano
          }
          // bow changes and stroke ends are eased (no click): a light dip around a connected bow change
          if (isFirst && st.conn && !b.stopped && !b.off) g *= 1 - (fresh ? 0.25 : 0.12) * Math.exp(-(((t - st.ts) / 0.035) ** 2));
          if (isLast && !b.stopped && !b.off) g *= 1 - 0.25 * Math.exp(-(((t - e) / 0.035) ** 2));
          if (t >= a - 0.05 && t < a) g *= sstep((t - (a - 0.05)) / 0.05);
          const base = b.force0 != null ? lerp(b.force0, b.force1, clamp((t - n.t0) / n.dur, 0, 1)) : b.force;
          F[i] = Math.max(F[i], base * g);
        }
      });
    }
    // a guide or substitution shift while the old note still sounds: the bow is lightened a little
    for (const n of notes) {
      const s = n.left.shiftIn;
      if (!s || (s.kind !== 'guide' && s.kind !== 'subst')) continue;
      for (let i = Math.max(0, Math.floor(s.t0 * RATE)); i <= Math.min(L - 1, Math.ceil(s.t1 * RATE)); i++) {
        const x = (i / RATE - s.t0) / Math.max(1e-3, s.t1 - s.t0);
        F[i] *= 1 - (1 - T.shiftLighten) * Math.sin(Math.PI * clamp(x, 0, 1)) ** 2;
      }
    }
    // the player feels the string: where the bow slows (bow changes, the ends of a stroke) the weight eases with the speed
    // so the force stays under Schelleng's upper limit (which falls with the speed); never below 40 % of the note's speed
    // in this rule, so the bow keeps its weight on the string through the change
    for (let i = 0; i < L; i++) {
      const k = ch.note[i] >= 0 ? ch.note[i] : -1;
      if (k < 0 || !F[i]) continue;
      const n = notes[k], b = n.bow, c = n.left.chord.find((x) => x.midi === n.midi) || n.left.chord.at(-1);
      if (b.pizz) continue;
      const Lopen = inst.lengths[c.s], Lstop = Lopen * Math.pow(2, -(n.left.nBow ?? c.n) / 12);
      const beta = (ch.sp[i] * Lopen) / Lstop;
      const v = Math.max(Math.abs(ch.vel[i]), 0.4 * b.speed);
      const fmax = schelleng(inst.z0[c.s], v, beta).fmax;
      if (!b.stopped && !b.off) F[i] = Math.min(F[i], 0.9 * fmax);
    }
    const Fs = gauss(F, 0.008);
    ch.force = Fs.map((v, i) => v * ch.contact[i]);
    // skew from the sounding point's drift: d(distance from bridge)/dt = vel * tan(skew)
    const skew = new Float64Array(L);
    for (let i = 1; i < L - 1; i++) {
      const dsp = ((ch.sp[i + 1] - ch.sp[i - 1]) * RATE) / 2 * inst.lengths[Math.round(clamp(ch.level[i], 0, 3))];
      const v = ch.vel[i];
      const vv = Math.sign(v || 1) * Math.max(Math.abs(v), 0.12);
      skew[i] = clamp(Math.atan(dsp / vv), -0.07, 0.07) * ch.contact[i];
    }
    ch.skew = gauss(skew, 0.03);
    const tilt = new Float64Array(L);
    for (let i = 0; i < L; i++) tilt[i] = B.tilt * (1.25 - 0.5 * ch.dyn[i]) * (1 + 0.25 * (0.5 - ch.u[i]));
    ch.tilt = gauss(tilt, 0.05);
  }

  // ---- bow phase and the sounding note (discrete, per sample)
  {
    const phase = new Int8Array(L);
    const changes = [];
    for (let j = 1; j < strokes.length; j++) if (strokes[j].conn) changes.push(strokes[j].ts);
    for (let i = 0; i < L; i++) {
      const t = i / RATE;
      let p = 0;
      if (ch.pblend[i] > 0.5) p = 5;
      else if (ch.blend[i] < 0.98 || ch.lift[i] >= T.bowAway * 0.9) p = 4;
      else if (ch.lift[i] > 0.0015) {
        p = 2;
        // through the air to a new place in the bow in the same direction as the last stroke: a retake
        const j = strokes.findIndex((s) => s.ts > t);
        if (j > 0 && strokes[j].dir === strokes[j - 1].dir && Math.abs(strokes[j].u0 - strokes[j - 1].u1) > 0.05) p = 3;
      } else if (changes.some((c) => Math.abs(t - c) < T.changeWin)) p = 1;
      phase[i] = p;
    }
    ch.phase = phase;
  }

  // ---- shift state (discrete + progress)
  const shifts = notes.map((n) => n.left.shiftIn).filter(Boolean);

  // ------------------------------------------------------------------------------------------------- the state function
  const nearest = (t) => clamp(Math.round(t * RATE), 0, L - 1);
  const contactAt = (F, t) => {
    const flat = clamp(sample(F.flat, t), CONTACT.min, CONTACT.max);
    return { flat, lean: clamp(sample(F.lean, t), -1, 1), slant: clamp(sample(F.slant, t), -1, 1), approach: approachOf(kind, flat) };
  };
  function state(t) {
    const i = nearest(t);
    const s = (a) => sample(a, t);
    const blend = clamp(s(ch.blend), 0, 1);
    const sh = shifts.find((x) => t >= x.t0 && t <= x.t1);
    const slide = clamp(s(ch.thumbSlide), 0, 1);
    const fingers = fingerCh.map((F) => ({
      string: s(F.string), semis: s(F.semis), down: clamp(s(F.down), 0, 1), hover: Math.max(0, s(F.hover)), role: ROLES[F.role[i]],
      touch: clamp(s(F.touch), 0, 1),
      contact: contactAt(F, t),
    }));
    const pbl = clamp(s(ch.pblend), 0, 1), pk = ch.pidx[i];
    const ext = s(ch.ext);
    const ni = ch.note[i];
    const n = ni >= 0 ? notes[ni] : null;
    const thumbStopped = slide > 0.5;
    return {
      t,
      posture: { mode: blend >= 0.999 ? 'play' : plan.posture.restMode, blend },
      left: {
        string: s(ch.handString),
        pos: s(ch.pos),
        shift: sh ? { active: true, progress: mj((t - sh.t0) / (sh.t1 - sh.t0)), guide: sh.guide, kind: sh.kind }
          : { active: false, progress: 0, guide: null, kind: null },
        thumb: { mode: kind === 'cello' && thumbStopped ? 'thumbpos' : 'neck',
          stop: kind === 'cello' && slide > 0.02 ? { string: s(ch.thumbString), semis: s(ch.thumbSemis) } : null, slide,
          down: kind === 'cello' ? clamp(s(ch.thumbDown), 0, 1) : 0 },
        fingers,
        tilt: s(ch.handTilt),
        vibrato: { cents: Math.max(0, s(ch.vibCents)), phase: s(ch.vibPhase), finger: ch.vibFinger[i] || null },
        extension: { kind: ext > 0.05 ? 'forward' : ext < -0.05 ? 'backward' : 'none', amount: Math.abs(ext) },
      },
      bow: {
        u: sample(ch.u, t, ch.vel, 1 / H),
        vel: s(ch.vel),
        level: s(ch.level),
        sound_point: s(ch.sp),
        force: Math.max(0, s(ch.force)),
        contact: clamp(s(ch.contact), 0, 1),
        lift: Math.max(0, s(ch.lift)),
        tilt: s(ch.tilt),
        skew: s(ch.skew),
        phase: PHASES[ch.phase[i]],
      },
      right: {
        mode: pbl > 0.5 ? 'pizz' : 'bow', blend: pbl,
        pluck: pbl > 0.001 ? {
          finger: ch.pfinger[i], string: s(ch.pstring), sound_point: s(ch.psp), reach: clamp(s(ch.reach), 0, 1),
          pull: clamp(s(ch.pull), 0, 1), depth: Math.max(0, s(ch.pdepth)), span: pk >= 0 ? spanOf(notes[pk]) : 0,
          phase: ['hold', 'approach', 'pull', 'follow', 'hover'][ch.pphase[i]], note: pk >= 0 ? pk : null,
          anchor: kind === 'cello' ? 'none' : 'board_corner',
        } : null,
      },
      dyn: clamp(s(ch.dyn), 0, 1),
      note: n ? { midi: n.midi, index: ni } : null,
      trill: ch.trill[i] >= 0 ? { finger: notes[ch.trill[i]].left.trill.f, upper: notes[ch.trill[i]].left.trill.upper } : null,
    };
  }
  return { duration: end, rate: RATE, state, channels: ch, fingers: fingerCh, engagements: eng.slice(1) };
}

function sampleArr(a, x) {
  const f = clamp(x, 0, 1) * (a.length - 1), i = Math.min(a.length - 2, Math.floor(f)), r = f - i;
  return lerp(a[i], a[i + 1], r);
}

// strings spanned by a (plucked) chord: 0 single, 1 two neighbouring strings, ...
function spanOf(n) { const ss = n.left.chord.map((c) => c.s); return Math.max(...ss) - Math.min(...ss); }

// natural offset (semitones above finger 1) of finger f in the current hand shape (for free fingers)
function naturalOffset(kind, f, ch, t) {
  const i = clamp(Math.round(t * RATE), 0, ch.pos.length - 1);
  if (kind === 'cello') {
    if (ch.thumbSlide[i] > 0.5) return [0, 2, 3, 5][f - 1];
    const e = ch.ext[i];
    const closed = [0, 1, 2, 3][f - 1], fwd = [0, 2, 3, 4][f - 1], back = [-1, 1, 2, 3][f - 1];
    return e >= 0 ? lerp(closed, fwd, e) : lerp(closed, back, -e);
  }
  return [0, 2, 3, 5][f - 1];
}

// the stroke's legato profile, rebuilt exactly as bowing.js built it (it is not stored in the plan JSON)
function legatoProfileFor(kind, st) { return measuredProfile(kind, st.profileDur ?? st.te - st.ts); }

// sample every frame (for the bake and the checks)
export function sampleTracks(tr, rate = 120, t0 = 0, t1 = tr.duration) {
  const out = [];
  for (let i = 0; ; i++) { const t = t0 + i / rate; if (t > t1 + 1e-9) break; out.push(tr.state(t)); }
  return out;
}

export { schelleng };

// For tools/musician/bake.mjs (the motion agent's bake): the state function of a score's player.
//   --score <score.json> (default tools/musician/scores/<kind>_demo.json), --score-player <name> (default: the bake's
//   player if the score has it, else the first player with that instrument). The audio of the same score and player, if
//   rendered (tools/musician/render_audio.mjs), is returned as `audio` for props.json.
export async function forBake({ player, kind, spec = null, bow = null, argv = [] }) {
  const fs = await import('node:fs');
  const path = await import('node:path');
  const opt = (k, d) => { const i = argv.indexOf(k); return i >= 0 ? argv[i + 1] : d; };
  const scorePath = opt('--score', `tools/musician/scores/${kind}_demo.json`);
  const score = JSON.parse(fs.readFileSync(scorePath, 'utf8'));
  const names = Object.keys(score.players);
  const sp = opt('--score-player', names.includes(player) ? player : names.find((n) => score.players[n].instrument === kind) ?? names[0]);
  const bowSpec = bow && Number.isFinite(bow.hair_length) ? bow : null;
  const plan = planPlayer(score, sp, { spec: spec && spec.strings ? spec : null, bowSpec });
  const tr = createTracks(plan);
  const wav = path.join('T:/unreal/musician/brain/audio', `${path.basename(scorePath, '.json')}_${sp}.wav`);
  return { stateFn: tr.state, duration: tr.duration, plan, tracks: tr, scorePlayer: sp, audio: fs.existsSync(wav) ? wav : null };
}

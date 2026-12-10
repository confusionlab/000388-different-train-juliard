// The left hand's plan: for every note the string, finger, hand position, hand shape (cello extensions, thumb position) and
// how the hand gets there (shifts: when, how long, which kind, which guide finger). Pure.
//
// How a string player thinks about it, and how this file models it:
//  * The hand sits in a POSITION: `pos` = semitones above the open string where finger 1 stops in its normal place
//    (violin / viola: half 1, first 2, second 3-4, third 5, fourth 7, fifth 8-9, sixth 10, seventh 12; cello, after
//    Davidoff's Violoncell-Schule (1888): half 1, first 2, "1 1/2" or lower second 3, second 4, third 5, "3 1/2" 6, fourth 7
//    (the neck positions), then up to the octave where the thumb leaves the neck (Adler: "in seventh position the left thumb
//    leaves its position around the neck"); many US methods call 3 "second", so labels vary - the planner only uses
//    semitones. Cello thumb position: the thumb across two strings a whole tone below finger 1, first learned on the octave
//    harmonic - Wikipedia "Thumb position"; Jesselson, The Instrumentalist 2014).
//  * Within a position each finger has its natural place and a few idiomatic alternatives (violin "low 1", "low / high 2",
//    "high 3", "extended 4"; cello closed hand 1-2-3-4 = a minor third, forward extension 1-2 a whole tone, backward
//    extension finger 1 a semitone back). See FRAMES.
//  * The whole passage is planned at once (Viterbi over the notes, as a player marks fingerings over a phrase rather than note
//    by note) with costs that encode the pedagogy (COST, every term explained where it is applied):
//      - stay in a position as long as possible; shift on good moments (bow changes, open strings, rests, into a long note,
//        on the beat) and never in the middle of fast notes if avoidable;
//      - extensions (cello) instead of a shift for a semitone in the low positions;
//      - open strings where idiomatic (fast passages, low string, to hide a shift) and avoided where they would stick out
//        (long expressive notes that need vibrato: then the 4th finger in the lower position);
//      - stay on one string in a lyrical slurred phrase (tone colour), few string crossings, no string skipping in fast notes;
//      - the same finger on two consecutive notes across strings or sliding a semitone is avoided in fast notes;
//      - cello thumb position for the high notes, neck positions up to seventh;
//      - score hints (finger / string) are obeyed.
//
// Sources: C. Flesch, The Art of Violin Playing (1924) (positions, shifts: B- and L-portamento); I. Galamian, Principles of
// Violin Playing and Teaching (1962) (finger frame, shifting from the end of the old note, finger preparation, keeping
// fingers down); S. Fischer, Basics (1997); L. Potter, The Art of Cello Playing (1980) and the standard cello methods
// (Werner, Suzuki) for positions, extensions and thumb position. More in docs/MUSICIAN.md, "The brain".

import { stopSpan } from './instrument.js';

// Hand frames: per finger the allowed offsets (semitones above finger 1's place) and their cost. `pos` limits where a frame
// is used.
export const FRAMES = {
  violin: {
    neck: {
      // 1: natural or "low 1" (a semitone back, e.g. B-flat on the A string in first position)
      // 2: low (a semitone above 1) or high (a tone): both are natural patterns
      // 3: natural (a fourth above the open string in first position) or "high 3"
      // 4: natural (5), "low 4" (4) or the extended 4th (6, the hand stays, the pinky reaches)
      offs: { 1: [[0, 0], [-1, 0.15]], 2: [[1, 0], [2, 0]], 3: [[3, 0], [4, 0.12]], 4: [[5, 0.1], [4, 0.25], [6, 0.45]] },
      minPos: 1, maxPos: 15,
    },
  },
  viola: {
    neck: {
      offs: { 1: [[0, 0], [-1, 0.15]], 2: [[1, 0], [2, 0]], 3: [[3, 0], [4, 0.15]], 4: [[5, 0.12], [4, 0.25], [6, 0.6]] },
      minPos: 1, maxPos: 13,
    },
  },
  cello: {
    // the cello hand spans a minor third (1-4) closed in the lower positions; extensions open the hand by a semitone
    // between fingers 1 and 2 (forward: 2-3-4 move up; backward: 1 reaches back). Extensions belong to the lower and middle
    // positions (up to fourth/fifth); above that the semitones are short enough that the closed hand reaches further anyway.
    neck: {
      shapes: { none: [0, 1, 2, 3], fwd: [0, 2, 3, 4], back: [-1, 1, 2, 3] },
      shapeCost: { none: 0, fwd: 0.35, back: 0.32 },
      shapeMaxPos: 7, minPos: 1, maxPos: 9,
    },
    // thumb position: thumb (finger 5 here) a whole tone below finger 1 across two strings; 1-2 a semitone or a tone, 3 a
    // minor or major third above 1; the 4th finger is rarely used in thumb position
    thumb: {
      offs: { 5: [[-2, 0], [-1, 0.3]], 1: [[0, 0]], 2: [[1, 0], [2, 0]], 3: [[3, 0], [4, 0.3]], 4: [[5, 1.0], [4, 0.9]] },
      minPos: 7, maxPos: 24,
    },
  },
};

export const COST = {
  hintViolated: 60,
  open: 0.05, openLong: 1.5, openBright: 0.35, openPhraseEnd: 0.5,
  fourth: 0.04, fourthLong: 0.4, lowHigh: { violin: 0.05, viola: 0.05, cello: 0.07 }, thumbC: 0.6, thumbOctave: -0.25, thumbFifth: -0.1,
  oppositeExt: 1.2,
  posHigh: 0.035, posHalf: 0.12,
  cello4High: 0.35, celloNeckHigh: 0.3, thumbBase: 0.5, thumbLow: 0.22,
  shift: 1.0, shiftDist: 0.08, shiftFast: 2.2, shiftInSlur: 0.3, shiftLongTarget: -0.3, shiftBeat: -0.2,
  shiftShortPrev: 0.45, shiftCross: 0.35, shiftThumb: 0.5, shiftOpen: 0.45, shiftRest: 0.2, shiftLongRest: 0.05,
  slide: 0.55, slideFast: 0.9, sameAcross: 0.25, sameAcrossFast: 0.9, crossed: 12, sameFret: 0.6,
  shapeChange: 0.25, cross: 0.1, skip: 0.5, lyricCross: 0.5, openHop: 0.05,
  trillImpossible: 8, subst: 0.35, substDist: 0.04,
};

const sstep = (x) => { x = x < 0 ? 0 : x > 1 ? 1 : x; return x * x * (3 - 2 * x); };

// is this note part of a lyrical line: slurred or tenuto, not fast, not loud-accented
const lyrical = (nt) => (nt.artic === 'legato' || nt.artic === 'tenuto') && nt.dur >= 0.3;

function stringIndex(inst, hint) {
  if (hint == null) return -1;
  if (typeof hint === 'number') return hint;
  return inst.names.indexOf(String(hint).toUpperCase());
}

// Natural harmonics: partial k sounds when a finger lightly touches the string at a node j/k of its length from the nut
// (octave: 1/2; twelfth: 1/3 and 2/3; double octave: 1/4 and 3/4; 17th: 1/5 .. 4/5; 19th: 1/6, 5/6). The node lies
// -12 log2(1 - j/k) semitones above the open string (exactly, not tempered: 3.86 for the 1/5 node).
export const HARM_NODES = [[2, 1], [3, 1], [3, 2], [4, 1], [4, 3], [5, 1], [5, 2], [5, 3], [5, 4], [6, 1], [6, 5]];
export const nodeSemis = (k, j) => -12 * Math.log2(1 - j / k);

// All ways to play a natural or artificial harmonic. Natural: the touching finger placed like a stopped note at the
// node's nearest semitone in some position (the planner prefers low nodes j and low partials k: the octave and the
// 4th-finger double-octave harmonic in first position are what players reach for). Artificial: a stopped base note and
// a finger of the same hand frame lightly touching a fourth above (double octave, partial 4), a fifth (partial 3) or a
// major third (partial 5); on the cello in thumb position (thumb stops, 3rd finger touches the fourth), on violin and
// viola with 1 stopping and 4 touching.
function harmonicStates(inst, midi, nt) {
  const h = nt.harmonic, out = [], plain = { ...nt, harmonic: null };
  if (h.kind === 'artificial') {
    const iv = h.touch ?? 5, k = h.partial ?? ({ 5: 4, 7: 3, 4: 5, 12: 2 }[iv] || 4);
    const base = h.base ?? midi - Math.round(12 * Math.log2(k));
    for (const st of singleStates(inst, base, plain)) {
      if (st.f === 0) continue;
      const g = touchFinger(inst, st, iv);
      if (!g) continue;
      out.push({ ...st, c: st.c + 0.15 + g.c, nBow: st.n, harm: { kind: 'artificial', k, touchF: g.f, touchN: st.n + iv },
        chord: [{ s: st.s, f: st.f, n: st.n, midi: base }, { s: st.s, f: g.f, n: st.n + iv, midi, touch: true }] });
    }
    return out;
  }
  for (let s = 0; s < 4; s++) {
    for (const [k, j] of HARM_NODES) {
      if (inst.open[s] + Math.round(12 * Math.log2(k)) !== midi) continue;
      const n = nodeSemis(k, j), nr = Math.round(n);
      if (nr > inst.maxStop[s] || nr < 1) continue;
      if (Number.isFinite(h.touch) && Math.abs(h.touch - n) > 0.3) continue;        // the score fixed the node
      for (const st of singleStates(inst, inst.open[s] + nr, plain)) {
        if (st.s !== s || st.f === 0) continue;
        // higher partials speak less easily and are less secure: the octave (k 2) and the double octave / twelfth are
        // preferred to the 17th and 19th
        out.push({ ...st, n, nBow: 0, c: st.c + 0.12 * (j - 1) + 0.15 * Math.pow(k - 2, 1.3) + (st.f === 5 ? 0.3 : 0),
          harm: { kind: 'natural', k, j }, chord: [{ s, f: st.f, n, midi, touch: true }] });
      }
    }
  }
  return out;
}
// a finger of st's hand frame that lies iv semitones above st's finger (artificial harmonics)
function touchFinger(inst, st, iv) {
  let best = null;
  for (let g = 1; g <= 4; g++) {
    if (g === st.f || (st.f !== 5 && g < st.f)) continue;
    for (const [o, c] of fingerOffsets(inst, st, g)) if (st.off + iv === o && (!best || c < best.c)) best = { f: g, c };
  }
  return best;
}
// Trills: the trilling finger is the next finger (or the one after) of the same hand frame on the same string, d
// semitones above the main note (on an open string: finger 1 or 2 of the position). A main note without such a finger
// cannot be trilled in that fingering (the 4th finger cannot trill upwards), so the planner pays heavily for it.
function trillFinger(inst, st, d) {
  const cands = st.f === 0 || st.f === 5 ? [1, 2] : [st.f + 1, st.f + 2];
  for (const g of cands) {
    if (g > 4) continue;
    for (const [o, c] of fingerOffsets(inst, st, g)) {
      const ok = st.f === 0 ? st.pos + o === d : st.off + d === o;
      if (ok) return { f: g, n: st.n + d, c: c + (g === st.f + 2 ? 0.3 : 0) };
    }
  }
  return null;
}

// all ways to play a single note: { s, f, pos, ext, thumb, n, off, c }
function singleStates(inst, midi, nt) {
  if (nt && nt.harmonic) return harmonicStates(inst, midi, nt);
  const F = FRAMES[inst.kind], out = [];
  for (let s = 0; s < 4; s++) {
    const n = midi - inst.open[s];
    if (n < 0 || n > inst.maxStop[s]) continue;
    if (n === 0) {
      // open string: the hand stays in some position (the DP chooses it, so a shift can be hidden on the open string)
      const top = inst.kind === 'cello' ? F.thumb.maxPos : F.neck.maxPos;
      for (let pos = 1; pos <= Math.min(top, 14); pos++) {
        out.push({ s, f: 0, pos, ext: 'none', thumb: false, n: 0, off: null, c: 0 });
        if (inst.kind === 'cello' && pos >= F.thumb.minPos) out.push({ s, f: 0, pos, ext: 'thumb', thumb: true, n: 0, off: null, c: 0 });
      }
      continue;
    }
    if (inst.kind === 'cello') {
      const N = F.neck;
      for (const [shape, offs] of Object.entries(N.shapes)) {
        for (let f = 1; f <= 4; f++) {
          const pos = n - offs[f - 1];
          if (pos < N.minPos || pos > N.maxPos) continue;
          if (shape !== 'none' && pos > N.shapeMaxPos) continue;
          // an extension is a stretch of the hand: physically shorter (easier) in higher positions
          const sc = N.shapeCost[shape] * (shape === 'none' ? 1 : Math.pow(2, -(pos - 2) / 12) * 1.0);
          out.push({ s, f, pos, ext: shape, thumb: false, n, off: offs[f - 1], c: sc });
        }
      }
      const T = F.thumb;
      for (const [fs, list] of Object.entries(T.offs)) {
        const f = +fs;
        for (const [o, c] of list) {
          const pos = n - o;
          if (pos < T.minPos || pos > T.maxPos) continue;
          // the thumb lies across two strings: it cannot stop the lowest... it can stop any string, but it needs a neighbour
          out.push({ s, f, pos, ext: 'thumb', thumb: true, n, off: o, c });
        }
      }
    } else {
      const N = F.neck;
      for (let f = 1; f <= 4; f++) {
        for (const [o, c] of N.offs[f]) {
          const pos = n - o;
          if (pos < N.minPos || pos > N.maxPos) continue;
          out.push({ s, f, pos, ext: 'none', thumb: false, n, off: o, c });
        }
      }
    }
  }
  return out;
}

// offsets of a finger in a state's frame (for the other fingers of a double stop)
function fingerOffsets(inst, st, f) {
  const F = FRAMES[inst.kind];
  if (inst.kind === 'cello') {
    if (st.thumb) return (F.thumb.offs[f] || []).map(([o, c]) => [o, c]);
    return [[F.neck.shapes[st.ext][f - 1], 0]];
  }
  return F.neck.offs[f].map(([o, c]) => [o, c]);
}

// double stops: the top note's states, the lower notes on the next lower strings in the same position (another finger of
// the same frame, or open), as a player sets a chord in one hand frame
function chordStates(inst, nt) {
  const tops = singleStates(inst, nt.chord[nt.chord.length - 1], nt);
  const out = [];
  for (const st of tops) {
    let ok = true, c = st.c;
    const chord = [{ s: st.s, f: st.f, n: st.n, midi: nt.chord[nt.chord.length - 1] }];
    const used = new Set([st.f]);
    for (let j = nt.chord.length - 2, s = st.s - 1; j >= 0; j--, s--) {
      if (s < 0) { ok = false; break; }
      const n = nt.chord[j] - inst.open[s];
      if (n < 0) { ok = false; break; }
      if (n === 0) { chord.unshift({ s, f: 0, n: 0, midi: nt.chord[j] }); continue; }
      let best = null;
      for (let f = 1; f <= (st.thumb ? 5 : 4); f++) {
        if (used.has(f)) continue;
        for (const [o, oc] of fingerOffsets(inst, st, f)) if (st.pos + o === n && (!best || oc < best.c)) best = { f, c: oc };
      }
      if (!best) { ok = false; break; }
      used.add(best.f); c += best.c + 0.1;
      chord.unshift({ s, f: best.f, n, midi: nt.chord[j] });
    }
    if (ok) out.push({ ...st, c, chord });
  }
  return out;
}

// unary cost: how good is this way of playing this note, on its own
function unaryCost(inst, st, nt, C) {
  let c = st.c;
  const sh = stringIndex(inst, nt.stringHint);
  if (nt.fingerHint != null && nt.fingerHint !== st.f) c += C.hintViolated;
  if (sh >= 0 && sh !== st.s) c += C.hintViolated;
  if (nt.trill) {
    const tf = trillFinger(inst, st, nt.trill.upper - nt.midi);
    st.trillF = tf;
    c += tf ? 0.05 + tf.c : C.trillImpossible;
  }
  if (st.harm) {
    // a harmonic has no vibrato and no tone-colour cost of its own; only the position costs apply
    if (!st.thumb) c += C.posHigh * Math.max(0, st.pos - 5) + (st.pos === 1 ? C.posHalf : 0);
    else c += C.thumbBase;
    return c;
  }
  if (st.f === 0) {
    // open strings: idiomatic and resonant in quick notes; on a long expressive note they stick out (no vibrato, a
    // different colour) and a player takes the 4th finger in the lower position instead (Galamian; Fischer, "Basics").
    // The lowest string's open note has no alternative and costs nothing.
    if (st.s > 0) {
      const longness = sstep((nt.dur - 0.3) / 0.45);
      const expressive = (lyrical(nt) || nt.artic === 'tenuto' ? 1 : 0.55) * (nt.dyn < 0.8 ? 1 : 0.6);
      c += C.open + C.openLong * longness * expressive;
      if (st.s === 3 && inst.kind === 'violin') c += C.openBright * longness;   // the open E is bright and hard
      if (nt.phraseEnd && nt.dur >= 0.4) c += C.openPhraseEnd * expressive;   // a lyrical phrase should not end on an open string
    }
  } else if (st.f === 4) {
    // the 4th finger: fine in passages; on a long expressive note its vibrato is the weakest of the four, so a player takes
    // another finger (or position) when one is available
    const longness = sstep((nt.dur - 0.3) / 0.45);
    c += C.fourth + C.fourthLong * longness * (lyrical(nt) || nt.artic === 'tenuto' ? 1 : 0.4);
  }
  // high on the lower strings: a darker, more muffled colour and (cello) a long reach round the neck and body. A colour
  // players choose on purpose (sul G / sul C passages are marked), so only a mild cost per semitone above fourth position
  c += (C.lowHigh[inst.kind] || 0) * Math.max(0, st.pos - 5) * (3 - st.s);
  if (!st.thumb) {
    c += C.posHigh * Math.max(0, st.pos - 5);
    if (st.pos === 1) c += C.posHalf;                                           // half position: only when it helps
  }
  if (inst.kind === 'cello') {
    if (!st.thumb) {
      if (st.f === 4 && st.pos >= 7) c += C.cello4High;                          // upper neck positions favour 1-2-3
      if (st.pos >= 7) c += C.celloNeckHigh * Math.pow(st.pos - 6, 1.4);         // reaching round the body: dearer
    } else {
      c += C.thumbBase + C.thumbLow * Math.max(0, 11 - st.pos);                  // thumb position for the high register
      if (st.s === 0) c += C.thumbC;                                             // thumb position on the C string: rare
      // the thumb's landmark is the octave harmonic (half the string; the fifth harmonic for the lower thumb position): a
      // hand frame built on it is the one cellists learn first and find by touch
      if (st.pos - 2 === 12) c += C.thumbOctave;
      else if (st.pos - 2 === 7) c += C.thumbFifth;
    }
  }
  return c;
}

// transition cost between consecutive notes
function pairCost(inst, a, b, na, nb, C) {
  let c = 0;
  const ioi = Math.max(0.02, nb.t0 - na.t0);
  const fast = sstep((0.3 - ioi) / 0.2);                // 0 at >= 0.3 s per note, 1 at <= 0.1 s
  const rest = nb.restBefore;
  const sameGroup = na.group === nb.group;              // in one bow stroke (slur)
  const stopped = a.f !== 0 && b.f !== 0;
  // substitution: a repeated note taken by another finger, the hand moving into the new position while the old finger
  // holds the note (the classic silent way to change position on a repeated note at a bow change: the pitch does not
  // move, so nothing slides). Only for small moves and when the bow changes (or there is a breath) between the notes.
  const subst = isSubst(a, b, na, nb) && Math.abs(a.pos - b.pos) <= (inst.kind === 'cello' ? 4 : 5) && (!sameGroup || rest >= 0.05) && na.dur >= 0.1;
  if (subst) {
    c += C.subst + C.substDist * Math.abs(a.pos - b.pos) + (a.thumb !== b.thumb ? C.shiftThumb : 0);
  } else if (a.pos !== b.pos || a.thumb !== b.thumb) {
    const d = Math.abs(a.pos - b.pos);
    if (rest >= 1) c += C.shiftLongRest + 0.01 * d;                            // a real rest: the natural moment to move
    else if (rest >= 0.25) c += C.shiftRest + 0.03 * d;                        // time to move in the rest: almost free
    else if (!stopped) c += C.shiftOpen + 0.02 * d + (a.f === 0 && b.f === 0 ? C.openHop : 0);   // hidden on an open string
    else {
      c += C.shift + C.shiftDist * Math.pow(d, 1.2);
      // shifting in fast notes is risky - but on a bow change at the start of a beat group (the first note of a slur, on
      // the beat) it is where players put it, so the penalty is much smaller there
      c += C.shiftFast * fast * (sameGroup ? 1 : 0.45) * (1 - 0.5 * nb.strength);
      if (sameGroup) c += C.shiftInSlur;                                       // inside a slur the slide is audible
      if (nb.dur >= 0.4) c += C.shiftLongTarget;                               // shifting into a long note: a good moment
      c += C.shiftBeat * nb.strength;                                          // land on the beat
      if (na.dur < 0.12) c += C.shiftShortPrev;                                // no time on the old note to start the shift
      if (a.s !== b.s) c += C.shiftCross;                                      // shift + crossing at once: no guide on the string
    }
    if (a.thumb !== b.thumb) c += C.shiftThumb;                                // the thumb comes out onto / off the string
  } else if (stopped) {
    if (a.f === b.f && a.f !== 5) {
      if (a.s === b.s && a.n !== b.n) {
        // one finger sliding to the next note in the same position (low 2 -> high 2): only by a semitone, not in fast notes
        c += Math.abs(a.n - b.n) === 1 ? C.slide + C.slideFast * fast : 4;
      } else if (a.s !== b.s) {
        // the same finger on the next string (a fifth): it has to hop or flatten over two strings
        c += C.sameAcross + C.sameAcrossFast * fast;
      }
    } else if (a.s === b.s || Math.abs(a.s - b.s) <= 1) {
      // the frame: a higher finger cannot sit below a lower one on the same string; across strings equal offsets are awkward
      const lo = a.f < b.f ? a : b, hi = a.f < b.f ? b : a;
      if (lo.f !== 5 && hi.f !== 5 && lo.off != null && hi.off != null) {
        if (hi.off < lo.off || (hi.off === lo.off && lo.s === hi.s)) c += C.crossed;
        else if (hi.off === lo.off) c += C.sameFret;
        // a frame wider than the hand: the physical span between the two stops against the comfortable span
        const span = stopSpan(inst, 0, a.pos + lo.off, a.pos + hi.off);
        const comfy = { violin: 0.082, viola: 0.092, cello: 0.13 }[inst.kind] * ((hi.f - lo.f) / 3) ** 0.7;
        if (span > comfy) c += 6 * (span - comfy) / comfy;
      }
    }
    if (a.ext !== b.ext) c += C.shapeChange;                                   // the hand opens / closes
    // a forward and a backward extension in one position is a stretch over five semitones (1 back, 4 forward): not a
    // hand frame but a disguised shift
    if ((a.ext === 'fwd' && b.ext === 'back') || (a.ext === 'back' && b.ext === 'fwd')) c += C.oppositeExt;
  }
  if (a.s !== b.s) {
    const ds = Math.abs(a.s - b.s);
    c += C.cross * ds * (1 + fast) + C.skip * Math.max(0, ds - 1) * (1 + 2 * fast);
    if (sameGroup && lyrical(na) && lyrical(nb)) c += C.lyricCross;            // a lyrical slur stays on one string
  }
  return c;
}

const isSubst = (a, b, na, nb) => na.midi === nb.midi && !na.double && !nb.double && a.f > 0 && b.f > 0 && a.s === b.s
  && a.f !== b.f && Math.abs(a.n - b.n) < 1e-6 && !a.harm && !b.harm && (a.pos !== b.pos || a.thumb !== b.thumb);

export function planFingering(inst, notes, opts = {}) {
  const C = { ...COST, ...(opts.cost || {}) };
  const N = notes.length;
  if (!N) return [];
  const S = [], cost = [], back = [];
  for (let k = 0; k < N; k++) {
    const nt = notes[k];
    let st = nt.double ? chordStates(inst, nt) : singleStates(inst, nt.midi, nt);
    if (!st.length && nt.double) st = singleStates(inst, nt.midi, nt);          // unplayable chord: top note only
    if (!st.length) throw new Error(`note ${nt.i} (midi ${nt.midi}) is outside the ${inst.kind}'s range`);
    for (const x of st) x.u = unaryCost(inst, x, nt, C);
    S.push(st);
    const ck = new Float64Array(st.length), bk = new Int32Array(st.length).fill(-1);
    if (k === 0) for (let j = 0; j < st.length; j++) ck[j] = st[j].u;
    else {
      const P = S[k - 1], Pc = cost[k - 1], na = notes[k - 1];
      for (let j = 0; j < st.length; j++) {
        let best = Infinity, bi = 0;
        for (let i = 0; i < P.length; i++) {
          const v = Pc[i] + pairCost(inst, P[i], st[j], na, nt, C);
          if (v < best) { best = v; bi = i; }
        }
        ck[j] = best + st[j].u; bk[j] = bi;
      }
    }
    cost.push(ck); back.push(bk);
  }
  const pick = new Int32Array(N);
  { let b = Infinity; const c = cost[N - 1]; for (let i = 0; i < c.length; i++) if (c[i] < b) { b = c[i]; pick[N - 1] = i; } }
  for (let k = N - 1; k > 0; k--) pick[k - 1] = back[k][pick[k]];
  const out = [];
  for (let k = 0; k < N; k++) {
    const x = S[k][pick[k]];
    const o = { s: x.s, f: x.f, pos: x.pos, ext: x.ext, thumb: x.thumb, n: x.n, off: x.off, nBow: x.nBow ?? x.n,
      chord: x.chord || [{ s: x.s, f: x.f, n: x.n, midi: notes[k].midi }], cost: +x.u.toFixed(3) };
    if (x.harm) o.harm = x.harm;
    if (x.trillF) o.trill = { f: x.trillF.f, s: x.s, n: x.trillF.n, upper: notes[k].trill.upper };
    out.push(o);
  }
  planShifts(inst, notes, out, opts);
  return out;
}

// Shifts: kind, guide finger and timing. The shift takes its time from the END of the old note and the new note is on time
// (S. Fischer, "Changing position", The Strad / Basics: "cut the value of the note before the shift by half and use the
// remainder of the time to shift", then shorten the shift until it lands a fraction of a second before the note; Galamian,
// Principles p. 26, warns against shortening the note before the shift - which is why the share is capped). Measured: 6
// professional violinists, 540 shifts, duration from the start of the move to the arrival note 294-461 ms on average,
// arrival 27-68 ms before the note (Visentin, Staples, Wasiak & Shan, PeerJ 2015). Kinds:
//  * guide: the finger that played the old note slides lightly on its string to its place in the new position, then the new
//    finger drops (Flesch's "B-portamento"; the usual, nearly inaudible shift) - or the same finger slides if it plays both;
//  * portamento: the same, slower and later, audible on purpose (a slurred expressive shift in a slow lyrical line);
//  * open: the hand moves while an open string sounds (no finger on the string);
//  * silent: the hand moves during a rest or a lift of the bow;
//  * subst: substitution on a repeated note (the new finger replaces the old on the same stop as the hand moves; widely
//    taught, no measured source found);
//  * jump: the old finger is needed on another string in the new note, so it cannot guide: the hand moves with the
//    fingers lifted.
// Duration: 0.2 s + 12 ms per semitone, at most 0.4 s (our mocap reference: whole move 240 ms, 10-90 % 142 ms; the
// min-jerk profile's slow start and end make this comparable to Visentin's 294-461 ms from first motion), and at most 55 %
// of what the old note (plus any rest) leaves (Fischer's half, a little more for very short notes).
export const SHIFT = { base: 0.2, perSemi: 0.012, max: 0.4, porta: 0.32, minDur: 0.06, prePlace: 0.035, share: 0.55, subst: 0.18 };

function planShifts(inst, notes, fing, opts) {
  const P = { ...SHIFT, ...(opts.shift || {}) };
  // the last stopped note before k (for the hand's "from")
  for (let k = 0; k < fing.length; k++) fing[k].shiftIn = null;
  for (let k = 1; k < fing.length; k++) {
    const a = fing[k - 1], b = fing[k], na = notes[k - 1], nb = notes[k];
    if (a.pos === b.pos && a.thumb === b.thumb) continue;
    const d = Math.abs(b.pos - a.pos);
    const tArrive = nb.t0 - P.prePlace;
    const room = Math.max(0.04, nb.t0 - na.t0);                                   // the old note (and any rest after it)
    let kind = 'guide', guide = a.f >= 1 && a.f <= 4 ? a.f : null;
    if (nb.restBefore >= 0.15) { kind = 'silent'; guide = null; }
    else if (isSubst(a, b, na, nb)) { kind = 'subst'; guide = null; }
    // the old finger is needed on another string in the new note: it cannot slide as a guide; the hand moves with the
    // fingers lifted ("jump": a quick shift with no finger on the string, timed like a guide shift)
    if (kind === 'guide' && guide && b.chord.some((c) => c.f === guide && c.s !== a.s)) { kind = 'jump'; guide = null; }
    else if (a.f === 0) { kind = 'open'; guide = null; }
    else if (b.f === 0) { kind = 'open'; guide = null; }                          // the hand moves while the open string sounds
    else if (na.group === nb.group && na.dur >= 0.45 && lyrical(na) && na.dyn <= 0.75 && d >= 3) kind = 'portamento';
    let dur = kind === 'portamento' ? P.porta : Math.min(P.max, P.base + P.perSemi * d);
    if (kind === 'subst') dur = Math.min(dur, P.subst);
    if (kind === 'silent') dur = Math.min(Math.max(dur, 0.25), 0.8 * nb.restBefore + P.share * na.dur);
    // Fischer's half of the old note; quick notes leave no half worth keeping, so up to 70 % of a note under 0.2 s
    const share = P.share + (0.7 - P.share) * (1 - sstep((room - 0.2) / 0.3));
    dur = Math.max(P.minDur, Math.min(dur, share * room));
    // the guide finger's place in the new position (the "intermediate note"): its offset in the new frame
    let guideTo = null;
    if (guide) {
      const off = a.off;                                                             // same finger, same frame offset
      guideTo = off != null ? b.pos + off : null;
      if (b.f === a.f && b.s === a.s) guideTo = b.n;
    }
    let t0s = tArrive - dur, t1s = tArrive;
    if (b.f === 0 && a.f !== 0 && nb.restBefore < 0.15) {
      // onto an open string: the old finger lifts on the open note's onset and the hand travels during it, arriving before
      // the next stopped note
      const nx = notes[k + 1];
      t0s = nb.t0 + 0.01;
      t1s = Math.min(nb.t0 + Math.max(0.06, Math.min(dur, 0.8 * nb.dur)), nx ? nx.t0 - P.prePlace : nb.t1);
      if (t1s - t0s < 0.04) { t0s = tArrive - dur; t1s = tArrive; }
    }
    b.shiftIn = { t0: +t0s.toFixed(4), t1: +t1s.toFixed(4), from: a.pos, to: b.pos, fromThumb: a.thumb,
      toThumb: b.thumb, kind, guide, guideString: guide ? a.s : null, guideFrom: guide ? a.n : null, guideTo, dist: d };
  }
}

export function fingeringStats(fing) {
  let shifts = 0, open = 0, ext = 0, thumb = 0, cross = 0;
  const kinds = {};
  for (let k = 0; k < fing.length; k++) {
    const x = fing[k];
    if (x.f === 0) open++;
    if (x.ext === 'fwd' || x.ext === 'back') ext++;
    if (x.thumb) thumb++;
    if (x.shiftIn) { shifts++; kinds[x.shiftIn.kind] = (kinds[x.shiftIn.kind] || 0) + 1; }
    if (k && x.s !== fing[k - 1].s) cross++;
  }
  return { notes: fing.length, shifts, shiftKinds: kinds, open, extensions: ext, thumb, crossings: cross };
}

// Fingering for violin, viola and cello: string, finger and hand position for every note, by dynamic programming (Viterbi
// over the notes), with standard pedagogical rules. Pure (no three.js, no DOM): used by procplay.js at load and by the bake.
//
// Hand position `pos` = semitones above the open string where finger 1 stops in its normal place (violin / viola: half
// position 1, first 2, second 3-4, third 5, fourth 7, fifth 8-9; cello: half 1, first 2, second 3, third 4, fourth 5, ...).
// Fingers relative to finger 1 (semitones), per instrument:
//   violin / viola: 1 = 0 (low 1 = -1, backward extension), 2 = 1 | 2 (low / high 2), 3 = 3 | 4, 4 = 5 (4 low 4, 6 extended)
//   cello (a closed hand spans a minor third): 1-2-3-4 = 0-1-2-3; forward extension 0-2-3-4; backward extension -1-1-2-3
// Costs (all tunable in FINGERING): open strings where idiomatic (cheap on short notes, dear on long expressive ones where a
// stopped note can vibrate; free on the lowest string, which has no alternative); extensions and stretches; high positions a
// little; the capture's string estimate as a prior (so the bow, which plays the captured string, and the left hand agree);
// shifts (dearer in fast passages, cheap on an open string); a finger moving to another note in the same position (only by a
// semitone, e.g. low 2 -> high 2); the same finger across strings in fast notes; string crossings, skipped strings.
//
// solveFingering(kind, notes, opts) -> per note { t0, t1, midi, s, f, pos, ext, n, conf, fallback }
//   notes: [[t0, t1, midi, conf, stringHint], ...]   (procplay_notes.json / score_notes.json format)
//   opts: { captureString(t) -> 0..3 | null, captureFinger(t) -> 0..4 | null, capturePos(t) -> semitone | null,
//           noteConf (below: plausible fallback = capture string + finger), stringPrior (weight), maxPos }
export const OPEN = { violin: [55, 62, 69, 76], viola: [48, 55, 62, 69], cello: [36, 43, 50, 57] };
export const FINGERING = {
  violin: { offs: [[[0, 0], [-1, 0.5]], [[1, 0], [2, 0]], [[3, 0], [4, 0.25]], [[5, 0], [4, 0.35], [6, 0.6]]], maxPos: 12, ext: false },
  viola: { offs: [[[0, 0], [-1, 0.5]], [[1, 0], [2, 0]], [[3, 0], [4, 0.3]], [[5, 0], [4, 0.35], [6, 0.7]]], maxPos: 10, ext: false },
  // cello: [offset per finger] for each hand shape (ext 0 closed, 1 forward, -1 backward) and the shape's cost
  cello: { shapes: [[0, [0, 1, 2, 3], 0], [1, [0, 2, 3, 4], 0.45], [-1, [-1, 1, 2, 3], 0.4]], maxPos: 9, ext: true },
};
export const COST = {
  open: 0.25, openLong: 1.6, pos: 0.06, stringAdj: 0.9, stringFar: 2.6, posPrior: 0.03,
  shift: 1.1, shiftPer: 0.12, shiftFast: 1.6, shiftOpen: 0.3, sameFingerMove: 0.6, sameFingerAcross: 0.35, sameFingerAcrossFast: 0.9,
  cross: 0.12, skip: 0.6, extChange: 0.3, fallbackFree: 0,
};
const sstep = (x) => { x = x < 0 ? 0 : x > 1 ? 1 : x; return x * x * (3 - 2 * x); };

// all (s, f, pos, ext, n) ways to play `midi` (or, for a fallback note, the ways on string s with finger f at any position)
function statesFor(kind, midi, fb, maxPos) {
  const op = OPEN[kind], K = FINGERING[kind], out = [];
  const push = (s, f, pos, ext, n, c) => out.push({ s, f, pos, ext, n, c });
  for (let s = 0; s < 4; s++) {
    if (fb && s !== fb.s) continue;
    const n = fb ? null : midi - op[s];
    if (!fb && (n < 0 || n > maxPos + 6)) continue;
    // open string: the hand stays at some position (the DP chooses it, so shifts can happen on the open string)
    if ((fb ? fb.f === 0 : n === 0)) {
      for (let pos = 1; pos <= Math.min(maxPos, 9); pos++) push(s, 0, pos, 0, 0, 0);
      continue;
    }
    for (let f = 1; f <= 4; f++) {
      if (fb && fb.f !== f) continue;
      if (K.ext) {
        for (const [ext, offs, c] of K.shapes) {
          if (fb) { for (let pos = 1; pos <= maxPos; pos++) if (ext === 0) push(s, f, pos, 0, pos + offs[f - 1], c); continue; }
          const pos = n - offs[f - 1];
          if (pos < 1 || pos > maxPos) continue;
          if (ext !== 0 && pos > 6) continue;              // extensions belong to the lower positions
          push(s, f, pos, ext, n, c);
        }
      } else {
        if (fb) { const o = [0, 2, 3, 5][f - 1]; for (let pos = 1; pos <= maxPos; pos++) push(s, f, pos, 0, pos + o, 0); continue; }
        for (const [o, c] of K.offs[f - 1]) {
          const pos = n - o;
          if (pos < 1 || pos > maxPos) continue;
          push(s, f, pos, 0, n, c);
        }
      }
    }
  }
  return out;
}

export function solveFingering(kind, notes, opts = {}) {
  const op = OPEN[kind]; if (!op || !notes?.length) return [];
  const C = { ...COST, ...(opts.cost || {}) };
  const maxPos = opts.maxPos || FINGERING[kind].maxPos;
  const noteConf = opts.noteConf ?? 0.35, sp = opts.stringPrior ?? 1;
  const capS = opts.captureString || (() => null), capF = opts.captureFinger || (() => null), capP = opts.capturePos || (() => null);
  // monophonic line: simultaneous notes (a chord in a score) -> the highest is the fingered melody note, the others are
  // given the neighbouring lower strings afterwards
  const sorted = notes.map((n, i) => ({ t0: +n[0], t1: +n[1], midi: n[2] | 0, conf: n[3] ?? 1, hint: n[4] ?? -1, i })).sort((a, b) => a.t0 - b.t0 || b.midi - a.midi);
  const line = [], chordOf = [];
  for (const n of sorted) {
    const last = line[line.length - 1];
    if (last && Math.abs(n.t0 - last.t0) < 0.012) { chordOf.push([line.length - 1, n]); continue; }
    line.push(n);
  }
  const N = line.length;
  const S = [], cost = [], back = [];
  for (let k = 0; k < N; k++) {
    const nt = line[k], tm = 0.5 * (nt.t0 + nt.t1), dur = nt.t1 - nt.t0;
    const cs = capS(tm), cf = capF(tm), cp = capP(tm);
    let fb = null;
    if (nt.conf < noteConf && cs !== null && cf !== null) fb = { s: cs, f: cf };
    let st = statesFor(kind, nt.midi, fb, maxPos);
    if (!st.length) { fb = { s: cs ?? 1, f: 0 }; st = statesFor(kind, 0, fb, maxPos); }   // unplayable reading: open string
    for (const x of st) {
      let c = x.c;
      if (x.f === 0) c += fb ? 0 : (x.s === 0 ? 0 : C.open + C.openLong * sstep((dur - 0.35) / 0.4));
      c += C.pos * Math.max(0, x.pos - 2);
      if (cs !== null) { const d = Math.abs(x.s - cs); c += sp * (d === 0 ? 0 : d === 1 ? C.stringAdj : C.stringFar); }
      if (nt.hint >= 0 && nt.hint !== cs) c += 0.3 * sp * Math.min(Math.abs(x.s - nt.hint), 2);
      if (cp !== null) c += C.posPrior * Math.abs(x.pos - cp);
      x.c = c; x.fb = !!fb;
    }
    S.push(st);
    const ck = new Float64Array(st.length), bk = new Int32Array(st.length).fill(-1);
    if (k === 0) for (let j = 0; j < st.length; j++) ck[j] = st[j].c;
    else {
      const pv = line[k - 1], dt = Math.max(nt.t0 - pv.t0, 0.02), Pst = S[k - 1], Pc = cost[k - 1];
      const fast = sstep((0.25 - dt) / 0.25), gap = nt.t0 - pv.t1 > 0.35;          // a rest between: shifting is free-ish
      for (let j = 0; j < st.length; j++) {
        const x = st[j]; let best = 1e18, bi = 0;
        for (let i = 0; i < Pst.length; i++) {
          const y = Pst[i]; let c = Pc[i];
          if (x.pos !== y.pos) {
            const dp = Math.abs(x.pos - y.pos);
            if (gap) c += 0.2 + 0.03 * dp;
            else if (x.f === 0 || y.f === 0) c += C.shiftOpen + 0.05 * dp;
            else c += C.shift + C.shiftPer * dp + C.shiftFast * fast;
          } else if (x.f > 0 && x.f === y.f) {
            if (x.s === y.s && x.n !== y.n) c += Math.abs(x.n - y.n) === 1 ? C.sameFingerMove : 3;
            else if (x.s !== y.s) c += C.sameFingerAcross + C.sameFingerAcrossFast * fast;
          }
          if (x.s !== y.s) { const ds = Math.abs(x.s - y.s); c += C.cross * ds * (1 + fast) + C.skip * Math.max(0, ds - 1); }
          if (x.ext !== y.ext) c += C.extChange;
          if (c < best) { best = c; bi = i; }
        }
        ck[j] = best + x.c; bk[j] = bi;
      }
    }
    cost.push(ck); back.push(bk);
  }
  // backtrack
  const pick = new Int32Array(N);
  { let j = 0, b = 1e18; const c = cost[N - 1]; for (let i = 0; i < c.length; i++) if (c[i] < b) { b = c[i]; j = i; } pick[N - 1] = j; }
  for (let k = N - 1; k > 0; k--) pick[k - 1] = back[k][pick[k]];
  const out = [];
  for (let k = 0; k < N; k++) {
    const x = S[k][pick[k]], nt = line[k];
    out.push({ t0: nt.t0, t1: nt.t1, midi: x.fb ? op[x.s] + x.n : nt.midi, s: x.s, f: x.f, pos: x.pos, ext: x.ext, n: x.n, conf: nt.conf, fallback: x.fb, chord: null });
  }
  // chord notes: the next lower string(s) in the same position, a free finger (or open)
  const offs = (f, ext) => (kind === 'cello' ? FINGERING.cello.shapes.find((s) => s[0] === ext)[1][f - 1] : [0, 2, 3, 5][f - 1]);
  for (const [k, n] of chordOf) {
    const m = out[k], s = m.s - 1 - (m.chord ? m.chord.length : 0);
    if (s < 0) continue;
    const nn = n.midi - op[s];
    let f = 0;
    if (nn !== 0) { for (let g = 1; g <= 4; g++) if (g !== m.f && Math.abs(m.pos + offs(g, m.ext) - nn) <= (kind === 'cello' ? 0 : 1)) { f = g; break; } if (!f) continue; }
    (m.chord ||= []).push({ midi: n.midi, s, f, n: nn });
  }
  return out;
}

// summary numbers of a fingering (for the metrics)
export function fingeringStats(fing) {
  let shifts = 0, opens = 0, ext = 0, fb = 0, cross = 0;
  for (let k = 0; k < fing.length; k++) {
    const x = fing[k]; if (x.f === 0) opens++; if (x.ext) ext++; if (x.fallback) fb++;
    if (k && x.pos !== fing[k - 1].pos && (x.f > 0 || fing[k - 1].f > 0)) shifts++;
    if (k && x.s !== fing[k - 1].s) cross++;
  }
  const posHist = {}; for (const x of fing) posHist[x.pos] = (posHist[x.pos] || 0) + 1;
  return { notes: fing.length, shifts, open: opens, extensions: ext, fallback: fb, crossings: cross, positions: posHist };
}

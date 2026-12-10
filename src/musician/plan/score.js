// Score input -> the brain's note list (docs/MUSICIAN.md "Score input"). Pure.
//
// Adds what every planner needs to see as a musician does when reading the part:
//  * dyn as a number 0..1 (ppp .05, pp .15, p .3, mp .45, mf .6, f .75, ff .9, fff 1);
//  * metre: beat number and how strong the beat is (downbeat 1, half-bar .6, other beats .35, off-beat 0) from the score's
//    tempo, `meter` ([beats, unit], default 4/4) and `offset` (time of the first downbeat, default 0); a note may carry
//    `beat` to override;
//  * rests before / after each note, phrase starts and ends (a rest of >= 0.3 s, or a long note followed by a rest);
//  * slur groups: consecutive notes with the same `slur` id are played in one bow stroke;
//  * double stops: `double: [midi, ...]` are the other notes of the chord (the main note `midi` is the top voice unless
//    the double notes are higher; we always keep the notes sorted low -> high in `chord`).

export const DYN = { ppp: 0.05, pp: 0.15, p: 0.3, mp: 0.45, mf: 0.6, f: 0.75, ff: 0.9, fff: 1 };
export const ARTICS = ['detache', 'legato', 'staccato', 'spiccato', 'sautille', 'martele', 'accent', 'tenuto'];

export function dynValue(d) {
  if (typeof d === 'number' && Number.isFinite(d)) return Math.min(1, Math.max(0, d));
  if (typeof d === 'string' && d in DYN) return DYN[d];
  return DYN.mf;
}

export function readPlayer(score, playerName) {
  const players = score.players || {};
  const name = playerName ?? Object.keys(players)[0];
  const p = players[name];
  if (!p) throw new Error(`no player ${playerName} in score`);
  const tempo = score.tempo || 60;
  const meter = score.meter || [4, 4];
  const offset = score.offset || 0;
  const beatDur = (60 / tempo) * (4 / meter[1]);
  const raw = (p.notes || []).map((n, i) => ({ ...n, src: i })).sort((a, b) => a.t0 - b.t0 || a.midi - b.midi);
  const notes = [];
  for (const n of raw) {
    const t0 = +n.t0, t1 = +n.t1;
    if (!(t1 > t0)) throw new Error(`note ${n.src}: t1 must be after t0`);
    const chord = [n.midi, ...(n.double || [])].map((m) => m | 0).sort((a, b) => a - b);
    const beatPos = n.beat ?? (t0 - offset) / beatDur;
    const inBar = ((beatPos % meter[0]) + meter[0]) % meter[0];
    const near = (x, k) => Math.abs(x - k) < 0.04;
    let strength = 0;
    if (near(inBar, 0) || near(inBar, meter[0])) strength = 1;
    else if (meter[0] % 2 === 0 && near(inBar, meter[0] / 2)) strength = 0.6;
    else if (near(inBar, Math.round(inBar))) strength = 0.35;
    notes.push({
      i: notes.length, src: n.src, t0, t1, dur: t1 - t0,
      midi: chord[chord.length - 1], chord, double: chord.length > 1,
      dyn: dynValue(n.dyn), artic: ARTICS.includes(n.artic) ? n.artic : (n.slur != null ? 'legato' : 'detache'),
      slur: n.slur ?? null, bowHint: n.bow === 'down' ? 1 : n.bow === 'up' ? -1 : 0,
      fingerHint: Number.isInteger(n.finger) ? n.finger : null,
      stringHint: n.string ?? null, beat: beatPos, strength,
      vibrato: n.vibrato ?? null,          // optional override: true / false / 0..1 (width share)
    });
  }
  // rests and phrases
  for (let k = 0; k < notes.length; k++) {
    const a = notes[k], prev = notes[k - 1], next = notes[k + 1];
    a.restBefore = prev ? Math.max(0, a.t0 - prev.t1) : Infinity;
    a.restAfter = next ? Math.max(0, next.t0 - a.t1) : Infinity;
    a.ioi = next ? next.t0 - a.t0 : a.dur;
    a.phraseStart = a.restBefore >= 0.3;
    a.phraseEnd = a.restAfter >= 0.3;
  }
  // slur groups: consecutive notes sharing an id and touching (a rest breaks a slur)
  let g = -1;
  for (let k = 0; k < notes.length; k++) {
    const a = notes[k], prev = notes[k - 1];
    const cont = prev && a.slur != null && prev.slur === a.slur && a.restBefore < 0.12;
    if (!cont) g++;
    a.group = g;
  }
  const duration = notes.length ? notes[notes.length - 1].t1 : 0;
  return { name, kind: p.instrument, tempo, meter, offset, beatDur, notes, duration, end: score.end ?? duration };
}

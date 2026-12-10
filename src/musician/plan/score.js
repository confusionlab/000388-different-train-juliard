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
//    the double notes are higher; we always keep the notes sorted low -> high in `chord`);
//  * round 2 (the real score, tools/musician/score_import.py): `dynEnd` (a hairpin inside the note: the dynamic at its
//    end), `accent` (an accent on top of another articulation, sf / sfz), `attack: "fp"`, `pizz` (true | "snap"),
//    `harmonic` ({ kind: natural | artificial, touch, partial, base }), `trill` ({ upper: midi }), `tremolo`, `sp`
//    ("pont" | "tasto"), `fermata`, `grace`, and the metre per note (`bar`, `inBar` = beats from the barline in the
//    metre's unit, `barBeats`, `beatUnit`, `beatSec`) which replaces the constant-tempo beat grid when present.
//    Pizzicato notes are never in a slur (the bow is not on the string).

export const DYN = { ppp: 0.05, pp: 0.15, p: 0.3, mp: 0.45, mf: 0.6, f: 0.75, ff: 0.9, fff: 1 };
export const ARTICS = ['detache', 'legato', 'staccato', 'spiccato', 'sautille', 'martele', 'accent', 'tenuto', 'marcato', 'portato'];

// Beat strength from the position in the bar. Simple metres: downbeat 1, the middle of an even bar .6, other beats .35,
// off-beats 0. Compound metres (6/8, 9/8, 12/8): the beat is the dotted quarter (3 eighths). Other x/8 metres (5/8, 7/8):
// every eighth a weak beat (.2), the downbeat 1.
export function beatStrength(inBar, barBeats, unit = 4) {
  const near = (x, k) => Math.abs(x - k) < 0.04;
  if (near(inBar, 0) || near(inBar, barBeats)) return 1;
  if (unit === 8 && barBeats % 3 === 0 && barBeats > 3) {
    const g = inBar / 3;
    if (!near(g, Math.round(g))) return 0;
    return barBeats === 12 && near(g, 2) ? 0.6 : barBeats === 6 ? 0.6 : 0.35;
  }
  if (unit === 8 && !near(inBar, Math.round(inBar))) return 0;
  if (unit === 8 && barBeats % 2 === 1) return 0.2;
  if (barBeats % 2 === 0 && near(inBar, barBeats / 2)) return 0.6;
  if (near(inBar, Math.round(inBar))) return 0.35;
  return 0;
}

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
    const hasBar = Number.isFinite(n.inBar) && Number.isFinite(n.barBeats);
    const inBar = hasBar ? n.inBar : ((beatPos % meter[0]) + meter[0]) % meter[0];
    const barBeats = hasBar ? n.barBeats : meter[0], beatUnit = hasBar ? n.beatUnit || 4 : meter[1];
    const strength = beatStrength(inBar, barBeats, beatUnit);
    const pizz = n.pizz ? (n.pizz === 'snap' ? 'snap' : true) : false;
    notes.push({
      i: notes.length, src: n.src, t0, t1, dur: t1 - t0,
      midi: chord[chord.length - 1], chord, double: chord.length > 1,
      dyn: dynValue(n.dyn), artic: pizz ? 'pizz' : ARTICS.includes(n.artic) ? n.artic : (n.slur != null ? 'legato' : 'detache'),
      dynEnd: n.dynEnd != null ? dynValue(n.dynEnd) : null, accent: !!n.accent, attack: n.attack ?? null, pizz,
      harmonic: n.harmonic ?? null, trill: n.trill && Number.isFinite(n.trill.upper) ? { upper: n.trill.upper | 0 } : null,
      tremolo: !!n.tremolo, spHint: n.sp === 'pont' || n.sp === 'tasto' ? n.sp : null, fermata: !!n.fermata, grace: !!n.grace,
      bar: n.bar ?? null, inBar, barBeats, beatUnit, beatSec: n.beatSec ?? (Number.isFinite(n.beatUnit) ? beatDur * (meter[1] / n.beatUnit) : beatDur),
      slur: pizz ? null : n.slur ?? null, bowHint: n.bow === 'down' ? 1 : n.bow === 'up' ? -1 : 0,
      fingerHint: Number.isInteger(n.finger) ? n.finger : null,
      stringHint: n.string ?? null, beat: beatPos, strength,
      vibrato: n.vibrato ?? null,          // optional override: true / false / 0..1 (width share)
      bowU: Array.isArray(n.bowU) && n.bowU.length === 2 && n.bowU.every(Number.isFinite) ? n.bowU : null,   // optional: [u0, u1] where a recording played this stroke (bowing.js BOW_U_HINT)
      dynMean: null,
    });
  }
  for (const a of notes) a.dynMean = a.dynEnd != null ? 0.5 * (a.dyn + a.dynEnd) : a.dyn;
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

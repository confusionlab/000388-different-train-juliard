// The carriage performance (the 56.7 s segment, 94.0-150.7 s of the take) as a musician score (docs/MUSICIAN.md "Score input"),
// timed to what the footage shows. Two modes:
//
//   node tools/musician/perf/score_from_capture.mjs [--out T:/unreal/musician/integration/score/carriage_transcribed.json]
//        transcription mode: the notes of the transcription (public/train/quartet3d/procplay_notes.json, one note per captured bow
//        stroke) + the captured events (procplay.json: bow changes and the place on the hair, string, stopping finger, hand
//        position, dynamics per stroke, rests).
//   node tools/musician/perf/score_from_capture.mjs --score <aligned score.json> [--out ...]
//        hint mode, for the real score later: a score from tools/musician/score_import.py ... --align (already fitted to the
//        captured bow changes) gets the capture's bow directions and string hints wherever a note starts on a captured bow change
//        (within 60 ms, the importer's snap window); notes, rhythm, dynamics and markings stay the score's.
//
// Time base: SEGMENT seconds (t = 0 at 94.0 s of the take = frame 0 of the scene's 1700 frames; frame k is at k * 1001 / 30000 s,
// the sequences' 29.97 clock). The events and the transcription are already in segment seconds.
//
// What becomes a hint (the brain takes them as strong preferences, docs/MUSICIAN.md "The brain"):
//  * every captured stroke is a slur group (one note per stroke in the transcription; strokes the transcription split into
//    shorter units share a slur id), its direction from the captured place on the hair (u growing = down-bow) -> `bow`;
//  * the captured string -> `string` only for confident notes, where the note is playable there from the captured hand position
//    and in the neck positions (<= 7 semitones above the open string): the capture's string estimate is noisy, and the cello's
//    captured hand position (7.5-8.5) would put G3 into thumb position;
//  * dynamics per stroke (bow speed against the player's own spread and the mix's loudness, 0..1) -> `dyn` p..f;
//  * entries / rests: the notes' gaps (runs of the capture).
// Low-confidence notes (transcription confidence < 0.35, as procplay's noteConf): the transcribed pitch if it is in the passage's
// pitch set (else the nearest pitch of the set), with NO string hint, so the brain fingers it plausibly (`src` "transcription_low"
// / "snapped"; the rest "transcription"). Every note carries `conf` and the captured `bowU` [u0, u1] (informational; the brain
// plans its own bow distribution).
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const argv = process.argv.slice(2);
const opt = (k, d = null) => { const i = argv.indexOf(k); return i >= 0 ? argv[i + 1] : d; };
const REPO = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../../..');
const notesPath = opt('--notes', path.join(REPO, 'public/train/quartet3d/procplay_notes.json'));
const eventsPath = opt('--events', path.join(REPO, 'public/train/quartet3d/procplay.json'));
const scoreIn = opt('--score');
const out = opt('--out', scoreIn ? scoreIn.replace(/\.json$/, '_hinted.json') : 'T:/unreal/musician/integration/score/carriage_transcribed.json');
const CONF = +opt('--conf', 0.35);
const SNAP = +opt('--snap', 0.06);

const OPEN = { violin: [55, 62, 69, 76], viola: [48, 55, 62, 69], cello: [36, 43, 50, 57] };
const NAMES = { violin: ['G', 'D', 'A', 'E'], viola: ['C', 'G', 'D', 'A'], cello: ['C', 'G', 'D', 'A'] };
// the stopping finger's semitones above finger 1's place (procplay_fingering.js frames: violin / viola 0 1|2 3|4 5; cello closed 0-1-2-3)
const REACH = { violin: [-1, 6], viola: [-1, 6], cello: [-1, 4] };   // semitones around finger 1's place the hand reaches without a shift

const ev = JSON.parse(fs.readFileSync(eventsPath, 'utf8'));
const stepAt = (steps, t, d = 0) => { let v = d; for (const [ts, x] of steps) { if (ts <= t + 1e-6) v = x; else break; } return v; };

function captured(name) {
  const e = ev.players[name];
  const turns = [];                         // every captured stroke: { t0, t1, u0, u1, dir, run }
  e.turns.forEach((run, ri) => { for (let i = 1; i < run.length; i++) { const [ta, ua] = run[i - 1], [tb, ub] = run[i]; turns.push({ t0: ta, t1: tb, u0: ua, u1: ub, dir: ub >= ua ? 'down' : 'up', run: ri }); } });
  return { e, turns, kind: e.kind === 'cello' ? 'cello' : e.kind };
}
const strokeAt = (turns, t) => turns.find((s) => Math.abs(s.t0 - t) <= SNAP) || null;
const inStroke = (turns, t) => turns.find((s) => t >= s.t0 - 1e-6 && t < s.t1 - 1e-6) || null;
const playable = (kind, s, midi, pos) => {
  const semis = midi - OPEN[kind][s];
  if (semis < 0) return false;
  if (semis === 0) return true;                       // the open string
  return semis >= pos + REACH[kind][0] && semis <= pos + REACH[kind][1];
};

const players = {};
const report = {};
if (!scoreIn) {
  const tn = JSON.parse(fs.readFileSync(notesPath, 'utf8'));
  for (const [name, pn] of Object.entries(tn.players)) {
    const { e, turns, kind } = captured(name);
    // the passage's pitch set: pitch classes weighted by confidence x duration, the strongest covering 92 % of the weight
    const wpc = {};
    for (const n of pn.notes) wpc[n[2] % 12] = (wpc[n[2] % 12] || 0) + n[3] * (n[1] - n[0]);
    const tot = Object.values(wpc).reduce((a, b) => a + b, 0), pitchSet = new Set();
    for (let acc = 0, ord = Object.entries(wpc).sort((a, b) => b[1] - a[1]), k = 0; k < ord.length && acc < 0.92 * tot; k++) { pitchSet.add(+ord[k][0]); acc += ord[k][1]; }
    const snapPc = (m) => { for (let d = 0; d <= 6; d++) for (const s of [m - d, m + d]) if (s >= OPEN[kind][0] && pitchSet.has(((s % 12) + 12) % 12)) return s; return m; };
    const notes = [];
    let slur = 0, nCap = 0, nHint = 0, nKeep = 0;
    pn.notes.forEach((n, i) => {
      const [t0, t1, midi0, conf, sCap] = n;
      const st = strokeAt(turns, t0) || inStroke(turns, t0);
      const onChange = !!strokeAt(turns, t0);
      const s = Math.max(0, Math.min(3, Number.isFinite(sCap) ? sCap : stepAt(e.strings, t0 + 0.01, 0)));
      const pos = stepAt(e.pos, t0 + 0.01, 2);
      // low confidence: the transcribed pitch if it belongs to the passage's pitch set (the transcription's HMM already pulls it
      // towards the repeated figure), else the nearest pitch of the set; no string hint, so the brain fingers it plausibly
      let midi = midi0, src = 'transcription';
      if (conf < CONF) {
        midi = snapPc(midi0);
        if (midi === midi0) { src = 'transcription_low'; nKeep++; } else { src = 'snapped'; nCap++; }
      }
      if (onChange || !notes.length) slur++;
      const note = { t0: +t0.toFixed(4), t1: +t1.toFixed(4), midi, dyn: +(0.2 + 0.6 * (e.dyn[i] ?? 0.4)).toFixed(3), artic: 'detache',
        slur: null, bow: st ? st.dir : null, string: null, conf: +conf.toFixed(3), src, slurId: slur };
      if (conf >= CONF && playable(kind, s, midi, pos) && midi - OPEN[kind][s] <= 7) { note.string = NAMES[kind][s]; nHint++; }
      if (st) note.bowU = [+st.u0.toFixed(3), +st.u1.toFixed(3)];
      notes.push(note);
    });
    // slur ids only where a stroke holds several notes (the rest are separate strokes: slur null)
    const count = {};
    for (const n of notes) count[n.slurId] = (count[n.slurId] || 0) + 1;
    for (const n of notes) { if (count[n.slurId] > 1) { n.slur = `s${n.slurId}`; n.artic = 'legato'; } delete n.slurId; }
    players[name] = { instrument: kind, notes, rests: e.rests, posture: { restMin: 1e6 } };
    report[name] = { notes: notes.length, strokes: turns.length, low_conf: pn.notes.filter((n) => n[3] < CONF).length, snapped_to_set: nCap, pitch_set: [...pitchSet].sort((a, b) => a - b),
      low_conf_kept: nKeep, string_hints: nHint, slurred_notes: notes.filter((n) => n.slur).length,
      down: notes.filter((n) => n.bow === 'down').length, up: notes.filter((n) => n.bow === 'up').length };
  }
} else {
  const sc = JSON.parse(fs.readFileSync(scoreIn, 'utf8'));
  for (const [name, p] of Object.entries(sc.players)) {
    if (!ev.players[name]) { players[name] = p; continue; }
    const { e, turns } = captured(name);
    const kind = p.instrument;
    let nb = 0, ns = 0;
    const notes = p.notes.map((n) => {
      const q = { ...n };
      const st = strokeAt(turns, n.t0);
      if (st && q.bow == null) { q.bow = st.dir; q.bowU = [st.u0, st.u1]; nb++; }
      const s = Math.max(0, Math.min(3, stepAt(e.strings, n.t0 + 0.01, 0))), pos = stepAt(e.pos, n.t0 + 0.01, 2);
      if (q.string == null && st && playable(kind, s, n.midi, pos)) { q.string = NAMES[kind][s]; ns++; }
      return q;
    });
    players[name] = { ...p, notes, posture: p.posture || { restMin: 1e6 } };
    report[name] = { notes: notes.length, bow_hints: nb, string_hints: ns };
  }
  Object.assign(players, Object.fromEntries(Object.entries(sc.players).filter(([k]) => !players[k])));
}

const score = {
  title: 'Different Trains, carriage segment (94.0-150.7 s of 287_0880)', source: scoreIn ? `${scoreIn} + capture hints` : 'transcription + capture',
  time_base: 'segment seconds; frame k = k * 1001 / 30000 s', tempo: 107, meter: [4, 4], offset: 0, end: ev.duration,
  // the footage: violins and viola keep the instrument up through every rest (posture.restMin per player), as procplay did
  audio: 'T:/unreal/metahuman/src/audio/quartet.wav',
  players, report,
};
fs.mkdirSync(path.dirname(out), { recursive: true });
fs.writeFileSync(out, JSON.stringify(score, null, 1));
console.log('wrote', out);
console.log(JSON.stringify(report, null, 1));

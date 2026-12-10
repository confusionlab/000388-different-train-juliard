// The brain: score -> plan (every note resolved: string, finger, position, shift, bow direction / segment, sounding point,
// force, posture). Pure; JSON in / JSON out. See docs/MUSICIAN.md "The brain".
import { instrumentFor } from './instrument.js';
import { readPlayer } from './score.js';
import { planFingering, fingeringStats } from './fingering.js';
import { planBowing, bowingStats } from './bowing.js';
import { planPosture } from './posture.js';
import { planContact, contactStats } from './contact.js';

export const PLAN_VERSION = 3;   // 3: notes[].left.contact (finger contact style)

// planPlayer(score, playerName?, { spec, bowSpec, cost, shift, posture }) -> plan
export function planPlayer(score, playerName, opts = {}) {
  const P = readPlayer(score, playerName);
  const inst = instrumentFor(P.kind, opts.spec || null, opts.bowSpec || null);
  const fing = planFingering(inst, P.notes, opts);
  planContact(inst, P.notes, fing);                // round 3: per finger contact style (left.contact)
  const bow = planBowing(inst, P.notes, fing, opts);
  const end = Math.max(P.end, P.duration + 2.5);
  // per-player posture parameters may come from the score (players.<name>.posture, e.g. { restMin: 1e6 }: the instrument stays up
  // through every rest, as in the carriage footage); explicit opts win
  const scorePosture = score.players?.[P.name]?.posture;
  const posture = planPosture(P.kind, P.notes, end, scorePosture ? { ...opts, posture: { ...scorePosture, ...(opts.posture || {}) } } : opts);
  const notes = P.notes.map((nt, k) => ({
    i: k, t0: nt.t0, t1: nt.t1, dur: nt.dur, midi: nt.midi, chord: nt.chord, dyn: nt.dyn, artic: nt.art, slur: nt.slur,
    group: nt.group, strength: nt.strength, beat: +nt.beat.toFixed(3), ioi: nt.ioi, restBefore: nt.restBefore,
    restAfter: nt.restAfter, phraseStart: nt.phraseStart, phraseEnd: nt.phraseEnd, vibrato: nt.vibrato,
    dynEnd: nt.dynEnd, accent: nt.accent, attack: nt.attack, pizz: nt.pizz, harmonic: nt.harmonic, trill: nt.trill,
    tremolo: nt.tremolo, spHint: nt.spHint, fermata: nt.fermata, grace: nt.grace, bar: nt.bar, art: nt.art,
    left: fing[k], bow: bow.notes[k],
  }));
  return {
    version: PLAN_VERSION, player: P.name, kind: P.kind, tempo: P.tempo, meter: P.meter, end,
    instrument: inst, notes, strokes: bow.strokes, posture,
    stats: { fingering: fingeringStats(fing), bowing: bowingStats(bow), contact: contactStats(fing) },
  };
}

export function planScore(score, opts = {}) {
  const out = {};
  for (const name of Object.keys(score.players || {})) out[name] = planPlayer(score, name, opts[name] || opts);
  return out;
}

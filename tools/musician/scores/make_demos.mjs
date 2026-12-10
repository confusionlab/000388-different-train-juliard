// Writes the demo scores (cello_demo.json, violin_demo.json): what a teacher would play to show off the hands.
//   node tools/musician/scores/make_demos.mjs
// Notes are written in beats (name, beats, options); times are derived from the tempo. Every passage says what it shows.
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const here = path.dirname(fileURLToPath(import.meta.url));
const NAMES = { C: 0, D: 2, E: 4, F: 5, G: 7, A: 9, B: 11 };
export function midi(name) {
  const m = /^([A-G])([#b]*)(-?\d)$/.exec(name);
  if (!m) throw new Error(`bad note ${name}`);
  let v = NAMES[m[1]] + 12 * (+m[3] + 1);
  for (const c of m[2]) v += c === '#' ? 1 : -1;
  return v;
}

class Part {
  constructor(tempo) { this.beat = 60 / tempo; this.b = 0; this.notes = []; this.slur = 0; this.sections = []; }
  section(name, what) { this.sections.push({ name, what, t0: +(this.b * this.beat).toFixed(4) }); return this; }
  rest(beats) { this.b += beats; return this; }
  // items: [name | [names] (double stop), beats, { dyn, artic, bow, finger, string, slur: true (continue current), sounding: share }]
  play(items, common = {}) {
    for (const it of items) {
      const [nm, beats, o0] = it;
      const o = { ...common, ...(o0 || {}) };
      const names = Array.isArray(nm) ? nm : [nm];
      const ms = names.map(midi).sort((a, b) => a - b);
      const t0 = this.b * this.beat, dur = beats * this.beat * (o.sounding ?? 1);
      const n = { t0: +t0.toFixed(4), t1: +(t0 + dur).toFixed(4), midi: ms[ms.length - 1], dyn: o.dyn ?? 'mf' };
      if (ms.length > 1) n.double = ms.slice(0, -1);
      if (o.artic) n.artic = o.artic;
      if (o.slur != null) n.slur = o.slur;
      if (o.bow) n.bow = o.bow;
      if (o.finger != null) n.finger = o.finger;
      if (o.string) n.string = o.string;
      if (o.vibrato != null) n.vibrato = o.vibrato;
      for (const k of ['dynEnd', 'pizz', 'harmonic', 'trill', 'sp', 'accent', 'attack', 'tremolo']) if (o[k] != null) n[k] = o[k];
      this.notes.push(n);
      this.b += beats;
    }
    return this;
  }
  // slur groups of `size` notes
  slurred(items, size, common = {}) {
    for (let i = 0; i < items.length; i += size) { this.slur++; this.play(items.slice(i, i + size), { ...common, slur: this.slur }); }
    return this;
  }
  repeat(items, times, common = {}) { for (let r = 0; r < times; r++) this.play(items, common); return this; }
}

function cello() {
  const tempo = 72, P = new Part(tempo);
  P.rest(2);   // 1.7 s: the cellist is in ready position and sets the bow
  // 1. two-octave D major scale, slurred in pairs (legato), mf -> f: shifts through the positions into thumb position at
  //    the top (D5 on the A string), long vibrated top note; then down in one-bow groups of four
  P.section('scale', 'two-octave D major scale in slurred pairs: shifts through first to seventh position and into thumb position, vibrato on the top D');
  const up = ['D3', 'E3', 'F#3', 'G3', 'A3', 'B3', 'C#4', 'D4', 'E4', 'F#4', 'G4', 'A4', 'B4', 'C#5'];
  P.slurred(up.map((n) => [n, 0.5, { dyn: 'mf' }]), 2);
  P.play([['D5', 2, { dyn: 'f', artic: 'tenuto' }]]);
  P.slurred(['C#5', 'B4', 'A4', 'G4', 'F#4', 'E4', 'D4', 'C#4', 'B3', 'A3', 'G3', 'F#3'].map((n) => [n, 0.25, { dyn: 'mf' }]), 4);
  P.play([['E3', 0.5, { dyn: 'mf', slur: ++P.slur }], ['D3', 1.5, { dyn: 'mf', slur: P.slur }]]);
  P.rest(1);
  // 2. G major arpeggios across all four strings, detache eighths, f: string crossings with the bow arm's level
  P.section('arpeggio', 'G major arpeggio over four strings in detache eighths: string crossings, the left hand in one position');
  const arp = ['G2', 'B2', 'D3', 'G3', 'B3', 'D4', 'G4', 'D4', 'B3', 'G3', 'D3', 'B2'];
  P.play(arp.map((n) => [n, 0.5, { dyn: 'f', artic: 'detache' }]));
  P.play([['G2', 1, { dyn: 'f', artic: 'detache' }]]);
  P.rest(1);
  // 3. a lyrical melody, p rising to mf and back: long bows, vibrato, an expressive shift; mostly on the A and D strings
  P.section('melody', 'lyrical melody with long bows and vibrato, p - mf - p, an expressive slurred shift');
  P.play([
    ['A3', 1, { dyn: 'p', artic: 'tenuto' }],
    ['D4', 2, { dyn: 'p', artic: 'tenuto' }], ['F#4', 1, { dyn: 'mp', artic: 'tenuto' }],
    ['E4', 3, { dyn: 'mp', artic: 'tenuto' }], ['D4', 1, { dyn: 'mp', artic: 'tenuto' }],
  ]);
  P.slur++; P.play([['C#4', 1, { dyn: 'mf', slur: P.slur }], ['A4', 2, { dyn: 'mf', slur: P.slur }]]);
  P.play([['G4', 1, { dyn: 'mf', artic: 'tenuto' }], ['F#4', 2, { dyn: 'mp', artic: 'tenuto' }], ['E4', 1, { dyn: 'mp', artic: 'tenuto' }]]);
  P.play([['D4', 4, { dyn: 'p', artic: 'tenuto' }]]);
  P.rest(1);
  // 4. detache sixteenths (a running figure in first position), then the same slurred in fours
  P.section('detache', 'fast detache sixteenths in the middle of the bow, then the same slurred four to a bow');
  const run = ['D3', 'E3', 'F#3', 'G3', 'A3', 'G3', 'F#3', 'E3'];
  P.play([...run, ...run].map((n) => [n, 0.25, { dyn: 'mf', artic: 'detache' }]));
  P.slurred([...run, ...run].map((n) => [n, 0.25, { dyn: 'mp' }]), 4);
  // 5. spiccato sixteenths near the balance point, crossing D and A strings
  P.section('spiccato', 'spiccato sixteenths near the balance point, off the string');
  const sp = ['A3', 'F#3', 'D3', 'F#3', 'A3', 'D4', 'A3', 'F#3'];
  P.play([...sp, ...sp].map((n) => [n, 0.25, { dyn: 'mf', artic: 'spiccato' }]));
  P.rest(1);
  // 6. Different Trains style: a repeated motor figure (original), detache eighths, pp growing to f
  P.section('reich', 'repeated motor figure in the manner of Different Trains (original): pp to f over four repeats');
  const fig = ['C3', 'G3', 'Eb3', 'G3'];
  ['pp', 'p', 'mf', 'f'].forEach((d) => P.play(fig.map((n) => [n, 0.5, { dyn: d, artic: 'detache' }])));
  P.rest(1);
  // 7. accents and martele, ff, and a final double stop (D and A strings, open A) with a down-bow
  P.section('accents', 'martele quarters and accents, ff; final double stop D3 + A3 on a down-bow');
  P.play([['D3', 1, { dyn: 'ff', artic: 'martele' }], ['F#3', 1, { dyn: 'ff', artic: 'martele' }], ['A3', 1, { dyn: 'ff', artic: 'martele' }],
    ['D4', 1, { dyn: 'ff', artic: 'accent' }]]);
  P.play([[['D3', 'A3'], 3, { dyn: 'ff', artic: 'accent', bow: 'down' }]]);
  return { tempo, P };
}

function violin() {
  const tempo = 80, P = new Part(tempo);
  P.rest(2);   // 1.5 s: the violin is up, bow set
  // 1. three-octave G major scale in slurred pairs: first position, then shifts up the E string into high position; the
  //    top G6 long with vibrato; down again in slurred fours
  P.section('scale', 'three-octave G major scale in slurred pairs: first position, shifts up the E string into seventh position and above, vibrato on the top G');
  const up = ['G3', 'A3', 'B3', 'C4', 'D4', 'E4', 'F#4', 'G4', 'A4', 'B4', 'C5', 'D5', 'E5', 'F#5', 'G5', 'A5', 'B5', 'C6', 'D6', 'E6', 'F#6', 'G6'];
  P.slurred(up.map((n) => [n, 0.5, { dyn: 'mf' }]), 2);
  P.play([['G6', 2, { dyn: 'f', artic: 'tenuto' }]]);
  P.slurred(['F#6', 'E6', 'D6', 'C6', 'B5', 'A5', 'G5', 'F#5', 'E5', 'D5', 'C5', 'B4', 'A4', 'G4', 'F#4', 'E4', 'D4', 'C4', 'B3', 'A3'].map((n) => [n, 0.25, { dyn: 'mf' }]), 4);
  P.play([['G3', 2, { dyn: 'mf', artic: 'tenuto' }]]);
  P.rest(1);
  // 2. arpeggios over four strings, detache eighths
  P.section('arpeggio', 'G major arpeggio over four strings, detache eighths: string crossings');
  const arp = ['G3', 'D4', 'B4', 'G5', 'B4', 'D4'];
  P.play([...arp, ...arp].map((n) => [n, 0.5, { dyn: 'f', artic: 'detache' }]));
  P.play([['G3', 1, { dyn: 'f', artic: 'detache' }]]);
  // 3. a long rest: the violin goes down to rest position and comes back up a bar before the entry
  P.section('rest', 'a long rest (14 beats, 10.5 s): the violin goes to rest position and comes back up');
  P.rest(14);
  // 4. lyrical melody on the A and E strings, p-mf, long bows, vibrato, a slurred expressive shift up to high position
  P.section('melody', 'lyrical melody with long bows and vibrato: a phrase sul A (marked on the A string: third to fifth position), then an expressive slurred shift up to B6 on the E string');
  P.play([
    ['D5', 1, { dyn: 'p', artic: 'tenuto', string: 'A' }],
    ['G5', 2, { dyn: 'p', artic: 'tenuto', string: 'A' }], ['F#5', 1, { dyn: 'mp', artic: 'tenuto', string: 'A' }],
    ['E5', 2, { dyn: 'mp', artic: 'tenuto', string: 'A' }], ['A5', 2, { dyn: 'mp', artic: 'tenuto', string: 'A' }],
  ]);
  P.slur++; P.play([['D6', 1, { dyn: 'mf', slur: P.slur }], ['B6', 3, { dyn: 'mf', slur: P.slur }]]);
  P.play([['A6', 1, { dyn: 'mf', artic: 'tenuto' }], ['G6', 1, { dyn: 'mp', artic: 'tenuto' }], ['E6', 2, { dyn: 'mp', artic: 'tenuto' }]]);
  P.play([['D6', 4, { dyn: 'p', artic: 'tenuto' }]]);
  P.rest(1);
  // 5. detache sixteenths, then slurred in fours
  P.section('detache', 'fast detache sixteenths, then the same slurred four to a bow');
  const run = ['G4', 'A4', 'B4', 'C5', 'D5', 'C5', 'B4', 'A4'];
  P.play([...run, ...run].map((n) => [n, 0.25, { dyn: 'mf', artic: 'detache' }]));
  P.slurred([...run, ...run].map((n) => [n, 0.25, { dyn: 'mp' }]), 4);
  // 6. spiccato sixteenths
  P.section('spiccato', 'spiccato sixteenths near the balance point, crossing the A and D strings');
  const sp = ['D5', 'B4', 'G4', 'B4', 'D5', 'G5', 'D5', 'B4'];
  P.play([...sp, ...sp].map((n) => [n, 0.25, { dyn: 'mf', artic: 'spiccato' }]));
  P.rest(1);
  // 7. Different Trains style repeated figure (original), pp to f
  P.section('reich', 'repeated motor figure in the manner of Different Trains (original): pp to f over four repeats');
  const fig = ['Ab4', 'C5', 'Eb5', 'C5'];
  ['pp', 'p', 'mf', 'f'].forEach((d) => P.play(fig.map((n) => [n, 0.5, { dyn: d, artic: 'detache' }])));
  P.rest(1);
  // 8. martele and accents, ff; final G major double stop (G3 + D4, open strings G and D? no: B3 + G4) on a down-bow
  P.section('accents', 'martele quarters and accents, ff; final double stop B3 + G4 on a down-bow');
  P.play([['G4', 1, { dyn: 'ff', artic: 'martele' }], ['B4', 1, { dyn: 'ff', artic: 'martele' }], ['D5', 1, { dyn: 'ff', artic: 'martele' }],
    ['G5', 1, { dyn: 'ff', artic: 'accent' }]]);
  P.play([[['B3', 'G4'], 3, { dyn: 'ff', artic: 'accent', bow: 'down' }]]);
  return { tempo, P };
}

function write(name, player, instrument, { tempo, P }, description) {
  const end = +(P.b * (60 / tempo) + 2).toFixed(3);
  const score = { name, description, tempo, meter: [4, 4], offset: +(2 * (60 / tempo)).toFixed(4), end,
    sections: P.sections, players: { [player]: { instrument, notes: P.notes } } };
  fs.writeFileSync(path.join(here, `${name}.json`), JSON.stringify(score, null, 1) + '\n');
  console.log(`${name}: ${P.notes.length} notes, ${end} s`);
}

// Round 2 features (one score, both players): a long ff note and a long ff slur that need hidden bow changes, hairpins
// inside notes, pizzicato between arco passages, natural and artificial harmonics, trills, substitution on a repeated note,
// portato, marcato, fp, sul ponticello tremolo, sul tasto.
function featuresCello() {
  const tempo = 72, P = new Part(tempo);
  P.rest(2);
  P.section('split', 'a long ff note (6 beats) and a long ff slur (8 quarters): more bow than there is, hidden bow changes');
  P.play([['D3', 6, { dyn: 'ff', artic: 'tenuto' }]]);
  P.rest(1);
  P.slur++; P.play(['G2', 'B2', 'D3', 'G3', 'B3', 'D4', 'B3', 'G3'].map((n) => [n, 1, { dyn: 'ff', slur: P.slur }]));
  P.rest(1);
  P.section('hairpins', 'hairpins inside long notes: A3 pp < f, then F3 f > p (bow speed, sounding point and force move together)');
  P.play([['A3', 4, { dyn: 'pp', dynEnd: 'f' }], ['F3', 4, { dyn: 'f', dynEnd: 'p' }]]);
  P.rest(1);
  P.section('pizz', 'pizzicato quarters between arco notes: the right hand changes to the pizz hold and back');
  P.play([['G3', 1, { dyn: 'mf' }]]);
  P.play(['G2', 'D3', 'A3', 'D4'].map((n) => [n, 1, { dyn: 'mf', pizz: true }]));
  P.rest(1);
  P.play([['F#3', 2, { dyn: 'mf' }]]);
  P.section('harmonics', 'natural harmonics: the octave on the A and D strings, the double octave (1/4 node) on the A string');
  P.play([['A4', 2, { dyn: 'p', harmonic: { kind: 'natural' } }], ['D4', 2, { dyn: 'p', harmonic: { kind: 'natural' } }],
    ['A5', 2, { dyn: 'p', harmonic: { kind: 'natural' }, string: 'A' }]]);
  P.section('trill', 'a trill E3 - F#3 (a whole step)');
  P.play([['E3', 3, { dyn: 'mf', trill: { upper: midi('F#3') } }], ['D3', 1, { dyn: 'mf' }]]);
  P.section('subst', 'a repeated note at a bow change taken by another finger to move up the A string');
  P.play(['B3', 'C#4', 'D4', 'D4', 'E4', 'F#4', 'G4', 'A4'].map((n) => [n, 1, { dyn: 'mf', artic: 'detache', string: 'A' }]));
  P.section('colours', 'fp, marcato, sul ponticello tremolo, sul tasto');
  P.play([['G3', 3, { dyn: 'p', attack: 'fp', accent: true }]]);
  P.play(['C3', 'E3', 'G3'].map((n) => [n, 1, { dyn: 'f', artic: 'marcato' }]));
  for (let i = 0; i < 24; i++) P.play([['D3', 1 / 8, { dyn: 'pp', artic: 'detache', sp: 'pont', tremolo: true }]]);
  P.play([['A3', 4, { dyn: 'p', sp: 'tasto' }]]);
  return { tempo, P };
}
function featuresViolin() {
  const tempo = 72, P = new Part(tempo);
  P.rest(2);
  P.section('split', 'a long ff note (6 beats): hidden bow change');
  P.play([['A4', 6, { dyn: 'ff', artic: 'tenuto' }]]);
  P.rest(1);
  P.slur++; P.play(['G3', 'B3', 'D4', 'G4', 'B4', 'D5', 'B4', 'G4'].map((n) => [n, 1, { dyn: 'ff', slur: P.slur }]));
  P.rest(1);
  P.section('hairpins', 'hairpins inside long notes');
  P.play([['E5', 4, { dyn: 'pp', dynEnd: 'f' }], ['C5', 4, { dyn: 'f', dynEnd: 'p' }]]);
  P.rest(1);
  P.section('pizz', 'pizzicato (thumb braced on the corner of the fingerboard), a double stop pizz, back to arco');
  P.play([['D5', 1, { dyn: 'mf' }]]);
  P.play(['G4', 'D5', 'B4', 'G4'].map((n) => [n, 1, { dyn: 'mf', pizz: true }]));
  P.play([[['G3', 'D4'], 1, { dyn: 'f', pizz: true }]]);
  P.rest(1);
  P.play([['A4', 2, { dyn: 'mf' }]]);
  P.section('harmonics', 'natural harmonics (octave on A, double octave on E) and an artificial harmonic (E4 stopped + A4 touched = E6)');
  P.play([['A5', 2, { dyn: 'p', harmonic: { kind: 'natural' } }], ['E7', 2, { dyn: 'p', harmonic: { kind: 'natural' } }],
    ['E6', 2, { dyn: 'p', harmonic: { kind: 'artificial', base: midi('E4'), touch: 5, partial: 4 } }]]);
  P.section('trill', 'a trill G5 - A5');
  P.play([['G5', 3, { dyn: 'mf', trill: { upper: midi('A5') } }], ['F#5', 1, { dyn: 'mf' }]]);
  P.section('subst', 'a repeated D5 at a bow change taken by the first finger to move into third position');
  P.play(['B4', 'C#5', 'D5', 'D5', 'E5', 'F#5', 'G5', 'A5'].map((n) => [n, 1, { dyn: 'mf', artic: 'detache', string: 'A' }]));
  P.section('colours', 'portato, fp, marcato, sul ponticello tremolo, sul tasto');
  P.slur++; P.play(['D5', 'C5', 'B4', 'A4'].map((n) => [n, 1, { dyn: 'mp', artic: 'portato', slur: P.slur }]));
  P.play([['G4', 3, { dyn: 'p', attack: 'fp', accent: true }]]);
  P.play(['C5', 'E5', 'G5'].map((n) => [n, 1, { dyn: 'f', artic: 'marcato' }]));
  for (let i = 0; i < 24; i++) P.play([['D5', 1 / 8, { dyn: 'pp', artic: 'detache', sp: 'pont', tremolo: true }]]);
  P.play([['A4', 4, { dyn: 'p', sp: 'tasto' }]]);
  return { tempo, P };
}
{
  const c = featuresCello(), v = featuresViolin();
  const end = +(Math.max(c.P.b, v.P.b) * (60 / c.tempo) + 2).toFixed(3);
  const score = { name: 'features', description: 'Round 2 brain features: hidden bow changes on long notes / slurs, hairpins inside notes, pizzicato, natural and artificial harmonics, trills, substitution, portato, marcato, fp, sul ponticello tremolo, sul tasto. Cello and violin separately (not an ensemble piece).',
    tempo: c.tempo, meter: [4, 4], offset: +(2 * (60 / c.tempo)).toFixed(4), end,
    sections: { cello: c.P.sections, violin: v.P.sections },
    players: { cello: { instrument: 'cello', notes: c.P.notes }, violin: { instrument: 'violin', notes: v.P.notes } } };
  fs.writeFileSync(path.join(here, 'features.json'), JSON.stringify(score, null, 1) + '\n');
  console.log(`features: ${c.P.notes.length} + ${v.P.notes.length} notes, ${end} s`);
}

write('cello_demo', 'cello', 'cello', cello(), 'Cello demo (~70 s at 72 bpm): scale with shifts into thumb position, arpeggios, lyrical melody, detache, slurs, spiccato, a Different Trains style figure, martele / accents, final double stop.');
write('violin_demo', 'violin', 'violin', violin(), 'Violin demo (~65 s at 80 bpm): scale with shifts, arpeggios, a long rest in rest position, lyrical melody into high position, detache, slurs, spiccato, a Different Trains style figure, martele / accents, final double stop.');

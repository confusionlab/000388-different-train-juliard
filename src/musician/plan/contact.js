// Finger contact style: for every stopping finger of every note, how the finger meets the string - upright on the tip or
// flatter on the pad, rolled sideways towards a neighbouring string, leaning along the string towards the scroll or the
// bridge - and the roll of the whole hand frame that comes with it. Pure; called from plan/index.js after the fingering.
// The motion layer realises it (contact point sliding along the real fingertip skin, approach angle, roll) and may CAP the
// flatness so the finger never touches a neighbouring string that must sound (docs/MUSICIAN.md, "Finger contact").
//
// Per finger and note (plan notes[k].left.contact.fingers[] = { f, s, flat, lean, slant, why }):
//   flat  0..1   0 = upright, the string stopped by the tip (about 3 mm behind the nail edge: Fischer, "The track"),
//                1 = flat, stopped by the middle of the pad (the end phalanx nearly parallel to the board, as in a fifth)
//   lean  -1..1  sideways roll of the finger about the string: the finger's body (middle phalanx and above) leans over the
//                lower (-) or the higher (+) neighbouring string, relative to the hand frame's natural placement; leaning
//                over a string brings the finger's flesh nearer to it, so a finger leans AWAY from a neighbour that sounds
//   slant -1..1  lean along the string: - = the finger leans towards the scroll (nut), + = towards the bridge
// Per note: tilt (deg) = the hand frame's roll about the string axis on top of the motion's own frame: + = rolled towards
// the 4th finger (the little-finger side of the hand nearer the board; the knuckle line more parallel to the neck), - =
// towards the 1st finger.
//
// How players decide it (sources in docs/MUSICIAN.md, "Finger contact"; every term below is explained where it is used):
//  * the pad gives a warmer, rounder sound and a wider vibrato, the tip a narrower vibrato and clarity: "Placing the finger
//    flatter, so that more of the pad touches the string, produces a wider vibrato" (S. Fischer, "Vibrato", Basics); cello
//    in slow expressive playing: "the contact point can move slightly away from the nail to the pad of the finger, allowing
//    a fuller vibrato" (Wikipedia, Cello technique); flat fingers "for slower cantabile phrases which require a warm,
//    fleshy touch", the tips for rapid or brilliant passages (String Technique Glossary; Cellofun, "Fingertips or pads?");
//  * fast passages: light, quick fingers on the tips (stopping force falls from ~2.7 N to ~1 N at fast tempi: Kinoshita &
//    Obata 2009, via Hofmann & Goebl 2016);
//  * cellists generally play on the pads ("tips give too little contact surface", Cellofun); violinists more on the tips;
//  * the fingers fan: the 1st finger leans towards the scroll and contacts on its side, the 3rd and 4th lean the other way;
//    "to widen the hand, tilt the 4th finger towards the bridge and the 1st towards the scroll"; a finger "should normally
//    lean towards the scroll" (Fischer, "Positioning the left hand", "The track");
//  * the 4th finger is the shortest: with the pad on the string "the finger will want to straighten" (Fischer, The Strad
//    2005) - it sits naturally flatter, and its vibrato needs the pad (Zweig, The Strad 2011);
//  * a finger whose neighbouring string sounds (double stops, string crossings, open strings in a figure) stays arched on
//    its tip: a collapsed, flat end joint spreads the pad and mutes the neighbour (Young, Checkpoints); a fifth with one
//    finger is the opposite: flat across both strings (Wikipedia, Cello technique; tracks.js barre);
//  * the elbow comes further under the violin for the lower strings, the higher positions and the 4th finger (Fischer,
//    "Left elbow"): the hand reaches over and the fingers meet the lower strings flatter;
//  * high violin / viola positions and cello thumb position: curved fingers on their tips (Wikipedia, Thumb position;
//    common teaching - the strings stand higher above the board and closer together);
//  * semitones in one frame: the two fingers lean towards each other, extensions lean them apart (common teaching; Fischer's
//    fan; no measured source).
// No study measures fingertip angle or contact area in string playing (round-3 search), so the weights are parameters
// (CONTACT), tuned so the demos read as a teacher would play them.

export const CONTACT = {
  // a neutral note's flatness per instrument: violin / viola fingers on the fleshy tip, cello more on the pad. With the
  // approach angles below these give the motion layer's round-5 fixed angles (violin 55 deg, cello 62 deg).
  base: { violin: 0.33, viola: 0.36, cello: 0.40 },
  // suggested end-phalanx angle to the board (deg) at flat 0 (upright) and flat 1 (pad): approach = lerp(up, pad, flat)
  angle: { violin: [70, 25], viola: [69, 25], cello: [80, 35] },
  // per finger (index 1..4): flatness and slant of the natural hand (Fischer's fan; the short 4th finger sits flatter)
  finger: [0, 0.02, 0, 0.03, 0.10],
  slant: [0, -0.35, -0.15, -0.05, 0.10],
  vib: 0.16,          // a note that will carry a full vibrato (the planned contact; tracks.js adds more as the vibrato grows)
  long: 0.06,         // a long sustained note (>= 0.8 s), cantabile
  dolce: 0.05,        // a soft lyrical note (p .. mp, legato / tenuto)
  fast: -0.24,        // fast notes (ioi <= 0.13 s full, fading out at 0.3 s): upright on the tips, light and quick
  short: -0.08,       // staccato / spiccato / martelé / sautillé: clarity of the attack
  accent: -0.04,
  lowString: { violin: 0.10, viola: 0.10, cello: 0.05 },   // x (3 - string) / 3: the hand reaches over to the lower strings
  high: { violin: -0.10, viola: -0.10, cello: 0 },          // violin / viola from 7th position (pos 12), ramping in from pos 8
  thumbPos: -0.18,    // cello thumb position: arched fingers on their tips
  neighbour: -0.30,   // the neighbouring string sounds while this finger is down (x the neighbour weight 0..1)
  neighbourLean: 0.55,// lean away from that neighbour
  harmonic: 0.12,     // a harmonic is touched lightly with the pad
  trill: -0.18,       // the trilling finger: upright and quick
  semitoneSlant: 0.25,// a semitone to an adjacent finger in the same frame: lean towards it
  extSlant: 0.25,     // an extension: the fingers lean apart (1st towards the scroll, the reaching finger towards the bridge)
  min: 0.05, max: 0.95,
  // tracks.js: how much flatter the vibrating finger gets as its vibrato develops (x extent / measured extent, up to 1.2),
  // with a first-order lag (tau) so the roll onto the pad grows over the note
  vibDevelop: 0.14, vibTau: 0.35, vibRelax: 0.12,
  // hand tilt (deg): per stopping finger and shape
  tilt: { f4: 6, f3: 2, f1: -2, ext4: 9, back1: -5, fwd: 4, flatGain: 8 },
};

const clamp = (x, a, b) => (x < a ? a : x > b ? b : x);
const sstep = (x) => { x = clamp(x, 0, 1); return x * x * (3 - 2 * x); };
const SHORT = ['staccato', 'spiccato', 'sautille', 'martele'];

// the vibrato the note is going to get (as tracks.js decides it), 0..1
function vibWeight(nt, l) {
  if (nt.vibrato === false || nt.vibrato === 0 || nt.pizz) return 0;
  if (l.f < 1 || l.trill || (l.harm && l.harm.kind === 'natural')) return 0;
  if (SHORT.includes(nt.art || nt.artic)) return 0;
  if (nt.dur < 0.3 || nt.ioi < 0.25) return nt.vibrato ? 0.5 : 0;
  const w = typeof nt.vibrato === 'number' ? nt.vibrato : nt.dur < 0.5 ? 0.6 : 1;
  return clamp(w * (0.75 + 0.5 * nt.dyn) / 1.25, 0, 1);
}

// the neutral style of a finger (free fingers, and the base everything adds to)
export function neutralContact(kind, f) {
  const C = CONTACT;
  return { flat: clamp(C.base[kind] + (C.finger[f] || 0), C.min, C.max), lean: 0, slant: C.slant[f] || 0 };
}
export function approachOf(kind, flat) { const [a, b] = CONTACT.angle[kind]; return a + (b - a) * flat; }

// planContact(inst, notes, fing): adds fing[k].contact = { fingers: [...], tilt }
export function planContact(inst, notes, fing) {
  const C = CONTACT, kind = inst.kind, N = notes.length;
  // strings that sound in each note (bowed or plucked; open strings included: a flat finger would mute them)
  const sounding = fing.map((l) => l.chord.map((c) => c.s));
  for (let k = 0; k < N; k++) {
    const nt = notes[k], l = fing[k];
    const out = [];
    // the figure's speed: the shorter of this note's and the previous note's spacing (a long note at the end of a run is
    // not fast; a note inside a run is)
    const ioi = Math.min(nt.ioi, k > 0 ? nt.t0 - notes[k - 1].t0 : Infinity);
    const fast = nt.dur < 0.3 ? sstep((0.3 - ioi) / 0.17) : 0;
    const used = l.chord.filter((c) => c.f >= 1 && c.f <= 4).map((c) => ({ ...c }));
    if (l.trill && !used.some((c) => c.f === l.trill.f)) used.push({ s: l.trill.s, f: l.trill.f, n: l.trill.n, trill: true });
    for (const c of used) {
      const why = [];
      const nc = neutralContact(kind, c.f);
      let flat = nc.flat, lean = 0, slant = nc.slant;
      const add = (v, tag) => { if (Math.abs(v) > 0.005) { flat += v; why.push(`${tag}${v > 0 ? '+' : ''}${v.toFixed(2)}`); } };
      // expressive: vibrato, long cantabile notes, soft lyrical notes -> the pad
      const vw = c.trill ? 0 : vibWeight(nt, { ...l, f: c.f });
      add(C.vib * vw, 'vib');
      const lyr = nt.artic === 'legato' || nt.artic === 'tenuto';
      if (!c.trill && nt.dur >= 0.8 && !SHORT.includes(nt.art || nt.artic)) add(C.long * sstep((nt.dur - 0.8) / 0.6), 'long');
      if (!c.trill && lyr && nt.dyn < 0.52 && nt.dur >= 0.3) add(C.dolce, 'dolce');
      // fast notes: upright tips, light and quick
      add(C.fast * fast, 'fast');
      if (SHORT.includes(nt.art || nt.artic)) add(C.short, 'short');
      if (nt.accent) add(C.accent, 'acc');
      // the hand reaches over to the lower strings (violin / viola elbow under; cello: thicker strings, more pad)
      add(C.lowString[kind] * (3 - c.s) / 3, 'low');
      if (kind !== 'cello') add(C.high[kind] * sstep((l.pos - 8) / 4), 'high');
      if (kind === 'cello' && l.thumb) add(C.thumbPos, 'thumbpos');
      if (c.touch) add(C.harmonic, 'harm');
      if (c.trill) add(C.trill, 'trill');
      // neighbouring strings that sound while this finger is down: this note's chord (a double stop) and the notes around it
      // in a figure (the finger is often kept down through them), weighted by how close in time
      let nLo = 0, nHi = 0;
      for (let j = Math.max(0, k - 3); j <= Math.min(N - 1, k + 3); j++) {
        const gap = j === k ? 0 : j > k ? Math.max(0, notes[j].t0 - nt.t1) : Math.max(0, nt.t0 - notes[j].t1);
        const span = j === k ? 0 : Math.abs(notes[j].t0 - nt.t0);
        if (span > 0.6) continue;
        const w = j === k ? 1 : 0.85 * Math.exp(-gap / 0.12) * (j > k ? 1 : 0.6);   // later notes matter more (the finger stays down into them)
        for (const s of sounding[j]) { if (s === c.s - 1) nLo = Math.max(nLo, w); if (s === c.s + 1) nHi = Math.max(nHi, w); }
      }
      const nb = Math.max(nLo, nHi);
      add(C.neighbour * nb, 'nbr');
      lean += C.neighbourLean * (nLo - nHi);          // away from the sounding neighbour; both sides: stay centred, upright
      // slant: semitones to an adjacent finger in the same frame (melodic neighbours on this string, no shift) lean the two
      // fingers towards each other; extensions lean them apart
      for (const j of [k - 1, k + 1]) {
        if (j < 0 || j >= N) continue;
        const a = fing[j];
        if ((j > k ? fing[j].shiftIn : l.shiftIn) || Math.abs(notes[j].t0 - nt.t0) > 0.6) continue;
        for (const o of a.chord) {
          if (o.s !== c.s || Math.abs(o.f - c.f) !== 1 || Math.abs(Math.abs(o.n - c.n) - 1) > 1e-6) continue;
          const dir = o.n > c.n ? 1 : -1;            // the other finger is towards the bridge (+) or the scroll (-)
          slant += 0.5 * C.semitoneSlant * dir; why.push(dir > 0 ? 'semi>' : 'semi<');
        }
      }
      if (kind === 'cello') {
        if (l.ext === 'fwd') { slant += c.f === 1 ? -C.extSlant : C.extSlant * 0.6; why.push('ext fwd'); }
        if (l.ext === 'back' && c.f === 1) { slant -= C.extSlant * 1.2; why.push('ext back'); }
      } else {
        if (c.f === 4 && l.off === 6) { slant += C.extSlant; why.push('ext 4'); }
        if (c.f === 1 && l.off === -1) { slant -= C.extSlant; why.push('low 1'); }
      }
      out.push({ f: c.f, s: c.s, flat: +clamp(flat, C.min, C.max).toFixed(3), lean: +clamp(lean, -1, 1).toFixed(3),
        slant: +clamp(slant, -1, 1).toFixed(3), why: why.join(' ') });
    }
    // the hand frame's roll: towards the 4th finger for 4th-finger notes and extensions, towards the 1st for a low 1st;
    // a flatter set of fingers rolls it a little further towards the little-finger side (the knuckles come down and round)
    let tilt = 0;
    const T = C.tilt;
    const main = out.find((o) => o.f === l.f) || out[0];
    if (main) {
      if (main.f === 4) tilt += kind !== 'cello' && l.off === 6 ? T.ext4 : T.f4;
      else if (main.f === 3) tilt += T.f3;
      else if (main.f === 1) tilt += (kind === 'cello' ? l.ext === 'back' : l.off === -1) ? T.back1 : T.f1;
      if (kind === 'cello' && l.ext === 'fwd') tilt += T.fwd;
      tilt += T.flatGain * (main.flat - neutralContact(kind, main.f).flat);
    }
    // in quick notes the hand does not roll for every note: it keeps a quiet frame (the roll is damped)
    tilt *= 1 - 0.7 * fast;
    l.contact = { fingers: out, tilt: +clamp(tilt, -12, 12).toFixed(2) };
  }
  return fing;
}

export function contactStats(fing) {
  const all = fing.flatMap((l) => (l.contact ? l.contact.fingers : []));
  if (!all.length) return { n: 0 };
  const m = (a) => a.reduce((s, x) => s + x, 0) / a.length;
  return { n: all.length, flatMean: +m(all.map((c) => c.flat)).toFixed(3), flatMin: Math.min(...all.map((c) => c.flat)),
    flatMax: Math.max(...all.map((c) => c.flat)), leaning: all.filter((c) => Math.abs(c.lean) > 0.1).length };
}

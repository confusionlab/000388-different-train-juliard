// A small stand-in for the brain's MusicianState(t) (src/musician/tracks.js, [brain] agent), with the same shape as the
// contract in docs/MUSICIAN.md. Used by tools/musician/bake.mjs --demo until the brain publishes; it exercises what the
// motion layer must handle: stopped and open notes, fingers kept down, string crossings, a guided shift, vibrato on long
// notes, bow changes at frog and tip, a lift and the ready posture. Not a musical planner: notes carry their resolution.
import { clamp, smooth, smoother, lerp } from './math.js';

// cello: strings 0 C, 1 G, 2 D, 3 A; fingers on pos + (finger - 1) semitones (no extensions in this demo)
// [t0, t1, string, semis, finger, bow ('d' / 'u'), u0, u1, dyn]
const CELLO_DEMO = [
  [1.0, 2.0, 2, 0, 0, 'd', 0.08, 0.62, 0.6],       // D open, down
  [2.0, 2.6, 2, 2, 1, 'u', 0.62, 0.38, 0.6],       // E  1
  [2.6, 3.2, 2, 4, 3, 'd', 0.38, 0.62, 0.6],       // F# 3
  [3.2, 3.8, 2, 5, 4, 'u', 0.62, 0.38, 0.6],       // G  4
  [3.8, 4.4, 3, 0, 0, 'd', 0.38, 0.62, 0.6],       // A open (crossing)
  [4.4, 5.0, 3, 2, 1, 'u', 0.62, 0.38, 0.65],      // B  1
  [5.0, 5.6, 3, 4, 3, 'd', 0.38, 0.62, 0.7],       // C# 3
  [5.6, 6.2, 3, 5, 4, 'u', 0.62, 0.30, 0.7],       // D  4
  [6.45, 8.6, 3, 7, 1, 'd', 0.10, 0.90, 0.8],      // E  1, 4th position (shift on 1 from B... guide), long, vibrato
  [8.6, 9.4, 3, 9, 3, 'u', 0.90, 0.62, 0.7],       // F# 3
  [9.4, 10.0, 3, 10, 4, 'd', 0.62, 0.80, 0.7],     // G  4
  [10.35, 13.0, 1, 7, 1, 'u', 0.85, 0.08, 0.8],    // D on the G string, 1 in 4th position (crossing + shift), long, vibrato
];

export function demoNotes(kind = 'cello') {
  return CELLO_DEMO.map(([t0, t1, string, semis, finger, bow, u0, u1, dyn], index) => ({ t0, t1, string, semis, finger, bow, u0, u1, dyn, index }));
}

export function makeDemoState(kind = 'cello', opts = {}) {
  const notes = demoNotes(kind);
  const T = notes[notes.length - 1].t1 + 1.2;
  const HAIR = opts.hairLength || 0.6;
  const DROP = 0.05, LIFT = 0.04, SHIFT = 0.16;
  const posOf = (n) => (n.finger > 0 ? n.semis - (n.finger - 1) : null);
  // the hand position over time: each stopped note fixes it; open notes keep the previous; shifts happen in the last SHIFT s
  const posKeys = [];
  let cur = 2;
  for (const n of notes) { const p = posOf(n); if (p !== null && p !== cur) { posKeys.push({ t0: n.t0 - SHIFT, t1: n.t0 - 0.01, from: cur, to: p, guide: n.finger, index: n.index }); cur = p; } }
  const stringKeys = notes.map((n) => ({ t: n.t0, s: n.string }));

  function handPos(t) {
    let p = 2;
    for (const k of posKeys) { if (t >= k.t1) p = k.to; else if (t > k.t0) { p = lerp(k.from, k.to, smoother((t - k.t0) / (k.t1 - k.t0))); break; } else break; }
    return p;
  }
  function shiftAt(t) {
    for (const k of posKeys) if (t > k.t0 && t < k.t1) return { active: true, progress: (t - k.t0) / (k.t1 - k.t0), guide: k.guide, kind: 'guide' };
    return { active: false, progress: 0, guide: null, kind: 'guide' };
  }
  function noteAt(t) { let a = null; for (const n of notes) if (t >= n.t0 - 1e-9) a = n; return a; }
  function nextNote(t) { return notes.find((n) => n.t0 > t) || null; }

  return function state(t) {
    const cn = noteAt(t), nx = nextNote(t);
    const sounding = cn && t < cn.t1 ? cn : null;
    // left hand string: the string of the current note; moves to the next note's string in the last 0.12 s before it
    let string = cn ? cn.string : notes[0].string;
    if (nx && nx.string !== string && t > nx.t0 - 0.12) string = lerp(string, nx.string, smooth((t - (nx.t0 - 0.12)) / 0.12));
    const pos = handPos(t);
    const shift = shiftAt(t);
    // fingers: the sounding finger down; on the same string lower fingers stay down ("keep") in this cello demo; the next
    // note's finger drops DROP s before its onset; fingers lift LIFT s after release
    const fingers = [1, 2, 3, 4].map((f) => {
      const s = Math.round(cn ? cn.string : string);
      let down = 0, role = 'free', fs = s, semis = pos + (f - 1);
      const active = cn && cn.finger > 0 && cn.string === s ? cn : null;
      if (active) {
        if (f === active.finger) { down = 1; role = 'stop'; }
        else if (f < active.finger) { down = 1; role = 'keep'; }
        // lift after the note ends
        if (t > active.t1) down *= 1 - smooth((t - active.t1) / LIFT);
      }
      if (nx && nx.finger > 0) {
        const lead = nx.t0 - t;
        const nxPos = posOf(nx);
        if (nx.string !== s || nxPos !== Math.round(pos)) {
          // fingers leave the string before a crossing or a shift (the guide finger stays, lightened)
          if (lead < SHIFT + 0.02 && !(shift.active && f === shift.guide)) down *= smooth((lead - 0.06) / 0.08);
          if (shift.active && f === shift.guide) { down = Math.max(down, 0.6); role = 'guide'; }
        }
        if ((f === nx.finger || f < nx.finger) && lead < DROP && nx.string === s) {
          // prepared and dropping onto the next stop
          const d = smoother(1 - lead / DROP);
          if (f === nx.finger) { down = Math.max(down, d); role = down > 0.5 ? 'stop' : 'prep'; }
          else if (nx.finger > 0) { down = Math.max(down, d); role = 'keep'; }
        }
        if (f === nx.finger && down < 0.5) { role = 'prep'; fs = nx.string; semis = posOf(nx) + (f - 1); }
      }
      // drops onto a new string go to its stop
      if (nx && f <= nx.finger && nx.t0 - t < DROP && nx.string !== s) { fs = nx.string; semis = posOf(nx) + (f - 1); down = Math.max(0, smoother(1 - (nx.t0 - t) / DROP)) * (f === nx.finger || f < nx.finger ? 1 : 0); role = f === nx.finger ? 'stop' : 'keep'; }
      return { string: fs, semis, down: clamp(down, 0, 1), hover: 0.012 - 0.004 * (f === 1 ? 1 : 0), role };
    });
    // vibrato on notes >= 1 s, onset 0.25 s, 5.5 Hz, 25 cents peak-to-peak
    let vib = { cents: 0, phase: 0, finger: null };
    if (sounding && sounding.finger > 0 && sounding.t1 - sounding.t0 >= 1.0) {
      const a = smooth((t - sounding.t0 - 0.15) / 0.35) * (1 - smooth((t - (sounding.t1 - 0.25)) / 0.25));
      vib = { cents: 25 * a, phase: 2 * Math.PI * 5.5 * (t - sounding.t0), finger: sounding.finger };
    }
    // bow: within a note, u from u0 to u1 with a sustained-stroke speed profile; between notes (small gaps) a lift and change
    let u, vel, contact = 1, phase = 'stroke', level = cn ? cn.string : notes[0].string, lift = 0;
    if (!cn) { u = notes[0].u0; vel = 0; contact = smooth((t - (notes[0].t0 - 0.5)) / 0.4); lift = 0.02 * (1 - contact); phase = t < notes[0].t0 - 0.5 ? 'rest' : 'lift'; }
    else if (t < cn.t1) {
      const x = (t - cn.t0) / (cn.t1 - cn.t0);
      // speed profile: quick start, sustained, slight ease into the change (integral of a trapezoid-like profile)
      // speed: a trapezoid (ramp a at the start, b into the change), u is its integral
      const A = 0.12, B = 0.1, tot = 1 - A / 2 - B / 2;
      const F = (q) => (q < A ? (q * q) / (2 * A) : q < 1 - B ? A / 2 + (q - A) : A / 2 + (1 - B - A) + B / 2 - ((1 - q) ** 2) / (2 * B)) / tot;
      const V = (q) => (q < A ? q / A : q < 1 - B ? 1 : (1 - q) / B) / tot;
      u = lerp(cn.u0, cn.u1, F(x));
      vel = ((cn.u1 - cn.u0) * V(x) / (cn.t1 - cn.t0)) * HAIR;
      if (x > 0.92 || x < 0.04) phase = 'change';
    } else {
      // gap before the next note: keep contact for short gaps, lift slightly for longer ones, move u to the next start
      const g0 = cn.t1, g1 = nx ? nx.t0 : cn.t1 + 1;
      const x = clamp((t - g0) / Math.max(1e-3, g1 - g0), 0, 1);
      u = nx ? lerp(cn.u1, nx.u0, smoother(x)) : cn.u1;
      vel = nx ? ((nx.u0 - cn.u1) * HAIR) / Math.max(1e-3, g1 - g0) * 1.875 * Math.sin(Math.PI * x) ** 2 : 0;
      const gap = g1 - g0;
      contact = gap > 0.15 ? 1 - Math.sin(Math.PI * x) : 1;
      lift = 0.006 * (1 - contact);
      phase = gap > 0.15 ? 'retake' : 'change';
      if (!nx) { contact = 1 - smooth(x * 1.5); lift = 0.03 * (1 - contact); phase = 'lift'; vel = 0; }
    }
    // string level: the bow crosses in the 0.1 s before the next note on another string (slightly before the change)
    if (cn && nx && nx.string !== cn.string) {
      const c0 = nx.t0 - 0.11;
      if (t > c0) level = lerp(cn.string, nx.string, smoother((t - c0) / 0.13));
    }
    if (cn && t > cn.t1 && nx) level = lerp(cn.string, nx.string, smoother((t - cn.t1) / Math.max(0.05, nx.t0 - cn.t1)));
    const dyn = sounding ? sounding.dyn : 0.5;
    const thumbStop = { string: Math.min(Math.round(string) + 1, 3), semis: pos + 1 };
    return {
      t,
      posture: { mode: cn ? 'play' : 'ready', blend: cn ? 1 : smooth((t - (notes[0].t0 - 0.8)) / 0.6) },
      left: {
        string, pos, shift,
        thumb: { mode: 'neck', stop: thumbStop, slide: shift.active ? shift.progress : 0 },
        fingers, vibrato: vib, extension: { kind: 'none', amount: 0 },
      },
      bow: { u: clamp(u, 0, 1), vel, level, sound_point: 0.1 - 0.02 * (dyn - 0.6), force: contact * (0.4 + 1.2 * dyn), contact, lift,
        tilt: 0.12, skew: 0, phase },
      dyn, note: sounding ? { midi: 0, index: sounding.index } : null,
      _duration: T,
    };
  };
}

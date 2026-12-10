// Checks of a plan and its tracks: what a teacher would check, as numbers. Pure; used by the tests and the report.
//  * playable: every stop on the fingerboard (12 mm before its end), in the hand frame;
//  * the pitch that actually sounds: on the bowed string, the highest pressed finger (or the open string) gives the note's
//    pitch for the whole note (this checks keep-down and lift timing);
//  * fingers down before the onset, shifts arrived, bow level on the right string at the onset;
//  * bow inside the hair (frog .. tip), Schelleng-valid force on the sustained part of every stroke;
//  * MusicianState finite and continuous: largest per-frame (120 Hz) changes.
import { stopFromNut } from './instrument.js';
import { schelleng } from './bowing.js';

const RATE = 120;

export function checkPlan(plan) {
  const inst = plan.instrument, out = { notes: plan.notes.length, offBoard: [], hint: [] };
  for (const n of plan.notes) {
    for (const c of n.left.chord) {
      if (c.f === 0) continue;
      const d = stopFromNut(inst, c.s, c.n);
      if (d > inst.fingerboard - 0.012) out.offBoard.push({ i: n.i, s: c.s, n: c.n, fromNut: d });
    }
  }
  return out;
}

export function checkTracks(plan, tr, opts = {}) {
  const inst = plan.instrument, notes = plan.notes, rate = opts.rate || RATE;
  const L = Math.floor(tr.duration * rate);
  const S = [];
  for (let i = 0; i <= L; i++) S.push(tr.state(i / rate));
  const res = { frames: S.length, nonFinite: 0, maxJump: {}, pitch: { notes: 0, wrongShare: 0, worst: [] },
    timing: { fingerLate: [], shiftLate: [], levelOff: [] }, bow: { outside: 0, uMin: 1, uMax: 0 },
    schelleng: { samples: 0, below: 0, above: 0, worst: [] } };
  // finite
  const walk = (o) => { for (const k in o) { const v = o[k]; if (typeof v === 'number') { if (!Number.isFinite(v)) res.nonFinite++; } else if (v && typeof v === 'object') walk(v); } };
  for (const s of S) walk(s);
  // per-frame jumps
  const J = (name, f) => { let m = 0, at = 0; for (let i = 1; i < S.length; i++) { const d = Math.abs(f(S[i]) - f(S[i - 1])); if (d > m) { m = d; at = i / rate; } } res.maxJump[name] = { max: +m.toFixed(5), t: +at.toFixed(3) }; };
  J('pos', (s) => s.left.pos); J('handString', (s) => s.left.string); J('u', (s) => s.bow.u); J('level', (s) => s.bow.level);
  J('sound_point', (s) => s.bow.sound_point); J('force', (s) => s.bow.force); J('lift', (s) => s.bow.lift); J('blend', (s) => s.posture.blend);
  J('vibCents', (s) => s.left.vibrato.cents); J('ext', (s) => s.left.extension.amount); J('tilt', (s) => s.bow.tilt); J('skew', (s) => s.bow.skew);
  for (let f = 0; f < 4; f++) {
    J(`f${f + 1}.down`, (s) => s.left.fingers[f].down); J(`f${f + 1}.semis`, (s) => s.left.fingers[f].semis); J(`f${f + 1}.string`, (s) => s.left.fingers[f].string);
    // round 3: contact style (plan/contact.js)
    J(`f${f + 1}.flat`, (s) => s.left.fingers[f].contact.flat); J(`f${f + 1}.lean`, (s) => s.left.fingers[f].contact.lean); J(`f${f + 1}.slant`, (s) => s.left.fingers[f].contact.slant);
  }
  J('handTilt', (s) => s.left.tilt);
  // a pressed finger keeps its style (lean / slant fixed; flat only rolls with the vibrato's development)
  res.pressedRestyle = { max: 0, t: 0 };
  for (let i = 1; i < S.length; i++) for (let f = 0; f < 4; f++) {
    const a = S[i - 1].left.fingers[f], b = S[i].left.fingers[f];
    if (a.down > 0.95 && b.down > 0.95 && a.role === 'stop' && b.role === 'stop') {
      const d = Math.abs(a.contact.lean - b.contact.lean) + Math.abs(a.contact.slant - b.contact.slant);
      if (d > res.pressedRestyle.max) res.pressedRestyle = { max: +d.toFixed(5), t: +(i / rate).toFixed(3), f: f + 1 };
    }
  }
  // pressed fingers moving along / across the string (not allowed unless guiding)
  res.pressedSlide = { max: 0, t: 0 };
  for (let i = 1; i < S.length; i++) for (let f = 0; f < 4; f++) {
    const a = S[i - 1].left.fingers[f], b = S[i].left.fingers[f];
    if (a.down > 0.9 && b.down > 0.9 && b.role !== 'guide' && a.role !== 'guide') {
      const d = Math.abs(a.semis - b.semis) + Math.abs(a.string - b.string);
      if (d > res.pressedSlide.max) res.pressedSlide = { max: +d.toFixed(5), t: +(i / rate).toFixed(3), f: f + 1 };
    }
  }
  // bow inside the hair
  for (const s of S) { res.bow.uMin = Math.min(res.bow.uMin, s.bow.u); res.bow.uMax = Math.max(res.bow.uMax, s.bow.u); if (s.bow.u < 0 || s.bow.u > 1) res.bow.outside++; }
  // pitch and timing per note
  let wrongFrames = 0, allFrames = 0;
  for (const n of notes) {
    const target = n.left.chord.find((c) => c.midi === n.midi) || n.left.chord.at(-1);
    const s = target.s;
    // the sounding window: from just after the onset to where the next note's finger lands (it is placed ~35-60 ms before
    // the bow change, masked by the change) or a shift away starts (the shift takes its time from the end of the old note)
    const nx = notes[n.i + 1];
    let tEnd = n.t1 - 0.015;
    if (nx && nx.t0 - n.t1 < 0.1) tEnd = Math.min(tEnd, nx.t0 - 0.065);
    if (nx && nx.left.shiftIn) tEnd = Math.min(tEnd, nx.left.shiftIn.t0);
    // the same finger needed on another stop in the next note: it has to leave early (the planner avoids this; when it
    // happens the old note is shortened by the travel, as it is for a player)
    const tgt = n.left.chord.find((c) => c.midi === n.midi) || n.left.chord.at(-1);
    if (nx && tgt.f > 0 && nx.left.chord.some((c) => c.f === tgt.f && (c.s !== tgt.s || c.n !== tgt.n))) tEnd = Math.min(tEnd, nx.t0 - 0.16);
    const i0 = Math.ceil((n.t0 + 0.012) * rate), i1 = Math.floor(tEnd * rate);
    let wrong = 0, cnt = 0;
    const touchC = n.left.chord.find((c) => c.touch);
    for (let i = i0; i <= i1 && i < S.length; i++) {
      const st = S[i];
      if (st.posture.blend < 0.99) continue;
      if (n.left.trill) {
        // a trill: the main note's finger (or the open string) stays, the trilling finger alternates over its stop
        cnt++;
        const mf = n.left.f >= 1 && n.left.f <= 4 ? st.left.fingers[n.left.f - 1] : null;
        const tf = st.left.fingers[n.left.trill.f - 1];
        if ((mf && (mf.down < 0.5 || Math.abs(mf.semis - n.left.n) > 0.05)) || (tf.down > 0.5 && Math.abs(tf.semis - n.left.trill.n) > 0.05)) wrong++;
        continue;
      }
      if (touchC) {
        // a harmonic: the touching finger rests lightly (touch) on the node; the base finger (artificial) stopped below it
        cnt++;
        const F = st.left.fingers[touchC.f - 1];
        let bad = F.down < 0.5 || F.touch < 0.5 || Math.abs(F.semis - touchC.n) > 0.05 || Math.abs(F.string - touchC.s) > 0.05;
        const base = n.left.chord.find((c) => !c.touch && c.f >= 1 && c.f <= 4);
        if (base) { const G = st.left.fingers[base.f - 1]; if (G.down < 0.5 || Math.abs(G.semis - base.n) > 0.05) bad = true; }
        // a natural harmonic: nothing else may stop that string (a kept finger below would shorten it)
        else if (st.left.fingers.some((G, gi) => gi !== touchC.f - 1 && G.down > 0.5 && G.touch < 0.5 && Math.abs(G.string - touchC.s) < 0.55)) bad = true;
        if (bad) wrong++;
        continue;
      }
      let top = 0;
      // a pressed finger stops its string; at a half-way string value it lies across both neighbours (a fifth)
      for (const F of st.left.fingers) if (F.down > 0.5 && F.touch < 0.5 && Math.abs(F.string - s) < 0.55 && F.semis > top) top = F.semis;
      if (st.left.thumb.stop && st.left.thumb.slide > 0.5) {
        const th = st.left.thumb.stop; if (st.left.thumb.down > 0.75 && (Math.abs(th.string - s) < 0.25 || Math.abs(th.string + 1 - s) < 0.25) && th.semis > top) top = th.semis;
      }
      cnt++;
      if (Math.abs(top - target.n) > 0.05) wrong++;
    }
    allFrames += cnt; wrongFrames += wrong;
    res.pitch.notes++;
    if (wrong) res.pitch.worst.push({ i: n.i, midi: n.midi, wrongFrames: wrong, of: cnt });
    // timing at the onset
    const st0 = tr.state(n.t0);
    if (target.f >= 1 && target.f <= 4) {
      const F = st0.left.fingers[target.f - 1];
      const barre = Math.abs(F.string - s) > 0.48 && Math.abs(F.string - s) < 0.52;   // lying across two strings (a fifth)
      if (F.down < 0.95 || Math.abs(F.semis - target.n) > 0.02 || (Math.abs(F.string - s) > 0.02 && !barre)) res.timing.fingerLate.push({ i: n.i, f: target.f, down: +F.down.toFixed(3), semis: +F.semis.toFixed(3), want: target.n, string: +F.string.toFixed(3), s });
    }
    if (Math.abs(st0.left.pos - n.left.pos) > 0.03) res.timing.shiftLate.push({ i: n.i, pos: +st0.left.pos.toFixed(3), want: n.left.pos });
    if (Math.abs(st0.bow.level - n.bow.level) > 0.4) res.timing.levelOff.push({ i: n.i, level: +st0.bow.level.toFixed(3), want: n.bow.level });
  }
  res.pitch.wrongShare = allFrames ? +(wrongFrames / allFrames).toFixed(5) : 0;
  res.pitch.worst.sort((a, b) => b.wrongFrames - a.wrongFrames); res.pitch.worst = res.pitch.worst.slice(0, 10);
  // Schelleng on the sustained part of on-string notes: contact, moving at >= 35 % of the note's planned speed, past the
  // attack (40 ms) and not in the last 30 ms
  for (const n of notes) {
    const b = n.bow; if (!b || b.off || b.pizz) continue;
    const c = n.left.chord.find((x) => x.midi === n.midi) || n.left.chord.at(-1);
    const Lopen = inst.lengths[c.s], Lstop = Lopen * Math.pow(2, -(n.left.nBow ?? c.n) / 12);
    const shiftsHere = [n.left.shiftIn, plan.notes[n.i + 1]?.left.shiftIn].filter(Boolean);
    const a = Math.max(n.t0 + 0.04, b.active[0] + 0.04), e = Math.min(n.t1 - 0.03, b.active[1] - 0.03);
    for (let t = a; t <= e; t += 1 / rate) {
      const st = tr.state(t);
      if (st.bow.contact < 0.95 || Math.abs(st.bow.vel) < 0.35 * b.speed) continue;
      if (shiftsHere.some((s) => t > s.t0 && t < s.t1)) continue;          // the bow is lightened during a shift
      const beta = (st.bow.sound_point * Lopen) / Lstop;
      const { fmin, fmax } = schelleng(inst.z0[c.s], st.bow.vel, beta);
      res.schelleng.samples++;
      if (st.bow.force < fmin) { res.schelleng.below++; res.schelleng.worst.push({ i: n.i, t: +t.toFixed(3), f: +st.bow.force.toFixed(3), fmin: +fmin.toFixed(3), fmax: +fmax.toFixed(3) }); }
      else if (st.bow.force > fmax) { res.schelleng.above++; res.schelleng.worst.push({ i: n.i, t: +t.toFixed(3), f: +st.bow.force.toFixed(3), fmin: +fmin.toFixed(3), fmax: +fmax.toFixed(3) }); }
    }
  }
  res.schelleng.valid = res.schelleng.samples ? +(1 - (res.schelleng.below + res.schelleng.above) / res.schelleng.samples).toFixed(5) : 1;
  res.schelleng.worst = res.schelleng.worst.slice(0, 10);
  return res;
}

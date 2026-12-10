// A simple bowed / plucked string synthesizer that plays a MusicianState track exactly as the motion will show it, so the
// review videos have sound that matches the hands. Pure (no I/O): renderPlayer(plan, tracks) -> Float32Array (mono, dry).
//
// Everything is read from the state (tracks.state(t)), not from the score:
//  * pitch per string: the highest finger pressing that string (down > 0.5; a guide finger sliding lightly in a shift
//    counts from 0.2, so guide shifts are heard as the short slide they are), the cello thumb in thumb position, else the
//    open string; a finger lightly touching (touch > 0.5) makes a harmonic: the partial whose node it touches; the
//    vibrating finger's vibrato (0.5 cents sin(phase)); trills come out of the trilling finger's own down / up;
//  * bowed amplitude per string: the Helmholtz amplitude grows with bow speed over the relative bow-bridge distance
//    (|vel| / beta, the same target the planner uses), weighted by how near bow.level is to the string (double stops: two
//    strings) and by contact; it builds up over ~20 ms (Guettler: ~30 ms build-up for spiccato) and rings on freely when
//    the bow leaves the string (longer for open strings, shorter for high stopped notes), is damped by a bow resting on the
//    string without moving, and by a finger leaving its stop while the string only rings;
//  * timbre: a sawtooth-like (1/n) Helmholtz spectrum with the harmonics near multiples of 1/beta weakened, brighter as the
//    force rises inside the Schelleng window (sharper corner), "surface sound" below F_min (weak fundamental, airy), noisy
//    above F_max; a little bow noise; per instrument body resonances (main air and wood modes, the bridge hill);
//  * pizzicato: each pluck (right.pluck phase pull -> follow, the release) starts a plucked partial set on the plucked
//    string(s): spectrum of a string released from a triangle at the pluck point, higher partials decaying faster, damped
//    when the stopping finger lifts.
// It is a sketch of the physics for review audio, not a physical model.

const TAU = 2 * Math.PI;
const clamp = (x, a, b) => (x < a ? a : x > b ? b : x);
const lerp = (a, b, x) => a + (b - a) * x;

// body resonances: [Hz, gain dB, Q]; then a gentle low-pass (Hz)
export const BODY = {
  violin: { modes: [[275, 7, 7], [460, 5, 9], [540, 6, 9], [1100, 2, 2], [2600, 6, 1.4]], lp: 6500, gain: 0.9 },
  viola: { modes: [[230, 7, 7], [350, 5, 8], [440, 6, 8], [900, 2, 2], [2100, 5, 1.4]], lp: 5500, gain: 0.95 },
  cello: { modes: [[100, 7, 6], [175, 5, 8], [210, 6, 8], [560, 3, 2], [1500, 4, 1.4]], lp: 4200, gain: 1.0 },
};
// free decay time constants (s; T60 = 6.9 x) of a ringing string after the bow leaves it, open / stopped, and of a pluck
const RING = { violin: { open: 0.6, stopped: 0.25, pluck: 0.25 }, viola: { open: 0.7, stopped: 0.3, pluck: 0.3 }, cello: { open: 0.9, stopped: 0.4, pluck: 0.5 } };

function biquadPeak(fs, f0, dB, Q) {
  const A = Math.pow(10, dB / 40), w = (TAU * f0) / fs, al = Math.sin(w) / (2 * Q), c = Math.cos(w);
  const a0 = 1 + al / A;
  return [(1 + al * A) / a0, (-2 * c) / a0, (1 - al * A) / a0, (-2 * c) / a0, (1 - al / A) / a0];
}
function biquadLP(fs, f0, Q = 0.707) {
  const w = (TAU * f0) / fs, al = Math.sin(w) / (2 * Q), c = Math.cos(w), a0 = 1 + al;
  return [((1 - c) / 2) / a0, (1 - c) / a0, ((1 - c) / 2) / a0, (-2 * c) / a0, (1 - al) / a0];
}
function biquadHP(fs, f0, Q = 0.707) {
  const w = (TAU * f0) / fs, al = Math.sin(w) / (2 * Q), c = Math.cos(w), a0 = 1 + al;
  return [((1 + c) / 2) / a0, (-(1 + c)) / a0, ((1 + c) / 2) / a0, (-2 * c) / a0, (1 - al) / a0];
}
function runBiquad(x, [b0, b1, b2, a1, a2]) {
  let x1 = 0, x2 = 0, y1 = 0, y2 = 0;
  for (let i = 0; i < x.length; i++) {
    const y = b0 * x[i] + b1 * x1 + b2 * x2 - a1 * y1 - a2 * y2;
    x2 = x1; x1 = x[i]; y2 = y1; y1 = y; x[i] = y;
  }
  return x;
}

// deterministic noise
function rng(seed) { let s = seed >>> 0 || 1; return () => { s ^= s << 13; s ^= s >>> 17; s ^= s << 5; return ((s >>> 0) / 4294967296) * 2 - 1; }; }

// the sounding stop of string s in state S: { semis, harm (partial or 0), vibFinger (finger index or null) }
function stringStop(S, s) {
  let top = 0, who = null, harm = 0, touchSemis = null, light = 1;
  S.left.fingers.forEach((F, i) => {
    if (Math.abs(F.string - s) > 0.55) return;
    if (F.touch > 0.5 && F.down > 0.5) { touchSemis = F.semis; return; }
    const pressing = F.down > 0.5 || (F.role === 'guide' && F.down > 0.2);
    if (pressing && F.semis > top) {
      top = F.semis; who = i + 1;
      // a guide finger sliding with light pressure only half-stops the string: the slide is soft and muffled
      const g = clamp((F.down - 0.2) / 0.3, 0, 1); light = F.down > 0.5 ? 1 : 0.15 + 0.85 * g * g;
    }
  });
  const th = S.left.thumb;
  if (th && th.stop && th.slide > 0.5 && th.down > 0.75 && (Math.abs(th.stop.string - s) < 0.3 || Math.abs(th.stop.string + 1 - s) < 0.3) && th.stop.semis > top) { top = th.stop.semis; who = 5; }
  if (touchSemis != null && touchSemis > top + 0.5) {
    // the touched point as a share of the vibrating length (from the stop): the node j/k -> partial k
    const Ls = Math.pow(2, -top / 12), Lt = Math.pow(2, -touchSemis / 12);
    const x = (Ls - Lt) / Ls;
    for (let k = 2; k <= 6; k++) for (let j = 1; j < k; j++) if (Math.abs(x - j / k) < 0.012 && !harm) harm = k;
  }
  return { semis: top, harm, finger: who, light };
}

export function renderPlayer(plan, tracks, opts = {}) {
  const fs = opts.rate || 48000, kind = plan.kind, inst = plan.instrument;
  const t0 = opts.t0 ?? 0, t1 = opts.t1 ?? tracks.duration;
  const N = Math.ceil((t1 - t0) * fs);
  const out = new Float32Array(N);
  const CR = opts.controlRate || 500;                 // control rate (Hz): states are sampled here and interpolated
  const block = Math.round(fs / CR);
  const nBlocks = Math.ceil(N / block) + 1;
  const R = RING[kind];
  const noise = rng(12345);
  // ---- control: per block, per string: f0, bowed target, damping, brightness; pluck events
  const ctl = [];
  const plucks = [];
  let prevPhase = null;
  for (let b = 0; b <= nBlocks; b++) {
    const t = t0 + (b * block) / fs;
    const S = tracks.state(Math.min(t, tracks.duration));
    const strings = [];
    for (let s = 0; s < inst.open.length; s++) {
      const st = stringStop(S, s);
      let cents = 0;
      const vib = S.left.vibrato;
      if (vib && vib.finger && st.finger === vib.finger) cents = 0.5 * vib.cents * Math.sin(vib.phase);
      const midi = inst.open[s] + st.semis;
      let f0 = 440 * Math.pow(2, (midi - 69) / 12 + cents / 1200);
      const Lopen = inst.lengths[s], Lstop = Lopen * Math.pow(2, -st.semis / 12);
      const bw = S.bow;
      const w = clamp(1.5 - 2 * Math.abs(bw.level - s), 0, 1) * (S.right && S.right.blend > 0.5 ? 0 : 1);
      const beta = Math.max(0.01, (bw.sound_point * Lopen) / Lstop);
      const moving = Math.abs(bw.vel);
      let target = w * bw.contact * (moving / beta);
      // Schelleng: where the force sits in the window -> brightness; outside -> surface sound / raucous
      const z0 = inst.z0[s];
      const fmax = (2 * z0 * Math.max(moving, 1e-3)) / (0.4 * beta), fmin = (z0 * 0.2) / (2 * 47 * 0.4 * beta * beta);
      const F = Math.max(bw.force, 1e-4);
      const phi = clamp(Math.log(F / fmin) / Math.log(Math.max(fmax / fmin, 1.01)), -1, 2);
      const surface = clamp(-phi * 3, 0, 1), raucous = clamp((phi - 1) * 3, 0, 1);
      target *= st.light;
      if (st.harm) { f0 *= st.harm; target *= 0.8; }
      strings.push({ f0, target, beta, phi: clamp(phi, 0, 1), surface, raucous, harm: st.harm, semis: st.semis, contact: bw.contact * w,
        resting: bw.contact * w > 0.5 && moving < 0.02, stopped: st.semis > 0.3, bowNoise: w * bw.contact * moving * Math.sqrt(F) });
    }
    ctl.push(strings);
    // pluck releases
    const pl = S.right && S.right.pluck;
    const ph = pl ? pl.phase : null;
    if (pl && prevPhase === 'pull' && (ph === 'follow' || ph === 'hover') && pl.note != null) {
      const n = plan.notes[pl.note];
      for (const c of n.left.chord) plucks.push({ b, s: c.s, dyn: n.dyn, p: clamp(pl.sound_point, 0.08, 0.45), snap: !!n.bow.snap });
    }
    prevPhase = ph;
  }
  // ---- audio per string
  const MAXH = 48;
  const amps = new Float64Array(MAXH + 1);
  const voiceOut = new Float64Array(N);
  for (let s = 0; s < inst.open.length; s++) {
    let phase = 0, env = 0, pEnv = 0, pT = 0, pTau = 0.5, pAmp = new Float64Array(MAXH + 1), lastSemis = 0, pSemis = 0, damp = 0;
    let lp = 0;
    const myPlucks = plucks.filter((p) => p.s === s);
    let pi = 0;
    for (let b = 0; b < nBlocks; b++) {
      const A = ctl[b][s], B2 = ctl[b + 1] ? ctl[b + 1][s] : A;
      const i0 = b * block, i1 = Math.min(N, i0 + block);
      if (i0 >= N) break;
      // pluck trigger
      while (pi < myPlucks.length && myPlucks[pi].b <= b) {
        const p = myPlucks[pi++];
        pEnv = lerp(0.12, 1, clamp((p.dyn - 0.1) / 0.85, 0, 1)) * (p.snap ? 1.6 : 1) * 2.2;
        pT = 0; pSemis = A.semis;
        const hiPitch = clamp((A.f0 - 200) / 1500, 0, 1);
        pTau = R.pluck * lerp(1, 0.45, hiPitch) * (A.stopped ? 0.8 : 1.3);
        for (let n = 1; n <= MAXH; n++) pAmp[n] = Math.abs(Math.sin(n * Math.PI * p.p)) / (n * n) / Math.max(0.2, Math.sin(Math.PI * p.p));
      }
      // the finger leaves the stop while the string only rings (or is plucked): quick damping
      // (the finger pad mutes the string as it releases: ~60 ms of strong damping)
      if (Math.abs(A.semis - lastSemis) > 0.5) damp = Math.round(0.06 * CR);
      const stopChanged = damp > 0; if (damp > 0) damp--;
      lastSemis = A.semis;
      if (Math.abs(A.semis - pSemis) > 0.5) pEnv *= 0.5;                 // a pluck is damped by the finger lifting
      // envelope coefficients for this block
      const bowed = A.target > 1e-4 && A.contact > 0.3 && !A.resting;
      let tauRing = (A.stopped ? R.stopped : R.open) * lerp(1, 0.4, clamp((A.f0 - 300) / 1500, 0, 1));
      if (A.harm) tauRing *= 1.4;
      const tau = bowed ? (A.target > env ? 0.02 : 0.05) : A.resting ? 0.04 : stopChanged ? 0.025 : tauRing;
      const goal = bowed ? A.target : 0;
      const k = 1 - Math.exp(-1 / (tau * fs));
      // spectrum for this block
      const nh = Math.min(MAXH, Math.floor((0.45 * fs) / Math.max(A.f0, 20)));
      const nc = lerp(5, 34, A.phi) * (A.harm ? 0.5 : 1) * (kind === 'cello' ? 0.9 : 1);
      for (let n = 1; n <= MAXH; n++) {
        if (n > nh) { amps[n] = 0; continue; }
        const notch = 0.3 + 0.7 * Math.abs(Math.sin(n * Math.PI * A.beta));
        let a = (1 / n) * Math.exp(-n / nc) * notch;
        if (n === 1) a *= 1 - 0.7 * A.surface;
        if (n > 1 && A.surface) a *= 1 + 0.6 * A.surface * (n % 2 === 0 ? 1 : 0.3);
        amps[n] = a;
      }
      const pk = 1 / (pTau * fs);
      for (let i = i0; i < i1; i++) {
        const x = (i - i0) / block;
        const f0 = lerp(A.f0, B2.f0, x);
        phase += (TAU * f0) / fs; if (phase > TAU) phase -= TAU;
        env += (goal - env) * k;
        pEnv *= 1 - pk; pT++;
        if (env < 1e-5 && pEnv < 1e-5) continue;
        // sum of harmonics by complex rotation
        const c1 = Math.cos(phase), s1 = Math.sin(phase);
        let cr = c1, ci = s1, sumB = 0, sumP = 0;
        const pd = pT / (pTau * fs);
        for (let n = 1; n <= nh; n++) {
          sumB += amps[n] * ci;
          if (pEnv > 1e-5) sumP += pAmp[n] * Math.exp(-pd * 0.18 * (n - 1)) * ci;
          const nr = cr * c1 - ci * s1; ci = cr * s1 + ci * c1; cr = nr;
        }
        let y = env * sumB * 0.6 + pEnv * sumP;
        // bow noise (and raucous / surface roughness), band-limited by a one-pole
        const nz = noise();
        lp += 0.35 * (nz - lp);
        y += (nz - lp) * (0.004 * A.bowNoise + env * (0.05 * A.raucous + 0.03 * A.surface));
        voiceOut[i] += y;
      }
    }
  }
  // ---- body and output level
  const body = BODY[kind];
  let x = voiceOut;
  x = runBiquad(x, biquadHP(fs, kind === 'cello' ? 45 : 90));
  for (const [f, g, q] of body.modes) x = runBiquad(x, biquadPeak(fs, f, g, q));
  x = runBiquad(x, biquadLP(fs, body.lp));
  for (let i = 0; i < N; i++) out[i] = x[i] * body.gain * 0.08;
  return out;
}

// a small stereo room (Schroeder: 4 combs + 2 allpasses per side, decorrelated), mixed at `wet`
export function reverb(L, R, fs, wet = 0.16) {
  const n = L.length;
  const mk = (ms) => Math.round((ms / 1000) * fs);
  const side = (x, offs) => {
    const y = new Float32Array(n);
    for (const [ms, g] of [[29.7, 0.78], [37.1, 0.76], [41.1, 0.74], [43.7, 0.72]]) {
      const d = mk(ms + offs), buf = new Float32Array(d); let p = 0, lp = 0;
      for (let i = 0; i < n; i++) { const o = buf[p]; lp = o * 0.7 + lp * 0.3; buf[p] = x[i] + lp * g; p = (p + 1) % d; y[i] += o * 0.25; }
    }
    for (const ms of [5.0, 1.7]) {
      const d = mk(ms + offs * 0.1), buf = new Float32Array(d); let p = 0;
      for (let i = 0; i < n; i++) { const o = buf[p], v = y[i] + 0.5 * o; buf[p] = v; y[i] = o - 0.5 * v; p = (p + 1) % d; }
    }
    return y;
  };
  const rl = side(L, 0), rr = side(R, 1.3);
  for (let i = 0; i < n; i++) { L[i] = L[i] * (1 - wet) + rl[i] * wet * 2.2; R[i] = R[i] * (1 - wet) + rr[i] * wet * 2.2; }
}

// 16-bit PCM WAV bytes from stereo float channels
export function wavBytes(L, R, fs) {
  const n = L.length, buf = new ArrayBuffer(44 + n * 4), v = new DataView(buf);
  const w = (o, s) => { for (let i = 0; i < s.length; i++) v.setUint8(o + i, s.charCodeAt(i)); };
  w(0, 'RIFF'); v.setUint32(4, 36 + n * 4, true); w(8, 'WAVE'); w(12, 'fmt '); v.setUint32(16, 16, true); v.setUint16(20, 1, true);
  v.setUint16(22, 2, true); v.setUint32(24, fs, true); v.setUint32(28, fs * 4, true); v.setUint16(32, 4, true); v.setUint16(34, 16, true);
  w(36, 'data'); v.setUint32(40, n * 4, true);
  for (let i = 0; i < n; i++) {
    v.setInt16(44 + i * 4, Math.round(clamp(L[i], -1, 1) * 32767), true);
    v.setInt16(46 + i * 4, Math.round(clamp(R[i], -1, 1) * 32767), true);
  }
  return new Uint8Array(buf);
}

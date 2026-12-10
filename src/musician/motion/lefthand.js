// The left hand on the real string geometry.
//
// 1. Hand frame. From the neck at the hand's position (string set, hand position = semitone of finger 1's place, extension)
//    the knuckle line and the hand's axis are placed the way a trained player's are (cello: knuckles ahead of the board on the
//    treble side, the knuckle line along the string, the hand arched over the board so the fingers come down square onto the
//    strings; the farther the string from the treble edge, the farther the hand reaches over and the higher the elbow).
// 2. Arm. The hand frame gives the wrist target and the hand's rotation; the arm (arm.js) reaches it with a hinge elbow.
// 3. Fingers. Each finger is solved from the hand where the arm actually put it: the stopping pad's skin (the support point
//    of the end phalanx's real vertices towards the board) lands on the top of the pressed string at the stop, the end
//    phalanx comes down steeply, the finger stays in its plane across the string; lifted fingers hover over their next stop,
//    curved and relaxed; partly down fingers (shifts, guide fingers, drops) lie between touching and pressing.
// 4. Thumb. Behind the neck opposite finger 2, its pad lightly on the neck's back (cello) / its side at the neck (violin).
// 5. Vibrato. The stop rolls by the pitch deviation; the hand and forearm swing along the string about the fingertip
//    (1.6 x the stop's travel), the finger joints absorb the roll.
import { v3, m3, DEG, clamp, lerp, smooth } from './math.js';
import { Chain, solveLin, coherentStep } from './chain.js';

const HEEL_CLEAR = 0.008;
const BANDS = { mcp: [25, 65], pip: [35, 95], dip: [5, 50], s: 12, w: 1 };   // comfortable joint ranges (deg) for the frame solve       // m: heel of the hand / palm / wrist to the instrument's body (a small air gap: the hand does not rest on the rib)
export const CELLO_LH = {
  semis: [0, 1, 2, 3],          // fingers 1..4 above finger 1's place (no extension)
  setFromFingers: 0.5,          // round 5: the frame's string partly from the pressing fingers (see frameIF)
  ka0: 0.048, kaSlope: 0.30,    // knuckle centre beyond the played string towards the treble side: ka0 + kaSlope * (distance from the treble string)
  kn0: 0.020, knSlope: 0.30,    // knuckle height above the board at the played string
  ks: 0.004,                    // knuckle centre along the string (towards the nut +) from the middle of the four stops
  gamma0: 22, gammaSlope: 9,    // deg: hand axis tilted over the board (from the board normal towards the bass side), + per string from treble
  klTwist: 8,                   // deg: knuckle line turned about the board normal (pinky end towards the bass side)
  approach: 62,                 // deg: end phalanx angle to the board for a stopping finger
  hoverCurl: { mcpFlex: 42, pipFlex: 62, dipFlex: 30 },
  thumbPhi: 12,                 // deg: around the neck from the back centre towards the treble side
  thumbAtFinger: 1.6,           // thumb opposite this finger's place (between 1 and 2, nearer 2)
  vibHand: 1.6,                 // hand travel / stop travel in vibrato
  pad: 0.004,                   // m: the pad's deepest point lies this far towards the nut from where the sounding length starts
  // thumb position frame (see frameIF)
  tpKy: 0.55,                   // knuckles this share of the way from the thumb's place to the middle of fingers 1-3
  tpKx: 0.010,                  // m towards the treble side of the played strings
  tpKn: 0.050,                  // m above the board
  tpRise: 10,                   // deg: hand axis rising away from the board (forearm coming over the treble edge from behind)
  tpLean: 8,                    // deg: hand axis leaning down the strings (elbow higher up the neck than the hand)
  tpPole: [0.9, -0.3, 0.0],     // elbow pole (rig world: +x the player's left, -y forward, +z up) in thumb position
  tpFollow: 0.8,                // share of the hand axis taken from the forearm direction in thumb position (straight wrist)
};

// Violin / viola left hand (Galamian; Flesch; Fischer, Basics): the base of the index lightly at the neck's E side, the thumb
// opposite fingers 1-2 on the G side (relaxed), wrist straight, fingers falling from the knuckles onto their tips (steeper than
// on the cello), the knuckles level with the board's E edge; for the lower strings the hand reaches further over and the elbow
// swings under (performer.js). Same frame construction as the cello's (IF: treble side +x on both).
export const VIOLIN_LH = {
  ...CELLO_LH,
  semis: [0, 2, 3, 5],
  // no heel clearance on the violin / viola: in 3rd-5th position the base of the hand rests against the upper rib as a guide
  // (Galamian); with an air-gap term the hand was pushed off the stops (round 3 test: 0.5 mm mean vs 0.002 without)
  heelClear: null,
  ka0: 0.016, kaSlope: 0.35,
  kn0: 0.006, knSlope: 0.35,
  ks: 0.002,
  gamma0: 12, gammaSlope: 9,
  klTwist: 10,
  // round 5 (the hands lab's "clenched fist", m6 f330): fingertips at 55 deg to the board (70 forced the end joints to hook 55-77
  // deg), the end joint flexed ~0.35 x the middle joint when pressing (a pressing pad pushes it straight; 0.55 hooked it), the
  // comfort bands tighter on the end joint, the wrist straight (the hand's axis follows the forearm: 26 deg flexion before), the
  // index base lightly at the neck (it was 12-19 mm off) fading out from 4th position, and in high positions the hand comes up
  // over the shoulder (7th position: wrist 64 / 45 deg flexion / deviation before)
  approach: 55,
  dipRatio: 0.35,
  bands: { mcp: [25, 70], pip: [40, 95], dip: [5, 40], s: 10, w: 1.5 },
  indexBase: { gap: 0.0015, sd: 0.007, fade: [8, 11] },
  hoverSd: 8,
  wristFlexSd: 15,
  follow: 0.8,
  high: { from: 7, to: 12, kn: 0.015, ka: -0.006, gamma: 15 },
  hoverCurl: { mcpFlex: 45, pipFlex: 65, dipFlex: 30 },
  thumbPhi: -50,
  thumbHigh: { from: 7, to: 11, phi: -10, dy: 0.016 },
  thumbAtFinger: 1.5,
  vibHand: 1.0,
  pad: 0.003,
};

export class LeftHand {
  constructor(rig, inst, style = CELLO_LH, sd = 'l') {
    // LH_STYLE (JSON) overrides style fields for experiments
    this.rig = rig; this.inst = inst; this.style = { ...style, ...(process.env.LH_STYLE ? JSON.parse(process.env.LH_STYLE) : {}) }; this.sd = sd;
    this.ibLocal = rig.json.palm?.[sd]?.index_base_radial || null;     // radial side of the index base (hand-bone frame)
    this.fingers = ['index', 'middle', 'ring', 'pinky'].map((f) => new Chain(rig, sd, f));
    this.thumb = new Chain(rig, sd, 'thumb');
    const b = (n) => rig.bone(`${n}_${sd}`);
    this.hand = b('hand');
    const i1 = b('index_01').p, p1 = b('pinky_01').p;
    this.Kr = v3.lerp(i1, p1, 0.5);
    const kl = v3.norm(v3.sub(p1, i1)), ax = v3.norm(v3.sub(this.Kr, this.hand.p));
    this.Br = m3.frameXY(ax, kl);                       // rest basis: x = hand axis, y = knuckle line
    this.wristFromK = m3.tmulv(this.hand.R, v3.sub(this.hand.p, this.Kr));   // in the hand frame
    this.prev = null;
    // the heel of the hand, the palm and the wrist on the real skin (round 3): vertices carried >= 70 % by the hand / metacarpals
    // (hand frame) or by the forearm and its twist bones (forearm frame); thinned. Kept clear of the instrument's body (the heel of
    // the hand lay on the cello's upper bout in 4th position).
    const h = rig.hands[sd], idx = (n) => rig.index.get(n);
    const HS = new Set([idx(`hand_${sd}`), ...['index', 'middle', 'ring', 'pinky'].map((f) => idx(`${f}_metacarpal_${sd}`))].filter((v) => v !== undefined));
    const FS = new Set([`lowerarm_${sd}`, `lowerarm_twist_01_${sd}`, `lowerarm_twist_02_${sd}`].map(idx).filter((v) => v !== undefined));
    const la = rig.bone(`lowerarm_${sd}`);
    this.heelPts = { hand: [], fore: [] };
    for (let i = 0; i < h.n; i += 2) {
      let wh = 0, wf = 0;
      for (let j = 0; j < 4; j++) { const bi = h.B[i * 4 + j]; if (HS.has(bi)) wh += h.W[i * 4 + j]; if (FS.has(bi)) wf += h.W[i * 4 + j]; }
      const V = [h.V[i * 3], h.V[i * 3 + 1], h.V[i * 3 + 2]];
      if (wh >= 0.7) this.heelPts.hand.push(m3.tmulv(this.hand.R, v3.sub(V, this.hand.p)));
      else if (wf >= 0.7) this.heelPts.fore.push(m3.tmulv(la.R, v3.sub(V, la.p)));
    }
  }
  // smallest clearance (m, soft) of the heel / palm / wrist skin to the instrument's body (IF points below the neck)
  heelClear(T, handW, sol, cloud) {
    if (!cloud) return null;
    const ds = [];
    const add = (w) => { const q = m3.tmulv(T.R, v3.sub(w, T.p)); const r = cloud.nearest(q, 0.03); if (r) ds.push(r.d); };
    for (const q of this.heelPts.hand) add(v3.add(handW.p, m3.mulv(handW.R, q)));
    for (const q of this.heelPts.fore) add(v3.add(sol.E, m3.mulv(sol.Rl, q)));
    if (!ds.length) return 0.03;
    if (process.env.HEELDBG) { const nh = this.heelPts.hand.length; const mh = Math.min(...ds.slice(0, nh)), mf = Math.min(...ds.slice(nh)); this._heelDbg = [+(mh * 1000).toFixed(1), +(mf * 1000).toFixed(1)]; }
    const mn = Math.min(...ds); let a = 0; for (const d of ds) a += Math.exp(-(d - mn) / 0.002);
    return mn - 0.002 * Math.log(a);
  }

  // deepest penetration (m) of the palm / web skin (the hand and metacarpal vertices) into the fingerboard's slab (round 5: up
  // to 7 mm at the board's edge on the violin; the fingers were checked, the palm was not)
  palmBoardPen(T, handW) {
    const inst = this.inst; let worst = 0;
    for (const q0 of this.heelPts.hand) {
      const q = m3.tmulv(T.R, v3.sub(v3.add(handW.p, m3.mulv(handW.R, q0)), T.p));
      if (q[1] < inst.fb.end_y || q[1] > inst.fb.nut_y || Math.abs(q[0]) > inst.boardHalfWidth(q[1])) continue;
      const pen = inst.boardZ(q[0], q[1]) - q[2];
      if (pen > worst && pen < 0.007) worst = pen;
    }
    return worst;
  }

  // thumb position weight (cello): 0 thumb behind the neck .. 1 thumb across the strings
  tpw(L) { const th = L.thumb || {}; if (!th.stop) return 0; return smooth(clamp(th.slide ?? (th.mode === 'thumbpos' ? 1 : 0), 0, 1)); }

  // finger order of the targets (round 5, user: fingers never cross): a lifted finger's hover place is kept at least half a
  // semitone beyond its lower neighbour (towards the bridge) and before its upper one; pressing fingers stay on their stops. The
  // brain's prepared places can cross (cello 9.6-10 s: the 4th prepared over semitone 11.4 while the 3rd waited over 17)
  orderedFingers(L) {
    const F = L.fingers.map((f) => ({ ...f })), lifted = (f) => f.down < 0.45, G = 0.5;
    // a held (keep) finger next to the sounding one yields when their stops are closer along the string than two fingertips are
    // wide (high positions: a semitone is 10-15 mm): it lifts just off its stop (the pitch is the higher stop's). Players do not keep
    // the lower finger down there; holding both pressed forced them through each other or off the sounding stop (round 5, m7)
    const W0 = this.style.keepYield?.[0] ?? 0.009, W1 = this.style.keepYield?.[1] ?? 0.013;     // first-position semitones (16 mm) keep both down
    // generalised: on the same string the stop nearest the bridge decides the pitch, so any pressed finger with a pressed neighbour
    // bridge-wards on its string closer than that lifts off as the neighbour lands (also a sounding finger handing over to the next
    // one a semitone up: both pressed, they were 8 mm apart in 7th position)
    for (let k = 0; k < 4; k++) {
      const f = F[k]; if (f.down < 0.45) continue;
      let y = 1;
      for (const j of [k - 1, k + 1]) {
        const g = L.fingers[j]; if (!g || g.down < 0.45 || Math.abs(g.string - f.string) > 0.3) continue;
        const dk = this.inst.stopDist(f.string, f.semis), dj = this.inst.stopDist(g.string, g.semis);
        if (dj >= dk) continue;                                    // the neighbour is not nearer the bridge: f decides the pitch
        const near = 1 - smooth(clamp((dk - dj - W0) / (W1 - W0), 0, 1));
        y = Math.min(y, 1 - near * smooth(clamp((g.down - 0.45) / 0.5, 0, 1)));
      }
      if (y < 1) { f.down = lerp(0.3, f.down, y); f.hover = Math.min(f.hover ?? 0.01, 0.004); f.yielded = 1 - y; }
    }
    for (let k = 1; k < 4; k++) if (lifted(F[k]) && F[k].semis < F[k - 1].semis + G) F[k].semis = F[k - 1].semis + G;
    for (let k = 2; k >= 0; k--) if (lifted(F[k]) && F[k].semis > F[k + 1].semis - G) F[k].semis = F[k + 1].semis - G;
    return F;
  }

  // the string the hand is set over (round 5): the brain's set string, partly pulled to the strings the pressing fingers hold
  // (cello 49-55 s: a barred index across G-D and the pinky on G while the set string moved to D; the frame left them and
  // they flipped). Used by the frame and the thumb alike.
  setString(L) {
    const st = this.style;
    let sSet = L.string;
    if (st.setFromFingers) {
      let ws = 0, ss = 0;
      for (const f of L.fingers) { const w = smooth(clamp((f.down - 0.45) / 0.5, 0, 1)); ws += w; ss += w * f.string; }
      if (ws > 0) sSet = lerp(L.string, ss / ws, st.setFromFingers * Math.min(1, ws));
    }
    return clamp(sSet, 0, this.inst.n - 1);
  }

  // IF quantities of the hand frame for a state (continuous in the state)
  frameIF(L) {
    const inst = this.inst, st = this.style, ts = inst.trebleSign;
    const s = this.setString(L);
    const ext = L.extension || { kind: 'none', amount: 0 };
    const semis = st.semis.map((x, k) => x + (ext.kind === 'forward' && k > 0 ? ext.amount : 0) + (ext.kind === 'backward' && k === 0 ? -ext.amount : 0));
    let vibShift = 0;
    if (L.vibrato && L.vibrato.finger && L.vibrato.cents) vibShift = this.vibTravel(L);
    const d1 = inst.stopDist(s, L.pos + semis[0]), d4 = inst.stopDist(s, L.pos + semis[3]);
    const dm = (d1 + d4) / 2 + st.ks - vibShift * st.vibHand;
    const P = inst.stringPoint(s, dm);
    const n = inst.boardNormal(P[0], P[1]);
    const es = v3.norm(v3.perp(inst._str(s).dir, n));
    const ea = v3.norm(v3.perp([ts, 0, 0], n));
    // lateral distance of the played string from the treble string at this place
    const tre = ts > 0 ? inst.n - 1 : 0;
    const dA = Math.abs(inst.stringPoint(tre, dm)[0] - P[0]);
    // high positions (violin / viola, round 5): the hand comes up and over the instrument's shoulder - knuckles higher above the
    // board and nearer the played string, the hand axis leaning over the board (in 7th position on the E string the frame stayed
    // beside the neck and the fingers bunched into a fist)
    const hi = st.high ? smooth(clamp((L.pos - st.high.from) / (st.high.to - st.high.from), 0, 1)) : 0;
    const ka = st.ka0 + st.kaSlope * dA + (hi ? hi * st.high.ka : 0), kn = st.kn0 + st.knSlope * dA + (hi ? hi * st.high.kn : 0);
    const zb = inst.boardZ(P[0], P[1]);
    const base = [P[0], P[1], zb];
    const K = v3.add(base, v3.add(v3.scale(ea, ka), v3.scale(n, kn)));
    const g = (st.gamma0 + st.gammaSlope * (dA / 0.012) + (hi ? hi * st.high.gamma : 0)) * DEG;
    const axis = v3.norm(v3.sub(v3.scale(n, Math.cos(g)), v3.scale(ea, Math.sin(g))));
    let kl = m3.mulv(m3.axisAngle(n, -ts * st.klTwist * DEG), v3.neg(es));
    // thumb position: the hand comes over the board, knuckles above the strings, the hand axis across towards the bass side
    const w = this.tpw(L);
    if (w > 0) {
      // Thumb position (Mantel ch. "Thumb position"; Potter; Starker's Organized Method): the thumb lies on its side across the
      // two strings at its stop, the fingers stand on their tips beyond it (towards the bridge), the hand forms an arch over the
      // board with the palm towards it, knuckles above the strings, wrist nearly straight (the forearm comes over the treble
      // edge with the elbow raised and forward). The knuckle centre: between the thumb's place and the stopping fingers along the
      // strings, over the strings being played, `tpKn` above the board; the hand axis points across the board towards the bass
      // side, rising `tpRise` away from the board and leaning `tpLean` down the strings.
      const ths = L.thumb.stop;
      const T0 = inst.stop(clamp(ths.string + 0.5, 0, inst.n - 1), ths.semis, 0).centre;
      const f1 = inst.stop(s, L.pos + semis[0], 0).centre, f3 = inst.stop(s, L.pos + semis[2], 0).centre;
      const fm = v3.lerp(f1, f3, 0.5);
      const yK = lerp(T0[1], fm[1], st.tpKy), xK = lerp(T0[0], fm[0], 0.5) + ts * st.tpKx;
      const nK = inst.boardNormal(xK, yK);
      const Ktp = v3.madd([xK, yK, inst.boardZ(xK, yK)], nK, st.tpKn);
      const eaK = v3.norm(v3.perp([ts, 0, 0], nK)), esK = v3.norm(v3.perp(inst._str(s).dir, nK));
      const r = st.tpRise * DEG, l = st.tpLean * DEG;
      const axTp = v3.norm(v3.add(v3.add(v3.scale(eaK, -Math.cos(r)), v3.scale(nK, Math.sin(r))), v3.scale(esK, -Math.sin(l))));
      const klTp = v3.neg(esK);
      const lw = (a, b) => v3.norm(v3.lerp(a, b, w));
      // the transition (round 4): the hand rises off the neck as the thumb comes up from behind it around the treble edge, so
      // its base clears the edge (a hook term in the frame solve fought the stops instead): a lift along the board normal and a
      // little towards the treble side, largest mid-way
      const lift = (+(process.env.LH_TPLIFT ?? 0.018)) * Math.sin(Math.PI * w);
      const Kl = v3.add(v3.lerp(K, Ktp, w), v3.add(v3.scale(nK, lift), v3.scale(eaK, 0.4 * lift)));
      return { K: Kl, axis: lw(axis, axTp), kl: lw(kl, klTp), n, es, ea, dm, semis };
    }
    return { K, axis, kl, n, es, ea, dm, semis };
  }
  // stop travel of the vibrating finger (m along the string, + towards the nut) for the current pitch deviation
  vibTravel(L) {
    const f = L.fingers[L.vibrato.finger - 1] || (L.thumb?.stop ? { string: L.thumb.stop.string, semis: L.thumb.stop.semis } : null);   // finger 0 = thumb (thumb position)
    if (!f) return 0;
    const d = this.inst.stopDist(f.string, f.semis);
    const c = (L.vibrato.cents / 2) * Math.sin(L.vibrato.phase);          // cents is the peak-to-peak extent
    return d - d * Math.pow(2, -c / 1200);                               // pitch up -> stop towards the bridge (d smaller)
  }

  // hand target in world: rotation of hand_l and the wrist (hand bone) position
  handTarget(L, T, axisW = null) {
    const F = this.frameIF(L);
    const Kw = v3.add(m3.mulv(T.R, F.K), T.p);
    const ax = axisW || m3.mulv(T.R, F.axis), kl = m3.mulv(T.R, F.kl);
    const Bt = m3.frameXY(ax, kl);
    const Rh = m3.mul(m3.mul(Bt, m3.T(this.Br)), this.hand.R);
    const W = v3.add(Kw, m3.mulv(Rh, this.wristFromK));
    return { Rh, W, K: Kw, F };
  }

  // finger target (world) for finger state fs; returns { target, n, es, weight, down }
  fingerTarget(fs, L, T, k) {
    const inst = this.inst;
    let semis = fs.semis;
    if (L.vibrato && L.vibrato.finger === k + 1 && L.vibrato.cents) {
      const c = (L.vibrato.cents / 2) * Math.sin(L.vibrato.phase);
      semis += c / 100;
    } else if (L.vibrato && L.vibrato.finger && L.vibrato.cents && fs.down > 0.5) {
      // kept fingers move with the hand (lightly on the string)
      semis -= 12 * Math.log2(1 - (this.vibTravel(L) * this.style.vibHand) / inst.stopDist(fs.string, fs.semis));
    }
    const st = inst.stop(fs.string, semis, this.style.pad || 0);
    const freeTop = v3.madd(st.free, st.n, st.radius);
    const hFree = v3.dot(v3.sub(freeTop, st.top), st.n);
    const d = clamp(fs.down, 0, 1);
    // harmonics (touch -> 1): the pad only touches the free string's surface instead of pressing it to the board
    const touch = clamp(fs.touch ?? 0, 0, 1);
    const hDown = hFree * (1 - (d - 0.5) * 2);
    const h = d >= 0.5 ? hDown + (hFree - hDown) * touch : hFree + (fs.hover ?? 0.01) * smooth(1 - d * 2);
    const target = v3.madd(st.top, st.n, h);
    return { target: v3.add(m3.mulv(T.R, target), T.p), n: m3.mulv(T.R, st.n), es: m3.mulv(T.R, st.dir), down: d, stop: st };
  }

  // the hand frame + delta (dK: metres in world, dr: rotation vector in world about K)
  handPose(base, dK, dr) {
    const Rd = v3.len(dr) > 1e-12 ? m3.axisAngle(dr, v3.len(dr)) : m3.I();
    const Rh = m3.mul(Rd, base.Rh);
    const K = v3.add(base.K, dK);
    return { Rh, W: v3.add(K, m3.mulv(Rh, this.wristFromK)), K };
  }
  metaFrom(handW) {
    return ['index', 'middle', 'ring', 'pinky'].map((f) => {
      const b = this.rig.bone(`${f}_metacarpal_${this.sd}`);
      return { R: m3.mul(handW.R, b.lR), p: v3.add(handW.p, m3.mulv(handW.R, b.lp)) };
    });
  }

  // Full solve: the hand frame is refined around the technique formula so that the pads land, the fingers stay in comfortable
  // ranges, the thumb reaches its place and the wrist stays near neutral (with the arm solved inside). ctx: { S, Rclav, arm,
  // pole, poleWeight }. Returns locals (arm, hand, fingers, thumb) and a report.
  solve(L, T, ctx) {
    let base = this.handTarget(L, T);
    {
      // thumb position: the wrist stays nearly straight, so the hand's axis continues the forearm from the elbow the arm can
      // reach (two passes); the palm stays over the board (the formula's rise above the board is kept)
      const w = this.tpw(L);
      if (w > 0) {
        for (let pass = 0; pass < 2; pass++) {
          const sol = ctx.arm.solve(ctx.S, base.W, base.Rh, ctx.pole, { poleWeight: ctx.poleWeight ?? 1.2, coarse: true });
          const nW = m3.mulv(T.R, base.F.n);
          const fore = v3.norm(v3.sub(base.K, sol.E));
          const axF = v3.norm(v3.add(v3.perp(fore, nW), v3.scale(nW, v3.dot(m3.mulv(T.R, base.F.axis), nW))));
          const ax0 = m3.mulv(T.R, this.frameIF(L).axis);
          base = this.handTarget(L, T, v3.norm(v3.lerp(ax0, axF, w * this.style.tpFollow)));
        }
      } else if (this.style.follow && !(ctx.rest > 0.5)) {
        // violin / viola (round 5): the wrist straight - the hand's axis continues the forearm from the elbow the arm reaches
        // (Galamian, Flesch: no bend at the wrist either way); a flexed wrist read as a clenched fist in the hands lab
        for (let pass = 0; pass < 2; pass++) {
          const sol = ctx.arm.solve(ctx.S, base.W, base.Rh, ctx.pole, { poleWeight: ctx.poleWeight ?? 1.2, coarse: true });
          const fore = v3.norm(v3.sub(base.K, sol.E)), ax0 = m3.mulv(T.R, this.frameIF(L).axis);
          base = this.handTarget(L, T, v3.norm(v3.lerp(ax0, fore, this.style.follow * (1 - (ctx.rest || 0)))));
        }
      }
    }
    if (Number.isFinite(L.tilt) && L.tilt && !process.env.NOTILT) {
      // left.tilt (brain round 3): roll of the whole hand about the string, + towards the 4th finger (the little-finger side nearer
      // the board); about the knuckle centre, the sign chosen so + brings the pinky's knuckle down towards the board
      const esW = m3.mulv(T.R, base.F.es), nW = m3.mulv(T.R, base.F.n);
      const pk = m3.mulv(base.Rh, m3.tmulv(this.hand.R, v3.sub(this.rig.bone(`pinky_01_${this.sd}`).p, this.Kr)));
      const sg = v3.dot(v3.cross(esW, pk), nW) < 0 ? 1 : -1;
      const Rt = m3.axisAngle(esW, sg * L.tilt * DEG);
      const Rh = m3.mul(Rt, base.Rh);
      base = { ...base, Rh, W: v3.add(base.K, m3.mulv(Rh, this.wristFromK)) };
    }
    const LF = this.orderedFingers(L);
    const targets = LF.map((fs, k) => this.fingerTarget(fs, L, T, k));
    this._LF = LF;
    const thumbT = this.thumbTarget(L, T);
    const wtp = this.tpw(L);
    // in thumb position the frame formula is only a starting point: the wrist-straight and pad terms decide more
    // rest position (violin / viola on the lap, ctx.rest -> 1): the hand only holds the neck; it may turn around it so the wrist
    // straightens (the playing frame left the wrist flexed 70 deg there)
    const rest = ctx.rest || 0;
    this._rest = rest;
    const regR = ((this.style.regR ?? 14) + 22 * wtp + 40 * rest) * DEG, regK = (this.style.regK ?? 0.012) + 0.02 * rest, wFlex = ((this.style.wristFlexSd ?? 25) - 10 * wtp) * (1 - 0.6 * rest) * DEG, wDev = (14 - 4 * wtp) * DEG;
    const IB = this.style.indexBase, ibW = IB && this.ibLocal ? (1 - rest) * (1 - smooth(clamp((L.pos - IB.fade[0]) / (IB.fade[1] - IB.fade[0]), 0, 1))) : 0;
    const KN = this.style.knuckles;
    const evalX = (x, iters, commit) => {
      const hp = this.handPose(base, x.slice(0, 3), x.slice(3, 6));
      const sol = ctx.arm.solve(ctx.S, hp.W, hp.Rh, ctx.pole, { poleWeight: ctx.poleWeight ?? 1.2, coarse: !commit });
      // the hand where the arm put it (reach shortfall moves it along the shoulder-wrist line)
      const handW = { R: hp.Rh, p: sol.W };
      const fin = this.solveFingers(L, T, handW, this.metaFrom(handW), targets, thumbT, iters, commit);
      const r = [];
      for (const f of fin.report) {
        r.push((f.pen_mm || 0) / 2, (f.ovl_mm || 0) / 2);     // the hand rises / turns so no phalanx goes into the board or a neighbour
        if (f.finger === 0) { r.push(f.err_mm / (thumbT.w > 0.5 ? 0.5 : 3)); continue; }
        const w = f.down > 0.45 ? 1 / (this.style.padSd ?? 0.3) : 1 / (this.style.hoverSd ?? 4);     // mm scale: pressing pads 0.3 mm, hovering 4 mm (violin 8: the higher hover of round 5 must not pull the frame off the stops)
        r.push(f.err_mm * w);
        // comfort: MCP 25..65, PIP 35..95, DIP 5..50 (deg), abduction within +-15
        const a = f.anat, band = (v, lo, hi, s) => (v < lo ? (lo - v) / s : v > hi ? (v - hi) / s : 0);
        // thumb position: fingers stand arched on their tips (DIP flexed, no collapsed end joint); the bands weigh more
        const B = this.style.bands || BANDS, kb = (1 + wtp) * (B.w ?? 1), dipLo = B.dip[0] + 15 * wtp * (f.down > 0.45 ? 1 : 0);
        r.push(kb * band(a.mcpFlex, B.mcp[0], B.mcp[1], B.s), kb * band(a.pipFlex, B.pip[0], B.pip[1], B.s), kb * band(a.dipFlex, dipLo, B.dip[1], B.s), band(Math.abs(a.mcpAbd), 0, 15, 8));
      }
      // violin / viola (round 5): the radial side of the index base lightly at the neck's side (Galamian: the neck rests in the
      // crook between the thumb and the index base) - fading out from 4th position, where the hand goes onto the shoulder
      // violin / viola (round 5): the base knuckles about level with the top of the board, the knuckle line nearly parallel
      // to it (rising a little towards the pinky): style.knuckles { h, sdH, rise, sdRise } (m); faded like the index base
      if (KN && ibW > 0) {
        const mw = this.metaFrom(handW), hk = [0, 3].map((k) => { const q = m3.tmulv(T.R, v3.sub(v3.add(mw[k].p, m3.mulv(mw[k].R, this.fingers[k].bones[0].lp)), T.p)); const hw = this.inst.boardHalfWidth(q[1]); return q[2] - this.inst.boardZ(clamp(q[0], -hw, hw), q[1]); });
        r.push(ibW * ((hk[0] + hk[1]) / 2 - KN.h) / KN.sdH, ibW * (hk[1] - hk[0] - KN.rise) / KN.sdRise);
      }
      if (ibW > 0) { const q = m3.tmulv(T.R, v3.sub(v3.add(handW.p, m3.mulv(handW.R, this.ibLocal)), T.p)), d = this.inst.neckDist(q); this._ibGap = d; r.push(d !== null ? ibW * (d - IB.gap) / IB.sd : 0); }
      { const pp = this.palmBoardPen(T, handW); this._palmPen = pp; r.push(pp > 0.0015 ? (pp - 0.0015) / 0.001 : 0); }
      const w = sol.wrist;
      r.push(w.flex / wFlex, w.dev / wDev, Math.max(0, Math.abs(w.twist) - 50 * DEG) / (15 * DEG), sol.short * 1000 / 2);
      if (ctx.bodyCloud && this.style.heelClear !== null) { const hc = this.heelClear(T, handW, sol, ctx.bodyCloud); const hcl = this.style.heelClear ?? HEEL_CLEAR; r.push(hc < hcl ? (hcl - hc) / (+process.env.HEELW || 0.0005) : 0); }
      // stay near the technique frame, and near the previous frame's solution (temporal coherence: no jitter)
      r.push(...x.slice(0, 3).map((v) => v / regK), ...x.slice(3, 6).map((v) => v / regR));
      if (this.prevX) r.push(...x.slice(0, 3).map((v, i) => (v - this.prevX[i]) / 0.004), ...x.slice(3, 6).map((v, i) => (v - this.prevX[i + 3]) / (4 * DEG)));
      return { r, sol, fin, hp };
    };
    let x = this.prevX ? this.prevX.slice() : [0, 0, 0, 0, 0, 0];
    let cur = evalX(x, 10, false), e = cur.r.reduce((a, b) => a + b * b, 0);
    for (let it = 0; it < 6; it++) {
      const J = [];
      for (let j = 0; j < 6; j++) {
        const h = j < 3 ? 0.0004 : 0.006;
        const x2 = x.slice(); x2[j] += h;
        const r2 = evalX(x2, 6, false).r;
        J.push(r2.map((v, i) => (v - cur.r[i]) / h));
      }
      const A = J.map((a) => J.map((b) => a.reduce((s2, v, i) => s2 + v * b[i], 0)));
      for (let k = 0; k < 6; k++) A[k][k] += 1e-3 + A[k][k] * 0.05;
      const g = J.map((a) => -a.reduce((s2, v, i) => s2 + v * cur.r[i], 0));
      const dx = solveLin(A, g);
      if (!dx) break;
      let step = 1, ok = false;
      for (let ls = 0; ls < 4; ls++) {
        const x2 = x.map((v, i) => v + dx[i] * step);
        const c2 = evalX(x2, 10, false), e2 = c2.r.reduce((a, b) => a + b * b, 0);
        if (e2 < e) { x = x2; cur = c2; e = e2; ok = true; break; }
        step *= 0.5;
      }
      if (!ok) break;
    }
    this.prevX = x;
    const fin = evalX(x, 30, true);
    const locals = { ...ctx.arm.locals(ctx.Rclav, fin.sol, fin.hp.Rh), ...fin.fin.locals };
    const heel = ctx.bodyCloud && this.style.heelClear !== null ? this.heelClear(T, { R: fin.hp.Rh, p: fin.sol.W }, fin.sol, ctx.bodyCloud) : null;
    return { locals, report: fin.fin.report, sol: fin.sol, base, x, heel };
  }

  thumbTarget(L, T) {
    const inst = this.inst, st = this.style;
    const s = clamp(Math.round(L.string), 0, inst.n - 1);
    let vib = 0;
    if (L.vibrato && L.vibrato.finger && L.vibrato.cents) vib = this.vibTravel(L) * st.vibHand;
    const d = inst.stopDist(s, L.pos + (st.thumbAtFinger - 1)) - vib;
    let y = Math.max(inst.stringPoint(s, d)[1], inst.spec.neck.heel_y + 0.01), phi = st.thumbPhi;
    if (st.thumbHigh) {
      // violin / viola by position (round 5, user feedback; Galamian, Flesch, Fischer): 1st-3rd the thumb opposite fingers 1-2 on
      // the neck's G side; from 4th it travels with the hand to the heel and stays there (the palm's base touches the rib); from 5th
      // up it goes round under the neck at the heel, its side against the junction of neck and body, while the hand goes over the
      // shoulder
      const TH = st.thumbHigh, hp = smooth(clamp((L.pos - TH.from) / (TH.to - TH.from), 0, 1));
      phi = lerp(st.thumbPhi, TH.phi, hp);
      y = Math.max(y, inst.spec.neck.heel_y + lerp(0.01, TH.dy, hp));
    }
    const { p, n } = inst.neckSurface(y, inst.trebleSign * phi * DEG);
    const w = this.tpw(L);
    if (w <= 0) return { target: v3.add(m3.mulv(T.R, p), T.p), n: m3.mulv(T.R, n), w: 0 };
    // across strings s and s+1 at the thumb's stop: resting on the strings (down 0.5) .. pressing them to the board (1)
    const ths = L.thumb.stop, sm = clamp(ths.string + 0.5, 0, inst.n - 1);
    const sp = inst.stop(sm, ths.semis, 0);
    const freeTop = v3.madd(sp.free, sp.n, sp.radius), hFree = v3.dot(v3.sub(freeTop, sp.top), sp.n);
    const dn = clamp(L.thumb.down ?? 1, 0, 1);
    const tp = v3.madd(sp.top, sp.n, dn >= 0.5 ? hFree * (1 - (dn - 0.5) * 2) : hFree + 0.006 * (1 - dn * 2));
    // travel around the treble edge of the board between the two places
    const ea = v3.norm(v3.perp([inst.trebleSign, 0, 0], sp.n));
    const q = v3.add(v3.lerp(p, tp, w), v3.add(v3.scale(ea, 0.022 * Math.sin(Math.PI * w)), v3.scale(sp.n, 0.01 * Math.sin(Math.PI * w))));
    const nn = v3.norm(v3.lerp(n, sp.n, w));
    return { target: v3.add(m3.mulv(T.R, q), T.p), n: m3.mulv(T.R, nn), w, es: m3.mulv(T.R, sp.dir) };
  }

  // fingers and thumb from the hand's world transform
  solveFingers(L, T, handW, metaW, targets, thumbT, iters = 30, commit = true) {
    const st = this.style;
    const out = { locals: {}, report: [] };
    const prevF = this.prev?.f;
    const inst = this.inst;
    // skin into the fingerboard (IF), soft: the deepest sample point of any phalanx below the board's surface within its width
    const boardPen = (pts, tol = 0) => {
      let worst = 0;
      for (const w of pts) {
        const q = m3.tmulv(T.R, v3.sub(w, T.p));
        if (q[1] < inst.fb.end_y || q[1] > inst.fb.nut_y || Math.abs(q[0]) > inst.boardHalfWidth(q[1]) - 0.0005) continue;
        const pen = inst.boardZ(q[0], q[1]) - q[2] - tol;
        if (pen > 0.007) continue;                               // deeper than the board: the neck under it (the thumb's place)
        if (pen > worst) worst = pen;
      }
      return worst;
    };
    // thumb position: the base of the thumb (metacarpal / proximal phalanx skin) must not hook down beside the board's treble
    // edge (round 2: up to 15 mm below the board top there): skin within 30 mm outside the edge stays above the edge's height
    const edgeHook = (fk, ch) => {
      let worst = 0;
      for (let j = 0; j < 2; j++) for (const q0 of ch.samples[j]) {
        const q = m3.tmulv(T.R, v3.sub(v3.add(fk[j].p, m3.mulv(fk[j].R, q0)), T.p));
        if (q[1] < inst.fb.end_y || q[1] > inst.fb.nut_y) continue;
        const hw = inst.boardHalfWidth(q[1]), out = q[0] * inst.trebleSign - hw;
        if (out < -0.002 || out > 0.03) continue;
        const pen = inst.boardZ(inst.trebleSign * (hw - 0.0005), q[1]) - 0.002 - q[2];
        if (pen > worst) worst = pen;
      }
      return worst;
    };
    this._edgeHook = edgeHook;
    let capsPrev = null, ordPrev = null;
    const solved = [];
    // Fingers never cross (round 5, user feedback twice: the 2nd and 3rd in fast moves; in m7 the index tucked under the middle
    // finger while both pressed, which an along-the-string tip check did not see). Between neighbours, pressed or lifted:
    //  * lateral order in the hand's own frame: along the knuckle line (index -> pinky), the later finger's tip, distal phalanx,
    //    DIP and middle phalanx stay at least SEP_GAP beyond the earlier finger's (4 mm when both press - semitone stops in high
    //    positions are close -, 7 mm otherwise);
    //  * no skin into the neighbour: the middle / distal phalanx skin samples of either finger against the other's capsules
    //    (both directions), 3 mm skin give allowed when both press (fingertips squeezed side by side).
    const lat = (() => { const a = v3.add(metaW[0].p, m3.mulv(metaW[0].R, this.fingers[0].bones[0].lp)), b = v3.add(metaW[3].p, m3.mulv(metaW[3].R, this.fingers[3].bones[0].lp)); return v3.norm(v3.sub(b, a)); })();
    this._lat = lat; this._sepNext = null;
    const sepPts = (ch, fk) => { const tip = ch.tip(fk[2]); return [tip, v3.lerp(fk[2].p, tip, 0.5), fk[2].p, v3.lerp(fk[1].p, fk[2].p, 0.5)]; };
    // residual parts (metres, >= 0) for the pair (earlier A, later B); gap 0 / tol 0 measures a true crossing / penetration
    const sepViol = (chA, fkA, chB, fkB, gap, tol) => {
      const a = sepPts(chA, fkA), b = sepPts(chB, fkB);
      const out = a.map((x, j) => Math.max(0, gap - v3.dot(v3.sub(b[j], x), lat)));
      out.push(Math.max(0, chB.overlap(fkB, chA.capsules(fkA)) - tol), Math.max(0, chA.overlap(fkA, chB.capsules(fkB)) - tol));
      return out;
    };
    const SEP = (downA, downB) => (downA > 0.45 && downB > 0.45 ? { gap: 0.004, tol: 0.003 } : { gap: 0.007, tol: 0.0005 });     // pressing fingertips squeeze up to 3 mm side by side
    const SEP_W = process.env.SEP_OFF ? 0 : 1 / 0.0001;       // as stiff as a pressing pad's position (SEP_OFF: measure only)
    this.fingers.forEach((ch, k) => {
      const fs = this._LF?.[k] || L.fingers[k];
      const tg = targets[k];
      const parent = metaW[k];
      // a free finger in thumb position (usually the pinky) rests curled: its hover place matters little
      // rest position (violin / viola on the lap, round 4): lifted fingers relax around the neck, their hover place is loose
      const restW = this._rest > 0.05 && tg.down < 0.45 ? this._rest : 0;
      const loose = Math.max(fs.role === 'free' ? this.tpw(L) : 0, restW);
      const wPos = tg.down > 0.45 ? 1 / 0.0001 : lerp(lerp(1 / 0.0015, 1 / 0.02, loose), 1 / 0.0001, tg.down / 0.45);
      const hov = ch.fromAnat({ ...st.hoverCurl, mcpAbd: 0 });
      // the brain's contact style (round 3 contract): the end phalanx's angle to the board per finger (fingers[i].contact.approach;
      // flat pad vs upright tip); without it the style's fixed angle
      const appr = fs.contact && Number.isFinite(fs.contact.approach) ? clamp(fs.contact.approach, 20, 85) : st.approach;
      const cosA = Math.cos((90 - appr) * DEG);
      const padTol = tg.down > 0.45 ? 0.0025 : 0;        // a pressing pad is compressed on the board beside the string (and deeper in extensions)
      const resid = (fk, th) => {
        const T3 = fk[2];
        const sp = ch.support(T3, ch.seg3, v3.neg(tg.n));
        const r = v3.sub(sp, tg.target).map((v) => v * wPos);
        const a3 = ch.axis3(T3);
        r.push((v3.dot(a3, v3.neg(tg.n)) - cosA) * 4 * (0.3 + tg.down));
        const fx = m3.mulv(fk[1].R, ch.c.local[2].flex);
        r.push((1 - Math.abs(v3.dot(fx, tg.es))) * 2);
        const an = ch.anat(th);
        r.push(((an.dipFlex - (st.dipRatio ?? 0.55) * an.pipFlex) * DEG) * 0.6 * tg.down);
        r.push(th[1] * 0.4);
        for (const j of [0, 2, 3]) r.push((th[j] - hov[j]) * 0.25 * (1 - tg.down) + (th[j] - hov[j]) * 0.03);
        if (prevF?.[k]) { const wt = (tg.down > 0.45 ? 0.3 : 1) / (3 * DEG); for (let j = 0; j < 4; j++) r.push((th[j] - prevF[k][j]) * wt * 0.05); }
        // collisions on the real skin: no phalanx into the board, not into the previous finger
        r.push(boardPen(ch.skinPoints(fk), padTol) / 0.0015);
        // never cross the previous finger (pressed or lifted; see SEP above); the next finger is checked in the sweeps below
        if (ordPrev) { const g = SEP(ordPrev.down, tg.down); for (const v of sepViol(ordPrev.ch, ordPrev.fk, ch, fk, g.gap, g.tol)) r.push(v * SEP_W); } else for (let j = 0; j < 6; j++) r.push(0);
        if (this._sepNext?.[k]) { const nx = this._sepNext[k], g = SEP(tg.down, nx.down); for (const v of sepViol(ch, fk, nx.ch, nx.fk, g.gap, g.tol)) r.push(v * SEP_W); } else for (let j = 0; j < 6; j++) r.push(0);
        // rest: the curled fingers stay 2 mm off the instrument's real surface (neck, board edge, ribs); round 3 had the
        // fingertips 7 mm into the board's edge there
        if (restW && this.instCloud) { let pen = 0; for (const w of ch.skinPoints(fk)) { const q = this.instCloud.nearest(m3.tmulv(T.R, v3.sub(w, T.p)), 0.012); if (q && 0.002 - q.d > pen) pen = 0.002 - q.d; } r.push(restW * pen / 0.001); }
        return r;
      };
      const th0 = prevF?.[k] || hov;
      const sol = ch.solve(parent, th0, resid, iters);
      // temporal coherence (no pops): a step over the limit is re-solved near the previous frame (pressing: kept only if the
      // contact holds within 0.3 mm) or velocity-limited (lifted / hovering fingers lag a frame rather than jump). A finger
      // dropping onto / lifting off the string within the frame (down changes by > 0.25) may move faster.
      if (prevF?.[k]) {
        const drop = this.prevDown ? Math.abs(fs.down - this.prevDown[k]) > 0.25 : false;
        const free = sol.th;
        sol.th = coherentStep(ch, parent, sol.th, prevF[k], resid, tg.down > 0.45, (drop ? 40 : 12) * DEG, iters,
          (fk2) => v3.dist(ch.support(fk2[2], ch.seg3, v3.neg(tg.n)), tg.target));
        // never cross: if the lagging (velocity-limited) finger would go through its neighbour, the fast move wins
        if (sol.th !== free && ordPrev && Math.max(...sepViol(ordPrev.ch, ordPrev.fk, ch, ch.fk(parent, sol.th), 0, 0)) > 0.0005) sol.th = free;
      }
      const fk = ch.fk(parent, sol.th);
      const ovl = capsPrev ? ch.overlap(fk, capsPrev) : 0;
      capsPrev = ch.capsules(fk);
      ordPrev = { ch, fk, down: tg.down };
      const lr = ch.locals(sol.th);
      ch.c.names.forEach((n, j) => { out.locals[n] = lr[j]; });
      const sp = ch.support(fk[2], ch.seg3, v3.neg(tg.n));
      out.report.push({ finger: k + 1, ovl_mm: ovl * 1000, cross_mm: 0, pen_mm: boardPen(ch.skinPoints(fk), padTol) * 1000, down: tg.down, role: fs.role, err_mm: v3.dist(sp, tg.target) * 1000, along_mm: v3.dot(v3.sub(sp, tg.target), tg.es) * 1000, anat: ch.anat(sol.th), th: sol.th, contact: sp, target: tg.target });
      solved[k] = { ch, parent, resid, tg, fs, padTol, k };
    });
    // sweeps: the sequential pass only moved each finger away from the one before it; now every finger is re-solved against both
    // neighbours as they stand (Gauss-Seidel, up to 3 sweeps) wherever a pair still crosses or touches beyond the allowance
    const fkOf = (k2) => solved[k2].ch.fk(solved[k2].parent, out.report[k2].th);
    const pairBad = (k2) => { const A = solved[k2], B = solved[k2 + 1], g = SEP(A.tg.down, B.tg.down); return Math.max(...sepViol(A.ch, fkOf(k2), B.ch, fkOf(k2 + 1), g.gap, g.tol)); };
    // JOINT (opt-in, SEP_JOINT=1): one refinement of all four fingers together (16 joint parameters) - each finger's own residual, the three
    // pair separations and a frame-to-frame proximity term in one damped least-squares solve - instead of re-solving the fingers
    // one at a time (those sweeps flipped end joints: 137-150 pop frames). Runs only when a pair crosses / touches too much.
    const JOINT = !!process.env.SEP_JOINT && !process.env.SEP_OFF;     // opt-in (experimental): fewer crossings, more pops than the sweeps; needs the hand frame in the solve
    if (JOINT && [0, 1, 2].some((k2) => pairBad(k2) > 0.0003)) {
      const ths = [0, 1, 2, 3].map((k2) => out.report[k2].th.slice());
      const drop = [0, 1, 2, 3].map((k2) => (this.prevDown ? Math.abs((this._LF?.[k2] || L.fingers[k2]).down - this.prevDown[k2]) > 0.25 : true));
      ordPrev = null; this._sepNext = null;          // the finger residuals without their own neighbour terms (zeros)
      const resAll = (T4) => {
        const fks = T4.map((th, k2) => solved[k2].ch.fk(solved[k2].parent, th));
        const r = [];
        T4.forEach((th, k2) => { for (const v of solved[k2].resid(fks[k2], th)) r.push(v); });
        for (let k2 = 0; k2 < 3; k2++) { const g = SEP(solved[k2].tg.down, solved[k2 + 1].tg.down); for (const v of sepViol(solved[k2].ch, fks[k2], solved[k2 + 1].ch, fks[k2 + 1], g.gap, g.tol)) r.push(v * SEP_W); }
        T4.forEach((th, k2) => { const pf = prevF?.[k2]; if (pf && !drop[k2]) for (let j = 0; j < 4; j++) r.push((th[j] - pf[j]) / ((+process.env.JPROX || 15) * DEG)); else for (let j = 0; j < 4; j++) r.push(0); });
        return r;
      };
      let X = ths.flat(), r0 = resAll(ths), e0 = r0.reduce((q, v) => q + v * v, 0);
      const unflat = (x) => [0, 1, 2, 3].map((k2) => solved[k2].ch.clampP(x.slice(k2 * 4, k2 * 4 + 4)));
      for (let it = 0; it < (commit ? 14 : 3); it++) {
        const J = [];
        for (let j = 0; j < 16; j++) { const x2 = X.slice(); x2[j] += 1e-4; const r2 = resAll(unflat(x2)); J.push(r2.map((v, i) => (v - r0[i]) / 1e-4)); }
        const A = J.map((c1) => J.map((c2) => c1.reduce((q, v, i) => q + v * c2[i], 0)));
        for (let q = 0; q < 16; q++) A[q][q] += 1e-4 + A[q][q] * 1e-3;
        const g = J.map((c1) => -c1.reduce((q, v, i) => q + v * r0[i], 0));
        const dx = solveLin(A, g); if (!dx) break;
        let ok = false, step = 1;
        for (let ls = 0; ls < 6; ls++) { const x2 = unflat(X.map((v, i) => v + dx[i] * step)).flat(); const r2 = resAll(unflat(x2)), e2 = r2.reduce((q, v) => q + v * v, 0); if (e2 < e0) { X = x2; r0 = r2; e0 = e2; ok = true; break; } step *= 0.5; }
        if (!ok) break;
      }
      unflat(X).forEach((th, k2) => {
        const A2 = solved[k2], fk2 = A2.ch.fk(A2.parent, th), lr2 = A2.ch.locals(th);
        A2.ch.c.names.forEach((n, j) => { out.locals[n] = lr2[j]; });
        const sp2 = A2.ch.support(fk2[2], A2.ch.seg3, v3.neg(A2.tg.n));
        Object.assign(out.report[k2], { th, anat: A2.ch.anat(th), contact: sp2, err_mm: v3.dist(sp2, A2.tg.target) * 1000, along_mm: v3.dot(v3.sub(sp2, A2.tg.target), A2.tg.es) * 1000 });
      });
    }
    for (let sw = 0; sw < (process.env.SEP_OFF || JOINT ? 0 : commit ? 3 : 1); sw++) {
      const bad = [0, 1, 2].filter((k2) => pairBad(k2) > 0.0003);
      if (!bad.length) break;
      const todo = new Set(); for (const k2 of bad) { todo.add(k2); todo.add(k2 + 1); }
      for (const k2 of [...todo].sort((a2, b2) => (solved[a2].tg.down > 0.45) - (solved[b2].tg.down > 0.45))) {      // lifted ones first
        const A = solved[k2];
        ordPrev = k2 > 0 ? { ch: solved[k2 - 1].ch, fk: fkOf(k2 - 1), down: solved[k2 - 1].tg.down } : null;
        this._sepNext = { [k2]: k2 < 3 ? { ch: solved[k2 + 1].ch, fk: fkOf(k2 + 1), down: solved[k2 + 1].tg.down } : null };
        const s2 = A.ch.solve(A.parent, out.report[k2].th, A.resid, Math.max(8, iters >> 1));
        const fk2 = A.ch.fk(A.parent, s2.th), lr2 = A.ch.locals(s2.th);
        A.ch.c.names.forEach((n, j) => { out.locals[n] = lr2[j]; });
        const sp2 = A.ch.support(fk2[2], A.ch.seg3, v3.neg(A.tg.n));
        Object.assign(out.report[k2], { th: s2.th, anat: A.ch.anat(s2.th), contact: sp2, err_mm: v3.dist(sp2, A.tg.target) * 1000, along_mm: v3.dot(v3.sub(sp2, A.tg.target), A.tg.es) * 1000 });
      }
      this._sepNext = null;
    }
    // measurement on the real skin (metrics): true crossing (lateral order < 0) and skin into the neighbour beyond 1.5 mm
    for (let k2 = 0; k2 < 3; k2++) {
      const v = sepViol(solved[k2].ch, fkOf(k2), solved[k2 + 1].ch, fkOf(k2 + 1), 0, 0);
      out.report[k2 + 1].cross_mm = Math.max(...v.slice(0, 4)) * 1000;
      out.report[k2 + 1].sep_pen_mm = Math.max(v[4], v[5]) * 1000;
    }
    // thumb: pad lightly on the neck
    const ch = this.thumb;
    const tw = thumbT.w || 0;
    const pref = ch.fromAnat({ cmcFlex: 10 + 15 * tw, cmcAbd: 15 + 15 * tw, mcpFlex: 24 - 14 * tw, ipFlex: 30 - 20 * tw, cmcRoll: 0 });
    const resid = (fk, th) => {
      const sp = ch.support(fk[2], ch.seg3, v3.neg(thumbT.n));
      const r = v3.sub(sp, thumbT.target).map((v) => v * 2000);
      // in thumb position the end phalanx lies across the strings
      if (tw > 0 && thumbT.es) r.push(v3.dot(ch.axis3(fk[2]), thumbT.es) * 3 * tw);
      for (let j = 0; j < 5; j++) r.push((th[j] - pref[j]) * 0.08);
      if (this.prev?.t) for (let j = 0; j < 5; j++) r.push((th[j] - this.prev.t[j]) / (3 * DEG) * 0.05);
      r.push(boardPen(ch.skinPoints(fk)) / 0.0015);
      // thumb position: the base of the thumb stays above the board's treble edge (no hook down beside the board)
      if (tw > 0.05) r.push(edgeHook(fk, ch) * tw / 0.0015);
      return r;
    };
    const prevT = this.prev?.t;
    const sol = ch.solve(handW, prevT || pref, resid, iters);
    if (prevT) sol.th = coherentStep(ch, handW, sol.th, prevT, resid, tw > 0.9 && (L.thumb?.down ?? 0) > 0.45, 12 * DEG, iters,
      (fk2) => v3.dist(ch.support(fk2[2], ch.seg3, v3.neg(thumbT.n)), thumbT.target));
    const lr = ch.locals(sol.th);
    ch.c.names.forEach((nm, j) => { out.locals[nm] = lr[j]; });
    const fk = ch.fk(handW, sol.th);
    const sp = ch.support(fk[2], ch.seg3, v3.neg(thumbT.n));
    out.report.push({ finger: 0, hook_mm: tw > 0.3 ? +(edgeHook(fk, ch) * 1000).toFixed(1) : 0, pen_mm: boardPen(ch.skinPoints(fk)) * 1000, err_mm: v3.dist(sp, thumbT.target) * 1000, anat: ch.anat(sol.th), th: sol.th, contact: sp, target: thumbT.target });
    if (commit) { this.prev = { f: out.report.slice(0, 4).map((r) => r.th), t: sol.th }; this.prevDown = (this._LF || L.fingers).map((f) => f.down); this._trial = null; }
    else this._trial = { f: out.report.slice(0, 4).map((r) => r.th), t: sol.th };
    return out;
  }
}

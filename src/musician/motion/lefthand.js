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
import { blendHold } from './hold.js';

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
  flatPad: { from: 0.45, to: 0.9, deg: 12, dip: -5, w: 1 },   // round 7: flat-pad requests realised flatter (_styleTarget)
  // round 7 (cello 48-53 s, barred fifths: the wrist bent back 40-70 deg): the wrist held straighter (sd 16 deg, was 25) and the heel
  // of the hand only 4 mm off the upper bout, softly (2 mm; was 8 mm at 0.5 mm) - the hand comes over instead of breaking the wrist
  wristFlexSd: 16, heelClear: 0.004, heelSd: 0.002,
  // round 8: history-free left hand (hfBuild / hfSeed / solveJoint; docs/MUSICIAN.md round 8). seed 'table': every frame is first solved
  // without temporal terms (cit iterations) from the once-per-take seed table; the mean of the last K such solutions is the frame's
  // start and target (pull pc x the temporal weights), the temporal terms x 1 / ts; it iterations. th: preferred-thumb weight (1/rad).
  // heelR: heel-clearance search radius (m). Set hf: null for the round-7 behaviour.
  // pcT: the thumb's pull x pc; thH: the thumb's velocity hinge scale (deg; 0.5 before). Measured: docs round 8.
  // start: where the frame solve starts - 'prev' (the previous frame's pose) or 'mean' (round 8 as committed). Jitter fix (after round 8):
  // the mean of canonical solutions for different states is not a valid pose, so starting there with pc 1 / pcT 3 the solve ended 4 deg
  // (p95 13) from it, somewhere else every frame: the fingers reversed direction on 15-60 % of frames (cello barre, viola high
  // positions worst). Warm start + pc 0.25 / pcT 0.75 + full temporal weight (ts 1): r7-level smoothness, the mean still pulls.
  // alt: also solve from the mean, keep that when its energy < alt x the warm-started one (0 = off).
  hf: { seed: 'table', cit: 14, th: 1.5, K: 12, pc: 0.25, pcT: 0.75, ts: 1, it: 10, thH: 0.2, start: 'prev', alt: 0.7 },
  forget: 0,                    // round 7 (experimental, off): pull towards history-free targets (solveJoint FORGET; forgetMode posture | canon) - did not make the hand path-independent, see docs
  // round 9: the cello thumb's per-joint speed (deg per frame): 8, and at most 9 while it travels into / out of thumb position (was 12,
  // growing to 40 with the change of the thumb-position weight: the thumb swung 35-43 deg in single frames at 6.0, 9.8, 28 and 32 s;
  // four windows: thumb pop frames 20 -> 3, stops unchanged)
  thumbVLim: 8, tpThumbLim: 9,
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
  tpDome: { h: 0.040, sd: 0.003 },                              // round 7: palm centre above the board in thumb position (m)
  tpCurl: { curl: { mcpFlex: 50, pipFlex: 90, dipFlex: 45 }, w: 1.2 },   // round 7: free fingers arched in thumb position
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
  // round 7: wrist straighter (sd 10 deg, was 15; whole takes had 15-20 deg mean) with more joint-solve iterations (14, was 8) so the
  // stops keep their accuracy (window 3-7 s: flexion 16 -> 11 deg, stop p95 0.13 -> 0.12 mm; with 8 iterations p95 0.56 mm)
  wristFlexSd: 10, jit: 14,
  follow: 0.8,
  high: { from: 7, to: 12, kn: 0.015, ka: -0.006, gamma: 15 },
  hoverCurl: { mcpFlex: 45, pipFlex: 65, dipFlex: 30 },
  thumbPhi: -50,
  thumbHigh: { from: 7, to: 11, phi: -10, dy: 0.016 },
  thumbAtFinger: 1.5,
  vibHand: 1.0,
  highHand: { from: 6, to: 10, h: 0.036, rise: 0.004, out: 0.040, sd: 0.003 },   // round 7: knuckles over the board in high positions (solveJoint)
  // round 7: lifted fingers in high positions - open rounded posture (curl), their hover place weighed x freeK / prepK, the end
  // phalanx's lowest skin at least `clear` above the board's top
  highOpen: { curl: { mcpFlex: 20, pipFlex: 45, dipFlex: 15 }, w: 0.8, freeK: 0.05, prepK: 0.3, clear: 0.026, sd: 0.002 },
  highPole: null,               // round 7 (tested, off): { from, to, dir } the elbow further under / to the right in high positions (performer.js) - violin_left: 49 crossed frames
  thumbHighSoft: 2000,          // round 7: thumb place weight (1/m) at full thumbHigh (2000 below 5th position); violin keeps 2000 (400 let the thumb wander 5-7 cm off the neck at 41-44 s), viola 200
  thumbVLim: 7,                 // round 7: deg per frame per thumb joint (12: the thumb popped 15-22 deg entering / leaving high positions)
  phiArm: 20,                   // round 6: joint solve - elbow swivel pulled (deg sd) towards the arm solver's own wrist-aware choice
  pad: 0.003,
};

// viola (round 7): the bigger instrument's hand reaches the high positions with a lower, softer knuckle target and a softer thumb
// place (window 9-10.6 s: the violin's 36 mm / 3 mm put the thumb 45 mm off its place at the heel and the wrist at 41 deg; this:
// stops p95 0.28 mm, wrist 14 deg, thumb -0.8 mm on the built neck (round 6: -4.3), lifted fingers open). The viola's solve is
// bistable in high positions (small changes flip it between a bent wrist and a thumb far off its place): judge on full takes.
export const VIOLA_LH = {
  ...VIOLIN_LH,
  highHand: { from: 6, to: 10, h: 0.020, rise: 0, out: 0.1, sd: 0.008 },
  highOpen: { ...VIOLIN_LH.highOpen, clear: 0.022 },
  // round 8: with the history-free solve the viola's soft high-position thumb (place 200 /m) jittered (60 pop frames): the thumb at most
  // 5 deg per frame per joint (27 pops) and the softer thumb hinge (thH 0.5; 0.2 crossed fingers on 9 frames). A firmer place (800)
  // halved the pops too but pressed the thumb 5.5 mm into the built neck (r7 2.8): kept at 200
  thumbHighSoft: 200, thumbVLim: 5,
  hf: { ...VIOLIN_LH.hf, thH: 0.5 },
};

export class LeftHand {
  constructor(rig, inst, style = CELLO_LH, sd = 'l') {
    // LH_STYLE (JSON) overrides style fields for experiments
    this.rig = rig; this.inst = inst; this.style = { ...style, ...(process.env.LH_STYLE ? JSON.parse(process.env.LH_STYLE) : {}) }; this.sd = sd;
    this.ibLocal = rig.json.palm?.[sd]?.index_base_radial || null;     // radial side of the index base (hand-bone frame)
    this.palmC = rig.json.palm?.[sd]?.centre || null;                   // palm centre (hand-bone frame)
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
    // round 8: a heel point deep inside the body (> 30 mm from every surface point) was dropped (nearest() -> null), so a hand seeded
    // inside the upper bout had no way out (canonical solves stuck at the cello barre 48-50 s); hf.heelR widens the search
    const HR = this.hfCfg()?.heelR ?? 0.03;
    // round 9 (style.heelDeep, m): a point with no surface point within HR that lies inside the cloud's box is looked up again within
    // heelDeep and counted if it is inside (signed distance < 0) - the hand no longer counts as clear when it is deep in the upper bout
    const HD = this.style.heelDeep ?? 0;
    if (HD > HR && !cloud._bb) { const lo = [1e9, 1e9, 1e9], hi = [-1e9, -1e9, -1e9]; for (const p of cloud.P) for (let i = 0; i < 3; i++) { lo[i] = Math.min(lo[i], p[i]); hi[i] = Math.max(hi[i], p[i]); } cloud._bb = { lo, hi }; }
    const inBB = (q) => q[0] > cloud._bb.lo[0] && q[0] < cloud._bb.hi[0] && q[1] > cloud._bb.lo[1] && q[1] < cloud._bb.hi[1] && q[2] > cloud._bb.lo[2] && q[2] < cloud._bb.hi[2];
    const add = (w) => { const q = m3.tmulv(T.R, v3.sub(w, T.p)); let r = cloud.nearest(q, HR); if (!r && HD > HR && inBB(q)) { r = cloud.nearest(q, HD); if (r && r.d > 0) r = null; } if (r) ds.push(r.d); };
    for (const q of this.heelPts.hand) add(v3.add(handW.p, m3.mulv(handW.R, q)));
    for (const q of this.heelPts.fore) add(v3.add(sol.E, m3.mulv(sol.Rl, q)));
    if (!ds.length) return 0.03;
    if (process.env.HEELDBG) { const nh = this.heelPts.hand.length; const mh = Math.min(...ds.slice(0, nh)), mf = Math.min(...ds.slice(nh)); this._heelDbg = [+(mh * 1000).toFixed(1), +(mf * 1000).toFixed(1)]; }
    const mn = Math.min(...ds); let a = 0; for (const d of ds) a += Math.exp(-(d - mn) / 0.002);
    return mn - 0.002 * Math.log(a);
  }
  // round 9 (cello, style.heelTop): the heel / palm / wrist skin in front of the instrument's TOP PLATE - per skin point its depth below
  // the plate's height field (IF z of the body's upward-facing surface points on a 5 mm grid, bilinear; + clearance), one residual per
  // point. The nearest-point clearance above measured a heel deep in the upper bout against the rib (its normal sideways, blocked by
  // the stops), so at the barred fifths (48-53 s) the solve stayed with the heel 18 mm inside and the wrist bent back 40-46 deg.
  heelTopVec(T, handW, sol, cloud, clear) {
    if (!this._topHF) {
      const c = 0.005, G = new Map();
      for (let i = 0; i < cloud.P.length; i++) { const p = cloud.P[i], n = cloud.N[i]; if (n[2] < 0.35) continue; const k = `${Math.floor(p[0] / c)},${Math.floor(p[1] / c)}`; if (!(G.get(k) >= p[2])) G.set(k, p[2]); }
      // one ring of dilation (cells without a point inside the outline)
      const D = new Map(G);
      for (const k of G.keys()) { const [i, j] = k.split(',').map(Number); for (const [a, b] of [[1, 0], [-1, 0], [0, 1], [0, -1]]) { const kk = `${i + a},${j + b}`; if (!D.has(kk)) { const nb = [[1, 0], [-1, 0], [0, 1], [0, -1]].map(([x, y]) => G.get(`${i + a + x},${j + b + y}`)).filter((v) => v !== undefined); if (nb.length >= 3) D.set(kk, nb.reduce((s, v) => s + v, 0) / nb.length); } } }
      this._topHF = { c, G: D };
    }
    const { c, G } = this._topHF;
    const top = (x, y) => {
      const fx = x / c - 0.5, fy = y / c - 0.5, i = Math.floor(fx), j = Math.floor(fy), u = fx - i, w = fy - j;
      const z = [G.get(`${i},${j}`), G.get(`${i + 1},${j}`), G.get(`${i},${j + 1}`), G.get(`${i + 1},${j + 1}`)];
      if (z.some((v) => v === undefined)) return null;
      return (z[0] * (1 - u) + z[1] * u) * (1 - w) + (z[2] * (1 - u) + z[3] * u) * w;
    };
    const out = [], one = (w) => { const q = m3.tmulv(T.R, v3.sub(w, T.p)), z = top(q[0], q[1]); out.push(z !== null && q[2] > z - 0.06 ? Math.max(0, z + clear - q[2]) : 0); };
    for (let i = 0; i < this.heelPts.hand.length; i += 2) one(v3.add(handW.p, m3.mulv(handW.R, this.heelPts.hand[i])));
    for (let i = 0; i < this.heelPts.fore.length; i += 2) one(v3.add(sol.E, m3.mulv(sol.Rl, this.heelPts.fore[i])));
    return out;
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

  // per palm / web skin point (every 2nd of heelPts.hand) its depth in the fingerboard's slab (m, 0 outside): a vector for the joint
  // solve (a single max() gave its least-squares step no direction)
  palmBoardVec(T, handW) {
    const inst = this.inst, out = [];
    for (let i = 0; i < this.heelPts.hand.length; i += 2) {
      const q = m3.tmulv(T.R, v3.sub(v3.add(handW.p, m3.mulv(handW.R, this.heelPts.hand[i])), T.p));
      let pen = 0;
      if (this.instCloud) {
        // violin / viola: depth into the real neck / board / upper bout (smooth signed distance; the slab test's depth cut-off
        // made the cost jump for the hand around the neck in rest position)
        if (q[1] > inst.fb.end_y - 0.02 && Math.abs(q[0]) < inst.boardHalfWidth(Math.min(q[1], inst.fb.nut_y)) + 0.02) { const d = this.instCloud.sdf(q, 0.01); if (d !== null) pen = -d; }
      } else if (q[1] >= inst.fb.end_y && q[1] <= inst.fb.nut_y && Math.abs(q[0]) <= inst.boardHalfWidth(q[1])) { pen = inst.boardZ(q[0], q[1]) - q[2]; if (pen < 0 || pen > 0.008) pen = 0; }
      out.push(pen);
    }
    return out;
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
    { const HF = this.hfCfg(); if (HF?.seed === 'table' && !this._hfTab && !this._hfBuilding) this.hfBuild(ctx.Tplay || T, ctx); }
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
        // round 7: in high positions the hand's own lean over the board (high.gamma) counts more than the forearm's line
        const st = this.style, hi = st.high ? smooth(clamp((L.pos - st.high.from) / (st.high.to - st.high.from), 0, 1)) : 0;
        const fol = lerp(st.follow, st.high?.follow ?? st.follow, hi);
        for (let pass = 0; pass < 2; pass++) {
          const sol = ctx.arm.solve(ctx.S, base.W, base.Rh, ctx.pole, { poleWeight: ctx.poleWeight ?? 1.2, coarse: true });
          const fore = v3.norm(v3.sub(base.K, sol.E)), ax0 = m3.mulv(T.R, this.frameIF(L).axis);
          base = this.handTarget(L, T, v3.norm(v3.lerp(ax0, fore, fol * (1 - (ctx.rest || 0)))));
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
    // round 6: one joint solve of the hand frame, the four fingers and the thumb (solveJoint); the round-5 nested solve below
    // (frame outside, fingers one at a time inside) stays for the first frame of a take (it seeds the joint solve) and for
    // comparison (LH_R5=1)
    // first frame of a take / window: the round-5 solve seeds it, then the joint solve settles it without its temporal terms (a cold
    // seed was 10 mm off on the cello and the velocity limits made it crawl back over ~30 frames)
    if (this.hfCfg()?.seed === 'table' && this._hfTab && !this._hfBuilding && !(this.prev && this.prevX)) {
      const sd = this.hfSeed(L, this.orderedFingers(L), ctx);
      this._hfSet({ x6: sd.slice(0, 6), phi: sd[6], f: [0, 1, 2, 3].map((k) => sd.slice(7 + 4 * k, 11 + 4 * k)), t: sd.slice(23, 28) });
    }
    if (!process.env.LH_R5 && !(this.prev && this.prevX) && !this._seeding) {
      this._seeding = true; this.solve(L, T, ctx); this._seeding = false;
      this._settle = true; let res; for (let i = 0; i < 6; i++) res = this.solve(L, T, ctx); this._settle = false;
      return res;
    }
    if (!process.env.LH_R5 && this.prev && this.prevX) return this.solveJoint(L, T, ctx, { base, LF, targets, thumbT, wtp, rest, regR, regK, wFlex, wDev, IB, ibW, KN });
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
      if (ctx.bodyCloud && this.style.heelClear !== null) { const hc = this.heelClear(T, handW, sol, ctx.bodyCloud); const hcl = this.style.heelClear ?? HEEL_CLEAR; r.push(hc < hcl ? (hcl - hc) / (+process.env.HEELW || this.style.heelSd || 0.0005) : 0); }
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
    this._thumbHigh = 0;
    if (st.thumbHigh) {
      // violin / viola by position (round 5, user feedback; Galamian, Flesch, Fischer): 1st-3rd the thumb opposite fingers 1-2 on
      // the neck's G side; from 4th it travels with the hand to the heel and stays there (the palm's base touches the rib); from 5th
      // up it goes round under the neck at the heel, its side against the junction of neck and body, while the hand goes over the
      // shoulder
      const TH = st.thumbHigh, hp = smooth(clamp((L.pos - TH.from) / (TH.to - TH.from), 0, 1));
      phi = lerp(st.thumbPhi, TH.phi, hp);
      this._thumbHigh = hp;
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
    // (round 6: the joint solve has its own _edgeHookT)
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

  // ------------------------------------------------------------------------------------------------------------------------
  // Round 6: ONE solve per frame of the hand frame (6), the four fingers (4 x 4) and the thumb (5) together.
  //
  // Round 5 solved the frame outside and each finger inside on its own, then re-solved neighbours that crossed one at a time;
  // in high positions (semitones 8-12 mm apart, narrower than two fingertips) that could not fit them and the re-solves flipped
  // end joints. Here every residual is in one damped least-squares problem: the stops (0.1 mm scale), the skin-level
  // no-crossing / no-penetration between neighbours (same scale: hard), the no-touch on the neighbouring strings (hard), the
  // brain's contact style (approach / lean / slant, soft), comfort bands, wrist, the technique frame and - temporal coherence -
  // a pull to the previous frame plus a velocity hinge (no joint may turn more than LH_VLIM deg per frame, 40 for a finger
  // dropping onto / lifting off the string within the frame). Warm-started from the previous frame (the branch stays), the
  // frame can turn / roll / spread so that the fingers fit. Jacobian by blocks (a finger's parameters touch only its own
  // residuals and its two neighbour pairs), so a frame costs ~6 full evaluations per iteration instead of nested solves.
  _boardPen(T, pts, tol = 0) {
    const inst = this.inst; let worst = 0;
    for (const w of pts) {
      const q = m3.tmulv(T.R, v3.sub(w, T.p));
      if (q[1] < inst.fb.end_y || q[1] > inst.fb.nut_y || Math.abs(q[0]) > inst.boardHalfWidth(q[1]) - 0.0005) continue;
      const pen = inst.boardZ(q[0], q[1]) - q[2] - tol;
      if (pen > 0.007) continue;
      if (pen > worst) worst = pen;
    }
    return worst;
  }
  _edgeHookT(T, fk, ch) {
    const inst = this.inst; let worst = 0;
    for (let j = 0; j < 2; j++) for (const q0 of ch.samples[j]) {
      const q = m3.tmulv(T.R, v3.sub(v3.add(fk[j].p, m3.mulv(fk[j].R, q0)), T.p));
      if (q[1] < inst.fb.end_y || q[1] > inst.fb.nut_y) continue;
      const hw = inst.boardHalfWidth(q[1]), out = q[0] * inst.trebleSign - hw;
      if (out < -0.002 || out > 0.03) continue;
      const pen = inst.boardZ(inst.trebleSign * (hw - 0.0005), q[1]) - 0.002 - q[2];
      if (pen > worst) worst = pen;
    }
    return worst;
  }
  // the pair (earlier A, later B) as lefthand.solveFingers' sepViol: lateral order along the knuckle line `lat` of tip, distal
  // phalanx, DIP and middle phalanx (>= gap), and skin samples into the other's capsules (<= tol), both ways (metres, >= 0)
  _sepViol(lat, chA, fkA, chB, fkB, gap, tol) {
    const pts = (ch, fk) => { const tip = ch.tip(fk[2]); return [tip, v3.lerp(fk[2].p, tip, 0.5), fk[2].p, v3.lerp(fk[1].p, fk[2].p, 0.5)]; };
    const a = pts(chA, fkA), b = pts(chB, fkB);
    const out = a.map((x, j) => Math.max(0, gap - v3.dot(v3.sub(b[j], x), lat)));
    out.push(Math.max(0, chB.overlap(fkB, chA.capsules(fkA)) - tol), Math.max(0, chA.overlap(fkA, chB.capsules(fkB)) - tol));
    return out;
  }
  // the same as a vector for the solver: the 4 order points, then every middle / end phalanx skin sample's penetration into the
  // other finger's capsules (both ways) - one residual per sample, so the least-squares step sees every active contact (a single
  // max() over the samples stalled the joint solve)
  _sepVec(lat, chA, fkA, chB, fkB, gap, tol) {
    const pts = (ch, fk) => { const tip = ch.tip(fk[2]); return [tip, v3.lerp(fk[2].p, tip, 0.5), fk[2].p, v3.lerp(fk[1].p, fk[2].p, 0.5)]; };
    const a = pts(chA, fkA), b = pts(chB, fkB);
    const out = a.map((x, j) => Math.max(0, gap - v3.dot(v3.sub(b[j], x), lat)));
    const pen = (ch, fk, caps) => {
      for (let j = 1; j < 3; j++) for (const q of ch.samples[j]) {
        const p = v3.add(fk[j].p, m3.mulv(fk[j].R, q));
        let worst = 0;
        for (const c of caps) {
          const ab = v3.sub(c.b, c.a), t = clamp(v3.dot(v3.sub(p, c.a), ab) / v3.dot(ab, ab), 0, 1);
          const d = (c.r - 0.0008) - v3.dist(p, v3.madd(c.a, ab, t));
          if (d > worst) worst = d;
        }
        out.push(Math.max(0, worst - tol));
      }
    };
    pen(chB, fkB, chA.capsules(fkA)); pen(chA, fkA, chB.capsules(fkB));
    return out;
  }
  // The brain's finger contact (round-3 contract, docs/MUSICIAN.md "Finger contact") as a target for the end phalanx: its
  // direction from the tip towards the DIP (`u`) and the finger's plane (`g` lies in it, across `u`).
  //  * approach: the end phalanx's angle to the board (flat -> pad, upright -> tip). The contact point is the end phalanx's skin
  //    point deepest towards the board (soft support), so a flatter finger slides the contact from behind the nail onto the pad
  //    middle on the real skin by itself;
  //  * lean (-1..1, 1 = LEAN deg): a roll about the string, + the finger's body over the higher (treble-side) neighbour. The
  //    finger comes from the side its knuckle is on, so a lean towards that side lowers the end phalanx and away raises it;
  //  * slant (-1..1, 1 = SLANT deg): a tilt about the across-string axis, + the finger's body towards the bridge (Fischer's fan:
  //    the 1st finger leans towards the scroll, the 4th towards the bridge); it also rolls the pad so the contact comes onto the
  //    pad's side - which is what lets semitone neighbours in high positions stand side by side.
  _styleTarget(k, fs, tg, T, base) {
    const st = this.style, ts = this.inst.trebleSign;
    const n = tg.n, es = tg.es, eb = v3.neg(es);
    const eaT = v3.norm(v3.perp(m3.mulv(T.R, [ts, 0, 0]), n));
    const mw = this.metaFrom({ R: base.Rh, p: base.W })[k];
    const mcp = v3.add(mw.p, m3.mulv(mw.R, this.fingers[k].bones[0].lp));
    const side = v3.dot(v3.sub(mcp, tg.target), eaT) >= 0 ? 1 : -1;
    const c = fs.contact || {};
    let appr = Number.isFinite(c.approach) ? clamp(c.approach, 20, 85) : st.approach;
    // round 7: the rig's fingertip is round and rigid (a real pulp flattens and the contact spreads back), so a request for a flat
    // pad is realised flatter than the brain's angle: from flat `from` the end phalanx goes towards `deg` to the board and the end
    // joint straightens (fingerEval), so the string meets the pad several mm behind the tip (round 6: 1.2 -> 2.9 mm only)
    const FA = st.flatPad, fl = Number.isFinite(c.flat) ? c.flat : 0;
    const fw = FA && fs.down > 0.45 ? smooth(clamp((fl - FA.from) / (FA.to - FA.from), 0, 1)) : 0;
    if (fw) appr = lerp(appr, Math.min(appr, FA.deg), fw);
    const lean = clamp(Number.isFinite(c.lean) ? c.lean : 0, -1, 1), slant = clamp(Number.isFinite(c.slant) ? c.slant : 0, -1, 1);
    const e = clamp(appr - side * lean * (st.leanDeg ?? 15), 15, 100) * DEG;
    let u = v3.add(v3.scale(eaT, side * Math.cos(e)), v3.scale(n, Math.sin(e)));
    let f = es;
    let a = eaT; if (v3.dot(v3.cross(a, n), eb) < 0) a = v3.neg(a);
    if (slant) { const R = m3.axisAngle(a, slant * (st.slantDeg ?? 15) * DEG); u = m3.mulv(R, u); f = m3.mulv(R, f); }
    return { u, g: v3.norm(v3.cross(f, u)), n, eb, e: e / DEG, side, fw };
  }
  // smallest signed distance (m) of the thumb's proximal / distal phalanx skin to the instrument's built surface (neck, heel,
  // upper bout); soft-min so it moves continuously between surface points
  _thumbInst(T, fk) {
    const ch = this.thumb, ds = [];
    for (let j = 1; j < 3; j++) for (const q0 of ch.samples[j]) { const d = this.instCloud.sdf(m3.tmulv(T.R, v3.sub(v3.add(fk[j].p, m3.mulv(fk[j].R, q0)), T.p)), 0.012); if (d !== null) ds.push(d); }
    if (!ds.length) return 0.02;
    const mn = Math.min(...ds); let a = 0; for (const d of ds) a += Math.exp(-(d - mn) / 0.001);
    return mn - 0.001 * Math.log(a);
  }
  // a base knuckle (world) in the instrument's terms: height above the board's top surface and distance beyond its treble edge (m)
  _knuckleIF(T, p) {
    const inst = this.inst, q = m3.tmulv(T.R, v3.sub(p, T.p)), y = clamp(q[1], inst.fb.end_y, inst.fb.nut_y), hw = inst.boardHalfWidth(y);
    return { h: q[2] - inst.boardZ(clamp(q[0], -hw, hw), y), out: q[0] * inst.trebleSign - hw };
  }
  // smallest clearance (m) of a finger's middle / end phalanx skin to the neighbouring free strings it does not play
  _neighbourClear(T, fk, ch, fs) {
    const inst = this.inst, avoid = [];
    for (let i = 0; i < inst.n; i++) { const d = Math.abs(i - fs.string); if (d >= 0.7 && d <= 1.6) avoid.push(inst.strings[i]); }
    if (!avoid.length) return 1;
    let mn = 1;
    for (let j = 1; j < 3; j++) for (const q0 of ch.samples[j]) {
      const q = m3.tmulv(T.R, v3.sub(v3.add(fk[j].p, m3.mulv(fk[j].R, q0)), T.p));
      for (const S of avoid) {
        const ab = v3.sub(S.nut, S.bridge), t = clamp(v3.dot(v3.sub(q, S.bridge), ab) / v3.dot(ab, ab), 0, 1);
        const d = v3.dist(q, v3.madd(S.bridge, ab, t)) - S.radius;
        if (d < mn) mn = d;
      }
    }
    return mn;
  }

  // ---- round 8: a history-free left hand -------------------------------------------------------------------------------------
  // The joint solve has several near-equal minima; warm-started from the previous frame it stays in whichever one the take's
  // history led it to (windows matched whole takes in 0 of 66 cases). A cold solve from the technique frame is history-free but
  // lands in a different minimum from frame to frame (the technique frame is 20-40 deg from the solutions). So, once per take, a
  // SEED TABLE over hand position x string (x pressed / lifted, x thumb position on the cello) is solved by continuation - each
  // cell warm-started from its neighbour, like the bow grip table - so neighbouring cells lie on one branch; every frame then
  // solves from the table's seed for its state, without temporal terms (hf.seed = 'table'). The hand is a function of the
  // state: a window equals the whole take after the first frame.
  hfCfg() {
    if (this._hfCfgV !== undefined) return this._hfCfgV;
    const st = this.style;
    this._hfCfgV = st.hf || process.env.LH_HF ? { ...(st.hf || {}), ...(process.env.LH_HF ? JSON.parse(process.env.LH_HF) : {}) } : null;
    return this._hfCfgV;
  }
  // a synthetic state for the table: all four fingers at their natural places from `pos` on string s (down 1 = pressing, 0 =
  // lifted, prepared over them); slide > 0: cello thumb position, the thumb across strings s-1 / s two semitones below finger 1
  _hfState(pos, s, down, slide) {
    const st = this.style;
    const fingers = st.semis.map((ds) => ({ string: s, semis: pos + ds, down, hover: 0.015, role: down > 0.45 ? 'stop' : 'prep', touch: 0, contact: { flat: 0.2, lean: 0, slant: 0 } }));
    return { string: s, pos, shift: { active: false, progress: 0, guide: null, kind: null },
      thumb: slide > 0 ? { mode: 'thumbpos', stop: { string: Math.max(0, s - 1), semis: Math.max(0, pos - 2) }, slide, down: 0.5 } : { mode: 'neck', stop: null, slide: 0, down: 0 },
      fingers, tilt: 0, vibrato: { cents: 0, phase: 0, finger: null }, extension: { kind: 'none', amount: 0 } };
  }
  _hfGet() { return { x6: this.prevX.slice(0, 6), phi: this.prevPhi, f: this.prev.f.map((a) => a.slice()), t: this.prev.t.slice() }; }
  _hfSet(c) { this.prevX = c.x6.slice(); this.prevPhi = c.phi; this.prev = { f: c.f.map((a) => a.slice()), t: c.t.slice() }; this.prevDown = null; }
  // build the table (T: the PLAYING instrument transform; ctx.poleFor(L) gives the elbow pole for a state)
  hfBuild(T, ctx) {
    const HF = this.hfCfg(), inst = this.inst, n = inst.n;
    const saved = { prev: this.prev, prevX: this.prevX, prevPhi: this.prevPhi, prevDown: this.prevDown, ptw: this._prevTw };
    this._hfBuilding = true;
    const t0 = Date.now();
    const P0 = HF.pos?.[0] ?? 0, P1 = HF.pos?.[1] ?? 18, ps = [];
    for (let p = P0; p <= P1 + 1e-9; p += HF.pstep ?? 1) ps.push(p);
    const ss = [...Array(n).keys()];
    const KC = HF.kc ?? 3;
    const cx = (Ls, rest = 0) => ({ ...ctx, pole: ctx.poleFor ? ctx.poleFor(Ls) : ctx.pole, rest });
    const cell = (Ls, from, Tc = T, rest = 0) => {
      if (from) this._hfSet(from); else { this.prev = null; this.prevX = null; this.prevPhi = undefined; this.prevDown = null; }
      this._prevTw = this.tpw(Ls);
      for (let k = 0; k < (from ? KC : 1); k++) this.solve(Ls, Tc, cx(Ls, rest));
      return this._hfGet();
    };
    const grid = (down, slide, sList, start, seedAt) => {
      const G = ps.map(() => sList.map(() => null));
      const [pi0, si0] = start;
      G[pi0][si0] = cell(this._hfState(ps[pi0], sList[si0], down, slide), seedAt ? seedAt(pi0, si0) : null);
      for (const dir of [1, -1]) for (let i = pi0 + dir; i >= 0 && i < ps.length; i += dir) G[i][si0] = cell(this._hfState(ps[i], sList[si0], down, slide), G[i - dir][si0]);
      for (let i = 0; i < ps.length; i++) for (const dir of [1, -1]) for (let j = si0 + dir; j >= 0 && j < sList.length; j += dir) G[i][j] = cell(this._hfState(ps[i], sList[j], down, slide), G[i][j - dir]);
      return G;
    };
    const pStart = Math.max(0, ps.findIndex((p) => p >= (HF.p0 ?? 2))), sStart = Math.min(n - 1, HF.s0 ?? 1);
    const tab = { ps, ss, down: null, up: null, tp: null };
    tab.down = grid(1, 0, ss, [pStart, sStart], null);
    tab.up = grid(0, 0, ss, [pStart, sStart], (i, j) => tab.down[i][j]);
    // up: every cell continued from the pressed cell instead of from its neighbour, so pressed and lifted stay on one branch
    for (let i = 0; i < ps.length; i++) for (let j = 0; j < n; j++) if (i !== pStart || j !== sStart) tab.up[i][j] = cell(this._hfState(ps[i], ss[j], 0, 0), tab.down[i][j]);
    if (HF.tp ?? !this.style.thumbHigh) {
      // cello thumb position: strings 1..n-1 (the thumb across s-1 / s), positions from tpFrom; the start cell walks the thumb in
      const tps = ss.slice(1), pT = ps.findIndex((p) => p >= (HF.tpStart ?? 10));
      const walk = (i, j) => { let c = tab.down[i][j + 1]; for (const sl of [0.25, 0.5, 0.75]) c = cell(this._hfState(ps[i], tps[j], 1, sl), c); return c; };
      tab.tpDown = grid(1, 1, tps, [pT, tps.length - 1], walk);
      tab.tpUp = ps.map((p, i) => tps.map((s, j) => cell(this._hfState(p, s, 0, 1), tab.tpDown[i][j])));
    }
    if (ctx.Trest && ctx.fwd && !(HF.noRest)) {
      // violin / viola rest position (the instrument on the lap, ctx.rest -> 1): cells along the posture blend (1 = playing .. 0 =
      // rest; the instrument on the performer's arc, blendHold) at every 3rd position, continued from the lifted playing cell
      const bl = [0.75, 0.5, 0.25, 0], pis = ps.map((_, i) => i).filter((i) => i % 3 === 0 || i === ps.length - 1);
      tab.rest = { bl, pis, G: pis.map((i) => ss.map((s, j) => { let c = tab.up[i][j]; return bl.map((b) => (c = cell(this._hfState(ps[i], s, 0, 0), c, blendHold(ctx.Trest, T, b, ctx.fwd), 1 - smooth(b)))); })) };
    }
    this._hfBuilding = false;
    Object.assign(this, { prev: saved.prev, prevX: saved.prevX, prevPhi: saved.prevPhi, prevDown: saved.prevDown, _prevTw: saved.ptw });
    tab.ms = Date.now() - t0;
    if (process.env.LH_HFDBG) console.error(`hf table: ${ps.length} positions x ${n} strings, ${tab.ms} ms`);
    this._hfTab = tab;
    return tab;
  }
  // the seed for a state: bilinear in (pos, string) of the pressed / lifted tables, each finger by its own down, the frame /
  // swivel / thumb by the largest down; cello thumb position blended in by tpw
  hfSeed(L, LF, ctx = null) {
    const tab = this._hfTab, ps = tab.ps;
    const lerpC = (a, b, w) => ({ x6: a.x6.map((v, i) => lerp(v, b.x6[i], w)), phi: lerp(a.phi, b.phi, w), f: a.f.map((r, k) => r.map((v, j) => lerp(v, b.f[k][j], w))), t: a.t.map((v, i) => lerp(v, b.t[i], w)) });
    const look = (G, sList, pos, s) => {
      const fi = clamp((pos - ps[0]) / (ps[1] - ps[0]), 0, ps.length - 1), i0 = Math.min(ps.length - 2, Math.floor(fi)), wi = fi - i0;
      const fj = clamp(s - sList[0], 0, sList.length - 1), j0 = Math.min(sList.length - 2, Math.floor(fj)), wj = fj - j0;
      return lerpC(lerpC(G[i0][j0], G[i0 + 1][j0], wi), lerpC(G[i0][j0 + 1], G[i0 + 1][j0 + 1], wi), wj);
    };
    const s = this.setString(L);
    let D = look(tab.down, tab.ss, L.pos, s), U = look(tab.up, tab.ss, L.pos, s);
    const w = this.tpw(L);
    if (w > 0 && tab.tpDown) { const tps = tab.ss.slice(1), s2 = Math.max(1, s); D = lerpC(D, look(tab.tpDown, tps, L.pos, s2), w); U = lerpC(U, look(tab.tpUp, tps, L.pos, s2), w); }
    const dm = Math.max(...LF.map((f) => clamp(f.down, 0, 1)));
    const F = LF.map((f, k) => U.f[k].map((v, j) => lerp(v, D.f[k][j], clamp(f.down, 0, 1))));
    let M = lerpC(U, D, dm);
    const R = tab.rest, bp = ctx?.blendP;
    if (R && Number.isFinite(bp) && bp < 0.999) {
      // rest: the rest cells (bilinear in position x string, linear along the blend), the fingers as lifted
      const pr = R.pis.map((i) => ps[i]);
      const fi = clamp(pr.findIndex((p) => p > L.pos) - 1, 0, pr.length - 2), i0 = fi < 0 ? 0 : fi, wi = clamp((L.pos - pr[i0]) / (pr[i0 + 1] - pr[i0]), 0, 1);
      const fj = clamp(s, 0, tab.ss.length - 1), j0 = Math.min(tab.ss.length - 2, Math.floor(fj)), wj = fj - j0;
      const B = [1, ...R.bl], kb = clamp(B.findIndex((b) => b < bp), 1, B.length - 1), wb = (B[kb - 1] - bp) / (B[kb - 1] - B[kb]);
      const at = (i, j, k) => (k === 0 ? lerpC(look(tab.up, tab.ss, pr[i], tab.ss[j]), look(tab.up, tab.ss, pr[i], tab.ss[j]), 0) : R.G[i][j][k - 1]);
      const atB = (i, j) => lerpC(at(i, j, kb - 1), at(i, j, kb), clamp(wb, 0, 1));
      const Rm = lerpC(lerpC(atB(i0, j0), atB(i0 + 1, j0), wi), lerpC(atB(i0, j0 + 1), atB(i0 + 1, j0 + 1), wi), wj);
      const wr = smooth(clamp((0.999 - bp) / 0.25, 0, 1));
      M = lerpC(M, Rm, wr);
      return [...M.x6, M.phi, ...M.f.map((r, k) => r.map((v, j) => lerp(F[k][j], v, wr))).flat(), ...M.t];
    }
    return [...M.x6, M.phi, ...F.flat(), ...M.t];
  }

  solveJoint(L, T, ctx, P) {
    const st = this.style;
    const { base, LF, targets, thumbT, wtp, regR, regK, wFlex, wDev, IB, ibW, KN } = P;
    const prevF = this.prev.f, prevT = this.prev.t;
    const drop = LF.map((f, k) => (this.prevDown ? Math.abs(f.down - this.prevDown[k]) > 0.25 : true));
    const SEP = (a, b) => (a > 0.45 && b > 0.45 ? { gap: 0.004, tol: 0.0025 } : { gap: 0.007, tol: 0.0005 });
    const SEP_W = process.env.SEP_OFF ? 0 : 1 / 0.0001;
    const CANON = !!P.canon;
    const ST = this._settle || CANON ? 1000 : +(process.env.LH_ST ?? 1);        // settling the first frame / the canonical solve: no temporal terms
    const VLIM = (+(process.env.LH_VLIM ?? 10)) * DEG * ST, VLIM_DROP = 40 * DEG * ST, NT = st.noTouch ?? 0.0002;
    // round 8: history-free left hand (style.hf, env LH_HF = JSON overrides): the temporal pulls scaled by hf.ts (the velocity hinges
    // stay), history-free targets for the weakly pinned directions (elbow swivel from the technique frame, finger postures incl.
    // abduction, the thumb's preferred posture) - see docs/MUSICIAN.md round 8
    const HFS = this.hfCfg(), HF = this._hfBuilding ? null : HFS;     // HFS: the static (history-free) terms, also in the table build
    let TW = CANON || (HF?.noT && HF.seed === "table" && this._hfTab && !this._settle) ? 0 : 1;     // round 8: the canonical solve (and with hf.noT the frame solve) has exactly no temporal terms (history-free)
    const TS = HF?.ts ?? 1;
    const PROX_P = (+(process.env.LH_PROXP ?? 30)) * DEG * ST * TS, PROX_L = (+(process.env.LH_PROXL ?? 20)) * DEG * ST * TS;
    // round 7 (coordinator / [speed]: the left hand was path-dependent - 1 of 64 two-second windows matched the whole take within
    // 0.5 deg, mostly the thumb, index and pinky). Not a slow drift but separate solutions: two starts of the same passage stayed
    // 15-48 deg apart after 2 s, and pulls towards fixed postures (tested up to 0.7 x the previous-frame weight) did not merge them.
    // So each frame first solves the same problem from a CANONICAL seed (technique frame, hover postures, preferred thumb, no temporal
    // terms; depends only on the state at t) and the warm-started solve is pulled towards that solution with FORGET x each
    // previous-frame weight: smooth from frame to frame, but it forgets which branch it was in.
    let FORGET = CANON || this._settle ? 0 : +(process.env.LH_FORGET ?? st.forget ?? 0);
    const PX_P = (+(process.env.LH_PROXP ?? 30)) * DEG, PX_L = (+(process.env.LH_PROXL ?? 20)) * DEG, PHIPX = (+(process.env.LH_PHIPROX ?? 6)) * DEG;
    const FMODE = process.env.LH_FMODE ?? st.forgetMode ?? 'posture';
    let PCG = null;
    let C = FORGET > 0 && FMODE === 'canon' ? this.solveJoint(L, T, ctx, { ...P, canon: true }) : null;
    const FP = FORGET > 0 && FMODE === 'posture' ? FORGET : 0;      // pulls towards fixed history-free postures instead
    // round 8 (hf.seed = 'table'): the canonical solve from the seed table's seed for this state, then the mean of the last hf.K
    // canonical solutions (triangular weights; each a function of its frame's state, so the mean is too) is the target: the frame
    // solve starts from it and is pulled to it with hf.pc x the temporal weights, the temporal terms themselves x 1 / hf.ts
    if (HF?.seed === 'table' && !CANON && this._hfTab) {
      const Cs = this.solveJoint(L, T, ctx, { ...P, canon: true, seedX: this.hfSeed(L, LF, ctx) });
      if (process.env.LH_CDBG) console.error('CANON ' + JSON.stringify({ x6: Cs.x6, th: Cs.th, tt: Cs.tt, e: Cs.e, it: Cs.it, R: Cs.R }));
      const v = [...Cs.x6, ...Cs.th.flat(), ...Cs.tt], K = HF.K ?? 1;
      this._dbg9 = process.env['LH_DUMP9'] ? { cs: v, e: Cs.e } : null;     // debug (round 9): canonical / mean / output per frame -> LH_DUMP9 (jsonl)
      // each entry keeps the state it was solved for: a finger's mean only takes entries where that finger had nearly the same down /
      // stop (so it drops and lifts with the brain, not K/3 frames late), the frame / thumb entries with the same thumb-position weight
      const ent = { v, d: LF.map((f) => f.down), q: LF.map((f) => f.string * 100 + f.semis), tw: thumbT.w || 0 };
      this._hfBuf = [ent, ...(this._hfBuf || [])].slice(0, K);
      const B = this._hfBuf, gd = HF.gateD ?? 0.12, gq = HF.gateQ ?? 0.6, gt = HF.gateT ?? 0.1;
      // round 9: hf.soft = { d, q, t } soft gates (Gaussian weights on the difference of down / stop / thumb-position weight, instead of
      // the hard thresholds of hf.gate); hf.lin (0..1): the entries' weighted linear trend evaluated at this frame instead of their mean
      // (a mean of the last 12 lags ~3.7 frames behind a moving hand; the trend does not lag for steady motion)
      const SG = HF.soft, LIN = HF.lin ?? 0;
      const mean = (j0, j1, ok, gw) => {
        const g = B.map((e, i) => { if (i && ok && !ok(e)) return 0; return (K - i) * (gw && i ? gw(e) : 1); });
        let S0 = 0, S1 = 0, S2 = 0; g.forEach((w, i) => { S0 += w; S1 -= w * i; S2 += w * i * i; });
        const den = S0 * S2 - S1 * S1, a = g.map((w, i) => (1 - LIN) * w / S0 + (LIN && den > 1e-9 * S0 * S0 ? LIN * w * (S2 + S1 * i) / den : LIN * w / S0));
        const out = new Array(j1 - j0).fill(0); B.forEach((e, i) => { if (!a[i]) return; for (let j = j0; j < j1; j++) out[j - j0] += a[i] * e.v[j]; }); return out;
      };
      const okT = HF.gate ? (e) => Math.abs(e.tw - ent.tw) <= gt : null;
      const gwT = SG ? (e) => Math.exp(-(((e.tw - ent.tw) / (SG.t ?? 0.1)) ** 2)) : null;
      const m = [...mean(0, 7, okT, gwT)];
      for (let k = 0; k < 4; k++) m.push(...mean(7 + 4 * k, 11 + 4 * k, HF.gate ? (e) => okT(e) && Math.abs(e.d[k] - ent.d[k]) <= gd && Math.abs(e.q[k] - ent.q[k]) <= gq : okT,
        SG ? (e) => gwT(e) * Math.exp(-(((e.d[k] - ent.d[k]) / (SG.d ?? 0.15)) ** 2) - (((e.q[k] - ent.q[k]) / (SG.q ?? 0.5)) ** 2)) : null));
      m.push(...mean(23, 28, okT, gwT));
      C = { x6: m.slice(0, 7), th: [0, 1, 2, 3].map((k) => m.slice(7 + 4 * k, 11 + 4 * k)), tt: m.slice(23, 28), mean: m };
      FORGET = HF.pc ?? 1;
      // per group (hf.pcF frame + swivel, pcP pressing fingers, pcL lifted fingers, pcT thumb; default pc): the stops pin the frame and the
      // pressing fingers, so they are pulled less; the free directions (lifted fingers, thumb) more
      PCG = { F: HF.pcF ?? FORGET, P: HF.pcP ?? FORGET, L: HF.pcL ?? FORGET, T: HF.pcT ?? FORGET };
    }
    // round 9 (hf.anc = { F, P, L, T }): the canonical solve is anchored to its own seed (the table's, a continuous function of the state),
    // with these multiples of the pull scales above (frame + swivel, pressing fingers, lifted fingers, thumb) - so neighbouring states
    // land in the same minimum and the canonical solution stops jumping 10-50 deg from frame to frame (round 8: the mean of the last K
    // then lagged and the frame solve chased it: jitter, crossed lifted fingers at 7th-position entries)
    if (CANON && P.seedX && HFS?.anc && !this._hfBuilding) {
      const s0 = P.seedX, A = HFS.anc;
      C = { x6: s0.slice(0, 7), th: [0, 1, 2, 3].map((k) => this.fingers[k].clampP(s0.slice(7 + 4 * k, 11 + 4 * k))), tt: this.thumb.clampP(s0.slice(23, 28)), anchor: true };
      PCG = { F: A.F ?? 0, P: A.P ?? 0, L: A.L ?? 0, T: A.T ?? 0 };
    }
    this._canon = C;
    if (C && !C.mean && !C.anchor && process.env.LH_CDBG) console.error("CANON " + JSON.stringify({ x6: C.x6.map((v) => +v.toFixed(4)), th: C.th.map((a) => a.map((v) => +v.toFixed(3))), tt: C.tt.map((v) => +v.toFixed(3)), e: +C.e.toFixed(3) }));
    const sty = LF.map((fs, k) => this._styleTarget(k, fs, targets[k], T, base));
    this._sty = sty;
    const hov = this.fingers.map((ch) => ch.fromAnat({ ...st.hoverCurl, mcpAbd: 0 }));
    const tw = thumbT.w || 0;
    const thPref = this.thumb.fromAnat({ cmcFlex: 10 + 15 * tw, cmcAbd: 15 + 15 * tw, mcpFlex: 24 - 14 * tw, ipFlex: 30 - 20 * tw, cmcRoll: 0, ...(HFS?.thPref || {}) });
    const padTol = targets.map((tg) => (tg.down > 0.45 ? 0.0025 : 0));
    const B = st.bands || BANDS;
    // round 7: high-position hand over the board (see frameEval); weight 0 below `from`, 1 from `to` (semitones of finger 1)
    const HH = st.highHand ? { ...st.highHand, ...(process.env.LH_HH ? JSON.parse(process.env.LH_HH) : {}) } : null;
    const hiW = HH ? smooth(clamp((L.pos - HH.from) / (HH.to - HH.from), 0, 1)) * (1 - (P.rest || 0)) : 0;
    this._hiW = hiW;
    // round 7: thumb position (cello): palm dome and arched free fingers (tpDome, tpCurl)
    const TPD = st.tpDome && wtp > 0 ? st.tpDome : null;
    const hovTP = st.tpCurl && wtp > 0 ? this.fingers.map((ch) => ch.fromAnat({ ...st.tpCurl.curl, mcpAbd: 0 })) : null;
    const HO = st.highOpen && hiW > 0 ? { ...st.highOpen, ...(process.env.LH_HO ? JSON.parse(process.env.LH_HO) : {}) } : null;
    const hovOpen = HO ? this.fingers.map((ch) => ch.fromAnat({ ...HO.curl, mcpAbd: 0 })) : null;
    const band = (v, lo, hi, s) => (v < lo ? (lo - v) / s : v > hi ? (v - hi) / s : 0);
    const hinge = (d, lim, s) => Math.sign(d) * Math.max(0, Math.abs(d) - lim) / s;
    // LH_ABL=group,group (debug): residual groups scaled to 0 - thumb, sep, style, ntc, palm, wrist, bands, hover, board
    const ABL = new Set((process.env.LH_ABL || '').split(',').filter(Boolean)), ab = (g) => (ABL.has(g) ? 0 : 1);

    const frameEval = (x6, commit) => {
      const hp = this.handPose(base, x6.slice(0, 3), x6.slice(3, 6));
      // the elbow's swivel is x6[6] (continuous; re-searching it inside every evaluation jumped between branches and stalled
      // the solve); its preference for the pole as the arm solver's own term
      const sol = ctx.arm.solve(ctx.S, hp.W, hp.Rh, ctx.pole, { poleWeight: ctx.poleWeight ?? 1.2, phi: x6[6] });
      const handW = { R: hp.Rh, p: sol.W }, metaW = this.metaFrom(handW);
      const k0 = v3.add(metaW[0].p, m3.mulv(metaW[0].R, this.fingers[0].bones[0].lp)), k3 = v3.add(metaW[3].p, m3.mulv(metaW[3].R, this.fingers[3].bones[0].lp));
      const lat = v3.norm(v3.sub(k3, k0));
      const r = [];
      // round 7 (coordinator review of m9: 7th position read as a compact curled clump): in high positions the hand comes OVER
      // the board - every base knuckle at least `h` above the board's top and at most `out` beyond its treble edge. With the
      // knuckles beside the neck at board height (measured 45-60 mm out, 0 mm up) the fingers had to curl 85-95 deg at the PIP
      // to reach the strings, and lifted fingers had no room above the string.
      if (HH && hiW > 0) {
        // the knuckles' MEAN height (HH.mean; full takes: holding every knuckle up starved the short pinky stopping at semitone 18,
        // violin 41-44 s), each knuckle's distance beyond the edge
        let hs = 0;
        for (const k of [0, 1, 2, 3]) {
          const p = k === 0 ? k0 : k === 3 ? k3 : v3.add(metaW[k].p, m3.mulv(metaW[k].R, this.fingers[k].bones[0].lp));
          const kh = this._knuckleIF(T, p); hs += kh.h / 4;
          r.push(HH.mean ? 0 : hiW * Math.max(0, HH.h + (HH.rise || 0) * k / 3 - kh.h) / HH.sd, hiW * Math.max(0, kh.out - HH.out) / HH.sd);
        }
        r.push(HH.mean ? hiW * Math.max(0, HH.h - hs) / HH.sd : 0);
      }
      // round 7 (lab m9e f280-288: in thumb position the hand lay flat over the board, palm centre 4 mm above it): the hand is a dome
      // over the thumb - the palm centre at least tpDome.h above the board's top
      if (TPD && wtp > 0 && this.palmC) {
        const kh = this._knuckleIF(T, v3.add(handW.p, m3.mulv(handW.R, this.palmC)));
        r.push(wtp * Math.max(0, TPD.h - kh.h) / TPD.sd);
      }
      if (KN && ibW > 0) {
        const hk = [[0, k0], [3, k3]].map(([, p]) => { const q = m3.tmulv(T.R, v3.sub(p, T.p)); const hw = this.inst.boardHalfWidth(q[1]); return q[2] - this.inst.boardZ(clamp(q[0], -hw, hw), q[1]); });
        r.push(ibW * ((hk[0] + hk[1]) / 2 - KN.h) / KN.sdH, ibW * (hk[1] - hk[0] - KN.rise) / KN.sdRise);
      }
      if (ibW > 0) { const q = m3.tmulv(T.R, v3.sub(v3.add(handW.p, m3.mulv(handW.R, this.ibLocal)), T.p)), d = this.inst.neckDist(q); this._ibGap = d; r.push(d !== null ? ibW * (d - IB.gap) / IB.sd : 0); }
      // rest position (round 6): the hand around the neck keeps its palm / index base / web out of the board edge (it was 5-7 mm in)
      { const thr = lerp(0.0015, -0.0005, P.rest || 0); for (const pp of this.palmBoardVec(T, handW)) r.push(ab('palm') * (pp > thr ? (pp - thr) / 0.001 : 0)); }
      const w = sol.wrist;
      r.push(ab('wrist') * w.flex / wFlex, ab('wrist') * w.dev / wDev, Math.max(0, Math.abs(w.twist) - 50 * DEG) / (15 * DEG), sol.short * 1000 / 2);
      // anatomical wrist range (round 6): deviation beyond 15 deg and flexion beyond 45 deg are steeply penalised (the 7th-position frame
      // reached -51 deg deviation with the knuckles low beside the board)
      r.push(hinge(w.dev, (+(process.env.LH_DEVMAX ?? 15)) * DEG, 2 * DEG), hinge(w.flex, (+(process.env.LH_FLEXMAX ?? st.flexMax ?? 45)) * DEG, 2 * DEG));
      if (ctx.bodyCloud && st.heelClear !== null) { const hc = this.heelClear(T, handW, sol, ctx.bodyCloud); const hcl = st.heelClear ?? HEEL_CLEAR; r.push(hc < hcl ? (hcl - hc) / (+process.env.HEELW || st.heelSd || 0.0005) : 0); }
      if (ctx.bodyCloud && st.heelTop) for (const p of this.heelTopVec(T, handW, sol, ctx.bodyCloud, st.heelTop.clear)) r.push(p / st.heelTop.sd);
      r.push(...x6.slice(0, 3).map((v) => v / regK), ...x6.slice(3, 6).map((v) => v / regR));
      r.push(...x6.slice(0, 3).map((v, i) => TW * (v - this.prevX[i]) / (0.004 * ST * TS)), ...x6.slice(3, 6).map((v, i) => TW * (v - this.prevX[i + 3]) / (4 * DEG * ST * TS)));
      r.push(Math.sqrt(ctx.poleWeight ?? 1.2) * x6[6] / (40 * DEG), TW * (x6[6] - phi0) / ((+(process.env.LH_PHIPROX ?? 6)) * DEG * ST * TS));
      r.push(HFS?.phi && phiHF !== null ? (x6[6] - phiHF) / (HFS.phi * DEG) : 0);
      // and towards the swivel the arm solver itself would pick for the start pose (its wrist-aware search; without it the cello's
      // wrist flexed 38 deg mean)
      r.push(phiArm !== null ? (x6[6] - phiArm) / (PHI_ARM * DEG) : 0);
      r.push(FP * (x6[6] - (phiBase ?? 0)) / PHIPX);
      for (let i = 0; i < 7; i++) r.push(C ? (PCG ? PCG.F : FORGET) * (x6[i] - C.x6[i]) / (i < 3 ? 0.004 : i < 6 ? 4 * DEG : PHIPX) : 0);
      return { hp, sol, handW, metaW, lat, r };
    };
    const fingerEval = (k, fc, th) => {
      const ch = this.fingers[k], tg = targets[k], fs = LF[k], S = sty[k];
      const fk = ch.fk(fc.metaW[k], th);
      const restW = this._rest > 0.05 && tg.down < 0.45 ? this._rest : 0;
      const loose = Math.max(fs.role === 'free' ? wtp : 0, restW);
      // a held finger yielding to its bridge-ward neighbour (orderedFingers) only hovers just off its stop: soft
      const wPos = tg.down > 0.45 ? 1 / 0.0001 : fs.yielded ? 1 / 0.002 : lerp(lerp(1 / 0.0015, 1 / 0.02, loose), 1 / 0.0001, tg.down / 0.45);
      const r = [];
      const sp = ch.support(fk[2], ch.seg3, v3.neg(tg.n));
      // round 7: in high positions a lifted finger is not pulled onto a hover point next to the knuckles (that curled it into the
      // clump): its place counts less, an open rounded posture more, and it stays clearly above the strings (highOpen)
      const lo = HO && tg.down < 0.45 && !fs.yielded ? hiW * (1 - tg.down / 0.45) : 0;
      const wP = (tg.down > 0.45 ? wPos : wPos * ab('hover')) * (lo ? lerp(1, fs.role === 'free' ? HO.freeK : HO.prepK, lo) : 1);
      r.push((sp[0] - tg.target[0]) * wP, (sp[1] - tg.target[1]) * wP, (sp[2] - tg.target[2]) * wP);
      if (HO) { let rc = 0; if (lo) { const q = m3.tmulv(T.R, v3.sub(sp, T.p)), hw = this.inst.boardHalfWidth(clamp(q[1], this.inst.fb.end_y, this.inst.fb.nut_y)); const h = q[2] - this.inst.boardZ(clamp(q[0], -hw, hw), clamp(q[1], this.inst.fb.end_y, this.inst.fb.nut_y)); rc = lo * Math.max(0, HO.clear - h) / HO.sd; } r.push(rc); }
      const u = v3.neg(ch.axis3(fk[2])), wd = 0.3 + tg.down;
      r.push(ab('style') * (v3.dot(u, S.n) - v3.dot(S.u, S.n)) * (st.elevW ?? +(process.env.LH_ELEVW ?? 12)) * (1 + (st.flatPad?.w ?? 0) * S.fw) * wd, ab('style') * (v3.dot(u, S.eb) - v3.dot(S.u, S.eb)) * (st.slantW ?? 3) * wd);
      r.push(v3.dot(m3.mulv(fk[1].R, ch.c.local[2].flex), S.g) * 2);
      const an = ch.anat(th);
      r.push(((an.dipFlex - (1 - S.fw) * (st.dipRatio ?? 0.55) * an.pipFlex - S.fw * (st.flatPad?.dip ?? 0)) * DEG) * (0.6 + 1.4 * S.fw) * tg.down);
      r.push(th[1] * Math.max(0.4, HFS?.abd ?? 0));
      const pxF = Math.max(FP / (tg.down > 0.45 ? PX_P : PX_L), HFS?.post ? HFS.post * (tg.down > 0.45 ? (HFS.pressK ?? 0.3) : 1) : 0);
      const post = (j, hj, wo) => { r.push((th[j] - hj) * Math.max(wo * (1 - tg.down) + 0.03, pxF)); };
      // pull to the canonical solution (round 7, see FORGET)
      { const wc = C ? (PCG ? (tg.down > 0.45 ? PCG.P : PCG.L) : FORGET) / (tg.down > 0.45 ? PX_P : PX_L) : 0; for (let j = 0; j < 4; j++) r.push(wc ? (th[j] - C.th[k][j]) * wc : 0); }
      if (hovTP && tg.down < 0.45) { const wt = wtp * (1 - tg.down / 0.45), wo = lerp(0.25, st.tpCurl.w, wt); for (const j of [0, 2, 3]) post(j, lerp(hov[k][j], hovTP[k][j], wt), wo); }
      else if (lo) { const wo = lerp(0.25, HO.w, lo); for (const j of [0, 2, 3]) post(j, lerp(hov[k][j], hovOpen[k][j], lo), wo); }
      else for (const j of [0, 2, 3]) post(j, hov[k][j], 0.25);
      const kb = (1 + wtp) * (B.w ?? 1), dipLo = B.dip[0] + 15 * wtp * (tg.down > 0.45 ? 1 : 0);
      r.push(ab('bands') * kb * band(an.mcpFlex, B.mcp[0], B.mcp[1], B.s), ab('bands') * kb * band(an.pipFlex, B.pip[0], B.pip[1], B.s), ab('bands') * kb * band(an.dipFlex, dipLo, B.dip[1], B.s), ab('bands') * band(Math.abs(an.mcpAbd), 0, 15, 8));
      r.push(ab('board') * this._boardPen(T, ch.skinPoints(fk), padTol[k]) / (0.0015 - 0.001 * S.fw));
      if (tg.down > 0.45) { const c = this._neighbourClear(T, fk, ch, fs); r.push(ab('ntc') * (c < NT ? (NT - c) / 0.0002 : 0)); } else r.push(0);
      if (restW && this.instCloud) { let pen = 0; for (const w of ch.skinPoints(fk)) { const d = this.instCloud.sdf(m3.tmulv(T.R, v3.sub(w, T.p)), 0.01); if (d !== null && 0.002 - d > pen) pen = 0.002 - d; } r.push(restW * pen / 0.001); } else r.push(0);
      const pf = prevF[k], vl = drop[k] ? VLIM_DROP : VLIM, px = tg.down > 0.45 ? PROX_P : PROX_L;
      for (let j = 0; j < 4; j++) { const d = TW * (th[j] - pf[j]); r.push(d / px, hinge(d, vl, 0.5 * DEG)); }
      return { fk, r, sp };
    };
    const pairEval = (k, lat, fkA, fkB) => { const g = SEP(targets[k].down, targets[k + 1].down); return this._sepVec(lat, this.fingers[k], fkA, this.fingers[k + 1], fkB, g.gap, g.tol).map((v) => v * SEP_W * ab('sep')); };
    const thHigh = this.instCloud ? (this._thumbHigh || 0) : 0;
    // the thumb travelling into / out of thumb position (cello) moves fast: its per-frame limit grows with the change of tpw
    const thLim = Math.min(st.tpThumbLim ?? 40, (st.thumbVLim ?? 12) + 300 * Math.abs(tw - (this._prevTw ?? tw))) * DEG;
    // the thumb's place on the spec's neck section can lie inside the BUILT neck (viola: ~8 mm): moved out along the neck normal
    // onto the real surface (smooth SDF of the built mesh)
    const thTarget = (() => { if (!this.instCloud || tw > 0.05 || process.env.LH_THPROJ === "0") return thumbT.target; const q = m3.tmulv(T.R, v3.sub(thumbT.target, T.p)), d = this.instCloud.sdf(q, 0.012); return d !== null && d < 0 ? v3.madd(thumbT.target, thumbT.n, -d) : thumbT.target; })();
    // round 9 (cello thumb into / out of thumb position, hf.tpPath / hf.tpPlace): a planned path - mid-way (sin(pi tpw)) the thumb follows
    // the seed's joint-space blend of its neck and thumb-position postures (the canonical solve's anchor, then the mean) x (1 + tpPath),
    // and its place target (an arc round the board's edge that it reached by flipping between branches: 35-40 deg pops) counts
    // x (1 - tpPlace)
    const tpS = tw > 0 && tw < 1 ? Math.sin(Math.PI * tw) : 0, TPB = 1 + (HFS?.tpPath ?? 0) * tpS, TPP = 1 - (HFS?.tpPlace ?? 0) * tpS;
    const thumbEval = (fc, th) => {
      const ch = this.thumb, fk = ch.fk(fc.handW, th);
      const sp = ch.support(fk[2], ch.seg3, v3.neg(thumbT.n));
      // round 7: from 5th position up the thumb's place (0.5 mm scale) gives way to its resting contact on the built surface (below):
      // the viola's place lies 7-12 mm off what the hand can reach there, and pulling to it pressed the thumb 4 mm into the neck
      const r = v3.sub(sp, thTarget).map((v) => v * lerp(st.thumbW ?? 2000, st.thumbHighSoft ?? 2000, thHigh) * ab('thumb') * TPP);
      r.push(tw > 0 && thumbT.es ? v3.dot(ch.axis3(fk[2]), thumbT.es) * 3 * tw : 0);
      for (let j = 0; j < 5; j++) r.push((th[j] - thPref[j]) * Math.max(st.thumbPrefW ?? 0.08, FP * 0.05 / (3 * DEG), HFS?.th ?? 0), C ? (th[j] - C.tt[j]) * (PCG ? PCG.T : FORGET) * TPB * 0.05 / (3 * DEG) : 0, TW * (th[j] - prevT[j]) / (3 * DEG * (HF ? ST * TS : 1)) * 0.05, TW * hinge(th[j] - prevT[j], thLim * ST, (HFS?.thH ?? 0.5) * DEG));
      r.push(this._boardPen(T, ch.skinPoints(fk)) / 0.0015);
      r.push(tw > 0.05 ? this._edgeHookT(T, fk, ch) * tw / 0.0015 : 0);
      // high positions (violin / viola, user feedback): the thumb's side RESTS against the instrument at the neck heel / body
      // junction - touching (1 mm) the real built surface, not into it
      if (thHigh > 0.05 && !ABL.has('thumb')) { const c = this._thumbInst(T, fk); r.push(thHigh * Math.max(0, 0.0005 - c) / 0.0002, thHigh * (c - 0.001) / (+(process.env.LH_THUMBSD ?? 0.002))); } else r.push(0, 0);
      return { fk, r, sp };
    };
    const split = (x) => ({ x6: x.slice(0, 7), th: [0, 1, 2, 3].map((k) => this.fingers[k].clampP(x.slice(7 + 4 * k, 11 + 4 * k))), tt: this.thumb.clampP(x.slice(23, 28)) });
    const evalAll = (x, commit) => {
      const { x6, th, tt } = split(x);
      const fc = frameEval(x6, commit);
      const F = th.map((t, k) => fingerEval(k, fc, t));
      const Pp = [0, 1, 2].map((k) => pairEval(k, fc.lat, F[k].fk, F[k + 1].fk));
      return { x6, th, tt, fc, F, Pp, Th: thumbEval(fc, tt) };
    };
    const flat = (E) => [...E.fc.r, ...E.F[0].r, ...E.F[1].r, ...E.F[2].r, ...E.F[3].r, ...E.Pp[0], ...E.Pp[1], ...E.Pp[2], ...E.Th.r];
    const ssq = (r) => { let s = 0; for (const v of r) s += v * v; return s; };

    // the swivel: the previous frame's, else the arm solver's own choice at the start pose
    const phi0 = CANON ? null : Number.isFinite(this.prevPhi) ? this.prevPhi : (() => { const hp = this.handPose(base, this.prevX.slice(0, 3), this.prevX.slice(3, 6)); return ctx.arm.solve(ctx.S, hp.W, hp.Rh, ctx.pole, { poleWeight: ctx.poleWeight ?? 1.2 }).phi; })();
    // round 8 (hf): the arm solver's own swivel taken at the technique frame, not at the previous frame's (a history leak)
    const X0 = CANON || HFS ? [0, 0, 0, 0, 0, 0] : this.prevX;
    const phiBase = CANON || HFS?.phi || (st.phiArm ?? 0) > 0 ? (() => { const hp = this.handPose(base, X0.slice(0, 3), X0.slice(3, 6)); return ctx.arm.solve(ctx.S, hp.W, hp.Rh, ctx.pole, { poleWeight: ctx.poleWeight ?? 1.2 }).phi; })() : null;
    // canonical seed: the technique frame, the arm's own swivel, hover postures, the preferred thumb (history-free)
    let x = CANON ? (P.seedX ? P.seedX.slice() : [...X0, phiBase, ...hov.flat(), ...thPref]) : [...this.prevX.slice(0, 6), phi0, ...prevF.flat(), ...prevT];
    const PHI_ARM = +(process.env.LH_PHIARM ?? st.phiArm ?? 0);
    const phiHF = HFS?.phi ? phiBase : null;
    const phiArm = PHI_ARM > 0 ? phiBase : null;
    // round 8 (hf.seed = "canon"): the solve starts from the canonical solution of this frame (history-free) instead of the previous frame
    if (HF?.seed === 'table' && !CANON && C?.mean && (HF.start ?? 'mean') === 'mean') x = C.mean.slice();
    // round 9 (hf.start 'pred'): the previous frame's pose moved by the change of the target (mean / trend) since the previous frame
    else if (HF?.seed === 'table' && !CANON && C?.mean && HF.start === 'pred' && this._prevMean && this._prevMean.length === C.mean.length) x = x.map((v, i) => v + C.mean[i] - this._prevMean[i]);
    else if (HF?.seed === "canon" && !CANON) { const Cs = this.solveJoint(L, T, ctx, { ...P, canon: true }); if (process.env.LH_CDBG) console.error("CANON " + JSON.stringify({ x6: Cs.x6, th: Cs.th, tt: Cs.tt, e: Cs.e, it: Cs.it })); this._canonS = Cs; x = [...Cs.x6, ...Cs.th.flat(), ...Cs.tt]; }
    if (!CANON && C?.mean) this._prevMean = C.mean.slice();
    x = (() => { const s = split(x); return [...s.x6, ...s.th.flat(), ...s.tt]; })();
    const iters = CANON ? +(process.env.LH_CIT ?? HF?.cit ?? st.canonIt ?? 14) : (HF?.seed === 'canon' || (HF?.seed === 'table' && this._hfTab)) && HF.it !== undefined ? HF.it : +(process.env.LH_JIT ?? st.jit ?? 8);
    const nX = x.length;
    // Levenberg-Marquardt from a start x (also run a second time from the canonical mean, see hf.alt below)
    const lmSolve = (x) => {
    let E = evalAll(x, false), r = flat(E), e = ssq(r), lam = 1e-3;
    const m = r.length;
    let nIt = 0;
    for (let it = 0; it < iters; it++) {
      nIt++;
      // offsets of the blocks in r
      const oF = [E.fc.r.length]; for (let k = 0; k < 4; k++) oF.push(oF[k] + E.F[k].r.length);
      const oP = [oF[4]]; for (let k = 0; k < 3; k++) oP.push(oP[k] + E.Pp[k].length);
      const oT = oP[3];
      const J = [];
      for (let j = 0; j < nX; j++) {
        const col = new Float64Array(m);
        if (j < 7) {
          const h = j < 3 ? 0.0004 : j < 6 ? 0.006 : 0.01, x2 = x.slice(); x2[j] += h;
          const r2 = flat(evalAll(x2, false));
          for (let i = 0; i < m; i++) col[i] = (r2[i] - r[i]) / h;
        } else if (j < 23) {
          const k = (j - 7) >> 2, q = (j - 7) & 3, h = 1e-4;
          const t2 = E.th[k].slice(); t2[q] += h;
          if (t2[q] > this.fingers[k].lim[q][1]) { t2[q] -= 2 * h; }
          const hh = t2[q] - E.th[k][q];
          const Fk = fingerEval(k, E.fc, t2);
          for (let i = 0; i < Fk.r.length; i++) col[oF[k] + i] = (Fk.r[i] - E.F[k].r[i]) / hh;
          if (k > 0) { const p = pairEval(k - 1, E.fc.lat, E.F[k - 1].fk, Fk.fk); for (let i = 0; i < p.length; i++) col[oP[k - 1] + i] = (p[i] - E.Pp[k - 1][i]) / hh; }
          if (k < 3) { const p = pairEval(k, E.fc.lat, Fk.fk, E.F[k + 1].fk); for (let i = 0; i < p.length; i++) col[oP[k] + i] = (p[i] - E.Pp[k][i]) / hh; }
        } else {
          const q = j - 23, h = 1e-4, t2 = E.tt.slice(); t2[q] += h;
          if (t2[q] > this.thumb.lim[q][1]) t2[q] -= 2 * h;
          const hh = t2[q] - E.tt[q];
          const Tk = thumbEval(E.fc, t2);
          for (let i = 0; i < Tk.r.length; i++) col[oT + i] = (Tk.r[i] - E.Th.r[i]) / hh;
        }
        J.push(col);
      }
      const A = Array.from({ length: nX }, () => new Array(nX).fill(0)), g = new Array(nX).fill(0);
      for (let a = 0; a < nX; a++) {
        const ca = J[a]; let s = 0; for (let i = 0; i < m; i++) s += ca[i] * r[i]; g[a] = -s;
        for (let b = a; b < nX; b++) { const cb = J[b]; let t = 0; for (let i = 0; i < m; i++) t += ca[i] * cb[i]; A[a][b] = t; A[b][a] = t; }
      }
      let ok = false;
      for (let tr = 0; tr < 6; tr++) {
        const Ad = A.map((row, a) => row.map((v, b) => (a === b ? v * (1 + lam) + 1e-9 : v)));
        const dx = solveLin(Ad, g);
        if (!dx) { lam *= 10; continue; }
        const x2 = (() => { const s = split(x.map((v, i) => v + dx[i])); return [...s.x6, ...s.th.flat(), ...s.tt]; })();
        const E2 = evalAll(x2, false), r2 = flat(E2), e2 = ssq(r2);
        if (e2 < e) { const rel = (e - e2) / Math.max(e, 1e-12); x = x2; E = E2; r = r2; e = e2; lam = Math.max(1e-7, lam / 5); ok = true; if (rel < +(process.env.LH_RELTOL ?? 1e-4)) it = iters; break; }
        lam *= 8;
      }
      if (!ok) break;
    }
    return { x, E, e, nIt, lam };
    };
    let { E, e, nIt, lam } = (() => { const R = lmSolve(x); x = R.x; return R; })();
    // jitter fix (after round 8): with the warm start (hf.start 'prev') the solve can stay in a poor minimum the weak pull cannot leave
    // (cello 34-37 s: energy 170-260, wrist bent back 46-51 deg, oscillating). So it is also solved from the canonical mean and that
    // result taken when its STATIC energy (no temporal terms, no pull to the mean: those would favour whichever branch the mean is in)
    // is clearly lower (< hf.alt x): the margin keeps it from flipping between near-equal minima (the jitter).
    if (HF?.seed === 'table' && !CANON && C?.mean && HF.start === 'prev' && (HF.alt ?? 0) > 0) {
      const R2 = lmSolve((() => { const sp = split(C.mean); return [...sp.x6, ...sp.th.flat(), ...sp.tt]; })());
      const eStatic = (xx) => { const tw0 = TW, c0 = C; TW = 0; C = null; const v = ssq(flat(evalAll(xx, false))); TW = tw0; C = c0; return v; };
      if (eStatic(R2.x) < HF.alt * eStatic(x)) { x = R2.x; E = R2.E; e = R2.e; lam = R2.lam; this._hfAlt = (this._hfAlt || 0) + 1; }
      nIt += R2.nIt;
    }
    if (CANON) { const sp = split(x); const R = process.env.LH_CDBG ? { fr: E.fc.r.map((v, i) => [i, +v.toFixed(1)]).filter((q) => Math.abs(q[1]) > 2), F: E.F.map((f) => f.r.map((v, i) => [i, +v.toFixed(1)]).filter((q) => Math.abs(q[1]) > 2)), P: E.Pp.map((p) => +ssq(p).toFixed(1)), Th: E.Th.r.map((v, i) => [i, +v.toFixed(1)]).filter((q) => Math.abs(q[1]) > 2) } : null; return { x6: sp.x6, th: sp.th, tt: sp.tt, e, it: nIt, R }; }
    // round 9 (hf.ema = { a, aP }): the solved pose blended towards the previous frame's by a (frame, swivel, lifted fingers, thumb) / aP
    // (pressing fingers), not for a finger dropping onto / lifting off the string this frame. Started from the history-free target the
    // solve ends a few degrees off it on alternating sides (jitter, median 4-13 deg frame-to-frame change of velocity); the blend takes
    // that out, and its memory decays as a^n (0.5^30 ~ 1e-9 after a second), so windows still match whole takes.
    if (!CANON && HF?.ema && this.prevX && Number.isFinite(this.prevPhi)) {
      const EM = HF.ema, xp = [...this.prevX.slice(0, 6), this.prevPhi, ...prevF.flat(), ...prevT];
      // aF: the frame (x6, swivel; blending it moved the pressing pads 0.5-3.8 mm off their stops), d (deg): the blend fades out for
      // larger changes (exp(-(change / d)^2)) so shifts and drops pass unfiltered (a lagging lifted finger crossed the dropping one)
      const xe = x.map((v, i) => {
        let a = i < 7 ? (EM.aF ?? 0) : EM.a ?? 0.5;
        if (i >= 7 && i < 23) { const k = (i - 7) >> 2; a = drop[k] ? 0 : targets[k].down > 0.45 ? (EM.aP ?? a) : a; }
        if (EM.d && i >= 7) a *= Math.exp(-(((xp[i] - v) / (EM.d * DEG)) ** 2));
        return v + a * (xp[i] - v);
      });
      const sp = split(xe); x = [...sp.x6, ...sp.th.flat(), ...sp.tt];
    }
    // the committed pose (the arm solved finely)
    E = evalAll(x, true);
    const sol = E.fc.sol, handW = E.fc.handW;
    const locals = { ...ctx.arm.locals(ctx.Rclav, sol, E.fc.hp.Rh) };
    const report = [];
    this.fingers.forEach((ch, k) => {
      const th = E.th[k], fk = E.F[k].fk, tg = targets[k], sp = E.F[k].sp;
      const lr = ch.locals(th); ch.c.names.forEach((nm, j) => { locals[nm] = lr[j]; });
      const a3 = ch.axis3(fk[2]), tip = ch.tip(fk[2]);
      const ovl = k > 0 ? ch.overlap(fk, this.fingers[k - 1].capsules(E.F[k - 1].fk)) : 0;
      report.push({ finger: k + 1, ovl_mm: ovl * 1000, cross_mm: 0, pen_mm: this._boardPen(T, ch.skinPoints(fk), padTol[k]) * 1000, down: tg.down, role: LF[k].role,
        err_mm: v3.dist(sp, tg.target) * 1000, along_mm: v3.dot(v3.sub(sp, tg.target), tg.es) * 1000, anat: ch.anat(th), th, contact: sp, target: tg.target,
        cft_mm: v3.dot(v3.sub(tip, sp), a3) * 1000, appr_deg: Math.asin(clamp(-v3.dot(a3, tg.n), -1, 1)) / DEG, appr_target: sty[k].e,
        flat: LF[k].contact?.flat, ntc_mm: tg.down > 0.45 ? Math.min(99, this._neighbourClear(T, fk, ch, LF[k]) * 1000) : null, yielded: LF[k].yielded || 0 });
    });
    for (let k = 0; k < 3; k++) {
      const v = this._sepViol(E.fc.lat, this.fingers[k], E.F[k].fk, this.fingers[k + 1], E.F[k + 1].fk, 0, 0);
      report[k + 1].cross_mm = Math.max(...v.slice(0, 4)) * 1000;
      report[k + 1].sep_pen_mm = Math.max(v[4], v[5]) * 1000;
    }
    {
      const ch = this.thumb, fk = E.Th.fk, lr = ch.locals(E.tt);
      ch.c.names.forEach((nm, j) => { locals[nm] = lr[j]; });
      report.push({ finger: 0, inst_mm: thHigh > 0.5 ? +(this._thumbInst(T, fk) * 1000).toFixed(2) : null, hook_mm: tw > 0.3 ? +(this._edgeHookT(T, fk, ch) * 1000).toFixed(1) : 0, pen_mm: this._boardPen(T, ch.skinPoints(fk)) * 1000, err_mm: v3.dist(E.Th.sp, thTarget) * 1000, anat: ch.anat(E.tt), th: E.tt, contact: E.Th.sp, target: thumbT.target });
    }
    // knuckles in the instrument's terms (metrics: high-position hand over the board)
    this._knuck = [0, 1, 2, 3].map((k) => { const mw = E.fc.metaW[k]; return this._knuckleIF(T, v3.add(mw.p, m3.mulv(mw.R, this.fingers[k].bones[0].lp))); });
    this.prevX = E.x6.slice(0, 6); this.prevPhi = E.x6[6];
    this.prev = { f: E.th, t: E.tt };
    this.prevDown = LF.map((f) => f.down);
    this._prevTw = tw;
    this._jstat = { it: nIt, e };
    if (process.env['LH_DUMP9'] && this._dbg9) process.getBuiltinModule('node:fs').appendFileSync(process.env['LH_DUMP9'], JSON.stringify({ ...this._dbg9, mean: C?.mean, out: [...E.x6, ...E.th.flat(), ...E.tt], eo: e, ito: nIt }) + '\n');
    if (process.env.LH_JDBG) {
      const blk = (a) => +ssq(a).toFixed(2);
      console.error(JSON.stringify({ x6: E.x6.map((v, i) => +(i < 3 ? v * 1000 : v / DEG).toFixed(1)), wr: [sol.wrist.flex / DEG, sol.wrist.dev / DEG, sol.wrist.twist / DEG].map((v) => +v.toFixed(0)), fing: E.th.map((th, k) => { const a = this.fingers[k].anat(th); return [targets[k].down.toFixed(2), +(v3.dist(E.F[k].sp, targets[k].target) * 1000).toFixed(2), +a.mcpFlex.toFixed(0), +a.mcpAbd.toFixed(0), +a.pipFlex.toFixed(0), +a.dipFlex.toFixed(0), LF[k].string.toFixed(2), LF[k].semis.toFixed(2)]; }), it: nIt, e: +e.toFixed(2), lam, frame: blk(E.fc.r), fr: E.fc.r.map((v) => +v.toFixed(2)), F: E.F.map((f) => blk(f.r)), Fr: E.F.map((f) => f.r.map((v) => +v.toFixed(1))), P: E.Pp.map(blk), Th: blk(E.Th.r), Thr: E.Th.r.map((v) => +v.toFixed(1)) }));
    }
    const heel = ctx.bodyCloud && st.heelClear !== null ? this.heelClear(T, handW, sol, ctx.bodyCloud) : null;
    return { locals, report, sol, base, x: E.x6.slice(0, 6), heel };
  }
}

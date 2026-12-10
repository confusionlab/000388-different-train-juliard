// Cross-player check of a carriage bake (tools/musician/perf/bake_perf.mjs, all four players): every bow against the other
// players' bodies, instruments and bows, at their seats in DT_Main (the same placement as tools/unreal/ue_scene.py: seat (x, z)
// of placement.json in web metres -> Unreal (100 x, 100 z, 0), yaw -90; the MetaHumans stand in for the old players, scale 1).
// The coach's own motion (CoachRig) moves all four together, so it does not enter.
//
//   node tools/musician/perf/check_perf.mjs <bake dir> [--placement T:/unreal/metahuman/src/players/placement.json] [--clear 6]
//   -> <bake dir>/cross_check.json: per bow and neighbour the minimum distance (cm, surface to surface of the proxies), the frames
//      under --clear cm and under 0 (touching), with the worst frames.
// Proxies (component cm): head = capsule head joint -> 11 cm above it, r 10; neck neck_01 -> head r 6; torso spine_03 -> spine_05
// r 14; upper arms r 5; forearms r 4.5; hands (hand joint -> 8 cm beyond along the forearm) r 4.5; thighs r 8; the instrument =
// capsule end button -> scroll tip in IF (violin r 9 / viola 10 / cello 21 in the body, its neck as a separate r 3 capsule); the
// bow = the hair line from the frog to the tip and the stick 1.6 cm beside it (r 0.6).
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';

const argv = process.argv.slice(2);
const dir = argv[0];
const opt = (k, d = null) => { const i = argv.indexOf(k); return i >= 0 ? argv[i + 1] : d; };
const placement = JSON.parse(fs.readFileSync(opt('--placement', 'T:/unreal/metahuman/src/players/placement.json'), 'utf8'));
const CLEAR = +opt('--clear', 6);
const REPO = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../../..');

const sub = (a, b) => [a[0] - b[0], a[1] - b[1], a[2] - b[2]], add = (a, b) => [a[0] + b[0], a[1] + b[1], a[2] + b[2]];
const mul = (a, s) => [a[0] * s, a[1] * s, a[2] * s], dot = (a, b) => a[0] * b[0] + a[1] * b[1] + a[2] * b[2];
const len = (a) => Math.sqrt(dot(a, a));
const mat = (m, v) => [m[0] * v[0] + m[4] * v[1] + m[8] * v[2] + m[12], m[1] * v[0] + m[5] * v[1] + m[9] * v[2] + m[13], m[2] * v[0] + m[6] * v[1] + m[10] * v[2] + m[14]];
function segSeg(p1, q1, p2, q2) {
  const d1 = sub(q1, p1), d2 = sub(q2, p2), r = sub(p1, p2), a = dot(d1, d1), e = dot(d2, d2), f = dot(d2, r);
  let s, t;
  if (a < 1e-12 && e < 1e-12) return len(r);
  if (a < 1e-12) { s = 0; t = Math.min(1, Math.max(0, f / e)); } else {
    const c = dot(d1, r);
    if (e < 1e-12) { t = 0; s = Math.min(1, Math.max(0, -c / a)); } else {
      const b = dot(d1, d2), den = a * e - b * b;
      s = den > 1e-12 ? Math.min(1, Math.max(0, (b * f - c * e) / den)) : 0;
      t = (b * s + f) / e;
      if (t < 0) { t = 0; s = Math.min(1, Math.max(0, -c / a)); } else if (t > 1) { t = 1; s = Math.min(1, Math.max(0, (b - c) / a)); }
    }
  }
  return len(sub(add(p1, mul(d1, s)), add(p2, mul(d2, t))));
}

const files = fs.readdirSync(dir).filter((f) => f.endsWith('_props.json'));
const P = {};
for (const f of files) {
  const label = f.replace(/_props\.json$/, '');
  const props = JSON.parse(fs.readFileSync(path.join(dir, f), 'utf8'));
  const jf = path.join(dir, `${label}_joints.json`);
  if (!fs.existsSync(jf)) continue;
  const joints = JSON.parse(fs.readFileSync(jf, 'utf8')).joints;
  const spec = JSON.parse(fs.readFileSync(path.join(REPO, 'tools/musician/instruments', `${props.kind}.json`), 'utf8'));
  const bow = JSON.parse(fs.readFileSync(path.join(REPO, 'tools/musician/instruments', `${props.kind}_bow.json`), 'utf8'));
  const seat = placement.players[props.player].seat, loc = [seat[0] * 100, seat[1] * 100, 0];
  const W = (c) => [loc[0] + c[1], loc[1] - c[0], loc[2] + c[2]];           // yaw -90: component (x, y, z) -> world (y, -x, z) + seat
  const scrollY = Math.max(...spec.strings.map((s) => s.peg?.[1] ?? s.nut[1])) + 0.06;
  P[props.player] = { label, props, joints, spec, bow, W, kind: props.kind, n: props.frames, scrollY };
}
const names = Object.keys(P);
const n = Math.min(...names.map((k) => P[k].n));
const R = { head: 10, neck: 6, torso: 14, upperarm: 5, forearm: 4.5, hand: 4.5, thigh: 8 };
function bodyCaps(pl, f) {
  const J = (b) => pl.W(pl.joints[b][f]);
  const head = J('head'), up = [0, 0, 11];
  const caps = [['head', head, add(head, up), R.head], ['neck', J('neck_01'), head, R.neck], ['torso', J('spine_03'), J('spine_05'), R.torso]];
  for (const s of ['l', 'r']) {
    caps.push([`upperarm_${s}`, J(`upperarm_${s}`), J(`lowerarm_${s}`), R.upperarm], [`forearm_${s}`, J(`lowerarm_${s}`), J(`hand_${s}`), R.forearm]);
    const h = J(`hand_${s}`), fa = sub(h, J(`lowerarm_${s}`)), fl = len(fa) || 1;
    caps.push([`hand_${s}`, h, add(h, mul(fa, 8 / fl)), R.hand], [`thigh_${s}`, J(`thigh_${s}`), J(`calf_${s}`), R.thigh]);
  }
  return caps;
}
function instCaps(pl, f) {
  const M = pl.props.props.instrument.if_to_component[f], toW = (v) => pl.W(mat(M, v));
  const eb = pl.spec.body.end_button, heel = pl.spec.neck?.heel_y ?? pl.spec.body.upper_bout_y + 0.1;
  const rb = { violin: 9, viola: 10, cello: 21 }[pl.kind];
  const zc = (pl.spec.body.top_plate_at_bridge ?? -0.03) - (pl.kind === 'cello' ? 0.1 : 0.02);
  return [['inst_body', toW([0, eb[1] + rb / 100, zc]), toW([0, heel - rb / 100, zc]), rb], ['inst_neck', toW([0, heel, 0]), toW([0, pl.scrollY, 0]), 3]];
}
function bowSeg(pl, f) {
  const M = pl.props.props.bow.bf_to_component[f];
  if (!M) return null;
  const L = pl.bow.hair_length;
  return [[pl.W(mat(M, [0, 0, 0])), pl.W(mat(M, [L, 0, 0]))], [pl.W(mat(M, [-0.02, 0, 0.016])), pl.W(mat(M, [L + 0.01, 0, 0.012]))]];
}
// optional --score: the bow position u (frog 0 .. tip 1) of the touching frames, from the brain's state (to choose a player's
// usable part of the bow at its seat: players.<p>.bowRange in the score)
const uAt = {};
if (opt('--score')) {
  const { forBake } = await import(pathToFileURL(path.join(REPO, 'src/musician/tracks.js')).href);
  for (const k of names) {
    const kind = P[k].kind;
    const fb = await forBake({ player: k, kind, spec: P[k].spec, bow: P[k].bow, argv: ['--score', opt('--score')] });
    uAt[k] = (fr) => fb.stateFn(fr * 1001 / 30000).bow.u;
  }
}
const pct = (v, q) => v.length ? +v.slice().sort((x, y) => x - y)[Math.floor(q * (v.length - 1))].toFixed(3) : null;
const out = { dir, frames: n, clear_cm: CLEAR, seats: Object.fromEntries(names.map((k) => [k, placement.players[k].seat])), bows: {} };
for (const a of names) {
  const res = {};
  for (const b of names) {
    if (b === a) continue;
    let min = Infinity, worst = null, under = 0, touch = 0, worstPart = null; const uT = [];
    for (let f = 0; f < n; f++) {
      const bs = bowSeg(P[a], f);
      if (!bs) continue;
      let dmin = Infinity, part = null;
      const caps = [...bodyCaps(P[b], f), ...instCaps(P[b], f)];
      const ob = bowSeg(P[b], f);
      if (ob) caps.push(['bow', ob[0][0], ob[0][1], 0.6], ['bow_stick', ob[1][0], ob[1][1], 0.6]);
      for (const [nm, p, q, r] of caps) for (const [s0, s1] of bs) { const d = segSeg(s0, s1, p, q) - r - 0.6; if (d < dmin) { dmin = d; part = nm; } }
      if (dmin < CLEAR) under++;
      if (dmin < 0) { touch++; if (uAt[a]) uT.push(uAt[a](f)); }
      if (dmin < min) { min = dmin; worst = f; worstPart = part; }
    }
    res[b] = { min_cm: +min.toFixed(1), worst_frame: worst, worst_part: worstPart, frames_under_clear: under, frames_touching: touch, ...(uAt[a] && uT.length ? { touching_u: { min: pct(uT, 0), p10: pct(uT, 0.1), p50: pct(uT, 0.5), p90: pct(uT, 0.9), max: pct(uT, 1) } } : {}) };
  }
  out.bows[a] = res;
}
// the players' bodies against each other (arms / heads; seats are fixed, so this only flags gross overlaps)
out.bodies = {};
for (const a of names) for (const b of names) {
  if (a >= b) continue;
  let min = Infinity, wf = null, wp = null;
  for (let f = 0; f < n; f += 2) {
    const ca = [...bodyCaps(P[a], f), ...instCaps(P[a], f)], cb = [...bodyCaps(P[b], f), ...instCaps(P[b], f)];
    for (const [na, p1, q1, r1] of ca) for (const [nb, p2, q2, r2] of cb) { const d = segSeg(p1, q1, p2, q2) - r1 - r2; if (d < min) { min = d; wf = f; wp = `${na}/${nb}`; } }
  }
  out.bodies[`${a}-${b}`] = { min_cm: +min.toFixed(1), worst_frame: wf, parts: wp };
}
fs.writeFileSync(path.join(dir, 'cross_check.json'), JSON.stringify(out, null, 1));
console.log(JSON.stringify(out, null, 1));

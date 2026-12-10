// Fine cross-player check on the REAL skin (tools/musician/rigs/<player>_skin.json, the body + head surfaces at 8 / 5 mm) for the
// frames the capsule check (check_perf.mjs) flags: body against body, and every bow (hair line + stick) against the other bodies.
//   node tools/musician/perf/check_skin.mjs <bake dir> [--margin 2] [--step 1]
//   -> <bake dir>/skin_check.json: per pair the minimum skin-skin distance (cm, negative impossible: points only, so 0 = within a
//      voxel) over the flagged frames, frames under 1 cm, the worst frame and bones; per bow and body the same.
// Poses: the bake's anim JSON (UE locals -> rig locals, FK on the rig), seats as in check_perf.mjs (yaw -90).
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const REPO = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../../..');
const imp = (p) => import(new URL('file:///' + path.join(REPO, p).replace(/\\/g, '/')).href);
const { Rig } = await imp('src/musician/motion/rig.js');
const { Skin } = await imp('src/musician/motion/collide.js');
const { fromUEQuat, fromUEPos } = await imp('src/musician/motion/body.js');

const argv = process.argv.slice(2);
const dir = argv[0];
const opt = (k, d = null) => { const i = argv.indexOf(k); return i >= 0 ? argv[i + 1] : d; };
const MARGIN = +opt('--margin', 2);
const cc = JSON.parse(fs.readFileSync(path.join(dir, 'cross_check.json'), 'utf8'));
const place = JSON.parse(fs.readFileSync(opt('--placement', 'T:/unreal/metahuman/src/players/placement.json'), 'utf8'));
const labelOf = (p) => (p === 'cellist' ? 'cello' : p);
const SEGS = ['head', 'neck_01', 'neck_02', 'spine_03', 'spine_04', 'spine_05', 'clavicle_l', 'clavicle_r', 'upperarm_l', 'upperarm_r', 'lowerarm_l', 'lowerarm_r', 'hand_l', 'hand_r', 'thigh_l', 'thigh_r'];
const cache = {};
function player(p) {
  if (cache[p]) return cache[p];
  const rig = new Rig(JSON.parse(fs.readFileSync(path.join(REPO, 'tools/musician/rigs', `${p}.json`), 'utf8')));
  const skin = new Skin(rig, JSON.parse(fs.readFileSync(path.join(REPO, 'tools/musician/rigs', `${p}_skin.json`), 'utf8')));
  const anim = JSON.parse(fs.readFileSync(path.join(dir, `${labelOf(p)}_anim.json`), 'utf8'));
  const props = JSON.parse(fs.readFileSync(path.join(dir, `${labelOf(p)}_props.json`), 'utf8'));
  const bow = JSON.parse(fs.readFileSync(path.join(REPO, 'tools/musician/instruments', `${props.kind}_bow.json`), 'utf8'));
  const seat = place.players[p].seat, loc = [seat[0] * 100, seat[1] * 100, 0];
  const bones = skin.of(SEGS);
  return (cache[p] = { rig, skin, anim, props, bow, loc, bones });
}
const W = (pl, c) => [pl.loc[0] + c[1], pl.loc[1] - c[0], pl.loc[2] + c[2]];
function skinWorld(p, f) {
  const pl = player(p), locals = {};
  for (const [b, tr] of Object.entries(pl.anim.bones)) locals[b] = fromUEQuat(tr.q[f]);
  const pose = pl.rig.fk(locals, { pelvis: fromUEPos(pl.anim.bones.pelvis.p[f]) });
  return pl.skin.world(pose, pl.bones).map((q) => ({ p: W(pl, [q.p[0] * 100, -q.p[1] * 100, q.p[2] * 100]), n: [-q.n[1], -q.n[0], q.n[2]], bone: q.bone }));
}
const mat = (m, v) => [m[0] * v[0] + m[4] * v[1] + m[8] * v[2] + m[12], m[1] * v[0] + m[5] * v[1] + m[9] * v[2] + m[13], m[2] * v[0] + m[6] * v[1] + m[10] * v[2] + m[14]];
function bowLines(p, f) {
  const pl = player(p), M = pl.props.props.bow.bf_to_component[f], L = pl.bow.hair_length;
  return [[W(pl, mat(M, [0, 0, 0])), W(pl, mat(M, [L, 0, 0]))], [W(pl, mat(M, [-0.02, 0, 0.016])), W(pl, mat(M, [L + 0.01, 0, 0.012]))]];
}
function ptSeg(p, a, b) {
  const ab = [b[0] - a[0], b[1] - a[1], b[2] - a[2]], ap = [p[0] - a[0], p[1] - a[1], p[2] - a[2]];
  const t = Math.max(0, Math.min(1, (ap[0] * ab[0] + ap[1] * ab[1] + ap[2] * ab[2]) / (ab[0] ** 2 + ab[1] ** 2 + ab[2] ** 2)));
  return Math.hypot(ap[0] - t * ab[0], ap[1] - t * ab[1], ap[2] - t * ab[2]);
}
// frames to examine: around the capsule check's worst frame, and every frame the capsule distance is small (re-measured coarsely here)
const n = cc.frames, step = +opt('--step', 1);
const out = { dir, bodies: {}, bows: {} };
for (const [pair, r] of Object.entries(cc.bodies)) {
  if (r.min_cm > MARGIN) continue;
  const [a, b] = pair.split('-');
  let min = Infinity, wf = null, wb = null, under = 0, tested = 0, maxDepth = 0, dWf = null, deep = 0;
  const frames = [...new Set([...Array.from({ length: Math.ceil(n / (10 * step)) }, (_, i) => i * 10 * step), r.worst_frame].filter((x) => x != null && x < n))];
  for (const f of frames) {
    const A = skinWorld(a, f), B = skinWorld(b, f);
    // B in a 3 cm voxel hash; nearest within the 27 neighbouring cells (distances > 3 cm are reported as >= 3)
    const C = 3, grid = new Map(), key = (x, y, z) => `${x},${y},${z}`;
    for (const q of B) { const k = key(Math.floor(q.p[0] / C), Math.floor(q.p[1] / C), Math.floor(q.p[2] / C)); (grid.get(k) || grid.set(k, []).get(k)).push(q); }
    let dm = C * C, bb = null, depth = 0;
    for (const q of A) {
      let qn = C * C, qs = null;
      const ix = Math.floor(q.p[0] / C), iy = Math.floor(q.p[1] / C), iz = Math.floor(q.p[2] / C);
      for (let dx = -1; dx <= 1; dx++) for (let dy = -1; dy <= 1; dy++) for (let dz = -1; dz <= 1; dz++) {
        const g = grid.get(key(ix + dx, iy + dy, iz + dz)); if (!g) continue;
        for (const s2 of g) { const d = (q.p[0] - s2.p[0]) ** 2 + (q.p[1] - s2.p[1]) ** 2 + (q.p[2] - s2.p[2]) ** 2; if (d < dm) { dm = d; bb = `${q.bone}/${s2.bone}`; } if (d < qn) { qn = d; qs = s2; } }
      }
      if (qs) { const sd = (q.p[0] - qs.p[0]) * qs.n[0] + (q.p[1] - qs.p[1]) * qs.n[1] + (q.p[2] - qs.p[2]) * qs.n[2]; if (sd < depth) depth = sd; }
    }
    if (depth < maxDepth) { maxDepth = depth; dWf = f; }
    if (depth < -1) deep++;
    dm = Math.sqrt(dm); tested++;
    if (dm < 1) under++;
    if (dm < min) { min = dm; wf = f; wb = bb; }
  }
  out.bodies[pair] = { capsule_min_cm: r.min_cm, skin_min_cm: +min.toFixed(2), worst_frame: wf, bones: wb, frames_tested: tested, frames_under_1cm: under, max_penetration_cm: +(-maxDepth).toFixed(2), penetration_frame: dWf, frames_penetrating_over_1cm: deep };
  console.log('body', pair, JSON.stringify(out.bodies[pair]));
}
for (const [a, res] of Object.entries(cc.bows)) for (const [b, r] of Object.entries(res)) {
  if (r.min_cm > MARGIN) continue;
  let min = Infinity, wf = null, wb = null, touch = 0, tested = 0;
  for (let f = 0; f < n; f += step) {
    const lines = bowLines(a, f);
    const B = skinWorld(b, f).filter((q) => ptSeg(q.p, lines[0][0], lines[0][1]) < 15);
    if (!B.length) continue;
    let dm = Infinity, bb = null;
    for (const q of B) for (const [s0, s1] of lines) { const d = ptSeg(q.p, s0, s1) - 0.5; if (d < dm) { dm = d; bb = q.bone; } }
    tested++;
    if (dm < 0.3) touch++;
    if (dm < min) { min = dm; wf = f; wb = bb; }
  }
  out.bows[`${a}->${b}`] = { capsule_min_cm: r.min_cm, skin_min_cm: +min.toFixed(2), worst_frame: wf, bone: wb, frames_near: tested, frames_touching_skin: touch };
  console.log('bow', a, '->', b, JSON.stringify(out.bows[`${a}->${b}`]));
}
fs.writeFileSync(path.join(dir, 'skin_check.json'), JSON.stringify(out, null, 1));

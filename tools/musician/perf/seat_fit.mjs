// Seat spacing for the carriage (round 2): how far apart the side-by-side players must sit so that bodies and bows clear each other on
// the REAL skin (tools/musician/rigs/<player>_skin.json), and whether the moved players still fit the bench and clear the window wall.
//   node tools/musician/perf/seat_fit.mjs <bake dir> [--placement <json>] [--step 10] [--sweep 0,4,8,...] [--out <json>]
// For every pair (cellist|violin_left, viola_right|violin_right) the INNER player (aisle side, smaller UE y) is moved towards the aisle
// and the OUTER player towards the wall by half of each sweep value (cm); per value: body-body min skin distance and max penetration over
// the sampled frames, bow (hair + stick lines) vs the neighbour's skin, and per player the skin's max UE y (wall: window wall inner face
// y = 144 cm, bench seat y 45.5..141 cm) and the pelvis y. Seats as in check_perf.mjs: placement seat (x, z) m -> UE (100 x, 100 z, 0), yaw -90.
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
const place = JSON.parse(fs.readFileSync(opt('--placement', 'T:/unreal/metahuman/src/players/placement.json'), 'utf8'));
const STEP = +opt('--step', 10);
const VOX = +opt('--voxel', 3);                 // cm: body distances beyond it are reported as the voxel size
const SWEEP = (opt('--sweep', '0,4,8,12,16,20,24,28,32')).split(',').map(Number);
const PAIRS = [['cellist', 'violin_left'], ['viola_right', 'violin_right']];
const labelOf = (p) => (p === 'cellist' ? 'cello' : p);
const SEGS = ['head', 'neck_01', 'neck_02', 'spine_03', 'spine_04', 'spine_05', 'clavicle_l', 'clavicle_r', 'upperarm_l', 'upperarm_r', 'lowerarm_l', 'lowerarm_r', 'hand_l', 'hand_r', 'thigh_l', 'thigh_r', 'pelvis', 'calf_l', 'calf_r'];
const cache = {};
function player(p) {
  if (cache[p]) return cache[p];
  const rig = new Rig(JSON.parse(fs.readFileSync(path.join(REPO, 'tools/musician/rigs', `${p}.json`), 'utf8')));
  const skin = new Skin(rig, JSON.parse(fs.readFileSync(path.join(REPO, 'tools/musician/rigs', `${p}_skin.json`), 'utf8')));
  const anim = JSON.parse(fs.readFileSync(path.join(dir, `${labelOf(p)}_anim.json`), 'utf8'));
  const props = JSON.parse(fs.readFileSync(path.join(dir, `${labelOf(p)}_props.json`), 'utf8'));
  const bow = JSON.parse(fs.readFileSync(path.join(REPO, 'tools/musician/instruments', `${props.kind}_bow.json`), 'utf8'));
  const seat = place.players[p].seat, loc = [seat[0] * 100, seat[1] * 100, 0];
  return (cache[p] = { rig, skin, anim, props, bow, loc, bones: skin.of(SEGS.filter((s) => rig.bone(s))) });
}
const W = (pl, c) => [pl.loc[0] + c[1], pl.loc[1] - c[0], pl.loc[2] + c[2]];
function skinWorld(p, f) {
  const pl = player(p), locals = {};
  for (const [b, tr] of Object.entries(pl.anim.bones)) locals[b] = fromUEQuat(tr.q[f]);
  const pose = pl.rig.fk(locals, { pelvis: fromUEPos(pl.anim.bones.pelvis.p[f]) });
  const pel = pose.p.get('pelvis');
  return { pts: pl.skin.world(pose, pl.bones).map((q) => ({ p: W(pl, [q.p[0] * 100, -q.p[1] * 100, q.p[2] * 100]), n: [-q.n[1], -q.n[0], q.n[2]], bone: q.bone })), pelvis: W(pl, [pel[0] * 100, -pel[1] * 100, pel[2] * 100]) };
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
// nearest distance and deepest signed penetration of A's points into B's surface, B shifted by dy (cm, UE y)
function bodyBody(A, B, dy) {
  const C = VOX, grid = new Map(), key = (x, y, z) => `${x},${y},${z}`;
  for (const q of B) { const p = [q.p[0], q.p[1] + dy, q.p[2]]; const k = key(Math.floor(p[0] / C), Math.floor(p[1] / C), Math.floor(p[2] / C)); (grid.get(k) || grid.set(k, []).get(k)).push({ p, n: q.n, bone: q.bone }); }
  let dm = C * C, bb = null, depth = 0;
  for (const q of A) {
    let qn = C * C, qs = null;
    const ix = Math.floor(q.p[0] / C), iy = Math.floor(q.p[1] / C), iz = Math.floor(q.p[2] / C);
    for (let dx = -1; dx <= 1; dx++) for (let ddy = -1; ddy <= 1; ddy++) for (let dz = -1; dz <= 1; dz++) {
      const g = grid.get(key(ix + dx, iy + ddy, iz + dz)); if (!g) continue;
      for (const s2 of g) { const d = (q.p[0] - s2.p[0]) ** 2 + (q.p[1] - s2.p[1]) ** 2 + (q.p[2] - s2.p[2]) ** 2; if (d < dm) { dm = d; bb = `${q.bone}/${s2.bone}`; } if (d < qn) { qn = d; qs = s2; } }
    }
    if (qs) { const sd = (q.p[0] - qs.p[0]) * qs.n[0] + (q.p[1] - qs.p[1]) * qs.n[1] + (q.p[2] - qs.p[2]) * qs.n[2]; if (sd < depth) depth = sd; }
  }
  return { d: Math.sqrt(dm), depth: -depth, bones: bb };
}
const n = player('cellist').anim.frames;
const frames = Array.from({ length: Math.ceil(n / STEP) }, (_, i) => i * STEP);
// --moves "iDx,iDy,oDx,oDy;...": explicit moves (cm; UE x forward, y towards the wall) of the inner and the outer player per config;
// default = the symmetric lateral sweep (inner -s/2, outer +s/2)
const MOVES = opt('--moves') ? opt('--moves').split(';').filter(Boolean).map((c) => c.split(',').map(Number)) : SWEEP.map((s) => [0, -s / 2, 0, s / 2]);
const sh = (pts, dx, dy) => pts.map((q) => ({ p: [q.p[0] + dx, q.p[1] + dy, q.p[2]], n: q.n, bone: q.bone }));
const shL = (L, dx, dy) => L.map(([a, b]) => [[a[0] + dx, a[1] + dy, a[2]], [b[0] + dx, b[1] + dy, b[2]]]);
const out = { dir, placement: opt('--placement', 'default'), step: STEP, wall_y_cm: 144, bench_y_cm: [45.5, 141], seats: {}, pairs: {} };
const rd = (x) => (typeof x === 'number' ? +x.toFixed(2) : Array.isArray(x) ? x.map(rd) : x && typeof x === 'object' ? Object.fromEntries(Object.entries(x).map(([k, v]) => [k, rd(v)])) : x);
for (const [inner, outer] of PAIRS) {
  const kIO = `${inner}->${outer}`, kOI = `${outer}->${inner}`;
  const res = MOVES.map((m) => ({ move_cm: { inner: [m[0], m[1]], outer: [m[2], m[3]] }, body_min_cm: Infinity, body_worst_frame: null, body_bones: null, max_pen_cm: 0, frames_touching: 0,
    bow_min_cm: { [kIO]: Infinity, [kOI]: Infinity }, bow_touch_frames: { [kIO]: 0, [kOI]: 0 }, outer_skin_max_y_cm: -Infinity, outer_bow_max_y_cm: -Infinity, inner_skin_min_y_cm: Infinity,
    inner_pelvis_cm: null, outer_pelvis_cm: null }));
  for (const f of frames) {
    const I = skinWorld(inner, f), O = skinWorld(outer, f);
    const bI = bowLines(inner, f), bO = bowLines(outer, f);
    MOVES.forEach(([ix, iy, ox, oy], j) => {
      const r = res[j];
      const Is = sh(I.pts, ix, iy), Os = sh(O.pts, ox, oy);
      const bb = bodyBody(Is, Os, 0);
      if (bb.d < r.body_min_cm) { r.body_min_cm = bb.d; r.body_worst_frame = f; r.body_bones = bb.bones; }
      if (bb.depth > r.max_pen_cm) r.max_pen_cm = bb.depth;
      if (bb.d < 0.5 || bb.depth > 0.3) r.frames_touching++;
      for (const [who, L, skin] of [[kIO, shL(bI, ix, iy), Os], [kOI, shL(bO, ox, oy), Is]]) {
        let dm = Infinity;
        for (const q of skin) { if (ptSeg(q.p, L[0][0], L[0][1]) > 15) continue; for (const [a, b] of L) dm = Math.min(dm, ptSeg(q.p, a, b) - 0.5); }
        r.bow_min_cm[who] = Math.min(r.bow_min_cm[who], dm); if (dm < 0.3) r.bow_touch_frames[who]++;
      }
      for (const [a, b] of bO) r.outer_bow_max_y_cm = Math.max(r.outer_bow_max_y_cm, a[1] + oy, b[1] + oy);
      for (const q of Os) r.outer_skin_max_y_cm = Math.max(r.outer_skin_max_y_cm, q.p[1]);
      for (const q of Is) r.inner_skin_min_y_cm = Math.min(r.inner_skin_min_y_cm, q.p[1]);
      r.inner_pelvis_cm = [I.pelvis[0] + ix, I.pelvis[1] + iy]; r.outer_pelvis_cm = [O.pelvis[0] + ox, O.pelvis[1] + oy];
    });
  }
  out.pairs[`${inner}|${outer}`] = res.map(rd);
  out.seats[inner] = place.players[inner].seat; out.seats[outer] = place.players[outer].seat;
  for (const r of res) console.log(inner, outer, `${JSON.stringify(r.move_cm)}: body min ${r.body_min_cm.toFixed(2)} pen ${r.max_pen_cm.toFixed(2)} touch ${r.frames_touching}/${frames.length} (${r.body_bones}) bows ${Object.entries(r.bow_min_cm).map(([k, v]) => `${k} ${v.toFixed(1)}`).join(' ')} | outer skin/bow max y ${r.outer_skin_max_y_cm.toFixed(1)}/${r.outer_bow_max_y_cm.toFixed(1)} pelvis in/out ${rd(r.inner_pelvis_cm)} ${rd(r.outer_pelvis_cm)}`);
}
fs.writeFileSync(opt('--out', path.join(dir, 'seat_fit.json')), JSON.stringify(out, null, 1));

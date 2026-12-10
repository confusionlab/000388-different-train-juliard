// Check the studio's streamed frames against bake.mjs for the same params and window (exactness, and the UE conversion the viewport
// uses when it shows a bake): component-space bone positions from the bake's anim JSON (UE locals -> FK) vs the studio's rig-frame
// world positions converted with (x, -y, z) x 100.
//   node tools/musician/studio/test/compare_bake.mjs <studio dump.json (latency.mjs --dump)> <bake dir> <kind> <rig player>
import fs from 'node:fs';
const [dumpF, bakeDir, kind, player] = process.argv.slice(2);
const dump = JSON.parse(fs.readFileSync(dumpF, 'utf8'));
const anim = JSON.parse(fs.readFileSync(`${bakeDir}/${kind}_anim.json`, 'utf8'));
const rig = JSON.parse(fs.readFileSync(`tools/musician/rigs/${player}.json`, 'utf8'));
const names = rig.bones.map((b) => b.name);
const qmul = (a, b) => [a[3] * b[0] + a[0] * b[3] + a[1] * b[2] - a[2] * b[1], a[3] * b[1] - a[0] * b[2] + a[1] * b[3] + a[2] * b[0], a[3] * b[2] + a[0] * b[1] - a[1] * b[0] + a[2] * b[3], a[3] * b[3] - a[0] * b[0] - a[1] * b[1] - a[2] * b[2]];
const qrot = (q, v) => { const u = [q[0], q[1], q[2]], w = q[3]; const c = (a, b) => [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]]; const t = c(u, v).map((x) => 2 * x); const ct = c(u, t); return [v[0] + w * t[0] + ct[0], v[1] + w * t[1] + ct[1], v[2] + w * t[2] + ct[2]]; };
const qinv = (q) => [-q[0], -q[1], -q[2], q[3]];
const rest = anim.rest, keyed = anim.bones;
const order = []; const seen = new Set();
const visit = (b) => { if (seen.has(b) || !rest[b]) return; if (rest[b].parent) visit(rest[b].parent); seen.add(b); order.push(b); };
Object.keys(rest).forEach(visit);
const restLocal = {};
for (const b of order) { const par = rest[b].parent; if (par && rest[par]) { const pq = rest[par].q; restLocal[b] = [qmul(qinv(pq), rest[b].q), qrot(qinv(pq), rest[b].p.map((x, i) => x - rest[par].p[i]))]; } else restLocal[b] = [rest[b].q, rest[b].p]; }
let worst = 0, worstAt = null, n = 0, sum = 0;
const check = ['hand_l', 'index_03_l', 'middle_03_l', 'ring_03_l', 'pinky_03_l', 'thumb_03_l', 'hand_r', 'index_03_r', 'head', 'lowerarm_l', 'lowerarm_r'];
for (let i = 0; i < Math.min(anim.frames, dump.frames.length); i++) {
  const W = {};
  for (const b of order) {
    const k = keyed[b]; const q = k ? k.q[i] : restLocal[b][0], p = k ? k.p[i] : restLocal[b][1];
    const par = rest[b].parent;
    W[b] = par && W[par] ? [qmul(W[par][0], q), W[par][1].map((x, j) => x + qrot(W[par][0], p)[j])] : [q, p];
  }
  const d = dump.frames[i].data;
  for (const b of check) {
    const bi = names.indexOf(b); const pr = [d[bi * 12 + 9], d[bi * 12 + 10], d[bi * 12 + 11]];
    const ue = [pr[0] * 100, -pr[1] * 100, pr[2] * 100];
    const e = Math.hypot(...ue.map((x, j) => x - W[b][1][j])) * 10;   // mm
    n++; sum += e; if (e > worst) { worst = e; worstAt = { frame: i, bone: b }; }
  }
}
console.log(JSON.stringify({ frames: Math.min(anim.frames, dump.frames.length), bones_checked: check.length, mean_mm: +(sum / n).toFixed(4), max_mm: +worst.toFixed(4), worst_at: worstAt }));

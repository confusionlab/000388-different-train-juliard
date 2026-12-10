// Car-body bake of the train motion for Unreal: the SAME model as the web (src/train/trainshake.js), run in Node.
//
//   node tools/train3d/trainshake_bake.mjs [--params trainshake_params.json] [--speed <m/s>] [--frames 1700]
//        [--out T:/dt-work/quartet3d/trainshake/bake] [--src T:/unreal/src]
//
// Speed, frame rate, frames and cameras come from tools/unreal/dt_config.json (train_speed_mps, fps, cameras) unless given.
// The track repeats exactly every frames x speed / fps metres (loopSeconds x loopSpeed), so key n equals key 0 and the
// sequences loop without a jump. Writes <out>/car_body.json (and a copy to <src>/trainshake/car_body.json, which switches
// the train motion on in the Unreal build: tools/unreal/ue_trainshake.py):
//   { fps, frames, speed, loop_m, params, pivot_web, pivot_cm,
//     rig: { loc: [[dx, dy, dz] cm per key], rot: [[9 floats: rotation matrix, row-major, Unreal axes] per key] },   keys 0..frames
//     cameras: { <name>: { mount: true, loc: [...], rot: [...] } }   the coach-mounted cameras' operator shake, relative to their
//              rest place on the coach (rotation about the camera, Unreal axes); `window`-type cameras are not listed (world)
//     events: [[t, axle, rail, strength]...]   joint crossings in the segment (for sound later)
//     metrics: {...} }
// Unreal frame: web (x, y up, z) metres -> Unreal (x, z, y) x 100 cm; a rotation R_w -> R_u = P R_w P (P swaps y and z).
import fs from 'fs';
import path from 'path';
import { fileURLToPath } from 'url';
import { createTrainShake, GEOM, SEAT } from '../../src/train/trainshake.js';

const HERE = path.dirname(fileURLToPath(import.meta.url));
const argv = process.argv.slice(2);
const opt = (k, d) => { const i = argv.indexOf(k); return i >= 0 ? argv[i + 1] : d; };
const CFG = JSON.parse(fs.readFileSync(path.join(HERE, '../unreal/dt_config.json'), 'utf8'));
const OUT = opt('--out', 'T:/dt-work/quartet3d/trainshake/bake');
const SRC = opt('--src', CFG.src);
const speed = +opt('--speed', CFG.train_speed_mps);
const frames = +opt('--frames', 1700);
const fps = CFG.fps[0] / CFG.fps[1];
const user = opt('--params') ? JSON.parse(fs.readFileSync(opt('--params'), 'utf8')) : {};
const params = { ...user, loopSeconds: frames / fps, loopSpeed: speed, bakeSpeed: speed, enabled: true };
const ts = createTrainShake(params);
// coach-mounted cameras: a camera operator seated at each (dynamic shake only); the camera outside the coach stays in the world
const half = 1.45;
const mounted = Object.entries(CFG.cameras).filter(([, c]) => Math.abs(c.pos[2]) < half - 0.05 && Math.abs(c.pos[0]) < 7);
const seatOf = {};
for (const [name, c] of mounted) seatOf[name] = ts.addSeat('cam_' + name, [c.pos[0], 0.465, c.pos[2]], 'operator');
const camShake = +(user.camShake ?? ts.params.camShake);

// rotation vector (web) -> 3x3 (web), then Unreal: R_u = P R_w P
function rotMat(rx, ry, rz) {
  const a = Math.hypot(rx, ry, rz);
  if (a < 1e-15) return [1, 0, 0, 0, 1, 0, 0, 0, 1];
  const x = rx / a, y = ry / a, z = rz / a, c = Math.cos(a), s = Math.sin(a), C = 1 - c;
  return [c + x * x * C, x * y * C - z * s, x * z * C + y * s,
    y * x * C + z * s, c + y * y * C, y * z * C - x * s,
    z * x * C - y * s, z * y * C + x * s, c + z * z * C];
}
const toUE = (R) => { const idx = [0, 2, 1]; const o = new Array(9); for (let i = 0; i < 3; i++) for (let j = 0; j < 3; j++) o[i * 3 + j] = R[idx[i] * 3 + idx[j]]; return o; };
const v3 = (x, y, z) => [x * 100, z * 100, y * 100];
const r6 = (x) => +x.toFixed(6);

const rig = { loc: [], rot: [] }, cams = {};
for (const [name] of mounted) cams[name] = { mount: true, loc: [], rot: [] };
const acc = { fy: [], fz: [], fx: [] };
for (let k = 0; k <= frames; k++) {
  const t = k / fps, st = ts.sampleTime(t, speed);
  const b = st.body;
  rig.loc.push(v3(b[0], b[1], b[2]).map(r6));
  rig.rot.push(toUE(rotMat(b[3], b[4], b[5])).map((x) => +x.toFixed(9)));
  for (const [name, c] of mounted) {
    const o = st.seats[seatOf[name]], he = 0.72;
    // the operator's head: translation of the eye and rotation about it, coach axes, x camShake
    const dx = -he * o[SEAT.pitch], dy = o[SEAT.compress] + 0.6 * o[SEAT.hfY], dz = he * o[SEAT.lean];
    const rx = o[SEAT.lean] + o[SEAT.headRoll], rz = o[SEAT.pitch] + o[SEAT.headNod];
    cams[name].loc.push(v3(dx * camShake, dy * camShake, dz * camShake).map(r6));
    cams[name].rot.push(toUE(rotMat(rx * camShake, 0, rz * camShake)).map((x) => +x.toFixed(9)));
  }
  const f = ts.feltAt(1.0, 0, 0.5);
  acc.fx.push(f[0]); acc.fy.push(f[1]); acc.fz.push(f[2]);
}
const events = [];
ts.events(0, speed * frames / fps, speed, (sc, ax, rail, str) => events.push([+(sc / speed).toFixed(4), ax, rail, +str.toFixed(3)]));
events.sort((a, b) => a[0] - b[0]);
const rms = (a) => Math.sqrt(a.reduce((s, x) => s + x * x, 0) / a.length);
const loopErr = Math.max(...rig.loc[0].map((x, i) => Math.abs(x - rig.loc[frames][i])), ...rig.rot[0].map((x, i) => Math.abs(x - rig.rot[frames][i]) * 1e3));
const out = {
  fps: CFG.fps, frames, keys: frames + 1, speed, loop_m: ts.L, rail_m: ts.P, params: ts.exportParams(), cam_shake: camShake,
  pivot_web: GEOM.pivot, pivot_cm: v3(...GEOM.pivot),
  note: 'rig = car body about its centre of mass (pivot): loc = displacement of the pivot (cm), rot = rotation about it (row-major, Unreal axes). cameras: relative to the camera rest place on the coach.',
  rig, cameras: cams, events,
  metrics: { rms_ms2: { fx: +rms(acc.fx).toFixed(3), fy: +rms(acc.fy).toFixed(3), fz: +rms(acc.fz).toFixed(3) }, knocks_per_s: +(events.length / (frames / fps)).toFixed(2),
    loop_error: +loopErr.toExponential(2), rig_rms_mm: [0, 1, 2].map((i) => +(rms(rig.loc.map((l) => l[i])) * 10).toFixed(2)) },
};
fs.mkdirSync(OUT, { recursive: true });
fs.writeFileSync(path.join(OUT, 'car_body.json'), JSON.stringify(out));
if (SRC && SRC !== 'none') { fs.mkdirSync(path.join(SRC, 'trainshake'), { recursive: true }); fs.copyFileSync(path.join(OUT, 'car_body.json'), path.join(SRC, 'trainshake', 'car_body.json')); }
console.log(JSON.stringify({ out: path.join(OUT, 'car_body.json'), src: SRC, speed, frames, cameras: Object.keys(cams), events: events.length, metrics: out.metrics }));

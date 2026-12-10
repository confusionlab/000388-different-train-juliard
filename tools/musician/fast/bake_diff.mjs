// Compare two bakes of the same player frame by frame (bone local rotations / positions of the anim JSON, instrument and bow actor
// transforms of the props JSON) on the frames they share. Frames are aligned on the take's grid by props.json audio_t0 (score time
// of frame 0), so a window or chunk bake compares against a whole-take bake directly.
//
//   node tools/musician/fast/bake_diff.mjs <bakeA dir> <bakeB dir> [--name cello] [--json out.json] [--tol 0.5] [--quiet]
//   -> max / p99 bone angle difference (deg), worst bone, per-frame curve, props position (cm) / angle (deg) difference.
//   Exit code 1 if the max bone angle difference exceeds --tol degrees (default: report only).
import fs from 'node:fs';
import path from 'node:path';

export function loadBake(dir, name) {
  const rd = (s) => JSON.parse(fs.readFileSync(path.join(dir, `${name}_${s}.json`), 'utf8'));
  const anim = rd('anim'), props = rd('props');
  const fps = props.fps || anim.fps || 30;
  return { dir, anim, props, fps, k0: Math.round((props.audio_t0 || 0) * fps) };
}

// rotation angle between unit quaternions from the chord (|a - b| = 2 sin(angle / 4)); acos of the dot product loses ~0.2 deg to the
// 6-decimal rounding of the anim JSON near identity
const qang = (a, b) => { const dm = Math.hypot(a[0] - b[0], a[1] - b[1], a[2] - b[2], a[3] - b[3]), dp = Math.hypot(a[0] + b[0], a[1] + b[1], a[2] + b[2], a[3] + b[3]); return 4 * Math.asin(Math.min(1, Math.min(dm, dp) / 2)) * 180 / Math.PI; };
const dist = (a, b) => Math.hypot(a[0] - b[0], a[1] - b[1], a[2] - b[2]);

export function diffBakes(A, B) {
  const lo = Math.max(A.k0, B.k0), hi = Math.min(A.k0 + A.anim.frames, B.k0 + B.anim.frames) - 1;
  if (hi < lo) throw new Error(`no shared frames (A ${A.k0}+${A.anim.frames}, B ${B.k0}+${B.anim.frames})`);
  const bones = Object.keys(A.anim.bones).filter((n) => B.anim.bones[n]);
  const perFrame = [], all = [];
  let worst = { deg: 0 }, posMax = 0, propP = 0, propQ = 0;
  for (let k = lo; k <= hi; k++) {
    const ia = k - A.k0, ib = k - B.k0;
    let fm = 0, fb = '';
    for (const n of bones) {
      const d = qang(A.anim.bones[n].q[ia], B.anim.bones[n].q[ib]);
      if (d > fm) { fm = d; fb = n; }
      posMax = Math.max(posMax, dist(A.anim.bones[n].p[ia], B.anim.bones[n].p[ib]));
    }
    perFrame.push(+fm.toFixed(4)); all.push(fm);
    if (fm > worst.deg) worst = { deg: +fm.toFixed(4), bone: fb, frame: k };
    for (const pr of ['instrument', 'bow']) {
      const a = A.props.props[pr], b = B.props.props[pr];
      if (!a?.p?.[ia] || !b?.p?.[ib]) continue;
      propP = Math.max(propP, dist(a.p[ia], b.p[ib])); propQ = Math.max(propQ, qang(a.q[ia], b.q[ib]));
    }
  }
  const s = all.slice().sort((x, y) => x - y);
  const q = (p) => +s[Math.min(s.length - 1, Math.floor(p * (s.length - 1)))].toFixed(4);
  return { frames: [lo, hi], n: hi - lo + 1, bones: bones.length, bone_deg: { max: worst.deg, p99: q(0.99), p50: q(0.5), worst }, bone_pos_cm_max: +posMax.toFixed(4),
    props: { pos_cm_max: +propP.toFixed(4), deg_max: +propQ.toFixed(4) }, per_frame_max_deg: perFrame };
}

if (import.meta.url === `file:///${process.argv[1].replace(/\\/g, '/')}` || process.argv[1]?.endsWith('bake_diff.mjs')) {
  const argv = process.argv.slice(2);
  const opt = (k, d = null) => { const i = argv.indexOf(k); return i >= 0 ? argv[i + 1] : d; };
  const [da, db] = argv.filter((a, i) => !a.startsWith('--') && !(i > 0 && argv[i - 1].startsWith('--') && !['--quiet'].includes(argv[i - 1])));
  let name = opt('--name');
  if (!name) name = fs.readdirSync(da).find((f) => f.endsWith('_anim.json') && fs.existsSync(path.join(db, f)))?.replace(/_anim\.json$/, '');
  const r = diffBakes(loadBake(da, name), loadBake(db, name));
  if (opt('--json')) fs.writeFileSync(opt('--json'), JSON.stringify(r, null, 1));
  const { per_frame_max_deg, ...head } = r;
  console.log(JSON.stringify({ name, ...head }));
  if (!argv.includes('--quiet')) console.log('per-frame max deg (first 40):', per_frame_max_deg.slice(0, 40).join(' '));
  const tol = opt('--tol');
  if (tol !== null && r.bone_deg.max > +tol) process.exit(1);
}

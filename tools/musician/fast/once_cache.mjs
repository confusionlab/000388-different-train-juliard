// Disk cache of the engine's once-per-take solves (tools/musician/bake.mjs --cache). A bake process spends 14-19 s before its first
// frame on solves that only depend on the take: the bow grip table (bow.js buildTable, 21 bow places x 7 string levels of full
// grip solves), the cello hold + knees / the violin hold + rest position, the bow tip side and the reference grip. Window bakes
// and parallel chunks pay that per process, so they are cached here after the first frame and restored before it.
//
// Exactness: values go through v8.serialize (doubles bit-exact, Maps / typed arrays kept), and the key is a SHA-1 of everything they
// can depend on: every source file under src/musician and src/train/procplay_rigs.js, the bake's command line (minus the output /
// window flags), the content of every file named on it and of the rig, skin, points, spec, bow and base files, and the values of
// every environment variable the engine reads (process.env.X in those sources). Any engine edit -> a new key -> a fresh solve.
// Verified bit-identical (bake_diff 0.0 deg, identical files) against bakes without the cache; docs/MUSICIAN.md "Fast iteration".
import fs from 'node:fs';
import path from 'node:path';
import crypto from 'node:crypto';
import v8 from 'node:v8';
import { pathToFileURL } from 'node:url';

const SKIP = new Set(['--out', '--name', '--f0', '--f1', '--warm', '--metrics-from', '--cache-dir']);
const FLAGS = new Set(['--raw-metrics', '--cache', '--no-prime', '--count']);

function walk(dir, out = []) {
  if (!fs.existsSync(dir)) return out;
  for (const e of fs.readdirSync(dir, { withFileTypes: true }).sort((a, b) => a.name.localeCompare(b.name))) {
    const p = path.join(dir, e.name);
    if (e.isDirectory()) walk(p, out); else if (/\.(m?js|json)$/.test(e.name)) out.push(p);
  }
  return out;
}

export function cacheKey({ repo, argv, files }) {
  const h = crypto.createHash('sha1');
  const srcs = [...walk(path.join(repo, 'src/musician')), path.join(repo, 'src/train/procplay_rigs.js')];
  const envNames = new Set();
  for (const f of srcs) {
    const s = fs.readFileSync(f);
    h.update(path.relative(repo, f)); h.update(s);
    for (const m of s.toString('utf8').matchAll(/process\.env\.([A-Za-z0-9_]+)/g)) envNames.add(m[1]);
  }
  for (const n of [...envNames].sort()) h.update(`env ${n}=${process.env[n] ?? ''}\n`);
  const args = [];
  for (let i = 0; i < argv.length; i++) {
    if (SKIP.has(argv[i])) { i++; continue; }
    if (FLAGS.has(argv[i])) continue;
    args.push(argv[i]);
  }
  h.update(`argv ${JSON.stringify(args)}\n`);
  const named = new Set([...files, ...args.filter((a) => !a.startsWith('--'))].map((f) => path.resolve(repo, f)));
  for (const f of [...named].sort()) if (fs.existsSync(f) && fs.statSync(f).isFile()) { h.update(`file ${f}\n`); h.update(fs.readFileSync(f)); }
  return h.digest('hex');
}

// class instances inside the cached values (e.g. the cello hold's landmarks carry a collide.js PointCloud): v8.serialize keeps their
// data but not their prototype, so their paths and class names are stored and the prototypes re-attached from the engine's exported
// classes on restore; a value holding a class the engine does not export is not cached.
const BUILTIN = new Set([Object.prototype, Array.prototype, Map.prototype, Set.prototype, Date.prototype, null]);
function instances(v, at, out, seen = new Set()) {
  if (v === null || typeof v !== 'object' || seen.has(v) || ArrayBuffer.isView(v)) return out;
  seen.add(v);
  const pr = Object.getPrototypeOf(v);
  if (!BUILTIN.has(pr)) out.push({ at: [...at], cls: pr.constructor?.name });
  if (v instanceof Map) { let i = 0; for (const [, x] of v) instances(x, [...at, { map: i++ }], out, seen); }
  else for (const k of Object.keys(v)) instances(v[k], [...at, k], out, seen);
  return out;
}
const getAt = (root, at) => at.reduce((o, k) => (o == null ? o : typeof k === 'object' ? [...o.values()][k.map] : o[k]), root);
async function engineClasses(repo) {
  const dir = path.join(repo, 'src/musician/motion'), cls = {};
  for (const f of fs.readdirSync(dir).filter((f) => f.endsWith('.js'))) {
    const m = await import(pathToFileURL(path.join(dir, f)).href);
    for (const v of Object.values(m)) if (typeof v === 'function' && /^class\b/.test(Function.prototype.toString.call(v))) cls[v.name] = v;
  }
  return cls;
}

// fields set lazily on the first frame (performer.js frame(): `if (!this._hold)`, `this._tipSign ?? ...`, `if (!this.bowHand.table)`)
const FIELDS = ['_hold', '_legs', '_vh', '_vrest', '_fwd', '_tipSign'];
const BOW_FIELDS = ['ref', 'table'];
const BOW_AFTER_TABLE = ['lastDx', 'proxW'];
const LH_FIELDS = ['_hfTab'];                 // the left hand's seed table (lefthand.js hfBuild, motion round 8)        // the bow hand's scratch state as buildTable leaves it (frame 0 starts from it)

export async function attach(P, { repo, argv, files, dir = 'T:/unreal/musician/speed/cache', key: ownKey = null }) {
  // ownKey: a caller that knows exactly what its once-per-take solves depend on (the fingering studio) passes its own key
  const key = ownKey || cacheKey({ repo, argv, files });
  const file = path.join(dir, `${key}.v8`);
  const st = { key, file, hit: false, saved: false };
  if (fs.existsSync(file)) {
    try {
      const snap = v8.deserialize(fs.readFileSync(file));
      if (snap.classes?.length) {
        const C = await engineClasses(repo);
        for (const { at, cls } of snap.classes) { const o = getAt(snap, at); if (!C[cls] || !o) throw new Error(`class ${cls} at ${at.join('.')}`); Object.setPrototypeOf(o, C[cls].prototype); }
      }
      for (const f of FIELDS) if (f in snap.P) P[f] = snap.P[f];
      for (const f of [...BOW_FIELDS, ...BOW_AFTER_TABLE]) if (f in snap.bow) P.bowHand[f] = snap.bow[f];
      for (const f of LH_FIELDS) if (snap.lh && f in snap.lh) P.lh[f] = snap.lh[f];
      if (P.cello && !P.holdStatic) delete P._hold;       // a per-frame cello hold is never cached
      st.hit = true;
    } catch (e) { console.warn(`once cache: unreadable ${file} (${e.message}); solving`); }
  }
  let afterTable = null;
  const known = new Set(Object.keys(await engineClasses(repo)));
  if (!st.hit) {
    const bt = P.bowHand.buildTable;
    P.bowHand.buildTable = function (...a) { const r = bt.apply(this, a); afterTable = Object.fromEntries(BOW_AFTER_TABLE.filter((f) => this[f] !== undefined).map((f) => [f, this[f]])); return r; };
  }
  // after the first frame: store what it computed (only on a miss; written atomically)
  st.save = () => {
    if (st.hit || st.saved) return;
    const snap = { P: {}, bow: {}, lh: {} };
    for (const f of LH_FIELDS) if (P.lh?.[f]) snap.lh[f] = P.lh[f];
    for (const f of FIELDS) if (P[f] !== undefined && P[f] !== null) snap.P[f] = P[f];
    if (P.cello && !P.holdStatic) delete snap.P._hold;
    for (const f of BOW_FIELDS) if (P.bowHand[f] !== undefined) snap.bow[f] = P.bowHand[f];
    if (!afterTable) return;          // the table was not built in this process: nothing consistent to store
    Object.assign(snap.bow, afterTable);
    snap.classes = instances(snap, [], []);
    if (snap.classes.some((c) => !c.cls || !known.has(c.cls))) { console.warn(`once cache: not stored (unknown classes ${snap.classes.map((c) => c.cls).join(',')})`); return; }
    fs.mkdirSync(dir, { recursive: true });
    const tmp = `${file}.${process.pid}.tmp`;
    fs.writeFileSync(tmp, v8.serialize(snap));
    try { fs.renameSync(tmp, file); } catch { fs.rmSync(tmp, { force: true }); }
    st.saved = true;
  };
  return st;
}

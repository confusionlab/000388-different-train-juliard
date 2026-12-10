// Apply a params file to the musician engine (Node): patches the engine's exported config objects (schema.mjs ROOTS) in place,
// before anything is planned or solved. Used by tools/musician/bake.mjs --params and the fingering studio's solver workers.
//
//   import { applyParamsFile } from './tools/musician/params/apply.mjs';
//   await applyParamsFile('tools/musician/params/presets/mine.json', { player: 'cellist' });   // or a preset name, or 'active'
//
// Exactness: values are written copy-on-write along the path (the root object is the only thing mutated; nested objects shared
// between roots - e.g. VIOLIN_LH.flatPad is CELLO_LH.flatPad - are replaced, never edited), and reset() restores every root's
// original top-level fields, so a warm process can apply one params set after another. No overrides -> nothing is touched.
import fs from 'node:fs';
import path from 'node:path';
import { pathToFileURL, fileURLToPath } from 'node:url';
import { ROOTS, effective, KIND_OF } from './schema.mjs';

const REPO = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../../..');
export const PARAMS_DIR = path.join(REPO, 'tools/musician/params');
export const PRESETS_DIR = path.join(PARAMS_DIR, 'presets');
export const ACTIVE_FILE = path.join(PARAMS_DIR, 'active.json');

let roots = null;            // name -> live exported object
const pristine = new Map();  // name -> { keys: Map(key -> original value), aliases: [[a, b]] }

export async function loadRoots(repo = REPO) {
  if (roots) return roots;
  roots = {};
  const byFile = {};
  for (const [name, r] of Object.entries(ROOTS)) (byFile[r.file] ||= []).push(name);
  for (const [file, names] of Object.entries(byFile)) {
    const m = await import(pathToFileURL(path.join(repo, file)).href);
    for (const n of names) if (m[n] && typeof m[n] === 'object') roots[n] = m[n];
  }
  for (const [n, o] of Object.entries(roots)) {
    const keys = new Map(Object.keys(o).map((k) => [k, o[k]]));
    const aliases = [];
    const ks = [...keys.keys()];
    for (let i = 0; i < ks.length; i++) for (let j = 0; j < ks.length; j++) if (i !== j && keys.get(ks[i]) === keys.get(ks[j]) && typeof keys.get(ks[i]) === 'object') aliases.push([ks[i], ks[j]]);
    pristine.set(n, { keys, aliases });     // e.g. GRIP.viola === GRIP.violin
  }
  return roots;
}

export function reset() {
  if (!roots) return;
  for (const [n, o] of Object.entries(roots)) {
    const { keys } = pristine.get(n);
    for (const k of Object.keys(o)) if (!keys.has(k)) delete o[k];
    for (const [k, v] of keys) o[k] = v;
  }
}

const isIdx = (s) => /^\d+$/.test(s);
function setPath(root, segs, value) {
  // clone along the path, mutate only the root
  const top = segs[0];
  if (segs.length === 1) { root[top] = value; return; }
  const clone = (x) => (Array.isArray(x) ? x.slice() : x && typeof x === 'object' ? { ...x } : isIdx(segs[1]) ? [] : {});
  let cur = clone(root[top]);
  root[top] = cur;
  for (let i = 1; i < segs.length - 1; i++) { const nx = clone(cur[segs[i]]); cur[segs[i]] = nx; cur = nx; }
  cur[segs[segs.length - 1]] = value;
}
export function getPath(obj, segs) { return segs.reduce((o, k) => (o == null ? undefined : o[k]), obj); }
export const splitKey = (key) => { const i = key.indexOf('.'); return i < 0 ? [key, []] : [key.slice(0, i), key.slice(i + 1).split('.')]; };

// apply resolved values { 'VIOLIN_LH.ka0': 0.02, ... }; returns the keys that did not resolve to an existing numeric / boolean field
export function applyValues(values) {
  const bad = [];
  const touched = new Set();
  for (const [key, v] of Object.entries(values || {})) {
    const [rn, segs] = splitKey(key);
    const root = roots?.[rn];
    if (!root || !segs.length) { bad.push(key); continue; }
    const cur = getPath(root, segs);
    if (cur === undefined || (typeof cur !== 'number' && typeof cur !== 'boolean' && cur !== null)) { bad.push(key); continue; }
    setPath(root, segs, v);
    touched.add(rn);
  }
  // re-link aliases broken by the copy (GRIP.viola follows GRIP.violin)
  for (const rn of touched) for (const [a, b] of pristine.get(rn).aliases) if (roots[rn][a] !== pristine.get(rn).keys.get(a) && roots[rn][b] === pristine.get(rn).keys.get(b)) roots[rn][b] = roots[rn][a];
  return bad;
}

export function resolveParamsPath(spec) {
  if (!spec) return null;
  if (spec === 'active') {
    const a = fs.existsSync(ACTIVE_FILE) ? JSON.parse(fs.readFileSync(ACTIVE_FILE, 'utf8')).name : 'default';
    return path.join(PRESETS_DIR, `${a}.json`);
  }
  if (/[\\/]|\.json$/i.test(spec)) return path.resolve(spec);
  return path.join(PRESETS_DIR, `${spec}.json`);
}

// apply a params document for one player; env switches go to process.env (the engine reads them at call time)
export async function applyParams(doc, { player, kind } = {}) {
  await loadRoots();
  reset();
  const eff = effective(doc, player || kind);
  const bad = applyValues(eff.values);
  for (const [k, v] of Object.entries(eff.env)) process.env[k] = v;
  if (bad.length) console.warn(`params: ${bad.length} unknown key(s) ignored: ${bad.slice(0, 8).join(', ')}${bad.length > 8 ? ' ...' : ''}`);
  return { ...eff, bad, kind: kind || KIND_OF[player] };
}

export async function applyParamsFile(spec, opts) {
  const file = resolveParamsPath(spec);
  const doc = JSON.parse(fs.readFileSync(file, 'utf8'));
  return { file, ...(await applyParams(doc, opts)) };
}

// every tunable leaf of every root with its code value and code comment (the studio's "Advanced" layers and labels)
export async function describeRoots(repo = REPO) {
  await loadRoots(repo);
  const comments = {};
  for (const [n, r] of Object.entries(ROOTS)) comments[n] = rootComments(fs.readFileSync(path.join(repo, r.file), 'utf8'), n);
  const out = {};
  for (const [n, o] of Object.entries(roots)) {
    const leaves = [];
    const { keys } = pristine.get(n);
    const walk = (v, segs, depth) => {
      if (typeof v === 'number' || typeof v === 'boolean') { leaves.push({ k: [n, ...segs].join('.'), v, h: comments[n][segs[0]] || '' }); return; }
      if (v && typeof v === 'object' && depth < 6) for (const [k, x] of Object.entries(v)) walk(x, [...segs, k], depth + 1);
    };
    for (const [k, v] of keys) walk(v, [k], 0);
    const only = ROOTS[n].only;
    out[n] = only ? leaves.filter((l) => only.some((pat) => new RegExp('^' + n + '\\.' + pat.replace(/\./g, '\\.').replace(/\*/g, '[^.]+') + '(\\.|$)').test(l.k))) : leaves;
  }
  return out;
}

// top-level field -> its comment (trailing // on its line, else the comment lines just above it)
function rootComments(src, name) {
  const i = src.search(new RegExp(`export const ${name}\\s*=\\s*\\{`));
  if (i < 0) return {};
  let depth = 0, j = src.indexOf('{', i), end = j;
  for (; end < src.length; end++) { const c = src[end]; if (c === '{') depth++; else if (c === '}') { depth--; if (!depth) break; } }
  const lines = src.slice(j + 1, end).split('\n');
  const out = {};
  let above = [], d = 0;
  for (const line of lines) {
    const code = line.replace(/\/\/.*$/, ''), com = (line.match(/\/\/\s?(.*)$/) || [])[1];
    if (!code.trim() && com) { above.push(com.trim()); continue; }
    if (d === 0) for (const m of code.matchAll(/([A-Za-z_]\w*)\s*:/g)) out[m[1]] ||= (com || above.join(' ')).trim().slice(0, 300);
    for (const c of code) { if (c === '{' || c === '[') d++; else if (c === '}' || c === ']') d--; }
    if (code.trim()) above = [];
  }
  return out;
}

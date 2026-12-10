// fingering-studio server: a local web app to tune the musician engine's procedural playing (docs/MUSICIAN.md "Fingering studio").
//
//   npm run studio            (= node tools/musician/studio/server.mjs)  ->  http://localhost:3895, on the tailnet http://pc:3895
//
// Listens on 0.0.0.0:3895 and answers only localhost and the Tailscale range (100.64.0.0/10, fd7a:115c:a1e0::/48). Presets live on
// the server (tools/musician/params/presets/*.json, the active one in tools/musician/params/active.json), so a change saved on the
// iPad is what the PC shows and what the next `bake.mjs --params active` bakes. One warm solver worker per player
// (solver_worker.mjs); engine source edits restart them (file watcher) so an agent's code change shows up in seconds.
import http from 'node:http';
import fs from 'node:fs';
import path from 'node:path';
import crypto from 'node:crypto';
import { spawn } from 'node:child_process';
import { Worker } from 'node:worker_threads';
import { fileURLToPath } from 'node:url';
import { PLAYERS, KIND_OF, effective, BRAIN_ROOTS, ONCE_ROOTS, ENV, emptyParams } from '../params/schema.mjs';
import { describeRoots, PRESETS_DIR, ACTIVE_FILE } from '../params/apply.mjs';

const HERE = path.dirname(fileURLToPath(import.meta.url));
const REPO = path.resolve(HERE, '../../..');
const PORT = +(process.env.STUDIO_PORT || 3895);
const WORK = 'T:/unreal/musician/studio';
const ASSETS = path.join(WORK, 'assets');
const CACHE = path.join(WORK, 'cache');
const NOTES = path.join(WORK, 'notes');
const INBOX = path.join(WORK, 'NOTES_INBOX.md');
const RUNS = path.join(WORK, 'runs');
const BASH = 'C:/Program Files/Git/bin/bash.exe';
for (const d of [WORK, CACHE, NOTES, RUNS, PRESETS_DIR]) fs.mkdirSync(d, { recursive: true });
const log = (...a) => console.log(new Date().toISOString().slice(11, 19), ...a);

// ------------------------------------------------------------------------------------------------ access: localhost + tailnet
function allowed(ip) {
  ip = (ip || '').replace(/^::ffff:/, '');
  if (ip === '127.0.0.1' || ip === '::1') return true;
  const m = ip.match(/^(\d+)\.(\d+)\.\d+\.\d+$/);
  if (m) return +m[1] === 100 && +m[2] >= 64 && +m[2] <= 127;          // 100.64.0.0/10 (Tailscale CGNAT range)
  return /^fd7a:115c:a1e0:/i.test(ip);                                    // Tailscale IPv6
}

// ------------------------------------------------------------------------------------------------ presets (server-side)
const safeName = (n) => String(n || '').trim().toLowerCase().replace(/[^a-z0-9_-]+/g, '-').replace(/^-+|-+$/g, '').slice(0, 60);
const presetPath = (n) => path.join(PRESETS_DIR, `${safeName(n)}.json`);
function listPresets() {
  return fs.readdirSync(PRESETS_DIR).filter((f) => f.endsWith('.json')).map((f) => {
    const j = JSON.parse(fs.readFileSync(path.join(PRESETS_DIR, f), 'utf8'));
    const n = Object.keys(j.global?.values || {}).length + Object.values(j.players || {}).reduce((a, p) => a + Object.keys(p.values || {}).length, 0);
    return { name: f.slice(0, -5), label: j.label || j.name || f.slice(0, -5), updated: j.updated || null, overrides: n, locked: f === 'default.json' };
  }).sort((a, b) => (a.locked ? -1 : b.locked ? 1 : (b.updated || '').localeCompare(a.updated || '')));
}
const readPreset = (n) => JSON.parse(fs.readFileSync(presetPath(n), 'utf8'));
function writePreset(n, doc) {
  const p = presetPath(n), tmp = `${p}.${process.pid}.tmp`;
  fs.writeFileSync(tmp, JSON.stringify(doc, null, 1));
  fs.renameSync(tmp, p);
}
const activeName = () => { try { const a = JSON.parse(fs.readFileSync(ACTIVE_FILE, 'utf8')).name; return fs.existsSync(presetPath(a)) ? a : 'default'; } catch { return 'default'; } };
const setActive = (n, by) => fs.writeFileSync(ACTIVE_FILE, JSON.stringify({ name: safeName(n), updated: new Date().toISOString(), by }, null, 1));

// ------------------------------------------------------------------------------------------------ server-sent events
const clients = new Set();
function broadcast(type, data) { const s = `event: ${type}\ndata: ${JSON.stringify(data)}\n\n`; for (const c of clients) c.write(s); }

// ------------------------------------------------------------------------------------------------ solver workers
const ENV_NAMES = new Set(ENV.map((e) => e.name).concat(['MOTION_NOPIZZ']));
const workers = new Map();          // player -> { w, envKey, ready, cancel, jobs: Map(job -> handler), msgs: Map(job -> msg), byClient }
// cancellation: one shared slot per job (job % 1024); a new solve cancels only the same client's previous job on that worker (and the
// startup prime) - other clients' solves queue behind it instead of being thrown away
const SLOTS = 1024;
const slotOf = (job) => job % SLOTS;
function cancelJob(rec, job) { if (rec && job != null && rec.msgs.has(job)) Atomics.store(rec.cancel, slotOf(job), 1); }
function postJob(rec, msg) { msg.slot = slotOf(msg.job); Atomics.store(rec.cancel, msg.slot, 0); rec.msgs.set(msg.job, msg); rec.w.postMessage(msg); }
let jobSeq = 0, engineRev = 0, lastChange = null;     // lastChange: the engine files of the last reload (why once-solves run)
function baseEnv() { const e = { ...process.env }; for (const n of ENV_NAMES) delete e[n]; return e; }
function spawnWorker(player, env = {}) {
  const old = workers.get(player);
  const cancel = new Int32Array(new SharedArrayBuffer(4 * SLOTS));
  const rec = { envKey: JSON.stringify(env), cancel, jobs: new Map(), msgs: new Map(), byClient: new Map(), started: Date.now(), ready: null, rev: engineRev, status: 'loading' };
  if (old) {
    // the solves in flight move to the new worker (an agent saved an engine file mid-solve): their streams restart with a 'start'
    old.w.terminate();
    const pending = [...old.msgs.keys()].filter((j) => old.jobs.has(j));
    if (JSON.stringify(env) === old.envKey) {
      for (const j of pending) { const h = old.jobs.get(j); h({ type: 'restart', job: j, message: 'engine reloaded: re-solving with the new code' }); rec.jobs.set(j, h); }
      rec.byClient = old.byClient;
      const msgs = pending.map((j) => old.msgs.get(j));
      rec.pending = () => { for (const m of msgs) if (rec.jobs.has(m.job)) postJob(rec, m); };
    } else for (const h of old.jobs.values()) h({ type: 'error', message: 'engine reloaded' });
  }
  rec.w = new Worker(path.join(HERE, 'solver_worker.mjs'), { workerData: { player: player.split('#')[0], kind: KIND_OF[player.split('#')[0]], repo: REPO, cacheDir: CACHE, cancel }, env: { ...baseEnv(), ...env } });
  rec.ready = new Promise((res, rej) => {
    rec.w.on('message', (m) => {
      if (m.type === 'ready') { rec.status = 'ready'; log(`[worker] ${player} ready in ${m.ms} ms`); broadcast('worker', { player, status: 'ready', ms: m.ms }); res(); rec.pending?.(); rec.pending = null; return; }
      rec.jobs.get(m.job)?.(m);
    });
    rec.w.on('error', (e) => { rec.status = 'error'; rec.error = e.stack || String(e); log(`[worker] ${player} error`, e.message); broadcast('worker', { player, status: 'error', message: e.message }); for (const h of rec.jobs.values()) h({ type: 'error', message: e.stack || String(e) }); rej(e); });
    rec.w.on('exit', () => { if (workers.get(player) === rec && rec.status !== 'error') rec.status = 'exited'; });
  });
  rec.ready.catch(() => {});
  workers.set(player, rec);
  return rec;
}
function workerFor(player, env) {
  const rec = workers.get(player);
  if (rec && rec.envKey === JSON.stringify(env) && rec.rev === engineRev && rec.status !== 'error' && rec.status !== 'exited') return rec;
  return spawnWorker(player, env);
}

// engine source watcher: agents edit src/musician -> restart the workers (fresh module graph), tell the browsers
// (Windows reports reads as changes too: only a different content hash counts)
let reloadTimer = null, changed = new Set();
const hashes = new Map();
const fileHash = (f) => { try { return crypto.createHash('sha1').update(fs.readFileSync(f)).digest('hex'); } catch { return null; } };
for (const dir of ['src/musician', 'tools/musician/params', 'tools/musician/fast', 'src/train']) {
  const abs = path.join(REPO, dir);
  const walk = (d) => { for (const e of fs.readdirSync(d, { withFileTypes: true })) { const q = path.join(d, e.name); if (e.isDirectory()) walk(q); else if (/\.m?js$/.test(e.name)) hashes.set(q, fileHash(q)); } };
  walk(abs);
  try {
    fs.watch(abs, { recursive: dir !== 'src/train' }, (ev, f) => {
      if (!f || !/\.(m?js)$/.test(f)) return;
      if (dir === 'src/train' && !/procplay_rigs\.js$/.test(f)) return;
      const q = path.join(abs, f), h = fileHash(q);
      if (h === hashes.get(q)) return;
      hashes.set(q, h);
      changed.add(`${dir}/${f.replace(/\\/g, '/')}`);
      clearTimeout(reloadTimer);
      reloadTimer = setTimeout(() => {
        engineRev++;
        const files = [...changed]; changed = new Set();
        lastChange = { files, at: new Date().toISOString() };
        log(`[watch] engine changed (${files.join(', ')}) -> rev ${engineRev}, restarting workers`);
        for (const [p, rec] of workers) spawnWorker(p, JSON.parse(rec.envKey));
        broadcast('engine', { rev: engineRev, files });
      }, 400);
    });
  } catch (e) { log(`[watch] ${dir}: ${e.message}`); }
}

// one solve: params doc -> worker job; messages streamed to the HTTP response as binary records
// record: u8 type (1 json, 2 frame) | u32 json length | u32 binary length | json | binary
function record(type, obj, bin = null) {
  const j = Buffer.from(JSON.stringify(obj));
  const h = Buffer.alloc(9); h.writeUInt8(type, 0); h.writeUInt32LE(j.length, 1); h.writeUInt32LE(bin ? bin.byteLength : 0, 5);
  return bin ? Buffer.concat([h, j, Buffer.from(bin.buffer, bin.byteOffset, bin.byteLength)]) : Buffer.concat([h, j]);
}
async function solve(req, res, body) {
  const { player, score, t0, t1, warm = 1, draft = false } = body;
  if (!KIND_OF[player]) return send(res, 400, { error: 'unknown player' });
  const doc = body.params || readPreset(body.preset || activeName());
  const eff = effective(doc, player);
  const pick = (roots) => Object.fromEntries(Object.entries(eff.values).filter(([k]) => roots.includes(k.split('.')[0])).sort());
  const rec = workerFor(draft ? `${player}#draft` : player, eff.env);      // drafts run in their own worker, in parallel with the full solve
  const job = ++jobSeq;
  const T0 = Date.now();
  res.writeHead(200, { 'Content-Type': 'application/octet-stream', 'Cache-Control': 'no-store', 'X-Accel-Buffering': 'no' });
  const client = String(body.client || req.socket.remoteAddress);
  cancelJob(rec, rec.byClient.get(client));          // this client's previous solve on this worker (not other clients')
  cancelJob(rec, rec.byClient.get('__prime'));
  rec.byClient.set(client, job);
  const msg = { type: 'solve', job, score, t0: +t0, t1: +t1, warm: +warm, draft: !!draft, values: eff.values, brainValues: pick(BRAIN_ROOTS), onceValues: pick(ONCE_ROOTS), lhValues: pick(['CELLO_LH', 'VIOLIN_LH', 'VIOLA_LH']), env: eff.env, onceWhy: lastChange?.files || null };
  const cur = () => workers.get(draft ? `${player}#draft` : player);   // (the worker may be replaced while this solve runs: engine reload)
  const drop = () => { for (const r of new Set([rec, cur()])) { r?.jobs.delete(job); r?.msgs.delete(job); } };
  let closed = false;
  res.on('close', () => { if (!closed) { closed = true; cancelJob(cur(), job); drop(); } });
  res.write(record(1, { type: 'queued', job, player, worker: rec.status, engineRev }));
  const finish = () => { if (closed) return; closed = true; drop(); res.end(); };
  let nFrames = 0, firstAt = null;
  rec.jobs.set(job, (m) => {
    if (closed) return;
    if (m.type === 'frame') { nFrames++; if (firstAt === null) firstAt = Date.now() - T0; res.write(record(2, m.info, m.buf)); return; }
    if (m.type === 'done') { m.server_first_ms = firstAt; m.server_total_ms = Date.now() - T0; log(`[solve] ${player} ${t0}-${t1}${draft ? ' draft' : ''}: first ${firstAt} ms, total ${m.server_total_ms} ms (${nFrames} frames, ${m.ms_per_frame} ms/f${m.planned ? ', re-planned' : ''}${m.once_hit ? '' : ', once-solves'})`); }
    if (m.type === 'restart') { nFrames = 0; firstAt = null; }
    res.write(record(1, m));
    if (m.type === 'done' || m.type === 'error' || m.type === 'cancelled') finish();
  });
  try { await rec.ready; } catch (e) { res.write(record(1, { type: 'error', job, message: rec.error || e.message })); return finish(); }
  if (closed) return;
  if (cur() !== rec) { const r = cur(); if (r && !r.msgs.has(job)) { r.jobs.set(job, rec.jobs.get(job)); r.ready.then(() => postJob(r, msg)); } return; }
  postJob(rec, msg);
}

// ------------------------------------------------------------------------------------------------ background runs (Unreal / Blender quick)
const runs = new Map();
function startRun(body) {
  const { player, score, t0, t1, mode = 'ue', cams = 'LeftHand,Fingerboard' } = body;
  const name = `studio_${player}_${new Date().toISOString().replace(/[-:T]/g, '').slice(4, 14)}`;
  const dir = path.join(RUNS, name); fs.mkdirSync(dir, { recursive: true });
  const pfile = path.join(dir, 'params.json');
  fs.writeFileSync(pfile, JSON.stringify(body.params || readPreset(activeName()), null, 1));
  const out = `T:/unreal/musician/quick/${name}`;
  const args = ['tools/musician/quick.sh', player, score, String(t0), String(t1), '--name', name, ...(mode === 'ue' ? ['--ue', '--cams', cams] : ['--views', body.views || 't_front,lh_side']), '--', '--params', pfile.replace(/\\/g, '/')];
  const lf = fs.openSync(path.join(dir, 'run.log'), 'w');
  const p = spawn(BASH, args, { cwd: REPO, stdio: ['ignore', lf, lf], windowsHide: true });
  const r = { name, mode, player, score, t0, t1, out, started: Date.now(), status: 'running', log: path.join(dir, 'run.log') };
  runs.set(name, r);
  broadcast('run', r);
  p.on('exit', (code) => {
    r.status = code === 0 ? 'done' : 'failed'; r.ms = Date.now() - r.started;
    const mp4 = fs.existsSync(out) ? fs.readdirSync(out).filter((f) => f.endsWith('.mp4')) : [];
    const ue = [out, `T:/unreal/musician/renders/q_${name}`].flatMap((d) => (fs.existsSync(d) ? findFiles(d, /\.mp4$/i) : [])).sort((a, b) => /grid/.test(a) - /grid/.test(b));     // Unreal: handslab writes renders/q_<name>/
    r.videos = [...new Set([...mp4.map((f) => path.join(out, f)), ...ue])].map((f) => f.replace(/\\/g, '/'));
    try { r.tail = fs.readFileSync(r.log, 'utf8').split('\n').slice(-15).join('\n'); } catch {}
    log(`[run] ${name} ${r.status} in ${(r.ms / 1000).toFixed(0)} s`);
    broadcast('run', r);
  });
  return r;
}
function findFiles(dir, re, out = [], depth = 0) {
  if (depth > 4 || !fs.existsSync(dir)) return out;
  for (const e of fs.readdirSync(dir, { withFileTypes: true })) { const p = path.join(dir, e.name); if (e.isDirectory()) findFiles(p, re, out, depth + 1); else if (re.test(e.name)) out.push(p); }
  return out;
}

// ------------------------------------------------------------------------------------------------ notes for agents
function saveNote(body) {
  const ts = new Date();
  const stamp = ts.toISOString().replace(/[-:]/g, '').replace('T', '_').slice(0, 15);
  const dir = path.join(NOTES, `${stamp}_${safeName(body.state?.player || 'x')}`);
  fs.mkdirSync(dir, { recursive: true });
  const files = {};
  if (body.png?.startsWith('data:image/png;base64,')) { fs.writeFileSync(path.join(dir, 'shot.png'), Buffer.from(body.png.split(',')[1], 'base64')); files.png = path.join(dir, 'shot.png'); }
  if (body.pngB?.startsWith('data:image/png;base64,')) { fs.writeFileSync(path.join(dir, 'shot_previous.png'), Buffer.from(body.pngB.split(',')[1], 'base64')); files.png_previous = path.join(dir, 'shot_previous.png'); }
  const pfile = path.join(dir, 'params.json');
  if (body.params) { fs.writeFileSync(pfile, JSON.stringify(body.params, null, 1)); files.params = pfile; }
  const note = { created: ts.toISOString(), comment: body.comment || '', state: body.state, point: body.point || null, params_diff: body.diff || null, metrics: body.metrics || null, prompt: body.prompt || null, files };
  fs.writeFileSync(path.join(dir, 'note.json'), JSON.stringify(note, null, 1));
  if (body.prompt) fs.writeFileSync(path.join(dir, 'prompt.md'), body.prompt);
  const s = body.state || {};
  if (!fs.existsSync(INBOX)) fs.writeFileSync(INBOX, '# Fingering studio: notes for agents\n\nOne line per note (newest last). Open the note.json (+ shot.png, params.json, prompt.md) next to it. [motion] / [brain]: when you act on a note, append a line here: `- <date> [agent] DONE <note dir>: what changed`.\n\n');
  const line = `- ${ts.toISOString().slice(0, 16).replace('T', ' ')} [studio note] ${s.player} ${path.basename(s.score || '')} ${(+s.t0).toFixed(2)}-${(+s.t1).toFixed(2)} s, frame ${s.frame ?? '?'} (t ${s.time ?? '?'} s), cam ${s.camera || '?'}, preset ${s.preset || '?'}: "${(body.comment || '').replace(/\s+/g, ' ').slice(0, 160)}" -> ${path.join(dir, 'note.json').replace(/\//g, '\\')}\n`;
  fs.appendFileSync(INBOX, line);
  broadcast('note', { dir, line });
  return { dir, files, line };
}

// ------------------------------------------------------------------------------------------------ static + API
const MIME = { '.html': 'text/html; charset=utf-8', '.js': 'text/javascript; charset=utf-8', '.mjs': 'text/javascript; charset=utf-8', '.css': 'text/css; charset=utf-8', '.json': 'application/json', '.bin': 'application/octet-stream', '.png': 'image/png', '.jpg': 'image/jpeg', '.wav': 'audio/wav', '.mp4': 'video/mp4', '.svg': 'image/svg+xml' };
function send(res, code, obj) { res.writeHead(code, { 'Content-Type': 'application/json', 'Cache-Control': 'no-store' }); res.end(JSON.stringify(obj)); }
function sendFile(req, res, file, cache = false) {
  if (!fs.existsSync(file) || !fs.statSync(file).isFile()) return send(res, 404, { error: 'not found' });
  const st = fs.statSync(file), type = MIME[path.extname(file).toLowerCase()] || 'application/octet-stream';
  const range = req.headers.range?.match(/bytes=(\d*)-(\d*)/);
  const head = { 'Content-Type': type, 'Accept-Ranges': 'bytes', 'Cache-Control': cache ? 'max-age=86400' : 'no-cache', 'Last-Modified': st.mtime.toUTCString() };
  if (range) {
    const a = range[1] ? +range[1] : 0, b = range[2] ? +range[2] : st.size - 1;
    res.writeHead(206, { ...head, 'Content-Range': `bytes ${a}-${b}/${st.size}`, 'Content-Length': b - a + 1 });
    return fs.createReadStream(file, { start: a, end: b }).pipe(res);
  }
  res.writeHead(200, { ...head, 'Content-Length': st.size });
  fs.createReadStream(file).pipe(res);
}
const readBody = (req, limit = 40e6) => new Promise((res, rej) => {
  const chunks = []; let n = 0;
  req.on('data', (c) => { n += c.length; if (n > limit) { rej(new Error('body too large')); req.destroy(); } else chunks.push(c); });
  req.on('end', () => { try { res(chunks.length ? JSON.parse(Buffer.concat(chunks).toString('utf8')) : {}); } catch (e) { rej(e); } });
});
const within = (file, dir) => { const r = path.relative(path.resolve(dir), path.resolve(file)); return r && !r.startsWith('..') && !path.isAbsolute(r); };

let describeCache = null;
async function info() {
  if (!describeCache || describeCache.rev !== engineRev) describeCache = { rev: engineRev, roots: await freshDescribe() };
  const scores = fs.readdirSync(path.join(REPO, 'tools/musician/scores')).filter((f) => f.endsWith('.json')).map((f) => {
    try { const j = JSON.parse(fs.readFileSync(path.join(REPO, 'tools/musician/scores', f), 'utf8')); return { file: `tools/musician/scores/${f}`, players: Object.entries(j.players || {}).map(([n, p]) => ({ name: n, instrument: p.instrument })) }; } catch { return null; }
  }).filter((s) => s && s.players.length);
  const cams = JSON.parse(fs.readFileSync(path.join(REPO, 'tools/musician/unreal/handslab.json'), 'utf8')).cameras;
  return { players: PLAYERS.map((p) => ({ name: p, kind: KIND_OF[p], status: workers.get(p)?.status || 'cold' })), scores, roots: describeCache.roots, cams, presets: listPresets(), active: activeName(), engineRev, port: PORT };
}
// describe in a child process so the values are the CURRENT engine sources (this process's module cache would be stale after edits)
function freshDescribe() {
  return new Promise((resolve, reject) => {
    const p = spawn(process.execPath, ['-e', `import(${JSON.stringify(new URL('../params/apply.mjs', import.meta.url).href)}).then(async (m) => process.stdout.write(JSON.stringify(await m.describeRoots())))`], { cwd: REPO });
    let out = '', err = '';
    p.stdout.on('data', (d) => (out += d)); p.stderr.on('data', (d) => (err += d));
    p.on('exit', (c) => (c === 0 ? resolve(JSON.parse(out)) : reject(new Error(err))));
  });
}
function compactRig(player) {
  const j = JSON.parse(fs.readFileSync(path.join(REPO, `tools/musician/rigs/${player}.json`), 'utf8'));
  return { character: j.character, frame: j.frame, bones: j.bones.map((b) => ({ n: b.name, p: b.parent, t: b.p, R: b.R })) };
}

const server = http.createServer(async (req, res) => {
  const ip = req.socket.remoteAddress;
  if (!allowed(ip)) { res.writeHead(403, { 'Content-Type': 'text/plain' }); return res.end('fingering-studio: localhost and the tailnet only'); }
  const url = new URL(req.url, 'http://x');
  const p = decodeURIComponent(url.pathname);
  try {
    // ---- static
    if (p === '/' || p === '/index.html') return sendFile(req, res, path.join(HERE, 'web/index.html'));
    if (p.startsWith('/web/')) { const f = path.join(HERE, p); return within(f, path.join(HERE, 'web')) ? sendFile(req, res, f) : send(res, 403, {}); }
    if (p.startsWith('/three/')) { const f = path.join(REPO, 'node_modules/three', p.slice(7)); return within(f, path.join(REPO, 'node_modules/three')) ? sendFile(req, res, f, true) : send(res, 403, {}); }
    if (p === '/params/schema.mjs') return sendFile(req, res, path.join(REPO, 'tools/musician/params/schema.mjs'));
    if (p.startsWith('/assets/')) { const f = path.join(ASSETS, p.slice(8)); return within(f, ASSETS) ? sendFile(req, res, f, true) : send(res, 403, {}); }
    // ---- API
    if (p === '/api/info') return send(res, 200, await info());
    if (p === '/api/events') {
      res.writeHead(200, { 'Content-Type': 'text/event-stream', 'Cache-Control': 'no-store', Connection: 'keep-alive' });
      res.write(`event: hello\ndata: ${JSON.stringify({ engineRev, active: activeName() })}\n\n`);
      clients.add(res); const ping = setInterval(() => res.write(': ping\n\n'), 20000);
      req.on('close', () => { clients.delete(res); clearInterval(ping); });
      return;
    }
    let m;
    if ((m = p.match(/^\/api\/rig\/(\w+)$/)) && KIND_OF[m[1]]) return send(res, 200, compactRig(m[1]));
    if ((m = p.match(/^\/api\/spec\/(cello|violin|viola)$/))) {
      const s = JSON.parse(fs.readFileSync(path.join(REPO, `tools/musician/instruments/${m[1]}.json`), 'utf8')), b = JSON.parse(fs.readFileSync(path.join(REPO, `tools/musician/instruments/${m[1]}_bow.json`), 'utf8'));
      return send(res, 200, { strings: s.strings, fingerboard: s.fingerboard, treble_side: s.treble_side, neck: { heel_y: s.neck?.heel_y ?? null }, body: s.body ? { end_button: s.body.end_button } : null, bow: { hair_length: b.hair_length } });
    }
    if (p === '/api/presets' && req.method === 'GET') return send(res, 200, { presets: listPresets(), active: activeName() });
    if ((m = p.match(/^\/api\/presets\/([\w-]+)$/))) {
      const n = safeName(m[1]);
      if (req.method === 'GET') return fs.existsSync(presetPath(n)) ? send(res, 200, readPreset(n)) : send(res, 404, { error: 'no such preset' });
      if (req.method === 'PUT') {
        if (n === 'default') return send(res, 403, { error: 'default is read-only (the code constants); save under another name' });
        const body = await readBody(req);
        const { client, ...rest } = body;
        const doc = { ...emptyParams(n), ...rest, name: n, updated: new Date().toISOString(), by: ip };
        const prev = fs.existsSync(presetPath(n)) ? readPreset(n) : null;
        doc.rev = (prev?.rev || 0) + 1;
        writePreset(n, doc);
        broadcast('preset', { name: n, rev: doc.rev, by: body.client || null });
        return send(res, 200, { ok: true, name: n, rev: doc.rev, updated: doc.updated });
      }
      if (req.method === 'DELETE') {
        if (n === 'default') return send(res, 403, { error: 'default cannot be deleted' });
        fs.rmSync(presetPath(n), { force: true });
        if (activeName() === n) setActive('default', ip);
        broadcast('presets', { deleted: n, active: activeName() });
        return send(res, 200, { ok: true });
      }
    }
    if ((m = p.match(/^\/api\/presets\/([\w-]+)\/rename$/)) && req.method === 'POST') {
      const n = safeName(m[1]), body = await readBody(req), to = safeName(body.to);
      if (n === 'default' || !to || to === 'default') return send(res, 400, { error: 'cannot rename' });
      if (fs.existsSync(presetPath(to))) return send(res, 409, { error: `a preset "${to}" exists` });
      const doc = readPreset(n); doc.name = to; doc.label = body.to; writePreset(to, doc); fs.rmSync(presetPath(n));
      if (activeName() === n || !fs.existsSync(presetPath(activeName()))) setActive(to, ip);
      broadcast('presets', { renamed: [n, to], active: activeName() });
      return send(res, 200, { ok: true, name: to });
    }
    if (p === '/api/active' && req.method === 'POST') {
      const body = await readBody(req), n = safeName(body.name);
      if (!fs.existsSync(presetPath(n))) return send(res, 404, { error: 'no such preset' });
      setActive(n, ip); broadcast('active', { name: n, by: body.client || null });
      return send(res, 200, { ok: true, name: n });
    }
    if (p === '/api/solve' && req.method === 'POST') return solve(req, res, await readBody(req));
    if (p === '/api/warm' && req.method === 'POST') { const body = await readBody(req); const doc = body.params || readPreset(activeName()); for (const pl of body.players || PLAYERS) if (KIND_OF[pl]) workerFor(pl, effective(doc, pl).env); return send(res, 200, { ok: true }); }
    if (p === '/api/audio') { const f = url.searchParams.get('file') || ''; return within(f, 'T:/unreal/musician/brain/audio') ? sendFile(req, res, f) : send(res, 403, { error: 'audio files only' }); }
    if (p === '/api/note' && req.method === 'POST') return send(res, 200, saveNote(await readBody(req)));
    if (p === '/api/notes') { const t = fs.existsSync(INBOX) ? fs.readFileSync(INBOX, 'utf8').split('\n').filter((l) => l.startsWith('- ')).slice(-30) : []; return send(res, 200, { inbox: INBOX, lines: t }); }
    if (p === '/api/run' && req.method === 'POST') return send(res, 200, startRun(await readBody(req)));
    if (p === '/api/runs') return send(res, 200, { runs: [...runs.values()].slice(-20) });
    if (p === '/api/video') { const f = url.searchParams.get('file') || ''; return within(f, 'T:/unreal/musician') && /\.(mp4|jpg|png)$/i.test(f) ? sendFile(req, res, f) : send(res, 403, {}); }
    if (p === '/api/bake') {
      // an existing bake's anim JSON (UE locals) for comparison in the viewport: ?dir=<bake dir>&label=<kind or label>
      const dir = url.searchParams.get('dir') || '', label = url.searchParams.get('label') || '';
      const f = path.join(dir, `${label}_anim.json`), fp = path.join(dir, `${label}_props.json`);
      if (!within(f, 'T:/unreal/musician')) return send(res, 403, {});
      if (url.searchParams.get('part') === 'props') return sendFile(req, res, fp);
      return sendFile(req, res, f);
    }
    send(res, 404, { error: 'not found' });
  } catch (e) {
    log('[http] error', p, e.stack || e.message);
    if (!res.headersSent) send(res, 500, { error: e.message }); else res.end();
  }
});
server.listen(PORT, '0.0.0.0', () => {
  log(`fingering-studio on http://localhost:${PORT}  (tailnet: http://pc:${PORT}, http://100.66.221.35:${PORT})`);
  // warm every player's engine in the background (the active preset's engine switches)
  const doc = readPreset(activeName());
  if (!process.env.STUDIO_NO_PREWARM) for (const pl of PLAYERS) prime(pl, doc);
});
// load a player's engine and run frame 0 of its demo score (plans, fills the once-per-take cache) so the first real solve is fast
function prime(key, doc) {
  const player = key.split('#')[0];
  const eff = effective(doc, player);
  const rec = workerFor(key, eff.env), job = ++jobSeq;
  const pick = (roots) => Object.fromEntries(Object.entries(eff.values).filter(([k]) => roots.includes(k.split('.')[0])).sort());
  const msg = { type: 'solve', job, score: `tools/musician/scores/${KIND_OF[player]}_demo.json`, t0: 0, t1: 0, warm: 0, draft: true, values: eff.values, brainValues: pick(BRAIN_ROOTS), onceValues: pick(ONCE_ROOTS), lhValues: pick(['CELLO_LH', 'VIOLIN_LH', 'VIOLA_LH']), env: eff.env, onceWhy: lastChange?.files || null };
  const T0 = Date.now();
  rec.jobs.set(job, (m) => { if (m.type === 'done' || m.type === 'error') { rec.jobs.delete(job); rec.msgs.delete(job); if (!key.includes('#')) prime(`${player}#draft`, doc); log(`[prime] ${key} ${m.type} in ${Date.now() - T0} ms${m.once_hit === false ? ' (once-solves computed)' : ''}${m.message ? ': ' + m.message.split('\n')[0] : ''}`); } });
  rec.byClient.set('__prime', job);
  rec.ready.then(() => postJob(rec, msg)).catch(() => {});
}

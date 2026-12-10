// Metrics in a worker thread (tools/musician/bake.mjs --metrics-worker; quick.sh / bake_par.mjs use it). The metrics (contacts.js skin
// tests: fingerOverlap, bodyInstrument, bowBody ...) cost 25-38 % of a frame; here the bake loop posts every frame's (k, t, state, frame
// result) to a worker that runs the same Metrics class (src/musician/motion/metrics.js) on its own rig / specs / skin / cloud, in order,
// while the main thread solves the next frame. Structured clone keeps every double exact and the order is the bake's, so the
// metrics are identical (verified byte-identical metrics.json). Metrics reads only rig, specs, P.skin and P.cloud from the engine.
//
// main thread:  const MW = await start({ rigPath, kind, skinPath, ptsPath });
//               const m = MW.create();  m.add(k, t, S, fr);  m.prev = other.prev;  ...  await MW.finish(m);  m.summary(); m.d ...; MW.close()
import fs from 'node:fs';
import { Worker, isMainThread, parentPort, workerData } from 'node:worker_threads';

if (isMainThread || !workerData?.__metricsPipe) {     // (the role flag: the module can also be imported inside another worker, e.g. the fingering studio's solver)
  // nothing at import: start() below
} else {
  const { Rig } = await import('../../../src/musician/motion/rig.js');
  const { loadSpec } = await import('../../../src/musician/motion/spec.js');
  const { Metrics } = await import('../../../src/musician/motion/metrics.js');
  const { Skin, PointCloud } = await import('../../../src/musician/motion/collide.js');
  const { rigPath, kind, skinPath, ptsPath } = workerData;
  const rig = new Rig(JSON.parse(fs.readFileSync(rigPath, 'utf8')));
  const specs = loadSpec(kind);
  const skin = skinPath && fs.existsSync(skinPath) ? new Skin(rig, JSON.parse(fs.readFileSync(skinPath, 'utf8'))) : null;
  const cloud = ptsPath && fs.existsSync(ptsPath) ? (() => { const j = JSON.parse(fs.readFileSync(ptsPath, 'utf8')); return new PointCloud(j.pts, j.nrm); })() : null;
  const M = new Map();
  parentPort.on('message', (m) => {
    try {
      if (m.type === 'create') M.set(m.id, new Metrics(rig, specs, { skin, cloud }));
      else if (m.type === 'add') M.get(m.id).add(m.k, m.t, m.S, m.fr);
      else if (m.type === 'copy') M.get(m.to)[m.field] = M.get(m.from)[m.field];
      else if (m.type === 'finish') {
        const x = M.get(m.id);
        parentPort.postMessage({ type: 'state', id: m.id, state: { d: x.d, crossFrames: x.crossFrames, crossLifted: x.crossLifted, crossPressed: x.crossPressed, pops: x.pops, worst: x.worst } });
      }
    } catch (e) { parentPort.postMessage({ type: 'error', message: e.stack || String(e) }); }
  });
  parentPort.postMessage({ type: 'ready' });
}

export async function start({ rigPath, kind, skinPath, ptsPath }) {
  const { Metrics } = await import('../../../src/musician/motion/metrics.js');
  const w = new Worker(new URL(import.meta.url), { workerData: { rigPath, kind, skinPath, ptsPath, __metricsPipe: true } });
  let failed = null;
  const waiting = new Map();
  w.on('message', (m) => {
    if (m.type === 'error') { failed = new Error(`metrics worker: ${m.message}`); for (const r of waiting.values()) r.rej(failed); }
    else if (m.type === 'state') waiting.get(m.id)?.res(m.state);
    else if (m.type === 'ready') waiting.get('ready')?.res();
  });
  w.on('error', (e) => { failed = e; for (const r of waiting.values()) r.rej(e); });
  await new Promise((res, rej) => waiting.set('ready', { res, rej }));
  let next = 0;
  return {
    create() {
      const id = next++;
      w.postMessage({ type: 'create', id });
      const proxy = {
        _mid: id,
        add(k, t, S, fr) { if (failed) throw failed; w.postMessage({ type: 'add', id, k, t, S, fr }); },
      };
      // m.prev = other.prev (the warm-up priming in bake.mjs) copies inside the worker
      for (const field of ['prev', 'prevDown']) {
        Object.defineProperty(proxy, field, {
          get: () => ({ _mref: id, field }),
          set: (v) => { if (v && v._mref !== undefined) w.postMessage({ type: 'copy', to: id, from: v._mref, field: v.field }); else throw new Error('metrics worker: only proxy values can be assigned'); },
          enumerable: false, configurable: true,
        });
      }
      return proxy;
    },
    // the worker's Metrics state into the proxy; afterwards proxy.summary() / proxy.d ... work like a Metrics in this thread
    async finish(proxy) {
      if (failed) throw failed;
      const st = await new Promise((res, rej) => { waiting.set(proxy._mid, { res, rej }); w.postMessage({ type: 'finish', id: proxy._mid }); });
      Object.assign(proxy, st);
      proxy.summary = Metrics.prototype.summary.bind(proxy);
      return proxy;
    },
    close() { return w.terminate(); },
  };
}

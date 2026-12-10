// fingering-studio latency check (the server must be running): change -> first frame and change -> window complete.
//   node tools/musician/studio/test/latency.mjs [--host http://localhost:3895] [--player violin_right] [--score tools/musician/scores/violin_demo.json]
//        [--t0 9 --t1 12] [--change VIOLIN_LH.wristFlexSd=12] [--brain] [--draft] [--repeat 3] [--dump file.json]
// Each run sends the same window with a different value of the changed parameter (so nothing is a pure repeat) and prints the
// client-side times: first frame received, all frames, and the server's solver numbers.
const argv = process.argv.slice(2);
const opt = (k, d) => { const i = argv.indexOf(k); return i >= 0 ? argv[i + 1] : d; };
const host = opt('--host', 'http://localhost:3895');
const player = opt('--player', 'violin_right');
const score = opt('--score', `tools/musician/scores/${player === 'cellist' ? 'cello' : player === 'viola_right' ? 'viola' : 'violin'}_demo.json`);
const t0 = +opt('--t0', 9), t1 = +opt('--t1', 12);
const [ck, cv] = (opt('--change', argv.includes('--brain') ? 'TIMING.fingerDrop=0.045' : (player === 'cellist' ? 'CELLO_LH' : player === 'viola_right' ? 'VIOLA_LH' : 'VIOLIN_LH') + '.wristFlexSd=12')).split('=');
const repeat = +opt('--repeat', 3);

export async function solveOnce(body) {
  const T0 = performance.now();
  const r = await fetch(`${host}/api/solve`, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
  const reader = r.body.getReader();
  let buf = new Uint8Array(0), first = null, frames = [], msgs = [];
  for (;;) {
    const { done, value } = await reader.read();
    if (done) break;
    const nb = new Uint8Array(buf.length + value.length); nb.set(buf); nb.set(value, buf.length); buf = nb;
    for (;;) {
      if (buf.length < 9) break;
      const dv = new DataView(buf.buffer, buf.byteOffset, 9);
      const type = dv.getUint8(0), jl = dv.getUint32(1, true), bl = dv.getUint32(5, true);
      if (buf.length < 9 + jl + bl) break;
      const j = JSON.parse(new TextDecoder().decode(buf.subarray(9, 9 + jl)));
      if (type === 2) { if (first === null) first = performance.now() - T0; frames.push({ info: j, data: new Float32Array(buf.slice(9 + jl, 9 + jl + bl).buffer) }); }
      else msgs.push(j);
      buf = buf.slice(9 + jl + bl);
    }
  }
  return { first, total: performance.now() - T0, frames, msgs, done: msgs.find((m) => m.type === 'done'), start: msgs.find((m) => m.type === 'start'), error: msgs.find((m) => m.type === 'error') };
}

if (import.meta.url === `file:///${process.argv[1].replace(/\\/g, '/')}` || process.argv[1].endsWith('latency.mjs')) {
  const rows = [];
  for (let i = 0; i < repeat; i++) {
    const v = +cv * (1 + 0.03 * i);
    const params = { version: 1, name: 'latency-test', global: { values: { [ck]: v }, layers: {}, env: {} }, players: {} };
    const r = await solveOnce({ player, score, t0, t1, warm: 1, draft: argv.includes('--draft'), params });
    if (r.error) { console.log('ERROR', r.error.message); process.exit(1); }
    const row = { run: i, change: `${ck}=${v.toFixed(4)}`, first_ms: Math.round(r.first), total_ms: Math.round(r.total), frames: r.frames.length, planned: r.done?.planned, once_hit: r.done?.once_hit, ms_per_frame: r.done?.ms_per_frame, stop_p95_mm: r.done?.metrics?.headline?.stop_err_sounding_mm?.p95, crossed: r.done?.metrics?.headline?.frames_with_crossed_fingers, pops: r.done?.metrics?.headline?.pops?.left };
    rows.push(row);
    console.log(JSON.stringify(row));
    if (i === 0 && opt('--dump')) (await import('node:fs')).writeFileSync(opt('--dump'), JSON.stringify({ start: r.start, done: r.done, frames: r.frames.map((f) => ({ info: f.info, data: [...f.data] })) }));
  }
}

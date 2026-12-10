// The brain from the command line: score -> plan.json (+ optional sampled MusicianState frames, + checks).
//   node tools/musician/brain.mjs tools/musician/scores/unit.json --player cello [--out T:/unreal/musician/brain/unit_cello]
//        [--frames 120] [--spec auto|<instrument.json>] [--bow-spec <bow.json>]
// Writes <out>.plan.json, <out>.checks.json and with --frames <rate> <out>.states.json (array of MusicianState).
// --spec auto (default) uses tools/musician/instruments/<kind>.json and <kind>_bow.json when they exist.
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { planPlayer } from '../../src/musician/plan/index.js';
import { createTracks, sampleTracks } from '../../src/musician/tracks.js';
import { checkPlan, checkTracks } from '../../src/musician/plan/checks.js';

const here = path.dirname(fileURLToPath(import.meta.url));
const args = process.argv.slice(2);
const opt = (k, d) => { const i = args.indexOf(k); return i >= 0 ? args[i + 1] : d; };
const scorePath = args.find((a) => a.endsWith('.json') && !args[args.indexOf(a) - 1]?.startsWith('--'));
if (!scorePath) { console.error('usage: brain.mjs <score.json> --player <name> [--out <prefix>] [--frames <rate>]'); process.exit(1); }
const score = JSON.parse(fs.readFileSync(scorePath, 'utf8'));
const players = opt('--player') ? [opt('--player')] : Object.keys(score.players);
const readJson = (p) => (p && fs.existsSync(p) ? JSON.parse(fs.readFileSync(p, 'utf8')) : null);
for (const player of players) {
  const kind = score.players[player].instrument;
  const specArg = opt('--spec', 'auto');
  const spec = specArg === 'auto' ? readJson(path.join(here, 'instruments', `${kind}.json`)) : readJson(specArg);
  const bowSpec = readJson(opt('--bow-spec')) || (specArg === 'auto' ? readJson(path.join(here, 'instruments', `${kind}_bow.json`)) : null);
  const plan = planPlayer(score, player, { spec, bowSpec });
  const tr = createTracks(plan);
  const out = opt('--out', path.join('T:/unreal/musician/brain', `${path.basename(scorePath, '.json')}_${player}`));
  fs.mkdirSync(path.dirname(out), { recursive: true });
  fs.writeFileSync(`${out}.plan.json`, JSON.stringify(plan, null, 1));
  const checks = { plan: checkPlan(plan), tracks: checkTracks(plan, tr) };
  fs.writeFileSync(`${out}.checks.json`, JSON.stringify(checks, null, 1));
  if (opt('--frames')) fs.writeFileSync(`${out}.states.json`, JSON.stringify(sampleTracks(tr, +opt('--frames'))));
  const c = checks.tracks;
  console.log(`${player} (${kind}, instrument ${plan.instrument.source}): ${plan.notes.length} notes, ${JSON.stringify(plan.stats)}`);
  console.log(`  pitch wrong ${(c.pitch.wrongShare * 100).toFixed(2)} %, schelleng valid ${(c.schelleng.valid * 100).toFixed(2)} %, fingers late ${c.timing.fingerLate.length}, shifts late ${c.timing.shiftLate.length}, level off ${c.timing.levelOff.length}, non-finite ${c.nonFinite}, bow u ${c.bow.uMin.toFixed(3)}..${c.bow.uMax.toFixed(3)}`);
  console.log(`  -> ${out}.plan.json`);
}

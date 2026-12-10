// Audio of a score as the brain plays it (src/musician/synth.js reads the MusicianState: pitch from the fingers, bow speed /
// force / sounding point, vibrato, pizzicato plucks), for the review videos.
//   node tools/musician/render_audio.mjs <score.json> [--player p] [--out T:/unreal/musician/brain/audio] [--rate 48000] [--dry]
// Writes <out>/<score>_<player>.wav per player (t = 0 at the score's time 0 = frame 0 of a bake of the same score) and
// <out>/<score>.wav (all players mixed, panned by seat: violin_left, violin_right, viola_right, cellist from left to right).
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { planPlayer } from '../../src/musician/plan/index.js';
import { createTracks } from '../../src/musician/tracks.js';
import { renderPlayer, reverb, wavBytes } from '../../src/musician/synth.js';

const here = path.dirname(fileURLToPath(import.meta.url));
const args = process.argv.slice(2);
const opt = (k, d) => { const i = args.indexOf(k); return i >= 0 ? args[i + 1] : d; };
const scorePath = args[0];
if (!scorePath) { console.error('usage: render_audio.mjs <score.json> [--player p] [--out dir]'); process.exit(1); }
const score = JSON.parse(fs.readFileSync(scorePath, 'utf8'));
const outDir = opt('--out', 'T:/unreal/musician/brain/audio');
const fsr = +opt('--rate', 48000);
const players = opt('--player') ? [opt('--player')] : Object.keys(score.players);
const readJson = (p) => (fs.existsSync(p) ? JSON.parse(fs.readFileSync(p, 'utf8')) : null);
const PAN = { violin_left: -0.55, violin_right: -0.2, viola_right: 0.2, cellist: 0.55 };
fs.mkdirSync(outDir, { recursive: true });
const name = path.basename(scorePath, '.json');
const rendered = [];
let len = 0;
for (const player of players) {
  const kind = score.players[player].instrument;
  const plan = planPlayer(score, player, { spec: readJson(path.join(here, 'instruments', `${kind}.json`)), bowSpec: readJson(path.join(here, 'instruments', `${kind}_bow.json`)) });
  const tr = createTracks(plan);
  const T0 = Date.now();
  const mono = renderPlayer(plan, tr, { rate: fsr, t0: 0, t1: tr.duration });
  rendered.push({ player, mono, pan: PAN[player] ?? 0 });
  len = Math.max(len, mono.length);
  console.log(`${player} (${kind}): ${(mono.length / fsr).toFixed(1)} s rendered in ${((Date.now() - T0) / 1000).toFixed(1)} s`);
}
const norm = (L, R) => {
  let pk = 0; for (let i = 0; i < L.length; i++) pk = Math.max(pk, Math.abs(L[i]), Math.abs(R[i]));
  const g = pk > 0 ? 0.89 / pk : 1;                       // -1 dBFS
  for (let i = 0; i < L.length; i++) { L[i] *= g; R[i] *= g; }
  return g;
};
const write = (file, L, R) => { if (!args.includes('--dry')) reverb(L, R, fsr); norm(L, R); fs.writeFileSync(file, wavBytes(L, R, fsr)); console.log('  ->', file); };
for (const r of rendered) {
  const L = Float32Array.from(r.mono), R = Float32Array.from(r.mono);
  write(path.join(outDir, `${name}_${r.player}.wav`), L, R);
}
{
  const L = new Float32Array(len), R = new Float32Array(len);
  for (const r of rendered) {
    const gl = Math.sqrt(0.5 * (1 - r.pan)), gr = Math.sqrt(0.5 * (1 + r.pan));
    for (let i = 0; i < r.mono.length; i++) { L[i] += r.mono[i] * gl; R[i] += r.mono[i] * gr; }
  }
  write(path.join(outDir, `${name}.wav`), L, R);
}

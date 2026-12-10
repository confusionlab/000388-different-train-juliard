// Viola demo score derived from the brain's violin demo (violin_demo.json): the same music a fifth lower (G D A E -> C G D A),
// so every passage keeps its fingering pattern, crossings and shifts on the viola's strings. [motion] round 3 (2026-12-10), for
// a viola bake until [brain] writes a viola demo of its own.  node tools/musician/scores/viola_from_violin.mjs
import fs from 'node:fs';
const src = JSON.parse(fs.readFileSync(new URL('./violin_demo.json', import.meta.url), 'utf8'));
const MAP = { G: 'C', D: 'G', A: 'D', E: 'A' };
const tr = (m) => (typeof m === 'number' ? m - 7 : Array.isArray(m) ? m.map(tr) : m);
const notes = src.players.violin.notes.map((n) => {
  const o = { ...n, midi: tr(n.midi) };
  if (n.string !== undefined) o.string = MAP[n.string] ?? n.string;
  if (n.double !== undefined) o.double = typeof n.double === 'object' && !Array.isArray(n.double) ? { ...n.double, midi: tr(n.double.midi), string: MAP[n.double.string] ?? n.double.string } : tr(n.double);
  return o;
});
const out = { ...src, name: 'viola_demo', description: `${src.description} (viola: the violin demo a fifth lower, viola_from_violin.mjs)`, players: { viola: { instrument: 'viola', notes } } };
fs.writeFileSync(new URL('./viola_demo.json', import.meta.url), JSON.stringify(out, null, 1));
console.log('viola_demo.json', notes.length, 'notes, midi', Math.min(...notes.map((n) => n.midi)), '..', Math.max(...notes.map((n) => n.midi)));

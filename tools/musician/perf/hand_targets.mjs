// Hand close-up camera targets (tools/unreal/metahuman/ue_hands_cam.py MH_HANDS) from a carriage bake instead of a runtime probe:
// {frame: {bow, neck, head}} in the coach's rest frame (cm), i.e. the MetaHuman's seat transform (placement.json seat -> Unreal
// (100 x, 100 z, 0), yaw -90, as tools/unreal/ue_scene.py places the players) applied to the bake's component-space joints.
//   node tools/musician/perf/hand_targets.mjs <bake dir> <out.json> [--label cello] [--frames 200,1400]
import fs from 'node:fs';
import path from 'node:path';

const a = process.argv.slice(2);
const opt = (k, d) => { const i = a.indexOf(k); return i >= 0 ? a[i + 1] : d; };
const [dir, out] = a;
const label = opt('--label', 'cello');
const frames = opt('--frames', '200,1400').split(',').map(Number);
const J = JSON.parse(fs.readFileSync(path.join(dir, `${label}_joints.json`), 'utf8'));
const place = JSON.parse(fs.readFileSync(opt('--placement', 'T:/unreal/metahuman/src/players/placement.json'), 'utf8'));
const seat = place.players[J.player].seat, loc = [seat[0] * 100, seat[1] * 100, 0];
const W = (c) => [loc[0] + c[1], loc[1] - c[0], loc[2] + c[2]];
const mean = (names, f) => { const v = names.map((n) => J.joints[n][f]); return [0, 1, 2].map((i) => v.reduce((s, x) => s + x[i], 0) / v.length); };
const hand = (s) => ['hand_' + s, ...['thumb', 'index', 'middle', 'ring', 'pinky'].flatMap((f) => [`${f}_02_${s}`, `${f}_03_${s}`])];
const res = {};
for (const f of frames) res[f] = { bow: W(mean(hand('r'), f)).map((x) => +x.toFixed(2)), neck: W(mean(hand('l'), f)).map((x) => +x.toFixed(2)), head: W(J.joints.head[f]).map((x) => +x.toFixed(2)) };
fs.writeFileSync(out, JSON.stringify(res, null, 1));
console.log(JSON.stringify(res));

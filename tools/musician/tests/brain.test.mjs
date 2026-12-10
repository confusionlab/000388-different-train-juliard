// node --test tools/musician/tests/
import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { planPlayer } from '../../../src/musician/plan/index.js';
import { createTracks } from '../../../src/musician/tracks.js';
import { checkPlan, checkTracks } from '../../../src/musician/plan/checks.js';

const here = path.dirname(fileURLToPath(import.meta.url));
const scores = fs.readdirSync(path.join(here, '..', 'scores')).filter((f) => f.endsWith('.json'));

for (const file of scores) {
  const score = JSON.parse(fs.readFileSync(path.join(here, '..', 'scores', file), 'utf8'));
  for (const player of Object.keys(score.players)) {
    test(`${file} / ${player}`, () => {
      const plan = planPlayer(score, player);
      const tr = createTracks(plan);
      const p = checkPlan(plan);
      assert.equal(p.offBoard.length, 0, `stops off the fingerboard: ${JSON.stringify(p.offBoard)}`);
      // score hints obeyed
      score.players[player].notes.forEach((n, i) => {
        const pn = plan.notes.find((x) => x.t0 === n.t0 && x.midi === Math.max(n.midi, ...(n.double || [])));
        if (Number.isInteger(n.finger)) assert.equal(pn.left.f, n.finger, `finger hint note ${i}`);
        if (n.bow) assert.equal(pn.bow.dir, n.bow === 'down' ? 1 : -1, `bow hint note ${i}`);
      });
      const c = checkTracks(plan, tr);
      assert.equal(c.nonFinite, 0, 'non-finite values');
      assert.ok(c.bow.uMin >= 0 && c.bow.uMax <= 1, `bow outside the hair: ${c.bow.uMin}..${c.bow.uMax}`);
      assert.ok(c.pitch.wrongShare <= 0.01, `wrong pitch ${c.pitch.wrongShare}: ${JSON.stringify(c.pitch.worst)}`);
      assert.ok(c.schelleng.valid >= 0.98, `Schelleng ${c.schelleng.valid}: ${JSON.stringify(c.schelleng.worst)}`);
      assert.equal(c.timing.fingerLate.length, 0, `fingers late: ${JSON.stringify(c.timing.fingerLate.slice(0, 5))}`);
      assert.equal(c.timing.shiftLate.length, 0, `shifts late: ${JSON.stringify(c.timing.shiftLate.slice(0, 5))}`);
      assert.equal(c.timing.levelOff.length, 0, `bow level off at onsets: ${JSON.stringify(c.timing.levelOff.slice(0, 5))}`);
      // continuity at 120 Hz: no steps
      const J = c.maxJump;
      // a fast shift of an octave in ~0.15 s peaks at ~1 semitone per frame; anything above 1.2 is a step
      assert.ok(J.pos.max < 1.2, `hand position jump ${J.pos.max} at ${J.pos.t}`);
      for (const n of plan.notes) if (n.left.shiftIn) assert.ok(n.left.shiftIn.t1 - n.left.shiftIn.t0 >= 0.055, `shift into note ${n.i} too fast`);
      assert.ok(J.u.max * plan.instrument.hair * 120 < 3.5, `bow speed ${J.u.max}`);
      assert.ok(J.level.max < 0.2, `level jump ${J.level.max} at ${J.level.t}`);
      assert.ok(J.handString.max < 0.2, `hand string jump ${J.handString.max} at ${J.handString.t}`);
      assert.ok(J.blend.max < 0.05, `posture jump ${J.blend.max}`);
      for (let f = 1; f <= 4; f++) assert.ok(J[`f${f}.down`].max < 0.45, `finger ${f} down jump ${J[`f${f}.down`].max} at ${J[`f${f}.down`].t}`);
      assert.ok(c.pressedSlide.max < 0.02, `a pressed finger slides: ${JSON.stringify(c.pressedSlide)}`);
    });
  }
}

test('tracks are deterministic and pure', () => {
  const score = JSON.parse(fs.readFileSync(path.join(here, '..', 'scores', 'unit.json'), 'utf8'));
  const a = createTracks(planPlayer(score, 'cello')).state(3.3), b = createTracks(planPlayer(score, 'cello')).state(3.3);
  assert.deepEqual(a, b);
});

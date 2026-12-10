// Round 2 brain features on tools/musician/scores/features.json: hidden bow changes, hairpins inside notes, pizzicato,
// harmonics, trills, substitution; and the synth renders finite, audible sound.
import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { planPlayer } from '../../../src/musician/plan/index.js';
import { createTracks } from '../../../src/musician/tracks.js';
import { nodeSemis } from '../../../src/musician/plan/fingering.js';
import { renderPlayer } from '../../../src/musician/synth.js';

const here = path.dirname(fileURLToPath(import.meta.url));
const score = JSON.parse(fs.readFileSync(path.join(here, '..', 'scores', 'features.json'), 'utf8'));
const P = {};
for (const pl of ['cello', 'violin']) { const plan = planPlayer(score, pl); P[pl] = { plan, tr: createTracks(plan) }; }

for (const pl of ['cello', 'violin']) {
  const { plan, tr } = P[pl];

  test(`${pl}: long ff notes get hidden bow changes that keep the sound`, () => {
    const split = plan.notes.filter((n) => n.bow.split);
    assert.ok(split.length >= 1, 'no split note');
    for (const n of split) {
      const ps = n.bow.pieces;
      for (let q = 1; q < ps.length; q++) {
        assert.equal(ps[q].dir, -ps[q - 1].dir, 'directions alternate');
        const t = ps[q].active[0];
        assert.ok(t - n.t0 >= 0.35 - 1e-6 && n.t1 - t >= 0.35 - 1e-6, 'not right after the attack or before the end');
        const s = tr.state(t);
        assert.ok(s.bow.contact > 0.99, 'the bow stays on the string');
        assert.ok(s.bow.force > 0.5 * n.bow.force, `force through the change ${s.bow.force} vs ${n.bow.force}`);
        assert.ok(s.bow.u >= 0 && s.bow.u <= 1);
      }
    }
    // the long ff slur is split too (at note changes or inside notes)
    assert.ok(plan.stats.bowing.strokes > plan.notes.filter((n) => !n.pizz).length - 15);
  });

  test(`${pl}: hairpins inside a note move speed, sounding point and force together`, () => {
    const hp = plan.notes.filter((n) => n.dynEnd != null);
    assert.ok(hp.length >= 2);
    for (const n of hp) {
      const a = tr.state(n.t0 + 0.25 * n.dur), b = tr.state(n.t0 + 0.75 * n.dur);
      const up = n.dynEnd > n.dyn ? 1 : -1;
      assert.ok(up * (b.dyn - a.dyn) > 0.1, 'dyn follows');
      assert.ok(up * (b.bow.force - a.bow.force) > 0, `force ${a.bow.force} -> ${b.bow.force}`);
      assert.ok(up * (a.bow.sound_point - b.bow.sound_point) > 0, `sounding point ${a.bow.sound_point} -> ${b.bow.sound_point}`);
      assert.ok(up * (Math.abs(b.bow.vel) - Math.abs(a.bow.vel)) > -0.01, `speed ${a.bow.vel} -> ${b.bow.vel}`);
    }
  });

  test(`${pl}: pizzicato: the bow is away, the finger plucks on the onset, the bow is back for the next arco note`, () => {
    const pz = plan.notes.filter((n) => n.pizz);
    assert.ok(pz.length >= 4);
    for (const n of pz) {
      const s = tr.state(n.t0 - 0.006);
      assert.equal(s.right.mode, 'pizz'); assert.equal(s.bow.phase, 'pizz');
      assert.ok(s.bow.contact < 0.02, 'bow off the string');
      assert.ok(s.right.pluck.pull > 0.9 && s.right.pluck.reach > 0.9, `pluck at the onset ${JSON.stringify(s.right.pluck)}`);
      assert.ok(Math.abs(s.right.pluck.string - n.bow.level) < 0.05);
      const after = tr.state(n.t0 + 0.05);
      assert.ok(after.right.pluck.pull < 0.1, 'released');
      assert.equal(s.right.pluck.anchor, pl === 'cello' ? 'none' : 'board_corner');
    }
    const lastPz = pz.at(-1), nextArco = plan.notes.find((n) => n.t0 > lastPz.t0 && !n.pizz);
    const s = tr.state(nextArco.t0);
    assert.ok(s.right.blend < 0.01 && s.bow.contact > 0.99, 'bow back on the string');
  });

  test(`${pl}: harmonics: the finger lightly touches the node, nothing else stops the string`, () => {
    const hs = plan.notes.filter((n) => n.left.harm);
    assert.ok(hs.length >= 3);
    for (const n of hs) {
      const s = tr.state(n.t0 + 0.5 * n.dur);
      const t = n.left.chord.find((c) => c.touch);
      const F = s.left.fingers[t.f - 1];
      assert.ok(F.touch > 0.99 && F.down > 0.99, 'touching');
      if (n.left.harm.kind === 'natural') {
        assert.ok(Math.abs(F.semis - nodeSemis(n.left.harm.k, n.left.harm.j)) < 1e-3, 'on the node');
        assert.ok(!s.left.fingers.some((G, i) => i !== t.f - 1 && G.down > 0.5 && Math.abs(G.string - t.s) < 0.55), 'string free under the node');
        assert.equal(s.left.vibrato.cents < 0.5 || s.left.vibrato.finger !== t.f, true, 'no vibrato on a natural harmonic');
      } else {
        const base = n.left.chord.find((c) => !c.touch);
        const G = s.left.fingers[base.f - 1];
        assert.ok(G.down > 0.99 && G.touch < 0.01 && Math.abs(F.semis - G.semis - 5) < 1e-6, 'stopped base + touch a fourth above');
      }
    }
  });

  test(`${pl}: trills oscillate at the trill rate on the right stop`, () => {
    const n = plan.notes.find((x) => x.left.trill);
    const tr0 = n.left.trill;
    let cycles = 0, prev = 0;
    for (let t = n.t0; t < n.t1; t += 1 / 240) {
      const s = tr.state(t), F = s.left.fingers[tr0.f - 1];
      if (prev > 0.5 && F.down <= 0.5) cycles++;
      prev = F.down;
      if (F.down > 0.5) assert.ok(Math.abs(F.semis - tr0.n) < 0.01 && Math.abs(F.string - tr0.s) < 0.01, 'on the upper note');
      if (t > n.t0 + 0.1 && t < n.t1 - 0.1) assert.equal(s.trill?.upper, tr0.upper);
    }
    const rate = cycles / n.dur;
    assert.ok(rate > 4.5 && rate < 8, `trill rate ${rate}/s`);
    const main = tr.state(n.t0 + 0.5 * n.dur).left.fingers[n.left.f - 1];
    if (n.left.f >= 1) assert.ok(main.down > 0.99, 'main finger stays down');
  });

  test(`${pl}: a repeated note at a bow change is taken by another finger (substitution)`, () => {
    const n = plan.notes.find((x) => x.left.shiftIn?.kind === 'subst');
    assert.ok(n, 'no substitution');
    const a = plan.notes[n.i - 1];
    assert.equal(a.midi, n.midi); assert.notEqual(a.left.f, n.left.f);
    // the old finger holds the note until the new one is down: the string is never open between them
    for (let t = n.left.shiftIn.t0; t <= n.t0; t += 1 / 240) {
      const s = tr.state(t);
      const down = [a.left.f, n.left.f].some((f) => s.left.fingers[f - 1].down > 0.5 && Math.abs(s.left.fingers[f - 1].semis - n.left.n) < 0.01);
      assert.ok(down, `the note is held at ${t}`);
    }
  });
}

test('synth renders the unit score: finite, audible, not clipped', () => {
  const unit = JSON.parse(fs.readFileSync(path.join(here, '..', 'scores', 'unit.json'), 'utf8'));
  const plan = planPlayer(unit, 'violin'), tr = createTracks(plan);
  const x = renderPlayer(plan, tr, { rate: 16000, t0: 0, t1: 4 });
  let pk = 0, e = 0;
  for (const v of x) { assert.ok(Number.isFinite(v)); pk = Math.max(pk, Math.abs(v)); e += v * v; }
  assert.ok(Math.sqrt(e / x.length) > 1e-3, 'silent');
  assert.ok(pk < 1, `peak ${pk}`);
});

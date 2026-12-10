// Round 3 brain: finger contact style (plan/contact.js -> tracks.js fingers[].contact, left.tilt). Ranges, continuity,
// musical sense (fast passages upright on the tips, long vibrato notes on the pad, vibrato rolls flatter as it develops,
// fingers next to a sounding string arched and leaning away, fifths flat across both strings).
import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { planPlayer } from '../../../src/musician/plan/index.js';
import { createTracks } from '../../../src/musician/tracks.js';
import { checkTracks } from '../../../src/musician/plan/checks.js';
import { CONTACT, neutralContact } from '../../../src/musician/plan/contact.js';

const here = path.dirname(fileURLToPath(import.meta.url));
const dir = path.join(here, '..', 'scores');
const runs = [];
for (const file of fs.readdirSync(dir).filter((f) => f.endsWith('.json'))) {
  const score = JSON.parse(fs.readFileSync(path.join(dir, file), 'utf8'));
  for (const player of Object.keys(score.players)) {
    const plan = planPlayer(score, player);
    runs.push({ file, player, plan, tr: createTracks(plan) });
  }
}
const mean = (a) => a.reduce((s, x) => s + x, 0) / a.length;
const SHORT = ['staccato', 'spiccato', 'sautille', 'martele'];

for (const { file, player, plan, tr } of runs) {
  const kind = plan.kind, [aUp, aPad] = CONTACT.angle[kind];

  test(`${file} / ${player}: contact in range, continuous, kept while pressed`, () => {
    for (const n of plan.notes) {
      assert.ok(n.left.contact && Array.isArray(n.left.contact.fingers), `note ${n.i} has no contact`);
      for (const c of n.left.contact.fingers) {
        assert.ok(c.flat >= CONTACT.min && c.flat <= CONTACT.max && Math.abs(c.lean) <= 1 && Math.abs(c.slant) <= 1, JSON.stringify(c));
        assert.ok(n.left.chord.some((x) => x.f === c.f) || n.left.trill?.f === c.f, `contact for a finger the note does not use: ${n.i}`);
      }
      // every stopping finger 1..4 has a style
      for (const x of n.left.chord) if (x.f >= 1 && x.f <= 4) assert.ok(n.left.contact.fingers.some((c) => c.f === x.f), `note ${n.i} finger ${x.f}`);
      assert.ok(Math.abs(n.left.contact.tilt) <= 12);
    }
    for (let t = 0; t < tr.duration; t += 0.05) {
      const s = tr.state(t);
      assert.ok(Number.isFinite(s.left.tilt) && Math.abs(s.left.tilt) <= 12);
      for (const F of s.left.fingers) {
        const c = F.contact;
        assert.ok(c.flat >= CONTACT.min - 1e-9 && c.flat <= CONTACT.max + 1e-9 && Math.abs(c.lean) <= 1 && Math.abs(c.slant) <= 1);
        assert.ok(c.approach <= aUp + 1e-9 && c.approach >= aPad - 1e-9, `approach ${c.approach}`);
      }
    }
    const ck = checkTracks(plan, tr), J = ck.maxJump;
    for (let f = 1; f <= 4; f++) {
      for (const k of ['flat', 'lean', 'slant']) assert.ok(J[`f${f}.${k}`].max < 0.08, `finger ${f} ${k} jump ${J[`f${f}.${k}`].max} at ${J[`f${f}.${k}`].t}`);
    }
    assert.ok(J.handTilt.max < 1.5, `hand tilt jump ${J.handTilt.max} deg at ${J.handTilt.t}`);
    assert.ok(ck.pressedRestyle.max < 0.03, `a pressed finger changes lean / slant: ${JSON.stringify(ck.pressedRestyle)}`);
  });
}

// the demos: fast passages are more upright than long vibrato notes (planned and as sounding)
for (const { file, player, plan, tr } of runs.filter((r) => /_demo\.json$/.test(r.file))) {
  test(`${file} / ${player}: fast notes on the tips, long vibrato notes on the pad, vibrato rolls flatter`, () => {
    const mid = (n) => { const s = tr.state(n.t0 + 0.5 * n.dur); return s.left.fingers[n.left.f - 1].contact.flat; };
    const stopped = plan.notes.filter((n) => n.left.f >= 1 && n.left.f <= 4 && !n.pizz && !n.left.harm && n.chord.length === 1);
    const fast = stopped.filter((n) => n.ioi <= 0.22 && n.dur < 0.25);
    const long = stopped.filter((n) => n.dur >= 0.8 && n.vibrato !== false && !SHORT.includes(n.art));
    assert.ok(fast.length >= 5 && long.length >= 3, `fast ${fast.length} long ${long.length}`);
    const pf = (n) => n.left.contact.fingers.find((c) => c.f === n.left.f).flat;
    const dPlan = mean(long.map(pf)) - mean(fast.map(pf)), dSound = mean(long.map(mid)) - mean(fast.map(mid));
    assert.ok(dPlan >= 0.2, `planned: long ${mean(long.map(pf)).toFixed(3)} vs fast ${mean(fast.map(pf)).toFixed(3)}`);
    assert.ok(dSound >= 0.25, `sounding: long ${mean(long.map(mid)).toFixed(3)} vs fast ${mean(fast.map(mid)).toFixed(3)}`);
    for (const n of fast) assert.ok(pf(n) < neutralContact(plan.kind, n.left.f).flat + 0.05, `fast note ${n.i} is not upright: ${pf(n)}`);
    // as the vibrato develops the finger rolls onto the pad
    let grew = 0;
    for (const n of long) {
      const a = tr.state(n.t0 + 0.06).left.fingers[n.left.f - 1].contact.flat, b = tr.state(n.t0 + 0.7 * n.dur).left.fingers[n.left.f - 1].contact.flat;
      if (b > a + 0.05) grew++;
    }
    assert.ok(grew >= 0.8 * long.length, `vibrato flattening on ${grew}/${long.length} long notes`);
  });
}

test('a finger beside a sounding string is arched and leans away from it', () => {
  let seen = 0;
  for (const { plan } of runs) {
    for (const n of plan.notes) {
      if (n.chord.length === 1) continue;
      const ss = n.left.chord.map((c) => c.s);
      for (const c of n.left.contact.fingers) {
        const lo = ss.includes(c.s - 1), hi = ss.includes(c.s + 1);
        if (!lo && !hi) continue;
        seen++;
        assert.ok(c.flat <= neutralContact(plan.kind, c.f).flat + CONTACT.vib + CONTACT.long + CONTACT.lowString[plan.kind] + CONTACT.neighbour + 0.01, `double stop note ${n.i}: ${JSON.stringify(c)}`);
        if (lo && !hi) assert.ok(c.lean > 0.2, `leans away from the lower string: ${JSON.stringify(c)}`);
        if (hi && !lo) assert.ok(c.lean < -0.2, `leans away from the higher string: ${JSON.stringify(c)}`);
      }
    }
  }
  assert.ok(seen >= 2, `double stops seen ${seen}`);
});

test('a fifth with one finger lies flat across both strings', () => {
  let seen = 0;
  for (const { tr } of runs) {
    tr.engagements.forEach((list, fi) => {
      if (fi > 3) return;
      for (const E of list) {
        if (!E.barre) continue;
        seen++;
        const s = tr.state(0.5 * (E.tDown + E.tUp));
        assert.ok(s.left.fingers[fi].contact.flat > 0.85, `barre flat ${s.left.fingers[fi].contact.flat}`);
      }
    });
  }
  if (!seen) console.log('  (no one-finger fifths in the scores)');
});

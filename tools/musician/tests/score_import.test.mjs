// Runs the Python tests of the score importer (tools/musician/tests/test_score_import.py) from node --test, then plans the
// imported markings score with the brain (every marking must plan and track without errors).
import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { spawnSync } from 'node:child_process';
import { fileURLToPath } from 'node:url';
import { planPlayer } from '../../../src/musician/plan/index.js';
import { createTracks } from '../../../src/musician/tracks.js';
import { checkTracks } from '../../../src/musician/plan/checks.js';

const here = path.dirname(fileURLToPath(import.meta.url));
const repo = path.resolve(here, '../../..');
const PY = [process.env.MUSICIAN_PYTHON, 'T:/dt-work/venv/Scripts/python.exe', 'python3', 'python']
  .filter(Boolean).find((p) => spawnSync(p, ['-c', 'import sys'], { encoding: 'utf8' }).status === 0);

test('score_import.py unit tests (python)', { skip: !PY && 'no python' }, () => {
  const r = spawnSync(PY, ['-m', 'unittest', '-q', 'tools/musician/tests/test_score_import.py'], { cwd: repo, encoding: 'utf8' });
  assert.equal(r.status, 0, r.stdout + r.stderr);
});

test('imported markings score plans and tracks', { skip: !PY && 'no python' }, () => {
  const out = path.join(os.tmpdir(), `markings_${process.pid}.json`);
  const r = spawnSync(PY, ['tools/musician/score_import.py', 'tools/musician/scores/test/markings_test.musicxml', '--out', out], { cwd: repo, encoding: 'utf8' });
  assert.equal(r.status, 0, r.stdout + r.stderr);
  const score = JSON.parse(fs.readFileSync(out, 'utf8'));
  fs.unlinkSync(out);
  for (const player of Object.keys(score.players)) {
    const plan = planPlayer(score, player);
    const tr = createTracks(plan);
    const c = checkTracks(plan, tr);
    assert.equal(c.nonFinite, 0, `${player}: non-finite`);
    assert.ok(c.bow.uMin >= 0 && c.bow.uMax <= 1, `${player}: bow outside the hair`);
    assert.ok(c.pitch.wrongShare <= 0.02, `${player}: wrong pitch ${c.pitch.wrongShare} ${JSON.stringify(c.pitch.worst)}`);
    assert.equal(c.timing.fingerLate.length, 0, `${player}: fingers late ${JSON.stringify(c.timing.fingerLate)}`);
  }
});

// node --test tools/musician/tests/
import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { stopPoint, stringPoint, fingerboard, bridgeLevelFrame, neckPoint, neckSection, semisToFraction, applyMat4, invertRigid, maxSemisOnBoard, vec, hairPoint } from '../../../src/musician/instrument.js';

const DIR = path.join(path.dirname(fileURLToPath(import.meta.url)), '..', 'instruments');
const KINDS = ['cello', 'violin', 'viola'].filter((k) => fs.existsSync(path.join(DIR, `${k}.json`)));
const load = (f) => JSON.parse(fs.readFileSync(path.join(DIR, f), 'utf8'));
const { sub, len, dot } = vec;
const close = (a, b, tol, msg) => assert.ok(Math.abs(a - b) <= tol, `${msg}: ${a} vs ${b} (tol ${tol})`);

const NOMINAL = { cello: 0.690, violin: 0.328, viola: 0.375 };

for (const kind of KINDS) {
  const spec = load(`${kind}.json`);
  test(`${kind}: frame (origin between the middle strings at the bridge, +y to the nut, +z up)`, () => {
    const s = spec.strings, mid = [(s[1].bridge[0] + s[2].bridge[0]) / 2, (s[1].bridge[1] + s[2].bridge[1]) / 2, (s[1].bridge[2] + s[2].bridge[2]) / 2];
    for (const v of mid) close(v, 0, 1e-6, 'origin');
    const nm = [(s[1].nut[0] + s[2].nut[0]) / 2, (s[1].nut[2] + s[2].nut[2]) / 2];
    close(nm[0], 0, 1e-6, 'nut mid x'); close(nm[1], 0, 1e-6, 'nut mid z');
    assert.equal(spec.treble_side, '+x');
    assert.ok(s[0].bridge[0] < s[3].bridge[0], 'lowest string on -x');
    // mesh_to_if is rigid
    const M = spec.mesh_to_if, c0 = [M[0], M[1], M[2]], c1 = [M[4], M[5], M[6]], c2 = [M[8], M[9], M[10]];
    close(len(c0), 1, 1e-6, '|c0|'); close(len(c1), 1, 1e-6, '|c1|'); close(dot(c0, c1), 0, 1e-6, 'c0.c1'); close(dot(c1, c2), 0, 1e-6, 'c1.c2');
    const p = [0.01, 0.2, 0.03], q = applyMat4(invertRigid(M), applyMat4(M, p));
    for (let k = 0; k < 3; k++) close(q[k], p[k], 2e-6, 'inverse');
  });

  test(`${kind}: vibrating lengths are the standard (+-1 mm) and match nut-bridge`, () => {
    for (const s of spec.strings) {
      close(s.vibrating_length, len(sub(s.bridge, s.nut)), 2e-6, `${s.name} length`);
      close(s.vibrating_length, NOMINAL[kind], 0.001, `${s.name} nominal`);
    }
  });

  test(`${kind}: stopPoint follows equal temperament on the pressed string`, () => {
    for (let i = 0; i < 4; i++) {
      const s = spec.strings[i];
      const top = maxSemisOnBoard(spec, i);
      assert.ok(top >= (kind === 'cello' ? 26 : 24), `${s.name}: ${top} semitones on the board`);
      for (let n = 1; n <= top; n++) {
        const st = stopPoint(spec, i, n);
        assert.ok(st.onBoard);
        close(len(sub(s.bridge, st.p)), s.vibrating_length * Math.pow(2, -n / 12), 2e-6, `${s.name}+${n} sounding length`);
        // resting on the board: string axis = board + radius along the normal
        const fb = fingerboard(spec, st.board[0], st.board[1]);
        close(st.board[2], fb.z, 1e-9, `${s.name}+${n} board point`);
        for (let k = 0; k < 3; k++) close(st.p[k], st.board[k] + s.radius * st.normal[k], 1e-9, `${s.name}+${n} resting on the board`);
        assert.ok(fb.onBoard, `${s.name}+${n} within the board's width`);
        // the place differs from the ideal open-string fraction by less than 1.5 mm (pressing correction)
        const ideal = stringPoint(spec, i, semisToFraction(n));
        assert.ok(Math.abs(ideal[1] - st.p[1]) < 0.0015, `${s.name}+${n}: pressing correction ${(ideal[1] - st.p[1]) * 1000} mm`);
        // the reference table agrees
        const ref = spec.positions_reference[s.name][n];
        for (let k = 0; k < 3; k++) close(ref[k], st.p[k], 2e-6, 'reference');
      }
      // octave at (about) half the string
      const oct = stopPoint(spec, i, 12);
      close(len(sub(s.bridge, oct.p)), s.vibrating_length / 2, 1e-6, 'octave');
    }
  });

  test(`${kind}: hover and unpressed points`, () => {
    const a = stopPoint(spec, 2, 5), h = stopPoint(spec, 2, 5, { hover: 0.01 }), u = stopPoint(spec, 2, 5, { pressed: false });
    close(h.y, a.y, 1e-12, 'same place');
    const d = sub(h.p, u.p);
    close(len(d), 0.01, 1e-7, 'hover height');
    assert.ok(u.p[2] > a.p[2], 'unpressed string above the pressed one');
  });

  test(`${kind}: strings clear the board (action), board below every string`, () => {
    for (const s of spec.strings) {
      for (let f = 0; f <= 1.0001; f += 0.05) {
        const p = stringPoint(spec, s.name, f);
        if (p[1] < spec.fingerboard.end_y) continue;
        const b = fingerboard(spec, p[0], p[1]);
        assert.ok(p[2] - s.radius - b.z > 0.00025, `${s.name} f=${f.toFixed(2)} gap ${(p[2] - s.radius - b.z) * 1000} mm`);
      }
    }
  });

  test(`${kind}: bow levels clear the neighbouring strings and touch the right ones`, () => {
    for (const sp of [0.04, 0.1, 0.2]) {
      let prev = Infinity;
      for (let lv = 0; lv <= 3; lv += 0.5) {
        const f = bridgeLevelFrame(spec, lv, sp);
        if (Number.isInteger(lv)) { assert.deepEqual(f.strings, [lv]); assert.ok(f.clearance > 0.0005, `level ${lv} sp ${sp}: clearance ${f.clearance}`); }
        else { assert.deepEqual(f.strings, [lv - 0.5, lv + 0.5]); assert.ok(f.clearance > 0.0005, `double ${lv}`); }
        assert.ok(f.angle < prev, 'tilt decreases from the bass to the treble');
        prev = f.angle;
        close(len(f.n), 1, 1e-9, '|n|'); close(dot(f.n, f.t), 0, 1e-9, 'n.t'); close(dot(f.b, f.t), 0, 1e-9, 'b.t');
        assert.ok(f.b[0] > Math.cos(f.angle) - 1e-9 && f.b[0] > 0.8, 'b towards +x');
      }
    }
  });

  test(`${kind}: neck back points`, () => {
    const s0 = spec.neck.sections[0], s1 = spec.neck.sections[spec.neck.sections.length - 1];
    for (const y of [s0.y, (s0.y + s1.y) / 2, s1.y]) {
      const back = neckPoint(spec, y, 0), tre = neckPoint(spec, y, 1), bas = neckPoint(spec, y, -1);
      assert.ok(back.p[2] < tre.p[2] - 0.01 && back.p[2] < bas.p[2] - 0.01, 'back below the board edges');
      assert.ok(tre.p[0] > 0 && bas.p[0] < 0, 'edges on their sides');
      assert.ok(back.normal[2] < -0.8, 'back normal points away from the top');
      const sec = neckSection(spec, y);
      assert.ok(sec.depth > 0.015 && sec.width > 0.015, 'plausible section');
    }
  });

  if (fs.existsSync(path.join(DIR, `${kind}_bow.json`))) {
    const bow = load(`${kind}_bow.json`);
    test(`${kind} bow: hair line from the frog (u=0) to the tip (u=1)`, () => {
      const a = hairPoint(bow, 0), b = hairPoint(bow, 1);
      close(a[0], 0, 1e-6, 'hair start x'); close(b[0], bow.hair_length, 1e-4, 'hair end x');
      assert.ok(bow.hair_width > 0.008 && bow.hair_width < 0.016);
    });
  }
}

// ------------------------------------------------------------------------------------------------ round 2 (spec v2)
import { stringVibration, endpinTip, endpinRelativeCm, applyMat4 as _am, invertRigid as _ir } from '../../../src/musician/instrument.js';

test('spec v2: endpin part (cello): tip along the axis, Unreal relative location matches the IF tip', () => {
  const s = load('cello.json');
  assert.equal(s.version, 2);
  const e = s.body.endpin_part;
  assert.ok(e && e.unreal && e.static_mesh.endsWith('SM_CelloEndpin'));
  // the default length reproduces body.endpin (the old baked-in tip)
  const t = endpinTip(s, e.length_default);
  for (let k = 0; k < 3; k++) assert.ok(Math.abs(t[k] - s.body.endpin[k]) < 1e-5, `tip ${k}`);
  // Unreal relative location (static mesh local cm) -> IF through unreal.mesh_to_if equals endpinTip for another length
  const L = 0.129, u = endpinRelativeCm(s, L), p = _am(s.unreal.mesh_to_if, u), q = endpinTip(s, L);
  for (let k = 0; k < 3; k++) assert.ok(Math.abs(p[k] - q[k]) < 1e-5, `unreal ${k}: ${p[k]} vs ${q[k]}`);
});

test('stringVibration: open / stopped / pressed parameters and the Helmholtz amplitude', () => {
  const s = load('cello.json');
  const o = stringVibration(s, 'C', { semis: 0, bowSpeed: 0.3, soundPoint: 0.1 });
  assert.equal(o.stop, 0); assert.equal(o.press, 0);
  assert.ok(Math.abs(o.freq - 65.41) < 0.05, `C2 ${o.freq}`);
  assert.ok(Math.abs(o.amp - 0.3 / (8 * 65.406 * 0.1)) < 2e-5, `amp ${o.amp}`);
  const d = stringVibration(s, 'D', { semis: 7, bowSpeed: 0.2, soundPoint: 0.08 });
  assert.ok(d.stop > 0.3 && d.stop < 0.36, `stop ${d.stop}`);                  // a fifth up: 1 - 2^(-7/12) = 0.333
  assert.ok(d.press > 0.0025 && d.press < 0.008, `press ${d.press}`);          // string pressed to the board: action + radius scale
  assert.equal(stringVibration(s, 'A', {}).amp, 0);
  const v = load('violin.json'); assert.equal(v.version, 2);
  const e = stringVibration(v, 'E', { semis: 12, bowSpeed: 0.5, soundPoint: 0.1 });
  assert.ok(e.amp <= v.strings[3].vibrating_length / 2 / 60 + 1e-9);
});

// What the brain needs to know about an instrument: open-string pitches, vibrating lengths, how far the fingerboard reaches,
// the bow's hair length and balance point, and each string's wave impedance (for the Schelleng limits in bowing.js).
// No other geometry: the motion layer owns 3D. Pure, no I/O.
//
// Until the instrument agent's spec (tools/musician/instruments/<kind>.json, <kind>_bow.json) exists the standard sizes are
// used; `instrumentFor(kind, spec, bowSpec)` takes the spec's numbers when given.
//
// Sources for the defaults:
//  * vibrating lengths (nut to bridge): violin 328 mm, viola 370 mm (a 16" viola), cello 690 mm - standard full-size
//    dimensions (e.g. Strad / luthier tables; the existing web engine, corrector_rigs.js, uses the same orders).
//  * fingerboard length from the nut: violin 270 mm, viola 300 mm, cello 580 mm.
//  * bow hair length (frog ferrule to tip plug): violin ~650 mm, viola ~640 mm, cello ~600 mm; balance point ~ 1/3 of the
//    hair from the frog (violin bow balance 24-26 cm from the stick's end).
//  * wave impedance Z0 = sqrt(T * mu) (kg/s) from typical string tensions and linear densities (Pirastro / D'Addario
//    tension charts): violin G 0.34, D 0.23, A 0.19, E 0.17; viola C 0.55, G 0.38, D 0.28, A 0.22; cello C 1.35, G 0.95,
//    D 0.65, A 0.47. Only their ratios and orders matter here (they scale the Schelleng force window).

export const KINDS = ['violin', 'viola', 'cello'];

const DEFAULTS = {
  violin: { names: ['G', 'D', 'A', 'E'], open: [55, 62, 69, 76], length: 0.328, fingerboard: 0.270,
    z0: [0.34, 0.23, 0.19, 0.17], hair: 0.650, balance: 0.33, maxSemis: 24 },
  viola: { names: ['C', 'G', 'D', 'A'], open: [48, 55, 62, 69], length: 0.370, fingerboard: 0.300,
    z0: [0.55, 0.38, 0.28, 0.22], hair: 0.640, balance: 0.34, maxSemis: 22 },
  cello: { names: ['C', 'G', 'D', 'A'], open: [36, 43, 50, 57], length: 0.690, fingerboard: 0.580,
    z0: [1.35, 0.95, 0.65, 0.47], hair: 0.600, balance: 0.36, maxSemis: 26 },
};

export function instrumentFor(kind, spec = null, bowSpec = null) {
  const d = DEFAULTS[kind];
  if (!d) throw new Error(`unknown instrument kind ${kind}`);
  const inst = {
    kind,
    names: d.names.slice(),
    open: d.open.slice(),
    lengths: d.open.map(() => d.length),
    fingerboard: d.fingerboard,
    z0: d.z0.slice(),
    hair: d.hair,
    balance: d.balance,
    maxSemis: d.maxSemis,
    source: 'defaults',
  };
  if (spec?.strings?.length === 4) {
    inst.names = spec.strings.map((s) => s.name);
    inst.open = spec.strings.map((s) => s.midi);
    inst.lengths = spec.strings.map((s, i) => s.vibrating_length ?? inst.lengths[i]);
    const fb = spec.fingerboard;
    if (fb && Number.isFinite(fb.nut_y) && Number.isFinite(fb.end_y)) inst.fingerboard = Math.abs(fb.nut_y - fb.end_y);
    inst.source = 'spec';
  }
  if (bowSpec && Number.isFinite(bowSpec.hair_length)) {
    inst.hair = bowSpec.hair_length;
    if (Number.isFinite(bowSpec.balance_x)) inst.balance = Math.min(0.6, Math.max(0.15, bowSpec.balance_x / bowSpec.hair_length));
    inst.bowSource = 'spec';
  }
  // the highest semitone on each string whose stop still lies on the fingerboard with 12 mm to spare
  inst.maxStop = inst.lengths.map((L) => {
    const frac = Math.min(0.95, (inst.fingerboard - 0.012) / L);   // share of the string from the nut
    return Math.min(inst.maxSemis + 6, Math.floor(-12 * Math.log2(1 - frac)));
  });
  return inst;
}

// distance (m) of the stop `semis` semitones above the open string from the nut, on string s
export function stopFromNut(inst, s, semis) {
  return inst.lengths[s] * (1 - Math.pow(2, -semis / 12));
}
// distance (m) between two stops on string s
export function stopSpan(inst, s, a, b) {
  return Math.abs(stopFromNut(inst, s, a) - stopFromNut(inst, s, b));
}

// The musician engine's tunable parameters in one schema (fingering-studio, bake.mjs --params; docs/MUSICIAN.md "Fingering studio").
// Pure data: imported by the studio's browser UI and by tools/musician/params/apply.mjs (Node), which patches the engine's exported
// config objects with the overrides of a params file before anything is solved. The engine itself is unchanged; no params file =
// the code's constants (byte-identical bakes).
//
// Keys: "<root>.<path>" where <root> names one exported config object (ROOTS) and <path> its (nested) field; array elements by
// index (BOW.violin.vLeg.0). Placeholders resolved per player: {LH} = CELLO_LH | VIOLIN_LH | VIOLA_LH, {kind} = cello | violin |
// viola, {GK} = the GRIP table of the kind (viola shares the violin's).
// Item fields: k (key), l (label), u (unit shown), s (display = value x s), min / max / step (slider range in display units; typed
// values may go beyond), kinds (only for these instruments), once (feeds a once-per-take solve: hold / grip table - slow to re-solve,
// cello ~3 min, violin ~15 s), h (meaning; when absent the code comment of the field is shown).
// Every numeric field of every root is tunable: the fields not listed in a layer appear in the "Advanced" layers per root.

export const SCHEMA_VERSION = 1;

export const ROOTS = {
  TIMING: { file: 'src/musician/tracks.js', side: 'brain', what: 'tracks.js: timing of the continuous state' },
  COST: { file: 'src/musician/plan/fingering.js', side: 'brain', what: 'fingering choice costs' },
  SHIFT: { file: 'src/musician/plan/fingering.js', side: 'brain', what: 'shift timing' },
  FRAMES: { file: 'src/musician/plan/fingering.js', side: 'brain', what: 'hand frames (finger offsets per position)' },
  BOW: { file: 'src/musician/plan/bowing.js', side: 'brain', what: 'bowing physics per instrument' },
  SPLIT: { file: 'src/musician/plan/bowing.js', side: 'brain', what: 'stroke splitting' },
  BOW_U_HINT: { file: 'src/musician/plan/bowing.js', side: 'brain', what: 'score bow-position hints' },
  PIZZ: { file: 'src/musician/plan/bowing.js', side: 'brain', what: 'pizzicato pluck point' },
  CONTACT: { file: 'src/musician/plan/contact.js', side: 'brain', what: 'finger contact style' },
  POSTURE: { file: 'src/musician/plan/posture.js', side: 'brain', what: 'rest / ready / play posture' },
  DYN: { file: 'src/musician/plan/score.js', side: 'brain', what: 'dynamics marks -> 0..1' },
  PP_MEASURED: { file: 'src/train/procplay_rigs.js', side: 'brain', what: 'measured vibrato / bow profiles (mocap)', only: ['*.vib'] },
  CELLO_LH: { file: 'src/musician/motion/lefthand.js', side: 'motion', what: 'cello left hand' },
  VIOLIN_LH: { file: 'src/musician/motion/lefthand.js', side: 'motion', what: 'violin left hand' },
  VIOLA_LH: { file: 'src/musician/motion/lefthand.js', side: 'motion', what: 'viola left hand' },
  CELLO_STYLE: { file: 'src/musician/motion/hold.js', side: 'motion', what: 'cello hold', once: true },
  VIOLIN_STYLE: { file: 'src/musician/motion/hold.js', side: 'motion', what: 'violin / viola hold', once: true },
  VIOLIN_STYLE_BY_BODY: { file: 'src/musician/motion/hold.js', side: 'motion', what: 'violin hold per body', once: true },
  GRIP: { file: 'src/musician/motion/bow.js', side: 'motion', what: 'bow hold (grip table)', once: true },
  LIMITS: { file: 'src/musician/motion/chain.js', side: 'motion', what: 'finger / thumb joint limits', once: true },
};

export const KIND_OF = { cellist: 'cello', violin_right: 'violin', violin_left: 'violin', viola_right: 'viola' };
export const PLAYERS = Object.keys(KIND_OF);
export const LH_OF = { cello: 'CELLO_LH', violin: 'VIOLIN_LH', viola: 'VIOLA_LH' };
export const GK_OF = { cello: 'cello', violin: 'violin', viola: 'violin' };
export const resolveKey = (k, kind) => k.replace('{LH}', LH_OF[kind]).replace('{kind}', kind).replace('{GK}', GK_OF[kind]);

const MM = { u: 'mm', s: 1000 };
const deg = (k, l, min, max, h, x = {}) => ({ k, l, u: '°', min, max, step: 0.5, h, ...x });
const mm = (k, l, min, max, h, x = {}) => ({ k, l, ...MM, min, max, step: 0.1, h, ...x });
const num = (k, l, min, max, step, h, x = {}) => ({ k, l, min, max, step, h, ...x });
const sec = (k, l, min, max, h, x = {}) => ({ k, l, u: 'ms', s: 1000, min, max, step: 1, h, ...x });
const fingersPose = (f, label) => [
  num(`GRIP.{GK}.${f}.x`, `${label}: place along the stick`, -40, 60, 0.5, 'mm from the frog reference along the hair (BF x)', { u: 'mm', s: 1000, once: true }),
  deg(`GRIP.{GK}.${f}.psi`, `${label}: angle around the stick`, -180, 360, 'where around the stick the finger touches', { once: true }),
  deg(`GRIP.{GK}.${f}.pose.mcpFlex`, `${label}: knuckle flex`, -10, 90, '', { once: true }),
  ...(f === 'thumb' ? [deg(`GRIP.{GK}.${f}.pose.ipFlex`, `${label}: end joint flex`, -15, 80, '', { once: true }),
    deg(`GRIP.{GK}.${f}.pose.cmcAbd`, `${label}: base abduction`, -25, 45, '', { once: true })]
    : [deg(`GRIP.{GK}.${f}.pose.pipFlex`, `${label}: middle joint flex`, 0, 105, '', { once: true }),
      deg(`GRIP.{GK}.${f}.pose.dipFlex`, `${label}: end joint flex`, -12, 80, '', { once: true }),
      deg(`GRIP.{GK}.${f}.pose.mcpAbd`, `${label}: spread`, -25, 25, '', { once: true })]),
];

// Layers (the studio's panel): each is a group of sliders; `toggle` = the subsystem can be switched off: `off` holds the values
// that switch it off (applied on top of everything else while the layer is off). `env` toggles set an engine environment switch.
export const LAYERS = [
  {
    id: 'lhframe', name: 'Left hand frame', h: 'Where the hand sits over the board: knuckle place, tilt, wrist, high positions.',
    items: [
      mm('{LH}.ka0', 'Knuckles towards treble', -20, 80, 'knuckle centre beyond the played string towards the treble side (+ per string below)'),
      num('{LH}.kaSlope', 'Knuckles towards treble per string', 0, 1, 0.01, 'x distance of the played string from the treble string'),
      mm('{LH}.kn0', 'Knuckle height', -10, 60, 'knuckle height above the board at the played string'),
      num('{LH}.knSlope', 'Knuckle height per string', 0, 1, 0.01, 'x distance from the treble string'),
      mm('{LH}.ks', 'Knuckles along the string', -20, 20, 'towards the nut (+) from the middle of the four stops'),
      deg('{LH}.gamma0', 'Hand tilt over the board', -10, 50, 'hand axis from the board normal towards the bass side'),
      deg('{LH}.gammaSlope', 'Hand tilt per string', 0, 20, 'added per string from the treble side'),
      deg('{LH}.klTwist', 'Knuckle-line twist', -20, 30, 'knuckle line turned about the board normal (pinky end to the bass side)'),
      num('{LH}.setFromFingers', 'Frame string from pressing fingers', 0, 1, 0.05, 'share of the frame string taken from the pressing fingers'),
      deg('{LH}.wristFlexSd', 'Wrist straightness (sd)', 4, 40, 'smaller = straighter wrist (wrist flexion weighed by this sd)'),
      mm('{LH}.heelClear', 'Heel of hand clearance', 0, 15, 'air gap of the heel of the hand to the upper bout', { kinds: ['cello'] }),
      mm('{LH}.heelSd', 'Heel clearance softness', 0.2, 10, '', { kinds: ['cello'] }),
      num('{LH}.follow', 'Hand axis follows forearm', 0, 1, 0.05, 'share of the hand axis from the forearm (straight wrist)', { kinds: ['violin', 'viola'] }),
      deg('{LH}.phiArm', 'Elbow swivel pull (sd)', 5, 60, 'joint solve: elbow swivel pulled towards the arm solver’s own choice', { kinds: ['violin', 'viola'] }),
      num('{LH}.jit', 'Joint-solve iterations', 4, 30, 1, 'more = stops stay accurate with stiffer wrist terms (slower)', { kinds: ['violin', 'viola'] }),
      num('{LH}.indexBase.gap', 'Index base to neck gap', 0, 0.01, 0.0005, 'radial side of the index base lightly at the neck (m)', { kinds: ['violin', 'viola'], ...MM }),
      num('{LH}.high.kn', 'High pos: knuckle height', 0, 0.05, 0.001, 'from position `from` to `to`', { kinds: ['violin', 'viola'], ...MM }),
      num('{LH}.high.ka', 'High pos: knuckles to treble', -0.03, 0.03, 0.001, '', { kinds: ['violin', 'viola'], ...MM }),
      deg('{LH}.high.gamma', 'High pos: hand tilt', -10, 40, '', { kinds: ['violin', 'viola'] }),
      num('{LH}.highHand.h', 'High pos: knuckles over the board', 0, 0.08, 0.001, 'round 7: knuckle height target over the board in high positions', { kinds: ['violin', 'viola'], ...MM }),
      num('{LH}.highHand.out', 'High pos: knuckles beyond edge', 0, 0.15, 0.001, '', { kinds: ['violin', 'viola'], ...MM }),
      num('{LH}.highHand.sd', 'High pos: knuckle target softness', 0.0005, 0.02, 0.0005, '', { kinds: ['violin', 'viola'], ...MM }),
    ],
  },
  {
    id: 'fingers', name: 'Fingers / lifted fingers', h: 'How fingers fall, lift and hover. Off = fingers barely lift (2 mm hover).',
    toggle: true, off: { 'TIMING.hover.{kind}': 0.002, 'TIMING.hoverRest': 1 },
    items: [
      mm('TIMING.hover.{kind}', 'Free finger hover height', 0, 50, 'height of a free finger above the strings at the tip'),
      num('TIMING.hoverPrep', 'Prepared finger hover (x)', 0, 1.5, 0.05, 'a finger prepared over its next note hovers lower'),
      num('TIMING.hoverFast', 'Hover in fast notes (x)', 0, 1.5, 0.05, ''),
      num('TIMING.hoverRest', 'Hover in rests (x)', 0, 3, 0.05, ''),
      sec('TIMING.fingerDrop', 'Finger drop time', 10, 150, ''),
      sec('TIMING.fingerLift', 'Finger lift time', 10, 200, ''),
      sec('TIMING.prePlace', 'Finger placed before onset', 0, 120, ''),
      sec('TIMING.travelMin', 'Min finger travel time', 5, 120, ''),
      deg('{LH}.approach', 'End phalanx angle to board', 30, 90, 'stopping finger (contact style changes it per note)'),
      num('{LH}.dipRatio', 'End joint / middle joint when pressing', 0, 1, 0.05, '', { kinds: ['violin', 'viola'] }),
      deg('{LH}.hoverCurl.mcpFlex', 'Lifted curl: knuckle', 0, 90, ''),
      deg('{LH}.hoverCurl.pipFlex', 'Lifted curl: middle joint', 0, 105, ''),
      deg('{LH}.hoverCurl.dipFlex', 'Lifted curl: end joint', 0, 80, ''),
      deg('{LH}.hoverSd', 'Lifted finger shape stiffness (sd)', 1, 30, '', { kinds: ['violin', 'viola'] }),
      deg('{LH}.highOpen.curl.pipFlex', 'High pos: lifted middle joint', 0, 105, 'open rounded lifted fingers in high positions', { kinds: ['violin', 'viola'] }),
      num('{LH}.highOpen.clear', 'High pos: lifted fingers above board', 0, 0.05, 0.001, 'lowest skin of a lifted end phalanx above the board', { kinds: ['violin', 'viola'], ...MM }),
    ],
  },
  {
    id: 'keep', name: 'Keep fingers down', h: 'Fingers stay down across string crossings and short notes. Off = every finger lifts after its note.',
    toggle: true, off: { 'TIMING.keepAcrossIoi': 0, 'TIMING.keepMax': 0 },
    items: [
      sec('TIMING.keepAcrossIoi', 'Keep down across notes shorter than', 0, 1500, ''),
      num('TIMING.keepLookahead', 'Look ahead (notes)', 0, 10, 1, ''),
      sec('TIMING.keepMax', 'Keep down at most', 0, 5000, ''),
      num('TIMING.guideDown', 'Guide finger pressure in a shift', 0, 1, 0.05, 'down of the guide finger while it slides'),
    ],
  },
  {
    id: 'contact', name: 'Finger contact (tilt / flat pad)', h: 'Per-note finger contact style: tip vs pad, lean, hand tilt. Off = neutral contact on every note.',
    toggle: true,
    off: Object.fromEntries([...['vib', 'long', 'dolce', 'fast', 'short', 'accent', 'thumbPos', 'neighbour', 'neighbourLean', 'harmonic', 'trill', 'semitoneSlant', 'extSlant', 'vibDevelop'].map((k) => [`CONTACT.${k}`, 0]),
      ['CONTACT.lowString.{kind}', 0], ['CONTACT.high.{kind}', 0], ...['f4', 'f3', 'f1', 'ext4', 'back1', 'fwd', 'flatGain'].map((k) => [`CONTACT.tilt.${k}`, 0]), ['{LH}.flatPad.w', 0]]),
    items: [
      num('CONTACT.base.{kind}', 'Neutral flatness', 0, 1, 0.01, '0 = upright on the tip, 1 = flat pad'),
      deg('CONTACT.angle.{kind}.0', 'Approach angle at flat 0', 20, 90, 'end phalanx to the board'),
      deg('CONTACT.angle.{kind}.1', 'Approach angle at flat 1', 10, 80, ''),
      num('CONTACT.vib', 'Flatter for vibrato notes', -0.5, 0.5, 0.01, ''),
      num('CONTACT.long', 'Flatter for long notes', -0.5, 0.5, 0.01, ''),
      num('CONTACT.dolce', 'Flatter for dolce', -0.5, 0.5, 0.01, ''),
      num('CONTACT.fast', 'Fast notes (tips)', -0.6, 0.3, 0.01, ''),
      num('CONTACT.short', 'Short articulations', -0.5, 0.3, 0.01, ''),
      num('CONTACT.lowString.{kind}', 'Lower strings flatter', -0.3, 0.3, 0.01, ''),
      num('CONTACT.high.{kind}', 'High positions', -0.4, 0.3, 0.01, ''),
      num('CONTACT.neighbour', 'Neighbour string sounding', -0.6, 0.3, 0.01, ''),
      num('CONTACT.vibDevelop', 'Roll onto pad as vibrato grows', 0, 0.5, 0.01, ''),
      sec('CONTACT.vibTau', 'Pad roll lag', 0, 1500, ''),
      deg('CONTACT.tilt.f4', 'Hand tilt for 4th finger', -15, 20, ''),
      deg('CONTACT.tilt.f1', 'Hand tilt for 1st finger', -15, 20, ''),
      deg('CONTACT.tilt.flatGain', 'Hand tilt per flatness', -10, 20, ''),
      num('{LH}.flatPad.from', 'Flat pad: realised from flat', 0, 1, 0.01, 'flat-pad requests realised flatter (round 7)'),
      num('{LH}.flatPad.to', 'Flat pad: full at flat', 0, 1, 0.01, ''),
      deg('{LH}.flatPad.deg', 'Flat pad: extra flattening', 0, 40, ''),
      num('{LH}.flatPad.w', 'Flat pad: weight', 0, 3, 0.05, ''),
    ],
  },
  {
    id: 'thumb', name: 'Thumb', h: 'Thumb place behind the neck, its speed, and the cello thumb position.',
    items: [
      deg('{LH}.thumbPhi', 'Thumb around the neck', -90, 60, 'from the back centre towards the treble side'),
      num('{LH}.thumbAtFinger', 'Thumb opposite finger', 0.5, 4, 0.05, '1 = index, 2 = middle'),
      num('{LH}.thumbHigh.from', 'High pos thumb: from position', 3, 12, 0.5, '', { kinds: ['violin', 'viola'] }),
      deg('{LH}.thumbHigh.phi', 'High pos thumb: around neck', -60, 40, '', { kinds: ['violin', 'viola'] }),
      num('{LH}.thumbHigh.dy', 'High pos thumb: towards body', -0.03, 0.05, 0.001, '', { kinds: ['violin', 'viola'], ...MM }),
      num('{LH}.thumbHighSoft', 'High pos thumb: place weight', 50, 4000, 10, '1/m; lower = thumb freer in high positions', { kinds: ['violin', 'viola'] }),
      num('{LH}.thumbVLim', 'Thumb speed limit', 1, 30, 0.5, 'deg per frame per thumb joint', { kinds: ['violin', 'viola'], u: '°/f' }),
      num('{LH}.tpKy', 'Thumb pos: knuckles along', 0, 1, 0.01, 'share from the thumb to the middle of fingers 1-3', { kinds: ['cello'] }),
      mm('{LH}.tpKx', 'Thumb pos: knuckles to treble', -20, 40, '', { kinds: ['cello'] }),
      mm('{LH}.tpKn', 'Thumb pos: knuckle height', 10, 90, '', { kinds: ['cello'] }),
      deg('{LH}.tpRise', 'Thumb pos: hand rising', -10, 30, '', { kinds: ['cello'] }),
      deg('{LH}.tpLean', 'Thumb pos: hand lean', -10, 30, '', { kinds: ['cello'] }),
      num('{LH}.tpDome.h', 'Thumb pos: palm dome height', 0, 0.08, 0.001, '', { kinds: ['cello'], ...MM }),
      deg('{LH}.tpCurl.curl.pipFlex', 'Thumb pos: free finger arch', 0, 105, '', { kinds: ['cello'] }),
      num('{LH}.tpFollow', 'Thumb pos: hand follows forearm', 0, 1, 0.05, '', { kinds: ['cello'] }),
    ],
  },
  {
    id: 'vibrato', name: 'Vibrato', h: 'Measured vibrato (mocap reference) and its hand motion. Off = no vibrato.',
    toggle: true, off: { 'PP_MEASURED.{kind}.vib.cents': 0 },
    items: [
      num('PP_MEASURED.{kind}.vib.cents', 'Width', 0, 80, 0.5, 'measured extent', { u: 'cents' }),
      num('PP_MEASURED.{kind}.vib.rate', 'Rate', 2, 9, 0.05, '', { u: 'Hz' }),
      num('PP_MEASURED.{kind}.vib.onset', 'Onset delay', 0, 400, 5, '', { u: 'ms' }),
      sec('TIMING.vibMin', 'Min note length for vibrato', 0, 2000, ''),
      sec('TIMING.vibGate', 'Fade in / out', 0, 300, ''),
      num('{LH}.vibHand', 'Hand travel per stop travel', 0, 3, 0.05, ''),
    ],
  },
  {
    id: 'shifts', name: 'Shifts', h: 'Shift timing and style.',
    items: [
      sec('SHIFT.base', 'Shift duration', 50, 600, '+ per semitone below'),
      sec('SHIFT.perSemi', 'Extra per semitone', 0, 50, ''),
      sec('SHIFT.max', 'Max duration', 100, 800, ''),
      sec('SHIFT.porta', 'Portamento duration', 50, 800, ''),
      sec('SHIFT.minDur', 'Min duration', 10, 200, ''),
      num('SHIFT.share', 'Max share of the old note', 0.1, 1, 0.01, ''),
      sec('SHIFT.subst', 'Substitution time', 50, 400, ''),
      num('TIMING.shiftLighten', 'Bow lighter during a shift', 0.5, 1, 0.01, ''),
      num('COST.shift', 'Shift cost (fewer shifts)', 0, 4, 0.05, 'fingering choice'),
    ],
  },
  {
    id: 'bow', name: 'Bow', h: 'Bow speed, force, sounding point, lifts.',
    items: [
      num('BOW.{kind}.vLeg.0', 'Legato speed pp', 0.01, 0.5, 0.005, '', { u: 'm/s' }),
      num('BOW.{kind}.vLeg.1', 'Legato speed ff', 0.05, 1, 0.005, '', { u: 'm/s' }),
      num('BOW.{kind}.vDet.0', 'Détaché speed pp', 0.02, 0.8, 0.005, '', { u: 'm/s' }),
      num('BOW.{kind}.vDet.1', 'Détaché speed ff', 0.1, 1.5, 0.005, '', { u: 'm/s' }),
      num('BOW.{kind}.sp.0', 'Sounding point near bridge', 0, 0.3, 0.005, 'share of the vibrating length'),
      num('BOW.{kind}.sp.1', 'Sounding point towards board', 0, 0.4, 0.005, ''),
      num('BOW.{kind}.fCap', 'Force cap', 0.5, 15, 0.1, '', { u: 'N' }),
      mm('BOW.{kind}.lift', 'Lift height', 0, 60, ''),
      num('BOW.{kind}.tilt', 'Hair tilt', 0, 0.6, 0.01, 'stick towards the fingerboard', { u: 'rad' }),
      num('SPLIT.min', 'Split when stroke needs > hair share', 0.5, 1, 0.01, ''),
      num('SPLIT.slow', 'Split when bow slower than 1/x', 1, 4, 0.05, ''),
      sec('TIMING.land', 'Bow landing time', 20, 400, ''),
      sec('TIMING.changeWin', 'Bow change window', 0, 150, ''),
      sec('TIMING.bowAway', 'Bow away time', 20, 300, ''),
    ],
  },
  {
    id: 'pizz', name: 'Pizzicato', h: 'Pluck timing and place. Off = the bow hand ignores pizzicato (engine switch MOTION_NOPIZZ).',
    toggle: true, env: { MOTION_NOPIZZ: '1' },
    items: [
      num('PIZZ.sp.0', 'Pluck point soft', 0.05, 0.5, 0.005, 'share of the open string from the bridge'),
      num('PIZZ.sp.1', 'Pluck point loud', 0.05, 0.5, 0.005, ''),
      sec('TIMING.pizzIn', 'Into pizz hold', 50, 1000, ''),
      sec('TIMING.pizzOut', 'Back to bow hold', 50, 1000, ''),
      sec('TIMING.pluckApproach', 'Pluck approach', 20, 400, ''),
      sec('TIMING.pluckFollow', 'Pluck follow-through', 20, 400, ''),
      num('TIMING.pluckDepth.{kind}.1', 'Pull depth loud', 0, 0.012, 0.0001, '', MM),
    ],
  },
  {
    id: 'bowhold', name: 'Bow hold', h: 'Where each finger holds the stick (grip table, solved once per take: cello ~3 min, violin ~15 s to re-solve).',
    items: [...fingersPose('thumb', 'Thumb'), ...fingersPose('index', 'Index'), ...fingersPose('middle', 'Middle'), ...fingersPose('ring', 'Ring'), ...fingersPose('pinky', 'Pinky')],
  },
  {
    id: 'holds', name: 'Instrument hold', h: 'Cello / violin placement against the body (solved once per take).',
    items: [
      deg('CELLO_STYLE.lean', 'Cello lean from vertical', 10, 45, '', { kinds: ['cello'], once: true }),
      deg('CELLO_STYLE.side', 'Cello neck to the left', -10, 30, '', { kinds: ['cello'], once: true }),
      deg('CELLO_STYLE.turn', 'Cello turn', -25, 15, '', { kinds: ['cello'], once: true }),
      num('CELLO_STYLE.endpin', 'Endpin length prior', 0.05, 0.45, 0.005, '', { kinds: ['cello'], once: true, ...MM }),
      mm('CELLO_STYLE.chestGap', 'Chest to back gap', 0, 50, '', { kinds: ['cello'], once: true }),
      mm('CELLO_STYLE.headClear', 'Head clearance', 0, 50, '', { kinds: ['cello'], once: true }),
      deg('VIOLIN_STYLE.az', 'Scroll left of ahead', 20, 60, '', { kinds: ['violin', 'viola'], once: true }),
      deg('VIOLIN_STYLE.el', 'Scroll elevation', -10, 20, '', { kinds: ['violin', 'viola'], once: true }),
      deg('VIOLIN_STYLE.roll', 'Roll (E side lower)', 5, 40, '', { kinds: ['violin', 'viola'], once: true }),
      mm('VIOLIN_STYLE.collarGap', 'Collarbone gap', -5, 45, '', { kinds: ['violin', 'viola'], once: true }),
      mm('VIOLIN_STYLE.jawGap', 'Jaw into chin cup', -15, 10, '', { kinds: ['violin', 'viola'], once: true }),
      mm('VIOLIN_STYLE.buttonLat', 'End button left of midline', -20, 60, '', { kinds: ['violin', 'viola'], once: true }),
    ],
  },
  {
    id: 'posture', name: 'Posture', h: 'Rest / ready / play transitions.',
    items: [
      num('POSTURE.restMin', 'Rest position after silence of', 1, 30, 0.1, '', { u: 's' }),
      num('POSTURE.downDelay', 'Instrument down after', 0, 3, 0.05, '', { u: 's' }),
      num('POSTURE.downDur', 'Lowering takes', 0.3, 4, 0.05, '', { u: 's' }),
      num('POSTURE.upDur', 'Raising takes', 0.3, 4, 0.05, '', { u: 's' }),
      num('POSTURE.upLead', 'Up before the entry', 0.3, 4, 0.05, '', { u: 's' }),
      num('POSTURE.bowSet', 'Bow lands before entry', 0, 2, 0.05, '', { u: 's' }),
      num('POSTURE.liftMin', 'Lift bow for gaps over', 0, 2, 0.05, '', { u: 's' }),
    ],
  },
  {
    id: 'musical', name: 'Musical choices', h: 'Fingering choices (costs: higher = avoided) and dynamics.',
    items: [
      num('COST.open', 'Open string cost', -0.5, 2, 0.01, ''),
      num('COST.openLong', 'Open string on long note', 0, 4, 0.05, ''),
      num('COST.fourth', '4th finger cost', -0.5, 2, 0.01, ''),
      num('COST.posHigh', 'High position cost per pos', 0, 0.3, 0.005, ''),
      num('COST.shiftFast', 'Shift in fast notes', 0, 6, 0.05, ''),
      num('COST.cross', 'String crossing', 0, 2, 0.01, ''),
      num('COST.lyricCross', 'Crossing in lyrical line', 0, 3, 0.05, ''),
      num('COST.thumbBase', 'Thumb position cost', 0, 3, 0.05, '', { kinds: ['cello'] }),
      num('DYN.p', 'p', 0, 1, 0.01, ''),
      num('DYN.mf', 'mf', 0, 1, 0.01, ''),
      num('DYN.f', 'f', 0, 1, 0.01, ''),
    ],
  },
];

// Engine switches (environment variables the engine reads at call time). value = what "on" sets.
export const ENV = [
  { name: 'MOTION_NOLEAD', l: 'No bow lead', h: 'the bow arm does not lead the bow change (performer.js)' },
  { name: 'NOTILT', l: 'No hand tilt', h: 'ignore the brain’s hand tilt (lefthand.js)' },
  { name: 'MOTION_NOTPANT', l: 'No thumb-position anticipation', h: 'cello: the hand does not start early into thumb position' },
  { name: 'NOREFINE', l: 'No bow-hand refine', h: 'skip the bow hand’s refinement solve (faster, less accurate grip)' },
  { name: 'MOTION_CELLO_STATIC', l: 'Static cello', h: 'the cello does not rock with the chest' },
  { name: 'SEP_JOINT', l: 'Joint finger separation (exp.)', h: 'experimental: fewer crossings, more pops' },
  { name: 'CELLO_PINKY_DRAPE', l: 'Cello pinky drapes', h: 'cello bow pinky drapes instead of its explicit place', once: true },
];

// once-per-take solves depend only on these roots (+ the posture at frame 0): changing anything else reuses them
export const ONCE_ROOTS = ['GRIP', 'LIMITS', 'CELLO_STYLE', 'VIOLIN_STYLE', 'VIOLIN_STYLE_BY_BODY', 'POSTURE'];
export const BRAIN_ROOTS = Object.keys(ROOTS).filter((r) => ROOTS[r].side === 'brain');

// a params document (tools/musician/params/presets/<name>.json)
export const emptyParams = (name = 'untitled') => ({ version: SCHEMA_VERSION, name, note: '', global: { values: {}, layers: {}, env: {} }, players: {} });

// the effective overrides for one player: { values: {resolvedKey: value}, env: {NAME: '1'} } (global, then player, then layer offs)
export function effective(doc, player) {
  const kind = KIND_OF[player] || player;
  const g = doc?.global || {}, p = doc?.players?.[player] || {};
  const values = {}, env = {};
  for (const src of [g, p]) {
    for (const [k, v] of Object.entries(src.values || {})) values[resolveKey(k, kind)] = v;
    for (const [k, v] of Object.entries(src.env || {})) { if (v) env[k] = String(v); else delete env[k]; }
  }
  const layers = { ...(g.layers || {}), ...(p.layers || {}) };
  for (const L of LAYERS) {
    if (!L.toggle || layers[L.id] !== false) continue;
    for (const [k, v] of Object.entries(L.off || {})) values[resolveKey(k, kind)] = v;
    for (const [k, v] of Object.entries(L.env || {})) env[k] = v;
  }
  return { values, env, layers };
}

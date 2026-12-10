// Data for the live posture corrector (corrector.js): rigs (bone names, finger chains, body anchors, capsules) and
// instruments (markers, strings, bow). Nothing here is code: a new skeleton (e.g. a UE5 MetaHuman: spine_01..05,
// clavicle_l, hand_l, index_01_l, ...) is one more entry in RIGS; the solver only uses the logical names on the left.
//
// Rig space: the character's own frame in its bind pose (glTF: +x = the character's left, +y up, +z forward, metres).
// Anchors are found once per character on the skinned mesh in its bind pose: the vertices inside a box placed relative to
// a joint (lat = towards the character's left, +x; up; fwd), whose normal faces `nrm` (cos >= minDot), skinned mostly to
// `bones`; `pick` chooses the K best of them along a direction (or 'centre'); the anchor is their mean, skinned live.
// Capsules (for penetration and contacts) run between two joints; the radius is a low percentile of the distance of the
// vertices skinned to `bones` (an inner capsule: it can only under-state a penetration).

export const RIGS = {
  mixamo: {
    match: /^mixamorig/,                       // bone names of this rig start with this
    strip: /^mixamorig:?/,                     // removed before the lookup below
    bones: {
      hips: 'Hips', spine: 'Spine', spine1: 'Spine1', chest: 'Spine2', neck: 'Neck', head: 'Head', headTop: 'HeadTop_End',
      clavL: 'LeftShoulder', armL: 'LeftArm', foreL: 'LeftForeArm', handL: 'LeftHand',
      clavR: 'RightShoulder', armR: 'RightArm', foreR: 'RightForeArm', handR: 'RightHand',
      thighL: 'LeftUpLeg', kneeL: 'LeftLeg', footL: 'LeftFoot', toeL: 'LeftToeBase',
      thighR: 'RightUpLeg', kneeR: 'RightLeg', footR: 'RightFoot', toeR: 'RightToeBase',
      instrument: 'instrument', bow: 'bow',
    },
    // finger chains: three joints and the tip end (the tip end's position is the fingertip)
    fingers: {
      L: { thumb: ['LeftHandThumb1', 'LeftHandThumb2', 'LeftHandThumb3', 'LeftHandThumb4'], index: ['LeftHandIndex1', 'LeftHandIndex2', 'LeftHandIndex3', 'LeftHandIndex4'],
        middle: ['LeftHandMiddle1', 'LeftHandMiddle2', 'LeftHandMiddle3', 'LeftHandMiddle4'], ring: ['LeftHandRing1', 'LeftHandRing2', 'LeftHandRing3', 'LeftHandRing4'],
        pinky: ['LeftHandPinky1', 'LeftHandPinky2', 'LeftHandPinky3', 'LeftHandPinky4'] },
      R: { thumb: ['RightHandThumb1', 'RightHandThumb2', 'RightHandThumb3', 'RightHandThumb4'], index: ['RightHandIndex1', 'RightHandIndex2', 'RightHandIndex3', 'RightHandIndex4'],
        middle: ['RightHandMiddle1', 'RightHandMiddle2', 'RightHandMiddle3', 'RightHandMiddle4'], ring: ['RightHandRing1', 'RightHandRing2', 'RightHandRing3', 'RightHandRing4'],
        pinky: ['RightHandPinky1', 'RightHandPinky2', 'RightHandPinky3', 'RightHandPinky4'] },
    },
    anchors: {
      // underside of the left jaw, between its angle and the chin: where the chinrest goes
      jawL: { ref: 'head', lat: [0.025, 0.07], up: [-0.08, 0.06], fwd: [0.035, 0.13], nrm: [0.3, -1, 0.2], minDot: 0.45, bones: ['head', 'neck'], pick: 'centre', k: 8 },
      jawR: { ref: 'head', lat: [-0.07, -0.025], up: [-0.08, 0.06], fwd: [0.035, 0.13], nrm: [-0.3, -1, 0.2], minDot: 0.45, bones: ['head', 'neck'], pick: 'centre', k: 8 },
      chin: { ref: 'head', lat: [-0.02, 0.02], up: [-0.08, 0.06], fwd: [0.04, 0.2], nrm: [0, -0.5, 1], minDot: 0.3, bones: ['head', 'neck'], pick: 'fwd', k: 4 },
      // top of the left collarbone, beside the base of the neck: where the instrument's back rests
      clavL: { ref: 'neck', lat: [0.035, 0.085], up: [-0.09, 0.04], fwd: [0.02, 0.12], nrm: [0, 1, 0.45], minDot: 0.55, bones: ['chest', 'clavL', 'neck', 'spine1'], pick: 'centre', k: 10 },
      // the sternum: where the cello's upper back rests
      sternum: { ref: 'chest', lat: [-0.03, 0.03], up: [-0.08, 0.1], fwd: [0.0, 0.3], nrm: [0, 0.15, 1], minDot: 0.5, bones: ['chest', 'spine1', 'neck'], pick: 'fwd', k: 6 },
      // the inner (medial) side of each knee, a little above the joint: where the cello's lower bout is held
      kneeInL: { ref: 'kneeL', lat: [-0.14, 0.0], up: [-0.04, 0.14], fwd: [-0.08, 0.08], nrm: [-1, 0, 0], minDot: 0.3, bones: ['thighL', 'kneeL'], pick: '-lat', k: 6 },
      kneeInR: { ref: 'kneeR', lat: [0.0, 0.14], up: [-0.04, 0.14], fwd: [-0.08, 0.08], nrm: [1, 0, 0], minDot: 0.3, bones: ['thighR', 'kneeR'], pick: 'lat', k: 6 },
    },
    capsules: {
      neck: { a: 'neck', b: 'head', bones: ['neck'], pct: 0.25 },
      head: { a: 'head', b: 'headTop', bones: ['head'], pct: 0.2, shrinkB: 0.35 },
      chest: { a: 'spine1', b: 'neck', bones: ['chest', 'spine1'], pct: 0.15, shrinkB: 0.4 },
      clavL: { a: 'clavL', b: 'armL', bones: ['clavL'], pct: 0.3 },
      clavR: { a: 'clavR', b: 'armR', bones: ['clavR'], pct: 0.3 },
      upperArmL: { a: 'armL', b: 'foreL', bones: ['armL'], pct: 0.25 },
      upperArmR: { a: 'armR', b: 'foreR', bones: ['armR'], pct: 0.25 },
      foreArmL: { a: 'foreL', b: 'handL', bones: ['foreL'], pct: 0.25 },
      thighL: { a: 'thighL', b: 'kneeL', bones: ['thighL'], pct: 0.25 },
      thighR: { a: 'thighR', b: 'kneeR', bones: ['thighR'], pct: 0.25 },
    },
  },
  // UE5 MetaHuman body skeleton (T:/unreal/metahuman/body/*_mh_body.fbx). Finger chains start at the proximal phalanx (the
  // metacarpal, e.g. index_metacarpal_l, is their parent and stays at its pose); there are no tip bones: the engine takes the
  // fingertip from the skin (the farthest skinned vertex along the end phalanx). No head-top bone: the head capsule runs to the
  // head joint itself. The anchors and capsules are the Mixamo ones (they are relative to joints, in the character's own frame:
  // bring the skeleton into the glTF frame first, e.g. through Blender's glTF export, metres, facing +z) and the character needs
  // `instrument` / `bow` bones carrying the meshes (as the web GLBs). Not exercised natively yet: Unreal's MetaHuman reads the
  // procedural result through tools/unreal/metahuman/bl_retarget.py (docs/UNREAL.md, "Procedural bake").
  metahuman: {
    match: /^(pelvis|spine_0[1-5]|clavicle_[lr]|hand_[lr])$/,
    strip: /^$/,
    bones: {
      hips: 'pelvis', spine: 'spine_02', spine1: 'spine_03', chest: 'spine_05', neck: 'neck_01', head: 'head', headTop: 'head',
      clavL: 'clavicle_l', armL: 'upperarm_l', foreL: 'lowerarm_l', handL: 'hand_l',
      clavR: 'clavicle_r', armR: 'upperarm_r', foreR: 'lowerarm_r', handR: 'hand_r',
      thighL: 'thigh_l', kneeL: 'calf_l', footL: 'foot_l', toeL: 'ball_l',
      thighR: 'thigh_r', kneeR: 'calf_r', footR: 'foot_r', toeR: 'ball_r',
      instrument: 'instrument', bow: 'bow',
    },
    fingers: Object.fromEntries(['l', 'r'].map((sd) => [sd.toUpperCase(), Object.fromEntries(['thumb', 'index', 'middle', 'ring', 'pinky'].map((f) => [f, [1, 2, 3].map((k) => `${f}_0${k}_${sd}`)]))])),
    get anchors() { return RIGS.mixamo.anchors; },
    get capsules() { return { ...RIGS.mixamo.capsules, head: { a: 'neck', b: 'head', bones: ['head'], pct: 0.2 } }; },
  },
};

// Instruments, in the mesh's own space (Blender Z-up coordinates, as measured by tools/train3d/quartet3d_dump.py into
// T:/dt-work/quartet3d/data/instruments.json: x across, +x = treble side; y along the body from the bottom end (violin,
// viola) or the endpin tip (cello); z up through the top plate). corrector.js turns them into glTF mesh space (x, z, -y).
// Strings (mm): spacing at nut and bridge, bridge and fingerboard radius, from tools/train3d/chars/instr_common.py.
export const INSTRUMENTS = {
  violin: {
    markers: { bridge_top: [0, 0.16377, 0.05938], chin: [-0.046, 0.042, 0.02788], grip_neck: [0, 0.44, 0.00977], nut: [0, 0.485, 0.01597],
      scroll: [0, 0.5727, -0.02623], shoulder: [0.01, 0.045, -0.03172], body_center: [0, 0.1775, 0], end: [0, 0, 0] },
    strings: { nutSp: 5.5, bridgeSp: 11.3, bridgeR: 42, fbR: 42, fbLen: 270, names: ['G', 'D', 'A', 'E'] },
    bow: { hairFrog: [0, -0.006, -0.02083], hairTip: [0, 0.66002, -0.02069], tip: [0, 0.68202, -0.018], stickZ: 0.0015, screw: 0.075 },
    // tilt of the bow about the strings (deg) for each single string, lowest first (frog on the treble side);
    // measured (EEP quartet, reference.json): G 29, D 8, A 9, E 27 deg from the instrument's plane
    tilt: [-29, -8, 9, 27],
  },
  viola: {
    markers: { bridge_top: [0, 0.19017, 0.06669], chin: [-0.05313, 0.04851, 0.03465], grip_neck: [0, 0.50817, 0.00591], nut: [0, 0.56014, 0.00996],
      scroll: [0, 0.65333, -0.03189], shoulder: [0.01155, 0.05197, -0.03761], body_center: [0, 0.205, 0], end: [0, 0, 0] },
    strings: { nutSp: 6.35, bridgeSp: 13.05, bridgeR: 48.5, fbR: 48.5, fbLen: 312, names: ['C', 'G', 'D', 'A'] },
    bow: { hairFrog: [0, -0.006, -0.02182], hairTip: [0, 0.65382, -0.02163], tip: [0, 0.67582, -0.019], stickZ: 0.0015, screw: 0.078 },
    tilt: [-27, -4, 10, 21],                // measured (EEP quartet viola): C 27, G 4, D 10, A 21 deg
  },
  cello: {
    markers: { bridge_top: [0, 0.682, 0.17811], chest: [0, 1.043, -0.07081], grip_neck: [0, 1.2673, 0.05054], nut: [0, 1.363, 0.05384],
      scroll: [0, 1.5184, -0.03022], knee_a: [-0.22187, 0.5545, 0], knee_b: [0.22187, 0.5545, 0], body_center: [0, 0.7055, 0], end: [0, 0, 0] },
    strings: { nutSp: 7.3, bridgeSp: 16.0, bridgeR: 68, fbR: 65, fbLen: 580, names: ['C', 'G', 'D', 'A'] },
    bow: { hairFrog: [0, -0.006, -0.02381], hairTip: [0, 0.62044, -0.02352], tip: [0, 0.64244, -0.021], stickZ: 0.0015, screw: 0.084 },
    // frog on the bass side for the cello (the bow comes from the player's right, the C string is on the right)
    tilt: [24, 8, -8, -24],
  },
};

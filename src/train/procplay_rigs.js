// Data for the procedural playing engine (procplay.js). Nothing here is code.
//
// The skeleton data (bone names, finger chains, skin anchors, capsules) and the instruments (markers, strings, bow) are
// shared with the live corrector: RIGS and INSTRUMENTS in corrector_rigs.js (one more RIGS entry is a new skeleton, e.g.
// an Unreal MetaHuman). What is here is how each KIND of instrument is played: the hold (instrument against the body,
// head on the chinrest), the left hand's frame and finger pattern, vibrato, bow geometry, the resting bow. Angles in
// degrees, lengths in metres at character size. The numbers of the holds are the ones tuned for the live corrector
// (docs/TRAIN.md, "Live corrector"), so both modes hold the instruments the same way.
//
// Frames: the character's own (glTF): +x = the character's left, +y up, +z forward. "Chest frame" = that frame carried by
// the chest bone (Spine2) from the bind pose.
export { RIGS, INSTRUMENTS } from './corrector_rigs.js';

export const PP_KINDS = {
  violin: {
    group: 'chin',
    // instrument from the chest frame (azimuth left of forward, elevation, roll with the top towards the bow arm), back on
    // the left collarbone, end button against the neck; head turned / nodded / tilted onto the chinrest
    hold: { instAz: 42, instEl: 6, instRoll: 32, headTurn: 36, headNod: 14, headTilt: 10, headClose: 25, chinGap: 0.0, endGap: 0.004,
      shoulderHeight: 0, chinSlide: 0.03, shoulderLift: 0.035, shoulderDrop: 0.05 },
    // left hand: positions are the semitone of the first finger; fingers 1..4 on these semitones above it
    lh: { pitch: 24, lean: 14, semis: [0, 2, 3, 5], posGrid: [0, 1.5, 3, 4.5, 6, 7.5, 9], hover: 0.009, thumb: 0.5, mcpOut: 0.009, mcpUp: -0.006 },
    vib: { rate: 5.9, width: 0.0024 },
    bow: { stickTilt: 12, soundPoint: 0.4 },
    // measured joint leads before the bow change, ms (mocap reference): hand (knuckles) vs frog, wrist joint ~ elbow
    // reversal, elbow height at string crossings
    lead: { hand: 6, wrist: 14, cross: 17 },
    // elbow of the left arm: under the instrument (body centre, down from its top) ; of the bow arm (see procplay.js)
    elbowL: { under: 0.3, left: 0, down: -0.3 },
    // the resting bow: frog over the right thigh (share of the way hip -> knee, up, out), tip up, a little forward / out
    rest: { along: 0.72, up: 0.07, out: -0.02, axis: [-0.12, 1, 0.2] },
  },
  viola: {
    group: 'chin',
    hold: { instAz: 40, instEl: 4, instRoll: 30, headTurn: 36, headNod: 14, headTilt: 10, headClose: 25, chinGap: 0.0, endGap: 0.004,
      shoulderHeight: 0, chinSlide: 0.03, shoulderLift: 0.035, shoulderDrop: 0.05 },
    lh: { pitch: 24, lean: 14, semis: [0, 2, 3, 5], posGrid: [0, 1.5, 3, 4.5, 6, 7.5, 9], hover: 0.009, thumb: 0.5, mcpOut: 0.009, mcpUp: -0.006 },
    vib: { rate: 5.6, width: 0.0028 },
    bow: { stickTilt: 12, soundPoint: 0.4 },
    lead: { hand: 6, wrist: 14, cross: 17 },
    elbowL: { under: 0.3, left: 0, down: -0.3 },
    rest: { along: 0.72, up: 0.07, out: -0.02, axis: [-0.12, 1, 0.2] },
  },
  cello: {
    group: 'cello',
    // endpin on the floor between the knees, the back on the sternum `chestX` towards the bass side, top facing away
    hold: { endpinX: 0, chestX: -0.07, celloRoll: 0, kneeGap: 0.01, feetApart: 0.85 },
    lh: { pitch: 6, lean: 34, semis: [0, 1, 2, 3], posGrid: [0, 1, 2, 3, 4, 5, 7, 9], hover: 0.012, thumb: 0.5, knuckleX: 0.012, knuckleY: 0.024 },
    vib: { rate: 5.2, width: 0.0045 },
    bow: { stickTilt: 8, soundPoint: 0.4 },
    lead: { hand: 25, wrist: 55, cross: 71 },
    elbowL: { out: 1, down: -0.25, back: -0.2 },
    rest: { along: 0.8, up: 0.06, out: -0.06, axis: [-0.2, 1, 0.3] },
  },
};

// per-player adjustments (merged over the kind's values): violin_right turns his violin a little further left so the tip
// of his bow clears the viola player's head in front of him (as desk partners do)
export const PP_PLAYERS = {
  violin_right: { hold: { instAz: 46 } },
  // violin_left holds his violin flatter (32 deg): at 42 his bow hand needs the wrist at 1.02-1.14 x the arm's length in the upper
  // half, where his strokes lie (the second violin plays the same passage there too, so the captured region is consistent)
  violin_left: { hold: { instAz: 32 } },
};

// bow hold contacts on the stick: [along (towards the tip +), far side (+), down (towards the palm +)] metres from the
// thumb's place at the frog (same as the corrector's)
export const HOLD_SPEC = {
  thumb: [-0.004, -0.008, 0.007], middle: [0.003, 0.011, 0.001], ring: [-0.013, 0.011, -0.002], index: [0.036, 0.004, -0.009], pinky: [-0.034, -0.002, -0.011],
};
export const HOLD = { slant: 32, pronate: 14, knuckle: 0.03, knuckleMin: 0.015, curl: 0.55 };

// Measured from real motion capture of professional players (T:/dt-work/mocap_ref/reference.json, REPORT.md; datasets: MTG-UPF
// EEP string quartet (Beethoven, bow tracking 240 Hz, internal non-commercial use: only these summary numbers are used),
// Campo et al. 2023 violin AR (CC BY), Scheiblauer et al. cello bow changes (CC BY), Bishop et al. quartet body (CC BY)).
//   profile.short / profile.sustained: bow speed over a stroke (|v| / mean speed, 51 points over normalised time) for strokes
//     0.15-0.5 s and >= 0.5 s; the engine blends them by stroke duration
//   vibEnv: vibrato extent over a note (41 points, notes >= 0.6 s, / the note's median)
//   vib: rate Hz, extent cents peak-to-peak, onset ms (medians), share of notes with vibrato by note length (0.3-0.5, 0.5-1,
//     > 1 s), within-note rate / extent coefficients of variation, between-note rate SD (Hz)
//   cross: string crossing 10-90 % duration (ms) and its midpoint relative to the bow change (ms, - = before)
//   head: head sway SD horizontal / vertical (mm) and the 1-3 Hz nodding (mm rms), for the checks
export const PP_MEASURED = {"violin":{"profile":{"short":[0.027,0.147,0.289,0.427,0.556,0.674,0.781,0.877,0.965,1.044,1.115,1.177,1.231,1.278,1.317,1.35,1.377,1.398,1.414,1.424,1.429,1.43,1.426,1.418,1.406,1.391,1.373,1.352,1.329,1.304,1.278,1.25,1.22,1.188,1.154,1.12,1.085,1.049,1.012,0.975,0.935,0.892,0.842,0.784,0.715,0.632,0.534,0.42,0.29,0.149,0.028],"sustained":[0.032,0.545,0.796,0.918,0.997,1.046,1.08,1.133,1.207,1.26,1.278,1.263,1.247,1.237,1.201,1.184,1.168,1.158,1.157,1.157,1.163,1.149,1.142,1.152,1.127,1.097,1.073,1.063,1.05,1.041,1.028,1.015,0.991,0.972,0.962,0.964,0.966,0.954,0.945,0.975,1.005,1.01,1.023,1.054,1.101,1.162,1.24,1.262,1.191,0.862,0.037]},"vibEnv":[0.506,0.706,0.811,0.869,0.917,0.954,0.981,1.01,1.033,1.061,1.075,1.089,1.104,1.114,1.123,1.127,1.135,1.145,1.148,1.144,1.136,1.12,1.106,1.089,1.07,1.052,1.029,1.004,0.971,0.932,0.887,0.839,0.794,0.752,0.713,0.684,0.66,0.635,0.589,0.52,0.476],"vib":{"rate":5.66,"cents":35,"onset":30,"share":[0.474,0.672,0.709],"rateCv":0.11,"extentCv":0.258,"rateSd":0.762},"cross":{"t1090":204.2,"mid":-21.4},"head":{"sdH":54.66,"sdV":10.57,"nod13":3.09}},"viola":{"profile":{"short":[0.023,0.12,0.238,0.355,0.466,0.569,0.663,0.749,0.826,0.898,0.968,1.036,1.103,1.168,1.229,1.286,1.338,1.384,1.424,1.458,1.485,1.506,1.52,1.527,1.526,1.519,1.505,1.486,1.462,1.435,1.407,1.375,1.34,1.302,1.259,1.214,1.165,1.115,1.061,1.004,0.945,0.882,0.815,0.744,0.665,0.578,0.482,0.375,0.257,0.131,0.026],"sustained":[0.034,0.613,0.853,0.942,0.984,1.016,1.044,1.08,1.12,1.151,1.157,1.147,1.134,1.122,1.119,1.119,1.105,1.085,1.072,1.065,1.074,1.084,1.093,1.105,1.098,1.058,1.017,1.002,1.005,1.021,1.037,1.043,1.047,1.046,1.046,1.046,1.028,1.005,0.989,0.99,1,1.033,1.103,1.153,1.166,1.164,1.137,1.131,1.043,0.739,0.033]},"vibEnv":[0.302,0.36,0.416,0.456,0.487,0.529,0.578,0.624,0.667,0.715,0.764,0.825,0.88,0.927,0.968,1.003,1.031,1.061,1.095,1.135,1.175,1.211,1.242,1.265,1.276,1.272,1.257,1.231,1.192,1.146,1.096,1.046,1.008,0.96,0.895,0.824,0.748,0.665,0.569,0.458,0.348],"vib":{"rate":6.01,"cents":26.7,"onset":95,"share":[0.251,0.575,0.444],"rateCv":0.105,"extentCv":0.27,"rateSd":0.738},"cross":{"t1090":233.3,"mid":-22.1},"head":{"sdH":92.32,"sdV":13.47,"nod13":2.38}},"cello":{"profile":{"short":[0.02,0.102,0.194,0.278,0.361,0.452,0.552,0.658,0.768,0.878,0.985,1.089,1.188,1.282,1.369,1.448,1.516,1.571,1.613,1.64,1.656,1.659,1.653,1.639,1.616,1.587,1.552,1.51,1.463,1.414,1.363,1.311,1.258,1.205,1.149,1.093,1.036,0.98,0.924,0.87,0.814,0.757,0.697,0.633,0.565,0.491,0.411,0.321,0.221,0.112,0.021],"sustained":[0.022,0.418,0.595,0.735,0.847,0.94,1.028,1.088,1.13,1.167,1.184,1.188,1.187,1.183,1.175,1.171,1.172,1.175,1.176,1.171,1.172,1.168,1.155,1.154,1.149,1.14,1.131,1.121,1.119,1.128,1.131,1.13,1.125,1.123,1.119,1.118,1.113,1.102,1.1,1.134,1.172,1.19,1.173,1.135,1.08,1.046,1.082,0.967,0.766,0.451,0.021]},"vibEnv":[0.223,0.329,0.432,0.525,0.614,0.699,0.782,0.858,0.923,0.974,1.017,1.054,1.084,1.108,1.123,1.138,1.152,1.163,1.167,1.164,1.155,1.144,1.13,1.119,1.106,1.086,1.055,1.012,0.959,0.902,0.846,0.789,0.725,0.653,0.584,0.52,0.462,0.408,0.348,0.277,0.227],"vib":{"rate":5.52,"cents":21,"onset":70,"share":[0.17,0.462,0.553],"rateCv":0.058,"extentCv":0.167,"rateSd":0.285},"cross":{"t1090":270.8,"mid":-46.1},"head":{"sdH":50.05,"sdV":9.81,"nod13":2.97}}};

// the bow hold per kind of bow (over HOLD): the cello's is flatter (less slant and pronation, knuckles lower, the fingers
// draped deeper over the stick); stickR = the stick's radius at the frog (m)
export const HOLD_KIND = {
  // knuckles ~4.5 cm above the stick: anatomical fingers (8-10 cm) drape over it from there (the rigs' fingers were re-jointed
  // to real length, tools/train3d/arm_lengthen.py)
  violin: { stickR: 0.0042, knuckle: 0.052, knuckleMin: 0.028, slant: 42 },
  viola: { stickR: 0.0044, knuckle: 0.045, knuckleMin: 0.025 },
  cello: { stickR: 0.0049, slant: 22, pronate: 6, knuckle: 0.034, knuckleMin: 0.018, deep: 1.3 },
};
// left hand on the strings: string height above the fingerboard (action) at the nut and at the end of the fingerboard and
// the string's radius (m): a stopping pad presses the string down to the fingerboard
export const LH_HAND = {
  violin: { actionNut: 0.0005, actionEnd: 0.0035, strR: 0.00035 },
  viola: { actionNut: 0.0006, actionEnd: 0.004, strR: 0.0004 },
  cello: { actionNut: 0.0008, actionEnd: 0.0055, strR: 0.0006 },
};

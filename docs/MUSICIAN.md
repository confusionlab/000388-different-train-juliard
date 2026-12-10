# The musician engine (MetaHuman-first procedural playing)

Goal (user, 2026-12-10): hand animation that a real cellist / violinist would accept. Nothing is keyframed or played back:
the engine is given NOTES and plays them the way a musician would.

* **Real strings.** Every string is real geometry with a known path (nut -> bridge), so every stop of every note has an exact
  3D place.
* **Left hand.** Given a note, the musician engine picks the string, position, finger, shifts, extensions and (cello) thumb
  position. The hand frame, thumb and every finger then go where a trained player's would. Fingers that are not stopping
  hover, rest, prepare or stay down idiomatically. Transitions (shifts, guide fingers, string crossings, vibrato) are
  musical.
* **Bow.** The bow is placed by physics: the hair touches the string at the sounding point, square to the string, and the
  contact point moves along the hair with the stroke. Bow speed, force and sounding point follow the music (dynamics,
  articulation, bow distribution, crossings, lifts, retakes). The bow hand holds the stick the way a real player does, with
  finger and wrist flexibility at the frog and tip and at bow changes.
* **Posture.** The cello hand always stays on the neck. The violin and viola can be put down in long rests (rest position)
  and brought back up to playing position with smooth, natural transitions.
* **Primary rig: MetaHuman** (the cellist `MHC_cellist` in `DifferentTrains_MH`). The other characters follow later. The
  web is frozen (AGENTS.md); `src/train/procplay*.js` is left alone unless the Unreal output needs a change there.

## Layers and contracts

```
score.json ──(1) brain: plan.js──> plan.json (every note resolved: string, finger, position, shift, bow direction / segment, ...)
plan.json ──(2) tracks.js──> MusicianState(t)    continuous, a pure function of time (rig-free, instrument-free)
MusicianState(t) + instrument spec + body base pose(t) + MetaHuman skeleton ──(3) motion/*──> bone locals + prop transforms per frame
frames ──(4) Unreal: anim JSON -> AnimSequence; instrument and bow actors with transform tracks; demo map + cameras + renders
```

Everything in (1)-(3) is pure JavaScript (ES modules, runnable in Node with no browser: `node tools/musician/bake.mjs ...`),
deterministic, JSON in / JSON out. Units: metres, seconds, radians in data (degrees only in human-facing parameters).

### Code and work locations

| what | where | owner |
|---|---|---|
| instrument and bow specs (generated, committed) | `tools/musician/instruments/<kind>.json`, `<kind>_bow.json` | instrument agent |
| instrument build (Blender, real strings) | `tools/musician/instruments/*.py` | instrument agent |
| brain: fingering, bowing, posture planning; demo scores | `src/musician/plan/*.js`, `tools/musician/scores/*.json` | brain agent |
| continuous state | `src/musician/tracks.js` | brain agent |
| MetaHuman kinematics (hands, arms, bow, instrument hold) | `src/musician/motion/*.js` | motion agent |
| bake to MetaHuman anim JSON + props JSON | `tools/musician/bake.mjs` | motion agent |
| Unreal demo stage, import, renders | `tools/musician/unreal/*.py` (+ `tools/unreal/metahuman/mh.ps1` to run them) | Unreal agent |
| work files (exports, bakes, renders, logs) | `T:\unreal\musician\<agent>\...` | each agent its own sub-folder |
| shared status, slot claims, hand-offs | `T:\unreal\musician\PROGRESS.md` | everyone (append only) |

### Instrument frame (IF) and spec (`tools/musician/instruments/<kind>.json`)

Right-handed, metres, at real instrument size (the scale against the scene's mesh is in `mesh_to_if`).
* origin: on the string plane at the bridge, midway between the two middle strings' bridge notches;
* +y: along the strings towards the nut / scroll (the centre line);
* +z: out of the top plate (strings are above the fingerboard at +z);
* +x = y × z: across the strings. Strings are listed from lowest to highest; which side is +x is recorded in the file
  (`treble_side`).

```jsonc
{
  "kind": "cello", "version": 1, "treble_side": "+x" | "-x",
  "mesh": "<source GLB>", "mesh_to_if": [16 numbers, column-major 4x4: mesh local -> IF],
  "unreal": { "static_mesh": "/Game/...", "mesh_to_if": [...] },          // the mesh actually used in Unreal, with its strings
  "strings": [ { "name": "C", "midi": 36, "nut": [x,y,z], "bridge": [x,y,z], "tailpiece": [x,y,z], "peg": [x,y,z],
                 "radius": 0.00085, "vibrating_length": 0.69 } , ... ],
  "fingerboard": { "nut_y": ..., "end_y": ..., "width_nut": ..., "width_end": ..., "radius_across": ...,       // surface model
                   "surface": [[y, z_centre], ...] },                                                          // centre line samples
  "bridge": { "arc": [[x, z], ...] },              // bridge top: the string levels for the bow
  "neck": { "back_profile": [[y, depth, width], ...], "heel_y": ..., "thumb_rest": "..." },  // for thumb placement
  "body": { "upper_bout_y": ..., "c_bout_y": ..., "endpin": [x,y,z], "chinrest": [x,y,z], "end_button": [x,y,z],
            "collarbone_contact": [x,y,z] },
  "positions_reference": { ... }                   // optional, e.g. y of each semitone on each string, for checks
}
```

Bow (`<kind>_bow.json`), bow frame (BF): origin = where the hair leaves the frog (hair start), +x along the hair towards the
tip, +z from the hair to the stick, +y = z × x. Fields: `hair_length`, `hair_width`, `hair_start`, `hair_end` (the ribbon's
centre line, with its sag if any), `stick` (centre line samples `[x, z, radius]`), `frog` (thumb notch point, ferrule, the
pinky and index places), `balance_x`, `mass`, `mesh_to_bf`, `unreal`.

### MusicianState(t) (from `tracks.js`, the brain → motion seam)

```jsonc
{
  "t": 1.234,
  "posture": { "mode": "play" | "rest" | "ready", "blend": 0..1 },      // violin/viola: 0 = rest position, 1 = playing; cello: ready/play
  "left": {
    "string": 2.0,                     // the string the hand is set over (continuous during crossings; 0 = lowest)
    "pos": 3.0,                        // hand position: semitones of finger 1's base place above the open string (continuous during shifts)
    "shift": { "active": bool, "progress": 0..1, "guide": 1..4 | null, "kind": "guide" | "portamento" | "open" | "silent" },
    "thumb": { "mode": "neck" | "thumbpos" | "off", "stop": null | { "string": i, "semis": n }, "slide": 0..1 },
    "fingers": [ // 1..4 (index..pinky); thumb separately above
      { "string": i, "semis": n,          // the stop this finger is placed for (semitones above the open string; fractional = in tune)
        "down": 0..1,                    // 1 = pressing the string to the board, 0 = fully lifted
        "hover": metres,                 // height above the string when lifted
        "role": "stop" | "keep" | "prep" | "free" | "guide" }
    ],
    "vibrato": { "cents": c, "phase": rad, "finger": 1..4 | null },
    "extension": { "kind": "none" | "forward" | "backward", "amount": semitones }
  },
  "bow": {
    "u": 0..1,                          // contact point along the hair, frog 0 .. tip 1
    "vel": m/s,                         // signed bow speed along the hair (+ = up-bow ... the sign convention is in tracks.js)
    "level": 1.5,                       // string level (0 = lowest string, 0.5 = double stop of strings 0 and 1)
    "sound_point": 0..1,                // distance from the bridge as a share of the vibrating length (0.05 near bridge .. 0.3 sul tasto)
    "force": newtons,                   // contact force (0 when off the string)
    "contact": 0..1,                    // 1 = hair on the string, 0 = lifted
    "lift": metres,                     // height above the string when lifted
    "tilt": rad,                        // hair tilt (stick towards the fingerboard +)
    "skew": rad,                        // deviation from square to the string, + = tip towards the fingerboard
    "phase": "stroke" | "change" | "lift" | "retake" | "rest"
  },
  "dyn": 0..1, "note": { "midi": m, "index": i } | null
}
```

The brain decides WHAT the musician does and WHEN (all timing and anticipation lives here). The motion layer decides HOW the
body realises it (geometry, IK, contacts, collisions). No musical decisions in motion, no geometry in the brain beyond
string lengths and semitone distances from the spec.

### MetaHuman output

The same format as `T:\unreal\metahuman\anim\cellist_body_anim.json` (UE local bone transforms per frame, cm, quaternion xyzw;
see `tools/unreal/metahuman/bl_retarget.py` and `ue_anim.py`), plus `props.json`: per frame the instrument and bow world
transforms (cm, Unreal axes), and optionally per-string vibration amplitude for a string shader.

### Score input (demo now, the real score later)

`tools/musician/scores/<name>.json`:
`{ "tempo": bpm, "players": { "<name>": { "instrument": "cello" | "violin" | "viola", "notes": [ { "t0": s, "t1": s, "midi": m,
"dyn": "pp".."ff" | 0..1, "artic": "detache" | "legato" | "staccato" | "spiccato" | "martele" | "accent" | "tenuto",
"slur": id | null, "bow": "down" | "up" | null, "finger": 0..4 | null, "string": name | null, "double": [midi...] } ] } } }`.
`tools/train3d/score_notes.py` (MusicXML / MIDI) will be extended to write this once the user sends the score.

## Quality bar

The stop of the sounding finger is within 1 mm of the note's place on the actual string geometry. The pad presses the string
to the board, with no skin through strings or board. The hair touches the string (0 to 1 mm, no gap, no penetration) at the
planned sounding point, square to the string within the planned skew. There are no finger pops (< 15 deg/frame outside fast
drops). A cellist and a violinist reviewing the close-ups find nothing unnatural: thumb placement, hand frame, finger curvature,
lifted-finger behaviour, shifts, vibrato, bow hold, wrist and finger flexibility, elbow levels, bow distribution, crossings.

## Status

See `T:\unreal\musician\PROGRESS.md`.

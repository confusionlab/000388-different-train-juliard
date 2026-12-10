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
| real score import (MusicXML / MIDI -> score JSON), its tests | `tools/musician/score_import.py`, `tools/musician/scores/test/` | brain agent |
| review audio (synth from the state), its check | `src/musician/synth.js`, `tools/musician/render_audio.mjs`, `tools/musician/check_audio.py` | brain agent |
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
  (`treble_side`; "+x" for all three: see "Instruments" below, which also lists the fields added to this format).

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
    "shift": { "active": bool, "progress": 0..1, "guide": 1..4 | null, "kind": "guide" | "portamento" | "open" | "silent" | "subst" | "jump" },
    "thumb": { "mode": "neck" | "thumbpos" | "off", "stop": null | { "string": i, "semis": n }, "slide": 0..1 },
    "fingers": [ // 1..4 (index..pinky); thumb separately above
      { "string": i, "semis": n,          // the stop this finger is placed for (semitones above the open string; fractional = in tune)
        "down": 0..1,                    // 1 = pressing the string to the board, 0 = fully lifted
        "hover": metres,                 // height above the string when lifted
        "role": "stop" | "keep" | "prep" | "free" | "guide" | "trill",
        "touch": 0..1,                   // 1 = the pad only touches the string surface (harmonic), not pressed to the board
        "contact": { "flat": 0..1, "lean": -1..1, "slant": -1..1, "approach": deg } }   // round 3: how the finger meets the string (below)
    ],
    "tilt": deg,                       // round 3: hand frame roll on top of the motion's own frame (+ towards the 4th finger)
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
    "phase": "stroke" | "change" | "lift" | "retake" | "rest" | "pizz"
  },
  "right": {                            // round 2: the bow hand's mode (pizzicato)
    "mode": "bow" | "pizz", "blend": 0..1, // 0 = normal bow hold, 1 = pizz hold (bow held by the other fingers against the palm)
    "pluck": null | {                   // non-null while blend > 0
      "finger": 1 | 2,                  // index, or middle (alternating in quick runs)
      "string": 1.0,                    // the plucked string level (continuous between plucks; chords: the middle, see span)
      "span": 0 | 1 | 2,                // strings of a plucked chord (strummed low -> high)
      "sound_point": 0..1,              // pluck point, distance from the bridge as a share of the open string (~0.18-0.26)
      "reach": 0..1,                    // 0 = finger back at the bow hold, 1 = touching the string at the pluck point
      "pull": 0..1,                     // sideways pull of the string; 1 at the release (= the note onset), then back to 0
      "depth": metres,                  // the pull's sideways displacement at 1 (1.5-7 mm by dynamic and instrument)
      "phase": "hold" | "approach" | "pull" | "follow" | "hover", "note": i | null,
      "anchor": "board_corner" | "none" } // violin / viola: thumb braced on the corner of the fingerboard; cello: no anchor
  },
  "dyn": 0..1, "note": { "midi": m, "index": i } | null,
  "trill": null | { "finger": 1..4, "upper": midi }   // round 2: a trill is sounding
}
```

Field details and sign conventions: "The brain", "Contract details" below.

The brain decides WHAT the musician does and WHEN (all timing and anticipation lives here). The motion layer decides HOW the
body realises it (geometry, IK, contacts, collisions). No musical decisions in motion, no geometry in the brain beyond
string lengths and semitone distances from the spec.

### MetaHuman output

The same format as `T:\unreal\metahuman\anim\cellist_body_anim.json` (UE local bone transforms per frame, cm, quaternion xyzw;
see `tools/unreal/metahuman/bl_retarget.py` and `ue_anim.py`), plus `props.json`: per frame the instrument and bow world
transforms (cm, Unreal axes), and optionally per-string vibration amplitude for a string shader.

`props.json` in detail (what the hands lab reads; added 10 Dec by the Unreal agent, announced in PROGRESS.md):

```jsonc
{
  "fps": 30, "frames": N,                       // frame i = frame i of the anim JSON (same clock, same first frame)
  "player": "cellist",                          // optional: /Game/DT/Players/<player>/MI_* materials are reused for interim meshes
  "props": {
    "instrument": { "static_mesh": "/Game/Musician/Instruments/...",     // the asset the actor shows (its pivot = the asset origin)
                    "p": [[x, y, z], ...],      // per frame: the actor's location, cm
                    "q": [[x, y, z, w], ...],   // per frame: the actor's rotation, Unreal quaternion (same convention as the anim JSON)
                    "mesh": { "fbx": "...", "ue_bounds_cm": [[min], [max]] } },   // optional: imported if the asset is missing; bounds checked
    "bow": { ... }
  },
  // both in the MetaHuman's COMPONENT space (the character actor at the origin, no rotation), Unreal axes (x forward, y right, z up)
  "markers": { "instrument": { "bridge_top": [..], "nut": [..] }, "bow": { "hair_frog": [..], "hair_tip": [..] } },  // optional, prop-local cm
  "checks": [ { "frame": f, "component": { "index_03_l": [x, y, z], ... } } ],   // optional: bone positions the bake expects at frame f
  "audio": "<wav>",                             // optional: t = 0 at frame 0, muxed into the review clips
  "strings": {                                  // optional (instrument spec v2): the string shader per frame, see "String vibration"
    "C": { "amp": [m, ...], "stop": [StopF, ...], "press": [m, ...] }, ...      // keys = spec strings[].name; arrays of `frames`
  }
}
```

### Score input (demo now, the real score later)

`tools/musician/scores/<name>.json` (and imported scores, below):
`{ "tempo": bpm, "meter": [n, d], "players": { "<name>": { "instrument": "cello" | "violin" | "viola", "notes": [ { "t0": s, "t1": s, "midi": m,
"dyn": "pp".."ff" | 0..1, "artic": "detache" | "legato" | "staccato" | "spiccato" | "sautille" | "martele" | "accent" | "tenuto" | "marcato" | "portato",
"slur": id | null, "bow": "down" | "up" | null, "finger": 0..4 | null, "string": name | null, "double": [midi...] } ] } } }`.

Round 2 adds (all optional, written by the importer): `dynEnd` (the dynamic at the end of the note: a hairpin inside it),
`accent` (an accent on top of another articulation; sf / sfz), `attack: "fp"`, `pizz: true | "snap"`, `harmonic: { kind:
"natural" | "artificial", touch, partial, base }` (`midi` is the sounding pitch), `trill: { upper: midi }`, `tremolo: true`
(one of the repeated strokes of a bowed tremolo), `sp: "pont" | "tasto"`, `vibrato: false` (non vib.), `fermata`, `grace`,
`tied` (how many tied notes were merged), and the metre per note: `bar`, `inBar` (beats from the barline in the metre's
unit), `barBeats`, `beatUnit`, `beatSec` (one beat at the note's tempo). Top level: `tempos` [[t s, bpm, quarter]],
`meters` [[t, n, d, quarter]], `bars` [t], per player `rests` [[t0, t1]], `directions` [{ t, text | dyn }], `warnings`.

**Importing a real score** (`tools/musician/score_import.py`, Python 3 standard library; numpy only for `--align`):

```
T:\dt-work\venv\Scripts\python.exe tools/musician/score_import.py <score.musicxml|.mxl|.mid>
    [--out T:/unreal/musician/brain/scores/<name>.json] [--map "Violin I=violin_left,Violin II=violin_right,Viola=viola_right,Violoncello=cellist"]
    [--bar <first bar> --bars <last bar> --offset <s>] [--bpm <q/min>] [--align [--events public/train/quartet3d/procplay.json]] [--write-midi <out.mid>]
node tools/musician/brain.mjs T:/unreal/musician/brain/scores/<name>.json --frames 120        # plans + states per player
node tools/musician/plan_report.mjs T:/unreal/musician/brain/scores/<name>.json --png         # the musician's review
node tools/musician/render_audio.mjs T:/unreal/musician/brain/scores/<name>.json              # T:/unreal/musician/brain/audio/<name>[_<player>].wav
```

MusicXML gives everything a player reads: pitches (with `<transpose>`), chords -> `double`, ties merged into one note, grace
notes (on the beat, 60 ms each, slurred to the main note), rests, single-note tremolo (1 / 2 strokes measured, 3+ at ~12
strokes a second); dynamics marks (pppp..ffff; sf / sfz / fz / rfz / sffz = an accent above the current level; fp / sfp),
hairpins (`<wedge>`) and cresc. / dim. words as a piecewise-linear dynamic (a hairpin runs to the next dynamic mark, or one
step if none follows within a bar); slurs; staccato, staccatissimo / spiccato (-> spiccato), accent, strong-accent (->
marcato), tenuto, detached-legato (-> portato); up- / down-bow; fingerings; `<string>` numbers (1 = the highest string) and
"sul G" words; natural harmonics (`<harmonic>` with touching / base / sounding pitch, or a diamond notehead: the written
touching pitch becomes the sounding pitch of the node on the best string) and artificial harmonics (stopped base + touched
fourth -> two octaves up); pizz. / arco (words, `<sound pizzicato>`, snap pizzicato); trills (the upper auxiliary from the key
signature, the bar's accidentals and `<accidental-mark>`); fermatas; sul pont. / sul tasto / ord.; non vib. / vib.; stroke
words (spicc., martelé, sautillé, détaché; col legno is a warning); tempo marks (`<sound tempo>`, `<metronome>` with any beat
unit) and time signatures. MIDI has no markings: notes, tempo map, time signatures, track names and programs (40 / 41 / 42;
45 = pizzicato strings -> `pizz`), velocity -> `dyn`, CC11 (expression) inside a note -> `dynEnd`, "pizz." / "arco" text
events. Parts are matched to players by `--map` (part-name substring), else by instrument, else by order (the rules of the
web importer `tools/train3d/score_notes.py`, which stays as it is for the frozen web build). `--align` fits the score to the
capture's bow changes exactly as `score_notes.py` does (global scale + offset by grid search, then onsets within 60 ms
snapped). Tests: a self-made score with every marking (`tools/musician/scores/test/make_test_musicxml.py` ->
`markings_test.musicxml` / `.mxl`) and a MIDI round trip (`tools/musician/tests/test_score_import.py`, run by `node --test`).

## Quality bar

The stop of the sounding finger is within 1 mm of the note's place on the actual string geometry. The pad presses the string
to the board, with no skin through strings or board. The hair touches the string (0 to 1 mm, no gap, no penetration) at the
planned sounding point, square to the string within the planned skew. There are no finger pops (< 15 deg/frame outside fast
drops). A cellist and a violinist reviewing the close-ups find nothing unnatural: thumb placement, hand frame, finger curvature,
lifted-finger behaviour, shifts, vibrato, bow hold, wrist and finger flexibility, elbow levels, bow distribution, crossings.

## Unreal: the hands lab

A review stage in the MetaHuman project `DifferentTrains_MH` (the main project is never touched): map
`/Game/Musician/Maps/MH_HandsLab`, one stage set per placement, 20 m apart (cello at the origin, the violin test set at x = 20 m).
Each set: dark grey cyc (a closed cylinder, 12 m across, its floor at z = 0), a black seat under the pelvis, key / fill / two rim
rect lights, manual exposure (EV 9.6), no bloom, vignette or motion blur; the character's blueprint (`BP_MHC_<character>`, body
animated by an AnimSequence imported from the anim JSON); the instrument and the bow as separate static-mesh actors keyed every
frame from `props.json` (plus the cello endpin part); interim clothes; seven follow cameras.

One command (Windows PowerShell; the `[motion]` agent runs it itself after each round):

```
powershell -ExecutionPolicy Bypass -File tools/musician/unreal/handslab.ps1 -Round r03 -Bake latest
powershell -ExecutionPolicy Bypass -File tools/musician/unreal/handslab.ps1 -Round r03 -Bake latest -Stills "360,900"     # path-traced stills
    options: [-Bake interim|latest|latest:<prefix>|<dir>] [-Placements cello,violin] [-Frames 200-499|all] [-Cams Wide,LeftHand]
             [-Quality final|review|pathtraced] [-Res 1280x720] [-Temporal 8] [-Clothes on|off] [-Spp 256] [-Character "violin=violin_right"]
             [-MinFrames 300] [-Shaders] [-SkipBuild] [-SkipRender] [-SkipEncode] [-NoClaim]
```

| step | script | what it does |
|---|---|---|
| interim bake | `bl_props_interim.py` (Blender, on a `bl_retarget.py` blend) | Before the motion bakes existed: the procplay performance. Static meshes of the full-resolution cello / violin and bows with the real strings and hair ribbon, written in the frames of the source rig's `instrument` / `bow` bones, and their per-frame transforms in the MetaHuman's component space (`R_ue = S Rmw^T Rw S`, `P_ue = 100 S Rmw^T (Pw - t_mw)`, `S = diag(1, -1, 1)`, the mapping `bl_retarget.py` uses for the bones). |
| build | `hl_build.py` via `tools/unreal/metahuman/mh.ps1 -NoGpu` | Imports the anim JSON (`hl_common.import_anim`, the `ue_anim.py` method), the prop meshes, the stage, the cello endpin part, the interim clothes, the cameras (`hl_cams.py`), `SEQ_HandsLab_<score>_<placement>` and one copy per camera `..._<Cam>`, the render queue (`/Game/Musician/Render/Q_HL_*`, path in `T:\unreal\musician\unreal\render_queue.txt`) and `build.json` with every check. About 1 min for a 64 s take. |
| render | `tools/unreal/metahuman/mh_render.ps1 -Queue ...` | Movie Render Queue `-game` run, Lumen `final`, 1280 x 720, temporal samples 8 (clips); path tracer 1920 x 1080, 256 spp, denoised (stills). Waits for the shared `gpu.lock` before claiming the MH slot. |
| media + review | `hl_encode.py` (venv python, ffmpeg, Pillow) | `<placement>_<Cam>.mp4` (camera and anim frame burnt in) and `<placement>_grid.mp4` (all seven cameras, 4 x 2, synchronised), both with the score's audio; `contact_sheet.jpg`; `index.html` (the review page); `T:\unreal\musician\renders\index.html` (all rounds). |

Output: `T:\unreal\musician\renders\<round>\` - open `index.html` first: the grid MP4 with audio, the contact sheet, the stills, the
`build.json` checks per placement (bones vs bake, mesh bounds, bow-on-string share, endpin floor check, clothes, per-camera visibility)
and the bake's `metrics.json` headline. The chain writes CLAIM / DONE lines for the MH project into `T:\unreal\musician\PROGRESS.md`
itself, waits while any other Unreal process has the project open, and holds a lab lock (`T:\unreal\musician\unreal\handslab.lock`) so
two runs (the `[motion]` agent's and ours) queue instead of colliding. Logs: `T:\unreal\musician\unreal\logs\handslab.log` (chain),
`hl.log` (build), `T:\unreal\metahuman\logs\render_hl_<round>.log` (render).

**Inputs.** `-Bake <dir>`: every `<name>_anim.json` + `<name>_props.json` pair in the folder is a placement (`cello`, `violin`, `viola`, or
any other name such as `violin_left`); the character is the anim JSON's `"player"` (`cellist`, `violin_right`, `viola_right`, `violin_left`),
the cameras follow the instrument (`<name>` up to the first `_`: cello or the violin family). `-Bake latest` (the default): the folder
named in `T:\unreal\musician\motion\bake\LATEST.txt` if present (`[motion]` writes it after a real bake), else the newest folder whose
pairs are complete (props parse, files untouched for 20 s) and at least `-MinFrames` (300) long, so short test bakes are skipped;
`latest:<prefix>` restricts the folder name. `-Bake interim` keeps round 1's procplay sets (cello, violin = `violin_right`, violin_cb).

**Characters.** Any MetaHuman built under `/Game/MH/built/MHC_<name>` can play a placement; blueprint and body mesh follow that layout
unless `handslab.json` "characters" names them. Known placements keep their stage offsets (cello 0, violin 20 m, violin_cb 40 m), others
get 60 m + 20 m each. `-Character "violin=violin_right"` overrides.

**Cameras** (`hl_cams.py`, `handslab.json` "cameras", one set for the cello and one for the violin family; `hl_cams.py <props.json>` runs
the same computation stand-alone on a bake, with forward kinematics of the anim JSON, which matches the bake's checks to 0.0009 cm):

| camera | target | placement |
|---|---|---|
| Wide | pelvis-head midpoint (constant) | player frame, 3.3 m in front, 38 mm |
| LeftHand | 55 % the active stops (else the four fingertips) + 45 % the hand (wrist, index / middle knuckles) | instrument frame: in front of the top, to the hand's side, a little towards the bridge; 60 mm |
| LeftHandThumb | the thumb's contact on the neck (25 % towards the middle knuckle) | instrument frame: behind the neck (-z), below, on the side away from the head (cello) / the hand's side (violin); 50 mm |
| Fingerboard | camera fixed to the instrument over the end of the fingerboard (cello 15 cm up the strings from the bridge, 8 cm above them; violin 4 / 6 cm), past the bow's contact zone, looking up the strings to the active stops (held while all fingers are up) | cello 45 mm, violin 35 mm, f/5.6: which string each finger stops. For the cellist this view looks up towards her face (the nut is by her head). |
| BowContact | hair-string contact; off the string: the last on-string contact, held in the instrument frame | player frame, 85 mm |
| BowHand | 50 % the frog (spec `frog.thumb`) + 50 % the right hand's grip joints; off the string: held as above | player frame, 65 mm |
| Side | spine_05 (constant) | from her right, 40 mm |

* Stops: from the motion bake's finger contacts (`<name>_qa.json` debug.contacts: fingers 1-4 then the thumb). A finger stops when its
  contact is within 0.6 string spacings of a string across and at most 1.5 mm above the string's axis, on the board. Against the brain's
  own states (`role` stop/keep, `down` > 0.5) for `cello_demo_r4b`: the same set of fingers on 85 % of the frames, "some finger stops" on
  89 %; the rest are fingers landing or lifting.
* Bow on the string: the hair line (`bf_to_component`, hair length from the bow spec) against each string's axis (`if_to_component`, spec
  bridge / nut points). Gap to contact <= 2.5 mm -> on, >= 6 mm -> off, smoothed over 60 ms. Agrees with the brain's `bow.contact`
  on 98.5 % of the frames of `cello_demo_r4b` (85 % of the take on the string, 40 on/off changes; the rest are spiccato lifts). Off
  the string the bow cameras hold the last on-string target in the instrument frame (they ride with the instrument and never drop to the
  knee in rests) and blend back when the bow returns.
* Framing by visibility (`auto`): the configured offset direction and its rotations up to 60 deg (yaw / pitch steps of 20 deg) are scored
  once per render on ~120 sampled frames: the camera at least 4 cm clear of the body capsules (head, neck, torso, arms, legs) and its
  line of sight to the target clear of the body capsules (minus the target's own forearm), the instrument's body slab (bouts from the
  spec) and the neck capsule. The best direction is kept for the whole take (no cuts or swings); per frame the camera only slides along
  its line to the target if it would be inside the body ("boom" shortening, counted in `build.json`).
* Smoothing: a critically damped follow run forwards and then backwards over the take (zero lag, no overshoot); `follow` / `pos_follow`
  = time constant in seconds (0.2-0.4 s for the close-ups). Focus distance keyed per frame.

**Audio.** `props.json` `"audio"` (+ `"audio_t0"`, the score time of frame 0) is muxed into every clip and the grid. Without it the wav
is looked up by the score name in `T:\unreal\musician\brain\audio\` (`<score>_<player>.wav`, `<score>_<kind>.wav`, `<score>.wav`;
score = the bake folder name minus a trailing `_rNN`). The review page names the file used.

**Cello endpin.** The instrument agent's `SM_CelloEndpin` (spec `body.endpin_part`) is attached to the cello actor at relative location
`u_button + u_axis * props.hold.endpin_length_m * 100` (cm, no rotation), so it slides with the hold's length; `build.json` "endpin"
reports the tip's height above the floor over the take and warns if `SM_Cello` still carries its own spike.

**Interim clothes** (`-Clothes on`, default; until the `[characters]` garments land): a second copy of the character's own body mesh
on a SkeletalMeshActor that plays the same AnimSequence (its own track in the sequence), with `M_HL_Garment`: masked, pushed 6 mm out
along the normal (World Position Offset), regions from the pre-skinned (bind pose) position so the hems follow the skeleton exactly:
a blue-grey top with sleeves ending at 62 % of the shoulder-elbow line, dark trousers from 7 cm above the pelvis joint, dark shoes
below the ankle, nothing above the neckline (2 cm under neck_01) and nothing on the forearms or hands, so a sleeve can never hide the
wrist. The hem positions come from the anim JSON's `rest` block (component-space bind pose of that body; `MI_HL_Garment_<character>`).

**Checks** (`build.json`): (1) the bake's `checks` bone positions against the imported AnimSequence evaluated in Unreal (frame index,
axes, units, root offset; a constant offset is reported and added to the props); (2) the imported mesh bounds against the bake's
`ue_bounds_cm`; (3) bow / stop statistics, endpin, clothes and per-camera visibility as above. Round 1 (interim bake): bones within
0.0003 cm, mesh bounds within 0.0005 cm. Round 2 (`cello_demo_r3`): bones within 0.0008 cm at all 13 check frames. Round 3 (`cello_demo_r4e` clips, 1926 frames x 7 cameras, 55 min render; `musicians_r4` path-traced stills, cello + `violin_right`): bones within 0.0008 cm (cello) / 0.0011 cm (violin) at all check frames; endpin 12.9 cm, tip at z = 0.0 cm over the whole take; close-up targets visible from the chosen camera on 99-100 % of the frames; camera path second difference p99 0.004-0.03 cm/frame^2 (no jitter); 20 stills at 1920 x 1080, 256 spp in 4 min.

Known limits: the interim clothes are a skin-tight shell (no folds, no skirt); the body capsules used for framing are coarse (11 cm
head, 14 cm torso), so a camera can still graze a shoulder in an unusual pose; stops come from the motion bake's QA file (without it the
LeftHand camera frames the fingertip bones).

## The brain (`src/musician/plan/*.js`, `src/musician/tracks.js`)

The brain makes every musical decision a string player makes, and it times them. Its output is a plan (JSON) and the continuous
MusicianState(t). It does no geometry beyond string lengths and semitone distances.

```
score.json -> plan/score.js (dyn numbers, metre and beat strength, rests, phrases, slur groups)
           -> plan/fingering.js (string, finger, position, hand shape, shifts)  -> plan/bowing.js (strokes, direction, bow
              distribution, sounding point, force, articulation shapes)          -> plan/posture.js (rest / ready)
           (right after the fingering: plan/contact.js, the finger contact style per note and finger)
           = plan/index.js planPlayer(score, player, { spec, bowSpec })  ->  tracks.js createTracks(plan).state(t)
```

* Run it with `node tools/musician/brain.mjs <score.json> [--player p] [--frames 120]`. It writes
  `T:\unreal\musician\brain\<score>_<player>.{plan,checks,states}.json`.
* Get the musician-readable report with `node tools/musician/plan_report.mjs <score.json> --png`. It writes
  `T:\unreal\musician\brain\report\<score>_<player>.{txt,html,png}`. The report shows every note with its string, finger,
  position, extension, shift (kind, guide finger, timing), bow direction, bow segment, speed, sounding point, and force
  against the Schelleng window. It also has graphs of bow u, string level, hand position, force, sounding point, lift,
  vibrato, the four fingers and posture.
* Run the tests with `node --test tools/musician/tests/`.
* Instrument numbers come from `plan/instrument.js`: standard sizes, replaced by the instrument agent's spec when it exists
  (`tools/musician/instruments/<kind>.json`: string pitches, vibrating lengths, board length; `<kind>_bow.json`: hair length,
  balance point).

### Left hand (`plan/fingering.js`)

`pos` is the number of semitones from the open string to finger 1's normal place:
* violin and viola: half position 1, first 2, third 5, fifth 8-9, seventh 12;
* cello (Davidoff, *Violoncell-Schule*, 1888): half 1, first 2, "1½" (lower second) 3, second 4, third 5, "3½" 6, fourth
  7, and up to the octave, where the thumb leaves the neck ("seventh position", Adler). Many US methods call 3 "second", so
  labels vary; the planner only uses semitones (round 1 had the cello labels wrong: third is 5, fourth is 7);
* cello thumb position is `thumb: true` with the thumb a whole tone below finger 1. Finger 5 in the plan is the thumb.

Hand frames per instrument (`FRAMES`):
* violin: low 1, low/high 2, high 3, low and extended 4;
* cello: closed 1-2-3-4 is a minor third; the forward extension is a whole tone between 1 and 2; the backward extension
  puts 1 a semitone back. Extensions are only used up to fifth position, and they cost less the higher the hand is
  (a semitone is physically shorter there);
* cello thumb position: thumb, then 1-2 a semitone or a tone, then 3. The 4th finger is rare in thumb position.

The planner solves a whole passage at once by Viterbi over the notes. Its costs (`COST`) carry the pedagogy, and each one
is commented in the code:
* Stay in a position. Shift on good moments: a bow change, an open string, a rest, into a long note, on the beat. Avoid
  shifting inside fast notes, except on the bow change at the start of a beat group.
* Use an extension instead of a shift for a semitone in the low positions on the cello.
* Use open strings in quick notes. Avoid them on long expressive notes, which need vibrato; take the 4th finger in the
  lower position instead. Avoid the open E in lyrical playing. Don't end a lyrical phrase on an open string.
* Avoid the 4th finger on long expressive notes, because its vibrato is the weakest.
* Keep a lyrical slur on one string. Avoid string skips in fast notes.
* Avoid the same finger on consecutive notes, whether sliding a semitone or crossing strings.
* No forward and backward extension together in one frame.
* Cello: neck positions up to seventh. Thumb position is for the high register and is built on the octave harmonic. No
  thumb position on the C string. High positions on the lower strings carry a mild colour and reach cost on both
  instruments, because sul G / sul C passages are a choice the score marks.
* Score hints (`finger`, `string`) are hard constraints.

Shifts take their time from the END of the old note, and the new note is on time. This is Simon Fischer's rule (*Basics*;
"Changing position", The Strad): "cut the value of the note before the shift by half and use the remainder of the time
to shift", then shorten the shift until it lands a fraction of a second early. Galamian (*Principles*, p. 26) warns against
shortening the note before the shift (round 1 credited the rule to him by mistake). The hand arrives `prePlace` (35 ms)
before the new note. Duration is 0.2 s + 12 ms per semitone, at most 0.4 s and at most 55 % of what the old note leaves.
Measured references: our mocap, 240 ms whole move, 10-90 % 142 ms. Visentin et al. (PeerJ 2015; 6 professional violinists,
540 shifts): 294-461 ms from the first motion to the arrival note, arrival 27-68 ms early, with a guide finger that
sometimes stays on the string after the new pitch sounds. The kinds:
* `guide`: the old finger slides lightly to its place in the new position, then the new finger drops (Flesch's
  B-portamento; a same-finger shift is the same thing);
* `portamento`: an audible slide in a slow slurred lyrical line;
* `open`: the hand travels while an open string sounds. Onto an open string, the hand moves during that note;
* `silent`: in a rest;
* `subst` (round 2): substitution on a repeated note at a bow change. The old finger holds the note while the hand moves,
  and the new finger takes the same stop as it leaves, so no slide is heard. It costs 0.35 + 0.04 per semitone instead of
  a shift (at most 5 semitones on violin / viola, 4 on cello), so the planner uses it when the passage continues in the
  new position. This is widely taught; no written source was found;
* `jump` (round 2): the old finger is needed on another string in the new note, so it cannot guide. The hand moves with
  its fingers lifted.

Double stops are set in one frame, with the lower notes on the next lower strings.

### Bow (`plan/bowing.js`)

Helmholtz amplitude grows as v/β, so each dynamic is a target A = v/β:
* violin: 0.8 at pp to 8 m/s at ff (round 1 had 12; lowered in round 2);
* viola: 0.75 to 7.5 m/s;
* cello: 0.6 to 6.5 m/s (round 1 had 9).

With the round-1 targets a sustained violin ff wanted 0.3 m/s at β 1/40, so a 5 s note needed four bows. At the new values
a sustained ff is a whole bow of about 3-4 s, which is what players do. The measured ranges agree:
* violin, Askenfelt 1986/1989: bow-bridge distance 11-55 mm in normal playing (6-65 mm at the extremes), force typically
  0.5-1.5 N, loudness controlled mainly by bow speed and bridge distance;
* cello, Chudy, Dixon & Perez (ICA 2013, 6 cellists): whole-bow legato 6-32 cm/s at 24-112 mm from the bridge; détaché
  40 cm/s on average, at most 90 cm/s.

Schelleng limits the force to F_min = Z0² V / (2 R Δμ β²) .. F_max = 2 Z0 v / (Δμ β), with Δμ = 0.4 and R = 47 Z0,
calibrated so a violin A string at 0.2 m/s and β 0.1 has a window of 0.1-1.9 N (Askenfelt's performance range). Round 2
fixes V = 0.2 m/s in F_min. Schoonderwaldt, Guettler & Askenfelt (Acta Acustica 94, 2008) measured F_min "independent of
bow velocity, in clear contradiction to Schelleng's prediction", and consistent with 1/β². At 0.2 m/s the calibration is
unchanged; the limit is stricter for slower bows and looser for faster ones. The demos stay 99.98-100 % valid.
* β is relative to the stopped length. `sound_point` in the state is relative to the open length, so in high positions
  the hair moves towards the bridge.
* Force sits at a dynamic-dependent share of the window in log space, capped at 3.2 N on violin and 8 N on cello.
* Where the bow slows (bow changes, stroke ends) the force eases with the speed, so it stays under F_max.

Strokes are slur groups. Direction and distribution are solved together by DP over strokes. The state is the direction
and the bow position at the stroke's end, on a 2 % grid. The costs:
* Amount of bow against the wanted amount, as a log ratio. The wanted amount comes from duration × speed for the dynamic
  and articulation. The Schelleng-feasible speeds bound it: too little bow forces the bow onto the bridge, too much is
  thin.
* Region in the bow:
  - spiccato around the balance point;
  - sautillé slightly above it;
  - martelé in the upper half;
  - short détaché from the upper half (pp) to the lower half (f);
  - loud accents and chords at the frog.
* Down-bow on the downbeat and on strong accents. Up-bow for a pickup. A crescendo on a long note goes up-bow, a
  diminuendo down-bow. A final long note goes down-bow.
* Connected strokes continue from where the bow is; staying in the same direction is a hook and costs. Across a gap the
  bow may travel through the air (a retake) at up to 1.4 m/s.
* A stroke that needs more bow than there is gets hidden bow changes (round 2, `splitStroke`). It is split when its
  Schelleng minimum exceeds 0.88 of the hair, or when one bow would slow it below 1/1.6 of the speed its dynamic wants.
  - The number of parts follows from that need.
  - Each change goes at a note change inside the slur if one is near the right place, else on a beat inside the long note
    (beat strength from the metre).
  - A change is never in the first or last 0.35 s of a note: the attack and the end are heard.
  - The pieces alternate direction (a hook inside a held note costs 50) and connect on the string.
  - At an inaudible change the force dips 12 % (a fresh note's bow change dips 25 %), with no articulation.
  - The plan's note gets `bow.split` = number of bows and `bow.pieces` [{ stroke, dir, u0, u1, active, hidden }].
  When one bow is enough only from one end, the DP plans the previous strokes so the long one starts there.
* Hairpins inside a note (round 2): the stroke's velocity weight changes along the note (gain → gain1 = gain × (A1/A0)^0.4,
  the rest of the change in A goes to β and force). The note carries `sp0`, `sp1`, `force0`, `force1`, and tracks.js ramps
  the sounding point and the force through it. In a crescendo the bow speeds up, moves towards the bridge and gains weight;
  in a diminuendo the reverse. A crescendo on a long stroke prefers an up-bow, a diminuendo a down-bow.
* Articulations added in round 2:
  - portato: notes in one bow, each re-articulated by a slowing of the bow (weight 0.4 + 0.6 sin^0.7);
  - marcato: martelé at the frog when separate and ≤ 0.6 s, otherwise a strong accent;
  - an `accent` flag on another articulation: +35 % force decaying over 90 ms;
  - fp: a forte attack (+130 % decaying over 70 ms) into piano, down-bow preferred;
  - staccato dots on separate notes faster than 0.17 s between onsets become spiccato;
  - a long separate note (≥ 1 s) wants the sustained speed, not the détaché speed;
  - bowed tremolo sits in the upper half;
  - harmonics: a faster bow (+20 %), 15 % nearer the bridge, lighter (teachers' advice: faster, lighter, nearer the bridge;
    no measured study found);
  - sul ponticello: at the bridge limit, light;
  - sul tasto: at the end of the fingerboard, light.
* Pizzicato notes leave the bow: they are not in any stroke. The bow DP sees a gap, so it may retake. Their `bow` entry is
  `{ pizz: true, level, sp }`, where sp is the pluck point, 0.26 (soft) .. 0.18 (loud) of the open string from the bridge.

Articulation shapes are velocity weights (`strokeWeight`). tracks.js integrates the same functions, so the plan's per-note
bow segments and the state agree. Each shape reaches exactly 0 at its window ends, so u is C1 through every bow change:
* connected strokes: the measured speed profile (short / sustained, blended by duration, mocap reference), with each
  note's share by duration and dynamic;
* martelé: a front-loaded burst over the first ≤ 0.26 s, then the bow stops on the string (pre-pressure bite before it,
  release after);
* staccato: a shorter, rounder push;
* spiccato: a bell peaking at the contact, with the turning points in the air half way between onsets. Contact is
  ≤ 35 ms: Guettler & Askenfelt (1998, in Guettler's KTH thesis 2002) measured about 30 ms of build-up, after which the bow
  leaves the string. A violin bow bounces at 6-35 Hz depending on where along the hair it lands. Lift is 4-12 mm by dynamic (violin), 5-15 mm (cello). Spiccato becomes sautillé below 0.11 s per note
  (lift 2.5-3 mm, contact half the note).
* accent: extra force decaying over 90 ms.

String crossings use the measured timing:
* the 10-90 % duration is 204 / 233 / 271 ms (violin / viola / cello) when there is time, shorter in quick figures;
* the midpoint is 21 / 22 / 46 ms before the bow change. Crossings lead the bow change; Schoonderwaldt (2nd Vienna Talk
  2010, Bach Preludio) found the same, a phase lead of about 10°;
* at the onset at most 0.3 of a string level is left to go;
* slurred crossings are quick and centred on the note change.

### Posture (`plan/posture.js`)

Violin and viola: in a silence of 7 s or more the instrument goes to rest position.
* It goes down 0.9 s after the last note ends, over 1.3 s.
* It comes up over 1.4 s and is in place one bar before the entry (that bar at the entry's metre and tempo, 1.2-3 s; 1.7 s
  when the score has no metre). The bow comes back over the string one beat before the entry; for a pizzicato entry the right
  hand comes up 2.5 beats early. The source is the Eastman School of Music's orchestral-etiquette guide (Institute for Music
  Leadership, "Jedi Orchestral Skills"): "bring instrument up calmly a bar early", "bring bow up one beat before entrance, in
  rhythm", and for pizzicato entrances "bring right hand up two or three beats early".
* The bow is away from the string throughout (`bow.phase` "rest", lift 7 cm). The motion layer places it on the thigh.

Cello: the left hand stays on the neck. In long rests the mode is "ready", with the bow away; in gaps over 2 s the bow is
lifted higher. Gaps over 0.3 s lift the bow off the string.

No measured study of these timings exists (round-2 search). The rest position on the lap and the cello's ready position are
common practice; no written source was found. The numbers are parameters (`POSTURE`).

### tracks.js: timing

Everything is sampled at 120 Hz. `state(t)` interpolates with cubic Hermite (C1). Bow u uses the analytic velocity as its
tangent. Discrete fields (roles, modes, phase) take the nearest sample.

Fingers are built as engagements (a finger down on a stop over a time span):
* A finger drops over 45 ms, is down 35 ms before its note, and lifts over 60 ms (procplay's measured defaults; shorter in
  fast notes).
* Fingers stay down while idiomatic (Galamian's "keep fingers down"):
  - lower fingers under higher ones on the same string;
  - across strings in quick figures, when the same stop is needed again within 4 notes.
* A finger lifts so that it leaves the string on the onset of a lower note on its string. In descending passages the
  lower finger is already placed.
* A finger also lifts at a shift (except the guide), in a rest, or when it is needed elsewhere. When it is needed
  elsewhere, the old note is shortened by the travel, as it is for a player; the planner avoids that case.
* An alternating fifth with one finger is played with the finger flat across both strings (`string` half way, pressed).
* Lifted fingers prepare over their next stop (role `prep`, lower hover) or hover over their natural place (`free`):
  2.2 / 2.4 / 2.5 cm violin / viola / cello (round 5, set by [motion] on the user's feedback; was 9-12 mm), prepared x0.45,
  fast passages x0.75, rest position x1.2.
* Cello thumb position: the thumb lies lightly on its two strings (`thumb.down` 0.5) and presses (1) when it stops a note.

Vibrato is on stopped notes of ≥ 0.3 s that are not staccato, spiccato or martelé, using the measured values:
* rate: violin 5.66 / viola 6.01 / cello 5.52 Hz, with a slow wander;
* extent: 35 / 26.7 / 21 cents peak to peak, scaled by dynamic and length;
* onset: 30 / 95 / 70 ms;
* envelope: the measured one over the note.

Vibrato continues across legato vibrated notes, and its phase runs continuously. The rates and extents are from our mocap
reference. They agree with the literature: rate 5.5-8 Hz, extent 0.2-0.35 semitone for string players (Seashore 1938 and
Meyer 1992, via Timmers & Desain, ICMPC 2000); violin soloists are wider (mean 63 cents, 6.6 Hz, Geringer et al.); cello
5.3-6.5 Hz (arXiv 2512.18162). Natural harmonics and trilled notes get no vibrato.

Finger timing agrees with Baader, Kazennikov & Wiesendanger (Cognitive Brain Research 23, 2005; 6 violinists, détaché):
* the finger-bow synchronisation ranges from -12 to 60 ms and is not perceived;
* in descending passages the next finger is placed early, and the onset comes from lifting the finger above it;
* an anticipating finger "may remain on the string as long as another finger plays higher up".
These are the keep-down and descending rules above. No primary source was found for "keep fingers down" as a teaching rule
attributed to Galamian or Flesch. No measured lifted-finger height was found either, so 9-12 mm stays a parameter.

Round 2 timing:
* **Trills** (`left.trill` in the plan: finger, string, stop, upper note). The trilling finger comes over its stop as the
  main note starts. It oscillates on and off the string (role `trill`; `down` = 0.5 - 0.5 cos phase) at 6.8 cycles a
  second on violin, 6.5 on viola and 6.2 on cello, easing in over the first 150 ms. It starts on the main note after
  70 ms and ends lifted, a whole number of cycles later, before the finger is needed elsewhere. The main finger stays
  down. The fingering planner only chooses fingerings with a free trilling finger in the frame (not from the 4th). No
  measured string trill rate was found; 12-14 notes a second is the rate players aim for.
* **Harmonics**. The touching finger is `down` 1 with `touch` 1: the pad rests on the string surface without pressing it
  to the board. A natural harmonic is placed exactly on the node: 12, 7.02, 4.98, 3.86 ... semitones (j/k of the string).
  For a natural harmonic, every other finger on that string lifts on its onset. An artificial harmonic is a pressed base
  finger (violin / viola: 1; cello: the thumb) with the touching finger a fourth above (4 on violin and viola, 3 on cello).
* **Substitution**. The old finger stays down until the new finger is down on the same stop.
* **Shifts**. During a guide or substitution shift the bow force is lightened to 85 % (common teaching; no source found).
* **Pizzicato** (the `right` fields):
  - the hand goes to the pizz hold 0.4 s before the first pluck and back 0.45 s after the last, quicker when there is no
    time (at least 0.12 s; Adler: with no time players "keep their bows in hand, extend the index finger, and pluck");
  - each pluck: the finger approaches its string, touches it 30 ms before the onset, pulls it sideways (`pull` 0 → 1)
    and releases it on the onset, then flicks past and recoils over 30 ms;
  - in quick runs the index and middle fingers alternate;
  - the bow is held 7 cm off the strings with `bow.phase` "pizz";
  - violin and viola brace the thumb on the corner of the fingerboard; the cellist plucks without an anchor (Adler, *The
    Study of Orchestration*, ch. 2).
  - No measured arco-pizz switching time was found; these are parameters (`TIMING.pizz*`).

### Contract details (additions to "MusicianState(t)", agreed in PROGRESS.md)

* `bow.vel` is du/dt × hair length (m/s). Positive is down-bow (u grows frog → tip).
* `bow.skew`: positive means the tip points towards the fingerboard. It is derived from the sounding point's drift:
  d(distance from bridge)/dt = vel · tan(skew), within ±4°.
* `bow.sound_point` is the distance from the bridge as a share of the OPEN string length, about 0.02-0.165 (the end of the
  board).
* `left.string`: the string the hand is set over. `fingers[i].string` and `fingers[i].semis` are fractional only while the
  finger is lifted and travelling, or guiding; a pressed finger is exact. A pressed finger at a half-way string value lies
  across both strings (a fifth).
* `left.thumb` (cello):
  - `mode` "thumbpos" when `slide` > 0.5;
  - `stop` = { string s, semis }: the thumb lies across strings s and s+1;
  - `down`: 0 under the neck, 0.5 resting on the strings, 1 stopping a note.
* `left.vibrato.cents` is the current peak-to-peak extent. The pitch offset is 0.5 · cents · sin(phase).
* `left.extension` is also reported on violin and viola: an extended 4th is forward 1, a low 1st is backward 1.
* `posture.mode` is "play" when blend ≥ 0.999, otherwise "rest" (violin, viola) or "ready" (cello).
* Round 2 (announced in PROGRESS.md):
  - `fingers[i].touch` 0..1: 1 means the pad only touches the string surface (a harmonic). Contact depth is
    lerp(pressed to the board, string top, touch) while `down` is 1. `role` may be "trill".
  - `shift.kind` may be "subst" or "jump".
  - `bow.phase` may be "pizz": the bow is held away in the pizz hold.
  - `right` (new): `{ mode, blend, pluck }`, with the fields in the MusicianState block above. The motion places the pluck
    finger at `pluck.string` / `pluck.sound_point`. At `reach` 1 it is on the string; `pull` × `depth` is its sideways
    displacement (towards the player's side).
  - `trill` (new, top level): `{ finger, upper }` while a trill sounds.
  - The plan (PLAN_VERSION 2) has per note `art` (the stroke actually played), `dynEnd`, `pizz`, `harmonic`, `trill`,
    `left.harm`, `left.trill`, `left.nBow` (the semitones of the vibrating length: 0 for a natural harmonic),
    `bow.split` / `bow.pieces`, `bow.sp0/sp1/force0/force1` (hairpins). Strokes have `pieces`, `hidden` and `splitOf`.

* Round 3 (announced in PROGRESS.md 2026-12-11): **finger contact style** (`plan/contact.js`, "Finger contact" below).
  - `fingers[i].contact.flat` 0..1: which part of the fingertip stops the string. 0 = upright, the tip (about 3 mm behind the
    nail edge, Fischer's "track"); 1 = flat, the middle of the pad (the end phalanx nearly parallel to the board, as in a
    one-finger fifth). **It is a request: the motion layer may cap it** so the pad never touches a neighbouring string (the
    cap depends on the string spacing at that stop and the finger's real skin). The brain already asks for less flatness
    and a lean away when a neighbour sounds.
  - `fingers[i].contact.lean` -1..1: sideways roll of the finger about the string, relative to the hand frame's natural
    placement. The sign is where the finger's body (middle phalanx and above) leans: - over the lower neighbouring string,
    + over the higher one. Leaning over a string brings the finger's flesh nearer to it, so a finger leans away from a
    sounding neighbour. Suggested full scale: 1 = about 15 deg of roll.
  - `fingers[i].contact.slant` -1..1: lean along the string: - the finger leans towards the scroll (nut), + towards the
    bridge (Fischer's fan: 1st finger towards the scroll, 4th towards the bridge). Suggested full scale: 1 = about 15 deg.
  - `fingers[i].contact.approach` deg: the suggested end-phalanx angle to the board, lerp(up, pad, flat) with up / pad =
    70 / 25 (violin), 69 / 25 (viola), 80 / 35 (cello). The neutral style gives the motion's round-5 fixed angles (violin
    55, cello 62). It is derived from `flat`; if the motion caps `flat` it should derive its own angle the same way.
  - Timing: a pressed finger keeps its lean and slant (it does not re-shape on the string); `flat` of a pressed finger only
    grows as its vibrato develops and relaxes when the vibrato stops. Styles change while the finger is lifted and
    travelling, with its travel. Free fingers drift to their neutral style. The values are defined for every finger at all
    times (lifted fingers carry the style they will land with).
  - `left.tilt` deg (about -12..12): roll of the whole hand frame about the string axis, on top of the motion's own frame
    (which already swings the elbow by string and position): + = rolled towards the 4th finger (the little-finger side
    nearer the board), - = towards the 1st. It comes with the stopping finger (4th, extended 4th, low or back-extended 1st)
    and with a flatter request; it is damped in quick notes and relaxes to 0 in rest position.
  - Plan: `notes[].left.contact = { fingers: [{ f, s, flat, lean, slant, why }], tilt }` (PLAN_VERSION 3); `why` lists
    the rules that moved it (e.g. `vib+0.13 long+0.06 nbr-0.26`).

### Finger contact (`plan/contact.js`, round 3)

Players do not always press from straight above with the tip. They choose, note by note, how much of the pad meets the
string and which way the finger leans, for tone, vibrato, speed and clean crossings. The brain makes that choice per note and
finger and `tracks.js` times it. The motion layer realises it (round 6 of [motion]).

What the pedagogy says, and the rule each point became (weights in `CONTACT`):
* **Pad for warmth and wide vibrato, tip for clarity.** "Vibrato is narrower when the finger is placed on the string very
  upright, so that the tip of the finger stops the string. Placing the finger flatter, so that more of the pad touches the
  string, produces a wider vibrato" (Fischer, "Vibrato"; also "Vibrato width"). Cello: in expressive playing "the contact
  point can move slightly away from the nail to the pad of the finger, allowing a fuller vibrato" (Wikipedia, Cello
  technique). Flat fingers for cantabile, "a warm, fleshy touch"; tips for rapid or brilliant passages (String Technique
  Glossary; Cellofun, "Fingertips or pads?"). Rules: a note that will carry vibrato +0.16 × its vibrato weight; a long note
  (≥ 0.8 s) up to +0.06; a soft lyrical note +0.05; in `tracks.js` the vibrating finger rolls a further +0.14 × (extent /
  measured extent) onto the pad as the vibrato develops (lag 0.35 s; relaxes in 0.12 s).
* **Fast notes on the tips.** Light, quick fingers: the stopping force falls from about 2.7 N on average to about 1 N at fast
  tempi (Kinoshita & Obata 2009, as reported by Hofmann & Goebl 2016; peak 4.5 vs 1.7 N, Obata & Aiba 2016). Rule: -0.24 at a
  spacing ≤ 0.13 s, fading out at 0.3 s; staccato / spiccato / martelé -0.08 more, accents -0.04.
* **Cello more on the pad than violin.** Cellists generally need the pads ("tips give too little contact surface"; a low
  elbow puts the fingers on their pads: Cellofun). Neutral flat: violin 0.33, viola 0.36, cello 0.40.
* **The fan of the fingers.** The 1st finger contacts on its side and leans towards the scroll; the 3rd and 4th the other
  way; "to widen the hand, tilt the 4th finger towards the bridge and the 1st towards the scroll"; a finger "should normally
  lean towards the scroll" (Fischer, "Positioning the left hand", "The track"). Neutral slant: -0.35 / -0.15 / -0.05 /
  +0.10 for fingers 1-4. Extensions lean them further apart (violin extended 4th +0.25, low 1st -0.25; cello forward
  extension 1st -0.25 and the others +0.15, backward extension 1st -0.30).
* **The 4th finger sits flatter.** With the pad on the string "the finger will want to straighten" (Fischer, The Strad 2005);
  its vibrato wants a flatter finger (Zweig, The Strad 2011). Neutral +0.10.
* **The lower strings flatter.** The elbow comes further under the violin for the G string, higher positions and the 4th
  finger (Fischer, "Left elbow"): the hand reaches over. +0.10 × (3 - string) / 3 (violin, viola), +0.05 cello.
* **High positions and thumb position upright.** Curved fingers on their tips in cello thumb position (Wikipedia, Thumb
  position); violin / viola high positions: common teaching, no written source found (the strings stand higher and closer).
  Violin / viola -0.10 from 7th position (ramping from pos 8); cello thumb position -0.18.
* **Clear the neighbouring string.** A collapsed end joint spreads the pad and mutes the next string (Young, Checkpoints).
  When a neighbour sounds while the finger is down (this note's chord, or the notes around it in a figure, weighted by how
  close they are; later notes more, because the finger stays down into them), the finger is more upright (-0.30 × the
  weight) and leans away from that string (0.55 × weight); both neighbours: upright and centred. The motion's hard no-touch
  cap is the final word.
* **Fifths flat.** A one-finger fifth is played with the finger flat across both strings (Wikipedia, Cello technique;
  Cellofun, "Fifths"): flat 0.92, lean 0 while the barre lasts (tracks.js).
* **Semitones.** Two adjacent fingers a semitone apart on one string, in one frame, lean towards each other (±0.125 slant
  each; common teaching, no written source found).
* Harmonics are touched lightly with the pad (+0.12). The trilling finger is upright (-0.18).
* **Hand tilt.** 4th finger +6 deg, extended 4th +9, 3rd +2, 1st -2, low / back-extended 1st -5, cello forward extension +4,
  plus 8 deg per unit of extra flatness; × (1 - 0.7 fast) so the hand keeps a quiet frame in runs. No source gives degrees
  for hand roll; these are parameters.

No study measures fingertip angle or contact area in string playing (round-3 search); all weights are parameters. Results
on the demos (sounding, mid-note): fast notes (spacing ≤ 0.22 s) mean flat 0.14 / 0.16 / 0.22 (violin / viola / cello),
approach 64 / 62 / 70 deg; long notes (≥ 0.8 s) 0.69 / 0.70 / 0.69, approach at 80 % of the note 40 / 37 / 49 deg. Largest
per-frame change (120 Hz) of flat / lean / slant 0.069, of the hand tilt 0.99 deg; a pressed finger's lean / slant changes
at most 0.013 per frame (the smoothing at its landing). The report (`plan_report.mjs`) shows per note the style of each
stopping finger with its reasons, and graphs of flat (thick where pressed) and lean per finger and the hand tilt. Tests:
`tools/musician/tests/brain_r3.test.mjs`.

Sources (round 3):
* S. Fischer, handouts from *Basics* / The Strad on simonfischeronline.com: "Vibrato" (204), "Vibrato width" (104), "The
  track" (123), "Positioning the left hand" (148), "Left first finger" (177), "Left elbow" (157);
  https://www.simonfischeronline.com/uploads/5/7/7/9/57796211/204_june_vibrato.pdf, .../123the_track.pdf,
  .../148hand_position_rev.pdf, .../157_left_elbow.pdf. The Strad, March 2005 (4th finger on the tip).
* M. Zweig in "5 ways to build fourth finger strength", The Strad (2011), https://www.thestrad.com/5-ways-to-build-fourth-finger-strength/130.article
* Cellofun, "Fingertips or pads?" and "Fifths on the cello", https://cellofun.eu/ (cello pad contact, low elbow, fifths).
* Wikipedia, "Cello technique" and "Thumb position".
* P. Young, "Checkpoints for home practice" (violin / viola, cello), IUP String Project.
* String Technique Glossary (anonymous, Scribd 50397960).
* Kinoshita & Obata (2009), finger force in violin playing; Obata & Aiba (2016); via Hofmann & Goebl, Frontiers in
  Psychology 7:1140 (2016), https://www.frontiersin.org/journals/psychology/articles/10.3389/fpsyg.2016.01140/pdf

### Demo scores and results

`tools/musician/scores/make_demos.mjs` writes the demo scores. `unit.json` is a 9 s quick test for cello and violin.

* `cello_demo.json`, 64 s at 72 bpm:
  - two-octave D major scale in slurred pairs, into thumb position on the octave harmonic;
  - descending slurred sixteenths;
  - G major arpeggios over four strings;
  - a lyrical melody (pickup on an up-bow, an expressive portamento);
  - détaché and slurred sixteenths;
  - spiccato;
  - a repeated figure in the manner of Different Trains (original, pp → f);
  - martelé and accents, and a final open-string double stop on a down-bow.
* `violin_demo.json`, 73 s at 80 bpm:
  - three-octave G major scale up to seventh position;
  - arpeggios;
  - a 10.5 s rest in rest position;
  - a sul A phrase, then a portamento up to B6;
  - détaché, slurs, spiccato;
  - the Reich-style figure;
  - martelé, and a double stop.

* `features.json` (round 2, both players separately, 61 s at 72 bpm), one section per feature:
  - a long ff note and a long ff slur that need hidden bow changes;
  - hairpins inside long notes;
  - pizzicato between arco notes (violin: a pizz double stop);
  - natural harmonics, and an artificial harmonic on the violin;
  - a trill;
  - substitution on a repeated note (sul A);
  - portato, fp, marcato, sul ponticello tremolo, sul tasto.

| check (`plan/checks.js`, all frames at 120 Hz) | cello demo | violin demo | features cello | features violin |
|---|---|---|---|---|
| notes / strokes / shifts / open / thumb-position notes | 122 / 93 / 13 / 25 / 11 | 137 / 99 / 10 / 23 / 0 | 59 / 51 / 8 / 4 / 1 | 64 / 53 / 6 / 2 / 0 |
| hidden bow changes / split notes / pizz notes | 1 / 1 / 0 | 1 / 1 / 0 | 1 / 1 / 4 | 2 / 1 / 5 |
| wrong pitch (bowed string's highest pressed finger ≠ note; trills and harmonics checked by their own rule) | 0 % | 0 % | 0 % | 0 % |
| Schelleng-valid force on the sustained parts (F_min speed-independent) | 100 % | 100 % | 99.98 % | 100 % |
| fingers not down / shifts not arrived / bow not on the string at onsets | 0 / 0 / 0 | 0 / 0 / 0 | 0 / 0 / 0 | 0 / 0 / 0 |
| bow u range | 0.02-0.965 | 0.02-0.90 | 0.02-0.98 | 0.02-0.97 |
| largest per-frame change: hand position (semitones), level, finger down | 0.85, 0.13, 0.33 | 0.83, 0.13, 0.34 | 0.26, 0.18, 0.38 | 0.26, 0.18, 0.38 |
| audio: notes whose heard pitch is within 35 cents (`check_audio.py`) | 93 % | 96 % | 100 % | 100 % |

The 0.85 semitones per frame is a fast shift out of thumb position (8 semitones in 0.15 s). The demos' final ff chords
now take two bows: they are the split notes in the demos.

The audio misses in the demos are not wrong notes in the state. They are the pitch tracker catching the audible slide of a
slurred shift, or an open string still ringing in an arpeggio (both real acoustics).

### Audio (`src/musician/synth.js`, `tools/musician/render_audio.mjs`)

`node tools/musician/render_audio.mjs <score.json>` writes `T:\unreal\musician\brain\audio\<score>_<player>.wav` per player
and `<score>.wav` (all players, panned by seat). Format: 48 kHz, 16-bit stereo, t = 0 at score time 0 = frame 0 of a bake
of the same score. It renders about 30× faster than real time. `tracks.js forBake` returns the per-player file as `audio`,
for props.json.

The synth reads only the MusicianState, so it plays what the hands do:
* **Pitch per string.** The highest pressed finger on the string, or the thumb in thumb position. A guide finger sliding
  lightly counts too, softly and muffled, so guide shifts are heard as the short slides they are. A touching finger gives
  the partial whose node it touches. The vibrating finger adds its vibrato. A trill is the trilling finger's own down and up.
* **Bowed amplitude.** Bow speed over β (the planner's own loudness target), weighted by `bow.level` (double stops sound
  two strings) and by contact. It builds up in about 20 ms and rings on when the bow leaves the string (T60 4-6 s open,
  1.7-2.8 s stopped). A bow resting without moving damps the string, and so does a finger leaving its stop.
* **Timbre.** A 1/n Helmholtz spectrum with the harmonics near multiples of 1/β weakened, brighter as the force rises
  inside the Schelleng window. Below F_min it turns into surface sound, above F_max it gets noisy. Light bow noise; body
  resonances per instrument; a small stereo room.
* **Pizzicato.** Each pluck release starts a plucked spectrum for a triangle released at the pluck point. Higher partials
  decay faster, and the pluck is damped when the finger lifts.

`python tools/musician/check_audio.py <wav> <plan.json> [--png]` checks a render objectively: the heard pitch of each note
(YIN-style f0) against the note, level against dynamic, clipping, and a spectrogram with the notes drawn over it. Results:
the table above; level correlates with dynamic at 0.81-0.95.

### Limits and open problems

* Collé, ricochet and up-bow staccato are not modelled. A slurred staccato group plays as on-string stops in one bow.
* There are no left-hand pizzicato, no Bartók pizz gesture (snap pizz is only louder), no tremolo between two notes, and
  no turns or mordents (the importer warns). Col legno is played arco.
* There is no trill termination (Nachschlag) or trill on the upper note. Trill rates are not measured.
* A bowed tremolo is planned as fast détaché notes, not as one stroke with a wrist oscillation.
* Overlapping voices in one part are cut to the next onset (the importer warns). Only same-onset notes become double stops.
* The final ff chords of the demos are split into two bows. A player might instead keep one slower down-bow. The split
  thresholds (`SPLIT`) are parameters.
* The fingering costs are tuned on the demos. The real score may show other choices a player would not make; score
  hints override them.
* The posture, pizz switching, trill rate and lifted-finger heights have no measured source (round-2 search). Finger contact
  (round 3) has no measured fingertip angle or contact area either; its weights are tuned by ear and eye on the demos.
* Finger contact is decided per note from local context. It does not know the real string spacing at the stop or the
  finger's size (the motion caps `flat` for that), it treats every sounding neighbour alike (an open string a finger would
  mute is not weighted more than a stopped one), and the vibrato's roll inside each cycle is left to the motion (only the
  slow development is in `flat`). The rest
  position and entry rules come from an orchestral-etiquette guide.
* The viola has default dimensions only. The violin, viola and bows use standard sizes until their specs exist.
* The synth is a sketch for review audio. It has no bow-string physics, no sympathetic strings, and no real body response.

Sources:
* Askenfelt, "Measurement of bowing parameters in violin playing" (STL-QPSR 1986; JASA 1989).
* Schelleng, "The bowed string and the player", JASA 53 (1973).
* Schoonderwaldt, Guettler & Askenfelt, "An empirical investigation of bow-force limits in the Schelleng diagram",
  Acta Acustica 94 (2008).
* Cremer, The Physics of the Violin (1984).
* Galamian, Principles of Violin Playing and Teaching (1962).
* Flesch, The Art of Violin Playing (1924).
* Fischer, Basics (1997); "Changing position", The Strad (https://www.simonfischeronline.com/uploads/5/7/7/9/57796211/175_shifting.pdf).
* Potter, The Art of Cello Playing (1980).
* Davidoff, Violoncell-Schule (1888; M. Wilson translation, https://thecdil.github.io/violoncell-schule/) - cello positions.
* Adler, The Study of Orchestration, 3rd ed. (ch. 2-3) - bow strokes, pizzicato, harmonics, cello fingering.
* Visentin, Staples, Wasiak & Shan, motion capture of violin shifting (6 professionals, 540 shifts), PeerJ 2015,
  https://pmc.ncbi.nlm.nih.gov/articles/PMC4636401/.
* Baader, Kazennikov & Wiesendanger, "Coordination of bowing and fingering in violin playing", Cognitive Brain Research 23
  (2005).
* Guettler, The Bowed String (KTH thesis, 2002), incl. Guettler & Askenfelt 1998 on spiccato.
* Schoonderwaldt, "Control and coordination of complex bowing patterns", 2nd Vienna Talk (2010).
* Chudy, Dixon & Perez, cello bowing parameters, ICA 2013.
* Timmers & Desain, "Vibrato: questions and answers from musicians and science", ICMPC 2000 (Seashore 1938, Meyer 1992).
* Eastman School of Music, Institute for Music Leadership, "Jedi Orchestral Skills" (entry etiquette).
* Measured timing (vibrato, crossings, bow profiles, shift duration): the mocap reference summarised in
  `src/train/procplay_rigs.js` `PP_MEASURED`.

## Instruments (`tools/musician/instruments/`, `src/musician/instrument.js`)

Every string is real geometry with a known path, and the spec gives the exact place of every note on it. The cello, violin
and viola (and their bows) are the Meshy models, corrected where their proportions were off, with a new board, nut, bridge,
pegbox inside, peg shafts and round strings built from the spec. All three use `treble_side: "+x"` (contract x = y × z):
seen from the front with the scroll up the lowest string is on the left (-x). The cellist sits behind, so the C string is on
the player's right; the violinist looks down from the chin, so the E string is on the player's right.

### Pipeline

```
measure_heightmap.py (Blender) + measure_extract.py (numpy)  ->  measure/<kind>.json   (Meshy anchors)
build_specs.mjs   lutherie design + anchors  ->  <kind>.json                                       (the spec, IF)
build_instrument.py  (Blender)               ->  T:\unreal\musician\instrument\<kind>\SM_<Kind>.fbx, <kind>_built.{blend,glb,json}
                                                 measure/<kind>_sections.json (neck outlines on the built mesh)
build_specs.mjs  (2nd pass: the neck sections)  ->  <kind>.json
   (+ parts.py: carved bridge, grooved nut, tailpiece, fret, fine tuners, saddle, tail gut, end button / socket; cello: SM_CelloEndpin.fbx)
build_bow.py  (Blender)                      ->  <kind>_bow.json, T:\unreal\musician\instrument\<kind>_bow\SM_<Kind>Bow.fbx
make_textures.py  (venv python)              ->  T:\unreal\musician\instrument\tex\*.png (bridge maple per kind, ebony, silk, winding, noise, pernambuco)
ue_instruments.py  (MH project, mh.ps1 -NoGpu) -> /Game/Musician/Instruments/SM_<Kind>, SM_<Kind>Bow, SM_CelloEndpin, Textures, Materials;
                                                 studio MI_InstrumentStudio + path-traced close-up queue
render_instrument.py  (Blender close-ups)    ->  nut, pegbox, bridge, tailpiece, cross-section, full views
```

Commands (repo root, Git Bash; `B` = Blender 5.2):

```
node tools/musician/instruments/build_specs.mjs [cello violin viola]
"$B" -b -P tools/musician/instruments/build_instrument.py -- --spec tools/musician/instruments/cello.json --out T:/unreal/musician/instrument/cello
node tools/musician/instruments/build_specs.mjs cello          # picks up the measured neck sections
"$B" -b -P tools/musician/instruments/build_bow.py -- --kind cello --out T:/unreal/musician/instrument/cello_bow [--render <dir>]
T:/dt-work/venv/Scripts/python.exe tools/musician/instruments/make_textures.py            # after the builds (reads <kind>_built.json)
"$B" -b T:/unreal/musician/instrument/cello/cello_built.blend -P tools/musician/instruments/render_instrument.py -- --spec tools/musician/instruments/cello.json --out <dir>
powershell -File tools/unreal/metahuman/mh.ps1 ../../musician/instruments/ue_instruments.py -NoGpu -Set "MI_KINDS=cello,violin,viola"
powershell -File tools/unreal/metahuman/mh_render.ps1 -Map /Game/Musician/Maps/MI_InstrumentStudio -Queue T:/unreal/musician/instrument/render_queue.txt -Res 1600x1200 -Shaders   # PowerShell, not Git Bash
node --test tools/musician/tests/
```

### Design numbers (full size)

| | cello | violin | viola (16.5") |
|---|---|---|---|
| vibrating length (middle strings) | 690.0 mm | 328.0 mm | 375.0 mm |
| outer strings (fan, board radius) | C 689.7, A 689.4 | G 328.0, E 327.7 | C 374.9, A 374.6 |
| spacing nut / bridge (centres) | 7.5 / 16.0 mm | 5.5 / 11.3 mm | 5.8 / 12.7 mm |
| board length, width nut / end | 580, 33 / 63 mm | 270, 24 / 42.5 mm | 305, 24.5 / 46 mm |
| board radius, relief | 65 mm, 0.8 mm | 42 mm, 0.5 mm | 46 mm, 0.6 mm |
| projection at the bridge | 82 mm | 27.5 mm | 29 mm |
| action at the nut (low..high) | 0.9 .. 0.6 mm | 0.5 .. 0.3 mm | 0.6 .. 0.4 mm |
| action at the end of the board | C 6.8, G 6.2, D 5.5, A 4.8 mm | G 5.2, D 4.6, A 4.0, E 3.3 mm | C 6.0, G 5.3, D 4.7, A 4.0 mm |
| string diameters | 1.70, 1.35, 1.08, 0.85 mm | 0.80, 0.79, 0.69, 0.26 mm | 1.20, 0.98, 0.84, 0.68 mm |
| bridge height above the plate (under the outer strings / centre) | 87 / 89 / 84 mm | 31 / 33 / 28 mm | 33 / 35 / 30 mm |
| afterlength | 122-124 mm (1/5.6) | 52 mm (1/6.3) | 59-60 mm (1/6.3) |
| semitones on the board (pressed) | 31 | 29 (E 30) | 28-29 |
| bow-plane tilt, levels 0, 0.5, ... 3 (sp 0.1) | 16.3 9.6 2.9 -3.8 -10.1 -16.5 -22.9 deg | 18.7 11.2 3.6 -4.0 -12.1 -20.3 -28.5 deg | 17.3 10.3 3.3 -3.8 -11.3 -18.7 -26.2 deg |
| clearance to the neighbours (single / double stop) | 1.7 / 3.4 mm | 1.4-1.6 / 2.8-3.0 mm | 1.5-1.7 / 2.9-3.1 mm |
| neck depth (board top to the back), 1st position .. heel | 34 .. 42 mm | 20.5 .. 21.5 mm | 18 .. 20 mm |

Sources: standard full-size set-up tables (string length, spacings, board, projection, actions for steel-core strings),
gauges of common sets (cello Larsen / Spirocore class, violin Dominant class with a steel E, viola Dominant class). The
strings are straight from the nut contact (the nut's board-side edge) to the bridge crest; their heights come from the
action at the nut and at the end of the board, so the bridge arc follows from the board and the actions (it is not
specified separately).

### Corrections of the Meshy models (`build.mesh_fix`, `build.design`)

* Cello: bouts 455 / 250 / 363 mm against 435-445 / 230-235 / 340-345: x scaled by 0.955. Neck 39 mm wide at the nut
  against a 33 mm board: narrowed to the board's width along its length (factor 0.86 at the nut, ramped out at the heel
  and into the pegbox). The Meshy strings were 699 mm (its nut 8 mm too far from the bridge): the bridge stays (it stands at
  the f-hole notches; neck stop 277 mm / body stop 401 mm, the real 7:10), our nut sits 8 mm closer, and the scroll and
  pegbox are moved 4.5 mm down the neck (blended over the last 23 mm of the neck) so the pegbox opens behind a 10 mm nut.
  Projection 71 mm on the Meshy board, 82 mm on ours (the new board is up to 9 mm thicker at its end).
* Violin: bouts 215 / 119 / 175 mm against 206-208 / 110-112 / 167-168: x 0.96; neck narrowed for the 24 mm board. The bridge
  stays at the f-hole notches and 328 mm lands the nut on the Meshy nut. Round 2 measured the neck stop properly (nut to the
  top plate's upper edge on the centre line, the edge extrapolated from the plan widths: y 0.3597): 132.0 mm (round 1's 136
  was measured to the heel). `build.mesh_fix.body_warp` moves the upper edge 2.05 mm up the neck: y += dy w(y), w rising
  (smoothstep) from y 0.215 (above the f-holes) to the edge and falling back to 0 12 mm before the nut (the neck is
  compressed 1.7 %); the bridge, f-holes, strings, board, nut, pegbox and scroll do not move. Neck stop now 130.0 mm, body
  stop 196 mm. The lower body stays long (bottom edge to bridge 172 mm against ~161; body ~368 mm against 356): moving it
  would move the tailpiece, chinrest and end button too (open).
* Viola: bouts 246 / 140 / 202 mm, a 420 mm body = a 16.5" viola: x 0.985; neck narrowed for the 24.5 mm board. Round 2:
  the neck was 18.0-20.1 mm deep (board top to the back); `build.mesh_fix.neck_deepen` moves the back of the neck 2.0 mm
  down (z below the glue line scaled about it), ramped out over 22 mm at the heel and 8 mm before the nut: now 20.0-22.5 mm.
* Cut away and rebuilt: the Meshy board with its fused string ridges, the nut, the bridge (its feet are capped and the plate
  around them takes the surrounding plate's normals), the strings between the bridge and the tailpiece and between the
  bridge and the board, and the pegbox inside (a jumble of string fragments): a new cavity (floor 7 / 4 / 4.5 mm above the
  back, walls) with peg shafts across the measured walls.
* Bows: the Meshy bow is one mesh at three scales; each is scaled uniformly to 720 / 749 / 743 mm (cello / violin / viola),
  its 6 mm hair strip replaced by a flat ribbon 13 x 0.9 / 10 x 0.7 / 11 x 0.8 mm, straight from the ferrule to the head
  (hair 620 / 659 / 650 mm). The stick (cambered 3 mm), frog and head are Meshy's.

### Round 2: close-up parts (`parts.py`, called by `build_instrument.py`)

The hero shots are hands on strings and bow on string at 50-100 mm lenses, so every part near them is real geometry with
real proportions (numbers: cello / violin / viola):

* **Bridges** are drawn per model (`parts.BRIDGE_STYLE`): a French cello bridge (tall legs over a high arch, heart above the
  arch, comma kidneys in the wings, ears curling into the side cuts) and an Aubert-type violin bridge (broad feet, low arch;
  the viola uses it scaled). The outline is a Catmull-Rom spline through normalised control points (x in feet half-spans,
  z in centre heights), the crown is the spec's bridge arc with a seat for every string (1.04 r radius: the string sits
  ~1/3 of its diameter deep), the side's upper part is rescaled so it meets the crown without a step. Thickness: the
  tailpiece side is flat, the board side tapers from the feet (5.2 / 4.6 / 4.6 mm) to the crown (2.1 / 1.3 / 1.5 mm) as
  (1 - v)^1.35; all edges rounded (0.35 / 0.20 / 0.22 mm, 4 rings); the faces are filled with a constrained Delaunay
  triangulation of a 1.2 / 0.6 / 0.65 mm grid (no long triangles on the tapered face); the feet follow the measured plate
  in x and y. Maple texture per bridge (`make_textures.py`, planar UV recorded in `<kind>_built.json` "bridge_uv"): cream
  base, vertical grain, ~38 medullary-ray flecks per cm^2 (darker, browner and glossier than the wood around them),
  graphite in each string notch and a little grime along the crown.
* **Nut**: a groove under every string (radius 1.08 r on the string line, chamfered lips), rounded ends; the string leaves
  over the board-side edge and falls to the pegbox.
* **Tailpiece** (French model, ebony, replaces the Meshy one): 236 / 111 / 126 mm long, 64 / 41 / 46 mm wide at the fret,
  30 / 17 / 19 mm at the end, crowned top, rounded edges; the fret at `tail.y` (the strings break over its back edge, so a
  diving string clears it); string holes (2.6 / 2.8 mm) for the strings without a tuner; two tail-gut holes with the knots on
  top. **Fine tuners** (Hill type: base, cheeks, lever on a pivot pin with a hook for the ball end, knurled 24-flute screw
  with a domed top): four on the cello (size 1), the violin's E (0.66) and the viola's A (0.74); spec `tail.tuners`. Strings
  with a tuner end at the fret in the spec (`path` ends at `tailpiece`); the mesh adds the drop into the hook and a brass
  ball end. **Tail gut** (2.2 / 2.4 / 3.8 mm): out of the holes, under the tailpiece, over the **saddle** (ebony, 52 x 11 x 4 /
  33 x 6.8 x 2.2 / 36 x 7.2 x 2.4 mm) and round the neck of the **end button** (violin, viola: ebony head with a bead) or of
  the **endpin socket** (cello: ebony plug, nickel collar, knurled thumb screw).
* **Cleaning the Meshy remnants**: the Meshy tailpiece, its string ends (the teal stubs) and tuners, the saddle, the tail gut,
  the end button / endpin socket and the bridge feet are cut (faces inside those volumes) and whatever still shares faces
  with the body is pressed onto the rib / plate edge / plate; faces there whose texel is dark (the Meshy texture paints those
  parts onto the surfaces round them) take the UV of a clean sample beside them. The plate round the bridge is subdivided
  to < 1.2 mm edges and put on the measured plate surface with its normals (the long Meshy facets showed in raking light).
  The violin / viola chinrests stay Meshy (cut only above y = `parts.chin_cut_y`).
* **Cello endpin** (`body.endpin_part`, spec v2): its own static mesh `SM_CelloEndpin` (10 mm steel rod 450 mm long, threaded
  collar, tungsten point 24 mm, a rubber cap slid up the rod), modelled in SM_Cello's axes with the TIP at its origin, the rod
  along the endpin axis. SM_Cello has no endpin any more. Place it as a child of the cello actor at relative location
  `unreal.u_button + unreal.u_axis * length * 100` (cm, no rotation; `endpinRelativeCm(spec, length)`), length =
  props.hold.endpin_length_m (from body.end_button along body.endpin_part.axis; `endpinTip(spec, length)` gives the IF tip).
  The default length 0.3266 m reproduces the old body.endpin.
* **Bows** (`build_bow.py`, bow spec v2): fully procedural: Vuillaume-type taper (frog -> head 10.5 -> 6.8 / 8.6 -> 5.3 /
  8.9 -> 5.8 mm, constant for 110 mm), camber from a fourth-degree fit of the Meshy centre line (rms 0.21 mm); the cello stick
  octagonal, the viola octagonal to 250 mm then round, the violin round; swan head with an ebony liner and a bone head plate;
  ebony frog with throat and thumb projection, pearl eyes in metal rings, pearl slide in an underslide, heel plate, metal
  ferrule; screw button (collar, ebony, collar, cap with a pearl dot); thumb leather 17 / 17.5 / 19 mm and silver-wire lapping
  (0.34 mm wire, real helix) 34 / 34 / 36 mm; the hair as 209 / 173 / 185 strands of 0.19 / 0.175 / 0.18 mm in three
  staggered layers (3-sided, +-12 % thickness, slight waviness, a few loose strands), rings every 10 mm, fanning from
  `hair_width` at the frog to `hair_width_at_head` (9.1 / 7.6 / 8.2 mm). UV u = share of the hair length from the frog.
  `mesh_to_bf` unchanged from v1; hair length / width / thickness unchanged; frog half_width +0.3 mm, bottom_z +1.2 mm.
  Material slots M_BowStick, M_BowEbony, M_BowMetal, M_BowPearl, M_BowLeather, M_BowTipPlate, M_BowHair.
  **Frog contacts** (`frog.contacts.<finger> = {p, n, note}`, BF m; the old keys thumb..pinky = the new p): thumb tip in the
  throat (cello -6.4, 1.9, 14.8 mm) with `stick_p` for its side against the stick; index on the lapping at its middle phalanx
  (cello x 27 mm; violin / viola between the first and second joint, x 30 mm; round 1 had ~63 mm, too far up); middle on the
  far cheek at the frog's front; ring at the eye; pinky: cello on the far cheek low near the slide, violin / viola curved on
  top of the stick above the frog's back half.

Round-2 checks: every vertex of every string's vibrating length lies on the spec's string within 0.0013 mm (radius error;
cello 0.00085, violin 0.00073, viola 0.00124 mm max); imported Unreal bounds = Blender bounds within 0.05 mm; strings, stops,
positions_reference, board, bridge and levels identical to v1; `node --test tools/musician/tests/` 48 pass (instrument 26).
Triangles: SM_Cello 162k, SM_Violin 120k, SM_Viola 134k, bows 135-147k (hair 73-84k), SM_CelloEndpin 2k. Path-traced close-ups
(MRQ path tracer, 32 temporal x 8-16 spatial samples, denoised, 1600x1200; bridge, bridge profile, nut, tail with tuners,
endpin, frog, tip, strings, violin bridge and tail): `T:\unreal\musician\instrument\ue_renders_r2\` (contact sheet
`_contact_sheet.jpg`, `_before_after_cello_bridge.jpg`, `_vibration_crop_pt_vs_lumen.png`; the stills are frame 10 of their
one-shot sequences, inside the phase ramp); round 1 for comparison: `ue_renders\`. Blender close-ups: `renders_r2\`. The studio's PostProcess uses a manual exposure (bias -8.3) and
motion blur amount 0.5; close-up keys KeyCello / KeyCelloNut / KeyViolin.

### String vibration (Unreal string material `M_MI_String`; props.json `strings`)

Each string slot `M_String_<name>` has its own instance `MI_MI_String_<Kind>_<name>` of M_MI_String; its world position offset
draws the string's state, so the strings need no skeleton:

* the **stopped length vibrates**: with `StopF` = the stop as a share of nut -> bridge along the unpressed string (0 = open),
  the sounding segment [stop, bridge] is displaced by `VibDir * VibAmp * 4 t (1 - t) * sin(2 pi (VisFreq * time + Phase))`,
  t = position on the sounding segment (0 at the finger, 1 at the bridge): zero at the finger and the bridge, the peak in the
  middle (the Helmholtz blur envelope); the part between the nut and the finger does not vibrate;
* the **pressed string** is bent: the segment nut -> stop -> bridge is offset along `PressDir` by `PressDepth` at the stop,
  tapering linearly to 0 at the nut and at the bridge (the static mesh's string is the open string; the finger pad, placed by
  the motion layer on the pressed string, then sits on the drawn string);
* per-slot constants (set by ue_instruments.py, also in T:\unreal\musician\instrument\ue_import.json "strings"): `UNut`,
  `UBridge` (the slot's UV u at the nut and the bridge crest: u = metres along the string path from the peg winding / 0.01),
  `VibDir` (static mesh local: the bowing direction for that string, from the spec's bow-plane tilt), `PressDir` (towards the
  board), the winding (`WindPerU` bands per 10 mm, helix), and a light rosin dusting where the bow plays;
* per frame (sequencer material parameter tracks on the instrument actor's string slots, or MIDs): `VibAmp` (m, the peak at the
  middle of the sounding segment), `StopF`, `PressDepth` (m) from props.json `strings[name].amp / stop / press`;
* the oscillation's phase is `VisFreq * time + Phase + MPC_MI_Strings.StringPhase`. In Movie Render Queue the material time
  does NOT advance between the temporal samples of a frame, so renders drive the phase from the sequence: a Material Parameter
  Collection track keys `StringPhase` linearly at 2 cycles per frame (60 Hz at 30 fps: one cycle within a 180 deg shutter),
  and Sequencer evaluates it at every temporal sample, so the samples of a frame fill the envelope (a real string's blur:
  translucent, brighter at the two extremes). Use >= 16 temporal samples (the studio uses 32 x 8-16 spatial, path tracer).
  `VisFreq` (default 0) is a visual frequency for real-time use only; `Phase` differs per string. Checked: in
  `ue_renders_r2\_vibration_crop_pt_vs_lumen.png` the bowed C (open) and D (stopped) strings show their blur bands, the
  silent G and A stay sharp; an exaggerated static state (C 20 mm, D pressed 30 mm) displaced / bent exactly the expected
  segments.
* `stringVibration(spec, i, { semis, pressed, bowSpeed, soundPoint, amp })` (instrument.js) gives `{ amp, stop, press, freq }`:
  stop / press from `stopPoint` (press = the distance from the unpressed string's axis to the pressed one at the stop:
  cello D a fifth up 3-4 mm), amp from Helmholtz motion `v / (8 f beta)` with beta = the bow's distance from the bridge as
  a share of the SOUNDING length (cello C open, 0.3 m/s at sp 0.1: 4.6 mm; capped at 1/60 of the sounding length);
  pass `amp` for pizz (decaying) or other cases. Not sounding: 0.

The **bow hair** (M_MI_BowHair) bends under force the same way: `HairContactU` (0..1 from the frog), `HairDeflect` (m, towards
the stick at the contact, linear to 0 at the frog and the head), `HairDir` (static mesh local, set per bow). Optional: the
motion layer owns the contact; a deflection of F a b / (T L) (hair tension T ~ 60 N) is a few mm at forte.

### Strings in the mesh

Each string is one material slot `M_String_<name>` (plus `M_Silk_<name>` for its silk wraps at the peg and before the
tailpiece): a round tube (24 sides, 20 for the violin E) along `strings[i].path` - wound round its peg shaft (3-3.5 turns,
lower pegs C / A (G / E on the violin) next to their cheek, upper pegs nearer the middle), over the nut, the vibrating length
with a ring every 5 mm (vertices for vibration shaders), over the bridge crest, the afterlength, then into a cello fine tuner
or a violin / viola tailpiece hole. UV u = metres along the string / 0.01 (a 0.25 mm winding is 40 bands per unit: the
wound-string material uses it for its normal). Check (build_instrument.py, every vertex of the vibrating length against the
spec's string): the radius error is below 0.0013 mm on all twelve strings. In Unreal the meshes keep the main build's look
(`MI_<player>_instrument_0` / `_bow_0`: M_Instrument clear coat over the Meshy textures); ebony, maple, metal, string and
silk materials live in `/Game/Musician/Instruments/Materials`.

### Spec fields beyond the contract above

* `mesh_to_if` maps the corrected mesh as exported (Blender axes, metres). `unreal.mesh_to_if` maps the static mesh's local
  space (cm, Unreal axes; the FBX import gives u = 100 · diag(1, -1, 1) · b) to IF; checked: imported bounds = Blender
  bounds within 0.05 mm, and a round trip of every string point through it within 0.001 mm. The bow files have the same
  pair (`mesh_to_bf`, `unreal.mesh_to_bf`).
* `strings[i]`: `path` (IF polyline: peg winding, nut back edge, `nut`, `bridge`, `tailpiece`, [hole]), `path_nut_index`,
  `path_bridge_index`, `afterlength`, `wound`, `action_nut`, `action_end`.
* `fingerboard.model`: the analytic board in the MESH frame (straight edge `z_ref + slope (y - y_ref)` minus a relief
  `relief sin(pi s)`, a cylinder of `radius` across); use `fingerboard(spec, x, y)` rather than reading it.
* `neck.sections`: per y, the outline of the neck with the board (IF x, z) from the treble board edge round the back to the
  bass edge, measured with rays on the built mesh; `neck.back_profile` rows `[y, depth below the board's centre, max width]`.
* `bridge`: `arc` (bridge top across, IF x/z), `notches`, heights, thicknesses; `levels`: the bow-plane tilt table above.
* `body` (IF): bouts (y and width), `top_plate_at_bridge`, cello `endpin`, `end_button`, `chest_contact` (the back of the
  upper bout); violin / viola `end_button`, `chinrest` (the chin cup), `collarbone_contact` (the back near the end button).
* v2 (round 2, `version: 2`): cello `body.endpin_part` {static_mesh, pivot "tip", button, axis, length_default 0.3266,
  length_range, rod_length, rod_diameter, point_length, collar_length, unreal {u_button, u_axis}}; `build.mesh_fix.body_warp`
  (violin) and `neck_deepen` (viola); `build.design.parts` (bridge style, tailpiece, saddle, tail gut, tuner sizes);
  `tail.tuners` (cello all four, violin E, viola A): those strings' `path` ends at `tailpiece` (no dive point). Strings,
  stops, board, bridge, levels and positions_reference are unchanged from v1 (checked: identical numbers); the violin's
  `neck.sections` / `back_profile` / `heel_y` (+2.1 mm) and the viola's neck sections changed.
* `positions_reference[name][n]`: `stopPoint(spec, i, n).p` for every semitone n on the board (string axis at the board
  contact, pressed).
* Bow: `hair_line` (straight, BF), `hair_thickness`, `stick` `[x, z, radius]` every 5 mm, `frog` (`ferrule`, `back`,
  `half_width`, `bottom_z`, `button_end` and nominal finger places `thumb`, `index`, `middle`, `ring`, `pinky`; BF +y is the
  thumb's side of the stick when the tip points to the player's left, hair down), `tip`, `balance_x` (194 mm), `mass`
  (80 / 60 / 70 g), `length`.

### instrument.js (pure; Node and browser)

* `stopPoint(spec, i, semis, { hover, pressed: false, pad })`: the string pressed onto the board so that the length from the
  board contact to the bridge notch is `L · 2^(-semis/12)` (exact, by bisection on the board surface; the pressed string's
  inclined bridge-side segment is accounted for: the place differs from the ideal open-string fraction 1 - 2^(-n/12) by at
  most 0.15 mm, two octaves up on the lowest string; the sharpening from the extra tension of pressing is not modelled); returns `{ p, board, normal, dir, y, fraction, sounding_length, onBoard }`. `hover: h` gives the
  point h above the unpressed string at that place; `pad: d` moves the point d towards the nut (a pad's centre when its
  bridge-side edge is the contact).
* `stringPoint(spec, i, f)` (f 0 = nut .. 1 = bridge), `stringDir`, `fingerboard(spec, x, y)` -> `{ z, normal, onBoard,
  halfWidth }`, `boardSurfaceMesh`, `maxSemisOnBoard`.
* `bridgeLevelFrame(spec, level, soundPoint = 0.1)`: the bow plane at the sounding point (share of the vibrating length from
  the bridge): a double stop's normal is perpendicular to the line touching both strings, a single string's the mean of its
  two neighbouring double stops, the outer strings mirror their inner step; fractional levels interpolate the tilt. Returns
  `{ origin (hair contact), n, t, b, angle, strings, clearance }`.
* `neckSection(spec, y)`, `neckPoint(spec, y, s)` (s -1 bass board edge, 0 middle of the back, +1 treble edge) -> `{ p,
  normal }` for the thumb.
* `hairPoint(bow, u)`, `applyMat4`, `invertRigid`, `semisToFraction`, `fractionToSemis`.
Tests: `node --test tools/musician/tests/instrument.test.mjs` (frame, lengths, equal temperament on the pressed string for
every semitone on every string, strings clear the board, bow levels clear their neighbours, neck points, bow hair).

### Open problems

* The violin / viola **chinrests** and their brackets are still the Meshy ones (coarse barrels; the Guarneri ridge over the
  tailpiece's end is kept and intersects the new tailpiece there). A procedural side chinrest is the next part to build.
* The violin's lower body stays ~12 mm long (bottom edge to bridge 172 mm against ~161; see "Corrections").
* Purfling, f-hole edges, corner blocks and the general varnish are the Meshy texture (the body material adds rosin dust under
  the strings and worn varnish where the hands / chin touch, masks in the mesh frame: M_MI_Body); a plan SDF of the outline
  would allow drawn purfling and edge wear.
* Peg heads and the scroll are Meshy (the shafts and the pegbox inside are ours).
* The pressed string is drawn by the shader (triangle offset); the static mesh is the open string. The fine tuners' levers are
  boxy at macro distance.
* Bows: the hair's turn up into the head mortise shows as a short step from a low front angle; the head plate is plain bone.
* The rosin haze in M_MI_Body read as pale stains (box edges, too white): it is in the material but switched off (`Rosin` 0);
  the strings' own rosin dusting (M_MI_String `Rosin` 0.55) is on. The varnish-wear patches are on (`Wear` 0.5).
* The vibration blur needs the StringPhase ramp in the sequence (see "String vibration") and temporal samples; the hands
  lab must add that track (and the per-frame VibAmp / StopF / PressDepth tracks) when [motion] exports `strings`.
* The Meshy top plate is coarse: at close range its facets show in the clear-coat reflections of a near light (the bridge
  close-up); the plate round the bridge is re-meshed but further out it is not (a smoothed / re-meshed plate or a normal
  map is next). A few Meshy slivers remain beside the cello's endpin plug, under the viola's treble bridge foot and under
  the violin chinrest's ridge.

## Motion (`src/musician/motion/*.js`, `tools/musician/bake.mjs`)

The motion layer turns MusicianState(t) + the instrument / bow spec + a body base pose into MetaHuman bone transforms and prop
transforms, frame by frame. It makes no musical decisions; all contacts are computed on the real MetaHuman skin.

```
node tools/musician/bake.mjs --score tools/musician/scores/cello_demo.json [--player cellist] [--kind cello] [--fps 30] [--t0 a --t1 b]
                             [--name <name>] [--demo]        # --demo: the built-in stand-in state (demo_state.js) instead of the brain
  -> T:\unreal\musician\motion\bake\<name>\<kind>_anim.json     Unreal anim JSON (ue_anim.py / hands lab format), 30 fps
                                          <kind>_props.json    instrument + bow actor transforms (cm, quat), checks, hold info
                                          <kind>_metrics.json  metrics over all frames + the worst frames
                                          <kind>_qa.json       QA file for bl_qa.py
blender -b -P tools/musician/bl_qa.py -- <bake>\<kind>_qa.json --frames 30,100 --views lh_front,lh_side,lh_under,rh_front,rh_side,grip_z,wide
        [--head T:/unreal/metahuman/body/cellist_C_mh_head.fbx]    -> <bake>\qa\qa_<frame>_<view>.png (Workbench, ~0.2 s each)
python tools/musician/qa_sheet.py <bake>\qa 30,100 [views]           -> contact sheets
```

### Motion: engine API (stable; round 5)

```js
import { Performer } from './src/musician/motion/performer.js';
const P = new Performer(rig, kind, specs, baseAnim, {
  skin, cloud,                 // collision proxies (collide.js: rigs/<character>_skin.json, motion_data/<kind>_points.json)
  baseFrame: 200,              // demo: one seated frame of baseAnim + synthetic breathing / sway (sway: 0 turns it off)
  basePose,                    // real performance: { at(t) -> { R: { bone: rig-local 3x3 }, P: { pelvis: [x,y,z] } }, ref() -> same }
  carryHold: true,             // violin / viola: the playing hold (instrument + the head's turn onto it) rides with spine_05
});
const fr = P.frame(state, t, stateFn);   // -> { locals, localP, pose, props: { instrument: T_IF->rig, bow: T_BF->rig }, report }
```

* `basePose.at(t)` gives the torso, head, legs and clavicles for time t (rig-local rotations, the pelvis position in the rig /
  MetaHuman component frame, i.e. the actor's seat is wherever the anim puts the pelvis; Unreal places the actor). `ref()` is
  the body every once-per-take solve uses: the cello / violin hold, the knees on the cello, the bow grip table, the rest-position
  bow (default `at(0)`). Pick a typical playing frame for it.
* `carryHold`: the hold is solved once on `ref()`; per frame it is carried by spine_05's world motion relative to `ref()` (a
  violinist's instrument moves with the upper body). The cello needs nothing: it already rocks about its endpin with the chest.
* CLI: `bake.mjs ... --base <anim.json> --base-follow [--base-fps 30] [--ref-frame k] [--carry-hold]` (frame = t x base-fps,
  no synthetic sway). The demo path (no `basePose`) is unchanged.
* Per-frame outputs used downstream: `props.instrument` / `props.bow` (IF / BF -> rig metres), `report.debug.contacts` (stops,
  for the lab cameras), `report.bow` (contact check).

### Rig file (per character): `tools/musician/bl_rig_extract.py` -> `tools/musician/rigs/<character>.json`

`blender -b -P tools/musician/bl_rig_extract.py -- <character> --fbx T:/unreal/metahuman/body/<mh>_mh_body.fbx`. One script for
every MetaHuman (all share the 341-bone body skeleton). Contents (rig frame = the FBX armature space in metres: +x the character's
left, -y forward, +z up; Unreal = (x, -y, z) x 100, quaternion (-x, y, -z, w)):
bone rest transforms (all 341), the skin of both hands and wrists (5492 vertices each with normals and 4 weights, for skinning in
JS), per phalanx the rigid vertex set (weight >= 0.85 on the phalanx or its bulge / side helpers), pad centre / normal / width /
thickness, fingertip, nail direction and the end phalanx's palmar profile, palm centre / normal, the radial side of the index base,
body capsules and landmarks (sternum, inner knees, collarbone tops). The cellist's: 979 KB. The MetaHuman "half" helper bones are
skinned at half the joint's rotation (as the MetaHuman rig logic does).

Measured on the cellist (cellist_C): upper arm 0.240 m, forearm 0.227 m (shoulder-wrist 0.467 m); index 39 / 20 / 20 mm (MCP-PIP,
PIP-DIP, DIP-tip), rest curl of the index MCP / PIP / DIP 20 / 12 / 4 deg.

### Modules

| module | what |
|---|---|
| `math.js` | vectors, 3x3 (columns), quaternions |
| `rig.js` | rig file, FK, linear-blend skinning of the hands, phalanx vertex sets, anatomical finger frames, Unreal conversion |
| `spec.js` | instrument / bow geometry: the instrument agent's spec through `src/musician/instrument.js` (stops on the pressed string, board, neck sections); a provisional spec only if none is published |
| `body.js` | base pose (torso, head, legs) from an existing anim JSON + forward lean (cello 7 deg, violin 0) + breathing and sway; `neutralHead` for the violin (the hold turns the head) |
| `collide.js` | collision proxies on real surfaces: body / head skin points per bone (`<character>_skin.json`) and the built instrument's surface points (`motion_data/<kind>_points.json`), signed distances |
| `contacts.js` | skin contacts of the hand (real skinned hand) with the strings as pressed, the board, neighbouring fingers; body / arms / legs vs the instrument; bow vs body (metrics) |
| `hold.js` | the cello hold, the violin / viola hold with the head on the chinrest, the rest position and the rest <-> play arc |
| `chain.js` | finger / thumb chains: anatomical parameters and limits, FK, soft support point of a phalanx's skin, damped least squares, skin samples and capsules for collisions, `coherentStep` (no pops) |
| `arm.js` | two-bone arm IK with a hinge elbow, wrist-aware swivel, forearm twist to the twist bones; clavicle protraction for reach |
| `lefthand.js` | the left hand (CELLO_LH, VIOLIN_LH): technique frame, thumb position, fingers, thumb, vibrato, harmonics |
| `bow.js` | bow placement, the bow hold, the grip table over bow position x string level, leads and pronation |
| `performer.js` | the per-frame order: base pose -> hold (head) -> bow (rest arc) -> trunk reach -> head guard -> left arm / hand -> clavicle -> right arm / bow hand |
| `metrics.js` | metrics |
| `demo_state.js` | a stand-in state with the contract's shape (used with `--demo`) |

Collision proxies (round 2; rerun when a body or an instrument mesh changes):

```
blender -b -P tools/musician/bl_skin_extract.py -- <character> --body T:/unreal/metahuman/body/<mh>_mh_body.fbx      # -> rigs/<character>_skin.json
blender -b -P tools/musician/bl_instrument_points.py -- <kind>     # reads T:/unreal/musician/instrument/<kind>/<kind>_built.blend -> motion_data/<kind>_points.json
```

The skin file holds the body and head surfaces (the head FBX's face mesh carried by the nearest body bone) thinned to one point per
8 mm voxel (5 mm on the head), each in its dominant bone's rest frame with a normal: 20.7k points for the cellist, 23.7k for
violin_right. The instrument points are the built mesh without its strings at 5 mm (cello 8.8k, violin 4.8k, viola 5.7k).

### Cello hold (round 2)

Solved once per take from the body at t = 0 against the real surfaces (`celloHold`, 6 unknowns: endpin length, floor point x / y,
lean, side, turn): the back's upper rim (the spec's `chest_contact` y, sliding across x) 18 mm in front of the sternum skin; the
head skin at least 15 mm from the neck, pegbox, pegs and scroll (soft barrier on the real head); the C peg's outer end near the
left ear (target 30 mm); priors lean 28 +- 6 deg, side 10 +- 10, turn -7 +- 4 (top a little to the player's right), endpin 20 +- 12
cm, floor point 44 cm in front between the feet. cellist_C: endpin 12.9 cm, lean 27.2, side 10.7, turn -4.3 deg; head clearance
24 mm, C peg 45 mm from the ear. Teachers' checklist: Mantel, Cello Technique ch. 1; Potter, The Art of Cello Playing; Bunting.

Round 1 kept only the head centre 10.5 cm to the bass side of the neck's centre line; the face then sat in front of the pegbox
(hands lab r02) and the trunk's reach towards the tip moved the head another 3 cm onto the neck. Now a per-frame head guard tilts
the neck joints away (60 / 40 % neck_01 / neck_02) when the real head skin comes within 15 mm.

Knees: each leg turns about its hip-ankle axis (the foot stays planted) until the thigh / knee skin is 4 mm outside the cello's
built surface. Both knees were 14-20 mm INSIDE the body before (the outline check said "4.5 cm off"); now 8.3 / 7.3 deg, contact
6.6 mm (voxel accuracy). The endpin length is `props.hold.endpin_length_m` along `spec.body.endpin_part.axis` from the end button:
exactly what [instrument]'s separate SM_CelloEndpin needs.

### Left hand (round 1 base, still the method)

1. Hand frame from the neck at the hand's position: the knuckle centre beyond the played string on the treble side (48 mm + 0.3 x the
   string's distance from the treble string) and above the board (20 mm + 0.3 x that distance), the knuckle line along the string,
   the hand axis tilted over the board (22 deg + 9 deg per string from the treble side). This is the technique formula
   (thumb behind the neck, round hand, fingers square to the string, elbow out and forward). From the finger geometry: with MCP 45 /
   PIP 75 / DIP 30 deg the pad lies ~55 mm palmar of the MCP, which fixes the knuckles ~50 mm out and ~20 mm up.
2. The frame is refined per frame (6 DOF, Gauss-Newton, regularised 12 mm / 14 deg to the formula and 4 mm / 4 deg to the previous
   frame) with the arm and all fingers solved inside: pads on their stops, comfortable joints (MCP 25-65, PIP 35-95, DIP 5-50 deg,
   abduction within 15), thumb on its place, wrist near neutral, no reach shortfall.
3. Fingers: the stopping pad's skin (the soft support point of the end phalanx's real vertices towards the board, 0.35 mm
   temperature) on the top of the pressed string at the stop, 4 mm towards the nut from where the sounding length starts (the pad's
   contact patch); end phalanx 62 deg to the board; finger plane across the string; DIP ~0.55 x PIP when pressing. Lifted fingers
   hover over their next stop (the brain's hover height), relaxed curl (MCP 42 / PIP 62 / DIP 30). `down` between 0.5 and 1 lies
   between touching the free string and pressing it (guide fingers, drops).
4. Thumb: behind the neck opposite between fingers 1 and 2 (`neckPoint`, 12 deg towards the treble side of the back), pad lightly on
   the neck; in thumb position (`thumb.slide`) it travels around the treble edge of the board and lies across strings s and s+1 at
   its stop, end phalanx across the strings, resting (down 0.5) or pressing (1); the hand frame comes over the board.
5. Vibrato: the vibrating finger's stop moves by the pitch offset (0.5 x cents x sin(phase)); the hand moves 1.6 x as far along the
   string; kept fingers move with the hand; the joints absorb the roll.

### Bow (placement and hold, round 1 base)

Placement: at the sounding point the strings' circles give the hair line's angle for the level (tangent to the arc at a string,
the chord for a double stop, smooth in between) and the hair is pushed out until it touches the outermost circle (it cannot cut a
neighbour); the ribbon's string-facing surface touches; tilt about the hair axis with the lower edge as the contact; square to
the string + the planned skew. **u is the bow position at the instrument's centre line**: the contact on a string sits at
u + s / L (s = signed distance of the contact from the centre line along the hair), so crossings are pure rotations and the hair
never slides along its axis except by the planned speed. (With u as the literal contact coordinate every crossing would slide the
bow 16-20 mm.) Out of reach (see open problems), the bow is let off square about the contact by up to 10 deg so the frog comes
back towards the body; reported as `bow_skew_deg`.

Hold (cello): the hand placed by pedagogy — hanging over the stick's outer side, palm towards the player, knuckle line along the
stick, slanted to the tip; the fingers fall onto the stick wherever they meet it (soft-min distance to the stick surface = 0, a
weak preference for where around the stick, posture priors), the stick across the index's middle phalanx and the other fingers'
end joints; the thumb bent with its tip in the corner of the frog and the stick. Refined at a canonical stroke (mid bow, middle
strings) within 8 mm / 14 deg. Per frame: fingers flex at the frog and extend with 7 deg of pronation towards the tip, a small
refinement (8 mm / 10 deg, 4 mm / 4 deg per frame) for the wrist and the contacts. Bow arm: elbow out to the right, higher towards
the A string (the cello's arm levels run the other way from the violin's); trunk turn (up to 14 deg) and lean (7 deg) and clavicle
protraction (20 deg) when the hand is far.

### Left hand (round 2 changes)

* **Thumb position** (Mantel; Potter; Starker): the knuckle centre between the thumb's place and the middle of fingers 1-3
  (`tpKy` 0.55), 1 cm to the treble side, 5 cm above the board; the palm over the board; the hand's axis continues the forearm
  from the elbow the arm can reach (two passes, `tpFollow` 0.8: a straight wrist), elbow raised and forward (`tpPole`). Fingers
  stand arched on their tips (DIP >= 20 deg when pressing), a free pinky rests curled. The thumb lies on its side across the two
  strings at its stop. Round 1 put the knuckles 5.6 cm straight above the thumb (fingers 4-10 cm away) and bent the wrist 130 deg.
* With cellist_C's arms (0.467 m shoulder-wrist) the wrist in thumb position still extends 25-45 deg: at the octave her wrist is
  40 cm from the shoulder, so the elbow cannot come out to the side. A TEST rig with the directive's arm lengths (30.3 / 23.8 cm,
  not used for bakes) reaches 24 deg mean.
* **Harmonics**: `touch` -> the pad on the free string's surface (depth lerp(pressed, string top, touch)).
* **Collisions** on the real skin (per phalanx 15 skin samples, capsule radii from the skin: index 9.7 / 8.5 / 6.4 mm): no phalanx
  into the fingerboard (a pressing pad may be 2.5 mm "into" it: compressed skin beside the string), a lifted finger not into its
  neighbour (pressing neighbours may squeeze together); the hand frame rises / turns for them.

### Temporal coherence (no pops)

* Left hand: every finger and the thumb keep to the previous frame's branch: a proximal term, and if a joint still moves more than
  12 deg in a frame the step is re-solved from the previous pose (kept if the contact holds within 0.3 mm) or, for a lifted finger,
  velocity-limited (it lags a frame). Fingers dropping onto / lifting off the string within the frame (`down` changes by > 0.25:
  the fast musical drop of the quality bar) may move 40 deg. The thumb's CMC counts its three parameters together.
* Bow hand: the grip (hand in the bow frame + finger postures) is solved once per bake over bow position u (21 steps) x string
  level (7) by continuation (each cell warm-started from its neighbour and pulled to its posture, so neighbouring cells lie on
  one drape branch; where the arm falls short the fingers are solved at the hand's intended place). Per frame: bilinear lookup,
  arm IK, a stiff 4-iteration contact refinement; where the arm falls short the fingers keep the table's grip shape. 17 s per bake.
* Result (cello_demo): frames with a finger joint > 15 deg/frame 207 (r3) -> 17 (16 left: thumb transitions into / out of thumb
  position, 1 right), plus 25 fast drops.

### Bow arm (round 2)

* Measured leads (`PP_KINDS.lead` in src/train/procplay_rigs.js, mocap): cello knuckles 25 ms and the wrist joint 55 ms before
  the frog, the elbow's height 71 ms before a crossing; violin / viola 6 / 14 / 17 ms. The hand is placed where the bow will be
  25 ms later, the arm's wrist where it will be 55 ms later (the hand turns about the wrist so the knuckles stay), the elbow
  pole follows the level 71 ms ahead; offsets along the stick only, capped at 5 / 10 mm. The fingers on the actual stick absorb
  the difference (they may roll along it): the finger and wrist give at bow changes.
* Pronation with contact force: 2.5 deg/N (cello), 3.5 (violin) about the stick, on top of the frog -> tip pronation.
* Not done: pizzicato hold (right.*: bow in the palm, plucking finger), trills beyond the brain's `down` oscillation.

### Violin / viola (round 3)

`--player violin_right|violin_left --kind violin --score tools/musician/scores/violin_demo.json`, `--player viola_right --kind viola
--score tools/musician/scores/viola_demo.json` (the violin demo a fifth lower, `scores/viola_from_violin.mjs`, until [brain] writes a
viola demo). Hold (`violinHold`; Galamian, Principles of Violin Playing and Teaching; Flesch; Fischer, Basics):

* **Real collar skin.** The MetaHuman body mesh ends low at the neck: the neck's sides, the trapezius top and the collarbones exist
  only in the head mesh, and `bl_skin_extract.py` dropped that part ("the head mesh's collar overlaps the body"). Round 2's
  collarbone landmark therefore sat 8-10 cm low, on the chest, which forced a 6.7 cm shoulder rest and the scroll 20 deg up. The
  extractor now keeps head-mesh points carried by spine / clavicle bones wherever the body has no surface within 12 mm (~1000
  points per player).
* **Jawbone, not chin.** The chin-cup contact is the left mandible's lower edge 4-5 cm from the chin's centre (towards the angle
  of the jaw), found on the head skin relative to the chin's lowest point; the jaw sits 4 mm into the cup's centre (soft tissue,
  cup concavity).
* **Support, not a point.** The back's lower bout (with whatever rest or pad the player uses) rests on the left collarbone /
  shoulder: the smallest distance between the left upper-torso skin (above the upper sternum) and the back plate, measured as a
  height field under the back (5 mm cells; a nearest-point signed distance is wrong at the instrument's edges), equals the rest
  height, which is solved (prior 1.5 +- 1 cm, -8 mm .. 4.5 cm; negative = tissue and clothes compressed). The end button sits
  2.5 +- 2 cm left of the throat's midline; head (except around the jaw), neck and torso skin stay clear of the built violin
  (8 mm of soft-tissue give allowed).
* **Style** (stiff priors): neck 40 +- 4 deg left of ahead, scroll 5 +- 3 deg up, roll 35 +- 3 (28-46: the bass side up, so the
  bass edge of the lower bout clears the shoulder), head turn 30 +- 5, nod 6 +- 3 limited to 0-11 deg, tilt 5 +- 3.
* **Measured limit.** These MetaHumans have only 4-6 cm between the jawbone and the collarbone ridge (profiles in
  `T:\unreal\musician\motion\work\dev3`); the chin cup sits 5.4 cm (roll 30) to 6.2 cm above the back. A 2-4 cm shoulder
  rest would need the head lifted, so the solver ends at a thin pad with ~8 mm compression on all three bodies.

| player | scroll az / el | roll | head turn / nod / tilt | rest | jaw / support err |
|---|---|---|---|---|---|
| violin_right | 41.9 / 1.9 | 34.1 | 21.7 / -0.7 / 1.4 | -8.5 mm | 5.6 / 0.2 mm |
| violin_left | 36.7 / 4.6 | 31.5 | 24.1 / 2.0 / 2.1 | -8.2 mm | 3.6 / 5.5 mm |
| viola_right | 43.1 / 3.4 | 30.7 | 26.4 / 2.6 / 2.8 | -8.4 mm | 3.5 / 12 mm |

(round 2 violin_right: scroll 42 / 20 up, roll 17.5, head 24 / 23 / 9, a 6.7 cm rest.)

**Bow hand (violin / viola).** The explicit Franco-Belgian hold frame came from pedagogy alone; with the real arm it left the right
wrist 40-46 deg deviated, which in the hands lab read as the frog "pinched like a pencil". The reference grip now also asks for a
natural wrist at the canonical stroke (flex / 18, dev / 10 deg, the hand may turn 30 deg within the hold), the grip table weights
the wrist more (flex / 22, dev / 9; hand rotation within the hold 20 deg) and the bow-arm elbow pole weight dropped from 3.0 to
1.2. The pinky is no longer draped: it stands curved on top of the stick at [instrument]'s `frog.contacts.pinky` (draped, it hung
below the stick). Right wrist over the violin demo: flex 8 deg mean / p95 23, deviation 10 / p95 21 (round 2: ~40 deviated).

**Rest position.** The violin stands on the left thigh (`violinRest`, unchanged). The bow is now derived from a relaxed HAND
(`Performer.bowRestFromHand`): the forearm on top of the right thigh, the wrist neutral, the hand in its hold at the rest's bow
position (the grip table's cell); the forearm twist is picked so the tip stands up and forward clear of the head. The left hand
on the lap may turn around the neck (`ctx.rest`: frame freedom +40 deg, wrist weight x0.4): wrist flexion 70 -> 10 deg there.

**Rest <-> play in arm space.** Round 2 slerped the bow between the rest and the string and the hand followed rigidly: mid-way the
hand turned ~180 deg against the forearm within 0.2 s (it was also the moment the bow's tip side flipped, because the side was
judged on the violin while it turned over: now frozen from the playing hold). Now the wrist travels on a cubic arc (lifted 8 cm
forward, 5 cm up), the elbow's direction and the hand's rotation relative to the forearm are interpolated (the hand turns near the
thigh: late on the way down, early on the way up), and the bow follows the hand (`BowHand.holdFromHand`). The arm's elbow swivel
keeps to the previous frame's branch (`Arm.solve` option `center`). Over the violin rest window: right wrist max 35 / 30 / 17 deg
(flex / dev / twist), no flips.

**Left hand.** VIOLIN_LH as in round 2 (index base at the E side of the neck, thumb at -50 deg on the G side opposite 1-2,
fingertips 70 deg), the elbow under the instrument swinging right for the lower strings. In 3rd-5th position the base of the hand
rests against the upper rib (a guide): the violin family has no heel clearance (an air-gap term pushed the hand off the stops:
0.5 mm mean error vs 0.002 without).

### Round 3: cello and checks

* **Body E.** [characters] rebuilt the cellist with joint arm lengths 30.1 / 23.9 cm (shoulder-wrist 0.540 m, was 0.467):
  `rigs/cellist.json` and `cellist_skin.json` re-extracted from `cellist_E_mh_body.fbx`. The bow-arm reach shortfall is gone, and
  with it the compensation that let the bow off square by up to 10 deg where her arm fell short (removed). Trunk turn and
  shoulder protraction towards the tip stay: players use them.
* **Heel of the hand** (cello): the heel / palm / wrist skin (vertices >= 70 % on the hand and metacarpals, or on the forearm and
  its twist bones) keeps 8 mm from the instrument's body (built-mesh points below the neck heel, without the fingerboard's
  overhang): in thumb position at the octave it lay on the upper bout's rib. Now >= 7.5 mm in the thumb-position window.
* **Bow contact check** (`Performer.bowCheck`, all frames with the bow on the string): the hair's string-facing surface line against
  each played string's axis: `bow_gap_mm` (hair to string surface), `bow_contact_from_bridge_mm` (+ = fingerboard side) and
  `bow_sounding_point_err_mm` (vs sound_point x L). This answers the BowContact camera's look (bow "on the bridge"): see Results.
* **Thumb base hooking** over the board's treble edge in thumb position is now measured (`hook_mm` in the QA debug); a corrective
  term made the stops worse (max 19 mm) and was left out: the hook is a transition artefact (mean 0.2 mm, max 9 mm).

### Round 4: bow arms, violin plane and hold, thumb-position transition, rest, pizzicato

**Cello bow arm on body E.** Round 3's regressions (right wrist deviation p95 37 deg, a 16 mm reach shortfall, grip 3.2 mm)
had three causes, each fixed at its source:

* The grip table was solved on the body without the trunk turn and shoulder protraction the frames use, so at the tip of the A
  string its cells had the arm out of reach and kept a 13 mm / 60 deg off grip. The table now uses the same `trunkReach` and
  `reachClavicle` per cell as the frames.
* The arm IK chose the elbow swivel with its own wrist cost, where flexion was cheap (55 deg scale against 22 for deviation): it
  raised the elbow and bent the wrist, and the grip refinement could not undo it. The bow arm now passes 25 / 20 deg
  (`BowHand.armSd`). This also keeps the violin's wrist natural with the flatter instrument (below).
* Near full extension a few cm of trunk sway changed the wrist by 40-60 deg against a fixed table grip. Per frame the hand now
  gives within the hold (`solveTable`: 6 DOF, regularised 5 mm / 10 deg to the table and 1 mm / 1.5 deg to the previous frame)
  turning about the thumb's place, with the thumb, the placed pinky and the index kept on the stick; the bow fingers are
  velocity-limited to 12 deg per frame (the violin's ring finger on the frog face otherwise flipped drape branches).

The A string is the far string for the bow arm (the instrument agent's `treble_side` +x, the player's left), so its frog end
sits furthest forward: 43 cm in front of the shoulder at the tip. Players reach it by leaning in and turning; the trunk now turns
up to 15 deg and leans 8 deg there (was 12 / 4). That lean pushed the chest into the static cello, and the chest already went
up to 15 mm into the cello's back in round 3 from sway alone, so **the cello now rocks with the player**: it turns about its
endpin tip with the chest contact (the hold solved at t = 0 stays the reference). Torso-to-cello clearance in the tip passage:
-12 mm (static) -> +11 mm.

**Left hand (cello).** The hand frame lifts mid-way through a thumb-position transition (18 mm along the board normal, 7 mm to
the treble side, sin-shaped in the slide), so the thumb comes up from behind the neck around the treble edge with its base over
the edge; the thumb chain keeps its base above the edge's height (`edgeHook` term). A hook term in the frame solve (round 3's
idea, retried) fought the stops and was dropped again. Pressed fingers keep to the previous frame through a ladder of proximity
weights (`coherentStep`: 0.6, 0.3, 0.15, 0.07; the first that holds the stop within 0.3 mm wins) instead of one strong pull
that often missed and took the branch jump. The remaining 27 pop frames (round 3: 36) are pressed index / pinky turns while the
hand moves its set string with a barred index (49-55 s) and thumb-position entries; they depend on the solve history (window
bakes of the same seconds show none), see open problems. Not changed: a squeeze limit between pressing neighbours (tried: it cost
stop accuracy; the 4 mm `finger_overlap_mm` is the metric's 4 mm search radius on fingers lying side by side, not visible
interpenetration in the close-ups).

**Violin / viola bow plane.** Round 3 rolled the violin 34-35 deg; the bow then stood 61 deg tip-up on the E string and 15 deg on
the G string, and in the hands lab the E-string bow looked steep. Measured violin posture puts the instrument's lateral axis
about 20 deg from the player's horizontal plane (Frontiers in Psychology 2022, doi 10.3389/fpsyg.2022.1017039), so the roll prior
is now 20 +- 4 deg (14-30). With the bridge arc's 45 deg between G and E the bow at roll 20 runs from level (G) to 45 deg tip-up
(E), and the hold solves to roll 27 / 20 / 15.5 deg on the three bodies (the jaw contact pulls violin_right's up). Elbow levels
(violin_right, mid-bow, joint heights): G +15 cm above the shoulder joint, D +7, A -2, E -11 cm, the E-string elbow about level
with the bow. Lower / stiffer elbow poles were tried: the elbow came down only 2-5 cm and the wrist flexed 40-50 deg at the tip,
so the round-3 pole stays; the high G-string elbow is mostly the instrument's height on these bodies.

**Violin hold: no shoulder rest.** A real pad (>= 3 mm) or a lifted left shoulder were tried: the support contact on these bodies
is carried by `spine_04` skin (not the clavicle), so the lift stayed ~0, and a pad pushed the jaw 11-13 mm off the chin cup
(4-6 cm between jawbone and collarbone ridge; teachers' numbers presume 8-10). The hold is now a player without a rest: the back
on the collarbone over a thin cloth with at most 4 mm tissue give in the solve (round 3: 8.5 mm), the chin may lift up to 4 deg,
head tilt prior 7 +- 4 deg.

| player | roll | scroll az / el | head turn / nod / tilt | tissue give | jaw / support err |
|---|---|---|---|---|---|
| violin_right | 26.9 | 36.8 / 2.1 | 29.2 / -4.1 / -0.8 | 4.6 mm | 8.0 / 2.4 mm |
| violin_left | 19.9 | 41.5 / 3.2 | 26.8 / 3.9 / 2.9 | 5.4 mm | 2.5 / 2.2 mm |
| viola_right | 15.5 | 40.7 / 2.4 | 26.4 / 2.7 / 2.9 | 4.0 mm | 6.0 / 1.4 mm |

**Rest position.** Lifted fingers in rest are loose (their hover place weighted like a free finger) and their skin keeps 2 mm off
the instrument's real surface (`instCloud`: neck, board edge, upper bout). In the QA close-ups the hand holds the neck with the
fingers draped over the board; the `skin_into_board` maximum of ~7 mm in rest is the gripping palm against the neck's side.

**Pizzicato** (`right.*`; demo: the brain's `features.json`, cello and violin, 23.3-27 s, pluck point 0.212 of the string from
the bridge = 36 mm up from the cello's fingerboard end). The bow is carried in the hand with its frog over the end of the
fingerboard above the plucked string; the plucking finger's real pad goes to the pluck point (reach: hovering 15 mm above ..
on the string; pull: the string drawn sideways by `depth` at the release); the hand (with the bow) turns about that pad for the
most natural forearm twist (the frog grip carried there left the forearm 95-130 deg supinated; now -50 to -55 deg on the cello);
violin / viola: the thumb leaves the frog and braces on the fingerboard's treble corner, counted in the hand's turn. Arco <->
pizz follows `right.blend` with the wrist on an arc lifted 6 cm off the strings. Cello: pluck pad on the point within 0.01 mm.
Violin: pad 13 mm and thumb 9-18 mm off their places (the hand cannot satisfy both with this turn-only placement); pops in the
transitions (cello 12, violin 14 frames, right index / thumb). Bakes `T:\unreal\musician\motion\work\dev4\r6\pizz_{cello,violin}`.

Round 4 bakes `T:\unreal\musician\motion\bake\musicians_r6\` (LATEST.txt): the same four takes as round 3. 30 fps, 185 ms
(violins) / 270 ms (cello) per frame.

| metric (all frames) | violin_right | violin_left | viola_right | cello (E) |
|---|---|---|---|---|
| stop error, sounding finger: mean / p95 / max (mm) | 0.015 / 0.10 / 4.2 | 0.017 / 0.11 / 1.1 | 0.028 / 0.14 / 1.5 | 0.037 / 0.05 / 10.2 |
| thumb contact mean (mm) | 0.28 | 0.50 | 0.93 | 0.72 |
| frames with finger pops (> 15 deg/frame, not a drop) | 3 | 3 | 5 | 27 |
| skin into strings mean (mm) | 0.003 | 0.002 | 0.008 | 0.010 |
| left wrist flexion mean / p95 (deg; rest included) | 20 / 34 | 20 / 34 | 25 / 39 | 15 / 23 |
| right wrist flexion / deviation mean (deg) | 12 / 16 | 7 / 8 | 5 / 9 | 9 / 4 |
| right wrist deviation p95 / max (deg) | 35 / 44 | 19 / 43 | 20 / 40 | 8 / 13 |
| bow grip contacts, worst finger mean / p95 (mm) | 1.3 / 3.0 | 1.1 / 3.0 | 0.9 / 1.9 | 1.0 / 2.1 |
| bow-arm reach shortfall max (mm) | 0 | 0 | 0 | 0 |
| bow hair to string gap mean / max (mm) | 0.024 / 0.83 | 0.024 / 0.83 | 0.031 / 0.88 | 0.029 / 0.94 |
| bow contact from the bridge, mean (mm) | 24.6 | 24.6 | 29.2 | 56.7 |
| sounding point error mean / max (mm) | 0.09 / 0.68 | 0.09 / 0.68 | 0.10 / 0.92 | 0.11 / 1.6 |
| thumb-position hook mean / max (mm, slide > 0.3) | - | - | - | 0.01 / 12.9 |

Hands lab: m5 (round 3's bake, frames 660-960) `T:\unreal\musician\renders\m5\index.html`; m6 (this bake, frames 120-480)
`T:\unreal\musician\renders\m6\index.html`. QA renders and window tests: `T:\unreal\musician\motion\work\dev4\`.

### Round 5: an open violin hand, thumb by position, no crossing fingers, lifted fingers higher, pizzicato

**Violin / viola left hand: from a fist to an open frame.** The hands lab (m6, violin_right f330, 7th position) showed a clenched
fist. Measured on the probe (`_t_lh.mjs`): MCP flexion 13-35 deg, PIP 87-105 (at its limit), DIP 50-77, the wrist flexed 26 deg, the
index base 12-19 mm off the neck. A real violinist's hand (pedagogy; the user's and a Commons reference photo): the wrist straight, the
fingers arching from the knuckles with PIP ~90 and a clearly smaller end joint, fingers separated, the index base lightly at the neck,
the thumb soft and pointing up the neck. Changes (VIOLIN_LH):

* the hand's axis follows the forearm from the elbow the arm reaches (`follow` 0.8; as the cello's thumb position does): wrist
  flexion 26 -> 4-12 deg;
* fingertips at 55 deg to the board (70 forced the end joint to hook), DIP ~0.35 x PIP when pressing (0.55 hooked it), comfort bands
  MCP 25-70 / PIP 40-95 / DIP 5-40 weighted 1.5;
* the radial side of the index base 1.5 mm from the neck's measured section (`Instrument.neckDist`), soft (sd 7 mm: tighter cost
  stop accuracy, p95 0.15 -> 0.3-0.6 mm in full bakes), fading out from 4th position;
* high positions: the knuckles 15 mm higher and 6 mm nearer the played string, the hand leaning 15 deg over the board (7th
  position: wrist 64 / 45 deg flexion / deviation before, 8 / 3 after; stops 2 mm -> 0.14 mm in that window);
* lifted fingers pull the frame less (`hoverSd` 8 mm) now that they hover higher; the palm / web skin is kept within 1.5 mm of
  the board's slab (it reached 7 mm at the board's edge).

**Thumb by position (violin / viola; user feedback; Galamian, Flesch, Fischer).** 1st-3rd position: opposite fingers 1-2 on the
neck's G side (phi -50 deg); from 4th position it travels with the hand to the heel and stays there (the base of the palm meets the
rib); from 5th up (`thumbHigh` 7 -> 11 semitones) it goes round under the neck at the heel (phi -10 deg, 16 mm above the heel line),
its side against the junction of neck and body while the hand goes over the shoulder. Cello unchanged: the thumb stops at the heel
in 4th position, then thumb position.

**Fingers never cross (user feedback, twice).** The first version (an along-the-string tip order, only when a finger was lifted)
reported 0 crossings while the hands lab m7 showed violin_right's index tucked under the middle finger in 7th position (frames
276-298; both fingers pressed). Now, measured and enforced on the real skin for pressed and lifted pairs alike (in
lefthand.js `sepViol`):

* lateral order in the hand's own frame: along the knuckle line (index -> pinky) the later finger's tip, distal phalanx, DIP and
  middle phalanx stay at least 7 mm beyond the earlier finger's (4 mm when both press);
* no skin into the neighbour: the middle / distal phalanx skin samples of either finger against the other's capsules, both
  directions (3 mm squeeze allowed between two pressing fingertips side by side, 0.5 mm otherwise);
* as stiff as a pressing pad's position (1 / 0.1 mm), in the sequential solve against the previous finger and then in up to three
  symmetric Gauss-Seidel sweeps against both neighbours (lifted fingers re-solved first); a velocity-limited lifted finger that
  would cross takes the fast move; lifted fingers' targets are kept in finger order before the solve;
* in high positions a semitone is 8-12 mm, less than two fingertips: a pressed finger whose bridge-ward neighbour on the same
  string presses closer than 9-13 mm lifts just off its stop (the pitch is the bridge-ward stop's; players do not keep the
  lower finger down there). First-position semitones (16 mm) keep both down.

Metric `frames_with_crossed_fingers`: lateral order violated by > 0.5 mm or neighbour skin > 3.5 mm in (split lifted / pressed).
With the constraint switched off (SEP_OFF) the m7 passage (8.5-11 s) has 72 of 76 frames crossed; with it 0.

**Lifted fingers higher (user feedback, `src/musician/tracks.js` TIMING.hover).** Free fingers 2.2 / 2.4 / 2.5 cm above the free
string (violin / viola / cello; was 0.9-1.2), prepared x0.45 (~1 cm over the next note), fast passages x0.75, rest x1.2.

**Hand set over the pressing fingers (cello 49-55 s).** The frame's string is pulled halfway from the brain's set string to the
strings the pressing fingers hold (`setFromFingers` 0.5): with a barred index across G-D and the pinky on G while the set string
moved to D, the frame had left them and they flipped (window 48-56 s: pops 11 -> 1, max stop error 3.2 -> 0.001 mm).

**violin_right's bow.** Its hold rolled the violin 27 deg (the jaw pulled it; the others 20 / 15.5): on the E string the bow then
stood 54 deg tip-up and at the tip the hand dropped to hip height. `VIOLIN_STYLE_BY_BODY.violin_right` keeps the roll at 20 deg
(jaw error 8.8 mm, unchanged in kind). The right wrist's long stretches of 25-44 deg sideways bend were not the roll: the bow-arm
swivel and the grip table now weigh deviation more (violin / viola: arm devSd 10, table 6 deg, the hand may turn 35 deg in the
hold): deviation 30 -> 10 deg, flexion 11 -> 22 (a hand dropped from the wrist), grip 2.4 -> 0.9 mm (window 0-6 s).

**Pizzicato.** A 6-DOF hand solve (warm-started frame to frame) puts the plucking pad on the pluck point and (violin / viola) the
thumb on the board's corner: pad 0.00 mm, thumb 0.00-0.04 mm at full pizz (round 4: 13 mm / 9-18 mm). The hand anticipates the
arco -> pizz switch (the brain's blend rises in ~0.1 s: the motion's blend is the larger of it and its mean over the next 0.2 s),
and around a switch the right finger joints turn at most 12 deg per frame: right-hand pops 14 / 12 -> 0 / 0 (violin / cello).

**Contact style (brain round 3).** The motion now takes `fingers[i].contact.approach` as each finger's end-phalanx angle to the board
(clamped 20-85 deg; without it the style's 55 / 62 deg) and turns the hand frame about the string by `left.tilt` (+ brings the
pinky's knuckle towards the board). `flat` is used only through `approach` (no cap against neighbouring strings yet); `lean` and
`slant` are not realised yet. On the test windows this was neutral (fast passage stop p95 0.16 -> 0.32 mm, crossings 0). It is
not in the musicians_r7 bake / lab m7 (baked before).

**Engine API** (above, "Motion: engine API") for [integration]: `basePose` / `ref()` / `carryHold`, `bake.mjs --base-follow`.

**Results (round 5 bakes `T:\unreal\musician\motion\bake\musicians_r8\`, LATEST.txt; musicians_r7 = the same before the real-skin crossing constraint;** the four demo takes as before + `pizz_cello` /
`pizz_violin` = the brain's features.json 20-30.5 s). Compare with round 4's table below.

| metric (all frames) | violin_right | violin_left | viola_right | cello (E) |
|---|---|---|---|---|
| stop error, sounding finger: mean / p95 / max (mm) | 0.144 / 0.62 / 7.1 | 0.156 / 0.66 / 4.9 | 0.221 / 1.22 / 8.4 | 0.106 / 0.62 / 12.8 |
| thumb contact mean (mm) | 1.03 | 0.94 | 1.66 | 1.12 |
| frames crossed on the real skin (lifted / pressed pairs) | 6 / 42 | 3 / 16 | 8 / 31 | 0 / 0 |
| lifted fingers above the strings, mean / p95 (mm) | 16.9 / 27.1 | 17.3 / 27.0 | 18.0 / 25.4 | 21.4 / 27.0 |
| frames with finger pops (> 15 deg/frame, not a lift / drop) | 150 | 148 | 137 | 59 |
| left wrist flexion mean / p95 (deg; rest included) | 10 / 20 | 9 / 17 | 10 / 18 | 17 / 30 |
| right wrist flexion / deviation mean (deg) | 10 / 5 | 17 / 7 | 9 / 5 | 9 / 4 |
| right wrist deviation p95 / max (deg) | 13 / 39 | 17 / 32 | 14 / 31 | 8 / 13 |
| bow grip contacts, worst finger mean / p95 (mm) | 0.7 / 1.3 | 0.8 / 1.5 | 0.9 / 1.7 | 1.0 / 2.1 |
| skin into board mean / p95 (mm) | 1.5 / 7.0 | 1.2 / 6.9 | 1.4 / 7.0 | 0.0 / 0.0 |
| pizz (full pizz): pluck pad / thumb on the board corner (mm) | 0.00 / 0.00-0.04 | - | - | 0.00 / - |

Round 4 for the same rows: stops p95 0.10-0.14 mm (violins), pops 3 / 3 / 5 / 27, lifted fingers ~7-12 mm, left wrist 20 / 20 / 25 /
15 deg, right wrist deviation p95 35 / 19 / 20 / 8 deg, grip 1.3 / 1.1 / 0.9 / 1.0 mm. musicians_r7 (before the real-skin crossing
constraint): stops p95 0.07-0.35 mm, pops 23 / 32 / 30 / 36 - but the index went under the middle finger in 7th position (lab m7).
The crossing constraint as it stands costs stop accuracy (p95 0.6-1.2 mm) and makes end joints flip (pops 137-150 on the upper
strings): see open problems.

### Round 6: one joint solve of the hand and fingers, contact style, thumb on the body, pizz arm, rest

**One solve per frame (`LeftHand.solveJoint`).** Round 5 placed the hand frame in an outer search and solved each finger on its
own inside it, then re-solved neighbours that crossed one at a time. In high positions a semitone is 8-12 mm on the violin, less
than two fingertips, and that order of solving could not fit the fingers: either they crossed or the re-solves flipped end joints
(pops 137-150 per take, stop p95 0.6-1.2 mm). Now one damped least-squares problem per frame holds 28 unknowns - the hand frame
(3 translation, 3 rotation), the elbow's swivel, the four fingers (4 each) and the thumb (5) - and every term at once:

* stops: the pad's skin support point on the pressed string, 0.1 mm scale (hard);
* no crossing / no penetration between neighbours on the real skin: the lateral order of tip, distal phalanx, DIP and middle
  phalanx along the knuckle line (>= 4 mm when both press, 7 mm otherwise) and EVERY middle / end phalanx skin sample against the
  neighbour's capsules (3 mm squeeze allowed between two pressing fingertips) - one residual per sample, 0.1 mm scale (hard);
* no touch on the neighbouring strings for a pressing finger (its skin >= 0.2 mm from the free strings at +-1 it does not play;
  hard): this is the cap on how flat a finger may lie;
* the brain's contact style (below), comfort bands, DIP ~0.35 x PIP, hover posture for lifted fingers, board / instrument
  penetration, the wrist (flexion / deviation, hinge beyond 15 deg deviation and 45 deg flexion), the technique frame and
  the index base / palm terms of round 5;
* temporal coherence: warm start from the previous frame (the branch stays), a pull to it, and a velocity hinge - no finger joint
  turns more than 10 deg per frame (40 deg for a finger dropping onto / lifting off the string within the frame), the thumb 12
  (up to 40 while it travels into thumb position).

The frame is now free to turn, roll and spread so the fingers fit, which is what players do in high positions. The Jacobian is
built by blocks (a finger's parameters touch only its own residuals and its two neighbour pairs), so a frame costs about 7 full
evaluations per iteration instead of nested solves; the bake got faster (violin 241 -> ~100 ms/frame). The round-5 solve still
seeds the first frame of a take and is kept for comparison (`LH_R5=1`).

Three things had to be smooth for the least-squares steps to work, each found by stepping a stuck frame:
* separation as one residual per skin sample (a single max() over the samples stalled the solve with a 4 mm stop error);
* the elbow swivel as a variable (the arm solver's own coarse swivel search inside every evaluation jumped between branches);
* a smooth signed distance to the instrument's point cloud (`PointCloud.sdf`, a Gaussian-weighted moving-least-squares surface)
  instead of the nearest point (its sign flips between neighbouring surface points) and instead of the board slab's depth
  cut-off (the hand around the neck in rest position sat right at it: a 55-unit cliff in the cost within 0.1 mm).

**Finger contact style (the brain's round-3 contract).** Per finger the end phalanx's direction from the tip towards the DIP is a
target: `approach` sets its angle to the board (flat -> pad, upright -> tip); `lean` rolls it about the string (+ the finger's
body over the higher neighbour; the finger comes from the side its knuckle is on, so leaning that way lowers it, away raises it;
1 = 15 deg); `slant` tilts it about the across-string axis (+ body towards the bridge; 1 = 15 deg), which also rolls the pad so the
string meets the side of the pad - Fischer's fan, and the way semitone neighbours stand side by side in high positions. The
finger plane turns with the slant. The contact point is the end phalanx's skin point deepest towards the board, so a flatter
finger slides the contact along the real skin from the tip towards the pad by itself; `flat` is capped by the no-touch on the
neighbouring strings. Metrics: `contact_from_tip_mm` (the contact's distance behind the tip along the end phalanx),
`contact_vs_flat` (that distance per band of the brain's flat), `contact_style_angle_err_deg` (realised vs requested end-phalanx
angle), `neighbour_string_clearance_mm`.

**Thumb in high positions (violin / viola).** From 5th position up the thumb's proximal / distal phalanx skin is pulled onto the
instrument's real surface at the neck heel / body junction (touching ~1 mm, never into it; smooth SDF on the built mesh) on top of
its place under the neck. Metric `thumb_to_instrument_high_mm`.

**Pizzicato arm (violin / viola).** Lab m7c showed the right forearm across the face: the bow arm's pole had put the elbow 26-30 cm
above the shoulder. The pizz hand solve now uses an elbow pole down and out to the right and two terms: the elbow at most 4 cm above
the shoulder, the forearm at least 17 cm from the head's centre (`PZ_EZ`, `PZ_HC`).

**Rest position.** The palm / index base / web skin (every second hand-skin point) is kept out of the real neck / board / upper
bout (smooth SDF, 0.5 mm clearance in rest); round 5 left the index base and the thumb 5-7 mm into the board's edge.

**Cello.** The thumb anticipates thumb position both ways (the motion's slide is the brain's, moved towards its mean over the next
0.25 s; the brain's slide changes in 3-4 frames and the thumb swung up to 40 deg per frame round the board's edge); the elbow's swivel
pull (`phiArm`, violin / viola 20 deg) is off on the cello (it cost stop accuracy there). The first frame of every take or window is
settled by six joint solves without temporal terms after the round-5 seed (a cold seed was 10 mm off and crawled back over 30 frames),
so short test windows are now representative.

**Results (round 6 bake `T:\unreal\musician\motion\bake\musicians_r9\`, LATEST.txt; same takes as round 5).** Round 5 (musicians_r8) in brackets.

| metric (all frames) | violin_right | violin_left | viola_right | cello (E) |
|---|---|---|---|---|
| stop error, sounding finger: mean / p95 / max (mm) | 0.03 / 0.12 / 0.97 (0.14 / 0.62 / 7.1) | 0.04 / 0.13 / 1.6 (0.16 / 0.66 / 4.9) | 0.06 / 0.29 / 1.7 (0.22 / 1.22 / 8.4) | 0.08 / 0.41 / 3.7 (0.11 / 0.62 / 12.8) |
| frames crossed on the real skin (lifted / pressed) | 0 / 0 (6 / 42) | 0 / 0 (3 / 16) | 0 / 0 (8 / 31) | 0 / 0 (0 / 0) |
| frames with finger pops (> 15 deg/frame, not a lift / drop) | 3 (150) | 15 (148) | 21 (137) | 29 (59; 32 of 34 pop bones are the thumb in / out of thumb position) |
| thumb contact mean (mm) | 0.76 (1.03) | 0.83 (0.94) | 1.79 (1.66) | 0.70 (1.12) |
| thumb to the built instrument from 5th position, mean / p95 (mm, - = into) | -1.0 / -0.5 | -1.2 / 0.1 | -4.3 / -1.6 | - |
| lifted fingers above the strings, mean / p95 (mm) | 17.0 / 22.6 | 17.0 / 23.0 | 17.5 / 24.8 | 20.7 |
| left wrist flexion mean / p95, deviation mean / p95 (deg) | 15 / 25, 13 / 18 (10 / 20, 12) | 18 / 29, 12 / 18 | 20 / 33, 13 / 20 | 14 / 53, 13 / 18 (17 / 30) |
| contact behind the tip by the brain's flat 0-0.2 ... 0.8-1 (mm) | 1.2 1.6 1.9 2.3 2.9 | 1.2 1.6 1.8 2.3 2.9 | 1.1 1.5 1.9 2.3 2.9 | 0.7 0.9 1.2 1.9 5.0 |
| end-phalanx angle vs the brain's request, mean (deg) | 5.6 | 7.1 | 5.1 | 6.4 |
| skin into board mean / p95 (mm) | 0.01 / 0 (1.5 / 7.0) | 0.07 / 0 (1.2 / 6.9) | 1.2 / 6.8 (1.4 / 7.0)* | 0.02 / 0 |
| ms per frame | 98 (241) | 102 (238) | 102 (228) | 262 (365) |

(*) The viola's value is the board-slab metric seeing the middle finger's knuckle under the board's overhang beside the neck (it
counts 0.2-7 mm below the board's top inside its width); the solver's real-surface check finds it outside.
Violin pizz (pizz_violin, full pizz frames): pluck pad 0.00 mm, thumb on the board corner <= 0.8 mm; elbow ~2.5 cm below the shoulder
(round 5: 26-30 cm above), forearm >= 22 cm from the head's centre (12 cm). Window checks (2-6 s): the 7th-position passage 0.04 / 0.07
/ 0.28 mm, 0 crossings, 1-4 pop frames (round 5 there: 0.38 / 1.07 / 4.4 mm, 11 pops); cello thumb-position window 8-11.5 s 0.04 /
0.13 / 1.0 mm (round 5: max 10).

Quick lab (SPEED POLICY: review quality, 960x540, short windows): m9 (the user-flagged 7th-position frames 270-300, three players,
LeftHand + LeftHandThumb), m9c (violin_right long vibrato 1040-1100), m9d (violin pizz 120-180, Wide), m9e / m9b (cello thumb-position
exit, fast passage). Before / after strips of the flagged frames: `T:\unreal\musician\motion\work\dev6\look\ba_<player>_LeftHand.jpg`.


### Round 7: an open hand over the board in high positions, a straight cello wrist, the thumb-position dome, a visible flat pad, pizz bow

Short windows (SPEED POLICY: `quick.sh --bake-only` + Blender QA stills; work dir `T:\unreal\musician\motion\work\dev7`, `sweep.sh`
runs variants of `LH_STYLE` in parallel), full takes only at the end (bake `musicians_r10`).

**High positions, violin / viola: the hand over the board, free fingers lifted and open (coordinator review of m9).** Measured on the
7th-position window (violin_right 9-10.6 s, E string, finger 1 at semitone 12): the base knuckles sat 45-60 mm beyond the board's treble
edge at the board's height, and pressing fingers had to curl to the PIP limit (100-105 deg) to reach the strings; lifted fingers were
pulled onto hover points (2 cm over their next stops) right beside the knuckles and curled the same way: the "compact clump". The
technique frame itself was not the cause (its knuckle centre is 11 mm beyond the edge, 19 mm up): an 80 mm finger cannot land on a
stop 25 mm from its knuckle without curling to its limit, so every solve pushed the knuckles away (ablating each residual group in
turn - thumb, separation, contact style, palm, wrist, comfort bands, hover - left them 33-41 mm out). What a player does instead is
raise the knuckles so the fingers come down steeply and round. Changes (`VIOLIN_LH`, joint solve):

* `highHand` (from 6th position, full from 10 semitones): every base knuckle at least 36 mm above the board's top (+4 mm towards the
  pinky) and at most 40 mm beyond its treble edge (3 mm scale);
* `highOpen`: a lifted finger in high positions is not pulled onto its hover point (its place weighed x0.05 free / x0.3 prepared), it
  takes an open rounded posture (MCP 20 / PIP 45 / DIP 15 deg, weight 0.8) and its end phalanx's lowest skin stays at least 26 mm above
  the board's top (2 mm scale) - clearly lifted, curved, above the string (user's photos);
* tested and left off: the elbow swinging further under in high positions (`highPole`; violin_right fine, violin_left 49 crossed frames);
  the hand axis leaning further over the board (`high.gamma` 35-50, `follow` 0.3-0.4: wrist 40-47 deg).
* viola (`VIOLA_LH`): its solve is bistable in high positions - the violin's targets put the thumb 45 mm off its place and the wrist at
  41 deg; it uses a lower, softer knuckle target (20 mm, 8 mm scale) with the same open lifted fingers.

Window (violin_right 9-10.6 s), round 6 -> round 7: knuckles 0 -> 29-38 mm above the board, lifted fingers' PIP 100 -> 58-63 deg, pressing
fingers' PIP 104 -> 91, wrist flexion 9 -> 7-9 deg, stops p95 0.11 -> 0.05 mm, crossed frames 0 -> 0. violin_left the same window: knuckles
30 mm, lifted PIP 59, stops p95 0.05 mm, wrist 12 deg.

**Thumb in high positions.** From 5th position the thumb's place target (0.5 mm scale) gives way to its resting contact on the built
surface (place weight 2000 -> 400 /m, viola 200): the viola's place lies 7-12 mm from what the hand reaches there, and pulling to it
pressed the thumb ~4 mm into the neck. Window: viola thumb to the built instrument -4.3 -> -0.8 mm, violin_right -1.0 -> -0.4 mm.

**Violin left wrist.** The wrist flexion sd 15 -> 10 deg; with 8 joint iterations that cost the stops (window 3-7 s: p95 0.13 -> 0.56 mm),
with 14 iterations (`jit`, violin / viola) the stops keep their accuracy: flexion 16 -> 11 deg mean, stop p95 0.13 -> 0.12 mm.

**Cello 48-53 s (barred fifths): wrist straight.** The heel-of-hand clearance to the upper bout (8 mm at 0.5 mm scale) was the largest
frame residual there (26.8 at 50.5 s): it pushed the palm off the body and the wrist broke back 40-70 deg to keep the barred index on
the strings. Now 4 mm at 2 mm scale and the wrist flexion sd 25 -> 16 deg (`CELLO_LH`): window 49-52.5 s wrist flexion mean / p95
42 / 67 -> 2 / 6 deg, stops p95 0.24 -> 0.02 mm (QA stills `look\cello_barre.jpg`: forearm and hand in line). The solve is history-
sensitive there (a window starting at 49.5 s instead of 49 s lands in the bent-wrist branch, 30-45 deg): see the full take.

**Flat pad visible.** The rig's fingertip is round and rigid, so the brain's approach for a flat pad (e.g. 37 deg at flat 0.95) only moved
the contact 1-3 mm behind the tip. From flat 0.45 (full at 0.9) the end phalanx's target angle goes towards 12-15 deg to the board,
the end joint straightens (-5 deg instead of 0.35 x PIP) and the angle term weighs up to 2x (`flatPad`); the no-touch rule on the
neighbouring strings still caps it. Windows: violin long vibrato (34.5-36.7 s) contact at flat 0.8-1: 2.9 -> 5.8 mm behind the tip,
0.6-0.8: 2.1 -> 3.3 mm; cello barre (flat 0.95, with the straight wrist) 1.1 -> 3.3 mm.

**Cello thumb position: the dome.** Lab m9e f280-288 showed the hand lying flat over the board (palm centre 4 mm above it) with straight
free fingers (PIP 34). Now in thumb position the palm centre stays at least 40 mm above the board (`tpDome`) and the free fingers take an
arched posture (MCP 50 / PIP 90 / DIP 45, weight 1.2; `tpCurl`): window 8.5-11.5 s stops p95 0.04 -> 0.05 mm, max 0.36 -> 0.39; QA
`look\ctp3_25.jpg`: thumb across the strings, fingers arched over it, palm raised.

**Violin pizz.** The carried bow followed the hand's turn with nothing about where it points, and lay along the violin's neck; the pizz
elbow pole (down) brought the forearm up in front of the face. Now the pizz hand solve and its turn search also keep the bow's tip up
(tip direction z >= 0.6) and not along the neck towards the scroll, the knuckles >= 11 cm from the face above the chinrest, and the pole
goes out to the right and less down with the elbow no higher than the shoulder: the forearm comes in from the side and the bow stands
upright beside the violin (QA `look\pz2_50.jpg`), pluck pad and thumb anchor unchanged.

**Metrics added:** `high_position` (frames from 6th position, violin / viola): knuckle height above the board / beyond its treble edge,
PIP of lifted and of pressing fingers, lifted fingers' clearance.

**Thumb speed (violin / viola).** Full takes with the above showed the thumb popping 15-22 deg per frame entering / leaving high
positions (violin_right 19, violin_left 22 pop frames, nearly all `thumb_0x_l`): its per-joint limit was 12 deg per frame on three
joints. Now 7 (`thumbVLim`): 19 -> 3 and 22 -> 3 pop frames. A softer thumb place for the violin (400 /m) let the thumb wander 5-7 cm off
the neck at 41-44 s (semitone 13, pinky stopping at semitone 18): the violin keeps 2000, the viola 200.

**Path dependence of the left hand (coordinator / [speed]: 1 of 64 two-second windows matched the whole take) - tried, not fixed.**
Test: the same cello passage from two starts (47.0 s and 49.5 s, to 51.5 s), bone differences on the shared frames. Not a slow drift but
separate solutions: 10-48 deg after 2 s (thumb, index, pinky; hand_l 6-15, upperarm_l 10). Tried:
* pulls towards fixed history-free postures (fingers' posture targets, the preferred thumb, the arm's own swivel) at 0.2 / 0.4 / 0.7 x the
  previous-frame weights: 20-25 deg, no decay;
* a per-frame canonical solve (the same problem from a cold seed - technique frame, hover postures, preferred thumb - without temporal
  terms) as the target: the canonical solution itself jumps between neighbouring minima from frame to frame and differs between runs for
  the same frame; 20 deg;
* the hand frame pinned to the technique frame (3 mm / 4 deg) + posture pulls: ~5 deg p50, but stop p95 0.1 -> 0.8 mm; 8 mm / 10 deg + a
  stiff thumb posture (place 2 mm scale, posture 1 /rad): 1.8 deg p50 once, with 14 iterations the thumb diverged again (70 deg).
The left-hand problem has several near-equal minima; making the hand a function of the state needs a reformulation with one solution per
state (fewer free directions in the thumb and the hand frame), not a weight. The code stays opt-in, default off (`forget`, `forgetMode`
posture | canon, `thumbW`, `thumbPrefW`; env `LH_FORGET`, `LH_FMODE`). Until then: windows find problems, whole takes judge fixes.

**Results (round 7 bake `T:\unreal\musician\motion\bake\musicians_r10f\`, LATEST.txt; same takes as round 6; engine source copy in
`engine_src\`).** Round 6 (musicians_r9) in brackets. Whole takes, all frames.

| metric | violin_right | violin_left | viola_right | cello (E) |
|---|---|---|---|---|
| stop error, sounding finger: mean / p95 / max (mm) | 0.04 / 0.11 / 6.55* (0.03 / 0.12 / 0.97) | 0.04 / 0.12 / 1.3 (0.04 / 0.13 / 1.6) | 0.07 / 0.41 / 2.6 (0.06 / 0.29 / 1.7) | 0.04 / 0.15 / 1.9 (0.08 / 0.41 / 3.7) |
| frames crossed on the real skin | 0 (0) | 0 (0) | 0 (0) | 0 (0) |
| frames with left-hand pops (> 15 deg/frame) | 5 (3) | 4 (9) | 9 (21) | 22 (29; 26 of them the thumb in / out of thumb position) |
| left wrist flexion mean / p95 (deg) | 12 / 25 (15 / 25) | 13 / 20 (18 / 29) | 14 / 22 (20 / 33) | 7 / 21 (14 / 53) |
| thumb contact mean (mm) | 0.66 (0.76) | 0.97 (0.83) | 4.4 (1.8; place softened on purpose) | 0.62 (0.70) |
| thumb to the built instrument from 5th position, mean (mm, - = into) | -1.2 (-1.0) | -1.6 (-1.2) | -2.8 (-4.3) | - |
| high positions: knuckles above the board / beyond its edge, mean (mm) | 30.5 / 46.9 | 25.8 / 48.6 | 7.8 / 47.8 | - |
| high positions: PIP of lifted / pressing fingers, mean (deg) | 72 / 78 | 67 / 82 | 63 / 81 | - |
| contact behind the tip at the brain's flat 0.8-1 (mm) | 5.8 (2.9) | 5.8 (2.9) | 6.1 (2.9) | 3.4 (5.0)** |
| lifted fingers above the strings, mean (mm) | 17.1 (17.0) | 17.6 (17.0) | 17.3 (17.5) | 21.1 (20.7) |

(*) one frame (41.97 s, the ring finger landing at semitone 13 + 3 in the hardest passage); the next worst 1.4 mm. (**) the cello's
0.8-1 band is mostly the barred fifths at 48-53 s: with the straight wrist the barre lies at 3.4 mm (window: 1.1 with the straight
wrist before `flatPad`); round 6's 5.0 came with the wrist bent back 40-70 deg. Pizz: pizz_violin pluck / thumb anchor unchanged,
crossed 0, left pops 2; pizz_cello unchanged (stops 0.01 mm).
High positions (round 6 had no such metric; the 7th-position window measured knuckles 0 mm up / 45-60 out, lifted and pressing PIP
100-105 deg). Before / after QA strips (Blender, same frames of r9 and r10f): `T:\unreal\musician\motion\work\dev7\look\ba_{vr,vl,va,ce,tp,pz}.jpg`.

### Round 8: a history-free left hand, the lab's LeftHand camera, the bow arm and rest without memory

Work dir `T:\unreal\musician\motion\work\dev8` (`pair.sh` / `run.sh` / `rep.sh`: the same 2 s window from two starts, warm-up 1 s and
3 s, per bone group; `wc.sh`: `fast/window_check.mjs` for all four players against a whole take; `scripts/grp.mjs`, `pf.mjs`, `popf.mjs`).

**What made the hand path-dependent (measured).** Round 7 matched 0 of 66 two-second windows to the whole take within 1 deg (median
worst 44-72 deg). Removing all temporal terms and giving the solve 40 iterations did not merge two starts, so it is not slow
convergence: the joint solve has several near-equal minima (energy ~40 each) and the warm start keeps whichever one the take's history
reached. A cold solve from the technique frame (round 7's "canonical" solve) does not help as it stands:
* it was not history-free: the thumb's pull to the previous frame (weight 0.95 /rad, 12x its preferred posture) was not switched off in
  it - that is why round 7 saw it "differ between runs for the same frame";
* the technique frame is 20-40 deg (hand rotation) and up to 60 deg (elbow swivel) from the solutions, so the cold solve landed in a
  different minimum every frame (energies 40 to 5500, 40-60 pop frames per 2 s).

**The fix (`LeftHand.hfBuild`, `hfSeed`, `solveJoint`; style `hf`).**
1. *Seed table, once per take* (like the bow grip table): the joint solve for synthetic states - all four fingers at their natural places
   from position p on string s, pressed and lifted; on the cello also thumb position (the thumb walked in over slide 0.25 / 0.5 / 0.75);
   on the violin / viola also the rest position along the posture blend (the instrument on its arc, `blendHold`) - over p = 0..18
   semitones x every string, each cell warm-started from its neighbour (pressed and lifted cells from the same pressed cell), so the
   table lies on one branch. Built in 12-25 s on the first frame; cached by `once_cache.mjs` (field `lh._hfTab`).
2. *Every frame*: first a solve without any temporal term (`cit` 14 iterations) from the table's seed for the frame's state (bilinear in
   position x string, each finger by its own `down`, cello thumb position by `tpw`, rest by the posture blend). This solution depends
   only on the frame's state (bit-exact; two starts give identical values).
3. These per-frame solutions still jump between neighbouring minima, so the frame's start and target is the mean of the last K = 12 of
   them (triangular weights; still a function of the state history of the last 12 frames only). The frame solve (`it` 10) starts there,
   is pulled to it (`pc` x the temporal weights; the thumb `pcT` 3) and keeps the temporal terms at half weight (`ts` 2) with the velocity
   hinges (thumb hinge scale `thH` 0.2 deg; viola 0.5). The pull dominates, so the previous frame's influence decays within a few frames.
4. Smaller leaks: the elbow swivel's "own choice" is taken at the technique frame (it was taken at the previous frame's pose).

**Bow arm and rest.** With the left hand fixed the right arm was the next memory: (a) the arm solver's swivel has a pull to the previous
frame's swivel (`4 ((phi - phi_prev) / 12 deg)^2`, ~45x its static terms): cello windows stayed 1-3 deg off for seconds. Now `centerW` 1
for the bow arm (`BowHand.centerW`, env `BH_CW`): cello right arm within 0.03 deg. (b) The bow's rest pose was solved from the bow state of
whichever rest the engine met first (a window met a later rest than the take: 60-128 deg at 26-29 s): now from a fixed bow place (u 0.74,
level 0; `BOW_REST_FIRST=1` = old). (c) In rest the hidden playing-arm solve kept the previous swivel (the rise differed by 15-37 deg): it
starts fresh there (`BOW_REST_PHI0=1` = old).

**Tried and not kept** (windows, same 8 hard places): weights alone (temporal x 1/3 .. 1/10, posture / thumb / swivel pulls up to 2 /rad):
10-77 deg apart; the canonical solution as the output (exact, 30-60 pops per 2 s); the mean without temporal terms (`hf.noT`: exact by
construction, 14-15 of 15-17 windows within 0.5 deg, but the causal mean lags: finger drops and lifts come 3-5 frames late and count as
pops, 89-184 per take); the mean gated by each finger's state (`hf.gate`: no lag but 37-41 pops in the cello barre / viola high
positions); a firmer viola thumb place (800 /m: half the pops, thumb 5.5 mm into the built neck); a deeper heel-clearance search
(`hf.heelR` 0.05: the cello barre wrist 35-41 deg - see open problems).

**Acceptance (whole takes `T:\unreal\musician\motion\bake\musicians_r11\` vs 2 s windows every 4 s after a 1 s warm-up, all bones).**

| player | windows within 1 deg (round 7) | median worst deg (round 7) | outliers (worst bone) |
|---|---|---|---|
| cello | 14 / 15 (0 / 15) | 0.32 (44) | 52 s 43 (hand_l, barred fifths) |
| violin_right | 15 / 17 (0 / 17) | 0.16 (45) | 12 s 19 (pinky), 32 s 2.1 (hand_r) |
| violin_left | 13 / 17 (0 / 17) | 0.33 (48) | 12 s 16, 40 s 18, 48 s 13 (lifted ring / pinky), 20 s 5 (bow fingers) |
| viola_right | 10 / 17 (0 / 17) | 0.44 (72) | 8 s 35, 36 s 59 (hand / pinky), 40-48 s 26-37 (thumb, high positions) |

52 of 66 windows within 1 deg (round 7: 0). Every window converges onto the take, most within the first frames; the outliers are the
places where the temporal terms still pick a branch (lifted fingers in high positions, the viola thumb, the cello barre).

**Results (`musicians_r11`, LATEST.txt; same takes; engine source copy in `engine_src\`).** Round 7 (`musicians_r10f`) in brackets.

| metric | violin_right | violin_left | viola_right | cello |
|---|---|---|---|---|
| stop error, sounding: mean / p95 / max (mm) | 0.05 / 0.22 / 1.6 (0.04 / 0.11 / 6.6) | 0.06 / 0.20 / 1.9 (0.04 / 0.12 / 1.3) | 0.07 / 0.34 / 3.2 (0.07 / 0.41 / 2.6) | 0.05 / 0.16 / 3.5 (0.04 / 0.15 / 1.9) |
| frames crossed on the real skin | 1 lifted (0) | 1 lifted (0) | 0 (0) | 0 (0) |
| left-hand pop frames | 8 (5) | 8 (4) | 27 (9) | 42 (22; 35 thumb_01 in / out of thumb position) |
| left wrist flexion mean (deg) | 11.6 (12.5) | 13.7 (13.0) | 15.8 (14.2) | 9.4 (7.1) |
| high positions: knuckles above board / beyond edge (mm) | 28.6 / 46.2 (30.5 / 46.9) | 28.9 / 41.8 (25.8 / 48.6) | 6.6 / 45.9 (7.8 / 47.8) | - |
| high positions: PIP lifted / pressing (deg) | 69 / 90 (72 / 79) | 76 / 91 (67 / 82) | 60 / 85 (63 / 81) | - |
| thumb to the built instrument from 5th position, mean (mm) | -2.3 (-1.2) | -2.1 (-1.6) | -3.5 (-2.8) | - |
| ms per frame (bake_par, 6 takes in parallel) | 68 (48) | 71 (49) | 67 (50) | 146 (81) |

The violin_right 6.5 mm transient at 41.97 s is gone (max 1.6 mm). Pizz takes: pizz_violin crossed 0, pops 0; pizz_cello stops 0.00 mm.
Before / after QA strips (Blender, r10f vs r11, same frames): `T:\unreal\musician\motion\work\dev8\look\ba_{vr,ce,va}.jpg`.

**Lab LeftHand camera (`hl_cams.py`, `handslab.json`).** The camera aimed at a point 55 % of the way from the hand to the stops at a
fixed 33 cm with a 60 mm lens (frame height ~11 cm), so the raised high-position hand with its lifted index left the frame (m10). New
target `hand_l_frame`: the box around the wrist, the base knuckles, every fingertip (extrapolated 2.2 cm from the end joint; the thumb
2.5 cm) and the active stops; `fit` (1.0) sets the boom length per frame so the box's half-diagonal fits the frame height (vertical
field from the focal length and the 20.25 mm filmback), never shorter than the configured offset, damped like the target. 7th position
(violin_right 255-315): boom x1.97 (p50). Lab m11a / m11 (lab project, review, 960x540): the whole hand with the lifted fingers in frame;
strips `look\ue_ba_<player>_LeftHand.jpg` (m10 vs m11a).

### Round 9: smooth again (the jitter fix), the cello thumb speed, and why history-free + smooth is not reached yet

Two sessions worked on `lefthand.js` this round: the jitter session (`T:\unreal\musician\motion\work\jitter`, bake `musicians_r11k`; the user had
reported "the whole fingering jitters massively, even with vibrato off") and motion round 9 (`work\dev9`, bake `musicians_r12`). The working
default is the jitter session's; round 9 adds the cello thumb speed and several opt-in switches.

**The round-8 jitter (measured).** A jitter metric was added to the acceptance (jitter session's `work\jitter\jitter.mjs`: per left-hand bone
the frame-to-frame change of the local angular velocity, deg/frame², and the share of frames where it reverses; gate: fingers' acc p50 <= ~0.45,
reversals <= ~9 %). Round 8 failed it on every take (acc p50 0.60-0.92, reversals 17-20 %; round 7 0.17-0.37 / 5-8 %). Cause: the 12-frame mean
of the per-frame canonical solutions is smooth, but it is not a pose that satisfies the constraints; each 10-iteration frame solve from it ends
3.8 deg (p95 13) away, somewhere else every frame. The per-frame canonical solutions themselves jump 10-50 deg between neighbouring minima
(dump `LH_DUMP9`, `dev9\scripts\dj.mjs`). The same mechanism produced round 8's regressions: one crossed lifted frame per violin take
(middle / ring at the 7th-position landing, 8.97 s, while the solve chased the lagging mean), the extra pops and the violin stop p95 0.20 mm.

**The default (jitter session): warm start + a second solve from the mean.** `hf.start 'prev'` (the previous frame's pose), weak pulls to
the mean (`pc` 0.25, `pcT` 0.75), full temporal weights (`ts` 1), and `hf.alt` 0.7: the frame is also solved from the canonical mean
(`lmSolve`), and that result is taken when its STATIC energy (no temporal terms, no pull) is below 0.7 x the warm-started one's.

**Round 9: the cello thumb.** The thumb's per-joint limit was 12 deg/frame, growing by 300 x the change of the thumb-position weight up to
40 (`thLim`), so it swung 35-43 deg in single frames at 6.0, 9.8, 28 and 32 s. Now `CELLO_LH.thumbVLim` 8, `tpThumbLim` 9 (deg/frame per
joint; the combined bone rotation stays under the 15 deg pop threshold): four transition windows 20 -> 3 thumb pop frames, stops unchanged.
A planned joint-space path (`hf.tpPath` / `hf.tpPlace`: the thumb pulled to the seed table's blend of its neck and thumb-position postures,
its place target weakened mid-way) and a longer anticipation (`TP_ANT` 0.45) did not help: the brain's move into thumb position at 6 s is a
6 -> 14 shift with slide 0 -> 1 in six frames. Lab quick round `T:\unreal\musician\renders\q_r9_cello_tp\` (5.6-6.6 s): the LeftHand camera
loses the hand once it is down in thumb position (f17-22) - a camera target issue for hl_cams.

**Results, whole takes** (`musicians_r12` = default + cello thumb; round 8 `musicians_r11`, round 7 `musicians_r10f`, jitter session alone
`musicians_r11k`):

| metric | violin_right | violin_left | viola_right | cello |
|---|---|---|---|---|
| stop error sounding mean / p95 / max (mm), r12 | 0.03 / 0.10 / 1.7 | 0.03 / 0.11 / 2.4 | 0.02 / 0.09 / 0.5 | 0.03 / 0.12 / 1.8 |
| (r8 / r7 p95) | (0.22 / 0.11) | (0.20 / 0.12) | (0.34 / 0.41) | (0.16 / 0.15) |
| crossed frames r12 (r8 / r7) | 0 (1 / 0) | 0 (1 / 0) | 0 (0 / 0) | 0 (0 / 0) |
| left pop frames r12 (r11k / r8 / r7) | 2 (2 / 8 / 5) | 2 (2 / 8 / 4) | 5 (5 / 27 / 9) | 7 (23 / 42 / 22) |
| jitter: fingers acc p50 / reversals, r12 (r8 / r7) | 0.22 / 6.0 % (0.76 / 17 %; 0.23 / 6.0 %) | 0.24 / 5.8 % (0.92 / 20 %; 0.23 / 5.7 %) | 0.20 / 5.0 % (0.70 / 18 %; 0.17 / 5.0 %) | 0.41 / 8.8 % (0.60 / 17 %; 0.37 / 7.7 %) |
| thumb to the built instrument from 5th position, mean (mm) | -1.3 (r8 -2.3) | -1.5 (-2.1) | +0.2 (-3.5) | - |
| high positions: knuckles above / beyond edge (mm); lifted / pressing PIP (deg) | 28 / 48; 74 / 84 | 29 / 46; 71 / 86 | 11 / 45; 58 / 86 | - |
| left wrist flexion mean / p95 (deg) | 11.7 / 19 | 13.2 / 22 | 16.6 / 28 | 11.1 / 45 (r11k 6.8 / 14) |

Pizz: pizz_violin / pizz_cello stops <= 0.03 mm, 0 pops, 0 crossed. The violin pops left (11.9 s, all three violins) are a 7-semitone
downward shift in three frames with the pinky landing at its end (brain timing).

**Not reached: history-freedom.** With the warm start the hand depends on the take's history again: window_check (2 s windows after 1 s
warm-up) 4 / 0 / 1 / 3 exact of 15 / 17 / 17 / 17 windows (cello / violin_right / violin_left / viola_right; median worst 13-25 deg; round 8:
52 of 66 within 1 deg). Round 9 tried to keep the history-free start and remove the jitter instead (all opt-in, default off):
* `hf.anc` {F, P, L, T}: the canonical solve anchored to its table seed - canonical jumps 16 -> 11 deg mean, jitter unchanged;
* `hf.soft` {d, q, t} (Gaussian gates on down / stop / thumb-position weight) and `hf.lin` (the entries' weighted linear trend at this
  frame instead of their mean: no lag for steady motion);
* group pulls pcF / pcP / pcL / pcT up to 12 / 6 / 20 / 30, `hf.ema` {aF, a, aP, d} (a light blend of the solved pose towards the previous
  frame, memory a^n), `hf.start 'pred'` (previous pose moved by the change of the target).
Measured on windows (vr 255-315, va 250-300, cello barre 1490-1540) plus pair tests on six hard windows: start 'mean' + anchor + soft + trend
+ strong pulls keeps the pair differences <= 0.4 deg (history-free) with 0 pops / 0 crossed on the violin / viola windows and the viola stops
p95 0.03 mm, but the jitter gate fails: reversals 12-19 %, cello barre acc p50 1.2-1.6. Any warm start ('prev', 'pred', even with pulls of
6 / 10) brings the history back (7-21 deg on the same windows). Blending the frame towards the previous frame moved the pressing pads
0.5-3.8 mm off their stops. So smooth and path-independent are, with this formulation, a trade-off; the user decides (asked by the jitter
session). What would remove it: canonical solutions that do not jump (one solution per state - fewer free directions in the thumb and the
hand frame), or a centred target (frames ahead).

**Cello barred fifths (48-55 s).** In `musicians_r11k` the wrist was straight (6.8 / 14 deg), in `musicians_r12` it is bent back again
(49-60 deg over 1449-1655): the only change before 48 s was the thumb speed, so the straight barre was history luck. The bent branch is where
the objective settles with the barre: the heel of the hand sits 18 mm inside the upper bout (nearest-point clearance, at 125 of the frame's
energy 202) and the hand frame is 29 mm / 31 deg off the technique frame, while the seed table's 4th-position cells are near it (10 mm / 14 deg).
Tried on whole takes and windows, none fixes it: the nearest-point query extended deeper (`style.heelDeep`; the heel was within 30 mm, so the
old query was not blind here), a clearance against the top plate's height field (`style.heelTop` {clear, sd}, `heelTopVec`; window wrist
26 -> 13-15 deg mean with the history-free start, no change with the default), a firmer rotation prior (`regR` 8), the swivel prior for
the cello (`phiArm` 8-15: elbow 2-4 cm higher, wrist worse), the anchor. Round 7's straight barre had the elbow out at shoulder height and the
forearm level (`dev9\look\barre_cmp.jpg`); the hold needs an explicit cello elbow / forearm target, not a clearance.

**7th position (not changed).** Stronger open lifted fingers (`highOpen.w` 2, clear 22 mm) and the knuckles further over the board
(`highHand.out` 25-32 mm, `highPole`) moved the knuckles 52 -> 40-44 mm out but flipped the warm-started solve into a bent wrist (25-29 deg)
in one window or another; left at round 7 / 8 values.

Work dir `T:\unreal\musician\motion\work\dev9`: `full.sh` (whole takes of the working tree), `win.sh` / `var.sh` (windows with an hf variant,
dumps, jitter gate), `pair.sh` / `rep.sh` (history pairs), `scripts\summ.mjs`, `jg.sh` (jitter gate), `dj.mjs` (canonical / mean / output
jumps from `LH_DUMP9`), `st.mjs` (brain state per frame), `mont.py`; results `*.txt`, strips `look\ba_{vr,ce_tp,va}.jpg`, `barre_cmp.jpg`.

### Open problems (after round 9)

* Smooth vs history-free (above): default smooth, windows no longer replicate whole takes (judge fixes on whole takes again).
* Cello barred fifths: wrist bent back 49-60 deg in `musicians_r12` (history-dependent; needs an elbow / forearm target).
* Cello thumb into thumb position at 6 s still 2-3 pop frames (the brain's 6-frame move).
* 7th position: ring / pinky lifted PIP 71-74 deg, knuckles 45-48 mm beyond the edge (unchanged).
* Lab LeftHand camera loses the cello hand in thumb position.

### Open problems (after round 8)

* History: 14 of 66 windows still differ by 2-59 deg (above). The fully history-free variant (`hf.noT`) is exact but its causal mean lags
  the drops; a centred mean (canonical solutions of the next ~6 frames, which needs the performer to evaluate frames ahead) would remove
  both the lag and the remaining memory.
* Cello barred fifths (48-53 s): the wrist is bent back again (window flexion 25-29 deg, round 7 ~2-7) - the table's seed there has no
  barre, and the round-7 "straight wrist" may have relied on the heel-clearance term being blind: `heelClear` drops heel points more than
  30 mm inside the body (`nearest(q, 0.03)` -> null), so a heel deep in the upper bout counted as clear. With a 50 mm search the heel is
  respected and the wrist bends 35-41 deg. Needs a real look at the barre hold (hand over the board, heel clear) and a barre cell in the table.
* Pops: cello 42 (round 7 22; the thumb into / out of thumb position - still needs a planned multi-frame thumb path), viola 27 (9; the
  thumb in high positions), violins 8 (4-5). One crossed lifted-finger frame in each violin take (round 7: 0).
* Stop p95 0.20-0.22 mm on the violins (0.11-0.12): the frame solve starts from the mean, not from the previous frame's exact contact.
* 7th position: ring / pinky still curl low when free (lifted PIP 69-76 deg; pressing fingers now curl more, 90 deg); knuckles 42-46 mm
  beyond the edge. Not worked on this round.
* Viola thumb 3.5 mm into the built neck from 5th position (round 7 2.8); viola knuckles only 7 mm above the board in high positions.
* Cost: 1.4-1.8x per frame (the per-frame canonical solve); the seed table adds 12-25 s per take on the first run after an engine edit.
* Time chunks (`bake_par --chunk`) should now mostly converge at the seams; not tried this round.

### Open problems (after round 7)

* **The left hand is path-dependent** (several near-equal solutions, above): windows do not reproduce whole takes; a change early in a
  take moves the hand everywhere after it. Needs a reformulation with one solution per state.
* 7th position: the lifted index arches clearly above the strings and the hand is up over the board, but ring and pinky stay curled low
  when free; the knuckles are still 45-50 mm beyond the edge (the hand comes over from the side, not over the top).
* Viola high positions: bistable; knuckles only 8 mm above the board, stop p95 0.41 mm (r6 0.29), thumb 4.4 mm from its place (resting
  on the body instead), 2.8 mm into the built instrument (r6 4.3).
* Cello: 22 pop frames, nearly all the thumb swinging into / out of thumb position (a longer ramp, TP_ANT 0.5, made it 28); the
  thumb's travel needs its own planned path over several frames, not a per-frame limit. Stop p95 0.15 mm meets the 0.35 target.
* Cello thumb behind the neck at the barred fifths reads 6.5 mm "into the board" on the slab metric (it is under the board's overhang).
* violin_right one 6.5 mm stop transient at 41.97 s; the 41-44 s passage (semitone 13, pinky at 18) is the most fragile.
* Pizz: the bow now stands upright beside the violin and the forearm comes in from the side; the right wrist deviates ~18-20 deg there.
* The LeftHandThumb camera is blocked by the palm in high positions; violin_right's jaw 8.8 mm from the chin cup (unchanged).


### Open problems (after round 6)

* 7th position: the fingers now stand side by side in order (no index under the middle in the flagged frames), but the hand still
  reads compact / curled from the LeftHand camera; the frame could come further over the shoulder with the knuckles higher.
* Cello 48-53 s (barred fifths, flat 0.92): the left wrist bends back 40-70 deg (round 5 ~24); not the contact-angle weight (tested).
  Cello stop p95 0.41 mm misses the 0.35 target; 29 pop frames, nearly all the thumb swinging into / out of thumb position in 3-4 frames
  (anticipation halves it in the window; the brain's slide timing is the rest).
* Left wrist flexion rose on the violins (mean 15-20 vs 10 deg) - the joint solve trades it for the stops and the contact angles.
* The flat-pad contact moves only 1.2 -> 2.9 mm behind the tip (the rig's fingertip is round and rigid; a real pulp flattens and the
  contact spreads 5-8 mm back). What reads is the lower end phalanx (approach 70 -> 34 deg).
* The viola thumb in high positions is still ~4 mm into the built neck (its place on the spec's neck section lies inside the mesh;
  projected out, but the place target and the contact disagree).
* Violin pizz: the carried bow lies along the violin's neck during pizz (odd); the plucking hand is in front of the chin because the
  board's end is there.
* Cello thumb position (lab m9e f280-288): the hand lies flat over the board with flat fingers instead of the arched "ball" hand.
* The LeftHandThumb camera is blocked by the palm in high positions: the thumb's resting contact is measured, not yet seen.
* violin_right's jaw 8.8 mm from the chin cup; bow at the tip on the E string with a low hand (unchanged).

### Open problems (after round 5)

* **Crossing vs smoothness (not solved).** On the real skin the violin family's high positions put pressed neighbours a semitone
  apart (8-12 mm, less than two fingertips): without the constraint 72 of 76 frames in the 7th-position passage cross; with it 0
  in that window, but across whole takes 19-48 frames still cross (mostly pressed pairs over 3.5 mm) and the re-solve sweeps flip
  end joints (pops 137-150, stop p95 0.6-1.2 mm). Without the sweeps the crossings return (63 frames in the window); running the
  sweeps through the coherence step did not help. The per-finger solve (4 DOF each, a fixed pad target, neighbours solved in
  turn) is the limit: next is ONE solve for all four fingers and the hand frame together (the frame may spread / turn so the
  fingers fit), with the brain's lean / slant (round-3 contract) giving each finger room, and the hand frame's knuckle spread
  in high positions. Tried this round (opt-in `SEP_JOINT=1`, `JPROX` deg): one refinement of the four fingers together
  (16 parameters, the separations and a frame-to-frame proximity in one solve) - 7th-position window 7 crossed / 33 pop frames vs the
  sweeps' 0 / 11; the hand frame has to join that solve.
* Violin pizzicato: the contacts are exact, but the right forearm comes up across the face (elbow above the head) - the 6-DOF
  solve weighs the forearm twist and the wrist, not the elbow height or the head (lab m7c).
* 7th position on the E string still reads compact; the thumb at the heel / under the neck is there (lab m7 LeftHandThumb) but
  its side does not yet visibly rest on the body.
* Cello: 59 pop frames, one 12.8 mm sounding-stop transient at the thumb-position entry (10 s); its frame solve is
  history-sensitive (window A/B tests are noisy: thumb 1.4 vs 4.3 mm from a no-op change), judge only on full bakes.
* Rest position: thumb tip over the board's bass edge and pinky on the treble edge (6-7 mm into the board's slab).
* violin_right's jaw 8.8 mm from the chin-cup target (body: 4-6 cm between jawbone and collarbone).
* Bow at the tip on the E string: the hand still low (the E-side bridge puts the E plane at roll + 28 deg).
* The brain's contact style (round 3): approach and tilt used; lean, slant and the flat cap not yet.

### Results (round 3, for comparison)

Round 3 bakes `T:\unreal\musician\motion\bake\musicians_r5\` (LATEST.txt): `cello_*` (cellist on body E, brain cello_demo.json,
64 s), `violin_right_*` and `violin_left_*` (violin_demo.json, 73 s incl. the rest position 23.5-29.5 s), `viola_right_*`
(viola_demo.json, 73 s). 30 fps, 230-260 ms/frame in Node.

| metric (all frames) | violin_right | violin_left | viola_right | cello (E) |
|---|---|---|---|---|
| stop error, sounding finger: mean / p95 / max (mm) | 0.013 / 0.09 / 3.3 | 0.020 / 0.10 / 5.1 | 0.032 / 0.17 / 6.4 | 0.052 / 0.07 / 5.7 |
| thumb contact mean (mm) | 0.39 | 0.73 | 0.43 | 0.79 |
| frames with finger pops (> 15 deg/frame, not a drop) | 2 | 6 | 3 | 36 |
| skin into strings mean (mm) | 0.002 | 0.003 | 0.006 | 0.008 |
| left wrist flexion mean / p95 (deg; rest included) | 24 / 45 | 27 / 42 | 32 / 42 | 16 / 24 |
| right wrist flexion / deviation mean (deg) | 8 / 10 | 10 / 11 | 10 / 9 | 7 / 15 |
| right wrist deviation p95 / max (deg) | 21 / 53 | 23 / 57 | 18 / 50 | 37 / 47 |
| bow grip contacts, worst finger mean / p95 (mm) | 1.3 / 3.8 | 1.4 / 4.1 | 1.7 / 5.2 | 3.2 / 7.9 |
| bow-arm reach shortfall max (mm) | 0 | 0 | 0 | 16 |
| bow hair to string gap mean / max (mm) | 0.024 / 0.83 | 0.024 / 0.83 | 0.031 / 0.88 | 0.029 / 0.94 |
| bow contact from the bridge, mean (mm, fingerboard side) | 24.6 | 24.6 | 29.2 | 56.7 |
| frames with the contact within 5 mm of the bridge | 0 | 0 | 0 | 0 |
| sounding point error mean / max (mm) | 0.09 / 0.68 | 0.09 / 0.68 | 0.10 / 0.92 | 0.11 / 1.6 |

The right wrist's maxima (50-57 deg deviation) are single frames in the rest <-> play transitions; in playing p95 is 18-23 deg.
The left wrist's p95 includes the rest position; playing alone (violin_right, test window 30-50 s): 19 deg mean, 25 p95.
**BowContact camera**: the hair never touches on or behind the bridge: in every bowed frame the contact is on the fingerboard side
at the planned sounding point (no frame within 5 mm of the bridge); the "on the bridge" look is the camera's angle.

Round 2 (cello_demo_r4f, cellist_C) for comparison: stops 0.022 mm mean, 17 pop frames, left wrist max 75 deg, bow grip 4.5 mm
mean with gaps to 55 mm where her short arm could not reach.

QA renders (Blender): `T:\unreal\musician\motion\work\dev3\` (vp2 = the new violin hold, vb2 = bow hand, vr3 = rest and
transitions, ce1 / ce2 = cello on body E).

### Open problems (after round 4, for reference)

* Violin / viola hold: these MetaHumans have 4-6 cm between jawbone and collarbone ridge, so the hold is a player without a
  shoulder rest with 4-5.4 mm tissue give and the jaw 2.5-8 mm off the chin cup's centre (violin_right worst); a body with a
  longer neck / lower shoulders ([characters]) would allow a real low rest. The G-string elbow stands ~15 cm above the shoulder
  joint at mid-bow (instrument height on these bodies; lower poles bent the wrist). violin_right's right-wrist deviation p95 is
  35 deg (round 3: 21; violin_left 19, viola 20): its steeper roll (27 deg) leaves less room in the grip.
* Cello: 27 frames with left-finger pops (pressed index / pinky while the hand moves its set string with a barred index, 49-55 s;
  thumb-position entries); one sounding-stop transient of 10 mm (max), p95 0.05 mm. The hand-frame solve can still switch
  between local optima in fast crossings; a swivel-continuity term for the left arm was tried and cost stop accuracy.
* Thumb position: hook mean 0.01 mm, max 12.9 mm in single frames at the start / end of a transition (the thumb still beside the
  neck as it comes around; the metric counts it). Middle / ring "overlap" 4 mm is the skin metric's search radius, not visible.
* Pizzicato: violin pluck pad 13 mm and thumb anchor 9-18 mm off (placement turns the hand only; a full 6-DOF hand solve with both
  contacts is next); transition pops (cello 12, violin 14 frames); the carried bow's tip is turned by a fixed rule, not checked
  against the head / left arm. Not yet in the four main bakes (no pizz in the demo scores; pizz bakes in workdev46).
* Rest position: the palm grips the neck ~7 mm into its surface (skin compression, no clothes); no rest <-> play pop, but the
  rest hand's look in Unreal is not yet reviewed at close range.
* Trill finger shape beyond the brain's down oscillation; violin vibrato style.
* The viola plays the violin demo a fifth lower until [brain] writes a viola score.

## Integration: the carriage performance (`tools/musician/perf/`)

The engine plays the real 56.7 s carriage segment (94.0-150.7 s of `287_0880`, the 1700 frames of DT_Main) for all four MetaHumans in
`DifferentTrains_MH`, on each player's real seated body, with the instrument and bow as their own actors. Work files:
`T:\unreal\musician\integration\` (score, bake, logs, backup, renders, run).

```
node tools/musician/perf/score_from_capture.mjs                              # transcription + capture -> integration/score/carriage_transcribed.json
bash tools/musician/perf/run_bake.sh <name> [score.json] [rev]               # four bakes in parallel on a snapshot of the committed engine + check_perf.mjs
node tools/musician/perf/check_skin.mjs <bake dir>                            # bows / bodies against the neighbours' real skin
powershell -File tools/unreal/metahuman/cloth_sim_all.ps1 -Player <p> -Bake <bake dir> -Out <root>/<p>_<name>   # garments, x4 (detached)
CLOTH_ROOT=<root> CLOTH_TAG=_s1 bash tools/musician/perf/perf_unreal.sh <bake dir> backup,anim,cloth,scene,props,hands,check,scenecheck
bash tools/musician/perf/perf_render.sh <tag>                                 # path-traced stills, Lumen clip with the recording, review sheet
```

**Time base.** Frame k is at k x 1001 / 30000 s of the segment (the sequences play 30 fps keys at 0.999, docs/UNREAL.md), and every time
in the score, the events and the transcription is a segment time. `bake_perf.mjs` samples the engine there, so frame k of the bake is
frame k of the scene, of the base animation and of the audio (`T:\unreal\metahuman\src\audio\quartet.wav`, t = 0 at frame 0).

**Score** (`score_from_capture.mjs`). Until the real score arrives the notes are the transcription (`public/train/quartet3d/procplay_notes.json`,
one note per captured bow stroke, docs/TRAIN.md "Notes, fingering and hands") and the captured events (`procplay.json`):

* every captured stroke is its own bow stroke (strokes the transcription split share a slur id), with the captured direction as the
  `bow` hint (u growing = down-bow): the bow changes land exactly on the footage's (230 / 313 / 119 / 161 strokes);
* `bowU` [u0, u1] = where on the hair the footage played the stroke. The brain's bow DP pulls the stroke's start and end towards it
  (`bowing.js BOW_U_HINT`, w 1 per (du / 0.08)^2; Schelleng still 100 % valid): the violins play at u 0.77-0.79 in the footage
  (upper half), and the plan now follows (|u0 - captured| median 0.03; without the hint the plan sat at 0.53, which put violin_right's bow
  tip through viola_right's head);
* `string` hints only for confident notes (>= 0.35) that are playable on the captured string from the captured hand position and in
  the neck positions (<= 7 semitones): the capture's string estimate is noisy, and the cello's captured hand position (7.5-8.5) put G3
  into thumb position when it was trusted;
* low-confidence notes keep the transcribed pitch if it is in the passage's pitch set (pitch classes weighted by confidence x duration,
  92 % of the weight; else the nearest pitch of the set) and get no string hint, so the brain fingers them plausibly; 83 / 73 / 2 / 23
  such notes (cellist / violin_left / viola_right / violin_right), 7 / 0 / 0 / 1 snapped;
* dynamics per stroke `0.2 + 0.6 x` the capture's 0..1; tempo 107 (the strokes' modal spacing, 0.14 s = sixteenths), 4/4;
* `players.<p>.posture.restMin` = 1e6: the violins and viola keep the instrument up through every rest, as in the footage (the brain reads
  per-player posture parameters from the score; `plan/index.js`).

**The real score later** (one command, then rebake): `python tools/musician/score_import.py <score.musicxml> --align --events
public/train/quartet3d/procplay.json --out <aligned.json>` (fits the score to the captured bow changes), then `node
tools/musician/perf/score_from_capture.mjs --score <aligned.json>` adds the capture's bow directions, `bowU` and string hints to every
note that starts on a captured bow change (within 60 ms) and writes `<aligned>_hinted.json`; `bash tools/musician/perf/run_bake.sh <name> <aligned>_hinted.json`.

**Body.** `bake_perf.mjs` uses the engine API (above): `basePose.at(t)` follows the deployed carriage animation frame by frame (the
procplay retarget with the train-motion passenger layer: `T:\unreal\metahuman\anim\<p>_body_anim.json`, the cellist's
`cellist_body_anim_procplayE.json`, read-only) with no synthetic sway (the source has breathing and sway); the cello keeps its 7 deg lean
over the instrument; violin / viola heads start neutral for the hold to turn. `ref()` = a typical playing frame (the sounding frame
whose spine_05 / neck / head are closest to their mean: cellist 1458, violin_right 576, violin_left 1218, viola_right 1110); `carryHold`
for the violin family. The pelvis stays where the retarget put it, so each MetaHuman is at its seat. Chin cup against the head over the
take (the hold riding the chest while the head follows the base): mean 0.13-0.17 mm, p95 <= 1.3 mm, max 2.8-9.7 mm in single frames
(the trunk's reach turn at the tip moves the head, not the instrument). `--style "az=50,azSd=2"` overrides the violin hold's priors for one
player (tried for violin_right's tight seat: a larger scroll azimuth moves his left forearm into the viola's bow, so it is not used).

**Unreal** (`perf_unreal.sh`, claims the MH project, waits for other claims). Backups first: a file copy of `Content/DT/Maps`, `DT/Seq`,
`MH/Seq`, `MH/<p>/anim` to `integration\backup\mh_pre_<bake>_<stamp>\` (restore = copy back with the editor closed) and asset copies
`A_<p>_body_procplay`. Then per player `ue_anim.py` (`MH_ANIM_JSON` = the bake) -> `A_<p>_body`; `ue_mh_scene.py` (the MetaHuman at the
seat on CoachRig, `SEQ_MH_<p>` rebuilt, a sub track of every `SEQ_<Look>_<Camera>`); `ue_cloth.py` (scene; the re-simulated variant with
`CLOTH_TAG`); `ue_perf_scene.py` props: the old Meshy player fully hidden (every slot `M_Invisible`), `MH_<p>_instrument` / `_bow` (the
instrument agent's `SM_Cello` / `SM_Violin` / `SM_Viola` and bows) and the cello's `MH_cellist_endpin` (attached to the cello at the
hold's endpin length), each attached to the MetaHuman's Body component in `SEQ_MH_<p>` (attach track, as the hat) with a transform track
keyed on all 1700 frames from props.json. Euler keys: UE's own Rotator -> Quat (what Sequencer evaluates) differs from a plain
`Quat.rotator()` round trip by up to 0.14 deg in this build, so the keys are solved by Newton on UE's forward conversion. Hand cameras
(`ue_hands_cam.py`) get their targets from the bake (`hand_targets.mjs`: the cellist's hands at frames 200 / 1400 in the coach's rest frame).

**Checks** (`<bake>\ue_scene_check.json`, `ue_scene_scene.json`, `cross_check.json`, `skin_check.json`):

| check | cellist | violin_right | violin_left | viola_right |
|---|---|---|---|---|
| stop error, sounding finger mean / p95 / max (mm) | 0.009 / 0 / 2.0 | 0.012 / 0.07 / 0.26 | 0.028 / 0.17 / 6.0 | 0.047 / 0.22 / 0.56 |
| finger pops (frames) | 2 | 1 | 3 | 0 |
| bow hair gap mean / max (mm); sounding point err mean (mm) | 0.005 / 0.18; 0.07 | 0.008 / 0.52; 0.07 | 0.011 / 0.65; 0.07 | 0.010 / 0.76; 0.09 |
| bow grip worst finger mean / p95 (mm); bow-arm reach shortfall | 1.4 / 3.2; 0 | 0.8 / 1.3; 0 | 0.9 / 1.5; 0 | 0.8 / 0.9; 0 |
| right wrist deviation mean / p95 (deg) | 3 / 7 | 12 / 19 | 12 / 17 | 4 / 9 |
| AnimSequence vs bake (cm, 13 check frames) | 0.0009 | 0.0009 | 0.058 | 0.075 |
| in the scene (editor Sequencer, SEQ_Warm_Close): bones / prop position (cm) | 0.006 / 0.0 | 0.005 / 0.0 | 0.060 / 0.0 | 0.077 / 0.0 |

(engine 42a7c18, bake `carriage_r2`.) The 0.06-0.08 cm of violin_left / viola_right: their heads were rebuilt in characters round 3 after
the rigs were extracted. Prop rotations in the scene were 0.06-0.11 deg off with plain Euler keys (fixed as above).

**Neighbours.** All four face +x in the coach; viola_right and violin_right sit 37 cm apart, cellist and violin_left 44 cm. Capsule check
(`check_perf.mjs`, conservative radii) flagged violin_right's bow tip in viola_right's head; on the real skin (`check_skin.mjs`) the bows
touch a neighbour on 7 frames (viola bow / violin_right's left forearm, 4.5 mm) and 2 frames (violin_right's bow / the viola player's right
forearm). The upper arms of the two pairs overlap in every frame (>= 3 cm), in the engine bake AND in the deployed procplay retargets: the
seats are too close for these bodies (a scene change, not made here).

**Renders** (`carriage_r2`, `T:\unreal\musician\integration\renders\carriage_r2\`): path-traced stills (128 spp, 1920 x 1080) of Warm / Noir x
Close, Default, HandBow, HandNeck at frames 200 and 1400 (`SEQ_*.0200.png`, `review_sheet.jpg`), and a Lumen `final` clip of frames 1300-1599
(43.4-53.4 s, all four playing) from Warm Close and Warm Default with the real recording (`Warm_<Cam>_1300-1599.mp4`). The first two -game
renders after the garment import crashed while Movie Render Queue reloaded DT_Main ("array index 0 into an array of size 0" in RenderCore,
during CleanupWorld); the same queue rendered cleanly 15 minutes later with nothing changed (transient). Following the speed policy, check
changes on single frames / short windows (`STILLS=<f> CLIP=<a>-<b> CLIP_CAMS=Warm:Default perf_render.sh`, Blender QA via `bl_qa.py` on the
bake's `<label>_qa.json`) and render the full set once at a milestone.

**Open** (round 1): the newest engine (motion round 5 interim, e931b3b, bake `carriage_r3`) regressed viola_right (stops 0.82 mm mean, 223 pop
frames) and is not in the scene yet - rerun `perf_all.sh <name>` when round 5 is done. Garments pushed into the instruments (cellist skirt into
the cello 50 mm, violin_right's shirt collar into the violin 45 mm, viola_right's bodice 17.5 mm; lapels into the raised left shoulders 21-23 mm)
and the cellist's blouse shows a gap at the left shoulder in the Default view: for an instrument push-out in `bl_cloth_fix.py`. The seats are too
close for these bodies (arms overlap, above). violin_left's thumb is 18 mm off its place for F4 = finger 1 at pos 3 on the D string (0-2.9 s).
Prop rotations are 0.06-0.12 deg off the bake in the evaluated sequence (~1 mm at the bow's far end); the Newton correction of the Euler keys did
not change the evaluated result, so the residual is in Sequencer's own evaluation.

## Fast iteration (`tools/musician/quick.sh`, `bake_par.mjs`, `fast/`, the hands-lab project)

Speed policy (user, 10 Dec): judge a change on a short window, at low resolution, in minutes; bake and render whole takes only at milestones.
The tools below do that. All numbers are from the round 6 engine (72a775b) on the RTX 5090 / Ryzen 9950X machine, idle unless noted.

**Quick window, one command** (Git Bash, repo root; uses the working tree's engine):

```
tools/musician/quick.sh <cellist|violin_right|violin_left|viola_right|cello|violin|viola> <score.json|demo> <t0> <t1>
    [--views t_front,lh_side] [--step 2] [--warm 1] [--res 640x480] [--procs 4]     # Blender QA (default)
    [--ue [--cams LeftHand,Fingerboard]]                                           # quick Unreal render in the hands-lab project
    [--bake-only] [--name n] [--out dir] [--no-cache] [-- <extra bake.mjs args>]
-> T:\unreal\musician\quick\<name>\  bake\ (anim, props, qa, metrics), <name>.mp4, <name>_strip.jpg, quick.json (timings, metrics headline)
```

It bakes frames round(t0 x 30) .. round(t1 x 30) of the take after running the engine, without writing, over `--warm` seconds before the
window. Then it renders the window with `bl_qa.py` in 4 parallel Blender processes and joins the images into one MP4: the views side by side,
take frame and time burnt in, and the window's audio. The contact strip holds every 8th frame. `--ue` runs `handslab.ps1 -Quick -Project lab` on the
window bake instead. Measured for a 2 s violin_right window (frames 255-315, 7th position):

| step | before (morning of 10 Dec) | now |
|---|---|---|
| window bake (61 frames + 1 s warm-up) | 97 s (r6 engine; first-frame solves ~90 s) | 4.1 s (cached once-per-take solves, faster `nearest()`) |
| review: Blender QA, 2 views | 43 s (same tool, 4 processes) | 43 s; each Blender process spends ~15 s importing the body, so under load (other agents' Blender jobs) it took 58-90 s |
| review: Unreal | lab round in the MH project: queue for the MH slot (15 min for m8), build 49 s, render 6.5 min at 1280x720 / 8 temporal samples, 3 cameras | `--ue`: 59 s total in the lab project (build 24 s, render 31 s at 960x540 / 1 sample, 2 cameras), no MH queue |
| fix -> visible result | ~2.3 min (Blender) / 8-25 min (Unreal, with the MH queue) | 48 s (Blender) / 63 s (Unreal) |

Update (motion round 8): the left hand is now history-free up to a short memory - 52 of 66 windows match the whole take within 1 deg after a 1 s warm-up (round 7: 0); see "Round 8" under Motion. The paragraph below describes rounds 6 / 7.

Important: **a window is not a frame-exact replica of the whole-take bake.** The left-hand solve is regularised towards the previous frame,
and the directions its targets do not pin down keep whatever the history gave them. Above all that is the thumb, then the hand frame along the board
and finger shapes in high positions. Measured with `fast/window_check.mjs` (2 s windows every 4 s, against the whole take): a longer warm-up
does not help (1 s and 3 s give the same offsets). After 3 s of warm-up the right hand, arm, trunk and head agree within 0.24 deg, but the left thumb
differs by a median of 17 deg (cellist) / 38 deg (viola_right), and the left fingers by a median of 2-3 deg with a worst case of ~60 deg. A window is
therefore a valid realisation of the engine for that passage. Confirm a fix on the whole take before calling it done. Proposed fix (to [motion],
PROGRESS 10 Dec 13:55): a weak history-free pull on those directions, so the state forgets in about a second. Windows would then be exact
after a short warm-up, and chunked parallel bakes would work.

**bake.mjs window flags** (opt-in; the default output is byte-identical to before, checked on violin and cello):
`--f0 k0 --f1 k1` (frames of the take grid t = t0 + k / fps; output frame 0 = frame k0; metrics "worst" frame numbers stay take frames),
`--warm s` (engine run over the s seconds before k0, not written), `--metrics-from k`, `--raw-metrics` (per-frame metric arrays for merging),
`--count` (frames, duration), `--cache [--cache-dir d]`. Before a window that starts after frame 0, the engine first evaluates frame 0
(not written; `--no-prime` skips it). The engine computes a few values on the first frame it sees: the bow grip table (from that frame's body), the
bow tip side, the violin / cello hold and the knees. A window started cold at t0 used to build a different grip table.

**Once-per-take cache** (`fast/once_cache.mjs`, `bake.mjs --cache`; quick.sh and bake_par.mjs use it). After the first frame, the grip table, the
reference grip, the holds, the knees and the bow tip side are stored with `v8.serialize`, which keeps doubles exact. Class instances such as
the cello hold's `PointCloud` get their prototypes re-attached from the engine's exported classes. The key is a SHA-1 of every file under
`src/musician`, `src/train/procplay_rigs.js`, the command line minus output / window flags, the rig, skin, points, spec, bow, base and score files,
and the values of every environment variable the engine reads. Any engine edit therefore solves afresh once. Byte-identical outputs with and
without the cache (violin + cello windows, r5 and r6 engines). Saves ~90 s (violin) / ~60 s (cello) per process on r6, 9-16 s on r5. Cache files:
`T:\unreal\musician\speed\cache\<sha1>.v8` (60-250 KB each; delete freely).

**Engine profile and speedups** (`node --cpu-prof`; 300-frame windows). On r6, `PointCloud.nearest()` took 30 % (violin) / 54 % (cellist) of the
frame time: the left hand's `heelClear` and the metrics' `bodyInstrument` query it hundreds of times per frame, and it built a string key for
each of 125-343 grid cells per query. Now it uses integer cell keys and skips cells whose box is farther than the best point so far. That is the same
cells in the same order with the same strict test, so the results are bit-identical. `sdf()` gets the same treatment (commit 1e2c5fd). Full four-player demo
set (`bake.mjs`, one process per player): **486 s -> 151 s**, all 12 files byte-identical; per frame violin 88 -> 55 ms, cellist 252 -> 78 ms.
The metrics (`fingerOverlap`, `bodyInstrument`, `bowBody`: 25-38 % of a frame) can run in a worker thread: `bake.mjs --metrics-worker`
(`fast/metrics_pipe.mjs`, on by default in quick.sh and bake_par.mjs). The same `Metrics` class gets the same per-frame inputs in the same order
(structured clone keeps doubles exact, ~68 KB per frame), so metrics.json is byte-identical (checked on whole takes, all four players).
Interleaved A/B runs on a loaded machine (another agent's 10-14 Blender cloth jobs): violin_right 100 / 80 -> 55 / 45 ms per frame, cellist
160 / 148 -> 119 / 116 ms per frame. Remaining hot spots: the brain's planning ~3 s per process (`planBowing`) and the joint left-hand solve.

**Parallel bakes** (`bake_par.mjs`):

```
node tools/musician/bake_par.mjs --out <dir> [--set demo4 | --job "label:player:kind:score.json" ...] [--procs n] [-- <extra bake.mjs args>]
     [--chunk s --overlap 2 --warm 2 --tol 0.5]      # time chunks (see below)
-> <dir>/<label>_{anim,props,qa,metrics}.json (+ bake_par.json); --set demo4 = cello, violin_right, violin_left, viola_right (hands-lab ready)
```

By default it runs one cached process per take, all in parallel; at most one process per 1.5 GB of free memory, because Blender and bakes ran out of
memory at 24 + 6 processes. Output is byte-identical to `bake.mjs`, including the metrics, which are re-summarised from the per-frame records.
Time chunks (`--chunk s`) bake overlapping chunks with a warm-up and splice them where both agree within `--tol` deg over the overlap.
A seam that does not converge is re-baked as one process. With the current engine the seams do not converge (the memory above), so chunking
falls back to serial re-bakes and is not useful until the left hand forgets its history.

**Separate hands-lab project.** `C:\Users\Kiha Ahn\Unreal\DT_HandsLab\DT_HandsLab.uproject` is a full copy of `DifferentTrains_MH`
(content + config + shader cache, 18 GB, copied in 32 s). `handslab.ps1 -Project lab` builds and renders there with its own lock
(`handslab_lab.lock`), build log (`hl_lab.log`, engine log `hl_build_lab.log` through `hl_build_lab.py`) and render-queue file. It writes "lab
project" CLAIM / DONE lines and only waits for Unreal processes on that project, so motion reviews no longer queue behind [characters] /
[integration] work in the MH project. The GPU lock stays shared. `lab_sync.ps1` (run by `-Project lab`; `-NoWait` skips rather than waits while
a project is open) mirrors `Content/MH` and `Content/DT` from the MH project and copies newer files of `Content/Musician/Instruments`, `Materials`,
the DDC and `Config`. The lab's generated assets (`/Game/Musician/Anim`, `Seq`, `Render`, `Maps`) are never touched. `handslab.ps1 -Quick`:
quality review, 1 temporal sample, 960 x 540, no interim clothes, cameras LeftHand + Fingerboard, 8 warm-up frames, prop meshes not
re-imported (each can still be set). Its clip labels are window frames (0 = the window's first frame).

**Checks.** `fast/bake_diff.mjs <bakeA> <bakeB> [--tol deg]`: per-bone angle (from the quaternion chord, not acos, which loses ~0.2 deg near
identity to the JSON's 6 decimals), position and props differences on the take frames both bakes share (aligned by `audio_t0`).
`fast/window_check.mjs`: the window-vs-whole-take survey above.

## Fingering studio (`tools/musician/studio/`, `tools/musician/params/`)

A local web app for tuning the procedural playing by hand. Every engine parameter is on a slider, a change is re-solved by a warm
engine and streamed into a three.js viewport in seconds, and a note with the exact state goes to the agents in one click. User
guide: `tools/musician/studio/README.md`.

```
npm run studio      ->  http://localhost:3895   ·   tailnet: http://pc:3895  (http://100.66.221.35:3895)
```

**Parameters** (`tools/musician/params/schema.mjs`). One schema covers the engine's exported config objects: brain `TIMING`, `COST`,
`SHIFT`, `FRAMES`, `BOW`, `SPLIT`, `BOW_U_HINT`, `PIZZ`, `CONTACT`, `POSTURE`, `DYN`, the measured vibrato (`PP_MEASURED.<kind>.vib`);
motion `CELLO_LH` / `VIOLIN_LH` / `VIOLA_LH`, `CELLO_STYLE`, `VIOLIN_STYLE` (+`_BY_BODY`), `GRIP`, `LIMITS`; and the call-time
engine switches (`MOTION_NOLEAD`, `NOTILT`, `MOTION_NOTPANT`, `NOREFINE`, `MOTION_CELLO_STATIC`, `SEP_JOINT`, `CELLO_PINKY_DRAPE`,
`MOTION_NOPIZZ`). That is 875 numeric fields. About 200 of them are curated into 13 layers (Left hand frame, Fingers / lifted
fingers, Keep fingers down, Finger contact, Thumb, Vibrato, Shifts, Bow, Pizzicato, Bow hold, Instrument hold, Posture, Musical
choices) with labels, display units, slider ranges and meanings. Five layers can be switched off as a whole; each off-switch is a
set of values, e.g. vibrato off = `PP_MEASURED.<kind>.vib.cents` 0, contact style off = every per-note contact weight 0. The other
fields are listed per object under "Advanced", with the code comment as their meaning. Exported primitives (`SPIC_IOI`, `DMU`, ...)
cannot be patched without an engine edit and are not in the schema.

**Params files and the engine.** A preset `tools/musician/params/presets/<name>.json` holds overrides only:
`{ global: { values, layers, env }, players: { <player>: { values, layers } } }`. Values are keyed by object and path
(`VIOLIN_LH.wristFlexSd`, `TIMING.hover.violin`, `GRIP.violin.index.x`) in engine units. `default.json` has no overrides (= the
code); it is read-only in the studio. `tools/musician/params/apply.mjs` patches the exported objects in place before planning:
copy-on-write along the path, so nested objects shared between instruments (`VIOLIN_LH.flatPad` is `CELLO_LH.flatPad`) are replaced,
never edited. `GRIP.viola` stays the same object as `GRIP.violin`. `reset()` restores everything, so a warm process can apply one
set after another. The engine sources are not edited. `bake.mjs --params <file | preset name | active>` applies global + the player's
overrides (its `--cache` key includes the params file); metrics.json then records `params`. Checked: `--params default` gives
byte-identical anim / props / qa / metrics (minus timing) to no `--params` (violin window 270-300). Integration (carriage chain):
`await (await import('tools/musician/params/apply.mjs')).applyParamsFile(spec, { player, kind })` before building the Performer.

**Fast loop.** The server keeps one solver worker per player warm (plus one per player for drafts). Each holds the engine
modules, rig, skin, instrument points, specs, base anim, a metrics worker, the brain's tracks per brain-params key (re-planned only
when a brain value or the score changes) and the once-per-take solves. Those are cached on disk by `fast/once_cache.mjs` under the
studio's own key: the motion sources except `lefthand.js` / `metrics.js` / `contacts.js`, the player, the score and the `GRIP`,
`LIMITS`, hold and `POSTURE` values. A left-hand or brain change therefore never re-solves the grip table and holds (r6+ cello
~1-3 min). The left hand's own once-per-take table (`_hfTab`, motion round 8, opt-in) is cached separately, keyed by `lefthand.js` and the
left-hand values. A solve is the `bake.mjs` window loop exactly (frame 0 primed, 1 s warm-up, same Performer options), streamed
frame by frame. A new change cancels the running solve within one frame (shared generation counter). With *Fast preview* a draft
(0.3 s warm-up, every 2nd frame) runs in parallel in the draft worker and shows until the exact frames arrive. A file watcher
restarts the workers when `src/musician`, `tools/musician/params`, `tools/musician/fast` or `procplay_rigs.js` change (content hash,
not mtime). A solve in flight is re-run on the new code, so an agent's engine edit shows up in the open studio a few seconds later.

Exactness: studio frames vs `bake.mjs --params` for the same values and window (violin_right 9-12 s): 11 bones over 91 frames,
mean 0.002 mm, max 0.007 mm (`test/compare_bake.mjs`; JSON rounding). The browser's conversion of a bake's anim JSON (UE locals) back to
the rig frame, on 59 keyed bones over 46 frames: max 0.0045 mm, rotation elements 2e-5. The MetaHuman helper bones are not in the anim JSON (Unreal's rig logic drives them),
so a bake loaded for comparison shows them at their rest offsets.

Latency (3 s window, 9-12 s, one motion value changed, warm engine, `test/latency.mjs`; client-side, change sent -> frame received):

| player | first frame | draft first frame | window complete | ms / frame |
|---|---|---|---|---|
| violin_right | 1.2-1.8 s | 0.43-0.81 s | 3.9-4.6 s (draft 1.8-2.7 s) | 32-37 |
| cellist | 2.4-4.5 s | 1.7-2.5 s | 7.9-14 s | 65-116 |

These were measured over five rounds while other agents' jobs were running (normal for this machine; the cello's spread is that load). The server's startup with a warm cache takes ~1 s per player. Under full load (CPU at 100 %, 115 node
processes, two Unreal editors) the same violin window took 5.5 s to the first frame and 18 s to finish. The first exact frame waits for
the 1 s warm-up (30 frames). A brain change adds the re-plan (~1-3 s). A change to a ⏱ value (grip / hold) re-solves the
once-per-take state the first time: ~15 s (violin) and ~1-3 min (cello) when the machine is idle, cached afterwards.

**Viewport.** `bl_export_assets.py` exports once per character / instrument: the body + face (face LOD0 thinned by vertex
clustering to <= 30k vertices, face joints mapped to their nearest body-rig ancestor) skinned to the rig's bone indices, the built
instrument with its strings (per material) and the bow. All are in the engine's own frames: rig frame, IF, BF. The stream sends per
frame each bone's world 3x3 + position in the rig frame and T(IF -> rig), T(BF -> rig), so no axis conversion happens on the
browser side. Export checks: rest bones vs the FBX armature 8e-7 m; the string meshes lie on the spec's nut / bridge lines (nearest
vertex = the string radius). The camera presets follow `tools/musician/unreal/handslab.json` (targets `stops_l`, `thumb_l`,
`board_stops`, `contact`, `frog`, `body`, `chest`; player / IF offsets; `anchor_if`; focal lengths on a 36 mm filmback;
critically damped forward-backward smoothing; `hand_l_frame` + `fit` from motion round 8: a box around the whole left hand - wrist,
base knuckles, fingertips extrapolated 2.2 cm (thumb 2.5 cm), active stops - its centre the target, the boom set per frame so the box fills
the frame). Like the lab's `auto`, each close-up chooses its direction once per window among 35 rotations of the configured offset (yaw
0..±60, pitch 0..±40; Fingerboard: its anchor about the neck) by the share of sampled frames whose line of sight to the target clears the
occluders: capsules of the body, both arms, the right hand, the bow stick, the instrument neck, the left palm (Thumb only), and the
instrument body as a box in IF (mesh bounds, end button to heel). The camera itself must clear all of them (a preset's `exclude` only
relaxes the line of sight); inside the body, the boom shortens (to 40 %), as in the lab. Fallbacks in the View tab: a near clip 15 cm in
front of the target (on by default for close-ups), "Hide the right arm and the bow" (key h; a shader discard by skin weight on upperarm_r
and below). Unknown targets fall back to the stops (left-hand cameras), never to the bow hand. Before any frame, the camera frames the
upper body and left arm from the rest pose; the presets are computed from the first streamed frames (draft or exact) and refined as frames
arrive. Default views checked on all four players (violin_demo / viola_demo / cello_demo 9-12 s, frame 300): LeftHand, Fingerboard and
Thumb show the left hand and the stops (the View tab lists each preset's chosen turn and visibility; `window.studio.sheet()` returns a
contact sheet). Checked side by side against the hands lab (m10, violin_right LeftHand, frame 285 of musicians_r10f):
same pose (index lifted over the board, middle and ring pressing), slightly different framing.

**Notes for agents.** *Note for agents* / *Copy prompt* write `T:\unreal\musician\studio\notes\<time>_<player>\` (note.json:
state, frame state, params diff, metrics, clicked point, comment; shot.png; params.json; prompt.md) and append a pointer line to
`T:\unreal\musician\studio\NOTES_INBOX.md`. [motion] / [brain]: read the inbox; when you act on a note, append a DONE line there.

**Tailnet.** The server listens on 0.0.0.0:3895 and answers localhost and the Tailscale range only (tested: 200 via 100.66.221.35
and `pc`, 403 via the LAN address 192.168.1.24). Presets and the active preset live on the server, and open pages get changes over
server-sent events: a change saved on the iPad appears on the PC without a reload, and the next `bake.mjs --params active` uses it.
Touch devices get larger rows and knobs; under 900 px wide the layout is one column.

**Progress and slow phases.** The stage shows what the solver is doing: waiting for the solver, planning (brain), once-per-take solves (with
the engine files whose edit invalidated them), the left-hand seed table, warm-up n / 30, frames n / 91, elapsed seconds. Since motion round 8
the left hand has a once-per-take seed table (`VIOLIN_LH.hf`, `lefthand.js` hfBuild). It is built from the full left-hand solve, so it
depends on every left-hand value and is rebuilt (the exact solve) after any left-hand change or `lefthand.js` edit. Drafts reuse the
latest table for that player and engine source, so the draft still shows at once (approximate seeds, a valid solve). The draft worker waits
for the exact worker's once-per-take solves instead of doubling them. Several clients (devices, agents) can solve the same player: a new
solve cancels only the same client's previous one; others' queue (cancel slot per job).

**Open problems.** Windows are not frame-exact replicas of whole takes (left-hand path dependence, above); the studio shows a
valid window. The cello's first exact frame takes ~2.5 s (the warm-up costs 30 frames x ~65 ms); the draft is the instant view. One
worker per player solves one window at a time (others queue); several open devices editing the same preset
are last-writer-wins, with the change pushed to the others.

### Round 2: the r6 engine, seats apart, garments out of the instruments

**Bake `carriage_r4`** (engine 72a775b = motion round 6, `198e975`; same score). The viola_right regression of the round-5 interim (stops 0.82 mm
mean, 223 pop frames) is gone: checked first on a window (frames 370-460, 41 s), then the whole take (four players in parallel, 6 min).
No player regressed, so all four use `carriage_r4`:

| check | cellist | violin_right | violin_left | viola_right |
|---|---|---|---|---|
| stop error, sounding finger mean / p95 / max (mm) | 0.02 / 0.12 / 1.10 | 0.02 / 0.06 / 0.68 | 0.01 / 0.04 / 0.46 | 0.04 / 0.06 / 0.22 |
| finger pops (frames); crossed fingers (frames, real skin) | 6; 0 | 0; 0 | 1; 0 | 0; 0 |
| lifted fingers above the strings mean (mm) | 23.3 | 19.5 | 18.1 | 21.6 |
| thumb contact error mean / p95 / max (mm) | 0.08 / 0.42 / 5.0 | 0.23 / 0.84 / 12.5 | 0.22 / 1.20 / 5.9 | 0.19 / 0.54 / 2.4 |
| bow hair gap mean / max (mm); sounding point err mean (mm) | 0.01 / 0.18; 0.07 | 0.01 / 0.52; 0.07 | 0.01 / 0.65; 0.07 | 0.01 / 0.76; 0.09 |
| bow grip worst finger mean / p95 (mm) | 1.4 / 3.2 | 0.65 / 0.99 | 0.81 / 1.25 | 0.67 / 0.99 |
| chin cup slip vs head mean / p95 / max (mm) | - | 0.01 / 0 / 1.8 | 1.54 / 4.45 / 6.5 | 0 / 0 / 0 |

Against `carriage_r2`: lifted fingers 7-12 -> 18-23 mm, violin_left's thumb p95 17.7 -> 1.2 mm, stops p95 0.07-0.22 -> 0.04-0.12 mm. Worse: cello
pops 2 -> 6, violin_left's chin slip 0.13 / 1.3 -> 1.54 / 4.45 mm (it came with the r5 interim; reported to [motion]).

**Seats.** The two side-by-side players of each pair shared one two-seat bench (96 cm, seats 44 and 37 cm apart). On the real skin
(`seat_fit.mjs`, every 10th frame) their upper arms / forearms overlapped by up to 3 cm in every frame, the violin_right bow touched the viola
player's right forearm on 85 frames, and the violinists' bow arms reached 149 / 156 cm in the coach's y while the window wall's inner face is at
144 cm: 5-12 cm into the wall. There is no room on the bench: a sweep of moves (inner player towards the aisle, outer player in from the wall)
shows the bodies clear only with 25-35 cm more between partners (cellist / violin_left: knees at +21 cm; viola / violin_right: forearms at +30).
New seats (`T:\unreal\musician\integration\seats\placement_r4.json`; the shared `placement.json` is unchanged, the move lives in DT_Main of the
MH project only):

| player | seat y (cm) before -> after | on |
|---|---|---|
| violin_left | 107 -> 95 | bench (12 cm in from the wall) |
| cellist | 63 -> 21 | chair in the aisle |
| violin_right | 105 -> 89 | bench (16 cm in from the wall) |
| viola_right | 68 -> 12 | chair in the aisle |

Pairs 74 / 77 cm apart (chair-to-bench spacing of a tight quartet). On the skin, every 5th frame: bodies min 8.4 cm (cellist / violin_left,
knees) and 9.7 cm (viola / violin_right, forearms), was -3 cm; no bow within 15 cm of a neighbour; capsule check (`check_perf.mjs`) min 3.3 cm
for every pair, bows >= 13.9 cm; violinists' arms 4-6 cm inside the wall. The cellist and the viola player sit on `SM_MH_Chair`
(`bl_chair.py`: mohair cushion 44 x 43 cm at 45 cm with a rolled front like the bench's, dark-steel frame with legs inset under the cushion so
the cellist's calves pass them, low backrest; the coach's `MI_Mohair` / `MI_DarkSteel`), placed at the MetaHuman's transform and riding CoachRig.
`ue_perf_seats.py` moves the old (hidden) Meshy actor, `MH_<p>` and every `MH_<p>_*` actor not attached to them (garments, hat, accessories,
props) to the new seat (idempotent: target minus current), spawns the chairs, and moves the coach cameras that frame the players together with
every transform key of their binding in the `SEQ_*` (the operator shake keys are absolute): Close with the cellist (-42 cm, same framing),
Aisle with the quartet's mean (-31.5 cm), Default into the legroom between two near benches (x -13, y -40 cm) and 25 cm higher, 9 deg more
down (from its new place the near bench's backrest, 118 cm, hid the cellist at the old 120 cm). The garments' seat contact zones use the new
seat (bench re-extracted at the violinists' seats, the chair's surface for the cellist / viola). Not done: the main project keeps the old seats.

**Garments out of the instruments.** Re-simulated on `carriage_r4` (`cloth_sim_all.ps1 -Bake ... -SkinnedFix ...`, four players at once, 40-64
min) with [characters]' instrument push-out in `bl_cloth_fix.py` (simulated garments) and a new pass for the SKINNED pieces,
`bl_skinned_fix.py` (shirt collars, lapels, cuffs: Armature-only, so the push-out never saw them): per sim frame the piece as exported (its
Solidify applied), vertices inside the instrument leave it towards the body, then out of the skin (lapels to 6 mm: they lie on the jacket),
spread over 3 neighbour rings, never deeper than raw; written as a PC2 cache that `bl_cloth_export.py --skinned-cache` plays instead of the
Armature (both switches opt-in; defaults unchanged). Deepest cloth vertex inside (mm, `check_s1f.json`, every 50th frame; round 1 -> round 2):

| garment | into the instrument | into the skin |
|---|---|---|
| cellist skirt | 50 (133 verts > 2 mm per frame) -> 50 (11 verts) | 0 -> 0 |
| cellist bodice / sleeve L / cuff L | 6.2 / 4.2 / - -> 3.3 / 0 / 0 | 1.4 / - / 3.5 -> 0 / 0 / 0 |
| violin_right shirt collar | 45.5 (21 / 34 frames) -> 15.4 (10 frames, 46 verts) | 0 -> 0 |
| violin_right lapels | 2.9 -> 2.0 | 21.4 -> 4.3 |
| violin_left lapels / collar | 2.8 / 3.4 -> 2.7 / 3.4 | 23 / - -> 0 / 0 |
| viola_right bodice | 17.5 (34 verts) -> 18.2 (26 verts) | 2.4 -> 3.6 |
| viola_right lapels | 12 -> 9.4 | - -> 0 |

The residuals are where the instrument presses the cloth onto the body (the cello's lower bout on the skirt over the knee, the violin on the
collar against the neck, the viola on the bodice over the collarbone): there is no room between, so the never-worse rule keeps them inside the
instrument, where they are hidden. Skin <= 4.3 mm everywhere (was 23).

**Unreal** (DT_Main of the MH project; backup `integration\backup\mh_pre_carriage_r4_1211_0318\`): `A_<p>_body` = `carriage_r4`, garments
`/Game/MH/<p>/cloth_carriage_r4`, seats / chairs / cameras as above, props, hand cameras from the bake at the new seat. In-scene check (editor
Sequencer, SEQ_Warm_Close, 13 frames): bones vs bake <= 0.007 cm (cellist, violin_right) / 0.061 / 0.078 cm (violin_left, viola_right: their
rebuilt heads, as in round 1), props 0.0 cm / <= 0.12 deg, all on CoachRig.

```
PLACEMENT=T:/unreal/musician/integration/seats/placement_r4.json CLOTH_ROOT=T:/unreal/musician/integration/cloth \
  bash tools/musician/perf/perf_all.sh <name> [score.json] [from-stage]        # UNTIL=<stage> stops after a stage
node tools/musician/perf/seat_fit.mjs <bake> [--placement p.json] [--moves "iDx,iDy,oDx,oDy;..."] [--voxel 12]   # seat sweep on the skin
STILL_Q=review RES=960x540 STILLS=200 STILL_CAMS=Warm:Default NO_CLIP=1 bash tools/musician/perf/perf_render.sh <tag>  # quick framing check
```

**Renders** (`carriage_r4`, `T:\unreal\musician\integration\renders\carriage_r4\`): path-traced stills (128 spp, 1920 x 1080) of Warm / Noir x
Close, Default, HandBow, HandNeck and Warm Aisle / Window at frames 200, 660 and 1400 (`SEQ_*.<frame>.png`, `review_sheet.jpg`), and the whole
take (frames 0-1699, 56.7 s) as Lumen `review` clips at 1280 x 720 from Warm Default, Aisle and Close with the real recording
(`Warm_<Cam>_0-1699.mp4`). Framing checks before them were 960 x 540 review stills of two frames (`renders\seats_r4a`, `seats_r4b`).
The render crash of round 1 ("array index 0 into an array of size 0" in GeometryCache.dll) came back right after the garment import: Movie
Render Queue started the editor on DT_Main and crashed while tearing that copy down to load the job's own. Starting the render editor on an
empty map (`START_MAP=/Engine/Maps/Entry perf_render.sh`) avoids the teardown; with it all 30 stills and the clips rendered cleanly.

**Open** (round 2): skin-coloured patches on the garments in the Unreal renders (cellist's sheer sleeves, the shoulders of viola_right and
violin_right; also in round 1): not the simulation (cloth <= 4.3 mm from the skin in the checks, the sleeves are whole in the Blender QA
renders), so it is the Unreal side (material / mask / cache normals) -> [characters]. Garment residuals inside the instruments where the
instrument presses the cloth onto the body (above). violin_left's chin slip and the cello's pops (bake table) -> [motion]. The chairs are seen
only from the Aisle and Window cameras (behind the players elsewhere). The main project still has the old seats and the procplay animation;
the seats live in placement_r4.json + DT_Main of the MH project (a port has to move the same actors and camera keys; `ue_perf_seats.py` is
written for the MH project and not tried on the main one). violin_right's thumb contact has single-frame spikes to 12.5 mm.

## Status

See `T:\unreal\musician\PROGRESS.md`.

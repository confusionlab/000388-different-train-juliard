# The quartet in a 3D carriage (WebXR)

`train.html` puts the green-screen quartet into a fully modelled railway coach. The musicians are
stereoscopic video, and everything around them is real 3D geometry. You stand in the aisle, and the coach
has true 6DoF depth: walk, lean and look around, with the footage's look kept (warm, slightly faded, grainy).

```
npm run dev:vr            # then on the headset: https://<PC-IP>:3881/train.html
```

Headset controls: trigger or pinch plays and pauses (twice quickly: quartet Video / 3D); squeeze recenters. The view is recentred on entering VR.
Two switches lie on the aisle floor in VR: Video | 3D and Warm | Noir (point and select).
On the desktop page there are Grade, Exposure, Speed (landscape), Train motion (see **Train motion** below), Quartet, Look (Warm / Noir, key L) and Film pass controls.

## The coach (`tools/train3d/build_coach.py`, Blender 5.2)

The coach is procedural, modelled on the carriage of the quartet composite.

**Geometry.**
* Benches: crowned, lumpy mohair upholstery with seat dips and piped seams; flat-bar aisle brackets with
  bolts; seat pans; pedestals with floor flanges; chrome grab handles.
* Windows: steel frames with rounded pane openings, rubber gaskets, raised rims, four-pane transoms,
  latches and screws.
* Walls and ceiling: posts with pilasters, riveted seam strips, a heater duct with louvred grilles, sill
  ledges, ceiling ribs and battens, lathe-turned globe lamps, luggage racks.
* Floor and ends: individual planks with gaps over a dark sub-floor, and end doors.
* Detail level: the 12 benches and 6 bays around the viewer are high detail; the rest are lighter. The
  coach is about 357k triangles, 39 meshes, and about 55 draw calls for the whole scene.

**Materials.** Six texture sets were generated with FLUX 3 Image Klein: worn mohair, greige, cream and
olive paint, floor wood, aluminium. `gen_coach_textures.py` generates them and `make_coach_textures.py`
makes them seamless and matches them to the reference palette. Each has an albedo and a packed
normal + roughness map, as KTX2 (Basis, encoder in `tools/train3d/coach_basis`).

**Lighting.**
* Five 3072² lightmap atlases (near seats ×2, near shell, other seats, other shell), unwrapped with
  xatlas (`coach_xatlas.py`).
* Path-traced in Cycles at 1536 samples with window portals, saved as raw linear data and denoised with
  OIDN.
* A second baked pass adds cavity dirt, worn edges and stains.
* An HDR reflection probe (`coach_probe.exr`) gives chrome, paint, floor and glass their highlights, and
  the mohair gets a grazing-angle sheen.
* `encode_lightmap.py` denoises, applies the grime, encodes KTX2 and writes the probe.
* Blender 5.2 `Image.save()` writes display-encoded EXR, so bakes are saved as `.npy`.

**Windows.** Far panorama, tree line and trackside layers are intersected along each eye's view ray, with
per-layer motion blur, behind dusty glass that reflects the interior. Soft shadow bands drift through
the baked light with train speed. The camera and world never move.

```
<work>/envs/flux3/Scripts/python tools/train3d/gen_coach_textures.py      # FLUX sources -> T:/dt-work/coach/tex_raw
python tools/train3d/make_coach_textures.py --ktx                         # texture sets + exterior -> public/train/coach_tex
blender --background --factory-startup --python tools/train3d/build_coach.py -- [--samples 1536] [--lm 3072] [--preview]
python tools/train3d/encode_lightmap.py [--fast]                          # denoise, grime, KTX2, probe
```
Add `--dev` to the last two commands to write into `public/train/coach_dev` without touching the live page.
The work venv needs `oidn` and `xatlas`.

## The quartet (green screen → stereo → key)

Source: `287_0880.MXF` (Sony FX6, 4096×2160, 29.97 fps, about 300 Mb/s, a 10.5-minute take), streamed from
Drive in byte ranges (`-request_size` in ffmpeg / chunked curl). Drive's anonymous quota cut the download
at 4.09 GB, which is the first 107 s. The musicians start playing at about 1:34, so the scene uses
1:34.0–1:47.2 (396 frames). With the full file, rerun the same steps on a longer section.

1. **Segment.** Crop to 16:9 (3840×2160), Lanczos to 1920×1080. Audio is the two camera-mic channels,
   loudness-normalised.
2. **Stereo (StereoPilot wide).** Run on the clip and on its mirror, then `tools/vr/build_wide_sbs.py`.
   This gives a 2× baseline pair with both eyes generated. Disparity is −1.5% to +0.1% of the width. The
   caption embedding is reused from the cache, so the T5 encoder is not needed.
3. **Chair-free hint.** `tools/train3d/chair_hint.py`. The musicians sit on grey folding chairs that a green
   key would keep. SAM 2.1 (hiera-large, video) tracks the four chairs from a few clicks on frame 0 of the
   source. Tracking is occlusion-aware, so legs and skirts in front of a chair stay. The masks are warped
   into each eye with optical flow. Hint = rough green key AND NOT dilated chairs, with small screen
   blobs removed.
4. **Key (CorridorKey 2.0).** `infer.py --hint_video` runs on each eye, with hint quality 0.9 and despill
   0.85. It produces clean hair, bow and string edges, and no chairs.
5. **Person masks.** `tools/train3d/composite_masks.py`. SAM 2.1 tracks each musician and each instrument in
   both eyes from the clicks in `tools/train3d/people_clicks.json` (made on the left eye, moved into the right
   eye by optical flow). Bows and anything else in the matte go to the nearest object.
6. **Pack as depth layers.** `tools/train3d/composite_pack.py` writes one H.264, 3840×2160
   (`public/train/quartet_layers.mp4`): the two eyes' colour on top (1920×1080 each); below them the two eyes'
   matte tiles (1440×810) and two half-size "back plates". Colour, mattes and both eyes stay frame-locked on
   every headset, with no VP9 or HEVC alpha needed. The packer also
   * grades the camera log to a neutral picture (BT.709 tagged) and extends the solid colours out through
     the soft edge, so there is no dark or green fringe;
   * drops stray matte islands (chair remnants) and keys the cello's endpin back in;
   * writes three mattes into each matte tile so the sharp one survives 4:2:0: G = everybody, B marks the
     aisle-seat players, R says how far the window-seat players continue behind them;
   * paints the aisle-seat players out of the back plate (push-pull fill);
   * measures each player's mean left/right disparity.

## The composite (`src/train/main.js`, `public/train/people.json`)

**Placement** (`public/train/people.json`). The cellist's seated height (880 px ≈ 1.30 m) gives the scale:
the frame is 2.84 × 1.60 m at the front players' depth, which puts the folding-chair seats at 0.47 m, level
with the coach cushions (0.46 m). The pairs sat 1.19 m apart on set but the coach rows are 1.0 m apart, so
each pair is placed on its own bench. Each layer has a frame rectangle (`uv`), a frame point (`anchor`) that
stands at a coach position (`at`), a `scale` and a `disparity`. Each eye sees only its own view (three.js
layers 1 and 2). `look` holds the trims: `key` (light level), `tint`, `window`, `wrap`, `floor`,
`shade_back`, `shadow`, `edge`, `behind`, `tone`, `film`.

**Depth layers.** Each pair is two planes: the aisle-seat player just in front of the aisle armrests
(z = 0.45) and the window-seat player on the bench (z = 1.0, enlarged 1.18× because he sat further from the
camera, feet on the floor). The planes are depth-tested, so backrests, armrests and handles cover the players
behind them, and the players shift against each other as the viewer moves. Each eye's picture is moved by
half the player's mean disparity, so the stereo places the player at the plane and StereoPilot's disparity
only adds the relief within the player. Where a front player moves off a back player, the back plate shows
him continued for a few centimetres (`look.behind`).

**Light.** The players are linearised and relit in the coach's scene-linear light:

* An ambient probe (a 64×40 HDR render of the coach from the aisle, without the players, redone every few
  seconds on the desktop and once before entering VR) measures the light on pale surfaces facing the aisle
  and the radiance of the glass. That sets the players' level and white balance and the colour of the light
  wrap, and it follows whatever the coach's materials and lighting become.
* Light wrap: on the outermost 2-3 pixels of the silhouette only, a little (0.2) of the light of whatever is
  behind on the window wall (glass or wall, found from `coach.json`'s window layout along the view ray).
* A contrast and saturation trim on the footage (`look.tone`), so faces keep their contrast under AgX.
* The light falls off toward the floor, and the front players shade the back ones.
* Matte: four extra taps soften it by about half a pixel, then a small choke. Inside the matte the players
  are fully opaque.

**Shadows.** Every frame the players' matte is drawn into a 384×192 target as seen from the aisle
(R = front layer, G = back layer) and mip-blurred. `addGrade()` patches every coach material to look it up:
contact shading where a body is just off a surface (cushions, backrests, floor under the shoes, the wall
behind), and a soft shadow cast toward the aisle by the window light. It works on any built-in material the
coach uses (unlit or lit), and it is the same world-space shadow in both eyes.

**One film print.** Materials produce scene-linear light. The print is AgX, then the grade (warm, slightly
faded, lifted blacks, soft whites), then 24 fps grain that is identical in both eyes.

* With the film pass (the default): the renderer has a half-float output buffer and `renderer.setEffects()`
  (three r186). three renders the scene, in XR both eyes side by side, into the HDR buffer; the film pass
  takes only what is brighter than a threshold (the window highlights), blurs that at 1/4 and 1/8 resolution
  (clamped per eye) and adds a little of it back as bloom and warm halation, then prints. It does not veil
  the picture. A faint vignette is added on the desktop only; flicker is off (`look.film`).
* Without it (`?post=0`, the Film pass checkbox, or automatically when a headset cannot hold 77% of its
  frame rate over the first seconds): the same tone curve, grade and grain run inside every material
  (`filmGrade()` / `filmFinish()`), straight to the headset's framebuffer with its MSAA and foveation. Only
  the bloom is missing.

`filmGrade(c)` contract for coach shaders: call it last, on the colour after `tonemapping_fragment` and
`colorspace_fragment`. The renderer's own tone mapping stays off (`NoToneMapping`); the print does it.
A coach shader that calls `filmGrade()` on a finished display colour without three's tonemapping chunk (the
first `coach.js` window shader) is switched to `filmGradeDisplay()` on load, which keeps that colour.

Checks: `.work/comp_shot.mjs` (desktop views), `.work/comp_xr.mjs` (a real WebXR session under the IWER
emulator, film pass on and off), `.work/comp_perf.mjs`.

```
ffmpeg -ss 94.0 -t 13.3 -i 287_0880.MXF -filter_complex "[0:v:0]crop=3840:2160:128:0,scale=1920:1080:flags=lanczos[v];..." seg/quartet_gs.mp4
run_stereopilot.py seg/quartet_gs.mp4 --tag gs_right ; run_stereopilot.py mirror/quartet_gs.mp4 --tag gs_mirror
python tools/vr/build_wide_sbs.py --clip seg/quartet_gs.mp4 --right .../gs_right/quartet_gs_right.mp4 \
    --mirror-right .../gs_mirror/quartet_gs_right.mp4 --model gs_wide --out wide
python tools/train3d/chair_hint.py seg/eye_L.mp4 seg/chairs.json seg/hint_L.mp4 --src seg/quartet_gs.mp4   (and R)
CorridorKey2.0/venv/Scripts/python infer.py --input seg/eye_L.mp4 --hint_video seg/hint_L.mp4 \
    --hint_quality 0.9 --despill_strength 0.85 --outputs alpha fg --crf 12 --output_dir ck_L        (and R)
python tools/train3d/composite_masks.py seg/eye_L.mp4 tools/train3d/people_clicks.json comp/labels_L.mp4
python tools/train3d/composite_masks.py seg/eye_R.mp4 tools/train3d/people_clicks.json comp/labels_R.mp4 --ref seg/eye_L.mp4
python tools/train3d/composite_pack.py --work T:/dt-work/gs --out public/train/quartet_layers.mp4   (about 12 min)
```

Working files live in `T:\dt-work\gs` (the T5 SSD). `dt-work` is a junction to `T:\dt-work`.

## 3D quartet (`src/train/quartet3d.js`, `public/train/quartet3d/`)

An alternative to the video layers: the four players as animated 3D characters. Switch with the
**Quartet: Video | 3D** control, `?quartet=3d`, or in VR with a quick double trigger / pinch, or by pointing at the
small floor switch in the aisle and selecting. Video stays the default and is untouched. The characters load the first
time 3D is chosen; until then the video layers stay up.

The motion is **captured from the footage** (bow strokes, bow lifts and rests, instrument and body motion); nothing is
synthesised from the sound any more. It comes in three layers (clip, then the two live ones, in this order every frame):

1. **Correction** (offline, baked into the GLBs as clip `<person>_play`): everything that turns the capture into a
   physically consistent performance using the video evidence: retarget, seat and feet, instrument pose, bow on the
   string (contact point, squareness, tilt and string), left hand on the neck, right arm from the frog, bow-change
   timing, inference where the bow is hidden, filtering, fingering and vibrato. This is `perf_solve.py` without its
   humanising layers (`solve_raw/`).
2. **Humanizer** (live, `src/train/humanize.js`): breathing and cues, sway, nods, glances (also at the viewer), scapula,
   follow-through, weight shifts, asymmetries, 1/f drift and tremor, added procedurally every frame on a running clock
   (so every loop is different), then the contacts are closed again live: violin and viola ride on jaw and chest, the bow
   keeps its baked place on the instrument, both arms are re-solved by analytic two-bone IK with the baked elbow as
   pole. What needs the whole performance (on-string weight, slow stroke position, reach, string level, hand lag, nod
   impulses, vibrato, loudness, entries and exits) is computed offline and shipped as per-frame driver tracks,
   `public/train/quartet3d/drivers.json`.

   Controls: **Humanize: Live | Off | Baked**, **Amount** and per-layer gains under **Layers** in the desktop bar;
   `?humanize=1|0|baked`, `?hz=<amount>`, `?hz_seed=<n>`, `?hz_<layer>=<gain>` (layers: breath, cue, glance, viewer, sway,
   nod, scapula, follow, shifts, asym, drift, tremor). `Baked` plays the clip `<person>_human` of the same GLB, which
   has the offline humanising pass (`perf_humanise.py`, same layers and amplitudes) baked in: the fallback and the
   reference the live module was written against. Measured cost and stability are in the table below; `q3d.humanizer.stats`
   has them live (`.work/perf_live.mjs` runs the check).
3. **Live corrector** (`src/train/corrector.js`, last): *how the instruments are held* is no longer taken from the
   capture. Every frame, after the humanizer (and with Humanize Off or Baked as well), the corrector places the
   instrument from body anchors, closes the jaw onto the chinrest, puts the left hand on the neck and the right hand on
   the frog, locks the bow hair onto the played string and plants the feet, by logic. The bow's travel and the bow
   arm come from its **bow-stroke model**: the capture gives only the *events* (bow changes with their place on the
   hair, which string and when it changes, on / off the string, the stopping finger), the motion between them is
   synthesised smooth and zero-lag. What the capture still decides frame by frame: the hand's position along the neck,
   body sway, cues and breaths. See **Live corrector** below. The humanizer's own contact closing (above) still
   runs, but the corrector overrides the holds; with **Corrector: Off** the picture is clip + humanizer as before.

The alternative to all three layers is the **procedural** mode (`?anim=procedural`, **Animation: Procedural**): every
joint synthesised live from the capture's events, nothing played back; see **Procedural playing** below.

**Segment and clock.** The captured segment is 94.0 to 150.7 s of take `287_0880` (56.7 s, 1700 frames; the players start
at about 94 s): the first 1700 frames, one GEM-X run, of a 94 to 160 s cut (`T:\dt-work\quartet3d\perf_long`). The
pipeline was developed on 94.0 to 108.7 s (441 frames, `T:\dt-work\quartet3d\perf`); any other length is one command.
`quartet.json: segment` records `source_start_s`, `duration_s` and `video_offset_s`: segment time = keyed-video time +
`video_offset_s` (0 now: the 13.2 s video is segment time 0 to 13.2 of the 56.7 s). The 3D mode has its own clock and sound,
`public/train/quartet3d/audio.m4a` (the whole segment, looped; a 0.35 s fade at the loop point), and the last 20 frames
of every clip ease into the first frame, so it loops without a jump. `main.js` hands play state and time from the video
element to that audio element and back when the mode changes (`media()`, `handover()`); Video mode keeps its own clip.
Clip time = segment time x 29.97 / 30 (one key per source frame, stamped at frame / 30).

**Sources.** Footage: the camera original `G:\My Drive\Projects\000388-different-train-juliard\Main\287_0880.MXF`
(Drive for desktop, streamed), cut to `T:\dt-work\quartet3d\perf_long\seg` (1080p and 4K). Body: GEM-X (SOMA 77 joints,
monocular; first 1700 frames in `T:\dt-work\quartet3d\perf_long\gemx_tmp\out_000`). Characters and instruments: `T:\dt-work\chars` (`tools/train3d/quartet3d_assets.json`).

### Pipeline (`tools/train3d/perf_*.py`, work files in `T:\dt-work\quartet3d\perf_long`)

One entry point runs everything for a given cut, in resumable stages:

```
python tools/train3d/perf_run.py --source "G:/My Drive/Projects/000388-different-train-juliard/Main/287_0880.MXF" --start 94.0 --end 160.0        --work T:/dt-work/quartet3d/perf_long --mocap-out T:/dt-work/mocap/out_long [--frames N] [--stages cut,labels,tracks,bow2d,gemx,dump,solve,verify,build,pack,stills]
```

For another length change `--end`. Every stage skips work that is already done (`--force` redoes it), so the same
command resumes after an interruption; run long stages detached (`Start-Process`) with their output in a log. GEM-X
takes at most 1800 frames: it is run in chunks of 1700 frames with 100 frames of overlap and stitched in the first
chunk's world through the static camera; SAM 2 in chunks of 600 frames, each prompted from the previous chunk's last
masks; CoTracker in windows of 400 to 600 frames. SAM 2 on 600 frames fills most of a 32 GB card: do not run CoTracker
at the same time (`labels,gemx` and `tracks,bow2d` can otherwise run side by side). On the 66 s cut: cut 2 min, labels
13 min, tracks 3 min, bow lines 20 min, GEM-X about 17 min a player per 1700 frames. The per-stage commands are at the end.

1. **2D evidence** (static camera, 4K):
   * `composite_masks.py`: SAM 2.1 masks of the players and instruments (as for the composite).
   * `perf_bow2d.py`: the bows as line segments. A per-pixel temporal median (over the samples in which the pixel shows green
     screen, so a bow resting in one place for a long time does not become part of it) is a clean plate; the difference to it,
     minus its morphological opening, keeps thin moving structures; the SAM masks cut bodies and instruments out, so
     what is left is the bows in front of the green screen. A weighted Hough transform gives line candidates per frame,
     a Viterbi pass picks one per player (the two bows of the right pair jointly), a least-squares refit and a profile
     along the line give the line and its visible ends (the tip, and the lowest visible point towards the frog).
   * `perf_tracks.py`: CoTracker3 (torch.hub, public weights) on 4K crops: the cellist's bow hand, the cello scroll,
     two points on each violin / viola, the left hands. Points are placed once in `perf_config.json` (`--preview`).
   * GEM-X per player (`mocap/run_quartet.ps1`): torso, head, legs, left arm.
2. **3D solve** (`perf_solve.py`), in each player's seat frame, with the footage camera brought into that frame by
   putting the rig's head where the capture's head is:
   * *Body*: GEM-X rotations retargeted as before (quaternion smoothing: hips sigma 6 frames, legs 4, spine 2.5, the
     rest 1.6); pelvis fixed on the seat, feet planted by IK (no foot or hip sliding by construction).
   * *Violin / viola*: direction from two tracked points (near the chin and the scroll or upper bout), back-projected
     with the known distance between them. Three things a side view does not give are calibrated from the footage
     itself, once per player: the chinrest's place against the jaw (it sits under the jaw's side, well behind the
     chin), the slide along the axis (the bow's mean sounding point must be about 4 cm above the bridge) and the roll
     about the strings (the bow's median tilt must fall on the string planes).
   * *Cello*: scroll on its tracked ray at the left shoulder's depth, endpin on the floor along the seen line; roll
     from the bow's median tilt.
   * *Bow, violin / viola*: the bow's image line and the camera span a plane. The bow is the line of that plane
     perpendicular to the strings, through the point where the bowed string crosses the plane (that is the sounding
     point). Its angle about the strings is the string plane (so elbow height follows the string); the tip's image
     fixes which point of the hair is on the string (the stroke position). By construction the solved bow reprojects
     onto the seen line and tip.
   * *Bow, cello*: seen almost end-on, it pivots in the image about the point where it crosses the strings (hidden
     behind the fingerboard; `cello_contact_px`). A polar search about that point in the thin-structure map (the
     tip's motion-blurred fan on one side, the hand on the other) gives the image line; the tracked hand and the fan's
     end along that line give stroke position and the bow's slant (it is not held square to the strings).
   * *Off the string* (bow in the lap, cello bow in the air): frog where the visible bow ends, direction from line
     and tip with the bow's length; where nothing is seen the neighbouring seen poses are carried over. A stretch with
     no line between two playing stretches stays "playing" unless a resting bow is seen in it.
   * *Filtering*: stroke position gets only a 5-frame quadratic (cubic for the cello) Savitzky-Golay filter, so bow
     changes stay sharp; string angle a 3-frame median and sigma 0.8; sounding point sigma 3.
   * *Hands (believable, not captured)*: left hand at the tracked place along the fingerboard; one stopping finger per
     bowed note (bow changes are the notes), its tip put on the bowed string (the hand shifts by what is missing, eased),
     lower fingers down, the others hovering; vibrato (5.4 to 6.4 Hz, cello 4.8 to 5.8) on notes held 0.3 s or more.
     Right hand: bow hold with compliance (fingers reach and the hand pronates towards the tip, curl at the frog);
     arm by IK from the frog with the elbow in the plane of the stroke; window-seat elbows and wrists kept off the wall.
3. **Humanising layers** (offline version `perf_humanise.py`, run inside the solve: `--humanise <amount>`, amplitudes
   in `perf_config.json: humanise`; live version `src/train/humanize.js`, same layers, same amplitudes, read from
   `drivers.json`). They are added to the captured body *before* the constraints are closed again, so bow, string, left
   hand, seat and feet stay exact; stroke position, string angle and sounding point are never touched. `solve_raw/` is
   the correction layer alone (clip `_play`), `solve/` has the layers baked in (clip `_human`).

   | layer | what it does | default |
   |---|---|---|
   | `breath` | chest and shoulders at each player's own wandering rate (3.3 to 4.2 s), inhale 40 % of the cycle | chest 0.9 deg, shoulders 1.1 deg |
   | `cue` | before an entry (bow lands on the string) a sharper in-breath, the head lifts and nods into the note; the desk partner answers at a third | chest 2 deg, head 3 deg, peak 0.22 s before |
   | `glance` | head turns to the desk partner before an entry and (sometimes) as a phrase ends | 13 deg (6 deg with a chin instrument) |
   | `sway` | torso turns and tips with the slow part of the stroke, leans in with the loudness; the head counter-turns | yaw 2.6, roll 1.2, lean 1.8 deg |
   | `nod` | small nod on strong down-bow changes | 1.3 deg |
   | `scapula` | bow-arm shoulder reaches towards the tip and lifts for the low strings | 7 deg, 3 deg |
   | `follow` | at a bow change the hand lags the stick (wrist and fingers follow through); the instrument gives a little | 9 deg wrist, 0.3 deg instrument |
   | `shifts` | weight shifts on the seat every 5 to 11 s and after a phrase ends, with an out-breath and dropping shoulders | 1.6 deg |
   | `asym` | fixed asymmetries per player (a shoulder higher, the head tilted) | 1.3 deg |
   | `drift` | 1/f postural noise, 0.03 to 1.2 Hz, on pelvis, spine and head; 1.4 x while resting (never still) | 0.3 / 0.5 / 0.75 deg |
   | `tremor` | 8 to 11 Hz physiological tremor on the instrument and the resting bow, plus slow wobble of the resting tip | 0.04 deg |
   | `hair` | damped spring on hair bones where the rig has them (violin_right) | |

   Not done: blinking and eye-lines (no face rig, no eye bones), skirt secondary motion (skirts are skinned to the thighs).
4. **Build and pack**: `quartet3d_build.py` (`prep`; `export --loop 20`, one Blender per player in parallel, both
   clips in one GLB; `scene` from the footage camera) and `quartet3d_pack.py` (KTX2 textures, kept in a cache by
   content, `quartet.json`, `audio.m4a`, `drivers.json`). The characters are shown at `scale` 0.95
   (`perf_config.json: coach_scale`): GEM-X's metric guess makes the players about 5 % larger than the video composite
   shows them (cellist's head top 1.36 m against 1.30 m). The window-seat players are turned 10 degrees towards the aisle
   and sit 5 cm nearer to it, which keeps the bow arm out of the window wall.

### Measured (`perf_long/solve/quartet.json: diag`, `perf_long/verify/`)

Segment 94.0 to 150.7 s, 1700 frames. Bow-change timing: sign changes of the solved stroke against a second detector
on other evidence (violins and viola: the tip in the raw plate difference; cello: the CoTracker3 track of the bow hand
where that track is alive, the solve itself taking the strokes from optical flow), and by hand on film strips of the
development segment (violin_left 5 of 5 changes within 0.5 frame). Reprojection: solved bow against the seen bow line.

| | cellist | violin_left | viola_right | violin_right |
|---|---|---|---|---|
| frames on the string (of 1700) | 1261 | 1432 | 1481 | 1019 |
| stroke position directly seen, of playing frames | 72 % | 85 % | 52 % | 92 % |
| bow line directly seen, of playing frames | 100 % | 85 % | 69 % | 95 % |
| resting bow directly seen, of resting frames | 86 % | 0 % | 64 % | 81 % |
| all frames with the bow directly observed (rest inferred) | 76 % | 72 % | 54 % | 88 % |
| bow line reprojection while playing, px at 1080p (median / mean / p95) | 35.0 / 33.8 / 37.5 | 4.1 / 5.7 / 11.2 | 7.2 / 10.7 / 26.4 | 7.8 / 12.2 / 43.7 |
| same, without the humanising pass | 35.0 / 33.7 / 37.3 | 4.3 / 5.9 / 10.6 | 6.3 / 9.8 / 26.3 | 7.8 / 12.4 / 45.2 |
| same, instrument-anchored (rig-vs-footage offset of the instrument taken out) | 35.0 / 33.7 / 37.3 | 4.4 / 6.1 / 9.4 | 6.8 / 9.6 / 25.4 | 5.2 / 8.7 / 39.2 |
| resting bow line, px (median / mean / p95) | 44.5 / 47.1 / 67.1 | 146.3 / 142.8 / 155.6 | 7.7 / 45.2 / 238.3 | 13.5 / 21.3 / 37.9 |
| bow changes found by the solve | 216 | 289 | 58 | 149 |
| independent detector: changes found / matched within 3 frames | 92 / 90 | 82 / 81 | 19 / 18 | 112 / 108 |
| bow-change timing error, frames (median / mean / p90) | 0.41 / 0.67 / 1.82 | 0.21 / 0.39 / 0.89 | 0.84 / 0.98 / 2.12 | 0.06 / 0.10 / 0.17 |
| independent changes matched within 1 / 2 frames | 73 % / 91 % | 91 % / 96 % | 58 % / 79 % | 95 % / 96 % |
| hair to string, mm (mean / max) | 3.6 / 60.0 | 0.2 / 30.5 | 3.6 / 80.5 | 2.2 / 46.9 |
| stopping fingertip to string, mm (mean / max) | 6.0 / 70.6 | 2.5 / 20.2 | 1.0 / 21.0 | 2.0 / 12.9 |
| foot / hip slide, mm | 0.00 / 0.00 | 0.00 / 0.00 | 0.00 / 0.00 | 0.00 / 0.00 |
| closest bow to a neighbour's head centre, m | 0.58 | 0.15 | 0.26 | 0.17 |
| bow frog / tip nearest the window wall (z, wall at 1.40 m) | 1.02 / 0.65 | 1.25 / 0.97 | 0.76 / 0.71 | 1.28 / 1.06 |

Notes on the numbers.
* The cello's line error is a constant offset of about 30 px between the model's and the seen pivot on the strings
  (this rig is shorter than the player and sits lower); the direction of the bow follows the seen line.
* violin_left's resting bow is never in view (hidden behind the cellist): his rests are inferred from the bow
  disappearing above his violin for more than 1.5 s, and the "resting line" figure for him is not meaningful.
* viola_right: the tip leaves the top of the frame whenever she plays near the frog, so about half of her stroke
  positions are carried across from the seen parts (long notes stay long notes).
* cello: on 28 % of her playing frames the bow is seen so nearly end-on that only the timing and the relative size of
  the stroke are read from the image (hand travel at the usual scale about the usual place on the bow).
* Keep-out between players (stick against the neighbours' skinned surface from the shoulders up, 8 cm; turned about
  the contact point, timing untouched): smallest clearance before / after, m: cellist 0.463 / 0.463 (0 frames corrected, at most 0.0 deg), violin_left 0.063 / 0.080 (38 frames corrected, at most 5.0 deg), viola_right 0.079 / 0.079 (1 frames corrected, at most 0.0 deg), violin_right 0.004 / 0.080 (143 frames corrected, at most 20.7 deg).
* Live humanizer (Chrome on the build PC, all four players, `.work/perf_live.mjs`): 0.075 ms per frame for the
  humanizer with IK (mixers alone 0.057 ms). Over all 1700 frames: no non-finite values; elbow never more than
  10.5 degrees from the baked elbow direction (no flips; 20.7 at three times the amount); left hand to instrument drift
  0.0001 mm; wrist target missed by at most 11.2 mm (arms that are at full reach in the capture);
  bow against instrument unchanged (0.0010 mm) except on the 5 frames where the live keep-out clamp turns the
  bow (frog swings up to 9 mm about the contact point).
* Assets: audio.m4a 0.92 MB, cellist.glb 12.44 MB, drivers.json 0.43 MB, quartet.json 0.00 MB, viola_right.glb 10.45 MB, violin_left.glb 12.97 MB, violin_right.glb 11.74 MB; total 49.0 MB (each GLB holds both clips).
* Artefacts: `T:/dt-work/quartet3d/perf_long/verify/` (`sbs_still_*.jpg` and `sbs_stills_sheet.jpg`: footage above render from the footage camera;
  `overlay_solve.mp4`: solved bows, instruments and arms drawn over the footage, every frame; `timing_*.png`, `timing.json`,
  `checks.json`, `numbers.md`), `T:/dt-work/quartet3d/perf_long/solve/quartet.json` (`diag` per player), `.work/perf/` (browser stills, `live_long.json`).

### In the scene

`quartet.json` gives each player's seat (the floor point under the pelvis), the scale and the segment. There are no scene
lights (the coach is lightmapped), so the players' materials are lit in the shader, in coach space:

* fill from the ambient probe that also lights the video players (more from the windows across the aisle);
* a wrapped key from their own window wall, with a real specular lobe; on skin (found by colour, the
  characters have one texture) the wrap is wider, its terminator warm, and roughness has a floor;
* the coach's reflection probe as specular radiance, also on the instruments' varnish;
* the aisle-seat players shade the window-seat players;
* the players are drawn into the same matte that shades the coach (R aisle seat, G window seat), so cushions,
  backs and floor get the same contact and cast shadows as in video mode;
* `filmGrade()` last, so they are in the same print. Trims: `look` in `quartet.json` overrides the defaults
  in `quartet3d.js`.

That is the plain shading of `quartet3d.js`. It is used with `?fx=0`, or when the look assets are missing. Otherwise the
look module below replaces the players' materials (the matte, the clock, the humanizer and the corrector stay as they are).

### Side by side with the footage (`src/train/sbs.js`)

`train.html?sbs=1`, or the **Side by side** button, puts the source footage on the left and the 3D view on the right.
The footage is `public/train/quartet3d/ref.mp4`: the same 1700 frames and 56.72 s the motion was captured from
(GEM-X chunk 0, 94.0 to 150.7 s of 287_0880.MXF), at 1280x720 with a keyframe every 15 frames, about 9.5 MB.
It is muted, and the 3D quartet's audio is the clock. It follows with a hard seek when it drifts more than 0.12 s,
or on pause or scrub, and otherwise nudges playbackRate between 0.92 and 1.08. In headless Chrome the measured drift
while playing is about 2 ms. The slider under the footage seeks both views. Turning it on switches to 3D mode and an
aisle camera that shows all four players; orbit freely after that. It is hidden in VR.
Rebuild the footage: `ffmpeg -i T:/dt-work/quartet3d/perf_long/gemx_tmp/src_000.mp4 -an -vf scale=1280:-2 -c:v libx264
-preset slow -crf 24 -pix_fmt yuv420p -g 15 -movflags +faststart public/train/quartet3d/ref.mp4`.
Check: `node .work/sbs_check.mjs`.

## Live corrector (`src/train/corrector.js`, `src/train/corrector_rigs.js`)

The capture is good at *what* is played and at the body's motion, and bad at *how* the instruments are held (the
violins sat in front of the chest, the jaw 4 to 18 cm off the chinrest, left hands beside the neck, a thigh inside the
cello). The corrector replaces the holds with logic, live, as the **last** animation layer:

```
mixers (clip <p>_play, or <p>_human when Baked)  ->  humanizer (Live)  ->  corrector (Live)        every frame, quartet3d.update
corrector.restore() ; humanizer.restore() ; mixers.setTime ; corrector.captureBase() ; humanizer.update() ; corrector.update()
```

`restore()` puts back what the layer wrote last frame (three's mixer only rewrites changed values), `captureBase()` notes
where the clip has the feet and knees before the humanizer turns the hips. Being last, nothing after it reopens a
contact. Off → on and on → off fade over 0.35 s.

**Constraints, per frame and per player.**

* *Violin, viola.* The long axis from the chest frame (Spine2's bind-pose anatomical frame): `instAz` 42 deg left of
  forward, `instEl` 6 deg up (plus 0.2 x the chest's pitch), rolled `instRoll` 32 deg with the top towards the bow arm
  (viola: 40 / 4 / 30). Its back on the left collarbone (skin anchor `clavL`), the end button against the neck (`endGap`).
  The head: turned left 36, nodded 14, tilted 10 deg relative to the chest (85 % of the way, so the humanizer's life stays),
  then neck (<= 40 %) and head close the jaw (skin anchor `jawL`) towards the chinrest within `headClose` 25 deg, never
  pitching the face back. What the head cannot close the instrument takes: up off the collarbone by at most
  `shoulderLift` 3.5 cm (a shoulder rest's height; half of it, <= 1.5 cm, as a raised shoulder), down by at most
  `shoulderDrop` 5 cm, and sliding by at most `chinSlide` 3 cm; the vertical part comes from the jaw's real skin over the
  instrument (gap `chinGap` 0), the horizontal part from the anchor. In each of two rounds the instrument is then pushed
  out of the body (below).
* *Cello.* Endpin on the floor between the knees (`endpinX` 0), as far in front of the sternum as the chest contact's
  distance from the endpin allows (the back touches the sternum `chestX` 7 cm towards the bass side, so the neck passes the
  left side of the head; a lean about the endpin if the neck still meets the head); top facing away, `celloRoll` 0. Pushed
  out of the thighs' flesh by at most `celloPush` 3 cm, the endpin put back on the floor by sliding the cello along itself.
  Each knee goes to its own side of the lower bout (`kneeHold` 1, `kneeGap` 1 cm, by the leg IK's pole), the feet are set
  apart under the knees once (`feetApart` 0.85; start and seek) so they never slide.
* *Out of the body.* Skin samples near the instrument (left collarbone, chest, neck, lower left face; the cellist's
  thighs) are skinned live and tested against a height field of the whole instrument (all its meshes: per cell of its
  outline the back and the top surface, and the distance to the outline). Each sample inside asks for the shortest way
  out (soft choice of back, top or outline; jaw and cheek only from above), the asks add up as a 4-norm per direction:
  continuous in the pose, so no popping when a different sample becomes the deepest.
* *Left hand.* Position along the neck from the capture's hand (index base -> semitone), quantised to positions with
  hysteresis and 0.14 / 0.2 s eased shifts (or fixed: `lhPosition`); hand frame from the neck (fingers up the treble side,
  `lhPitch` 24 / 6 deg towards the scroll, `lhLean` 14 / 34 deg over the fingerboard); violin and viola: the index base
  against the treble edge of the neck, the thumb pad on the bass side opposite fingers 1-2 (`lhThumb` 0.5); cello: the
  knuckles 2.4 cm above the fingerboard at the A edge (`lhKnuckleX/Y`), thumb behind the neck. The stopping finger (from
  the bow-stroke model's events: one per note, changing at the bow changes) and those below it on the bowed string at
  their notes, the others hovering `lhHover` 9 mm; each finger lands in 50 ms just before its note and lifts as it ends
  (eased down weights, no per-frame toggling), and the fingers cross to the next string with the bow, 30 ms ahead;
  fingers by hinge CCD (warm-started), last joint never flat; wrist straightened `lhWrist` 0.6; elbow under the
  instrument (violin, viola) or out (cello); vibrato on held notes from the drivers' `vib` track (which already holds
  the oscillation; the old path multiplied it by a second sine, a beat with a 12 Hz part).
* *Bow.* Hair on the played string at the place along the hair and the string level given by the **bow-stroke model**
  (below), at the sounding point (`soundPoint` 0.4 between bridge and fingerboard end, plus the model's drift, plus
  `spFollow` 0.5 of the capture's slow trend), square to the string (`bowSkew` 0), stick tilted to the fingerboard
  (`stickTilt` 12 / 8 deg, plus a slow wander). Off the string: the clip's own bow, smoothed zero-phase, where the
  capture's hand holds it. Keep-out against the neighbours' head, neck and shoulder spheres (`keepOut` 9 cm): the bow
  turns about its contact point. (`strokeModel` 0 gives the old behaviour: string, place and on-string weight from the
  capture frame by frame, the on-string weight smoothed 50 ms, the bow sliding along itself when out of reach.)
* *Bow hold.* Hand frame from the bow (palm to the stick, fingers slanted `bowSlant` 32 deg towards the tip, pronated
  `bowPronate` 14 deg onto the index); the middle knuckle `bowKnuckle` 3 cm above the stick, nearer (>= `bowKnuckleMin`
  1.5 cm) if the bent thumb could not reach under the frog; thumb tip under the stick at the frog, middle and ring fingers
  over the far side opposite it, index on the stick at its middle joint, curved pinky on top near the screw; arm IK with
  half the twist on the forearm.
* *Everyone.* Hips stay where clip and humanizer put them; feet planted (leg IK to the clip's feet).
* *Rests.* Violin / viola down (end button > 14 cm below the left collarbone, or steeper than ~45 deg in the capture):
  the instrument and left hand blend back to the capture (weight smoothed 0.35 s). In this segment only the viola's first
  second is such a rest; the violins stay up (as in the footage). Bow rests (off the string): see the bow-stroke model.
* *Smoothing.* Instrument target `smooth` 80 ms (reset on a seek > 0.5 s), jaw / body contact offset `chinSmooth` 120 ms;
  the head follows the smoothed instrument exactly.

**Arms (round 3).** The Meshy / Mixamo rigs came with upper arms 25 to 43 % short of human proportions (forearms
about right), so the bow arm could not reach the bow: round 2 compensated with shortened strokes, a frog-biased bow
region and an extra shoulder reach. Now the arms are lengthened **at the source**, so web and Unreal stay one:
`tools/train3d/arm_lengthen.py` (Blender) derives `<character>_arms.glb` from each original (`quartet3d_assets.json`:
`character_src` -> `character`, `arms` = fractions of the stature). The upper arm (shoulder joint to elbow) and forearm
(elbow to wrist) get their lengths on both sides; the mesh follows by the skin-weighted blend of its bones' moves (the
upper arm stretches along its axis, the forearm is carried and stretches, hand and fingers are only carried, every other
bone stays), so skinning stays clean, weights, mesh / material / image names, UVs and vertex order are unchanged (the
look's baked maps key on UVs, the solver's seated corrective on vertex order). Fractions: Winter's mean is 0.186 / 0.146
of the stature; the players use **0.195 / 0.153** (about one SD above the mean), because with the mean the violins'
upper-half strokes and the cellist's bow, which hangs 0.48 m below the line of her shoulder, sat at the edge of reach.
Lengths (rig units before the 0.95 scene scale; upper / fore, both sides the same): cellist 0.322 / 0.252 (stature
1.65; were 0.21-0.23 / 0.22-0.23), violin_left 0.349 / 0.274 (1.79), viola_right 0.334 / 0.262 (1.71), violin_right
0.357 / 0.280 (1.83). Hands and fingers are unchanged in size. The solve (its arm IK, the seated corrective), the GLBs
and the `*_anim.blend` files the Unreal export reads are all regenerated from these characters (commands below); the
bow solve and the events are unchanged by it. The short-arm state is kept in `T:/dt-work/quartet3d/perf_long/backup_r2_shortarms/`.
Rest poses before / after: `T:/dt-work/quartet3d/arms/rest_before_after.png`.

**Bow-stroke model** (`src/train/bowstroke.js`, events in `public/train/quartet3d/strokes.json`), calibrated to real
string-player motion capture (`T:\dt-work\mocap_ref\`: `reference.json`, `REPORT.md`; EEP quartet bowing, violin section
leaders, mdw cellists). The captured stroke curve is noisy frame to frame; the corrector takes only the capture's
*events* and synthesises the motion between them, with the whole performance known (zero-phase: nothing lags the footage):

* *Events* (offline, `tools/train3d/perf_strokes.py`, 25 KB): from `solve_raw/<player>.npz`. Bow changes are the turning
  points of the stroke position, found with hysteresis (1.2 % of the hair) and timed to the sub-frame by a parabola through
  the extreme; a stroke shorter than 1.6 frames covering less than 3 % of the hair is merged away with its turn; play runs
  with gaps under 6 frames filled, runs under 6 frames dropped; strings median-filtered, one-frame runs merged, a string
  change within 1.5 frames of a bow change moved onto it; the solve's stopping finger per note. `uMap` converts the
  solve's stroke position to the corrector's hair fraction (fitted against the corrector's own reading of the clip,
  `node .work/corr_capdump.mjs`, then `perf_strokes.py --calib .work/corr/capdump.json`; without `--calib` the previous
  map is kept). Turns against the solve's own bow changes: median 0.2 to 0.3 frames, p90 under 0.5 frames.
* *Stroke* (u, built once at load, 4 samples per frame; rebuilt when one of its parameters changes): through every
  turning point at its time and place. Inside a stroke the **measured speed template** (short strokes: a sine-like swell;
  sustained ones: a fast rise, a plateau, a swell before the end; blended by duration between 0.3 and 0.75 s), sharpened
  by `strokeSharp` 1.6 towards the real peak / mean speed (~1.7). At a turn the speed passes through zero at a
  **constant acceleration** `bowAccel` (10 m/s² violin and viola, 5 cello; raised only where a stroke is too short
  for it): the bow holds its speed until shortly before the change, then reverses in a short steep ramp. A 8 ms Gaussian
  (`strokeSmooth`) on the result.
* *Strings*: each crossing a Gaussian-CDF step with the **measured 10-90 % time** `crossTime` (violin 204, viola 233,
  cello 271 ms), varied by tempo (quicker in quick passages) and by its own context within +-`crossVar` 25 %; a crossing
  that falls on a bow change (64-74 % in the real data; here every string change within 1.5 frames of one) is centred
  `crossBefore` before it (violin / viola 32 ms +-35 %, cello 70 ms). Quick alternations overlap: the bow rocks about
  the double stop instead of snapping from string to string. The **contact** stays on its string (a bow touches a string
  over about a third of the angle to the next one each side: the contact sits on the nearest string and passes over only
  in the middle third of a crossing); the **inclination** lives around it: a lead-in towards the next string
  (`crossRide` 12 %), an overshoot that settles (`crossOvershoot` 8 %), a slow wander of the bow plane (`levelLife` 2.2
  deg, 0.12-1.1 Hz) and an arm-weight sag over long strokes (`armSag`). Never exactly constant (inclination SD within a
  single string 0.7-1.6 deg, round 2: 0.0-0.1), never jittery. Bow inclination per string from the real data: violin
  G 29, D 8, A 9, E 27 deg, viola C 27, G 4, D 10, A 21 deg from the instrument's plane (`corrector_rigs.js`).
* *Stick tilt*: wander (`tiltVar`), more tilt at the frog than at the tip (`tiltBow` 6 deg over the bow), flatter when
  loud (`tiltDyn` 3 deg).
* *Elbow height*: follows the string level smoothed over `armLevel` 0.15 s (quick alternations are left to wrist and
  fingers) and `crossLead` ahead (violin / viola 15 ms, cello 70 ms); the pole of the arm IK comes from the instrument at
  the middle level, then the arm turns about its shoulder-wrist line until the elbow is `elbowString` higher per lower
  string (solved on the elbow's circle: R cos(theta - phi); the root nearest last frame's, the outward one at a seek).
  Measured elbow step per string (elbow height above the shoulder regressed on string level and bow position): violin_left
  73 mm, violin_right 41, viola 32, cellist 35 (real: violin 74 [29-165], cello 49 [27-104]); the bow geometry alone
  gives the violins and the viola their step, the cellist needs the gain (`elbowString` cello 0.2; alone her geometry
  gives -50 mm, the elbow lower on the C string).
* *Arm*: the elbow's share of the bow's travel is a gradual crossfade by bow position (measured: 0.05 / 0.13 / 0.29 / 0.50
  frog -> tip; `armSplit` 1): the elbow target travels with the wrist by (1 - share) about its place at the middle of the
  bow. The elbow target leads the stick by `elbowLead` (violin / viola 0, cello 55 ms), the hand by `handLead` (30 / 25
  ms; proximal before distal): the hand is where the stroke will be `handLead` later, the fingers stay on the stick, so
  the hand turns about the middle finger's contact and the wrist and fingers absorb the turn (`wristFlex` 0.6, at most
  1.5 cm). Fast crossings: the wrist takes `wristCross` 35 % (the hand placed from a bow at the smoothed level). Pronation
  onto the index grows towards the tip (12 deg over the upper half). The shoulder blade protracts towards the tip
  (`scapula` 1 cm, driven by bow position, not by reach). The forearm's share of the hand's twist is kept continuous
  from frame to frame (no 360-degree flip while the bow lands from or lifts to a rest).
* *Reach*: with the longer arms there are no workarounds any more (no girdle reach, no region shift, no shortened
  strokes); a soft safety limit at 98.5 % of the arm stays (low-passed 0.1 s). On the string it acts on 20 of 1484 viola
  frames and none of the others'. The top 20 % of the bow is played where the capture plays it (violin_right 235 frames,
  violin_left 156, cellist 32, viola 14).
* *Sounding point*: towards the bridge on slow, loud strokes (`spDrift` 0.12), a slow wander.
* *Rests*: the bow lands over `restIn` 0.36 s (on the string when the first note starts) and lifts over `restOut` 0.3 s
  (min-jerk); off the string the clip's own bow track smoothed zero-phase (sigma 6 frames), with the humanizer's live
  offset kept; a bow standing up leaves "down" along the stick, so the palm then faces the stick from where the capture's
  hand is.
* *Left hand*: stopping finger and string from the events (eased placements, 50 ms, just before the note; fingers cross
  with the bow, 30 ms ahead). **Vibrato** per stopped note of 0.3 s or more, on the measured share of notes by length
  (violin 47 / 67 / 71 %, viola 25 / 58 / 44 %, cello 17 / 46 / 55 % for 0.3-0.5 / 0.5-1 / 1+ s; `vibShare`), rate
  `vibRate` (violin 5.7, viola 6.0, cello 5.5 Hz) +-6 % per note and +-10 % within it, width `vibWidth` peak-to-peak
  (6 / 5.4 / 7.6 mm of travel along the string) +-15 % per note and +-22 % within it, half width after 30-95 ms, full by a
  quarter of the note, faded to 35 % over its last fifth; the stopping pad rolls with it, the hand follows. Measured on
  the 30 fps series: 5.4-6.0 Hz, 4.7-8.6 mm peak-to-peak; 6-20 % of the playing frames (few notes in this piece last
  0.3 s). **Shifts**: a minimum-jerk S with the measured 10-90 % time `shiftTime` 140 ms.
* *Humanizer*: its bow-arm layers (scapula reach and lift, hand lag, the instrument's kick) read driver tracks smoothed
  zero-phase at load (below 6 Hz; `?hz_bowLF=0` restores the raw tracks).
* `strokeModel` 1 (0 = the round-1 per-frame behaviour; `?corr_strokeModel=0&hz_bowLF=0`). Without `strokes.json` the
  corrector runs as before.

*Motion metrics* (all 1700 frames, `.work/corr/motion_metrics.json`, `motion_table.md`, `bow_curves_<player>.png`;
`node .work/corr_motion.mjs <tag> [query]` records a series, `.work/corr_motion_metrics.py before after`,
`.work/corr_motion_playing.py before after` (playing stretches only), `.work/corr_cross_plot.py a b` (crossings:
`cross_<player>.png`, `cross_stats.json`); against the real reference: `bash /t/dt-work/mocap_ref/scripts/run_all.sh
<series.json ...>` -> `T:\dt-work\mocap_ref\ours_vs_real.md`). ">6 Hz" = RMS of the part above 6 Hz; joints as rotation
paths (upper arm vs chest, forearm vs upper arm, hand vs forearm). Round 1 = the corrector before the model
(`series_before`), round 2 = `series_after12`, round 3 = `series_r3h`. Real target bands (reference.json): frog >6 Hz
0.35-2.2 mm (cello 0.2-1.2), shoulder 0.08-0.23 deg, elbow and wrist 0.18-0.55 deg, peak / mean stroke speed >= 1.51.

| round 1 → 2 → 3 | violin_left | violin_right | viola_right | cellist |
|---|---|---|---|---|
| bow frog >6 Hz, mm (whole segment) | 4.6 → 6.0 → 2.5 | 4.6 → 2.9 → 2.7 | 3.4 → 2.5 → 1.3 | 5.5 → 4.6 → 3.1 |
| playing stretches, >6 Hz: shoulder / elbow / wrist, deg | 1.10 / 1.40 / 1.09 → 1.01 / 1.30 / 1.47 → 0.58 / 1.24 / 0.95 | 0.89 / 1.62 / 1.34 → 0.91 / 1.65 / 1.24 → 0.67 / 1.10 / 0.99 | 0.44 / 1.27 / 1.12 → 0.30 / 0.59 / 0.66 → 0.14 / 0.51 / 0.50 | 1.10 / 1.46 / 1.17 → 1.59 / 2.69 / 2.81 → 0.92 / 1.69 / 1.55 |
| playing stretches, frog >6 Hz, mm | 4.8 → 6.4 → 2.8 | 4.5 → 3.1 → 3.2 | 3.3 → 2.8 → 1.5 | 5.4 → 5.3 → 3.6 |
| peak / mean stroke speed (`an_ours.py`) | 1.44 → 1.45 → 1.52 | 1.56 → 1.46 → 1.45 | 1.89 → 1.35 → 1.56 | 1.79 → 1.49 → 1.67 |
| bow inclination SD within a string, deg | – → 0.1 → 1.6 | – → 0.0 → 0.9 | – → 0.0 → 0.7 | – → 0.0 → 1.4 |
| elbow height step per string, mm | – → 62 → 73 | – → 41 → 41 | – → 31 → 32 | – → -45 → 35 |
| bow change vs the captured events, median / p90 frames (matched within 3) | 0.23 / 0.80 → 0.11 / 0.33 → 0.11 / 1.69 (85 %) | 0.15 / 0.59 → 0.05 / 0.31 → 0.03 / 0.30 (98 %) | 0.03 / 0.16 → 0.22 / 0.49 → 0.20 / 0.44 (99 %) | 0.27 / 1.93 → 0.22 / 0.91 → 0.10 / 0.31 (99 %) |
| hair to string on the string, p95 mm | 0.41 → 0.20 → 0.20 | 0.40 → 0.20 → 0.20 | 0.40 → 0.20 → 0.20 | 0.38 → 0.20 → 0.20 |
| bow clearance to neighbours, min, mm | 69 → 72 → 68 | 82 → 82 → 86 | 86 → 79 → 79 | 453 → 467 → 495 |

(Round-2 crossing values from a series with round-2-style crossings on the round-3 rigs, `series_r2style`.) Against the
real bands: the viola is inside every band while playing (shoulder 0.14, elbow 0.51, wrist 0.50 deg, frog 1.5 mm); the
violins' frog is 1.2-1.3x over the band, their joints 1.7-3x; the cellist's frog 2.6x, her joints about 3x (whole-segment
figures in `ours_vs_real.md`; the whole segment includes the captured rest transitions, where the viola's capture lifts
her bow hand past her shoulder). The cellist and violin_left play Different Trains' 6-7 strokes a second, much of their
remaining >6 Hz energy is the strokes' own harmonics. Joint order at bow changes (reversal of the joint angle vs the
stick, `an_ours.py`): violin_right elbow -44, wrist -29 ms (real violin -8 / -30; round 2: -72 / -57), viola -20 / -7,
cellist elbow +2 ms (real -54: the elbow's timing follows from the IK geometry; `elbowLead` does not move it).
Review videos: `.work/corr/bow_review_<player>_r3.mp4` (bow arm close-up, round 2 | round 3, 10 s) and
`.work/corr/sbs_review_r3.mp4` (`?sbs=1`, 10 s), recorded on a virtual clock one source frame per step
(`node .work/corr_video.mjs`; Vite's hot reload is stubbed out while recording).

**Parameters.** One JSON-serialisable object (`corrector.exportParams()` / `importParams()` / `reset()` / `set(key, v,
scope)` / `get(key, scope)`): `{ version, enabled, amount, chin: {...}, cello: {...}, players: { <name>: {...} } }`; a
player's own entries win over its group's (the viola's own defaults are such entries, written when it is attached; a
group-wide `set` clears them for that key). Defaults look right without tuning and apply in VR.

| key | group | default | range | meaning |
|---|---|---|---|---|
| `instAz` | chin | 42 | 0 .. 80 | instrument azimuth, deg left of the chest |
| `instEl` | chin | 6 | -20 .. 30 | instrument elevation, deg (scroll up) |
| `instRoll` | chin | 32 | 0 .. 60 | instrument roll, deg (top towards the bow arm) |
| `chinGap` | chin | 0 | -0.01 .. 0.03 | chinrest to jaw gap, m |
| `headClose` | chin | 25 | 0 .. 50 | neck + head may turn further to close the jaw, deg |
| `headTurn` | chin | 36 | 0 .. 60 | head turned left (vs the chest), deg |
| `headTilt` | chin | 10 | -10 .. 30 | head tilted left (vs the chest), deg |
| `headNod` | chin | 14 | -10 .. 40 | head nodded down (vs the chest), deg |
| `shoulderDrop` | chin | 0.05 | 0 .. 0.08 | instrument may sit lower than the collarbone anchor (the skin is the floor), m |
| `chinSlide` | chin | 0.03 | 0 .. 0.06 | instrument may slide on the collarbone to meet the jaw, m |
| `shoulderLift` | chin | 0.035 | 0 .. 0.05 | instrument may rise off the collarbone (shoulder rest + shoulder), m |
| `shoulderHeight` | chin | 0 | -0.01 .. 0.04 | instrument back above the collarbone, m |
| `endGap` | chin | 0.004 | -0.01 .. 0.04 | end button to the neck, m |
| `endpinX` | cello | 0 | -0.15 .. 0.15 | endpin left of the middle between the knees, m |
| `chestX` | cello | -0.07 | -0.15 .. 0.15 | chest contact off the centre (bass side -), m |
| `celloRoll` | cello | 0 | -30 .. 30 | cello turned, deg (top to the right +) |
| `kneeHold` | cello | 1 | 0 .. 1 | knees close on the lower bout |
| `celloPush` | cello | 0.03 | 0 .. 0.1 | cello may move out of the thighs, m |
| `feetApart` | cello | 0.85 | 0 .. 1 | feet follow the knees apart (share) |
| `kneeGap` | cello | 0.01 | -0.02 .. 0.05 | knee to cello gap, m |
| `lhPosition` | both | 0 | 0 .. 7 | left-hand position (0 = from the capture) |
| `lhThumb` | both | 0.5 | 0 .. 1 | thumb opposite finger 1 (0) .. 2 (1) |
| `lhPitch` | both | violin/viola 24, cello 6 | -20 .. 50 | left hand turned towards the scroll, deg |
| `lhLean` | both | violin/viola 14, cello 34 | -10 .. 60 | fingers over the fingerboard, deg |
| `lhKnuckleX` | cello | 0.012 | -0.02 .. 0.05 | cello: knuckles out from the A-string edge, m |
| `lhKnuckleY` | cello | 0.024 | -0.02 .. 0.06 | cello: knuckles above the fingerboard, m |
| `lhHover` | both | 0.009 | 0 .. 0.03 | free fingers above the string, m |
| `lhWrist` | both | 0.6 | 0 .. 1 | left wrist straightness |
| `lhElbow` | both | 0 | -1 .. 1 | left elbow (- in, + out) |
| `vibrato` | both | 0.0025 | 0 .. 0.008 | vibrato amplitude, m |
| `soundPoint` | both | 0.4 | 0 .. 1 | sounding point (0 bridge .. 1 fingerboard) |
| `spFollow` | both | 0.5 | 0 .. 1 | sounding point: share of the capture |
| `stickTilt` | both | violin/viola 12, cello 8 | -10 .. 40 | stick tilted to the fingerboard, deg |
| `bowSkew` | both | 0 | -15 .. 15 | bow off square to the string, deg |
| `bowKnuckle` | both | 0.03 | 0.01 .. 0.06 | bow hold: middle knuckle above the stick, m |
| `bowKnuckleMin` | both | 0.015 | 0.005 .. 0.04 | bow hold: the knuckles at least this far above the stick, m |
| `bowCurl` | both | 0.55 | 0 .. 1 | bow-hold finger curl |
| `bowSlant` | both | 32 | 0 .. 60 | fingers slanted to the tip, deg |
| `bowPronate` | both | 14 | -30 .. 40 | hand pronation onto the index, deg |
| `rhElbow` | both | 0 | -1 .. 1 | right elbow (- low, + high) |
| `keepOut` | both | 0.09 | 0 .. 0.15 | bow clearance to neighbours, m |
| `chinSmooth` | chin | 0.12 | 0 .. 0.3 | jaw / body contact smoothing, s |
| `smooth` | both | 0.08 | 0 .. 0.3 | instrument smoothing, s |
| `strokeModel` | both | 1 | 0 .. 1 | bow-stroke model (0 = the capture per frame, 1 = synthesised from its events) |
| `strokeSharp` | both | 1.6 | 0.5 .. 2.5 | stroke speed profile sharpening (1 = the measured mean template) |
| `bowAccel` | both | violin/viola 10, cello 5 | 2 .. 30 | bow change: acceleration through zero, m/s² |
| `strokeSmooth` | both | 0.008 | 0 .. 0.04 | stroke smoothing, s (zero-phase) |
| `wristFlex` | both | 0.6 | 0 .. 1 | wrist / finger flexibility at bow changes (follow-through) |
| `handLead` | both | violin/viola 0.03, cello 0.025 | 0 .. 0.12 | hand leads the stick by, s |
| `elbowLead` | both | violin/viola 0, cello 0.055 | 0 .. 0.15 | elbow target leads the stick by, s |
| `crossTime` | both | violin 0.204, viola 0.233, cello 0.271 | 0.05 .. 0.5 | string crossing, 10-90 % time, s |
| `crossVar` | both | 0.25 | 0 .. 0.5 | crossing time varied by tempo and context (share) |
| `crossBefore` | both | violin/viola 0.032, cello 0.07 | 0 .. 0.12 | a crossing on a bow change is centred before it by, s |
| `crossRide` | both | 0.12 | 0 .. 0.3 | the bow leans towards the next string before a crossing (share) |
| `crossOvershoot` | both | 0.08 | 0 .. 0.3 | the bow overshoots a crossing and settles (share) |
| `levelLife` | both | 2.2 | 0 .. 6 | bow plane wanders within a string, deg |
| `armSag` | both | 0.07 | 0 .. 0.2 | arm weight sags over long strokes (string levels) |
| `crossLead` | both | violin/viola 0.015, cello 0.07 | 0 .. 0.15 | elbow height leads the bow angle by, s |
| `armLevel` | both | 0.15 | 0 .. 0.3 | elbow follows the string level smoothed over, s |
| `elbowString` | both | violin/viola 0.03, cello 0.2 | 0 .. 0.3 | elbow height per string: control gain, m (added to the bow geometry's own) |
| `scapula` | both | 0.01 | 0 .. 0.05 | shoulder blade protracts towards the tip, m |
| `wristCross` | both | 0.35 | 0 .. 1 | fast string crossings taken by wrist and fingers (share) |
| `armSplit` | both | 1 | 0 .. 1 | arm share by bow position (measured crossfade; 0 = IK only) |
| `spDrift` | both | 0.12 | 0 .. 0.3 | sounding point drifts to the bridge on slow, loud strokes |
| `tiltVar` | both | 1.5 | 0 .. 5 | stick tilt wander, deg |
| `tiltBow` | both | 6 | 0 .. 15 | stick tilt: more at the frog than at the tip, deg |
| `tiltDyn` | both | 3 | 0 .. 10 | stick tilt: flatter when loud, deg |
| `restIn` | both | 0.36 | 0.1 .. 0.8 | bow lands on the string over, s |
| `restOut` | both | 0.3 | 0.1 .. 0.8 | bow lifts off the string over, s |
| `vibRate` | both | violin 5.7, viola 6.0, cello 5.5 | 3 .. 8 | vibrato rate, Hz |
| `vibWidth` | both | violin 0.006, viola 0.0054, cello 0.0076 | 0 .. 0.015 | vibrato width, peak-to-peak travel, m |
| `vibShare` | both | 1 | 0 .. 1.5 | share of notes with vibrato (x the measured share) |
| `shiftTime` | both | 0.14 | 0.05 .. 0.4 | left-hand shift, 10-90 % time, s |

**Controls.** Desktop bar: **Corrector: Live | Off** next to Humanize, and the **Corrector** panel (scope: all / violins +
viola / cello / one player; a slider per parameter; **Copy JSON**, **Download JSON**, **Defaults**). URL: `?corr=1|0`,
`?corr_amount=`, `?corr_<param>=` (both groups), `?corr_chin_<param>=` / `?corr_cello_<param>=`,
`?corr_<player>_<param>=`, `?corr_json=<url>` (a downloaded parameter file; the URL's own params go on top). VR: a
**Corrector On | Off** floor switch beside **Video | 3D** and **Warm | Noir** (shown in 3D mode). Live: `q3d.corrector`,
`q3d.setCorrector(on)`, `q3d.corrector.stats` (`ms`, `fade`), `measure()` (the metrics below for the current pose),
`debugPoints(name)` (anchors, markers, finger targets).

**Cost.** Chrome on the build PC, all four players, `.work/corr_live.mjs`: 0.22 ms per frame for `corrector.update`
with the machine idle (whole pose with corrector 0.35 ms, without 0.12 ms); 0.39 ms while four Blender processes held the
CPU at 88 % (whole pose without it 0.18 ms; the idle run was before the cello's skin push was added). With the
bow-stroke model: 0.258 ms per frame (p95 0.3 ms; whole pose with corrector 0.39 ms, without 0.12 ms), CPU at 8 %
with an idle Unreal Editor open, production build; the model's tracks are built once at load (about 5 ms a player,
again when one of their parameters changes) and sampled for under a microsecond a frame. Round 3 (longer arms, the mocap-calibrated model): 0.266 ms per frame
(p95 0.4 ms; production build, CPU at about 10 %, an idle Unreal Editor open); tracks built in 7-18 ms a player. No object allocation per frame (scratch vectors, matrices and per-player state are made at
attach); V8 still boxes some doubles at non-inlined calls (heap sampling: ~16 KB of short-lived numbers per frame for four
players, young-generation garbage). No non-finite values over 1700 frames, nor in 400 random seeks at 3x the humanizer.
Quest: not measured on the headset; the work is a few hundred skinned points and small IK solves per player.

**Metrics.** Over all 1700 frames, `.work/corr/metrics.json` (`.work/corr_live.mjs`; before = corrector off, i.e. clip +
live humanizer; p50 / p95, mm at character size unless noted; chin and hand metrics over frames with the instrument up,
bow metrics over frames on the string):

| metric (p50 / p95) | violin_left before → after | violin_right before → after | viola_right before → after | cellist before → after |
|---|---|---|---|---|
| jaw skin to instrument (gap +) | 9.8 / 13.5 → 3.4 / 5.6 | – → – | 207 / 233.6 → 3.6 / 8.9 |  |
| jaw anchor above chinrest, along its normal | 31.4 / 36.5 → 4.5 / 6.4 | 42.8 / 52.6 → -10.1 / -6.6 | 124 / 130.7 → 5.6 / 10 |  |
| end button to collarbone anchor | 82.5 / 85.8 → 11.7 / 13.7 | 42.1 / 49.8 → 69.7 / 74.6 | 119.4 / 144.3 → 39.4 / 41.4 |  |
| scroll above the chin | -162.6 / -142.4 → -11.1 / -6.7 | -247 / -175.6 → 29.6 / 38.8 | -189.2 / -154.3 → -12 / -3.3 |  |
| endpin above the floor |  |  |  | 0 / 0 → 0 / 0 |
| sternum to cello back |  |  |  | 49.1 / 60.3 → 50.8 / 55.8 |
| left knee to cello surface |  |  |  | 45.1 / 49.7 → 79.7 / 89.8 |
| right knee to cello surface |  |  |  | 68.3 / 72.9 → 105.9 / 118.3 |
| skin inside the instrument | 18.6 / 24.6 → 0 / 2 | 32.4 / 36.4 → 6 / 6 | 32.6 / 37.5 → 0.9 / 3.5 | 87.1 / 88.8 → 3.8 / 39.3 |
| cloth inside the instrument | 0 / 0 → 0 / 0 | 0 / 0 → 0 / 0 | 0 / 0 → 0 / 0 | 81.3 / 87.4 → 37.5 / 71.8 |
| bow stick inside own skin | 0 / 4.4 → 0 / 4.5 | 0 / 1.6 → 0 / 1 | 0 / 0 → 0 / 0 | 0 / 0 → 0 / 0 |
| left thumb pad to neck surface | -8.6 / 1 → 6.2 / 6.3 | -8.8 / 6.7 → 4.8 / 5.7 | 7.9 / 17.8 → -5.9 / -5.6 | 9.4 / 23 → -16.5 / -6.5 |
| stopping fingertip to string | -1.8 / 1.3 → -3 / 0.8 | -1.8 / 2.3 → 0.3 / 8.8 | -0.8 / 1 → -1.6 / 1.2 | 12.1 / 80.3 → 5.5 / 9.5 |
| bow thumb to stick | 50.8 / 51 → -0.9 / 8.2 | 47.5 / 48.5 → -0.9 / -0.9 | 26.2 / 27.9 → -0.9 / -0.9 | 41.2 / 43.2 → -0.9 / 2.9 |
| bow middle finger to stick | 9.8 / 10.5 → -0.5 / -0.2 | 10.8 / 12.9 → 7.2 / 7.2 | 11.3 / 12.2 → -0.6 / -0.6 | 12.8 / 14.2 → -1 / -0.5 |
| bow hair to string | 2.2 / 2.4 → 0.2 / 0.4 | 2.3 / 20.3 → 0.3 / 0.4 | 2.1 / 4.5 → 0.3 / 0.4 | 2.2 / 11.5 → 0.2 / 0.4 |
| bow off square, deg | 0.5 / 1.6 → 0 / 10.9 | 0.5 / 4.2 → 0 / 1.1 | 0.5 / 1.6 → 0 / 0.8 | 8.8 / 16.4 → 0 / 0 |
| bow to neighbours (keep-out spheres) | 115.4 / 347 → 112.3 / 343.3 | 144.9 / 316.9 → 172 / 299.4 | 438.2 / 525.5 → 339.1 / 394.8 | 580.6 / 672.6 → 661.1 / 715.7 |
| joint-limit violations per frame | 2 / 2 → 1 / 2 | 2 / 2 → 1 / 2 | 2 / 3 → 1 / 2 | 0 / 2 → 0 / 2 |
| foot slide per frame, p95 | 0.2 → 0.1 | 0.5 → 0.1 | 0.6 → 0 | 0.2 → 0.1 |
| jitter (2nd difference, p99): chinrest / left hand / bow hand | 0.7 / 13.6 / 57.7 → 2.5 / 4.3 / 49.3 | 1.5 / 8.7 / 69.4 → 1.8 / 5.1 / 75.7 | 5.7 / 13.3 / 55.2 → 6.4 / 6.9 / 54.8 | 2.1 / 40 / 78.6 → 2.3 / 7.2 / 58.4 |

Not closed: the cellist's skirt (cloth between her knees) still meets the cello where it drapes between the legs (cloth
is not simulated; counted separately as `cloth`); her knees sit at the cello's sides 8-11 cm from its surface rather
than pressing it (her captured feet and hips are kept); violin_right's jaw meets the chinrest at its outer edge (no head
sample over the outline, so `chinSkin` has no value; his end button is 7 cm from the collarbone anchor because his
jacket is bulky). The thumb-to-neck number is negative where the pad presses into the neck (cello: up to 16 mm).

**Unreal seams.** The same file is meant to run headless on Unreal MetaHuman skeletons later (not built):

* rig data, not code: bone names, finger chains, skin anchors (box rules on the bind-pose skin) and capsules are entries of
  `RIGS` in `corrector_rigs.js`; instrument markers, strings and bow geometry are `INSTRUMENTS`. A MetaHuman rig is one
  more `RIGS` entry (`match: /^(spine_0|clavicle_)/`, `bones: { chest: 'spine_05', clavL: 'clavicle_l', handL: 'hand_l', ... }`,
  fingers `index_01_l ..`); the solver only uses the logical names;
* all tunables in one JSON object (export / import, above), the bow-stroke model's included;
* per-rig data: the bow-stroke events are per player (`strokes.json`), the model reads the rig only through the
  corrector's logical bones (arm lengths, hand, fingers) and the instrument / bow geometry of `INSTRUMENTS`;
* a pure core: `corrector.js` imports only three.js, the rig data and `bowstroke.js` (no three.js at all), no DOM, no
  renderer; it needs posed bones
  (`matrixWorld`), a skinned body mesh and the instrument / bow meshes, so it runs in Node or headless Chromium. Per
  frame the caller does `restore`, poses the bones, `captureBase`, (humanizer), `update`.

**Checks.** `node .work/corr_live.mjs` (metrics, cost, allocation, stability), `node .work/corr_bowclear.mjs` (bow to
the viola player's real body with the corrector on: at least 6.6 cm; base clip 6.8 cm), `node .work/corr_shot.mjs` /
`.work/corr_sheets.mjs` (close-ups and before / after sheets: `.work/corr/corr_sheet_<player>.jpg`,
`corr_close_<player>.jpg`, `corr_wide.jpg`), `node .work/corr_ui.mjs` (controls), `node .work/corr_alloc.mjs` (heap
sampling). Bow-stroke model: `node .work/corr_motion.mjs <tag> [query]` + `.work/corr_motion_metrics.py` /
`.work/corr_motion_playing.py` (motion metrics, curves), `node .work/corr_video.mjs close|sbs <tag> "<query>" <player>
<f0> <f1>` + `.work/corr_encode2.sh` (review videos), `node .work/bs_bench.mjs` (track build cost, finiteness),
`node .work/corr_capdump.mjs` (the corrector's per-frame reading of the clip, for `perf_strokes.py --calib`).

## Procedural playing (`src/train/procplay.js`, `src/train/procplay_rigs.js`, `public/train/quartet3d/procplay.json`)

A third way to animate the 3D quartet, beside the captured pipeline (clip → humanizer → corrector). **Nothing is played
back from the capture**: the capture and the sound give only *events and parameters*, and every joint is synthesised
live from them each frame. Switch with **Animation: Captured | Procedural** in the desktop bar, `?anim=procedural`, or
the **Animation** floor switch in VR (beside Corrector, shown in 3D mode). Captured stays the default and is untouched;
the looks (Warm / Noir) and the side-by-side view work the same in both modes.

```
capture solve (solve_raw/*.npz) + drivers.json + audio.m4a ──procplay_events.py──> procplay.json (46 KB): events
clip <p>_play (once, at load) ──> static seated base pose (playing frames' average) + slow chest / head sway (< ~0.5 Hz)
events + parameters ──(at load, and when a parameter changes)──> smooth tracks, 120 Hz, the whole performance known
tracks ──(every frame, a pure function of time)──> pose of all bones, instrument and bow
```

**Events** (`tools/train3d/procplay_events.py`): per player the on-string runs (gaps < 6 frames filled, runs < 8
frames dropped); the bow changes, as turning points of the solve's stroke position with hysteresis, timed to the
sub-frame by a parabola, micro-strokes (short *and* small) merged; the place on the hair at every change; dynamics
per stroke (bow speed against the player's own spread, and the mix's loudness); the string from time t (median 3,
one-frame runs merged, snapped onto bow changes within 1.5 frames); the stopping finger per note (snapped onto bow
changes); the left hand's position along the neck (index base in the instrument frame → semitone, heavily smoothed,
clamped to plausible positions, quantised with a minimum dwell of 1.2 s, shifts snapped to bow changes); the sounding
point (2 Hz keys); vibrato hints; entries, exits and rests (≥ 0.8 s); the mix's loudness and onset strength at 15 Hz.
Its bow changes match the solve's: median 0.2-0.3 frames, 91-100 % within one frame.

**Tracks** (built in the browser from the events, zero-phase, so nothing lags the music; the last 0.5 s ease into the
first sample, so the loop does not jump):

| track | what |
|---|---|
| `u`, `uS` | stroke position (frog 0 .. tip 1) through every bow change at its time and place; inside a stroke the **measured bow-speed profile** of real players (short and sustained strokes, blended by duration; `strokeShape`); `uS` its slow part (`slowStroke`) |
| `s`, `sArm`, `tiltOS` | string level: a zero-phase Gaussian of the string steps centred at the measured midpoint before the bow change (an isolated crossing takes the measured 10-90 % time; quick alternations become a partial rocking, as in real bariolage); the level the elbow follows (smoothed, sampled ahead); a small overshoot-and-settle of the bow angle after isolated crossings |
| `on`, `rest` | on the string (eased landings `land`, lifts) and the bow at rest (rests ≥ `restMin`, `restOut` / `restIn`, back on the string before the entry) |
| `sp`, `dyn` | sounding point (`spFollow` of the capture's, towards the bridge when loud: `spDrift`, slow wander); dynamics |
| `pos`, `shift` | left-hand position with eased shifts (`shiftTime`) arriving as the note starts; fingers lighten while shifting |
| `fdn[1..4]`, `stop` | finger down weights (the stopping finger and those below it; drops lead the note by `noteLead`, quick lifts) |
| `vib` | vibrato: on held, stopped, sounding notes with the **measured** share by note length, onset, extent profile over the note, rate and width jitter; rate per note |
| `breath`, `nod`, `glance`, `lean`, `shiftR/Y`, `rel`, `instLift` | breathing (a natural, wandering cycle; a deeper in-breath before entries); nods into entries and answers to the partner's; glances to the partner (before entries, at the partner's entries, now and then in long rests); leaning into loud passages and entries; weight shifts on the seat; the head off the chinrest in long rests; scroll gestures (up into entries, down at phrase ends) |
| `nTorso`, `nHead`, `nTilt` | organic 1/f layers (0.03-1 Hz, periodic over the segment so they loop), modulated by dynamics; a little 1-3 Hz nodding; bow-tilt wander |

**Per frame, per player** (≈ 0.1 ms for all four): the base pose; torso layers (captured slow sway `swayCapture`,
lean, stroke-coupled turn, weight shifts, drift, breath) spread over the spine; head and neck layers; shoulders (breath,
bow-arm shoulder blade reaching to the tip and lifting for the low strings); the instrument from its calibrated hold;
the bow; the arms by two-bone IK; the fingers from angle tables.

*Holds, calibrated once at load on the base pose* (the corrector's logic and numbers): the base torso first goes
`posture` (0.7) of the way to an upright playing posture. Violin and viola: long axis from the chest frame (azimuth 42 /
40 deg, elevation, roll 32 / 30 deg towards the bow arm), the back on the left collarbone, the end button against the neck;
head turned / nodded / tilted onto the chinrest, the jaw closed (neck and head within 25 deg, the rest by sliding and
lifting the instrument), pushed out of the skin. The hold is then carried by the chest frame; the instrument shares part
of the head's nods and glances about its collarbone contact, plus its own gestures, and a small head correction keeps the
jaw on its calibrated place on the chinrest (released in long rests). Cello: endpin on the floor between the knees, the
back on the sternum (7 cm towards the bass side), the neck clear of the head, the knees set to the lower bout once by leg
IK (feet planted from then on); per frame the endpin stays and the cello leans with the chest contact. Per-player
adjustments are data (`PP_PLAYERS`: violin_right's violin 46 deg, so his bow clears the viola player's head).

*Bow arm.* The bow is placed from the instrument: hair on string level `s` at the sounding point, square to the string
(plus a gentle skew with the bow speed, `bowSkew`), tilted for the string, stick towards the fingerboard; lifted between
notes; blended to the resting bow (upright over the right thigh) with an arc. The hand holds it with a fixed bow hold
(fingers slanted to the tip, pronated onto the index, thumb under the frog); the knuckles lead the stick at bow changes
and the fingers flex (`fingerLead`, `fingerAbsorb`), the wrist joint leads further and the wrist flexes (`handLead`,
`wristFlex`), both at the **measured** leads (violin, viola 6 / 14 ms; cello 25 / 55 ms); pronation grows towards the
tip. The elbow lies in the plane of the stroke for the string level it follows, anticipating crossings (measured 17 /
71 ms); near the frog it sits low and rises to the bow's level towards the tip (`armSplit`); the shoulder blade
protracts softly when the slow stroke reaches far, and (violin, viola) the upper body turns a little into the stroke
towards the tip; soft IK near full extension; the elbow swings out where the arm would enter the instrument (a smooth
ellipsoid distance: no popping, `armClear`); the bow turns about its contact point to keep `keepOut` from the
neighbours' heads, necks and shoulders (continuous: the asks of all bow points combine as 4-norms).

*Left hand.* Its frame comes from the neck at the current position (fingers up the treble side, index base at the neck's
edge; cello: knuckles above the fingerboard, thumb behind the neck), so the hand is exact wherever the arm reaches.
Finger joint angles come from tables solved once at load (finger CCD per position x string x down / hover), blended by
the finger weights: curved fingers, quick drops and lifts, the thumb opposite fingers 1-2. Vibrato rocks the hand about
the stopping fingertip (violin, viola) or moves it along the neck (cello) by the travel that gives the measured pitch
extent at that position (stopped length x (2^(cents / 2400) - 1)). Elbow under the instrument (swinging under for the
low strings) or out (cello).

*Rests.* Violins and viola keep the instrument up (as in the footage); in rests ≥ 2.6 s the head comes off the chinrest,
the scroll drops a little, the fingers relax; the bow goes upright over the right thigh and comes back in time for the
entry, with a breath and a nod.

**Calibrated to real playing.** Defaults come from free motion capture of professional players
(`T:\dt-work\mocap_ref\reference.json`, `REPORT.md`; the summary numbers are copied into `PP_MEASURED` in
`procplay_rigs.js`): bow-speed profiles of short and sustained strokes, string-crossing duration and midpoint, joint
leads at bow changes and crossings, vibrato rate / extent / onset / envelope / jitter / share of notes, shift duration,
head sway amplitude and spectrum.

**Parameters.** One JSON object (`procplay.exportParams()` / `importParams()` / `reset()` / `set(key, v [, player])` /
`get(key [, player])`): `{ version, enabled, <key>: value, ..., players: { <name>: { <key>: value } } }`. Timing in ms,
angles in degrees, lengths in m; parameters of measured quantities are multipliers of the measured values. Defaults need
no tuning.

| key | default | meaning |
|---|---|---|
| `strokeShape` | 1 | stroke speed profile: 1 measured, 0 parametric (`strokeEase` 0.25, `bowChange` 65 ms) |
| `strokeSmooth` | 8 | stroke smoothing, ms |
| `fingerAbsorb` / `fingerLead` | 0.15 / 1 | fingers absorb this share of fast strokes / hand leads the stick (x measured) |
| `wristFlex` / `handLead` | 0.35 / 1 | wrist absorbs / wrist joint and elbow lead (x measured) |
| `crossTime` / `crossOvershoot` / `crossLead` | 1 / 0.08 / 1 | crossing duration (x measured) / overshoot share / elbow anticipation (x measured) |
| `armLevel` / `armSplit` / `slowStroke` | 150 ms / 0.8 / 160 ms | elbow follows the string level smoothed over / elbow height along the bow / slow part of the stroke |
| `spFollow` / `spDrift` | 0.4 / 0.15 | sounding point from the capture / towards the bridge when loud |
| `tiltVar` / `bowSkew` | 1.5 / 0.8 deg | bow tilt wander / skew with the bow speed |
| `posture` / `scapula` | 0.7 / 1 | upright seated posture share / shoulder blade |
| `keepOut` / `armClear` | 0.1 m / 1 | bow clearance to neighbours / elbow out of the instrument |
| `liftHeight` / `land` / `restIn` / `restOut` / `restMin` | 0.025 m / 130 / 800 / 700 / 1500 ms | bow lift and rests |
| `fingerDrop` / `fingerLift` / `noteLead` / `shiftTime` | 45 / 60 / 20 / 240 ms | left fingers and shifts |
| `vibRate` / `vibWidth` / `vibDelay` / `vibMin` | 1 / 1 / 1 / 300 ms | vibrato (x measured: 5.66 / 6.01 / 5.52 Hz; 35 / 27 / 21 cents; onset 30 / 95 / 70 ms) |
| `sway` / `swayCapture` / `lean` / `breath` / `nod` / `glance` / `glanceFreq` / `headLife` / `shifts` / `instLife` | 1 / 0.8 / 1 / 1 / 1 / 1 / 1 / 1 / 1 / 1 | gains of the body layers |
| `seed` | 1 | random seed of the organic layers |
| `fingering` / `noteConf` / `bowString` | 1 / 0.35 / 1 | left hand from the notes and the fingering solver (0: the capture's finger estimate) / notes read with less confidence get a plausible fingering (capture string and finger) / the bow plays the string the fingering chose |
| `fingerCurve` / `prePlace` / `keepDown` / `guide` / `hover` | 0.8 / 35 ms / 1 / 1 / 1 | end-joint bend as a share of the middle joint's / a finger is down this long before its note / lower fingers stay down / guide finger slides at shifts / lifted-finger height (x 9 mm, cello 12 mm) |
| `collide` / `handFit` | 1 / 1 | fingers kept out of the fingerboard, clear of the strings they do not stop and of each other / hands placed so the down fingers reach their stops and the bow fingers their contacts |
| `bowFingerFlex` / `pinkyLight` / `indexAccent` | 1 / 1 / 1 | bow fingers flexed at the frog, extended at the tip / pinky lifts and straightens towards the tip / index presses into accents |

**Controls.** Desktop bar: **Animation: Captured | Procedural** and the **Procedural** panel (scope all / one player, a
slider per parameter, **Copy JSON**, **Download JSON**, **Defaults**). URL: `?anim=procedural|captured`,
`?pp_<param>=<v>`, `?pp_json=<url>` (a downloaded parameter file; the URL's own params go on top). VR: the
**Animation Captured | Procedural** floor switch. Live: `q3d.procplay` (`params`, `stats`, `debug(name)`,
`bowU(name)`), `q3d.setAnim(mode)`, `q3d.animMode`.

**Cost.** Chrome on the build PC, all four players, `procplay.update` alone: 0.09 ms per frame idle (0.12 ms while other
agents' renders loaded the CPU; p95 0.2 ms), against 0.35-0.45 ms for humanizer + corrector. No objects are created per
frame (scratch vectors, matrices and tracks are made at load); no non-finite values over 1700 frames nor in 400 random
seeks with extreme parameters. Load: event tracks ≈ 10 ms per player, calibration and finger tables ≈ 30 ms per player.

**Metrics.** All 1700 frames, `.work/procplay/metrics.json` (`.work/procplay/pp_metrics.mjs` + `pp_analyse.py`);
captured = clip + live humanizer + live corrector, procedural = this mode; jerk m/s³, high-frequency energy = RMS of the
part above 6 Hz (mm), contacts mm at character size (p50 / p95 unless noted):

| metric | viola_right captured → procedural | cellist | violin_left | violin_right |
|---|---|---|---|---|
| bow frog jerk | 147 → 123 | 370 → 323 | 571 → 243 | 305 → 284 |
| bow frog > 6 Hz, mm | 2.16 → 1.09 | 2.74 → 2.01 | 4.35 → 1.74 | 7.34 → 2.11 |
| right wrist jerk / > 6 Hz | 308 / 3.04 → 154 / 1.41 | 383 / 2.91 → 573 / 3.75 | 646 / 4.78 → 216 / 1.92 | 351 / 7.64 → 324 / 2.64 |
| right elbow jerk / > 6 Hz | 246 / 2.20 → 129 / 1.00 | 418 / 3.72 → 397 / 3.33 | 647 / 4.83 → 201 / 1.89 | 370 / 5.63 → 269 / 2.52 |
| right shoulder jerk / > 6 Hz | 12 / 0.17 → 13 / 0.10 | 39 / 0.36 → 77 / 0.70 | 52 / 0.34 → 56 / 0.50 | 35 / 0.30 → 100 / 0.91 |
| bow changes read off the pose vs the footage, frames p50 / p90; within 1 frame | 0.32 / 0.95, 90 % → 0.31 / 1.16, 90 % | 0.26 / 0.57, 97 % → 0.28 / 0.56, 97 % | 0.31 / 1.22, 88 % → 0.26 / 0.50, 99 % | 0.28 / 0.57, 95 % → 0.29 / 0.54, 97 % |
| bow hair to string | 0.2 / 0.2 → 0.4 / 0.4 | 0.2 / 0.2 → 0.4 / 0.4 | 0.2 / 0.2 → 0.4 / 0.4 | 0.2 / 0.2 → 0.4 / 0.4 |
| skin inside the instrument | 1.0 / 3.5 → 0 / 0.9 | 0 / 39 → 8.8 / 13.9 | 0 / 2 → 0 / 2 | 6 / 6 → 0 / 6 |
| jaw anchor above the chinrest (playing) | 6.0 / 10.1 → 5.0 / 5.0 | | 4.8 / 6.3 → 11.0 / 11.5 | -10.4 / 12.3 → -22.0 / 22.5 |
| stopping fingertip to string | -2.4 / 8.0 → -2.8 / 6.0 | 1.6 / 9.5 → 2.2 / 11.0 | -2.6 / 6.2 → -1.7 / 4.3 | 1.1 / 8.6 → 0.2 / 8.7 |
| foot slide per frame p95 | 0.03 → 0 | 0.06 → 0 | 0.07 → 0 | 0.12 → 0 |
| bow to neighbours, min mm (frames < 60) | 75 (0) → 284 (0) | 500 (0) → 352 (0) | 78 (0) → 59 (2) | 86 (0) → 54 (13) |
| bow hand short of its place on the bow, p50 / p95 mm (frames > 15 mm) | | 0 / 0 (13) | 38 / 97 (905) | 0 / 21 (72) |

Against real playing (`reference.json`, same metric code, `an_ours.py` on `.work/procplay/series_procedural.json`):
bow frog > 6 Hz 1.1 / 2.1 / 1.8 / 2.1 mm (viola / cello / violin_left / violin_right; real 0.35-2.25, cello 0.2-1.2),
frog jerk 124 / 322 / 244 / 285 (real 47-251, cello 21-150); joint rotations > 6 Hz, shoulder / elbow / wrist:
viola 0.19 / 0.45 / 0.55 deg, violins 0.35-0.46 / 0.80-0.85 / 0.68-0.75, cello 0.65 / 1.3 / 2.2 (real 0.08-0.23 /
0.18-0.55 / 0.18-0.54; captured: 0.96-1.42 / 1.27-3.89 / 1.27-3.98). Head sway (head top, SD above 0.03 Hz): 21-35 mm
horizontal (real: 29 mm for less expressive section leaders, 50-90 mm in a quartet concert), 60-71 % below 0.1 Hz and
1-8 % at 1-3 Hz (real 22-43 % and 1-5 %). The Different Trains strokes are short (median 0.14-0.17 s against 0.22-0.30 s
in the reference's Beethoven), which is most of the remaining distance for the violins' elbows and the cello.

### Notes, fingering and hands

```
score_notes.json (a score, tools/train3d/score_notes.py)  ||  procplay_notes.json (the transcription, tools/train3d/procplay_notes.py)
   -> procplay_fingering.js (string, finger, position per note: dynamic programming)    at load / on a parameter change
   -> hand tracks (procplay.js handTracks: hand position + shifts, per finger string / stop / down, 120 Hz)
   -> per frame: left hand frame on the neck, every pad solved onto its stop; bow-hand contacts solved onto the stick
```

**Notes.** `quartet3d.js` loads `score_notes.json` when it exists, else `procplay_notes.json` (`?pp_notes=<url>` for another
file); same format: per player `notes: [[t0 s, t1 s, midi, confidence 0..1, string hint], ...]`. There is no score yet, so the
notes come from the sound (`procplay_notes.py`): Spotify **basic-pitch** 0.4.0 (Apache-2.0, ONNX; its own venv
`T:\dt-work\venv_bp`, see below) on the camera's two live microphone channels of `287_0880.MXF` (94.0 s + 56.75 s, extracted to
`T:\dt-work\quartet3d\procplay\notes\ch1/ch2.wav`; channels 3-8 are silent) and the web mix, posteriors averaged. A note is a **bow
stroke** (the capture times every bow change; strokes over 0.4 s are split into ≤ 0.3 s units so a slurred pitch change can
appear). Voice assignment per player: an HMM over the units (states = the instrument's playable pitches), emission = the
transcription's note activation over the unit (+ onset activation at the bow change) + fit to the capture's string estimate,
transition = interval cost, plus a repetition prior (Different Trains is built of repeated figures: the local period of each
player's figure, 2-12 strokes, pulls the pitches one and two periods away), two rounds. Confidence per note = the HMM marginal
times the share of independent single-source decodes (mic 1, mic 2, mix) reading the same pitch.

*Quality, candidly.* The room mics carry the tape part and the other players; the onset evidence is weak. The viola's long
notes are read reliably (independent mics agree 91 %, 98 % of her playing time at confidence ≥ 0.5); the violins much less
(mics agree 26-31 %, 65-68 % of the time ≥ 0.5) and the cello least (12 %, 57 %). The pitch material is consistent (F minor /
D-flat: F4, A-flat, C, D-flat, B-flat), but individual cello and violin notes are often uncertain. Below `noteConf` (0.35) the
engine does not trust the pitch and plays a plausible fingering instead (the capture's string and finger at the capture's
hand position): 6-36 % of notes per player. A real score replaces all of this with `score_notes.py` (MusicXML / .mxl / MIDI;
parts to players by `--map` or by instrument; `--align` fits the score's time to the captured bow changes: global scale +
offset, onsets snapped to bow changes within 60 ms; checked by a MIDI round trip: 815 of 817 onsets matched, 0 ms error).

*Rebuild.* basic-pitch needs its own venv (its TensorFlow does not run with the main venv's numpy): `uv venv T:/dt-work/venv_bp
--python 3.11`, `uv pip install --python T:/dt-work/venv_bp/Scripts/python.exe "basic-pitch[onnx]" "setuptools<70"`, then
`uv pip uninstall tensorflow tensorflow-intel` (it falls back to the ONNX model). Audio: `ffmpeg -ss 94.0 -t 56.75 -i
287_0880.MXF -map 0:1 ch1.wav -map 0:2 ch2.wav` into `T:\dt-work\quartet3d\procplay\notes`. Then
`T:/dt-work/venv_bp/Scripts/python.exe -I tools/train3d/procplay_notes.py` (posteriors are cached next to the audio; 7 s).

**Fingering** (`procplay_fingering.js`, pure). Hand position `pos` = semitones above the open string of finger 1's normal place
(violin, viola: half 1, first 2, third 5...; cello: half 1, first 2, second 3, third 4, fourth 5). Fingers relative to finger 1:
violin / viola 0 (low 1: -1), 1 | 2, 3 | 4, 5 (4 or extended 6); cello closed 0-1-2-3, forward extension 0-2-3-4, backward
-1-1-2-3. Viterbi over the notes; costs (`COST`): open strings cheap on short notes, dear on long ones (no vibrato), free on
the lowest string; extensions and stretches; high positions; the capture's string estimate as a prior (so the bow, which plays
the fingering's string, agrees with the capture); shifts (dearer in fast passages, cheap on an open string or in a rest);
a finger moving to another note in the same position only by a semitone; the same finger across strings in fast notes;
string crossings and skips. ~1-17 ms per player at load. Chords in a score: the top note is fingered, the others go to the
next lower strings.

**Hands.** *Tracks* (`handTracks`): the hand position moves with eased shifts that arrive `prePlace` before the note (the
measured 240 ms or what the previous note leaves); the finger that played the note before a shift slides with the hand as a
guide (lightly down); a finger drops `fingerDrop` before `prePlace` and stays down while idiomatic (`keepDown`: higher fingers
on the same string, quick figures across strings, repeated notes), lifts before a lower note sounds on its string, when needed
elsewhere, at a shift or a rest; free fingers hover over their natural places. Vibrato (measured rate, width, onset, share by
note length) only on stopped notes, rocking about the stopping finger's actual stop.
*Hands at the source.* The Meshy auto-rig had squeezed every finger's joints into the middle of the finger (knuckle bones ~2 cm
too far out, phalanges 15-22 mm, the tip bone ~25 mm short of the skin's tip; the hand MESHES were about full length, 0.110-0.124 x
stature). `tools/train3d/arm_lengthen.py` now has a hand stage (after the arms; `--no-hands` skips it): each hand is scaled about
the wrist to 0.108 x stature (`hand` in quartet3d_assets.json), each finger's joints are placed along its own skin axis (PCA of its
vertices) from the fingertip back (MCP-tip = 0.51 x hand length x 0.89 / 1 / 0.95 / 0.75 for index / middle / ring / little;
phalanges 0.47 / 0.29 / 0.24; thumb from its CMC 0.43 / 0.31 / 0.26) and the hand's skin weights are redistributed to those joints
(each vertex keeps its finger, palm vertices join a finger only inside its proximal phalanx, ±4 mm joint blends; names, vertex
order, materials and UVs unchanged). Fingers are now 81-101 mm (index-middle). GLBs and `*_anim.blend` were regenerated with the
arm step's chain (`perf_run.py ... --stages dump,solve,verify,build,pack --force --frames 1700`, mocap-out
`perf_long/gemx_tmp/out_000`); backup of the previous state `perf_long/backup_r4_before_hands`. The small-hand workarounds of round
1 (hand pivoting to each finger, unreachable kept fingers lifting) are gone.
*New hand meshes* (`tools/train3d/hand_graft.py`, after arm_lengthen.py, before the rig dump). The Meshy hands themselves were
coarse (fused "mitten" fingers, 1.3-2.6k triangles a hand, 2-3 % of the 4K atlas, smeared paint), so each is replaced by Blender
Studio's CC0 "Hand - Realistic" (Human Base Meshes bundle v1.4.1, author Dan Ulrich, public download from download.blender.org; its
face sets separate every phalanx and the nails). `kit` (once): multires applied, landmarks from the face sets (PIP / DIP = phalanx
boundaries, MCP / CMC back from them with the rig's own ratios, wrist by the rig's hand-length rule), UVs re-packed, and the skin
detail authored as a height field in UV space (dorsal joint wrinkles, palmar flexion creases, palm and wrist lines, nail plates with
cuticles, knuckle pads, tendons and veins, fingerprint ridges, cross-hatching) -> a 2048 tangent-space normal map. `graft` (per
player): the kit hand (mirrored for the left) is bent joint by joint into the rig's curled rest pose, then fitted to the joints
arm_lengthen.py placed (palm: affine fit to wrist and knuckles; each phalanx onto its bone, lengths exact; each phalanx's palmar
depth = procplay.js's `padR`, so the skin lies where the pad contacts assume it); the old hand is cut on a plane fitted to the cuff
edge (per 15 deg sector the last cloth texel of the look's skin mask, the plane just beyond it; on a bare forearm 3.5 cm above the
wrist), the new hand on a parallel plane 3 mm further, the stub matched to the old section and zipped to it (closed surface, no
see-through cuff); skin weights from the labels (joint blends +-3.5 mm, MCP 6 mm, thenar to Thumb1, wrist -20 / +10 mm, the old
skin's weights at the seam). The hands get their own material `<person>_hands` (second slot of the body mesh): albedo per player
from the old hand's own skin tones (back, palm, the wrist at the cut) with nail bed / lunula / free edge, knuckle and fingertip
redness, creases, veins and mottling; roughness with glossy nails; the kit's normal map (2048 in the source GLBs and Unreal; the
web pack takes 1024 / 512). Look side-cars of the slot: `<person>_hands_m1/_m2` (skin, thinness from the bake; nail gloss) and a
transfer map from part `hands` of look_bake.py. Bone names, finger chains and joint positions are unchanged.
Both hands share one UV layout, so the bake writes each hand into its own half of a 2:1 transfer map (side by the rest pose's x
sign, `LOOK_HANDS` UVs in look_bake.py) and the shader picks the half the same way; the bake poses are the captured clip's, so
for the hands look_encode.py keeps only the broad light (heavy blur, floored darkness and AO; procedural fingers move differently).
Budget: +6.0-7.6k triangles per player (66.1-68.7k), web GLBs +0.56-0.63 MB (47.6 -> 49.9 MB), look +1.7 MB (warm) / +1.35 MB
(noir). Hand metrics (`hands_metrics.mjs`) are unchanged (the engine works from the joints, which did not move); procplay.json
identical after re-running the events. Limits: on a bare forearm (viola) a slight tone step at the seam 3.5 cm above the wrist in
Warm; seam colour is one value per side (back / palm), not per angle; the skin detail is authored procedurally (the asset's
multires has one level), not scanned. Rebuild: `bash T:/dt-work/quartet3d/hands_quality/regen.sh` (graft + dump, solve, verify,
build, pack) then `look_chain.sh` (look bakes, hands only).

*Per frame* the left hand's frame sits on the neck at the hand position over the (smoothed) sounding string; the hand opens
around a stretch (low 1, extended 4: the frame moves half the stretch for that note). The fingers that are down (above all the
sounding one, by continuous weights) are pre-solved from that frame and the hand is moved by their weighted miss before the arm's
IK (so the sounding pad lands exactly). Every pad target is the fingertip's CENTRE one pad radius straight above its stop (a
vertical contact: the skin under it is on the string, the fingertip never rolls onto a neighbouring string): the stop's place from
the string length and the pitch (string fraction 1 - 2^(-n/12)), the string pressed to the fingerboard (`LH_HAND` action), or
hovering above it. The solver (`solvePad`) is damped least squares on MCP flexion, abduction, PIP and DIP, a fingertip-direction
objective (end phalanx at ~70 deg to the board) in the first iterations and position-only last, joint limits, and a Tikhonov
pull towards its starting guess (abduction 10 x stronger: it barely moves a contact) so the solution is a smooth function of
time; the guesses come from tables built by continuation (each cell from its neighbour's solution). Then a **collision pass**
(`collideFinger`, `collide`): sample points of the middle and end phalanx against the fingerboard's surface (string plane minus the
action) and the strings as capsules (radius `strR`, clearance 1 mm), and against the finger solved before it (side by side, not
inside); every violating point adds its push to a least-squares joint step that holds the stopping pad on its stop, up to 4
passes. Each player's hand frame is calibrated at load (knuckle place, pitch, lean, roll and their change across strings, by
coordinate descent: pads on their natural stops with arched, mid-range joints and what the collision pass cannot clear). Thumb:
under the neck's bass side opposite fingers 1-2 (violin, viola), behind the neck (cello). *Bow hand*: the contacts are pads on the
stick's surface (thumb bent under the frog, middle and ring draped over at the end joint, index at its middle joint, pinky curved
on top; knuckles ~4.5-5 cm above the stick for the real-length fingers; the cello's hold flatter, `HOLD_KIND`); the hand's place on
the bow is calibrated per player, and per frame fitted to its five contacts (every finger pre-solved, then the damped small
rotation + translation that closes their misses, twice) before the arm's IK; the knuckles ride higher at the frog and lower at the
tip (`bowFingerFlex`), pronation grows to the tip and with accents (`indexAccent`), the pinky lightens towards the tip
(`pinkyLight`). Finger strokes at bow changes come from the hand's lead over the stick, computed from the stroke smoothed over
60 ms and softly saturated (round 1 clamped the raw lead: a square wave that made the bow fingers jump 60-115 deg per frame);
bow-hold fingers splay at most ±0.25 rad; where the arm falls short of the hand's place the finger solve stays near its guess.

**Hand metrics** (all 1700 frames, `node .work/procplay/hands_metrics.mjs` → `.work/procplay/hands_metrics.json`; stop error = the
sounding finger's pad along its string against the theoretical stop of the note):

| | cellist | violin_left | viola_right | violin_right |
|---|---|---|---|---|
| notes / fallback (conf < 0.35) | 230 / 83 | 313 / 73 | 119 / 2 | 163 / 23 |
| transcription: time at conf ≥ 0.5 / ≥ 0.8; mics agree | 57 % / 2 %; 12 % | 68 % / 31 %; 31 % | 98 % / 90 %; 91 % | 65 % / 23 %; 26 % |
| fingering: shifts, open strings, extensions | 7, 53, 0 | 5, 62, 0 | 0, 2, 0 | 3, 11, 0 |
| stop vs theoretical place, mm p50 / p95 / max | 2.99 / 8.79 / 195.51 | 0.16 / 0.5 / 59.97 | 0.02 / 1.17 / 95 | 0.22 / 0.8 / 28.07 |
| stops within 2 mm | 8.3 % | 99.0 % | 99.7 % | 98.2 % |
| same, cents p50 / p95 | 10.77 / 33.6 | 1.03 / 4 | 0.11 / 8.24 | 1.41 / 6.84 |
| pad to pressed string, mm p50 / p95 | 0.87 / 7.76 | 0.4 / 0.52 | 0.83 / 0.93 | 1.08 / 1.14 |
| thumb outside the neck side (cello: behind it), mm p50; along vs fingers 1-2, mm p50 | -0.71; -9.55 | 1.2; 2.21 | 1.2; 3.55 | 5.97; 5.09 |
| finger below the fingerboard > 1 mm: frames; p95 mm | 36 %; 10.03 | 66 %; 2.03 | 73 %; 7.33 | 42 %; 2.27 |
| string inside a finger core > 1 mm: frames; p95 mm | 14 %; 1.81 | 67 %; 3.58 | 75 %; 2.95 | 41 %; 1.73 |
| fingers inside each other > 1 mm: frames | 0.2 % | 0.1 % | 27.4 % | 0.0 % |
| joint-limit violations / angles at a limit (of 40) | 0 / 9.5 | 0 / 7.43 | 0 / 4.24 | 0 / 11.79 |
| bow contacts to target p50, mm (thumb / middle / pinky) | 1.91 / 1.41 / 5.49 | 27.19 / 13.84 / 10.15 | 0.21 / 0.65 / 0.02 | 22.84 / 2.86 / 19.07 |
| bake vs live, deg max | 0.012 | 0.0069 | 0.0085 | 0.0408 |
| non-finite values | 0 | 0 | 0 | 0 |

Cost: procplay.update for all four players 0.30 ms per frame measured while other renders ran on the PC (0.24-0.29 ms idle; the hands add ~0.08 ms); no per-frame allocation in the hot path.

The table above is round 1 (committed 1a3fe63). **Round 2** (anatomical hands, collision pass, hand fits, smooth bow fingers;
all 1700 frames, `hands_metrics.json` keeps both):

| round 1 → round 2 | cellist | violin_left | viola_right | violin_right |
|---|---|---|---|---|
| stops within 2 mm | 8.3 % → 96.4 % | 99.0 % → 98.7 % | 99.7 % → 99.7 % | 98.2 % → 97.9 % |
| stop error mm p50 / p95 | 2.99 / 8.79 → 0.39 / 0.98 | 0.16 / 0.5 → 0.08 / 0.67 | 0.02 / 1.17 → 0.03 / 0.3 | 0.22 / 0.8 → 0.31 / 1.93 |
| cents p50 / p95 | 10.77 / 33.6 → 1.38 / 2.87 | 1.03 / 4 → 0.53 / 4.28 | 0.11 / 8.24 → 0.15 / 2.06 | 1.41 / 6.84 → 1.94 / 10.94 |
| pad to pressed string mm p50 / p95 | 0.87 / 7.76 → 0.29 / 1.97 | 0.4 / 0.52 → 0.23 / 1.08 | 0.83 / 0.93 → 0.28 / 0.39 | 1.08 / 1.14 → 0.45 / 2.09 |
| finger below the board (frames) | 35.6 % → 0.2 % | 65.8 % → 0.7 % | 72.7 % → 4.3 % | 42.5 % → 2.7 % |
| string through a finger (frames) | 13.9 % → 10.6 % | 66.6 % → 0.6 % | 74.8 % → 4.4 % | 40.6 % → 5.4 % |
| fingers inside each other (frames) | 0.2 % → 0.0 % | 0.1 % → 0.2 % | 27.4 % → 0.0 % | 0.0 % → 0.0 % |
| bow contacts p50 mm thumb / middle / pinky | 1.91 / 1.41 / 5.49 → 1.87 / 1.58 / 2.58 | 27.19 / 13.84 / 10.15 → 3.67 / 9.14 / 11.12 | 0.21 / 0.65 / 0.02 → 1.32 / 2.79 / 2.08 | 22.84 / 2.86 / 19.07 → 0.49 / 5.78 / 4.94 |
| bow contacts p95 mm thumb / middle / pinky | 6.75 / 15.2 / 16.08 → 3.65 / 3.38 / 4.77 | 78.46 / 78.98 / 71.45 → 37.67 / 57.24 / 42.04 | 0.79 / 2.93 / 3.28 → 2.06 / 3.27 / 4.08 | 51.9 / 22.45 / 25.1 → 38.11 / 47.55 / 39.29 |
| bow fingers max deg/frame (frames > 15) | 64.5 (680) → 23.99 (16) | 93.3 (529) → 13.87 (0) | 66.2 (95) → 12.91 (0) | 115.2 (245) → 26.82 (4) |
| left fingers max deg/frame (frames > 15) | 72 (86) → 33.26 (38) | 83.1 (141) → 23.55 (10) | 51.4 (17) → 18.48 (2) | 28.2 (21) → 28.39 (4) |

Cost: 0.30-0.32 ms per frame for all four players, idle (round 1: 0.24-0.29; the collision pass and the hand fits are the
increase; at the ~0.3 ms budget). Bake vs live (clean bake): max 0.04 deg.

Limits (round 2): strings touch the side of a finger in 4-10 % of the frames on cello, viola and violin_right (the 1 mm clearance
is met in 95 % / 90 %; target was 98 %), fingerboard contact 4 % on viola and violin_right; the violins' bow contacts stay at 5-10
mm at p50 (their contacts need more finger splay than a natural hold allows at this knuckle height) and 37-56 mm at p95, where the
arm falls short of the extreme upper-half strokes (reach, below); the left fingers' fastest motions (18-33 deg per frame) are the
45 ms drops; the Meshy hands are coarse meshes.

### Headless bake: the single source for Unreal

The motion is a pure function of time (two phases per frame: every body, head and instrument first, then bows, arms and hands,
so the bows' keep-out sees the neighbours at the same time whatever the order; IK quaternions normalised), so a headless page
can sample it frame by frame and get exactly what the browser and the Quest show.

```
node tools/train3d/procplay_bake.mjs [--params procplay_params.json] [--post auto|none|<adapter.js>]   # -> T:\dt-work\quartet3d\procplay\bake
blender --background --factory-startup --python tools/unreal/blender_procplay_keys.py --               # -> procplay\work\blend\<p>_anim.blend
blender --background --factory-startup --python tools/unreal/blender_procplay_fbxcheck.py --           # (after the export) FBX vs keyed action
```

The bake writes per player every bone's local transform per source frame k (segment time k x 1001/30000 s) in the GLB's frame,
the captured clip at three frames (to check the conversion) and `bake_report.json` (bake against the page's own live update at
40 random frames). Post-layers run after the pose every frame, as live (e.g. the train-motion passenger response: any
`window.__bakePostLayers` / `q3d.postLayers` entry or `q3d.trainshake`, `{ apply(t, ctx), carBody?(t) }`; a car-body track goes
to `car_body.json`). `blender_procplay_keys.py` keys the bake onto the `*_anim.blend` armatures as `<player>_procplay` (glTF →
Blender: the exporter writes `parent.matrix^-1 @ bone.matrix`, root bones behind the Y-up conversion; checked on the captured
clip first: p95 0.0 deg / 0.0002 mm), then Unreal and the MetaHuman read it (docs/UNREAL.md, "Procedural bake").
Measured: bake 15 s for 4 x 1700 frames; bake vs live max 0.04 deg (mean 0.00006; measured on the clean bake, `--post none`, which
also loads the page with `shake=0`: the live train-motion layer runs on its own clock); Blender read-back vs bake ≤ 0.056 deg,
0.0005 mm; exported FBX vs keyed action ≤ 0.004 mm. For Unreal the players are baked WITH the passenger response:
`--post tools/train3d/trainshake_bake_adapter.js` (the train-motion agent's adapter, 22 m/s; the whole chain in
`T:\dt-work\quartet3d\trainshake\unreal_chain.sh`).

**Not done, limits.** violin_left's captured strokes lie at 0.65-0.87 of the hair. Round 2 checked whether that region is
unreliable (his bow hand is hidden behind the cellist): the second violin, seen clearly, plays the same passages at a median
stroke centre of 0.78 while both play, so the capture is consistent with the music and his stroke region is NOT remapped
(`procplay_events.py --remap-stroke violin_left` would move it to the other violin's centre: a shift of 0.014). What was wrong was
his hold: at 42 deg azimuth his wrist needed 1.02-1.14 x his arm's length in the upper half; he now holds the violin flatter, 32
deg (`PP_PLAYERS`), and reaches at p50 (short 0 mm; p95 42 mm on the extreme strokes, bow clearance to the neighbours 69 mm). violin_right: clearance to the viola player's head and his
reach pull against each other (`PP_PLAYERS` azimuth 46 deg: 54 mm on 13 frames, 72 frames with the hand > 15 mm short).
The cellist's upper arm still enters the cello's side a little (p95 14 mm, from 39). violin_right's jaw sits at the
chinrest's outer edge (as in the corrector). No eye bones, so glances are head turns. The stroke speed profile
comes from Beethoven; elbow share along the bow does not yet rise towards the tip for violins as in real playing.

**Unreal seams** (as for the corrector): rig data in `corrector_rigs.js` (`RIGS`, now also `metahuman`: UE5 MetaHuman body
skeleton names, metacarpal finger chains without tip bones: the engine takes the chain's parent frame through the metacarpal and
the fingertip from the skin), how each instrument is played in
`procplay_rigs.js` (`PP_KINDS`, `PP_PLAYERS`, `PP_MEASURED`, `HOLD_SPEC`); a pure core (three.js maths only, no DOM, no
renderer); all parameters JSON-serialisable; the motion is a pure function of time, so a headless bake samples
`update(t)` frame by frame. A rig without a clip passes no `sample` and its current pose becomes the base pose.

**Rebuild and checks.** `T:/dt-work/venv/Scripts/python.exe tools/train3d/procplay_events.py` (writes procplay.json;
reads `perf_long/solve_raw`, drivers.json, audio.m4a). `node .work/procplay/pp_metrics.mjs` →
`.work/procplay/raw.json`, then `python .work/procplay/pp_analyse.py` (`metrics.json`, `metrics.md`,
`curves_<player>.png`); `node .work/procplay/pp_series.mjs` + `an_ours.py` (reference comparison) and
`head_metrics.py`; `bash .work/procplay/make_videos.sh` (review videos); `.work/procplay/pp_cam.mjs` (stills).

## Train motion (`src/train/trainshake.js`, `trainshake_layer.js`, `trainshake_ui.js`)

The coach rides on its suspension over 1940s jointed track, and the players respond as seated passengers. One model
drives the web, the Quest and Unreal. It is pure maths (no DOM, no three.js), runs live in the browser and is baked
from the same file for Unreal (see docs/UNREAL.md, "Train motion").

**The model** (a pure function of track position s and speed v; closed form, so seekable, deterministic and never
non-finite):
* **Track.** Random vertical profile, alignment and cross-level from the FRA track-geometry spectra (class 1-6;
  Garg & Dukkipati 1984), wavelengths 1.2-50 m.
* **Jointed rail.** 39 ft (11.89 m) rails with battered 2.5 mm cusp joints, staggered (US practice) or opposite,
  with a random severity per joint. Gentle curves with cant (balance speed 17 m/s). Mild bogie hunting at
  speed / 19 m.
* **Running gear.** Two bogies 13 m apart with two axles 2.5 m apart each. The delays between axles and bogies give
  the clickety-clack rhythm, about 15 wheel knocks per second at 22 m/s (0.67 x speed). A primary-spring low-pass
  sits on the rail input (6 Hz vertical, 4 Hz lateral).
* **Car body.** Five base-driven modes: bounce 1.15 Hz, pitch 1.4 Hz, swing-hanger sway 0.72 Hz, yaw 0.95 Hz and
  roll 1.05 Hz, with damping ratios of 0.12-0.15 (worn dampers). Lower-sway coupling, coupler surge, and the shell's
  9.2 Hz bending and 6.5 Hz rocking modes, rung by every wheel's joint impact (the faint buzz).
* **Passengers**, driven by the felt acceleration at the seat (gravity included, so a rolled coach is felt as a push):
  * the trunk as an actively stiffened inverted pendulum: 1.3 Hz lateral, 1.15 Hz fore-aft;
  * the seated vertical resonance at 5 Hz (head/seat transmissibility peak 1.66 at 4.5 Hz);
  * head roll and nod on the neck, with a reflex that keeps the gaze level (`headLevel`).
* The spectrum lies on a grid that repeats every `loopSeconds x loopSpeed` metres (the 1700-frame segment at
  22 m/s = 1248 m), so a bake loops exactly.

**Measured** (default parameters, `.work/trainshake/metrics.json`):

| quantity | at 22 m/s |
|---|---|
| felt acceleration, RMS | vertical 0.46, lateral 0.25, longitudinal 0.07 m/s² (an older coach: felt, gentle) |
| dominant frequencies | 1.2 Hz (suspension); 6.7-7.4 Hz (knocks, shell) |
| trunk lean | 0.41° RMS |
| head nod / roll | 0.34° / 0.32° RMS |

**In the scene.** `main.js` hooks:
* `motion.update(dt, presenting)` before the world matrices update;
* `q3d.postLayers` / `q3d.trainshake`;
* `motion.applyVideo`;
* the VR floor switch.

Live, the train has its own clock: distance accumulates from Speed, smoothed with a 1.2 s time constant, so pausing
the music does not stop the train. Speed 0 means no motion.

**Frames.** The model gives the car body's motion q_B, relative to the track. What is drawn is relative to the
viewer's frame q_V:
* coach = q_B − q_V (the `world` group, on top of the VR recentring);
* the land outside = −q_V (`coach.trackInv`: the glass shader intersects its view ray with the land layers in the
  track frame).

Per view:
* **Desktop:** the camera rides in the coach (q_V = q_B), plus a seated camera operator's dynamic sway (`camShake`
  0.3: about 0.1° RMS). `camFrame` 1 puts the camera on the track instead, so the coach rocks in view.
* **VR comfort:** the viewer is a passenger, so the coach rides with the head. The head and camera are never moved,
  only the world group. With the default `vrComfort` 1:
  * the coach moves 0.017 mm / 0.0005° RMS relative to the head: only 25 % of the >5 Hz knock buzz;
  * the land outside moves by 60 % of its true relative motion (0.27° RMS roll, peak angular rate 3.2°/s);
  * the players move relative to the coach.

  `vrComfort` 0 shows the full car-body motion.

**Passenger response = a post-processing layer, the last thing that touches the bones.** It runs after clip,
humanizer and corrector, or after procplay; in Video mode the planes ride with their seats. Contacts are kept by
construction:
* The trunk rotates about the spine joint and carries chest, neck, head, shoulders and arms.
* Instrument and bow move together by one rigid transform:
  * violin and viola: together with the trunk (the head is locked to the instrument);
  * cello: about the endpin, so that it follows the sternum.
* Both hands follow the instrument transform, and the arms are re-closed by analytic two-bone IK (the cellist's arms
  counter-balance by 1-2°).

| contact, shake on vs off | change |
|---|---|
| bow in the instrument's frame, hands, fingertips, jaw-chinrest | ≤ 0.0002 mm |
| cello endpin | 0 |
| heads, relative to the coach | 2-8 mm |

The layer notices whether the animation rewrote a bone since its own write, so it never accumulates (bake without
`restore()`). Cost: 0.014 ms for the model plus 0.028 ms for the four players per frame, with no per-frame
allocation.

**Controls.**
* **Train motion** (checkbox), **Motion** (amount), and the **Motion** panel: every parameter in one JSON object
  (Copy / Download / Defaults). The parameters are `amount`, `trackClass` (4.5), `joints`, `jointStagger`,
  `damping`, `hunting`, `vibration`, `curves`, `passenger`, `headLevel`, `camShake`, `camFrame`, `vrComfort` and
  `seed`.
* URL: `?shake=0|1`, `?shake_<param>=<v>`, `?shake_json=<url>`.
* VR floor switch **Train motion On | Off**.

**Bake hook.** `q3d.trainshake = { apply(t, ctx), restore(), carBody(t) }`. Without `ctx.live` it is a pure function
of segment time t (s = bakeSpeed x t). `tools/train3d/procplay_bake.mjs` runs it after `pp.update(t)` (`--post auto`;
`--post tools/train3d/trainshake_bake_adapter.js` for Unreal; `--post none` for a clean bake).

**Checks:**
* `.work/trainshake/metrics.mjs` + `aggregate.mjs` (→ metrics.json);
* `contacts.mjs` (on vs off);
* `vrcheck.mjs` (VR comfort, cost);
* `video.mjs` (web_wide.mp4, web_close.mp4).

**Known limits:**
* Curves are felt (lean, cant tilt of the horizon) but the land layers do not bend.
* The shell bending is drawn as a rigid vertical buzz.
* The knock events (`ts.events`) are available, but there is no sound for them yet.

## The look (`src/train/quartet3d_look.js`, `public/train/quartet3d/look/`)

URL switches: `?look=warm|noir` (preset), `?q=ultra|high|quest` (tier; picked by device when absent), `?fx=0` (module
off), `?lens=0` (ultra without depth of field and contact shading).

**Baked light for the players.** They sit in fixed places under fixed light, so their light is path traced with the
real coach around them (`look_bake.py`: Cycles, `.work/train3d/coach.blend`, the four animated players at their seats,
six poses spread over the 57 s performance: frames 100, 400, ... 1600 of the humanised clip). For every texel of a player's UV0 the bake gives the diffuse irradiance; divided by
what an unoccluded surface with the same normal would get from the coach's light at the player's chest (an SH9 of a
panorama rendered there), that is a transfer map V. At run time light = V(uv) x SH(current normal): shadows, contact
occlusion and the seats' bounce colour are path traced, and the shading still follows the motion. The baked AO (alpha)
occludes the specular light, which is the coach's reflection probe. The players' shadow on the coach is the ratio of
the coach's lightmap with and without them (near seats and shell); it multiplies the coach's own lightmap and takes
over from most of the dynamic matte shadow (which stays at 0.3 for what moves).

**Masks** (`look_dump.py`, `look_masks.py`). The characters have one mesh and one texture, so skin, hair, eyes, lips,
brows, the cellist's sheer sleeves and glossy things (shoes, pearls) are side-car masks in UV0. A face-parsing network
(SegFormer `jonathandinu/face-parsing`, public weights) labels 19 unlit renders of each head; a UV render of the same
view carries the labels back to the texels. Everything keys on node names (`<person>_body`, `_instrument`, `_bow`),
UV0 and rest positions, never on vertex order, so a re-export with new animation needs no new look assets.

**Materials.**
* Skin: red light reads a blurred transfer map and the smooth normal (subsurface bleed at terminators and contact
  shadows), thin parts glow when lit from behind, a second sharper specular lobe, pores.
* Eyes: the painted eye stays; inside the eye's opening (two parabolas per eye in the rest pose, `look.json`) it gets
  the eyeball's own normal, a wet highlight that mirrors the windows and the lid's shadow; the upper lid comes down to
  blink (every 2 to 7 s per player).
* Hair: two shifted Kajiya-Kay lobes per window wall along the painted strands; at the silhouette, shells with
  alpha-to-coverage strands (8 on ultra, 4 on high, none on quest).
* Cloth: sheen at grazing angles, weave normal, little specular; sheer sleeves thicken at grazing angles.
* Instruments: a clear coat over the wood that reads only the coarse mips of the probe (soft sheen, no hard shapes).
* The grafted hands (hand_graft.py) are their own material with their own transfer map and masks (`<person>_hands_lm`,
  `_hands_m1`, `_hands_m2`); no 4K tiles (their own map is sharp), pores at the same world size.
* 4K base colour of faces, hands and hair as packed tiles (`<person>_hi.ktx2`, ultra and high), used where the 2K map
  of the GLB is being magnified.
* Air and lens: dust motes (ultra, high); on the desktop's ultra tier a depth pre-pass gives the film pass depth of
  field, contact shading between moving parts and a trace of lateral colour.

**Presets.** A preset is one look for the whole scene, in both quartet modes. `look.json: presets` holds what was baked
under its lighting; `PRESETS` in `quartet3d_look.js` holds the numbers.

| | warm | noir |
|---|---|---|
| lighting | the coach as built: overcast daylight through both window walls, dim lamps | blinds down on the viewer's side, lamps off: only the windows behind the players (`look_bake.py --light noir`) |
| baked assets | players' transfer maps and SH, shadow on the coach | the same, plus coach lightmaps (1536 px) and a reflection probe of that lighting (`look/noir/`, loaded on demand) |
| windows | as they are | players' side x 1.6, viewer's side almost black |
| players (3D) | as baked | fill on surfaces turned away from the windows x 0.5, a rim towards them, varnish x 0.3 |
| players (video) | as they are | key x 0.2, the light wrap as a window rim (2.2 x, 1.8 x wider, only where glass is behind), contrast x 1.15 |
| print | saturation 0.84, warm mids, lifted blacks | black and white, toe gamma 1.18, contrast 1.2, grain x 2.2, deep blacks |
| exposure, bloom | x 1, people.json's | x 1.6, bloom 0.14 from 1.4, vignette 0.18 |

The print's numbers are uniforms of the shared grade (`uPrintA` saturation / toe gamma / contrast / gain, `uPrintLift`,
`uPrintLo`, `uPrintHi`, `uPrintGrain`); their defaults are the warm print. With the look module on and the warm preset,
Video mode draws the same picture as without the module (pixel difference at most one 8-bit level).
A preset change measures the ambient probe afresh on the next frame (in VR too: the coach is put back at the origin for
that one probe render).

**Tiers.** GPU time of one frame on the development PC (RTX 5090, 4128 x 2208, film pass on, 3D quartet with the live
humanizer; `.work/look_perf.mjs`). Headsets were not measured.

| tier | what is on | ms | draw calls | triangles |
|---|---|---|---|---|
| module off (`?fx=0`) | | 1.73 | 75 | 0.92 M |
| quest | baked light, skin (one blur tap), eyes, hair lobes, cloth, varnish | 1.84 | 75 | 0.92 M |
| high | + detail normals, 4K tiles, 4 hair shells, dust | 2.33 | 92 | 1.03 M |
| ultra | + 8 hair shells, depth pre-pass: depth of field, contact shading | 2.73 | 161 | 1.77 M |

Noir adds about 0.2 ms. Downloads: `look/` is 59 MB in all; warm needs 41 MB on ultra / high (24 MB transfer maps and
masks, 3.5 MB coach shadow, 13 MB 4K tiles) and 28 MB on quest; noir adds 19 MB when first chosen.

**Rebuild** (work files in `T:\dt-work\lookdev`; the bakes take a few minutes on the GPU and skip finished files):

```
copy <perf work>/blend/<person>_anim.blend -> T:/dt-work/lookdev/src/                                      (only when meshes, seats or poses change)
blender --background --factory-startup --python tools/train3d/look_bake.py -- scene
blender ... look_bake.py -- probes
blender ... look_bake.py -- bake  --frames 100,400,700,1000,1300,1600 --size 2048 --samples 320 --kinds irr,nrm,ao --gpu --bake-dir T:/dt-work/lookdev/bake3
blender ... look_bake.py -- coach --frames 100,400,700,1000,1300,1600 --lm 1536 --samples 512 --groups S1,N,S2 --gpu --bake-dir T:/dt-work/lookdev/bake3
blender ... look_bake.py -- probes|bake|coach --light noir --gpu --bake-dir T:/dt-work/lookdev/bake_noir2  (T:/dt-work/lookdev/scripts/run_bake3.cmd has the exact lines, under the GPU lock)
blender --background --factory-startup --python tools/train3d/look_dump.py                                 (textures, mesh, head renders)
python tools/train3d/look_masks.py                                                                         (masks, eyes, regions)
python tools/train3d/look_encode.py --preset warm --bake-dir T:/dt-work/lookdev/bake3                      (KTX2, look.json)
python tools/train3d/look_encode.py --preset noir --bake-dir T:/dt-work/lookdev/bake_noir2 --no-masks
(look_encode.py takes the frame number from the file-name suffix, any number of digits; the thinness map comes from
`bake/*_thick_*.npy`.)
```
`blender ... look_bake.py -- preview --frames 200 [--light noir]` renders the path-traced reference picture.
Checks: `.work/look_shot.mjs` (views; env `Q`, `VIEWS`, `FOV`), `.work/look_parity.mjs` (stills on a fake clock, for
pixel comparisons), `.work/look_xr_switch.mjs` (the floor switches in an emulated headset), `.work/look_perf.mjs`.

### Rebuild, stage by stage

```
python tools/train3d/perf_run.py --source <MXF> --start 94.0 --end <s> --stages cut,labels        (segment, SAM 2 masks)
python tools/train3d/perf_tracks.py [--preview]                                                    (CoTracker3 points)
python tools/train3d/perf_bow2d.py --stage all --recand --video                                    (bow lines; bow2d/overlay.mp4)
python tools/train3d/perf_run.py --stages gemx                                                     (GEM-X; chunks are resumable)
blender --background --factory-startup --python tools/train3d/quartet3d_dump.py                    (only when a character or instrument file changes)
python tools/train3d/perf_solve.py [--humanise 1.0] [--only cellist]                               (about 3 min; not while Blender reads solve/)
python tools/train3d/perf_verify.py overlay|timing|checks [--sub solve_raw]
blender --background --factory-startup --python tools/train3d/quartet3d_build.py -- prep --work T:/dt-work/quartet3d/perf --mocap T:/dt-work/mocap/out_perf
blender --background --factory-startup --python tools/train3d/quartet3d_build.py -- export --work T:/dt-work/quartet3d/perf --mocap T:/dt-work/mocap/out_perf [--loop 20]
python tools/train3d/quartet3d_pack.py --work T:/dt-work/quartet3d/perf --audio T:/dt-work/quartet3d/perf/seg/perf_1080.mp4 --segment-start 94.0
blender --background --factory-startup --python tools/train3d/arm_lengthen.py                  (anthropometric arms: character_src -> character_arms, quartet3d_assets.json; ~1 min)
blender --background --factory-startup --python tools/train3d/hand_graft.py -- all              (new hands: character_arms -> character; kit once ~20 s, graft ~10 s a player)
python tools/train3d/perf_run.py --work <work> --mocap-out <work>/gemx_tmp/out_000 --start 94.0 --end 160.0 --frames 1700 --stages dump,solve,verify,build,pack --force
                                                                                                   (after a character change: rig dump, solve, checks, GLBs + *_anim.blend, pack; ~12 min)
python tools/train3d/perf_strokes.py [--calib .work/corr/capdump.json]                            (bow-stroke events -> public/train/quartet3d/strokes.json; seconds)
python tools/train3d/perf_run.py --stages stills                                                   (ten side-by-side stills from the footage camera; `render` = full videos)
node .work/perf_shot.mjs ; node .work/perf_live.mjs                                                (browser: clock, loop, handover; humanizer cost and stability)
node .work/corr_live.mjs ; node .work/corr_bowclear.mjs ; node .work/corr_sheets.mjs                 (live corrector: metrics, cost, keep-out, before / after sheets)
```

`quartet3d_solve.py` is the earlier solver (bow strokes from audio onsets); it is kept for reference and no longer used.

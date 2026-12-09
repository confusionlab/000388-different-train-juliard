# The quartet in a 3D carriage (WebXR)

`train.html` puts the green-screen quartet into a fully modelled railway coach. The musicians are
stereoscopic video, and everything around them is real 3D geometry. You stand in the aisle, and the coach
has true 6DoF depth: walk, lean and look around, with the footage's look kept (warm, slightly faded, grainy).

```
npm run dev:vr            # then on the headset: https://<PC-IP>:3881/train.html
```

Headset controls: trigger or pinch plays and pauses (twice quickly: quartet Video / 3D); squeeze recenters. The view is recentred on entering VR.
Two switches lie on the aisle floor in VR: Video | 3D and Warm | Noir (point and select).
On the desktop page there are Grade, Exposure, Speed (landscape), Quartet, Look (Warm / Noir, key L) and Film pass controls.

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
synthesised from the sound any more. It comes in two layers:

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
look module below replaces the players' materials (the matte, the clock and the humanizer stay as they are).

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
python tools/train3d/perf_run.py --stages stills                                                   (ten side-by-side stills from the footage camera; `render` = full videos)
node .work/perf_shot.mjs ; node .work/perf_live.mjs                                                (browser: clock, loop, handover; humanizer cost and stability)
```

`quartet3d_solve.py` is the earlier solver (bow strokes from audio onsets); it is kept for reference and no longer used.

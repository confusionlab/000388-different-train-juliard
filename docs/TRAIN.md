# The quartet in a 3D carriage (WebXR)

`train.html` puts the green-screen quartet into a fully modelled railway coach. The musicians are
stereoscopic video, and everything around them is real 3D geometry. You stand in the aisle, and the coach
has true 6DoF depth: walk, lean and look around, with the footage's look kept (warm, slightly faded, grainy).

```
npm run dev:vr            # then on the headset: https://<PC-IP>:3881/train.html
```

Headset controls: trigger or pinch plays and pauses (twice quickly: quartet Video / 3D); squeeze recenters. The view is recentred on entering VR.
On the desktop page there are Grade, Exposure, Speed (landscape), Quartet and Film pass controls.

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
small floor switch in the aisle and selecting. Video stays the default and is untouched. The clip's video
element is the clock in both modes (`clip time = video.currentTime * 29.97 / 30`, one key per source frame), and
the sound comes from it. The characters load the first time 3D is chosen (about 32 MB); until then the video
layers stay up. The double select is checked in the IWER emulator (.work/q3d_xr.mjs); the floor switch is untested on a headset.

**Sources.** Motion: `T:\dt-work\mocap\out` (GEM-X, SOMA 77 joints, monocular). Characters and instruments:
`T:\dt-work\chars` (Meshy rigs with Mixamo names, Meshy instruments and bows with marker empties). Both have
READMEs. `tools/train3d/quartet3d_assets.json` lists the character, instrument and bow file of each player
(now: cellist and viola player v2, both violinists v1, all instruments and bows v2); pass `--assets` to the
Blender steps to use another list. Bones are looked up by name and every rig is retargeted from its own rest pose.

**Pipeline** (`tools/train3d/quartet3d_*.py`, work files in `T:\dt-work\quartet3d`):

1. `quartet3d_dump.py` (Blender): rest matrices, mesh and skin weights of each rig, instrument markers.
2. `quartet3d_solve.py` (numpy): everything about the motion, in a seat frame per player.
   * Retarget: per-bone world-rotation deltas from the SOMA T-pose onto each rig's own A-pose (arms and hands
     re-aligned by rest directions), smoothed as quaternions (sigma 2 to 6 frames). The head is not allowed to
     hang lower than 14 degrees (the capture drops it for the hidden players).
   * Seat: the pelvis is locked over the seat, hip joints 8 cm above the cushion top (0.465 m). No root motion
     is kept. Legs are two-bone IK to feet flat on the floor at fixed places. The pelvis, spine, head and
     shoulders keep the captured rotation.
   * Violin and viola: the chinrest marker is held under a jaw point of the skinned mesh; the neck points at the
     captured left wrist, limited to 20 to 40 degrees left and 0 to 12 degrees down. The viola starts upright on
     the lap and is raised (frames 13 to 33), as in the footage.
   * Cello: endpin on the floor 0.56 m in front and 0.17 m left of the hips, leaning 60 degrees with the neck
     over the left shoulder. The player sits with both knees to the right of it, as in the footage.
   * Left hand: IK onto the neck at the place the captured hand has along the fingerboard, with an authored
     hand attitude per instrument and curled fingers that move a little on each note.
   * Bow: the hair passes through `bow_contact`, across the strings on the bridge's arc (the string changes
     every few notes). The stroke is not captured, it is synthesised: note onsets of the clip's sound (spectral
     flux, 83 onsets, about 4.8 frames apart) turn the bow, down and up alternately, all four players. The
     cellist's captured wrist has the same period (11 to 12 frames per down and up bow), which is the only check
     there is. When each player plays, rests the bow in the lap or lifts it is a timeline read off the footage
     (`PLAYERS[...]['on' | 'sound' | 'elev']`). The right arm is IK from the bow, with a bow-hold finger pose;
     the window-seat players' elbows are kept out of the wall.
   * Seated corrective: at the mid-clip pose everything below the cushion (flesh, jacket hems, the back of the
     skirts) is laid flat on it and baked back into the rest mesh.
3. `quartet3d_build.py` (Blender): `prep` adds an `instrument` and a `bow` bone to each rig, parents the
   decimated instrument and the bow to them and applies the corrective; `export` keys the 396 frames and
   writes a GLB (Draco); `preview` and `scene` render checks (`scene` uses the source camera of `camera.json`).
4. `quartet3d_pack.py`: textures to 2048 / 1024 (character colour and normal / metal-rough), 1024 / 512
   (instrument), 512 / 256 (bow), KTX2 UASTC, `KHR_texture_basisu`; writes `public/train/quartet3d/quartet.json` (seats, sizes).

Each GLB is 60k triangles of character, 8k to 9k of instrument and 1.4k of bow, in 3 or 4 draw calls; sizes are in `quartet.json`.

**In the scene.** `quartet.json` gives each player's seat (the floor point under the pelvis): cello pair on
the bench at x = 1.1, the other pair at x = 0.1, aisle seats z = 0.63 and 0.68, window seats z = 1.12 and 1.10. There are no scene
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

```
blender --background --factory-startup --python tools/train3d/quartet3d_dump.py
ffmpeg -i T:/dt-work/gs/seg/quartet_gs.mp4 -ac 1 -ar 22050 T:/dt-work/quartet3d/ref/audio.wav
python tools/train3d/quartet3d_solve.py
blender --background --factory-startup --python tools/train3d/quartet3d_build.py -- prep
blender --background --factory-startup --python tools/train3d/quartet3d_build.py -- export      (about 1.5 min a player)
python tools/train3d/quartet3d_pack.py                                                           (about 3 min a player)
blender --background --factory-startup --python tools/train3d/quartet3d_build.py -- scene --frames 8,100,300
```

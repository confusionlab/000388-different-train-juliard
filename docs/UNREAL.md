# The quartet in the coach, in Unreal Engine 5.8

A second, offline-rendered version of `train.html`: the same coach, the same four players and animation, rendered with
Lumen (hardware ray tracing) now and the path tracer for hero frames later. Two looks: **Warm** (soft daylight, faded
film) and **Noir** (backlit black and white).

* Project: `C:\Users\Kiha Ahn\Unreal\DifferentTrains\DifferentTrains.uproject` (UE 5.8.4, Python / Blueprint only, no C++).
* Scripts: `tools/unreal/` (this repo). Work files: `T:\unreal\` (`src` exports, `renders`, `logs`, `PROGRESS.md`).
* Everything in the project's `Content/DT` is generated; edit the scripts or `looks.json` / `dt_config.json`, not the assets.

## Commands

```
powershell -File tools/unreal/dt.ps1 export  [-Work T:/dt-work/quartet3d/perf] [-Only coach|players|textures]
powershell -File tools/unreal/dt.ps1 build   [-Stages import,materials,scene,sequences]
powershell -File tools/unreal/dt.ps1 shaders
powershell -File tools/unreal/dt.ps1 render  -Jobs "Warm:Default:still,Noir:Close:still,Warm:Default:clip" [-Quality review|final|pathtraced] [-Res 1920x1080] [-Detach]
powershell -File tools/unreal/dt.ps1 encode  -Jobs "Warm:Default,Noir:Default" [-Quality final]
```

All steps are headless, write logs to `T:\unreal\logs` and can simply be rerun after an interruption (imports are skipped
by file time; `render -Detach` starts the renderer as its own process). A full rebuild from nothing takes about 6 minutes
(export 1 min, build 1 min, shaders 3 min); a render batch about 1 minute plus the frames.

| step | what it does |
|---|---|
| `export` | Blender 5.2. `blender_export_coach.py` runs the geometry part of `tools/train3d/build_coach.py` (unchanged, every bay in the high-detail variant, 568k triangles) and writes 116 separate meshes with a vertex-colour AO bake to `src/coach/coach.fbx`. `blender_export_players.py` opens `<work>/blend/<player>_anim.blend`, takes the `<player>_human` clip (the baked humanised one; `--play` for the other), swaps the decimated web instruments for the full models, adds real strings (four wires, pegbox - nut - bridge - tailpiece), a bow-hair ribbon and clear cornea domes over the painted eyes (from the look-dev `<player>_eyes.json`), skins instrument and bow to their bones and writes `src/players/<player>.fbx` (mesh + animation, one key per source frame), the original textures and `placement.json` (seats and scale from `<work>/solve/quartet.json`). Audio -> `src/audio/quartet.wav`. `prep_textures.py` makes detail normals, RGB copies of the look-dev masks (`T:\dt-work\lookdev\tex\*_m1/m2.png`, optional) and `fix_<player>_body_albedo.jpg`: the near-black patches Meshy paints into skin (under the nose, nostrils) inpainted, with brows, lashes, eyes and lips left alone. |
| `build` | `ue_build.py` in `UnrealEditor-Cmd -run=pythonscript -nullrhi`: `ue_import.py` (textures, meshes, skeletal meshes + animation, audio), `ue_materials.py` (materials built node by node, instances, assignment), `ue_scene.py` (level, look sublevels, sequences). |
| `shaders` | Fills the shader cache (`-run=DerivedDataCache -fill`) and prints materials that fail to compile. Run it after `build` whenever materials changed: the `-game` renderer does not wait for shaders and would draw the grey default material. |
| `render` | `ue_render_queue.py` writes a Movie Render Queue asset, then `UnrealEditor-Cmd <project> /Game/DT/Maps/DT_Main -game -MoviePipelineConfig=<queue> -RenderOffscreen`. Job = `Look:Camera:what`, what = `still` (frame 200) / `clip` (frames 150-299) / `all` / `a-b`. Output `T:\unreal\renders\<Look>\<what>_<Camera>[_<quality>]\` (`stills[_quality]` for stills). The renderer runs under the shared GPU lock (`gpu_lock` in `dt_config.json`, the file the capture and look-dev pipelines use) and waits for other GPU jobs; `-Detach` does not take the lock. |
| `encode` | ffmpeg: clip frames + the matching piece of the audio -> `T:\unreal\renders\<Look>\<Look>_<Camera>_clip[_quality].mp4`. |

## What is in the project

* **`/Game/DT/Maps/DT_Main`**: the coach (116 static meshes at the origin, metres * 100; web frame (x, y up, z) = Unreal
  (x, z, y)), the four players (skeletal meshes at their seats, yaw -90, scale 0.95 as on the web), cameras `Cam_Default`
  (the web default view: 15.6 mm on a 36 x 20.25 mm gate = 66 degrees vertical, f/4), `Cam_Aisle` (24 mm, f/2.8) and
  `Cam_Close` (50 mm, f/2). Cameras are defined in `dt_config.json`.
* **Looks = sublevels `DT_Look_Warm`, `DT_Look_Noir`** (always loaded; one per entry of `looks.json`): sun (directional
  light), sky dome (IsSky material) + real-time-capture sky light, exponential height fog with volumetric fog (haze and
  shafts through the windows), the land outside, lamps, optional `window_lights` (rect lights in the window openings of one wall: Noir's rim light, independent of the sun), and an unbound post-process volume (manual exposure, white
  balance, tone curve, saturation, bloom with a warm tint on the wide kernels as halation, grain, vignette, fringe,
  Lumen quality, path-tracer samples and bounces). In the editor switch looks with the eye icons in Window > Levels
  (show one of the two); the sequences do it with a Level Visibility track.
* **The land outside**: three picture cards per side (far panorama 1.5 km, tree line 75 m, trackside 9.5 m; the web's
  textures from `T:\dt-work\coach\tex`), unlit, plus a ground plane. The sequences move the cards along the coach with
  the train speed (`train_speed_mps` in `dt_config.json`), so they have real motion vectors and motion blur and correct
  parallax between the layers.
* **Sequences `/Game/DT/Seq/SEQ_<Look>_<Camera>`** (29.97 fps): the four animations (30 fps keys played at 0.999, key k
  on frame k), the audio, the camera cut, the moving land, the level visibility.
* **Materials** (standard shading models, which the path tracer takes as they are):
  * `M_Coach` / `M_CoachFlat`: the FLUX texture sets (albedo + packed normal / roughness), cavity dirt from the baked
    vertex AO, world-space stains, smudges and scratches in the roughness; metals, rubber. Two-sided so the thin shell
    blocks the sun.
  * `M_Mohair`: cloth shading model with fuzz, worn patches, pile normal. `M_Glass`: thin translucent with dust.
  * `M_Body`: subsurface profile (`SSP_Skin`) switched on by the look-dev skin / lips masks, per-region roughness and
    specular (skin, lips, hair, eyes, glossy shoes and pearls, cloth), pore and weave detail normals, grazing fuzz on
    cloth. Without masks the whole body is treated as cloth.
  * `M_Instrument`: clear coat (varnish) over the Meshy textures, handling marks in the coat roughness. Strings are
    steel wires, bow hair a matt ribbon. `M_Cornea`: clear thin-translucent dome over each painted eye, for catchlights.
* **Noir** is lit from the quartet's windows only: weak sky fill, rect lights in the window openings, a steep sun for
  shafts in the haze, a hard tone curve and wide bloom as halation. **Warm** keeps the land outside about 1.5 stops
  over the interior, so it keeps detail when blurred.

## Swapping in new animation (the 66 s performance) or characters

The project now holds the 56.7 s segment (94.0 - 150.7 s, 1700 frames) from
`T:\dt-work\quartet3d\perf_long\blend\<player>_anim.blend` (the build of 10 Dec 00:47, with the bow keep-out), clip
`<player>_human`. To take a newer build or another segment:

1. Check that `<work>\blend\<player>_anim.blend` are from the build you want (`perf_run.py --stages build`).
2. `dt.ps1 export -Only players -Work T:/dt-work/quartet3d/perf_long` (takes `perf_long/seg/audio.wav` as the sound).
3. `dt.ps1 build` (the changed FBX files are re-imported cleanly; frame count, seats and the travel of the land are read
   from the export), then `dt.ps1 shaders` and render. `clip_range` / `still_frame` in `dt_config.json` choose the frames.

New character or instrument files: update `tools/train3d/quartet3d_assets.json`, rebuild the web `.blend` files as
usual, then the same three steps. New masks: rerun `dt.ps1 export -Only textures`.

## New looks

Add an entry to `tools/unreal/looks.json` (copy `Warm`), then `dt.ps1 build -Stages scene,sequences`. `sun.dir` is the
direction the light travels in Unreal axes (+x = direction of travel, +y = the quartet's windows); `post` takes any
post-process setting by its Python name. Render with `-Jobs "<Name>:Default:still"`.

## Render quality and times (RTX 5090, 1920 x 1080, measured)

| quality | settings | per frame |
|---|---|---|
| `review` | Lumen HWRT, TSR, 8 temporal samples | 0.13 s |
| `final` | Lumen, 16 temporal samples, finer Lumen gather / shadows / fog | 0.24 s |
| `pathtraced` | path tracer, 16 bounces, reference motion blur, denoised; spp = spatial x temporal samples: 64 x 16 = 1024 by default | 35 - 63 s |
| `pathtraced`, `DT_PT_SPATIAL=128` | 2048 spp (the hero frames in `stills_pathtraced`) | 57 - 64 s |

Each batch adds about 25 s of start-up and 64 warm-up frames per job. In the path tracer every Movie Render Queue
sample is one sample per pixel; the post-process volume's sample count is not used. The path tracer is for hero frames
only (client decision); the stereo panorama has not been rendered.

The two renderers do not match exactly: the path tracer carries more window light into the coach. The looks in
`looks.json` are tuned on Lumen; a look can carry a `pathtraced` block with values that are laid over it for the path
tracer (any key of the look: `sun`, `sky`, `window_lights`, `exterior`, `post`). `build -Stages scene,sequences` then
also makes the sublevel `DT_Look_<Name>_PT` and the sequences `SEQ_<Name>_PT_<Camera>`, and `render -Quality pathtraced`
uses them automatically (files `SEQ_<Name>_PT_<Camera>.<frame>.png`). Noir has such a trim (less sun, sky fill and
window light, 4 bounces, lower exposure with a brighter exterior) and matches the Lumen silhouette read; Warm has none,
its direct sun on faces is a little hotter path traced.

## VR deliverable (plan, not tested)

UE 5.8 has no stereo option in Movie Render Queue's panoramic pass (the Movie Render Graph has a mono
`Deferred Panoramic` node only). Plan for a stereoscopic 180 degree video for the web VR viewer:

* two cameras 64 mm apart at the web viewpoint (parallel, like a VR180 camera rig), each rendered as five 90 degree
  cube faces (front, left, right, up, down) with the ordinary queue, so Lumen or the path tracer both work;
* post-process per face limited to exposure and tone curve (no vignette, bloom or grain, which would show the seams);
  grain and halation are added after stitching;
* a small numpy / ffmpeg step stitches each eye to a 180 degree equirectangular picture (about 4096 x 4096 per eye,
  cube faces of about 2600 px) and packs them side by side.

Expected cost from the measured Lumen times: ten 2600-px faces are about 33 megapixels a frame, roughly 16 x a 1080p
frame, so about 4 s a frame at `final` quality (the 66 s clip, 1978 frames: about 2.2 hours). Path traced it will be
minutes per frame; measure with one frame before committing.

## Known limits

* Faces have no rig (no blinking, eye lines or lip movement), hair is part of the body mesh (no strands), skirts and
  jacket hems are skinned to the legs, the sheer sleeves are painted texture.
* The land outside is three flat picture layers.
* `shaders` must be rerun after material changes (see above).

## MetaHuman digital double (pilot: the cellist)

A second, separate project for the pilot: `C:\Users\Kiha Ahn\Unreal\DifferentTrains_MH` (same engine; MetaHuman plugins on; the
coach, looks and sequences are built into it by the same `tools/unreal/ue_build.py`, from a private copy of the exports in
`T:\unreal\metahuman\src`). Scripts: `tools/unreal/metahuman/`. Work files, logs and `PROGRESS.md` (state + resume commands):
`T:\unreal\metahuman\`. Nothing here touches the main project.

Needs once per machine: the engine option **MetaHuman Creator Core Data** (Epic launcher > engine > Options; without it there is
no texture synthesis, no grooms, no presets) and a sign-in to Epic's MetaHuman service (the first cloud call opens the Epic page
in the browser; the token then lasts about six months). Everything else runs headless.

```
powershell -ExecutionPolicy Bypass -File tools/unreal/metahuman/mh.ps1 <ue_script.py> [-Cmd] [-Set "KEY=VAL;..."]   # one script in the hidden editor (-Cmd: commandlet)
powershell -ExecutionPolicy Bypass -File tools/unreal/metahuman/mh_render.ps1 [-Map <level>] [-Res WxH] [-Shaders]   # render the queue a script wrote
```

| step | command | what it does |
|---|---|---|
| references | `python refs_gen.py`, `refs_check.py` | Nano Banana 3 edit on the sheet's face crop: 14-view head turnaround without the hat, hat views, 4K close-ups, flat-lit faces -> `refs/` (`index.json`, `contact_sheet.jpg`). |
| metric | `python likeness.py compare|batch|calibrate` | MediaPipe landmarks (error in % of the eye distance), head / face-oval IoU, profile line, SFace embedding (OpenCV Zoo, Apache-2.0). |
| body | `mh.ps1 ue_body.py` | Parametric body from `body/<player>_body.json` (Creator constraint names, cm). Proportions are chosen for the SEATED pose: hip joints, eyes and shoulders where the solved animation has them (legs shorter than a standing fit would give). |
| head target | `python head_mesh_gen.py`, `python head_fit.py prep` | Meshy 7.5 head from four turnaround views; aligned to the MetaHuman head by 3D landmarks; target geometry + portrait + camera for the conform. |
| face | `mh.ps1 ue_face_conform.py -Set "MH_VARIANT=B;MH_TARGET=a"` | MetaHuman 5.8 **From Custom Mesh**, head only, headless (`conform_to_target_meshes`, solver pipeline `head_only`, the engine's landmark tracker on the portrait). The body constraints are re-applied afterwards (the solve rescales the body). `face_fit_a.py` is the photo-only alternative / refinement (79 sculpt landmarks driven by landmark and profile residuals). |
| character | `mh.ps1 ue_character.py -Set "MH_FROM=MHC_<player>_B;MH_STEPS=dup,body,look,rig,textures,assemble"` | Look (`look/<player>_look.json`: Epic preset for the skin variant, lashes, brow / peach-fuzz grooms), Epic auto-rig (joints + blend shapes), texture sources, cinematic assembly -> `/Game/MH/built/MHC_<player>/BP_MHC_<player>`. |
| skin | `blender -b --factory-startup -P bl_bake_albedo.py -- ...`, `mh.ps1 ue_export_tex.py`, `python skin_compose.py`, `mh.ps1 ue_skin_apply.py -Cmd` | Colours of the textured head baked into the MetaHuman UV layout, the 4K flat-lit photo warped on top through 468 landmarks, Epic's synthesized map (gain-matched) for lids, nostrils and everything below the collar -> `Basecolor Baked VT` of face and body. Normal, cavity, roughness, scatter stay Epic's. |
| animation | `blender -b <perf>/blend/<player>_anim.blend -P bl_retarget.py -- <player> --qa`, `mh.ps1 ue_anim.py -Cmd` | Retarget of the solved clip to the MetaHuman skeleton: rest-frame rotation transfer, hips on the seat, eyes on the source's eyes, two-bone IK for arms and legs, finger IK so the finger PADS sit where the source's skin pads are (string, bow). Keyed straight into an AnimSequence (no FBX round trip). |
| face animation | `python face_anim.py --out face/<player>_face_anim.json --plot ... --preview ...` | Procedural control-board curves from `drivers.json` and the baked humaniser: blinks, saccades and glances, lids following gaze, cue breaths, brow / jaw tension with loudness and bow, idle drift. |
| scene | `ue_build.py` in this project (see `PROGRESS.md`), `mh.ps1 ue_mh_scene.py` | MetaHuman at the seat; the old character draws only instrument and bow; `/Game/MH/Seq/SEQ_MH_<player>` (body animation + face control rig) added to every `SEQ_<Look>_<Camera>` as a subsequence. |
| studio | `mh.ps1 ue_studio.py -Set "MH_QUALITY=pathtraced;MH_YAWS=0,30,60,90"`, `mh_render.ps1 -Map /Game/MH/Maps/MH_Studio -Res 1100x1466` | Neutral soft-light portraits at the reference angles for the likeness sheet (`compare/`). |

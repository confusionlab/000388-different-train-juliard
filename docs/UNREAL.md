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
  parallax between the layers. In the MH project (since 10 Dec) the cards are hidden and a real 3D land replaces them:
  see "The land outside (3D)" below.
* **Sequences `/Game/DT/Seq/SEQ_<Look>_<Camera>`** (29.97 fps): the four animations (30 fps keys played at 0.999, key k
  on frame k), the audio, the camera cut, the moving land, the level visibility. A camera with `hide_near_glass` in
  `dt_config.json` (`Cam_Window`, outside the coach) gets a visibility track that hides the window pane nearest to it
  (`glass_25`, 60 cm from the lens) in its own sequences only: from outside, that pane mirrored the bright exterior and
  washed the Warm Window shot out (before / after: `T:\unreal\renders\window_pane_fix\`).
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

## Procedural bake (the procedural engine as the single source)

The web's procedural mode (`?anim=procedural`, docs/TRAIN.md "Procedural playing": notes, fingering, hands) is baked headless
and keyed onto the same `*_anim.blend` armatures, so Unreal plays exactly what the browser shows (bake vs live max 0.04 deg).

```
node tools/train3d/procplay_bake.mjs --post tools/train3d/trainshake_bake_adapter.js [--params <procplay_params.json>]   # dev server :3880 -> T:\dt-work\quartet3d\procplay\bake
blender --background --factory-startup --python tools/unreal/blender_procplay_keys.py --                # -> T:\dt-work\quartet3d\procplay\work
powershell -File tools/unreal/dt.ps1 export -Only players -Work T:/dt-work/quartet3d/procplay/work -Clip procplay
blender --background --factory-startup --python tools/unreal/blender_procplay_fbxcheck.py --            # optional: FBX vs keyed action
node tools/train3d/trainshake_bake.mjs                                                                  # the car body (train-motion agent)
powershell -File tools/unreal/dt.ps1 build ; powershell -File tools/unreal/dt.ps1 shaders
powershell -File tools/unreal/dt.ps1 render -Jobs "Warm:Default:still,Warm:Close:still,Warm:Aisle:still,Noir:Close:still,Warm:Close:clip" -Quality final
powershell -File tools/unreal/dt.ps1 encode -Jobs "Warm:Close" -Quality final
```

`--params`: a parameter file from the web panel's **Download JSON** (default: the defaults); `--post` runs post-layers (e.g. the
train-motion passenger response) after the pose every frame, see docs/TRAIN.md. `-Clip procplay` exports `<player>_procplay`
instead of `<player>_human`. The project now holds the round-2 procedural bake (anatomical hands, smooth bow fingers, with the train-motion passenger
response; built and rendered 10 Dec 10:14, renders in `T:\unreal\renders\procplay_bake_r2\`; round 1 in `procplay_bake\`).
The whole chain for this round: `T:\dt-work\quartet3d\procplay\chain_r2.sh`. The previous exports (`_human` clips from the 00:47 blends) are kept in
`T:\unreal\src\players_human_backup_1210\`: copy them back into `T:\unreal\src\players\` and `dt.ps1 build` to return to them (or
`dt.ps1 export -Only players -Work T:/dt-work/quartet3d/perf_long` for the humanised clips of the current blends). The blends behind
the bake are the 06:59 ones (lengthened arms), so the skeletal meshes changed with it.
Checks: `T:\dt-work\quartet3d\procplay\bake\bake_report.json` (bake vs live), `...\work\keys_report.json` (conversion checked on the
captured clip, read-back), `...\work\fbx_check.json` (exported FBX vs keyed action, ≤ 0.004 mm).

**MetaHuman cellist** (`DifferentTrains_MH`): her body animation comes from the same bake through the retarget (finger pads fitted
to the source's pads on string and bow):

```
blender -b T:/dt-work/quartet3d/procplay/work/blend/cellist_anim.blend -P tools/unreal/metahuman/bl_retarget.py -- cellist --mh cellist_C --action cellist_procplay --tag procplay --qa
#  -> T:\unreal\metahuman\anim\cellist_body_anim_procplay.json (55 bones incl. all fingers, UE local transforms, same format as cellist_body_anim.json),
#     cellist_retarget_procplay.blend, cellist_retarget_report_procplay.json, qa_*_procplay.png
```

Import (when the MH project is free): `ue_anim.py` reads `anim/cellist_body_anim.json`, and the old cellist there (who draws only
instrument and bow) must get the same animation, or her hands and the cello / bow disagree:

```
copy T:\unreal\metahuman\anim\cellist_body_anim.json          T:\unreal\metahuman\anim\cellist_body_anim_capture.json   (keep the captured one)
copy T:\unreal\metahuman\anim\cellist_body_anim_procplay.json T:\unreal\metahuman\anim\cellist_body_anim.json
powershell -ExecutionPolicy Bypass -File tools/unreal/metahuman/mh.ps1 ue_anim.py -Cmd              # -> /Game/MH/cellist/anim/A_cellist_body
copy T:\unreal\src\players\cellist.fbx + cellist.json  T:\unreal\metahuman\src\players\               (the procplay export above)
ue_build.py in the MH project with DT_SRC=T:/unreal/metahuman/src, stages import,sequences (T:\unreal\metahuman\PROGRESS.md, tmp/chain2.sh)
```

A new body animation means **the garments must be re-simulated** with the cloth pipeline (`tools/unreal/metahuman/cloth_sim_all.ps1`;
it reads `anim/cellist_retarget.blend`: point it at `cellist_retarget_procplay.blend`, or copy that over once the cloth agent is done).
Retarget quality on the MetaHuman's own (real-proportion) hand, now that the web hand has anatomical joints: left index / middle /
thumb mean 0.0 / 0.0 / 0.0 mm (p95 0.0, max 0.05; round 1: 10.5 / 6.0 / 15.3 mm), pinky 0.12; right fingertips mean 0.0-0.8 mm —
`anim/cellist_retarget_report_procplay.json` (round 1 kept as `_r1`). `RIGS.metahuman` (src/train/corrector_rigs.js) holds the MetaHuman skeleton for running
the engine natively on her later; that path is not exercised yet.

## Train motion (the web's model, baked; `ue_trainshake.py`)

The same shake as `train.html` (docs/TRAIN.md, "Train motion"). The physics is not reimplemented: the web's
`src/train/trainshake.js` is baked, at the web default parameters and the same speed. `train_speed_mps` is 22 m/s
here, the web default; it was 21 before 10 Dec. The land cards run at that speed too.

```
node tools/train3d/procplay_bake.mjs --post tools/train3d/trainshake_bake_adapter.js --out T:/dt-work/quartet3d/trainshake/bake_players
blender -b --factory-startup -P tools/unreal/blender_procplay_keys.py -- --bake T:/dt-work/quartet3d/trainshake/bake_players --src T:/dt-work/quartet3d/perf_long --out T:/dt-work/quartet3d/trainshake/work
powershell -File tools/unreal/dt.ps1 export -Only players -Work T:/dt-work/quartet3d/trainshake/work -Clip procplay
node tools/train3d/trainshake_bake.mjs            # car body -> T:/dt-work/quartet3d/trainshake/bake/car_body.json + T:/unreal/src/trainshake/
powershell -File tools/unreal/dt.ps1 build ; dt.ps1 shaders ; dt.ps1 render ...
```
(The whole chain: `T:\dt-work\quartet3d\trainshake\unreal_chain.sh`.)

* **Players.** The procedural engine's bake runs the passenger-response post-layer after every frame. The keyed clip
  `<player>_procplay` is the procedural animation with the response on top.
* **Car body.** `trainshake_bake.mjs` runs the model in Node and writes per frame:
  * the car-body displacement and rotation about its centre of mass (web (0, 0.9, 0) = Unreal (0, 0, 90) cm), keys
    0..1700, where key 1700 = key 0 (seamless loop);
  * the seated camera-operator shake of the coach-mounted cameras;
  * the joint crossings, for sound later.
* **Scene** (`ue_trainshake.rig_scene`, called from `ue_scene.build_main`).
  * Attached to the actor `CoachRig` at the centre of mass: the coach meshes (now Movable), the four players, and
    `Cam_Default` / `Cam_Aisle` / `Cam_Close`.
  * They ride with the coach, so the land outside moves past their windows with the true relative motion.
  * `Cam_Window` (outside the coach), the land, the sky, the sun and the look sublevels' lamps stay in the world:
    from the Window camera the coach visibly rocks.
* **Sequences** (`ue_trainshake.key_sequence`):
  * a transform track on `CoachRig` with one key per frame;
  * for a coach-mounted camera, its operator shake (`camShake` 0.3) as relative keys.
* **Switching off:** delete `T:\unreal\src\trainshake\car_body.json` and run `dt.ps1 build -Stages scene,sequences`.
  The MetaHuman project builds from its own src copy (`T:\unreal\metahuman\src`); since 10 Dec (round 4) that copy has
  the same `trainshake\car_body.json` and the same player exports, so it rides the same car body (see "MetaHuman digital
  double"); delete its copy to switch it off there.
* **Parity with the web:** `.work/trainshake/parity.mjs` compares the web model's car body with the keys read back
  from the Unreal sequence, and one player bone with the response layer.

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

## Grafted hands (tools/train3d/hand_graft.py)

The players' hands are CC0 hand meshes grafted at the wrist (docs/TRAIN.md, "New hand meshes"). In Unreal they are a second
material slot of each body (`<person>_body_1`, viola `_body_2`): the body master `M_Body` with the hands' own Albedo / Normal / ORM
(2048 / 2048 / 1024, exported by blender_export_players.py as `<person>_body<i>_*`), their own masks `mask_<person>_hands_m1/_m2`
(prep_textures.py: run `dt.ps1 export -Only textures` after look_masks / hand_graft), no inpainted-albedo override,
`SkinDetailTile` 11 (pores at the body's world size on the hands' own UVs) and `Subsurface` 0.3 (at 1.0 the path tracer shone
through the thin fingers: pale, waxy hands). Cameras `HandsL` / `HandsR` in dt_config.json frame the viola player's left hand and
bow hand at frame 200 (review stills: `dt.ps1 render -Jobs "Warm:HandsL:still" -Quality final|pathtraced`).
Chain (bake with the train motion, keys, export, textures, build with the MetaHuman step, renders):
`bash T:/dt-work/quartet3d/hands_quality/chain_hq.sh` (claim the slot in procplay/PROGRESS.md first).

## Known limits

* Faces have no rig (no blinking, eye lines or lip movement), hair is part of the body mesh (no strands), skirts and
  jacket hems are skinned to the legs, the sheer sleeves are painted texture.
* The land outside is three flat picture layers (main project; the MH project has the 3D land, "The land outside (3D)").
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
| garments | `cloth_sim_all.ps1`, `bl_cloth_fix.py`, `bl_cloth_export.py -- --tag <t> --abc`, `mh.ps1 ue_cloth.py` | Blender cloth sims of the garments (see `cloth/PROGRESS.md` in the work folder) -> Alembic -> geometry caches driven by `SEQ_MH_<player>`. The cache actors must be **running** (`mh_cloth.spawn_actors`): UE 5.8 ignores Sequencer's `TickAtThisTime` on a stopped cache, which froze every garment at Alembic frame 0 in round 2. |
| body correctives | `mh.ps1 ue_body_pp.py -Cmd -Set "MH_BODY_PP=1"`, `bl_corrective_skin.py`, `bl_corrective_bake.py` | The body post-process ABP (RigLogic correctives) stays ON at render time; its per-frame corrective joint motion is measured in the real render (runtime probe) and baked into the cloth-sim rig (`garments_corr.blend`), so the garments are simulated against the body exactly as Unreal renders it. |
| runtime probe | `$env:MH_RT="probe[,mask]"`, `$env:MH_RT_OUT=...`, `$env:MH_RT_HOOK=<repo>/tools/unreal/metahuman/ue_rt_hook.py`, then `mh_render.ps1` | Python hook inside the `-game` Movie Render Queue process (loaded by the project's `Content/Python/init_unreal.py`, copy in `tools/unreal/metahuman/project/`, only when `MH_RT` is set): every bone / cache time of the frames being rendered (`rt_read.py`); `mask` swaps to unlit masks for the skin-visibility metric (`bl_cover_mask.py`, `ue_mask_mats.py`, `rt_mask.py`). |
| watchdog | `ue_watch.py` (used by `mh.ps1` / `mh_render.ps1`: `-Timeout`, `-MaxLogMB`) | Kills the Unreal process tree on a timeout or a log above ~200 MB. |
| hand close-ups | `python hands_targets.py <probe>/rt r4/hands_targets.json`, `mh.ps1 ue_hands_cam.py` | `Cam_HandBow` / `Cam_HandNeck` and `SEQ_<Look>_Hand*` (copies of the Close sequences), keyed per frame on the hand positions from a probe (taken in the coach's rest frame; the cameras ride `CoachRig`). |
| hand contact | `blender -b anim/cellist_retarget.blend -P bl_hand_contact.py -- --json <out>` | Left-hand skin vertices inside the cello mesh (> 2 mm), MetaHuman and source avatar. |
| parity | `mh.ps1 ue_parity.py -Cmd -Set "DT_SRC=T:/unreal/metahuman/src;MH_PARITY_OUT=..."` (also read-only in the main project), `python parity_cmp.py <mh> <main>` | CoachRig keys, the cellist player's bones and the MetaHuman's AnimSequence, compared across the two projects and with the bake files. |

**Round 4 (10 Dec): the procedural animation and the train motion.** Her body animation is the procedural bake with the
train-motion passenger layer (`procplay_bake.mjs --post tools/train3d/trainshake_bake_adapter.js`, the same keyed blend the main
project's players were exported from), retargeted (`--action cellist_procplay --tag procplay`) and deployed as
`anim/cellist_body_anim.json` / `anim/cellist_retarget.blend` (the captured versions kept as `*_capture.*`). The MH src copy gets all
four player exports and `trainshake/car_body.json` from `T:\unreal\src`, then a full `ue_build.py` (import, materials, scene,
sequences: the scene stage spawns `CoachRig`), then `ue_mh_scene.py`, `ue_cloth.py` (scene), `ue_window_cam.py -Set MH_HIDE_PANE=1`,
`ue_hands_cam.py` (chain: `T:\unreal\metahuman\tmp\chain_r4a.sh`). The MetaHuman actor, her garment caches, shoes, hat and the hand
cameras are attached to `CoachRig` (`mh_common.ride_coach`; the hat also follows her head through its attach track); `Cam_Window` stays in
the world. Garments: rebuilt from the procplay retarget (`cloth_sim_all.ps1 -BuildOnly -Retarget ...`), correctives re-probed in the real
render and baked, all four garments re-simulated (`cloth_sim_all.ps1 -Blend garments_corr.blend -GarmentArgs ...`); chains
`tmp/chain_r4b.sh` (probes), `chain_r4c.sh` (bake + sims), `chain_r4d.sh` (post-pass, Alembic, import, metric, renders). Results:
`T:\unreal\metahuman\PROGRESS.md`, sheet `T:\unreal\metahuman\compare\round4_sheet.jpg`. Checks: `rt_follow.py <probe>` (in the real
render: body vs CoachRig <= 0.016 mm, garment caches on the body's transform, cache sync 0.0017 frames, feet fixed in the body frame, so the
static shoes on the rig follow them); `ue_editor_preview.py` (the same in the editor's Sequencer: open any `SEQ_<Look>_<Camera>` and scrub or
play; the garment caches follow to 0.001 frames. Opening `SEQ_MH_cellist` on its own animates her and the garments but not the coach).

**Into the main project** (`DifferentTrains`; replaces the old cellist, who keeps only cello and bow). Close the main project's editor first.
```
mh.ps1 ue_port_deps.py -Cmd                         # in the MH project: dependency closure of her assets -> T:\unreal\metahuman\port\port_packages.json
python tools/unreal/metahuman/port_main.py          # backup (T:\unreal\backup_main_pre_metahuman: Content/DT, .uproject, DefaultEngine.ini), copy the
                                                    # packages under the same /Game/MH paths (346 packages, 3.0 GB; /Game/DT never copied), merge the
                                                    # MetaHuman plugins into DifferentTrains.uproject, geometry-cache streaming ini, Content/Python/init_unreal.py
powershell -File tools/unreal/dt.ps1 build -Stages scene,sequences     # + the MetaHuman step (below)
```
`dt.ps1 build` runs `ue_mh_scene.py` and `ue_cloth.py` (scene) in the main project (`mh.ps1 -Project main`) after every build whose stages
include scene or sequences (or `-Stages metahuman` alone), when the project has `Content/MH/built`; `-NoMetaHuman` skips it. She, her garments,
shoes and hat ride `CoachRig`; `SEQ_MH_cellist` is a subsequence of every `SEQ_<Look>_<Camera>` (Window and `_PT` included). Renders and the
skin metric there: `mh.ps1 ue_mh_queue.py -Cmd -Project main ...` + `mh_render.ps1 -Project main ...`. Whole chain with verification:
`T:\unreal\metahuman\tmp\chain_main_mh.sh` (refuses to start while the main project is open in an editor; claims the build slot).

### The other three players (violin_right, violin_left, viola_right; 10 Dec, round 1)

Same project, same scripts; every script takes the player from `MH_PLAYER` (the cellist stays the default and her files keep their paths).
Identity source: the textured character models themselves (`T:/dt-work/chars/<p>/character[_v2].glb`, made from the character sheets), no
new reference images. Log, numbers and resume commands: `T:\unreal\musician\characters\PROGRESS.md`.

| step | command (all with `-Set "MH_PLAYER=<p>;..."`) | notes |
|---|---|---|
| body | `body/<p>_body.json` -> `mh.ps1 ue_body.py -NoLock`, `bl_measure_mh.py -- <p>` | targets = the procplay source joints x 0.95 (`bl_inspect_source.py`); two passes reach head height within 0.4 cm, arm segments within 2 cm, thigh + shin within 0.5 cm |
| head target | `head_fit.py prep --player <p> --mesh <glb> --tag <p>_a --crop face --zmin 0.86 --portrait-eyes [--drop-proud 6]` | face crop (hair excluded), portrait camera on the eyes of the full-body mesh; `--drop-proud` drops fringe / glasses-frame vertices fused into the mesh |
| face | `mh.ps1 ue_face_conform.py -NoLock -Set "...;MH_VARIANT=B;MH_TARGET=<tag>"` | Mesh to MetaHuman, head only (~70 s) |
| likeness | `bl_compare_views.py ... --ref-out <dir>/ref`, `likeness.py batch` | `--ref-out` renders the textured source model with the same camera / light as the reference set |
| character | `look/<p>_look.json` -> `ue_character.py -Set "...;MH_FROM=MHC_<p>_B"`, `ue_dress_stock.py`, `ue_export_body.py`, `ue_export_face.py` | Epic preset for the texture variant, tone by eye (Meshy textures carry baked light), MetaHuman Core strand grooms (hair, brows, lashes, peach fuzz, stubble); `ue_dress_stock.py` colours them (child instances: melanin, redness, ombre), turns ray-tracing strands on and simulation off, and makes `BP_MHC_<p>_Clothed` for the carriage |
| texture variant | `ue_skin_sweep.py -Set "...;MH_SWEEP=index;MH_U=..;MH_V=..;MH_INDICES=0,2,.."` | synthesized face albedo per variant -> `look/sweep_<p>/` (the variant sets the apparent age) |
| animation | `bl_retarget.py -- <p> --action <p>_procplay --qa`, `face_anim.py --player <p>`, `ue_anim.py -Cmd` | fingertip error 0 mm (IK to the source pads), no reach shortfall |
| garments | `look/<p>_suit.json`, `bl_bench_extract.py`, `cloth_sim_all.ps1 -Player <p>`, `bl_cloth_fix.py`, `bl_cloth_export.py --abc` | `bl_suit_build.py`: suits (jacket + lapels / collar, set-in sleeves, trousers with a crotch seam, shirt front / collar / cuffs, tie, socks, oxfords) or `style: dress` (bodice with wrap-V and collar, 3/4 sleeves, flared skirt, heels); every height from the rig's joints; build 25-35 s, four sims 8-15 min in parallel on the CPU |
| clothed body | `bl_body_mask.py` (suits: retarget blend; dress: garments blend), `ue_body_clothed.py -Set "...;MH_BODY_BPS=BP_MHC_<p>_Clothed;MH_BODY_PP=1"` | suits hide everything but the hands (no skin can show through); the dress hides what its garments cover (rest-pose rays, eroded) and gives the legs sheer tights |
| scene | `ue_mh_scene.py -Set "...;MH_HAT=0;MH_SKIN=clothed;DT_SRC=T:/unreal/metahuman/src"`, `ue_cloth.py` | each MetaHuman rides `CoachRig` at its seat; `SEQ_MH_<p>` is one more sub track of every `SEQ_<Look>_<Camera>` (`ue_seq_subs.py` lists them) |

`mh.ps1 -NoLock` runs a GPU editor step without the shared `gpu.lock` (short asset work while a long render holds the lock); renders always
take the lock. After any `ue_character.py` rebuild: `ue_dress_stock.py` -> `ue_body_clothed.py` -> `ue_mh_scene.py` -> `ue_cloth.py -Set
MH_CLOTH_STEPS=scene` (the build regenerates the blueprint and the baked textures).

Garment sim lessons (in the defaults now): sleeves pinned upper 0.35 / forearm 0.5 / hem rings 1.0 (weaker pins let the sleeve slide over
the bent elbow and stay bunched, as the cellist's did); the sleeve head takes the jacket's armhole weights (no seam gap when the arm
rises); trousers with skin friction 0.8 and tension 18, no instrument collider (with friction 3 the fabric could not slide up the shin
while the knee bent in the rest -> seated transition and the knee tore through); the dress bodice region starts 9 cm below its hem cut
(the open edge contracts during the bridging smoothing).

Results (round 1, details in the work log): likeness of the path-traced studio portraits against renders of the source model (SFace
y0/30/60/90; landmark RMS % IOD y0/30): violin_right 0.21/0.30/0.25/0.31, 1.6/2.4; violin_left 0.19/0.09/0.09/0.41, 1.3/2.9 (profile line
1.0 %); viola_right 0.38/0.42/0.37/0.61, 2.0/2.6 (cellist final: 0.23/0.39/0.31, 2.65/4.18). Garments, deepest cloth inside the posed skin
over the take (sampled every 50 frames): jackets / bodice / trousers / skirt 1.9-3.0 mm; sleeves 7-21 mm in the inner elbow crease of the
bent arms (body hidden there or in the fold). Pitfalls: a groom component without a binding asset stays in the reference pose in animated
renders (hair floating at standing height; first builds left the bindings unassigned, `ue_dress_stock.py` now assigns them,
`ue_groom_check.py` lists them); removing a groom from the look file keeps its earlier selection (`"clear_slots": ["Beard", "Mustache"]`).
Head accessories go through the hat pipeline (`bl_glasses.py` -> `<p>_hat_ue.fbx`, `ue_accessory.py`, `ue_mh_scene.py -Set MH_HAT=1`).
Round 2 accessories (several rigid meshes per player, each on its own bone): `bl_accessory.py -- <p> necklace|earrings|headband|watch_l`
models them in the reference pose of the assembled meshes (`body/<p>_built_face.fbx` + `_built_body.fbx`; the body mesh stops at the
neck seam) and takes the dominant skin bone under the piece as its socket. viola_right: 50 x 8 mm pearls on a 0.40 m strand dropped
around the neck by position-based dynamics (rests on the neck base / collarbones; socket spine_04, weight 0.90), pearl drop earrings on
the lobes (Face/head), thin padded headband 1.6 x 0.5 cm, 0.9 / 0.6 cm off the scalp for the groom (Face/head); violin_right gold
bracelet watch and violin_left steel / leather watch on the left wrist (socket lowerarm_twist_01_l, weight 0.77-0.79).
`mh.ps1 ue_acc.py -NoLock -Set "MH_PLAYER=<p>"` imports them (per-slot materials, clear-coat pearls), measures the socket-relative
transform (`<work>/acc/<p>/acc_ue.json`) and attaches them in `SEQ_MH_<p>`; after that `ue_mh_scene.py` and `ue_studio.py` re-spawn
and re-attach them by themselves (`mh_dress.spawn_acc`, `attach_acc_in_sequence`; `MH_ACC=0` turns them off). violin_left's suit is a
herringbone tweed: `cloth_tweed_tex.py` textures + `"pattern": "tweed"` in `look/violin_left_cloth_look.json` (mean albedo (0.098,
0.083, 0.070) from sheet02; round 1's (0.040, 0.028, 0.020) read black in the carriage).
Port to the main project: `ue_port_deps.py` (all built players) + `port_main.py` + `dt.ps1 build` (MetaHuman step loops over the ported
players) - prepared, not run yet.

### Characters round 2 (10 Dec): cellist arms, younger skin, grooms, accessories

Log and resume commands: `T:\unreal\musician\characters\PROGRESS.md` (round 2 section) and the sub-logs `hair_r2.md`, `acc_r2.md`,
`cloth_r2.md` in the same folder. Sheets: `T:\unreal\musician\characters\compare\<p>_sheet_r2*.jpg` (`ba_sheet.py`: source model, round 1,
round 2 at y 0/30/60/90).

**Cellist arms.** Creator "Upper / Lower Arm Length" are not joint lengths: on all four bodies the joint length is ~0.83 x (upper) and
~0.98 x (lower) the constraint, and the solve warm-starts, so the same constraints give different joints depending on the state they are
solved from (34.9 / 23.9 give 30.1 / 23.9 cm from a long-arm state, 27.5 / 23.7 from her round-1 body). Her new body was iterated on a copy
(`MHC_cellist_E`, `ue_body.py -Set "MH_PLAYER=cellist;MH_VARIANT=E"` + `bl_measure_mh.py -- cellist_E`, six passes): joint upper / fore arm
30.1 / 23.9 cm (round 1 24.0 / 22.7; target 0.204 / 0.160 x 148.5 cm), every other joint within 0.3 cm; exports
`body/cellist_E_mh_body.fbx` / `_mh_head.fbx` (for `[motion]`'s `bl_rig_extract.py` / `bl_skin_extract.py`). The final `MHC_cellist` is a copy
of `MHC_cellist_E`: `ue_character.py -Set "MH_PLAYER=cellist;MH_FROM=MHC_cellist_E;MH_STEPS=dup,rig,textures,assemble"` - never the
`body` step on her. Procplay retarget onto it (`bl_retarget.py -- cellist --mh cellist_E --action cellist_procplay --tag procplayE`):
bow-arm reach shortfall 3.3 mm mean / 43.6 mm max (433 frames) -> 0, left-hand finger curl added -14 -> -1.4 deg; `ue_anim.py -Set
MH_ANIM_JSON=<work>/anim/cellist_body_anim_procplayE.json` loads it without replacing `anim/cellist_body_anim.json`.

**Younger faces.** Rendered with the source model's own albedo, the conformed heads read as young as the sources; the 20-30 extra years
were in Epic's synthesized maps: the 8K head normal carries nasolabial folds, forehead / glabella lines, crow's feet, eye bags and jowl
lines, and the base colour darkens the same creases.
```
mh.ps1 ue_export_tex.py -NoLock -Set MH_PLAYER=<p>                         # Epic's maps of the assembled character -> skin/<p>_T_Head_*.png
blender -b --factory-startup -P bl_bake_albedo.py -- body/<p>_B_mh_head.fbx <glb> head/<tag>_xform.json body/<p>_B_mh_head.fbx skin/<p>_src --res 2048   # (only its _pos.npy is used)
blender -b --factory-startup -P bl_src_albedo.py -- skin/<p>_src_pos.npy <glb> head/<tag>_xform.json skin/<p> --res 2048 --icp 40
python skin_young.py --player <p> --source 0.7 --qa                        # -> skin/<p>_head_normal.png, _head_albedo.png, _young_qa.jpg
mh.ps1 ue_skin_apply.py -Cmd -Set MH_PLAYER=<p>                            # 'Normal Baked VT' + 'Basecolor Baked VT' on the face materials
```
`skin_young.py` splits each map into bands: the low band (face forms, regional tone) and the high band (pores, fine texture) stay Epic's;
the middle band (3-160 px at 8K: wrinkles, folds, bags) is multiplied by 0.2 (normal) / 0.5 (base colour) inside a face + neck UV mask
(ears, nostrils, lips and the lash line keep it). `--source` replaces the base colour's middle band, between the brows and the chin, by the
source model's (brows, lids, lips, freckles, stubble shadow) where its skin was found within 3-6 mm and looks like skin (hair, glasses,
clothing rejected by colour distance). `bl_src_albedo.py` looks the source colour up per texel (nearest surface, as `bl_compare_views.py`
does per vertex) after a translation-only ICP: the head-fit xforms put the models 4-5 cm off the conformed heads now that the reference
head they were fitted to has been overwritten (violin_right 31 / 40 / 2 mm, face distance 0.6 mm median after it). The ray bake of
`bl_bake_albedo.py` missed half the face on these rigged models (it now bakes the rest mesh and skips untextured parts). Re-run the five
steps after every `ue_character.py` build (the build regenerates the baked materials).

**Grooms, accessories, garments** (sub-agents, details in their logs): violin_right wears a custom strand groom (`hair_quiff.py`: faded
sides + curly top, 113,500 strands, `look/violin_right_hair_look.json`, applied by `ue_dress_stock.py`); viola_right's hair colour moved
from auburn to neutral light-medium brown with lighter ends (`look/viola_right_look.json` `groom_mi`); accessories (pearl necklace and
earrings, headband, watch) in `acc_r2.md`; garments on the `[motion]` bakes in the next section.

### Characters round 3 (10 Dec): likeness pass

Log: `T:\unreal\musician\characters\PROGRESS.md` (round 3). Sheets `compare\<p>_sheet_r3*.jpg` (source model, round 2, round 3 at
y 0/30/60/90), cellist `compare\cellist_sheet_r3.jpg` (sheet 05 crops over the body-E portrait).

**What made violin_left "not him".** Landmarks of his round-2 portrait were already within 1.3 % of the inter-ocular distance of the
source (oval 2.2 %); the identity score (SFace) was 0.19-0.25. The difference was appearance: Epic's orange base tone, the aged middle band,
a light brow patch under thin groom brows, no stubble shadow, red-black hair. Three fixes in `skin_young.py` (all off by default):
```
python skin_young.py --player <p> --k 0.1 --k-albedo 0.4 --source 1.0 --src-dark 0.8 --source-tone 1.0 --tone-resid 0.35 [--brows 1.0] --qa
```
* `--source-tone`: the source's skin tone. One log-colour offset for the whole head (source cheek median minus Epic cheek median; hue in
  full, brightness x `--tone-lum` 0.3 because the Meshy texture carries baked flat light about 2x an albedo) plus 0.35 of the remaining
  regional low band inside the face window; the same offset is written to `<p>_body_albedo.png`, so hands and neck match the face. Cheek
  Lab: violin_left 62/21/17 -> 71/13/18 (the approved cellist: 72/14/19), violin_right 66/21/14 -> 73/15/15, viola_right 66/20/16 -> 73/16/20.
* `--brows`: the source's painted brows (dark texels of the brow band of the UV, specks dropped) over Epic's light brow patch, mapped into
  the new tone. Only where the source shows its brows (not viola_right: her fringe covers them).
* Fixed: the base colour is read BGR and the source layer was read RGB, so round 2's source middle band had red and blue swapped.

**Face shape through the Creator landmarks** (`face_tweak.py` -> `ue_face_lm.py -Set "MH_PLAYER=<p>;MH_BODY=0;MH_LM_APPLY=<deltas>"`, then
`ue_character.py MH_STEPS=rig,textures,assemble` and the usual dress / skin / scene steps): the Creator keeps the face on its identity
manifold, so the mesh moves much less than asked. violin_left `--jaw -0.35` then `-0.6` (wider lower cheeks and jaw) moved the head by
p99 2.6 mm / max 4.9 mm; violin_right `--jaw -0.25` by max 1.7 mm (not rebuilt). viola_right `--jaw 0.45 --eye 0.06` (slimmer lower face).
Heads after a landmark commit export unwelded (186k vertices instead of 34.6k).

**Hair and accessories.** violin_right quiff: taller top, no back drop (`hair_params.STYLES['violin_right']`, v7b: top +1.1 cm over v5);
Unreal flattens the curly top more than the Blender QA shows, so judge it in the studio portraits. violin_left hair 0.86/0.20 rendered
red-black -> 0.80/0.08. viola_right headband: `bl_accessory.py -- viola_right headband --lift-top 0.0065 --lift-side 0.005 --band-w 0.02
--band-t 0.0045 --band-tilt -28 --band-end 90 --band-back 0.07` (new `--band-back`: plane origin behind the eyes, default 0.085): the band
starts just behind the fringe and ends above / behind the ears. At 9 / 6 mm lift (round 2) it stood off the groom; at 3.5 / 3 mm the hair
buried it.

**Results** (SFace of the path-traced studio portraits vs the source renders, y 0/30/60/90; 0.363 = same-identity threshold of the
metric), round 2 -> round 3: violin_left 0.25/0.22/0.21/0.49 -> 0.43/0.38/0.34/0.50; violin_right 0.30/0.43/0.34/0.40 -> 0.30/0.41/0.35/0.45;
viola_right 0.37/0.45/0.39/0.65 -> 0.43/0.47/0.40/0.63. Landmark RMS stays 1.3-1.6 % IOD front, 2.4-2.7 % at 30 deg. The cellist on body E is
unchanged against sheet 05. Carriage: path-traced stills `T:\unreal\musician\characters\renders\r3_all\`, Lumen clips (Warm Default / Aisle,
frames 150-449, hair bound, accessories) `renders\r3_clip\Warm_<camera>_r3.mp4`; all four ported to the main project (`port_main.py`,
`dt.ps1 build -Stages metahuman`).

Open: violin_left's hair parts and bares the temples where the source fringe covers the forehead (no stock groom fits; a custom groom like
violin_right's is the next step); viola_right's lower face is still heavier than the source and her long groom stands off behind the shoulder in
the seated pose (no strand simulation); an orange ring with a gold rim shows on viola_right's bodice in the carriage stills since the
accessories (acc1 and round 3, not round 1b), probably the necklace where it comes through the neckline; the cellist's garment caches are
still the old-arm sims (her sheer sleeve tears on the body-E arms).

### Characters round 4 (11 Dec): fringe groom, hair simulation, the orange ring, cellist throat, instrument push-out

Log: `T:\unreal\musician\characters\PROGRESS.md` (round 4), helper log `characters\hair_r4.md`. Sheets `compare\<p>_sheet_r4*.jpg`
(source / round 3 / round 4), `compare\cellist_throat_r4.jpg`, `compare\viola_right_ring_r4.jpg`.

**violin_left custom groom** (`hair_fringe.py`, straight-hair generator next to the curly `hair_quiff.py`; `hair_params.STYLES['violin_left']`):
a curtain fringe from a part 1 cm left of centre, tips 2-2.5 cm above the brows in the middle and at the brow line at the temples, temples
and sideburns covered down to mid-ear, back full to the nape; 101.5k strands x 18 points, groups top/sides/back, fringe, strays; grown inside the
source model's hair shell. Same pipeline as violin_right's (`bl_hair_dump` with the ICP fix -> generator -> `bl_hair_render --source` -> `hair_export`
-> `ue_dress_stock.py MH_REIMPORT=1`). Judge it in Unreal: the first version looked right in Blender but showed a bald band in front of the ears
(the QA head carried the source's painted hair; `HAIR_QA_PLAINSKIN=1` in `bl_hair_scene.py` now renders a plain skin). Colour: melanin 0.70
rendered chestnut -> 0.78, redness 0, Desat 0.3.

**viola_right long hair: strand simulation** (`ue_dress_stock.py`, look json `"hair_sim"`): Niagara strands on the long-hair group only (group 1 of
Hair_L_StraightBangs; group 0 is the bangs - simulating it dropped them into the glasses), generated guides (density 0.1), gravity preloading
0.3 (0.85 keeps the groomed shape in the head frame: the tilted head kept the wing behind the shoulder), collisions with the body physics asset.
The hair now hangs onto the shoulders and back in the carriage (`renders\r4_hairsim2_clip`). Render warm-up 64-120 frames (`MH_WARMUP`).

**The orange ring on viola_right's bodice** was neither the necklace nor the dress button: path-traced A/B stills show it gone in the current
DT_Main with the necklace shown or hidden. It was a stray part of the OLD procplay viola model (its instrument slots stayed visible under the
MetaHuman); [integration]'s props stage hides the old players. In the main project, which still uses those models for the instruments, it can
show until the main project gets the engine props. Tools from the search: `ue_probe_acc.py` (accessory / bone / camera positions with the sequence
scrubbed; note: in the editor the Face component's sockets stay in the reference pose), `ue_actor_vis.py` (hide / show actors for A/B renders).
The dress button is matte now (`mh_cloth.py` takes a per-player `"button"` block from the cloth look).

**Cellist throat patch**: the composed head albedo had a fallback region at the bottom of the head UV, lighter than the projected neck, with a dark
edge. `skin_seam_fix.py --player cellist` re-grades its low band to the neck colour around it, drops the middle band inside, damps the old mask
edge and fades out towards the rows that meet the body map; then `ue_skin_apply.py`.

**Face shape: the landmark route is exhausted.** Round-4 landmark changes (`face_tweak.py --move "ids=out,fwd,up"`, generic symmetric moves;
viola_right slimmer jowls / chin / jaw line, lifted mouth corners; violin_right fuller cheeks) moved the heads by p99 1.0 mm / max 1.5-2.3 mm for
3-6 mm asked. Direct vertex edits past the identity model were tried on a duplicate character: `face_evaluation_settings` (GlobalDelta,
HighFrequencyDelta) is read-only from Python, and `fit_state_to_target_vertices` (high-frequency delta on, no alignment; `ue_face_fitverts.py` +
`face_sculpt.py`, landmark-anchored Gaussian sculpt) returns False without a message for the 33,845 render vertices of the exported head -
it most likely wants the head in the DNA vertex order (and eye / teeth arrays). Next lead: export the face DNA, move its neutral vertices with
DNACalib and `import_from_face_dna`.

**Identity push** (accents, `skin_young.py --tone-resid 0.5-0.7`, violin_right source brows `--brows 1.0 --brow-l 62`, violin_left hazel iris and
1.8 mm narrower nostrils). A stronger regional source tone (0.7) made violin_left red and lined: keep 0.35 for him.

**Instrument push-out in `bl_cloth_fix.py`** (for [integration]'s garment re-sims on the engine bake): cloth vertices inside the keyed
`<player>_instrument` leave it towards the body (ray to the nearest skin point, nearest-face push as fallback; the never-worse revert judges skin
and instrument together). Cellist skirt into the cello: vertices > 2 mm 133 -> 11 per frame (where the cello presses the skirt onto the knee
there is no room), bodice 6.2 -> 2.8 mm. Simulated garments only; skinned collars / lapels are not covered.

**Results** (SFace of path-traced studio portraits vs the source renders, y 0/30/60/90, threshold 0.363), round 3 -> round 4:
violin_right 0.30/0.41/0.35/0.45 -> 0.33/0.45/0.38/0.48; viola_right 0.43/0.47/0.40/0.63 -> 0.42/0.47/0.42/0.61; violin_left
0.43/0.38/0.34/0.50 -> 0.39/0.39/0.36/0.42 (vl11, new fringe; the stock groom's open forehead scored higher in profile).

**Coexistence with [integration]**: `ue_mh_scene.py` re-creates SEQ_MH_<p>; after a character rebuild re-run [integration]'s
`tools/musician/perf/ue_perf_scene.py` props + check for that player. The main-project port excludes the anims
(`port_main.py --exclude "/Game/MH/*/anim/*"`): the MH project's A_<p>_body are the engine bake, the main project keeps procplay.
Re-port done 11 Dec 02:50 (8/8 scene + garment steps OK, `compare\main_port_r4.jpg`). Open there: viola_right's simulated hair renders as a
horizontal smear in the main project's path-traced still (dt.ps1 render has no simulation warm-up like `mh_render`'s 64-120 frames: add
warm-up there or switch the simulation off in the main project); the cellist's sheer sleeve is still the old-arm cache.

### Characters round 5 (10 Dec): face shape through the DNA, violin_left groom, viola lips

Log: `T:\unreal\musician\characters\PROGRESS.md` (round 5), helper log `characters\hair_r5.md`. Sheets `compare\<p>_sheet_r5.jpg`
(source / round 4 / round 5), review strips `compare\<p>\*_review*.jpg`, DNA QA `T:\unreal\metahuman\dna\<p>\qa\`.

**Why the DNA**: the Creator keeps the face on its identity model (round 4: 1-2 mm moved of 3-6 mm asked). A face DNA imported as a whole rig
is used as it is: mesh, joints, skin weights and blend shapes come from the file and are not refitted.

**Tools.** Epic's public `dna` / `dnacalib` Python modules (MetaHuman-DNA-Calibration 1.3.1) read DNA 2.1 only. UE 5.8 writes a chunked
layout, generation 2 version 5 (head) / 8 (body): `"DNA"`, u16 generation, u16 version, u32 section count, then per section tag[4], u16, u16,
u32 offset, u32 size (big-endian). The sections are desc, defn, bhvr, geom, mlbh, rbfb, rbfe, jbmd and twsw (the body adds mlbe and dsce). Inside
a section an array is a u32 count followed by its values, and a vec3 array is xs, ys, zs back to back.
- `dna25.py` finds the position arrays by that signature and patches them in place; every other byte stays the same. It finds 50 meshes
  (head, teeth, saliva, eyes, eyeshell, lashes, eyeEdge, cartilage, all LODs) and, in defn, the 870 joints (translations, rotations,
  hierarchy, names).
- Frames: Blender = (x, -z, y) x 0.01 of the DNA, Unreal = (x, z, y). Joint rotations are Euler xyz in Maya order (checked: the eye joints sit
  at the centres of the eye meshes).
- `ue_dna.py` export calls `MetaHumanCharacterExportBlueprintLibrary.export_dna` and writes `<work>\dna\<pv>\MHC_<pv>_Head|Body.dna`.
- `ue_dna.py` import calls `import_from_face_dna` with `import_whole_rig=True` and alignment NONE, then saves at once. Then build with
  `ue_character.py MH_STEPS=assemble` (or `look,assemble`). Never run `rig` after this: auto-rigging would replace the imported rig.
- **Memory**: the import needs more than 15 GB of commit, and this machine has only about 16-18 GB of commit headroom (64 GB RAM, a small
  pagefile on the full C:). In the GPU editor the import ran out of memory. It works in the `-NoGpu` editor (`-nullrhi`), but there
  `commit_face_state` / geometry export afterwards crash, so they only run with `MH_DNA_POST=1`.

**Edit** (`dna_face_edit.py`).
- (a) Residual to the source head. The stored head targets sit about 2 cm off the current heads, so they are re-aligned first by an ICP on
  the upper face. After that, the heads already match the Meshy geometry to 1.8 mm on average. The "heavier, older" look comes from the
  model's painted shading, and following the Meshy jaw-to-neck geometry would make the jaw *less* defined, so this mode is unused
  (`--gain 0`).
- (b) Sculpt ops on the Creator's 79 landmarks (same format as `face_sculpt.py`: vector moves with a Gaussian falloff, each side moved
  separately). The neck seam is pinned (fade 2-5 cm above the lowest ring, so the body DNA's neck still matches), and so is the back of the
  head. Every mesh and LOD and every joint get the displacement interpolated from the LOD0 head (joints are rebuilt in world space and
  written back as local translations). Blend-shape deltas are left unchanged.
- Ops files are in `T:\unreal\metahuman\dna\ops\`. Clay before/after previews: `bl_dna_preview.py`.

**Checked on a duplicate first** (MHC_viola_right_D, 6.2 mm max): the import succeeded, the build ran, and the re-exported DNA equals the edited
one to 0.000 mm. No seam or tear showed at the neck. The duplicate (and round 4's `_T`) was deleted afterwards (`ue_del.py`). The real characters
keep a backup `MHC_<p>_preDNA`.

**Applied**:
- viola_right: jowls, jaw line, jaw angle and chin sides in, under-chin up, throat back, fuller lips, lifted cheek apples (`viola_right_d2`
  x 1.25, max 8.2 mm), then +1.7 mm of lips with lip accents 0.62/0.58/0.48.
- violin_right: fuller cheeks and jowls, a less square jaw angle, a shorter and softer chin, fuller lips (max 3.4 mm).
- violin_left: jaw angle, lower cheeks, jowls and cheek sides in, a longer chin (2.6 mm, then +3.2 mm).
- The scenes and garments were not touched: [integration]'s carriage_r4 is in SEQ_MH_*, and the sequences reference BP_MHC_<p>_Clothed by path.

**violin_left groom** (helper; `hair_fringe.py` options `LOCK_ROUND` and the curtain growth step):
- v24 looked right in Blender, but in Unreal it read as dagger-shaped locks with bare, shaved-looking temples.
- v30 has broad locks with soft rounded ends and a narrow V at the centre-left part. The temples are covered, the sideburn reaches mid-ear,
  the sides are fuller, and the hair touches the upper ear rim.
- Its look values (melanin 0.70, redness 0.05) rendered auburn under path tracing, and 0.74 / 0.02 / Desat 0.25 was still red. 0.76 / 0
  / Desat 0.5 gives a neutral dark brown like the source's.

**Results** (SFace of path-traced studio portraits vs the source, y 0/30/60/90, threshold 0.363), round 4 -> round 5:
violin_right 0.327/0.446/0.382/0.481 -> 0.353/0.449/0.467/0.508; viola_right 0.422/0.466/0.418/0.614 -> 0.415/0.496/0.425/0.633;
violin_left 0.394/0.388/0.355/0.419 -> 0.355/0.385/0.373/0.414.
Two of the three (violin_right and viola_right) gained at most angles; violin_left's front fell slightly, as his face still reads wider and
shorter and his brows heavier than the source's.

**Milestone.** Carriage stills (Warm Default / Aisle / Close at frame 200, path traced) are in `renders\r5_all` (`compare\carriage_r5_all.jpg`).
Frame 660 and the Lumen windows 170-230 and 600-690 crash in `GeometryCache.dll` (an index assert from the garment caches); 1300-1360 renders.
The main project was re-ported (`port_main.py --exclude` anim, `_T`, `_D` and `*preDNA*`; 8/8 scene and garment steps OK). violin_left's final
hair colour came after the port and reaches the main project with the next port.

**Open**:
- violin_left: face still wider and shorter than the source; the brows are arched and heavy; no stubble.
- violin_right: front 0.353, just under the threshold; a pale band under the hairline in his skin map (already there in round 4).
- Face expressions on the edited faces are not checked on a camera that frames the violins (the Close camera is focused on the cellist).
- The GeometryCache crash.
- viola_right's simulated hair smears in the main project's still.
- Further DNA edits are cheap: re-export, `dna_face_edit.py edit` (incremental on the current DNA), import, assemble.

### Garments on the [motion] engine's bakes (one command; 10 Dec, characters round 2)

One command re-simulates a player's garments on a bake of `tools/musician/bake.mjs` (anim JSON on the MetaHuman skeleton, 30 fps, no
retarget) and writes everything into a variant folder, so the deployed garments are never touched:

```
powershell -ExecutionPolicy Bypass -File tools/unreal/metahuman/cloth_sim_all.ps1 -Player violin_right -Bake latest [-Tag _s1] [-Import]
```

`-Bake latest | <bake name> | <folder>` (latest = `T:\unreal\musician\motion\bake\LATEST.txt`); the anim JSON is the bake's
`<name>_anim.json` whose `"player"` is `-Player`. Stages: `bl_motion_anim.py` (anim JSON -> action on `mh_<p>` in a copy of
`anim/<p>_retarget.blend` = `anim/<p>_motion_<bake>.blend`; instrument and bow are the instrument agent's built meshes, keyed per frame
from the bake) -> build -> four sims (waits) -> `bl_cloth_fix.py` (tag `<Tag>f`) -> `bl_cloth_export.py --check 50 --qa <3 frames> --abc`
-> with `-Import` `ue_cloth.py` (steps import, materials; 7-9 min) into `/Game/MH/<p>/cloth_<bake>/` (the script claims and releases the MH
project in `T:\unreal\musician\PROGRESS.md` as `[characters-cloth]` and waits while another agent holds a claim; it does not touch the
carriage scene, whose body still plays the procplay retarget). Work folder `T:\unreal\metahuman\cloth\motion\<p>_<bake>\` (env
`MH_CLOTH_DIR`; work, cache, logs, qa, abc; chain log `logs\chain<tag>.log`); the take length comes from `work\take.json` (bakes: cello
1926, violin 2191 frames; the procplay take 1700). `-Body <fbx>|none`: the cellist defaults to the longer-armed `cellist_E_mh_body.fbx`
and her round-3/4 sim settings. `-Frames N`: the first N frames only (a 150-frame test runs in 4 min). `-Out <folder>` runs the same
chain (`-Post`) on the deployed retarget scene in another folder. Run it detached (`Start-Process powershell -ArgumentList ...`).

Bones come from the bake's `<name>_qa.json` `"blender"` block when present (pose bases of 111 bones incl. the half / twist helpers), else
from the anim JSON's local rotations (translations only for the pelvis, so a body with other bone lengths keeps its own); both paths
reproduce the bake's own `checks` joint positions to 0.001 cm on violin_right, and the instrument / bow placements of the two paths agree
exactly.

Garment fixes (round 2; `bl_suit_build.py`, `bl_cloth_sim.py`, `bl_cloth_fix.py`), measured with `bl_cloth_export.py --check 50` (deepest
cloth vertex inside the posed skin over the take, frames > 2 mm of 34) on the procplay take, round 1 -> round 2:

| garment | violin_left | viola_right |
|---|---|---|
| string-arm (left) sleeve | 21.4 mm (30) -> 0.0 (0) | 15.0 (32) -> 0.0 (0) |
| bow-arm sleeve | 8.1 (17) -> 1.5 (0) | 15.2 (3) -> 0.7 (0) |
| jacket / bodice | 2.1 (1) -> 1.8 (0) | 2.7 (7) -> 2.0 (0) |
| trousers / skirt | 1.9 (0) -> 0.0 (0) | 2.5 (1) -> 0.0 (0) |
| bodice outside the skirt below its top | - | every frame, 420 vertices mean, up to 7.7 mm -> 2 of 34 frames, 0.2 vertices mean |

* Inner elbow: the sleeve goal is the linear-blend-skinned sleeve, which collapses into the crease of a bent elbow, and the 0.35 / 0.5 pins
  pulled the cloth into it. `elbow_flex()` finds the side each elbow folds to (forearm at the most bent sampled frame, carried into the
  upper arm's rest frame); there, within 9 cm of the elbow, the goal fades to 0.04 (`s_elbow_band`, `s_elbow_goal`).
* Post-pass: the deepest sleeve vertices sat 1-3 cm from the elbow joint, crushed into the crease where the nearest-face sign is ambiguous
  (two skin surfaces overlap). `bl_cloth_fix.py` now pushes vertices out of a core capsule around the upper arm and forearm near the elbow
  (0.8 x the rest skin radius, about 2.8 cm), repeats the skin push 3x, spreads the push over 3 neighbour rings, pushes 5 cm deep (6 cm
  for skirts / bodice; armpit vertices of a lowered bow arm were 3.3-3.7 cm deep in the raw sims) and gives every vertex back the better of
  the simulated and the pushed position (it never ends deeper than the sim had it).
* Skirt (dress): the skirt now collides with the bodice (`c_jacket`); its waistband sits outside the bodice (band ease = bodice waist ease +
  `d_band_gap` 6 mm; with 8 mm under a 10 mm bodice the bodice showed through the top 3 cm of the skirt in every frame); the waistband ring
  is pinned 1 cm deeper and the pin fades to the hip value over `d_band_fade` 8 cm instead of in one row. What was left of the jagged
  streaks under the waistband were the skirt's own folds intersecting in the seated hip crease: the skirt sim now has self collision
  (+7 % time; side by side `T:\unreal\musician\characters\cloth_r2\skirt_r1_p2_selftest.jpg`: round 1 / without / with).

On the bake (violin_right, musicians_r4, 2191 frames; sims 40 min under a 16-sim CPU load, otherwise ~20): sleeves 1.8 / 0.0 mm, jacket
1.2, trousers 1.7 (0 frames > 2 mm). Still open there: the lapels (skinned, not simulated) sink up to 25 mm into the raised left shoulder of
the violin hold, the shirt V shows through the jacket on the left chest, and the shirt collar meets the violin (19.5 mm), which rests on it.
Results and resume commands: `T:\unreal\musician\characters\cloth_r2.md`.

## The land outside (3D; MH project DT_Main, [landscape] round 1, 10 Dec)

The picture cards are replaced by a real landscape that streams past the windows: 1940s American farmland along a double-track
main line. Scripts `tools/unreal/land/`, work files `T:\unreal\musician\landscape\` (plan, downloads, FBX, renders, logs, backups).

**How it moves.** The coach stays at the origin (its train-motion rig `CoachRig` is unchanged); the land is attached to one actor,
`Land_Rig`, in its own always-loaded sublevel `/Game/Land/Maps/DT_Land`, and every `SEQ_*` carries a transform track on it from
x = +623.97 m (frame 0) to -623.97 m (frame 1700), linear: exactly the travel of the old cards (22 m/s, 1700 frames at 29.97 fps).
All parallax and motion blur are therefore real (each object at its true distance; Movie Render Queue's temporal samples give the
shutter). The land abeam the coach at clip time t is local x = -624 + 22 t. Nothing repeats: the strip is 2.9 km of unique detail
(±1450 m), mid terrain to ±2.6 km, far terrain to ±14 km. Cameras, coach, people, garments and the train-motion keys are untouched.

**What is in it** (`land_plan.py`, deterministic, seed 1940; local metres, Unreal axes, coach floor z = 0, rail top -1.22 m):
* the track bed: our track under the coach and the neighbouring track 4 m towards the quartet's windows (sleepers every 0.55 m,
  115 lb rail profile, ballast, shoulders, cess, 1:2 embankment slopes, ditch); the coach's underframe and bogies on the rails
  (`Coach_U_coach_under`, in the world, not on the rig);
* a telegraph line on the quartet's side at 10.6 m: 130 wooden poles every ~40 m with three cross-arms and glass insulators, 26
  sagging wires per span (4 mm, parabolic sag 0.22-0.28 m); right-of-way fences with barbed wire at 16.5 m / -12 m;
* fields from a field map (`fieldmap.png`, 1 m/texel over 4 x 4 km): pasture, standing wheat, stubble with rows of wheat shocks,
  ploughed land, hay / young crop, farm yards and roads, woods; crop rows and furrows in the field direction, worn margins;
* vegetation (Poly Haven, CC0, Nanite instanced meshes): ~6500 broadleaf trees (`tree_small_02`), ~3400 `island_tree_01`, ~3000
  firs (`fir_tree_01`, windbreaks behind the farms, among the woods), tree clumps on hedgerows and in pastures, ~117 000 clumps of
  standing wheat near the line (dry grass `grass_medium_02` tinted gold), ~23 000 grass and ~2700 nettle clumps on the verges, shrubs;
* landmarks timed to the recording (accents every 4 s from 22 to 38 s, calm 40-51 s): level crossing with crossbucks 8.5 s, farm
  (red gambrel barn, white house, silo, windpump, shed, firs) 14.5 s, country station 24 s (platform, depot, water tower, grain
  elevator, lamps, semaphores), village with a white church steeple on a rise 34 s (420 m out), river and a through-plate-girder
  bridge 44.5 s (a girder between the tracks passes right below the quartet's windows), second farm 53 s; a farm on the aisle side
  at 3 s for the Window camera; 14 more farms in the distance; hills rising to ~210 m at 4 km, ridges at 5-9 km.

**Free assets.** Everything is Poly Haven (polyhaven.com), licence CC0 (public domain): models `tree_small_02`, `island_tree_01`,
`fir_tree_01`, `grass_medium_01`, `grass_medium_02`, `nettle_plant`, `shrub_04`, `dead_tree_trunk_02`; textures `leafy_grass`,
`sparse_grass`, `farm_soil`, `dry_ground_01`, `grass_path_2`, `gravel_road`, `rocky_gravel`, `rough_wood`,
`distressed_painted_planks`, `roof_slates_02`, `rusty_corrugated_iron`, `large_red_bricks`, `rusty_painted_metal`,
`concrete_floor_worn_001` (list with sources: `T:\unreal\musician\landscape\dl\LICENSES.json`). No Fab / Megascans content (not
reachable headless from this machine); buildings, poles, wires, fences, track, bridge, platform are built procedurally in Blender.

```
python tools/unreal/land/ph_fetch.py                                   # downloads (land_assets.json) -> T:/unreal/musician/landscape/dl
blender -b --factory-startup -P tools/unreal/land/bl_land_assets.py    # models -> one FBX per variant (fbx/veg, veg_manifest.json)
bash tools/unreal/land/land_chain.sh lab|mh [stages] ["<jobs>"]        # land_plan.py -> bl_land_build.py -> land_install.py [-> quick render]
bash tools/unreal/land/land_mh.sh [stages] ["<check jobs>"]            # the same into DifferentTrains_MH with the slot claim, backup and DONE
bash tools/unreal/land/land_render.sh "Warm:Default:700-760,..." review 960x540 lab|mh   # quick renders (empty start map), sheet + mp4
```
`land_install.py` stages: `textures`, `meshes` (Nanite; wires, fence wire and water not), `materials`, `level` (DT_Land rebuilt from the
plan; the old `Ext_*` cards and `Ground` of the look sublevels hidden, not deleted: `land_toggle.py -Set LAND_MODE=cards|land` switches
back and forth), `sequences` (the land track and the look's MPC keys in every `SEQ_*`). **After any `dt.ps1 build -Stages sequences` (or
another script that rebuilds the master sequences) rerun `land_mh.sh sequences`**: the rebuilt sequences have no land track, so the land
would stand still. A rebuild of the look sublevels (`ue_scene.py`) brings the cards back: rerun `land_mh.sh level`.

**Materials.** `M_LandTerrain` (one HLSL custom node: field map type -> texture set, per-field variation, rows / furrows faded with
distance, margins; the railway's ballast / cess / damp ditch / verge from the terrain's vertex colours; UVs from the local position so
the textures travel with the land; world-space normal), `M_LandPBR` (box-projected UVs in metres, tint / desaturation for the painted
siding), `M_LandFoliage` (masked two-sided foliage with the scans' cut-out maps), `M_LandWater`. Standard shading models: Lumen and the
path tracer take them as they are.

**Exposure against the looks.** The land is lit by the looks' own sun, sky light and haze ([look]'s trims). At the interior's exposure
the sunlit land is about 3 stops over the interior, so it would clip to white. The land materials multiply their base colour by
`MPC_Land.Albedo` and add `MPC_Land.Glow` x base colour as emission; each sequence keys both from `looks.json` `exterior.land_albedo` /
`exterior.land_glow` (a look's `pathtraced` block can override them). Warm: albedo 0.15, glow 0 (purely sun / sky lit, about the old
cards' 1.5 stops over the interior); Noir: albedo 1, glow 0.8 (bright backlit land behind the silhouettes, as the cards were). Lower
albedo also lowers the land's bounce light into the coach a little.

**Iteration.** A lab project `C:\Users\Kiha Ahn\Unreal\DT_LandLab` (copy of the MH project's `/Game/DT` with [look]'s light trims,
`land_lab_trims.py`) has QA cameras `Cam_LandOut` / `LandBack` / `LandSide` / `LandHigh` (`land_cams.py`; lab only). Debug helpers:
buffer passes in quick renders (`LAND_BUFFERS=BaseColor+Roughness+WorldNormal`), cvar overrides (`LAND_CVARS`), `land_hide.py`,
`land_probe_*.py`.

**Render cost** (RTX 5090, measured on the same 25 frames + 8 warm-up, `Warm:Default:700-724`, Lumen `review`, 1280 x 720, MH project
with all four MetaHumans, 10 Dec 23:30): 3D land 118 s (3.6 s a frame), land without its vegetation 103 s, old picture cards 105 s
(3.2 s a frame). The land adds about 13 %; the frame time is the rest of the scene (the integration's full clips of 10 Dec morning ran
at about 0.5 s a frame, before the characters' and [look]'s later additions). In the lab (no MetaHumans) a 960 x 540 Window clip cost
the same with the land, with the cards, with ray-traced instanced meshes off, ray-tracing culling on or the virtual-shadow cache off.
A full 56.7 s clip at 1280 x 720 review is therefore about 1.7 h per camera now. Install into the MH project: 313 s (imports, Nanite
builds, materials, level, 32 sequences), the first shader fill about 3 min.

**Milestone renders (round 1)** `T:\unreal\musician\landscape\renders\land_m1\` (`land_milestone.sh land_m1`, MH project, 11 Dec):
`Warm_Default_0-1699.mp4` (the whole 56.7 s, Lumen review 1280 x 720, with the recording; 1700 frames in 7200 s = 4.2 s a frame),
`Warm_Default_before_after_L-cards_R-land.mp4` (left the picture-card version `integration\renders\carriage_r4\Warm_Default_0-1699.mp4`,
right the 3D land; note the interior also changed between the two), `before_after_sheet.jpg` (frames 255 / 720 / 1020 / 1340 / 1600),
`Warm_Window_0-143.mp4` (only 4.8 s: the clip batch hit the render wrapper's 2 h watchdog, now `LAND_TIMEOUT`), path-traced stills
64 spp 1280 x 720 of Warm Default / Window and Noir Default at frames 720 (station) and 1340 (bridge) (`SEQ_*.png`, `pt_sheet.jpg`; six
stills in 133 s). Quick landmark clips from the lab: `renders\r1_k\` (crossing, station, village, bridge; Default and Window).

**Open problems (round 1)**
* Warm Default: through the windows the land reads paler and flatter than the old cards did (and the cards' painted haze had more
  contrast). The land's own detail is there (path-traced stills, lab views), but the window glass, the coach haze and the exposure wash
  it out at the window distance; `land_albedo` 0.3 -> 0.15 helped little. Next: a per-look exterior contrast / haze control on the land
  (fog-independent), and checking the glass dust and volumetric haze with [look].
* Noir: `land_glow` 0.8 keeps Lumen windows bright, but in the path tracer the land is darker grey (the Noir PT trims halve sun / sky);
  give `Noir.pathtraced.exterior` its own `land_glow` (about 2).
* Trees: the CC0 scans available are spreading or gnarled crowns (`tree_small_02`, `island_tree_01`) that can read as savanna; clumping
  and fir windbreaks help, but a dense round-crowned temperate broadleaf (oak / elm / cottonwood) is missing. Wheat is dry grass tinted
  gold, not ears. No animals, carts or people outside.
* Road strips: separate road meshes rendered white (degenerate shading) and are switched off (`LAND_ROAD_MESHES=1` brings them back);
  roads are only the field map's 1 m texels (soft edges up close). The crossing has planks but no road surface over the ballast shoulders.
* The coach's wheels do not turn (the underframe is static, in the world, not on `CoachRig`; the coach's 1-2 cm rocking against it is
  not visible from the Window camera at this distance).
* The terrain material uses 22 texture samplers: it compiles for SM6 only (the project's renderer); the SM5 compile fails (sampler limit).
* The main project (`DifferentTrains`) still has the cards; porting = copy `/Game/Land` + run `land.ps1 land_install.py -Project <DifferentTrains.uproject>` stages
  level, sequences (not done; claim first).

## Photoreal look (MH project DT_Main; [look] round 1, 10 Dec)

Interior, people, instruments, lights and post of the carriage in `DifferentTrains_MH` (the land outside is the [landscape] agent's,
"The land outside"). Scripts `tools/unreal/look/`, work files `T:\unreal\musician\look\` (renders, ops, masks, backups, apply logs).
Nothing here changes `tools/unreal/looks.json`, the coach build or the main project: the trims are laid over the build and must be
re-applied after a rebuild of the looks, the coach materials, the scene blueprints or the cellist's clothed body (commands below).

```
# quick look-dev without touching assets: runtime overrides in the Movie Render Queue run (materials, lights, post, cine cameras)
JOBS="Warm:Default:200-200,Noir:HandNeck:200-200" Q=review|final|pathtraced RES=960x540 VARIANTS="a:ops_a.json b:ops_b.json" bash tools/unreal/look/look_render.sh <tag>
python tools/unreal/look/look_sheet.py --out sheet.jpg --row "before=<dir>" --row "after=<dir>" --cols Close,HandNeck,Default,HandBow
# persistent (MH slot claim; backups first)
mh.ps1 ../look/ue_look_face_clothed.py -Cmd        # head-mesh clothed mask (after any re-dress of the scene blueprints)
mh.ps1 ../look/ue_look_people.py -Cmd              # cellist sleeve tint (after ue_body_clothed.py / ue_cloth.py materials for the cellist)
mh.ps1 ../look/ue_look_instruments.py -Cmd         # M_LK_Wood + MI_LK_Wood_<Kind> (wood shader)
mh.ps1 ../look/ue_look_inst_mesh.py -Cmd           # SM_<Kind> reimported in place from the smoothed-normal FBX, body slot -> wood
mh.ps1 ../look/ue_look_apply.py -Cmd               # look_mh.json: look sublevel lights / post, mohair, wood parameters
```

`look_render.sh` claims the MH slot (with a 60 s gap after the previous claim), renders from the empty start map, and with an ops file
sets `MH_RT=look` + `MH_RT_HOOK=tools/unreal/look/ue_look_hook.py` (the project's `init_unreal.py` loads it in `-game` runs only). The hook
applies the ops once the four MetaHumans exist: `mat` (by owner class / component / current material name: a material or a MID with
parameters), `light`, `pp`, `cine`, `vis`, `cvar`. A Lumen `final` 1280x720 still of four cameras takes about 60-130 s including start-up,
a 64 spp path-traced 1280x720 still about 20 s.

### The skin-coloured patches on the garments

They were not the cloth sims. Flagging the head skin green at runtime (`renders\diag1\face`) showed the patches at the collars and
shoulders of violin_left, viola_right and the cellist are the **MetaHuman head mesh**: its neck skirt reaches the clavicles and the tops
of the shoulders (z 1.30-1.65 m on violin_left, weighted to spine_04 / clavicle / upperarm joints), and only the body mesh had the clothed
opacity mask. `bl_face_cloth_mask.py` (garments.blend rest pose + `<p>_built_face.fbx`) hides a head-skin vertex whose `head` weight is
< 0.85 when a garment lies within 6 cm along its normal (or 3 cm behind it), kept 1.2 cm away from visible skin: 954 / 1442 / 1709 / 622
vertices (cellist / violin_right / violin_left / viola_right; the viola player's open neckline stays). `ue_look_face_clothed.py` makes
`/Game/Look/People/M_LK_FaceSkin_Clothed` (a copy of `M_skin_unified_baked` with Opacity Mask = 1 - mask, masked blend) and per player
`MI_LK_Face_Clothed` (copies of the character's own face instances, every skin value kept) as the Face override of the scene blueprints
`BP_MHC_<p>_Clothed` / `BP_MHC_cellist_Hat` and their DT_Main actors; the studio blueprints `BP_MHC_<p>` are untouched.

The cellist's sheer sleeves were a second case: her forearm (Unreal's corrected skinning) pokes through the simulated tulle as bare
peach patches. `bl_sleeve_tint_mask.py` adds the arm skin under the sleeves to her clothed-body mask's G channel (the sheer-nylon tint the
tights use), and the tulle's net cover is 0.2 instead of 0.4: the arm itself now reads as seen through black tulle, so a poke-through
looks like the covered arm (`renders\r1c\A\*HandNeck*`).

### Instruments

* **Wood shader** `M_LK_Wood` (clear coat; `ue_look_instruments.py`) replaces the Meshy albedo on the body slot. Everything is procedural
  in the instrument's mesh frame (Blender metres from the static mesh's local position): the top plate (normal up, above the ribs'
  mid-plane `ZMid`, below the plate's upper edge `BodyYMax`, measured on the built meshes) is spruce with straight annual rings whose pitch
  grows from 1.1 mm at the joint to 2.4 mm at the edge and thin dark latewood; back, ribs, neck and scroll are book-matched flamed maple
  (stripes mirrored at x = 0, slanted 0.42 rad, pitch 9 mm x size, warped, with chatoyance: the light and dark bands swap with the view
  along the instrument); varnish thickness mottling, worn patches (the same WearA / WearB zones as M_MI_Body) and a light rosin haze under
  the strings (Rosin 0.06; at 0.25 it read as mould). The Meshy albedo is used only as a mask: its near-black parts (pegs, chinrest,
  f-hole openings, purfling) become polished ebony. Colours are wood seen through amber / orange-brown varnish (linear: maple 0.22 / 0.06
  / 0.015 to 0.52 / 0.19 / 0.05, spruce 0.48 / 0.22 / 0.065 with latewood 0.19 / 0.07 / 0.02), clear coat 0.6, coat roughness 0.10 +- 0.04.
* **Shading normals** (`bl_inst_smooth_normals.py` -> `ue_look_inst_mesh.py`): the varnish mirrors the windows, and the coarse, jittered
  Meshy facets broke those reflections into white blotches. The body slot's corner normals are an area-weighted average of the body's
  face normals within 6 mm x size (ribs and sides 2.5 x that), limited to 38 deg from the vertex normal so the plate edges, scroll and
  f-holes stay sharp. Remnant faces that the clean-up had pressed onto the ribs and plates (a centre within 0.2 mm of another,
  non-adjacent body face: 464 / 339 / 228 on violin / viola / cello) are deleted, the smaller of a same-facing pair or the one facing
  against the surrounding surface. Vertex positions are unchanged (max 0.0), static-mesh bounds identical, so strings, board, bridge and
  every spec number stand; SM_<Kind> are reimported in place, slot materials restored by name. The [instrument] FBX in
  `T:\unreal\musician\instrument\<kind>\` is not changed: rerun both look steps after a rebuild there.

### Coach, lights, post (`look_mh.json`, `ue_look_apply.py`)

Judged against the quartet footage (`T:\unreal\musician\look\refs\qc5.png`): worn olive-brown mohair, cream walls, strong window light.

| | before | now |
|---|---|---|
| MI_Mohair | pale olive, Tint 1, fuzz 0.42 / 0.40 / 0.22 x 1.0 | Tint 0.62 / 0.50 / 0.36, fuzz 0.16 / 0.14 / 0.08 x 0.75, worn 0.7, pile normal 1.0, dirt 1.4, stains 0.25 |
| Warm sun / sky light | 8.5 / 1.8 (the sky fill as strong as the sun: flat, overcast) | 18 / 1.3 (sun : fill about 2.5x higher, real window patches and shadows) |
| Warm post | fringe 0.35 | fringe 0.15 (a real lens' slight colour fringing), exposure bias 1.0 |
| Noir sky light / window lights / exposure / toe | 0.06 / 5 cd / -1.7 / 0.72 (HandBow, HandNeck black frames) | 0.12 / 16 cd / -1.45 / 0.62: backlit from the windows, hands and faces read as rim-lit silhouettes |
| Noir path tracer (DT_Look_Noir_PT) | 0.03 / 3 cd / -2.0 | 0.06 / 9.6 cd / -1.75 |

Cameras keep their real-lens settings (`dt_config.json`: 15.6 / 24 / 50 mm on a 36 x 20.25 mm gate at f/4 / 2.8 / 2, 180 deg shutter
motion blur, operator shake from the train-motion bake); the looks keep their grain and vignette.

### Milestone renders (round 1) and times

`T:\unreal\musician\look\renders\milestone_r1\`: path-traced stills (128 spp, 1920 x 1080, denoised) of Warm / Noir x Close, Default,
Aisle, HandNeck, HandBow at frames 200 and 1400 (`stills_v2\`, the final wood; `stills\` has the first wood with too strong rosin and
aliased spruce grain), before / after sheets against `integration\renders\carriage_r4` (`before_after_<Look>_<frame>.jpg`), and Lumen
`final` clips of frames 1300-1599 (10 s) with the recording: `Warm_Close_1300-1599.mp4`, `Noir_Default_1300-1599.mp4`. Times on the
RTX 5090: 20 path-traced stills 466 s and 490 s in one batch each (about 24 s a still including start-up), the two 300-frame Lumen clips 440 s
(about 0.7 s a frame). Iteration stills (all variants, ops files and sheets): `renders\diag1`, `r1a` ... `r1h`, `m1*_check`.

### Open problems (round 1)

* The Meshy instrument bodies are still coarse under the varnish: the smoothed normals take the faceting out of the reflections, but
  where a rib faces a bright window the reflection still breaks up a little (`renders\r1h`); a re-meshed body (plate / rib surfaces fitted
  to the measured outline, then shrink-wrapped) would remove it. Purfling is the Meshy dark line (ebony mask), not geometry.
* Chinrests are still the Meshy shapes (now ebony coloured); a procedural chinrest with its bracket is the [instrument] agent's next part.
* The head-mesh mask is computed in the rest pose with a 1.2 cm margin: a raised violin shoulder can still show a thin band of neck skin
  at the collar edge in single frames; the cellist's arm skin can still poke through the tulle (now tinted, so it reads as covered).
* Warm in the path tracer is brighter than in Lumen (as before); the looks are tuned on Lumen with the PT trims for Noir only.
* Exterior brightness / haze are the [landscape] agent's: when the 3D land replaces the picture cards, re-check Warm exposure through the
  windows (the interior trims assume the old card levels).

## Photoreal look, round 2 ([look], 10 Dec)

Goal: the image should read as a photograph. Round 2 adds a film-stock grade, set materials and set dressing for the coach, cloth
sheen, skin detail and lighting trims. The re-meshed instrument bodies are in "Instruments (round 2)" below. Everything is laid over the
build (`looks.json`, the coach FBX and `mh_cloth.py` are unchanged), so rerun the steps below after rebuilding the looks, the coach,
the garments or the instruments. Scripts are in `tools/unreal/look/`, work files in `T:\unreal\musician\look\` (`r2\`, `tex\`, `ph\`,
`props\`, `renders\r2*`, `apply_log\`). Backups: `backup\pre_r2g_*`.

```
T:/dt-work/venv/Scripts/python.exe tools/unreal/look/ph_look_fetch.py   # Poly Haven CC0 sets -> T:/unreal/musician/look/ph (LICENSES.json)
T:/dt-work/venv/Scripts/python.exe tools/unreal/look/gen_look_tex.py    # wear / glass masks, glass ripple normal, newspaper page, LUTs
blender -b T:/unreal/src/coach/coach_unreal.blend -P tools/unreal/look/bl_look_props.py -- [--preview]   # props (the coach .blend is not saved)
mh.ps1 ../look/ue_look_r2_assets.py -Cmd      # /Game/Look/Tex, M_LK_Paint / Floor / Glass / Fabric(+Tweed) + instances (no assignment)
mh.ps1 ../look/ue_look_r2_props.py -Cmd -Set "LK_PLACE=1"   # /Game/Look/Props + LK_Prop_* actors in DT_Main
mh.ps1 ../look/ue_look_r2_assign.py -Cmd      # DT_Main overrides: coach slots + garment caches (undo: -Set "LK_UNDO=<apply_log file>")
mh.ps1 ../look/ue_look_apply.py -Cmd          # look_mh.json: lights, haze, post + LUTs, chrome, wood colours, body skin
```

### Grade: film stocks as colour-grading LUTs

Round 1 graded Warm with low contrast (0.94), saturation 0.86 and lifted shadows (offset 0.012). Under that grade the frames looked flat
and sepia-washed, which is the classic "CG" look. Round 2 keeps Unreal's filmic tone curve near its default (slope 0.88, toe 0.55,
shoulder 0.26, contrast and saturation 1, no shadow lift) and puts the stock's character into a 256 x 16 LUT (`gen_look_tex.py`; display
space, applied after the tone curve):

* `T_LK_LUT_Warm`: a colour negative printed on print stock. A gentle S-curve (slope about 1.18 at the 0.46 pivot), base fog lifts pure
  black to 1.2 %, paper white 98.5 %. Chroma is compressed (strongest colours most: 0.95 / (1 + 0.6 chroma)), greens are pulled towards
  olive, shadows go slightly cyan-green and highlights slightly warm. White balance 6900 -> 6600 K.
* `T_LK_LUT_Noir`: a panchromatic B/W negative (Double-X-like). Channel mix 0.34 R / 0.54 G / 0.12 B, so skin and lips stay light and
  blue sky prints darker. Hard S-curve (slope about 1.35), black 0.8 %, a faint cool silver tone. The post-process saturation is now 1:
  the LUT does the conversion to grey.
* `lut_preview.png` shows ramps and swatches through both LUTs. `T_LK_LUT_Identity` is for A/B tests.

The looks keep their grain, vignette and halation bloom.

### Coach as a set

* **Paint** (`M_LK_Paint`; instances `MI_LK_WallCream / WallOlive / PaintGreige / Ceiling` copy the coach instances' textures and values):
  the coach texture sets plus a world-box-projected wear mask (`T_LK_Wear`, 2048 tileable, 0.6 m). Chips show the dark red-oxide primer,
  bare steel at the centres of the larger chips (metallic, roughness 0.38) and a light lifted rim. The chip field is uniformly
  distributed, so the parameters give the covered fraction directly: 3 % everywhere (`ChipBase`), up to 16-22 % at the bottom of the
  walls where feet and luggage hit (`ChipLow`, fading out by 0.95 m), and 22 % on the window sills (`ChipSill`). Below the sills
  (|n.z| < 1, z < 0.86 m) are dirt / rust streaks (`DripAmount` 0.45). Up-facing surfaces get dust (`DustAmount` 0.35), and the coach's
  baked vertex AO gives cavity dirt. The ceiling has no chips, streaks or dust.
* **Floor** (`M_LK_Floor`): Poly Haven `old_wood_floor` (narrow, worn dark planks), 3 m tile, projected along the coach. The aisle
  (|y| < 0.5 m) is rubbed lighter, greyer and smoother (roughness x 0.62) by feet. Dust lies along the walls, cavity dirt comes from the
  vertex AO.
* **Glass** (`M_LK_Glass`, thin translucent): the panes have no UVs, so the masks are projected from world position onto the coach's
  window grid (panes at x in [k + 0.1, k + 0.9] m, z 0.80-1.82 m). The masks give grime in the corners and along the bottom edge, faint
  wipe arcs, dried rain spots and dust (`T_LK_Glass`). Ripples of old drawn glass come from `T_LK_GlassWave_N` (steepest slope 1.6 deg),
  so window reflections wobble slightly. The edges have a green transmittance tint.
* **Chrome** grab handles: roughness 0.14 -> 0.20, colour 0.80 -> 0.62 (worn nickel, not mirror chrome), more scratches and dirt.
* **Props** (`bl_look_props.py`, built on the coach geometry in the coach's own frame and placed at the origin like the coach meshes):
  the build's luggage racks had only the outer rail and the wall shelf. `SM_LK_RackRods` adds four 12 mm brass rods per side, on the
  existing brackets, sloping 11 deg towards the wall like the brackets (measured bracket top: y 1.12 m -> z 1.921, y 1.30 -> 1.886). On
  the racks are four Poly Haven `vintage_suitcase` cases (x 0.78, laid flat), two plain leather cases, a black violin case and a felt hat
  with a ribbon band. The near rack carries the ones visible in the Aisle shot. On the empty bench right of the Default frame are a
  folded broadsheet (`T_LK_Newsprint`: fictional masthead, illegible columns) and a wool overcoat over the seat back. The coat is a cloth
  simulation with its fold line pinned to the back's top. The `--preview` stills come from the Unreal cameras
  (`T:\unreal\musician\look\props\preview_*.png`).

### People

* **Garments** (`M_LK_Fabric`, `M_LK_FabricTweed`): the garments' `M_cloth_fabric` recipe on the Cloth shading model, so the sheen is
  real instead of a Fresnel term added to the base colour. A second, finer weave normal is added: herringbone for suits and ties, linen
  for shirts, jersey for crepe. Parameter names are the same, so every garment instance has an `MI_LK_*` copy with its values
  (`T:\unreal\musician\look\r2\fabric_map.json`: 10 instances, 16 slots on the DT_Main garment caches).
* **Skin** (body instances `MI_Body_Clothed_VT`, via `look_mh.json`): micro-skin normal 0.9 -> 2.4 at tiling 95, normal strength x 1.6,
  specular x 1.35, roughness x 0.85, cavities tinted red-brown (0.82 / 0.62 / 0.58). This gives a little skin texture and sheen on the
  knuckles in the hand close-ups (`renders\r2i`). Faces, DNA and the face materials are unchanged. Eyes are MetaHuman's own and get
  catchlights from the windows.

### Lighting and camera

| | round 1 | round 2 |
|---|---|---|
| Warm sun / sky light | 18 / 1.3 | 24 / 0.75: less fill, so window light has direction and the shadows have shape |
| Warm haze | fog 0.012, sun volumetric 1.6 | fog 0.03, scattering 0.75, sun volumetric 4: shafts and dust in the window light |
| Warm exposure | bias 1.0 | 1.5 (Lumen). Path tracer: 0.8 as a runtime override in the render, because PT is ~0.7 EV brighter and Warm has no PT sublevel |
| Noir path tracer | exposure -1.75 | -1.3 (the B/W curve keeps more shadow detail) |

Cameras are unchanged: real focal lengths and apertures, 180 deg shutter motion blur.

### Instruments (round 2): re-meshed bodies, chinrests

The Meshy body slot was 215 disconnected patches of sliver triangles (violin: 14 478 faces, 6 557 boundary edges, edge length
p50 / p90 4.8 / 17 mm), so smoothing normals could not stop the varnish reflections from breaking up. Round 2 rebuilds the corpus.
Pipeline in `tools/unreal/look/`: `bl_inst_dump.py` -> `bl_inst_plan2d.py` -> `bl_inst_remesh.py` (+ `bl_inst_chinrest.py`,
`bl_inst_verify.py`, `bl_inst_qa.py`, `bl_inst_sheet.py`). Notes are in `T:\unreal\musician\look\instrument_r2\NOTES.md`, output is
`SM_<Kind>.fbx`, `<kind>_r2.blend`, `<kind>_verify.json` and `qa\` in the same folder.

* **Corpus**: the outline is taken from the treble side, mirrored exactly and smoothed. Arching is a Gaussian fit of the Meshy top and
  back (sigma 5 / 4 mm x size), averaged with the mirror. The edges are rounded with a fluting channel and the ribs are vertical. Each plate
  is a constrained Delaunay mesh at 1.5 mm x size^0.75, so the corpus is a closed 2-manifold (0 boundary / 0 non-manifold edges).
  Purfling strips and the wood use UVs pointing at fixed near-black / wood texels of the Meshy albedo, which is the mask the wood shader
  reads. F-holes are real openings with a wall and a dark pocket (new slot `M_<Kind>_FHole` -> `MI_Black`).
* **Fit to the measured parts**: the plate is lowered locally so the exact bridge feet sit on it (gap -0.017 / -0.019 mm violin,
  -0.006 / -0.010 viola, +0.001 / -0.012 cello) and dips under the tailpiece end (clearance >= 1.1 mm). Deviation from the Meshy surface
  RMS / p95: 0.74 / 1.57 mm (violin), 0.64 / 1.52 (viola), 1.35 / 2.81 (cello). Bounds change by at most 0.10 / 0.22 / 0.48 mm. Every
  other slot (strings, silk, ebony, bridge, pegbox, tuners, tail gut) is byte-identical, and the transform and mesh frame are unchanged,
  so `mesh_to_if` and every spec number still hold. Neck, heel and scroll keep the cleaned Meshy faces with round-1 normals.
* **Chinrest** (violin, viola): a centre-mounted Guarneri type. The cup centre is exactly at spec `body.chinrest` (the spec point
  already includes `mesh_fix.scale_x`). Rim 24.0 / 26.4 mm above the plate, 117 x 66 / 130 x 72 mm, cork-lined feet at x = +-24 / +-26 mm,
  and a two-barrel nickel bracket per foot. Slots `M_<Kind>_Chinrest` (the instrument's ebony) and `M_<Kind>_ChinrestMetal` (its tuner
  metal). Clearance to the tailpiece and gut >= 1.2 mm.
* Faces: violin 119k -> 352k triangles, viola 117k -> 367k, cello 152k -> 466k (Unreal triangle counts).
* Import: `mh.ps1 ../look/ue_look_inst_mesh.py -Cmd -Set "LK_FBX_DIR=T:/unreal/musician/look/instrument_r2"` reimports in place. It
  assigns the new slots automatically. Do not rerun `bl_inst_smooth_normals.py` on these FBX files.
* The varnish colours are darker and browner (`look_mh.json`): violins maple 0.17 / 0.05 / 0.016 -> 0.42 / 0.17 / 0.06, spruce
  0.40 / 0.19 / 0.07; the cello darker still.

### Milestone renders (round 2) and times

`T:\unreal\musician\look\renders\milestone_r2\` contains:

* `stills\`: path-traced, 128 spp, 1920 x 1080, Warm / Noir x Close, Default, Aisle, HandNeck, HandBow, frames 200 + 1400.
* `before_after_<Look>_<frame>.jpg`: rows carriage_r4 / look r1 / look r2.
* Lumen `final` clips of frames 1300-1599 (10 s) with the recording: `Warm_Close_1300-1599.mp4`, `Noir_Default_1300-1599.mp4`,
  `Warm_Aisle_1300-1599.mp4`.

Times on the RTX 5090:

* 20 path-traced stills: 674 s (two batches of ten, ~316 s each).
* Three 300-frame Lumen clips: 750 s (~0.8 s a frame).
* The quick check waited ~20 min for the shared GPU lock (a [landscape] lab render).

Warm path-traced stills use `auto_exposure_bias 0.8` as a runtime override (`r2\ops\ptwarm.json`).

### Does it read as a photograph? (honest review of milestone r2)

Better, but not yet. The Noir path-traced stills come closest: a B/W stock curve, window backlight, grain and the worn set together
pass for a period photograph at a glance. Warm reads as a well-graded high-end render rather than a film still.

What still gives it away, roughly in order of how much it hurts:

1. **Hands in the macro shots** (HandNeck, HandBow): smooth, uniform albedo, no visible nails, creases or veins. The skin trims add a
   little texture, but the body texture itself lacks hand detail. This needs a detailed hand albedo / normal / cavity texture set, or
   MetaHuman's high-detail body textures.
2. **Wood colour pattern**: at distance the varnish-thickness mottle and flame give the bodies a blotchy, burl-like look, and the
   cello's top shows a fine grain under the varnish. The geometry is no longer the problem; `M_LK_Wood`'s mottle noise needs a lower
   amplitude and a larger scale, and the flame should be stripes, not cells.
3. **Faces at mid distance** (Default): MetaHuman faces still read slightly CG (even skin, little micro-shadowing), especially
   violin_right's blond curly groom.
4. **Exterior**: the picture-card land is still what shows through the windows until [landscape] installs its 3D world. The windows
   should then sit ~2-2.5 stops over the faces.
5. **Garment edges**: the cellist's jagged collar edge and the tulle sleeves (arm skin visible as tinted patches) can look like
   geometry artefacts in close shots. The neck-band at raised shoulders is not reproduced in these frames and is not fixed.
6. **Warm path tracer**: still needs a hand-set exposure offset, because Warm has no PT sublevel.

### Open problems (round 2)

* Hand skin detail (above); wood mottle / flame (`M_LK_Wood`); violin bridge seat: the corrected plate leaves a faint round highlight
  round the treble foot at grazing angles (`instrument_r2\qa\violin_after_fhole.png`). The cello treble foot's chamfer floats by up to
  1.5 mm (its sole is uneven in the [instrument] build).
* The spec `end_button` points sit 6 / 8 / 2 mm off the built geometry on violin / viola / cello. That was already true of the input
  mesh; the spec needs a fix by [instrument].
* Props are static. The coat and newspaper don't move with the train shake, and there is no luggage on the quartet's own side.
* Everything here is laid over the build. After `ue_scene.py`, a coach rebuild, a garment re-dress or an instrument rebuild, rerun the
  steps at the top of this section.

## Photoreal look, round 3 ([look], 10-11 Dec)

Round 3 works through round 2's "what still gives it away" list: hands, wood, faces / hair, costume edges, small instrument items, windows.
Scripts are in `tools/unreal/look/`, work files in `T:\unreal\musician\look\` (`hands\`, `people\`, `r3\`, `renders\r3*`, `renders\milestone_r3\`).
Backups: `backup\pre_r3a_*`, `backup\pre_m3_*`. Undo logs: `hands\ue_hands_<stamp>.json` (use `ue_hands_1210_225837.json`, the first run, for
the blueprint state before round 3), `apply_log\`.

```
blender -b T:/unreal/metahuman/cloth/work/garments.blend -P tools/unreal/look/bl_hand_bake.py      # hand geometry in the body UV band (~7 s)
T:/dt-work/venv/Scripts/python.exe tools/unreal/look/hand_tex.py [--preview]                        # the three hand textures (~55 s)
blender -b .../garments.blend -P tools/unreal/look/bl_hand_preview.py -- [--off 1] [--views back,tips,palm,thumb0]  # Cycles look-dev stills
mh.ps1 ../look/ue_look_hands.py -Cmd -Set "LK_ASSIGN=1"    # textures, M_LK_Body_Hands + MI_LK_Body per player, assigned (always with LK_ASSIGN=1)
mh.ps1 ../look/ue_look_instruments.py -Cmd                 # M_LK_Wood rebuilt in place (round-3 flame / varnish / bridge-foot rosin)
mh.ps1 ../look/ue_look_apply.py -Cmd                       # look_mh.json (now also hand strength, face micro detail, violin_right hair, wood colours)
```

### Hands

The MetaHuman body texture gives the hands about 4 texels per mm and no nails, creases or veins (`hands\epic_bc_crop.png`: only a pale
painted oval per fingertip). Round 3 adds a hand detail layer on top of each player's own skin, so every skin tone is kept.

* **Geometry in UV space** (`bl_hand_bake.py`): every body triangle weighted to a hand / finger bone (toe bones excluded) is rasterised
  into the top band of the body UV tile (Unreal v 0-0.5, image rows from the top like the body textures) at 8192 x 4096. Each texel gets its
  rest-pose position, normal and mm per texel (0.12-0.17 mm on the fingers, about 7 texels per mm). The four MetaHumans share this UV
  layout, so one texture set serves all of them.
* **Finger coordinates** (`hand_coords.py`): per texel, the finger and phalanx, mm along the finger from the MCP joint, mm from the
  fingertip, angle round the bone (0 = nail side) and hand-plane mm. Two things had to be measured, not assumed: the rig's bone tails do
  not point along the fingers, and the thumb's distal phalanx is flexed in the rest pose. So the fingertips are taken from the farthest
  texels of each finger (distal phalanx 18-25 mm). The nail side is centred on the UV islands (back-of-hand island vs palm island), which
  corrects up to 20 deg on the index finger.
* **Detail** (`hand_tex.py`, adult sizes scaled by each finger's radius): nail plates in a top-view frame (about 74 % of the finger width,
  56 % of the distal phalanx; thumb 13.5 x 12.6 mm, index 10.9 x 11.8 mm), raised 0.1 mm, glossier (roughness x 0.45, specular 0.62), with
  lunula (3.2 mm on the thumb down to 0.5 mm on the little finger), a 0.9 mm off-white free edge (short, as a string player keeps them),
  onychodermal band, cuticle / eponychium and lateral folds. Dorsal knuckle wrinkles at PIP / DIP / thumb IP / MCP are transverse, bent,
  broken lines of different lengths, with redder, drier skin. Palmar flexion creases: one at the DIP, two at the PIP and at the finger
  base, the second one fainter. Palm creases (distal / proximal transverse, thenar, two wrist lines) come from the MCP heads, plus 45 minor
  lines. Fingerprint ridges on the pads (0.48 mm) and fainter ridges on the palm. Veins and extensor tendons on the back of the hand. Rhombic
  skin furrows, redder fingertips and palm, colour mottle. Subsurface scattering is x 0.78 in the fingers (x 0.6 under the nail), so thin
  fingers stop reading as wax. Outputs: `T_LK_Hand_BC` (albedo multiplier / 2 + nail mask), `T_LK_Hand_N` (detail normal, DirectX),
  `T_LK_Hand_M` (roughness multiplier / 2, cavity, SSS multiplier, white mix).
* **Look-dev without Unreal** (`bl_hand_preview.py`, Cycles on the rest-pose body): `hands\hand_preview_before_after.jpg` (left without,
  right with the layer). The first versions taught three things. Concentric rings at the knuckles read as fingerprints, so they became
  transverse lines. Narrow veins read as worms, so they are broader and paler. Thin, dark palm creases read as pen lines, so they are
  softer (sigma 0.42-0.62 mm).
* **Unreal** (`ue_look_hands.py`): `/Game/Look/People/<p>/M_LK_Body_Hands` is a copy of the player's `M_Body_Clothed` (clothed mask and
  tights unchanged). Its output is re-routed Break -> hand layer -> Make through small Custom HLSL nodes: base colour x multiplier
  (+ free-edge white, cavity), whiteout-blended normal, roughness, specular (nails), Opacity (= the skin profile's scatter amount), AO.
  `MI_LK_Body(_p1)` copy the player's instance chain. They are assigned on the scene blueprints and the DT_Main actors' Body.
  Parameters: `HandAmount` / `HandNormal` (now 1.5 / 1.3 via `look_mh.json`), `HandRough`, `HandSSS`, `HandCavity`, `NailSpecular`, `HandWhite`.
* Pitfalls: (1) the textures must be `never_stream`. The path tracer does not request higher mips of streamed non-virtual textures, so in
  the first renders (`renders\r3a`) the layer sat at a low mip and was invisible. (2) At strength 1 the effect is too faint in the
  scene's soft light; 3x (`renders\r3b\hand_zoom.jpg`) proved the mapping. 2.2x made the veins look drawn on (`renders\r3c`). Normal 2.0
  made the back of the hand ropy under Noir's raking backlight (`milestone_r3\hands_r3.jpg`), hence 1.3.

### Wood (`M_LK_Wood`, round 3)

Round 2's blotchy look came from an isotropic varnish mottle (x 0.78-1.08 at a ~7 cm scale) and a flame contrast modulated by noise
blobs. Now:

* Flame: long, continuous, book-matched stripes (pitch 5.5 mm x size, slant 0.42 rad). They wander only slowly along the length (1D
  warp), each stripe varies in width, the contrast is constant, the figure is milder on the neck / scroll, and the chatoyance is as before.
* Colour variation follows the wood (+-6 % along the flame, +-7 % streaks along the spruce grain).
* The varnish is shaded darker towards the edges and into the fluting (`EdgeShade` 0.70 / 0.60 / 0.55, from body-normalised coordinates
  `BodyYMin` / `BodyYMax` / `BodyHalfW` per kind) and is lighter in the middle of the bouts.
* The colours are browner (violin / viola maple 0.12 / 0.045 / 0.017 -> 0.38 / 0.18 / 0.07, cello darker).
* Rosin dust and grime collect round both bridge feet (`FootC` per kind, measured on the round-2 meshes: violin +-13.6 mm at
  y 167.6 mm, viola +-17.6 / 191.5, cello +-37.7 / 685.6; radius 7 mm x size, with a rougher coat). This also covers the violin's
  treble-foot highlight ring (item 5). There is still no scanned CC0 maple; the figure is procedural.

### Faces, hair, costume, windows

* Faces (`MI_LK_Face_Clothed`): micro-skin normal 1.6, normal x 1.2, specular x 1.1. At Default / Aisle distance neither this nor a
  stronger set (2.4 / 1.4 / 1.2, `renders\r3c\faces3.jpg`) changes the impression. The mid-distance CG feel is shape and lighting, not
  skin micro-detail. DNA and textures are untouched.
* violin_right's blond groom (`MI_violin_right_hair`, the characters' asset, changed only through `look_mh.json`; undo values in the apply
  log): melanin 0.42 -> 0.38, roughness 0.38 -> 0.30, overall 0.5 -> 0.42. A little more strand definition. A lighter, glossier test
  (0.30 / 0.24) only made it whiter (`renders\r3b`). The groom's own width (75 -> 25 um, full shadow density) was left as built.
* Cellist's tulle sleeves: her arm poked through the simulated net, and the tinted skin showed as black blotches at grazing angles. Her
  `M_LK_Body_Hands` now moves the arm skin under the sleeves 8 mm inwards along the normal (world-position offset, `SleeveShrink`, mask
  `people\cellist_sleeve_shrink.png` = sleeve tint mask minus the tights, feathered 14 px). No black patches in r3b / milestone_r3. Through
  the sheer sleeves the tinted arm now reads as glossy bronze; good enough at Default, not yet like skin under net.
* Cellist's jagged collar: not the head mask (same edge with the mask off, `renders\r3b` test). The bodice / collar neckline is already
  wavy in the rest pose of `garments.blend` (`r3\collar_sheet.jpg`). Handed to [characters] (garment build + re-sim).
* Windows with [landscape]'s 3D land: the window glass in Default reads about 163 / 255 against 108 on violin_right's face. That is
  within the ~2-2.5 stops intended after the film curve, and the land keeps detail (`milestone_r3` Aisle f1400). The milky look in Warm
  Default is haze plus glass grime, not clipping. Lowering the Warm height fog 0.03 -> 0.008 changed it very little, so the fog stays.

### Milestone renders (round 3) and times

`T:\unreal\musician\look\renders\milestone_r3\`: `stills\` (path-traced, 128 spp, 1920 x 1080, Warm / Noir x Close, Default, Aisle,
HandNeck, HandBow, f200 + f1400; 20 stills 808 s), `stills_hands` (the hand shots again with hand normal 1.3), `before_after_<Look>_<f>.jpg`
(rows r2 / r3), Lumen `final` clips of frames 1300-1599 with the recording: `Warm_Close_1300-1599.mp4`, `Noir_Default_1300-1599.mp4`.
Times: 20 path-traced stills 808 s; the 8 hand stills again 242 s; the two 300-frame Lumen clips 4139 s, about 6.9 s a frame (round 2: 0.8 s).
The 3D land outside is now most of the frame cost; [landscape] measured ~4 s a frame for it alone at 1280 x 720 review quality.
`hands_r3_n13.jpg` compares hand normal 1.3 (top) and 2.0 (bottom). In Noir HandBow the lumpy rim-lit back of the wrist is only a little
softer at 1.3; part of it is the mesh and MetaHuman's own normal map.

### Does it read as a photograph? (honest review of milestone r3)

* **Noir**: still the closest. The real land in the windows (trees, fields) instead of the picture cards helps most; the wood no longer
  shows blotches. At a glance it passes for a period photograph. In HandNeck the hand still looks smooth and soft; under the raking
  backlight the hand detail shows mostly as relief.
* **Warm**: better, still a well-graded render rather than a film still. The hands now have skin variation, knuckle colour, wrinkles at
  the joints and visible nails where the fingertips face the camera (HandBow), but the shapes (soft, swollen fingers in HandNeck) and the
  even skin colour still give them away in a macro. In the wider shots the instruments read as real varnished wood.

### Open problems (round 3)

* Hands: finger shape / pose softness is beyond textures. The nails are rarely seen in the current HandNeck framing (the fingertips face
  the strings). There are no fingerprint ridges finer than the texture can hold (0.48 mm pitch at 7 texels / mm).
* Faces at mid distance and violin_right's hair: shading trims do not move them. A denser, finer custom groom (more strands at a
  smaller width, flyaways) is a [characters] job.
* Cellist's collar edge (garment build) -> [characters]. Spec `end_button` points and the cello's chamfered bridge-foot sole -> [instrument]
  (PROGRESS, 10 Dec 23:20).
* The arm under the tulle reads as glossy bronze; a net-coloured, matte tint on the shrunk arm would match the sleeve better.
* Everything is still laid over the build: after a re-dress / character rebuild rerun `ue_look_hands.py -Set "LK_ASSIGN=1"`, then
  `ue_look_apply.py`.

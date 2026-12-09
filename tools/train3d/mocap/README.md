# Quartet motion capture (GEM-X via toyxyz RGB MoCap)

Source: `T:\dt-work\gs\seg\quartet_gs.mp4` (1920x1080, 30000/1001 fps, 396 frames, static camera).
Capture model: **GEM-X** (NVIDIA, SOMA Native77 skeleton, body + fingers), run through the RGB MoCap CLI
(`T:\dt-work\mocap\toyxyz_RGBMocap`). It is the only RGB MoCap model whose files are all public; ExMR / FlowHMR
(better, especially hands) need gated files, see "Better quality" below.

## Who is who

| Folder | Person | SAM 2 object in `people_clicks.json` |
| --- | --- | --- |
| `cellist` | woman with cello, left pair, near camera | 1 `cellist` (+5 `cello`) |
| `violin_left` | man behind the cellist, left pair | 2 `violist` (+6 `viola`) |
| `viola_right` | woman, right pair, near camera | 4 `violinist 2` (+8 `violin 2`) |
| `violin_right` | curly-haired man behind her, right pair | 3 `violinist 1` (+7 `violin 1`) |

## Files

Per person (`<p>` = folder name):

| File | Content |
| --- | --- |
| `<p>/<p>.fbx` | **Use this.** 77-bone SOMA armature, T-pose rest, 396 keys on every bone, root placed in the shared world. Binary FBX 7.4 written by Blender 5.2. Also contains `<p>_joints`, a 77-vertex stick mesh skinned 1:1 to the bones (it is what makes the T-pose bind pose survive FBX; delete it after import if unwanted). |
| `<p>/<p>.bvh` | Same motion and placement as BVH (rest = SOMA native rest pose, channels `ZXY`, root has 6 channels). |
| `<p>/<p>_soma.npz` | Raw parameters and everything needed to re-derive the above (table below). |
| `<p>/<p>_native_rollout.fbx` / `.bvh` | Untouched RGB MoCap exports. Same joint rotations, but the root is the model's "world rollout": every person starts at the origin and drifts (up to ~0.5 m in 13 s). 30.000 fps stamps. For reference only. |

Shared:

| File | Content |
| --- | --- |
| `quartet.blend` | Blender 5.2 scene: the four placed armatures (+ stick meshes), `source_camera` matching `camera.json`, 29.97 fps, frames 1-396. |
| `quartet.glb` | The four armatures with one animation each (`<p>_motion`), 396 keys, 13.2 s, Y up. Loads with three.js `GLTFLoader` (use `SkeletonHelper` to see it). |
| `camera.json` | Camera of the source video in the shared world (intrinsics are GEM-X's assumption, see below). |
| `placement.json` | Per-person mean hip/head position, facing, depth, detection counts, optional `seat_level_offset_y`. |
| `check/` | Verification renders (below). |

`<p>_soma.npz` keys (N = 396 frames, J = 77 joints):

| Key | Shape | Meaning |
| --- | --- | --- |
| `body_pose` | N x 228 | SOMA local joint rotations, axis-angle, 76 joints x 3 (all joints except the root, order of `joint_names[1:]`) |
| `identity_coeffs`, `scale_params` | N x 128, N x 57 | SOMA shape (identity PCA) and bone-scale parameters, constant over the clip |
| `global_orient_cam`, `transl_cam` | N x 3 | Root orientation (axis-angle) / translation in **camera** space, as predicted (unsmoothed) |
| `global_orient_rollout`, `transl_rollout` | N x 3 | Same in the model's drifting world rollout (what RGB MoCap stores in `soma-parameters.npz`) |
| `joint_names`, `joint_parents` | J | Skeleton |
| `rest_joint_to_world` | J x 4 x 4 | Rest (bind) joint transforms of this person's shaped skeleton, Y up, floor at 0 |
| `joints_world` | N x J x 4 x 4 | Joint-to-world transforms in the **shared world** (identical to FK of `<p>.bvh` / `<p>.fbx`, checked to < 0.01 mm) |
| `joints_cam` | N x J x 4 x 4 | Joint transforms in camera space, unsmoothed |
| `root_world_from_rollout` | N x 4 x 4 | Rigid transform applied per frame to the rollout pose to get `joints_world` |
| `keypoints2d` | N x J x 3 | GEM-X 2D detections (x, y in source pixels, confidence) |
| `boxes_xyxy`, `person_detected` | N x 4, N | Person box per frame, and whether the detector saw the person (else interpolated) |
| `K`, `image_size`, `cam_to_world_R`, `cam_position_world`, `fps` | | Camera (same as `camera.json`), fps as [30000, 1001] |

These are **SOMA** parameters (NVIDIA SOMA-X), not SMPL/SMPL-X. Evaluating them needs the SOMA-X package and assets
(`toyxyz_RGBMocap\runtime_gemx`, `models\gemx\SOMA_*`); the joint transforms are already evaluated in the npz, so
usually you do not need to.

## Conventions

- **Units** metres. **Frames** 396 = source frames 0-395, one sample per source frame.
- **Frame rate** 30000/1001 = 29.97 fps (frame time 0.0333667 s) in `<p>.bvh`, `<p>.fbx`, `.blend`. In `quartet.glb` the keys are
  stamped at frame/30 (0.0333 ... 13.2 s, Blender's glTF exporter ignores the 1.001 base): play it at
  `timeScale = 1/1.001` or index by frame to stay in sync with the video. The inference
  itself ran on a clip re-stamped to exactly 30 fps, so no frames were resampled.
- **Shared world** right-handed, **+Y up**, **+X = image right**, **+Z = towards the camera** (the camera looks along -Z,
  pitched down 9.9 deg). Floor at y = 0, origin under the centroid of the four pelvises. The musicians face **-X**
  (screen-left). In Blender (Z up) this becomes x, -z, y: they face -X, the camera is at -Y looking +Y.
- **Camera** `camera.json`: `x_cam = R_world_to_cam @ (X_world - position)`, OpenCV camera axes. Position about
  (-0.23, 1.36, 3.77) m. fx = fy = 2202.9 px (vertical FOV 27.5 deg), principal point at the image centre.
- **Skeleton** SOMA Native77, root `Hips`:
  `Hips, Spine1, Spine2, Chest, Neck1, Neck2, Head, HeadEnd, Jaw, LeftEye, RightEye,`
  `Left|Right: Shoulder, Arm, ForeArm, Hand,`
  `HandThumb1-3 + ThumbEnd, HandIndex1-4 + IndexEnd, HandMiddle1-4 + MiddleEnd, HandRing1-4 + RingEnd, HandPinky1-4 + PinkyEnd,`
  `Left|Right: Leg, Shin, Foot, ToeBase, ToeEnd.`
  `Index1/Middle1/Ring1/Pinky1` are metacarpals (inside the palm). Mixamo-style names, so most retargeters auto-map body
  and fingers. Bone lengths are per person (estimated body shape).

## Importing

- **Blender 5.2, FBX**: File > Import > FBX with Scale 1, *Automatic Bone Orientation off*, *Use Pre/Post Rotation on*,
  *Ignore Leaf Bones off* (on would drop the `...End` joints), *Animation Offset 0* (keys then sit on frames 1-396).
  Set the scene to 29.97 fps (30 / base 1.001). Rest position = T-pose, pose position = animation. Or just open
  `quartet.blend`.
- **Blender, BVH**: Scale 1, Forward -Z, Up Y.
- **Retargeting to a Meshy rig**: copy rotations bone by bone relative to rest (both are T-pose-like; Meshy's rig also
  uses Hips/Spine/LeftArm... names), copy `Hips` location scaled by the leg-length ratio. The root already carries
  each person's seat position; for a different coach layout keep the rotations and the small root motion, and replace
  the mean root position (`placement.json: hips_mean`) by the seat position.
- **three.js**: `GLTFLoader` on `quartet.glb` (four clips), or `FBXLoader` / `BVHLoader` on the per-person files
  (metres, Y up, no extra scale).

## How it was made

1. SAM 2.1 masks per musician + instrument on the source view (`composite_masks.py` with `people_clicks.json`).
2. `isolate.py`: four full-frame videos, each with only one musician (the others replaced by a clean green plate).
   GEM-X in RGB MoCap captures exactly one "primary" person per video; this is what keeps identities fixed.
3. `RGBMoCapCLI.cmd reconstruct ... --model gemx --no-correction` per video, then `export --format bvh|fbx`.
4. `gemx_incam.py`: identical inference (bit-identical parameters, checked) that also keeps the camera-space root
   pose the app discards. `place.py`: camera -> world (up = the model's gravity estimate averaged over the four,
   roll set to 0 because the floor line is level in the image), root depth low-passed along the viewing ray
   (Gaussian, sigma 10 frames; lateral sigma 1 frame), BVH root channels rewritten. Joint rotations are untouched.
5. `fbx_place.py` (Blender 5.2): same root replacement on the app's T-pose FBX, exports FBX / blend / glb, re-imports
   and compares with the npz.

Scripts: `T:\dt-work\mocap\scripts\` (`run_quartet.ps1` chains all steps).

## Verification (`check/`)

- `overlay.mp4`: the delivered BVHs, forward-kinematics -> shared world -> `camera.json` -> drawn on every source frame.
- `sheet_000 ... sheet_395.jpg`, `contact_sheet.jpg`: stills of the same.
- `hands_<p>.jpg`: hand close-ups (lines = 3D result, dots = the 2D detector).
- `topdown.jpg`: top and front view of the shared world. `numeric_checks.txt`: numbers below.

Results: all four are tracked on all 396 frames with fixed identity (no swaps possible by construction, and the
reprojected heads stay on their own person). BVH FK == npz joints (0.00 mm); FBX re-imported in Blender == npz joints
(0.002 mm), T-pose rest kept.

| Person | Detector saw person | Median reprojection error vs 2D keypoints (body / fingers) | Comment |
| --- | --- | --- | --- |
| cellist | 396/396 | 13 px / 9 px | Best. Posture, fingering arm good. Bow hand lags the real hand by a few cm in places. |
| viola_right | 396/396 | 20 px / 16 px | Posture and left arm good. Bow arm good when resting on the lap; while bowing it is partly wrong (hand drawn towards the scroll). |
| violin_left | 396/396 | 18 px / 23 px | Torso, head, left (violin) arm good. Bow arm and hand are hidden behind his body: invented, almost static at the chest. Legs hidden behind the cellist: plausible guess. Root depth noisy (+-10 cm raw, smoothed). |
| violin_right | 390/396 (6 interpolated) | 20 px / 21 px | Most occluded. Left arm good, head a few cm off at times, right arm unreliable (wrong in e.g. frames ~300-395), legs guessed. |

Known limits

- **Fingers** are coarse: GEM-X sees each person as one 256x192 crop, so fingers are a plausible curled pose that
  follows the wrist, not note-accurate fingering or bow hold. Finger keypoints are low-confidence for the back players.
- **Depth and height are monocular estimates.** Hips sit 0.56-0.66 m above the floor and the two rows are 0.5-0.6 m
  apart in depth; feet of the back players float or sink by ~10 cm. `placement.json: seat_level_offset_y` gives the
  Y offset per person that would equalise hip heights (not applied).
- **Camera intrinsics are assumed** (focal = image diagonal), not calibrated: absolute distances scale with that guess.
- No foot/contact correction was applied (seated, feet static). Root depth was smoothed as described; everything else
  is the raw network output (`--gemx-smoothing off`).

## Better quality (needs files only the account holder can download)

ExMR and FlowHMR (+ HaMeR hand refinement) track hands from dedicated hand crops and are the app's best single-video
models. They need registration-gated files. Download, then import with
`T:\dt-work\mocap\toyxyz_RGBMocap\RGBMoCapCLI.cmd models import <key> <file>` (or Model Manager > Import):

| Key | File to pick | From | Used by |
| --- | --- | --- | --- |
| `flow_sam` | `model.ckpt` | https://huggingface.co/facebook/sam-3d-body-dinov3 (request access) | ExMR, FlowHMR |
| `flow_sam_config` | `model_config.yaml` | same | ExMR, FlowHMR |
| `flow_mhr` | `assets/mhr_model.pt` | same | ExMR, FlowHMR |
| `mano_right` | `mano_v1_2/models/MANO_RIGHT.pkl` from `mano_v1_2.zip` | https://mano.is.tue.mpg.de/download.php (Models & Code) | ExMR, FlowHMR + HaMeR |
| `smplx` | `models/smplx/SMPLX_NEUTRAL.npz` from `models_smplx_v1_1.zip` (SMPL-X v1.1, NPZ+PKL, 830 MB) | https://smpl-x.is.tue.mpg.de/download.php | ExMR |
| `smplh` | `smplh/neutral/model.npz` from `smplh.tar.xz` (Extended SMPL+H model, used in AMASS) | https://mano.is.tue.mpg.de/download.php | FlowHMR |

The remaining ExMR / FlowHMR files are public and `models download <key>` fetches them.

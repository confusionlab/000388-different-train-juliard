# Quartet characters and instruments

Four rigged characters (fal.ai: Nano Banana 3 sheets -> Meshy 7.5 mesh -> Meshy rigging) and six procedural
instrument/bow models (Blender 5.2). Everything is glTF 2.0 binary, metres, +Y up, characters face +Z, feet on y = 0.

## Files

| file | what |
|---|---|
| `cellist/character.glb` | cellist (woman, pillbox hat). Mesh "b" on the skeleton of rig "a" (see flaws) |
| `violin_left/character.glb` (+ `.fbx`) | man in the taupe suit |
| `violin_right/character.glb` (+ `.fbx`) | blond man in the black suit |
| `viola_right/character.glb` (+ `.fbx`) | woman with glasses, black dress |
| `cellist/character_alt_meshA.glb` | first cellist generation, native Meshy rig (hoop "earrings" artefact, bow on the hat) |
| `instruments/violin.glb`, `viola.glb`, `cello.glb` | instruments (use `violin.glb` twice) |
| `instruments/violin_bow.glb`, `viola_bow.glb`, `cello_bow.glb` | bows |
| `<person>/sheet*.png` | character sheets; used: cellist `sheet05`, violin_left `sheet02`, violin_right `sheet04`, viola_right `sheet03` |
| `<person>/view_{front,left,back,right}.png`, `face.png` | the sheet split into the views sent to Meshy |
| `<person>/meshy_*/`, `<person>/rig_*/` | raw Meshy downloads (un-rigged GLB/FBX, PBR maps, fal result json; rigged GLB/FBX) |
| `ref/` | graded 4K frames of the camera original and the per-person crops used as references |
| `check/` | verification renders (see below) |
| `scripts/` | everything that produced the above; `spend_log.jsonl` lists every successful fal call |

## Models, endpoints, settings

1. **Sheets - `google/nano-banana-3/edit`** (Nano Banana 3, released on fal 2026-12-08). Input: 4 crops per person
   (body + head close-ups from the graded 4K MXF at 10 s / 58 s / 42 s / 20 s / 30 s / 100 s). `aspect_ratio 21:9`,
   `resolution 4K` (6122x2624), `thinking_level high`, png. One row: front, left profile, back, right profile, face
   close-up; A-pose, light-grey background. Prompt and per-person descriptions are in `scripts/gen_sheet.py`.
   Iterations: cellist 02 -> 03 (hat consistent) -> 05 (no loose strands, compact rose); violin_right 02 -> 04
   (fuller face, bigger hair, grey shirt); viola_right 02 -> 03 (headband instead of a pillbox; 04 was not better).
2. **Mesh - `meshy/v7.5/multi-image-to-3d`** with the four views: `topology triangle`, `should_remesh true`,
   `target_polycount 60000`, `geometry_resolution 2k`, `texture_model meshy-7`, `texture_resolution 4k`,
   `enable_pbr true`, `pose_mode a-pose`, `image_enhancement false`, `symmetry_mode auto`.
3. **Rig - `meshy/rigging`**: `skeleton_template mixamo`, `include_fingers true`, `height_meters` as below.
   No Blender rigging was needed. Exception: Meshy rigged the second cellist mesh with "mitten" hands (one finger
   chain), so `scripts/transfer_rig.py` put that mesh on the skeleton of the first cellist rig (same proportions) and
   copied the skin weights by nearest surface (Blender data transfer, max 4 influences, normalised).
4. **Instruments** - modelled procedurally in Blender (`scripts/build_instruments.py`, `instr_common.py`,
   `instr_textures.py`), NOT generated with Meshy: the fal account ran out of balance at that point (see Spend).

## Characters

All four: one skinned mesh `Mesh_0`, 60 000 triangles, one material (opaque, double sided): base colour 4096x4096
(jpeg), metallic-roughness 2048x2048, normal 4096x4096. Root node `SmartRigArmature` (identity transform), no
animations. All vertices weighted, max 4 influences. Rest pose = A-pose (arms about 40-50 degrees below horizontal,
palms towards the thighs), legs straight, feet a little apart.

| | height (m, incl. shoes + hat/hair) | verts | joints | file size |
|---|---|---|---|---|
| cellist | 1.66 | 37 984 | 66 | 20 MB |
| violin_left | 1.80 | 39 275 | 66 | 27 MB |
| violin_right | 1.84 | 38 636 | 72 | 21 MB |
| viola_right | 1.72 | 38 258 | 66 | 20 MB |

Heights are estimates from the footage (nothing in the shot gives an exact scale); rescale the root uniformly if the
seated head height does not come out right (cellist head top should be about 1.30 m when seated).

### Skeleton (Mixamo naming, prefix `mixamorig:`)

```
Hips
 +- Spine - Spine1 - Spine2
 |    +- Neck - Head - HeadTop_End          (+ "headfront": helper leaf under Head, 9 cm in front of it)
 |    +- LeftShoulder - LeftArm - LeftForeArm - LeftHand
 |    |      +- LeftHandThumb1..4, LeftHandIndex1..4, LeftHandMiddle1..4, LeftHandRing1..4, LeftHandPinky1..4
 |    +- RightShoulder - RightArm - RightForeArm - RightHand - (same fingers)
 +- LeftUpLeg - LeftLeg - LeftFoot - LeftToeBase - LeftToe_End
 +- RightUpLeg - RightLeg - RightFoot - RightToeBase - RightToe_End
```
violin_right also has six extra hair bones under Head (`Bone_029` .. `Bone_034`); leave them at rest.
Left = the character's left (+X in glTF, since the characters face +Z).

Rest joint positions (glTF x, y-up, z; metres) - cellist / violin_left / violin_right / viola_right:
Hips y 0.90 / 0.98 / 0.98 / 0.96; Head (base of skull) y 1.39 / 1.55 / 1.57 / 1.46; LeftArm (shoulder joint)
x 0.15 / 0.17 / 0.19 / 0.13, y 1.26 / 1.38 / 1.38 / 1.34; LeftHand (wrist) x 0.31 / 0.44 / 0.39 / 0.36,
y 0.85 / 0.97 / 0.97 / 0.91; LeftUpLeg y 0.82 / 0.89 / 0.90 / 0.87; LeftLeg (knee) y 0.46 / 0.51 / 0.50 / 0.48;
LeftFoot (ankle) y 0.12 / 0.14 / 0.14 / 0.13. Full tables: `check/<person>_*_stats.json` (`rest_heads`, Blender z-up).

Retargeting notes: bone rest orientations are whatever Meshy produced (not the canonical Mixamo roll), and the rest
pose is an A-pose, not a T-pose - retarget in world space (e.g. three.js `SkeletonUtils.retarget` / per-bone
world-rotation deltas from each rig's own rest pose) rather than copying local rotations. SMPL -> Mixamo map:
pelvis->Hips, spine1/2/3->Spine/Spine1/Spine2, neck->Neck, head->Head, l_collar->LeftShoulder, l_shoulder->LeftArm,
l_elbow->LeftForeArm, l_wrist->LeftHand, l_hip->LeftUpLeg, l_knee->LeftLeg, l_ankle->LeftFoot, l_foot->LeftToeBase.

## Instruments (procedural, Blender)

Real sizes: violin body 355 mm (total 593), viola body 410 mm (total 685), cello body 755 mm (total 1.24 m + 0.30 m
endpin + collar = 1.57 m). About 18 500 triangles each; bows 624 triangles. Materials: spruce top with painted
f-holes and purfling, two-piece flamed-maple back, flamed-maple ribs/neck/scroll (three 2048-px-high jpeg base-colour
textures, clearcoat varnish), ebony, bridge, steel strings, metal. No normal maps.

Axes (glTF): the top plate / strings face **+Y**, the scroll points to **-Z**, **+X** is the treble side
(violin E string, viola/cello A string).
- `violin.glb`, `viola.glb`: origin at the bottom end of the body (end-button end), middle of the ribs - the point
  that sits against the player's neck.
- `cello.glb`: origin at the tip of the endpin (put it on the floor, then tilt).
- bows: origin on the stick at the front of the frog (thumb position); the stick runs to **-Z** (tip at
  z = -0.69 violin, -0.66 cello), the hair is on the **-Y** side.

Marker nodes (empties, children of the mesh node): instruments `grip_neck` (centre of the neck at first position:
left-hand thumb/palm), `nut`, `bridge_top`, `bow_contact` (where the hair meets the strings), `scroll`,
`body_center`; violin/viola also `chin` (on the chinrest) and `shoulder` (back plate, rests on the collarbone);
cello also `endpin_tip`, `knee_left`, `knee_right`, `chest`. Bows: `tip`, `hair_frog`, `hair_tip`, `hair_mid`, `balance`.

### Suggested attachment

- **Violin / viola**: do not parent rigidly to one bone. Per frame, put the origin about 3 cm in front of and 2 cm
  to the left of `Neck` (on the left collarbone), aim -Z (scroll) at `LeftHand` so that `grip_neck` lands in the left
  palm, and roll about that axis so +Y (strings) points up, tilted 20-30 degrees towards the player's right. A rigid
  fallback is parenting to `Spine2` (pointing 30-45 degrees left of forward, scroll slightly below horizontal).
  When the players rest (first ~90 s of the take) the instruments stand upright on the left thigh, held by the left
  hand - then parent to `LeftHand` at `grip_neck` instead.
- **Bow**: parent to `RightHand`; origin about 2-3 cm below the wrist towards the fingers, stick roughly
  perpendicular to the forearm, hair (-Y) towards the strings. Better: aim the bow so `hair_mid`..`hair_frog` passes
  through the instrument's `bow_contact` marker.
- **Cello**: endpin tip on the floor about 0.45-0.55 m in front of the hips, neck leaning back so the `chest`
  marker touches the sternum (`Spine2`) and the scroll passes the left side of the head (C peg near the left ear);
  the lower bouts sit between the knees (`knee_left` / `knee_right` near `LeftLeg` / `RightLeg` joints). Easiest:
  solve the cello from the endpin point and the `Spine2` position each frame (it barely moves), left hand on the neck.
- Which instrument: the woman on the right (`viola_right`) plays the **viola** - in the footage her instrument's
  body is about 1.29x the length of the violin held by the man behind her, more than the roughly 1.12x that her
  nearer position would explain. Both men play violins. (`tools/train3d/people_clicks.json` labels the left man
  "violist"; that label looks wrong, but I only measured the right pair.)

## Verification (`check/`)

`<person>_<tag>_body.jpg` (front / left / back / right / three-quarter), `<person>_<tag>_faces.jpg` (real reference
crop next to left profile / three-quarter / front renders), `<person>_<tag>_seated.jpg` (rig test: hips and knees
at 90 degrees, arms raised and elbows bent), `hands_test.jpg` (finger curl), `instr_*.jpg`, `meshy_a_thumbs.jpg`.
Final tags: cellist `c`, the others `a`. Rendered with `scripts/inspect_render.py` (EEVEE).

Honest likeness assessment (the footage only ever shows the players side-on, so every front face is invented by the
image model and merely plausible; the profiles are what was matched):
- **violin_left** - good. Suit, tie, pocket square, watch, shoes right; profile and three-quarter face close. Hair
  is darker, flatter and shorter than the real, fuller wavy hair; a small hair loop sticks out at the back of the head.
- **violin_right** - fair to good. Hair shape and colour, round face and suit read correctly; face is slimmer and
  more generic than the real one. He was the most occluded person in the footage.
- **cellist** - fair. Outfit (dotted sheer sleeves, pencil skirt, pumps, hat, bun) is right; the face is
  recognisably "a young East Asian woman with that hairstyle" but Meshy's texturing glamorised it (dark lipstick,
  sharper features) compared with the sheet and the real person. Thin wire-like strands remain next to the ears.
  The hat's rose is a small knot on top of the hat instead of a large rose with net at the back.
- **viola_right** - fair. Dress, pearls, shoes, hair colour with blonde ends and fringe are right. The glasses came
  out as thick dark frames (real: thin grey-teal), the headband is thicker than the real one, hair is a little short.

Rig checks: hierarchy and names as above; scale in metres; +Y up; all vertices weighted; raising the arms and
bending hips/knees to a seated pose deforms sanely on all four (shoulders and trouser knees hold up well).

## Known flaws / limitations

- **Skirts**: the cellist's pencil skirt and especially the viola player's flared mid-calf skirt are skinned to the
  thighs. Seated, the flared skirt rides up and bunches instead of draping over the knees to mid-calf as in the
  footage. Needs skirt bones / a cloth pass, or hide it with the instrument and camera angle.
- Sheer sleeves of the cellist are baked as opaque texture (skin tone painted in), no real transparency.
- Jacket hems of the men stretch a little over the thighs when seated.
- Hair, glasses, hats and jewellery are part of the single body mesh (no separate objects, no alpha hair cards).
- Cellist skin weights were transferred between two generations of the mesh; fingers curl correctly in the test but
  have not been checked in extreme poses.
- No facial rig / blendshapes, no eye bones.
- Textures are 4K per character (about 20-27 MB per GLB): downscale / KTX2-compress for the headset.
- Instruments are procedural stand-ins, clean but simpler than the real ones (f-holes are painted, not cut; plain
  scroll; no fine tuners; strings are thin 6-sided tubes; no texture on the bows).

## Spend (approximate)

Successful, billed calls: 12 x Nano Banana 3 edit (ten 4K, two 2K; one 2K result was lost to a download error),
5 x Meshy 7.5 multi-image-to-3d (4K PBR texture, 2k geometry), 5 x Meshy rigging.
- Meshy mesh: about $1.20-1.40 each -> about $6-7
- Meshy rigging: $0.20 each -> $1.00
- Nano Banana 3: billed per token ($35.29 per 1M image output tokens); per-image cost is not published, my guess is
  $0.15-0.40 per 4K sheet -> about $2-5
- **Total: roughly $9-13** (check the fal dashboard for the exact figure).

**The fal account then reported "User is locked. Reason: Exhausted balance"** (first seen when starting the
instrument sheets). The three instrument-sheet calls failed before running, so nothing was charged for them. Because
of that the instruments were modelled in Blender, and no further character iterations were possible. After a top-up,
worth redoing: viola_right (thin glasses, slimmer headband), cellist face texture, and optionally Meshy instruments
(`scripts/nb3.py` + `scripts/gen_mesh.py --pose none`).

## Round 2 (v2 files; nothing from round 1 was overwritten)

| new file | replaces | what changed |
|---|---|---|
| `viola_right/character_v2.glb` | `viola_right/character.glb` | thin grey-teal glasses, slim flat headband, longer hair, natural lips |
| `cellist/character_v2.glb` | `cellist/character.glb` | natural face, large rose on the hat, no strands at the ears |
| `instruments/violin_v2.glb`, `viola_v2.glb`, `cello_v2.glb` | `violin.glb`, `viola.glb`, `cello.glb` | Meshy-generated (real f-holes, scroll, pegs, chinrest, varnish) |
| `instruments/violin_bow_v2.glb`, `viola_bow_v2.glb`, `cello_bow_v2.glb` | `*_bow.glb` | Meshy-generated bow (one model, fitted to the three sizes) |

**Heads-up about round 1 (v1) instrument files**: in `viola.glb`, `cello.glb`, `viola_bow.glb` and `cello_bow.glb` the marker
nodes carry Blender suffixes (`grip_neck.001`, `bow_contact.002`, `hair_mid.001`, ...) because all six were built in one
Blender session; only `violin.glb` / `violin_bow.glb` have the plain names. Match by prefix, or use the v2 files, where every
marker has its plain name (`grip_neck`, `nut`, `bridge_top`, `bow_contact`, `scroll`, `body_center`, `chin`, `shoulder`,
`endpin_tip`, `knee_left`, `knee_right`, `chest`; bows `tip`, `hair_frog`, `hair_tip`, `hair_mid`, `balance`).

### How

- Sheets (`google/nano-banana-3/edit`, 4K, `scripts/round2_sheets.py`): `viola_right/sheet05.png` (sheet03 with the glasses
  removed and a slim headband), `cellist/sheet06.png` (sheet05 with a large rose and a natural face),
  `instruments/{violin,viola,cello}_sheet01.png` (front / left / back / right, from the footage crops),
  `instruments/bow_sheet01.png` (side view, 8:1). Views: `<person>/v2/`, `instruments/<kind>_views/`.
- Meshes (`meshy/v7.5/multi-image-to-3d`, same settings as round 1): characters 60k triangles / 4K textures;
  instruments `target_polycount 20000`, 2K textures, no pose mode; bow from the single side view, 6000 triangles.
  Raw downloads: `<person>/meshy_v2/`, `instruments/meshy_{violin,viola,cello,bow}/`.
- Rig (`meshy/rigging`, mixamo + fingers): `<person>/rig_v2/`.
- Clean-up in Blender (`scripts/finish_v2.py`, `transfer_rig.py`, `align_instrument.py`, `align_bow.py`), see below.
- All v2 GLBs store their textures as JPEG (quality 90, also the normal map), so they are much smaller than v1
  (characters 5 MB and 12 MB, instruments 4.8 MB, bows 2.6 MB).

### viola_right v2

- **Glasses**: Meshy turns thin frames into thick dark ones, so the sheet has no glasses and the frames are modelled in
  Blender: 1.2 mm tubes, rounded-rectangular rims 49 x 39 mm, bridge, nose-pad arms and temples running back into the hair;
  dark grey-teal, opaque, **no lenses** (avoids transparency sorting in WebXR). They are a second primitive / material
  (`glasses_frame`, 1 156 triangles) of the same skinned mesh, weighted 100 % to `mixamorig:Head`.
- **Lips**: Meshy painted dark red lipstick again; the lip area of the base-colour texture was blended to a natural tone.
- **Skeleton**: new Meshy rig. Same 66 bone names and the same parent of every bone as v1; only the order of the joints in
  the file differs (look bones up by name). Height 1.72 m as before; the character was moved so `Hips` stands at the same
  x/z as in v1. **Rest pose differs from v1**: Meshy generated this mesh with the arms held ~20 degrees forward and the
  palms turned forward instead of towards the thighs, so the rest directions of the arm, forearm and hand bones differ.
  Rest joint positions (glTF x, y, z; v1 -> v2): Hips (-0.007, 0.963, -0.011) -> (-0.007, 0.971, -0.011);
  Head y 1.463 -> 1.456; LeftArm (0.132, 1.338, -0.023) -> (0.171, 1.352, -0.046); LeftForeArm (0.248, 1.112, -0.005) ->
  (0.271, 1.135, 0.029); LeftHand (0.361, 0.910, 0.065) -> (0.358, 0.958, 0.180); legs within 1 cm. A retargeter that
  works from each rig's own rest pose handles this; one that assumes the v1 arm rest directions will be off at the arms.
- Still wrong: the earrings are large pearl drops (real: small), the frames are a simple shape, hair and headband are
  Meshy's interpretation. The flared skirt behaves exactly as in v1 (rides up when seated).

### cellist v2

- Meshy texture came out natural this time (no lipstick; softer features), the rose is a large flower at the back of the hat.
- Meshy again produced skin-coloured ribbon "strands" hanging from the ears and a hand rig with a single finger chain.
  `finish_v2.py --ear-strands` deletes the ribbons (504 thin faces; the tiny openings where they were attached are not
  filled), and `transfer_rig.py` puts the mesh on the **v1 skeleton** (weights copied by nearest surface from the first
  cellist rig, as for v1). So bone names, hierarchy, joint order, rest pose, height (1.66 m) and position are
  **identical to `cellist/character.glb`**; five-finger hands curl correctly (`check/cellist_v2_hands.jpg`).
  59 496 triangles.
- **Sleeves are still opaque**: Meshy outputs no alpha, and the sleeve is a single puffed shell with no arm geometry inside
  it, so making it translucent would show an empty tube. The skin tone and dots are painted on the sleeve texture.
- Still wrong: the face is plausible and close in profile but remains a generated face; the rose has no net.

### Instruments v2

`align_instrument.py` rotates each Meshy mesh into the v1 frame (top plate +Y, scroll -Z, +X treble), scales it so the
**body length is exactly 355 / 410 / 755 mm** (measured from the width profile), centres it, and puts the origin where v1
has it (violin / viola: bottom end of the body at mid-rib; cello: endpin tip). Meshy only made the cello's endpin collar,
so a 4 mm steel rod with rubber tip is added down to the origin (second material `cello_endpin`). Marker nodes have the same
names as v1; `bridge_top`, `bow_contact`, `nut` (height), `grip_neck`, `scroll`, `chin`, `shoulder`, `chest`, `knee_*`
were re-measured on the new mesh, so they differ from v1 by up to about 2 cm (e.g. violin `bridge_top` y 0.0594 vs 0.0665,
z -0.1638 vs -0.1600; cello `bridge_top` y 0.178 vs 0.182).

| | body | total length | max width | triangles |
|---|---|---|---|---|
| violin_v2 | 0.355 | 0.607 | 0.217 | 20 000 |
| viola_v2 | 0.410 | 0.689 | 0.248 | 20 000 |
| cello_v2 | 0.755 | 1.269 + endpin = 1.58 | 0.456 | 20 054 |

One material each (`<kind>_meshy`: base colour, metal-rough, normal; 2K). Flaws: the strings are fused ribbons rather than
round wires and partly merge with the fingerboard; f-holes are modelled as shallow recesses with dark texture, not
through-holes; the violin and viola are a little longer overall than the real 0.59 / 0.67 m because Meshy's neck is long.

### Bows v2

Meshy made the bow about twice too thick for its length, so `align_bow.py` scales it uniformly until the cross-section is
right and then stretches only the plain middle of stick and hair (not the frog / winding end or the head) to the real
length. Same frame as v1: origin on the stick at the front of the frog, stick to -Z, hair on -Y. Total lengths 0.757 /
0.754 / 0.727 m (as v1); the tip is 1.3-1.8 cm nearer than in v1 (`tip` z -0.682 / -0.676 / -0.642), and `tip`,
`hair_tip`, `hair_frog`, `hair_mid` were re-measured. 6 000 triangles, one 2K material. The three bows are the same
violin-bow model at slightly different sizes (the cello bow's bigger frog is only approximated by the larger scale).

### Checks (`check/`)

`viola_right_v2_{body,faces,seated,heads}.jpg`, `cellist_v2_{body,faces,seated,hands,heads}.jpg` (`*_v2raw_*` = Meshy
output before the clean-up), `instr_v2_{violin,viola,cello}.jpg` and `instr_v2_{violin,cello}_bow.jpg` (red balls = marker
nodes), `meshy_instr_thumbs.jpg`, `meshy_bow_thumbs.jpg`.

Likeness v1 -> v2: **viola_right** fair -> good in the features that were wrong (glasses now read as the thin teal frames
of the footage, headband slim, hair length right); the face is a different generated face from v1, comparable in
plausibility. **cellist** fair -> fair-to-good: natural skin and lips, softer profile closer to the footage, hat reads
correctly from the side; no stray geometry at the ears.

### Spend, round 2 (approximate)

6 x Nano Banana 3 edit at 4K (about $0.15-0.40 each, token-billed) -> $1-2.5; 6 x Meshy 7.5 multi-image-to-3d (about
$1.20-1.40 each) -> $7-8.5; 2 x Meshy rigging -> $0.40. **Round 2: roughly $9-11** (limit was $18).
Both rounds together: roughly $18-24. Exact figures: fal dashboard; every call is in `spend_log.jsonl` (round-2 sheet
entries carry `"round": 2`).

## Scripts (`scripts/`)

Round 2: `round2_sheets.py`, `finish_v2.py`, `head_closeup.py`, `align_instrument.py`, `align_bow.py`
(`split_sheet.py` gained an output sub-folder and a `noface` option).


`grab_frames.py`, `make_crops.py`, `heads_all.py` (references) - `gen_sheet.py`, `nb3.py`, `split_sheet.py` (sheets)
- `gen_mesh.py`, `rig.py`, `transfer_rig.py` (mesh + rig) - `inspect_render.py`, `check_sheets.py`, `glb_info.py`,
`islands.py` (verification) - `instr_common.py`, `instr_textures.py`, `build_instruments.py` (instruments) -
`fal_diag.py` (account status). All read the key from `T:\dt-work\secrets\fal_key.txt` at run time.

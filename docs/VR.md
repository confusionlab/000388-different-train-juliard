# Different Trains — stereoscopic VR from 2D footage

The footage, both the quartet clips and the archival railway films, is turned into
head-tracked stereo for Meta Quest 3 and Apple Vision Pro. Everything runs in the
browser with WebXR, so no app install is needed. The depth comes from local models
running on an RTX 5090.

```
source clip ──► depth model (local GPU) ──► per-clip disparity (.npz)
                                              │
            ┌─────────────────────────────────┴───────────────────────────────┐
            ▼                                                                 ▼
  rgbd video (colour over 8-bit depth)                      side-by-side stereo video
  └► WebXR "Depth 6DoF": GPU mesh, every eye and            └► WebXR "Stereo SBS" mode, or any
     head position renders its own correct view                 native SBS player (3840×1080 L|R)
```

## Run the demo

```
npm install
npm run dev:vr          # https://<this-PC-LAN-IP>:3881/vr.html  (self-signed HTTPS)
npm run dev             # http://localhost:3880/vr.html          (desktop preview)
```

WebXR needs a secure context. Headsets must use the HTTPS server.

| Device | Steps |
| --- | --- |
| **Meta Quest 3** | Connect to the same Wi-Fi. In Meta Quest Browser open `https://<PC-IP>:3881/vr.html`, choose *Advanced → Proceed* on the certificate warning, then press **Enter VR**. You can also use USB with `adb reverse tcp:3880 tcp:3880` and open `http://localhost:3880/vr.html`, which avoids the certificate warning. |
| **Apple Vision Pro** | In Safari open `https://<PC-IP>:3881/vr.html`, choose *Show Details → visit this website*, then press **Enter VR**. WebXR has been enabled by default since visionOS 2. Look at a button and pinch to select. |
| Desktop | Open `http://localhost:3880/vr.html`. The view sways gently ("wiggle") so the depth reads on a flat screen. Drag to look around. |

Windows Firewall must allow inbound TCP 3881 for Node, the first time only. The
PC's addresses are printed by Vite at startup. With Tailscale on both devices, the
Tailscale IP also works.

### Inside VR

A tall control panel sits to the right of the image, vertically centred at eye level and
turned to face you. Its buttons are about 8 cm tall. Select empty space to hide or show it.

* **Quest 3:** point and pull the trigger, or pinch with hand tracking. A ray and a
  cursor show where you are pointing.
* **Vision Pro (default):** native visionOS look + tap. Look at a button and tap your
  fingers together, and the button you were looking at is pressed. No custom cursor
  is drawn.
* **Head pointer (optional, Vision Pro):** the *Look+tap / Head ptr* button, or
  `?pointer=head`, switches to a cursor that is always visible and follows your head.
  Tap to press the button under it.
* **Magic Mouse / trackpad (Vision Pro):** measured on visionOS 26.5 Safari, the mouse
  sends pointer events to the page before you enter VR and none during the immersive
  WebXR session. visionOS also has no Pointer Lock API. A mouse-moved cursor is
  therefore not possible in VR. If a future visionOS forwards pointer events, the
  built-in mouse path (a cursor steered by mouse movement, click to press) takes over
  automatically.
* **Debugging input:** while the dev server runs, headsets POST their input and error
  events to `/__vrlog`, which appends them to `.work/vrlog.jsonl`.

* **Play / ⟲**: play, pause, or restart. Audio is the clip's own soundtrack.
* **Clip ◀ ▶**: the four clips.
* **Model ◀ ▶**: switch depth model live at the same timestamp. This is the in-headset A/B comparison.
* **Depth 6DoF / Stereo / Flat**: real-time depth mesh, pre-rendered SBS, or the original 2D image.
* **Depth − +**: stereo strength. 0 is a flat card, 1 is the reconstructed depth, 2 is exaggerated.
* **Far / Near**: scales the whole scene around you.
* **Recenter**: puts the image straight ahead of your current head pose.
* **Hard / Soft / Splat edge**: how the frame border blends into the surroundings. See Presentation effects below.
* **Void / Extend / 360° Env**: what surrounds the frame.

On the desktop page, the same choices are the **Edge** and **Backdrop** menus (keys `E` and `B`). Both are
also URL parameters: `?edge=soft&backdrop=extend`.

## Rendering modes

**Depth 6DoF (default).** `<model>_rgbd.mp4` stacks colour over 8-bit disparity
(near = white). Packing both in one video keeps them frame-locked. A
480×270-segment mesh is displaced in the vertex shader. Each vertex moves along its
camera ray to Z = 1/disparity, mapped to 1.3–7 m. The viewer starts at the virtual
camera position, so the image is undistorted from there. Moving your head gives real
parallax. The **layered edges** option prevents the usual "rubber sheet" stretching
at silhouettes. It drops the front-layer triangles that span a depth jump. A second,
back layer then fills the gap with min-filtered (background) depth, coloured from the
nearest true background pixel.

**Stereo SBS.** `<model>_sbs.mp4` is a 3840×1080 left|right pair rendered offline in
`tools/vr/build_vr_media.py`. That script does z-buffered forward warping on the GPU
with background-side hole filling. The total disparity range is 3% of the width, and
the convergence plane sits behind the musicians. In WebXR each half goes only to the
matching eye (three.js layers 1/2). The same file plays in native SBS players.

**Stereo depth and Pop-out (live).** Every stereo source (StereoPilot, its parallel and AI-upscale variants,
and the depth-warped VDA pair) also has a `<model>_sbsd.mp4`. It is the same pair plus a strip below it with
each eye's disparity (x_left − x_right, ±64 px, `tools/vr/make_sbsd.py`). Flow disparity between the two eyes
gives the scale and offset. The sharp, temporally stable Video Depth Anything map gives the shape, fitted
robustly frame by frame and re-projected for the right eye. In the headset, each eye is resampled so that the
disparity becomes `gain · d + pop` (fixed-point backward warp in the fragment shader), so the depth can be
turned up live:

* **Stereo depth** (default 1.0, range 0.25–2.5) is normalised per source. At 1.0, every source spans the same
  strong range, 2.2% of the image width between its far (p2) and near (p98) disparity. StereoPilot alone spans
  only about 0.9%, which is why it felt subtle.
* **Pop-out**: by default, convergence is set automatically so the nearest subjects sit about 1% of the width
  in front of the screen and the rest of the scene recedes behind them. The slider shifts this from −3% to
  +3%.
* In VR: the panel's **Depth −/+** changes stereo depth in Stereo mode, and **Pop −/+** changes pop-out. On the
  desktop page they are the **Stereo depth** and **Pop-out** sliders (URL `?sg=&pop=`).

## Presentation effects

Both effects work in every mode (Depth 6DoF, Stereo SBS, Flat) and can be switched independently.

**Edge.** In soft and splat modes, each side fades over its own band, rounded where two bands meet. **Edge
crop** sets how far each band reaches in, in image-height units: default top 0.12 (so faces stay clear), and
bottom, left and right 0.30. A value of 0 leaves that side crisp. On the desktop these are the four Edge crop
sliders (URL `?crop=t,b,l,r`); in VR, the panel's Edge crop rows (Top/Bot/Left/Right −/+).

* **Hard**: a thin 2% feather at the frame edge (the original look).
* **Soft** (default): a Vision-Pro-style cloudy fade. Over a band 30% of the image height wide, a 16-tap
  golden-angle disc blur grows toward the outside while alpha falls off and a faint mist lifts the colour. The
  boundary is pushed inward by slowly drifting fbm noise, so it reads as cloud rather than a vignette.
* **Splat**: the border dissolves into 14,000 Gaussian splats. Each particle is born on the rounded outline
  inside the band, takes the video colour of its birth pixel every frame, drifts outward while it grows, and
  fades (isotropic Gaussian footprint, `exp(-4.5 r²)`). In Depth 6DoF the splats sit at the reconstructed depth
  of their pixel, so the halo has real stereo depth. Meanwhile the image itself breaks up in noisy blotches
  toward the edge.

**Backdrop.**

* **Void**: the dark room with a floor glow.
* **Extend** ("infinite edges"): every frame, the visible image is reduced to a blurred 48×27 texture. A
  sphere around the viewer samples it clamp-to-edge by viewing angle, so each direction takes the colour of
  the nearest edge of the frame, and the world looks like the picture continuing forever instead of black.
  The left and right edge colours meet behind you, and the top and bottom rows fade to their average toward
  the zenith and the floor, so there is no pinch. It follows the video live; combined with the soft edge, the
  frame has no visible border at all.
* **360° Env**: a static equirectangular panorama per clip (`public/vr/env/<clip>.jpg`), generated with an
  image model to extend the place shown in the footage. It is oriented with its centre behind the video, and
  sized just beyond the clip's far depth. `make_manifest.py` adds `env` to a clip when its image exists, and the
  option stays greyed out until then.

  The shipped panoramas come from a **general-purpose image model, FLUX 3 Image Klein** (Black Forest Labs, open
  weights, run locally; FLUX Kommunity License). No panorama-specialised model is involved. For each clip,
  `tools/vr/runners/run_flux3_env.py` builds a 2:1 equirect canvas: the reference frame is projected at its
  viewer size (68° wide, centred), the rest of the sphere is filled with its blurred edge colours, and the
  frame's border is feathered for the USA clip. FLUX's editing mode then outpaints the canvas from a
  hand-written full-scene caption, taking the role of the model's own 18.8 GB prompt upsampler, which is
  skipped. Each panorama takes about 35 s at 2048×1024 and peaks at 28.5 GB of VRAM on the 5090.
  `make_env.py` wraps the seam, calms the poles, and upscales to 4096×2048. Seeds, captions and settings are
  in `public/vr/env/prompts.json`.

  **Alignment.** FLUX re-renders the whole canvas, so it does not keep the frame where it was placed. The colour
  quartet came back zoomed 1.28× and Southampton 1.35×, which made the surroundings fail to continue the video.
  `tools/vr/align_env.py` renders each panorama through the reference frame's own camera (68°, same aspect),
  fits a homography to the frame with SIFT and RANSAC, and remaps the panorama so the generated scene lands
  exactly around the video. The correction is full up to 50° from straight ahead and eases out by 85°. The
  script then pastes the real reference frame in with a multi-band blend. Match (NCC with the frame) went from
  0.39 to 0.86 for the colour quartet and from 0.57 to 0.95 for Southampton; the b/w quartet and USA were
  already aligned (0.96, 0.97). The viewer keeps the alignment when the image is resized: the front of the
  panorama is zoomed by the same perspective factor. Limits: a clip with several shots (usa_1940s) gets one static scene that
  matches the shot it came from, and the backdrop has no stereo depth (it sits at the clip's far distance).

  ```
  <work>/envs/flux3/Scripts/python.exe tools/vr/runners/run_flux3_env.py [clip ...] [--seed N] [--feather 0.35]
  ```

  Alternative, panorama-specialised and hosted: **Blockade Labs Skybox AI**, via `tools/vr/skybox_ai.py` (needs an
  API key). In the default mode,
  Model 4 "Image2Pano" takes each clip's reference frame (`tools/vr/env_refs/<clip>.jpg`) and builds the full
  360° scene around it. Without Model 4 access, it falls back to the text prompts in `tools/vr/env_prompts.json`
  on Model 3. The API key comes from `BLOCKADE_API_KEY`: the environment variable, `setx` (the Windows user
  environment is read directly), or `C:/Users/Kiha Ahn/code/dt-work/secrets/blockade_api_key.txt`.

  ```
  python tools/vr/skybox_ai.py check                # key + plan check, lists styles, no credits used
  python tools/vr/skybox_ai.py generate --dry-run   # show what would be sent
  python tools/vr/skybox_ai.py generate             # all four clips: generate, download, install, manifest
  python tools/vr/skybox_ai.py generate usa_1940s --mode prompt --style <id>
  ```

  Each result goes through `make_env.py` into `public/vr/env/<clip>.jpg`. What was generated, and from what, is
  recorded in `public/vr/env/prompts.json`. The Skybox depth map is kept in `.work/env_gen/`. Any other
  panorama image can be installed with `python tools/vr/make_env.py --in <image> --clip <clip>` (2:1 crop,
  seam wrap, pole fix).

## Depth model comparison

`compare.html` shows a synchronized depth grid per clip, the metrics, and links that
open each model in VR. All models ran locally on the RTX 5090 (torch 2.14 + cu130):

| id | Model | Type |
| --- | --- | --- |
| `vda_l` | [Video Depth Anything](https://github.com/DepthAnything/Video-Depth-Anything) ViT-L | video (temporal head) |
| `depthcrafter` | [DepthCrafter](https://github.com/Tencent/DepthCrafter) | video diffusion (SVD) |
| `dvd` | [DVD](https://github.com/EnVision-Research/DVD) | deterministic video diffusion prior |
| `da3` | [Depth Anything 3](https://github.com/ByteDance-Seed/Depth-Anything-3) | multi-view geometry |
| `dav2_l` | Depth Anything V2 Large | per-frame baseline |
| `depthpro` | Apple Depth Pro | per-frame, metric |

Metrics are computed on clip-normalised disparity. There is no ground truth for this
footage, so they are proxies:

* **Flicker**: optical-flow-compensated temporal difference ×100. Lower is steadier. In VR, flicker reads as the scene breathing.
* **Edge F1**: agreement between strong depth edges and image edges. Higher means cleaner silhouettes in stereo.

| Model | Quartet (colour) flicker / edge | Quartet (b/w) flicker / edge | USA 1940s flicker / edge | Southampton 1944 flicker / edge | 1080p speed | peak VRAM |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Video Depth Anything L ★ | 0.29 / 0.37 | 0.47 / 0.45 | 0.69 / 0.40 | **0.26** / 0.36 | 6.7 fps | 22 GB |
| DepthCrafter | **0.27** / 0.43 | **0.38** / 0.41 | 0.81 / 0.36 | 0.45 / 0.27 | 2.9 fps | 27 GB |
| DVD | 0.32 / 0.47 | 0.50 / 0.52 | **0.65** / 0.41 | 0.31 / 0.27 | 3.9 fps | 13 GB |
| Depth Anything 3 | 0.46 / 0.30 | 0.96 / 0.39 | 1.07 / 0.26 | 0.39 / 0.30 | 2.9 fps | 18 GB |
| Depth Anything V2 L | 3.98 / 0.39 | 2.21 / 0.48 | 0.80 / 0.38 | 0.43 / 0.34 | 14.9 fps | 10 GB |
| Depth Pro | 4.78 / 0.36 | 9.11 / 0.32 | 6.16 / 0.21 | 2.35 / 0.30 | 6.7 fps | 4 GB |

Bold marks the steadiest model on each clip. Speed and VRAM are for the 1080p quartet clip. The archival clips
are 720×540, and VDA runs on them at about 21 fps.

**Recommendation: Video Depth Anything L (`vda_l`) on every clip.** It is the default in the viewer, and its SBS
files are pre-rendered.

* It is the steadiest or close to it on all four clips (0.26–0.69). The per-frame models flicker 5–20× more
  on the quartet clips; Depth Pro reaches 4.8–9.1. In a headset that reads as the room breathing.
* It is the only diffusion-free video model, and the fastest of them (6.7 fps at 1080p). It handles any length.
* Visually it is the most robust. It keeps the carriage windows deep, and it mostly ignores the burned-in
  timecode and "shutterstock" watermarks. DepthCrafter pushes those watermarks forward as floating text, and it
  flattens the windows onto the wall plane.

Runners-up:

* **DepthCrafter** is the steadiest on the quartet clips and has crisp silhouettes. It is weaker on grainy
  archival film (watermarks pop out, the tree is too near), and it needs 27–30 GB of VRAM.
* **DVD** has the cleanest depth edges on the quartet clips (edge F1 up to 0.52). Its 81-frame windows drift
  in scale (quartet_bw, europe_1944), and it jumps once in usa_1940s.
* **Depth Anything 3** produces metric multi-view depth with little contrast on this footage. The quartet
  scene spans only 4–5 m, and on the river shots it is nearly flat.
* **Depth Anything V2 / Depth Pro** are per-frame only. They are good stills but flicker as video.

Every model stays switchable in the headset (Model ◀ ▶), so you can judge them yourself.

## Direct stereo without a depth map (StereoPilot)

Every model above makes a depth map, and the stereo is then derived from it. For comparison,
[StereoPilot](https://github.com/KlingTeam/StereoPilot) (Kling Team, Dec 2025, MIT) skips depth entirely. It is
Wan2.1-T2V-1.3B, a video diffusion transformer, fine-tuned on 3D films and Stereo4D. It maps the source
(left-eye) video to the **right-eye video in one forward pass**, with no depth estimation, warping, inpainting,
or iterative denoising. It ran locally on the 5090 with about 12 GB of VRAM, at roughly 5–7 frames/s at 480p.

| id | Model | Output |
| --- | --- | --- |
| `stereopilot` | StereoPilot, "3D movie" domain (converged rigs, the reference default) | right eye; the subject sits on the screen plane and the background behind it |
| `stereopilot_sr` | `stereopilot` with the right eye upscaled by **SeedVR2-7B** | right eye at 1908×1080, so both eyes are native-sharp |
| `stereopilot_par` | StereoPilot, "Stereo4D" domain (parallel rig) | right eye; zero disparity at infinity, re-converged with one constant shift so the median depth sits on the screen |

Both appear in the viewer's model list as **stereo only**. They have no depth map, so there is no Depth 6DoF
mode, no head-motion parallax, and no Depth −/+ strength control. The stereo strength is whatever the model
learned. The measured disparity range is about 0.8–2% of the frame width, gentler than the 3% the
depth-based SBS uses. Each clip's `public/vr/media/<clip>/stereopilot*.json` records the measured disparity
percentiles, the runner timings, and the prompt.

What this changes compared with depth → warp:

* The model paints the disoccluded side of every silhouette itself (cello necks, bows, heads against windows),
  so there are no stretched "rubber sheet" fills.
* Reflections, glass, and smoke get plausible stereo. A single depth value per pixel can't represent these.
* The trade-off: the right eye is generated at 848×480 (16:9) or 640–656×480 (4:3).
  `tools/vr/build_direct_sbs.py` upscales it and borrows only the high-frequency texture of the 1080p left eye
  through dense optical flow. Pixels that fail a forward/backward check, such as disocclusions, keep the
  model's own pixels. The model's geometry and fills are unchanged, and both eyes are equally sharp.

**AI upscale (`stereopilot_sr`).** This variant replaces the flow-based detail transfer with
[SeedVR2](https://github.com/ByteDance-Seed/SeedVR) 7B (ByteDance, Apache-2.0, fp8 mixed weights). SeedVR2 is a
one-step diffusion video restorer that works on 33-frame batches with a 4-frame overlap, so detail stays
consistent over time. It runs through the numz/ComfyUI-SeedVR2_VideoUpscaler CLI in
`tools/vr/runners/run_seedvr2.py`, at about 0.8 frames/s on the 5090. It produces much more real-looking
texture than the left-eye detail borrow, for example velvet pile and bow hands. The trade-off: the detail is
synthesised for the right eye alone, so very fine texture doesn't always match the left eye exactly. The
measured disparity statistics are the same as the non-upscaled version, so the stereo geometry is unchanged.

How the runner differs from the reference `sample.py` (which takes exactly 81 frames at 16 fps, center-cropped):
it keeps every frame at the native frame rate, runs 81-frame windows with 20-frame cross-fades for long clips,
resizes instead of cropping, frees the T5 text encoder before the DiT loads, and replaces flash-attn with
PyTorch SDPA. The right eye's motion-compensated flicker is within about 0.5 grey levels of the source's,
with no spikes at window joins.

```
python tools/vr/runners/run_stereopilot.py <work>/clips/*.mp4 [--domain 0 --tag stereopilot_par]
python tools/vr/build_direct_sbs.py --clip <work>/clips/<clip>.mp4 \
       --right <work>/stereo/stereopilot/<clip>_right.mp4 --meta <work>/stereo/stereopilot/<clip>.json \
       --model stereopilot --out public/vr/media                      # add --hit median for stereopilot_par
<work>/envs/seedvr2/Scripts/python.exe tools/vr/runners/run_seedvr2.py quartet_color quartet_bw usa_1940s europe_1944
python tools/vr/build_direct_sbs.py --clip <work>/clips/<clip>.mp4        --right <work>/stereo/stereopilot_sr/<clip>_right.mp4 --model stereopilot_sr --out public/vr/media
```

SeedVR2 setup: clone numz/ComfyUI-SeedVR2_VideoUpscaler into `<work>/models/SeedVR2`, then put
`seedvr2_ema_7b_fp8_e4m3fn_mixed_block35_fp16.safetensors` (AInVFX/SeedVR2_comfyUI) and `ema_vae_fp16.safetensors`
(numz/SeedVR2_comfyUI) into its `models/SEEDVR2/` folder.

StereoPilot setup: clone the repo into `<work>/models/StereoPilot`, then put `StereoPilot.safetensors`
(KlingTeam/StereoPilot) into `ckpt/`. Into `ckpt/Wan2.1-T2V-1.3B/`, put `Wan2.1_VAE.pth`,
`models_t5_umt5-xxl-enc-bf16.pth`, `config.json`, and `google/umt5-xxl/` from Wan-AI/Wan2.1-T2V-1.3B. The
5.7 GB base DiT is not needed, because the StereoPilot checkpoint contains the full transformer.

### Wider stereo from StereoPilot itself (`stereopilot_wide`, the default view)

StereoPilot has no depth or baseline input. Its only controls are the video, a caption and the domain switch,
and it always produces one learned camera step to the right. A mirror trick doubles the baseline with the model
painting every disocclusion, instead of warping:

    right = SP(source)                  one step right of the original camera
    left  = flip(SP(flip(source)))      one step left
    pair  = (left, right)               2x baseline, centred on the original camera

`tools/vr/build_wide_sbs.py` pairs the two generated eyes. Each is upscaled from 848×480 with the same flow-based
detail transfer from the 1080p source (detail confidence 0.98). Measured disparity range is 1.6–3.1% of the width
against 0.8–1.5% for the single-step pair. `make_sbsd.py` warps the Video Depth Anything guide into the generated
left eye (flow left → source) before fitting, so the live depth strip lines up. At Stereo depth 1.0 the viewer
then needs about half the warp the plain StereoPilot pair needs; the slider label shows the warp factor, e.g.
`1.00 (×2.0)`. With no `mode`/`model` in the URL, the viewer opens in Stereo mode on this model.

Both eyes were generated from the same cached caption embeddings (`--ctx-cache`, `<work>/stereo/_ctx/<clip>.pt`).
The 11 GB T5 encoder had been removed to free disk space, so the captions were encoded once with Kijai's fp8 T5
(`--t5 …/umt5-xxl-enc-fp8_e4m3fn.safetensors`, then deleted). Against the original bf16 run that reproduces the
right eye at 42 dB PSNR; a zero caption only reaches 36 dB and gives about 10% less disparity. With the cache in
place the runner never loads T5.

```
ffmpeg -i <work>/clips/<clip>.mp4 -vf hflip <work>/clips_mirror/<clip>.mp4
run_stereopilot.py <work>/clips/<clip>.mp4        --tag stereopilot_wide_r
run_stereopilot.py <work>/clips_mirror/<clip>.mp4 --tag stereopilot_mirror
python tools/vr/build_wide_sbs.py --clip <work>/clips/<clip>.mp4     --right <work>/stereo/stereopilot_wide_r/<clip>_right.mp4     --mirror-right <work>/stereo/stereopilot_mirror/<clip>_right.mp4 --model stereopilot_wide --out public/vr/media
python tools/vr/make_sbsd.py public/vr/media/<clip>/stereopilot_wide_sbs.mp4
```

## Rebuild from scratch

Python 3.12 with CUDA PyTorch. Each third-party model has its own venv. The runner
scripts are in `tools/vr/runners/`, and each writes `depth/<model>/<clip>.npz` with
`disp` as float16 (T, H, W), larger = nearer.

```
python tools/vr/prepare_clips.py <downloads> <work>/clips          # trim, deinterlace, crop bars
python tools/vr/runners/run_<model>.py <clips...>                   # per-model venv; see DEPTH_SPEC.md
python tools/vr/build_vr_media.py --clip <work>/clips/<clip>.mp4 \
       --depth <work>/depth/<model>/<clip>.npz --model <model> --out public/vr/media [--sbs]
python tools/vr/compare_depth.py --clip <work>/clips/<clip>.mp4 --depth-root <work>/depth \
       --models vda_l depthcrafter dvd da3 dav2_l depthpro --out public/vr/media
python tools/vr/make_manifest.py public/vr/media
node tools/vr/check_vr.mjs http://localhost:3880                    # browser smoke test
```

Clip definitions (titles, sources, trims, recommended model) live in `tools/vr/clips.json`.

# The quartet in a 3D carriage (WebXR)

`train.html` puts the green-screen quartet into a fully modelled railway coach. The musicians are
stereoscopic video, and everything around them is real 3D geometry. You stand in the aisle, and the coach
has true 6DoF depth: walk, lean and look around, with the footage's look kept (warm, slightly faded, grainy).

```
npm run dev:vr            # then on the headset: https://<PC-IP>:3881/train.html
```

Headset controls: trigger or pinch plays and pauses; squeeze recenters. The view is recentred on entering VR.
On the desktop page there are Grade, Exposure, Speed (landscape) and Quartet toggles.

## The coach (`tools/train3d/build_coach.py`, Blender 5.2)

The coach is procedural, modelled on the carriage in the quartet composite:

* olive mohair high-back two-seat benches on greige steel frames, with aisle straps, armrests, chrome grab
  handles, pedestal legs and wall rails
* cream walls and window posts, and an olive-brown lower wall with louvred heater grilles
* steel-framed windows with four-pane transoms and latches
* luggage racks with canvas nets, a curved ceiling with globe lamps, end walls with doors
* a worn plank floor

It is 14 m long with 26 benches, about 420k triangles, and textured with the repo's PBR textures
(`public/textures`). Tints and contrast are baked into texture copies, so they survive glTF export.

**Photoreal lighting at headset frame rates.** All static surfaces are joined into one mesh with a second
UV set. Cycles path-traces the coach's diffuse lighting (soft sky through the windows plus the lamps, four
bounces, 384 samples) into a 4096² lightmap, `tools/train3d/encode_lightmap.py`. The headset draws
albedo × baked irradiance with unlit materials, so it looks path-traced for almost no GPU cost.

```
blender --background --factory-startup --python tools/train3d/build_coach.py -- --samples 384 --lm 4096
python tools/train3d/encode_lightmap.py .work/train3d/coach_lightmap.exr public/train/coach_lightmap.jpg
blender ... --python tools/train3d/build_coach.py -- --no-bake --preview   # quick Cycles still, no bake
```

**Windows.** A motion-blurred countryside scrolls past. It is sampled along each view ray against a plane
30 m outside each window wall, so it has parallax as you move. It is hazy and bluish-white like the
composite's windows. The Speed slider sets the train speed.

**Look.** A film grade runs in every material, including the people and the windows, so it also works in
VR where post-processing is not available. It is slightly desaturated and warm, with lifted blacks, soft
whites, and 24 fps grain.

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
5. **Pack.** `tools/train3d/pack_people.py`: one H.264 at 3840×2160, with colour on top (L|R, graded out of
   the flat camera log) and the matte below (L|R). Colour, matte and both eyes stay frame-locked on every
   headset, with no VP9 or HEVC alpha needed.

**Placement** (`public/train/people.json`). The cellist's seated height (880 px ≈ 1.30 m) gives the scale:
the frame is 2.84 × 1.60 m at the musicians' depth. The folding-chair seats then land at 0.47 m, matching
the coach cushions (0.46 m). The pairs sit 1.19 m apart on set but the coach rows are 1.0 m apart, so each
pair is its own layer (a rectangle of the frame) seated on its own bench. Both layers sit just in front of
the aisle armrests, with the aisle-seat players' knees in the aisle. Each eye sees only its own view
(three.js layers 1 and 2).

```
ffmpeg -ss 94.0 -t 13.3 -i 287_0880.MXF -filter_complex "[0:v:0]crop=3840:2160:128:0,scale=1920:1080:flags=lanczos[v];..." seg/quartet_gs.mp4
run_stereopilot.py seg/quartet_gs.mp4 --tag gs_right ; run_stereopilot.py mirror/quartet_gs.mp4 --tag gs_mirror
python tools/vr/build_wide_sbs.py --clip seg/quartet_gs.mp4 --right .../gs_right/quartet_gs_right.mp4 \
    --mirror-right .../gs_mirror/quartet_gs_right.mp4 --model gs_wide --out wide
python tools/train3d/chair_hint.py seg/eye_L.mp4 seg/chairs.json seg/hint_L.mp4 --src seg/quartet_gs.mp4   (and R)
CorridorKey2.0/venv/Scripts/python infer.py --input seg/eye_L.mp4 --hint_video seg/hint_L.mp4 \
    --hint_quality 0.9 --despill_strength 0.85 --outputs alpha fg --crf 12 --output_dir ck_L        (and R)
python tools/train3d/pack_people.py --fg-l ck_L/eye_L_fg.mp4 --a-l ck_L/eye_L_alpha.mp4 \
    --fg-r ck_R/eye_R_fg.mp4 --a-r ck_R/eye_R_alpha.mp4 --audio seg/quartet_gs.mp4 --out public/train/quartet_stereo.mp4
```

Working files live in `T:\dt-work\gs` (the T5 SSD). `dt-work` is a junction to `T:\dt-work`.

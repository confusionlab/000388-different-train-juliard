"""360° backdrops with a general-purpose image model: FLUX 3 Image Klein (Black Forest Labs, open weights).

No panorama-specialised model is involved. For each clip:
  1. a 2:1 equirectangular canvas is built: the clip's reference frame (tools/vr/env_refs/<clip>.jpg) is
     projected onto the sphere at the size it has in the viewer (68° wide, centred straight ahead), and the
     rest of the sphere is filled with the frame's blurred edge colours (like the viewer's Extend backdrop);
  2. FLUX 3 Image Klein (editing mode, the canvas as reference) outpaints it into a full 360° scene, from a
     hand-written full-scene caption (the role of the model's own prompt upsampler, which is skipped);
  3. tools/vr/make_env.py wraps the seam, calms the poles and installs public/vr/env/<clip>.jpg.

  <work>/envs/flux3/Scripts/python.exe tools/vr/runners/run_flux3_env.py [clip ...] [--seed 1] [--steps 16]
      [--width 2048] [--fov 68] [--tag flux3]

Weights: unsloth/flux-3-image-klein-FP8 (ungated mirror of the BF16 diffusers folders) in
<work>/models/flux3-klein, with modular_model_index.json pointed at that folder. FLUX Kommunity License.
"""
import argparse
import json
import math
import subprocess
import sys
import time
from pathlib import Path

import cv2
import numpy as np
import torch
from filelock import FileLock
from PIL import Image

HERE = Path(__file__).resolve().parent
VR = HERE.parent
ROOT = VR.parent.parent
GEN = ROOT / ".work" / "env_gen"
WEIGHTS = "C:/Users/Kiha Ahn/code/dt-work/models/flux3-klein"
GPU_LOCK = "C:/Users/Kiha Ahn/code/dt-work/gpu.lock"

# Full captions, written the way FLUX 3's prompt upsampler writes editing instructions (system_prompts["i2i"]).
CAPTIONS = {
    "quartet_color": (
        "Outpaint the first image into one complete 360-degree equirectangular panorama of the inside of the same "
        "vintage railway passenger carriage, in the same modern colour film look with warm soft light and fine grain. "
        "Keep the photograph in the centre exactly where and how large it is: the string quartet seated on olive velvet "
        "high-back bench seats in front of cream-framed windows with a motion-blurred teal landscape outside. Replace the "
        "blurred colour field around it with the continuation of the carriage: the same row of windows and seats running "
        "left and right along the wall, the aisle and a matching row of empty seats and windows behind the viewer, a curved "
        "cream ceiling with small round lamps and luggage racks overhead, and a worn brown wooden floor below. The horizon "
        "runs straight across the vertical middle, verticals bend as in an equirectangular projection, and the left and "
        "right edges of the image join seamlessly. No additional people in the new areas."
    ),
    "quartet_bw": (
        "Outpaint the first image into one complete 360-degree equirectangular panorama of the inside of the same old "
        "railway carriage, in the same high-contrast black-and-white film look with heavy coarse grain and deep blacks. "
        "Keep the photograph in the centre exactly where and how large it is: dark silhouetted musicians and seats against "
        "blown-out white windows. Replace the blurred field around it with the continuation of the carriage: silhouetted "
        "high-back seats and thick dark window frames with glowing white daylight running left and right, the opposite row "
        "of seats and bright windows behind the viewer, a dim curved ceiling with luggage racks above, and a dark floor "
        "below. Monochrome only. The horizon runs straight across the vertical middle, the projection is "
        "equirectangular, and the left and right edges join seamlessly. No additional people in the new areas."
    ),
    "usa_1940s": (
        "Outpaint the first image into one complete 360-degree equirectangular panorama of the same place, in the same "
        "faded 1940s Kodachrome 16mm look with a teal-cyan cast, soft contrast and fine grain. Keep the photograph in the "
        "centre exactly where and how large it is: a river and flat green fields with a leafy tree and a distant "
        "streamlined train under a pale blue sky. Replace the blurred colour field around it with the continuation of the "
        "landscape: a double-track mainline on grey ballast running left to right in the foreground, flat fields and lines "
        "of dark trees to both sides, rolling grassland with telegraph poles along a gravel road behind the viewer, a big "
        "pale blue sky with white cumulus clouds overhead, and gravel and dry grass below. The horizon runs straight across "
        "the vertical middle, the projection is equirectangular, and the left and right edges join seamlessly. The "
        "photograph has no frame or border: its sky, fields and trees continue directly into the new areas with the same "
        "colour and brightness. No text, no people."
    ),
    "europe_1944": (
        "Outpaint the first image into one complete 360-degree equirectangular panorama of the same railway yard, in the "
        "same black-and-white 1944 newsreel look with soft focus and film grain. Keep the photograph in the centre exactly "
        "where and how large it is: a long dark passenger coach on the tracks with soldiers at its windows and door, a pale "
        "classical station building behind it, and rubble and stacked stone blocks in the foreground. Replace the blurred "
        "field around it with the continuation of the yard: the coach and further coaches running off to the left and "
        "right, curving sidings and ballast, a brick wall, a signal post and a few bare trees behind the viewer, an overcast "
        "pale grey sky above, and rails, sleepers and rubble below. Monochrome only. The horizon runs straight across the "
        "vertical middle, the projection is equirectangular, and the left and right edges join seamlessly. No text or "
        "watermark, no additional people in the new areas."
    ),
}


def equirect_canvas(ref_bgr, W, fov_deg, feather=0.0):
    """Project a planar frame onto a W x W/2 equirect at its viewer size; fill the rest with edge colours."""
    H = W // 2
    h0, w0 = ref_bgr.shape[:2]
    tan_x = math.tan(math.radians(fov_deg) / 2)
    tan_y = tan_x * h0 / w0
    lon = (np.arange(W) + 0.5) / W * 2 * math.pi - math.pi      # -pi..pi, 0 = straight ahead (image centre)
    lat = math.pi / 2 - (np.arange(H) + 0.5) / H * math.pi      # +pi/2 top .. -pi/2 bottom
    lon, lat = np.meshgrid(lon, lat)
    x, y, z = np.cos(lat) * np.sin(lon), np.sin(lat), np.cos(lat) * np.cos(lon)   # z = forward
    front = z > 1e-6
    u = np.where(front, x / np.maximum(z, 1e-6) / tan_x, 9.0)   # -1..1 inside the frame
    v = np.where(front, y / np.maximum(z, 1e-6) / tan_y, 9.0)
    inside = (np.abs(u) <= 1) & (np.abs(v) <= 1)
    # "infinite edges" fill: clamp to the frame by angle, on a small blurred copy (as in the viewer)
    small = cv2.GaussianBlur(cv2.resize(ref_bgr, (64, int(64 * h0 / w0)), interpolation=cv2.INTER_AREA), (0, 0), 1.5)
    th_h, th_v = math.atan(tan_x), math.atan(tan_y)
    uc = np.clip(0.5 + 0.5 * lon / th_h, 0, 1)
    vc = np.clip(0.5 - 0.5 * lat / th_v, 0, 1)
    fill = cv2.remap(small, (uc * (small.shape[1] - 1)).astype(np.float32), (vc * (small.shape[0] - 1)).astype(np.float32),
                     cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
    fill = cv2.GaussianBlur(fill, (0, 0), W / 60)
    fill = (0.55 * fill + 0.45 * ref_bgr.reshape(-1, 3).mean(0)).astype(np.uint8)  # a hint, not streaks
    mx = ((u + 1) / 2 * (w0 - 1)).astype(np.float32)
    my = ((1 - (v + 1) / 2) * (h0 - 1)).astype(np.float32)
    proj = cv2.remap(ref_bgr, mx, my, cv2.INTER_LANCZOS4, borderMode=cv2.BORDER_REPLICATE)
    if feather > 0:  # dissolve the photo's border into the fill so the model sees no frame to keep
        e = np.clip(np.minimum(1 - np.abs(u), 1 - np.abs(v)), 0, 1)
        al = np.clip(e / feather, 0, 1)[..., None]
        al = al * al * (3 - 2 * al)
        out = (proj.astype(np.float32) * al + fill.astype(np.float32) * (1 - al)).astype(np.uint8)
    else:
        out = np.where(inside[..., None], proj, fill)
    return out, inside


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("clips", nargs="*")
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--steps", type=int, default=16)
    ap.add_argument("--width", type=int, default=2048)
    ap.add_argument("--fov", type=float, default=68.0)
    ap.add_argument("--feather", type=float, default=0.0, help="dissolve the reference border into the fill (fraction of half-size)")
    ap.add_argument("--tag", default="flux3")
    ap.add_argument("--no-install", action="store_true")
    a = ap.parse_args()
    clips = a.clips or list(CAPTIONS)
    GEN.mkdir(parents=True, exist_ok=True)

    from diffusers import ModularPipeline
    with FileLock(GPU_LOCK):
        t0 = time.time()
        blocks = ModularPipeline.from_pretrained(WEIGHTS).blocks
        blocks.sub_blocks.pop("prompt_upsampler")  # captions below are already full captions
        pipe = blocks.init_pipeline(WEIGHTS)
        pipe.load_components(dtype={"vae": torch.float32, "default": torch.bfloat16})
        pipe.to("cuda")
        print(f"loaded in {time.time() - t0:.0f}s", flush=True)
        for clip in clips:
            ref = cv2.imread(str(VR / "env_refs" / f"{clip}.jpg"))
            canvas, _ = equirect_canvas(ref, a.width, a.fov, a.feather)
            cv2.imwrite(str(GEN / f"{clip}_{a.tag}_canvas.jpg"), canvas, [cv2.IMWRITE_JPEG_QUALITY, 92])
            torch.cuda.reset_peak_memory_stats()
            t1 = time.time()
            img = pipe(prompt=CAPTIONS[clip], image=Image.fromarray(cv2.cvtColor(canvas, cv2.COLOR_BGR2RGB)),
                       height=a.width // 2, width=a.width, num_inference_steps=a.steps,
                       generator=torch.Generator().manual_seed(a.seed), output="images")[0]
            secs = time.time() - t1
            raw = GEN / f"{clip}_{a.tag}.png"
            img.save(raw)
            meta = dict(model="FLUX 3 Image Klein (distilled, bf16 diffusers)", weights="unsloth/flux-3-image-klein-FP8 diffusers folders",
                        mode="edit/outpaint from equirect canvas", reference=f"tools/vr/env_refs/{clip}.jpg", fov=a.fov,
                        size=list(img.size), steps=a.steps, seed=a.seed, feather=a.feather, caption=CAPTIONS[clip],
                        seconds=round(secs, 1), peak_vram_gb=round(torch.cuda.max_memory_allocated() / 1e9, 1))
            (GEN / f"{clip}_{a.tag}.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")
            print(f"[{clip}] {img.size} in {secs:.0f}s, peak {meta['peak_vram_gb']} GB", flush=True)
            if not a.no_install:
                subprocess.run([sys.executable, str(VR / "make_env.py"), "--in", str(raw), "--clip", clip, "--width", "4096"],
                               check=True)
                p = ROOT / "public" / "vr" / "env" / "prompts.json"
                data = json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}
                data[clip] = meta
                p.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")


if __name__ == "__main__":
    main()

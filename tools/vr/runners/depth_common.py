"""Shared helpers for depth runners (see DEPTH_SPEC.md).

Only depends on numpy + opencv-python so it works in every per-model venv.
"""
import json
import os
import subprocess
from fractions import Fraction

import cv2
import numpy as np

DT_WORK = "C:/Users/Kiha Ahn/code/dt-work"
GPU_LOCK = f"{DT_WORK}/gpu.lock"


def probe_video(path):
    """Return (fps: float, n_frames: int) using ffprobe -count_frames (decoded frame count)."""
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-count_frames", "-select_streams", "v:0",
         "-show_entries", "stream=avg_frame_rate,r_frame_rate,nb_read_frames",
         "-of", "json", path],
        capture_output=True, text=True, check=True).stdout
    st = json.loads(out)["streams"][0]
    rate = st.get("avg_frame_rate") or st["r_frame_rate"]
    if rate in (None, "0/0"):
        rate = st["r_frame_rate"]
    fps = float(Fraction(rate))
    return fps, int(st["nb_read_frames"])


def read_frames(path, size=None, interp=cv2.INTER_AREA):
    """Decode every frame (no fps resampling, no length cap) as RGB uint8.

    size: optional (w, h) to resize each frame to.
    Returns (frames np.ndarray (T,H,W,3) uint8, fps float, ffprobe_count int).
    """
    fps, n_probe = probe_video(path)
    cap = cv2.VideoCapture(path)
    frames = []
    while True:
        ok, f = cap.read()
        if not ok:
            break
        f = cv2.cvtColor(f, cv2.COLOR_BGR2RGB)
        if size is not None and (f.shape[1], f.shape[0]) != tuple(size):
            f = cv2.resize(f, tuple(size), interpolation=interp)
        frames.append(f)
    cap.release()
    frames = np.stack(frames, 0)
    if len(frames) != n_probe:
        raise RuntimeError(f"cv2 decoded {len(frames)} frames but ffprobe counted {n_probe}")
    return frames, fps, n_probe


def lstsq_scale_shift(src, dst, mask=None):
    """Find s,t minimising ||s*src + t - dst||^2 (over mask)."""
    src = src.reshape(-1).astype(np.float64)
    dst = dst.reshape(-1).astype(np.float64)
    if mask is not None:
        m = mask.reshape(-1)
        src, dst = src[m], dst[m]
    A = np.stack([src, np.ones_like(src)], 1)
    (s, t), *_ = np.linalg.lstsq(A, dst, rcond=None)
    return float(s), float(t)


def colorize(d, lo, hi):
    x = np.clip((d - lo) / max(hi - lo, 1e-12), 0, 1)
    return cv2.applyColorMap((x * 255).astype(np.uint8), cv2.COLORMAP_INFERNO)


def save_preview(path, disp, rgb_frames=None, idxs=None):
    """3 frames side by side (first/middle/last), per-clip normalisation (1st..99th pct).
    Top row: RGB (if given), bottom row: colormapped disparity (bright = near)."""
    T = disp.shape[0]
    if idxs is None:
        idxs = [0, T // 2, T - 1]
    sample = disp[:: max(1, T // 30)].astype(np.float32)
    lo, hi = np.percentile(sample, [1, 99])
    h, w = disp.shape[1:]
    cols = []
    for i in idxs:
        tile = colorize(disp[i].astype(np.float32), lo, hi)
        if rgb_frames is not None:
            rgb = cv2.resize(rgb_frames[i], (w, h), interpolation=cv2.INTER_AREA)
            tile = np.concatenate([cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR), tile], 0)
        cv2.putText(tile, f"f{i}", (10, 30), cv2.FONT_HERSHEY_SIMPLEX, 1.0, (255, 255, 255), 2)
        cols.append(tile)
    img = np.concatenate(cols, 1)

    if img.shape[1] > 2400:
        s = 2400 / img.shape[1]
        img = cv2.resize(img, (2400, int(img.shape[0] * s)), interpolation=cv2.INTER_AREA)
    cv2.imwrite(path, img)


def save_outputs(model_id, clip_path, disp, fps, meta, rgb_frames=None):
    """Write <clip>.npz, <clip>.json and <clip>_preview.png under depth/<model_id>/."""
    clip = os.path.splitext(os.path.basename(clip_path))[0]
    out_dir = f"{DT_WORK}/depth/{model_id}"
    os.makedirs(out_dir, exist_ok=True)
    disp = np.asarray(disp, dtype=np.float32)
    if not np.isfinite(disp).all():
        raise RuntimeError("non-finite values in disparity")
    d16 = disp.astype(np.float16)
    if not np.isfinite(d16).all():
        raise RuntimeError("float16 overflow in disparity")
    np.savez_compressed(f"{out_dir}/{clip}.npz", disp=d16, fps=float(fps))
    T, H, W = d16.shape
    meta = dict(meta)
    meta.update({"model_id": model_id, "frames": int(T), "output_resolution": [int(W), int(H)]})
    order = ["model_id", "model_name", "checkpoint", "native_output", "input_resolution",
             "output_resolution", "frames", "seconds_total", "fps_throughput", "peak_vram_gb", "notes"]
    meta = {k: meta[k] for k in order if k in meta} | {k: v for k, v in meta.items() if k not in order}
    with open(f"{out_dir}/{clip}.json", "w") as f:
        json.dump(meta, f, indent=2)
    save_preview(f"{out_dir}/{clip}_preview.png", d16, rgb_frames)
    print(f"[{model_id}] wrote {out_dir}/{clip}.npz  shape={d16.shape}  "
          f"range=[{float(disp.min()):.4g}, {float(disp.max()):.4g}]")
    return f"{out_dir}/{clip}.npz"

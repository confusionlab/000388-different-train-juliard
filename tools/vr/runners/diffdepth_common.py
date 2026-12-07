"""Shared helpers for depth runners (see DEPTH_SPEC.md).

Video decoding via ffmpeg (rawvideo pipe), output saving (npz + json sidecar), preview PNG.
"""
import json
import os
import subprocess

import numpy as np

ROOT = "C:/Users/Kiha Ahn/code/dt-work"
GPU_LOCK = f"{ROOT}/gpu.lock"


def probe(path):
    """Return (width, height, fps, nb_frames_counted)."""
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-select_streams", "v:0", "-count_frames",
         "-show_entries", "stream=width,height,r_frame_rate,nb_read_frames",
         "-of", "json", path],
        capture_output=True, text=True, check=True).stdout
    s = json.loads(out)["streams"][0]
    num, den = s["r_frame_rate"].split("/")
    return int(s["width"]), int(s["height"]), float(num) / float(den), int(s["nb_read_frames"])


def working_size(W0, H0, mult, short=576, max_long=1024, max_up=1.5):
    """Aspect-preserving working resolution: short side -> `short`, but never upscale more than `max_up`
    and never exceed `max_long` on the long side; both dims rounded to a multiple of `mult`.
    1920x1080 -> 1024x576; 720x540 -> 768x576; 686x506 -> 784x576 (mult 16) / 768x576 (mult 64)."""
    s = min(short / min(W0, H0), max_up, max_long / max(W0, H0))
    w = max(mult, int(round(W0 * s / mult)) * mult)
    h = max(mult, int(round(H0 * s / mult)) * mult)
    return w, h


def read_frames(path, width=None, height=None, flags="bicubic"):
    """Decode ALL frames as uint8 RGB (T,H,W,3), optionally resized by ffmpeg."""
    W0, H0, fps, n = probe(path)
    w, h = (width or W0), (height or H0)
    cmd = ["ffmpeg", "-v", "error", "-i", path, "-an", "-sn", "-fps_mode", "passthrough"]
    if (w, h) != (W0, H0):
        cmd += ["-vf", f"scale={w}:{h}:flags={flags}"]
    cmd += ["-f", "rawvideo", "-pix_fmt", "rgb24", "-"]
    raw = subprocess.run(cmd, capture_output=True, check=True).stdout
    frames = np.frombuffer(raw, np.uint8).reshape(-1, h, w, 3)
    if frames.shape[0] != n:
        raise RuntimeError(f"decoded {frames.shape[0]} frames but ffprobe counted {n}")
    return frames, fps, (W0, H0)


def save_outputs(model_id, clip_path, disp, fps, meta):
    """disp: float array (T,H,W), larger = nearer. meta: dict of sidecar fields."""
    clip = os.path.splitext(os.path.basename(clip_path))[0]
    out_dir = f"{ROOT}/depth/{model_id}"
    os.makedirs(out_dir, exist_ok=True)
    disp = np.asarray(disp, dtype=np.float32)
    assert disp.ndim == 3, disp.shape
    assert np.isfinite(disp).all(), "non-finite disparity values"
    d16 = disp.astype(np.float16)
    assert np.isfinite(d16).all(), "float16 overflow"
    np.savez_compressed(f"{out_dir}/{clip}.npz", disp=d16, fps=float(fps))
    meta = dict(meta)
    meta["frames"] = int(disp.shape[0])
    meta["output_resolution"] = [int(disp.shape[2]), int(disp.shape[1])]
    with open(f"{out_dir}/{clip}.json", "w") as f:
        json.dump(meta, f, indent=2)
    save_preview(disp, f"{out_dir}/{clip}_preview.png", clip_path)
    return f"{out_dir}/{clip}.npz"


def save_preview(disp, png_path, clip_path=None, n=3):
    """3 frames side by side: RGB row (if clip given) over colormapped disp row.
    Per-clip normalization (1st..99th percentile over the whole clip)."""
    import matplotlib
    from PIL import Image
    T, H, W = disp.shape
    idx = np.linspace(0, T - 1, n).round().astype(int)
    lo, hi = np.percentile(disp[:: max(1, T // 30)], [1, 99])
    cmap = matplotlib.colormaps["turbo"]
    tiles = []
    for i in idx:
        x = np.clip((disp[i] - lo) / (hi - lo + 1e-12), 0, 1)
        tiles.append((cmap(x)[..., :3] * 255).astype(np.uint8))
    rows = [np.concatenate(tiles, axis=1)]
    if clip_path is not None:
        frames, _, _ = read_frames(clip_path, W, H)
        rows.insert(0, np.concatenate([frames[i] for i in idx], axis=1))
    Image.fromarray(np.concatenate(rows, axis=0)).save(png_path)


def summarize(disp):
    d = np.asarray(disp, np.float32)
    return (f"shape={d.shape} min={d.min():.4f} max={d.max():.4f} mean={d.mean():.4f} "
            f"p1={np.percentile(d, 1):.4f} p99={np.percentile(d, 99):.4f} finite={np.isfinite(d).all()}")

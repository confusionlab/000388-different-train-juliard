"""Compare depth models on the same clip (no ground truth, so proxy metrics + visual grid).

Metrics (computed on clip-globally normalised disparity, 480x270 / 960x540):
  flicker  : optical-flow-compensated temporal error, mean |d_t - warp(d_t-1)| x 100 on
             flow-consistent pixels. Lower = more temporally stable (key for VR comfort).
  edge_f1  : F1 between the strongest depth edges and image (Canny) edges, 2 px tolerance.
             Higher = depth boundaries follow object boundaries (less 'halo' in stereo).
  plus runtime / VRAM from each runner's json.

  python compare_depth.py --clip clips/quartet_color.mp4 --depth-root depth \
      --models dav2_l depthpro vda_l da3 depthcrafter dvd --out public/vr/media
Writes <out>/<clip>/compare_grid.mp4 and merges results into <out>/metrics.json
"""
import argparse
import json
import subprocess
from pathlib import Path

import cv2
import numpy as np

from shots import detect_cuts, normalize_per_shot

LABELS = {
    "dav2_l": "Depth Anything V2 L (per-frame)",
    "depthpro": "Apple Depth Pro (per-frame)",
    "vda_l": "Video Depth Anything L",
    "da3": "Depth Anything 3",
    "depthcrafter": "DepthCrafter",
    "dvd": "DVD",
}


def read_gray(path, size):
    cap = cv2.VideoCapture(str(path))
    out = []
    while True:
        ok, f = cap.read()
        if not ok:
            break
        out.append(cv2.resize(f, size, interpolation=cv2.INTER_AREA))
    return out


def norm_clip(disp, cuts):
    return normalize_per_shot(disp, cuts)[0]


def resize_seq(d, size, n):
    if len(d) != n:
        d = d[np.round(np.linspace(0, len(d) - 1, n)).astype(int)]
    return np.stack([cv2.resize(x.astype(np.float32), size, interpolation=cv2.INTER_AREA) for x in d])


def flows(frames):
    dis = cv2.DISOpticalFlow_create(cv2.DISOPTICAL_FLOW_PRESET_MEDIUM)
    g = [cv2.cvtColor(f, cv2.COLOR_BGR2GRAY) for f in frames]
    res = []
    h, w = g[0].shape
    grid = np.stack(np.meshgrid(np.arange(w), np.arange(h)), -1).astype(np.float32)
    for t in range(1, len(g)):
        fb = dis.calc(g[t], g[t - 1], None)  # t -> t-1
        ff = dis.calc(g[t - 1], g[t], None)
        m = grid + fb
        back = cv2.remap(ff, m[..., 0], m[..., 1], cv2.INTER_LINEAR)
        ok = np.linalg.norm(fb + back, axis=-1) < 0.5 + 0.05 * np.linalg.norm(fb, axis=-1)
        res.append((m, ok))
    return res


def flicker(d, fl, cuts=(0,)):
    errs = []
    for t in range(1, len(d)):
        if t in cuts:
            continue  # flow across a hard cut is meaningless
        m, ok = fl[t - 1]
        warped = cv2.remap(d[t - 1], m[..., 0], m[..., 1], cv2.INTER_LINEAR)
        errs.append(np.abs(d[t] - warped)[ok].mean())
    return float(np.mean(errs) * 100)


def edge_f1(d, frames, step=10):
    f1s = []
    k = np.ones((5, 5), np.uint8)
    for t in range(0, len(d), step):
        img = cv2.cvtColor(frames[t], cv2.COLOR_BGR2GRAY)
        ie = cv2.Canny(cv2.GaussianBlur(img, (3, 3), 0), 50, 150) > 0
        gx = cv2.Sobel(d[t], cv2.CV_32F, 1, 0, ksize=3)
        gy = cv2.Sobel(d[t], cv2.CV_32F, 0, 1, ksize=3)
        mag = np.hypot(gx, gy)
        de = mag > np.percentile(mag, 95)
        de = cv2.ximgproc.thinning((de * 255).astype(np.uint8)) > 0 if hasattr(cv2, "ximgproc") else de
        ie_d = cv2.dilate(ie.astype(np.uint8), k) > 0
        de_d = cv2.dilate(de.astype(np.uint8), k) > 0
        p = (de & ie_d).sum() / max(de.sum(), 1)
        r = (ie & de_d).sum() / max(ie.sum(), 1)
        f1s.append(2 * p * r / max(p + r, 1e-6))
    return float(np.mean(f1s))


def label(img, text):
    cv2.rectangle(img, (0, 0), (img.shape[1], 30), (0, 0, 0), -1)
    cv2.putText(img, text, (10, 21), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (255, 255, 255), 1, cv2.LINE_AA)
    return img


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--clip", required=True)
    ap.add_argument("--name")
    ap.add_argument("--depth-root", required=True)
    ap.add_argument("--models", nargs="+", required=True)
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    clip = Path(a.clip)
    name = a.name or clip.stem
    out = Path(a.out)
    (out / name).mkdir(parents=True, exist_ok=True)

    small = read_gray(clip, (480, 270))
    mid = read_gray(clip, (960, 540))
    n = len(small)
    cap = cv2.VideoCapture(str(clip))
    fps = cap.get(cv2.CAP_PROP_FPS)
    fl = flows(small)
    cuts = detect_cuts([cv2.cvtColor(f, cv2.COLOR_BGR2RGB) for f in small])
    print('shots start at', cuts)

    metrics_path = out / "metrics.json"
    allm = json.loads(metrics_path.read_text()) if metrics_path.exists() else {}
    allm.setdefault(name, {})
    tiles = {}
    models = []
    for m in a.models:
        p = Path(a.depth_root) / m / f"{clip.stem}.npz"
        if not p.exists():
            print("skip (missing)", m)
            continue
        raw = np.load(p)["disp"]
        if len(raw) != n:
            raw = raw[np.round(np.linspace(0, len(raw) - 1, n)).astype(int)]
        disp = norm_clip(raw, cuts)
        d_s = resize_seq(disp, (480, 270), n)
        d_m = resize_seq(disp, (960, 540), n)
        meta_p = p.with_suffix(".json")
        meta = json.loads(meta_p.read_text()) if meta_p.exists() else {}
        res = dict(label=LABELS.get(m, m), flicker=round(flicker(d_s, fl, cuts), 3), edge_f1=round(edge_f1(d_m, mid), 3),
                   fps_throughput=meta.get("fps_throughput"), peak_vram_gb=meta.get("peak_vram_gb"),
                   output_resolution=meta.get("output_resolution"), checkpoint=meta.get("checkpoint"))
        allm[name][m] = res
        print(m, res)
        tiles[m] = d_s
        models.append(m)
    metrics_path.write_text(json.dumps(allm, indent=2))

    # grid video: source + each model (turbo colormap), 3 columns of 640x360
    cells = ["__src"] + models
    cols = 3 if len(cells) > 4 else 2
    rows = (len(cells) + cols - 1) // cols
    tw, th = 640, 360
    gw, gh = cols * tw, rows * th
    cmd = ["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "bgr24", "-s", f"{gw}x{gh}", "-r", f"{fps:.6f}",
           "-i", "-", "-c:v", "libx264", "-crf", "20", "-preset", "medium", "-pix_fmt", "yuv420p",
           "-movflags", "+faststart", str(out / name / "compare_grid.mp4")]
    pw = subprocess.Popen(cmd, stdin=subprocess.PIPE)
    full = read_gray(clip, (tw, th))
    for t in range(n):
        canvas = np.zeros((gh, gw, 3), np.uint8)
        for i, c in enumerate(cells):
            if c == "__src":
                tile = label(full[t].copy(), "Source")
            else:
                d = cv2.resize(tiles[c][t], (tw, th), interpolation=cv2.INTER_LINEAR)
                tile = cv2.applyColorMap((d * 255).astype(np.uint8), cv2.COLORMAP_TURBO)
                r = allm[name][c]
                tile = label(tile, f"{LABELS.get(c, c)}  flicker {r['flicker']:.2f}  edgeF1 {r['edge_f1']:.2f}")
            y, x = divmod(i, cols)
            canvas[y * th:(y + 1) * th, x * tw:(x + 1) * tw] = tile
        pw.stdin.write(canvas.tobytes())
        if t == n // 2:
            cv2.imwrite(str(out / name / "compare_grid.jpg"), canvas, [cv2.IMWRITE_JPEG_QUALITY, 85])
    pw.stdin.close()
    pw.wait()


if __name__ == "__main__":
    main()

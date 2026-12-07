"""Turn a source clip + a model's disparity sequence into VR media.

Outputs (in --out/<clip>/):
  <model>_rgbd.mp4   1920x2160 H.264: colour on top, 8-bit disparity (near = white) below, source audio.
                     Used by the WebXR viewer for real-time, head-tracked depth (6DoF parallax).
  <model>_sbs.mp4    3840x1080 full side-by-side stereo (left|right), source audio  [--sbs]
                     Pre-rendered with z-buffered forward warping + background-side hole filling.
  <model>_poster.jpg first frame of the rgbd pair (for the UI)

  python build_vr_media.py --clip clips/quartet_color.mp4 --depth depth/vda_l/quartet_color.npz \
      --model vda_l --out public/vr/media [--sbs] [--stabilize 0.0]
"""
import argparse
import json
import subprocess
from pathlib import Path

import cv2
import numpy as np
import torch

from shots import detect_cuts, normalize_per_shot

W, H = 1920, 1080  # per-eye frame; set from the source aspect in read_frames (H <= 1080, W <= 1920)


def read_frames(path):
    global W, H
    cap = cv2.VideoCapture(str(path))
    w0, h0 = cap.get(cv2.CAP_PROP_FRAME_WIDTH), cap.get(cv2.CAP_PROP_FRAME_HEIGHT)
    # keep each eye/colour frame within 1920x1080 so the packed rgbd video stays <= 2160 tall
    # (mobile headset decoders) -- 16:9 -> 1920x1080, 4:3 -> 1440x1080
    W = min(1920, int(round(1080 * w0 / h0 / 2)) * 2)
    H = int(round(W * h0 / w0 / 2)) * 2
    fps = cap.get(cv2.CAP_PROP_FPS)
    out = []
    while True:
        ok, f = cap.read()
        if not ok:
            break
        if f.shape[1] != W or f.shape[0] != H:
            f = cv2.resize(f, (W, H), interpolation=cv2.INTER_AREA if f.shape[1] > W else cv2.INTER_LANCZOS4)
        out.append(cv2.cvtColor(f, cv2.COLOR_BGR2RGB))
    return out, fps


def has_audio(path):
    r = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "a", "-show_entries", "stream=index",
                        "-of", "csv=p=0", str(path)], capture_output=True, text=True)
    return bool(r.stdout.strip())


def ffmpeg_writer(path, w, h, fps, audio_src, crf, maxrate_mbps=None):
    cmd = ["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{w}x{h}",
           "-r", f"{fps:.6f}", "-i", "-"]
    if audio_src is not None:
        cmd += ["-i", str(audio_src), "-map", "0:v", "-map", "1:a", "-c:a", "aac", "-b:a", "192k", "-shortest"]
    if maxrate_mbps is None:  # cap bitrate (grainy archival film otherwise explodes); ~7 Mbps per 1080p-sized area
        maxrate_mbps = 7.0 * w * h / (1920 * 1080)
    cmd += ["-maxrate", f"{maxrate_mbps:.1f}M", "-bufsize", f"{2 * maxrate_mbps:.1f}M"]
    cmd += ["-c:v", "libx264", "-preset", "slow", "-crf", str(crf), "-pix_fmt", "yuv420p",
            "-profile:v", "high", "-level", "5.1", "-movflags", "+faststart", str(path)]
    return subprocess.Popen(cmd, stdin=subprocess.PIPE)


def normalize_clip(disp, lo_q=1.0, hi_q=99.5):
    """Clip-global robust normalisation to [0,1] (never per-frame: that would add flicker)."""
    sample = disp[:: max(1, len(disp) // 60)].astype(np.float32)
    lo, hi = np.percentile(sample, [lo_q, hi_q])
    return np.clip((disp.astype(np.float32) - lo) / max(hi - lo, 1e-6), 0, 1), float(lo), float(hi)


def refine(d_small, rgb, radius=8, eps=4e-4):
    """Upsample to 1080p and snap depth edges to image edges with a guided filter."""
    up = cv2.resize(d_small, (W, H), interpolation=cv2.INTER_CUBIC)
    guide = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY).astype(np.float32) / 255.0
    out = cv2.ximgproc.guidedFilter(guide, up.astype(np.float32), radius, eps)
    return np.clip(out, 0, 1)


# ----------------------------------------------------------------------------- stereo warp
def _fill_from_background(img, disp, hole):
    """Fill holes along each row from whichever neighbour (left/right) is farther away."""
    Hh, Ww = hole.shape
    idx = torch.arange(Ww, device=img.device).expand(Hh, Ww)
    valid_idx = torch.where(~hole, idx, torch.full_like(idx, -1))
    left = torch.cummax(valid_idx, dim=1).values
    vr = torch.where(~hole, idx, torch.full_like(idx, Ww))
    right = torch.flip(torch.cummin(torch.flip(vr, [1]), dim=1).values, [1])
    has_l, has_r = left >= 0, right < Ww
    lc, rc = left.clamp(0, Ww - 1), right.clamp(0, Ww - 1)
    dl = torch.gather(disp, 1, lc)
    dr = torch.gather(disp, 1, rc)
    use_left = has_l & (~has_r | (dl <= dr))
    src = torch.where(use_left, lc, rc)
    filled = torch.gather(img, 2, src.unsqueeze(0).expand(3, -1, -1))
    fd = torch.gather(disp, 1, src)
    img = torch.where(hole.unsqueeze(0), filled, img)
    disp = torch.where(hole, fd, disp)
    return img, disp


def warp_eye(rgb, d, shift_px):
    """Forward-splat rgb (3,H,W) by horizontal shift (H,W) px with a z-buffer (larger d wins)."""
    _, Hh, Ww = rgb.shape
    xs = torch.arange(Ww, device=rgb.device, dtype=torch.float32).expand(Hh, Ww)
    rows = torch.arange(Hh, device=rgb.device).unsqueeze(1).expand(Hh, Ww)
    tx = xs + shift_px
    zbuf = torch.full((Hh * Ww,), -1.0, device=rgb.device)
    out = torch.zeros(3, Hh * Ww, device=rgb.device)
    dflat = d.reshape(-1)
    targets = []
    for t in (torch.floor(tx), torch.ceil(tx)):  # splat to 2 px to avoid cracks
        ti = t.long()
        ok = (ti >= 0) & (ti < Ww)
        lin = (rows * Ww + ti.clamp(0, Ww - 1)).reshape(-1)
        okf = ok.reshape(-1)
        zbuf.scatter_reduce_(0, lin[okf], dflat[okf], reduce="amax")
        targets.append((lin, okf))
    for lin, okf in targets:
        win = okf & (dflat >= zbuf[lin] - 1e-6)
        out[:, lin[win]] = rgb.reshape(3, -1)[:, win]
    hole = (zbuf < 0).reshape(Hh, Ww)
    img = out.reshape(3, Hh, Ww)
    zd = zbuf.clamp(min=0).reshape(Hh, Ww)
    img, zd = _fill_from_background(img, zd, hole)
    # soften filled streaks a little
    if hole.any():
        blur = torch.nn.functional.avg_pool2d(img.unsqueeze(0), (3, 9), stride=1, padding=(1, 4),
                                              count_include_pad=False)[0]
        img = torch.where(hole.unsqueeze(0), blur, img)
    return img


def stereo_pair(rgb_np, d_np, max_disp_frac, convergence):
    dev = "cuda"
    rgb = torch.from_numpy(rgb_np).to(dev).permute(2, 0, 1).float()
    d = torch.from_numpy(d_np).to(dev).float()
    half = 0.5 * max_disp_frac * W
    shift = (d - convergence) * half  # near (d>conv) -> crossed disparity, pops out
    left = warp_eye(rgb, d, shift)
    right = warp_eye(rgb, d, -shift)
    sbs = torch.cat([left, right], dim=2).clamp(0, 255).byte().permute(1, 2, 0).cpu().numpy()
    return sbs


# ----------------------------------------------------------------------------- main
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--clip", required=True)
    ap.add_argument("--depth", required=True)
    ap.add_argument("--model", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--name", help="output clip folder name (default: clip stem)")
    ap.add_argument("--sbs", action="store_true")
    ap.add_argument("--max-disp", type=float, default=0.03, help="total stereo disparity range, fraction of width")
    ap.add_argument("--convergence", type=float, default=0.3, help="normalised disparity that sits on the screen plane")
    ap.add_argument("--stabilize", type=float, default=0.0, help="EMA weight on previous frame's depth (0=off)")
    ap.add_argument("--crf", type=int, default=20)
    a = ap.parse_args()

    clip = Path(a.clip)
    name = a.name or clip.stem
    out = Path(a.out) / name
    out.mkdir(parents=True, exist_ok=True)
    frames, fps = read_frames(clip)
    z = np.load(a.depth)
    disp = z["disp"]
    if len(disp) != len(frames):
        print(f"warning: {len(disp)} depth frames vs {len(frames)} video frames; resampling by index")
        idx = np.round(np.linspace(0, len(disp) - 1, len(frames))).astype(int)
        disp = disp[idx]
    cuts = detect_cuts(frames)
    dn, ranges = normalize_per_shot(disp, cuts)  # one normalisation per shot, never per frame
    lo, hi = ranges[0][2], ranges[0][3]
    audio = clip if has_audio(clip) else None

    rgbd = ffmpeg_writer(out / f"{a.model}_rgbd.mp4", W, 2 * H, fps, audio, a.crf)
    sbs = ffmpeg_writer(out / f"{a.model}_sbs.mp4", 2 * W, H, fps, audio, a.crf + 1) if a.sbs else None
    prev = None
    for i, rgb in enumerate(frames):
        d = refine(dn[i], rgb)
        if a.stabilize > 0 and prev is not None:
            d = a.stabilize * prev + (1 - a.stabilize) * d
        prev = d
        d8 = (d * 255 + 0.5).astype(np.uint8)
        packed = np.concatenate([rgb, np.repeat(d8[..., None], 3, axis=2)], axis=0)
        rgbd.stdin.write(packed.tobytes())
        if i == 0:
            cv2.imwrite(str(out / f"{a.model}_poster.jpg"), cv2.cvtColor(cv2.resize(packed, (640, 720)), cv2.COLOR_RGB2BGR),
                        [cv2.IMWRITE_JPEG_QUALITY, 85])
        if sbs is not None:
            pair = stereo_pair(rgb, d, a.max_disp, a.convergence)
            sbs.stdin.write(pair.tobytes())
            if i == len(frames) // 2:
                cv2.imwrite(str(out / f"{a.model}_sbs_mid.jpg"), cv2.cvtColor(pair, cv2.COLOR_RGB2BGR))
    for p in (rgbd, sbs):
        if p is not None:
            p.stdin.close()
            p.wait()
    meta = dict(clip=name, model=a.model, frames=len(frames), fps=fps, shots=ranges,
                sbs=bool(a.sbs), max_disp=a.max_disp, convergence=a.convergence)
    (out / f"{a.model}.json").write_text(json.dumps(meta, indent=2))
    print(meta)


if __name__ == "__main__":
    main()

"""Assemble a side-by-side stereo video from a source clip (left eye) and a directly generated right eye.

For depth-free stereo models such as StereoPilot, which output the right-eye video themselves at low
resolution (e.g. 848x480). The left eye is the untouched 1920-wide source.

Outputs (in --out/<clip>/):
  <model>_sbs.mp4      3840x1080 left|right, source audio (same layout as build_vr_media.py --sbs)
  <model>_sbs_mid.jpg  middle frame of the pair
  <model>.json         metadata incl. measured disparity statistics (from optical flow, for reference only)

Right-eye upscaling (--detail, default on):
  The generated right eye is Lanczos-upscaled to 1080p, and then the high-frequency band of the 1080p
  left eye (left - blur(left)) is warped onto it with dense optical flow right->left, measured at the
  model's resolution. Pixels that fail a forward/backward flow check (disocclusions, which the model
  painted itself) keep the plain upscale. So the model's geometry, its occlusion fills, and the low
  frequencies are left as generated. Only fine texture is borrowed, so the two eyes are equally sharp.
  Use --no-detail for the plain upscale.
  A right eye that is already (close to) full resolution, e.g. one upscaled with SeedVR2
  (tools/vr/runners/run_seedvr2.py), is just resized to the eye size: no detail transfer.

Convergence (--hit median):
  A parallel-rig model output has zero disparity at infinity, so on a virtual screen everything sits in
  front of it. --hit median applies one constant horizontal image translation to the right eye, so the
  clip's median disparity lands on the screen plane, as in a converged 3D film. The default, none, is right for
  converged (3D-movie) output.

  python build_direct_sbs.py --clip clips/quartet_color.mp4 --right stereo/stereopilot/quartet_color_right.mp4 \
      --model stereopilot --out public/vr/media [--meta stereo/stereopilot/quartet_color.json]
"""
import argparse
import json
from pathlib import Path

import cv2
import numpy as np

from build_vr_media import ffmpeg_writer, has_audio, read_frames
import build_vr_media as bvm


def read_all(path):
    cap = cv2.VideoCapture(str(path))
    out = []
    while True:
        ok, f = cap.read()
        if not ok:
            break
        out.append(cv2.cvtColor(f, cv2.COLOR_BGR2RGB))
    return out


class Flow:
    def __init__(self):
        self.dis = cv2.DISOpticalFlow_create(cv2.DISOPTICAL_FLOW_PRESET_MEDIUM)

    def __call__(self, a, b):
        ga, gb = (cv2.cvtColor(x, cv2.COLOR_RGB2GRAY) for x in (a, b))
        return self.dis.calc(ga, gb, None)


def remap(img, flow):
    h, w = flow.shape[:2]
    gx, gy = np.meshgrid(np.arange(w, dtype=np.float32), np.arange(h, dtype=np.float32))
    return cv2.remap(img, gx + flow[..., 0], gy + flow[..., 1], cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)


def detail_upscale(right_lo, left_hi, left_lo, flow_rl, flow_lr, sigma=1.6, tol=1.0):
    """Upscale right_lo to left_hi's size, borrowing left_hi's high frequencies via flow."""
    Hh, Wh = left_hi.shape[:2]
    h, w = right_lo.shape[:2]
    sx, sy = Wh / w, Hh / h
    base = cv2.resize(right_lo, (Wh, Hh), interpolation=cv2.INTER_LANCZOS4).astype(np.float32)
    lf = left_hi.astype(np.float32)
    high = lf - cv2.GaussianBlur(lf, (0, 0), sigma * sx / 2.0)
    # forward/backward consistency at low res: flow_rl(p) + flow_lr(p + flow_rl(p)) ~ 0
    back = remap(flow_lr, flow_rl)
    err = np.linalg.norm(flow_rl + back, axis=2)
    conf = np.clip(1.0 - (err - tol) / tol, 0, 1).astype(np.float32)
    conf = cv2.GaussianBlur(conf, (0, 0), 1.0)
    flow_hi = cv2.resize(flow_rl, (Wh, Hh), interpolation=cv2.INTER_LINEAR)
    flow_hi[..., 0] *= sx
    flow_hi[..., 1] *= sy
    conf_hi = cv2.resize(conf, (Wh, Hh), interpolation=cv2.INTER_LINEAR)[..., None]
    out = base + conf_hi * remap(high, flow_hi)
    return np.clip(out, 0, 255).astype(np.uint8), conf


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--clip", required=True, help="source clip (left eye)")
    ap.add_argument("--right", required=True, help="generated right-eye video (any resolution, same frame count)")
    ap.add_argument("--model", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--name")
    ap.add_argument("--meta", help="runner sidecar json to embed")
    ap.add_argument("--no-detail", action="store_true")
    ap.add_argument("--hit", choices=["none", "median"], default="none", help="horizontal image translation of the right eye")
    ap.add_argument("--crf", type=int, default=19)
    a = ap.parse_args()

    clip = Path(a.clip)
    name = a.name or clip.stem
    out = Path(a.out) / name
    out.mkdir(parents=True, exist_ok=True)
    left, fps = read_frames(clip)
    W, H = bvm.W, bvm.H
    right = read_all(a.right)
    if len(right) != len(left):
        raise SystemExit(f"frame count mismatch: {len(left)} source vs {len(right)} right-eye")
    h, w = right[0].shape[:2]
    hires = h >= 0.9 * H  # already upscaled (e.g. SeedVR2): use as is, analyse disparity at ~480p
    if hires:
        a.no_detail = True
    ah = h if not hires else 480
    aw = w if not hires else int(round(ah * W / H / 2)) * 2
    lo = (lambda img: img) if not hires else (lambda img: cv2.resize(img, (aw, ah), interpolation=cv2.INTER_AREA))

    flow = Flow()
    hit_px = 0.0  # right-eye shift in output pixels (positive = move right)
    if a.hit == "median":
        idx = np.linspace(0, len(left) - 1, 12).round().astype(int)
        med = np.median([np.median(flow(lo(right[i]), cv2.resize(left[i], (aw, ah), interpolation=cv2.INTER_AREA))[..., 0]) for i in idx])
        hit_px = float(med) * W / aw  # x_left - x_right = med  ->  shift right eye by +med to zero it
    M_hit = np.float32([[1, 0, hit_px], [0, 1, 0]])
    sbs = ffmpeg_writer(out / f"{a.model}_sbs.mp4", 2 * W, H, fps, clip if has_audio(clip) else None, a.crf)
    dx_samples, conf_mean = [], []
    for i, (L, R) in enumerate(zip(left, right)):
        L_lo = cv2.resize(L, (aw, ah), interpolation=cv2.INTER_AREA)
        f_rl = flow(lo(R), L_lo)  # for each right-eye pixel: where it is in the left eye
        if not a.no_detail:
            f_lr = flow(L_lo, R)
            R_hi, conf = detail_upscale(R, L, L_lo, f_rl, f_lr)
            conf_mean.append(float(conf.mean()))
        elif (w, h) == (W, H):
            R_hi = R
        else:
            R_hi = cv2.resize(R, (W, H), interpolation=cv2.INTER_AREA if w > W else cv2.INTER_LANCZOS4)
        if i % 10 == 0:
            dx_samples.append(np.percentile(f_rl[..., 0] - hit_px * aw / W, [2, 50, 98]) / aw)
        if hit_px:
            R_hi = cv2.warpAffine(R_hi, M_hit, (W, H), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
        pair = np.concatenate([L, R_hi], axis=1)
        sbs.stdin.write(pair.tobytes())
        if i == len(left) // 2:
            cv2.imwrite(str(out / f"{a.model}_sbs_mid.jpg"), cv2.cvtColor(pair, cv2.COLOR_RGB2BGR),
                        [cv2.IMWRITE_JPEG_QUALITY, 90])
    sbs.stdin.close()
    sbs.wait()

    dx = np.array(dx_samples)
    meta = dict(clip=name, model=a.model, frames=len(left), fps=fps, sbs=True, sbsOnly=True,
                right_eye_resolution=[w, h], detail_transfer=not a.no_detail, hit_px=round(hit_px, 2),
                detail_confidence=round(float(np.mean(conf_mean)), 3) if conf_mean else None,
                # x(left) - x(right) as a fraction of width: near objects have the larger value
                disparity_frac_p2_p50_p98=[round(float(v), 4) for v in dx.mean(0)],
                disparity_range_frac=round(float((dx[:, 2] - dx[:, 0]).mean()), 4))
    if a.meta:
        meta["runner"] = json.loads(Path(a.meta).read_text())
    (out / f"{a.model}.json").write_text(json.dumps(meta, indent=2))
    print(json.dumps({k: v for k, v in meta.items() if k != "runner"}))


if __name__ == "__main__":
    main()

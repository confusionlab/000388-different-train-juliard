"""Add a per-eye disparity strip to a side-by-side stereo video, so the viewer can scale stereo depth live.

  python tools/vr/make_sbsd.py public/vr/media/<clip>/<model>_sbs.mp4 [...more]   ->  <model>_sbsd.mp4

Output layout (2W x 1.5H, H.264, source audio):
    +-----------+-----------+
    |  left  L  |  right R  |   H rows: the original stereo pair
    +-----------+-----------+
    | disp(L)   | disp(R)   |   H/2 rows: disparity of each eye, full width, half height
    +-----------+-----------+
disparity d = x_left - x_right in eye pixels (positive = in front of the screen), stored as
    value = 128 + d * 127 / DMAX     (DMAX = 64 px, i.e. +-64 px at 0.5 px resolution)

Disparity is measured with dense optical flow between the two eyes (DIS, both directions, left/right
consistency check). Flow disparity is accurate in scale but blobby at silhouettes, so by default its SHAPE
comes from the clip's Video Depth Anything map (<clip>/vda_l_rgbd.mp4, sharp and temporally stable, aligned
with the left eye): per frame, disp_L = a * depth + b is fitted robustly to the measured disparity on
consistent pixels (a, b smoothed over time), and the right-eye map is that field re-projected into the
right view. Without a guide (--no-guide) the filtered flow disparity is stored directly.
"""
import json
import subprocess
import sys
from pathlib import Path

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).parent))
from build_vr_media import ffmpeg_writer, has_audio  # noqa: E402

DMAX = 64.0
TEMPORAL = 0.35  # weight of the previous frame's disparity


def probe(path):
    r = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
                        "stream=width,height,r_frame_rate", "-of", "json", str(path)],
                       capture_output=True, text=True, check=True)
    s = json.loads(r.stdout)["streams"][0]
    num, den = s["r_frame_rate"].split("/")
    return int(s["width"]), int(s["height"]), float(num) / float(den)


def fill_invalid(d, valid, k=31):
    w = valid.astype(np.float32)
    num = cv2.GaussianBlur(d * w, (k, k), 0)
    den = cv2.GaussianBlur(w, (k, k), 0)
    filled = num / np.maximum(den, 1e-4)
    return np.where(valid, d, filled)


def eye_disparities(L, R, dis):
    """L, R: uint8 BGR at analysis resolution. Returns (dL, dR) in analysis pixels."""
    gl = cv2.cvtColor(L, cv2.COLOR_BGR2GRAY)
    gr = cv2.cvtColor(R, cv2.COLOR_BGR2GRAY)
    f_lr = dis.calc(gl, gr, None)  # L(x) ~ R(x + f)
    f_rl = dis.calc(gr, gl, None)  # R(x) ~ L(x + g)
    dL = -f_lr[..., 0]
    dR = f_rl[..., 0]
    h, w = dL.shape
    xs = np.arange(w, dtype=np.float32)[None, :].repeat(h, 0)
    ys = np.arange(h, dtype=np.float32)[:, None].repeat(w, 1)
    # consistency: the right-eye disparity at the matched position should agree
    dR_at = cv2.remap(dR, xs - dL, ys, cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
    dL_at = cv2.remap(dL, xs + dR, ys, cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
    okL = (np.abs(dL - dR_at) < 1.5) & (np.abs(f_lr[..., 1]) < 2.0)
    okR = (np.abs(dR - dL_at) < 1.5) & (np.abs(f_rl[..., 1]) < 2.0)
    return fill_invalid(dL, okL), fill_invalid(dR, okR), gl, gr


def read_guide(cap, size, left_gray, dis):
    """Depth (near = 1) from the rgbd guide, aligned to the stereo pair's left eye.

    The guide is aligned with the source frame (its top half). When the left eye is not the source (e.g. the
    double-baseline pair, whose left eye is a generated view one step left), the depth is warped into the left
    eye with optical flow left -> source; for a source left eye the flow is ~0 and this is a no-op.
    """
    ok, f = cap.read()
    if not ok:
        return None
    h = f.shape[0] // 2
    d = cv2.resize(f[h:, :, 0].astype(np.float32) / 255.0, size, interpolation=cv2.INTER_AREA)
    src = cv2.cvtColor(cv2.resize(f[:h], size, interpolation=cv2.INTER_AREA), cv2.COLOR_BGR2GRAY)
    fl = dis.calc(left_gray, src, None)
    hh, ww = d.shape
    xs, ys = np.meshgrid(np.arange(ww, dtype=np.float32), np.arange(hh, dtype=np.float32))
    return cv2.remap(d, xs + fl[..., 0], ys + fl[..., 1], cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)


def robust_fit(depth, disp, valid):
    x = depth[valid].ravel()
    y = disp[valid].ravel()
    if x.size < 500:
        return None
    idx = np.random.default_rng(0).choice(x.size, min(x.size, 20000), replace=False)
    x, y = x[idx], y[idx]
    w = np.ones_like(x)
    a, b = 0.0, float(np.median(y))
    for _ in range(4):  # IRLS with Huber weights
        A = np.stack([x * w, w], 1)
        a, b = np.linalg.lstsq(A, y * w, rcond=None)[0]
        r = np.abs(y - (a * x + b))
        w = np.where(r < 1.5, 1.0, 1.5 / np.maximum(r, 1e-6))
    return max(float(a), 0.0), float(b)


def process(src, use_guide=True):
    src = Path(src)
    out = src.with_name(src.name.replace("_sbs.mp4", "_sbsd.mp4"))
    W2, H, fps = probe(src)
    W = W2 // 2
    aw, ah = W // 2, H // 2  # analysis resolution
    sh = (H // 2) // 2 * 2  # strip height (even)
    dis = cv2.DISOpticalFlow_create(cv2.DISOPTICAL_FLOW_PRESET_MEDIUM)
    cap = cv2.VideoCapture(str(src))
    writer = ffmpeg_writer(out, W2, H + sh, fps, src if has_audio(src) else None, 20)
    guide_path = src.parent / "vda_l_rgbd.mp4"
    gcap = cv2.VideoCapture(str(guide_path)) if use_guide and guide_path.exists() else None
    ab = None
    prevL = prevR = None
    stats = []
    fits = []
    n = 0
    while True:
        ok, frame = cap.read()
        if not ok:
            break
        L, R = frame[:, :W], frame[:, W:]
        Ls = cv2.resize(L, (aw, ah), interpolation=cv2.INTER_AREA)
        Rs = cv2.resize(R, (aw, ah), interpolation=cv2.INTER_AREA)
        dL, dR, gl, gr = eye_disparities(Ls, Rs, dis)
        scale = W / aw  # analysis px -> eye px
        depth = read_guide(gcap, (aw, ah), gl, dis) if gcap is not None else None
        if depth is not None:
            # consistency mask again (cheap) for the fit
            fit = robust_fit(depth, dL * scale, np.isfinite(dL))
            if fit is not None:
                ab = fit if ab is None else (0.85 * ab[0] + 0.15 * fit[0], 0.85 * ab[1] + 0.15 * fit[1])
            if ab is not None:
                fits.append(ab)
                dfull = cv2.resize(depth, (W, sh), interpolation=cv2.INTER_LINEAR)
                stripL = ab[0] * dfull + ab[1]
                # right-eye map: d_R(x) = d_L(x + d_R(x)), two fixed-point steps (x scaled to strip px)
                xs = np.arange(W, dtype=np.float32)[None, :].repeat(sh, 0)
                ys = np.arange(sh, dtype=np.float32)[:, None].repeat(W, 1)
                stripR = stripL.copy()
                for _ in range(2):
                    stripR = cv2.remap(stripL, xs + stripR, ys, cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
                strip = np.concatenate([stripL, stripR], axis=1)
                enc = np.clip(np.round(128 + strip * (127.0 / DMAX)), 0, 255).astype(np.uint8)
                packed = np.concatenate([frame, cv2.cvtColor(enc, cv2.COLOR_GRAY2BGR)], axis=0)
                writer.stdin.write(cv2.cvtColor(packed, cv2.COLOR_BGR2RGB).tobytes())
                if n % 30 == 0:
                    stats.append(np.percentile(stripL, [2, 50, 98]))
                n += 1
                continue
        # edge-aware smoothing guided by each eye's own image
        dL = cv2.ximgproc.guidedFilter(gl, dL.astype(np.float32), 6, 60.0)
        dR = cv2.ximgproc.guidedFilter(gr, dR.astype(np.float32), 6, 60.0)
        if prevL is not None:
            dL = TEMPORAL * prevL + (1 - TEMPORAL) * dL
            dR = TEMPORAL * prevR + (1 - TEMPORAL) * dR
        prevL, prevR = dL, dR
        stripL = cv2.resize(dL * scale, (W, sh), interpolation=cv2.INTER_LINEAR)
        stripR = cv2.resize(dR * scale, (W, sh), interpolation=cv2.INTER_LINEAR)
        strip = np.concatenate([stripL, stripR], axis=1)
        enc = np.clip(np.round(128 + strip * (127.0 / DMAX)), 0, 255).astype(np.uint8)
        packed = np.concatenate([frame, cv2.cvtColor(enc, cv2.COLOR_GRAY2BGR)], axis=0)
        writer.stdin.write(cv2.cvtColor(packed, cv2.COLOR_BGR2RGB).tobytes())
        if n % 30 == 0:
            stats.append(np.percentile(stripL, [2, 50, 98]))
        n += 1
    writer.stdin.close()
    writer.wait()
    p = np.array(stats)
    meta = dict(src=src.name, frames=n, eye=[W, H], strip_h=sh, dmax_px=DMAX,
                guide=guide_path.name if fits else None,
                fit_a_b_mean=[round(float(v), 3) for v in np.mean(fits, 0)] if fits else None,
                disp_px_p2_p50_p98=[round(float(v), 2) for v in p.mean(0)])
    out.with_suffix(".json").write_text(json.dumps(meta, indent=2))
    print(out.name, meta["disp_px_p2_p50_p98"], flush=True)


if __name__ == "__main__":
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    for f in args:
        process(f, use_guide="--no-guide" not in sys.argv)

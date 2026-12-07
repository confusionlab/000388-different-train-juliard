"""Depth Anything 3 (DA3NESTED-GIANT-LARGE-1.1, multi-view metric) runner -> depth/da3/<clip>.npz

Temporal-consistency scheme (see json notes):
  1. Split the clip into shots at hard cuts (frame-difference spike detector; cross-dissolves stay
     inside a shot). Each shot is handled independently (different scenes must not be fed to a
     multi-view model together, and a scale fit across a cut is meaningless).
  2. Inside a shot, K "anchor" frames are spread evenly over the shot. Every multi-view inference
     chunk = [K anchors] + [window of consecutive frames]; windows overlap by --overlap frames.
     The shot-middle anchor is placed first and used as the reference view (ref_view_strategy=first),
     so every chunk shares the same reference camera and the same anchor views.
  3. Model output Z (metres) -> disparity d = 1/max(Z, 0.05). Chunk 0 of each shot is the anchor
     (kept metric). Every later chunk gets one least-squares scale+shift in disparity space, fitted
     jointly on (its anchor frames -> chunk-0 anchor disparities) and (its overlap frames -> the
     already-stitched result). Anchors are identical images in every chunk, so the fit is not a
     chained/drifting estimate. Overlap frames are then linearly cross-faded.

Usage:
  envs/da3/Scripts/python.exe scripts/run_da3.py clips/a.mp4 [clips/b.mp4 ...]
        [--views 20] [--anchors 4] [--overlap 4] [--align scale] [--process_res 504] [--cuts auto|none|12,345]
"""
import argparse
import os
import sys
import time

DT = "C:/Users/Kiha Ahn/code/dt-work"
os.environ.setdefault("HF_HOME", f"{DT}/hf_cache")  # keep any HF downloads inside dt-work

import cv2  # noqa: E402
import numpy as np  # noqa: E402
import torch  # noqa: E402
from filelock import FileLock  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from depth_common import GPU_LOCK, read_frames, save_outputs  # noqa: E402

from depth_anything_3.api import DepthAnything3  # noqa: E402

CKPT_DIR = f"{DT}/models/Depth-Anything-3/checkpoints/DA3NESTED-GIANT-LARGE-1.1"
ZMIN = 0.05


def detect_cuts(frames, min_shot=6):
    """Hard-cut detector: mean abs diff of 64x48 gray thumbnails; a cut at t (between t-1 and t)
    needs d_t > 5x the clip median, > 0.04, and > 1.8x both neighbouring diffs (rejects fast
    motion / dissolves, which give runs of high diffs). Cuts producing shots < min_shot are dropped."""
    g = np.stack([cv2.resize(cv2.cvtColor(f, cv2.COLOR_RGB2GRAY), (64, 48),
                             interpolation=cv2.INTER_AREA) for f in frames]).astype(np.float32) / 255
    d = np.concatenate([[0.0], np.abs(np.diff(g, axis=0)).mean((1, 2))])  # d[t]: t-1 -> t
    med = np.median(d[1:])
    cuts = []
    for t in range(1, len(d)):
        nb = max(d[t - 1] if t - 1 >= 1 else 0, d[t + 1] if t + 1 < len(d) else 0)
        if d[t] > max(5 * med, 0.04) and d[t] > 1.8 * nb:
            cuts.append(t)
    keep = []
    for c in cuts:  # drop the earlier cut of a too-close pair (e.g. a flash right before a cut)
        if keep and c - keep[-1] < min_shot:
            keep[-1] = c
        elif c >= min_shot and len(frames) - c >= min_shot:
            keep.append(c)
    return keep


def plan_chunks(a, b, views, n_anchor, overlap):
    """Return (anchor_idx list (ref first), list of (ws, we) windows) for shot [a, b)."""
    L = b - a
    if L <= views:
        return [], [(a, b)]
    anchors = sorted(set(np.linspace(a, b - 1, n_anchor).round().astype(int).tolist()))
    mid = anchors[len(anchors) // 2]
    anchors = [mid] + [x for x in anchors if x != mid]
    W = views - len(anchors)
    step = W - overlap
    assert step > 0
    starts = list(range(a, b - W, step)) + [b - W]
    starts = sorted(set(starts))
    return anchors, [(s, s + W) for s in starts]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("clips", nargs="+")
    ap.add_argument("--views", type=int, default=20, help="total views per multi-view inference")
    ap.add_argument("--anchors", type=int, default=4, help="shared anchor frames per shot")
    ap.add_argument("--overlap", type=int, default=4, help="overlap frames between windows")
    ap.add_argument("--process_res", type=int, default=504, help="short side (lower_bound_resize)")
    ap.add_argument("--cuts", default="auto", help="'auto', 'none', or comma list of cut frames")
    ap.add_argument("--align", default="scale", choices=["scale", "scale_shift"],
                    help="per-chunk LSQ alignment in disparity space (scale-only avoids the contrast "
                         "collapse seen with scale+shift on this model's low-contrast output)")
    ap.add_argument("--model_id", default="da3")
    ap.add_argument("--extra_note", default="")
    args = ap.parse_args()

    with FileLock(GPU_LOCK):
        t0 = time.time()
        model = DepthAnything3.from_pretrained(CKPT_DIR).to("cuda").eval()
        t_load = time.time() - t0

        def infer(imgs, ref):
            p = model.inference(imgs, process_res=args.process_res,
                                process_res_method="lower_bound_resize", ref_view_strategy=ref)
            return 1.0 / np.maximum(p.depth.astype(np.float32), ZMIN), p.scale_factor

        for clip in args.clips:
            frames, fps, n = read_frames(clip)
            if args.cuts == "auto":
                cuts = detect_cuts(frames)
            elif args.cuts == "none":
                cuts = []
            else:
                cuts = sorted(int(x) for x in args.cuts.split(","))
            bounds = [0] + cuts + [n]
            print(f"[{args.model_id}] {clip}: {n} frames, cuts={cuts}", flush=True)
            torch.cuda.reset_peak_memory_stats()
            torch.cuda.synchronize()
            t1 = time.time()
            out = None
            log = []
            n_inf = 0
            for a, b in zip(bounds[:-1], bounds[1:]):
                anchors, wins = plan_chunks(a, b, args.views, args.anchors, args.overlap)
                K = len(anchors)
                A_ref = None
                filled = a
                shot_s = []
                for wi, (ws, we) in enumerate(wins):
                    imgs = [frames[i] for i in anchors] + list(frames[ws:we])
                    d, sf = infer(imgs, "first" if K else "middle")
                    n_inf += 1
                    if out is None:
                        out = np.zeros((n,) + d.shape[1:], np.float32)
                    dA, dW = d[:K], d[K:]
                    if wi == 0:
                        s, t = 1.0, 0.0
                        A_ref = dA
                    else:
                        ov = filled - ws
                        src = np.concatenate([dA.reshape(-1), dW[:ov].reshape(-1)])
                        dst = np.concatenate([A_ref.reshape(-1), out[ws:filled].reshape(-1)])
                        lo, hi = np.percentile(dst, [1, 99])
                        m = (dst >= lo) & (dst <= hi)
                        x, y = src[m].astype(np.float64), dst[m].astype(np.float64)
                        if args.align == "scale":
                            s, t = float((x * y).sum() / (x * x).sum()), 0.0
                        else:
                            A = np.stack([x, np.ones_like(x)], 1)
                            s, t = (float(v) for v in np.linalg.lstsq(A, y, rcond=None)[0])
                    shot_s.append(s)
                    dW = np.maximum(s * dW + t, 1e-3)  # keep positive (Z <= 1 km)
                    ov = filled - ws
                    if ov > 0:
                        w = ((np.arange(ov) + 1) / (ov + 1)).astype(np.float32)[:, None, None]
                        out[ws:filled] = (1 - w) * out[ws:filled] + w * dW[:ov]
                    out[filled:we] = dW[ov:]
                    filled = we
                    log.append(f"[{ws},{we})s={s:.3f},t={t:+.4f},msf={sf:.2f}" if sf is not None
                               else f"[{ws},{we})s={s:.3f},t={t:+.4f}")
                assert filled == b
                # Re-anchor the shot to the median chunk instead of chunk 0 (chunk 0 can be an outlier,
                # e.g. starting mid-dissolve): divide by the median fitted scale.
                med_s = float(np.median(shot_s))
                if args.align == "scale" and med_s > 0:
                    out[a:b] /= med_s
                log.append(f"shot[{a},{b}) rescaled by 1/{med_s:.3f}")
            torch.cuda.synchronize()
            secs = time.time() - t1
            peak = torch.cuda.max_memory_allocated() / 1e9
            peak_res = torch.cuda.max_memory_reserved() / 1e9
            H, W = out.shape[1:]
            meta = {
                "model_name": "Depth Anything 3 Nested Giant-Large 1.1 (any-view giant + metric large)",
                "checkpoint": "depth-anything/DA3NESTED-GIANT-LARGE-1.1",
                "native_output": "metric_depth",
                "input_resolution": [int(W), int(H)],
                "seconds_total": round(secs, 2),
                "fps_throughput": round(n / secs, 2),
                "peak_vram_gb": round(peak, 2),
                "notes": (
                    f"Stored disp = 1/max(Z,{ZMIN}) with Z in metres from the nested model "
                    f"(any-view giant depth scaled by the metric-large branch). process_res="
                    f"{args.process_res} lower_bound_resize -> {W}x{H}, bf16 autocast, torch SDPA (no "
                    f"xformers). Shots split at hard cuts {cuts} (auto frame-diff detector; dissolves "
                    f"kept in-shot); shots are independent (no alignment across a cut). Within a shot: "
                    f"multi-view chunks of {args.views} views = {args.anchors} shared anchor frames "
                    f"(spread over the shot; shot-middle anchor is the reference view) + windows of "
                    f"{args.views - args.anchors} consecutive frames overlapping by {args.overlap}. "
                    f"Chunk 0 of each shot is the initial reference; later chunks get one LSQ "
                    f"{'scale-only (s*d, no shift)' if args.align == 'scale' else 'scale+shift'} "
                    f"in disparity space fitted jointly on anchor frames (vs chunk-0 anchors) + overlap "
                    f"frames (vs stitched result), 1-99 pct inlier band; overlap linearly cross-faded; "
                    f"finally each shot is divided by the median fitted scale so the metric anchor is "
                    f"the median chunk (values stay ~1/metres). "
                    f"{n_inf} inferences. Per-window fits (msf = nested metric scale factor): "
                    f"{'; '.join(log)}. seconds_total = inference only (excl. weight load "
                    f"{t_load:.1f}s and decode); GPU may have been shared with other jobs. "
                    f"peak_vram = torch max_memory_allocated (reserved {peak_res:.2f} GB). "
                    f"{args.extra_note}").strip(),
            }
            save_outputs(args.model_id, clip, out, fps, meta, rgb_frames=frames)
            print(f"[{args.model_id}] {clip}: {n} frames {W}x{H} in {secs:.1f}s, peak {peak:.2f} GB",
                  flush=True)
            print("   " + "; ".join(log), flush=True)


if __name__ == "__main__":
    main()

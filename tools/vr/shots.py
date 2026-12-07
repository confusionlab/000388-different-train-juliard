"""Hard-cut detection + per-shot disparity normalisation.

Relative depth models have an arbitrary scale/shift per shot (and temporal models smear that
scale across a cut). Normalising each shot on its own keeps the stereo strength consistent.
Cross-dissolves are not cuts; they stay inside one shot.
"""
import cv2
import numpy as np


def detect_cuts(frames_bgr_or_rgb, thresh=0.45, min_len=8):
    """Return sorted frame indices where a new shot starts (always includes 0)."""
    hists = []
    prev_small = None
    scores = [0.0]
    for i, f in enumerate(frames_bgr_or_rgb):
        small = cv2.resize(f, (160, 90), interpolation=cv2.INTER_AREA)
        hsv = cv2.cvtColor(small, cv2.COLOR_RGB2HSV)
        h = cv2.calcHist([hsv], [0, 1, 2], None, [16, 8, 8], [0, 180, 0, 256, 0, 256])
        cv2.normalize(h, h)
        if hists:
            corr = cv2.compareHist(hists[-1], h, cv2.HISTCMP_CORREL)
            mad = np.abs(small.astype(np.float32) - prev_small).mean() / 255.0
            scores.append((1 - corr) * 0.6 + mad * 2.0)
        hists.append(h)
        prev_small = small.astype(np.float32)
    cuts = [0]
    for i in range(1, len(scores)):
        s = scores[i]
        local = np.median(scores[max(1, i - 6):i + 7]) if len(scores) > 2 else 0
        if s > thresh and s > 3 * local and i - cuts[-1] >= min_len:
            cuts.append(i)
    return cuts


def normalize_per_shot(disp, cuts, lo_q=1.0, hi_q=99.5):
    """Robust [0,1] normalisation, computed once per shot (never per frame)."""
    disp = disp.astype(np.float32)
    out = np.empty_like(disp)
    bounds = list(cuts) + [len(disp)]
    ranges = []
    for a, b in zip(bounds[:-1], bounds[1:]):
        seg = disp[a:b]
        sample = seg[:: max(1, len(seg) // 40)]
        lo, hi = np.percentile(sample, [lo_q, hi_q])
        out[a:b] = np.clip((seg - lo) / max(hi - lo, 1e-6), 0, 1)
        ranges.append((int(a), int(b), float(lo), float(hi)))
    return out, ranges

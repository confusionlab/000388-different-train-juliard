"""Register a generated 360° backdrop to the clip so it continues the video exactly at its edges.

The outpainting model was given the reference frame projected at its viewer size (68° wide, straight
ahead), but it re-renders the whole canvas: the scene comes back zoomed (~1.4x) and shifted, so the
surroundings no longer line up with the video. This script:

  1. renders the panorama into the reference frame's own perspective camera (same FOV and aspect);
  2. matches SIFT features between that view and the reference frame and fits a homography (RANSAC);
  3. remaps the panorama so the generated content lands where the video is: full correction up to 50°
     from straight ahead, easing to the untouched panorama by 85° (the back half is not modified);
  4. pastes the exact reference frame into its region with a multi-band (Laplacian) blend, so the
     backdrop around the frame is a seamless continuation of the actual footage.

  python tools/vr/align_env.py [clip ...] [--fov 68]
Reads public/vr/env/<clip>.jpg (backed up once to .work/env_gen/<clip>_unaligned.jpg) and
tools/vr/env_refs/<clip>.jpg; writes public/vr/env/<clip>.jpg and a check image .work/env_gen/<clip>_aligned_check.jpg
"""
import argparse
import json
import math
import shutil
from pathlib import Path

import cv2
import numpy as np

HERE = Path(__file__).parent
ROOT = HERE.parent.parent
ENV = ROOT / "public" / "vr" / "env"
REFS = HERE / "env_refs"
WORK = ROOT / ".work" / "env_gen"


def dirs_for(W, H):
    lon = (np.arange(W) + 0.5) / W * 2 * math.pi - math.pi
    lat = math.pi / 2 - (np.arange(H) + 0.5) / H * math.pi
    lon, lat = np.meshgrid(lon, lat)
    return np.cos(lat) * np.sin(lon), np.sin(lat), np.cos(lat) * np.cos(lon)  # x right, y up, z forward


def dir_to_equi(x, y, z, W, H):
    lon = np.arctan2(x, z)
    lat = np.arcsin(np.clip(y, -1, 1))
    return ((lon + math.pi) / (2 * math.pi) * W - 0.5).astype(np.float32), ((math.pi / 2 - lat) / math.pi * H - 0.5).astype(np.float32)


def render_view(pano, w, h, tan_x, tan_y):
    """Perspective view (straight ahead) of an equirect pano, w x h pixels."""
    W, H = pano.shape[1], pano.shape[0]
    u = ((np.arange(w) + 0.5) / w) * 2 - 1
    v = 1 - ((np.arange(h) + 0.5) / h) * 2
    u, v = np.meshgrid(u, v)
    x, y, z = u * tan_x, v * tan_y, np.ones_like(u)
    n = np.sqrt(x * x + y * y + z * z)
    mx, my = dir_to_equi(x / n, y / n, z / n, W, H)
    return cv2.remap(pano, mx, my, cv2.INTER_LINEAR, borderMode=cv2.BORDER_WRAP)


def fit_homography(ref, view):
    sift = cv2.SIFT_create(nfeatures=6000, contrastThreshold=0.02)
    g1 = cv2.cvtColor(ref, cv2.COLOR_BGR2GRAY)
    g2 = cv2.cvtColor(view, cv2.COLOR_BGR2GRAY)
    k1, d1 = sift.detectAndCompute(g1, None)
    k2, d2 = sift.detectAndCompute(g2, None)
    m = cv2.BFMatcher(cv2.NORM_L2).knnMatch(d1, d2, k=2)
    good = [a for a, b in (p for p in m if len(p) == 2) if a.distance < 0.78 * b.distance]
    if len(good) < 12:
        raise RuntimeError(f"only {len(good)} feature matches")
    p1 = np.float32([k1[g.queryIdx].pt for g in good])
    p2 = np.float32([k2[g.trainIdx].pt for g in good])
    Hm, inl = cv2.findHomography(p1, p2, cv2.RANSAC, 6.0, maxIters=20000, confidence=0.999)
    # fall back to a similarity if the homography is degenerate
    A, inl_s = cv2.estimateAffinePartial2D(p1, p2, method=cv2.RANSAC, ransacReprojThreshold=6.0)
    if Hm is None or inl.sum() < 0.6 * inl_s.sum():
        Hm = np.vstack([A, [0, 0, 1]])
        inl = inl_s
    return Hm, int(inl.sum()), len(good)


def lap_blend(a, b, mask, levels=6):
    """Multi-band blend: mask=1 -> a, 0 -> b."""
    ga = [a.astype(np.float32)]
    gb = [b.astype(np.float32)]
    gm = [mask.astype(np.float32)]
    for _ in range(levels):
        ga.append(cv2.pyrDown(ga[-1]))
        gb.append(cv2.pyrDown(gb[-1]))
        gm.append(cv2.pyrDown(gm[-1]))
    out = None
    for i in range(levels, -1, -1):
        if i == levels:
            la, lb = ga[i], gb[i]
        else:
            size = (ga[i].shape[1], ga[i].shape[0])
            la = ga[i] - cv2.pyrUp(ga[i + 1], dstsize=size)
            lb = gb[i] - cv2.pyrUp(gb[i + 1], dstsize=size)
        m = gm[i][..., None]
        lvl = la * m + lb * (1 - m)
        out = lvl if out is None else cv2.pyrUp(out, dstsize=(lvl.shape[1], lvl.shape[0])) + lvl
    return np.clip(out, 0, 255).astype(np.uint8)


def align(clip, fov):
    src = ENV / f"{clip}.jpg"
    WORK.mkdir(parents=True, exist_ok=True)
    backup = WORK / f"{clip}_unaligned.jpg"
    if not backup.exists():
        shutil.copy2(src, backup)
    pano = cv2.imread(str(backup))
    ref = cv2.imread(str(REFS / f"{clip}.jpg"))
    H, W = pano.shape[:2]
    h0, w0 = ref.shape[:2]
    tan_x = math.tan(math.radians(fov) / 2)
    tan_y = tan_x * h0 / w0

    # 1-2: where does the reference frame's content sit in the generated pano?
    view = render_view(pano, w0, h0, tan_x, tan_y)
    Hm, n_in, n_good = fit_homography(ref, view)
    sx = math.hypot(Hm[0, 0], Hm[1, 0])
    # 3: remap. out(d) = pano(d') with d' = unproject(Hm . project(d)), eased by the angle from ahead
    x, y, z = dirs_for(W, H)
    front = z > 0.02
    zz = np.where(front, z, 1.0)
    px = (x / zz / tan_x + 1) / 2 * w0  # reference-frame pixel coordinates (extrapolated outside the frame)
    py = (1 - y / zz / tan_y) / 2 * h0
    den = Hm[2, 0] * px + Hm[2, 1] * py + Hm[2, 2]
    qx = (Hm[0, 0] * px + Hm[0, 1] * py + Hm[0, 2]) / den
    qy = (Hm[1, 0] * px + Hm[1, 1] * py + Hm[1, 2]) / den
    vx = (qx / w0 * 2 - 1) * tan_x
    vy = (1 - qy / h0 * 2) * tan_y
    n = np.sqrt(vx * vx + vy * vy + 1)
    dx, dy, dz = vx / n, vy / n, 1 / n
    ang = np.degrees(np.arccos(np.clip(z, -1, 1)))
    t = np.clip((ang - 50) / 35, 0, 1)
    w = np.where(front, 1 - t * t * (3 - 2 * t), 0.0)
    ox, oy, oz = x + (dx - x) * w, y + (dy - y) * w, z + (dz - z) * w
    nn = np.sqrt(ox * ox + oy * oy + oz * oz)
    mx, my = dir_to_equi(ox / nn, oy / nn, oz / nn, W, H)
    aligned = cv2.remap(pano, mx, my, cv2.INTER_LANCZOS4, borderMode=cv2.BORDER_WRAP)

    # 4: paste the exact reference frame (multi-band blend over a ~1.5° feather)
    u = np.where(front, x / zz / tan_x, 9.0)
    v = np.where(front, y / zz / tan_y, 9.0)
    rmx = ((u + 1) / 2 * (w0 - 1)).astype(np.float32)
    rmy = ((1 - (v + 1) / 2) * (h0 - 1)).astype(np.float32)
    proj = cv2.remap(ref, rmx, rmy, cv2.INTER_LANCZOS4, borderMode=cv2.BORDER_REPLICATE)
    inside = (np.abs(u) <= 1) & (np.abs(v) <= 1)
    proj = np.where(inside[..., None], proj, aligned)
    e = np.minimum(1 - np.abs(u), 1 - np.abs(v))
    mask = np.clip(e / 0.04, 0, 1) * inside
    out = lap_blend(proj, aligned, mask)
    cv2.imwrite(str(src), out, [cv2.IMWRITE_JPEG_QUALITY, 92])

    # check image: reference | before (generated, same camera) | after
    after = render_view(out, w0, h0, tan_x, tan_y)
    wide_t = math.tan(math.radians(110) / 2)
    wide_before = render_view(pano, 960, int(960 * h0 / w0), wide_t, wide_t * h0 / w0)
    wide_after = render_view(out, 960, int(960 * h0 / w0), wide_t, wide_t * h0 / w0)
    s = 480 / w0
    row1 = np.concatenate([cv2.resize(im, (480, int(h0 * s))) for im in (ref, view, after)], 1)
    row2 = np.concatenate([wide_before, wide_after], 1)
    row2 = cv2.resize(row2, (row1.shape[1], int(row2.shape[0] * row1.shape[1] / row2.shape[1])))
    cv2.imwrite(str(WORK / f"{clip}_aligned_check.jpg"), np.concatenate([row1, row2], 0), [cv2.IMWRITE_JPEG_QUALITY, 85])
    # residual: how well does the generated content now match the frame?
    g_ref = cv2.cvtColor(ref, cv2.COLOR_BGR2GRAY).astype(np.float32)
    g_al = cv2.cvtColor(render_view(aligned, w0, h0, tan_x, tan_y), cv2.COLOR_BGR2GRAY).astype(np.float32)
    g_before = cv2.cvtColor(view, cv2.COLOR_BGR2GRAY).astype(np.float32)
    ncc = lambda a, b: float(np.corrcoef(cv2.GaussianBlur(a, (0, 0), 3).ravel(), cv2.GaussianBlur(b, (0, 0), 3).ravel())[0, 1])
    info = dict(clip=clip, matches=n_good, inliers=n_in, scale=round(sx, 3),
                ncc_before=round(ncc(g_ref, g_before), 3), ncc_after=round(ncc(g_ref, g_al), 3))
    print(json.dumps(info))
    return info


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("clips", nargs="*", default=["quartet_color", "quartet_bw", "usa_1940s", "europe_1944"])
    ap.add_argument("--fov", type=float, default=68.0)
    a = ap.parse_args()
    results = [align(c, a.fov) for c in a.clips]
    meta_p = ENV / "prompts.json"
    if meta_p.exists():
        meta = json.loads(meta_p.read_text(encoding="utf-8"))
        for r in results:
            if r["clip"] in meta:
                meta[r["clip"]]["alignment"] = {k: v for k, v in r.items() if k != "clip"}
        meta_p.write_text(json.dumps(meta, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()

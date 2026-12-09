"""Varnished-wood textures for the procedural instruments (run with the venv python; needs cv2).
usage: instr_textures.py <out_dir>   -> <kind>_top.png, <kind>_back.png, <kind>_maple.png for violin, viola, cello"""
import os, sys
import cv2
import numpy as np
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from instr_common import params, full_outline, plate_uv, fhole_path

out = sys.argv[1]
os.makedirs(out, exist_ok=True)
rng = np.random.default_rng(7)


def fbm(h, w, scale, octaves=4):
    """Smooth noise in [-1, 1]."""
    acc = np.zeros((h, w), np.float32); amp = 1.0; tot = 0
    for o in range(octaves):
        s = max(2, int(scale / 2 ** o))
        n = rng.standard_normal((h // s + 3, w // s + 3)).astype(np.float32)
        acc += amp * cv2.resize(n, (w, h), interpolation=cv2.INTER_CUBIC); tot += amp; amp *= 0.5
    return acc / tot


def save(name, rgb):
    cv2.imwrite(os.path.join(out, name), cv2.cvtColor((np.clip(rgb, 0, 1) * 255).astype(np.uint8), cv2.COLOR_RGB2BGR))


for kind in ("violin", "viola", "cello"):
    p = params(kind)
    H = 2048
    wmm = 2 * 104 * p["sx"] * 1.04
    lmm = p["body"] / 0.98
    W = int(H * wmm / lmm)
    ppm = H / lmm  # pixels per mm

    def px(x, y):
        u, v = plate_uv(p, np.asarray(x, float), np.asarray(y, float))
        return np.stack([u * W, (1 - v) * H], -1)

    mask = np.zeros((H, W), np.uint8)
    cv2.fillPoly(mask, [px(*full_outline(p, 16).T).astype(np.int32)], 255)
    dist = cv2.distanceTransform(mask, cv2.DIST_L2, 5) / ppm  # mm from the edge
    yy, xx = np.mgrid[0:H, 0:W].astype(np.float32)
    xmm = (xx / W - 0.5) * wmm
    ymm = (1 - yy / H) * lmm
    s = p["s"]
    edge_shade = 0.72 + 0.28 * np.clip(dist / (14 * s), 0, 1) ** 0.7
    purf = ((dist > 3.6 * s) & (dist < 5.0 * s)).astype(np.float32)
    purf_mid = ((dist > 4.05 * s) & (dist < 4.55 * s)).astype(np.float32)
    blot = 1 + 0.07 * fbm(H, W, 300)

    # ---- top: spruce, straight grain along the length, f-holes
    grain_w = 1.5 * s ** 0.5
    ph = xmm / grain_w * 2 * np.pi + 2.5 * fbm(H, W, 500, 2) + 0.4 * fbm(H, W, 12, 2)
    lum = 1 + 0.085 * np.sin(ph) + 0.03 * fbm(H, W, 3, 1)
    top = np.array(p["top_rgb"], np.float32) / 255 * (lum * edge_shade * blot)[..., None]
    top = top * (1 - purf[..., None]) + np.array([0.03, 0.025, 0.02]) * purf[..., None]
    top = top * (1 - purf_mid[..., None]) + np.array([0.62, 0.48, 0.28]) * purf_mid[..., None]
    fh = np.zeros((H, W), np.uint8)
    c, hw, eyes = fhole_path(p)
    for sgn in (1, -1):
        for (x, y), r in zip(c, hw):
            q = px(sgn * x, y)
            cv2.circle(fh, (int(q[0]), int(q[1])), max(1, int(r * ppm)), 255, -1, cv2.LINE_AA)
        for (x, y, r) in eyes:
            q = px(sgn * x, y)
            cv2.circle(fh, (int(q[0]), int(q[1])), int(r * ppm), 255, -1, cv2.LINE_AA)
        mid = c[len(c) // 2]
        for dx in (-3.6 * s, 3.6 * s):  # the two nicks
            q = px(sgn * (mid[0] + dx), mid[1])
            cv2.circle(fh, (int(q[0]), int(q[1])), max(1, int(0.9 * s * ppm)), 255, -1, cv2.LINE_AA)
    fhf = cv2.GaussianBlur(fh, (0, 0), 1.0).astype(np.float32)[..., None] / 255
    top = top * (1 - fhf) + np.array([0.012, 0.010, 0.008]) * fhf
    save(f"{kind}_top.png", top)
    cv2.imwrite(os.path.join(out, f"{kind}_top_fholes.png"), fh)

    # ---- back: two-piece flamed maple, flames across, mirrored at the centre joint
    per = 7.0 * s ** 0.6
    ph = (ymm + 0.22 * np.abs(xmm)) / per * 2 * np.pi + 3.0 * fbm(H, W, 220, 3) + 0.8 * fbm(H, W, 25, 2)
    flame = np.sin(ph)
    lum = 1 + 0.17 * flame * (0.7 + 0.3 * fbm(H, W, 120, 2)) + 0.03 * np.sin(xmm / (1.1 * s ** 0.5) * 2 * np.pi)
    joint = np.exp(-(xmm / (0.35 * s)) ** 2) * 0.25
    back = np.array(p["back_rgb"], np.float32) / 255 * (lum * edge_shade * blot * (1 - joint))[..., None]
    back = back * (1 - purf[..., None]) + np.array([0.03, 0.025, 0.02]) * purf[..., None]
    back = back * (1 - purf_mid[..., None]) + np.array([0.60, 0.45, 0.26]) * purf_mid[..., None]
    save(f"{kind}_back.png", back)

    # ---- flamed maple tile for ribs, neck and scroll (u along the grain, flames across)
    T = 1024
    yy, xx = np.mgrid[0:T, 0:T].astype(np.float32)
    k = 14  # flames per tile, integer so the tile repeats
    ph = xx / T * k * 2 * np.pi + 2.2 * np.sin(yy / T * 2 * np.pi) + 1.2 * np.sin(yy / T * 6 * np.pi + 1.0)
    lum = 1 + 0.16 * np.sin(ph) + 0.03 * np.sin(yy / T * 90 * 2 * np.pi)
    save(f"{kind}_maple.png", np.array(p["back_rgb"], np.float32) / 255 * lum[..., None] * 0.95)
print("textures ->", out)

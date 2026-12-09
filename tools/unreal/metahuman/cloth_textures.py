"""Procedural, perfectly tileable fabric textures for the digital-double costume.

numpy / scipy / PIL / cv2 only.  Everything is generated periodically:
  * noise is band-limited white noise filtered in Fourier space (periodic by construction),
  * cellular structures use scipy cKDTree with a periodic boxsize,
  * analytic patterns (weaves, dots) use modular coordinates with integer repeat counts,
  * stamped strokes are drawn into a padded canvas whose margins are folded back (wrap).
All lengths are physical millimetres.  Image x = U (fabric weft / across grain),
image y (rows, downward) = V (fabric grain), matching Unreal texture UV orientation.

Normal maps: tangent space, OpenGL / Blender convention (+X right, +Y up = toward image
top / decreasing V).  Unreal expects DirectX (-Y): tick "Flip Green Channel" on import.

Usage:
  python cloth_textures.py [tulle crepe suiting leather preview]   (default: all)
Outputs: T:/unreal/metahuman/cloth/tex/
"""
import json
import math
import os
import sys
import time

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont
from scipy import ndimage
from scipy.spatial import cKDTree

OUT = r"T:\unreal\metahuman\cloth\tex"
SQ3 = math.sqrt(3.0)
NORMAL_CONVENTION = ("tangent space, OpenGL/Blender (+Y up). R = X(+U right), G = Y(+ toward image top), "
                     "B = Z; encoded n*0.5+0.5. Unreal is DirectX: enable 'Flip Green Channel' on the "
                     "texture (or 1-G in the material). Import with compression TC_Normalmap, sRGB off.")
MANIFEST = {}
T0 = time.time()


def log(*a):
    print(f"[{time.time() - T0:7.1f}s]", *a, flush=True)


# ----------------------------------------------------------------------------- helpers
def axes(H, W, Lx, Ly):
    sx, sy = Lx / W, Ly / H
    return (np.arange(W) + 0.5) * sx, (np.arange(H) + 0.5) * sy, sx, sy


def noise(H, W, Lx, Ly, cx, cy=None, rng=None):
    """Periodic gaussian noise, unit std, correlation (gaussian sigma) cx/cy mm per axis."""
    cy = cx if cy is None else cy
    w = rng.standard_normal((H, W)).astype(np.float32)
    F = np.fft.rfft2(w)
    fy = np.fft.fftfreq(H, d=Ly / H)[:, None]
    fx = np.fft.rfftfreq(W, d=Lx / W)[None, :]
    F *= np.exp(-2.0 * np.pi ** 2 * ((fx * cx) ** 2 + (fy * cy) ** 2))
    n = np.fft.irfft2(F, s=(H, W)).astype(np.float32)
    n -= n.mean()
    return n / (n.std() + 1e-12)


def blur(a, sig_mm, sx, sy):
    return ndimage.gaussian_filter(a, sigma=(sig_mm / sy, sig_mm / sx), mode="wrap")


def smoothstep(e0, e1, x):
    t = np.clip((x - e0) / (e1 - e0), 0.0, 1.0)
    return t * t * (3 - 2 * t)


def height_to_normal(h, sx, sy):
    """h in mm.  OpenGL: ny = -dh/d(up) = +dh/d(row)."""
    dhdx = (np.roll(h, -1, 1) - np.roll(h, 1, 1)) / (2 * sx)
    dhdr = (np.roll(h, -1, 0) - np.roll(h, 1, 0)) / (2 * sy)
    n = np.stack([-dhdx, dhdr, np.ones_like(h)], -1)
    n /= np.linalg.norm(n, axis=-1, keepdims=True)
    return n.astype(np.float32)


def save_normal(path, n):
    Image.fromarray(np.clip(np.round((n * 0.5 + 0.5) * 255), 0, 255).astype(np.uint8), "RGB").save(path)


def save_grey(path, a):
    Image.fromarray(np.clip(np.round(a * 255), 0, 255).astype(np.uint8), "L").save(path)


def fold_max(P, M, H, W):
    """Fold the M-pixel margins of padded canvas P (H+2M, W+2M) back into an (H, W) tile."""
    Q = P[M:M + H].copy()
    Q[H - M:] = np.maximum(Q[H - M:], P[:M])
    Q[:M] = np.maximum(Q[:M], P[M + H:M + H + M])
    out = Q[:, M:M + W].copy()
    out[:, W - M:] = np.maximum(out[:, W - M:], Q[:, :M])
    out[:, :M] = np.maximum(out[:, :M], Q[:, M + W:M + W + M])
    return out


def wrap_pts(p, Lx, Ly):
    p = np.mod(p, [Lx, Ly])
    p[p[:, 0] >= Lx, 0] = 0.0
    p[p[:, 1] >= Ly, 1] = 0.0
    return p


def voronoi(H, W, Lx, Ly, pts, warp=None, k=3):
    """Periodic Voronoi.  Returns e12, e13 (perpendicular distance to the bisectors with the
    2nd / 3rd nearest site, mm) and the nearest-site index."""
    box = np.array([Lx, Ly])
    pts = wrap_pts(pts.copy(), Lx, Ly)
    tree = cKDTree(pts, boxsize=box)
    x, y, sx, sy = axes(H, W, Lx, Ly)
    e12 = np.empty((H, W), np.float32)
    e13 = np.empty((H, W), np.float32)
    id1 = np.empty((H, W), np.int32)
    step = max(1, (1 << 20) // W)
    for r0 in range(0, H, step):
        r1 = min(H, r0 + step)
        X = np.broadcast_to(x[None, :], (r1 - r0, W)).astype(np.float64)
        Y = np.broadcast_to(y[r0:r1, None], (r1 - r0, W)).astype(np.float64)
        if warp is not None:
            X = X + warp[0][r0:r1]
            Y = Y + warp[1][r0:r1]
        q = wrap_pts(np.stack([X.ravel(), Y.ravel()], 1), Lx, Ly)
        d, ii = tree.query(q, k=k)
        c = pts[ii]
        dv = c[:, 1:, :] - c[:, :1, :]
        dv -= box * np.round(dv / box)
        L = np.linalg.norm(dv, axis=2)
        e = (d[:, 1:] ** 2 - d[:, :1] ** 2) / (2 * L)
        e12[r0:r1] = e[:, 0].reshape(r1 - r0, W)
        e13[r0:r1] = e[:, 1].reshape(r1 - r0, W)
        id1[r0:r1] = ii[:, 0].reshape(r1 - r0, W)
    return e12, e13, id1


def stat(a):
    return dict(min=round(float(a.min()), 4), max=round(float(a.max()), 4), mean=round(float(a.mean()), 4))


def add_entry(name, res, Lx, Ly, **kw):
    MANIFEST[name] = dict(file=name, resolution=list(res), tile_mm=dict(U=round(Lx, 6), V=round(Ly, 6)),
                          texel_mm=dict(U=round(Lx / res[0], 6), V=round(Ly / res[1], 6)),
                          uv_scale_per_metre=dict(U=round(1000.0 / Lx, 4), V=round(1000.0 / Ly, 4)), **kw)


# ----------------------------------------------------------------------------- tulle
A_HEX = 1.0             # hole centre-to-centre distance (mm), rows horizontal
THREAD_W = 0.09         # thread width (mm)
DOT_D = 3.0             # flock dot diameter (mm)


def tulle_net(H, W, ncells, ndouble, seed):
    """Honeycomb net: holes on a triangular lattice (rows along U, alternate rows offset by
    half a cell) -> hexagonal holes with their two vertical sides along the grain (V)."""
    rng = np.random.default_rng(seed)
    Lx, Ly = ncells * A_HEX, ndouble * A_HEX * SQ3
    nrows = 2 * ndouble
    jj, ii = np.mgrid[0:nrows, 0:ncells]
    pts = np.stack([(ii + 0.5 * (jj % 2) + 0.25) * A_HEX, (jj + 0.5) * A_HEX * SQ3 / 2], -1).reshape(-1, 2)
    pts += rng.normal(0, 0.022, pts.shape)              # slight mesh irregularity
    e12, e13, _ = voronoi(H, W, Lx, Ly, pts)
    _, _, sx, sy = axes(H, W, Lx, Ly)
    e = np.minimum(e12, e13)
    node = np.exp(-(np.maximum(e12, e13) / (1.6 * THREAD_W)) ** 2)   # thread junctions
    r = 0.5 * THREAD_W * (1 + 0.10 * noise(H, W, Lx, Ly, 0.25, rng=rng)) * (1 + 0.30 * node)
    aa = 0.75 * max(sx, sy)
    opac = np.clip((r - e) / (2 * aa) + 0.5, 0, 1).astype(np.float32)
    hgt = np.sqrt(np.clip(r * r - e * e, 0, None)) + 0.25 * THREAD_W * node * (e < r)
    hgt += 0.002 * noise(H, W, Lx, Ly, 0.03, rng=rng) * (e < r)        # fibre surface
    hgt = blur(hgt.astype(np.float32), 0.6 * max(sx, sy), sx, sy)    # round off the silhouette slope
    return opac, hgt, Lx, Ly


def flock_dots(H, W, Lx, Ly, centres, seed):
    """Round flocked dots with a fuzzy fibrous rim.  Returns opacity mask and height (mm)."""
    rng = np.random.default_rng(seed)
    x, y, sx, sy = axes(H, W, Lx, Ly)
    R = DOT_D / 2
    s = np.full((H, W), -1e3, np.float32)               # signed distance, + inside
    for (cx, cy) in centres:
        dx = ((x - cx + Lx / 2) % Lx - Lx / 2)[None, :]
        dy = ((y - cy + Ly / 2) % Ly - Ly / 2)[:, None]
        D = np.hypot(dx, dy)
        th = np.arctan2(dy, dx)
        Rt = np.full_like(D, R)
        for kk in range(2, 7):                          # very slight out-of-round
            Rt += R * rng.normal(0, 0.006) * np.cos(kk * th + rng.uniform(0, 2 * np.pi))
        s = np.maximum(s, (Rt - D).astype(np.float32))
    nf = noise(H, W, Lx, Ly, 0.006, rng=rng)
    nm = noise(H, W, Lx, Ly, 0.025, rng=rng)
    sd = s + 0.02 * nm + 0.018 * nf
    mask = np.clip(sd / 0.045 + 0.5, 0, 1)
    # short stray flock fibres lying around the rim (padded canvas, folded = wrap)
    M = int(math.ceil(0.4 / min(sx, sy)))
    P = np.zeros((H + 2 * M, W + 2 * M), np.uint8)
    SH = 4
    for (cx, cy) in centres:
        n = 2200
        a = rng.uniform(0, 2 * np.pi, n)
        r0 = R + rng.normal(-0.02, 0.025, n)
        ang = a + rng.uniform(-np.pi, np.pi, n) * 0.75
        ln = np.clip(rng.lognormal(np.log(0.035), 0.45, n), 0.012, 0.12)
        p0 = np.stack([cx + r0 * np.cos(a), cy + r0 * np.sin(a)], 1)
        p1 = p0 + np.stack([ln * np.cos(ang), ln * np.sin(ang)], 1)
        for k in range(n):
            q0 = (int(round((p0[k, 0] / sx + M - 0.5) * (1 << SH))), int(round((p0[k, 1] / sy + M - 0.5) * (1 << SH))))
            q1 = (int(round((p1[k, 0] / sx + M - 0.5) * (1 << SH))), int(round((p1[k, 1] / sy + M - 0.5) * (1 << SH))))
            cv2.line(P, q0, q1, int(rng.uniform(90, 220)), max(1, int(round(0.008 / sx))), cv2.LINE_AA, SH)
    fib = blur(fold_max(P, M, H, W).astype(np.float32) / 255.0, 0.003, sx, sy)
    mask = np.maximum(mask, fib).astype(np.float32)
    # height: raised pile plateau with soft shoulder, velvet micro texture
    H0 = 0.12
    hgt = H0 * smoothstep(-0.03, 0.15, sd) * (1 + 0.10 * nf + 0.05 * nm)
    hgt = np.maximum(hgt, 0.035 * fib)
    hgt = blur(hgt.astype(np.float32), 0.006, sx, sy)
    return mask, hgt


def make_tulle():
    log("tulle: net 2048 (8 x 5 double rows)")
    opac, hgt, Lx, Ly = tulle_net(2048, 2048, 8, 5, seed=11)
    _, _, sx, sy = axes(2048, 2048, Lx, Ly)
    save_grey(os.path.join(OUT, "tulle_net_opacity.png"), opac)
    save_normal(os.path.join(OUT, "tulle_net_normal.png"), height_to_normal(hgt, sx, sy))
    cov_net = float(opac.mean())
    common_net = dict(
        structure=f"hexagonal (honeycomb) net, hole pitch {A_HEX} mm along U, row pitch {A_HEX*SQ3/2:.6f} mm "
                  f"along V, thread width ~{THREAD_W} mm (thicker at junctions), +-0.022 mm jitter",
        repeat="8 cells (U) x 5 double-rows (V)")
    add_entry("tulle_net_opacity.png", (2048, 2048), Lx, Ly, kind="opacity", channels="L: 1 = thread, 0 = hole",
              colorspace="linear (sRGB off), compression Masks/Grayscale", value_range=stat(opac),
              coverage_mean=round(cov_net, 4), **common_net,
              use="Opacity / OpacityMask (masked or translucent). Fade to coverage_mean at distance "
                  "(lerp by pixel footprint) to avoid aliasing/moire.")
    add_entry("tulle_net_normal.png", (2048, 2048), Lx, Ly, kind="normal", channels="RGB tangent normal",
              normal_convention=NORMAL_CONVENTION, relief="round nylon threads, radius ~0.045 mm",
              **common_net, use="Normal of the net (holes are flat; they are masked anyway).")

    log("tulle: dot mask 2048")
    L = 12.0 * math.sqrt(2.0)                       # 16.970563 mm, 2 dots per tile
    cen = [(L / 4, L / 4), (3 * L / 4, 3 * L / 4)]
    dmask, _ = flock_dots(2048, 2048, L, L, cen, seed=21)
    save_grey(os.path.join(OUT, "tulle_dot_mask.png"), dmask)
    add_entry("tulle_dot_mask.png", (2048, 2048), L, L, kind="mask", channels="L: 1 = flock dot, 0 = none",
              colorspace="linear (sRGB off)", value_range=stat(dmask), coverage_mean=round(float(dmask.mean()), 4),
              structure=f"round flocked dots, diameter {DOT_D} mm, quincunx (45 deg diagonal grid), nearest-"
                        f"neighbour distance 12.000 mm; dots at (L/4, L/4) and (3L/4, 3L/4); fuzzy fibrous rim "
                        f"(~0.05-0.2 mm)", use="Independent dot layer when net and dots are tiled separately.")

    log("tulle: combined 4096 (17 cells x 10 double rows)")
    Hc = 4096
    opac_n, hgt_n, Lx, Ly = tulle_net(Hc, Hc, 17, 10, seed=31)
    _, _, sx, sy = axes(Hc, Hc, Lx, Ly)
    cen = [(Lx / 4, Ly / 4), (3 * Lx / 4, 3 * Ly / 4)]
    dmc, dh = flock_dots(Hc, Hc, Lx, Ly, cen, seed=41)
    oc = np.maximum(opac_n, dmc)
    hc = np.maximum(hgt_n, dh)
    save_grey(os.path.join(OUT, "tulle_opacity.png"), oc)
    save_normal(os.path.join(OUT, "tulle_normal.png"), height_to_normal(hc, sx, sy))
    # an auxiliary dot mask of the combined tile, handy to drive flock roughness/colour
    save_grey(os.path.join(OUT, "tulle_dots_in_tile.png"), dmc)
    nn = math.hypot(Lx / 2, Ly / 2)
    common = dict(
        repeat="17 net cells (U) x 10 double-rows (V); 2 dots per tile at (L/4, L/4) and (3L/4, 3L/4)",
        structure=f"hex net as tulle_net_* plus {DOT_D} mm flock dots on a quincunx grid; dot nearest-neighbour "
                  f"distance {nn:.3f} mm (target 12; diagonal at {math.degrees(math.atan2(Ly, Lx)):.2f} deg "
                  f"instead of 45 because the tile is 17 x 17.32 mm)")
    add_entry("tulle_opacity.png", (Hc, Hc), Lx, Ly, kind="opacity", channels="L: 1 = thread or dot, 0 = hole",
              colorspace="linear (sRGB off)", value_range=stat(oc), coverage_mean=round(float(oc.mean()), 4),
              coverage_net_only=round(float(opac_n.mean()), 4), coverage_dots_only=round(float(dmc.mean()), 4),
              **common, use="Single-texture tulle opacity. Fade to coverage_mean at distance; base colour black "
                            "(sRGB ~0.02), threads roughness ~0.45-0.55 (nylon), dots ~0.9 (flock)")
    add_entry("tulle_normal.png", (Hc, Hc), Lx, Ly, kind="normal", channels="RGB tangent normal",
              normal_convention=NORMAL_CONVENTION,
              relief="threads radius ~0.045 mm, dots raised ~0.12 mm with soft 0.15 mm shoulder + velvet noise",
              **common)
    add_entry("tulle_dots_in_tile.png", (Hc, Hc), Lx, Ly, kind="mask",
              channels="L: 1 = flock dot (same tile as tulle_opacity)", colorspace="linear (sRGB off)",
              value_range=stat(dmc), **common,
              use="Optional: lerp roughness (nylon 0.5 -> flock 0.9) / sheen between threads and dots.")
    return cov_net, float(oc.mean())


# ----------------------------------------------------------------------------- crepe
def squiggle(rng, step=0.03):
    """Short worm stroke: gentle curvature, sometimes an S, sometimes one angular bend."""
    L = rng.uniform(1.0, 3.0)
    n = max(4, int(L / step))
    th = rng.uniform(0, 2 * np.pi)
    kap = rng.normal(0, 0.7)
    bend_at = rng.integers(n // 4, 3 * n // 4) if rng.random() < 0.4 else -1
    bend = rng.choice([-1, 1]) * rng.uniform(0.8, 1.7)
    p = np.zeros((n, 2))
    for i in range(1, n):
        kap += rng.normal(0, 1.0) * math.sqrt(step) * 2.0
        kap = np.clip(kap, -1.6, 1.6)
        th += kap * step
        if i == bend_at:
            th += bend
        p[i] = p[i - 1] + step * np.array([math.cos(th), math.sin(th)])
    return p - p.mean(0)


def make_crepe():
    log("crepe")
    rng = np.random.default_rng(51)
    N = 2048
    Lx = Ly = 60.0
    x, y, sx, sy = axes(N, N, Lx, Ly)
    # plain weave, 240 x 240 threads (0.25 mm pitch), slight waviness + per-thread thickness
    nth = 240
    p = Lx / nth
    X = x[None, :] + 0.02 * noise(N, N, Lx, Ly, 0.8, rng=rng)
    Y = y[:, None] + 0.02 * noise(N, N, Lx, Ly, 0.8, rng=rng)
    fi, fj = X / p, Y / p
    i, j = np.floor(fi).astype(int), np.floor(fj).astype(int)
    u, v = fi - i, fj - j
    ti = 1 + 0.10 * rng.standard_normal(nth)
    tj = 1 + 0.10 * rng.standard_normal(nth)
    pw = np.sqrt(np.clip(1 - ((u - 0.5) / (0.47 * ti[i % nth])) ** 2, 0, 1))
    pf = np.sqrt(np.clip(1 - ((v - 0.5) / (0.47 * tj[j % nth])) ** 2, 0, 1))
    hw = pw * (0.45 + 0.55 * (0.5 + 0.5 * np.cos(np.pi * (fj - i))))
    hf = pf * (0.45 + 0.55 * (0.5 - 0.5 * np.cos(np.pi * (fi - j))))
    weave = np.maximum(hw, hf).astype(np.float32)
    del X, Y, fi, fj, i, j, u, v, pw, pf, hw, hf
    # crepe pebble (twisted yarn) + soft crinkle
    pebble = noise(N, N, Lx, Ly, 0.05, rng=rng)
    crinkle = noise(N, N, Lx, Ly, 0.6, rng=rng)
    # embossed squiggles: jittered grid of short curved strokes, drawn with wrap
    M = 160
    P = np.zeros((N + 2 * M, N + 2 * M), np.uint8)
    SH = 4
    # strokes on a jittered grid, rejected if they come closer than GAP to an existing stroke
    # (periodic occupancy grid at OCC mm resolution) -> dense but separate dashes, like the jacquard
    G = 42
    cell = Lx / G
    OCC, GAP = 0.05, 0.42                     # GAP = centre-line clearance (stroke 0.3 + 0.12 gap)
    no = int(round(Lx / OCC))
    occ = np.zeros((no, no), bool)
    rr = int(math.ceil(GAP / OCC))
    dy_, dx_ = np.mgrid[-rr:rr + 1, -rr:rr + 1]
    disk = (dx_ ** 2 + dy_ ** 2) <= (GAP / OCC) ** 2
    ddx, ddy = dx_[disk], dy_[disk]
    placed = 0
    order = rng.permutation(G * G)
    for g in order:
        gy, gx = divmod(int(g), G)
        for _ in range(8):
            c = np.array([(gx + rng.uniform(0, 1)) * cell, (gy + rng.uniform(0, 1)) * cell])
            pts = squiggle(rng) + c
            oi = np.round(pts / OCC).astype(int) % no
            if occ[oi[:, 1], oi[:, 0]].any():
                continue
            occ[(oi[:, 1, None] + ddy[None]) % no, (oi[:, 0, None] + ddx[None]) % no] = True
            q = np.round((pts / [sx, sy] + M - 0.5) * (1 << SH)).astype(np.int32)
            wpx = max(2, int(round(rng.uniform(0.24, 0.32) / sx)))
            cv2.polylines(P, [q.reshape(-1, 1, 2)], False, 255, wpx, cv2.LINE_AA, SH)
            placed += 1
            break
    log(f"crepe: {placed} squiggles placed")
    marks = fold_max(P, M, N, N).astype(np.float32) / 255.0
    ridge = blur(marks, 0.05, sx, sy)
    ridge = np.clip(ridge / max(ridge.max(), 1e-6), 0, 1)
    h = 0.010 * weave + 0.004 * pebble + 0.006 * crinkle + 0.028 * ridge
    nrm = height_to_normal(h.astype(np.float32), sx, sy)
    rough = 0.845 + 0.015 * noise(N, N, Lx, Ly, 0.3, rng=rng) + 0.012 * pebble - 0.05 * ridge - 0.01 * (weave - 0.5)
    rough = np.clip(rough, 0.74, 0.92).astype(np.float32)
    save_normal(os.path.join(OUT, "crepe_normal.png"), nrm)
    save_grey(os.path.join(OUT, "crepe_roughness.png"), rough)
    mark_cov = float((marks > 0.5).mean())
    common = dict(structure=f"plain weave {nth} x {nth} threads per tile (pitch {p} mm, ~0.010 mm relief) + crepe "
                            f"pebble/crinkle noise + {placed} non-touching embossed squiggles (1-3 mm long, 0.24-0.32 mm wide, "
                            f"~0.028 mm raised, {mark_cov*100:.0f}% area)")
    add_entry("crepe_normal.png", (N, N), Lx, Ly, kind="normal", channels="RGB tangent normal",
              normal_convention=NORMAL_CONVENTION, **common)
    add_entry("crepe_roughness.png", (N, N), Lx, Ly, kind="roughness", channels="L: roughness 0..1",
              colorspace="linear (sRGB off)", value_range=stat(rough), **common,
              use="Roughness directly (squiggles ~0.05 smoother, jacquard sheen). Base colour black crepe "
                  "sRGB ~(0.025, 0.025, 0.027), specular 0.5, optional cloth sheen.")


# ----------------------------------------------------------------------------- suiting
def make_suiting():
    log("suiting")
    rng = np.random.default_rng(61)
    N = 2048
    Lx = Ly = 20.0
    nwarp, nweft = 200, 128                    # ends along U (warp runs along V), picks along V
    px, py = Lx / nwarp, Ly / nweft
    x, y, sx, sy = axes(N, N, Lx, Ly)
    X = x[None, :] + 0.006 * noise(N, N, Lx, Ly, 0.4, 0.15, rng=rng)
    Y = y[:, None] + 0.006 * noise(N, N, Lx, Ly, 0.15, 0.4, rng=rng)
    fi, fj = X / px, Y / py
    i, j = np.floor(fi).astype(int), np.floor(fj).astype(int)
    u, v = fi - i, fj - j
    im, jm = i % nwarp, j % nweft
    tw = 1 + 0.07 * rng.standard_normal(nwarp)
    tf = 1 + 0.07 * rng.standard_normal(nweft)
    slub_w = 1 + 0.08 * noise(N, N, Lx, Ly, 0.02, 0.5, rng=rng)        # thickness along warp
    slub_f = 1 + 0.08 * noise(N, N, Lx, Ly, 0.5, 0.02, rng=rng)
    pw = np.clip(1 - ((u - 0.5) / (0.48 * tw[im] * slub_w)) ** 2, 0, 1) ** 0.6
    pf = np.clip(1 - ((v - 0.5) / (0.48 * tf[jm] * slub_f)) ** 2, 0, 1) ** 0.6
    # 2/2 twill: warp i over weft j when (i + j) % 4 in {0, 1}
    ci = ((-i) % 4) + 1
    cj = ((2 - j) % 4) + 1
    lw = 0.5 + 0.5 * np.cos(2 * np.pi * (fj - ci) / 4)
    lf = 0.5 + 0.5 * np.cos(2 * np.pi * (fi - cj) / 4)
    # warp-faced suiting: warp floats dominate the face, the weft sits lower and flatter
    hw = pw * (0.25 + 0.75 * lw ** 0.8)
    hf = 0.72 * pf * (0.25 + 0.75 * lf ** 0.8)
    # yarn twist striations (Z twist, faint) and fibre fuzz aligned with each yarn
    hw *= 1 + 0.035 * np.cos(2 * np.pi * (Y / 0.09 - 0.7 * u))
    hf *= 1 + 0.035 * np.cos(2 * np.pi * (X / 0.08 - 0.7 * v))
    fuzz_w = noise(N, N, Lx, Ly, 0.006, 0.04, rng=rng)
    fuzz_f = noise(N, N, Lx, Ly, 0.04, 0.006, rng=rng)
    top_w = hw >= hf
    h = np.where(top_w, hw + 0.07 * fuzz_w, hf + 0.07 * fuzz_f)
    del X, Y, fi, fj, i, j, u, v, pw, pf, lw, lf, hw, hf, slub_w, slub_f
    h += 0.06 * noise(N, N, Lx, Ly, 0.01, rng=rng)                    # loose surface fibres (wool hairiness)
    h += 0.10 * noise(N, N, Lx, Ly, 0.6, rng=rng)                     # cloth undulation
    A = 0.04
    hm = blur((A * h).astype(np.float32), 0.012, sx, sy)              # fibre halo softens the yarn edges
    nrm = height_to_normal(hm, sx, sy)
    hn = (hm - hm.min()) / (hm.max() - hm.min())
    rough = 0.83 - 0.11 * hn + 0.015 * noise(N, N, Lx, Ly, 0.03, rng=rng) + 0.01 * noise(N, N, Lx, Ly, 0.8, rng=rng)
    rough = np.clip(rough, 0.68, 0.87).astype(np.float32)
    save_normal(os.path.join(OUT, "suiting_normal.png"), nrm)
    save_grey(os.path.join(OUT, "suiting_roughness.png"), rough)
    gx, gy = 1 / px, -1 / py
    rib = 4 / math.hypot(gx, gy)
    ang = math.degrees(math.atan2(py, px))
    common = dict(structure=f"2/2 right-hand twill, {nwarp} warp ends (pitch {px} mm along U) x {nweft} picks "
                            f"(pitch {py} mm along V) per tile; diagonal ribs at {ang:.2f} deg from U rising to the "
                            f"right, rib pitch {rib:.4f} mm perpendicular ({4*px:.2f} mm along U); per-yarn thickness, "
                            f"slubs, twist striations and fibre fuzz; relief ~0.04 mm")
    add_entry("suiting_normal.png", (N, N), Lx, Ly, kind="normal", channels="RGB tangent normal",
              normal_convention=NORMAL_CONVENTION, **common)
    add_entry("suiting_roughness.png", (N, N), Lx, Ly, kind="roughness", channels="L: roughness 0..1",
              colorspace="linear (sRGB off)", value_range=stat(rough), **common,
              use="Roughness directly (float tops smoother). Base colour black wool sRGB ~(0.03, 0.03, 0.032); "
                  "a faint cloth sheen helps.")


# ----------------------------------------------------------------------------- leather
def make_leather():
    log("leather")
    rng = np.random.default_rng(71)
    N = 2048
    Lx = Ly = 50.0
    x, y, sx, sy = axes(N, N, Lx, Ly)

    def cells(n, jit, warp_amp, warp_c):
        c = Lx / n
        jj, ii = np.mgrid[0:n, 0:n]
        pts = np.stack([(ii + 0.5 + rng.uniform(-jit, jit, ii.shape)) * c,
                        (jj + 0.5 + rng.uniform(-jit, jit, ii.shape)) * c], -1).reshape(-1, 2)
        wx = warp_amp * noise(N, N, Lx, Ly, warp_c, rng=rng)
        wy = warp_amp * noise(N, N, Lx, Ly, warp_c, rng=rng)
        e12, e13, idx = voronoi(N, N, Lx, Ly, pts, warp=(wx, wy))
        return np.minimum(e12, e13), idx, len(pts)

    e, idx, npt = cells(70, 0.45, 0.13, 0.3)           # ~0.71 mm pebble cells, organic outlines
    ch = 1 + 0.25 * rng.standard_normal(npt)
    # U-shaped soft grooves (zero slope at the cell border) + gently domed pillows
    h = (0.0055 * (1 - np.exp(-(e / 0.075) ** 2)) + 0.003 * np.tanh(e / 0.25)) * ch[idx]
    h += 0.0015 * noise(N, N, Lx, Ly, 0.06, rng=rng)    # faint sub-grain
    groove = np.exp(-(e / 0.06) ** 2)
    # pores: sparse tiny depressions, biased to the grooves
    npore = int(Lx * Ly * 3)
    pp = rng.uniform(0, 1, (npore, 2)) * [N, N]
    D = np.zeros((N, N), np.float32)
    pi_, pj_ = pp[:, 1].astype(int) % N, pp[:, 0].astype(int) % N
    np.add.at(D, (pi_, pj_), rng.uniform(0.3, 1.0, npore) * (0.4 + 0.6 * groove[pi_, pj_]))
    pores = blur(D, 0.022, sx, sy)
    pores /= pores.max()
    h -= 0.006 * pores
    h += 0.006 * noise(N, N, Lx, Ly, 1.5, rng=rng) + 0.0012 * noise(N, N, Lx, Ly, 0.12, rng=rng)
    h = blur(h.astype(np.float32), 0.02, sx, sy)
    nrm = height_to_normal(h, sx, sy)
    rough = (0.40 + 0.07 * groove + 0.06 * pores + 0.02 * noise(N, N, Lx, Ly, 1.2, rng=rng)
             + 0.012 * noise(N, N, Lx, Ly, 0.05, rng=rng) - 0.015 * (ch[idx] - 1))
    rough = np.clip(rough, 0.34, 0.52).astype(np.float32)
    save_normal(os.path.join(OUT, "leather_normal.png"), nrm)
    save_grey(os.path.join(OUT, "leather_roughness.png"), rough)
    common = dict(structure="smooth calf: periodic Voronoi pebble grain (70 x 70 sites per tile, ~0.71 mm, "
                            "domain-warped, rounded, ~0.008 mm deep soft grooves) + faint sub-grain + ~7500 tiny pores "
                            "(~0.05 mm) + very soft undulation; no creases")
    add_entry("leather_normal.png", (N, N), Lx, Ly, kind="normal", channels="RGB tangent normal",
              normal_convention=NORMAL_CONVENTION, **common)
    add_entry("leather_roughness.png", (N, N), Lx, Ly, kind="roughness", channels="L: roughness 0..1",
              colorspace="linear (sRGB off)", value_range=stat(rough), **common,
              use="Roughness directly (grooves/pores rougher). Base colour black calf sRGB ~(0.02, 0.02, 0.022), "
                  "specular 0.5; optional clear-coat 0.3 / roughness 0.3 for polished toe caps.")


# ----------------------------------------------------------------------------- preview
def load(name, mode=None):
    im = Image.open(os.path.join(OUT, name))
    return im.convert(mode) if mode else im


def shade(name):
    """Normal map -> grazing-light lambert, contrast stretched (for inspection only)."""
    n = np.asarray(load(name), np.float32) / 127.5 - 1
    l = np.array([-0.55, 0.45, 0.70])
    l /= np.linalg.norm(l)
    s = n @ l
    lo, hi = np.percentile(s, [0.5, 99.5])
    return Image.fromarray((np.clip((s - lo) / (hi - lo + 1e-6), 0, 1) * 255).astype(np.uint8), "L")


def tile2(im):
    w, h = im.size
    out = Image.new(im.mode, (2 * w, 2 * h))
    for oy in (0, h):
        for ox in (0, w):
            out.paste(im, (ox, oy))
    return out


def srgb2lin(c):
    c = np.asarray(c, np.float32)
    return np.where(c <= 0.04045, c / 12.92, ((c + 0.055) / 1.055) ** 2.4)


def lin2srgb(c):
    c = np.clip(c, 0, 1)
    return np.where(c <= 0.0031308, c * 12.92, 1.055 * c ** (1 / 2.4) - 0.055)


def tulle_render(fov_mm, size, rot_deg=11.0, ss=4):
    """Orthographic render of tulle_opacity/normal over skin, field of view fov_mm."""
    op = np.asarray(load("tulle_opacity.png"), np.float32) / 255
    dots = np.asarray(load("tulle_dots_in_tile.png"), np.float32) / 255
    nm = np.asarray(load("tulle_normal.png"), np.float32) / 127.5 - 1
    Lx, Ly = MANIFEST["tulle_opacity.png"]["tile_mm"]["U"], MANIFEST["tulle_opacity.png"]["tile_mm"]["V"]
    H, W = op.shape
    n_ss = size * ss
    t = (np.arange(n_ss) + 0.5) / n_ss * fov_mm - fov_mm / 2
    PX, PY = np.meshgrid(t, t)
    a = math.radians(rot_deg)
    U = math.cos(a) * PX - math.sin(a) * PY + 3.1
    V = math.sin(a) * PX + math.cos(a) * PY + 5.7
    mx = (U / Lx * W - 0.5).astype(np.float32)
    my = (V / Ly * H - 0.5).astype(np.float32)
    interp = cv2.INTER_AREA if False else cv2.INTER_LINEAR

    def samp(img):
        return cv2.remap(img, mx, my, interp, borderMode=cv2.BORDER_WRAP)

    o, d = samp(op), samp(dots)
    n = np.stack([samp(nm[..., k].copy()) for k in range(3)], -1)
    n /= np.linalg.norm(n, axis=-1, keepdims=True) + 1e-6
    # rotate tangent frame by the UV rotation (normal map is in UV space; y-up)
    nx = math.cos(a) * n[..., 0] - math.sin(a) * n[..., 1]
    ny = math.sin(a) * n[..., 0] + math.cos(a) * n[..., 1]
    n = np.stack([nx, ny, n[..., 2]], -1)
    L = np.array([-0.45, 0.5, 0.74])
    L /= np.linalg.norm(L)
    Hh = (L + [0, 0, 1]) / np.linalg.norm(L + [0, 0, 1])
    ndl = np.clip(n @ L, 0, 1)
    ndh = np.clip(n @ Hh, 0, 1)
    # skin with soft form shading
    g = 0.75 + 0.25 * np.cos((PX / fov_mm) * 2.2)[..., None]
    skin = srgb2lin([0.80, 0.60, 0.50]) * g
    alb = np.where(d[..., None] > 0.5, srgb2lin([0.012] * 3), srgb2lin([0.03] * 3))
    spec = np.where(d > 0.5, 0.0, 0.10 * ndh ** 40)[..., None]
    fab = alb * (0.25 + 0.95 * ndl[..., None]) + spec
    col = skin * (1 - o[..., None]) + fab * o[..., None]
    col = cv2.resize(col.astype(np.float32), (size, size), interpolation=cv2.INTER_AREA)
    return Image.fromarray((lin2srgb(col) * 255).astype(np.uint8), "RGB")


def make_preview():
    log("preview")
    font = ImageFont.load_default(size=15)
    names = [k for k in ["tulle_net_opacity.png", "tulle_net_normal.png", "tulle_dot_mask.png", "tulle_opacity.png",
                         "tulle_normal.png", "crepe_normal.png", "crepe_roughness.png", "suiting_normal.png",
                         "suiting_roughness.png", "leather_normal.png", "leather_roughness.png"] if k in MANIFEST]
    C = 360           # panel size
    cols = []
    for nm in names:
        im = load(nm)
        panels = [tile2(im).resize((C, C), Image.LANCZOS).convert("RGB")]
        if MANIFEST[nm]["kind"] == "normal":
            panels.append(tile2(shade(nm)).resize((C, C), Image.LANCZOS).convert("RGB"))
            src = tile2(shade(nm))
        else:
            src = tile2(im)
        w, h = src.size
        panels.append(src.crop((w // 2 - C // 2, h // 2 - C // 2, w // 2 + C // 2, h // 2 + C // 2)).convert("RGB"))
        cols.append((nm, panels))
    pad, lab = 8, 40
    ncol = 3
    rows = math.ceil(len(cols) / ncol)
    cw = 3 * C + 4 * pad
    sheet_w = ncol * cw
    rend100 = tulle_render(100.0, 2 * C + pad)
    rend25 = tulle_render(25.0, 2 * C + pad)
    sheet_h = rows * (C + lab + pad) + (2 * C + pad) + lab + 2 * pad
    sheet = Image.new("RGB", (sheet_w, sheet_h), (40, 40, 44))
    dr = ImageDraw.Draw(sheet)
    for k, (nm, panels) in enumerate(cols):
        r, c = divmod(k, ncol)
        x0, y0 = c * cw + pad, r * (C + lab + pad) + pad
        m = MANIFEST[nm]
        dr.text((x0, y0), f"{nm}  {m['resolution'][0]}px  {m['tile_mm']['U']:.3f} x {m['tile_mm']['V']:.3f} mm",
                fill=(230, 230, 230), font=font)
        sub = "2x2 tile | " + ("shaded 2x2 | " if m["kind"] == "normal" else "") + "seam crossing 1:1"
        dr.text((x0, y0 + 18), sub, fill=(160, 160, 160), font=font)
        for p, im in enumerate(panels):
            sheet.paste(im, (x0 + p * (C + pad), y0 + lab))
    y0 = rows * (C + lab + pad) + pad
    dr.text((pad, y0), "tulle_opacity + tulle_normal over skin: 100 mm field of view (left), 25 mm (right)",
            fill=(230, 230, 230), font=font)
    sheet.paste(rend100, (pad, y0 + lab - 10))
    sheet.paste(rend25, (2 * pad + rend100.size[0], y0 + lab - 10))
    sheet.save(os.path.join(OUT, "preview.jpg"), quality=90)
    rend100.save(os.path.join(OUT, "preview_tulle_100mm.jpg"), quality=92)
    tulle_render(25.0, 1200).save(os.path.join(OUT, "preview_tulle_25mm.jpg"), quality=92)


# ----------------------------------------------------------------------------- main
def main():
    os.makedirs(OUT, exist_ok=True)
    mpath = os.path.join(OUT, "textures.json")
    if os.path.exists(mpath):
        MANIFEST.update(json.load(open(mpath)).get("textures", {}))
    parts = sys.argv[1:] or ["tulle", "crepe", "suiting", "leather", "preview"]
    if "tulle" in parts:
        make_tulle()
    if "crepe" in parts:
        make_crepe()
    if "suiting" in parts:
        make_suiting()
    if "leather" in parts:
        make_leather()
    doc = dict(
        generator="tools/unreal/metahuman/cloth_textures.py (numpy/scipy/PIL/cv2, fully periodic)",
        uv_convention="UV in metres = fabric grain; U = image x (left->right), V = image y (top->bottom). "
                      "Material UV scale = 1000 / tile_mm per axis (see uv_scale_per_metre). Tiles may be "
                      "non-square physically while square in pixels (anisotropic texels) - scale U and V separately.",
        normal_convention=NORMAL_CONVENTION,
        roughness_convention="8-bit linear greyscale, value/255 = roughness; import sRGB off (Masks).",
        textures=MANIFEST)
    json.dump(doc, open(mpath, "w"), indent=2)
    if "preview" in parts:
        make_preview()
    log("done")


if __name__ == "__main__":
    main()

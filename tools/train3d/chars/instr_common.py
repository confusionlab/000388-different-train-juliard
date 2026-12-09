"""Shared geometry of the procedural violin-family instruments (millimetres; no bpy / cv2 here).
Body frame: x across (+x = treble side), y along the body from the bottom end (0) to the neck root (body), z up
through the top plate; z = 0 is the middle of the ribs."""
import numpy as np

LOWER = [(0, 0), (40, 2), (75, 18), (98, 48), (104, 78), (100, 108), (93, 130), (91, 142), (95, 153)]
CBOUT = [(95, 153), (80, 158), (64, 173), (56, 195), (60, 215), (71, 228), (83, 234)]
UPPER = [(83, 234), (79, 246), (80, 262), (84, 285), (80, 312), (66, 335), (42, 350), (18, 355), (0, 355)]


def catmull(pts, n=8):
    pts = np.array(pts, float)
    P = np.vstack([2 * pts[0] - pts[1], pts, 2 * pts[-1] - pts[-2]])
    out = []
    for i in range(1, len(P) - 2):
        p0, p1, p2, p3 = P[i - 1], P[i], P[i + 1], P[i + 2]
        for t in np.linspace(0, 1, n, endpoint=False):
            out.append(0.5 * ((2 * p1) + (-p0 + p2) * t + (2 * p0 - 5 * p1 + 4 * p2 - p3) * t * t + (-p0 + 3 * p1 - 3 * p2 + p3) * t ** 3))
    out.append(pts[-1])
    return np.array(out)


def params(kind):
    s = {"violin": 1.0, "viola": 410 / 355, "cello": 755 / 355}[kind]
    p = dict(kind=kind, s=s, sx=s, body=355 * s, rib=30 * s, arch=15 * s, edge=3.5 * s, overhang=2.5 * s, neck=130 * s,
             fb_len=270 * s, fb_w0=24 * s, fb_w1=42 * s, fb_th=5 * s, fb_r=42 * s, bridge_y=160 * s, bridge_h=33 * s,
             bridge_w=41 * s, bridge_r=42 * s, proj=27 * s, overstand=6 * s, nut_sp=5.5 * s, bridge_sp=11.3 * s,
             string_d=[0.8, 0.7, 0.6, 0.4], endpin=0, chinrest=True,
             top_rgb=(150, 76, 28), back_rgb=(132, 60, 22))
    if kind == "viola":
        p.update(rib=38, string_d=[1.0, 0.8, 0.7, 0.5], top_rgb=(118, 50, 22), back_rgb=(104, 42, 18))
    if kind == "cello":
        p.update(sx=440 / 208, rib=118, arch=26, bridge_h=90, bridge_w=90, bridge_r=68, proj=81, neck=280, fb_len=580,
                 fb_w0=31, fb_w1=63, fb_r=65, overstand=20, nut_sp=7.3, bridge_sp=16.0, string_d=[1.8, 1.4, 1.1, 0.9],
                 endpin=300, chinrest=False, top_rgb=(146, 68, 24), back_rgb=(130, 56, 20))
    return p


def half_outline(p, n=8):
    """Right half of the body outline, bottom centre -> top centre."""
    o = np.vstack([catmull(LOWER, n)[:-1], catmull(CBOUT, n)[:-1], catmull(UPPER, n)])
    return o * np.array([p["sx"], p["s"]])


def full_outline(p, n=8):
    h = half_outline(p, n)
    left = h[1:-1][::-1] * np.array([-1, 1])
    return np.vstack([h, left])  # counter-clockwise seen from +z


def plate_uv(p, x, y):
    w = 2 * 104 * p["sx"] * 1.04
    return 0.5 + x / w, 0.01 + 0.98 * y / p["body"]


def fhole_path(p):
    """Centre line (x, y, half-width) of the treble-side f-hole and its two eyes (x, y, r); mirror x for the other."""
    pts = np.array([(25, 204), (30, 203), (33, 195), (35, 182), (39, 166), (44, 150), (47, 140), (50, 132), (55, 129)], float)
    c = catmull(pts, 10)
    t = np.linspace(0, 1, len(c))
    hw = 1.0 + 2.4 * np.sin(np.pi * t) ** 0.8
    sc = np.array([p["sx"], p["s"]])
    eyes = [(25.5 * p["sx"], 200.5 * p["s"], 3.4 * p["s"]), (55.5 * p["sx"], 133.5 * p["s"], 4.8 * p["s"])]
    return c * sc, hw * p["s"], eyes

"""Landmark-anchored sculpt deltas for ue_face_fitverts.py (characters round 4): the Creator's landmark edits stay on its identity model
(round 4 measured 1-2 mm of a 3-6 mm request), so the shape change is written as a per-vertex displacement and fitted with the
high-frequency delta on. Each op moves the vertices around one landmark (and its mirror partner) with a Gaussian falloff.
    python face_sculpt.py <pv>_fitverts.json <lm79.json> <ops.json> <out_delta.json> [--scale 1.0]
ops.json: [{"ids": [29, 2], "move": [out, fwd, up] cm, "r": 2.2}, ...]   out = away from the midline (signed per side), fwd = +y, up = +z
Landmark roles: see face_tweak.py. Checks that the landmarks lie on the vertex cloud (same space) and prints the displacement stats."""
import argparse, json
import numpy as np
from scipy.spatial import cKDTree
ap = argparse.ArgumentParser(); ap.add_argument("verts"); ap.add_argument("lm"); ap.add_argument("ops"); ap.add_argument("out")
ap.add_argument("--scale", type=float, default=1.0)
a = ap.parse_args()
V = np.array(json.load(open(a.verts))["verts"], float)
L = np.array(json.load(open(a.lm)), float)
d, _ = cKDTree(V).query(L)
print("landmark -> nearest vertex cm: median %.3f max %.3f" % (np.median(d), d.max()))
if np.median(d) > 0.5:
    raise SystemExit("landmarks and vertices are not in the same space")
xm = float(np.median(L[[3, 4, 5, 6, 7, 8, 12, 62, 64, 65]][:, 0]))
D = np.zeros_like(V)
for op in json.load(open(a.ops)):
    o, f, u = op["move"]; r = op["r"]
    for i in op["ids"]:
        sx = np.sign(L[i, 0] - xm) if abs(L[i, 0] - xm) > 0.3 else 0.0
        w = np.exp(-np.sum((V - L[i]) ** 2, axis=1) / r ** 2)
        if sx != 0:                                     # one side only: no pull across the midline
            w *= np.clip(0.5 + 2.0 * sx * (V[:, 0] - xm), 0, 1)
        D += w[:, None] * np.array([sx * o, f, u]) * a.scale
n = np.linalg.norm(D, axis=1) * 10
print("displacement mm: max %.2f p99 %.2f, verts > 1 mm %d of %d" % (n.max(), np.percentile(n, 99), (n > 1).sum(), len(n)))
json.dump({"delta": D.round(5).tolist(), "ops": a.ops, "scale": a.scale}, open(a.out, "w"))

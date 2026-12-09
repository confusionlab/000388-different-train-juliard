"""Post-pass on a simulated garment cache: per frame, cloth vertices that ended up inside the posed skin (pinned contact zones where the
body squashes, fast collisions) are pushed out along the skin normal to a small clearance. Continuous in the body motion (no pops).

    blender -b T:/unreal/metahuman/cloth/work/garments.blend -P bl_cloth_fix.py -- <garment> --in _final --out _fix [--clear 0.003] [--depth 0.03]
Reads <cache>/<garment><in>.pc2, writes <cache>/<garment><out>.pc2 and <garment><out>_fix.json (vertices moved per frame).
"""
import bpy, sys, os, json, time
import numpy as np
from mathutils import Vector
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from bl_cloth_lib import *

A = sys.argv[sys.argv.index("--") + 1:]
NAME = A[0]
TIN = A[A.index("--in") + 1] if "--in" in A else "_final"
TOUT = A[A.index("--out") + 1] if "--out" in A else "_fix"
CLEAR = float(A[A.index("--clear") + 1]) if "--clear" in A else 0.003
DEPTH = float(A[A.index("--depth") + 1]) if "--depth" in A else 0.03
sc = bpy.context.scene
data, start = pc2_read(os.path.join(CACHE, NAME + TIN + ".pc2"))
nf, nv = data.shape[:2]
skin = bpy.data.objects["c_skin"]
T = tris_of(skin.data)
W = PC2Writer(os.path.join(CACHE, NAME + TOUT + ".pc2"), nv, start, 1.0)
moved = []
t0 = time.time()
for f in range(nf):
    P = data[f].astype(np.float64).copy()
    if f >= T_POSE:                                   # only once seated (the transition is not exported)
        sc.frame_set(f)
        tree = bvh(world_verts(skin, True), T)
        L, N, Fi, D = nearest(tree, P, DEPTH + CLEAR)
        sd = np.where(Fi >= 0, ((P - L) * N).sum(1), 1.0)
        m = (sd < CLEAR) & (sd > -DEPTH)
        P[m] += N[m] * (CLEAR - sd[m])[:, None]
        moved.append(int(m.sum()))
    W.add(P)
    if f % 100 == 0:
        log(NAME, "frame", f, "/", nf, "moved", moved[-1] if moved else 0, "%.2f s/frame" % ((time.time() - t0) / (f + 1)))
W.close()
json.dump(dict(garment=NAME, frames=nf, moved_mean=float(np.mean(moved)), moved_max=int(np.max(moved)), clear=CLEAR, depth=DEPTH),
          open(os.path.join(CACHE, NAME + TOUT + "_fix.json"), "w"), indent=1)
log("FIX DONE", NAME, "moved per frame: mean %.0f max %d" % (np.mean(moved), np.max(moved)))

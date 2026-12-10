"""Post-pass on a simulated garment cache: per frame, cloth vertices that ended up inside the posed skin (pinned contact zones where the
body squashes, fast collisions) are pushed out along the skin normal to a small clearance. Continuous in the body motion (no pops).

    blender -b T:/unreal/metahuman/cloth/work/garments.blend -P bl_cloth_fix.py -- <garment> --in _final --out _fix [--clear 0.003] [--depth 0.03]
        [--iters 3] [--spread 3] [--core 0.8 | --no-core]
Reads <cache>/<garment><in>.pc2, writes <cache>/<garment><out>.pc2 and <garment><out>_fix.json (vertices moved per frame).
Round 2 (crease-aware): the push is repeated --iters times per frame (in the crease of a bent elbow a vertex pushed out of the forearm
can land inside the upper arm; one pass left sleeves 15-21 mm inside the skin), then the push is spread over --spread rings of mesh
neighbours (a smooth bulge instead of single spikes = the "pinch") and a last pass restores the clearance.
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
ITERS = int(A[A.index("--iters") + 1]) if "--iters" in A else 3
SPREAD = int(A[A.index("--spread") + 1]) if "--spread" in A else 3
sc = bpy.context.scene
data, start = pc2_read(os.path.join(CACHE, NAME + TIN + ".pc2"))
nf, nv = data.shape[:2]
skin = bpy.data.objects["c_skin"]
T = tris_of(skin.data)
W = PC2Writer(os.path.join(CACHE, NAME + TOUT + ".pc2"), nv, start, 1.0)
# elbow cores (sleeves): in a deep elbow crease the nearest skin face is ambiguous (the two skin surfaces overlap) and a vertex can be
# crushed to ~1 cm from the joint (round 1: the 14-21 mm "inside" sleeve vertices sat 1-3 cm from lowerarm_*). Each arm segment near the
# elbow gets a core capsule (CORE x the rest skin radius there); vertices inside a core are pushed out of both, alternating, before the
# skin push (they settle in the valley over the crease, which is where real cloth bridges a bent elbow).
CORE = float(A[A.index("--core") + 1]) if "--core" in A else 0.8
SIDES = [x for x in ("l", "r") if NAME.endswith("sleeve_" + x)] if "--no-core" not in A else []
arm = bpy.data.objects[ARM_NAME]; AWm = np.array(arm.matrix_world)


def joints(side):
    return [(AWm @ np.append(np.array(arm.pose.bones[n + side].head), 1))[:3] for n in ("upperarm_", "lowerarm_", "hand_")]


def seg_dist(P, a, b):
    ab = b - a; t = np.clip(((P - a) @ ab) / max(ab @ ab, 1e-12), 0, 1)
    Q = a + t[:, None] * ab
    return np.linalg.norm(P - Q, axis=1), Q, t


RAD = {}
if SIDES:
    sc.frame_set(0)                                   # sim frame 0 = the rest pose
    Vr = world_verts(skin, True)
    for sd_ in SIDES:
        U, E_, H = joints(sd_)
        ru = []
        for a, b, near_b in ((U, E_, True), (E_, H, False)):
            d, Q, t = seg_dist(Vr, a, b)
            band = (t > 0.55) & (t < 0.95) if near_b else (t > 0.05) & (t < 0.45)
            band &= d < 0.07
            ru.append(float(np.percentile(d[band], 30)) if band.sum() > 20 else 0.03)
        RAD[sd_] = ru
    log("elbow core radii (m, upper / fore arm near the elbow)", RAD, "x", CORE)


def core_push(P):
    hit = np.zeros(len(P), bool)
    for sd_ in SIDES:
        U, E_, H = joints(sd_)
        near = np.linalg.norm(P - E_, axis=1) < 0.12
        if not near.any(): continue
        Pn = P[near]
        for _ in range(4):
            moved = False
            for (a, b), r in zip(((U, E_), (E_, H)), RAD[sd_]):
                d, Q, t = seg_dist(Pn, a, b)
                m = d < CORE * r
                if m.any():
                    dirv = (Pn[m] - Q[m]) / np.maximum(d[m], 1e-6)[:, None]
                    Pn[m] = Q[m] + dirv * CORE * r; moved = True
                    idx = np.where(near)[0][m]; hit[idx] = True
            if not moved: break
        P[near] = Pn
    return hit


me = bpy.data.objects[NAME].data
E = np.empty(len(me.edges) * 2, np.int32); me.edges.foreach_get("vertices", E)
TAB, DEG = neighbours(None, nv, edges=E.reshape(-1, 2))


def signed(P, tree, maxd=0.05):
    L, N, Fi, D = nearest(tree, P, maxd)
    return np.where(Fi >= 0, ((P - L) * N).sum(1), 1.0), L, N


def push(P, tree):
    sd, L, N = signed(P, tree, DEPTH + CLEAR)
    m = (sd < CLEAR) & (sd > -DEPTH)
    P[m] += N[m] * (CLEAR - sd[m])[:, None]
    return m


moved = []; reverted = []
t0 = time.time()
for f in range(nf):
    P = data[f].astype(np.float64).copy()
    if f >= T_POSE:                                   # only once seated (the transition is not exported)
        sc.frame_set(f)
        tree = bvh(world_verts(skin, True), T)
        P0 = P.copy(); mm = np.zeros(nv, bool)
        if SIDES:
            mm |= core_push(P)
        for _ in range(ITERS):
            mm |= push(P, tree)
        if SPREAD and mm.any():
            Dp = P - P0
            Ds = smooth_field(Dp, TAB, DEG, SPREAD, 0.5)
            P = P0 + np.where(mm[:, None], Dp, np.where((np.linalg.norm(Ds, axis=1) > 1e-5)[:, None], 0.8 * Ds, 0.0))
            mm |= push(P, tree)
        if mm.any():
            # never worse than the simulation: where two skin surfaces overlap (elbow crease, armpit of a lowered arm) a push or the
            # spread can carry a vertex deeper into the other surface (viola_right's bow-arm armpit: 15 -> 35 mm) -> such vertices
            # get back the better of the raw and the pushed position, judged by the same signed distance as the check
            idx = np.where(mm)[0]
            s0, _, _ = signed(P0[idx], tree); s1, _, _ = signed(P[idx], tree)
            bad = s1 < np.minimum(s0, 0.0) - 1e-4
            P[idx[bad]] = P0[idx[bad]]
            reverted.append(int(bad.sum()))
        moved.append(int(mm.sum()))
    W.add(P)
    if f % 100 == 0:
        log(NAME, "frame", f, "/", nf, "moved", moved[-1] if moved else 0, "%.2f s/frame" % ((time.time() - t0) / (f + 1)))
W.close()
json.dump(dict(garment=NAME, frames=nf, moved_mean=float(np.mean(moved)), moved_max=int(np.max(moved)), clear=CLEAR, depth=DEPTH, iters=ITERS, spread=SPREAD, core=CORE if SIDES else None, core_radii=RAD,
               reverted_mean=float(np.mean(reverted)) if reverted else 0.0, reverted_max=int(np.max(reverted)) if reverted else 0),
          open(os.path.join(CACHE, NAME + TOUT + "_fix.json"), "w"), indent=1)
log("FIX DONE", NAME, "moved per frame: mean %.0f max %d" % (np.mean(moved), np.max(moved)))

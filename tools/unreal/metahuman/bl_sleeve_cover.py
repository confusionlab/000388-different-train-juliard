"""Geometric check of the sleeve caches (round 3): fraction of the forearm skin NOT covered by sleeve + cuff, per frame and side.
    blender -b T:/unreal/metahuman/cloth/work/garments.blend -P bl_sleeve_cover.py -- --tags _fix,_r3 --frames 0-1690:10 [--out file.json]
Frames are ANIMATION frames (sim frame = anim + T0). Skin = c_skin posed by the rig; forearm = vertices weighted > 0.5 to lowerarm_* and its
twist / corrective children (hands excluded); covered = a ray along the skin normal hits the cached sleeve or the skinned cuff within 6 cm.
Partial caches (a running sim) are read up to their last written frame. --skip-inside: forearm skin inside the cello mesh (the solved left
hand / forearm reach into the upper bout) is not counted (invisible)."""
import json, os, sys
import bpy
import numpy as np
from mathutils import Vector
from mathutils.bvhtree import BVHTree
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from bl_cloth_lib import CACHE, T0, pc2_read, tris_of

A = sys.argv[sys.argv.index("--") + 1:]
def opt(k, d): return A[A.index(k) + 1] if k in A else d
TAGS = opt("--tags", "_fix").split(",")
ab, _, st = opt("--frames", "0-1690:10").partition(":"); a0, a1 = ab.split("-")
FR = list(range(int(a0), int(a1) + 1, int(st or 1)))
OUT = opt("--out", "T:/unreal/metahuman/r3/sleeve_cover.json")
sc = bpy.context.scene
skin = bpy.data.objects["c_skin"]; arm = bpy.data.objects["mh_cellist"]
names = [g.name for g in skin.vertex_groups]
def desc(n):
    b = arm.data.bones[n]; return {n} | {c.name for c in b.children_recursive}
fore = {}
for sd in "lr":
    F = desc(f"lowerarm_{sd}") - desc(f"hand_{sd}")
    w = np.zeros(len(skin.data.vertices))
    for v in skin.data.vertices:
        for g in v.groups:
            if names[g.group] in F: w[v.index] += g.weight
    fore[sd] = np.where(w > 0.5)[0]
Fs = tris_of(skin.data)
def _load(t, sd):
    p = os.path.join(CACHE, f"g_sleeve_{sd}{t}.pc2")
    return pc2_read(p)[0] if os.path.exists(p) else np.zeros((0, 1, 3), np.float32)
caches = {t: {sd: _load(t, sd) for sd in "lr"} for t in TAGS}
for t in TAGS:
    print("COVER cache", t, {sd: caches[t][sd].shape[0] for sd in "lr"})
SF = {sd: tris_of(bpy.data.objects[f"g_sleeve_{sd}"].data) for sd in "lr"}
def ev(o):
    dg = bpy.context.evaluated_depsgraph_get(); e = o.evaluated_get(dg); m = e.to_mesh()
    co = np.empty(len(m.vertices) * 3); m.vertices.foreach_get("co", co); co = co.reshape(-1, 3)
    M = np.array(e.matrix_world); r = co @ M[:3, :3].T + M[:3, 3]; e.to_mesh_clear(); return r
def normals(V, F):
    fn = np.cross(V[F[:, 1]] - V[F[:, 0]], V[F[:, 2]] - V[F[:, 0]]); N = np.zeros_like(V)
    for k in range(3): np.add.at(N, F[:, k], fn)
    return N / (np.linalg.norm(N, axis=1, keepdims=True) + 1e-12)
res = {t: {"l": [], "r": []} for t in TAGS}
SKIP_IN = "--skip-inside" in A                         # skin inside the instrument is invisible: not counted
ins = bpy.data.objects["cellist_instrument"]
inside_frac = {"l": [], "r": []}
for f in FR:
    sf = f + T0
    sc.frame_set(sf)
    V = ev(skin); N = normals(V, Fs)
    inside = np.zeros(len(V), bool)
    if SKIP_IN:
        dg = bpy.context.evaluated_depsgraph_get(); ie = ins.evaluated_get(dg); im = ie.to_mesh()
        IV = np.array([v.co[:] for v in im.vertices]); IM = np.array(ie.matrix_world); IV = IV @ IM[:3, :3].T + IM[:3, 3]
        IT = BVHTree.FromPolygons([Vector(v) for v in IV], [p.vertices[:] for p in im.polygons]); ie.to_mesh_clear()
        for sd in "lr":
            for i in fore[sd]:
                loc, nn, _, dd = IT.find_nearest(Vector(V[i]))
                inside[i] = loc is not None and np.dot(V[i] - np.array(loc), np.array(nn)) < -0.002
            inside_frac[sd].append(round(float(inside[fore[sd]].mean()), 3))
    for sd in "lr":
        cuff = bpy.data.objects[f"g_cuff_{sd}"]; CV = ev(cuff); CF = tris_of(cuff.data)
        for t in TAGS:
            P = caches[t][sd]
            if sf >= len(P):
                res[t][sd].append(None); continue
            SV = P[sf].astype(float)
            allV = np.concatenate([SV, CV]); allF = np.concatenate([SF[sd], CF + len(SV)])
            tree = BVHTree.FromPolygons([Vector(v) for v in allV], allF.tolist())
            idx = fore[sd][~inside[fore[sd]]]
            if len(idx) == 0:
                res[t][sd].append(0.0); continue
            unc = sum(1 for i in idx if tree.ray_cast(Vector(V[i] + N[i] * 5e-4), Vector(N[i]), 0.06)[0] is None)
            res[t][sd].append(round(unc / len(idx), 4))
    print("COVER frame", f, {t: {sd: res[t][sd][-1] for sd in "lr"} for t in TAGS}, flush=True)
json.dump({"frames": FR, "uncovered_forearm_frac": res, "skip_inside": SKIP_IN, "inside_instrument_frac": inside_frac}, open(OUT, "w"))
if SKIP_IN:
    print("COVER forearm skin inside the instrument (mean):", {sd: round(float(np.mean(v)), 3) for sd, v in inside_frac.items() if v})
for t in TAGS:
    for sd in "lr":
        v = np.array([x for x in res[t][sd] if x is not None])
        if len(v):
            print("COVER SUMMARY", t, sd, "frames", len(v), "mean %.3f max %.3f frames>10%%: %d" % (v.mean(), v.max(), (v > 0.10).sum()))

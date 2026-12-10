"""Left hand vs the cello: fraction of the left-hand skin vertices INSIDE the instrument mesh (> 2 mm), MetaHuman and source avatar.
    blender -b <anim/cellist_retarget[_procplay].blend> -P bl_hand_contact.py -- [--step 20] [--json out.json]
Round 3 (captured clip): MH left hand 37 % of the vertices inside on average (74-80 % at frames 200 / 660, up to 6-10 cm deep).
Signed distance to the nearest instrument face (outward normals); every --step frames of the 1700-frame take."""
import json, sys
import bpy, numpy as np
from mathutils import Vector
from mathutils.bvhtree import BVHTree

A = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
def opt(k, d): return A[A.index(k) + 1] if k in A else d
STEP, OUT = int(opt("--step", "20")), opt("--json", "")
sc = bpy.context.scene
dg = lambda: bpy.context.evaluated_depsgraph_get()
ins = bpy.data.objects["cellist_instrument"]


def ev(o):
    e = o.evaluated_get(dg()); m = e.to_mesh(); co = np.empty(len(m.vertices) * 3); m.vertices.foreach_get("co", co)
    M = np.array(e.matrix_world); r = co.reshape(-1, 3) @ M[:3, :3].T + M[:3, 3]; e.to_mesh_clear(); return r


def group_mask(o, arm, roots):
    names = set()
    for root in roots:
        names |= {root} | {c.name for c in arm.data.bones[root].children_recursive}
    gn = {g.index: g.name for g in o.vertex_groups}; w = np.zeros(len(o.data.vertices))
    for v in o.data.vertices:
        for g in v.groups:
            if gn[g.group] in names: w[v.index] += g.weight
    return w > 0.5


mh, mha = bpy.data.objects["mh_cellist_body"], bpy.data.objects["mh_cellist"]
src, srca = bpy.data.objects["cellist_body"], bpy.data.objects["cellist"]
srcroot = "mixamorig:LeftHand" if "mixamorig:LeftHand" in srca.data.bones else "LeftHand"
fingers = [b for b in ("index_metacarpal_l", "middle_metacarpal_l", "ring_metacarpal_l", "pinky_metacarpal_l", "thumb_01_l") if b in mha.data.bones] \
    or ["index_01_l", "middle_01_l", "ring_01_l", "pinky_01_l", "thumb_01_l"]
sets = {"MH left hand": (mh, group_mask(mh, mha, ["hand_l"])),
        "MH left fingers": (mh, group_mask(mh, mha, fingers)),
        "SRC left hand": (src, group_mask(src, srca, [srcroot]))}
res = {k: [] for k in sets}
for f in range(0, 1700, STEP):
    sc.frame_set(f)
    IV = ev(ins); me = ins.evaluated_get(dg()).to_mesh(); F = [p.vertices[:] for p in me.polygons]; ins.evaluated_get(dg()).to_mesh_clear()
    T = BVHTree.FromPolygons([Vector(v) for v in IV], F)
    for k, (o, msk) in sets.items():
        V = ev(o)[msk]; depth = []
        for p in V:
            loc, n, i, dist = T.find_nearest(Vector(p))
            if loc is None: continue
            s = np.dot(np.array(p) - np.array(loc), np.array(n))
            depth.append(-dist if s < 0 else dist)
        dpt = np.array(depth)
        res[k].append((f, float((dpt < -0.002).mean()), float(max(0.0, -dpt.min()))))
summ = {"blend": bpy.data.filepath, "step": STEP}
for k, r in res.items():
    r = np.array(r)
    at = lambda fr: [round(x, 3) for x in r[r[:, 0] == fr][0][1:]] if (r[:, 0] == fr).any() else None
    summ[k] = dict(frames=len(r), inside_mean=float(r[:, 1].mean()), inside_max=float(r[:, 1].max()),
                   frames_any_inside=float((r[:, 1] > 0).mean()), depth_mean_mm=float(1000 * r[:, 2].mean()), depth_max_mm=float(1000 * r[:, 2].max()),
                   f200=at(200), f660=at(660))
    print("HAND %-16s frames %d | verts inside instrument (>2 mm): mean %.1f%% max %.1f%% | frames with any %.0f%% | max depth mean %.1f mm, max %.1f mm | f200 %s f660 %s" % (
        k, len(r), 100 * r[:, 1].mean(), 100 * r[:, 1].max(), 100 * (r[:, 1] > 0).mean(), 1000 * r[:, 2].mean(), 1000 * r[:, 2].max(), at(200), at(660)))
if OUT:
    json.dump(summ, open(OUT, "w"), indent=1)

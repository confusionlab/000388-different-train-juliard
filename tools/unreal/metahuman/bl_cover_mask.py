"""Coverage masks for the skin-visibility metric (round 3): which skin the garments MUST cover, in the UV layouts of the Unreal body and
face meshes. Rest pose (the garments are modelled in the retarget rig's rest pose).

    blender -b T:/unreal/metahuman/cloth/work/garments.blend -P bl_cover_mask.py [-- --res 1024 --margin 0.015 --reach 0.06]
-> T:/unreal/metahuman/r3/mask/body_cover.png, face_cover.png   R = must be covered (a garment lies within --reach along the outward
   normal, eroded by --margin from every uncovered vertex so garment edges never count), G = hidden by M_Body_Clothed's opacity mask
   (body only, from cloth/tex/body_cloth_mask.png), B = 0;  + cover_stats.json.
Read by the runtime mask mode of ue_rt_hook.py (mh_rt_mask.py) through /Game/MH/R3/T_R3_*_cover.
"""
import json
import os
import sys

import bpy
import numpy as np
from mathutils import Vector
from mathutils.bvhtree import BVHTree
from mathutils.kdtree import KDTree

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from bl_cloth_lib import FACE_FBX, world_verts, tris_of

A = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
def opt(k, d): return type(d)(A[A.index(k) + 1]) if k in A else d
RES, MARGIN, REACH = opt("--res", 1024), opt("--margin", 0.015), opt("--reach", 0.06)
OUT = "T:/unreal/metahuman/r3/mask"
os.makedirs(OUT, exist_ok=True)
GARMENTS = ["g_bodice", "g_collar", "g_cuff_l", "g_cuff_r", "g_sleeve_l", "g_sleeve_r", "g_skirt", "g_shoes", "g_buttons"]

# rest-pose garments (base mesh data = rest pose; modifiers are the armature only)
GV, GF, off = [], [], 0
for n in GARMENTS:
    o = bpy.data.objects[n]
    V = world_verts(o); F = tris_of(o.data)
    GV.append(V); GF.append(F + off); off += len(V)
GV = np.concatenate(GV); GF = np.concatenate(GF)
TREE = BVHTree.FromPolygons([Vector(v) for v in GV], GF.tolist())


def normals(V, F):
    fn = np.cross(V[F[:, 1]] - V[F[:, 0]], V[F[:, 2]] - V[F[:, 0]])
    N = np.zeros_like(V)
    for k in range(3):
        np.add.at(N, F[:, k], fn)
    return N / (np.linalg.norm(N, axis=1, keepdims=True) + 1e-12)


def covered(V, F, use):
    """per vertex: a garment within REACH along +normal; vertices with use=False count as uncovered skin"""
    N = normals(V, F)
    c = np.zeros(len(V), bool)
    for i in np.where(use)[0]:
        hit = TREE.ray_cast(Vector(V[i] + N[i] * 5e-4), Vector(N[i]), REACH)
        c[i] = hit[0] is not None
    # erode: drop covered vertices closer than MARGIN to any uncovered skin vertex
    un = np.where(use & ~c)[0]
    if len(un):
        kd = KDTree(len(un))
        for k, i in enumerate(un):
            kd.insert(V[i], k)
        kd.balance()
        for i in np.where(c)[0]:
            if kd.find(V[i])[2] < MARGIN:
                c[i] = False
    return c


def raster(uv, F, val, res):
    """vertex values -> UV texture (nearest-triangle fill + 4 px gutter dilation)"""
    img = np.zeros((res, res), np.float32); w = np.zeros((res, res), bool)
    P = uv[F] * res
    for t in range(len(F)):
        p = P[t]
        x0, y0 = np.floor(p.min(0)).astype(int); x1, y1 = np.ceil(p.max(0)).astype(int)
        x0, y0 = max(x0, 0), max(y0, 0); x1, y1 = min(x1, res - 1), min(y1, res - 1)
        if x1 < x0 or y1 < y0:
            continue
        xs, ys = np.meshgrid(np.arange(x0, x1 + 1) + 0.5, np.arange(y0, y1 + 1) + 0.5)
        a, b, c = p
        d = (b[1] - c[1]) * (a[0] - c[0]) + (c[0] - b[0]) * (a[1] - c[1])
        if abs(d) < 1e-12:
            continue
        l1 = ((b[1] - c[1]) * (xs - c[0]) + (c[0] - b[0]) * (ys - c[1])) / d
        l2 = ((c[1] - a[1]) * (xs - c[0]) + (a[0] - c[0]) * (ys - c[1])) / d
        l3 = 1 - l1 - l2
        m = (l1 >= -1e-3) & (l2 >= -1e-3) & (l3 >= -1e-3)
        if not m.any():
            continue
        v = l1 * val[F[t, 0]] + l2 * val[F[t, 1]] + l3 * val[F[t, 2]]
        yy, xx = (ys[m] - 0.5).astype(int), (xs[m] - 0.5).astype(int)
        img[yy, xx] = v[m]; w[yy, xx] = True
    for _ in range(4):
        nb = np.zeros_like(img); cnt = np.zeros_like(img)
        for dy, dx in ((1, 0), (-1, 0), (0, 1), (0, -1)):
            nb += np.roll(np.roll(np.where(w, img, 0), dy, 0), dx, 1); cnt += np.roll(np.roll(w, dy, 0), dx, 1)
        fill = ~w & (cnt > 0)
        img[fill] = nb[fill] / cnt[fill]; w |= fill
    return img[::-1]                                   # UV v up -> image rows down


def uvs_per_vertex(o):
    me = o.data; lu = me.uv_layers[0].data
    uv = np.zeros((len(me.vertices), 2))
    for poly in me.polygons:
        for li in poly.loop_indices:
            uv[me.loops[li].vertex_index] = lu[li].uv
    return uv


def corner_raster(o, val, mat_ok=None):
    """rasterise per loop (UV seams split vertices): build a corner mesh"""
    me = o.data; me.calc_loop_triangles()
    lu = me.uv_layers[0].data
    T = np.array([[lt.loops[0], lt.loops[1], lt.loops[2]] for lt in me.loop_triangles])
    keep = np.ones(len(T), bool) if mat_ok is None else np.array([mat_ok(lt.material_index) for lt in me.loop_triangles])
    T = T[keep]
    luv = np.array([lu[i].uv[:] for i in range(len(me.loops))])
    luv = luv - np.floor(luv.min(0))                   # body UVs live in UDIM tile 1002 (u 1..2); Unreal samples them wrapped
    lv = np.array([me.loops[i].vertex_index for i in range(len(me.loops))])
    return raster(luv, T, val[lv].astype(np.float32), RES)


def png(path, rgb):
    im = bpy.data.images.new(os.path.basename(path), RES, RES, alpha=False)
    px = np.ones((RES, RES, 4), np.float32); px[..., :3] = rgb[::-1]
    im.pixels.foreach_set(px.ravel()); im.filepath_raw = path; im.file_format = "PNG"
    im.alpha_mode = "NONE"; im.save()
    bpy.data.images.remove(im)


stats = {"res": RES, "margin_m": MARGIN, "reach_m": REACH}
# ---- body (retarget body = the built body: same vertices, same UVs)
body = bpy.data.objects["mh_cellist_body"]
Vb = world_verts(body); Fb = tris_of(body.data)
cb = covered(Vb, Fb, np.ones(len(Vb), bool))
R = corner_raster(body, cb.astype(float))
hide = np.zeros((RES, RES), np.float32)
mp = "T:/unreal/metahuman/cloth/tex/body_cloth_mask.png"
if os.path.exists(mp):
    im = bpy.data.images.load(mp); w_, h_ = im.size
    a = np.array(im.pixels[:], np.float32).reshape(h_, w_, 4)[::-1, :, 0]
    ys = (np.arange(RES) * h_ // RES); xs = (np.arange(RES) * w_ // RES)
    hide = a[ys][:, xs]
png(f"{OUT}/body_cover.png", np.stack([np.clip(R, 0, 1), np.clip(hide, 0, 1), np.zeros_like(R)], -1))
stats["body"] = {"verts": int(len(Vb)), "covered_frac": round(float(cb.mean()), 4)}

# ---- face mesh (assembled face, LOD0; material 0 = head skin)
before = set(bpy.data.objects)
bpy.ops.import_scene.fbx(filepath=FACE_FBX, automatic_bone_orientation=False)
new = [o for o in bpy.data.objects if o not in before]
face = max((o for o in new if o.type == "MESH"), key=lambda o: len(o.data.vertices))
Vf = world_verts(face); Ff_all = tris_of(face.data)
tm = np.empty(len(face.data.loop_triangles), np.int32); face.data.loop_triangles.foreach_get("material_index", tm)
skin_v = np.zeros(len(Vf), bool); skin_v[np.unique(Ff_all[tm == 0])] = True
cf = covered(Vf, Ff_all[tm == 0], skin_v)
Rf = corner_raster(face, cf.astype(float), mat_ok=lambda k: k == 0)
png(f"{OUT}/face_cover.png", np.stack([np.clip(Rf, 0, 1), np.zeros_like(Rf), np.zeros_like(Rf)], -1))
stats["face"] = {"verts": int(len(Vf)), "skin_verts": int(skin_v.sum()), "covered_frac_of_skin": round(float(cf[skin_v].mean()), 4),
                 "materials": [m.name for m in face.data.materials], "uv": face.data.uv_layers[0].name}
stats["body"]["uv"] = body.data.uv_layers[0].name
json.dump(stats, open(f"{OUT}/cover_stats.json", "w"), indent=1)
print("COVER MASK OK", json.dumps(stats))

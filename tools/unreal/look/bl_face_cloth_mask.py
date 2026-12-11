"""[look] Hide mask for the MetaHuman HEAD mesh under the garments (the head mesh reaches down over the neck to the clavicles and
shoulders; it is not covered by the body's clothed opacity mask, so its skirt showed through collars / shoulders as skin-coloured
patches in Unreal: T:/unreal/musician/look/renders/diag1/face).

    blender -b <garments.blend> -P bl_face_cloth_mask.py -- <player> [--reach 0.06 --inner 0.03 --margin 0.012 --head 0.85 --res 2048]
garments.blend: cellist T:/unreal/metahuman/cloth/work/garments.blend, others T:/unreal/metahuman/cloth/<p>/work/garments.blend
(rest pose; the garments are modelled in it); face: T:/unreal/metahuman/body/<p>_built_face.fbx (same rest frame, checked).
A head-skin vertex (material 0) is HIDDEN when its weight on the 'head' joint is < --head (the face proper never hides) and a garment
lies within --reach along its outward normal (covered) or within --inner against it (the skin pokes through); covered vertices
closer than --margin to visible skin are kept (no holes at collar edges).
-> T:/unreal/musician/look/facemask/<p>_face_cloth_mask.png (R = hide, 0/1, UV0 wrapped into 0..1, 8 px gutter) + _preview.png + .json"""
import bpy, sys, os, json
import numpy as np
from mathutils import Vector
from mathutils.bvhtree import BVHTree
from mathutils.kdtree import KDTree

A = sys.argv[sys.argv.index("--") + 1:]
P = A[0]
def opt(k, d): return type(d)(A[A.index(k) + 1]) if k in A else d
REACH, INNER, MARGIN, HEAD, RES = opt("--reach", 0.06), opt("--inner", 0.03), opt("--margin", 0.012), opt("--head", 0.85), opt("--res", 2048)
OUT = "T:/unreal/musician/look/facemask"; os.makedirs(OUT, exist_ok=True)

def wv(o):
    M = np.array(o.matrix_world); V = np.empty(len(o.data.vertices) * 3); o.data.vertices.foreach_get("co", V)
    V = V.reshape(-1, 3); return V @ M[:3, :3].T + M[:3, 3]
def tris(me):
    me.calc_loop_triangles(); T = np.empty(len(me.loop_triangles) * 3, np.int32); me.loop_triangles.foreach_get("vertices", T); return T.reshape(-1, 3)

GV, GF, off, used = [], [], 0, []
for o in bpy.data.objects:
    if o.type != "MESH" or not o.name.startswith("g_") or any(k in o.name for k in ("shoe", "sock", "trouser", "skirt")):
        continue
    V = wv(o); F = tris(o.data); GV.append(V); GF.append(F + off); off += len(V); used.append(o.name)
TREE = BVHTree.FromPolygons([Vector(v) for v in np.concatenate(GV)], np.concatenate(GF).tolist())
before = set(bpy.data.objects)
bpy.ops.import_scene.fbx(filepath=r"T:\unreal\metahuman\body\%s_built_face.fbx" % P, automatic_bone_orientation=False)
face = max((o for o in bpy.data.objects if o not in before and o.type == "MESH"), key=lambda o: len(o.data.vertices))
me = face.data; V = wv(face); F = tris(me)
tm = np.empty(len(me.loop_triangles), np.int32); me.loop_triangles.foreach_get("material_index", tm)
skin = np.zeros(len(V), bool); skin[np.unique(F[tm == 0])] = True
gi = face.vertex_groups.get("head").index
wh = np.zeros(len(V))
for v in me.vertices:
    for g in v.groups:
        if g.group == gi: wh[v.index] = g.weight
fn = np.cross(V[F[:, 1]] - V[F[:, 0]], V[F[:, 2]] - V[F[:, 0]]); N = np.zeros_like(V)
for k in range(3): np.add.at(N, F[:, k], fn)
N /= np.linalg.norm(N, axis=1, keepdims=True) + 1e-12
cand = skin & (wh < HEAD)
cov = np.zeros(len(V), bool); poke = np.zeros(len(V), bool); dist = np.full(len(V), np.nan)
for i in np.where(cand)[0]:
    h = TREE.ray_cast(Vector(V[i] + N[i] * 5e-4), Vector(N[i]), REACH)
    if h[0] is not None: cov[i] = True; dist[i] = h[3]; continue
    h = TREE.ray_cast(Vector(V[i]), Vector(-N[i]), INNER)
    if h[0] is not None: cov[i] = poke[i] = True; dist[i] = -h[3]
un = np.where(skin & ~cov)[0]
kd = KDTree(len(un))
for k, i in enumerate(un): kd.insert(V[i], k)
kd.balance()
hide = cov.copy()
for i in np.where(cov)[0]:
    if kd.find(V[i])[2] < MARGIN: hide[i] = False
# raster per loop triangle (UV seams), skin material only
uvl = np.empty(len(me.loops) * 2, np.float32); me.uv_layers[0].data.foreach_get("uv", uvl); uvl = uvl.reshape(-1, 2)
uvr = (float(uvl.min()), float(uvl.max()))
uvl = uvl - np.floor(uvl.min(0))
TL = np.empty(len(me.loop_triangles) * 3, np.int32); me.loop_triangles.foreach_get("loops", TL); TL = TL.reshape(-1, 3)[tm == 0]
LV = np.empty(len(me.loops), np.int32); me.loops.foreach_get("vertex_index", LV)
img = np.zeros((RES, RES), np.float32); w = np.zeros((RES, RES), bool); val = hide.astype(np.float32)
for t in TL:
    q = uvl[t] * RES; q[:, 1] = RES - q[:, 1]
    x0, y0 = np.maximum(np.floor(q.min(0)).astype(int), 0); x1, y1 = np.minimum(np.ceil(q.max(0)).astype(int), RES - 1)
    if x1 < x0 or y1 < y0: continue
    xs, ys = np.meshgrid(np.arange(x0, x1 + 1) + 0.5, np.arange(y0, y1 + 1) + 0.5)
    a, b, c = q; d = (b[1] - c[1]) * (a[0] - c[0]) + (c[0] - b[0]) * (a[1] - c[1])
    if abs(d) < 1e-12: continue
    l1 = ((b[1] - c[1]) * (xs - c[0]) + (c[0] - b[0]) * (ys - c[1])) / d
    l2 = ((c[1] - a[1]) * (xs - c[0]) + (a[0] - c[0]) * (ys - c[1])) / d; l3 = 1 - l1 - l2
    m = (l1 >= -0.02) & (l2 >= -0.02) & (l3 >= -0.02)
    if not m.any(): continue
    vv = val[LV[t]]; v = l1 * vv[0] + l2 * vv[1] + l3 * vv[2]
    yy, xx = ys[m].astype(int), xs[m].astype(int); img[yy, xx] = v[m]; w[yy, xx] = True
for _ in range(8):
    nb = np.zeros_like(img); cnt = np.zeros_like(img)
    for dy, dx in ((1, 0), (-1, 0), (0, 1), (0, -1)):
        nb += np.roll(np.roll(np.where(w, img, 0), dy, 0), dx, 1); cnt += np.roll(np.roll(w, dy, 0), dx, 1)
    f = ~w & (cnt > 0); img[f] = nb[f] / cnt[f]; w |= f
img = (img > 0.5).astype(np.float32)
def png(path, rgb):
    im = bpy.data.images.new(os.path.basename(path), RES, RES, alpha=False)
    px = np.ones((RES, RES, 4), np.float32); px[..., :3] = rgb[::-1]
    im.pixels.foreach_set(px.ravel()); im.filepath_raw = path; im.file_format = "PNG"; im.alpha_mode = "NONE"; im.save(); bpy.data.images.remove(im)
z = np.zeros_like(img)
png(f"{OUT}/{P}_face_cloth_mask.png", np.stack([img, z, z], -1))
png(f"{OUT}/{P}_face_cloth_mask_preview.png", np.stack([img, w.astype(np.float32) * 0.25, z], -1))
st = {"player": P, "garments": used, "skin_verts": int(skin.sum()), "candidates": int(cand.sum()), "covered": int(cov.sum()), "poke": int(poke.sum()),
      "hidden": int(hide.sum()), "uv_range": uvr, "reach": REACH, "inner": INNER, "margin": MARGIN, "head_w": HEAD,
      "hidden_z": [float(V[hide, 2].min()), float(V[hide, 2].max())] if hide.any() else None,
      "visible_cand_z": [float(V[cand & ~hide, 2].min()), float(V[cand & ~hide, 2].max())] if (cand & ~hide).any() else None}
json.dump(st, open(f"{OUT}/{P}_face_cloth_mask.json", "w"), indent=1)
print("FACEMASK", json.dumps(st))

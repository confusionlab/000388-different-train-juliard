"""Source-model colours in the MetaHuman head UV layout by nearest-surface lookup per texel (the transfer bl_compare_views.py uses per vertex).

  blender -b --factory-startup -P bl_src_albedo.py -- <pos.npy> <target.glb> <xform.json> <out_prefix> [--res 2048]
<pos.npy>: world position per texel of the MetaHuman head (bl_bake_albedo.py writes <prefix>_pos.npy; 0 outside the skin section).
The target is placed like bl_compare_views.py does (xform @ the object's world matrix, REST vertices: rigged Meshy models are not posed).
Writes <out_prefix>_srcuv.png (sRGB colour), <out_prefix>_srcuv_dist.npy (nearest distance, m; inf where no texel) and prints distance stats.
Used by skin_young.py --source (mid-band colour detail of the source: brows, lips, eye area, freckles).
(The ray bake of bl_bake_albedo.py missed half the face on the rigged models of the other three players; this lookup has no ray limit.)"""
import json, sys
import bpy
import numpy as np
from mathutils import Vector
from mathutils.bvhtree import BVHTree

a = sys.argv[sys.argv.index("--") + 1:]
posf, glb, xform, out = a[:4]
res = int(a[a.index("--res") + 1]) if "--res" in a else 2048
bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.ops.import_scene.gltf(filepath=glb)
bpy.context.view_layer.update()
X = np.array(json.load(open(xform)))
tv, tris, tuv, timg, images, off = [], [], [], [], [], 0
for tg in [o for o in bpy.context.scene.objects if o.type == "MESH"]:
    M = X @ np.array(tg.matrix_world)
    me = tg.data; me.calc_loop_triangles()
    co = np.array([v.co for v in me.vertices]) @ M[:3, :3].T + M[:3, 3]
    uvl = np.array([d.uv[:] for d in me.uv_layers.active.data])
    img = None
    for m in me.materials:
        for n in m.node_tree.nodes:
            if n.type == "TEX_IMAGE" and n.image and (img is None or "color" in n.image.name.lower() or "base" in n.image.name.lower()):
                img = n.image
    if img is None:
        print("skip untextured", tg.name); continue
    if img not in images:
        images.append(img)
    for t in me.loop_triangles:
        tris.append([v + off for v in t.vertices]); tuv.append([uvl[l] for l in t.loops]); timg.append(images.index(img))
    tv.append(co); off += len(co)
tv = np.concatenate(tv); tris = np.array(tris); tuv = np.array(tuv); timg = np.array(timg)
PX = []
for img in images:
    w, h = img.size
    PX.append(np.array(img.pixels[:], dtype=np.float32).reshape(h, w, 4))
bvh = BVHTree.FromPolygons([Vector(v) for v in tv], [tuple(t) for t in tris])
print("target bbox", np.round(tv.min(0), 3), np.round(tv.max(0), 3))

P = np.load(posf)
if P.shape[0] != res:
    f = P.shape[0] // res
    P = P[f // 2::f, f // 2::f]
P = P[..., :3]
valid = np.abs(P).sum(-1) > 1e-6
col = np.zeros((res, res, 3), np.float32); dist = np.full((res, res), np.inf, np.float32)
ys, xs = np.nonzero(valid)
print("texels", len(ys))
print("head texel bbox", np.round(P[valid].min(0), 3), np.round(P[valid].max(0), 3))
# translation-only ICP (the conformed head and the placed model can sit a few cm apart: round 1 aligned them through the
# pre-build reference head, since overwritten): median of nearest-point offsets on a subsample, robust to hair / clothing
fw = (xs > 0.3 * res) & (xs < 0.7 * res) & (ys > 0.25 * res) & (ys < 0.7 * res)          # face window of the UV layout (forehead to chin)
fi = np.nonzero(fw)[0]
rng = np.random.default_rng(0); sub = fi[rng.choice(len(fi), min(6000, len(fi)), replace=False)]
Q = P[ys[sub], xs[sub]]; shift = np.zeros(3)
print("face texel bbox", np.round(Q.min(0), 3), np.round(Q.max(0), 3))
for it in range(int(a[a.index("--icp") + 1]) if "--icp" in a else 12):
    d = np.array([np.array(bvh.find_nearest(Vector(q + shift))[0]) - (q + shift) for q in Q])
    n = np.linalg.norm(d, axis=1); keep = n < max(0.004, np.percentile(n, 70))
    step = 1.6 * np.mean(d[keep], axis=0); shift += step
    print("icp", it, "shift mm", np.round(shift * 1000, 2), "median dist mm %.2f" % (np.median(n) * 1000))
    if np.linalg.norm(step) < 2e-5:
        break
P = P + shift * valid[..., None]
for y, x in zip(ys, xs):
    loc, nrm, idx, d = bvh.find_nearest(Vector(P[y, x]))
    if loc is None:
        continue
    t = tris[idx]; A, B, C = tv[t[0]], tv[t[1]], tv[t[2]]
    v0, v1, v2 = B - A, C - A, np.array(loc) - A
    d00, d01, d11, d20, d21 = v0 @ v0, v0 @ v1, v1 @ v1, v2 @ v0, v2 @ v1
    den = d00 * d11 - d01 * d01 + 1e-20
    bv = (d11 * d20 - d01 * d21) / den; bw = (d00 * d21 - d01 * d20) / den
    u = tuv[idx][0] * (1 - bv - bw) + tuv[idx][1] * bv + tuv[idx][2] * bw
    px = PX[timg[idx]]; h, w = px.shape[:2]
    col[y, x] = px[min(h - 1, max(0, int(u[1] % 1.0 * h))), min(w - 1, max(0, int(u[0] % 1.0 * w))), :3]
    dist[y, x] = d
fin = dist[np.isfinite(dist)]
print("SRC DIST mm median %.2f p90 %.2f p99 %.2f" % tuple(np.percentile(fin, [50, 90, 99]) * 1000))
img = bpy.data.images.new("srcuv", res, res, alpha=False)        # Blender pixels: linear, bottom row first; texture UV v up
img.pixels.foreach_set(np.dstack([col, np.ones((res, res, 1), np.float32)])[::-1].ravel())
img.filepath_raw = out + "_srcuv.png"; img.file_format = "PNG"; img.save()
np.save(out + "_srcuv_dist.npy", dist)
print("SRCUV OK", out)

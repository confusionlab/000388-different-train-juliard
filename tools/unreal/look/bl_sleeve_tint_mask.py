"""[look] The cellist's sheer sleeves: the arm skin under the tulle gets the clothed body's sheer-nylon tint (body mask G, as the
tights), so where Unreal's corrected arm pokes through the simulated tulle it still reads as an arm seen through black tulle (it
showed as bare peach patches: T:/unreal/musician/look/renders/r1b/wood/*HandNeck*). R (hide) is kept as it is.

    blender -b T:/unreal/metahuman/cloth/work/garments.blend -P bl_sleeve_tint_mask.py -- [--reach 0.05 --inner 0.03 --g 1.0 --smooth 6]
in : T:/unreal/metahuman/cloth/work/body_cloth_mask.npy (bl_body_mask.py: R hide, G tights; 2048^2), the rest-pose body + g_sleeve_l/r
out: T:/unreal/musician/look/people/cellist_body_mask_sleeves.png (+ _preview.png, .json)"""
import bpy, sys, os, json
import numpy as np
from mathutils import Vector
from mathutils.bvhtree import BVHTree
A = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
def opt(k, d): return type(d)(A[A.index(k) + 1]) if k in A else d
REACH, INNER, GV_, SM = opt("--reach", 0.05), opt("--inner", 0.03), opt("--g", 1.0), opt("--smooth", 6)
OUT = "T:/unreal/musician/look/people"; os.makedirs(OUT, exist_ok=True)
def wv(o):
    M = np.array(o.matrix_world); V = np.empty(len(o.data.vertices) * 3); o.data.vertices.foreach_get("co", V)
    return V.reshape(-1, 3) @ M[:3, :3].T + M[:3, 3]
def tris(me):
    me.calc_loop_triangles(); T = np.empty(len(me.loop_triangles) * 3, np.int32); me.loop_triangles.foreach_get("vertices", T); return T.reshape(-1, 3)
bpy.context.scene.frame_set(0)
GVs, GFs, off = [], [], 0
for n in ("g_sleeve_l", "g_sleeve_r"):
    o = bpy.data.objects[n]; V = wv(o); F = tris(o.data); GVs.append(V); GFs.append(F + off); off += len(V)
TREE = BVHTree.FromPolygons([Vector(v) for v in np.concatenate(GVs)], np.concatenate(GFs).tolist())
body = bpy.data.objects["mh_cellist_body"]; me = body.data; V = wv(body); F = tris(me)
fn = np.cross(V[F[:, 1]] - V[F[:, 0]], V[F[:, 2]] - V[F[:, 0]]); N = np.zeros_like(V)
for k in range(3): np.add.at(N, F[:, k], fn)
N /= np.linalg.norm(N, axis=1, keepdims=True) + 1e-12
cov = np.zeros(len(V))
for i in range(len(V)):
    if TREE.ray_cast(Vector(V[i] + N[i] * 5e-4), Vector(N[i]), REACH)[0] is not None or TREE.ray_cast(Vector(V[i]), Vector(-N[i]), INNER)[0] is not None:
        cov[i] = 1.0
# feather along the mesh
E = np.array([e.vertices[:] for e in me.edges])
for _ in range(SM):
    s = np.zeros(len(V)); c = np.zeros(len(V))
    np.add.at(s, E[:, 0], cov[E[:, 1]]); np.add.at(s, E[:, 1], cov[E[:, 0]]); np.add.at(c, E[:, 0], 1); np.add.at(c, E[:, 1], 1)
    cov = 0.5 * cov + 0.5 * s / np.maximum(c, 1)
gval = np.clip(cov * 1.4, 0, 1) * GV_
src = np.load("T:/unreal/metahuman/cloth/work/body_cloth_mask.npy")
RES = src.shape[0]
uvl = np.empty(len(me.loops) * 2, np.float32); me.uv_layers[0].data.foreach_get("uv", uvl); uvl = uvl.reshape(-1, 2) - np.floor(uvl.reshape(-1, 2).min(0))
TL = np.empty(len(me.loop_triangles) * 3, np.int32); me.loop_triangles.foreach_get("loops", TL); TL = TL.reshape(-1, 3)
LV = np.empty(len(me.loops), np.int32); me.loops.foreach_get("vertex_index", LV)
img = np.zeros((RES, RES), np.float32); w = np.zeros((RES, RES), bool)
for t in TL:
    vv = gval[LV[t]]
    if vv.max() <= 0: continue
    q = uvl[t] * RES; q[:, 1] = RES - q[:, 1]
    x0, y0 = np.maximum(np.floor(q.min(0)).astype(int), 0); x1, y1 = np.minimum(np.ceil(q.max(0)).astype(int), RES - 1)
    if x1 < x0 or y1 < y0: continue
    xs, ys = np.meshgrid(np.arange(x0, x1 + 1) + 0.5, np.arange(y0, y1 + 1) + 0.5)
    a, b, c = q; d = (b[1] - c[1]) * (a[0] - c[0]) + (c[0] - b[0]) * (a[1] - c[1])
    if abs(d) < 1e-12: continue
    l1 = ((b[1] - c[1]) * (xs - c[0]) + (c[0] - b[0]) * (ys - c[1])) / d; l2 = ((c[1] - a[1]) * (xs - c[0]) + (a[0] - c[0]) * (ys - c[1])) / d; l3 = 1 - l1 - l2
    m = (l1 >= -0.02) & (l2 >= -0.02) & (l3 >= -0.02)
    if not m.any(): continue
    v = l1 * vv[0] + l2 * vv[1] + l3 * vv[2]; yy, xx = ys[m].astype(int), xs[m].astype(int)
    img[yy, xx] = np.maximum(img[yy, xx], v[m]); w[yy, xx] = True
for _ in range(8):
    nb = np.zeros_like(img); cnt = np.zeros_like(img)
    for dy, dx in ((1, 0), (-1, 0), (0, 1), (0, -1)):
        nb += np.roll(np.roll(np.where(w, img, 0), dy, 0), dx, 1); cnt += np.roll(np.roll(w, dy, 0), dx, 1)
    f = ~w & (cnt > 0); img[f] = nb[f] / cnt[f]; w |= f
out = src.copy(); out[..., 1] = np.maximum(src[..., 1], img * (src[..., 0] < 0.5))
def png(path, rgb):
    im = bpy.data.images.new(os.path.basename(path), RES, RES, alpha=False)
    px = np.ones((RES, RES, 4), np.float32); px[..., :3] = rgb[::-1]
    im.pixels.foreach_set(px.ravel()); im.filepath_raw = path; im.file_format = "PNG"; im.alpha_mode = "NONE"; im.save(); bpy.data.images.remove(im)
png(f"{OUT}/cellist_body_mask_sleeves.png", np.clip(out, 0, 1))
st = {"covered_verts": int((cov > 0.5).sum()), "tinted_px": int((img > 0.5).sum()), "reach": REACH, "inner": INNER, "g": GV_}
json.dump(st, open(f"{OUT}/cellist_body_mask_sleeves.json", "w")); print("SLEEVEMASK", st)

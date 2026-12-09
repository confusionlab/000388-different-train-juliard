"""Verifies the exported groom in a FRESH Blender: imports cellist_hair.abc, counts the curves, measures every root's distance to the
B head's skin, checks strands against the head and the hat, bakes the scalp mask on the head UVs, saves cellist_hair.blend.

  blender -b --factory-startup -P bl_hair_verify.py
Writes tmp/verify.json (merged into cellist_hair.json by hair_export.py's caller) and cellist_scalp_mask.png.
"""
import json, os, sys
import bpy
import numpy as np
from mathutils import Vector
from mathutils.bvhtree import BVHTree
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import bl_hair_scene as S

bpy.ops.wm.read_factory_settings(use_empty=True)
res = {}
for name in ("cellist_hair.abc", "cellist_hair_ue.abc"):
    before = set(bpy.data.objects)
    bpy.ops.wm.alembic_import(filepath=f"{S.HAIR}/{name}")
    new = [o for o in bpy.data.objects if o not in before]
    cur = [o for o in new if o.type == "CURVES"]
    assert cur, "no curve geometry in " + name
    cu = cur[0].data
    n = len(cu.points)
    P = np.zeros(n * 3, np.float32); cu.attributes["position"].data.foreach_get("vector", P); P = P.reshape(-1, 3)
    R = np.zeros(n, np.float32); cu.attributes["radius"].data.foreach_get("value", R)
    ct = np.zeros(len(cu.curves), np.int8)
    if "curve_type" in cu.attributes:
        cu.attributes["curve_type"].data.foreach_get("value", ct)
    counts = np.array([c.points_length for c in cu.curves])
    res[name] = {"objects": [(o.name, o.type) for o in new], "curves": int(len(cu.curves)), "points": int(n), "cvs_min_max": [int(counts.min()), int(counts.max())],
                 "bbox_min": P.min(0).round(4).tolist(), "bbox_max": P.max(0).round(4).tolist(),
                 "radius_min_max": [float(R.min()), float(R.max())], "curve_types": sorted(set(ct.tolist()))}
    print("VERIFY", name, res[name])
    if name == "cellist_hair.abc":
        Pm, Cm, hair_ob = P.copy(), counts.copy(), cur[0]
    else:
        for o in new:
            bpy.data.objects.remove(o)

head, arm, J = S.load_head(albedo=False)
HM = np.array(head.matrix_world)
hv = np.array([v.co for v in head.data.vertices]) @ HM[:3, :3].T + HM[:3, 3]
polys = [tuple(p.vertices) for p in head.data.polygons if p.material_index == 0]
bvh = BVHTree.FromPolygons([Vector(v) for v in hv], polys)
first = np.concatenate([[0], np.cumsum(Cm)[:-1]])
rd = np.array([bvh.find_nearest(Vector(p))[3] for p in Pm[first]])
res["root_distance_mm"] = {"max": float(rd.max() * 1000), "p99": float(np.percentile(rd, 99) * 1000), "mean": float(rd.mean() * 1000)}
print("VERIFY roots on skin: max %.4f mm, p99 %.4f mm" % (rd.max() * 1000, np.percentile(rd, 99) * 1000))
# penetration: sample every 3rd non-root point, signed distance to the skin
idx = np.setdiff1d(np.arange(0, len(Pm), 3), first)
pen = 0; worst = 0.0
for i in idx:
    loc, nrm, fi, d = bvh.find_nearest(Vector(Pm[i]))
    if (Vector(Pm[i]) - loc).dot(nrm) < 0 and d > 0.0002:
        pen += 1; worst = max(worst, d)
res["inside_head_points"] = {"sampled": int(len(idx)), "deeper_than_0.2mm": int(pen), "worst_mm": float(worst * 1000)}
print("VERIFY points inside the head (> 0.2 mm):", pen, "of", len(idx), "worst mm", worst * 1000)
# hat: strand points inside the hat's solid (groups 0-2)
z = np.load(f"{S.TMP}/strands.npz")
if os.path.exists(f"{S.HAIR}/cellist_hat.blend"):
    with bpy.data.libraries.load(f"{S.HAIR}/cellist_hat.blend") as (src, dst):
        dst.objects = [n for n in src.objects if n.startswith("cellist_hat")]
    hat = dst.objects[0]
    hm = np.array(hat.matrix_world)
    hvv = [Vector(hm[:3, :3] @ np.array(v.co) + hm[:3, 3]) for v in hat.data.vertices]
    hb = BVHTree.FromPolygons(hvv, [tuple(p.vertices) for p in hat.data.polygons])
    keep = np.repeat(z["group"] != 3, z["counts"])
    Ph = z["pts"][keep]
    lo = np.min([np.array(v) for v in hvv], 0) - 0.002; hi = np.max([np.array(v) for v in hvv], 0) + 0.002
    cand = np.where(((Ph > lo) & (Ph < hi)).all(1))[0]
    up = Vector((0, 0, 1)); through = 0
    for i in cand:
        # a point is inside the hat's felt or above its outer surface if a ray upwards leaves through an odd number of faces... simpler:
        # count hits upward; hair under the hollow hat sees the inner and the outer shell (2 hits), hair poking through sees 1 or 0 from outside
        o = Vector(Ph[i]); nh = 0; t0 = 0.0
        for _ in range(6):
            h = hb.ray_cast(o + up * t0, up, 0.2)
            if h[0] is None:
                break
            nh += 1; t0 += h[3] + 1e-5
        if nh % 2 == 1:
            through += 1
    res["hat"] = {"points_in_hat_bbox": int(len(cand)), "points_inside_felt_or_rose": int(through)}
    print("VERIFY hat: strand points in the hat's bbox", len(cand), "inside the felt / rose solid", through)
json.dump(res, open(f"{S.TMP}/verify.json", "w"), indent=1)

# scalp mask on the head's UVs (hair cover per skin vertex, rasterised)
try:
    import hair_params as HP
    col = np.load(f"{S.TMP}/head_col.npy"); cover = col[:, 3]
    hf = json.load(open(f"{S.TMP}/head_frame.json"))
    me = head.data
    uv = me.uv_layers.active.data
    N = 2048
    img = np.zeros((N, N), np.float32)
    def edge(a, b, c):
        return (c[..., 0] - a[0]) * (b[1] - a[1]) - (c[..., 1] - a[1]) * (b[0] - a[0])
    me.calc_loop_triangles()
    for t in me.loop_triangles:
        if t.material_index != 0:
            continue
        vals = [cover[v] for v in t.vertices]
        if max(vals) <= 0:
            continue
        p = [np.array(uv[l].uv) * N for l in t.loops]
        x0, x1 = int(max(0, min(q[0] for q in p))), int(min(N - 1, max(q[0] for q in p)) + 1)
        y0, y1 = int(max(0, min(q[1] for q in p))), int(min(N - 1, max(q[1] for q in p)) + 1)
        if x1 <= x0 or y1 <= y0:
            continue
        gx, gy = np.meshgrid(np.arange(x0, x1 + 1) + 0.5, np.arange(y0, y1 + 1) + 0.5)
        g = np.stack([gx, gy], -1)
        area = edge(p[0], p[1], p[2])
        if abs(area) < 1e-9:
            continue
        w0 = edge(p[1], p[2], g) / area; w1 = edge(p[2], p[0], g) / area; w2 = edge(p[0], p[1], g) / area
        ins = (w0 >= -0.02) & (w1 >= -0.02) & (w2 >= -0.02)
        # world position for the part line
        P3 = [hv[v] for v in t.vertices]
        val = w0 * vals[0] + w1 * vals[1] + w2 * vals[2]
        X = w0 * P3[0][0] + w1 * P3[1][0] + w2 * P3[2][0]; Y = w0 * P3[0][1] + w1 * P3[1][1] + w2 * P3[2][1]
        a1, f1, a2, f2 = HP.PART_WOBBLE
        dx = np.abs(X - hf["xc"] - HP.PART_OFFSET - a1 * np.sin((Y - hf["eye_y"]) * f1) - a2 * np.sin((Y - hf["eye_y"]) * f2 + 1.3))
        tt = np.clip((dx - 0.0006) / (0.0032 - 0.0006), 0, 1); part = tt * tt * (3 - 2 * tt)
        part = np.maximum(part, np.clip((Y - (HP.PART_END_Y - 0.03)) / 0.03, 0, 1))
        sub = img[y0:y1 + 1, x0:x1 + 1]
        sub[ins] = np.clip(val * part, 0, 1)[ins]
    out = bpy.data.images.new("scalp_mask", N, N, alpha=False)
    px = np.ones((N, N, 4), np.float32); px[..., :3] = img[..., None]
    out.pixels.foreach_set(px.ravel()); out.filepath_raw = f"{S.HAIR}/cellist_scalp_mask.png"; out.file_format = "PNG"; out.save()
    print("VERIFY wrote cellist_scalp_mask.png, covered texels", int((img > 0.5).sum()))
except Exception as e:
    print("VERIFY scalp mask failed:", repr(e))

# the groom as a .blend (imported Alembic + hair material)
hair_ob.data.materials.clear(); hair_ob.data.materials.append(S.hair_material())
for o in list(bpy.data.objects):
    if o is not hair_ob and o.type != "EMPTY":
        bpy.data.objects.remove(o)
bpy.ops.wm.save_as_mainfile(filepath=f"{S.HAIR}/cellist_hair.blend")
print("VERIFY saved cellist_hair.blend")

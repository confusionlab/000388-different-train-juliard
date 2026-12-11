"""[look] Smooth shading normals for the Meshy instrument BODY (slot <Kind>_Body): the clear-coat varnish mirrors the windows, and the
coarse, jittered Meshy facets broke those reflections into white blotches (T:/unreal/musician/look/renders/r1c). Vertex POSITIONS are not
touched (strings, board, bridge, measured geometry exactly as built); only the body slot's corner normals are replaced by an area-weighted
average of the body's face normals within --radius (scaled by the instrument size) that lie within --angle of the vertex normal (creases:
plate edge / ribs, scroll, f-hole walls stay sharp). Other slots keep their normals.

    blender -b T:/unreal/musician/instrument/<kind>/<kind>_built.blend -P bl_inst_smooth_normals.py -- <kind> [--radius 0.006 --angle 38]
-> T:/unreal/musician/look/instrument/SM_<Kind>.fbx (same export settings as build_instrument.py) + <kind>_normals.json"""
import bpy, sys, os, json
import numpy as np
from mathutils.kdtree import KDTree
A = sys.argv[sys.argv.index("--") + 1:]
KIND = A[0]; KC = KIND.capitalize()
def opt(k, d): return type(d)(A[A.index(k) + 1]) if k in A else d
SIZE = {"cello": 2.1, "violin": 1.0, "viola": 1.14}[KIND]
RAD = opt("--radius", 0.006) * SIZE; ANG = opt("--angle", 38.0); RIBK = opt("--rib", 2.5)   # ribs / sides (|n.z| < 0.5): wider radius (their waviness is long)
OUT = "T:/unreal/musician/look/instrument"; os.makedirs(OUT, exist_ok=True)
ob = bpy.data.objects[f"SM_{KC}"]; me = ob.data
bi = [i for i, m in enumerate(me.materials) if m and m.name.endswith("_Body")]
# --- remnant faces: Meshy leftovers pressed onto the ribs / plates by the [instrument] clean-up lie ON the body surface (z-fighting,
# blotchy highlights under the varnish). A body face whose centre lies within 0.2 mm of another, non-adjacent body face overlaps it:
# same-facing pairs -> the smaller face goes; opposite-facing pairs -> the face that disagrees with the surrounding surface goes.
import bmesh
from mathutils.bvhtree import BVHTree
dedupe = {"same": 0, "opposite": 0}
if "--no-dedupe" not in A:
    polys = [p for p in me.polygons if p.material_index in bi]
    Vv = [v.co.copy() for v in me.vertices]
    tree = BVHTree.FromPolygons(Vv, [list(p.vertices) for p in polys])
    kill = set()
    for k, p in enumerate(polys):
        if p.index in kill: continue
        for (loc, nrm, j, d) in tree.find_nearest_range(p.center, 0.0002):
            q = polys[j]
            if j == k or q.index in kill or set(p.vertices) & set(q.vertices): continue
            dp = p.normal.dot(q.normal)
            if dp > 0.5:
                kill.add(p.index if p.area <= q.area else q.index); dedupe["same"] += 1
            elif dp < -0.5:
                ref = sum((r.normal * r.area for (_, _, i2, _) in tree.find_nearest_range(p.center, 0.006) for r in [polys[i2]]
                           if i2 not in (j, k)), p.normal * 0)
                kill.add(p.index if p.normal.dot(ref) < q.normal.dot(ref) else q.index); dedupe["opposite"] += 1
            break
    bm = bmesh.new(); bm.from_mesh(me); bm.faces.ensure_lookup_table()
    bmesh.ops.delete(bm, geom=[bm.faces[i] for i in sorted(kill)], context="FACES_ONLY")
    bm.to_mesh(me); bm.free(); me.update()
    dedupe["deleted"] = len(kill)
n = len(me.polygons)
fi = np.empty(n, np.int32); me.polygons.foreach_get("material_index", fi)
fc = np.empty(n * 3); me.polygons.foreach_get("center", fc); fc = fc.reshape(-1, 3)
fn = np.empty(n * 3); me.polygons.foreach_get("normal", fn); fn = fn.reshape(-1, 3)
fa = np.empty(n); me.polygons.foreach_get("area", fa)
body = np.isin(fi, bi); bf = np.where(body)[0]
kd = KDTree(len(bf))
for k, f in enumerate(bf): kd.insert(fc[f], k)
kd.balance()
L = len(me.loops)
cn = np.array([c.vector[:] for c in me.corner_normals])           # current corner normals (all slots)
lv = np.empty(L, np.int32); me.loops.foreach_get("vertex_index", lv)
co = np.empty(len(me.vertices) * 3); me.vertices.foreach_get("co", co); co = co.reshape(-1, 3)
cos_t = np.cos(np.radians(ANG))
new = cn.copy(); changed = 0; dev = []
cache = {}
for f in bf:
    p = me.polygons[f]
    for li in p.loop_indices:
        v = lv[li]; key = (v, li)
        ref = cn[li]
        acc = np.zeros(3); rr = RAD * (RIBK if abs(ref[2]) < 0.5 else 1.0)
        for (_, k, _) in kd.find_range(co[v], rr):
            g = bf[k]
            if fn[g] @ ref >= cos_t:
                w = fa[g] * max(0.0, 1.0 - np.linalg.norm(fc[g] - co[v]) / rr) ** 2
                acc += fn[g] * w
        if acc.any():
            nn = acc / np.linalg.norm(acc)
            dev.append(np.degrees(np.arccos(np.clip(nn @ ref, -1, 1)))); new[li] = nn; changed += 1
me.normals_split_custom_set([tuple(c) for c in new])
bpy.ops.object.select_all(action="DESELECT"); ob.select_set(True); bpy.context.view_layer.objects.active = ob
fbx = f"{OUT}/SM_{KC}.fbx"
bpy.ops.export_scene.fbx(filepath=fbx, use_selection=True, object_types={"MESH"}, apply_unit_scale=True, apply_scale_options="FBX_SCALE_ALL",
                         mesh_smooth_type="FACE", use_mesh_modifiers=False, use_tspace=True, axis_forward="-Z", axis_up="Y", embed_textures=False,
                         path_mode="COPY", bake_anim=False, use_custom_props=False)
co2 = np.empty(len(me.vertices) * 3); me.vertices.foreach_get("co", co2)
st = {"kind": KIND, "dedupe": dedupe, "body_faces": int(body.sum()), "loops_changed": changed, "radius_m": RAD, "rib_factor": RIBK, "angle_deg": ANG,
      "normal_change_deg_p50_p95_max": [float(np.percentile(dev, 50)), float(np.percentile(dev, 95)), float(np.max(dev))],
      "vertex_positions_changed": float(np.abs(co2 - co.ravel()).max()) if co2.size == co.size else "vertex count changed", "fbx": fbx}
json.dump(st, open(f"{OUT}/{KIND}_normals.json", "w"), indent=1); print("NORMALS", json.dumps(st))

"""Bake geometry maps of the MetaHuman head skin in its own UV layout (for delighting the photo albedo, skin_photo.py).

  blender -b --factory-startup -P bl_bake_geo.py -- <mh_head.fbx> <out_prefix> [--res 2048] [--samples 64]
Same world transform / face-winding fix as bl_bake_albedo.py (so the maps line up with <p>_pos.npy).
Writes <out_prefix>_nrm.npy (object = world space unit normals, float16, top row first) and <out_prefix>_ao.npy (ambient occlusion
of the skin by itself + eyeballs + teeth, 3 cm rays, float16)."""
import sys
import bpy, bmesh
import numpy as np
from mathutils import Matrix

a = sys.argv[sys.argv.index("--") + 1:]
fbx, out = a[:2]
res = int(a[a.index("--res") + 1]) if "--res" in a else 2048
spp = int(a[a.index("--samples") + 1]) if "--samples" in a else 64
bpy.ops.wm.read_factory_settings(use_empty=True)
before = set(bpy.data.objects)
bpy.ops.import_scene.fbx(filepath=fbx, automatic_bone_orientation=False)
new = [o for o in bpy.data.objects if o not in before]
head = max((o for o in new if o.type == "MESH"), key=lambda o: len(o.data.vertices))
bpy.context.view_layer.update()
print("materials:", [m.name if m else None for m in head.data.materials])
for o in new:
    if o.type == "MESH" and o is not head:
        bpy.data.objects.remove(o)
mw = head.matrix_world.copy(); head.parent = None
for md in list(head.modifiers):
    head.modifiers.remove(md)
head.data.transform(mw); head.matrix_world = Matrix.Identity(4)
for o in [o for o in bpy.data.objects if o.type == "ARMATURE"]:
    bpy.data.objects.remove(o)
mats = [m.name.lower() if m else "" for m in head.data.materials]
keep_occ = {i for i, n in enumerate(mats) if i != 0 and (("teeth" in n) or ("eye" in n and not any(k in n for k in ("lash", "occlusion", "edge", "shell", "lacrimal", "fluid", "cartilage"))))}
print("occluder slots", sorted(keep_occ), [mats[i] for i in sorted(keep_occ)])
occ = head.copy(); occ.data = head.data.copy(); bpy.context.collection.objects.link(occ)

def strip(obj, keep):
    bm = bmesh.new(); bm.from_mesh(obj.data)
    bmesh.ops.delete(bm, geom=[f for f in bm.faces if f.material_index not in keep], context="FACES")
    bm.to_mesh(obj.data); bm.free()
strip(head, {0}); strip(occ, keep_occ)
bm = bmesh.new(); bm.from_mesh(head.data); bm.normal_update(); bm.verts.ensure_lookup_table()
cen = sum((v.co for v in bm.verts), bm.verts[0].co * 0) / len(bm.verts)
outward = sum(1 for f in bm.faces if f.normal.dot(f.calc_center_median() - cen) > 0) / len(bm.faces)
print("faces pointing outwards: %.2f" % outward)
if outward < 0.5:
    bmesh.ops.reverse_faces(bm, faces=bm.faces[:])
    bm2 = bmesh.new(); bm2.from_mesh(occ.data); bmesh.ops.reverse_faces(bm2, faces=bm2.faces[:]); bm2.to_mesh(occ.data); bm2.free()
bm.to_mesh(head.data); bm.free()
for p in head.data.polygons:
    p.use_smooth = True
occ.data.materials.clear(); occ.data.materials.append(bpy.data.materials.new("occ"))

sc = bpy.context.scene
sc.render.engine = "CYCLES"
try:
    prefs = bpy.context.preferences.addons["cycles"].preferences
    prefs.compute_device_type = "OPTIX"; prefs.get_devices()
    for d in prefs.devices:
        d.use = True
    sc.cycles.device = "GPU"
except Exception as e:
    print("cpu bake", e)
sc.cycles.samples = spp
sc.world = bpy.data.worlds.new("w")
sc.world.light_settings.distance = 0.03

def bake(kind, **kw):
    img = bpy.data.images.new(kind, res, res, alpha=True, float_buffer=True)
    img.colorspace_settings.name = "Non-Color"
    mat = bpy.data.materials.new("bake_" + kind); mat.use_nodes = True
    n = mat.node_tree.nodes.new("ShaderNodeTexImage"); n.image = img; mat.node_tree.nodes.active = n
    head.data.materials.clear(); head.data.materials.append(mat)
    for p in head.data.polygons:
        p.material_index = 0
    bpy.ops.object.select_all(action="DESELECT"); head.select_set(True); bpy.context.view_layer.objects.active = head
    bpy.ops.object.bake(type=kind, margin=16, **kw)
    return np.array(img.pixels[:], dtype=np.float32).reshape(res, res, 4)[::-1]

nr = bake("NORMAL", normal_space="OBJECT")[..., :3] * 2 - 1
nr /= np.linalg.norm(nr, axis=-1, keepdims=True) + 1e-8
np.save(out + "_nrm.npy", nr.astype(np.float16))
ao = bake("AO")[..., 0]
np.save(out + "_ao.npy", ao.astype(np.float16))
print("wrote", out + "_nrm.npy", out + "_ao.npy", "ao mean %.3f" % ao.mean())

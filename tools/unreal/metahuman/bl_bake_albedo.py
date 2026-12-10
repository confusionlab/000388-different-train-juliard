"""Bake the colours of the textured target head (the scan stand-in) into the MetaHuman head's UV layout.

  blender -b --factory-startup -P bl_bake_albedo.py -- <mh_head.fbx> <target.glb> <xform.json> <ref_default_head.fbx> <out_prefix> [--res 4096]
Cycles "selected to active" emission bake onto the head-skin section (material slot 0); writes <out_prefix>_proj.png (colour, sRGB) and
<out_prefix>_dist.png (white where a target surface was found within the ray distance). Also writes <out_prefix>_pos.exr: object-space
position per texel (for masks by height / region)."""
import json, os, sys
import bpy
import numpy as np
from mathutils import Matrix

a = sys.argv[sys.argv.index("--") + 1:]
fbx, glb, xform, ref_fbx, out = a[:5]
res = int(a[a.index("--res") + 1]) if "--res" in a else 4096
bpy.ops.wm.read_factory_settings(use_empty=True)

def eye_mid(f):
    b4 = set(bpy.data.objects)
    bpy.ops.import_scene.fbx(filepath=f, automatic_bone_orientation=False)
    bpy.context.view_layer.update()
    new = [o for o in bpy.data.objects if o not in b4]
    arm = next(o for o in new if o.type == "ARMATURE")
    e = np.mean([np.array(arm.matrix_world @ arm.data.bones[n].head_local) for n in ("FACIAL_L_Eye", "FACIAL_R_Eye")], axis=0)
    for o in new:
        bpy.data.objects.remove(o)
    return e
shift = eye_mid(fbx) - eye_mid(ref_fbx)
X = np.array(json.load(open(xform)))
X[:3, 3] += shift

bpy.ops.import_scene.gltf(filepath=glb)
tg = [o for o in bpy.context.scene.objects if o.type == "MESH"]
bpy.context.view_layer.update()
for o in bpy.context.scene.objects:
    if o.parent is None:
        o.matrix_world = Matrix(X.tolist()) @ o.matrix_world
for o in tg:                                           # rigged models: bake the rest mesh (the xform was fitted on the rest vertices)
    for md in [m for m in o.modifiers if m.type == "ARMATURE"]:
        o.modifiers.remove(md)
for o in tg:                                           # emission of the base colour
    for m in o.data.materials:
        nt = m.node_tree
        img = next((n for n in nt.nodes if n.type == "TEX_IMAGE" and n.image), None)
        outn = next(n for n in nt.nodes if n.type == "OUTPUT_MATERIAL")
        em = nt.nodes.new("ShaderNodeEmission")
        if img is None:                                # untextured part (e.g. glasses frames): its flat base colour
            bsdf = next((n for n in nt.nodes if n.type == "BSDF_PRINCIPLED"), None)
            em.inputs["Color"].default_value = bsdf.inputs["Base Color"].default_value if bsdf else (0.1, 0.1, 0.1, 1)
        else:
            nt.links.new(img.outputs["Color"], em.inputs["Color"])
        nt.links.new(em.outputs[0], outn.inputs["Surface"])

before = set(bpy.data.objects)
bpy.ops.import_scene.fbx(filepath=fbx, automatic_bone_orientation=False)
head = max((o for o in bpy.data.objects if o not in before and o.type == "MESH"), key=lambda o: len(o.data.vertices))
bpy.context.view_layer.update()
# keep only the skin section; make it a plain mesh in world space
import bmesh
bm = bmesh.new(); bm.from_mesh(head.data)
bmesh.ops.delete(bm, geom=[f for f in bm.faces if f.material_index != 0], context="FACES")
bm.normal_update(); bm.verts.ensure_lookup_table(); bm.faces.ensure_lookup_table()
cen = sum((v.co for v in bm.verts), bm.verts[0].co * 0) / len(bm.verts)
outward = sum(1 for f in bm.faces if f.normal.dot(f.calc_center_median() - cen) > 0) / len(bm.faces)
print("faces pointing outwards: %.2f" % outward)
if outward < 0.5:                                     # the FBX from Unreal arrives inside out
    bmesh.ops.reverse_faces(bm, faces=bm.faces[:])
bm.to_mesh(head.data); bm.free()
for md in list(head.modifiers):
    head.modifiers.remove(md)
mw = head.matrix_world.copy(); head.parent = None
head.data.transform(mw); head.matrix_world = Matrix.Identity(4)      # real units: the bake distances are in object space
for p in head.data.polygons:
    p.use_smooth = True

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
sc.cycles.samples = 4

def bake(name, kind, colorspace, float_buffer=False):
    img = bpy.data.images.new(name, res, res, alpha=True, float_buffer=float_buffer)
    img.colorspace_settings.name = colorspace
    mat = bpy.data.materials.new("bake_" + name); mat.use_nodes = True
    n = mat.node_tree.nodes.new("ShaderNodeTexImage"); n.image = img
    mat.node_tree.nodes.active = n
    head.data.materials.clear(); head.data.materials.append(mat)
    for p in head.data.polygons:
        p.material_index = 0
    bpy.ops.object.select_all(action="DESELECT")
    if kind == "EMIT_S2A":
        for o in tg:
            o.select_set(True)
    head.select_set(True)
    bpy.context.view_layer.objects.active = head
    if kind == "EMIT_S2A":
        bpy.ops.object.bake(type="EMIT", use_selected_to_active=True, cage_extrusion=0.012, max_ray_distance=0.03, margin=16)
    else:
        bpy.ops.object.bake(type=kind, margin=16)
    return img

img = bake("proj", "EMIT_S2A", "sRGB")
img.filepath_raw = out + "_proj.png"; img.file_format = "PNG"; img.save()
px = np.array(img.pixels[:], dtype=np.float32).reshape(res, res, 4)
print("baked", out + "_proj.png", "coverage %.3f" % float((px[..., 3] > 0.5).mean()))
# object-space position (world = character space) through a position emission shader
pm = bpy.data.images.new("pos", res, res, alpha=True, float_buffer=True)
pm.colorspace_settings.name = "Non-Color"
mat = bpy.data.materials.new("posmat"); mat.use_nodes = True
nt = mat.node_tree
geo = nt.nodes.new("ShaderNodeNewGeometry"); em = nt.nodes.new("ShaderNodeEmission")
nt.links.new(geo.outputs["Position"], em.inputs["Color"])
nt.links.new(em.outputs[0], next(n for n in nt.nodes if n.type == "OUTPUT_MATERIAL").inputs["Surface"])
tn = nt.nodes.new("ShaderNodeTexImage"); tn.image = pm; nt.nodes.active = tn
head.data.materials.clear(); head.data.materials.append(mat)
bpy.ops.object.select_all(action="DESELECT"); head.select_set(True); bpy.context.view_layer.objects.active = head
bpy.ops.object.bake(type="EMIT", margin=16)
pp = np.array(pm.pixels[:], dtype=np.float32).reshape(res, res, 4)
np.save(out + "_pos.npy", pp[::-1, :, :3].astype(np.float32))      # top row first, like an image file
print("positions", out + "_pos.npy", pp[..., :3].min((0, 1)), pp[..., :3].max((0, 1)))

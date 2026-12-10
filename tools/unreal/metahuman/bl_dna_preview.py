"""Clay preview of DNA face edits (characters round 5): rows = OBJ files (dna_face_edit.py writes qa/base.obj and qa/<tag>.obj),
columns = yaw 0 / 30 / 60 / 90, orthographic, raking key light so jaw line / lips / cheeks read.
    blender -b --factory-startup -P bl_dna_preview.py -- <out.png> <a.obj> [<b.obj> ...] [--res 420]"""
import math, sys
import bpy
from mathutils import Vector

a = sys.argv[sys.argv.index("--") + 1:]
res = 420
if "--res" in a:
    i = a.index("--res"); res = int(a[i + 1]); a = a[:i] + a[i + 2:]
out, objs = a[0], a[1:]
bpy.ops.wm.read_factory_settings(use_empty=True)
sc = bpy.context.scene
sc.render.engine = "BLENDER_EEVEE" if "BLENDER_EEVEE" in [e.identifier for e in bpy.types.RenderSettings.bl_rna.properties["engine"].enum_items] else "BLENDER_EEVEE_NEXT"
sc.render.resolution_x = sc.render.resolution_y = res
sc.render.film_transparent = False
w = bpy.data.worlds.new("w"); sc.world = w; w.use_nodes = True
w.node_tree.nodes["Background"].inputs[0].default_value = (0.32, 0.32, 0.34, 1); w.node_tree.nodes["Background"].inputs[1].default_value = 0.6
mat = bpy.data.materials.new("clay"); mat.use_nodes = True
b = mat.node_tree.nodes["Principled BSDF"]; b.inputs["Base Color"].default_value = (0.75, 0.62, 0.55, 1); b.inputs["Roughness"].default_value = 0.6
meshes = []
for f in objs:
    bpy.ops.wm.obj_import(filepath=f, forward_axis="Y", up_axis="Z")
    o = bpy.context.selected_objects[0]; o.data.materials.append(mat)
    for p in o.data.polygons:
        p.use_smooth = True
    o.hide_render = True; meshes.append(o)
# frame on the face of the first mesh
V = [meshes[0].matrix_world @ v.co for v in meshes[0].data.vertices]
zmax = max(v.z for v in V); front = min(v.y for v in V)
ctr = Vector((sum(v.x for v in V) / len(V), front + 0.09, zmax - 0.15))
cam = bpy.data.objects.new("cam", bpy.data.cameras.new("cam")); sc.collection.objects.link(cam); sc.camera = cam
cam.data.type = "ORTHO"; cam.data.ortho_scale = 0.27
key = bpy.data.objects.new("key", bpy.data.lights.new("key", "SUN")); sc.collection.objects.link(key)
key.data.energy = 3.5
fill = bpy.data.objects.new("fill", bpy.data.lights.new("fill", "SUN")); sc.collection.objects.link(fill); fill.data.energy = 0.8
import os
tiles = []
for mi, o in enumerate(meshes):
    for m in meshes:
        m.hide_render = m is not o
    for yaw in (0, 30, 60, 90):
        t = math.radians(yaw)
        d = Vector((math.sin(t), -math.cos(t), 0.0))
        cam.location = ctr + d * 1.0
        cam.rotation_euler = (math.radians(90), 0, t)
        key.rotation_euler = (math.radians(55), 0, t + math.radians(-35))
        fill.rotation_euler = (math.radians(80), 0, t + math.radians(60))
        p = f"{out}_{mi}_{yaw}.png"; sc.render.filepath = p
        bpy.ops.render.render(write_still=True); tiles.append(p)
# contact sheet
import numpy as np
imgs = []
for p in tiles:
    im = bpy.data.images.load(p); px = np.array(im.pixels[:]).reshape(res, res, 4)[::-1]; imgs.append(px)
rows = [np.concatenate(imgs[i * 4:(i + 1) * 4], 1) for i in range(len(meshes))]
sheet = np.concatenate(rows, 0)
img = bpy.data.images.new("sheet", sheet.shape[1], sheet.shape[0])
img.pixels = sheet[::-1].ravel().tolist(); img.filepath_raw = out; img.file_format = "PNG"; img.save()
for p in tiles:
    os.remove(p)
print("preview", out, len(meshes), "rows")

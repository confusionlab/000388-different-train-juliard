"""QA renders of the MetaHuman head with a head albedo under hard, very different lights (skin_photo.py check).

  blender -b --factory-startup -P bl_skin_qa.py -- <mh_head.fbx> <albedo.png> <out_prefix> [--res 900] [--spp 48] [--target x,y,z]
Simple Principled skin (a little subsurface), eyes / teeth grey, everything else hidden. Lights: K = hard key top-left (sun),
S = hard side light from her left (camera right). Views: front, three-quarter. Writes <out_prefix>_<light>_<view>.png."""
import math, sys
import bpy, bmesh
from mathutils import Matrix, Vector, Euler

a = sys.argv[sys.argv.index("--") + 1:]
fbx, albedo, out = a[:3]
res = int(a[a.index("--res") + 1]) if "--res" in a else 900
spp = int(a[a.index("--spp") + 1]) if "--spp" in a else 48
bpy.ops.wm.read_factory_settings(use_empty=True)
before = set(bpy.data.objects)
bpy.ops.import_scene.fbx(filepath=fbx, automatic_bone_orientation=False)
new = [o for o in bpy.data.objects if o not in before]
head = max((o for o in new if o.type == "MESH"), key=lambda o: len(o.data.vertices))
bpy.context.view_layer.update()
for o in new:
    if o is not head:
        bpy.data.objects.remove(o)
mw = head.matrix_world.copy(); head.parent = None
for md in list(head.modifiers):
    head.modifiers.remove(md)
head.data.transform(mw); head.matrix_world = Matrix.Identity(4)
mats = [m.name.lower() if m else "" for m in head.data.materials]
keep = {0} | {i for i, n in enumerate(mats) if ("teeth" in n) or (n.startswith("m_graytexture_eyes"))}
bm = bmesh.new(); bm.from_mesh(head.data)
bmesh.ops.delete(bm, geom=[f for f in bm.faces if f.material_index not in keep], context="FACES")
bm.normal_update(); bm.verts.ensure_lookup_table()
cen = sum((v.co for v in bm.verts), Vector()) / len(bm.verts)
skinf = [f for f in bm.faces if f.material_index == 0]
outward = sum(1 for f in skinf if f.normal.dot(f.calc_center_median() - cen) > 0) / len(skinf)
if outward < 0.5:
    bmesh.ops.reverse_faces(bm, faces=bm.faces[:])
bm.to_mesh(head.data); bm.free()
for p in head.data.polygons:
    p.use_smooth = True
# materials
skin = bpy.data.materials.new("skin"); skin.use_nodes = True
nt = skin.node_tree; bsdf = nt.nodes["Principled BSDF"]
tex = nt.nodes.new("ShaderNodeTexImage"); tex.image = bpy.data.images.load(albedo); tex.image.colorspace_settings.name = "sRGB"
nt.links.new(tex.outputs["Color"], bsdf.inputs["Base Color"])
bsdf.inputs["Roughness"].default_value = 0.5
bsdf.inputs["Subsurface Weight"].default_value = 0.15
bsdf.inputs["Subsurface Radius"].default_value = (0.012, 0.004, 0.0025)
bsdf.inputs["Subsurface Scale"].default_value = 0.3
grey = bpy.data.materials.new("grey"); grey.use_nodes = True
grey.node_tree.nodes["Principled BSDF"].inputs["Base Color"].default_value = (0.6, 0.6, 0.6, 1)
for i in range(len(head.data.materials)):
    head.data.materials[i] = skin if i == 0 else grey
# camera on the face: eye height from the bbox
vs = [head.matrix_world @ v.co for v in head.data.vertices]
zs = sorted(v.z for v in vs); top = zs[-1]
face_z = top - 0.115
cx = sum(v.x for v in vs) / len(vs)
sc = bpy.context.scene
cam = bpy.data.objects.new("cam", bpy.data.cameras.new("cam")); sc.collection.objects.link(cam); sc.camera = cam
cam.data.lens = 85
sc.render.engine = "CYCLES"
try:
    prefs = bpy.context.preferences.addons["cycles"].preferences
    prefs.compute_device_type = "OPTIX"; prefs.get_devices()
    for d in prefs.devices:
        d.use = True
    sc.cycles.device = "GPU"
except Exception as e:
    print("cpu", e)
sc.cycles.samples = spp; sc.cycles.use_denoising = True
sc.render.resolution_x = res; sc.render.resolution_y = int(res * 1.25)
sc.view_settings.view_transform = "AgX"
sc.world = bpy.data.worlds.new("w"); sc.world.use_nodes = True
sc.world.node_tree.nodes["Background"].inputs["Color"].default_value = (0.02, 0.02, 0.022, 1)
sun = bpy.data.objects.new("sun", bpy.data.lights.new("sun", "SUN")); sc.collection.objects.link(sun)
sun.data.angle = math.radians(1.5); sun.data.energy = 4.0
target = Vector([float(t) for t in a[a.index("--target") + 1].split(",")]) if "--target" in a else Vector((cx, -0.1, face_z))
def aim(obj, frm):
    obj.location = frm
    obj.rotation_euler = (target - frm).to_track_quat("-Z", "Y").to_euler()
LIGHTS = {"K": (Vector((-0.7, -1.0, 1.1)), 4.0), "S": (Vector((1.0, -0.15, 0.1)), 4.0)}   # front = -Y; camera right = +X
VIEWS = {"front": 0, "q3": 35}
for ln, (d, e) in LIGHTS.items():
    sun.rotation_euler = (-d).to_track_quat("-Z", "Y").to_euler(); sun.data.energy = e
    for vn, yaw in VIEWS.items():
        r = 0.55; ang = math.radians(yaw)
        aim(cam, target + Vector((math.sin(ang) * r, -math.cos(ang) * r, 0.0)))
        sc.render.filepath = f"{out}_{ln}_{vn}.png"
        bpy.ops.render.render(write_still=True)
        print("wrote", sc.render.filepath)

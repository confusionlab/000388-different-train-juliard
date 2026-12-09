"""Blender: head close-ups (ortho, front + left + right) and simple face landmarks of a rigged character GLB.
blender -b --python head_closeup.py -- <glb> <out_prefix>"""
import bpy, sys, math, json
from mathutils import Vector
glb, prefix = sys.argv[sys.argv.index("--") + 1:][:2]
bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.ops.import_scene.gltf(filepath=glb)
sc = bpy.context.scene
for o in [o for o in sc.objects if o.name.startswith("Icosphere")]:
    bpy.data.objects.remove(o)
arm = next(o for o in sc.objects if o.type == "ARMATURE")
me = next(o for o in sc.objects if o.type == "MESH")
head = arm.matrix_world @ arm.data.bones["mixamorig:Head"].head_local
co = [me.matrix_world @ v.co for v in me.data.vertices]
top = max(c.z for c in co)
face = [c for c in co if head.z + 0.02 < c.z < top - 0.07 and abs(c.x) < 0.03]
nose = min(face, key=lambda c: c.y)
lm = dict(head_joint=list(head), top=top, nose_tip=list(nose))
for dz in (0.02, 0.03, 0.04, 0.05):
    row = [c for c in co if abs(c.z - (nose.z + dz)) < 0.004]
    lm["halfwidth_at_+%d" % int(dz * 1000)] = max(abs(c.x) for c in row)
    lm["front_y_at_+%d_x30" % int(dz * 1000)] = min(c.y for c in row if 0.025 < abs(c.x) < 0.035)
print("LM " + json.dumps(lm))
for e in ("BLENDER_EEVEE_NEXT", "BLENDER_EEVEE"):
    try:
        sc.render.engine = e; break
    except Exception:
        pass
w = bpy.data.worlds.new("w"); sc.world = w; w.use_nodes = True
w.node_tree.nodes["Background"].inputs[0].default_value = (0.62, 0.62, 0.62, 1)
for rot, en in (((math.radians(55), 0, math.radians(-35)), 2.5), ((math.radians(60), 0, math.radians(150)), 1.5), ((math.radians(60), 0, math.radians(40)), 1.5)):
    l = bpy.data.lights.new("s", "SUN"); l.energy = en; l.angle = 0.6
    o = bpy.data.objects.new("s", l); o.rotation_euler = rot; sc.collection.objects.link(o)
try:
    sc.view_settings.view_transform = "Standard"
except Exception:
    pass
cam = bpy.data.objects.new("cam", bpy.data.cameras.new("cam")); sc.collection.objects.link(cam); sc.camera = cam
cam.data.type = "ORTHO"; cam.data.ortho_scale = 0.34
c = Vector((0, head.y, (head.z + top) / 2 - 0.02))
sc.render.resolution_x = sc.render.resolution_y = 1200
for name, az in (("front", 0), ("left", -90), ("right", 90), ("q34", 35)):
    a = math.radians(az)
    cam.location = c + Vector((math.sin(a), -math.cos(a), 0)) * 3
    cam.rotation_euler = (math.radians(90), 0, a)
    sc.render.filepath = f"{prefix}_head_{name}.png"
    bpy.ops.render.render(write_still=True)

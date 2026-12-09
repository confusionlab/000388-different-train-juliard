"""Blender: import the exported MetaHuman body FBX, print joints and sizes, render front/side silhouettes next to the sheet views.
  blender --background --factory-startup --python bl_measure_mh.py -- <player> [<work>]"""
import bpy, json, sys, math
from mathutils import Vector
a = sys.argv[sys.argv.index("--") + 1:]
person = a[0]; WORK = a[1] if len(a) > 1 else "T:/unreal/metahuman"
bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.ops.import_scene.fbx(filepath=f"{WORK}/body/{person}_mh_body.fbx", automatic_bone_orientation=False, ignore_leaf_bones=False)
arm = next(o for o in bpy.data.objects if o.type == "ARMATURE")
meshes = [o for o in bpy.data.objects if o.type == "MESH"]
M = arm.matrix_world
J = {b.name: M @ b.head_local for b in arm.data.bones}
print("BONENAMES", len(J), [n for n in J if "head" in n.lower() or "neck" in n])
print("ARM", arm.name, list(arm.scale), [o.name for o in bpy.data.objects])
zs = [(o.matrix_world @ v.co) for o in meshes for v in o.data.vertices]
zmin, zmax = min(v.z for v in zs), max(v.z for v in zs)
def L(a, b): return round((J[a] - J[b]).length * 100, 1)
out = {"bones": len(J), "mesh": [(o.name, len(o.data.vertices)) for o in meshes], "body_top_z": round(zmax * 100, 1), "zmin": round(zmin * 100, 1),
       "pelvis": [round(c * 100, 1) for c in J["pelvis"]], "head": [round(c * 100, 1) for c in J["head"]], "neck_01": [round(c * 100, 1) for c in J["neck_01"]],
       "upperarm_l": [round(c * 100, 1) for c in J["upperarm_l"]], "hand_l": [round(c * 100, 1) for c in J["hand_l"]], "thigh_l": [round(c * 100, 1) for c in J["thigh_l"]],
       "foot_l": [round(c * 100, 1) for c in J["foot_l"]],
       "upper_arm": L("upperarm_l", "lowerarm_l"), "lower_arm": L("lowerarm_l", "hand_l"), "hand_to_mid1": L("hand_l", "middle_01_l"), "mid1_2": L("middle_01_l", "middle_02_l"),
       "mid2_3": L("middle_02_l", "middle_03_l"), "shoulder_width": L("upperarm_l", "upperarm_r"), "thigh": L("thigh_l", "calf_l"), "shin": L("calf_l", "foot_l"),
       "hip_width": L("thigh_l", "thigh_r"), "pelvis_to_upperarm_z": round((J["upperarm_l"].z - J["pelvis"].z) * 100, 1), "pelvis_to_head_z": round((J["head"].z - J["pelvis"].z) * 100, 1)}
json.dump({"measure": out, "joints": {k: list(v) for k, v in J.items()}}, open(f"{WORK}/body/{person}_mh_joints.json", "w"), indent=1)
print("MH", json.dumps(out))
# silhouettes: orthographic front and left, 2 m tall frame
sc = bpy.context.scene
sc.render.engine = "BLENDER_WORKBENCH"; sc.display.shading.light = "STUDIO"; sc.display.shading.color_type = "SINGLE"; sc.display.shading.single_color = (0.75, 0.6, 0.5)
sc.render.resolution_x = 900; sc.render.resolution_y = 1800; sc.render.film_transparent = True
cam = bpy.data.objects.new("cam", bpy.data.cameras.new("cam")); sc.collection.objects.link(cam); sc.camera = cam
cam.data.type = "ORTHO"; cam.data.ortho_scale = 1.8
h = (zmax + zmin) / 2
for name, loc, rot in (("front", (0, -5, 0.85), (math.pi / 2, 0, 0)), ("left", (5, 0, 0.85), (math.pi / 2, 0, math.pi / 2))):
    cam.location = loc; cam.rotation_euler = rot
    sc.render.filepath = f"{WORK}/body/{person}_mh_{name}.png"
    bpy.ops.render.render(write_still=True)

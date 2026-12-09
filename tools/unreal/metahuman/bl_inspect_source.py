"""Blender: measure the current (Meshy / Mixamo-rigged) player: bones, rest joints, segment lengths -> <work>/body/<player>_source.json
  blender --background <work>/blend/<player>_anim.blend --python bl_inspect_source.py -- <player> <out.json>"""
import bpy, json, sys
from mathutils import Vector
person, out = sys.argv[sys.argv.index("--") + 1:][:2]
arm = next(o for o in bpy.data.objects if o.type == "ARMATURE")
M = arm.matrix_world
d = {"armature": arm.name, "matrix_world": [list(r) for r in M], "scale": list(arm.scale), "actions": [a.name for a in bpy.data.actions],
     "objects": [(o.name, o.type, o.parent.name if o.parent else None, o.parent_bone) for o in bpy.data.objects],
     "frame_range": [bpy.context.scene.frame_start, bpy.context.scene.frame_end], "fps": bpy.context.scene.render.fps, "bones": {}}
for b in arm.data.bones:
    d["bones"][b.name] = {"parent": b.parent.name if b.parent else None, "head": list(M @ b.head_local), "tail": list(M @ b.tail_local), "deform": b.use_deform}
P = lambda n: Vector(d["bones"][n]["head"])
names = list(d["bones"])
def find(sub):
    c = [n for n in names if n.lower().replace("mixamorig:", "") == sub.lower()]
    return c[0] if c else None
def L(a, b):
    a, b = find(a), find(b)
    return round((P(a) - P(b)).length * 100, 2) if a and b else None
body = bpy.data.objects.get(person + "_body")
zs = [(body.matrix_world @ v.co).z for v in body.data.vertices]
d["measure_cm"] = {"mesh_height": round((max(zs) - min(zs)) * 100, 1), "mesh_zmin": round(min(zs) * 100, 1),
     "upper_arm": L("LeftArm", "LeftForeArm"), "lower_arm": L("LeftForeArm", "LeftHand"), "hand_to_mid1": L("LeftHand", "LeftHandMiddle1"),
     "mid1_2": L("LeftHandMiddle1", "LeftHandMiddle2"), "mid2_3": L("LeftHandMiddle2", "LeftHandMiddle3"), "mid3_4": L("LeftHandMiddle3", "LeftHandMiddle4"),
     "shoulder_width": L("LeftArm", "RightArm"), "clavicle": L("LeftShoulder", "LeftArm"), "thigh": L("LeftUpLeg", "LeftLeg"), "shin": L("LeftLeg", "LeftFoot"),
     "hip_width": L("LeftUpLeg", "RightUpLeg"), "hips_z": round(P(find("Hips")).z * 100, 1), "neck_z": round(P(find("Neck")).z * 100, 1), "head_z": round(P(find("Head")).z * 100, 1),
     "shoulder_z": round(P(find("LeftArm")).z * 100, 1), "foot_z": round(P(find("LeftFoot")).z * 100, 1), "spine_len": L("Hips", "Neck")}
json.dump(d, open(out, "w"), indent=1)
print("MEASURE", json.dumps(d["measure_cm"]))
print("BONES", len(names), names)
print("OBJECTS", d["objects"]); print("ACTIONS", d["actions"], d["frame_range"], d["fps"], d["scale"])

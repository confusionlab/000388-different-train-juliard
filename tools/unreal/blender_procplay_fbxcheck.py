"""Check an exported player FBX against the keyed .blend action it came from (the bake -> FBX link of the procplay path).

  blender --background --factory-startup --python tools/unreal/blender_procplay_fbxcheck.py -- [--work T:/dt-work/quartet3d/procplay/work]
          [--fbx T:/unreal/src/players] [--clip procplay] [--person P] [--out <work>/fbx_check.json]

Every bone's head in world space, at every 50th frame, from the .blend's <person>_<clip> and from the re-imported FBX (aligned
once by a similarity transform fitted on the rest poses, so unit and axis conversions drop out). Reports mm at character size.
"""
import json
import sys

import bpy
import numpy as np

own = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
def opt(name, default=None):
    return own[own.index(name) + 1] if name in own else default
WORK = opt("--work", "T:/dt-work/quartet3d/procplay/work")
FBX = opt("--fbx", "T:/unreal/src/players")
CLIP = opt("--clip", "procplay")
PEOPLE = [opt("--person")] if opt("--person") else ["cellist", "violin_left", "viola_right", "violin_right"]
OUT = opt("--out", f"{WORK}/fbx_check.json")


def heads(arm, names):
    M = np.array(arm.matrix_world)
    return np.array([(M @ np.append(np.array(arm.pose.bones[n].head), 1))[:3] for n in names])


def umeyama(A, B):
    """s, R, t with B ~ s R A + t"""
    ma, mb = A.mean(0), B.mean(0)
    Ac, Bc = A - ma, B - mb
    U, S, Vt = np.linalg.svd(Bc.T @ Ac / len(A))
    D = np.eye(3); D[2, 2] = np.sign(np.linalg.det(U @ Vt))
    R = U @ D @ Vt
    s = np.trace(np.diag(S) @ D) / (Ac ** 2).sum(1).mean()
    return s, R, mb - s * R @ ma


rep = {}
for person in PEOPLE:
    bpy.ops.wm.open_mainfile(filepath=f"{WORK}/blend/{person}_anim.blend")
    sc = bpy.context.scene
    arm = bpy.data.objects[person]
    act = bpy.data.actions[f"{person}_{CLIP}"]
    arm.animation_data.action = act
    if hasattr(arm.animation_data, "action_slot") and act.slots:
        arm.animation_data.action_slot = act.slots[0]
    for tr in arm.animation_data.nla_tracks:
        tr.mute = True
    before = set(bpy.data.objects)
    bpy.ops.import_scene.fbx(filepath=f"{FBX}/{person}.fbx", automatic_bone_orientation=False, ignore_leaf_bones=False)
    imp = next(o for o in bpy.data.objects if o not in before and o.type == "ARMATURE")
    names = [b.name for b in arm.data.bones if b.name in imp.pose.bones]
    # rest poses: align
    arm.data.pose_position = "REST"; imp.data.pose_position = "REST"; bpy.context.view_layer.update()
    s, R, t = umeyama(heads(imp, names), heads(arm, names))
    arm.data.pose_position = "POSE"; imp.data.pose_position = "POSE"
    f0 = int(act.frame_range[0])
    ia = imp.animation_data.action if imp.animation_data else None
    g0 = int(ia.frame_range[0]) if ia else f0
    errs = []
    for k in range(0, int(act.frame_range[1]) - f0 + 1, 50):
        sc.frame_set(f0 + k)
        A = heads(arm, names)
        sc.frame_set(g0 + k)
        B = (s * (R @ heads(imp, names).T)).T + t
        errs.append(np.linalg.norm(A - B, axis=1))
    e = np.concatenate(errs) * 1000
    rep[person] = dict(bones=len(names), frames=len(errs), fbx_vs_blend_mm=dict(p50=round(float(np.median(e)), 3), p95=round(float(np.percentile(e, 95)), 3), max=round(float(e.max()), 3)),
                       fbx_frame_start=g0, blend_frame_start=f0, scale=round(float(s), 5))
    print("[fbxcheck]", person, json.dumps(rep[person]), flush=True)
json.dump(rep, open(OUT, "w"), indent=1)
print("[fbxcheck] wrote", OUT)

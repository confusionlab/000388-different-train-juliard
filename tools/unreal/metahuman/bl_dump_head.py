"""Dump the head-skin surface of a head FBX (vertices + outward vertex normals, Blender metres) for hair_export.py's clearance refit.
  blender -b --factory-startup -P bl_dump_head.py -- <head.fbx> <out.npz>"""
import bpy, sys, numpy as np
a = sys.argv[sys.argv.index("--") + 1:]
bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.ops.import_scene.fbx(filepath=a[0], automatic_bone_orientation=False); bpy.context.view_layer.update()
arm = next(o for o in bpy.data.objects if o.type == "ARMATURE")
head = max((o for o in bpy.data.objects if o.type == "MESH"), key=lambda o: len(o.data.vertices))
me = head.data
M = np.array(head.matrix_world)
skin = np.zeros(len(me.vertices), bool)
for p in me.polygons:
    if p.material_index == 0:
        skin[list(p.vertices)] = True
v = np.array([x.co for x in me.vertices]) @ M[:3, :3].T + M[:3, 3]
n = np.array([x.normal for x in me.vertices]) @ np.linalg.inv(M[:3, :3])
n /= np.linalg.norm(n, axis=1, keepdims=True) + 1e-12
c = np.array(arm.matrix_world @ arm.data.bones["head"].head_local) + np.array([0, -0.02, 0.06])
if (np.sum((v[skin] - c) * n[skin], 1) < 0).mean() > 0.5:
    n = -n
np.savez(a[1], v=v[skin].astype(np.float32), n=n[skin].astype(np.float32))
print("DUMP", a[1], int(skin.sum()), "outward fraction", float((np.sum((v[skin] - c) * n[skin], 1) > 0).mean()))

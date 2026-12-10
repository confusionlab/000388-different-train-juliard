"""Dump the retarget rig's pose (what the cloth was simulated against) for given animation frames.
  blender -b T:/unreal/metahuman/anim/cellist_retarget.blend -P bl_pose_dump.py -- <out.npz> <f0,f1,...|a-b[:step]> [--verts]
Out: names, frames, M (F, B, 4, 4) armature-space bone matrices (units of the armature = cm, Blender axes: Unreal component space with y
mirrored), optional V (F, nv, 3): the evaluated body mesh vertices in armature space (cm)."""
import bpy, sys, numpy as np
A = sys.argv[sys.argv.index("--") + 1:]
out, spec = A[0], A[1]
if "-" in spec:
    ab, _, st = spec.partition(":"); a, b = ab.split("-"); frames = list(range(int(a), int(b) + 1, int(st or 1)))
else:
    frames = [int(x) for x in spec.split(",")]
arm = bpy.data.objects["mh_cellist"]; body = bpy.data.objects["mh_cellist_body"]
names = [b.name for b in arm.pose.bones]
M = np.zeros((len(frames), len(names), 4, 4)); V = []
AWi = np.linalg.inv(np.array(arm.matrix_world))
sc = bpy.context.scene
for i, f in enumerate(frames):
    sc.frame_set(f)
    for j, pb in enumerate(arm.pose.bones):
        M[i, j] = np.array(pb.matrix)
    if "--verts" in A:
        dg = bpy.context.evaluated_depsgraph_get(); ob = body.evaluated_get(dg); me = ob.to_mesh()
        co = np.empty(len(me.vertices) * 3); me.vertices.foreach_get("co", co); co = co.reshape(-1, 3)
        W = AWi @ np.array(ob.matrix_world)
        V.append(co @ W[:3, :3].T + W[:3, 3]); ob.to_mesh_clear()
np.savez_compressed(out, names=np.array(names), frames=np.array(frames), M=M, **({"V": np.array(V, np.float32)} if V else {}))
print("POSE DUMP", out, len(frames), "frames", len(names), "bones")

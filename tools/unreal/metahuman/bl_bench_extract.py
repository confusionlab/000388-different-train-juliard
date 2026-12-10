"""The bench a player sits on, in that player's retarget frame (the MetaHuman actor's local space, Blender axes, metres) -> cloth collider /
contact-zone source for the garment builders.   blender -b T:/unreal/metahuman/src/coach/coach_unreal.blend -P bl_bench_extract.py -- <player> <out.npz> [<placement.json>]
Player actor (tools/unreal/ue_scene.py): UE location (seat_x, seat_z, 0) * 100 cm, yaw -90; coach objects: Blender world (x, y, z) m = UE (x, -y, z) / 100.
Picks every mesh whose name contains 'bench' within 0.9 m of the seat (the cellist's cloth/work/bench_retarget.npz is the same construction)."""
import bpy, sys, json, math
import numpy as np
a = sys.argv[sys.argv.index("--") + 1:]
player, out = a[0], a[1]
place = json.load(open(a[2] if len(a) > 2 else "T:/unreal/metahuman/src/players/placement.json"))
sx, sz = place["players"][player]["seat"]
T = np.array([sx, sz, 0.0])                       # UE metres
yaw = math.radians(-90.0)
Rinv = np.array([[math.cos(-yaw), -math.sin(-yaw), 0], [math.sin(-yaw), math.cos(-yaw), 0], [0, 0, 1]])
V, F, names = [], [], []
dg = bpy.context.evaluated_depsgraph_get()
for o in bpy.data.objects:
    if o.type != "MESH" or "bench" not in o.name.lower():
        continue
    e = o.evaluated_get(dg); m = e.to_mesh(); M = np.array(e.matrix_world)
    co = np.array([v.co[:] for v in m.vertices]) @ M[:3, :3].T + M[:3, 3]
    ue = np.c_[co[:, 0], -co[:, 1], co[:, 2]]
    if np.min(np.linalg.norm(ue[:, :2] - T[:2], axis=1)) > 0.9:
        e.to_mesh_clear(); continue
    loc = (ue - T) @ Rinv.T
    bl = np.c_[loc[:, 0], -loc[:, 1], loc[:, 2]]
    m.calc_loop_triangles()
    t = np.array([lt.vertices[:] for lt in m.loop_triangles])
    F.append(t); V.append(bl); names.append(o.name)
    e.to_mesh_clear()
# the bench under the pelvis: its footprint contains the seat point (0, 0), else the nearest centre
def score(v):
    lo, hi = v.min(0), v.max(0)
    inside = lo[0] <= 0 <= hi[0] and lo[1] <= 0 <= hi[1]
    return (0 if inside else 1, float(np.linalg.norm((lo[:2] + hi[:2]) / 2)))
k = min(range(len(V)), key=lambda i: score(V[i]))
V, F, names = V[k], F[k], [names[k]]
np.savez(out, v=V, f=F)
print("BENCH", player, names, V.shape, F.shape, V.min(0).round(3), V.max(0).round(3))

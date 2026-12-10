"""Ray-cast height maps of a Meshy instrument GLB (step 1 of measuring it; see docs/MUSICIAN.md "Instruments").
  blender -b --python tools/musician/instruments/measure_heightmap.py -- <glb> <out.npz> [res_m=0.001]
Top-down / bottom-up height maps, +x / -x side maps and all hits along the centre plane, Blender axes as imported."""
import bpy, sys, numpy as np
from mathutils import Vector
from mathutils.bvhtree import BVHTree
a = sys.argv[sys.argv.index("--")+1:]
res = float(a[2]) if len(a) > 2 else 0.001
bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.ops.import_scene.gltf(filepath=a[0])
ob = [o for o in bpy.data.objects if o.type == "MESH"][0]
dg = bpy.context.evaluated_depsgraph_get()
bvh = BVHTree.FromObject(ob, dg)  # object space; object matrix
M = ob.matrix_world
assert all(abs(M[i][j] - (i == j)) < 1e-6 for i in range(4) for j in range(4)), M
P = np.array([v.co[:] for v in ob.data.vertices])
lo, hi = P.min(0) - 0.002, P.max(0) + 0.002
xs = np.arange(lo[0], hi[0], res); ys = np.arange(lo[1], hi[1], res); zs = np.arange(lo[2], hi[2], res)
def hm(axis_u, axis_v, us, vs, start, d):
    out = np.full((len(vs), len(us)), np.nan)
    for j, v in enumerate(vs):
        for i, u in enumerate(us):
            o = [0, 0, 0]; o[axis_u] = u; o[axis_v] = v; o[3 - axis_u - axis_v] = start
            hit = bvh.ray_cast(Vector(o), Vector(d), 10)
            if hit[0] is not None:
                out[j, i] = hit[0][3 - axis_u - axis_v]
    return out
top = hm(0, 1, xs, ys, hi[2] + 0.01, (0, 0, -1))
bot = hm(0, 1, xs, ys, lo[2] - 0.01, (0, 0, 1))
right = hm(1, 2, ys, zs, hi[0] + 0.01, (-1, 0, 0))
left = hm(1, 2, ys, zs, lo[0] - 0.01, (1, 0, 0))
# all hits along the centre plane, top-down (multi-layer profile)
layers = []
for y in ys:
    o = Vector((0, y, hi[2] + 0.01)); hs = []
    while True:
        h = bvh.ray_cast(o, Vector((0, 0, -1)), 10)
        if h[0] is None: break
        hs.append(h[0].z); o = h[0] + Vector((0, 0, -1e-5))
        if len(hs) > 40: break
    layers.append(hs)
L = np.full((len(ys), 41), np.nan)
for j, hs in enumerate(layers): L[j, :len(hs)] = hs
np.savez(a[1], xs=xs, ys=ys, zs=zs, top=top, bot=bot, right=right, left=left, layers=L, P=P)
print("saved", a[1], top.shape)

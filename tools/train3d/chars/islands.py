import bpy, sys, bmesh
from collections import Counter
glb = sys.argv[sys.argv.index("--") + 1]
bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.ops.import_scene.gltf(filepath=glb)
o = next(o for o in bpy.context.scene.objects if o.type == "MESH" and not o.name.startswith("Icosphere"))
bm = bmesh.new(); bm.from_mesh(o.data)
# weld by position first (UV seams split vertices)
bmesh.ops.remove_doubles(bm, verts=bm.verts, dist=1e-6)
seen = set(); isl = []
for v in bm.verts:
    if v.index in seen: continue
    stack = [v]; comp = []
    seen.add(v.index)
    while stack:
        x = stack.pop(); comp.append(x)
        for e in x.link_edges:
            y = e.other_vert(x)
            if y.index not in seen:
                seen.add(y.index); stack.append(y)
    isl.append(comp)
isl.sort(key=len, reverse=True)
print("ISLANDS", len(isl))
for c in isl[:25]:
    zs = [v.co.z for v in c]; xs = [v.co.x for v in c]; ys = [v.co.y for v in c]
    print("ISL", len(c), "x %.2f..%.2f y %.2f..%.2f z %.2f..%.2f" % (min(xs), max(xs), min(ys), max(ys), min(zs), max(zs)))

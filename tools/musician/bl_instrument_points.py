"""Surface points of a built instrument / bow mesh in its spec frame (IF / BF), voxel-thinned, with normals: the motion layer's
collision proxy for holds and clearances (cello pegbox and pegs past the head, body between the knees, violin under the jaw).

  blender -b -P tools/musician/bl_instrument_points.py -- <kind> [--voxel 0.005]
      reads T:/unreal/musician/instrument/<kind>/<kind>_built.blend (SM_<Kind>) and tools/musician/instruments/<kind>.json
      -> tools/musician/motion_data/<kind>_points.json  { kind, frame: "IF", voxel, pts: [[x,y,z]...], nrm: [[x,y,z]...] }
"""
import json, os, sys
import bpy
import numpy as np
own = sys.argv[sys.argv.index("--") + 1:]
KIND = own[0]
VOX = float(own[own.index("--voxel") + 1]) if "--voxel" in own else 0.005
ROOT = os.path.dirname(os.path.abspath(__file__))
spec = json.load(open(os.path.join(ROOT, "instruments", f"{KIND}.json")))
bpy.ops.wm.open_mainfile(filepath=f"T:/unreal/musician/instrument/{KIND}/{KIND}_built.blend")
o = bpy.data.objects[f"SM_{KIND.capitalize()}"]
M = np.array(spec["mesh_to_if"], float).reshape(4, 4).T @ np.array(o.matrix_world)
co = np.array([v.co[:] for v in o.data.vertices]); co = co @ M[:3, :3].T + M[:3, 3]
nm = np.array([v.normal[:] for v in o.data.vertices]); nm = nm @ M[:3, :3].T; nm /= np.linalg.norm(nm, axis=1, keepdims=True) + 1e-12
# drop the strings' own vertices (thin tubes: the motion layer has the exact strings) by material slot name
mats = [s.material.name if s.material else "" for s in o.material_slots]
keep = np.ones(len(co), bool)
for p in o.data.polygons:
    if mats[p.material_index].startswith(("M_String", "M_Silk")):
        keep[list(p.vertices)] = False
co, nm = co[keep], nm[keep]
cells = {}
for i, k in enumerate(map(tuple, np.floor(co / VOX).astype(int))):
    cells.setdefault(k, []).append(i)
P = np.array([co[v].mean(0) for v in cells.values()]); Nn = np.array([nm[v].sum(0) for v in cells.values()])
Nn /= np.linalg.norm(Nn, axis=1, keepdims=True) + 1e-12
out = os.path.join(ROOT, "motion_data", f"{KIND}_points.json")
json.dump({"kind": KIND, "frame": "IF", "voxel": VOX, "source": f"SM_{KIND.capitalize()} ({KIND}_built.blend) without strings",
           "pts": np.round(P, 4).tolist(), "nrm": np.round(Nn, 3).tolist()}, open(out, "w"), separators=(",", ":"))
print("POINTS", KIND, len(P), "bbox", P.min(0).round(3), P.max(0).round(3), "->", out)

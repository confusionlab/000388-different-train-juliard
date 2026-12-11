"""Blender: the downloaded Poly Haven models (land_assets.json) -> one FBX per variant, origin at the base centre, metres.

  blender -b --factory-startup -P tools/unreal/land/bl_land_assets.py -- --out T:/unreal/musician/landscape/fbx/veg

Multi-variant files (grass, nettles: several plants laid out in a row) are split into their objects; LOD1+ objects are dropped.
Writes <out>/veg_manifest.json: variant -> asset, fbx, height / radius (m), triangles, material slot names.
"""
import bpy, json, os, sys, glob
from mathutils import Vector

HERE = os.path.dirname(os.path.abspath(__file__))
argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
out = argv[argv.index("--out") + 1] if "--out" in argv else "T:/unreal/musician/landscape/fbx/veg"
os.makedirs(out, exist_ok=True)
cfg = json.load(open(os.path.join(HERE, "land_assets.json")))
man = {}
for aid in cfg["models"]:
    g = f"{cfg['dl']}/{aid}/{aid}.gltf"
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.import_scene.gltf(filepath=g)
    obs = [o for o in bpy.context.scene.objects if o.type == "MESH" and "LOD" not in o.name.replace("LOD0", "")]
    for o in obs:
        bpy.ops.object.select_all(action="DESELECT")
        o.select_set(True)
        bpy.context.view_layer.objects.active = o
        mw = o.matrix_world.copy()
        o.parent = None
        o.matrix_world = mw
        bpy.ops.object.transform_apply(location=True, rotation=True, scale=True)
        ws = [Vector(v.co) for v in o.data.vertices]
        mn = Vector((min(v.x for v in ws), min(v.y for v in ws), min(v.z for v in ws)))
        mx = Vector((max(v.x for v in ws), max(v.y for v in ws), max(v.z for v in ws)))
        c = Vector(((mn.x + mx.x) / 2, (mn.y + mx.y) / 2, mn.z))
        o.data.transform(__import__("mathutils").Matrix.Translation(-c))
        o.location = (0, 0, 0)
        var = o.name.replace("_LOD0", "")
        name = var if var.startswith(aid) else f"{aid}__{var}"
        o.name = name
        o.data.calc_loop_triangles()
        fbx = f"{out}/{name}.fbx"
        bpy.ops.export_scene.fbx(filepath=fbx, use_selection=True, object_types={"MESH"}, apply_unit_scale=True, apply_scale_options="FBX_SCALE_ALL",
                                 mesh_smooth_type="FACE", use_tspace=True, path_mode="STRIP", axis_forward="-Z", axis_up="Y")
        r = max(max(abs(v.x - c.x), abs(v.y - c.y)) for v in ws)
        man[name] = {"asset": aid, "fbx": fbx, "height": round(mx.z - mn.z, 3), "radius": round(r, 3),
                     "tris": len(o.data.loop_triangles), "materials": [s.material.name for s in o.material_slots if s.material]}
        print("VARIANT", name, man[name]["height"], man[name]["radius"], man[name]["tris"], man[name]["materials"], flush=True)
json.dump(man, open(f"{out}/veg_manifest.json", "w"), indent=1)
print("DONE", len(man))

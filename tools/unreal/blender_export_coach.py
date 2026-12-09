"""Coach for Unreal: rebuilds the procedural coach of tools/train3d/build_coach.py at full detail and exports it
as separate static meshes (one per wall bay / bench / ceiling bay / floor zone / end wall / lamp / glass pane),
which is what Lumen's surface cache wants, instead of the five lightmap groups of the web build.

  blender --background --factory-startup --python tools/unreal/blender_export_coach.py -- [--out T:/unreal/src/coach]
          [--near-only] [--no-ao] [--ao-samples 48]

It runs the geometry part of build_coach.py unchanged (the source is exec'd up to the point where the web build joins
everything into lightmap groups); nothing is written into the repo. Every bench and bay gets the high-detail variant
unless --near-only. A soft ambient-occlusion pass is baked into the vertex colours (R = G = B = AO); the Unreal
materials use it for cavity dirt. Output: <out>/coach.fbx (metres, Z up), <out>/coach_manifest.json.
"""
import json
import math
import os
import sys
import time
from pathlib import Path

import bmesh
import bpy

HERE = Path(__file__).resolve()
REPO = HERE.parents[2]
SRC = REPO / "tools" / "train3d" / "build_coach.py"
own = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
def opt(name, default):
    return type(default)(own[own.index(name) + 1]) if name in own else default
OUT = Path(opt("--out", "T:/unreal/src/coach"))
OUT.mkdir(parents=True, exist_ok=True)
T0 = time.time()

code = SRC.read_text(encoding="utf-8")
cut = code.index("\ncoach = {}\n")                      # from here on the web build joins, unwraps and bakes
code = code[:cut]
code = code.replace('WORK = ROOT / ".work" / "train3d"', f'WORK = Path(r"{OUT / "_work"}")')
if "--near-only" not in own:
    assert "NEAR = (-2.0, 4.0)" in code
    code = code.replace("NEAR = (-2.0, 4.0)", "NEAR = (-7.0, 7.0)")
saved = sys.argv
sys.argv = [saved[0], "--", "--no-bake", "--no-probe", "--no-export"]
g = {"__file__": str(SRC), "__name__": "build_coach"}
exec(compile(code, str(SRC), "exec"), g)
sys.argv = saved
GROUPS, glass_objs, lamp_objs = g["GROUPS"], g["glass_objs"], g["lamp_objs"]
scene = bpy.context.scene


def log(*a):
    print(f"[export {time.time() - T0:6.1f}s]", *a, flush=True)


def activate(o):
    bpy.ops.object.select_all(action="DESELECT")
    o.select_set(True)
    bpy.context.view_layer.objects.active = o


# name, tidy, normals
objs = []
count = {}
for gname, lst in list(GROUPS.items()) + [("Glass", glass_objs), ("Lamps", lamp_objs)]:
    for o in lst:
        if max(o.dimensions) < 1e-4 or len(o.data.polygons) == 0:
            bpy.data.objects.remove(o)
            continue
        kind = o.name.split(".")[0].replace("-1", "far").replace("_1_", "_near_").replace("_True", "").replace("_False", "_lo")
        k = count.get(kind, 0)
        count[kind] = k + 1
        o.name = o.data.name = f"SM_{kind}_{k:02d}"
        o["group"] = gname
        objs.append(o)
log(len(objs), "objects")

for o in objs:
    if o["group"] in ("Glass", "Lamps"):
        continue
    me = o.data
    me.set_sharp_from_angle(angle=math.radians(50))
    bm = bmesh.new()
    bm.from_mesh(me)
    bmesh.ops.triangulate(bm, faces=bm.faces[:])
    bm.to_mesh(me)
    bm.free()
    activate(o)
    m = o.modifiers.new("wn", "WEIGHTED_NORMAL")
    m.keep_sharp = True
    m.weight = 60
    bpy.ops.object.modifier_apply(modifier=m.name)
log("normals done")

# ambient occlusion into vertex colours (cavity dirt mask for the Unreal materials)
if "--no-ao" not in own:
    try:
        scene.render.engine = "CYCLES"
        prefs = bpy.context.preferences.addons["cycles"].preferences
        for dev_type in ("OPTIX", "CUDA"):
            try:
                prefs.compute_device_type = dev_type
                prefs.get_devices()
                for d in prefs.devices:
                    d.use = d.type == dev_type
                scene.cycles.device = "GPU"
                break
            except Exception:
                scene.cycles.device = "CPU"
        scene.cycles.samples = opt("--ao-samples", 48)
        scene.cycles.use_denoising = False
        if scene.world is None:
            scene.world = bpy.data.worlds.new("w")
        scene.world.light_settings.distance = 0.25
        scene.render.bake.target = "VERTEX_COLORS"
        for o in objs:
            if o["group"] in ("Glass", "Lamps"):
                o.hide_render = True
        for i, o in enumerate(objs):
            if o["group"] in ("Glass", "Lamps"):
                continue
            me = o.data
            ca = me.color_attributes.new("Col", "BYTE_COLOR", "CORNER")
            me.color_attributes.active_color = ca
            me.color_attributes.render_color_index = me.color_attributes.find("Col")
            activate(o)
            bpy.ops.object.bake(type="AO")
            if i % 20 == 0:
                log("ao", i, o.name)
        log("ao baked")
    except Exception as e:                                    # the coach is still usable without it
        log("AO bake failed:", repr(e))

manifest = {"units": "m", "axes": "blender (x along the coach, -y = quartet side, z up)", "objects": {}}
for o in objs:
    bb = [o.matrix_world @ __import__("mathutils").Vector(c) for c in o.bound_box]
    lo = [min(v[i] for v in bb) for i in range(3)]
    hi = [max(v[i] for v in bb) for i in range(3)]
    o.data.calc_loop_triangles()
    manifest["objects"][o.name] = dict(group=o["group"], materials=[s.material.name for s in o.material_slots],
                                       center=[(a + b) / 2 for a, b in zip(lo, hi)], size=[b - a for a, b in zip(lo, hi)],
                                       triangles=len(o.data.loop_triangles), ao="Col" in o.data.color_attributes)
manifest["materials"] = {k: {kk: vv for kk, vv in d.items()} for k, d in g["MATS"].items()}
manifest["layout"] = dict(length=g["L"], half_width=g["HW"], wall_h=g["WALL_H"], apex=g["APEX"], pitch=g["PITCH"], sill=g["SILL"],
                          win_top=g["WIN_TOP"], win_w=g["WIN_W"], aisle=g["AISLE"], view=list(g["VIEW"]), bays=g["xs_bays"],
                          row_backs=g["row_backs"])
manifest["triangles"] = sum(v["triangles"] for v in manifest["objects"].values())

bpy.ops.object.select_all(action="DESELECT")
for o in objs:
    o.hide_render = False
    o.select_set(True)
bpy.context.view_layer.objects.active = objs[0]
bpy.ops.export_scene.fbx(filepath=str(OUT / "coach.fbx"), use_selection=True, object_types={"MESH"}, apply_unit_scale=True,
                         apply_scale_options="FBX_SCALE_ALL", mesh_smooth_type="OFF", use_mesh_modifiers=False,
                         use_tspace=False, colors_type="LINEAR", bake_anim=False, use_custom_props=False,
                         axis_forward="-Z", axis_up="Y")
(OUT / "coach_manifest.json").write_text(json.dumps(manifest, indent=1))
bpy.ops.wm.save_as_mainfile(filepath=str(OUT / "coach_unreal.blend"))
log("done:", len(objs), "meshes,", manifest["triangles"], "triangles ->", OUT / "coach.fbx")

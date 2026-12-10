"""QA renders of the garments (Workbench, object colours: shape / fit / wrinkles, fast) and Cycles look renders.
Imported by bl_cloth_build.py / bl_cloth_export.py, or:
    blender -b T:/unreal/metahuman/cloth/work/garments_sim.blend -P bl_cloth_qa.py -- <tag> <frame,frame,...> [--cycles]
"""
import bpy, os, sys, math
import numpy as np
from mathutils import Vector
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from bl_cloth_lib import *

QA = os.path.join(WORK, "qa")
COLORS = {"g_skirt": (0.20, 0.22, 0.30), "g_bodice": (0.28, 0.24, 0.24), "g_sleeve_l": (0.45, 0.42, 0.62), "g_sleeve_r": (0.45, 0.42, 0.62),
          "g_collar": (0.38, 0.30, 0.26), "g_cuff_l": (0.38, 0.30, 0.26), "g_cuff_r": (0.38, 0.30, 0.26), "g_buttons": (0.9, 0.85, 0.2),
          "g_tights": (0.30, 0.25, 0.22), "g_shoes": (0.08, 0.08, 0.08), BODY_NAME: (0.80, 0.62, 0.52),
          "g_jacket": (0.22, 0.22, 0.26), "g_jsleeve_l": (0.30, 0.30, 0.36), "g_jsleeve_r": (0.30, 0.30, 0.36), "g_trousers": (0.18, 0.20, 0.26),
          "g_lapels": (0.36, 0.30, 0.30), "g_shirt": (0.70, 0.70, 0.74), "g_scollar": (0.80, 0.80, 0.84), "g_scuff_l": (0.80, 0.80, 0.84), "g_scuff_r": (0.80, 0.80, 0.84), "g_tie": (0.5, 0.2, 0.2),
          INSTR_NAME: (0.55, 0.32, 0.15), BOW_NAME: (0.3, 0.2, 0.1)}


def _cam(name, loc, target, ortho=None, lens=50):
    cam = bpy.data.objects.get(name)
    if cam is None:
        cam = bpy.data.objects.new(name, bpy.data.cameras.new(name)); bpy.context.scene.collection.objects.link(cam)
    cam.location = Vector(loc)
    d = Vector(target) - Vector(loc)
    cam.rotation_euler = d.to_track_quat("-Z", "Y").to_euler()
    if ortho:
        cam.data.type = "ORTHO"; cam.data.ortho_scale = ortho
    else:
        cam.data.type = "PERSP"; cam.data.lens = lens
    cam.data.clip_start = 0.01
    return cam


def posed(bone):
    arm = bpy.data.objects[ARM_NAME]
    return np.array(arm.matrix_world @ arm.pose.bones[bone].head)


def setup(cycles=False, hide=(SRC_ARM_NAME + "_body", "qa_cam")):
    sc = bpy.context.scene
    for o in bpy.data.objects:
        if o.name in hide or o.name.startswith("c_"):
            o.hide_render = True
        if o.type == "MESH" and o.name in COLORS:
            o.color = (*COLORS[o.name], 1.0)
    if cycles:
        sc.render.engine = "CYCLES"
        try:
            prefs = bpy.context.preferences.addons["cycles"].preferences
            prefs.compute_device_type = "OPTIX"; prefs.get_devices()
            for d in prefs.devices: d.use = True
            sc.cycles.device = "GPU"
        except Exception:
            pass
        sc.cycles.samples = 64; sc.cycles.use_denoising = True
    else:
        sc.render.engine = "BLENDER_WORKBENCH"
        sh = sc.display.shading
        sh.light = "STUDIO"; sh.color_type = "OBJECT"; sh.show_cavity = True; sh.cavity_type = "BOTH"
        sh.show_shadows = True; sh.shadow_intensity = 0.35; sh.show_specular_highlight = True
        sc.display.render_aa = "8"
    sc.render.film_transparent = False
    sc.world = sc.world or bpy.data.worlds.new("w")
    sc.render.image_settings.file_format = "PNG"


def views():
    n1 = posed("neck_01"); pel = posed("pelvis"); hl = posed("hand_l"); hr = posed("hand_r"); ll = posed("lowerarm_l"); lr = posed("lowerarm_r")
    ch = posed("spine_05")
    if PLAYER != "cellist":                          # taller players: the cellist's framing, scaled about the seat
        k = 1.13; v = _views_cellist(n1, pel, hl, hr, ll, lr, ch)
        for nm in ("front", "q3l", "side_l", "side_r", "back", "top"):
            cv = v[nm][0]; cv["ortho"] *= k; cv["target"] = (cv["target"][0], cv["target"][1], cv["target"][2] * k)
        return v
    return _views_cellist(n1, pel, hl, hr, ll, lr, ch)


def _views_cellist(n1, pel, hl, hr, ll, lr, ch):
    return {
        "front": (dict(loc=(0, -2.5, 0.75), target=(0, -0.15, 0.62), ortho=1.45), (900, 1100)),
        "q3l": (dict(loc=(1.8, -1.8, 1.3), target=(0.05, -0.15, 0.6), ortho=1.45), (900, 1100)),
        "side_l": (dict(loc=(2.5, -0.2, 0.7), target=(0, -0.2, 0.62), ortho=1.45), (900, 1100)),
        "side_r": (dict(loc=(-2.5, -0.2, 0.7), target=(0, -0.2, 0.62), ortho=1.45), (900, 1100)),
        "back": (dict(loc=(0.3, 2.5, 1.1), target=(0, -0.1, 0.7), ortho=1.45), (900, 1100)),
        "top": (dict(loc=(0.0, -0.5, 2.8), target=(0, -0.15, 0.5), ortho=1.2), (1000, 1000)),
        "collar": (dict(loc=tuple(n1 + np.array([0.15, -0.8, 0.12])), target=tuple(n1 + np.array([0, -0.05, -0.06])), ortho=0.36), (900, 900)),
        "torso": (dict(loc=tuple(ch + np.array([-0.4, -1.4, 0.2])), target=tuple(ch + np.array([0, -0.05, -0.12])), ortho=0.75), (900, 900)),
        "cuff_l": (dict(loc=tuple(hl + np.array([0.6, -0.9, 0.3])), target=tuple(0.5 * (hl + ll)), ortho=0.42), (900, 900)),
        "cuff_r": (dict(loc=tuple(hr + np.array([-0.6, -0.9, 0.3])), target=tuple(0.5 * (hr + lr)), ortho=0.42), (900, 900)),
        "lap": (dict(loc=tuple(pel + np.array([-0.5, -1.1, 0.6])), target=tuple(pel + np.array([0, -0.2, -0.05])), ortho=0.8), (900, 900)),
    }


def render_set(tag, frames, with_cloth=True, cycles=False, only=None):
    sc = bpy.context.scene
    setup(cycles)
    out = []
    for f in frames:
        sc.frame_set(f)
        for name, (cv, res) in views().items():
            if only and name not in only:
                continue
            cam = _cam("qa_" + name, **cv)
            sc.camera = cam
            sc.render.resolution_x, sc.render.resolution_y = res
            p = os.path.join(QA, "%s_f%04d_%s.png" % (tag, f, name))
            sc.render.filepath = p
            bpy.ops.render.render(write_still=True)
            out.append(p)
    log("QA renders", len(out), "->", QA)
    return out


if __name__ == "__main__" and "--" in sys.argv:
    a = sys.argv[sys.argv.index("--") + 1:]
    only = None
    for x in a:
        if x.startswith("--only="): only = x.split("=", 1)[1].split(",")
    render_set(a[0], [int(x) for x in a[1].split(",")], cycles="--cycles" in a, only=only)

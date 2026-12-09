"""QA renders of the groom (and the hat) on the B head, Cycles, at the reference angles.

  blender -b --factory-startup -P bl_hair_render.py -- [--views y000,y030,y-30,y060,y090,y-90,y135,y180,p20] [--hat] [--both]
        [--out T:/unreal/metahuman/hair/qa] [--samples 96] [--res 1100] [--tag name] [--nohair]
Views: yNNN = head yaw (as head_yNNN.png), p20 = camera 20 degrees above (head_y000_p20.png), extra close-ups: part (hair_part.png),
bunback / bunside (hair_bun.png), hattop / hatside (hat_top.png / hat_side.png).
Output: <out>/render_<view>[_hat].png. --both renders every view without and with the hat in one session.
"""
import math, os, sys
import bpy
import numpy as np
from mathutils import Vector
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import bl_hair_scene as S

a = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
def opt(n, d):
    return a[a.index(n) + 1] if n in a else d
views = opt("--views", "y000,y030,y-30,y060,y090,y-90,y135,y180,p20").split(",")
out = opt("--out", f"{S.HAIR}/qa"); os.makedirs(out, exist_ok=True)
tag = opt("--tag", "")
resx = int(opt("--res", "1100"))
bpy.ops.wm.read_factory_settings(use_empty=True)
sc = bpy.context.scene
head, arm, J = S.load_head()
eye = (J["FACIAL_L_Eye"] + J["FACIAL_R_Eye"]) / 2
hair_all = hair_nohat = None
if "--nohair" not in a:
    mat = S.hair_material()
    hair_all = S.build_hair(groups=(0, 1, 2, 3), name="hair_all", mat=mat)       # without the hat: everything
    hair_nohat = S.build_hair(groups=(0, 1, 2), name="hair_hat", mat=mat)        # with the hat: group 3 hidden
hat = None
if "--hat" in a or "--both" in a:
    with bpy.data.libraries.load(f"{S.HAIR}/cellist_hat.blend") as (src, dst):
        dst.objects = [n for n in src.objects if n.startswith("cellist_hat")]
    hat = [o for o in dst.objects if o]
    for o in hat:
        sc.collection.objects.link(o)
S.studio(sc, eye, samples=int(opt("--samples", "96")), res=(resx, int(round(resx * 4 / 3))))
cam, pivot, centre, dist = S.ref_camera(sc, eye)
S.parent_to_pivot(pivot, (cam,))

def set_view(v):
    pivot.rotation_euler = (0, 0, 0)
    cam.data.lens = 85
    cam.location = (centre.x, centre.y - dist, centre.z); cam.rotation_euler = (math.pi / 2, 0, 0)
    def look(frm, at, lens=85):
        cam.location = frm; cam.data.lens = lens
        cam.rotation_euler = (Vector(at) - Vector(frm)).to_track_quat("-Z", "Y").to_euler()
    if v.startswith("y"):
        pivot.rotation_euler = (0, 0, math.radians(int(v[1:])))
    elif v == "p20":
        p = math.radians(20)
        look((centre.x, centre.y - dist * math.cos(p), centre.z + dist * math.sin(p)), centre)
    elif v == "part":                                   # hair_part.png: from above-front onto the part
        at = Vector((eye[0], eye[1] + 0.045, eye[2] + 0.075)); p = math.radians(52)
        look((at.x, at.y - 0.95 * math.cos(p), at.z + 0.95 * math.sin(p)), at, lens=110)
    elif v == "bunback":
        pivot.rotation_euler = (0, 0, math.radians(180)); at = Vector((centre.x, centre.y, eye[2] - 0.035))
        look((at.x, at.y - 0.9, at.z), at, lens=100)
    elif v == "bunside":
        pivot.rotation_euler = (0, 0, math.radians(90)); at = Vector((centre.x - 0.03, centre.y, eye[2] - 0.035))
        look((at.x, at.y - 0.9, at.z), at, lens=100)
    elif v == "hattop":
        at = Vector((eye[0], eye[1] + 0.06, eye[2] + 0.10)); p = math.radians(28)
        pivot.rotation_euler = (0, 0, math.radians(12))
        look((at.x, at.y - 0.8 * math.cos(p), at.z + 0.8 * math.sin(p)), at, lens=105)
    elif v == "hatside":
        pivot.rotation_euler = (0, 0, math.radians(90)); at = Vector((centre.x + 0.01, centre.y, eye[2] + 0.06))
        look((at.x, at.y - 0.9, at.z), at, lens=105)
    sc.render.resolution_x, sc.render.resolution_y = (resx, int(round(resx * 4 / 3)))
    if v in ("bunback", "bunside", "hattop", "hatside", "part"):
        sc.render.resolution_x, sc.render.resolution_y = (resx, resx if v == "part" else int(resx * 0.75))

modes = [False, True] if "--both" in a else [("--hat" in a)]
for with_hat in modes:
    if hat:
        for o in hat:
            o.hide_render = not with_hat
    if hair_all:
        hair_all.hide_render = with_hat; hair_nohat.hide_render = not with_hat
    for v in views:
        if with_hat is False and v in ("hattop", "hatside"):
            continue
        set_view(v)
        sc.render.filepath = f"{out}/render_{v}{'_hat' if with_hat else ''}{tag}.png"
        bpy.ops.render.render(write_still=True)
        print("rendered", sc.render.filepath, flush=True)

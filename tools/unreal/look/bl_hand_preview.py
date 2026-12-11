"""[look r3] Quick Cycles look-dev stills of the hand detail textures on the cellist's rest-pose body (no Unreal needed).

    blender -b T:/unreal/metahuman/cloth/work/garments.blend -P bl_hand_preview.py -- [--tex T:/unreal/musician/look/hands] [--out <png prefix>]
      [--spp 96 --res 960x540 --views back,palm,tips --off 1 (hand layer off: the before)]
Body albedo = <work>/skin/cellist_body_albedo.png x T_LK_Hand_BC (x2), white mix from T_LK_Hand_M.A, normal = T_LK_Hand_N (DirectX -> green
flipped), roughness 0.55 x M.R x 2, subsurface weight x M.B. The camera frames the left hand from hand_bones.json."""
import bpy, sys, os, json, math
import numpy as np
from mathutils import Vector, Matrix
A = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
def opt(k, d): return type(d)(A[A.index(k) + 1]) if k in A else d
TEX = opt("--tex", "T:/unreal/musician/look/hands"); OUT = opt("--out", f"{TEX}/pv/hand")
SPP = opt("--spp", 96); RES = opt("--res", "960x540"); VIEWS = opt("--views", "back,palm,tips").split(","); OFF = opt("--off", 0)
os.makedirs(os.path.dirname(OUT), exist_ok=True)
sc = bpy.context.scene
for o in list(bpy.data.objects):
    if o.type == "MESH" and o.name != "mh_cellist_body": o.hide_render = True
body = bpy.data.objects["mh_cellist_body"]
for md in body.modifiers: md.show_render = False; md.show_viewport = False      # rest pose
mat = bpy.data.materials.new("LK_HandPV"); mat.use_nodes = True; nt = mat.node_tree; N = nt.nodes; L = nt.links
for nd in list(N): N.remove(nd)
out = N.new("ShaderNodeOutputMaterial"); bs = N.new("ShaderNodeBsdfPrincipled")
L.new(bs.outputs[0], out.inputs[0])
uv = N.new("ShaderNodeUVMap"); uv.uv_map = body.data.uv_layers[0].name
fr = N.new("ShaderNodeVectorMath"); fr.operation = "FRACTION"; L.new(uv.outputs[0], fr.inputs[0])
def img(path, cs):
    t = N.new("ShaderNodeTexImage"); t.image = bpy.data.images.load(path); t.image.colorspace_settings.name = cs; t.interpolation = "Cubic"; return t
base = img("T:/unreal/metahuman/skin/cellist_body_albedo.png", "sRGB"); L.new(fr.outputs[0], base.inputs[0])
band = N.new("ShaderNodeMapping"); band.inputs["Location"].default_value = (0, -1, 0); band.inputs["Scale"].default_value = (1, 2, 1)
L.new(fr.outputs[0], band.inputs[0])
tbc = img(f"{TEX}/T_LK_Hand_BC.png", "Non-Color"); tn = img(f"{TEX}/T_LK_Hand_N.png", "Non-Color"); tm = img(f"{TEX}/T_LK_Hand_M.png", "Non-Color")
for t in (tbc, tn, tm): t.extension = "CLIP"; L.new(band.outputs[0], t.inputs[0])
inband = N.new("ShaderNodeMath"); inband.operation = "GREATER_THAN"; inband.inputs[1].default_value = 0.5
sep = N.new("ShaderNodeSeparateXYZ"); L.new(fr.outputs[0], sep.inputs[0]); L.new(sep.outputs[1], inband.inputs[0])
k = 0.0 if OFF else 1.0
def mix_neutral(sock, neutral):      # lerp(neutral, value, inband * k)
    mx = N.new("ShaderNodeMix"); mx.data_type = "RGBA"; mx.inputs["A"].default_value = neutral
    w = N.new("ShaderNodeMath"); w.operation = "MULTIPLY"; L.new(inband.outputs[0], w.inputs[0]); w.inputs[1].default_value = k
    L.new(w.outputs[0], mx.inputs["Factor"]); L.new(sock, mx.inputs["B"]); return mx.outputs["Result"]
mul2 = N.new("ShaderNodeVectorMath"); mul2.operation = "SCALE"; mul2.inputs["Scale"].default_value = 2.0
L.new(mix_neutral(tbc.outputs["Color"], (0.5, 0.5, 0.5, 1)), mul2.inputs[0])
alb = N.new("ShaderNodeVectorMath"); alb.operation = "MULTIPLY"; L.new(base.outputs["Color"], alb.inputs[0]); L.new(mul2.outputs[0], alb.inputs[1])
sepm = N.new("ShaderNodeSeparateColor"); L.new(mix_neutral(tm.outputs["Color"], (0.5, 1, 1, 1)), sepm.inputs[0])
wm = N.new("ShaderNodeMath"); wm.operation = "MULTIPLY"; L.new(tm.outputs["Alpha"], wm.inputs[0]); L.new(inband.outputs[0], wm.inputs[1])
wm2 = N.new("ShaderNodeMath"); wm2.operation = "MULTIPLY"; L.new(wm.outputs[0], wm2.inputs[0]); wm2.inputs[1].default_value = k
mxw = N.new("ShaderNodeMix"); mxw.data_type = "RGBA"; L.new(wm2.outputs[0], mxw.inputs["Factor"]); L.new(alb.outputs[0], mxw.inputs["A"])
mxw.inputs["B"].default_value = (0.72, 0.66, 0.58, 1)
cavm = N.new("ShaderNodeMath"); cavm.operation = "POWER"; L.new(sepm.outputs[1], cavm.inputs[0]); cavm.inputs[1].default_value = 0.5
albc = N.new("ShaderNodeVectorMath"); albc.operation = "SCALE"; L.new(mxw.outputs["Result"], albc.inputs[0]); L.new(cavm.outputs[0], albc.inputs["Scale"])
L.new(albc.outputs[0], bs.inputs["Base Color"])
ro = N.new("ShaderNodeMath"); ro.operation = "MULTIPLY"; L.new(sepm.outputs[0], ro.inputs[0]); ro.inputs[1].default_value = 2 * 0.55
L.new(ro.outputs[0], bs.inputs["Roughness"])
nailsp = N.new("ShaderNodeMath"); nailsp.operation = "MULTIPLY_ADD"; L.new(tbc.outputs["Alpha"], nailsp.inputs[0]); nailsp.inputs[1].default_value = 0.4 * k; nailsp.inputs[2].default_value = 0.5
L.new(nailsp.outputs[0], bs.inputs["Specular IOR Level"])
ss_ = N.new("ShaderNodeMath"); ss_.operation = "MULTIPLY"; L.new(sepm.outputs[2], ss_.inputs[0]); ss_.inputs[1].default_value = 1.0
L.new(ss_.outputs[0], bs.inputs["Subsurface Weight"])
bs.inputs["Subsurface Radius"].default_value = (1.0, 0.37, 0.18); bs.inputs["Subsurface Scale"].default_value = 0.006
# normal: DirectX -> OpenGL (flip G)
sn = N.new("ShaderNodeSeparateColor"); L.new(mix_neutral(tn.outputs["Color"], (0.5, 0.5, 1, 1)), sn.inputs[0])
inv = N.new("ShaderNodeMath"); inv.operation = "SUBTRACT"; inv.inputs[0].default_value = 1.0; L.new(sn.outputs[1], inv.inputs[1])
cn = N.new("ShaderNodeCombineColor"); L.new(sn.outputs[0], cn.inputs[0]); L.new(inv.outputs[0], cn.inputs[1]); L.new(sn.outputs[2], cn.inputs[2])
nm = N.new("ShaderNodeNormalMap"); nm.uv_map = uv.uv_map; L.new(cn.outputs[0], nm.inputs["Color"]); L.new(nm.outputs[0], bs.inputs["Normal"])
body.data.materials.clear(); body.data.materials.append(mat)
# lights / world
for o in list(bpy.data.objects):
    if o.type in ("LIGHT", "CAMERA"): bpy.data.objects.remove(o)
w = bpy.data.worlds.new("pv"); sc.world = w; w.use_nodes = True; w.node_tree.nodes["Background"].inputs[0].default_value = (0.32, 0.30, 0.27, 1); w.node_tree.nodes["Background"].inputs[1].default_value = 0.35
B = json.load(open(f"{TEX}/hand_bones.json"))
info = json.load(open(f"{TEX}/hand_tex.json"))["info"]["l"]
hc = (Vector(B["hand_l"]["head"]) + Vector(B["middle_01_l"]["head"]) * 2 + Vector(B["middle_03_l"]["head"])) / 4
fwd, acr, dor = Vector(info["fwd"]), Vector(info["across"]), Vector(info["dorsal"])
sun = bpy.data.lights.new("sun", "SUN"); sun.energy = 4.0; sun.angle = math.radians(2.5)
so = bpy.data.objects.new("sun", sun); sc.collection.objects.link(so)
cam = bpy.data.cameras.new("c"); cam.lens = 85; cam.dof.use_dof = False; cam.clip_start = 0.005
co = bpy.data.objects.new("c", cam); sc.collection.objects.link(co); sc.camera = co
sc.render.engine = "CYCLES"; sc.cycles.samples = SPP; sc.cycles.use_denoising = True
try:
    sc.cycles.device = "GPU"; bpy.context.preferences.addons["cycles"].preferences.compute_device_type = "OPTIX"
    bpy.context.preferences.addons["cycles"].preferences.get_devices()
    for d in bpy.context.preferences.addons["cycles"].preferences.devices: d.use = True
except Exception as e: print("gpu", e)
rx, ry = map(int, RES.split("x")); sc.render.resolution_x, sc.render.resolution_y = rx, ry
sc.view_settings.view_transform = "AgX"; sc.view_settings.look = "AgX - Base Contrast" if False else "None"
def look_at(obj, eye, tgt, up):
    obj.location = eye; d = (tgt - eye).normalized(); r = d.cross(up).normalized(); u = r.cross(d)
    obj.matrix_world = Matrix(((r.x, u.x, -d.x, eye.x), (r.y, u.y, -d.y, eye.y), (r.z, u.z, -d.z, eye.z), (0, 0, 0, 1)))
views = {"back": (hc + dor * 0.30 + acr * 0.04, hc, fwd, dor * 0.6 + acr * 0.5 - fwd * 0.4),
         "palm": (hc - dor * 0.30 - acr * 0.03, hc, fwd, -dor * 0.6 + acr * 0.4 - fwd * 0.4),
         "tips": (hc + fwd * 0.26 + dor * 0.14 + acr * 0.06, hc + fwd * 0.05, dor, dor * 0.6 + fwd * 0.6 + acr * 0.3)}
h2 = Vector(B["thumb_02_l"]["head"]); h3 = Vector(B["thumb_03_l"]["head"]); tax = (h3 - h2).normalized(); tt = h3 + tax * 0.012
d0 = (acr - tax * acr.dot(tax)).normalized(); d1 = tax.cross(d0)
for k, ang in enumerate((0, 90, 180, 270)):               # thumb tip from four sides; angle measured like hand_coords (0 = across)
    r = math.radians(ang); dv = d0 * math.cos(r) + d1 * math.sin(r)
    views[f"thumb{ang}"] = (tt + dv * 0.16 + tax * 0.03, tt, tax, dv)
for v in VIEWS:
    eye, tgt, up, ldir = views[v]
    look_at(co, eye, tgt, up)
    look_at(so, hc + ldir.normalized(), hc, fwd if abs(ldir.normalized().dot(fwd)) < 0.9 else acr)
    sc.render.filepath = f"{OUT}_{v}{'_off' if OFF else ''}.png"
    bpy.ops.render.render(write_still=True)
    print("PV", sc.render.filepath)

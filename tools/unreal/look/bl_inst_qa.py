"""[look-inst] low-res QA stills of an instrument blend: clear-coat varnish under a 2x2-pane window placed at each camera's mirror
direction (reflection continuity), or a natural wood view.

    blender -b <blend> -P bl_inst_qa.py -- <kind> <outdir> <tag> [--views q34,side,back,chin,fhole,wood] [--res 960x540] [--spp 48]
-> <outdir>/<tag>_<view>.png"""
import bpy, sys, math, os
from mathutils import Vector
A = sys.argv[sys.argv.index("--") + 1:]
KIND, OUTD, TAG = A[0], A[1], A[2]
def opt(k, d): return A[A.index(k) + 1] if k in A else d
VIEWS = opt("--views", "q34,side,back,chin,fhole,wood").split(",")
RX, RY = map(int, opt("--res", "960x540").split("x"))
SPP = int(opt("--spp", "48"))
S = {"violin": 1.0, "viola": 1.14, "cello": 2.1}[KIND]
os.makedirs(OUTD, exist_ok=True)
ob = next(o for o in bpy.data.objects if o.name.startswith("SM_"))
KC = KIND.capitalize()
sc = bpy.context.scene
sc.render.engine = "CYCLES"; sc.cycles.samples = SPP; sc.cycles.use_denoising = True
try:
    prefs = bpy.context.preferences.addons["cycles"].preferences
    prefs.compute_device_type = "OPTIX"; prefs.get_devices()
    for d in prefs.devices: d.use = True
    sc.cycles.device = "GPU"
except Exception as e:
    print("GPU?", e)
sc.render.resolution_x, sc.render.resolution_y = RX, RY
sc.view_settings.view_transform = "AgX"; sc.view_settings.look = "AgX - Base Contrast" if False else "None"
W = bpy.data.worlds.new("w"); sc.world = W; W.use_nodes = True
W.node_tree.nodes["Background"].inputs[0].default_value = (0.02, 0.022, 0.025, 1)
W.node_tree.nodes["Background"].inputs[1].default_value = 1.0

def mat(name, base, rough, coat=0.0, metal=0.0, emis=None):
    m = bpy.data.materials.new(name); m.use_nodes = True
    b = m.node_tree.nodes["Principled BSDF"]
    b.inputs["Base Color"].default_value = (*base, 1); b.inputs["Roughness"].default_value = rough
    b.inputs["Metallic"].default_value = metal
    if coat:
        b.inputs["Coat Weight"].default_value = coat; b.inputs["Coat Roughness"].default_value = 0.03
    if emis:
        b.inputs["Emission Color"].default_value = (1, 1, 1, 1); b.inputs["Emission Strength"].default_value = emis
    return m
ORIG = [m.name if m else '' for m in ob.data.materials]
ORIGM = list(ob.data.materials)
def setup_mats(wood_view):
    me = ob.data
    varn = mat("qa_varnish", (0.30, 0.09, 0.025), 0.45, coat=1.0)
    wood = mat("qa_wood", (0.42, 0.20, 0.07), 0.55, coat=0.3)
    ebony = mat("qa_ebony", (0.015, 0.012, 0.011), 0.35, coat=0.5)
    for i, m in enumerate(ORIGM):
        n = ORIG[i]
        if n.endswith("_Body"):
            # albedo luminance < 0.03 -> ebony (purfling, pegs), as the Unreal wood shader does
            nm = (wood if wood_view else varn).copy(); nt = nm.node_tree
            img = next((nd.image for nd in m.node_tree.nodes if nd.type == "TEX_IMAGE" and nd.image and nd.image.name == "Image_0"), None)
            if img:
                t = nt.nodes.new("ShaderNodeTexImage"); t.image = img; t.interpolation = "Closest"
                rgb2 = nt.nodes.new("ShaderNodeRGBToBW"); nt.links.new(t.outputs[0], rgb2.inputs[0])
                lt = nt.nodes.new("ShaderNodeMath"); lt.operation = "LESS_THAN"; lt.inputs[1].default_value = 0.03
                nt.links.new(rgb2.outputs[0], lt.inputs[0])
                mix = nt.nodes.new("ShaderNodeMix"); mix.data_type = "RGBA"
                nt.links.new(lt.outputs[0], mix.inputs["Factor"])
                mix.inputs["A"].default_value = nt.nodes["Principled BSDF"].inputs["Base Color"].default_value[:]
                mix.inputs["B"].default_value = (0.015, 0.012, 0.011, 1)
                nt.links.new(mix.outputs["Result"], nt.nodes["Principled BSDF"].inputs["Base Color"])
            me.materials[i] = nm
        elif n.endswith("_FHole"): me.materials[i] = mat("qa_hole", (0.004, 0.003, 0.002), 0.9)
        elif n.endswith("_ChinrestMetal") or "Tuner" in n or "Brass" in n: me.materials[i] = mat("qa_metal", (0.85, 0.85, 0.82), 0.15, metal=1)
        elif n.endswith("_Chinrest") or n == "M_Ebony" or "PegboxInner" in n: me.materials[i] = ebony
        elif "Bridge" in n: me.materials[i] = mat("qa_bridge", (0.6, 0.45, 0.28), 0.6)
        elif "Silk" in n or "Tailgut" in n: me.materials[i] = mat("qa_silk", (0.2, 0.25, 0.4), 0.6)
        else: me.materials[i] = mat("qa_str", (0.7, 0.7, 0.68), 0.25, metal=1)

C = Vector((0, ob.data.vertices[0].co.y * 0 + 0.17 * S + (0.30 if KIND == "cello" else 0), 0))
if KIND == "cello": C = Vector((0, 0.32 + 0.38, 0))
L = 0.62 * S
VIEW = {   # camera position relative to C (direction * distance), target offset, lens, reflecting surface normal
    "q34": (Vector((0.55, -0.75, 0.75)), Vector((0, 0, 0)), 50, Vector((0, 0, 1)), 1.0),
    "side": (Vector((1.0, -0.15, 0.18)), Vector((0, 0, 0)), 50, Vector((1, 0, 0)), 1.0),
    "back": (Vector((0.4, -0.6, -0.8)), Vector((0, 0, 0)), 50, Vector((0, 0, -1)), 1.0),
    "chin": (Vector((-0.5, -0.75, 0.55)), Vector((-0.04 * S, -0.13 * S, 0.01)), 85, Vector((0, 0, 1)), 0.45),
    "fhole": (Vector((0.35, -0.35, 0.9)), Vector((0.05 * S, -0.0 * S, 0.02 * S)), 100, Vector((0, 0, 1)), 0.4),
    "wood": (Vector((0.35, -0.55, 0.85)), Vector((0, 0.05 * S, 0)), 40, Vector((0, 0, 1)), 1.0),
    "neck": (Vector((0.8, 0.2, 0.5)), Vector((0, 0.19 * S, 0)), 60, Vector((1, 0, 0.3)), 0.6),
}
def look_at(o, tgt):
    d = (tgt - o.location).normalized(); o.rotation_euler = d.to_track_quat("-Z", "Y").to_euler()
def window(center, normal_to, size):
    objs = []
    w, h = size
    for i in (-1, 1):
        for j in (-1, 1):
            bpy.ops.mesh.primitive_plane_add(size=1)
            p = bpy.context.active_object; p.scale = (w * 0.46, h * 0.46, 1)
            p.location = center; look_at(p, normal_to); p.rotation_euler.rotate_axis("Z", 0)
            p.rotation_euler = (normal_to - center).normalized().to_track_quat("Z", "Y").to_euler()
            p.location = center + p.matrix_world.to_3x3() @ Vector((i * w * 0.25, j * h * 0.25, 0))
            p.data.materials.append(mat("qa_win", (1, 1, 1), 1, emis=30)); objs.append(p)
            p.visible_camera = False
    return objs
def render(view):
    d, toff, lens, nrm, zoom = VIEW[view]
    tgt = C + toff
    cam_d = bpy.data.cameras.new("c"); cam_d.lens = lens
    cam = bpy.data.objects.new("cam", cam_d); sc.collection.objects.link(cam)
    cam.location = tgt + d.normalized() * (L * 1.25 * zoom * (lens / 50)); look_at(cam, tgt); sc.camera = cam
    # window at the mirror direction of the view ray about the surface normal
    v = (tgt - cam.location).normalized(); n = nrm.normalized(); r = v - 2 * v.dot(n) * n
    objs = window(tgt + r * 1.2, tgt, (0.5, 0.36))
    # soft fill
    ld = bpy.data.lights.new("f", "AREA"); ld.energy = 25 if view != "wood" else 120; ld.size = 1.5
    lo = bpy.data.objects.new("f", ld); sc.collection.objects.link(lo); lo.location = tgt + Vector((-0.8, -0.6, 1.2)); look_at(lo, tgt)
    sc.render.filepath = f"{OUTD}/{TAG}_{view}.png"
    bpy.ops.render.render(write_still=True)
    for o in objs + [cam, lo]: bpy.data.objects.remove(o)
setup_mats(False)
for v in VIEWS:
    if v == "wood": continue
    if v == "chin" and KIND == "cello": continue
    render(v)
if "wood" in VIEWS:
    setup_mats(True); render("wood")

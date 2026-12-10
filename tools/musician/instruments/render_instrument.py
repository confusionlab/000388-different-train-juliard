"""Close-up renders of a built instrument (build_instrument.py output) for checking.

  blender -b <out>/<kind>_built.blend -P tools/musician/instruments/render_instrument.py -- --spec <kind>.json --out <dir>
          [--views nut,bridge,...] [--res 1200] [--cycles]

Cameras are given in the instrument frame (IF, spec.mesh_to_if) so the same views work for every instrument:
name: (target IF point, view direction IF (from the camera towards the target), ortho scale m, up vector IF).
"""
import bpy, json, math, os, sys
from mathutils import Vector, Matrix

own = sys.argv[sys.argv.index("--") + 1:]
opt = lambda k, d=None: own[own.index(k) + 1] if k in own else d
SPEC = json.load(open(opt("--spec"), encoding="utf-8"))
OUT = opt("--out"); os.makedirs(OUT, exist_ok=True)
RES = int(opt("--res", "1200"))
KIND = SPEC["kind"]
M2IF = Matrix([[SPEC["mesh_to_if"][c * 4 + r] for c in range(4)] for r in range(4)])
IF2M = M2IF.inverted()
R = IF2M.to_3x3()
S = SPEC["strings"]; L = S[1]["vibrating_length"]
sc = L / 0.69
nut = Vector(S[1]["nut"]) * 0.5 + Vector(S[2]["nut"]) * 0.5
tail = Vector(S[1]["tailpiece"]) * 0.5 + Vector(S[2]["tailpiece"]) * 0.5
peg = Vector(S[0]["peg"]) * 0.5 + Vector(S[3]["peg"]) * 0.5
mid = (S[0]["nut"][1] + S[0]["bridge"][1]) / 2
VIEWS = {
    "nut": (nut + Vector((0, -0.01 * sc, 0)), Vector((0.35, 0.55, -1)), 0.07 * sc, Vector((0, 1, 0))),
    "nut_side": (nut, Vector((-1, 0, -0.05)), 0.06 * sc, Vector((0, 0, 1))),
    "pegbox": (peg + Vector((0, -0.01 * sc, 0.01 * sc)), Vector((0.0, 0.25, -1)), 0.12 * sc, Vector((0, 1, 0))),
    "pegbox_in": (peg + Vector((0, 0.0, 0.0)), Vector((0.25, 0.6, -0.75)), 0.09 * sc, Vector((0, 1, 0))),
    "bridge": (Vector((0, 0.0, -0.035 * sc)), Vector((0.45, -0.55, -0.7)), 0.13 * sc, Vector((0, 0, 1))),
    "bridge_front": (Vector((0, 0.0, -0.04 * sc)), Vector((0, -1, -0.12)), 0.12 * sc, Vector((0, 0, 1))),
    "bridge_top": (Vector((0, 0.0, 0)), Vector((0.0, -0.35, -1)), 0.06 * sc, Vector((0, 1, 0))),
    "tail": (tail + Vector((0, 0.02 * sc, 0.0)), Vector((0.3, 0.4, -1)), 0.12 * sc, Vector((0, 1, 0))),
    "board": (Vector((0, mid, 0)), Vector((0.0, 0.0, -1)), 0.80 * sc, Vector((0, 1, 0))),
    "side": (Vector((0, 0.15 * sc, -0.1 * sc)), Vector((-1, 0, 0)), 1.25 * sc, Vector((0, 1, 0))),
    "front": (Vector((0, 0.1 * sc, -0.1 * sc)), Vector((0, 0, -1)), 1.35 * sc, Vector((0, 1, 0))),
    "q34": (Vector((0, 0.25 * sc, -0.08 * sc)), Vector((0.6, -0.5, -0.65)), 0.9 * sc, Vector((0, 1, 0))),
    # a cut through the strings 50 mm from the bridge (camera clip plane inside the strings)
    "xsec": (Vector((0, 0.05 * sc, 0)), Vector((0, -1, 0)), 0.05 * sc, Vector((0, 0, 1))),
    "xsec_C": (Vector(S[0]["bridge"]) * 0.93 + Vector(S[0]["nut"]) * 0.07, Vector((0, -1, 0)), 0.006, Vector((0, 0, 1))),
}
want = opt("--views", ",".join(VIEWS)).split(",")

sce = bpy.context.scene
if "--cycles" in own:
    sce.render.engine = "CYCLES"; sce.cycles.samples = 96; sce.cycles.device = "GPU"
else:
    sce.render.engine = "BLENDER_EEVEE"
w = bpy.data.worlds.new("w"); sce.world = w; w.use_nodes = True
w.node_tree.nodes["Background"].inputs[0].default_value = (0.75, 0.76, 0.78, 1); w.node_tree.nodes["Background"].inputs[1].default_value = 0.6
for rot, en in (((math.radians(40), 0, math.radians(-30)), 3.5), ((math.radians(-140), 0, math.radians(40)), 1.6), ((math.radians(75), 0, math.radians(130)), 1.6)):
    l = bpy.data.lights.new("s", "SUN"); l.energy = en; l.angle = math.radians(8)
    o = bpy.data.objects.new("s", l); o.rotation_euler = rot; sce.collection.objects.link(o)
cam = bpy.data.objects.new("cam", bpy.data.cameras.new("cam")); sce.collection.objects.link(cam); sce.camera = cam
cam.data.type = "ORTHO"
sce.view_settings.view_transform = "Standard"
sce.render.resolution_x = sce.render.resolution_y = RES
for name in want:
    tgt, d, scale, up = VIEWS[name]
    tm = IF2M @ tgt; dm = (R @ d).normalized(); upm = (R @ up).normalized()
    if name.startswith("xsec"):
        cam.location = tm - dm * 0.0004 * (1 if name == "xsec_C" else 3)
        cam.data.clip_start = 0.0002; cam.data.clip_end = 2
        cam.location = tm - dm * 0.5; cam.data.clip_start = 0.5; cam.data.clip_end = 3
    else:
        cam.location = tm - dm * 2.0; cam.data.clip_start = 0.01; cam.data.clip_end = 5
    zc = -dm; xc = upm.cross(zc).normalized(); yc = zc.cross(xc)
    cam.matrix_world = Matrix.Translation(cam.location) @ Matrix((xc, yc, zc)).transposed().to_4x4()
    cam.data.ortho_scale = scale
    sce.render.filepath = os.path.join(OUT, f"{KIND}_{name}.png")
    bpy.ops.render.render(write_still=True)
    print("rendered", sce.render.filepath, flush=True)

"""QA renders of a musician bake without Unreal: the MetaHuman body posed from the bake, the instrument and bow built from the
spec (real string geometry), stop targets (red) and the pads' contact points (green), close-ups of the left hand and the bow
hand and a wide shot. Workbench (seconds per image).

  blender -b -P tools/musician/bl_qa.py -- <bake_dir>/<player>_qa.json --frames 60,90,225 [--views lh_front,lh_side,lh_top,rh_front,wide]
          [--out <dir>] [--res 1100x850] [--head <head.fbx>] [--video a b step]

Frames are bake frame indices. Output: <out>/qa_<frame>_<view>.png (+ a contact sheet qa_sheet_<frame>.png if PIL exists).
"""
import json, math, os, sys
import bpy
import numpy as np
from mathutils import Matrix, Vector, Quaternion

own = sys.argv[sys.argv.index("--") + 1:]
QA = own[0]
def opt(k, d=None):
    return own[own.index(k) + 1] if k in own else d
FR = [int(x) for x in opt("--frames", "0").split(",")]
VIEWS = opt("--views", "lh_front,lh_side,lh_top,lh_under,rh_front,wide").split(",")
OUT = opt("--out", os.path.join(os.path.dirname(QA), "qa"))
RES = [int(x) for x in opt("--res", "1100x850").split("x")]
os.makedirs(OUT, exist_ok=True)
d = json.load(open(QA))
spec, bow = d["spec"], d["bow"]

bpy.ops.wm.read_factory_settings(use_empty=True)
sc = bpy.context.scene
bpy.ops.import_scene.fbx(filepath=d["fbx"], automatic_bone_orientation=False, ignore_leaf_bones=False)
arm = next(o for o in bpy.data.objects if o.type == "ARMATURE")
body = max((o for o in bpy.data.objects if o.type == "MESH"), key=lambda o: len(o.data.vertices))
for o in list(bpy.data.objects):
    if o.type == "MESH" and o is not body:
        bpy.data.objects.remove(o)
HEAD = opt("--head") or d["fbx"].replace("_mh_body.fbx", "_mh_head.fbx")
if HEAD != "none" and os.path.exists(HEAD):
    before = set(bpy.data.objects)
    bpy.ops.import_scene.fbx(filepath=HEAD, automatic_bone_orientation=False, ignore_leaf_bones=False)
    hn = [o for o in bpy.data.objects if o not in before]
    harm = next(o for o in hn if o.type == "ARMATURE")
    for pb in harm.pose.bones:
        if pb.name in arm.pose.bones:
            c = pb.constraints.new("COPY_TRANSFORMS"); c.target = arm; c.subtarget = pb.name
    for o in hn:
        if o.type == "MESH": o.color = (0.86, 0.66, 0.56, 1)
body.color = (0.86, 0.66, 0.56, 1)

def mat(name, rgb):
    m = bpy.data.materials.new(name); m.diffuse_color = (*rgb, 1); return m

# ------------------------------------------------------------------------------------------------ instrument from the spec
def lin(pts, y):
    a = sorted(pts, key=lambda p: p[0])
    if y <= a[0][0]: return a[0][1:]
    if y >= a[-1][0]: return a[-1][1:]
    for i in range(1, len(a)):
        if y <= a[i][0]:
            t = (y - a[i - 1][0]) / (a[i][0] - a[i - 1][0])
            return [u + (v - u) * t for u, v in zip(a[i - 1][1:], a[i][1:])]
fb = spec["fingerboard"]
def boardZ(x, y):
    zc = lin(fb["surface"], y)[0]; R = fb["radius_across"]
    return zc - (R - math.sqrt(max(R * R - x * x, 0)))
def halfW(y):
    t = min(max((fb["nut_y"] - y) / (fb["nut_y"] - fb["end_y"]), 0), 1)
    return (fb["width_nut"] + (fb["width_end"] - fb["width_nut"]) * t) / 2

def mesh_obj(name, verts, faces, color, parent=None):
    me = bpy.data.meshes.new(name); me.from_pydata(verts, [], faces); me.update()
    o = bpy.data.objects.new(name, me); sc.collection.objects.link(o)
    o.color = (*color, 1)
    if parent: o.parent = parent
    return o

def tube(name, pts, radii, color, parent, seg=10):
    verts, faces = [], []
    pts = [np.array(p, float) for p in pts]
    for i, p in enumerate(pts):
        t = pts[min(i + 1, len(pts) - 1)] - pts[max(i - 1, 0)]; t /= np.linalg.norm(t) + 1e-12
        a = np.cross(t, [0, 0, 1] if abs(t[2]) < 0.9 else [1, 0, 0]); a /= np.linalg.norm(a); b = np.cross(t, a)
        for k in range(seg):
            ang = 2 * math.pi * k / seg
            verts.append(tuple(p + radii[i] * (math.cos(ang) * a + math.sin(ang) * b)))
    for i in range(len(pts) - 1):
        for k in range(seg):
            faces.append((i * seg + k, i * seg + (k + 1) % seg, (i + 1) * seg + (k + 1) % seg, (i + 1) * seg + k))
    return mesh_obj(name, verts, faces, color, parent)

IF = bpy.data.objects.new("IF", None); sc.collection.objects.link(IF)
IF.rotation_mode = "QUATERNION"
# strings (render radius >= 0.45 mm so they read in close-ups)
for s in spec["strings"]:
    tube("str_" + s["name"], [s["tailpiece"], s["bridge"], s["nut"], s["peg"]], [max(s["radius"], 0.00045)] * 4, (0.85, 0.8, 0.6), IF, 8)
# fingerboard
ny, nx = 40, 12
verts, faces = [], []
ys = np.linspace(fb["end_y"], fb["nut_y"], ny)
for y in ys:
    w = halfW(y)
    for x in np.linspace(-w, w, nx):
        verts.append((x, y, boardZ(x, y)))
th = fb.get("thickness", 0.006)
for y in ys:
    w = halfW(y)
    for x in np.linspace(-w, w, nx):
        verts.append((x, y, boardZ(x, y) - th))
for j in range(ny - 1):
    for i in range(nx - 1):
        a = j * nx + i; faces.append((a, a + 1, a + nx + 1, a + nx))
        o = ny * nx; faces.append((o + a, o + a + nx, o + a + nx + 1, o + a + 1))
    faces.append((j * nx, (j + 1) * nx, ny * nx + (j + 1) * nx, ny * nx + j * nx))
    faces.append((j * nx + nx - 1, ny * nx + j * nx + nx - 1, ny * nx + (j + 1) * nx + nx - 1, (j + 1) * nx + nx - 1))
mesh_obj("fingerboard", verts, faces, (0.08, 0.07, 0.07), IF)
# neck: half-ellipses under the board from the heel to the nut
bp = spec["neck"]["back_profile"]
verts, faces = [], []
yn = np.linspace(min(p[0] for p in bp), fb["nut_y"] + 0.01, 24)
seg = 16
for y in yn:
    depth, width = lin(bp, y)
    zt = lin(fb["surface"], min(y, fb["nut_y"]))[0] - th
    a, b = width / 2, depth - th
    for k in range(seg + 1):
        ph = -math.pi / 2 + math.pi * k / seg
        verts.append((a * math.sin(ph), y, zt - b * math.cos(ph)))
for j in range(len(yn) - 1):
    for k in range(seg):
        a0 = j * (seg + 1) + k; faces.append((a0, a0 + 1, a0 + seg + 2, a0 + seg + 1))
mesh_obj("neck", verts, faces, (0.55, 0.3, 0.12), IF)
# body: top plate with arching, ribs, back
bd = spec["body"]; tp = bd.get("top_plate", {"z_at_bridge": -0.088, "slope": 0.139, "arch": 0.025})
out = bd.get("outline")
if out:
    ys = np.linspace(out[0][0], out[-1][0], 40)
    nxs = 14
    verts, faces = [], []
    for y in ys:
        w = max(lin(out, y)[0], 0.002)
        for x in np.linspace(-w, w, nxs):
            a = max(0.0, 1 - (x / w) ** 2)
            verts.append((x, y, tp["z_at_bridge"] + tp["slope"] * y + tp["arch"] * math.sqrt(a)))
    for y in ys:
        w = max(lin(out, y)[0], 0.002)
        for x in np.linspace(-w, w, nxs):
            a = max(0.0, 1 - (x / w) ** 2)
            verts.append((x, y, tp["z_at_bridge"] + tp["slope"] * y - bd.get("ribs", 0.12) - tp["arch"] * 0.8 * math.sqrt(a)))
    o = len(ys) * nxs
    for j in range(len(ys) - 1):
        for i in range(nxs - 1):
            a0 = j * nxs + i
            faces.append((a0, a0 + 1, a0 + nxs + 1, a0 + nxs)); faces.append((o + a0, o + a0 + nxs, o + a0 + nxs + 1, o + a0 + 1))
        faces.append((j * nxs, (j + 1) * nxs, o + (j + 1) * nxs, o + j * nxs))
        faces.append((j * nxs + nxs - 1, o + j * nxs + nxs - 1, o + (j + 1) * nxs + nxs - 1, (j + 1) * nxs + nxs - 1))
    mesh_obj("body", verts, faces, (0.6, 0.28, 0.1), IF)
# bridge
xs = [s["bridge"][0] for s in spec["strings"]]
zb = tp["z_at_bridge"] + tp["arch"] * 0.9
verts = []
for x, s in zip(xs, spec["strings"]):
    verts += [(x * 1.25, -0.002, s["bridge"][2] - 0.001), (x * 1.25, 0.002, s["bridge"][2] - 0.001)]
L0 = len(verts)
verts += [(xs[0] * 1.6, -0.003, zb), (xs[0] * 1.6, 0.003, zb), (xs[-1] * 1.6, -0.003, zb), (xs[-1] * 1.6, 0.003, zb)]
faces = [tuple(range(0, L0, 2)) + (L0 + 2, L0), tuple(range(1, L0, 2)) + (L0 + 3, L0 + 1)]
mesh_obj("bridge", verts, [tuple([0, 2, 4, 6, L0 + 2, L0])], (0.85, 0.75, 0.55), IF)
if bd.get("endpin"):
    tube("endpin", [bd["end_button"], bd["endpin"]], [0.004, 0.003], (0.6, 0.6, 0.62), IF, 8)

# bow
BF = bpy.data.objects.new("BF", None); sc.collection.objects.link(BF); BF.rotation_mode = "QUATERNION"
L, w = bow["hair_length"], bow["hair_width"]
mesh_obj("hair", [(0, -w / 2, 0), (L, -w / 2, 0), (L, w / 2, 0), (0, w / 2, 0), (0, -w / 2, 0.0006), (L, -w / 2, 0.0006), (L, w / 2, 0.0006), (0, w / 2, 0.0006)],
         [(0, 1, 2, 3), (4, 7, 6, 5), (0, 4, 5, 1), (2, 6, 7, 3)], (0.95, 0.95, 0.9), BF)
st = bow["stick"]
tube("stick", [(p[0], 0, p[1]) for p in st], [p[2] for p in st], (0.35, 0.18, 0.08), BF, 10)
fr = bow["frog"]
x0 = fr["back"][0] if "back" in fr else -fr.get("length", 0.045); x1 = fr["ferrule"][0] if "ferrule" in fr else 0.0
hw = fr.get("half_width", 0.008); zb = fr.get("bottom_z", 0.0)
def stick_bottom(x):
    p = min(st, key=lambda q: abs(q[0] - x)); return p[1] - p[2]
fh = stick_bottom(x1)
mesh_obj("frog", [(x0, -hw, zb), (x1, -hw, zb), (x1, hw, zb), (x0, hw, zb), (x0, -hw, stick_bottom(x0)), (x1, -hw, fh), (x1, hw, fh), (x0, hw, stick_bottom(x0))],
         [(0, 1, 2, 3), (4, 7, 6, 5), (0, 4, 5, 1), (1, 5, 6, 2), (2, 6, 7, 3), (3, 7, 4, 0)], (0.08, 0.08, 0.08), BF)

# the real built meshes (instrument agent's build), placed through mesh_to_if / mesh_to_bf; the spec-drawn stand-ins are hidden
REAL = opt("--real", "1") != "0"
def append_real(blend, objname, parent, m2f, color):
    if not os.path.exists(blend): return None
    with bpy.data.libraries.load(blend) as (src, dst):
        dst.objects = [n for n in src.objects if n == objname]
    o = dst.objects[0] if dst.objects else None
    if not o: return None
    sc.collection.objects.link(o)
    M = np.array(m2f, float).reshape(4, 4).T          # column-major
    o.parent = parent; o.matrix_parent_inverse = Matrix.Identity(4); o.matrix_basis = Matrix(M.tolist())
    o.color = (*color, 1)
    return o
if REAL:
    kind = spec["kind"]; K = kind.capitalize()
    oi = append_real(f"T:/unreal/musician/instrument/{kind}/{kind}_built.blend", f"SM_{K}", IF, spec["mesh_to_if"], (0.55, 0.27, 0.1))
    ob = append_real(f"T:/unreal/musician/instrument/{kind}_bow/{kind}_bow_built.blend", f"SM_{K}Bow", BF, bow["mesh_to_bf"], (0.4, 0.2, 0.08)) if bow.get("mesh_to_bf") else None
    if oi:
        for n in ("fingerboard", "neck", "body", "bridge", "endpin"):
            if n in bpy.data.objects: bpy.data.objects[n].hide_render = True
    if ob:
        for n in ("stick", "frog"):
            if n in bpy.data.objects: bpy.data.objects[n].hide_render = True
    # the endpin as the hold solved it (the mesh has its own 33 cm endpin)
    if d.get("hold") and d["hold"].get("endpin_tip_if"):
        tube("endpin_solved", [d["hold"]["endpin_button_if"], d["hold"]["endpin_tip_if"]], [0.0045, 0.0045], (0.2, 0.6, 1.0), IF, 8)

# markers
def sphere(name, r, color):
    bpy.ops.mesh.primitive_uv_sphere_add(radius=r, segments=12, ring_count=8)
    o = bpy.context.active_object; o.name = name; o.color = (*color, 1); return o
MK = [sphere(f"tg{k}", 0.0011, (1, 0.1, 0.1)) for k in range(5)] + [sphere(f"ct{k}", 0.0009, (0.1, 0.9, 0.2)) for k in range(5)]

def set_frame(i):
    B = d["blender"]
    for n, vals in B.items():
        pb = arm.pose.bones.get(n)
        if not pb: continue
        v = vals[i]
        pb.rotation_mode = "QUATERNION"
        pb.rotation_quaternion = Quaternion(v[:4]); pb.location = Vector(v[4:7])
    def place(o, a):
        R = np.array(a[:9]).reshape(3, 3).T                    # stored as columns
        M = np.eye(4); M[:3, :3] = R; M[:3, 3] = a[9:12]
        o.matrix_world = Matrix(M.tolist())
    place(IF, d["instrument"][i])
    if d.get("bowT"):
        place(BF, d["bowT"][i])
    else:
        BF.hide_render = True
    dbg = d["debug"][i] or {}
    for k in range(5):
        tg = (dbg.get("targets") or [None] * 5)[k] if dbg.get("targets") and k < len(dbg["targets"]) else None
        ct = (dbg.get("contacts") or [None] * 5)[k] if dbg.get("contacts") and k < len(dbg["contacts"]) else None
        MK[k].hide_render = tg is None; MK[5 + k].hide_render = ct is None
        if tg: MK[k].location = tg
        if ct: MK[5 + k].location = ct
    bpy.context.view_layer.update()
    return dbg

sc.render.engine = "BLENDER_WORKBENCH"
sc.display.shading.light = "STUDIO"; sc.display.shading.color_type = "OBJECT"
sc.display.shading.show_shadows = True; sc.display.shading.show_cavity = True
sc.render.resolution_x, sc.render.resolution_y = RES
cam = bpy.data.objects.new("cam", bpy.data.cameras.new("cam")); sc.collection.objects.link(cam); sc.camera = cam
cam.data.clip_start = 0.01

def look(eye, target, lens, up=None):
    eye, target = Vector(eye), Vector(target)
    cam.location = eye
    cam.rotation_mode = "QUATERNION"
    if up is None:
        cam.rotation_quaternion = (target - eye).to_track_quat("-Z", "Y")
    else:
        f = (target - eye).normalized(); u = Vector(up); r = f.cross(u).normalized(); u = r.cross(f)
        cam.rotation_quaternion = Matrix((r, u, -f)).transposed().to_quaternion()
    cam.data.lens = lens

def views(dbg):
    K = Vector(dbg.get("K") or arm.matrix_world @ arm.pose.bones["hand_l"].head)
    M = np.array(d["instrument"][cur][:9]).reshape(3, 3).T
    ex, ey, ez = (Vector(M[:, k].tolist()) for k in range(3))
    rh = dbg.get("gripR") or list(arm.matrix_world @ arm.pose.bones["hand_r"].head)
    rh = Vector(rh)
    G = {}
    HP = Vector(arm.matrix_world @ arm.pose.bones["head"].head)
    if d.get("bowT"):
        Mb = np.array(d["bowT"][cur][:9]).reshape(3, 3).T
        bx, by, bz = (Vector(Mb[:, k].tolist()) for k in range(3))
        fr = Vector(d["bowT"][cur][9:12]) + bx * 0.012
        G = {"grip_y": (fr + by * 0.22 + bz * 0.02, fr, 70), "grip_z": (fr + bz * 0.22 + by * 0.03, fr, 70), "grip_nz": (fr - bz * 0.22 + by * 0.03, fr, 70),
             "grip_x": (fr - bx * 0.25 + by * 0.04, fr, 70)}
    return {**G,
        # teacher's views with the neck vertical in the frame (up = up the strings)
        "t_front": (K + ez * 0.30 + ex * 0.05, K - ez * 0.03 - ex * 0.02, 55, ey),      # audience: fingers on the strings
        "t_treble": (K + ex * 0.30 + ez * 0.03, K - ex * 0.02, 55, ey),                  # treble side: the finger arches in profile
        "t_back": (K - ez * 0.30 + ex * 0.06, K - ez * 0.03, 55, ey, 0.22),              # behind the neck: the thumb (clipped through the body)
        "t_bass": (K - ex * 0.30 - ez * 0.04, K - ez * 0.02, 55, ey, 0.2),               # bass side (clipped): thumb and finger tips
        "t_player": (HP + Vector((0.03, -0.12, 0.10)), K, 50, Vector((0, 0, 1))),      # what the player sees
        "t_heel": (K - ez * 0.20 - ex * 0.16 - ey * 0.10, K - ez * 0.03 - ey * 0.06, 50, ey, 0.05),   # below the heel on the bass side: the thumb in high positions
        "lh_front": (K + ez * 0.32 + ex * 0.10 + ey * 0.02, K, 70),          # from the audience, a little to the treble side
        "lh_side": (K + ex * 0.33 + ez * 0.06, K, 70),                       # from the treble side (the player's left for the cello)
        "lh_top": (K + ey * 0.30 + ez * 0.10, K - ey * 0.02, 60),            # down the neck from the scroll
        "lh_under": (K + ex * 0.16 - ez * 0.22 + ey * 0.10, K - ez * 0.04, 60),   # from behind the neck on the treble side (thumb)
        "rh_front": (rh + Vector((0.05, -0.38, 0.05)), rh, 60),
        "rh_side": (rh + Vector((-0.38, -0.05, 0.08)), rh, 60),
        "wide": (Vector((0.6, -2.3, 1.0)), Vector((0.0, -0.3, 0.8)), 45),
        "front": (Vector((0.0, -2.2, 1.05)), Vector((0.0, -0.25, 0.85)), 50),
        "left": (Vector((2.2, -0.3, 1.0)), Vector((0.0, -0.25, 0.8)), 45),
        "right": (Vector((-2.2, -0.3, 1.0)), Vector((0.0, -0.25, 0.8)), 45),
        "head": (HP + Vector((0.12, -0.75, 0.05)), HP + Vector((0.05, -0.1, -0.05)), 45),
        # violin / viola hold close-ups around the head and the left shoulder (body frame of the rest pose: +x left, -y forward)
        "vh_front": (HP + Vector((0.10, -0.80, -0.10)), HP + Vector((0.08, -0.10, -0.12)), 50),
        "vh_left": (HP + Vector((0.80, -0.20, -0.05)), HP + Vector((0.06, -0.12, -0.12)), 50),
        "vh_top": (HP + Vector((0.15, -0.35, 0.65)), HP + Vector((0.10, -0.15, -0.10)), 50),
        "vh_right": (HP + Vector((-0.75, -0.45, 0.05)), HP + Vector((0.06, -0.15, -0.12)), 50),
        "top": (Vector((0.0, -0.45, 2.6)), Vector((0.0, -0.3, 0.7)), 40),
        "low": (Vector((0.15, -1.5, 0.5)), Vector((0.0, -0.3, 0.42)), 40),
    }

cur = 0
for f in FR:
    cur = f
    dbg = set_frame(f)
    V = views(dbg)
    for v in VIEWS:
        eye, tg, lens, *up = V[v]
        look(eye, tg, lens, up[0] if up else None)
        cam.data.clip_start = up[1] if len(up) > 1 else 0.01
        sc.render.filepath = os.path.join(OUT, f"qa_{f:04d}_{v}.png")
        bpy.ops.render.render(write_still=True)
    print("QA frame", f, flush=True)
try:
    from PIL import Image
    for f in FR:
        ims = [Image.open(os.path.join(OUT, f"qa_{f:04d}_{v}.png")) for v in VIEWS]
        cols = 3; rows = (len(ims) + cols - 1) // cols
        W, H = ims[0].size
        sheet = Image.new("RGB", (cols * W // 2, rows * H // 2), "white")
        for k, im in enumerate(ims):
            sheet.paste(im.resize((W // 2, H // 2)), ((k % cols) * W // 2, (k // cols) * H // 2))
        sheet.save(os.path.join(OUT, f"qa_sheet_{f:04d}.jpg"), quality=88)
except Exception as e:
    print("no sheet:", e)
print("QA DONE", OUT)

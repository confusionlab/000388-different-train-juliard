"""Body mask for the clothed MetaHuman (body UV layout of the retarget / built body, which are identical):
  R = hide (body under the opaque garments: torso under the bodice, pelvis / thighs under the skirt, feet inside the shoes) -> opacity mask
  G = sheer tights (legs below the waist; feathered)                                                                       -> nylon tint
Unreal's MetaHuman body is posed with corrective joints the Blender rig does not have, so it can bulge a few mm past the simulated
garments; hiding what the garments cover is the robust fix (ue_body_clothed.py), and the tights become a skin shader instead of a shell.

    [MH_PLAYER=<p>] blender -b T:/unreal/metahuman/anim/<p>_retarget.blend -P bl_body_mask.py [-- --res 2048]
-> <cloth dir>/tex/body_cloth_mask.png (suits: hide all but the hands) (+ qa/body_mask_preview.png)
"""
import bpy, sys, os, json
from mathutils import Vector
import numpy as np
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from bl_cloth_lib import *

A = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
RES = int(A[A.index("--res") + 1]) if "--res" in A else 2048
P = dict(skirt_hem=0.425, hem_margin=0.07, waist=0.93, arm_hide=0.35, tights_top=0.93, tights_feather=0.03)
body = bpy.data.objects[BODY_NAME]; arm = bpy.data.objects[ARM_NAME]
_gj = os.path.join(WORK, "work", "garments.json")
STYLE = json.load(open(_gj)).get("params", {}).get("style", "suit") if (PLAYER != "cellist" and os.path.exists(_gj)) else None
SUIT = STYLE == "suit"                      # suits (bl_suit_build.py): everything but the hands is covered (jacket sleeves + shirt cuffs to the wrist)
DRESS = STYLE == "dress"                    # dress: hide what the garments cover (run on garments.blend: rest pose at frame 0), tights on the legs
V = world_verts(body); me = body.data
names = [g.name for g in body.vertex_groups]
def desc(n):
    b = arm.data.bones[n]; return {n} | {c.name for c in b.children_recursive}
ARM = desc("upperarm_l") | desc("upperarm_r")
LEG = desc("thigh_l") | desc("thigh_r")
warm = np.zeros(len(V)); wleg = np.zeros(len(V))
for v in me.vertices:
    for g in v.groups:
        n = names[g.group]
        if n in ARM: warm[v.index] += g.weight
        if n in LEG: wleg[v.index] += g.weight
z = V[:, 2]
torso = (z > P["skirt_hem"] + P["hem_margin"]) & (warm < P["arm_hide"])
hide = torso.astype(float)
if SUIT:
    HAND = desc("hand_l") | desc("hand_r")
    whand = np.zeros(len(V))
    for v in me.vertices:
        for g in v.groups:
            if names[g.group] in HAND: whand[v.index] += g.weight
    hide = (whand < 0.35).astype(float)
hid_feet = os.path.join(WORK, "work", "shoes_hidden_body_vids.npy")
if os.path.exists(hid_feet):
    ids = np.load(hid_feet); hide[ids[ids < len(V)]] = 1.0
if DRESS:
    from mathutils.bvhtree import BVHTree
    bpy.context.scene.frame_set(0)
    GV, GF = [], []
    for nm in ("g_bodice", "g_dskirt", "g_jsleeve_l", "g_jsleeve_r", "g_lapels", "g_shoes"):
        o = bpy.data.objects.get(nm)
        if o is None: continue
        Vg = world_verts(o, True); Tg = tris_of(o.data); GF += (Tg + sum(len(x) for x in GV)).tolist(); GV.append(Vg)
    tree = BVHTree.FromPolygons([Vector(p) for p in np.concatenate(GV)], GF, all_triangles=True)
    Vp = world_verts(body, True)
    me.calc_normals_split() if hasattr(me, "calc_normals_split") else None
    Nb = np.array([v.normal[:] for v in me.vertices])
    cov = np.array([tree.ray_cast(Vector(Vp[i] + Nb[i] * 0.001), Vector(Nb[i]), 0.06)[0] is not None for i in range(len(Vp))], float)
    es = [[e.vertices[0], e.vertices[1]] for e in me.edges]
    tab, deg = neighbours(None, len(Vp), edges=es)
    covs = smooth_field(cov[:, None], tab, deg, 12, 0.5)[:, 0]          # erode: hide only well inside the covered area
    hide = ((cov > 0.5) & (covs > 0.85)).astype(float)
    P["tights_top"] = 1.0                   # sheer tights from the waist down (the skirt hides most of them)
legs = (warm < 0.2) & (z < P["tights_top"]) & (not SUIT)
tights = legs * smoothstep(P["tights_top"], P["tights_top"] - P["tights_feather"], z)
# rasterise per triangle in UV space (corner UVs -> seams handled), values interpolated
me.calc_loop_triangles()
uvl = np.empty(len(me.loops) * 2, np.float32); me.uv_layers[0].data.foreach_get("uv", uvl); uvl = uvl.reshape(-1, 2)
uvl = uvl - np.floor(uvl.min(0))            # the body UVs live in UDIM tile 1002 (u 1..2); Unreal samples them wrapped
tl = np.empty(len(me.loop_triangles) * 3, np.int32); me.loop_triangles.foreach_get("loops", tl); tl = tl.reshape(-1, 3)
tv = np.empty(len(me.loop_triangles) * 3, np.int32); me.loop_triangles.foreach_get("vertices", tv); tv = tv.reshape(-1, 3)
img = np.zeros((RES, RES, 3), np.float32); cov = np.zeros((RES, RES), bool)
vals = np.stack([hide, tights, np.zeros(len(V))], 1)
for t in range(len(tl)):
    q = uvl[tl[t]] * RES; q[:, 1] = RES - q[:, 1]            # image rows from the top
    x0, y0 = np.floor(q.min(0)).astype(int); x1, y1 = np.ceil(q.max(0)).astype(int)
    x0, y0 = max(x0, 0), max(y0, 0); x1, y1 = min(x1, RES - 1), min(y1, RES - 1)
    if x1 < x0 or y1 < y0: continue
    xs, ys = np.meshgrid(np.arange(x0, x1 + 1) + 0.5, np.arange(y0, y1 + 1) + 0.5)
    pts = np.stack([xs.ravel(), ys.ravel()], 1)
    a, b, c = q
    d = (b[1] - c[1]) * (a[0] - c[0]) + (c[0] - b[0]) * (a[1] - c[1])
    if abs(d) < 1e-12: continue
    l1 = ((b[1] - c[1]) * (pts[:, 0] - c[0]) + (c[0] - b[0]) * (pts[:, 1] - c[1])) / d
    l2 = ((c[1] - a[1]) * (pts[:, 0] - c[0]) + (a[0] - c[0]) * (pts[:, 1] - c[1])) / d
    l3 = 1 - l1 - l2
    m = (l1 >= -0.02) & (l2 >= -0.02) & (l3 >= -0.02)
    if not m.any(): continue
    w = np.stack([l1[m], l2[m], l3[m]], 1).clip(0, 1); w /= w.sum(1, keepdims=True)
    val = w @ vals[tv[t]]
    px = pts[m].astype(int)
    img[px[:, 1], px[:, 0]] = val; cov[px[:, 1], px[:, 0]] = True
# pad across UV seams (8 px) so mips do not bleed
for _ in range(8):
    nb = np.zeros_like(img); cnt = np.zeros(cov.shape)
    for dy, dx in ((1, 0), (-1, 0), (0, 1), (0, -1)):
        nb += np.roll(np.roll(img * cov[..., None], dy, 0), dx, 1); cnt += np.roll(np.roll(cov, dy, 0), dx, 1)
    grow = (~cov) & (cnt > 0)
    img[grow] = nb[grow] / cnt[grow][:, None]; cov |= grow
# hard hide edge (masked blend): threshold R at 0.5 after interpolation
img[..., 0] = (img[..., 0] > 0.5).astype(np.float32)
log("raster stats", float(img[..., 0].mean()), float(img[..., 1].mean()), int(cov.sum()))
np.save(os.path.join(WORK, "work", "body_cloth_mask.npy"), img)
os.makedirs(os.path.join(WORK, "tex"), exist_ok=True)
out = os.path.join(WORK, "tex", "body_cloth_mask.png")
def write_png(path, rgb):
    """8-bit RGB PNG (zlib), rows top to bottom"""
    import zlib, struct
    h, w, _ = rgb.shape
    raw = b''.join(bytes([0]) + rgb[y].tobytes() for y in range(h))
    def chunk(t, d): return struct.pack('>I', len(d)) + t + d + struct.pack('>I', zlib.crc32(t + d) & 0xffffffff)
    sig = bytes([137, 80, 78, 71, 13, 10, 26, 10])
    open(path, 'wb').write(sig + chunk(b'IHDR', struct.pack('>IIBBBBB', w, h, 8, 2, 0, 0, 0)) + chunk(b'IDAT', zlib.compress(raw, 6)) + chunk(b'IEND', b''))
write_png(out, (np.clip(img, 0, 1) * 255 + 0.5).astype(np.uint8))
log("MASK", out, "hide verts", int((hide > 0.5).sum()), "tights verts", int((tights > 0.5).sum()), "of", len(V))

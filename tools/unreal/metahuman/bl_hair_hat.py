"""The cellist's pillbox hat with the fabric rose, modelled procedurally on the B head (quads, UVs, real thickness).

  blender -b --factory-startup -P bl_hair_hat.py
In : tmp/hat_frame.json (placement from hair_gen.py: rim centre, axes), the B head (rim conform, clearance check)
Out: cellist_hat.blend, cellist_hat.fbx (object cellist_hat, world space = the head FBX's space, slots hat_felt / rose_fabric),
     tmp/hat.json (transform relative to the head joint, sizes, clearances)
Placement of the rose: on the crown towards the back and HER LEFT. The sheet's front view shows it on the image right (= her left),
the left-profile view (her left side towards the camera) shows it fully, near the rear edge; the right-profile view shows only its
top behind the hat (far side) and the back view puts it left of the centre (= her left). All four agree on back-left; they differ in
how far back (the profile views put it nearly over the rear edge, the front close-up more central): chosen about 3 cm behind and
2 cm left of the crown centre.
"""
import json, math, os, sys
import bpy, bmesh
import numpy as np
from mathutils import Vector, Matrix
from mathutils.bvhtree import BVHTree
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import bl_hair_scene as S
import hair_params as HP

bpy.ops.wm.read_factory_settings(use_empty=True)
sc = bpy.context.scene
fr = json.load(open(f"{S.TMP}/hat_frame.json"))
C = np.array(fr["centre"]); EX, EY, UP = np.array(fr["ex"]), np.array(fr["ey"]), np.array(fr["up"])
RX, RY, H = fr["rx"], fr["ry"], fr["height"]
head, arm, J = S.load_head(albedo=False)
HM = np.array(head.matrix_world)
hv = np.array([v.co for v in head.data.vertices]) @ HM[:3, :3].T + HM[:3, 3]
skin_polys = [tuple(p.vertices) for p in head.data.polygons if p.material_index == 0]
bvh = BVHTree.FromPolygons([Vector(v) for v in hv], skin_polys)

def to_world(p):                      # hat-local (x her left, y back, z up the hat) -> world
    p = np.asarray(p, float)
    return C + p[..., 0:1] * EX + p[..., 1:2] * EY + p[..., 2:3] * UP

def skin_z(x, y):
    """Hat-local z of the skin under the local point (x, y); None where the head is not below."""
    o = Vector(to_world(np.array([x, y, 0.06])))
    hit = bvh.ray_cast(o, Vector(-UP), 0.12)
    return None if hit[0] is None else float((np.array(hit[0]) - C) @ UP)

NS = 64
T_FELT = 0.0030
# outer profile: (radius as a fraction of the rim radius, height). Slightly flared bottom, rounded shoulder, a shallow rolled-edge
# groove and a gently domed crown (the references disagree between a plain pillbox and a rolled rim: this is the middle).
PROF = [(0.990, 0.0000), (1.000, 0.0022), (0.996, 0.0090), (0.980, 0.0180), (0.962, 0.0270), (0.944, 0.0345), (0.922, 0.0402),
        (0.892, 0.0440), (0.852, 0.0458), (0.815, 0.0457), (0.785, 0.0446), (0.760, 0.0438), (0.730, 0.0438), (0.675, 0.0444),
        (0.580, 0.0455), (0.460, 0.0465), (0.340, 0.0472)]
ZC = 0.0478
PROF = [(r, z * H / 0.046) for r, z in PROF]; ZC *= H / 0.046
SHOULDER = 8                           # ring index where the side strip's UVs end and the top disc begins
NG = NS // 4                           # cap grid

def ring_xy(rho, i):
    a = 2 * math.pi * i / NS
    return rho * RX * math.cos(a), rho * RY * math.sin(a)

# profile normals (pointing out of the felt) for the inner shell
pr = np.array([(r * (RX + RY) / 2, z) for r, z in PROF])
tg = np.gradient(pr, axis=0); tg /= np.linalg.norm(tg, axis=1, keepdims=True)
pn = np.stack([tg[:, 1], -tg[:, 0]], 1)                # outward normal in the (radius, z) plane
INNER = [((pr[k, 0] - pn[k, 0] * T_FELT) / ((RX + RY) / 2), pr[k, 1] - pn[k, 1] * T_FELT) for k in range(len(PROF))]
INNER[0] = (INNER[0][0], 0.0008); INNER[1] = (INNER[1][0], max(INNER[1][1], 0.0025))

# rim conform: the bottom of the hat follows the hair it presses on
gap = HP.HAT_HAIR_GAP
dz = np.zeros(NS); hitm = np.zeros(NS, bool)
for i in range(NS):
    zs = [skin_z(*ring_xy(rho, i)) for rho in (0.99, 0.95)]
    zs = [z for z in zs if z is not None]
    if zs:
        dz[i] = max(zs) + gap; hitm[i] = True
    else:
        dz[i] = -0.02
raw = np.clip(dz, -HP.HAT_RIM_DROP, 0.014)
# a real felt rim does not ripple: keep only a tilt + saddle shape (first two harmonics), lifted so that it never digs in by more than 1 mm
ang_ = 2 * np.pi * np.arange(NS) / NS
Bm = np.stack([np.ones(NS), np.cos(ang_), np.sin(ang_), np.cos(2 * ang_), np.sin(2 * ang_)], 1)
coef = np.linalg.lstsq(Bm, raw, rcond=None)[0]
sm = Bm @ coef
sm += max(0.0, float((raw - sm)[hitm].max()) - 0.001) if hitm.any() else 0.0
dz = sm
print("rim conform dz mm: min %.1f max %.1f, rim over hair on %d/%d samples" % (dz.min() * 1000, dz.max() * 1000, hitm.sum(), NS))
ZCONF = 0.030 * H / 0.046                              # the conform fades out up the side wall
def conf(i, z):
    w = max(0.0, 1 - z / ZCONF) ** 1.5
    return z + dz[i % NS] * w

bm = bmesh.new()
uvl = bm.loops.layers.uv.new("UVMap")
SCALE = 1 / 0.46
MAT_FELT, MAT_ROSE = 0, 1

def quad(vs, uvs, mat=MAT_FELT, flip=False):
    if flip:
        vs = vs[::-1]; uvs = uvs[::-1]
    try:
        f = bm.faces.new(vs)
    except ValueError:
        return None
    f.material_index = mat; f.smooth = True
    for l, uv in zip(f.loops, uvs):
        l[uvl].uv = uv
    return f

def shell(prof, zc, flip, uv_off):
    """Rings + cap of one shell (outer or inner). -> rings (list of vertex lists), cap boundary included."""
    rings = []
    for k, (rho, z) in enumerate(prof):
        rings.append([bm.verts.new(to_world(np.array([*ring_xy(rho, i), conf(i, z)]))) for i in range(NS)])
    arc = np.concatenate([[0], np.cumsum(np.linalg.norm(np.diff(np.array([(r * RX, z) for r, z in prof]), axis=0), axis=1))])
    circ = 2 * math.pi * (RX + RY) / 2
    for k in range(len(prof) - 1):
        for i in range(NS):
            j = (i + 1) % NS
            vs = [rings[k][i], rings[k][j], rings[k + 1][j], rings[k + 1][i]]
            if k < SHOULDER:
                uvs = [(uv_off[0] + 0.02 + i / NS * circ * SCALE, uv_off[1] + 0.02 + arc[k] * SCALE), (uv_off[0] + 0.02 + (i + 1) / NS * circ * SCALE, uv_off[1] + 0.02 + arc[k] * SCALE),
                       (uv_off[0] + 0.02 + (i + 1) / NS * circ * SCALE, uv_off[1] + 0.02 + arc[k + 1] * SCALE), (uv_off[0] + 0.02 + i / NS * circ * SCALE, uv_off[1] + 0.02 + arc[k + 1] * SCALE)]
            else:
                def duv(kk, ii):
                    x, y = ring_xy(prof[kk][0], ii)
                    return (uv_off[2] + x * SCALE, uv_off[3] + y * SCALE)
                uvs = [duv(k, i), duv(k, i + 1), duv(k + 1, i + 1), duv(k + 1, i)]
            quad(vs, uvs, flip=flip)
    # cap: concentric square-to-disc grid, boundary = the last ring
    rho0, z0 = prof[-1]
    grid = {}
    for ia in range(NG + 1):
        for ib in range(NG + 1):
            a_, b_ = ia / NG * 2 - 1, ib / NG * 2 - 1
            if abs(a_) < 1e-9 and abs(b_) < 1e-9:
                r, ph = 0.0, 0.0
            elif abs(a_) >= abs(b_):
                r, ph = a_, (math.pi / 4) * (b_ / a_)
            else:
                r, ph = b_, math.pi / 2 - (math.pi / 4) * (a_ / b_)
            if abs(abs(r) - 1) < 1e-9:                                  # boundary: reuse the ring's vertex
                ang = math.atan2(r * math.sin(ph), r * math.cos(ph)) % (2 * math.pi)
                grid[ia, ib] = (rings[-1][int(round(ang / (2 * math.pi / NS))) % NS], None)
            else:
                x, y = rho0 * RX * r * math.cos(ph), rho0 * RY * r * math.sin(ph)
                z = z0 + (zc - z0) * (1 - r * r)
                grid[ia, ib] = (bm.verts.new(to_world(np.array([x, y, z]))), None)
    def guv(v):
        q = (np.array(v.co) - C); x, y = q @ EX, q @ EY
        return (uv_off[2] + x * SCALE, uv_off[3] + y * SCALE)
    for ia in range(NG):
        for ib in range(NG):
            vs = [grid[ia, ib][0], grid[ia + 1, ib][0], grid[ia + 1, ib + 1][0], grid[ia, ib + 1][0]]
            quad(vs, [guv(v) for v in vs], flip=flip)
    return rings

outer = shell(PROF, ZC, False, (0.0, 0.0, 0.17, 0.44))
inner = shell(INNER, ZC - T_FELT, True, (0.0, 0.14, 0.50, 0.44))
# bottom rim (bevelled by the profile's first rings) + the soft inner rim that rests on the hair
for i in range(NS):
    j = (i + 1) % NS
    u0, u1 = 0.02 + i / NS * 0.94, 0.02 + (i + 1) / NS * 0.94
    quad([outer[0][i], inner[0][i], inner[0][j], outer[0][j]], [(u0, 0.275), (u0, 0.283), (u1, 0.283), (u1, 0.275)])
gask = [inner[0]]
GASK_IN = (0.005, 0.011, 0.018)
for g_i, inw in enumerate(GASK_IN):
    ring = []
    for i in range(NS):
        rho = INNER[0][0] - inw / ((RX + RY) / 2)
        x, y = ring_xy(rho, i)
        zrim = conf(i, 0.0)
        zs = skin_z(x, y)
        z = zrim + 0.0015 * (g_i + 1)
        if zs is not None:
            z = min(max(zs + 0.0012, zrim - 0.002), zrim + 0.004 + 0.9 * inw)
        ring.append(bm.verts.new(to_world(np.array([x, y, z]))))
    gask.append(ring)
for g_i in range(len(gask) - 1):
    for i in range(NS):
        j = (i + 1) % NS
        u0, u1 = 0.02 + i / NS * 0.94, 0.02 + (i + 1) / NS * 0.94
        v0, v1 = 0.285 + g_i * 0.012, 0.285 + (g_i + 1) * 0.012
        quad([gask[g_i][i], gask[g_i + 1][i], gask[g_i + 1][j], gask[g_i][j]], [(u0, v0), (u0, v1), (u1, v1), (u1, v0)])
n_hat_faces = len(bm.faces)

# ------------------------------------------------------------------------------------------------ rose
rng = np.random.default_rng(5)
ROSE_XY = np.array(HP.ROSE_XY)
def top_z(x, y):
    rho = math.hypot(x / RX, y / RY)
    return float(np.interp(rho, [p[0] for p in PROF[::-1]], [p[1] for p in PROF[::-1]])) if rho > PROF[-1][0] else PROF[-1][1] + (ZC - PROF[-1][1]) * (1 - (rho / PROF[-1][0]) ** 2)
rz = top_z(*ROSE_XY) - 0.0015
tilt = math.radians(HP.ROSE_TILT_DEG)
tdir = np.array([ROSE_XY[0], ROSE_XY[1], 0]); tdir /= np.linalg.norm(tdir)
raxis = np.array([0, 0, 1.0]) * math.cos(tilt) + tdir * math.sin(tilt)
rx_ = np.cross(np.array([0, 1.0, 0]), raxis); rx_ /= np.linalg.norm(rx_); ry_ = np.cross(raxis, rx_)
def rose_world(p):                     # rose-local (z = rose axis) -> world
    p = np.asarray(p, float)
    loc = np.array([ROSE_XY[0], ROSE_XY[1], rz]) + p[..., 0:1] * rx_ + p[..., 1:2] * ry_ + p[..., 2:3] * raxis
    return to_world(loc)

CELL_W, CELL_H, ROWS0 = 0.125, 0.078, 0.60
cell_i = [0]
def next_cell(wide=1):
    c = cell_i[0]; cell_i[0] += wide
    return (c % 8) * CELL_W, ROWS0 + (c // 8) * CELL_H

def sheet(P, thick, uv_size):
    """A thin fabric sheet with two faces and a rim from a (nu+1, nv+1, 3) grid of rose-local points."""
    nu, nv = P.shape[0] - 1, P.shape[1] - 1
    du = np.gradient(P, axis=0); dv = np.gradient(P, axis=1)
    N = np.cross(du, dv); N /= np.linalg.norm(N, axis=2, keepdims=True) + 1e-12
    top = [[bm.verts.new(rose_world(P[i, j] + N[i, j] * thick / 2)) for j in range(nv + 1)] for i in range(nu + 1)]
    bot = [[bm.verts.new(rose_world(P[i, j] - N[i, j] * thick / 2)) for j in range(nv + 1)] for i in range(nu + 1)]
    # individually unwrapped: the petal's own (u, v) grid, true proportions (arc lengths), one cell per side
    su = np.concatenate([[0], np.cumsum(np.linalg.norm(np.diff(P[:, nv // 2], axis=0), axis=1))])
    sv = np.concatenate([[0], np.cumsum(np.linalg.norm(np.diff(P[nu // 2, :], axis=0), axis=1))])
    wide = 2 if su[-1] * 2.4 > CELL_W * 0.95 else 1
    for side, grid, flip in ((0, top, False), (1, bot, True)):
        ox, oy = next_cell(wide)
        k = min(2.4, (CELL_W * wide - 0.008) / max(su[-1], 1e-6), (CELL_H - 0.008) / max(sv[-1], 1e-6))
        def uv(i, j):
            return (ox + 0.004 + su[i] * k, oy + 0.004 + sv[j] * k)
        for i in range(nu):
            for j in range(nv):
                quad([grid[i][j], grid[i + 1][j], grid[i + 1][j + 1], grid[i][j + 1]], [uv(i, j), uv(i + 1, j), uv(i + 1, j + 1), uv(i, j + 1)], MAT_ROSE, flip)
    # rim
    border = [(i, 0) for i in range(nu)] + [(nu, j) for j in range(nv)] + [(i, nv) for i in range(nu, 0, -1)] + [(0, j) for j in range(nv, 0, -1)]
    for a_, b_ in zip(border, border[1:] + border[:1]):
        quad([top[a_[0]][a_[1]], bot[a_[0]][a_[1]], bot[b_[0]][b_[1]], top[b_[0]][b_[1]]], [(0.99, 0.99)] * 4, MAT_ROSE)

def petal(alpha, r0, Lp, Wp, e0, e1, cup, curl, z0=0.0, nu=8, nv=8, ruffle=0.0):
    us = np.linspace(-1, 1, nu + 1); vs = np.linspace(0, 1, nv + 1)
    e = np.radians(e0 + (e1 - e0) * vs ** 1.3)
    dr = np.cos(e) * Lp / nv; dzz = np.sin(e) * Lp / nv
    rc = r0 + np.concatenate([[0], np.cumsum((dr[:-1] + dr[1:]) / 2)])
    zc = z0 + np.concatenate([[0], np.cumsum((dzz[:-1] + dzz[1:]) / 2)])
    hw = Wp * (0.30 + 0.70 * np.sin(np.pi * np.clip(0.06 + 0.80 * vs, 0, 1)) ** 0.75)
    P = np.zeros((nu + 1, nv + 1, 3))
    ph = rng.random() * 6.28
    for i, u in enumerate(us):
        beta = u * hw / np.maximum(rc, 0.006)
        wrap = np.stack([rc * np.cos(alpha + beta), rc * np.sin(alpha + beta), zc], 1)
        flat = np.stack([rc * math.cos(alpha) - u * hw * math.sin(alpha), rc * math.sin(alpha) + u * hw * math.cos(alpha), zc], 1)
        p = flat * (1 - cup) + wrap * cup
        # edges curl outwards and down a little, soft ruffle towards the tip
        outv = np.array([math.cos(alpha), math.sin(alpha), 0.0])
        p += outv * (curl * u * u * hw * 0.35)[:, None]
        p[:, 2] += -curl * u * u * hw * 0.5 * vs + ruffle * np.sin(2.5 * np.pi * u + ph) * vs ** 2
        P[i] = p
    return P

# bud: a rolled strip
nt_, nh_ = 56, 4
tt = np.linspace(0, 1, nt_ + 1)
ang = 2 * np.pi * 2.4 * tt
rad = 0.0018 + 0.0085 * tt ** 0.9
Pb = np.zeros((nt_ + 1, nh_ + 1, 3))
for j in range(nh_ + 1):
    f = j / nh_
    lean = 1 + 0.28 * f * (0.4 + 0.6 * tt)
    Pb[:, j] = np.stack([rad * lean * np.cos(ang), rad * lean * np.sin(ang), -0.002 + f * (0.021 - 0.004 * tt)], 1)
sheet(Pb, 0.0011, None)
for ring_i, (n, r0, Lp, Wp, e0, e1, cup, curl, z0) in enumerate((
        (3, 0.0060, 0.0230, 0.0140, 84, 62, 0.95, 0.10, 0.000),
        (4, 0.0085, 0.0255, 0.0185, 70, 26, 0.80, 0.22, 0.000),
        (5, 0.0100, 0.0270, 0.0215, 44, 4, 0.55, 0.30, 0.0003),
        (5, 0.0120, 0.0240, 0.0200, 14, -6, 0.25, 0.15, 0.0008))):
    a0 = rng.random() * 6.28
    for k in range(n):
        al = a0 + 2 * np.pi * k / n + rng.normal(0, 0.06)
        sheet(petal(al, r0, Lp * rng.uniform(0.92, 1.08), Wp * rng.uniform(0.92, 1.08), e0 + rng.normal(0, 3), e1 + rng.normal(0, 4), cup, curl, z0,
                    ruffle=0.0004 if ring_i else 0.0), 0.0012, None)

me = bpy.data.meshes.new("cellist_hat")
bm.normal_update()
bmesh.ops.recalc_face_normals(bm, faces=bm.faces[:])
bm.to_mesh(me); bm.free()
ob = bpy.data.objects.new("cellist_hat", me); sc.collection.objects.link(ob)
def mk(name, col, rough, sheen):
    m = bpy.data.materials.new(name); m.use_nodes = True
    b = m.node_tree.nodes["Principled BSDF"]
    b.inputs["Base Color"].default_value = (*col, 1); b.inputs["Roughness"].default_value = rough
    b.inputs["Sheen Weight"].default_value = sheen; b.inputs["Sheen Roughness"].default_value = 0.5
    b.inputs["Specular IOR Level"].default_value = 0.12
    # fine fibre breakup for the QA render (procedural; replace with a real felt texture in Unreal)
    nt = m.node_tree
    tc = nt.nodes.new("ShaderNodeTexCoord"); nz = nt.nodes.new("ShaderNodeTexNoise"); bp = nt.nodes.new("ShaderNodeBump")
    nz.inputs["Scale"].default_value = 900.0; nz.inputs["Detail"].default_value = 6.0
    bp.inputs["Strength"].default_value = 0.6; bp.inputs["Distance"].default_value = 0.0006
    nt.links.new(tc.outputs["UV"], nz.inputs["Vector"]); nt.links.new(nz.outputs["Fac"], bp.inputs["Height"]); nt.links.new(bp.outputs["Normal"], b.inputs["Normal"])
    return m
me.materials.append(mk("hat_felt", (0.0065, 0.0065, 0.007), 1.0, 0.12))
me.materials.append(mk("rose_fabric", (0.006, 0.006, 0.0065), 0.95, 0.10))
# sanity: quads only, clearance of the head inside the hat
nq = sum(len(p.vertices) == 4 for p in me.polygons)
print("hat mesh: %d verts, %d faces (%d quads), hat part %d faces" % (len(me.vertices), len(me.polygons), nq, n_hat_faces))
inner_pts = [to_world(np.array([*ring_xy(r, i), z])) for (r, z) in INNER[2:] for i in range(0, NS, 2)] + [to_world(np.array([0, 0, ZC - T_FELT]))]
clr = []
for p in inner_pts:
    loc, nrm, idx, d = bvh.find_nearest(Vector(p))
    clr.append(d * (1 if (Vector(p) - loc).dot(nrm) > 0 else -1))
print("inner surface clearance over the scalp mm: min %.1f median %.1f" % (min(clr) * 1000, float(np.median(clr)) * 1000))
me.update()
# a light weighted-normal pass keeps the rounded edges crisp without extra geometry
wn = ob.modifiers.new("wn", "WEIGHTED_NORMAL"); wn.keep_sharp = False
bpy.context.view_layer.objects.active = ob; ob.select_set(True)
bpy.ops.object.modifier_apply(modifier="wn")

Mhat = np.eye(4); Mhat[:3, 0], Mhat[:3, 1], Mhat[:3, 2], Mhat[:3, 3] = EX, EY, UP, C
rel = np.linalg.inv(J["head_matrix"]) @ Mhat
info = {"hat_frame_world": Mhat.tolist(), "hat_frame_note": "columns: hat x (her left), hat y (back), hat up, origin = centre of the bottom rim plane; world metres, Blender space of the head FBX",
        "head_joint_world": J["head"].tolist(), "hat_origin_minus_head_joint_world_m": (C - J["head"]).tolist(),
        "head_bone_rest_matrix_world": J["head_matrix"].tolist(), "hat_frame_relative_to_head_bone": rel.tolist(),
        "tilt_forward_deg": HP.HAT_TILT_FWD_DEG, "tilt_side_deg": HP.HAT_TILT_SIDE_DEG,
        "rim_width_m": 2 * RX, "rim_depth_m": 2 * RY, "height_m": H, "felt_thickness_m": T_FELT,
        "rose_centre_hat_local_m": [float(ROSE_XY[0]), float(ROSE_XY[1]), rz], "rose_diameter_m": 0.066,
        "inner_clearance_mm_min": float(min(clr) * 1000), "rim_conform_mm": [float(dz.min() * 1000), float(dz.max() * 1000)],
        "faces": len(me.polygons), "quads": nq, "verts": len(me.vertices), "materials": ["hat_felt", "rose_fabric"]}
json.dump(info, open(f"{S.TMP}/hat.json", "w"), indent=1)
for o in list(bpy.data.objects):
    if o is not ob:
        bpy.data.objects.remove(o)
bpy.ops.wm.save_as_mainfile(filepath=f"{S.HAIR}/cellist_hat.blend")
bpy.ops.object.select_all(action="DESELECT"); ob.select_set(True)
bpy.ops.export_scene.fbx(filepath=f"{S.HAIR}/cellist_hat.fbx", use_selection=True, object_types={"MESH"}, mesh_smooth_type="FACE",
                         use_tspace=True, add_leaf_bones=False, bake_anim=False)
print("wrote", f"{S.HAIR}/cellist_hat.fbx")

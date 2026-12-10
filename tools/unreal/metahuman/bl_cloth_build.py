"""Garments of the MetaHuman cellist, modelled in the REST pose of the retarget rig, skinned, pinned and ready for the cloth sim.

    blender -b T:/unreal/metahuman/anim/cellist_retarget.blend -P bl_cloth_build.py [-- --norender]

Never saves over the retarget scene: writes T:/unreal/metahuman/cloth/work/garments.blend (+ garments.json, qa/build_*.png).
Garments (all world metres, Armature modifier on mh_cellist):
  g_skirt    pencil skirt: hull tube of the hip/leg slices (+ ease, pencil taper), waistband, back vent        [cloth]
  g_bodice   blouse body: offset shell of the skin (body + the face mesh's neck/shoulder part), concavities bridged,
             armholes on the arm/torso weight iso-line, tilted neckline, tucked bottom, blousing, placket strip  [cloth]
  g_sleeve_l/r  sheer dotted tulle sleeves: tubes along the arm from the armhole loop, shoulder puff, bishop fullness,
             gathered into the cuff                                                                             [cloth, self-collision]
  g_collar   point collar (stand + roll + fall marched over the bodice surface)                               [skinned]
  g_cuff_l/r cuffs + g_buttons                                                                                 [skinned]
  g_tights   sheer tights: skin shell +1 mm below the waist                                                    [skinned]
  g_shoes    block-heel pumps from shoes_tights.blend (bl_cloth_shoes.py)                                      [skinned, rigid]
Vertex groups for the sim: 'goal' (pin weights incl. cello / bench contact zones = 1), 'shrink' (sleeve fullness), 'objcoll'.
The rig's actions are shifted by T0 frames with a rest -> seated transition in front (sim frame = anim frame + T0).
"""
import bpy, bmesh, sys, os, json, math
import numpy as np
from mathutils import Vector
from mathutils.kdtree import KDTree
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from bl_cloth_lib import *

ARGS = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
NORENDER = "--norender" in ARGS
QA = os.path.join(WORK, "qa")
os.makedirs(QA, exist_ok=True); os.makedirs(os.path.join(WORK, "work"), exist_ok=True)

P = dict(
    skirt_top=0.920, skirt_band=0.888, skirt_hem=0.425, skirt_rows_dz=0.008, skirt_cols=152, skirt_vent=0.15,
    skirt_ease_band=0.0060, skirt_ease_hip=0.010, skirt_taper=0.07,
    bod_bottom=0.868, bod_tuck=0.926, bod_ease=0.0075, bod_ease_waist=0.016, bod_ease_tuck=0.0026, bod_ease_neck=0.0032,
    bod_blouse=0.011, bod_smooth=250, arm_iso=0.5, armhole_x=0.148, neck_z0=1.228, neck_k=0.55, neck_ax=0.068, neck_ay=0.066, neck_dy=-0.008, placket_hw=0.011,
    slv_cols=72, slv_dz=0.008, cuff_len=0.062, cuff_past=0.012, cuff_ease=0.0045,
    collar_cols=140, stand_back=0.027, stand_front=0.022, fall_back=0.040, fall_side=0.046, fall_point=0.074, point_rot=35.0,
    tights_off=0.0010, tights_top=0.885,
)
sc = bpy.context.scene
arm = bpy.data.objects["mh_cellist"]; body = bpy.data.objects["mh_cellist_body"]
src_arm = bpy.data.objects["cellist"]; cello = bpy.data.objects["cellist_instrument"]
AW = np.array(arm.matrix_world)
def bone_head(n): return (AW @ np.append(np.array(arm.data.bones[n].head_local), 1))[:3]
def bone_tail(n): return (AW @ np.append(np.array(arm.data.bones[n].tail_local), 1))[:3]
def desc(n):
    b = arm.data.bones[n]; return {n} | {c.name for c in b.children_recursive}

coll = bpy.data.collections.new("garments"); sc.collection.children.link(coll)
coll_c = bpy.data.collections.new("colliders"); sc.collection.children.link(coll_c)
REPORT = {"params": P}

# ================================================================== 1. skin surface = body + the face mesh's neck/shoulder part
log("skin surface")
BN = [g.name for g in body.vertex_groups]; BI = {n: i for i, n in enumerate(BN)}
Vb = world_verts(body); Fb = tris_of(body.data)
Wb = np.zeros((len(Vb), len(BN)), np.float32)
for v in body.data.vertices:
    for g in v.groups:
        Wb[v.index, g.group] = g.weight
uvb = body.data.uv_layers[0]
before = set(bpy.data.objects)
bpy.ops.import_scene.fbx(filepath=FACE_FBX, automatic_bone_orientation=False)
new = [o for o in bpy.data.objects if o not in before]
face = max((o for o in new if o.type == "MESH"), key=lambda o: len(o.data.vertices))
farm = next(o for o in new if o.type == "ARMATURE")
Vf = world_verts(face)
Ff_all = tris_of(face.data)
tri_mat = np.empty(len(face.data.loop_triangles), np.int32); face.data.loop_triangles.foreach_get("material_index", tri_mat)
keep_t = (tri_mat == 0) & (Vf[Ff_all][:, :, 2].max(1) < 1.335)
Ff = Ff_all[keep_t]
fv = np.unique(Ff)
# face groups -> body bones (FACIAL_* -> first ancestor that the body rig has)
fmap = {}
for g in face.vertex_groups:
    n = g.name; b = farm.data.bones.get(n)
    while n not in BI and b is not None and b.parent is not None:
        b = b.parent; n = b.name
    fmap[g.index] = BI.get(n, BI.get("neck_01"))
Wf = np.zeros((len(Vf), len(BN)), np.float32)
for i in fv:
    for g in face.data.vertices[i].groups:
        Wf[i, fmap[g.group]] += g.weight
s = Wf[fv].sum(1, keepdims=True); s[s == 0] = 1; Wf[fv] /= s
# weld onto the body's neck-hole vertices
kd = KDTree(len(Vb))
for i, p in enumerate(Vb): kd.insert(p, i)
kd.balance()
remap = np.full(len(Vf), -1)
nb = len(Vb); nxt = nb; welded = 0
extra = []
for i in fv:
    co, j, d = kd.find(Vf[i])
    if d < 3e-4:
        remap[i] = j; welded += 1
    else:
        remap[i] = nxt; nxt += 1; extra.append(i)
extra = np.array(extra)
VS = np.concatenate([Vb, Vf[extra]]); WS = np.concatenate([Wb, Wf[extra]])
FS = np.concatenate([Fb, remap[Ff]])
IS_FACE = np.r_[np.zeros(nb, bool), np.ones(len(extra), bool)]
# weld coincident vertices (the FBX body is split along its UV seams)
BODY_TRI_LOOPS = np.empty(len(body.data.loop_triangles) * 3, np.int32); body.data.loop_triangles.foreach_get("loops", BODY_TRI_LOOPS)
BODY_TRI_LOOPS = BODY_TRI_LOOPS.reshape(-1, 3)
key = np.round(VS / 5e-6).astype(np.int64)
_, first, inv = np.unique(key, axis=0, return_index=True, return_inverse=True)
inv = inv.ravel()
VS = VS[first]; WS = WS[first]; IS_FACE = IS_FACE[first]; FS = inv[FS]
okf = (FS[:, 0] != FS[:, 1]) & (FS[:, 1] != FS[:, 2]) & (FS[:, 0] != FS[:, 2])
log("weld: %d -> %d verts, degenerate tris %d" % (len(inv), len(VS), int((~okf).sum())))
# consistent outward orientation of the face part (compare with the radial direction from the spine axis)
def vnormals(V, F):
    fn = np.cross(V[F[:, 1]] - V[F[:, 0]], V[F[:, 2]] - V[F[:, 0]])
    N = np.zeros_like(V)
    for k in range(3): np.add.at(N, F[:, k], fn)
    return N / (np.linalg.norm(N, axis=1, keepdims=True) + 1e-12), fn
NS, fnS = vnormals(VS, FS)
ft = np.arange(len(Fb), len(FS))
cen = VS[FS[ft]].mean(1); axis_pt = np.c_[np.full(len(ft), bone_head("neck_01")[0]), np.full(len(ft), bone_head("neck_01")[1]), cen[:, 2]]
out_frac = ((fnS[ft] * (cen - axis_pt)).sum(1) > 0).mean()
if out_frac < 0.5:
    FS[ft] = FS[ft][:, ::-1]; NS, fnS = vnormals(VS, FS)
log("skin: body %d + face %d verts (welded %d), face outward %.2f" % (nb, len(extra), welded, max(out_frac, 1 - out_frac)))
TREE_S = bvh(VS, FS)
ARM_L = desc("upperarm_l"); ARM_R = desc("upperarm_r")
def wsum(W, names): return W[:, [BI[n] for n in names if n in BI]].sum(1)
WARM_L = wsum(WS, ARM_L); WARM_R = wsum(WS, ARM_R)
FINGERS = {n for n in BN if any(k in n for k in ("thumb", "index", "middle", "ring", "pinky"))}
for o in new: bpy.data.objects.remove(o, do_unlink=True)
REPORT["skin"] = dict(body=nb, face=int(len(extra)), welded=welded)


def transfer(Pts, exclude=(), tree=None, V=None, F=None, W=None):
    tree = tree or TREE_S; V = VS if V is None else V; F = FS if F is None else F; W = WS if W is None else W
    L, N, Fi, D = nearest(tree, Pts, 1.0)
    tri = F[Fi]; b = barycentric(L, V[tri[:, 0]], V[tri[:, 1]], V[tri[:, 2]])
    out = (W[tri] * b[:, :, None]).sum(1)
    if exclude:
        out[:, [BI[n] for n in exclude if n in BI]] = 0
    s = out.sum(1, keepdims=True); s[s == 0] = 1
    return out / s


def push_out(Pts, emin, tree=None, iters=1):
    tree = tree or TREE_S
    for _ in range(iters):
        L, N, Fi, D = nearest(tree, Pts, 0.2)
        sd = ((Pts - L) * N).sum(1)
        m = (sd < emin) & (Fi >= 0)
        Pts[m] += N[m] * (emin[m] - sd[m])[:, None] if np.ndim(emin) else N[m] * (emin - sd[m])[:, None]
    return Pts


# ================================================================== 2. skirt
log("skirt")
def slice_pts(z):
    T = VS[FS]; zt = T[:, :, 2]
    m = (zt.min(1) <= z) & (zt.max(1) >= z)
    wa = np.maximum(WARM_L, WARM_R)[FS[m]].max(1) < 0.5
    T = T[m][wa]
    pts = []
    for a, b in ((0, 1), (1, 2), (2, 0)):
        za, zb = T[:, a, 2], T[:, b, 2]
        c = (za - z) * (zb - z) < 0
        t = (z - za[c]) / (zb[c] - za[c])
        pts.append(T[c, a, :2] + (T[c, b, :2] - T[c, a, :2]) * t[:, None])
    return np.concatenate(pts)

def hull2d(Pts):
    Pts = np.unique(np.round(Pts, 5), axis=0)
    Pts = Pts[np.lexsort((Pts[:, 1], Pts[:, 0]))].tolist()
    def half(seq):
        h = []
        for p in seq:
            while len(h) >= 2 and (h[-1][0] - h[-2][0]) * (p[1] - h[-2][1]) - (h[-1][1] - h[-2][1]) * (p[0] - h[-2][0]) <= 0: h.pop()
            h.append(p)
        return h
    lo, up = half(Pts), half(Pts[::-1])
    return np.array(lo[:-1] + up[:-1])

K = 720
TH = -np.pi / 2 + 2 * np.pi * np.arange(K) / K          # 0 = front (-y), increasing towards +x (her left)
DIRS = np.stack([np.cos(TH), np.sin(TH)], 1)
def polar(H, c):
    A = H - c; B = np.roll(H, -1, 0) - c
    r = np.full(K, 0.0)
    for k in range(K):
        d = DIRS[k]
        e = B - A
        den = d[0] * (-e[:, 1]) - d[1] * (-e[:, 0])
        with np.errstate(divide="ignore", invalid="ignore"):
            t = (A[:, 0] * (-e[:, 1]) - A[:, 1] * (-e[:, 0])) / den
            u = (d[0] * A[:, 1] - d[1] * A[:, 0]) / den
        ok = (t > 0) & (u >= -1e-9) & (u <= 1 + 1e-9) & np.isfinite(t)
        r[k] = t[ok].max() if ok.any() else np.nan
    return r

zs = np.arange(P["skirt_top"], P["skirt_hem"] - 1e-6, -P["skirt_rows_dz"])
zs = np.r_[zs, P["skirt_hem"]] if zs[-1] - P["skirt_hem"] > 0.002 else zs
hip_c = slice_pts(0.74)
c0 = np.array([(bone_head("thigh_l")[0] + bone_head("thigh_r")[0]) / 2, (hip_c[:, 1].min() + hip_c[:, 1].max()) / 2])
R = np.array([polar(hull2d(slice_pts(z)), c0) for z in zs])
girth = [np.nan_to_num(r).sum() for r in R]
ihip = int(np.nanargmax([g if 0.62 < z < 0.85 else -1 for g, z in zip(girth, zs)]))
ease = np.where(zs >= P["skirt_band"], P["skirt_ease_band"],
                P["skirt_ease_band"] + (P["skirt_ease_hip"] - P["skirt_ease_band"]) * smoothstep(P["skirt_band"], zs[ihip], zs))
Rb = R + ease[:, None]
for i in range(ihip + 1, len(zs)):                   # pencil: below the hips the tube may only taper slowly
    Rb[i] = np.maximum(Rb[i], Rb[i - 1] - P["skirt_taper"] * (zs[i - 1] - zs[i]))
for _ in range(3):
    Rb = 0.25 * np.roll(Rb, 1, 1) + 0.5 * Rb + 0.25 * np.roll(Rb, -1, 1)
    Rv = Rb.copy(); Rv[1:-1] = 0.25 * Rb[:-2] + 0.5 * Rb[1:-1] + 0.25 * Rb[2:]; Rb = Rv
    Rb = np.maximum(Rb, R + 0.7 * ease[:, None])
Nc = P["skirt_cols"]; half = Nc // 2
rows = []; us = []
for i, z in enumerate(zs):
    Q = c0 + DIRS * Rb[i][:, None]
    Qc = np.vstack([Q, Q[:1]])
    seg = np.linalg.norm(np.diff(Qc, axis=0), axis=1); cum = np.r_[0, np.cumsum(seg)]
    tot = cum[-1]; back = cum[K // 2]
    tl = np.r_[np.linspace(0, back, half, endpoint=False), np.linspace(back, tot, Nc - half, endpoint=False)]
    x = np.interp(tl, cum, np.r_[Qc[:, 0]]); y = np.interp(tl, cum, np.r_[Qc[:, 1]])
    rows.append(np.c_[x, y, np.full(Nc, z)]); us.append(np.r_[tl, tot])
rows = np.array(rows); nr = len(zs)
iv = int(np.searchsorted(-zs, -(P["skirt_hem"] + P["skirt_vent"])))     # first row of the vent opening
V = rows.reshape(-1, 3).tolist(); uvv = []
vid = lambda i, j: i * Nc + (j % Nc)
dup = {}
for i in range(iv + 1, nr):
    dup[i] = len(V); V.append(rows[i, half].tolist())
F = []; CUV = []; FM = []
for i in range(nr - 1):
    for j in range(Nc):
        ids = [vid(i, j), vid(i, j + 1), vid(i + 1, j + 1), vid(i + 1, j)]
        if j == half:                                 # right of the back centre: the vent's other edge
            if i in dup: ids[0] = dup[i]
            if i + 1 in dup: ids[3] = dup[i + 1]
        F.append(ids)
        u0, u1 = us[i][j], us[i][j + 1]; u2, u3 = us[i + 1][j + 1], us[i + 1][j]
        CUV.append([(u0, zs[i]), (u1, zs[i]), (u2, zs[i + 1]), (u3, zs[i + 1])])
        FM.append(1 if zs[i + 1] >= P["skirt_band"] - 1e-6 else 0)
skirt = make_mesh_object("g_skirt", np.array(V), F, coll)
set_corner_uv(skirt, np.array(CUV).reshape(-1, 2))
skirt.data.polygons.foreach_set("material_index", FM)
REPORT["skirt"] = dict(verts=len(V), rows=nr, cols=Nc, hip_z=float(zs[ihip]), hem_circ=float(us[-1][-1]), hip_circ=float(us[ihip][-1]))
log("skirt verts", len(V), "hip z %.3f circ %.3f hem circ %.3f" % (zs[ihip], us[ihip][-1], us[-1][-1]))

# ================================================================== 3. bodice
log("bodice")
z = VS[:, 2]
reg = (z > 0.84) & (np.maximum(WARM_L, WARM_R) < 0.93) & (z < 1.335)
tm = reg[FS].all(1)
Fr = FS[tm]; vr = np.unique(Fr); loc = -np.ones(len(VS), int); loc[vr] = np.arange(len(vr))
Vr = VS[vr].copy(); Fr = loc[Fr]; Nr = NS[vr]
zr = Vr[:, 2]
e = np.full(len(vr), P["bod_ease"])
e = e + (P["bod_ease_waist"] - P["bod_ease"]) * smoothstep(1.04, 0.96, zr)
e = np.where(zr < P["bod_tuck"] + 0.006, P["bod_ease_tuck"] + (e - P["bod_ease_tuck"]) * smoothstep(P["bod_tuck"], P["bod_tuck"] + 0.006, zr), e)
neckw = smoothstep(1.17, 1.22, zr) * IS_FACE[vr]
e = e * (1 - neckw) + P["bod_ease_neck"] * neckw
Pb = Vr + Nr * e[:, None]
tab, deg = neighbours(Fr, len(vr))
for it in range(P["bod_smooth"]):
    Pb = smooth_field(Pb, tab, deg, 2, 0.5)
    Pb = push_out(Pb, 0.85 * e)
Pb = push_out(Pb, e)
bl = P["bod_blouse"] * smoothstep(P["bod_tuck"], P["bod_tuck"] + 0.010, zr) * (1 - smoothstep(0.945, 0.995, zr))
nh = Nr.copy(); nh[:, 2] *= 0.3; nh /= np.linalg.norm(nh, axis=1, keepdims=True) + 1e-9
Pb = Pb + nh * bl[:, None]
# scalar cuts on the triangle shell (numpy; new vertices shared per edge, near-cut vertices snapped -> no slivers)
def cut_mesh(V, F, sval, A):
    sval = np.asarray(sval, float).copy()
    es = np.concatenate([F[:, [0, 1]], F[:, [1, 2]], F[:, [2, 0]]])
    cross = (sval[es[:, 0]] < 0) != (sval[es[:, 1]] < 0)
    for a_, b_ in es[cross]:
        t = sval[a_] / (sval[a_] - sval[b_])
        if t < 0.3: sval[a_] = 0.0
        elif t > 0.7: sval[b_] = 0.0
    inside = sval <= 0
    Vn = list(V); An = list(A); ek = {}
    def ev(a_, b_):
        k = (min(a_, b_), max(a_, b_))
        if k not in ek:
            t = sval[a_] / (sval[a_] - sval[b_])
            ek[k] = len(Vn); Vn.append(V[a_] + t * (V[b_] - V[a_])); An.append(A[a_] + t * (A[b_] - A[a_]))
        return ek[k]
    out = []
    for tri in F:
        m = inside[tri]; c = int(m.sum())
        if c == 3: out.append(list(tri)); continue
        if c == 0: continue
        if c == 1:
            i = int(np.argmax(m)); p_, q_, r_ = tri[i], tri[(i + 1) % 3], tri[(i + 2) % 3]
            out.append([p_, ev(p_, q_), ev(p_, r_)])
        else:
            i = int(np.argmin(m)); p_, q_, r_ = tri[i], tri[(i + 1) % 3], tri[(i + 2) % 3]
            rp, pq = ev(r_, p_), ev(p_, q_)
            out.append([q_, r_, rp]); out.append([q_, rp, pq])
    out = np.array(out); Vn = np.array(Vn); An = np.array(An)
    used = np.unique(out); remap_ = -np.ones(len(Vn), int); remap_[used] = np.arange(len(used))
    return Vn[used], remap_[out], An[used]

Vc_, Fc_ = Pb.copy(), Fr.copy()
Ac_ = np.c_[WARM_L[vr], WARM_R[vr]]
Vc_, Fc_, Ac_ = cut_mesh(Vc_, Fc_, P["bod_bottom"] - Vc_[:, 2], Ac_)
def arm_scalar(V, w, sgn):
    # remove where the vertex is arm-weighted AND outside the armhole plane (shoulder tip -> armpit, tilted inwards at the bottom)
    n = np.array([sgn * 0.96, 0.0, -0.27]); n /= np.linalg.norm(n)
    b = ((V - np.array([sgn * P["armhole_x"], 0.0, 1.15])) @ n) * 25.0
    return np.minimum(w - P["arm_iso"], b)
Vc_, Fc_, Ac_ = cut_mesh(Vc_, Fc_, arm_scalar(Vc_, Ac_[:, 0], 1), Ac_)
Vc_, Fc_, Ac_ = cut_mesh(Vc_, Fc_, arm_scalar(Vc_, Ac_[:, 1], -1), Ac_)
ny0 = bone_head("neck_01")[1]
nx0 = bone_head("neck_01")[0]
def neck_scalar(V):
    above = V[:, 2] - (P["neck_z0"] + P["neck_k"] * (V[:, 1] - ny0))
    e = np.sqrt(((V[:, 0] - nx0) / P["neck_ax"]) ** 2 + ((V[:, 1] - (ny0 + P["neck_dy"])) / P["neck_ay"]) ** 2) - 1.0
    return np.maximum(np.minimum(above, -e * 0.06), above - 0.035)
Vc_, Fc_, Ac_ = cut_mesh(Vc_, Fc_, neck_scalar(Vc_), Ac_)
bm = bmesh.new()
bv = [bm.verts.new(p) for p in Vc_]
for f in Fc_:
    try: bm.faces.new([bv[k] for k in f])
    except ValueError: pass
bmesh.ops.remove_doubles(bm, verts=bm.verts[:], dist=2e-5)
bmesh.ops.dissolve_degenerate(bm, edges=bm.edges[:], dist=1e-5)
bm.verts.ensure_lookup_table()
# largest component
seen = set(); comps = []
for v in bm.verts:
    if v in seen: continue
    st = [v]; c = []; seen.add(v)
    while st:
        a = st.pop(); c.append(a)
        for e_ in a.link_edges:
            b = e_.other_vert(a)
            if b not in seen: seen.add(b); st.append(b)
    comps.append(c)
comps.sort(key=len)
for c in comps[:-1]:
    bmesh.ops.delete(bm, geom=c, context="VERTS")
# subdivide once (5 mm), re-smooth the interior, keep the cut edges
bmesh.ops.subdivide_edges(bm, edges=bm.edges[:], cuts=1, use_grid_fill=True)
# panel cuts: shoulder/side seam (plane y = y_seam), back centre (x = 0 on the back), placket edges (x = +-hw on the front)
Y_SEAM = -0.090
def plane_cut(co, no):
    bmesh.ops.bisect_plane(bm, geom=bm.verts[:] + bm.edges[:] + bm.faces[:], dist=1e-7, plane_co=co, plane_no=no, clear_outer=False, clear_inner=False)
plane_cut((0, Y_SEAM, 0), (0, 1, 0))
plane_cut((0, 0, 0), (1, 0, 0))
plane_cut((P["placket_hw"], 0, 0), (1, 0, 0)); plane_cut((-P["placket_hw"], 0, 0), (1, 0, 0))
bm.verts.ensure_lookup_table(); bm.faces.ensure_lookup_table()
bnd = {v for e_ in bm.edges if e_.is_boundary for v in e_.verts}
ids = {v: i for i, v in enumerate(bm.verts)}
Vb2 = np.array([v.co[:] for v in bm.verts])
Fb2 = [[ids[v] for v in f.verts] for f in bm.faces]
tab2, deg2 = neighbours(None, len(Vb2), edges=[[ids[e_.verts[0]], ids[e_.verts[1]]] for e_ in bm.edges])
fixed = np.array([v in bnd for v in bm.verts])
for it in range(4):
    Vb2 = smooth_field(Vb2, tab2, deg2, 1, 0.5, fixed=fixed)
    zz = Vb2[:, 2]
    emin = np.where(zz < P["bod_tuck"], P["bod_ease_tuck"], 0.8 * P["bod_ease"])
    Vb2 = push_out(Vb2, emin)
for v, p in zip(bm.verts, Vb2): v.co = Vector(p)
# seams + materials (0 = blouse, 1 = placket)
for e_ in bm.edges:
    a, b = e_.verts[0].co, e_.verts[1].co
    if abs(a.y - Y_SEAM) < 1e-6 and abs(b.y - Y_SEAM) < 1e-6: e_.seam = True
    if abs(a.x) < 1e-6 and abs(b.x) < 1e-6 and a.y > Y_SEAM and b.y > Y_SEAM: e_.seam = True
    if all(abs(abs(p.x) - P["placket_hw"]) < 1e-6 and p.y < Y_SEAM for p in (a, b)): e_.seam = True
for f in bm.faces:
    c = f.calc_center_median()
    if abs(c.x) < P["placket_hw"] and c.y < Y_SEAM and c.z > P["bod_tuck"]:
        f.material_index = 1
plk = {v for f in bm.faces if f.material_index == 1 for v in f.verts}
for v in plk:
    q = TREE_S.find_nearest(v.co, 0.1)
    if q[0] is not None: v.co += q[1] * 0.0007
me = bpy.data.meshes.new("g_bodice"); bm.to_mesh(me); bm.free()
bodice = bpy.data.objects.new("g_bodice", me); coll.objects.link(bodice)
# remove the helper attributes
# UV: conformal unwrap per panel, then metres + grain (v along world z) per island
bpy.context.view_layer.objects.active = bodice
for o in bpy.context.view_layer.objects: o.select_set(False)
bodice.select_set(True)
try:
    me.uv_layers.new(name="UVMap")
    bpy.ops.object.mode_set(mode="EDIT"); bpy.ops.mesh.select_all(action="SELECT")
    bpy.ops.uv.unwrap(method="CONFORMAL", margin=0.0)
    bpy.ops.object.mode_set(mode="OBJECT")
    uv_ok = True
except Exception as ex:
    log("unwrap failed", ex); uv_ok = False
REPORT["bodice"] = dict(verts=len(me.vertices), faces=len(me.polygons), uv_unwrap=uv_ok)
log("bodice verts", len(me.vertices))

def fix_islands_metres(ob):
    """scale each UV island to metres (area match) and rotate it so that +v follows world +z"""
    me = ob.data; lay = me.uv_layers.active
    uv = np.empty(len(me.loops) * 2, np.float32); lay.data.foreach_get("uv", uv); uv = uv.reshape(-1, 2).astype(float)
    lv = np.empty(len(me.loops), np.int32); me.loops.foreach_get("vertex_index", lv)
    co = np.array([v.co[:] for v in me.vertices])
    # islands = connected faces sharing a loop UV (same vertex, same uv)
    nf = len(me.polygons); start = np.empty(nf, np.int32); tot = np.empty(nf, np.int32)
    me.polygons.foreach_get("loop_start", start); me.polygons.foreach_get("loop_total", tot)
    parent = list(range(nf))
    def find(a):
        while parent[a] != a: parent[a] = parent[parent[a]]; a = parent[a]
        return a
    key = {}
    for f in range(nf):
        for l in range(start[f], start[f] + tot[f]):
            k = (lv[l], round(uv[l, 0], 6), round(uv[l, 1], 6))
            if k in key: parent[find(f)] = find(key[k])
            else: key[k] = f
    isl = np.array([find(f) for f in range(nf)])
    for r in np.unique(isl):
        fs = np.nonzero(isl == r)[0]
        L = np.concatenate([np.arange(start[f], start[f] + tot[f]) for f in fs])
        a3 = a2 = 0.0
        for f in fs:
            ls = np.arange(start[f], start[f] + tot[f])
            for t in range(1, tot[f] - 1):
                p0, p1, p2 = co[lv[ls[0]]], co[lv[ls[t]]], co[lv[ls[t + 1]]]
                q0, q1, q2 = uv[ls[0]], uv[ls[t]], uv[ls[t + 1]]
                a3 += np.linalg.norm(np.cross(p1 - p0, p2 - p0)) / 2
                a2 += abs((q1 - q0)[0] * (q2 - q0)[1] - (q1 - q0)[1] * (q2 - q0)[0]) / 2
        sc_ = math.sqrt(a3 / max(a2, 1e-12))
        U = uv[L] * sc_
        A = np.c_[U, np.ones(len(L))]; zc = co[lv[L], 2]
        g = np.linalg.lstsq(A, zc, rcond=None)[0][:2]
        ang = math.atan2(g[0], g[1])                 # rotate so that grad z -> +v
        c, s_ = math.cos(ang), math.sin(ang)
        Rm = np.array([[c, -s_], [s_, c]])
        uv[L] = U @ Rm.T
    lay.data.foreach_set("uv", uv.astype(np.float32).ravel())

if uv_ok:
    fix_islands_metres(bodice)
# placket UVs: u = x + hw (0..2hw m), v = z
lay = me.uv_layers.active
uvs = np.empty(len(me.loops) * 2, np.float32); lay.data.foreach_get("uv", uvs); uvs = uvs.reshape(-1, 2)
for p in me.polygons:
    if p.material_index == 1:
        for l in p.loop_indices:
            c = me.vertices[me.loops[l].vertex_index].co
            uvs[l] = (c.x + P["placket_hw"] + 5.0, c.z)          # +5: own UV region
lay.data.foreach_set("uv", uvs.ravel())

# ================================================================== loops of the bodice (armholes, neckline)
def boundary_loops(ob):
    bm = bmesh.new(); bm.from_mesh(ob.data)
    be = [e_ for e_ in bm.edges if e_.is_boundary]
    adj = {}
    for e_ in be:
        a, b = e_.verts[0].index, e_.verts[1].index
        adj.setdefault(a, []).append(b); adj.setdefault(b, []).append(a)
    co = {v.index: np.array(v.co[:]) for v in bm.verts}
    loops = []; used = set()
    for s0 in adj:
        if s0 in used: continue
        lp = [s0]; used.add(s0); prev = None; cur = s0
        while True:
            nx = [n for n in adj[cur] if n != prev and n not in used]
            if not nx: break
            prev, cur = cur, nx[0]; used.add(cur); lp.append(cur)
        loops.append(np.array([co[i] for i in lp]))
    bm.free()
    return loops

loops = boundary_loops(bodice)
loops.sort(key=lambda L: -len(L))
info = [(L.mean(0), len(L)) for L in loops]
arm_l_loop = max(loops[:6], key=lambda L: L.mean(0)[0])
arm_r_loop = min(loops[:6], key=lambda L: L.mean(0)[0])
neck_loop = max(loops[:6], key=lambda L: L.mean(0)[2])
log("loops", [(np.round(c, 3).tolist(), n) for c, n in info[:6]])
for nm_, L_ in (("arm_l", arm_l_loop), ("arm_r", arm_r_loop), ("neck", neck_loop)):
    log("loop", nm_, "x %.3f..%.3f  y %.3f..%.3f  z %.3f..%.3f" % (L_[:, 0].min(), L_[:, 0].max(), L_[:, 1].min(), L_[:, 1].max(), L_[:, 2].min(), L_[:, 2].max()))
assert len(loops) >= 4, "bodice must have 4 boundary loops (neck, bottom, 2 armholes)"


# ================================================================== 4. sleeves + cuffs
def frame_along(C):
    T = np.gradient(C, axis=0); T /= np.linalg.norm(T, axis=1, keepdims=True)
    N = np.zeros_like(C); B = np.zeros_like(C)
    n0 = np.array([0, -1.0, 0]); n0 -= T[0] * n0.dot(T[0]); N[0] = n0 / np.linalg.norm(n0)
    for i in range(1, len(C)):
        n = N[i - 1] - T[i] * N[i - 1].dot(T[i]); N[i] = n / np.linalg.norm(n)
    B = np.cross(T, N)
    return T, N, B

def arm_tree(side):
    w = WARM_L if side == "l" else WARM_R
    m = (w[FS] > 0.6).all(1)
    return bvh(VS, FS[m])

def ray_radius(tree, c, d, fallback):
    h = tree.ray_cast(Vector(c), Vector(d), 0.2)
    return h[3] if h[0] is not None else fallback

def resample_polyline(Pts, n):
    seg = np.linalg.norm(np.diff(Pts, axis=0), axis=1); cum = np.r_[0, np.cumsum(seg)]
    t = np.linspace(0, cum[-1], n)
    return np.stack([np.interp(t, cum, Pts[:, k]) for k in range(3)], 1), cum[-1]

def build_sleeve(side, loop):
    sgn = 1 if side == "l" else -1
    U, E, H = bone_head("upperarm_" + side), bone_head("lowerarm_" + side), bone_head("hand_" + side)
    fdir = (H - E) / np.linalg.norm(H - E)
    Ccuff = H - P["cuff_len"] * fdir                 # top of the cuff
    S = loop.mean(0)
    path = np.array([S, U + 0.04 * (E - U) / np.linalg.norm(E - U), E, Ccuff + 0.008 * fdir])
    dense, Ltot = resample_polyline(path, 400)
    # smooth the elbow corner (keep the ends)
    for _ in range(60):
        dense[1:-1] = 0.25 * dense[:-2] + 0.5 * dense[1:-1] + 0.25 * dense[2:]
    nring = int(round(Ltot / P["slv_dz"])) + 1
    C, Ltot = resample_polyline(dense, nring)
    T, N, B = frame_along(C)
    M = P["slv_cols"]; th = 2 * np.pi * np.arange(M) / M
    tree = arm_tree(side)
    s = np.linspace(0, 1, nring)
    # arm radius per ring / angle
    Rarm = np.full((nring, M), np.nan)
    for i in range(nring):
        for k in range(M):
            d = np.cos(th[k]) * N[i] + np.sin(th[k]) * B[i]
            Rarm[i, k] = ray_radius(tree, C[i], d, np.nan)
    # ring 0 = the armhole loop at the frame's angles
    rel = loop - C[0]; a = np.arctan2(rel @ B[0], rel @ N[0]) % (2 * np.pi)
    o = np.argsort(a); a = a[o]; lp = loop[o]
    a2 = np.r_[a - 2 * np.pi, a, a + 2 * np.pi]; lp2 = np.vstack([lp, lp, lp])
    ring0 = np.stack([np.interp(th, a2, lp2[:, k]) for k in range(3)], 1)
    r0 = np.linalg.norm(ring0 - C[0], axis=1)
    # fill missing radii: from below (towards the wrist) upwards, then ring-wise neighbours
    for i in range(nring - 1, -1, -1):
        row = Rarm[i]
        if np.isnan(row).all():
            Rarm[i] = Rarm[i + 1] if i + 1 < nring else 0.03
        else:
            idx = np.arange(M); okk = ~np.isnan(row)
            Rarm[i] = np.interp(idx, idx[okk], row[okk], period=M)
    for _ in range(2):
        Rarm = np.maximum(Rarm, 0.25 * np.roll(Rarm, 1, 1) + 0.5 * Rarm + 0.25 * np.roll(Rarm, -1, 1))
    puff = (0.010 + 0.011 * smoothstep(0.0, 0.10, s) * (1 - smoothstep(0.10, 0.32, s))
            + 0.024 * smoothstep(0.30, 0.82, s))
    puff = puff * (1 - smoothstep(0.90, 1.0, s)) + 0.0028 * smoothstep(0.90, 1.0, s)
    Rs = Rarm + puff[:, None]
    zig = np.where((np.arange(M) % 4) < 2, 0.0, 0.0045)
    Rs[-1] = Rarm[-1] + 0.0028 + zig
    Rs[-2] = Rarm[-2] + 0.006 + zig * 1.5
    V = np.zeros((nring, M, 3))
    sb = 0.10
    for i in range(nring):
        d = np.cos(th)[:, None] * N[i] + np.sin(th)[:, None] * B[i]
        tube = C[i] + d * Rs[i][:, None]
        if s[i] < sb:
            # near the armhole the tube radius is unknown: blend from the armhole loop to the tube ring at sb
            ib = int(np.searchsorted(s, sb))
            db = np.cos(th)[:, None] * N[ib] + np.sin(th)[:, None] * B[ib]
            rb_ = Rs[ib]
            tube = C[i] + d * (r0 + (rb_ - r0) * (s[i] / sb))[:, None]
            w = smoothstep(0, sb, s[i])
            V[i] = ring0 * (1 - w) + tube * w
        else:
            V[i] = tube
    V[0] = ring0
    # keep the tulle out of the skin everywhere (armpit side)
    flat = V.reshape(-1, 3)
    flat = push_out(flat, np.full(len(flat), 0.003))
    flat[:M] = ring0
    V = flat.reshape(nring, M, 3)
    F = []; CUV = []
    circ = [np.r_[0, np.cumsum(np.linalg.norm(np.diff(np.vstack([V[i], V[i][:1]]), axis=0), axis=1))] for i in range(nring)]
    # v = fabric length along the sleeve (mean 3D distance between consecutive rings; the centre line under-measures the blend zone at the
    # armhole, where the rings bunch up: the dots came out squeezed into dashes there)
    alen = np.r_[0, np.cumsum(np.linalg.norm(np.diff(V, axis=0), axis=2).mean(1))]
    CMED = float(np.median([c[-1] for c in circ]))
    for i in range(nring - 1):
        for k in range(M):
            k1 = (k + 1) % M
            F.append([i * M + k, i * M + k1, (i + 1) * M + k1, (i + 1) * M + k] if sgn > 0 else [i * M + k, (i + 1) * M + k, (i + 1) * M + k1, i * M + k1])
            # u: the SAME column positions on every ring (median circumference): per-ring arc length fans the columns out where the
            # circumference changes (puff, armhole, cuff gather) = strong UV shear (round dots became slanted dashes)
            uu = lambda ii, kk, wrap: CMED * (kk if not wrap else M) / M
            cu = [(uu(i, k, 0), -alen[i]), (uu(i, k1, k1 == 0), -alen[i]), (uu(i + 1, k1, k1 == 0), -alen[i + 1]), (uu(i + 1, k, 0), -alen[i + 1])]
            if sgn < 0: cu = [cu[0], cu[3], cu[2], cu[1]]
            CUV.append(cu)
    ob = make_mesh_object("g_sleeve_" + side, V.reshape(-1, 3), F, coll)
    set_corner_uv(ob, np.array(CUV).reshape(-1, 2))
    # groups: goal / shrink by ring
    ring = np.repeat(np.arange(nring), M); sv = s[ring]
    # round 3: 0.08 / 0.03 -> 0.12 / 0.20 (the string-arm sleeve slid up over the bent elbow and stayed bunched; bl_sleeve_goal.py)
    goal = np.where(ring <= 1, 1.0, np.where(ring == 2, 0.6, 0.12))
    goal = np.where((sv > 0.55) & (sv < 0.96), 0.20, goal)
    goal = np.where(ring >= nring - 2, 1.0, goal); goal = np.where(ring == nring - 3, 0.5, goal)
    set_group(ob, "goal", goal)
    set_group(ob, "shrink", smoothstep(0.45, 0.7, sv) * (1 - smoothstep(0.93, 0.98, sv)))
    # the cuff
    nc = 10; Mc = 48; thc = 2 * np.pi * np.arange(Mc) / Mc
    c_start = Ccuff - 0.006 * fdir; c_end = H + P["cuff_past"] * fdir
    Cc = np.linspace(c_start, c_end, nc)
    Nc_ = N[-1] - fdir * N[-1].dot(fdir); Nc_ /= np.linalg.norm(Nc_); Bc_ = np.cross(fdir, Nc_)
    Rc = np.zeros((nc, Mc))
    tree_full = arm_tree(side)
    hand_tree = bvh(VS, FS[(np.maximum(WARM_L, WARM_R)[FS] > 0.6).all(1)])
    for i in range(nc):
        for k in range(Mc):
            d = np.cos(thc[k]) * Nc_ + np.sin(thc[k]) * Bc_
            Rc[i, k] = ray_radius(hand_tree, Cc[i], d, np.nan)
    for i in range(nc):
        okk = ~np.isnan(Rc[i]); idx = np.arange(Mc)
        Rc[i] = np.interp(idx, idx[okk], Rc[i][okk], period=Mc) if okk.any() else 0.03
    Rc = np.repeat(Rc[:nc - 2].max(0)[None, :], nc, 0)                           # a cuff is a straight band
    for _ in range(4):
        Rc = np.maximum(Rc, 0.25 * np.roll(Rc, 1, 1) + 0.5 * Rc + 0.25 * np.roll(Rc, -1, 1))
    Rc = Rc + P["cuff_ease"]
    Vc = np.array([[Cc[i] + (np.cos(thc[k]) * Nc_ + np.sin(thc[k]) * Bc_) * Rc[i, k] for k in range(Mc)] for i in range(nc)])
    Vc = push_out(Vc.reshape(-1, 3), np.full(nc * Mc, 0.003)).reshape(nc, Mc, 3)
    Fc = []; CUVc = []
    lc = np.linalg.norm(c_end - c_start)
    for i in range(nc - 1):
        for k in range(Mc):
            k1 = (k + 1) % Mc
            Fc.append([i * Mc + k, i * Mc + k1, (i + 1) * Mc + k1, (i + 1) * Mc + k] if sgn > 0 else [i * Mc + k, (i + 1) * Mc + k, (i + 1) * Mc + k1, i * Mc + k1])
            cu = [(thc[k] * 0.035, i / (nc - 1) * lc), ((thc[k1] if k1 else 2 * np.pi) * 0.035, i / (nc - 1) * lc),
                  ((thc[k1] if k1 else 2 * np.pi) * 0.035, (i + 1) / (nc - 1) * lc), (thc[k] * 0.035, (i + 1) / (nc - 1) * lc)]
            if sgn < 0: cu = [cu[0], cu[3], cu[2], cu[1]]
            CUVc.append(cu)
    cuff = make_mesh_object("g_cuff_" + side, Vc.reshape(-1, 3), Fc, coll)
    set_corner_uv(cuff, np.array(CUVc).reshape(-1, 2))
    # button on the little-finger side, mid cuff
    pk = bone_head("pinky_metacarpal_" + side) - H; pk -= fdir * pk.dot(fdir); pk /= np.linalg.norm(pk)
    kk = int(np.argmax(np.cos(thc) * pk.dot(Nc_) + np.sin(thc) * pk.dot(Bc_)))
    bpos = Vc[nc // 2, kk]; bn = (bpos - Cc[nc // 2]); bn /= np.linalg.norm(bn)
    return ob, cuff, (bpos + bn * 0.0012, bn), dict(rings=nring, cols=M, length=float(Ltot), verts=nring * M)

sl_l, cuff_l, btn_l, inf_l = build_sleeve("l", arm_l_loop)
sl_r, cuff_r, btn_r, inf_r = build_sleeve("r", arm_r_loop)
REPORT["sleeves"] = dict(l=inf_l, r=inf_r)
log("sleeves", inf_l, inf_r)

# ================================================================== 5. collar
log("collar")
n1, n2 = bone_head("neck_01"), bone_head("neck_02")
ax = (n2 - n1) / np.linalg.norm(n2 - n1); ax = 0.6 * ax + 0.4 * np.array([0, 0, 1.0]); ax /= np.linalg.norm(ax)
cx, cy = n1[0], n1[1]
phi_l = np.arctan2(neck_loop[:, 0] - cx, -(neck_loop[:, 1] - cy)) % (2 * np.pi)
o = np.argsort(phi_l); phi_l = phi_l[o]; nl = neck_loop[o]
NCo = P["collar_cols"]; phis = np.linspace(0.025, 2 * np.pi - 0.025, NCo + 1)
p2 = np.r_[phi_l - 2 * np.pi, phi_l, phi_l + 2 * np.pi]; nl2 = np.vstack([nl, nl, nl])
base = np.stack([np.interp(phis, p2, nl2[:, k]) for k in range(3)], 1)
fr = np.minimum(phis, 2 * np.pi - phis) / np.pi            # 0 front .. 1 back
H_st = P["stand_front"] + (P["stand_back"] - P["stand_front"]) * smoothstep(0.1, 0.8, fr)
bod_V = np.array([v.co[:] for v in bodice.data.vertices]); bod_F = [list(p.vertices) for p in bodice.data.polygons]
bod_T = []
for f in bod_F:
    for t in range(1, len(f) - 1): bod_T.append([f[0], f[t], f[t + 1]])
TREE_B = bvh(bod_V, bod_T)
rows = []
KS = 6
for k in range(KS + 1):
    h = H_st * k / KS
    pts = base + ax * h[:, None]
    L, N, Fi, D = nearest(TREE_S, pts, 0.2)
    clr = 0.0060 - 0.0022 * k / KS
    sd = ((pts - L) * N).sum(1)
    pts = L + N * np.maximum(clr, np.minimum(sd, clr + 0.002))[:, None]
    rows.append(pts)
top = rows[-1]
L, Nn, Fi, D = nearest(TREE_S, top, 0.2)
nout = Nn - ax * (Nn @ ax)[:, None]; nout /= np.linalg.norm(nout, axis=1, keepdims=True)
rows.append(top + nout * 0.0016 + ax * 0.0013)
rows.append(top + nout * 0.0034 + ax * 0.0006)
F0 = top + nout * 0.0042
# fall outer edge: march over the bodice surface
def march(p, d, Ldist, off=0.0025, step=0.003):
    p = np.array(p, float); d = np.array(d, float); walked = 0.0
    while walked < Ldist:
        p = p + d * step; walked += step
        r = TREE_B.find_nearest(Vector(p), 0.1)
        if r[0] is None: break
        q, n = np.array(r[0]), np.array(r[1])
        if n @ (p - np.array([cx, cy, p[2]])) < 0: n = -n
        p = q + n * off
        d = d - n * (d @ n); d /= np.linalg.norm(d) + 1e-12
    return p
Lfall = P["fall_back"] + (P["fall_side"] - P["fall_back"]) * (1 - smoothstep(0.55, 0.95, fr))
front_w = 1 - smoothstep(0.02, 0.30, fr)
Lfall = Lfall + (P["fall_point"] - Lfall) * front_w
Eo = np.zeros_like(base)
for j in range(len(base)):
    rad = base[j] - np.array([cx, cy, base[j][2]]); rad[2] = 0; rad /= np.linalg.norm(rad)
    side = 1.0 if phis[j] < np.pi else -1.0       # her left for phi < pi
    lat = np.cross(np.array([0, 0, 1.0]), rad) * -side   # horizontal tangent, pointing away from the front centre
    ang = np.radians(P["point_rot"]) * front_w[j]
    d0 = rad * np.cos(ang) + lat * np.sin(ang) * -1
    d0 = d0 - np.array([0, 0, 0.35])
    Eo[j] = march(base[j], d0 / np.linalg.norm(d0), Lfall[j])
def smooth_cols(X, n, keep_ends=True):
    X = X.copy()
    for _ in range(n):
        Y = X.copy(); Y[1:-1] = 0.25 * X[:-2] + 0.5 * X[1:-1] + 0.25 * X[2:]
        X = Y
    return X
Eo = smooth_cols(Eo, 25)
for k in range(len(rows)):
    rows[k] = smooth_cols(rows[k], 3)
KF = 10
for k in range(1, KF + 1):
    t = k / KF
    ctrl = F0 + nout * 0.010 - ax * 0.006
    pts = (1 - t) ** 2 * F0 + 2 * (1 - t) * t * ctrl + t ** 2 * Eo
    # stay outside the bodice (>= 2.5 mm) and outside the stand
    L, N, Fi, D = nearest(TREE_B, pts, 0.1)
    rr = np.array([cx, cy, 0.0])
    sgnn = np.sign(((N) * (pts - np.c_[np.full(len(pts), cx), np.full(len(pts), cy), pts[:, 2]])).sum(1)); sgnn[sgnn == 0] = 1
    N = N * sgnn[:, None]
    sd = ((pts - L) * N).sum(1)
    m = sd < 0.0025
    pts[m] += N[m] * (0.0025 - sd[m])[:, None]
    pts = smooth_cols(pts, 4)
    rows.append(pts)
rows = np.array(rows)                               # (rows, cols, 3)
nrw, ncl = rows.shape[:2]
Fco = []; CUVco = []
arcl = np.r_[0, np.cumsum(np.linalg.norm(np.diff(base, axis=0), axis=1))]
rowd = np.r_[0, np.cumsum(np.linalg.norm(np.diff(rows[:, ncl // 2], axis=0), axis=1))]
for i in range(nrw - 1):
    for j in range(ncl - 1):
        Fco.append([i * ncl + j, (i + 1) * ncl + j, (i + 1) * ncl + j + 1, i * ncl + j + 1])
        CUVco.append([(arcl[j], rowd[i]), (arcl[j], rowd[i + 1]), (arcl[j + 1], rowd[i + 1]), (arcl[j + 1], rowd[i])])
collar = make_mesh_object("g_collar", rows.reshape(-1, 3), Fco, coll)
set_corner_uv(collar, np.array(CUVco).reshape(-1, 2))
# top button on the band front (left end), placket button holes are concealed
bt = 0.5 * (rows[KS // 2, 0] + rows[KS // 2, -1])
L, Nn_, _, _ = nearest(TREE_S, bt[None], 0.2)
btn_top = (bt + Nn_[0] * 0.0018, Nn_[0])
REPORT["collar"] = dict(rows=int(nrw), cols=int(ncl))

# ================================================================== 6. buttons
def button_mesh(c, n, r=0.0045, h=0.0022, seg=20):
    n = np.asarray(n) / np.linalg.norm(n)
    a = np.cross(n, [0, 0, 1.0]); a = a if np.linalg.norm(a) > 1e-3 else np.cross(n, [0, 1.0, 0]); a /= np.linalg.norm(a); b = np.cross(n, a)
    V = []; F = []
    for ring_r, hh in ((r, -h / 2), (r, h / 2), (r * 0.85, h / 2 + 0.0005), (0.0, h / 2 + 0.0002)):
        for k in range(seg):
            t = 2 * np.pi * k / seg
            V.append(c + n * hh + (a * np.cos(t) + b * np.sin(t)) * ring_r)
    for rr in range(3):
        for k in range(seg):
            k1 = (k + 1) % seg
            F.append([rr * seg + k, rr * seg + k1, (rr + 1) * seg + k1, (rr + 1) * seg + k])
    F.append(list(range(seg))[::-1])
    return V, F
BV = []; BF = []
for c, n in (btn_top, btn_l, btn_r):
    v, f = button_mesh(np.asarray(c), n)
    off = len(BV); BV += v; BF += [[i + off for i in ff] for ff in f]
buttons = make_mesh_object("g_buttons", np.array(BV), BF, coll)

# ================================================================== 7. tights
log("tights")
legs = (VS[:, 2] < P["tights_top"]) & (np.maximum(WARM_L, WARM_R) < 0.3) & ~IS_FACE
tm = legs[FS].all(1) & (np.arange(len(FS)) < len(Fb))
Ft = FS[tm]; vt = np.unique(Ft); lt = -np.ones(len(VS), int); lt[vt] = np.arange(len(vt))
tights = make_mesh_object("g_tights", VS[vt] + NS[vt] * P["tights_off"], lt[Ft], coll)
# body UVs for the tights (masks): corners of the original body loop triangles
tl_uv = np.empty(len(body.data.loops) * 2, np.float32); uvb.data.foreach_get("uv", tl_uv); tl_uv = tl_uv.reshape(-1, 2)
sel_t = np.nonzero(tm)[0]
cuv = tl_uv[BODY_TRI_LOOPS[sel_t]]                    # (ntri, 3, 2) in polygon corner order
set_corner_uv(tights, cuv.reshape(-1, 2))

# ================================================================== 8. shoes (bl_cloth_shoes.py)
shoes = None
if os.path.exists(SHOES_BLEND):
    with bpy.data.libraries.load(SHOES_BLEND, link=False) as (src, dst):
        dst.objects = [n for n in src.objects if n == "shoes"]
    for o in dst.objects:
        if o is None: continue
        coll.objects.link(o); shoes = o; o.name = "g_shoes"
        for m in o.modifiers:
            if m.type == "ARMATURE": m.object = arm
        o.parent = None
    for o in list(bpy.data.objects):
        if o.name.startswith("mh_cellist.") and o.type == "ARMATURE": bpy.data.objects.remove(o, do_unlink=True)

# ================================================================== 9. skinning
log("weights")
EXC_ARMS = ARM_L | ARM_R
def skin(ob, exclude=(), smooth=0, alpha=0.5):
    V = np.array([v.co[:] for v in ob.data.vertices])
    W = transfer(V, exclude)
    if smooth:
        F = [list(p.vertices) for p in ob.data.polygons]
        es = []
        for f in F:
            for k in range(len(f)): es.append([f[k], f[(k + 1) % len(f)]])
        tab, deg = neighbours(None, len(V), edges=es)
        cols = np.nonzero(W.sum(0) > 1e-6)[0]
        W2 = smooth_field(W[:, cols], tab, deg, smooth, alpha)
        W = np.zeros_like(W); W[:, cols] = W2
    set_weights(ob, W, BN)
    armature_mod(ob, arm)
    return W

# skirt: light smoothing above the hips (follows pelvis / buttocks, keeps the waistband on the waist), heavy towards the hem (bridges the legs)
Wl = skin(skirt, exclude=EXC_ARMS, smooth=0)          # exact body weights above the hips (no poke-through when seated)
for g in list(skirt.vertex_groups): skirt.vertex_groups.remove(g)
skirt.modifiers.remove(skirt.modifiers["Armature"])
Wh = skin(skirt, exclude=EXC_ARMS, smooth=80)
for g in list(skirt.vertex_groups): skirt.vertex_groups.remove(g)
skirt.modifiers.remove(skirt.modifiers["Armature"])
zsk = np.array([v.co.z for v in skirt.data.vertices])
mix = smoothstep(zs[ihip] + 0.03, zs[ihip] - 0.10, zsk)[:, None]          # 0 above the hips -> 1 below
set_weights(skirt, Wl * (1 - mix) + Wh * mix, BN); armature_mod(skirt, arm)
# bodice: smoothed weights on the chest / shoulders (soft fabric), exact body weights in the waist / tuck zone (tracks the seated abdomen)
EXC_B = (ARM_L | ARM_R) - {"upperarm_l", "upperarm_r"} - {n for n in BN if n.startswith("clavicle")}
Ws_ = skin(bodice, exclude=EXC_B, smooth=12)
for g in list(bodice.vertex_groups): bodice.vertex_groups.remove(g)
bodice.modifiers.remove(bodice.modifiers["Armature"])
We_ = skin(bodice, exclude=EXC_B, smooth=0)
for g in list(bodice.vertex_groups): bodice.vertex_groups.remove(g)
bodice.modifiers.remove(bodice.modifiers["Armature"])
zb_ = np.array([v.co.z for v in bodice.data.vertices])
mixb = smoothstep(1.00, 0.95, zb_)[:, None]                                 # 1 = exact below 0.95
set_weights(bodice, Ws_ * (1 - mixb) + We_ * mixb, BN); armature_mod(bodice, arm)
skin(sl_l, exclude=FINGERS | ARM_R, smooth=25)
skin(sl_r, exclude=FINGERS | ARM_L, smooth=25)
skin(cuff_l, exclude=FINGERS | ARM_R, smooth=120)
skin(cuff_r, exclude=FINGERS | ARM_L, smooth=120)
skin(collar, smooth=60)
skin(buttons, smooth=0)
# buttons: rigid with their host (collar / cuffs): copy the host's weights of the nearest vertex
def copy_weights_from(dst, srcs):
    Vd = np.array([v.co[:] for v in dst.data.vertices])
    for g in list(dst.vertex_groups): dst.vertex_groups.remove(g)
    best = None
    for s_ in srcs:
        Vs = np.array([v.co[:] for v in s_.data.vertices])
        Ws = np.zeros((len(Vs), len(BN)))
        gi = {g.index: BI[g.name] for g in s_.vertex_groups if g.name in BI}
        for v in s_.data.vertices:
            for g in v.groups:
                if g.group in gi: Ws[v.index, gi[g.group]] = g.weight
        kd_ = KDTree(len(Vs))
        for i, p in enumerate(Vs): kd_.insert(p, i)
        kd_.balance()
        r = [kd_.find(p) for p in Vd]
        if best is None:
            best = [(rr[2], Ws[rr[1]]) for rr in r]
        else:
            best = [(rr[2], Ws[rr[1]]) if rr[2] < b[0] else b for rr, b in zip(r, best)]
    W = np.array([b[1] for b in best])
    # one rigid set per button (20*4 verts each)
    nper = len(Vd) // 3
    for k in range(3):
        W[k * nper:(k + 1) * nper] = W[k * nper:(k + 1) * nper].mean(0)
    set_weights(dst, W, BN)
copy_weights_from(buttons, [collar, cuff_l, cuff_r])
tW = WS[vt].copy(); set_weights(tights, tW, BN); armature_mod(tights, arm)

# ================================================================== 10. contact zones (cello, bench) from the skinned shapes over the animation
log("contacts")
bz = np.load(BENCH_NPZ); TREE_BENCH = bvh(bz["v"], bz["f"])
CLOTH = [skirt, bodice, sl_l, sl_r]
mins_c = {o.name: np.full(len(o.data.vertices), 9.0) for o in CLOTH}
mins_b = {o.name: np.full(len(o.data.vertices), 9.0) for o in CLOTH}
cel_me = cello.data
for f in range(0, N_ANIM, 25):
    sc.frame_set(f)
    Vc_ = world_verts(cello, evaluated=True); Tc_ = tris_of(cel_me)
    tc = bvh(Vc_, Tc_)
    for o in CLOTH:
        Pw = world_verts(o, evaluated=True)
        L, N, Fi, D = nearest(tc, Pw, 0.03)
        sd = np.where(Fi >= 0, ((Pw - L) * N).sum(1), 9.0)
        mins_c[o.name] = np.minimum(mins_c[o.name], sd)
        L, N, Fi, D = nearest(TREE_BENCH, Pw, 0.03)
        sd = np.where(Fi >= 0, ((Pw - L) * N).sum(1), 9.0)
        mins_b[o.name] = np.minimum(mins_b[o.name], sd)
REPORT["contacts"] = {}
for o in CLOTH:
    F_ = [list(p.vertices) for p in o.data.polygons]; es = []
    for ff in F_:
        for k in range(len(ff)): es.append([ff[k], ff[(k + 1) % len(ff)]])
    tab, deg = neighbours(None, len(o.data.vertices), edges=es)
    hard = (mins_c[o.name] < 0.0025) | (mins_b[o.name] < 0.004)
    soft = smooth_field(hard.astype(float), tab, deg, 4, 0.6)
    g0 = get_group(o, "goal")
    if not g0.any():
        if o is skirt:
            zz = np.array([v.co.z for v in o.data.vertices])
            g0 = np.where(zz >= P["skirt_band"] - 0.004, 1.0, 0.18 + 0.32 * smoothstep(0.62, 0.85, zz))
        elif o is bodice:
            zz = np.array([v.co.z for v in o.data.vertices]); Vv = np.array([v.co[:] for v in o.data.vertices])
            # neckline band under the collar, tuck, armhole seams
            dn = np.min(np.linalg.norm(Vv[:, None, :] - neck_loop[None, ::3, :], axis=2), 1)
            da = np.minimum(np.min(np.linalg.norm(Vv[:, None, :] - arm_l_loop[None, ::2, :], axis=2), 1),
                            np.min(np.linalg.norm(Vv[:, None, :] - arm_r_loop[None, ::2, :], axis=2), 1))
            g0 = np.full(len(zz), 0.30)
            g0 = np.maximum(g0, 1 - smoothstep(0.035, 0.06, dn))
            g0 = np.maximum(g0, 1 - smoothstep(0.008, 0.03, da))
            g0 = np.where(zz < P["bod_tuck"] + 0.002, 1.0, g0)
            g0 = np.where((zz > P["bod_tuck"] + 0.002) & (zz < 0.99), np.minimum(g0, 0.12), g0)     # blousing: free
    goal = np.maximum(g0, np.clip(soft * 1.6, 0, 1))
    goal[hard] = 1.0
    set_group(o, "goal", goal)
    set_group(o, "nocoll", (goal >= 0.999).astype(float))      # pinned: excluded from object collisions
    REPORT["contacts"][o.name] = dict(cello=int((mins_c[o.name] < 0.006).sum()), bench=int((mins_b[o.name] < 0.005).sum()), verts=len(goal),
                                       pinned=int((goal >= 0.999).sum()))
log("contacts", REPORT["contacts"])

# ================================================================== 11. colliders (skin = body + neck/shoulders, skinned)
log("colliders")
skin_ob = make_mesh_object("c_skin", VS, FS, coll_c)
set_weights(skin_ob, WS, BN); armature_mod(skin_ob, arm)
for o, nm in ((skirt, "c_skirt"), (bodice, "c_bodice")):
    c = o.copy(); c.data = o.data.copy(); c.name = nm
    coll_c.objects.link(c)
    for g in ("goal", "shrink", "nocoll"):
        if c.vertex_groups.get(g): c.vertex_groups.remove(c.vertex_groups[g])
for o in coll_c.objects: o.hide_render = True

# ================================================================== 12. shift the animation by T0, rest -> seated transition in front
log("transition")
def shift_action(ob, dt):
    act = ob.animation_data.action
    for fc in fcurves_of(act):
        for kp in fc.keyframe_points:
            kp.co.x += dt; kp.handle_left.x += dt; kp.handle_right.x += dt
log("shifted actions", shift_all_actions(T0))      # rig, source rig, a keyed instrument / bow ([motion] bakes)
act = arm.animation_data.action
for fc in fcurves_of(act):
    path = fc.data_path; idx = fc.array_index
    if not path.startswith("pose.bones"): continue
    v0 = fc.evaluate(T0)
    rest = 1.0 if (path.endswith("rotation_quaternion") and idx == 0) or path.endswith("scale") else 0.0
    if path.endswith("rotation_euler"): rest = 0.0
    fc.keyframe_points.insert(0, rest, options={"FAST"})
    fc.keyframe_points.insert(T_POSE, v0, options={"FAST"})
    for kp in fc.keyframe_points:
        if kp.co.x <= T_POSE + 1e-3:
            kp.interpolation = "BEZIER"; kp.handle_left_type = kp.handle_right_type = "AUTO_CLAMPED"
    fc.update()
sc.frame_start = 0; sc.frame_end = T0 + N_ANIM - 1
sc.render.fps = FPS; sc.render.fps_base = 1.0
sc.frame_set(T0)

# ================================================================== 13. preview materials, save, QA
def pmat(name, col, rough, alpha=1.0, sheen=0.0):
    m = bpy.data.materials.get(name) or bpy.data.materials.new(name)
    m.use_nodes = True
    b = m.node_tree.nodes.get("Principled BSDF")
    b.inputs["Base Color"].default_value = (*col, 1); b.inputs["Roughness"].default_value = rough
    if "Alpha" in b.inputs: b.inputs["Alpha"].default_value = alpha
    try: b.inputs["Sheen Weight"].default_value = sheen
    except Exception: pass
    m.diffuse_color = (*col, alpha)
    return m
M_CREPE = pmat("M_blouse_crepe", (0.012, 0.012, 0.013), 0.55, sheen=0.4)
M_PLK = pmat("M_blouse_placket", (0.012, 0.012, 0.013), 0.5, sheen=0.4)
M_TULLE = pmat("M_tulle_dots", (0.01, 0.01, 0.01), 0.6, alpha=0.45)
M_SUIT = pmat("M_skirt_suiting", (0.014, 0.014, 0.015), 0.62, sheen=0.3)
M_BAND = pmat("M_skirt_band", (0.014, 0.014, 0.015), 0.6, sheen=0.3)
M_TIGHT = pmat("M_tights", (0.03, 0.025, 0.022), 0.45, alpha=0.6)
M_BTN = pmat("M_button", (0.01, 0.01, 0.01), 0.25)
for o, ms in ((skirt, [M_SUIT, M_BAND]), (bodice, [M_CREPE, M_PLK]), (sl_l, [M_TULLE]), (sl_r, [M_TULLE]), (collar, [M_CREPE]),
              (cuff_l, [M_CREPE]), (cuff_r, [M_CREPE]), (buttons, [M_BTN]), (tights, [M_TIGHT])):
    o.data.materials.clear()
    for m in ms: o.data.materials.append(m)
    for p in o.data.polygons: p.use_smooth = True
REPORT["objects"] = {o.name: len(o.data.vertices) for o in coll.objects}
bpy.ops.wm.save_as_mainfile(filepath=GARMENT_BLEND, compress=False)
json.dump(REPORT, open(os.path.join(WORK, "work", "garments.json"), "w"), indent=1, default=float)
log("saved", GARMENT_BLEND)

if not NORENDER:
    import bl_cloth_qa
    bl_cloth_qa.render_set("build", frames=[0, T0, T0 + 761], with_cloth=False)
log("BUILD DONE")

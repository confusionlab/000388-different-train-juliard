"""Geometry helpers of the garment builders for the MetaHuman players (bl_suit_build.py; the cellist's bl_cloth_build.py keeps its own copies).
Blender-side (bpy, numpy). All positions in the retarget scene's world metres (the MetaHuman rest pose = A-pose standing at the origin, facing -Y).
"""
import math
import numpy as np
import bpy, bmesh
from mathutils import Vector
from mathutils.kdtree import KDTree
from bl_cloth_lib import *


# ---------------------------------------------------------------------------------------------------------------- the skin surface
class Skin:
    """body + the face mesh's neck / shoulder part (the MetaHuman face covers the neck and the shoulder tops), welded; weights in body bones."""

    def __init__(self, arm, body, face_fbx, face_zmax=None):
        self.arm = arm
        AW = np.array(arm.matrix_world); self.AW = AW
        BN = [g.name for g in body.vertex_groups]; BI = {n: i for i, n in enumerate(BN)}
        Vb = world_verts(body); Fb = tris_of(body.data)
        Wb = np.zeros((len(Vb), len(BN)), np.float32)
        for v in body.data.vertices:
            for g in v.groups:
                Wb[v.index, g.group] = g.weight
        before = set(bpy.data.objects)
        bpy.ops.import_scene.fbx(filepath=face_fbx, automatic_bone_orientation=False)
        new = [o for o in bpy.data.objects if o not in before]
        face = max((o for o in new if o.type == "MESH"), key=lambda o: len(o.data.vertices))
        farm = next(o for o in new if o.type == "ARMATURE")
        Vf = world_verts(face); Ff_all = tris_of(face.data)
        tri_mat = np.empty(len(face.data.loop_triangles), np.int32); face.data.loop_triangles.foreach_get("material_index", tri_mat)
        zmax = face_zmax if face_zmax is not None else self.head("neck_02")[2] + 0.02
        keep_t = (tri_mat == 0) & (Vf[Ff_all][:, :, 2].max(1) < zmax)
        Ff = Ff_all[keep_t]; fv = np.unique(Ff)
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
        kd = KDTree(len(Vb))
        for i, p in enumerate(Vb): kd.insert(p, i)
        kd.balance()
        remap = np.full(len(Vf), -1); nb = len(Vb); nxt = nb; extra = []
        for i in fv:
            co, j, d = kd.find(Vf[i])
            if d < 3e-4: remap[i] = j
            else: remap[i] = nxt; nxt += 1; extra.append(i)
        extra = np.array(extra, int)
        VS = np.concatenate([Vb, Vf[extra]]); WS = np.concatenate([Wb, Wf[extra]]); FS = np.concatenate([Fb, remap[Ff]])
        IS_FACE = np.r_[np.zeros(nb, bool), np.ones(len(extra), bool)]
        key = np.round(VS / 5e-6).astype(np.int64)
        _, first, inv = np.unique(key, axis=0, return_index=True, return_inverse=True); inv = inv.ravel()
        VS = VS[first]; WS = WS[first]; IS_FACE = IS_FACE[first]; FS = inv[FS]
        ok = (FS[:, 0] != FS[:, 1]) & (FS[:, 1] != FS[:, 2]) & (FS[:, 0] != FS[:, 2]); FS = FS[ok]
        NS, fn = vnormals(VS, FS)
        ft = np.arange(len(Fb), len(FS)) if len(FS) > len(Fb) else np.array([], int)
        if len(ft):
            n1 = self.head("neck_01")
            cen = VS[FS[ft]].mean(1); axis_pt = np.c_[np.full(len(ft), n1[0]), np.full(len(ft), n1[1]), cen[:, 2]]
            if ((fn[ft] * (cen - axis_pt)).sum(1) > 0).mean() < 0.5:
                FS[ft] = FS[ft][:, ::-1]; NS, fn = vnormals(VS, FS)
        self.V, self.F, self.W, self.N, self.IS_FACE, self.BN, self.BI = VS, FS, WS, NS, IS_FACE, BN, BI
        self.nb = nb
        self.tree = bvh(VS, FS)
        self.ARM_L = self.desc("upperarm_l"); self.ARM_R = self.desc("upperarm_r")
        self.WARM_L = self.wsum(self.ARM_L); self.WARM_R = self.wsum(self.ARM_R)
        self.FINGERS = {n for n in BN if any(k in n for k in ("thumb", "index", "middle", "ring", "pinky"))}
        self.LEG_L = self.desc("thigh_l"); self.LEG_R = self.desc("thigh_r")
        self.WLEG_L = self.wsum(self.LEG_L); self.WLEG_R = self.wsum(self.LEG_R)
        for o in new: bpy.data.objects.remove(o, do_unlink=True)
        log("skin: body %d + face %d verts" % (nb, len(extra)))

    def head(self, n):
        return (self.AW @ np.append(np.array(self.arm.data.bones[n].head_local), 1))[:3]

    def tail(self, n):
        return (self.AW @ np.append(np.array(self.arm.data.bones[n].tail_local), 1))[:3]

    def desc(self, n):
        b = self.arm.data.bones[n]; return {n} | {c.name for c in b.children_recursive}

    def wsum(self, names, W=None):
        W = self.W if W is None else W
        return W[:, [self.BI[n] for n in names if n in self.BI]].sum(1)

    def transfer(self, P, exclude=()):
        L, N, Fi, D = nearest(self.tree, P, 1.0)
        tri = self.F[Fi]; b = barycentric(L, self.V[tri[:, 0]], self.V[tri[:, 1]], self.V[tri[:, 2]])
        out = (self.W[tri] * b[:, :, None]).sum(1)
        if exclude:
            out[:, [self.BI[n] for n in exclude if n in self.BI]] = 0
        s = out.sum(1, keepdims=True); s[s == 0] = 1
        return out / s

    def push_out(self, P, emin, iters=1, tree=None):
        tree = tree or self.tree
        emin = np.broadcast_to(np.asarray(emin, float), (len(P),))
        for _ in range(iters):
            L, N, Fi, D = nearest(tree, P, 0.25)
            sd = ((P - L) * N).sum(1)
            m = (sd < emin) & (Fi >= 0)
            P[m] += N[m] * (emin[m] - sd[m])[:, None]
        return P

    def signed(self, P, maxd=0.25):
        L, N, Fi, D = nearest(self.tree, P, maxd)
        return np.where(Fi >= 0, ((P - L) * N).sum(1), 1.0), N


def vnormals(V, F):
    fn = np.cross(V[F[:, 1]] - V[F[:, 0]], V[F[:, 2]] - V[F[:, 0]])
    N = np.zeros_like(V)
    for k in range(3): np.add.at(N, F[:, k], fn)
    return N / (np.linalg.norm(N, axis=1, keepdims=True) + 1e-12), fn


# ---------------------------------------------------------------------------------------------------------------- mesh operations
def cut_mesh(V, F, sval, A):
    """keep where sval <= 0 (triangle soup with per-vertex attributes A); new vertices shared per edge, near-cut vertices snapped"""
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


def clean_bmesh(V, F, subdivide=False):
    """weld, drop degenerate faces, keep the largest connected component (optionally one subdivision) -> bmesh"""
    bm = bmesh.new()
    bv = [bm.verts.new(p) for p in V]
    for f in F:
        try: bm.faces.new([bv[k] for k in f])
        except ValueError: pass
    bmesh.ops.remove_doubles(bm, verts=bm.verts[:], dist=2e-5)
    bmesh.ops.dissolve_degenerate(bm, edges=bm.edges[:], dist=1e-5)
    bm.verts.ensure_lookup_table()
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
    if subdivide:
        bmesh.ops.subdivide_edges(bm, edges=bm.edges[:], cuts=1, use_grid_fill=True)
    bm.verts.ensure_lookup_table(); bm.faces.ensure_lookup_table()
    return bm


def bm_arrays(bm):
    ids = {v: i for i, v in enumerate(bm.verts)}
    V = np.array([v.co[:] for v in bm.verts])
    F = [[ids[v] for v in f.verts] for f in bm.faces]
    E = [[ids[e.verts[0]], ids[e.verts[1]]] for e in bm.edges]
    bnd = np.array([v.is_boundary for v in bm.verts])
    return V, F, E, bnd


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
        loops.append((np.array([co[i] for i in lp]), np.array(lp)))
    bm.free()
    return loops


def unwrap_metres(ob):
    """conformal unwrap, then every UV island scaled to metres and rotated so that +v follows world +z (grain)"""
    bpy.context.view_layer.objects.active = ob
    for o in bpy.context.view_layer.objects: o.select_set(False)
    ob.select_set(True)
    if not ob.data.uv_layers: ob.data.uv_layers.new(name="UVMap")
    bpy.ops.object.mode_set(mode="EDIT"); bpy.ops.mesh.select_all(action="SELECT")
    bpy.ops.uv.unwrap(method="CONFORMAL", margin=0.0)
    bpy.ops.object.mode_set(mode="OBJECT")
    me = ob.data; lay = me.uv_layers.active
    uv = np.empty(len(me.loops) * 2, np.float32); lay.data.foreach_get("uv", uv); uv = uv.reshape(-1, 2).astype(float)
    lv = np.empty(len(me.loops), np.int32); me.loops.foreach_get("vertex_index", lv)
    co = np.array([v.co[:] for v in me.vertices])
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
        ang = math.atan2(g[0], g[1]); c, s_ = math.cos(ang), math.sin(ang)
        uv[L] = U @ np.array([[c, -s_], [s_, c]]).T
    lay.data.foreach_set("uv", uv.astype(np.float32).ravel())


# ---------------------------------------------------------------------------------------------------------------- tubes along limbs
def frame_along(C, n0=(0, -1.0, 0)):
    T = np.gradient(C, axis=0); T /= np.linalg.norm(T, axis=1, keepdims=True)
    N = np.zeros_like(C)
    n0 = np.array(n0, float); n0 -= T[0] * n0.dot(T[0]); N[0] = n0 / np.linalg.norm(n0)
    for i in range(1, len(C)):
        n = N[i - 1] - T[i] * N[i - 1].dot(T[i]); N[i] = n / np.linalg.norm(n)
    return T, N, np.cross(T, N)


def ray_radius(tree, c, d, fallback=np.nan, maxd=0.25):
    h = tree.ray_cast(Vector(c), Vector(d), maxd)
    return h[3] if h[0] is not None else fallback


def resample_polyline(P, n):
    seg = np.linalg.norm(np.diff(P, axis=0), axis=1); cum = np.r_[0, np.cumsum(seg)]
    t = np.linspace(0, cum[-1], n)
    return np.stack([np.interp(t, cum, P[:, k]) for k in range(3)], 1), cum[-1]


def fill_radii(R):
    """NaN radii (rays that missed) <- ring neighbours, then rows below"""
    nr, M = R.shape
    for i in range(nr - 1, -1, -1):
        row = R[i]
        if np.isnan(row).all():
            R[i] = R[i + 1] if i + 1 < nr else 0.03
        else:
            idx = np.arange(M); ok = ~np.isnan(row)
            R[i] = np.interp(idx, idx[ok], row[ok], period=M)
    return R


# ---------------------------------------------------------------------------------------------------------------- horizontal slices
def slice_pts(V, F, z, tri_mask=None):
    T = V[F] if tri_mask is None else V[F[tri_mask]]
    zt = T[:, :, 2]
    m = (zt.min(1) <= z) & (zt.max(1) >= z)
    T = T[m]
    pts = []
    for a, b in ((0, 1), (1, 2), (2, 0)):
        za, zb = T[:, a, 2], T[:, b, 2]
        c = (za - z) * (zb - z) < 0
        t = (z - za[c]) / (zb[c] - za[c])
        pts.append(T[c, a, :2] + (T[c, b, :2] - T[c, a, :2]) * t[:, None])
    return np.concatenate(pts) if pts else np.zeros((0, 2))


def hull2d(P):
    P = np.unique(np.round(P, 5), axis=0)
    if len(P) < 3: return P
    P = P[np.lexsort((P[:, 1], P[:, 0]))].tolist()
    def half(seq):
        h = []
        for p in seq:
            while len(h) >= 2 and (h[-1][0] - h[-2][0]) * (p[1] - h[-2][1]) - (h[-1][1] - h[-2][1]) * (p[0] - h[-2][0]) <= 0: h.pop()
            h.append(p)
        return h
    lo, up = half(P), half(P[::-1])
    return np.array(lo[:-1] + up[:-1])


def polar(H, c, th):
    """radius of the closed polygon H (around centre c) along the directions th (radians, 0 = +x, ccw)"""
    D = np.stack([np.cos(th), np.sin(th)], 1)
    A = H - c; B = np.roll(H, -1, 0) - c; e = B - A
    r = np.full(len(th), np.nan)
    for k, d in enumerate(D):
        den = d[0] * (-e[:, 1]) - d[1] * (-e[:, 0])
        with np.errstate(divide="ignore", invalid="ignore"):
            t = (A[:, 0] * (-e[:, 1]) - A[:, 1] * (-e[:, 0])) / den
            u = (d[0] * A[:, 1] - d[1] * A[:, 0]) / den
        ok = (t > 0) & (u >= -1e-9) & (u <= 1 + 1e-9) & np.isfinite(t)
        if ok.any(): r[k] = t[ok].max()
    return r


def smooth_ring(R, n=2):
    for _ in range(n):
        R = 0.25 * np.roll(R, 1, -1) + 0.5 * R + 0.25 * np.roll(R, -1, -1)
    return R


# ---------------------------------------------------------------------------------------------------------------- skinning
def mesh_edges(ob):
    es = []
    for p in ob.data.polygons:
        vs = list(p.vertices)
        for k in range(len(vs)): es.append([vs[k], vs[(k + 1) % len(vs)]])
    return es


def skin_weights(S, ob, exclude=(), smooth=0, alpha=0.5):
    V = np.array([v.co[:] for v in ob.data.vertices])
    W = S.transfer(V, exclude)
    if smooth:
        tab, deg = neighbours(None, len(V), edges=mesh_edges(ob))
        cols = np.nonzero(W.sum(0) > 1e-6)[0]
        W2 = smooth_field(W[:, cols], tab, deg, smooth, alpha)
        W = np.zeros_like(W); W[:, cols] = W2
    return W


def apply_weights(S, ob, W, arm):
    for g in list(ob.vertex_groups):
        if g.name in S.BI: ob.vertex_groups.remove(g)
    for m in list(ob.modifiers):
        if m.type == "ARMATURE": ob.modifiers.remove(m)
    set_weights(ob, W, S.BN); armature_mod(ob, arm)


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

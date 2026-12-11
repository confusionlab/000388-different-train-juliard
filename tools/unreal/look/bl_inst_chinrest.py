"""[look-inst] Guarneri-style chinrest for violin / viola (called by bl_inst_remesh.py inside Blender; numpy + mathutils only).

Centre-mounted: the chin cup on the bass side (centre exactly at spec body.chinrest, which already includes build.mesh_fix.scale_x),
a raised ridge where the body arches over the tailpiece end, the body overhanging the lower edge; two cork-lined feet on the plate
edge either side of the end button / saddle; a two-barrel nickel bracket per foot clamping the rib (top claw in the foot, barrel -
threaded rod - barrel down the rib, bottom claw under the back edge). Underside = max(plate + 9 mm, obstacles + 1.5 mm) smoothed,
obstacles = every non-body vertex (tailpiece, saddle, tail gut, tuners, strings) dilated by 2 mm."""
import math
import numpy as np
from mathutils import Vector
from mathutils.geometry import delaunay_2d_cdt


def _blur(a, s):
    if s < 0.5: return a
    r = int(3 * s); k = np.exp(-0.5 * (np.arange(-r, r + 1) / s) ** 2); k /= k.sum()
    p = np.pad(a, r, mode="edge")
    p = np.apply_along_axis(lambda v: np.convolve(v, k, "valid"), 0, p)
    return np.apply_along_axis(lambda v: np.convolve(v, k, "valid"), 1, p)


def _maxfilt(a, r):
    out = a.copy()
    for dy in range(-r, r + 1):
        for dx in range(-r, r + 1):
            if dx * dx + dy * dy > r * r: continue
            out = np.maximum(out, np.roll(np.roll(a, dy, 0), dx, 1))
    return out


def build(KIND, S, SPEC, ztop, zbot, sd, O, ON, OV, T_EDGE, co, names, fi, me, LOG):
    sc = 1.0 if KIND == "violin" else 1.1
    M = np.array(SPEC["mesh_to_if"], float).reshape(4, 4).T
    cz = (np.linalg.inv(M) @ np.r_[SPEC["body"]["chinrest"], 1.0])[:3]      # cup centre, corrected mesh frame (scale_x already in)
    cx, cy, zc = cz
    V, F, MT = [], [], []
    def addv(p): V.append(tuple(float(c) for c in p)); return len(V) - 1

    # lower outline (instrument's lower edge) y as a function of x
    low = O[O[:, 1] < O[:, 1].min() + 0.06 * S]
    o_ = np.argsort(low[:, 0]); lx, ly = low[o_, 0], low[o_, 1]
    ylow = lambda x: np.interp(x, lx, ly)

    # ---- grid
    h = 0.5e-3
    x0, x1 = cx - 0.045 * sc, 0.045 * sc
    y0, y1 = float(ylow(0.0)) - 0.006, cy + 0.04 * sc
    gx = np.arange(x0, x1, h); gy = np.arange(y0, y1, h)
    GX, GY = np.meshgrid(gx, gy)
    P2 = np.stack([GX.ravel(), GY.ravel()], 1)
    plate = ztop(P2).reshape(GX.shape)
    # footprint: cup ellipse + tongue over the tailpiece end, soft union, clipped 1.5 mm outside the lower edge
    e1 = 1 - ((GX - cx) / (0.029 * sc)) ** 2 - ((GY - cy) / (0.027 * sc)) ** 2
    tcx = 0.004 * sc
    # tapered capsule from the cup centre to the tongue end over the tailpiece (radius 26 -> 15 mm x sc)
    Aa = np.array([cx, cy]); Bb = np.array([tcx + 0.014 * sc, float(ylow(0)) + 0.016 * sc])
    ab = Bb - Aa; tt = np.clip(((GX - Aa[0]) * ab[0] + (GY - Aa[1]) * ab[1]) / (ab @ ab), 0, 1)
    dd_ = np.hypot(GX - (Aa[0] + tt * ab[0]), GY - (Aa[1] + tt * ab[1]))
    rr = (0.026 + (0.015 - 0.026) * tt) * sc
    e2 = 1 - (dd_ / rr) ** 2
    k = 6.0
    Fp = np.log(np.exp(k * e1) + np.exp(k * e2)) / k
    clip = (GY - (ylow(GX) - 1.5e-3)) / (0.004 * sc)
    Fp = np.minimum(Fp, clip)
    Fp = _blur(Fp, 1.5e-3 / h)
    # obstacles: all non-body slot vertices in the box (+ 2 mm dilation)
    ob = np.full(GX.shape, -9.0)
    body_i = [i for i, n in enumerate(names) if n.endswith("_Body")][0]
    vs = np.unique(np.array([v for p in me.polygons if p.material_index != body_i for v in p.vertices]))
    pv = co[vs]; m = (pv[:, 0] > x0) & (pv[:, 0] < x1) & (pv[:, 1] > y0) & (pv[:, 1] < y1)
    pv = pv[m]
    ii = ((pv[:, 0] - x0) / h).astype(int); jj = ((pv[:, 1] - y0) / h).astype(int)
    np.maximum.at(ob, (jj, ii), pv[:, 2])
    ob = _maxfilt(ob, int(2e-3 / h))
    U = np.maximum(plate + 0.009 * sc, ob + 1.5e-3)
    U = _blur(U, 2.5e-3 / h); U = np.maximum(U, ob + 1.5e-3)          # smoothing must not eat the clearance
    U = _blur(U, 1.0e-3 / h); U = np.maximum(U, ob + 1.2e-3)
    # top: dish cup + rim + ridge over the tailpiece, rolling down to the edge
    pc = float(ztop(np.array([[cx, cy]]))[0])
    rim = pc + 0.024 * sc
    depth = max(0.003, rim - zc)
    q = ((GX - cx) / (0.022 * sc)) ** 2 + ((GY - cy) / (0.021 * sc)) ** 2
    Tc = zc + depth * np.minimum(q, 1.0) + np.maximum(q - 1.0, 0) * 0.0
    ridge = rim + 0.0015 * sc * np.exp(-((GX - (cx + 0.036 * sc)) / (0.012 * sc)) ** 2) - 0.004 * sc * np.clip((GX - (cx + 0.04 * sc)) / (0.05 * sc), 0, 1)
    T = np.where(q <= 1, Tc, np.minimum(rim, ridge) + 0 * q)
    T = np.where(q <= 1, Tc, ridge)
    e_th = 3.0e-3 * sc
    dist_in = np.clip(Fp, 0, None)                                   # ~normalised inside depth
    roll = np.clip(dist_in / 0.25, 0, 1); roll = roll * roll * (3 - 2 * roll)
    T = U + e_th + (np.maximum(T, U + 0.004 * sc) - U - e_th) * roll
    T = _blur(T, 1.2e-3 / h)
    # restore the exact cup centre height (blur moved it by a few um)
    ci, cj = int((cx - x0) / h), int((cy - y0) / h)
    T += (zc - _bil(T, gx, gy, np.array([[cx, cy]]))[0]) * np.exp(-((GX - cx) ** 2 + (GY - cy) ** 2) / (2 * (0.01 * sc) ** 2))

    # ---- footprint boundary by ray marching from an interior point
    c0 = Aa + 0.45 * ab
    NB = int(2 * math.pi * 0.05 * sc / 0.9e-3)
    B = []
    for a in np.linspace(0, 2 * math.pi, NB, endpoint=False):
        d = np.array([math.cos(a), math.sin(a)]); lo_, hi_ = 0.0, 0.09 * sc
        for _ in range(40):
            mid = 0.5 * (lo_ + hi_)
            if _bil(Fp, gx, gy, (c0 + d * mid)[None])[0] > 0: lo_ = mid
            else: hi_ = mid
        B.append(c0 + d * lo_)
    B = np.array(B)
    for _ in range(3): B = 0.5 * B + 0.25 * (np.roll(B, 1, 0) + np.roll(B, -1, 0))
    nb = len(B)
    # fill points
    hf = 1.2e-3 * sc
    fx = np.arange(x0, x1, hf); fy = np.arange(y0, y1, hf * math.sqrt(3) / 2)
    fp = np.array([(x + (0.5 * hf if j % 2 else 0), y) for j, y in enumerate(fy) for x in fx])
    fp = fp[_bil(Fp, gx, gy, fp) > 0.06]
    dmin = np.min(np.linalg.norm(fp[:, None] - B[None, ::2], axis=2), 1); fp = fp[dmin > 0.7 * hf]
    verts = [tuple(p) for p in B] + [tuple(p) for p in fp]
    edges = [(i, (i + 1) % nb) for i in range(nb)]
    res = delaunay_2d_cdt([Vector(v) for v in verts], edges, [list(range(nb))], 1, 1e-9, True)
    ov, _, of_, oorig, _, oforig = res
    p2 = np.array([v[:] for v in ov])
    tris = [f for f, o in zip(of_, oforig) if len(f) == 3 and 0 in o]
    zT = _bil(T, gx, gy, p2); zU = _bil(U, gx, gy, p2)
    # boundary ring: rounded side between top (U + e_th at the edge) and bottom (U)
    bidx = {}
    for vi, o in enumerate(oorig):
        if o and o[0] < nb: bidx[o[0]] = vi
    top_id = {}; bot_id = {}
    bset = set(bidx.values())
    for vi in range(len(p2)):
        if vi in bset: continue
        top_id[vi] = addv((p2[vi, 0], p2[vi, 1], zT[vi])); bot_id[vi] = addv((p2[vi, 0], p2[vi, 1], zU[vi]))
    # outward 2D normals of B
    t = np.roll(B, -1, 0) - np.roll(B, 1, 0); t /= np.linalg.norm(t, axis=1)[:, None]
    nrm = np.stack([t[:, 1], -t[:, 0]], 1)
    if np.mean(np.sum(nrm * (B - B.mean(0)), 1)) < 0: nrm = -nrm
    zUb = _bil(U, gx, gy, B); zTb = zUb + e_th
    rows = []
    for ph in np.radians(np.arange(90, -91, -22.5)):
        off = 1.0e-3 * sc * math.cos(ph); zz = zUb + e_th / 2 + e_th / 2 * math.sin(ph)
        rows.append([addv((B[i, 0] + nrm[i, 0] * off, B[i, 1] + nrm[i, 1] * off, zz[i])) for i in range(nb)])
    miss = [i for i in range(nb) if i not in bidx]
    if miss:
        seg = np.linalg.norm(np.diff(np.vstack([B, B[:1]]), axis=0), axis=1)
        raise RuntimeError(f"chinrest boundary verts merged/missing {miss[:10]} n={len(miss)} seg min {seg.min()*1000:.3f} mm max {seg.max()*1000:.2f} mm; B[{miss[0]}]={B[miss[0]]}")
    for i in range(nb): top_id[bidx[i]] = rows[0][i]; bot_id[bidx[i]] = rows[-1][i]
    for f in tris:
        F.append(tuple(top_id[v] for v in f)); MT.append("chin")
        F.append(tuple(bot_id[v] for v in f[::-1])); MT.append("chin")
    for a, b in zip(rows[:-1], rows[1:]):
        for i in range(nb):
            j = (i + 1) % nb; F.append((a[i], a[j], b[j], b[i])); MT.append("chin")

    # ---- feet (cork-lined) and brackets
    def prism(cx_, cy_, ax, ay, zb_fn, zt_fn, mat, n=28, pw=4):
        ring = []
        for a in np.linspace(0, 2 * math.pi, n, endpoint=False):
            c, s = math.cos(a), math.sin(a)
            ring.append((cx_ + ax * np.sign(c) * abs(c) ** (2 / pw), cy_ + ay * np.sign(s) * abs(s) ** (2 / pw)))
        ring = np.array(ring)
        zb_ = zb_fn(ring); zt_ = zt_fn(ring)
        bi = [addv((p[0], p[1], z)) for p, z in zip(ring, zb_)]
        ti = [addv((p[0], p[1], z)) for p, z in zip(ring, zt_)]
        for i in range(n):
            j = (i + 1) % n; F.append((bi[i], bi[j], ti[j], ti[i])); MT.append(mat)
        cb = addv((cx_, cy_, float(zb_.mean()))); ct = addv((cx_, cy_, float(zt_.mean())))
        for i in range(n):
            j = (i + 1) % n; F.append((bi[j], bi[i], cb)); MT.append(mat); F.append((ti[i], ti[j], ct)); MT.append(mat)
    def cyl(p0, p1, r, mat, n=16):
        p0 = np.array(p0, float); p1 = np.array(p1, float); ax = p1 - p0; ax /= np.linalg.norm(ax)
        u = np.cross(ax, [1, 0, 0] if abs(ax[0]) < 0.9 else [0, 1, 0]); u /= np.linalg.norm(u); w = np.cross(ax, u)
        r0 = [addv(p0 + r * (math.cos(a) * u + math.sin(a) * w)) for a in np.linspace(0, 2 * math.pi, n, endpoint=False)]
        r1 = [addv(p1 + r * (math.cos(a) * u + math.sin(a) * w)) for a in np.linspace(0, 2 * math.pi, n, endpoint=False)]
        c0_ = addv(p0); c1_ = addv(p1)
        for i in range(n):
            j = (i + 1) % n
            F.append((r0[i], r0[j], r1[j], r1[i])); MT.append(mat); F.append((r0[j], r0[i], c0_)); MT.append(mat); F.append((r1[i], r1[j], c1_)); MT.append(mat)
    def box(c, hx, hy, hz, mat):
        c = np.array(c, float); ids = [addv(c + np.array([sx * hx, sy * hy, sz * hz])) for sx in (-1, 1) for sy in (-1, 1) for sz in (-1, 1)]
        for q_ in [(0, 1, 3, 2), (4, 6, 7, 5), (0, 4, 5, 1), (2, 3, 7, 6), (0, 2, 6, 4), (1, 5, 7, 3)]:
            F.append(tuple(ids[i] for i in q_)); MT.append(mat)
    # saddle half width = widest ebony near the lower edge; feet just outside it
    eb = co[np.unique([v for p in me.polygons if names[p.material_index] == "M_Ebony" for v in p.vertices])]
    sad_hw = float(np.abs(eb[(eb[:, 1] < float(ylow(0)) + 0.012 * S), 0]).max())
    xfoot = sad_hw + 0.0075 * sc
    feet = []
    cork = 1.0e-3
    for sg in (-1, 1):
        fxc = sg * xfoot; fyc = float(ylow(fxc)) + 0.0055 * sc
        zp = lambda r: ztop(r)
        prism(fxc, fyc, 0.0055 * sc, 0.0058 * sc, lambda r: zp(r) + 0.05e-3, lambda r: zp(r) + cork, "body")
        prism(fxc, fyc, 0.0052 * sc, 0.0055 * sc, lambda r: zp(r) + cork, lambda r: _bil(U, gx, gy, r) + 0.0015, "chin")
        feet.append((fxc, fyc))
        # bracket: at the outline below the foot, outside the rib
        i = int(np.argmin(np.where(O[:, 1] < O[:, 1].min() + 0.03 * S, np.abs(O[:, 0] - fxc), 9)))
        p = O[i]; n2 = ON[i]
        rb = 1.9e-3 * sc
        pb = p + n2 * (rb + 0.4e-3)
        zte = float(ztop(p[None])[0]); zbe = float(zbot(p[None])[0])
        ztop_c = zte + 1.2e-3; zbot_c = zbe - 1.2e-3
        L_ = ztop_c - zbot_c
        za = ztop_c - 0.002; zb_ = zbot_c + 0.002
        cyl((pb[0], pb[1], za), (pb[0], pb[1], za - 0.42 * (za - zb_)), rb, "metal")              # upper barrel
        cyl((pb[0], pb[1], za - 0.42 * (za - zb_)), (pb[0], pb[1], zb_ + 0.42 * (za - zb_)), rb * 0.45, "metal")   # threaded rod
        cyl((pb[0], pb[1], zb_ + 0.42 * (za - zb_)), (pb[0], pb[1], zb_), rb, "metal")             # lower barrel
        # top claw: from the barrel top into the foot, just above the plate edge; bottom claw under the back edge
        ang = math.atan2(-n2[1], -n2[0])
        for zc_, ln in ((ztop_c, 0.0065 * sc), (zbot_c, 0.0045 * sc)):
            st = pb - n2 * (ln / 2 - rb * 0.5)
            _rot_box(addv, F, MT, (st[0], st[1], zc_), ln / 2, 0.0022 * sc, 0.0006, ang, "metal")
    cup = np.array([cx, cy, float(_bil(T, gx, gy, np.array([[cx, cy]]))[0])])
    notes = {"cup_centre_source": "spec body.chinrest (IF) -> corrected mesh frame via mesh_to_if; scale_x already applied by build_specs.mjs, no extra scaling",
             "rim_above_plate_mm": round((rim - pc) * 1000, 2), "cup_depth_mm": round(depth * 1000, 2),
             "length_x_mm": round(float(B[:, 0].max() - B[:, 0].min()) * 1000, 1), "depth_y_mm": round(float(B[:, 1].max() - B[:, 1].min()) * 1000, 1),
             "feet_x_mm": [round(f[0] * 1000, 1) for f in feet], "saddle_half_width_mm": round(sad_hw * 1000, 1)}
    # clearance: chinrest vertices vs every non-body vertex (except where the feet / brackets touch the plate)
    from mathutils.bvhtree import BVHTree
    of = [list(p.vertices) for p in me.polygons if p.material_index != body_i]
    bvh = BVHTree.FromPolygons([Vector(c) for c in co], of)
    dd = [bvh.find_nearest(Vector(V[i]))[3] for i in range(len(V))]
    # per part: chin body / feet / brackets (index ranges by material of the faces using them)
    vm = {}
    for f, m_ in zip(F, MT):
        for i in f: vm.setdefault(i, set()).add(m_)
    cmin = {k: round(min((d for i, d in enumerate(dd) if k in vm.get(i, ())), default=9) * 1000, 3) for k in ("chin", "metal", "body")}
    # sample the body's underside densely too (vertices are 1.2 mm apart): ray up from the obstacle tops
    under = float(np.min(U - ob)) * 1000
    LOG["chinrest"] = notes
    return {"V": V, "F": F, "M": MT, "cup_centre": cup.tolist(), "notes": notes,
            "clearance_mm": {"min_vertex_distance_to_other_parts_by_material": cmin, "underside_minus_obstacle_min_mm": round(under, 3)}}


def _rot_box(addv, F, MT, c, hx, hy, hz, ang, mat):
    ca, sa = math.cos(ang), math.sin(ang)
    ids = []
    for sx in (-1, 1):
        for sy in (-1, 1):
            for sz in (-1, 1):
                x, y = sx * hx, sy * hy
                ids.append(addv((c[0] + ca * x - sa * y, c[1] + sa * x + ca * y, c[2] + sz * hz)))
    for q_ in [(0, 1, 3, 2), (4, 6, 7, 5), (0, 4, 5, 1), (2, 3, 7, 6), (0, 2, 6, 4), (1, 5, 7, 3)]:
        F.append(tuple(ids[i] for i in q_)); MT.append(mat)


def _bil(Fd, gx, gy, pts):
    pts = np.asarray(pts, float).reshape(-1, 2)
    fx = (pts[:, 0] - gx[0]) / (gx[1] - gx[0]); fy = (pts[:, 1] - gy[0]) / (gy[1] - gy[0])
    i = np.clip(np.floor(fx).astype(int), 0, len(gx) - 2); j = np.clip(np.floor(fy).astype(int), 0, len(gy) - 2)
    u = np.clip(fx - i, 0, 1); v = np.clip(fy - j, 0, 1)
    return Fd[j, i] * (1 - u) * (1 - v) + Fd[j, i + 1] * u * (1 - v) + Fd[j + 1, i] * (1 - u) * v + Fd[j + 1, i + 1] * u * v

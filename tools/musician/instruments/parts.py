"""Geometry helpers and close-up parts for build_instrument.py (round 2): carved bridge, grooved nut, tailpiece with fret and
holes, Hill-style fine tuners, saddle, tail gut, end button, cello endpin socket and the separate endpin (SM_CelloEndpin).

All functions work in the instrument's MESH frame (Blender axes, metres: x across, treble side +x; y up the neck; z out of the
top) and return bmesh objects or point lists; build_instrument.py turns them into objects with materials. UVs: every part gets
a UV layer "UVMap"; planar parts use metres / 0.1 (1 UV unit = 100 mm) unless stated.
"""
import bmesh, math
from mathutils import Vector, Matrix
from mathutils.geometry import delaunay_2d_cdt


# ------------------------------------------------------------------------------------------------------------- 2D helpers
def catmull(pts, closed=True, step=0.0003, sharp=()):
    """dense polyline through 2D control points (centripetal-ish Catmull-Rom); indices in `sharp` are corners (straight in/out)"""
    n = len(pts); out = []
    segs = n if closed else n - 1
    for i in range(segs):
        p0 = pts[(i - 1) % n] if (closed or i > 0) else pts[0]
        p1, p2 = pts[i], pts[(i + 1) % n]
        p3 = pts[(i + 2) % n] if (closed or i + 2 < n) else pts[-1]
        if i in sharp: p0 = p1
        if ((i + 1) % n) in sharp: p3 = p2
        L = math.dist(p1, p2); m = max(1, int(math.ceil(L / step)))
        for k in range(m):
            t = k / m; t2, t3 = t * t, t * t * t
            out.append(tuple(0.5 * ((2 * p1[j]) + (-p0[j] + p2[j]) * t + (2 * p0[j] - 5 * p1[j] + 4 * p2[j] - p3[j]) * t2
                                    + (-p0[j] + 3 * p1[j] - 3 * p2[j] + p3[j]) * t3) for j in range(2)))
    if not closed: out.append(tuple(pts[-1]))
    return out


def area2(poly):
    return 0.5 * sum(poly[i][0] * poly[(i + 1) % len(poly)][1] - poly[(i + 1) % len(poly)][0] * poly[i][1] for i in range(len(poly)))


def resample(poly, step, closed=True):
    """even spacing along a polyline"""
    P = list(poly) + ([poly[0]] if closed else [])
    seg = [math.dist(P[i], P[i + 1]) for i in range(len(P) - 1)]
    L = sum(seg); n = max(8, int(round(L / step)))
    out, acc, k = [], 0.0, 0
    for j in range(n if closed else n + 1):
        s = L * j / n
        while k < len(seg) - 1 and acc + seg[k] < s: acc += seg[k]; k += 1
        t = 0 if seg[k] == 0 else (s - acc) / seg[k]
        out.append((P[k][0] + (P[k + 1][0] - P[k][0]) * t, P[k][1] + (P[k + 1][1] - P[k][1]) * t))
    return out


def offset(poly, d):
    """offset a closed 2D polyline by d to its LEFT (for a CCW outer loop: inwards; for a CW hole: into the material)"""
    n = len(poly); out = []
    for i in range(n):
        a, b, c = Vector(poly[i - 1]), Vector(poly[i]), Vector(poly[(i + 1) % n])
        t1 = (b - a).normalized(); t2 = (c - b).normalized()
        n1 = Vector((-t1.y, t1.x)); n2 = Vector((-t2.y, t2.x))
        m = (n1 + n2); m = m.normalized() if m.length > 1e-9 else n1
        cs = max(0.35, m.dot(n1))
        out.append(tuple(b + m * (d / cs)))
    return out


def inside(p, poly):
    x, y = p; c = False; n = len(poly)
    for i in range(n):
        x1, y1 = poly[i]; x2, y2 = poly[(i + 1) % n]
        if (y1 > y) != (y2 > y) and x < x1 + (y - y1) * (x2 - x1) / (y2 - y1): c = not c
    return c


def fill_region(outer, holes, spacing):
    """triangulate a 2D region (outer CCW loop, CW hole loops) with interior grid points: returns (verts2d, tris, n_boundary)
    where the first n_boundary verts are the loop vertices in order (outer then holes)"""
    loops = [outer] + holes
    bverts = [p for L in loops for p in L]
    xs = [p[0] for p in outer]; ys = [p[1] for p in outer]
    pts = list(bverts)
    gx0, gx1, gy0, gy1 = min(xs), max(xs), min(ys), max(ys)
    import numpy as np
    B = np.array(bverts)
    y = gy0 + spacing * 0.5; row = 0
    while y < gy1:
        x = gx0 + spacing * (0.5 + 0.5 * (row % 2))
        while x < gx1:
            if inside((x, y), outer) and not any(inside((x, y), h) for h in holes):
                if np.min(np.hypot(B[:, 0] - x, B[:, 1] - y)) > 0.55 * spacing: pts.append((x, y))
            x += spacing
        y += spacing * 0.866; row += 1
    edges, off = [], 0
    for L in loops:
        n = len(L); edges += [(off + i, off + (i + 1) % n) for i in range(n)]; off += n
    vc, ed, fa, ov, oe, of = delaunay_2d_cdt([Vector(p) for p in pts], edges, [], 0, 1e-9)
    # map output verts back to inputs (boundary verts keep their index)
    idx = {}
    newpts = list(pts)
    for o, origs in enumerate(ov):
        if origs: idx[o] = origs[0]
        else: idx[o] = len(newpts); newpts.append(tuple(vc[o]))
    tris = []
    for f in fa:
        if len(f) != 3: continue
        c = sum((Vector(vc[i]) for i in f), Vector((0, 0))) / 3
        if inside(c, outer) and not any(inside(c, h) for h in holes):
            a, b, cc = (idx[i] for i in f)
            if area2([newpts[a], newpts[b], newpts[cc]]) < 0: b, cc = cc, b
            tris.append((a, b, cc))
    return newpts, tris, len(bverts)


# ------------------------------------------------------------------------------------------------------------- 3D helpers
def uv_box(bm, uvl, scale=0.1, origin=(0, 0, 0)):
    """box-project UVs from each face's dominant normal axis (metres / scale); grain along y on top / side faces"""
    o = Vector(origin)
    for f in bm.faces:
        n = f.normal; ax = max(range(3), key=lambda k: abs(n[k]))
        for l in f.loops:
            p = (l.vert.co - o) / scale
            l[uvl].uv = (p.y, p.x) if ax == 2 else ((p.y, p.z) if ax == 0 else (p.x, p.z))


def loft(bm, rings, closed_ring=True, cap0=True, cap1=True, smooth=True, uvl=None, u_of=None):
    """join rings (lists of Vectors, same length) into a surface; optional end caps (fans)"""
    R = [[bm.verts.new(p) for p in r] for r in rings]
    m = len(R[0]); faces = []
    for j in range(len(R) - 1):
        for k in range(m if closed_ring else m - 1):
            k2 = (k + 1) % m
            f = bm.faces.new((R[j][k], R[j][k2], R[j + 1][k2], R[j + 1][k])); f.smooth = smooth; faces.append(f)
            if uvl is not None and u_of is not None:
                for lp, (jj, kk) in zip(f.loops, ((j, k), (j, k + 1), (j + 1, k + 1), (j + 1, k))):
                    lp[uvl].uv = u_of(jj, kk)
    for cap, r in ((cap0, R[0]), (cap1, R[-1])):
        if not cap: continue
        c = bm.verts.new(sum((v.co for v in r), Vector()) / m)
        for k in range(m if closed_ring else m - 1):
            f = bm.faces.new((c, r[(k + 1) % m], r[k]) if cap is cap0 and r is R[0] else (c, r[k], r[(k + 1) % m])); f.smooth = smooth
    return R


def frame_from(t, up):
    t = Vector(t).normalized(); b = Vector(up).cross(t).normalized(); n = t.cross(b)
    return t, b, n


def cyl(bm, p0, p1, r0, r1=None, seg=24, cap0=True, cap1=True, smooth=True, flutes=0, flute_depth=0.0, rings=2, profile=None):
    """cylinder / cone from p0 to p1 (radius r0 -> r1); flutes: knurled/fluted surface; profile: list of (t, r) overriding r0/r1"""
    p0, p1 = Vector(p0), Vector(p1); ax = (p1 - p0)
    t = ax.normalized(); ref = Vector((0, 0, 1)) if abs(t.z) < 0.9 else Vector((1, 0, 0))
    u = t.cross(ref).normalized(); v = t.cross(u)
    r1 = r0 if r1 is None else r1
    prof = profile or [(k / (rings - 1), r0 + (r1 - r0) * k / (rings - 1)) for k in range(rings)]
    out = []
    for tt, rr in prof:
        c = p0 + ax * tt; ring = []
        for k in range(seg):
            a = 2 * math.pi * k / seg
            rad = rr - (flute_depth * (0.5 - 0.5 * math.cos(flutes * a)) if flutes else 0.0)
            ring.append(c + (u * math.cos(a) + v * math.sin(a)) * rad)
        out.append(ring)
    return loft(bm, out, cap0=cap0, cap1=cap1, smooth=smooth)


def rounded_box(bm, center, axes, half, bevel, segs=3):
    """box with rounded edges: axes = (ex, ey, ez) unit vectors, half = (hx, hy, hz)"""
    c = Vector(center); ex, ey, ez = (Vector(a) for a in axes)
    res = bmesh.ops.create_cube(bm, size=2.0)
    vs = res["verts"]
    for v in vs:
        p = v.co.copy(); v.co = c + ex * (p.x * half[0]) + ey * (p.y * half[1]) + ez * (p.z * half[2])
    fs = list({f for v in vs for f in v.link_faces})
    es = list({e for f in fs for e in f.edges})
    if bevel > 0:
        r = bmesh.ops.bevel(bm, geom=es + vs, offset=bevel, segments=segs, affect="EDGES", profile=0.5, clamp_overlap=True)
        for f in r.get("faces", []): f.smooth = True
    return vs


def tube_path(bm, pts, r, seg=12, cap=True, smooth=True, uvl=None):
    P = [Vector(p) for p in pts]; n = len(P)
    T = []
    for i in range(n):
        a = (P[i] - P[i - 1]).normalized() if i > 0 else None
        b = (P[i + 1] - P[i]).normalized() if i < n - 1 else None
        T.append((a + b).normalized() if (a and b) else (a or b))
    ref = Vector((0, 0, 1)) if abs(T[0].z) < 0.9 else Vector((1, 0, 0))
    N = (ref - T[0] * ref.dot(T[0])).normalized()
    rings, s, us = [], 0.0, []
    for i in range(n):
        if i > 0: N = (N - T[i] * N.dot(T[i])).normalized(); s += (P[i] - P[i - 1]).length
        Bn = T[i].cross(N)
        rings.append([P[i] + (N * math.cos(2 * math.pi * k / seg) + Bn * math.sin(2 * math.pi * k / seg)) * r for k in range(seg)])
        us.append(s / 0.01)
    return loft(bm, rings, cap0=cap, cap1=cap, smooth=smooth, uvl=uvl, u_of=(lambda j, k: (us[j], k / seg)) if uvl else None)


def smooth_path(ctrl, step):
    """3D Catmull-Rom through control points (open)"""
    out = []
    n = len(ctrl)
    for i in range(n - 1):
        p0 = Vector(ctrl[max(0, i - 1)]); p1 = Vector(ctrl[i]); p2 = Vector(ctrl[i + 1]); p3 = Vector(ctrl[min(n - 1, i + 2)])
        m = max(1, int(math.ceil((p2 - p1).length / step)))
        for k in range(m):
            t = k / m; t2, t3 = t * t, t * t * t
            out.append(0.5 * ((2 * p1) + (-p0 + p2) * t + (2 * p0 - 5 * p1 + 4 * p2 - p3) * t2 + (-p0 + 3 * p1 - 3 * p2 + p3) * t3))
    out.append(Vector(ctrl[-1]))
    return out


# ------------------------------------------------------------------------------------------------------------------ bridge
# Outlines in units of the feet half-span F (x) and the centre height H (z, from the plate), right half, from the top corner
# down the side, along the foot and up the arch to the centre (mirrored for the left half). Holes: heart (centre) and kidneys.
BRIDGE_STYLE = {
    # Aubert-type violin / viola bridge: broad feet, low arch, ears curling down into the side cuts, heart point down, comma kidneys
    "violin": dict(
        side=[(0.985, 0.86), (0.95, 0.785), (0.885, 0.725), (0.845, 0.685), (0.862, 0.640), (0.848, 0.598), (0.79, 0.572),
              (0.70, 0.566), (0.635, 0.548), (0.618, 0.520), (0.655, 0.488), (0.725, 0.458), (0.778, 0.40), (0.838, 0.30),
              (0.90, 0.20), (0.958, 0.115), (1.0, 0.065)],
        foot_in=0.50, arch=[(0.50, 0.05), (0.475, 0.125), (0.425, 0.215), (0.325, 0.285), (0.17, 0.322), (0.0, 0.332)],
        heart=dict(z0=0.415, z1=0.63, w=0.165), kidney=dict(x=0.505, z=0.715, a=0.17, b=0.058, rot=33.0)),
    # French cello bridge: tall legs over a high arch, slimmer waist, the heart above the arch, the kidneys in the wings
    "cello": dict(
        side=[(0.99, 0.875), (0.955, 0.80), (0.87, 0.742), (0.808, 0.703), (0.835, 0.665), (0.832, 0.628), (0.772, 0.604),
              (0.668, 0.598), (0.602, 0.582), (0.585, 0.556), (0.62, 0.531), (0.682, 0.505), (0.735, 0.44), (0.805, 0.33),
              (0.875, 0.22), (0.945, 0.12), (1.0, 0.062)],
        foot_in=0.585, arch=[(0.585, 0.05), (0.56, 0.15), (0.505, 0.27), (0.40, 0.37), (0.22, 0.428), (0.0, 0.447)],
        heart=dict(z0=0.515, z1=0.70, w=0.13), kidney=dict(x=0.462, z=0.765, a=0.145, b=0.046, rot=26.0)),
}


def bridge_outline(style, F, H, Wt, P0, crown, notches, plate, step):
    """2D loops (x, z) in metres: outer CCW, holes CW. crown(x) = top line; notches [(x, zc, r)] string seats; plate(x) = plate z"""
    S = BRIDGE_STYLE[style]
    sx = lambda X: X * F
    sz = lambda Z: P0 + Z * H
    # the side's upper part is rescaled so it meets the crown 3 % of H below the crown's end (no zigzag at the top corners)
    zt = (crown(Wt * 0.985) - P0) / H - 0.03
    s0 = S["side"][0][1]
    side = [(X, (0.55 + (Z - 0.55) * (zt - 0.55) / (s0 - 0.55)) if Z > 0.55 else Z) for X, Z in S["side"]]
    right = [(sx(X), sz(Z)) for X, Z in side]
    right[0] = (Wt * 0.985, sz(zt))
    fo, fi = F, S["foot_in"] * F
    foot = [(fo, plate(fo) - 0.0004), (fi, plate(fi) - 0.0004)]
    arch = [(sx(X), sz(Z)) for X, Z in S["arch"]]
    # right half from the corner down; the left half mirrored; dense with Catmull-Rom; corners at the feet
    half = right + foot + arch                                     # ends at (0, arch top)
    left = [(-x, z) for x, z in reversed(half[:-1])]
    pts = half + left                                              # right corner -> down -> foot -> arch -> centre -> left arch -> left foot -> up -> left corner
    sharp = set()
    for i, p in enumerate(pts):
        if p in foot or (-p[0], p[1]) in foot: sharp.add(i)
    body = catmull(pts, closed=False, step=step, sharp=sharp)
    # crown from the left corner back to the right corner (x decreasing would close CW; we go right-to-left at the top = CCW)
    xl, xr = -Wt * 0.985, Wt * 0.985
    nC = max(40, int((xr - xl) / (step * 0.5)))
    top = []
    for k in range(nC + 1):
        x = xl + (xr - xl) * k / nC
        z = crown(x)
        for (xs_, zc, r) in notches:
            dx = x - xs_
            if abs(dx) < r: z = min(z, zc - math.sqrt(r * r - dx * dx))
        top.append((x, z))
    # corners: round the joins between the side and the crown
    rc = lambda a, b, c: catmull([a, b, c], closed=False, step=step)[1:-1]
    loopL = body + top[1:-1]
    loopL = loopL[::-1]                                            # body went right->left along the bottom = CW; reverse to CCW
    if area2(loopL) < 0: loopL = loopL[::-1]
    # holes
    holes = []
    hz0, hz1, hw = S["heart"]["z0"], S["heart"]["z1"], S["heart"]["w"]
    heart = []
    for k in range(72):
        t = 2 * math.pi * k / 72
        hx = 16 * math.sin(t) ** 3; hy = 13 * math.cos(t) - 5 * math.cos(2 * t) - 2 * math.cos(3 * t) - math.cos(4 * t)
        heart.append((hx / 16 * hw * F, sz(hz0 + (hy + 17) / 29 * (hz1 - hz0))))
    holes.append(heart)
    K = S["kidney"]
    for sgn in (1, -1):
        kid = []
        rot = math.radians(K["rot"]) * sgn
        cx, cz = sgn * K["x"] * F, sz(K["z"])
        a, b = K["a"] * F, K["b"] * F
        for k in range(56):
            t = 2 * math.pi * k / 56
            px, pz = a * math.cos(t), b * (1 + 0.45 * math.cos(t)) * math.sin(t)
            px *= sgn
            kid.append((cx + px * math.cos(rot) - pz * math.sin(rot), cz + px * math.sin(rot) + pz * math.cos(rot)))
        holes.append(kid)
    holes = [resample(h, step * 0.8) for h in holes]
    for it in range(16):                                           # round the heart's cusps a little (clean offsets)
        holes = [[((h[i - 1][0] + h[(i + 1) % len(h)][0]) * 0.25 + h[i][0] * 0.5, (h[i - 1][1] + h[(i + 1) % len(h)][1]) * 0.25 + h[i][1] * 0.5) for i in range(len(h))]
                 if (j == 0 or it < 4) else h for j, h in enumerate(holes)]
    holes = [h if area2(h) < 0 else h[::-1] for h in holes]       # CW
    return loopL, holes


def build_bridge(bm, uvl, outer, holes, y_tail, thick_of_z, bevel, spacing, foot_z, plate_xy, uv_of):
    """extrude the 2D outline: tail-side face flat at y_tail, board-side face at y_tail + thick(z); rounded edges (bevel);
    the feet's bottoms follow the plate (plate_xy(x, y)) below foot_z"""
    loops = [outer] + holes
    ins = [offset(L, bevel) for L in loops]                       # left offset = into the material for CCW outer / CW holes
    face_rings = {}
    def yb_(z): return y_tail + thick_of_z(z)
    allrings = []
    for L, I in zip(loops, ins):
        A = [Vector((x, y_tail, z)) for x, z in I]
        Bq = [Vector((x, y_tail + 0.75 * bevel, z)) for x, z in L]
        C = [Vector((x, yb_(z) - 0.75 * bevel, z)) for x, z in L]
        D = [Vector((x, yb_(z), z)) for x, z in I]
        allrings.append(loft(bm, [A, Bq, C, D], cap0=False, cap1=False))
    # faces: triangulate the inset region once, reuse for both sides
    pts, tris, nb = fill_region(ins[0], ins[1:], spacing)
    for side in (0, 3):
        vv = []
        off = 0; bmap = {}
        for li, I in enumerate(ins):
            for k in range(len(I)): bmap[off + k] = allrings[li][side][k]
            off += len(I)
        for i, (x, z) in enumerate(pts):
            vv.append(bmap[i] if i in bmap else bm.verts.new((x, y_tail if side == 0 else yb_(z), z)))
        for a, b, c in tris:
            try:
                f = bm.faces.new((vv[a], vv[c], vv[b]) if side == 0 else (vv[a], vv[b], vv[c])); f.smooth = True
            except ValueError: pass
    bmesh.ops.remove_doubles(bm, verts=bm.verts, dist=1e-7)
    # feet on the plate
    for v in bm.verts:
        if v.co.z < foot_z: v.co.z = plate_xy(v.co.x, v.co.y) - 0.0001
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    for f in bm.faces:
        for l in f.loops: l[uvl].uv = uv_of(l.vert.co)


# --------------------------------------------------------------------------------------------------------------------- nut
def build_nut(bm, uvl, y0, thick, hw, top_base, glue, strings, nx_step, nv=18, end_round=0.0015):
    """nut with a groove for every string: top(x, v) = top_base(x, v) (v 0 at the board, 1 at the pegbox side) lowered by each
    string's groove (radius 1.08 r, its centre on the string line); the ends rounded; strings = [(x, z_front, z_back, r)]"""
    xs = []
    n = int(math.ceil(2 * hw / nx_step))
    for k in range(n + 1): xs.append(-hw + 2 * hw * k / n)
    def top(x, v):
        z = top_base(x, v)
        e = abs(x) - (hw - end_round)
        if e > 0: z -= end_round - math.sqrt(max(0.0, end_round * end_round - e * e))
        for (sx, zf, zb, r) in strings:
            zc = zf + (zb - zf) * v; rg = 1.08 * r; dx = abs(x - sx)
            if dx < 1.7 * rg:
                g = zc - math.sqrt(rg * rg - dx * dx) if dx < rg else zc
                # a little chamfer at the groove's lips
                if dx >= rg: g = zc + (dx - rg) * 1.2 - 0.0
                z = min(z, g)
        return z
    rings = []
    for j in range(nv + 1):
        v = j / nv; y = y0 + thick * v
        zb = glue(y)
        ring = [Vector((x, y, top(x, v))) for x in xs] + [Vector((hw, y, zb)), Vector((-hw, y, zb))]
        rings.append(ring)
    R = loft(bm, rings, cap0=True, cap1=True)
    for j in range(len(R) - 1):
        pass
    uv_box(bm, uvl, 0.1)


# --------------------------------------------------------------------------------------------------------------- tailpiece
def tail_frame(top_of, y):
    """local frame on the tailpiece's top centre line at y: t towards the tail end (-y along the top), n up, b = across"""
    d = 0.001
    p0 = Vector((0, y, top_of(0, y))); p1 = Vector((0, y - d, top_of(0, y - d)))
    t = (p1 - p0).normalized(); b = Vector((1, 0, 0)); n = b.cross(t).normalized()
    if n.z < 0: n = -n
    return p0, t, b, n


def build_tailpiece(bm, uvl, P):
    """P: y_top, y_bot, hw(y), top(x, y) (top surface), under(y), crown radius, edge radius re; returns nothing (fills bm)"""
    ys = []
    n = 140
    for k in range(n + 1):
        s = k / n; s = 0.5 - 0.5 * math.cos(math.pi * s)          # denser at both ends
        ys.append(P["y_bot"] + (P["y_top"] - P["y_bot"]) * s)
    rings = []
    na, re = 26, P["re"]
    for y in ys:
        hw = max(1e-5, P["hw"](y)); zu = P["under"](y)
        r_ = min(re, 0.45 * hw)
        ring = []
        # bottom (flat) from -hw to hw (a few points), then the right edge up, the top arc from right to left, the left edge down
        ring.append(Vector((-hw + r_ * 0.3, y, zu))); ring.append(Vector((hw - r_ * 0.3, y, zu)))
        zt_r = P["top"](hw - r_, y); zt_l = P["top"](-hw + r_, y)
        for k in range(1, 6):
            a = -math.pi / 2 + math.pi / 2 * k / 5
            ring.append(Vector((hw - r_ + r_ * math.cos(a), y, zu + r_ * 0.3 + (zt_r - zu - r_ * 0.3) * (0.5 + 0.5 * math.sin(a)) if k < 5 else zt_r - r_ * 0.0)))
        for k in range(1, na):
            x = (hw - r_) - 2 * (hw - r_) * k / na
            ring.append(Vector((x, y, P["top"](x, y))))
        for k in range(0, 5):
            a = math.pi / 2 - math.pi / 2 * k / 5
            ring.append(Vector((-hw + r_ - r_ * math.cos(a), y, zu + r_ * 0.3 + (zt_l - zu - r_ * 0.3) * (0.5 + 0.5 * math.sin(a)))))
        rings.append(ring)
    loft(bm, rings, cap0=True, cap1=True)
    uv_box(bm, uvl, 0.1)


def build_fret(bm, uvl, y_crest, depth, hw, z_top, base_of, seg_x=40):
    """the tailpiece's fret: crest at y_crest (strings break over its back edge), sloping down towards the bridge over depth"""
    prof = [(-0.25, -1.0), (-0.0, -0.12), (0.06, 0.0), (0.25, -0.05), (0.55, -0.3), (1.0, -1.0)]   # (along/depth, height share)
    rings = []
    for k in range(seg_x + 1):
        x = -hw + 2 * hw * k / seg_x
        e = 1 - max(0.0, (abs(x) - (hw - 0.0015)) / 0.0015)
        ring = []
        for a, h in prof:
            y = y_crest + a * depth
            base = base_of(x, y) - 0.0004
            zt = z_top if h > -0.99 else base
            ring.append(Vector((x, y, base + (zt - base) * (1 + h if h > -0.99 else 0) * max(0.25, e) if h > -0.99 else base)))
        rings.append(ring)
    loft(bm, rings, closed_ring=False, cap0=True, cap1=True)
    uv_box(bm, uvl, 0.1)


def build_fine_tuner(bm, H, t, b, n, s, ball_r):
    """Hill-style fine tuner (lever under a knurled screw) with its hook at H (where the string's ball end sits); frame t (towards
    the tail end, along the tailpiece top), b across, n up; s = size (1 = cello). Returns the screw's top point."""
    mm = 0.001 * s
    P = lambda a, c, d: H + t * (a * mm) + b * (c * mm) + n * (d * mm)
    # base plate and cheeks
    rounded_box(bm, P(10.5, 0, -2.0), (t, b, n), (12.5 * mm, 4.4 * mm, 0.7 * mm), 0.5 * mm)
    for sg in (-1, 1):
        rounded_box(bm, P(11.0, sg * 3.6, 1.2), (t, b, n), (9.5 * mm, 0.65 * mm, 3.0 * mm), 0.45 * mm)
    # screw boss across the cheek tops, the threaded shaft, the knurled knob with a domed top
    rounded_box(bm, P(17.5, 0, 4.0), (t, b, n), (2.6 * mm, 4.3 * mm, 1.0 * mm), 0.5 * mm)
    cyl(bm, P(17.5, 0, 4.5), P(17.5, 0, 7.5), 1.6 * mm, seg=16)
    kp = [(0.0, 3.6), (0.06, 4.4), (0.15, 4.5), (0.85, 4.5), (0.92, 4.25), (1.0, 3.2)]
    cyl(bm, P(17.5, 0, 7.3), P(17.5, 0, 13.3), 4.5 * mm, seg=48, flutes=24, flute_depth=0.35 * mm,
        profile=[(a, r * mm) for a, r in kp])
    dome = [(0, 3.2), (0.4, 2.6), (0.75, 1.6), (1.0, 0.01)]
    cyl(bm, P(17.5, 0, 13.3), P(17.5, 0, 14.4), 3.2 * mm, seg=32, profile=[(a, r * mm) for a, r in dome], cap1=False)
    # lever: from the hook (front, raised prong) to under the screw; pivot pin with domed heads on the cheeks
    lev = [P(-0.8, 0, 0.6), P(1.2, 0, -0.6), P(5.0, 0, -0.2), P(9.0, 0, 0.8), P(14.0, 0, 1.8), P(17.5, 0, 2.2)]
    for a_, b_ in zip(lev, lev[1:]):
        d = (b_ - a_)
        rounded_box(bm, (a_ + b_) / 2, (d.normalized(), b, d.normalized().cross(b).normalized() * -1), (d.length / 2 + 0.4 * mm, 1.3 * mm, 0.75 * mm), 0.3 * mm, 2)
    # hook prong in front of the ball
    rounded_box(bm, P(-1.6, 0, 1.6), (t, b, n), (0.55 * mm, 1.3 * mm, 1.9 * mm), 0.3 * mm, 2)
    cyl(bm, P(8.0, -4.6, 1.6), P(8.0, 4.6, 1.6), 0.9 * mm, seg=16)
    for sg in (-1, 1):
        cyl(bm, P(8.0, sg * 4.25, 1.6), P(8.0, sg * 4.75, 1.6), 1.25 * mm, 0.6 * mm, seg=16)
    return P(17.5, 0, 14.4)


def ball_end(bm, c, r):
    res = bmesh.ops.create_uvsphere(bm, u_segments=16, v_segments=10, radius=r)
    for v in res["verts"]: v.co += Vector(c)
    for f in {f for v in res["verts"] for f in v.link_faces}: f.smooth = True


# ------------------------------------------------------------------------------------------------- saddle, button, endpin
def build_saddle(bm, uvl, y_edge, depth, hw, h, plate_xy, edge_z):
    """ebony saddle across the lower edge: from the edge (y_edge) into the plate over depth; rounded top, bevelled ends"""
    rings = []
    nx = 36
    for k in range(nx + 1):
        x = -hw + 2 * hw * k / nx
        e = abs(x) / hw; hh = h * (1 - max(0.0, (e - 0.8) / 0.2) ** 1.5 * 0.85)
        ring = []
        for a, f in ((-0.02, 0.0), (0.0, 0.55), (0.15, 0.92), (0.4, 1.0), (0.7, 0.92), (0.92, 0.5), (1.0, 0.0)):
            y = y_edge + a * depth
            z0 = plate_xy(x, max(y, y_edge + 0.0005)) if a > 0 else edge_z(x)
            ring.append(Vector((x, y, z0 - 0.0003 + hh * f)))
        rings.append(ring)
    loft(bm, rings, closed_ring=False, cap0=True, cap1=True)
    uv_box(bm, uvl, 0.1)


def build_end_button(bm, c, axis, s):
    """violin / viola end button: the head (dome with a bead) outside the rib, along `axis` (out of the rib)"""
    mm = 0.001 * s; a = Vector(axis).normalized(); c = Vector(c)
    prof = [(0.0, 3.0), (0.25, 3.0), (0.32, 3.6), (0.40, 5.2), (0.55, 5.3), (0.72, 5.0), (0.86, 4.0), (0.95, 2.4), (1.0, 0.01)]
    cyl(bm, c - a * (3 * mm), c + a * (9.5 * mm), 3 * mm, seg=36, profile=[(t, r * mm) for t, r in prof], cap1=False)
    return c + a * (2.8 * mm)            # the neck (where the tail gut loops round)


def build_endpin_socket(bm, c, axis, s=1.0):
    """cello endpin socket: ebony plug (cone) out of the rib, a nickel collar, a knurled thumb screw on +x; returns parts per material"""
    mm = 0.001 * s; a = Vector(axis).normalized(); c = Vector(c)
    plug = bmesh.new(); metal = bmesh.new()
    prof = [(0.0, 16.5), (0.1, 16.5), (0.18, 15.6), (0.85, 13.2), (0.93, 12.6), (1.0, 12.0)]
    cyl(plug, c - a * (4 * mm), c + a * (22 * mm), 1, seg=48, profile=[(t, r * mm) for t, r in prof])
    cp = [(0.0, 12.4), (0.12, 13.0), (0.88, 13.0), (1.0, 12.0)]
    cyl(metal, c + a * (21 * mm), c + a * (29 * mm), 1, seg=48, profile=[(t, r * mm) for t, r in cp])
    cyl(metal, c + a * (28.8 * mm), c + a * (31 * mm), 6.2 * mm, 5.6 * mm, seg=40)
    side = Vector((1, 0, 0)); cs = c + a * (25 * mm)
    cyl(metal, cs + side * (12.5 * mm), cs + side * (17.5 * mm), 2.4 * mm, seg=20)
    kp = [(0.0, 5.0), (0.08, 6.6), (0.9, 6.6), (1.0, 5.6)]
    cyl(metal, cs + side * (17.0 * mm), cs + side * (24.0 * mm), 1, seg=48, flutes=20, flute_depth=0.45 * mm, profile=[(t, r * mm) for t, r in kp])
    return plug, metal, c + a * (12 * mm)


def build_endpin(rod_d, rod_len, point_len):
    """SM_CelloEndpin in the cello's mesh axes with the TIP at the origin, the rod along +y: point, rod, rubber cap slid up"""
    point, rod, rubber = bmesh.new(), bmesh.new(), bmesh.new()
    r = rod_d / 2
    pp = [(0.0, 0.0002), (0.08, 0.0011), (0.45, 0.0032), (0.82, 0.0045), (1.0, r * 0.98)]
    cyl(point, (0, 0, 0), (0, point_len, 0), 1, seg=32, profile=pp, cap0=False)
    cyl(rod, (0, point_len - 0.0005, 0), (0, rod_len, 0), r, seg=40, rings=2)
    # threaded steel collar where the point screws in
    cyl(rod, (0, point_len - 0.0015, 0), (0, point_len + 0.006, 0), 1, seg=40, profile=[(0, r * 1.02), (0.15, r * 1.12), (0.85, r * 1.12), (1, r * 1.02)])
    rp = [(0.0, r * 1.05), (0.04, 0.0085), (0.12, 0.0105), (0.5, 0.0112), (0.88, 0.0105), (0.96, 0.0085), (1.0, r * 1.05)]
    cyl(rubber, (0, 0.040, 0), (0, 0.062, 0), 1, seg=40, profile=rp)
    return point, rod, rubber

"""[look-inst] Rebuild the Meshy instrument BODY corpus (plates + ribs) as a clean, symmetric, smooth surface; keep neck / heel / pegbox /
scroll (deduped, smoothed normals); violin / viola get a Guarneri-style chinrest (bl_inst_chinrest.py). All other slots untouched.

  1) blender -b <kind>_built.blend -P bl_inst_dump.py -- <kind> <work> <size>      (height maps of the body slot, albedo)
  2) venv python bl_inst_plan2d.py <kind> <work>                                   (outline, purfling, f-holes, arching fields)
  3) blender -b T:/unreal/musician/instrument/<kind>/<kind>_built.blend -P bl_inst_remesh.py -- <kind> <work> <out>
     -> <out>/<kind>_r2.blend, <out>/SM_<Kind>.fbx, <out>/<kind>_verify.json

Corpus: top / back plate = constrained Delaunay triangulation (crest loop, purfling loops, f-holes, hex fill at h_fill) lifted onto the
smooth arching (A_top / A_bot + fluting channel); one swept ring per outline point carries the rounded plate edges, the overhang
underside and the vertical rib. F-holes are open with a plate-thickness wood wall and a closed dark pocket (slot M_<Kind>_FHole).
Purfling faces and the rest of the corpus get UVs inside uniform near-black / wood-coloured texel patches of the Meshy albedo
(the Unreal wood shader uses the albedo only as an ebony mask)."""
import bpy, bmesh, sys, os, json, math
import numpy as np
from mathutils import Vector
from mathutils.bvhtree import BVHTree
from mathutils.kdtree import KDTree
from mathutils.geometry import delaunay_2d_cdt

A = sys.argv[sys.argv.index("--") + 1:]
KIND, WORK, OUT = A[0], A[1], A[2]
KC = KIND.capitalize()
S = {"violin": 1.0, "viola": 1.14, "cello": 2.1}[KIND]
os.makedirs(OUT, exist_ok=True)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
REPO = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", ".."))
SPEC = json.load(open(os.path.join(REPO, "tools", "musician", "instruments", f"{KIND}.json")))
PL = np.load(f"{WORK}/{KIND}_plan.npz")
P = json.loads(str(PL["params"]))
xs, ys, Atop0, Abot = PL["xs"], PL["ys"], PL["Atop"].astype(float), PL["Abot"].astype(float)
xf, yf, SD = PL["xf"], PL["yf"], PL["SD"].astype(float)
T_EDGE, OV, CREST = P["edge_th"], P["overhang"], P["crest"]
LOG = {"kind": KIND}

def bil(F, gx, gy, pts):
    pts = np.asarray(pts, float).reshape(-1, 2)
    fx = (pts[:, 0] - gx[0]) / (gx[1] - gx[0]); fy = (pts[:, 1] - gy[0]) / (gy[1] - gy[0])
    i = np.clip(np.floor(fx).astype(int), 0, len(gx) - 2); j = np.clip(np.floor(fy).astype(int), 0, len(gy) - 2)
    u = np.clip(fx - i, 0, 1); v = np.clip(fy - j, 0, 1)
    return (F[j, i] * (1 - u) * (1 - v) + F[j, i + 1] * u * (1 - v) + F[j + 1, i] * (1 - u) * v + F[j + 1, i + 1] * u * v)
def sd(p): return bil(SD, xf, yf, p)
GYs, GXs = np.gradient(SD, yf[1] - yf[0], xf[1] - xf[0])
def to_level(p, lv, it=4):
    p = np.array(p, float)
    for _ in range(it):
        g = np.stack([bil(GXs, xf, yf, p), bil(GYs, xf, yf, p)], 1)
        gn = np.maximum((g ** 2).sum(1), 1e-6)
        p = p - ((sd(p) - lv) / gn)[:, None] * g
    return p

# ------------------------------------------------------------------ mesh + bookkeeping
ob = bpy.data.objects[f"SM_{KC}"]; me = ob.data
MW0 = [list(r) for r in ob.matrix_world]
names = [m.name for m in me.materials]
BODY = names.index(f"M_{KC}_Body")
def slot_stats(mesh):
    n = len(mesh.polygons); fi = np.empty(n, np.int32); mesh.polygons.foreach_get("material_index", fi)
    co = np.empty(len(mesh.vertices) * 3); mesh.vertices.foreach_get("co", co); co = co.reshape(-1, 3)
    out = {}
    for k, m in enumerate(mesh.materials):
        f = np.where(fi == k)[0]
        vs = sorted({v for i in f for v in mesh.polygons[i].vertices})
        c = co[vs] if vs else np.zeros((0, 3))
        out[m.name] = {"faces": int(len(f)), "verts": len(vs), "co": c[np.lexsort(c.T[::-1])] if len(c) else c}
    return out, co
ST0, CO0 = slot_stats(me)
B0 = [CO0.min(0).tolist(), CO0.max(0).tolist()]
cn0 = np.array([c.vector[:] for c in me.corner_normals])
lstart0 = np.empty(len(me.polygons), np.int32); me.polygons.foreach_get("loop_start", lstart0)

# ------------------------------------------------------------------ albedo texel patches (ebony mask / wood)
img = next(n.image for n in me.materials[BODY].node_tree.nodes if n.type == "TEX_IMAGE" and n.image and n.image.name == "Image_0")
IW, IH = img.size
px = np.empty(IW * IH * 4, np.float32); img.pixels.foreach_get(px); px = px.reshape(IH, IW, 4)[..., :3]
if img.colorspace_settings.name.lower().startswith("srgb") and not img.is_float:
    px = np.where(px <= 0.04045, px / 12.92, ((px + 0.055) / 1.055) ** 2.4)     # Image.pixels are the stored (sRGB-encoded) values
lum = 0.2126 * px[..., 0] + 0.7152 * px[..., 1] + 0.0722 * px[..., 2]      # linear, as the Unreal shader sees it
def patch(cond, win=12):
    import numpy.lib.stride_tricks as st
    L = lum[::2, ::2]; C = cond[::2, ::2].astype(np.float32)
    k = win // 2
    win_ = st.sliding_window_view(L, (k, k)); wc = st.sliding_window_view(C, (k, k))
    sc = wc.mean((2, 3)); sdv = win_.std((2, 3))
    score = np.where(sc > 0.999, -sdv, -9)
    j, i = np.unravel_index(np.argmax(score), score.shape)
    cy, cx = (j + k / 2) * 2, (i + k / 2) * 2
    return (cx + 0.5) / IW, (cy + 0.5) / IH, float(L[j:j + k, i:i + k].mean()), (k * 2 - 4) / IW
blk = patch(lum < 0.010); wood = patch((lum > 0.09) & (lum < 0.30))
LOG["texels"] = {"black_uv": blk[:2], "black_lum": blk[2], "wood_uv": wood[:2], "wood_lum": wood[2], "image": [IW, IH]}
def uv_for(p, black):
    c = blk if black else wood; half = c[3] * 0.4
    # tiny, non-degenerate mapping (mikktspace needs area): +-half texels across the corpus
    return (c[0] + (p[0] / 0.25 / S) * half, c[1] + (p[1] / 0.45 / S - 0.4) * half)

# ------------------------------------------------------------------ plate constraints: bridge feet (and saddle) sit on the new top
co = CO0
n = len(me.polygons); fi = np.empty(n, np.int32); me.polygons.foreach_get("material_index", fi)
vn = np.empty(len(me.vertices) * 3); me.vertices.foreach_get("normal", vn); vn = vn.reshape(-1, 3)
def slot_verts(name):
    k = names.index(name); f = np.where(fi == k)[0]
    return np.array(sorted({v for i in f for v in me.polygons[i].vertices}))
def soles(vids, zcap):
    p = co[vids]; m = (vn[vids, 2] < -0.6) & (p[:, 2] < zcap)
    p = p[m]
    if not len(p): return p
    key = np.round(p[:, :2] / 0.0008).astype(int)
    best = {}
    for q, k in zip(p, map(tuple, key)):
        if k not in best or q[2] < best[k][2]: best[k] = q
    return np.array(list(best.values()))
bv = slot_verts("M_BridgeMaple")
feet = soles(bv, co[bv, 2].min() + 1.5e-3 * S)
outline = PL["outline"]; ymin_o = outline[:, 1].min(); ymax_o = outline[:, 1].max()
ev = slot_verts("M_Ebony"); pe = co[ev]
sadsel = ev[(pe[:, 1] < ymin_o + 0.014 * S) & (np.abs(pe[:, 0]) < 0.025 * S)]
A_at = lambda p: bil(Atop0, xs, ys, p)
feet = feet[feet[:, 2] < A_at(feet[:, :2]) + 0.8e-3 * S]          # not the bridge's underside arch between the feet
LOG["feet_soles"] = int(len(feet))
sad = soles(sadsel, 1.0)
if len(sad):
    sad = sad[(sd(sad[:, :2]) > CREST) & (np.abs(sad[:, 2] - A_at(sad[:, :2])) < 3e-3 * S)]
LOG["feet_raw_gap_mm"] = (1000 * (feet[:, 2] - A_at(feet[:, :2]))).round(2).tolist()[:4] + ["..."]
LOG["feet_raw_gap_mm_range"] = [float(1000 * (feet[:, 2] - A_at(feet[:, :2])).min()), float(1000 * (feet[:, 2] - A_at(feet[:, :2])).max())]
LOG["saddle_soles"] = int(len(sad))
if len(sad): LOG["saddle_raw_gap_mm_range"] = [float(1000 * (sad[:, 2] - A_at(sad[:, :2])).min()), float(1000 * (sad[:, 2] - A_at(sad[:, :2])).max())]
# The [instrument] build seated the exact bridge ~2.5 mm below the Meshy arch (a carved trench in the Meshy top). The plate must meet the
# feet, so the arching is lowered by a broad, gentle bump (sigma 30 mm x size, fitted at the two feet), then a small local Gaussian
# RBF (sigma 5 mm x size) takes the remaining residual of every sole point. The saddle is inset into the top edge as on a real
# instrument (its soles lie below the surface); it is not a constraint.
cons = feet
GX, GY = np.meshgrid(xs, ys)
def gfield(cx, cy, sg): return np.exp(-((GX - cx) ** 2 + (GY - cy) ** 2) / (2 * sg * sg))
def gpts(p, cx, cy, sg): return np.exp(-((p[:, 0] - cx) ** 2 + (p[:, 1] - cy) ** 2) / (2 * sg * sg))
sgb = 0.03 * S
fc = [feet[feet[:, 0] < 0].mean(0), feet[feet[:, 0] > 0].mean(0)]
Kb = np.array([[gpts(a[None, :2], b[0], b[1], sgb)[0] for b in fc] for a in fc])
rb = np.array([a[2] - A_at(a[None, :2])[0] for a in fc])
wb = np.linalg.solve(Kb, rb)
corr = sum(w_ * gfield(c_[0], c_[1], sgb) for w_, c_ in zip(wb, fc))
Atop1 = Atop0 + corr
# per foot: a tilted plane under a Gaussian window (sigma 7 mm x size), iterated; then a tiny RBF (sigma 4 mm) for the rest
corr2 = np.zeros_like(Atop1); sgw = 7e-3 * S
for it in range(8):
    for side in (-1, 1):
        ft = feet[np.sign(feet[:, 0]) == side]; c_ = ft[:, :2].mean(0)
        r = ft[:, 2] - bil(Atop1 + corr2, xs, ys, ft[:, :2])
        lo = r <= np.percentile(r, 60)                   # the contact (lower envelope); chamfers / lifted ends may float
        Am = np.stack([np.ones(lo.sum()), ft[lo, 0] - c_[0], ft[lo, 1] - c_[1]], 1)
        a, b, c = np.linalg.lstsq(Am, r[lo], rcond=None)[0]
        corr2 += gfield(c_[0], c_[1], sgw) * (a + b * (GX - c_[0]) + c * (GY - c_[1]))
r = feet[:, 2] - bil(Atop1 + corr2, xs, ys, feet[:, :2])
LOG["feet_residual_after_planes_mm"] = [float(r.min() * 1000), float(r.max() * 1000)]
# no sole point may sit below the plate: small dips (sigma 3 mm x size) where it would
sgp = 3e-3 * S
for it in range(80):
    r = feet[:, 2] - bil(Atop1 + corr2, xs, ys, feet[:, :2])
    k = int(np.argmin(r))
    if r[k] >= -0.02e-3: break
    corr2 += (r[k] * 1.1) * gfield(feet[k, 0], feet[k, 1], sgp)
# and each foot touches: lift the plate under the lowest sole point if the foot floats
for it in range(20):
    done = True
    for side in (-1, 1):
        ft = feet[np.sign(feet[:, 0]) == side]
        r = ft[:, 2] - bil(Atop1 + corr2, xs, ys, ft[:, :2]); k = int(np.argmin(r))
        if r[k] > 0.1e-3: corr2 += r[k] * 0.9 * gfield(ft[k, 0], ft[k, 1], sgw); done = False
    if done: break
Atop = Atop1 + corr2

# tailpiece / fine-tuner undersides near the lower edge: the plate stays >= 1.2 mm below them (gentle dips, sigma 10 mm x size)
tps = soles(ev[(pe[:, 1] > ymin_o + 0.009 * S) & (pe[:, 1] < float(feet[:, 1].mean()) - 0.01 * S) & (np.abs(pe[:, 0]) < 0.03 * S)], 1.0)
need0 = bil(Atop, xs, ys, tps[:, :2]) - (tps[:, 2] - 1.2e-3 * S)
LOG["tailpiece_need0_mm"] = np.round(np.percentile(need0, [0, 50, 90, 100]) * 1000, 2).tolist()
tps = tps[need0 < 4.0e-3 * S]          # deeper ones are inset parts (saddle), not the floating tailpiece
dip = np.zeros_like(Atop); sgd = 0.016 * S
for it in range(60):
    need = bil(Atop + dip, xs, ys, tps[:, :2]) - (tps[:, 2] - 1.2e-3 * S)
    k = int(np.argmax(need))
    if need[k] <= 1e-5: break
    dip -= need[k] * 1.05 * gfield(tps[k, 0], tps[k, 1], sgd)
Atop = Atop + dip
LOG["tailpiece_dip_mm"] = float(dip.min() * 1000)
LOG["plate_correction_broad_mm"] = [float(corr.min() * 1000), float(corr.max() * 1000)]
LOG["plate_correction_local_mm"] = [float(corr2.min() * 1000), float(corr2.max() * 1000)]

def flute(d):
    return -P["flute_depth"] * np.exp(-((d - P["flute_d"]) / P["flute_w"]) ** 2)
def ztop(p, d=None):
    d = sd(p) if d is None else d
    return bil(Atop, xs, ys, p) + flute(d)
def zbot(p, d=None):
    d = sd(p) if d is None else d
    return bil(Abot, xs, ys, p) - flute(d)

# ------------------------------------------------------------------ geometry builders
V, F, FM, FUV = [], [], [], []           # verts, faces, face material keys, face "black" flags
def addv(p):
    V.append(tuple(map(float, p))); return len(V) - 1
def addf(idx, mat, black=False):
    F.append(tuple(idx)); FM.append(mat); FUV.append(black)

def pip(pts, poly):
    """point in polygon (crossing number), vectorised over pts"""
    x, y = pts[:, 0], pts[:, 1]; inside = np.zeros(len(pts), bool)
    x1, y1 = poly[:, 0], poly[:, 1]; x2, y2 = np.roll(x1, -1), np.roll(y1, -1)
    for a, b, c, d in zip(x1, y1, x2, y2):
        cond = (b > y) != (d > y)
        xi = a + (y - b) * (c - a) / ((d - b) if d != b else 1e-12)
        inside ^= cond & (x < xi)
    return inside

# outline rows of the edge sweep: profile from the top crest round the edge, under the overhang, down the rib, round the back edge
O = outline; NO = len(O)
def edge_profile():
    """list of (inward distance k, which plate 'T'/'B', dz relative to that plate's crest height) from top crest to back crest"""
    c, T = CREST, T_EDGE
    prof = []
    for ph in np.radians(np.arange(90, -91, -15)):
        prof.append((c - c * math.cos(ph), "T", -T / 2 + T / 2 * math.sin(ph)))
    prof.append(((c + OV) / 2, "T", -T)); prof.append((OV, "T", -T))
    prof.append(("rib",))
    prof.append((OV, "B", T)); prof.append(((c + OV) / 2, "B", T))
    for ph in np.radians(np.arange(-90, 91, 15)):
        prof.append((c - c * math.cos(ph), "B", T / 2 + T / 2 * math.sin(ph)))
    return prof
PROF = edge_profile()
crestT = to_level(O - CREST * PL["out_n"], CREST)
crest_pts = crestT
zcT = ztop(crest_pts, np.full(NO, CREST)); zcB = zbot(crest_pts, np.full(NO, CREST))

def plate(top):
    """CDT of one plate: crest loop (shared with the edge sweep), band, purfling loops, (f-holes), hex fill"""
    loops = [("crest", crest_pts), ("band", PL["band"]), ("pout", PL["purf_out"]), ("pin", PL["purf_in"])]
    fh = [PL[k] for k in ("fhole0", "fhole1") if k in PL.files] if top else []
    for i, c in enumerate(fh): loops.append((f"fh{i}", c))
    fill = PL["fill"]
    if not top:   # back: fill points that were removed for the f-holes are put back (hex grid, same spacing)
        h = P["h_fill"]; gx = np.arange(xs[0], xs[-1], h); gy = np.arange(ys[0], ys[-1], h * math.sqrt(3) / 2)
        pts = np.array([(x + (0.5 * h if j % 2 else 0), y) for j, y in enumerate(gy) for x in gx])
        fill = pts[sd(pts) > P["purf_in"] + P["purf_w"] + 0.6 * h]
    verts = []; edges = []; ranges = {}
    for nm, L in loops:
        b = len(verts); verts += [tuple(p) for p in L]; ranges[nm] = (b, len(verts))
        edges += [(b + i, b + (i + 1) % len(L)) for i in range(len(L))]
    nfix = len(verts); verts += [tuple(p) for p in fill]
    fcs = [list(range(*ranges["crest"]))] + [list(range(*ranges[f"fh{i}"])) for i in range(len(fh))]
    res = delaunay_2d_cdt([Vector(v) for v in verts], edges, fcs, 1, 1e-9, True)
    ov, oe, of_, oorig, _, oforig = res
    p2 = np.array([v[:] for v in ov])
    tris = np.array([f for f in of_ if len(f) == 3])
    tf = [set(o) for f, o in zip(of_, oforig) if len(f) == 3]
    keep = np.array([(0 in o) and not (o - {0}) for o in tf])
    cen = p2[tris].mean(1)
    LOG.setdefault("cdt_nontri", 0); LOG["cdt_nontri"] += sum(1 for f in of_ if len(f) != 3)
    tris = tris[keep]
    # map CDT verts to global ids; crest loop verts are the sweep's crest row
    gid = {}
    used = np.unique(tris)
    dd = sd(p2[used])
    zz = ztop(p2[used], dd) if top else zbot(p2[used], dd)
    for k, (vi, d_, z_) in enumerate(zip(used, dd, zz)):
        orig = oorig[vi]
        if orig and orig[0] < ranges["crest"][1]:
            gid[vi] = CREST_ROW_T[orig[0]] if top else CREST_ROW_B[orig[0]]
        else:
            gid[vi] = addv((p2[vi, 0], p2[vi, 1], z_))
    lo, hi = P["purf_in"], P["purf_in"] + P["purf_w"]
    pc = sd(cen[keep])
    for t, d_ in zip(tris, pc):
        idx = [gid[i] for i in t]
        if not top: idx = idx[::-1]
        addf(idx, "body", bool(lo - 1e-5 < d_ < hi + 1e-5))
    newpts = len(p2) - len(verts)
    fhv = {}
    for i in range(len(fh)):
        b, e = ranges[f"fh{i}"]
        inv = {oorig[vi][0]: vi for vi in range(len(p2)) if oorig[vi] and b <= oorig[vi][0] < e}
        fhv[i] = [gid[inv[j]] for j in range(b, e)]
    return {"tris": int(len(tris)), "cdt_new_points": int(newpts)}, fhv, fh

# sweep rows
rows = []
for pr in PROF:
    if pr[0] == "rib":
        zt_ = zcT - T_EDGE; zb_ = zcB + T_EDGE
        nr = max(3, int(np.ceil(np.max(zt_ - zb_) / (2.0e-3 * S))))
        P2 = to_level(O - OV * PL["out_n"], OV)
        for t in np.linspace(0, 1, nr + 1)[1:-1]:
            rows.append([addv((p[0], p[1], a + (b - a) * t)) for p, a, b in zip(P2, zt_, zb_)])
        continue
    k, which, dz = pr
    P2 = to_level(O - k * PL["out_n"], k) if k > 1e-6 else O
    zc = zcT if which == "T" else zcB
    rows.append([addv((p[0], p[1], z + dz)) for p, z in zip(P2, zc)])
CREST_ROW_T = rows[0]; CREST_ROW_B = rows[-1]
for a, b in zip(rows[:-1], rows[1:]):
    for i in range(NO):
        j = (i + 1) % NO
        addf((a[i], a[j], b[j], b[i]), "body")       # orientation fixed below (outward check)
SWEEP_FACES = len(F)
LOG["top"], fhv, fhl = plate(True)
LOG["back"], _, _ = plate(False)

# f-hole walls + dark pockets
TPL = 2.8e-3 * S ** 0.6; DEEP = 7e-3 * S
for i, ring in fhv.items():
    poly = fhl[i]; m = len(ring)
    top = np.array([V[g] for g in ring])
    r1 = [addv((p[0], p[1], p[2] - TPL)) for p in top]
    r2 = [addv((p[0], p[1], p[2] - TPL - DEEP)) for p in top]
    for a, b, mat in [(ring, r1, "body"), (r1, r2, "fhole")]:
        for k in range(m):
            j = (k + 1) % m
            addf((a[k], b[k], b[j], a[j]), mat)
    c = addv((*poly.mean(0), float(top[:, 2].mean() - TPL - DEEP)))
    for k in range(m):
        addf((r2[k], c, r2[(k + 1) % m]), "fhole")

# ------------------------------------------------------------------ chinrest
CHIN = None
if KIND in ("violin", "viola") and "--nochin" not in A:
    import importlib, bl_inst_chinrest
    importlib.reload(bl_inst_chinrest)
    CHIN = bl_inst_chinrest.build(KIND, S, SPEC, ztop, zbot, sd, O, PL["out_n"], OV, T_EDGE, co, names, fi, me, LOG)
    base = len(V)
    V += CHIN["V"]
    for f, m in zip(CHIN["F"], CHIN["M"]): addf(tuple(base + i for i in f), m)

# ------------------------------------------------------------------ assemble the new corpus mesh (separate object first: orientation + BVH)
cm = bpy.data.meshes.new("corpus"); cm.from_pydata(V, [], F); cm.update()
FMk = {"body": 0, "fhole": 1, "chin": 2, "metal": 3}
cm.polygons.foreach_set("material_index", np.array([FMk[m] for m in FM], np.int32))
ba = cm.attributes.new("blk", "INT", "FACE"); ba.data.foreach_set("value", np.array(FUV, np.int32))
cbm = bmesh.new(); cbm.from_mesh(cm)
bmesh.ops.recalc_face_normals(cbm, faces=cbm.faces[:])      # each part is closed: consistent outward orientation
cbm.faces.ensure_lookup_table()
seen = set(); flipped = 0; LOG["islands"] = 0
for f0 in cbm.faces:
    if f0.index in seen: continue
    isl = []; stack = [f0]; seen.add(f0.index)
    while stack:
        f = stack.pop(); isl.append(f)
        for e in f.edges:
            for g in e.link_faces:
                if g.index not in seen: seen.add(g.index); stack.append(g)
    vol = 0.0
    for f in isl:
        vs_ = [v.co for v in f.verts]
        for k_ in range(1, len(vs_) - 1): vol += vs_[0].dot(vs_[k_].cross(vs_[k_ + 1])) / 6
    LOG["islands"] += 1
    if vol < 0:
        flipped += 1
        for f in isl: f.normal_flip()
LOG["islands_flipped"] = flipped
LOG["corpus_signed_volume_l"] = float(cbm.calc_volume(signed=True) * 1000)
cbm.to_mesh(cm); cbm.free(); cm.update()
blkv = np.empty(len(cm.polygons), np.int32); cm.attributes["blk"].data.foreach_get("value", blkv)
cmat = np.empty(len(cm.polygons), np.int32); cm.polygons.foreach_get("material_index", cmat)
LOG["corpus_faces"] = len(cm.polygons)
corp_ob = bpy.data.objects.new("corpus", cm); bpy.context.collection.objects.link(corp_ob)
cco = np.array([v.co[:] for v in cm.vertices])
CB = BVHTree.FromPolygons([Vector(c) for c in cco], [list(p.vertices) for p in cm.polygons])
# boundary edges of the new parts
cbm = bmesh.new(); cbm.from_mesh(cm)
LOG["corpus_boundary_edges"] = sum(1 for e in cbm.edges if e.is_boundary)
LOG["corpus_nonmanifold_edges"] = sum(1 for e in cbm.edges if not e.is_manifold)
LOG["dbg_bad_edges"] = [[round(c, 5) for c in ((e.verts[0].co + e.verts[1].co) / 2)] + [len(e.link_faces)] for e in cbm.edges if not e.is_manifold][:40]
cbm.free()

# ------------------------------------------------------------------ which Meshy body faces stay (neck, heel, pegbox, scroll, pegs)
bfaces = np.where(fi == BODY)[0]
fcen = np.empty(n * 3); me.polygons.foreach_get("center", fcen); fcen = fcen.reshape(-1, 3)
fnrm = np.empty(n * 3); me.polygons.foreach_get("normal", fnrm); fnrm = fnrm.reshape(-1, 3)
c2 = fcen[bfaces]
dd = sd(c2[:, :2]); zt_ = ztop(c2[:, :2]); zb_ = zbot(c2[:, :2])
inside = ((dd > OV) & (c2[:, 2] < zt_) & (c2[:, 2] > zb_)) | ((dd > 0) & (((c2[:, 2] < zt_) & (c2[:, 2] > zt_ - T_EDGE)) | ((c2[:, 2] > zb_) & (c2[:, 2] < zb_ + T_EDGE))))
near = np.zeros(len(bfaces), bool)
for k, (c_, n_) in enumerate(zip(c2, fnrm[bfaces])):
    loc, nn, _, dist = CB.find_nearest(Vector(c_))
    if loc is not None and dist < 1.2e-3 * S and abs(Vector(n_).dot(nn)) > 0.6: near[k] = True
zone = c2[:, 1] > ymax_o - 0.035 * S
keep = zone & ~inside & ~near
kill = set(bfaces[~keep].tolist())
LOG["meshy_body_faces"] = int(len(bfaces))
_bm = bmesh.new(); _bm.from_mesh(me); LOG["input_body_boundary"] = sum(1 for e in _bm.edges if e.is_boundary and e.link_faces[0].material_index == BODY); _bm.free(); LOG["meshy_kept_faces"] = int(keep.sum())

# dedupe remnants among kept faces (round-1 rule)
kept = bfaces[keep]
polys = [me.polygons[i] for i in kept]
tree = BVHTree.FromPolygons([v.co.copy() for v in me.vertices], [list(p.vertices) for p in polys])
dup = 0
for k, p in enumerate(polys):
    if p.index in kill: continue
    for (loc, nrm, j, d) in tree.find_nearest_range(p.center, 0.0002):
        q = polys[j]
        if j == k or q.index in kill or set(p.vertices) & set(q.vertices): continue
        if p.normal.dot(q.normal) > 0.5: kill.add(p.index if p.area <= q.area else q.index); dup += 1
        elif p.normal.dot(q.normal) < -0.5:
            kill.add(p.index if p.area <= q.area else q.index); dup += 1
        break
LOG["neck_dedupe"] = dup

# ------------------------------------------------------------------ edit the real mesh: tag original faces, delete, append corpus
oid = me.attributes.new("oid", "INT", "FACE") if "oid" not in me.attributes else me.attributes["oid"]
oid.data.foreach_set("value", np.arange(n, dtype=np.int32))
for nm in (f"M_{KC}_FHole", f"M_{KC}_Chinrest", f"M_{KC}_ChinrestMetal"):
    if KIND == "cello" and "Chinrest" in nm: continue
    m = bpy.data.materials.get(nm) or bpy.data.materials.new(nm)
    m.use_nodes = True
    bsdf = m.node_tree.nodes.get("Principled BSDF")
    if bsdf:
        bsdf.inputs["Base Color"].default_value = {"FHole": (0.004, 0.003, 0.002, 1), "Chinrest": (0.012, 0.009, 0.008, 1),
                                                    "ChinrestMetal": (0.8, 0.8, 0.78, 1)}[nm.split("_")[-1]]
        bsdf.inputs["Roughness"].default_value = {"FHole": 0.9, "Chinrest": 0.3, "ChinrestMetal": 0.18}[nm.split("_")[-1]]
        bsdf.inputs["Metallic"].default_value = 1.0 if nm.endswith("Metal") else 0.0
    me.materials.append(m)
names2 = [m.name for m in me.materials]
SLOT = {"body": BODY, "fhole": names2.index(f"M_{KC}_FHole")}
if KIND != "cello":
    SLOT["chin"] = names2.index(f"M_{KC}_Chinrest"); SLOT["metal"] = names2.index(f"M_{KC}_ChinrestMetal")

bm = bmesh.new(); bm.from_mesh(me); bm.faces.ensure_lookup_table()
bmesh.ops.delete(bm, geom=[bm.faces[i] for i in sorted(kill)], context="FACES")
oidl = bm.faces.layers.int.get("oid")
uvl = bm.loops.layers.uv[0]
vmap = [bm.verts.new(c) for c in cco]
bm.verts.ensure_lookup_table()
for k, p in enumerate(cm.polygons):
    f = bm.faces.new([vmap[v] for v in p.vertices])
    key = ["body", "fhole", "chin", "metal"][cmat[k]]
    f.material_index = SLOT[key]
    f[oidl] = -1
    f.smooth = True
    for l in f.loops: l[uvl].uv = uv_for(l.vert.co, bool(blkv[k]) or key == "chin")
bm.to_mesh(me); bm.free(); me.update()
bpy.data.objects.remove(corp_ob)

# ------------------------------------------------------------------ normals: originals for untouched faces, smoothed for neck, auto-smooth for the corpus
n2 = len(me.polygons)
oidv = np.empty(n2, np.int32); me.attributes["oid"].data.foreach_get("value", oidv)
fi2 = np.empty(n2, np.int32); me.polygons.foreach_get("material_index", fi2)
# sharp edges by angle on the new parts (plate surfaces smooth; rib/underside, f-hole rim, chinrest creases sharp)
me.set_sharp_from_angle(angle=math.radians(48))
cnew = np.array([c.vector[:] for c in me.corner_normals])
ls2 = np.empty(n2, np.int32); me.polygons.foreach_get("loop_start", ls2)
lt2 = np.empty(n2, np.int32); me.polygons.foreach_get("loop_total", lt2)
final = cnew.copy()
old = np.where(oidv >= 0)[0]
for f in old:
    o = oidv[f]
    final[ls2[f]:ls2[f] + lt2[f]] = cn0[lstart0[o]:lstart0[o] + lt2[f]]
# kept Meshy neck faces: round-1 smoothing (area-weighted face normals within 6 mm x size, 38 deg)
neck = old[fi2[old] == BODY]
fc2 = np.empty(n2 * 3); me.polygons.foreach_get("center", fc2); fc2 = fc2.reshape(-1, 3)
fn2 = np.empty(n2 * 3); me.polygons.foreach_get("normal", fn2); fn2 = fn2.reshape(-1, 3)
fa2 = np.empty(n2); me.polygons.foreach_get("area", fa2)
kd = KDTree(len(neck))
for k, f in enumerate(neck): kd.insert(fc2[f], k)
kd.balance()
lv2 = np.empty(len(me.loops), np.int32); me.loops.foreach_get("vertex_index", lv2)
co2 = np.empty(len(me.vertices) * 3); me.vertices.foreach_get("co", co2); co2 = co2.reshape(-1, 3)
RAD = 0.006 * S; cos_t = math.cos(math.radians(38))
for f in neck:
    for li in range(ls2[f], ls2[f] + lt2[f]):
        ref = final[li]; acc = np.zeros(3)
        for (_, k, _) in kd.find_range(co2[lv2[li]], RAD):
            g = neck[k]
            if fn2[g] @ ref >= cos_t:
                acc += fn2[g] * fa2[g] * max(0.0, 1.0 - np.linalg.norm(fc2[g] - co2[lv2[li]]) / RAD) ** 2
        if acc.any(): final[li] = acc / np.linalg.norm(acc)
me.normals_split_custom_set([tuple(c) for c in final])
me.attributes.remove(me.attributes["oid"])

# ------------------------------------------------------------------ save + export (exact round-1 FBX call)
bpy.ops.object.select_all(action="DESELECT"); ob.select_set(True); bpy.context.view_layer.objects.active = ob
bpy.ops.wm.save_as_mainfile(filepath=f"{OUT}/{KIND}_r2.blend", copy=True)
fbx = f"{OUT}/SM_{KC}.fbx"
bpy.ops.export_scene.fbx(filepath=fbx, use_selection=True, object_types={"MESH"}, apply_unit_scale=True, apply_scale_options="FBX_SCALE_ALL",
                         mesh_smooth_type="FACE", use_mesh_modifiers=False, use_tspace=True, axis_forward="-Z", axis_up="Y", embed_textures=False,
                         path_mode="COPY", bake_anim=False, use_custom_props=False)

# ------------------------------------------------------------------ verification
import bl_inst_verify
importlib = __import__("importlib"); importlib.reload(bl_inst_verify)
VER = bl_inst_verify.verify(KIND, S, SPEC, me, ob, MW0, ST0, B0, names, BODY, feet, sad, cons, PL, P, LOG, CHIN, OUT, WORK)
print("REMESH", json.dumps({k: VER[k] for k in ("ok", "fails")}))

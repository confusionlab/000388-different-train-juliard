"""Build a playable instrument from its spec: the Meshy model, corrected, with a real board, nut, bridge, peg shafts, fine
tuners and round strings exactly where tools/musician/instruments/<kind>.json says they are.

  blender -b -P tools/musician/instruments/build_instrument.py -- --spec tools/musician/instruments/cello.json
          --out T:/unreal/musician/instrument/cello [--render] [--measure-only]

Steps (all in the instrument's MESH frame: the Meshy GLB as imported, Blender axes, metres):
 1. corrections (spec.build.mesh_fix / design): x scaled (body width), the neck narrowed to the board's width, the scroll
    and pegbox moved down the neck (scroll_shift) so the nut sits at the standard string length;
 2. the Meshy board, its fused string ridges, the nut, the bridge and the fused strings between the bridge and the tailpiece
    are cut away (faces entirely inside those volumes; faces that straddle a cut stay and end up inside the new parts);
 3. new parts from the spec: board (analytic surface of spec.fingerboard.model), nut with grooves, bridge (silhouette with
    heart and kidney cut-outs, tapered, its top through the string notches, its feet on the plate), peg shafts across the
    pegbox, fine tuners, and every string as a round tube along spec.build.mesh.strings[i].path (peg winding - nut - bridge -
    tailpiece), one material slot per string (M_String_<name>) with UVs along the length (u = metres / 0.01) for winding
    shaders, silk wraps at both ends;
 4. checks: the string tubes against the spec's strings (IF -> mesh), measured neck sections for build_specs.mjs;
 5. out: <out>/SM_<Kind>.fbx (one static mesh, FBX -Z forward / Y up as the other Unreal props: Unreal local
    u = 100 * diag(1, -1, 1) * b), <out>/<kind>_built.blend, <out>/<kind>_built.json (checks, sections), renders.
"""
import bpy, bmesh, json, math, os, sys, time
import numpy as np
from mathutils import Vector, Matrix
from mathutils.bvhtree import BVHTree
from mathutils.geometry import tessellate_polygon
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import parts as PT                                                     # noqa: E402  (round-2 close-up parts)

own = sys.argv[sys.argv.index("--") + 1:]
opt = lambda k, d=None: own[own.index(k) + 1] if k in own else d
SPEC = json.load(open(opt("--spec"), encoding="utf-8"))
OUT = opt("--out"); os.makedirs(OUT, exist_ok=True)
KIND = SPEC["kind"]; KINDC = KIND[0].upper() + KIND[1:]
D = SPEC["build"]["design"]; BM = SPEC["build"]["mesh"]; FM = SPEC["fingerboard"]["model"]; FIX = SPEC["build"]["mesh_fix"]
T0 = time.time()
log = lambda *a: print(f"[inst {time.time() - T0:6.1f}s]", *a, flush=True)


def lin(rows, k):
    if k <= rows[0][0]: return rows[0][1]
    if k >= rows[-1][0]: return rows[-1][1]
    for a, b in zip(rows, rows[1:]):
        if k <= b[0]:
            t = (k - a[0]) / (b[0] - a[0]); return a[1] + (b[1] - a[1]) * t


def smoothstep(t):
    t = min(1.0, max(0.0, t)); return t * t * (3 - 2 * t)


def board_z(x, y):
    span = FM["nut_y"] - FM["end_y"]; s = (FM["nut_y"] - y) / span
    R = FM["radius"]; xx = max(-0.98 * R, min(0.98 * R, x))
    rel = FM["relief"] * math.sin(math.pi * s) if 0 < s < 1 else 0.0
    return FM["z_ref"] + FM["slope"] * (y - FM["y_ref"]) - rel - (R - math.sqrt(R * R - xx * xx))


def board_hw(y):
    s = min(1.0, max(0.0, (FM["nut_y"] - y) / (FM["nut_y"] - FM["end_y"])))
    return 0.5 * (D["board"]["w_nut"] + (D["board"]["w_end"] - D["board"]["w_nut"]) * s)


M2IF = Matrix([[SPEC["mesh_to_if"][c * 4 + r] for c in range(4)] for r in range(4)])
IF2M = M2IF.inverted()

# ------------------------------------------------------------------------------------------------------------ import
bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.ops.import_scene.gltf(filepath=SPEC["mesh"])
for o in list(bpy.data.objects):
    if o.type != "MESH": bpy.data.objects.remove(o)
ob = [o for o in bpy.data.objects if o.type == "MESH"][0]
ob.name = f"SM_{KINDC}"
me = ob.data
UVNAME = me.uv_layers.active.name
assert all(abs(ob.matrix_world[i][j] - (i == j)) < 1e-6 for i in range(4) for j in range(4))

# --------------------------------------------------------------------------------------------------- 1. corrections
co = np.zeros(len(me.vertices) * 3); me.vertices.foreach_get("co", co); co = co.reshape(-1, 3)
y0 = co[:, 1].copy()
ns = FIX["neck_scale"]
sc = np.array([FIX["scale_x"] * lin(ns, y) for y in y0])
co[:, 0] *= sc
ND = FIX.get("neck_deepen")
if ND:      # viola: the back of the neck moved down by `add` (scaled below the glue line), ramped out at the heel and before the nut
    rows = ND["rows"]
    for k in range(len(co)):
        y, z = y0[k], co[k, 2]
        if not (ND["heel_y"] - 0.002 < y < ND["nut_y"] + 0.002) or abs(co[k, 0]) > 0.03: continue
        top, back = lin([[r[0], r[1]] for r in rows], y), lin([[r[0], r[2]] for r in rows], y)
        zg = top - ND["cut"]
        if z >= zg or zg - back < 0.004: continue
        ramp = min(smoothstep((y - ND["heel_y"]) / ND["ramp_heel"]), smoothstep((ND["nut_y"] - y) / ND["ramp_top"]))
        co[k, 2] = zg - (zg - z) * (1 + ND["add"] * ramp / (zg - back))
sh = D.get("scroll_shift")
if sh:
    w = np.array([smoothstep((y - sh["from"]) / (sh["to"] - sh["from"])) for y in y0])
    co[:, 1] += w * sh["dy"]; co[:, 2] += w * sh["dz"]
WP = FIX.get("body_warp")
if WP:      # violin: the body's upper edge moved up the neck (neck stop 130 mm), the neck compressed back to the nut
    def wfun(y):
        if y <= WP["y0"] or y >= WP["y2"]: return 0.0
        return smoothstep((y - WP["y0"]) / (WP["y1"] - WP["y0"])) if y <= WP["y1"] else 1 - smoothstep((y - WP["y1"]) / (WP["y2"] - WP["y1"]))
    co[:, 1] += np.array([WP["dy"] * wfun(y) for y in y0])
me.vertices.foreach_set("co", co.ravel()); me.update()
log("corrections: x scale", FIX["scale_x"], "neck scale min %.3f" % min(r[1] for r in ns), "scroll shift", sh, "neck deepen", bool(ND), "body warp", WP)

dg = bpy.context.evaluated_depsgraph_get()
bvh = BVHTree.FromObject(ob, dg)


def hits_down(x, y, z0=1.0):
    out, o = [], Vector((x, y, z0))
    for _ in range(30):
        h = bvh.ray_cast(o, Vector((0, 0, -1)), 10)
        if h[0] is None: break
        out.append(h[0].z); o = h[0] + Vector((0, 0, -1e-5))
    return out


def ray(o, d):
    h = bvh.ray_cast(Vector(o), Vector(d).normalized(), 10)
    return None if h[0] is None else (h[0], h[3])


yn, ye, yb = BM["nut_y"], BM["end_y"], BM["bridge_y"]
K = SPEC["strings"][1]["vibrating_length"] / 0.69            # size relative to the cello (thresholds scale with it)
NUT_T = D["nut"]["thick"]; CUT = D["board"]["cut"]; HEEL = BM.get("heel_y", D["neck"]["heel_y"])
# Meshy board top along the centre (before the cut): the glue line on the neck is CUT below it
ys_neck = np.arange(HEEL - 0.006, yn + NUT_T + 0.004, 0.002)
mtop = [[float(y), hits_down(0, float(y))[0]] for y in ys_neck]
glue = lambda y: lin(mtop, y) - CUT
# the top plate under the bridge feet (rows just before / after the bridge, outside it)
def plate_at(x, y):
    zs = []
    o = max(0.006, 0.011 * K)
    for dy in (-o, o):
        h = hits_down(x, yb + dy, BM["plate_z_bridge"] + 0.006 * K)
        if h: zs.append((dy, h[0]))
    if len(zs) == 2:
        t = (y - (yb - o)) / (2 * o); return zs[0][1] + (zs[1][1] - zs[0][1]) * t
    return zs[0][1] if zs else BM["plate_z_bridge"]
# plate along the centre under the board over the body (the lowest of the top-side hits above the back)
Z_PC = 0.0                                                   # set to the body's mid-depth once measured (round 2)
def plate_centre(y):
    h = [z for z in hits_down(0, y) if z > Z_PC]
    return min(h) if h else 0.0
# pegbox inner half-width at the pegs
pegw = []
for pg in D["pegs"]:
    py, pz = pg["y"] + (sh["dy"] if sh else 0), pg["z"] + (sh["dz"] if sh else 0)
    r1 = ray((0, py, pz), (1, 0, 0)); r2 = ray((0, py, pz), (-1, 0, 0))
    pegw.append([None if r1 is None else round(r1[0].x, 4), None if r2 is None else round(r2[0].x, 4)])
log("pegbox walls at the pegs (x+ / x-):", pegw)
PB = D.get("pegbox")
if PB:
    shy, shz = (sh["dy"], sh["dz"]) if sh else (0, 0)
    pb_y0 = yn + NUT_T; pb_y1 = PB["y_end"] + shy
    # inner half-width: a line through the measured walls (the far cheek of each peg: its own side is the peg hole)
    wy = np.array([pg["y"] + shy for pg in D["pegs"]]); wv = np.array([pg.get("wall", D["peg"]["inner_hw"]) for pg in D["pegs"]])
    wfit = np.polyfit(wy, wv, 1)
    pb_hw = lambda y: float(np.polyval(wfit, y))
    ysPB = np.arange(pb_y0 - 0.002, pb_y1 + 0.004, 0.002)
    back_rows = []
    for y in ysPB:
        h = hits_down(0, float(y)); back_rows.append([float(y), h[-1] if h else 0.0])
    zz = np.array([r[1] for r in back_rows]); zz = np.array([np.median(zz[max(0, k - 2):k + 3]) for k in range(len(zz))])
    back_rows = [[r[0], float(z)] for r, z in zip(back_rows, zz)]
    pb_floor = lambda y: lin(back_rows, y) + PB["wall"]
    rim_rows = []
    for y in ysPB:
        zs_ = [hits_down(sx_ * (pb_hw(float(y)) + 0.0035), float(y)) for sx_ in (-1, 1)]
        zs_ = [h[0] for h in zs_ if h]
        rim_rows.append([float(y), float(np.mean(zs_)) if zs_ else pb_floor(float(y)) + 0.02])
    pb_rim = lambda y: lin(rim_rows, y)
    log("pegbox cavity: y %.4f..%.4f, half-width %.4f..%.4f" % (pb_y0, pb_y1, pb_hw(pb_y0), pb_hw(pb_y1)))

# ------------------------------------------------------------------- round 2: the tail region (tailpiece, saddle, rib, button)
PR = D["parts"]; TP = PR["tailpiece"]
Y_FRET = D["tail"]["y"]; Y_TOP = Y_FRET + TP["top_ext"]; Y_BOT = Y_TOP - TP["length"]
HW_S = PR["saddle"]["hw"]
def first_hit(x, y):
    h = hits_down(x, y); return h[0] if h else None
_zz = [hits_down(0.03 * K / 0.475 if KIND != "cello" else 0.05, Y_BOT + 0.02 * K / 0.475)]
Z_MID = 0.5 * (_zz[0][0] + _zz[0][-1]); Z_PC = Z_MID
def edge_y_at(x):
    yb0 = float(co[np.abs(co[:, 0]) > 0.02, 1].min()) - 0.003
    lo = None
    for k in range(400):
        y = yb0 + k * 0.0005
        h = first_hit(x, y)
        if h is not None and h > Z_MID + 0.004 * (K / 0.475) ** 0.5: lo = y; break
    a, b = lo - 0.0005, lo
    for _ in range(14):
        m = 0.5 * (a + b); h = first_hit(x, m)
        if h is not None and h > Z_MID + 0.004 * (K / 0.475) ** 0.5: b = m
        else: a = m
    return b
xe1, xe2 = HW_S + 0.005, HW_S + 0.013
ye1, ye2 = edge_y_at(xe1), edge_y_at(xe2)
R_LOW = 0.95 * SPEC["body"]["lower_bout_width"] / 2                  # the lower outline near the centre ~ a circle of this radius
Y_EDGE = ye1 - xe1 ** 2 / (2 * R_LOW)                                 # the top plate's lower edge on the centre line
def rib_y_at(x):
    r_ = ray((x, Y_EDGE + 0.02 * K / 0.475, Z_MID), (0, -1, 0)); return r_[0].y
xr1, xr2 = PR["cut_rib_x"] + 0.004, PR["cut_rib_x"] + 0.012
yr1, yr2 = rib_y_at(xr1), rib_y_at(xr2)
Y_RIB = yr1 - xr1 ** 2 / (2 * R_LOW)                                  # the rib's outer surface on the centre line
if "chin_cut_y" in PR:      # violin / viola: the chinrest overhangs the lower edge; the edge = the rib + the plate's overhang
    Y_EDGE = Y_RIB - PR.get("edge_overhang", 0.0025)
_hz = hits_down(xr1, Y_RIB + 0.002)
ZT_EDGE = min(z for z in _hz if z > Z_MID)                            # the top plate (not the chinrest above it)
ZB_EDGE = min(_hz)
Z_BTN = 0.0 if KIND == "cello" else Z_MID
log("tail region: edge y %.4f (from %.4f / %.4f), rib y %.4f (from %.4f / %.4f), plate edge z %.4f, back edge z %.4f, button z %.4f" % (Y_EDGE, ye1, ye2, Y_RIB, yr1, yr2, ZT_EDGE, ZB_EDGE, Z_BTN))
def top_hit_side(x, y):
    sides = (1,) if "chin_cut_y" in PR else (-1, 1)          # violin / viola: the chinrest sits on the bass side (-x); read the treble side
    zs = []
    for sg in sides:            # the hit nearest the plate's edge height (not a chinrest above it, not a Meshy tail gut below it)
        h = [z for z in hits_down(sg * x, y) if z > Z_MID]
        if h: zs.append(min(h, key=lambda z: abs(z - (ZT_EDGE + 0.002 * K / 0.475))))
    zs = [z for z in zs if abs(z - ZT_EDGE) < 0.012 * (K / 0.475) ** 0.5]
    return sum(zs) / len(zs) if zs else ZT_EDGE
_ps_cache = {}
def plate_side(x, y):
    """the top plate's height at (x, y) read beside the saddle (the Meshy saddle covers the centre): linear in |x|"""
    k = (round(y, 4),)
    xa, xb = HW_S + 0.003, HW_S + 0.010
    if k not in _ps_cache:      # read inside the plate's outline (the lower edge curves up the sides; outside it only the chinrest is hit)
        ya = max(y, Y_EDGE + xa * xa / (2 * R_LOW) + 0.0012); yb_ = max(y, Y_EDGE + xb * xb / (2 * R_LOW) + 0.0012)
        _ps_cache[k] = (top_hit_side(xa, ya), top_hit_side(xb, yb_))
    za, zb = _ps_cache[k]
    return za + (za - zb) * (xa - abs(x)) / (xb - xa)
def plate_tail(y):
    """the plate on the centre line under the tailpiece (the lowest top-side hit; beside the saddle near the edge)"""
    if y < Y_EDGE + PR["saddle"]["depth"] + 0.004: return plate_side(0, max(y, Y_EDGE + 0.0006))
    h = [z for z in hits_down(0, y) if z > Z_MID]
    return min(h) if h else plate_side(0, y)
# tailpiece shape (plan half-width, top surface, underside)
def tail_hw(y):
    s_ = min(1.0, max(0.0, (y - Y_BOT) / (Y_TOP - Y_BOT)))
    base = TP["w_bot"] / 2 + (TP["w_top"] / 2 - TP["w_bot"] / 2) * s_ ** 1.35
    rc = 0.16 * TP["w_top"]
    if y > Y_TOP - rc: base = base - rc + math.sqrt(max(0.0, rc * rc - (y - (Y_TOP - rc)) ** 2))
    rb = TP["w_bot"] / 2
    if y < Y_BOT + rb: base = base * math.sqrt(max(0.0, 1 - ((Y_BOT + rb - y) / rb) ** 2))
    return max(base, 1e-5)
UNDER_BOT = plate_tail(Y_BOT + 0.002) + TP["gap_bot"]
ZC_FRET = D["tail"]["z"] - TP["fret_h"]
ZC_BOT = UNDER_BOT + TP["thick_bot"]
zc_line = lambda y: ZC_BOT + (ZC_FRET - ZC_BOT) * (y - Y_BOT) / (Y_FRET - Y_BOT)
UNDER_TOP = zc_line(Y_TOP) - TP["thick_top"]
tail_under = lambda y: UNDER_BOT + (UNDER_TOP - UNDER_BOT) * (y - Y_BOT) / (Y_TOP - Y_BOT)
def tail_top(x, y):
    hr = max(tail_hw(y), 0.25 * TP["w_top"])
    return zc_line(y) - TP["crown"] * min(1.0, (x / hr) ** 2)
log("tailpiece: y %.4f..%.4f, under %.4f..%.4f, top centre %.4f (fret) .. %.4f" % (Y_BOT, Y_TOP, UNDER_BOT, UNDER_TOP, ZC_FRET, ZC_BOT))

# ------------------------------------------------------------------------------------------------------- 2. the cuts
bm = bmesh.new(); bm.from_mesh(me)
cuts = {"tail": 0, "outside": 0, "endpin": 0, "board": 0, "bridge": 0, "tail_strings": 0, "vib_strings": 0, "pegbox": 0, "pegbox_strings": 0}
pc_cache = {}
def pc(y):
    k = round(y, 3)
    if k not in pc_cache: pc_cache[k] = plate_centre(k)
    return pc_cache[k]
tail_y = D["tail"]["y"]
ZB_HEEL = None
def board_bottom(y):
    """the new board's underside over the body: the glue line at the heel, straight to t_end below the top at the end"""
    global ZB_HEEL
    if ZB_HEEL is None: ZB_HEEL = glue(HEEL) - 0.0004
    zend = board_z(0, ye) - D["board"]["t_end"]
    return ZB_HEEL + (zend - ZB_HEEL) * (HEEL - y) / (HEEL - ye)


def classify(v):
    x, y, z = v
    if ye - 0.004 * K <= y <= yn + NUT_T + 0.0015 and abs(x) <= board_hw(y) + max(0.0025, 0.004 * K):
        if y >= HEEL - 0.004 * K:
            if z >= glue(y) - 0.0002: return "board"
        elif z >= pc(y) + 0.010 * K or z >= board_bottom(y) - 0.002 * K: return "board"
    if abs(y - yb) <= max(0.005, 0.009 * K) and abs(x) <= 0.065 * K and z >= plate_at(x, y) + 0.0004: return "bridge"
    if tail_y + 0.004 * K <= y <= yb - 0.009 * K and abs(x) <= 0.05 * K and z >= pc(y) + 0.008 * (K / 0.475) ** 0.7: return "tail_strings"
    # round 2: the Meshy tailpiece, its string ends and tuners, the saddle, the tail gut, the end button / endpin socket
    y_lo = max(Y_EDGE - 0.0005, PR.get("chin_cut_y", -1.0))
    if y_lo <= y <= Y_TOP + 0.008 * K / 0.475 and abs(x) <= tail_hw(min(max(y, Y_BOT), Y_TOP)) + 0.004 * (K / 0.475) ** 0.5 + (0.004 if y > Y_FRET - 0.03 * K else 0):
        near_edge = y < Y_EDGE + PR["saddle"]["depth"] + 0.004
        zp = plate_side(x, max(y, Y_EDGE + 0.0006)) if near_edge else pc(y)
        ceil = tail_top(0, min(max(y, Y_BOT), Y_TOP)) + 0.008 * K / 0.475 if ("chin_cut_y" in PR and y < PR["chin_cut_y"] + 0.05) else 9.0
        if zp + 0.0008 * (K / 0.475) ** 0.5 <= z <= max(ceil, D["tail"]["z"] + 0.02 * K / 0.475 if y > Y_FRET - 0.03 * K else ceil): return "tail"
    if Y_EDGE - 0.002 <= y <= Y_EDGE + PR["saddle"]["depth"] + 0.002 and abs(x) <= HW_S + 0.002 and z >= plate_side(x, max(y, Y_EDGE + 0.0006)) + 0.0005:
        return "tail"
    TE = 0.0035 * (K / 0.475) ** 0.4                         # plate thickness at the edge (its overhang stays)
    if y < Y_RIB - 0.0004 and abs(x) <= PR["cut_rib_x"] and ZB_EDGE + TE < z < ZT_EDGE - TE: return "outside"
    if y < Y_EDGE - 0.0004 and abs(x) <= PR["cut_rib_x"] and z > Z_MID: return "outside"
    if KIND == "cello" and y < Y_RIB + 0.004 and math.hypot(x, z) < 0.024: return "outside"
    if yb + 0.008 * K <= y <= ye + 0.002 and abs(x) <= 0.045 * K and z >= pc(y) + 0.03 * K: return "vib_strings"
    if PB and pb_y0 + 0.0003 <= y <= pb_y1 and abs(x) <= pb_hw(y) - 0.0006 and z >= pb_floor(y) - 0.0008: return "pegbox"
    return None
vclass = {}
for v in bm.verts: vclass[v.index] = classify(v.co)
dele = []
for f in bm.faces:
    cs = [vclass[v.index] for v in f.verts]
    if None not in cs:                                       # inside the union of the cut volumes
        dele.append(f); cuts[max(set(cs), key=cs.count)] += 1
# the Meshy strings inside the pegbox: grey faces (low saturation, not dark) between the walls, behind the nut
img = next(n.image for m in me.materials if m and m.use_nodes for n in m.node_tree.nodes if n.type == "TEX_IMAGE" and any(l.to_socket.name == "Base Color" for l in n.outputs[0].links))
W_, H_ = img.size; pix = np.array(img.pixels[:], dtype=np.float32).reshape(H_, W_, 4)
uvl0 = bm.loops.layers.uv.active
peg_ys = [pg["y"] + (sh["dy"] if sh else 0) for pg in D["pegs"]]
cy0, cy1 = yn + NUT_T - 0.001, max(peg_ys) + 0.03
c_hw = D["peg"]["inner_hw"] - 0.0015
dset = set(dele)
for f in bm.faces:
    if f in dset: continue
    c = f.calc_center_median()
    if not (cy0 <= c.y <= cy1 and abs(c.x) <= c_hw): continue
    u = sum((l[uvl0].uv for l in f.loops), Vector((0, 0))) / len(f.loops)
    px = pix[int(min(H_ - 1, max(0, u.y * H_))), int(min(W_ - 1, max(0, (u.x % 1.0) * W_)))]
    mx, mn = float(px[:3].max()), float(px[:3].min())
    sat = (mx - mn) / mx if mx > 1e-4 else 0
    if sat < 0.30 and mx > 0.22:
        dele.append(f); cuts["pegbox_strings"] += 1
ep_mi = [k for k, m_ in enumerate(me.materials) if m_ and m_.name.endswith("_endpin")]
for f in bm.faces:
    if f.material_index in ep_mi and f not in dset: dele.append(f); cuts["endpin"] += 1
bmesh.ops.delete(bm, geom=dele, context="FACES_ONLY")
# vertices of faces that straddle a cut stay: push them under the new parts (and mark them: their normals are redone)
mv = bm.verts.layers.int.new("moved")
for v in bm.verts:
    k = vclass.get(v.index); z0 = v.co.z
    if k == "board" and v.co.y >= HEEL - 0.004 * K: v.co.z = min(v.co.z, glue(v.co.y) - 0.0008)
    elif k == "board" and v.co.z > board_bottom(v.co.y) - 0.0025 * K and abs(v.co.x) <= board_hw(v.co.y): v.co.z = board_bottom(v.co.y) - 0.0025 * K
    elif k == "bridge": v.co.z = min(v.co.z, plate_at(v.co.x, v.co.y) - 0.0003)
    elif k == "tail":
        near_edge = v.co.y < Y_EDGE + PR["saddle"]["depth"] + 0.004
        v.co.z = min(v.co.z, (plate_side(v.co.x, max(v.co.y, Y_EDGE + 0.0006)) if near_edge else pc(v.co.y)) + 0.0002)
    elif k == "outside": v.co.y = max(v.co.y, Y_RIB - 0.0002)
    if v.co.z != z0: v[mv] = 1
# round 2: whatever still sticks out of the rib / beyond the plate's lower edge / above the plate at the saddle (pieces of the
# Meshy button, socket, tail gut and saddle that share faces with the body) is pressed onto that surface
cR = cE = 1 / (2 * R_LOW)
TE_ = 0.0035 * (K / 0.475) ** 0.4
flat = 0
for v in bm.verts:
    x, y, z = v.co
    if abs(x) < PR["cut_rib_x"] + 0.012 and y < Y_EDGE + 0.004:
        yr_ = Y_RIB + cR * x * x; ye_ = Y_EDGE + cE * x * x
        if ZB_EDGE + TE_ < z < ZT_EDGE - TE_ and y < yr_ - 0.0003: v.co.y = yr_ - 0.0001; v[mv] = 1; flat += 1
        elif z > Z_MID and y < ye_ - 0.0004: v.co.y = ye_ - 0.0002; v[mv] = 1; flat += 1
    if abs(x) < HW_S + 0.008 and Y_EDGE - 0.0005 < y < Y_EDGE + PR["saddle"]["depth"] + 0.004 and z > Z_MID:
        zp_ = plate_side(x, max(y, Y_EDGE + 0.0006))
        if z > zp_ + 0.0003: v.co.z = zp_ + 0.0001; v[mv] = 1; flat += 1
cuts["pressed_flat"] = flat
# the Meshy plate has no surface under its fused bridge feet: cap the holes left there (flat, UVs from the rim)
ob_b = max(0.005, 0.009 * K) + 0.003
rim = [e for e in bm.edges if e.is_boundary and all(abs(v.co.y - yb) <= ob_b and abs(v.co.x) <= 0.065 * K and v.co.z < plate_at(v.co.x, v.co.y) + 0.003 for v in e.verts)]
if rim:
    old_faces = set(bm.faces)
    res = bmesh.ops.holes_fill(bm, edges=rim, sides=0)
    newf = [f for f in res["faces"]]
    for f in newf:
        f.smooth = True
        for l in f.loops:
            src = next((l2 for l2 in l.vert.link_loops if l2.face in old_faces), None)
            if src is not None: l[uvl0].uv = src[uvl0].uv.copy(); f.material_index = src.face.material_index
            l.vert[mv] = 1
    cuts["capped_holes"] = len(newf)
    # round 2: re-triangulate every cap finely on the plate (the ngon fans showed as long triangles in raking light)
    sp_ = 0.0008 * (K / 0.475) ** 0.5
    for f in newf:
        if not f.is_valid: continue
        rimv = list(f.verts); P2 = [(v.co.x, v.co.y) for v in rimv]
        if PT.area2(P2) < 0: rimv = rimv[::-1]; P2 = P2[::-1]
        uvs = {}
        for v in rimv:
            src = next((l2 for l2 in v.link_loops if l2.face in old_faces), None)
            uvs[v] = src[uvl0].uv.copy() if src is not None else Vector((0, 0))
        mi_ = f.material_index
        try: pts, tris, nb = PT.fill_region(P2, [], sp_)
        except Exception: continue
        bmesh.ops.delete(bm, geom=[f], context="FACES_ONLY")
        vv = list(rimv) + [bm.verts.new((x, y, plate_at(x, y))) for (x, y) in pts[nb:]]
        for v in vv[nb:]: v[mv] = 1
        for a_, b_, c_ in tris:
            try: g = bm.faces.new((vv[a_], vv[b_], vv[c_]))
            except ValueError: continue
            g.smooth = True; g.material_index = mi_
            for l in g.loops:
                if l.vert in uvs: l[uvl0].uv = uvs[l.vert]
                else:
                    w_ = [(1.0 / max(1e-9, (l.vert.co - r_.co).length ** 2), uvs[r_]) for r_ in rimv]
                    sw = sum(a for a, _ in w_); l[uvl0].uv = sum((u * a for a, u in w_), Vector((0, 0))) / sw
# round 2: the Meshy texture paints the old saddle / tail gut / button / bridge feet dark onto the surfaces around them: faces
# there whose texel is dark get the UV of a clean sample nearby (rib, plate beside the saddle, plate beside the bridge feet)
def texel(uv):
    return pix[int(min(H_ - 1, max(0, uv.y * H_))), int(min(W_ - 1, max(0, (uv.x % 1.0) * W_)))][:3]
def uv_at(o, d):
    h = bvh.ray_cast(Vector(o), Vector(d).normalized(), 1.0)
    if h[0] is None: return None
    f = bm.faces[h[2]] if h[2] < len(bm.faces) else None
    return None
_bm_tree = BVHTree.FromBMesh(bm)
def ref_uv(o, d):
    h = _bm_tree.ray_cast(Vector(o), Vector(d).normalized(), 1.0)
    if h[0] is None: return None
    bm.faces.ensure_lookup_table(); f = bm.faces[h[2]]
    best = min(f.loops, key=lambda l: (l.vert.co - h[0]).length)
    return best[uvl0].uv.copy()
REF = {}
REF["rib"] = [ref_uv((sg * (PR["cut_rib_x"] + 0.02), Y_RIB - 0.03, Z_MID), (0, 1, 0)) for sg in (-1, 1)]
REF["plate"] = [ref_uv((sg * (HW_S + 0.012), Y_EDGE + PR["saddle"]["depth"] * 0.5, 1.0), (0, 0, -1)) for sg in (-1, 1)]
REF["tail"] = [ref_uv((sg * (TP["w_top"] / 2 + 0.012), 0.5 * (Y_TOP + Y_BOT), 1.0), (0, 0, -1)) for sg in (-1, 1)]
if "chin_cut_y" in PR:
    _cz = D["body"]["chinrest"]
    REF["chin"] = [ref_uv((_cz[0] * FIX["scale_x"], _cz[1], 1.0), (0, 0, -1))]
REF["feet"] = [ref_uv((sg * D["bridge"]["feet_halfspan"] * 1.25, yb + 0.012 * K, 1.0), (0, 0, -1)) for sg in (-1, 1)]
fixed_tex = 0
for f in bm.faces:
    c = f.calc_center_median(); zone = None
    if abs(c.x) < HW_S + 0.008 and Y_EDGE - 0.003 < c.y < Y_EDGE + PR["saddle"]["depth"] + 0.006 and c.z > Z_MID: zone = "plate"
    elif abs(c.x) < PR["cut_rib_x"] + 0.016 and c.y < Y_RIB + 0.0025 and ZB_EDGE < c.z < ZT_EDGE: zone = "rib"
    elif abs(c.y - yb) < 0.012 * K and abs(c.x) < D["bridge"]["feet_halfspan"] * 1.15 and c.z > Z_MID: zone = "feet"
    elif "chin_cut_y" in PR and c.y < PR["chin_cut_y"] + 0.004 and abs(c.x) < tail_hw(min(max(c.y, Y_BOT), Y_TOP)) + 0.009 and c.z > ZT_EDGE + 0.002: zone = "chin"
    elif Y_BOT - 0.004 < c.y < Y_TOP + 0.008 and abs(c.x) < tail_hw(min(max(c.y, Y_BOT), Y_TOP)) + 0.008 and c.z > Z_MID and any(v[mv] for v in f.verts): zone = "tail"
    if zone is None: continue
    u = sum((l[uvl0].uv for l in f.loops), Vector((0, 0))) / len(f.loops)
    px = texel(u); val = float(max(px))
    refs = sorted([r for r in REF[zone] if r is not None], key=lambda r: -float(max(texel(r))))[:1]
    if zone == "chin": refs = [r for r in REF["chin"] if r is not None]
    if not refs: continue
    rv = float(max(texel(refs[0])))
    if val < 0.55 * rv or (zone == "chin" and val > 1.6 * rv):
        r_ = refs[0] if c.x < 0 or len(refs) == 1 else refs[1]
        for l in f.loops: l[uvl0].uv = r_ + Vector(((l.vert.co.x - c.x) * 0.02, (l.vert.co.y - c.y) * 0.02))
        fixed_tex += 1
cuts["texture_cleaned"] = fixed_tex
# round 2: the Meshy plate around the bridge is coarse (long facets in raking light, worse after the fused feet were removed):
# the plate in a window round the bridge is re-meshed finely on the measured plate surface (plate_at), UVs carried over
win_x, win_y = D["bridge"]["feet_halfspan"] * 1.5, 0.011 * (K / 0.475) ** 0.6
def in_win(c): return abs(c.y - yb) < win_y and abs(c.x) < win_x and c.z > Z_MID
for rep_ in range(3):
    bm.faces.ensure_lookup_table()
    wf = [f for f in bm.faces if in_win(f.calc_center_median()) and f.normal.z > 0.3]
    es = list({e for f in wf for e in f.edges if e.calc_length() > 0.0012 * (K / 0.475) ** 0.5})
    if es: bmesh.ops.subdivide_edges(bm, edges=es, cuts=1, use_grid_fill=True)
    bmesh.ops.triangulate(bm, faces=[f for f in bm.faces if len(f.verts) > 4 and in_win(f.calc_center_median())])
remeshed = 0
for v in bm.verts:
    c = v.co
    if not in_win(c) or not any(f.normal.z > 0.3 for f in v.link_faces): continue
    w_ = smoothstep(min((win_y - abs(c.y - yb)) / (0.3 * win_y), (win_x - abs(c.x)) / (0.2 * win_x)))
    zt = plate_at(c.x, c.y)
    if abs(c.z - zt) < 0.003 * K / 0.475: c.z = c.z + (zt - c.z) * w_; v[mv] = 2; remeshed += 1
cuts["plate_window_faces"] = remeshed
loose = [v for v in bm.verts if not v.link_faces]
bmesh.ops.delete(bm, geom=loose, context="VERTS")
bm.to_mesh(me); bm.free(); me.update()
log("cut faces:", cuts)
# the Meshy custom (split) normals do not follow moved vertices: give the corners of moved vertices fresh normals
moved = np.zeros(len(me.vertices), dtype=np.int32); me.attributes["moved"].data.foreach_get("value", moved)
if moved.any():
    cn = np.zeros(len(me.loops) * 3); me.corner_normals.foreach_get("vector", cn); cn = cn.reshape(-1, 3)
    vn = np.zeros(len(me.vertices) * 3); me.vertex_normals.foreach_get("vector", vn); vn = vn.reshape(-1, 3)
    lv = np.zeros(len(me.loops), dtype=np.int32); me.loops.foreach_get("vertex_index", lv)
    # the plate's normals around: average the corner normals of unmoved neighbours (rings outwards until found)
    ev = np.zeros(len(me.edges) * 2, dtype=np.int32); me.edges.foreach_get("vertices", ev); ev = ev.reshape(-1, 2)
    nb = [[] for _ in range(len(me.vertices))]
    for a_, b_ in ev: nb[a_].append(b_); nb[b_].append(a_)
    vsum = np.zeros((len(me.vertices), 3)); np.add.at(vsum, lv, cn)
    for v in np.nonzero(moved)[0]:
        ring, seen, acc = {int(v)}, {int(v)}, np.zeros(3)
        for _ in range(6):
            ring = {w for u in ring for w in nb[u] if w not in seen}; seen |= ring
            good = [w for w in ring if not moved[w]]
            if good: acc = vsum[good].sum(0); break
        n_ = acc / (np.linalg.norm(acc) or 1) if acc.any() else vn[v]
        if moved[v] == 2:       # the re-meshed plate round the bridge: the normal of the measured plate surface
            x_, y_ = me.vertices[v].co.x, me.vertices[v].co.y; e_ = 0.0015
            gx = (plate_at(x_ + e_, y_) - plate_at(x_ - e_, y_)) / (2 * e_); gy = (plate_at(x_, y_ + e_) - plate_at(x_, y_ - e_)) / (2 * e_)
            n2 = np.array([-gx, -gy, 1.0]); n2 /= np.linalg.norm(n2)
            n_ = n2
        cn[lv == v] = n_
    me.normals_split_custom_set([tuple(c) for c in cn])
    log("normals redone for", int(moved.sum()), "moved vertices")
me.attributes.remove(me.attributes["moved"])

# ------------------------------------------------------------------------------------------------------ materials
def mat(name, color, rough, metal=0.0, coat=0.0):
    m = bpy.data.materials.get(name) or bpy.data.materials.new(name)
    m.use_nodes = True
    p = m.node_tree.nodes.get("Principled BSDF")
    p.inputs["Base Color"].default_value = (*color, 1); p.inputs["Roughness"].default_value = rough
    p.inputs["Metallic"].default_value = metal
    if coat: p.inputs["Coat Weight"].default_value = coat
    return m

M_EBONY = mat("M_Ebony", (0.018, 0.016, 0.015), 0.32, coat=0.3)
M_BRIDGE = mat("M_BridgeMaple", (0.80, 0.62, 0.40), 0.55)
M_METAL = mat("M_TunerMetal", (0.62, 0.62, 0.60), 0.22, 1.0)
M_BRASS = mat("M_BallBrass", (0.75, 0.55, 0.25), 0.35, 1.0)
M_GUT = mat("M_Tailgut", (0.30, 0.17, 0.07), 0.45)
M_SILK = {}
M_STR = []
for i, name in enumerate(D["names"]):
    wound = D["wound"][i]
    m = mat(f"M_String_{name}", (0.66, 0.66, 0.68) if wound else (0.80, 0.80, 0.80), 0.34 if wound else 0.22, 1.0)
    if wound:   # winding: a fine bump along the length (u = metres / 0.01, ~ 0.25 mm pitch -> 40 bands per u)
        nt = m.node_tree; p = nt.nodes["Principled BSDF"]
        tc = nt.nodes.new("ShaderNodeTexCoord"); sep = nt.nodes.new("ShaderNodeSeparateXYZ"); mt = nt.nodes.new("ShaderNodeMath")
        mt.operation = "SINE"; mul = nt.nodes.new("ShaderNodeMath"); mul.operation = "MULTIPLY"; mul.inputs[1].default_value = 2 * math.pi * 40
        bump = nt.nodes.new("ShaderNodeBump"); bump.inputs["Strength"].default_value = 0.35; bump.inputs["Distance"].default_value = 0.00005
        nt.links.new(tc.outputs["UV"], sep.inputs[0]); nt.links.new(sep.outputs[0], mul.inputs[0]); nt.links.new(mul.outputs[0], mt.inputs[0])
        nt.links.new(mt.outputs[0], bump.inputs["Height"]); nt.links.new(bump.outputs["Normal"], p.inputs["Normal"])
    M_STR.append(m)
    col = D["silk"][i].lstrip("#"); rgb = tuple(int(col[k:k + 2], 16) / 255.0 for k in (0, 2, 4))
    rgb = tuple(c ** 2.2 for c in rgb)
    M_SILK[name] = mat(f"M_Silk_{name}", rgb, 0.85)


def new_obj(name, bm_, mats):
    m = bpy.data.meshes.new(name); bm_.to_mesh(m); bm_.free()
    for mt in mats: m.materials.append(mt)
    o = bpy.data.objects.new(name, m); bpy.context.scene.collection.objects.link(o)
    return o

# ---------------------------------------------------------------------------------------------------------- board
def build_board():
    bmb = bmesh.new()
    nu, nv = 28, 170
    zb_heel = glue(HEEL) - 0.0004
    z_end_bot = board_z(0, ye) - D["board"]["t_end"]
    rings = []
    for j in range(nv + 1):
        y = yn + (ye - yn) * j / nv
        hw = board_hw(y)
        zb = glue(y) - 0.0004 if y >= HEEL else zb_heel + (z_end_bot - zb_heel) * (HEEL - y) / (HEEL - ye)
        ring = [bmb.verts.new((-hw + 2 * hw * k / nu, y, board_z(-hw + 2 * hw * k / nu, y))) for k in range(nu + 1)]
        ring += [bmb.verts.new((hw, y, zb)), bmb.verts.new((-hw, y, zb))]
        rings.append(ring)
    m = len(rings[0])
    for a, b in zip(rings, rings[1:]):
        for k in range(m):
            f = bmb.faces.new((a[k], a[(k + 1) % m], b[(k + 1) % m], b[k]))
            f.smooth = k < nu
    bmb.faces.new(rings[0][::-1]); bmb.faces.new(rings[-1])
    bmesh.ops.recalc_face_normals(bmb, faces=bmb.faces)
    PT.uv_box(bmb, bmb.loops.layers.uv.new(UVNAME), 0.1)
    return new_obj("board", bmb, [M_EBONY])

# ------------------------------------------------------------------------------------------------- nut (round 2: grooves)
def quadfit(pts):
    A = np.array([[1, x, x * x] for x, _ in pts]); b = np.array([z for _, z in pts])
    return np.linalg.lstsq(A, b, rcond=None)[0]

def build_nut():
    S = BM["strings"]; r = [d / 2 for d in D["diameter"]]
    c = quadfit([(s["N"][0], s["N"][2] - r[i] + D["diameter"][i] / 3) for i, s in enumerate(S)])
    hw = board_hw(yn) + 0.0003
    drop = 0.0025 * NUT_T / 0.010
    top = lambda x, v: max(c[0] + c[1] * x + c[2] * x * x, board_z(x, yn) + 0.0005) - drop * v * v
    st = []
    for i, s in enumerate(S):
        ni = SPEC["strings"][i]["path_nut_index"]
        st.append((s["N"][0], s["N"][2], s["path"][ni - 1][2], r[i]))
    bmn = bmesh.new(); uvl = bmn.loops.layers.uv.new(UVNAME)
    PT.build_nut(bmn, uvl, yn, NUT_T, hw, top, lambda y: glue(y) - 0.0004, st, nx_step=max(0.00008, 0.00012 * K / 0.475), nv=20,
                 end_round=0.0016 * (K / 0.475) ** 0.5)
    bmesh.ops.recalc_face_normals(bmn, faces=bmn.faces)
    return new_obj("nut", bmn, [M_EBONY])

# ---------------------------------------------------------------------------------------------- bridge (round 2: carved)
BRIDGE_INFO = {}
def build_bridge():
    Bd = D["bridge"]; fit = BM["bridge_fit"]
    arcz = lambda x: fit[0] + fit[1] * x + fit[2] * x * x
    F, Wt = Bd["feet_halfspan"], Bd["top_halfwidth"]
    pl = lambda x: plate_at(x, yb)
    P0 = pl(0); H = arcz(0) - P0
    notches = []
    for i, s in enumerate(BM["strings"]):
        notches.append((s["B"][0], s["B"][2], 1.04 * D["diameter"][i] / 2))
    stp = 0.00025 * (K / 0.475) ** 0.5
    outer, holes = PT.bridge_outline(PR["bridge_style"], F, H, Wt, P0, arcz, notches, pl, stp)
    tt, tf = Bd["top_thick"], Bd["feet_thick"]
    def thick(z):
        v = min(1.0, max(0.0, (z - P0) / H)); return tt + (tf - tt) * (1 - v) ** 1.35
    S_ = 2.3 * F
    fi = PT.BRIDGE_STYLE[PR["bridge_style"]]["foot_in"] * F
    foot_z = max(pl(F), pl(fi), pl(-F), pl(-fi)) + 0.02 * H
    bmr = bmesh.new(); uvl = bmr.loops.layers.uv.new(UVNAME)
    PT.build_bridge(bmr, uvl, outer, holes, yb - tt / 2, thick, PR["bevel"], PR["fill"], foot_z, plate_at,
                    lambda p: ((p.x + S_ / 2) / S_, (p.z - P0 + 0.06 * H) / S_ + 0.25 * (p.y - (yb - tt / 2)) / S_))
    BRIDGE_INFO.update(dict(F=F, H=H, P0=P0, S=S_, notches=[[n[0], n[1]] for n in notches], uv="u = (x + S/2) / S, v = (z - P0 + 0.06 H) / S (mesh m)"))
    log("bridge (%s): height at the centre %.1f mm, feet span %.1f mm, %d faces" % (PR["bridge_style"], H * 1000, 2 * F * 1000, len(bmr.faces)))
    return new_obj("bridge", bmr, [M_BRIDGE])


# -------------------------------------------------------------------------------------------------------- strings
def tube(bmt, pts, r, nseg, uvl, u0=0.0, cap=True):
    P = [Vector(p) for p in pts]
    n = len(P)
    T = []
    for i in range(n):
        a = (P[i] - P[i - 1]).normalized() if i > 0 else None
        b = (P[i + 1] - P[i]).normalized() if i < n - 1 else None
        T.append(((a + b).normalized() if (a and b) else (a or b)))
    ref = Vector((0, 0, 1)) if abs(T[0].z) < 0.9 else Vector((1, 0, 0))
    N = (ref - T[0] * ref.dot(T[0])).normalized()
    rings, us, s = [], [], u0
    for i in range(n):
        if i > 0:
            N = (N - T[i] * N.dot(T[i])).normalized(); s += (P[i] - P[i - 1]).length
        Bn = T[i].cross(N)
        # the ring lies in the bisector plane at a corner (the radius shrinks by cos(half the bend), < 3% at the nut and
        # the bridge, where the string sits in its groove)
        rings.append([bmt.verts.new(P[i] + (N * math.cos(2 * math.pi * k / nseg) + Bn * math.sin(2 * math.pi * k / nseg)) * r) for k in range(nseg)])
        us.append(s / 0.01)
    faces = []
    for i in range(n - 1):
        for k in range(nseg):
            f = bmt.faces.new((rings[i][k], rings[i][(k + 1) % nseg], rings[i + 1][(k + 1) % nseg], rings[i + 1][k]))
            f.smooth = True
            for lp, (uu, vv) in zip(f.loops, ((us[i], k / nseg), (us[i], (k + 1) / nseg), (us[i + 1], (k + 1) / nseg), (us[i + 1], k / nseg))):
                lp[uvl].uv = (uu, vv)
            faces.append(f)
    if cap:
        for rr in (rings[0][::-1], rings[-1]):
            f = bmt.faces.new(rr); f.smooth = False
    return faces, s


def densify(pts, ni, bi):
    out = []
    for k in range(len(pts) - 1):
        a, b = Vector(pts[k]), Vector(pts[k + 1]); L = (b - a).length
        step = 0.005 if k == ni else (0.010 if k > ni else 1.0)
        n = max(1, int(math.ceil(L / step)))
        for j in range(n): out.append(tuple(a + (b - a) * (j / n)))
    out.append(tuple(pts[-1]))
    return out


def build_strings():
    objs = []
    for i, name in enumerate(D["names"]):
        s = BM["strings"][i]; r = D["diameter"][i] / 2
        path = s["path"]; ni = SPEC["strings"][i]["path_nut_index"]
        bmt = bmesh.new(); uvl = bmt.loops.layers.uv.new(UVNAME)
        path = list(path) + TUNER_END.get(i, [])
        nseg = 24 if r > 0.0005 else 20
        # main string (mat 0) from the end of the peg winding to the tailpiece
        tube(bmt, densify(path, ni, ni + 1), r, nseg, uvl)
        mats = [M_STR[i], M_SILK[name]]
        # silk wraps (mat 1): over the winding on the peg, and the last stretch before the tailpiece
        silk_faces = []
        f1, _ = tube(bmt, path[: ni - 1], r * 1.18, nseg, uvl); silk_faces += f1
        bi = SPEC["strings"][i]["path_bridge_index"]
        T = Vector(path[bi + 1]); Bp = Vector(path[bi]); L = 0.22 * (T - Bp).length
        a = T + (Bp - T).normalized() * L
        f2, _ = tube(bmt, [tuple(a), tuple(T)] + [tuple(p) for p in path[bi + 2:]], r * 1.15, nseg, uvl); silk_faces += f2
        for f in silk_faces: f.material_index = 1
        o = new_obj(f"string_{name}", bmt, mats); objs.append(o)
    return objs

# ------------------------------------------------------------------------------------------------------ peg shafts
def cylinder_x(bmc, x0, x1, y, z, r, nseg=24):
    a = [bmc.verts.new((x0, y + r * math.cos(2 * math.pi * k / nseg), z + r * math.sin(2 * math.pi * k / nseg))) for k in range(nseg)]
    b = [bmc.verts.new((x1, y + r * math.cos(2 * math.pi * k / nseg), z + r * math.sin(2 * math.pi * k / nseg))) for k in range(nseg)]
    for k in range(nseg):
        f = bmc.faces.new((a[k], a[(k + 1) % nseg], b[(k + 1) % nseg], b[k])); f.smooth = True
    bmc.faces.new(a[::-1]); bmc.faces.new(b)

def build_shafts():
    bmc = bmesh.new()
    hw = D["peg"]["inner_hw"]
    for k, pg in enumerate(D["pegs"]):
        y, z = pg["y"] + (sh["dy"] if sh else 0), pg["z"] + (sh["dz"] if sh else 0)
        inner = pb_hw(y) if PB else hw
        cylinder_x(bmc, -inner - 0.0015, inner + 0.0015, y, z, D["peg"]["shaft_r"])
    bmesh.ops.recalc_face_normals(bmc, faces=bmc.faces)
    return new_obj("peg_shafts", bmc, [M_EBONY])

# ------------------------------------------------------------- round 2: tailpiece, fret, fine tuners, saddle, tail gut, end
TUNER_END = {}                       # string index -> mesh points after T (into the tuner's hook), for the string tubes
def build_tail_parts():
    out = []
    # tailpiece body with string holes and tail-gut holes (boolean)
    bmt = bmesh.new(); uvl = bmt.loops.layers.uv.new(UVNAME)
    PT.build_tailpiece(bmt, uvl, dict(y_top=Y_TOP, y_bot=Y_BOT, hw=tail_hw, top=tail_top, under=tail_under, re=TP["re"]))
    bmesh.ops.recalc_face_normals(bmt, faces=bmt.faces)
    tob = new_obj("tailpiece", bmt, [M_EBONY])
    cutters = []
    holes = []
    for i, s in enumerate(BM["strings"]):
        if not D["tail"]["tuners"][i] and TP["hole_r"] > 0: holes.append((s["T"][0], Y_FRET + D["tail"]["dive"][0], TP["hole_r"]))
    for sg in (-1, 1): holes.append((sg * TP["gut_dx"], Y_BOT + TP["gut_dy"], PR["gut_r"] * 1.2))
    for (hx, hy, hr) in holes:
        bc = bmesh.new(); PT.cyl(bc, (hx, hy, tail_under(hy) - 0.005), (hx, hy, tail_top(hx, hy) + 0.005), hr, seg=28)
        cutters.append(new_obj("cut", bc, []))
    for c_ in cutters:
        md = tob.modifiers.new("b", "BOOLEAN"); md.operation = "DIFFERENCE"; md.solver = "EXACT"; md.object = c_
        try: md.material_mode = "INDEX"
        except Exception: pass
        bpy.context.view_layer.objects.active = tob; bpy.ops.object.modifier_apply(modifier=md.name)
        bpy.data.objects.remove(c_)
    for k_ in reversed(range(len(tob.data.materials))):
        if tob.data.materials[k_] is None:
            for p_ in tob.data.polygons:
                if p_.material_index == k_: p_.material_index = 0
            tob.data.materials.pop(index=k_)
    out.append(tob)
    # fret
    bmf = bmesh.new(); uvl = bmf.loops.layers.uv.new(UVNAME)
    PT.build_fret(bmf, uvl, Y_FRET, TP["fret_depth"], tail_hw(Y_FRET) - 0.0015 * (K / 0.475) ** 0.5, D["tail"]["z"], tail_top)
    bmesh.ops.recalc_face_normals(bmf, faces=bmf.faces)
    out.append(new_obj("tail_fret", bmf, [M_EBONY]))
    # fine tuners + string balls
    bmx = bmesh.new(); bmb = bmesh.new()
    s_ = PR["tuner_s"]
    for i, s in enumerate(BM["strings"]):
        if not D["tail"]["tuners"][i]: continue
        T = Vector(s["T"]); r = D["diameter"][i] / 2
        hy = Y_FRET - PR.get("tuner_hook_dy", 0.0055 * s_)
        p0, t, b, n = PT.tail_frame(tail_top, hy)
        Hp = Vector((T.x, hy, tail_top(T.x, hy))) + n * (0.0027 * s_)
        PT.build_fine_tuner(bmx, Hp, t, b, n, s_, 0.0)
        br = max(0.0011, 1.6 * r) * (1 if KIND == "cello" else 0.9)
        PT.ball_end(bmb, Hp + t * (br * 0.6), br)
        # the string from the fret crest down into the hook (mesh only; the spec's path ends at the fret)
        TUNER_END[i] = [tuple(T + (Hp - T) * 0.35 + n * 0.0003), tuple(Hp - t * 0.0004), tuple(Hp + t * (br * 0.3))]
    if len(bmx.verts):
        bmesh.ops.recalc_face_normals(bmx, faces=bmx.faces)
        out.append(new_obj("fine_tuners", bmx, [M_METAL]))
        out.append(new_obj("string_balls", bmb, [M_BRASS]))
    # saddle on the lower edge
    SD = PR["saddle"]
    bms = bmesh.new(); uvl = bms.loops.layers.uv.new(UVNAME)
    PT.build_saddle(bms, uvl, Y_EDGE, SD["depth"], SD["hw"], SD["h"], plate_side, lambda x: plate_side(x, Y_EDGE + 0.0006))
    bmesh.ops.recalc_face_normals(bms, faces=bms.faces)
    out.append(new_obj("saddle", bms, [M_EBONY]))
    # end button (violin, viola) or the endpin socket (cello); the tail gut loops round its neck
    c0 = Vector((0, Y_RIB + 0.0003, Z_BTN)); ax = Vector((0, -1, 0))
    if PR["end"] == "socket":
        plug, metal, neck = PT.build_endpin_socket(None, c0, ax)
        for b_ in (plug, metal): bmesh.ops.recalc_face_normals(b_, faces=b_.faces)
        uvp = plug.loops.layers.uv.new(UVNAME); PT.uv_box(plug, uvp)
        out.append(new_obj("endpin_socket", plug, [M_EBONY])); out.append(new_obj("endpin_collar", metal, [M_METAL]))
        neck_r = 0.0145
    else:
        bmn = bmesh.new()
        neck = PT.build_end_button(bmn, c0, ax, PR["button_s"])
        bmesh.ops.recalc_face_normals(bmn, faces=bmn.faces); uvb = bmn.loops.layers.uv.new(UVNAME); PT.uv_box(bmn, uvb)
        out.append(new_obj("end_button", bmn, [M_EBONY]))
        neck_r = 0.0030 * PR["button_s"]
    # tail gut: out of the two holes at the tailpiece's end, under it, over the saddle, down the rib, round the button's neck
    gr = PR["gut_r"]; gx = TP["gut_dx"]; gy = Y_BOT + TP["gut_dy"]
    zs_top = plate_side(0, Y_EDGE + SD["depth"] * 0.4) + SD["h"]
    half = []
    for sg in (-1, 1):
        pts = [(sg * gx, gy, tail_top(sg * gx, gy) + gr * 0.2), (sg * gx, gy, tail_under(gy) - gr * 0.6),
               (sg * gx * 1.12, gy - 0.35 * (gy - Y_EDGE), 0.5 * (tail_under(gy) + zs_top) + gr * 0.4),
               (sg * gx * 1.25, Y_EDGE + SD["depth"] * 0.45, zs_top + gr * 0.9),
               (sg * gx * 1.3, Y_EDGE - 0.0008, ZT_EDGE + gr * 0.4),
               (sg * gx * 1.25, Y_RIB - gr * 1.05, 0.5 * (ZT_EDGE + neck.z) + 0.25 * (ZT_EDGE - neck.z)),
               (sg * (neck_r + gr) * 1.0, neck.y, neck.z + (neck_r + gr) * 0.35)]
        half.append(pts)
    loop = []
    for k in range(7): loop.append(neck + Vector((math.cos(math.pi + math.pi * k / 6) * (neck_r + gr), 0, math.sin(math.pi + math.pi * k / 6) * (neck_r + gr))))
    ctrl = half[0] + loop[1:-1] + half[1][::-1]
    path = PT.smooth_path(ctrl, 0.0006 * (K / 0.475) ** 0.5)
    bmg = bmesh.new(); uvg = bmg.loops.layers.uv.new(UVNAME)
    PT.tube_path(bmg, path, gr, seg=14, uvl=uvg)
    for sg in (-1, 1):
        PT.ball_end(bmg, (sg * gx, gy, tail_top(sg * gx, gy) + gr * 0.3), gr * 1.55)
    bmesh.ops.recalc_face_normals(bmg, faces=bmg.faces)
    out.append(new_obj("tail_gut", bmg, [M_GUT]))
    return out


M_PEGBOX = mat("M_PegboxInner", (0.20, 0.075, 0.03), 0.55)

def build_pegbox():
    bmp = bmesh.new()
    nv, nu, nh = 60, 12, 10
    ys_ = [pb_y0 + (pb_y1 - pb_y0) * j / nv for j in range(nv + 1)]
    # floor
    G = [[bmp.verts.new((-(pb_hw(y) + 0.0004) + 2 * (pb_hw(y) + 0.0004) * k / nu, y, pb_floor(y))) for k in range(nu + 1)] for y in ys_]
    for a, b in zip(G, G[1:]):
        for k in range(nu):
            f = bmp.faces.new((a[k], b[k], b[k + 1], a[k + 1])); f.smooth = True
    # side walls (inside the cheeks) and end walls, from the floor up to just under the rim
    for sgn in (-1, 1):
        Wl = [[bmp.verts.new((sgn * (pb_hw(y) - 0.0002), y, pb_floor(y) + (pb_rim(y) - 0.0006 - pb_floor(y)) * h / nh)) for h in range(nh + 1)] for y in ys_]
        for a, b in zip(Wl, Wl[1:]):
            for h in range(nh):
                f = bmp.faces.new((a[h], a[h + 1], b[h + 1], b[h]) if sgn > 0 else (a[h], b[h], b[h + 1], a[h + 1])); f.smooth = True
    for y in (pb_y0 + 0.0002, pb_y1):
        hw = pb_hw(y) - 0.0002; z0, z1 = pb_floor(y), pb_rim(y) - 0.0006
        v = [bmp.verts.new(p) for p in ((-hw, y, z0), (hw, y, z0), (hw, y, z1), (-hw, y, z1))]
        bmp.faces.new(v if y > pb_y0 + 0.001 else v[::-1])
    return new_obj("pegbox_inner", bmp, [M_PEGBOX])

parts = [build_board(), build_nut(), build_bridge(), build_shafts()]
if PB: parts.append(build_pegbox())
parts += build_tail_parts()
strings = build_strings()
log("parts built")

# ---------------------------------------------------------------------------------------------------------- checks
checks = {"strings": []}
for i, o in enumerate(strings):
    sp = SPEC["strings"][i]
    N = IF2M @ Vector(sp["nut"]); B = IF2M @ Vector(sp["bridge"]); r = sp["radius"]
    d = (N - B); L = d.length; u = d / L
    V = [v.co.copy() for v in o.data.vertices]
    # every vertex of the vibrating length (rings every 5 mm) against the spec's string (IF -> mesh): radius error
    errs, n = 0.0, 0
    for p in V:
        t = (p - B).dot(u)
        if 0.005 * L < t < 0.995 * L:
            rr = ((p - B) - u * t).length
            if rr < 2 * r: errs = max(errs, abs(rr - r)); n += 1
    res = {"name": sp["name"], "vertices": n, "max_radius_err_mm": round(errs * 1000, 5), "length_mm": round(L * 1000, 3)}
    checks["strings"].append(res)
log("string tube vs spec (vibrating segment): ", checks["strings"])

# neck sections, measured on the corrected mesh with the new board (polar rays around the neck axis)
def neck_sections():
    out = []
    tmp_objs = [ob] + parts
    # a BVH of the body + board
    dg2 = bpy.context.evaluated_depsgraph_get()
    bms = bmesh.new()
    for o in tmp_objs:
        tmp = o.evaluated_get(dg2).to_mesh(); bms.from_mesh(tmp); o.evaluated_get(dg2).to_mesh_clear()
    tree = BVHTree.FromBMesh(bms); bms.free()
    for y in np.arange(HEEL + 0.02 * K, yn - max(0.008, 0.026 * K), 0.005 * max(K, 0.6)):
        y = float(y); ztop = board_z(0, y); zc = ztop - 0.016 if KIND == "cello" else ztop - 0.009
        pts = []
        for k in range(49):
            a = math.pi * k / 48           # from +x (treble) round the back (-z) to -x (bass)
            d = Vector((math.cos(a), 0, -math.sin(a)))
            o = Vector((0, y, zc)) + d * 0.08
            h = tree.ray_cast(o, -d, 0.08)
            if h[0] is not None: pts.append((h[0].x, h[0].z))
        hw = board_hw(y)
        outline = [(hw, board_z(hw, y))] + pts + [(-hw, board_z(-hw, y))]
        out.append({"y_mesh": round(y, 4), "outline_mesh": [[round(p[0], 5), round(p[1], 5)] for p in outline]})
    return out
checks["neck_sections"] = neck_sections()
REPO = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", ".."))
json.dump({"kind": KIND, "note": "neck outlines measured on the built mesh (build_instrument.py): polar rays round the neck, mesh frame",
           "sections": checks["neck_sections"]}, open(os.path.join(REPO, "tools", "musician", "instruments", "measure", f"{KIND}_sections.json"), "w"))
checks["pegbox_walls"] = pegw
checks["bridge_uv"] = BRIDGE_INFO
checks["tail_region"] = {"y_edge": Y_EDGE, "y_rib": Y_RIB, "z_top_edge": ZT_EDGE, "z_back_edge": ZB_EDGE, "z_mid": Z_MID,
                         "tailpiece_y": [Y_BOT, Y_TOP], "fret_y": Y_FRET}
checks["cuts"] = cuts

# ---------------------------------------------------------------------------------------------- join, save, export
bpy.ops.object.select_all(action="DESELECT")
for o in [ob] + parts + strings: o.select_set(True)
bpy.context.view_layer.objects.active = ob
bpy.ops.object.join()
ob = bpy.context.view_layer.objects.active
ob.name = f"SM_{KINDC}"
for m in ob.data.materials:
    if m is None: continue
    if m.name.endswith("_meshy"): m.name = f"M_{KINDC}_Body"
    if m.name.endswith("_endpin"): m.name = "M_Endpin"
try:
    bpy.ops.object.select_all(action="DESELECT"); ob.select_set(True); bpy.context.view_layer.objects.active = ob
    bpy.ops.object.material_slot_remove_unused()
except Exception as ex: log("material_slot_remove_unused:", ex)
checks["materials"] = [m.name for m in ob.data.materials]
checks["triangles"] = sum(len(p.vertices) - 2 for p in ob.data.polygons)
P = np.array([v.co[:] for v in ob.data.vertices]); checks["bounds_mesh"] = [P.min(0).round(4).tolist(), P.max(0).round(4).tolist()]
json.dump(checks, open(os.path.join(OUT, f"{KIND}_built.json"), "w"), indent=1)
# the cello's endpin: its own mesh (SM_CelloEndpin), tip at the origin, the cello mesh's axes (spec body.endpin_part)
EP_OBJ = None
if KIND == "cello":
    EP = D["endpin_part"]
    pt_, rod_, rub_ = PT.build_endpin(EP["rod_d"], EP["rod_length"], EP["point_length"])
    bme = bmesh.new()
    M_EPM = mat("M_EndpinMetal", (0.62, 0.62, 0.63), 0.28, 1.0); M_EPP = mat("M_EndpinPoint", (0.32, 0.32, 0.33), 0.35, 1.0)
    M_RUB = mat("M_Rubber", (0.025, 0.025, 0.025), 0.75)
    objs_ = [new_obj("ep_point", pt_, [M_EPP]), new_obj("ep_rod", rod_, [M_EPM]), new_obj("ep_rubber", rub_, [M_RUB])]
    bpy.ops.object.select_all(action="DESELECT")
    for o in objs_: o.select_set(True)
    bpy.context.view_layer.objects.active = objs_[1]
    bpy.ops.object.join(); EP_OBJ = bpy.context.view_layer.objects.active; EP_OBJ.name = "SM_CelloEndpin"
    for p_ in EP_OBJ.data.polygons: p_.use_smooth = True
    checks["endpin"] = {"triangles": sum(len(p.vertices) - 2 for p in EP_OBJ.data.polygons), "rod_length": EP["rod_length"], "tip_at_origin": True}
    json.dump(checks, open(os.path.join(OUT, f"{KIND}_built.json"), "w"), indent=1)
    bpy.ops.object.select_all(action="DESELECT"); ob.select_set(True); bpy.context.view_layer.objects.active = ob
bpy.ops.wm.save_as_mainfile(filepath=os.path.join(OUT, f"{KIND}_built.blend"))
if "--no-export" not in own:
    bpy.ops.export_scene.fbx(filepath=os.path.join(OUT, f"SM_{KINDC}.fbx"), use_selection=True, object_types={"MESH"},
                             apply_unit_scale=True, apply_scale_options="FBX_SCALE_ALL", mesh_smooth_type="FACE",
                             use_mesh_modifiers=False, use_tspace=True, axis_forward="-Z", axis_up="Y", embed_textures=False,
                             path_mode="COPY", bake_anim=False, use_custom_props=False)
    bpy.ops.export_scene.gltf(filepath=os.path.join(OUT, f"{KIND}_built.glb"), use_selection=True, export_format="GLB")
    if EP_OBJ is not None:
        bpy.ops.object.select_all(action="DESELECT"); EP_OBJ.select_set(True); bpy.context.view_layer.objects.active = EP_OBJ
        bpy.ops.export_scene.fbx(filepath=os.path.join(OUT, "SM_CelloEndpin.fbx"), use_selection=True, object_types={"MESH"},
                                 apply_unit_scale=True, apply_scale_options="FBX_SCALE_ALL", mesh_smooth_type="FACE",
                                 use_mesh_modifiers=False, use_tspace=True, axis_forward="-Z", axis_up="Y", embed_textures=False,
                                 path_mode="COPY", bake_anim=False, use_custom_props=False)
log("done: %d tris, materials %s" % (checks["triangles"], checks["materials"]))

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
assert all(abs(ob.matrix_world[i][j] - (i == j)) < 1e-6 for i in range(4) for j in range(4))

# --------------------------------------------------------------------------------------------------- 1. corrections
co = np.zeros(len(me.vertices) * 3); me.vertices.foreach_get("co", co); co = co.reshape(-1, 3)
y0 = co[:, 1].copy()
ns = FIX["neck_scale"]
sc = np.array([FIX["scale_x"] * lin(ns, y) for y in y0])
co[:, 0] *= sc
sh = D.get("scroll_shift")
if sh:
    w = np.array([smoothstep((y - sh["from"]) / (sh["to"] - sh["from"])) for y in y0])
    co[:, 1] += w * sh["dy"]; co[:, 2] += w * sh["dz"]
me.vertices.foreach_set("co", co.ravel()); me.update()
log("corrections: x scale", FIX["scale_x"], "neck scale min %.3f" % min(r[1] for r in ns), "scroll shift", sh)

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
NUT_T = D["nut"]["thick"]; CUT = D["board"]["cut"]; HEEL = D["neck"]["heel_y"]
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
def plate_centre(y):
    h = [z for z in hits_down(0, y) if z > 0.0]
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

# ------------------------------------------------------------------------------------------------------- 2. the cuts
bm = bmesh.new(); bm.from_mesh(me)
cuts = {"tail_stub": 0, "board": 0, "bridge": 0, "tail_strings": 0, "vib_strings": 0, "pegbox": 0, "pegbox_strings": 0}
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
    if abs(y - yb) <= max(0.005, 0.009 * K) and abs(x) <= 0.065 * K and z >= plate_at(x, y) + 0.0015: return "bridge"
    if tail_y + 0.008 * K <= y <= yb - 0.009 * K and abs(x) <= 0.045 * K and z >= pc(y) + 0.03 * K: return "tail_strings"
    if tail_y - 0.004 * K <= y < tail_y + 0.008 * K and abs(x) <= 0.04 * K and z >= D["tail"]["z"] + 0.0012 * K: return "tail_stub"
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
bmesh.ops.delete(bm, geom=dele, context="FACES_ONLY")
# vertices of faces that straddle a cut stay: push them under the new parts (and mark them: their normals are redone)
mv = bm.verts.layers.int.new("moved")
for v in bm.verts:
    k = vclass.get(v.index); z0 = v.co.z
    if k == "board" and v.co.y >= HEEL - 0.004 * K: v.co.z = min(v.co.z, glue(v.co.y) - 0.0008)
    elif k == "board" and v.co.z > board_bottom(v.co.y) - 0.0025 * K and abs(v.co.x) <= board_hw(v.co.y): v.co.z = board_bottom(v.co.y) - 0.0025 * K
    elif k == "bridge": v.co.z = min(v.co.z, plate_at(v.co.x, v.co.y) - 0.0003)
    elif k == "tail_stub": v.co.z = min(v.co.z, D["tail"]["z"] + 0.0005)
    if v.co.z != z0: v[mv] = 1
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
M_METAL = mat("M_TunerMetal", (0.30, 0.29, 0.28), 0.30, 1.0)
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
    return new_obj("board", bmb, [M_EBONY])

# ------------------------------------------------------------------------------------------------------------ nut
def quadfit(pts):
    A = np.array([[1, x, x * x] for x, _ in pts]); b = np.array([z for _, z in pts])
    return np.linalg.lstsq(A, b, rcond=None)[0]

def build_nut():
    S = BM["strings"]; r = [d / 2 for d in D["diameter"]]
    c = quadfit([(s["N"][0], s["N"][2] - r[i] + D["diameter"][i] / 3) for i, s in enumerate(S)])
    hw = board_hw(yn) + 0.0003
    nu, nv = 24, 10
    drop = 0.0025 * NUT_T / 0.010
    bmn = bmesh.new(); rings = []
    for j in range(nv + 1):
        v = j / nv; y = yn + NUT_T * v
        top = lambda x: max(c[0] + c[1] * x + c[2] * x * x, board_z(x, yn) + 0.0005) - drop * v * v
        zb = glue(y) - 0.0004
        ring = [bmn.verts.new((-hw + 2 * hw * k / nu, y, top(-hw + 2 * hw * k / nu))) for k in range(nu + 1)]
        ring += [bmn.verts.new((hw, y, zb)), bmn.verts.new((-hw, y, zb))]
        rings.append(ring)
    m = len(rings[0])
    for a, b in zip(rings, rings[1:]):
        for k in range(m):
            f = bmn.faces.new((a[k], a[(k + 1) % m], b[(k + 1) % m], b[k])); f.smooth = k < nu
    bmn.faces.new(rings[0][::-1]); bmn.faces.new(rings[-1])
    bmesh.ops.recalc_face_normals(bmn, faces=bmn.faces)
    return new_obj("nut", bmn, [M_EBONY])

# --------------------------------------------------------------------------------------------------------- bridge
def build_bridge():
    Bd = D["bridge"]; fit = BM["bridge_fit"]
    arcz = lambda x: fit[0] + fit[1] * x + fit[2] * x * x
    F, fw, Wt = Bd["feet_halfspan"], Bd["foot_width"], Bd["top_halfwidth"]
    pl = lambda x: plate_at(x, yb)
    P0 = pl(0); H = arcz(0) - P0
    h = lambda v: P0 + v * H
    outer = []
    outer += [(F, pl(F) - 0.0004), (F, h(0.07)), (0.86 * F, h(0.20)), (0.74 * F, h(0.36)), (0.74 * F, h(0.46)), (0.84 * F, h(0.60)),
              (0.97 * Wt, arcz(Wt) - 0.10 * H), (Wt, arcz(Wt) - 0.035 * H)]
    for k in range(1, 40):
        x = Wt - 2 * Wt * k / 40; outer.append((x, arcz(x)))
    outer += [(-Wt, arcz(-Wt) - 0.035 * H), (-0.97 * Wt, arcz(-Wt) - 0.10 * H), (-0.84 * F, h(0.60)), (-0.74 * F, h(0.46)), (-0.74 * F, h(0.36)),
              (-0.86 * F, h(0.20)), (-F, h(0.07)), (-F, pl(-F) - 0.0004), (-(F - fw), pl(-(F - fw)) - 0.0004), (-(F - fw), h(0.05))]
    ai = F - fw
    for k in range(1, 16):
        a = math.pi * k / 16; outer.append((-ai * math.cos(a), h(0.05) + (0.20 * H) * math.sin(a)))
    outer += [(ai, h(0.05)), (ai, pl(ai) - 0.0004)]
    # heart
    heart = []
    for k in range(28):
        t = 2 * math.pi * k / 28
        hx = 16 * math.sin(t) ** 3; hz = 13 * math.cos(t) - 5 * math.cos(2 * t) - 2 * math.cos(3 * t) - math.cos(4 * t)
        heart.append((hx / 32 * 0.30 * F, h(0.50) + hz / 30 * 0.13 * H))
    ears = []
    for sgn in (1, -1):
        e = []
        for k in range(20):
            t = 2 * math.pi * k / 20
            ex, ez = 0.13 * F * math.cos(t), 0.06 * H * math.sin(t)
            rot = -sgn * 0.5
            e.append((sgn * 0.47 * F + ex * math.cos(rot) - ez * math.sin(rot), h(0.69) + ex * math.sin(rot) + ez * math.cos(rot)))
        ears.append(e)
    loops = [outer, heart] + ears
    tris = tessellate_polygon([[Vector((x, z, 0)) for x, z in L] for L in loops])
    flat = [p for L in loops for p in L]
    tt, tf = Bd["top_thick"], Bd["feet_thick"]
    bmr = bmesh.new()
    def thick(z): v = min(1, max(0, (z - P0) / H)); return tf + (tt - tf) * v
    back = [bmr.verts.new((x, yb - tt / 2, z)) for x, z in flat]
    front = [bmr.verts.new((x, yb - tt / 2 + thick(z), z)) for x, z in flat]
    for a, b, c in tris:
        try:
            bmr.faces.new((back[a], back[b], back[c])); bmr.faces.new((front[c], front[b], front[a]))
        except ValueError: pass
    off = 0
    for L in loops:
        n = len(L)
        for k in range(n):
            i0, i1 = off + k, off + (k + 1) % n
            try: bmr.faces.new((back[i0], back[i1], front[i1], front[i0]))
            except ValueError: pass
        off += n
    bmesh.ops.recalc_face_normals(bmr, faces=bmr.faces)
    log("bridge: height at the centre %.1f mm, feet span %.1f mm" % (H * 1000, 2 * F * 1000))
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
        bmt = bmesh.new(); uvl = bmt.loops.layers.uv.new("UVMap")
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

# ---------------------------------------------------------------------------------------------------- fine tuners
def box(bmx, c, hx, hy, hz, bevel=0.0):
    v = [bmx.verts.new((c[0] + sx * hx, c[1] + sy * hy, c[2] + sz * hz)) for sx in (-1, 1) for sy in (-1, 1) for sz in (-1, 1)]
    fs = [bmx.faces.new([v[i] for i in f]) for f in ((0, 1, 3, 2), (4, 6, 7, 5), (0, 4, 5, 1), (2, 3, 7, 6), (0, 2, 6, 4), (1, 5, 7, 3))]
    if bevel > 0:
        es = list({e for f in fs for e in f.edges})
        r = bmesh.ops.bevel(bmx, geom=es + v, offset=bevel, segments=3, affect="EDGES", profile=0.5)
        for f in r.get("faces", []): f.smooth = True

def build_tuners():
    if not any(D["tail"].get("tuners", [])): return None
    bmx = bmesh.new()
    for i, s in enumerate(BM["strings"]):
        if not D["tail"]["tuners"][i]: continue
        T = s["T"]; r = D["diameter"][i] / 2
        base_z = D["tail"]["z"]
        sc = 1.0 if KIND == "cello" else 0.62
        box(bmx, (T[0], T[1] + 0.0005 * sc, base_z + 0.0035 * sc), 0.0042 * sc, 0.0105 * sc, 0.0035 * sc, bevel=0.0012 * sc)    # body over the string end
        # thumb screw behind it (towards the end of the tailpiece)
        n = 20; rr = 0.0032 * sc; zc0, zc1 = base_z + 0.006 * sc, base_z + 0.016 * sc; yc = T[1] - 0.0125 * sc
        a = [bmx.verts.new((T[0] + rr * math.cos(2 * math.pi * k / n), yc + rr * math.sin(2 * math.pi * k / n), zc0)) for k in range(n)]
        b = [bmx.verts.new((T[0] + rr * math.cos(2 * math.pi * k / n), yc + rr * math.sin(2 * math.pi * k / n), zc1)) for k in range(n)]
        for k in range(n):
            f = bmx.faces.new((a[k], a[(k + 1) % n], b[(k + 1) % n], b[k])); f.smooth = True
        bmx.faces.new(a[::-1]); bmx.faces.new(b)
    bmesh.ops.recalc_face_normals(bmx, faces=bmx.faces)
    return new_obj("fine_tuners", bmx, [M_METAL])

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
tun = build_tuners()
if tun: parts.append(tun)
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
checks["cuts"] = cuts

# ---------------------------------------------------------------------------------------------- join, save, export
bpy.ops.object.select_all(action="DESELECT")
for o in [ob] + parts + strings: o.select_set(True)
bpy.context.view_layer.objects.active = ob
bpy.ops.object.join()
ob = bpy.context.view_layer.objects.active
ob.name = f"SM_{KINDC}"
for m in ob.data.materials:
    if m.name.endswith("_meshy"): m.name = f"M_{KINDC}_Body"
    if m.name.endswith("_endpin"): m.name = "M_Endpin"
checks["materials"] = [m.name for m in ob.data.materials]
checks["triangles"] = sum(len(p.vertices) - 2 for p in ob.data.polygons)
P = np.array([v.co[:] for v in ob.data.vertices]); checks["bounds_mesh"] = [P.min(0).round(4).tolist(), P.max(0).round(4).tolist()]
json.dump(checks, open(os.path.join(OUT, f"{KIND}_built.json"), "w"), indent=1)
bpy.ops.wm.save_as_mainfile(filepath=os.path.join(OUT, f"{KIND}_built.blend"))
if "--no-export" not in own:
    bpy.ops.export_scene.fbx(filepath=os.path.join(OUT, f"SM_{KINDC}.fbx"), use_selection=True, object_types={"MESH"},
                             apply_unit_scale=True, apply_scale_options="FBX_SCALE_ALL", mesh_smooth_type="FACE",
                             use_mesh_modifiers=False, use_tspace=True, axis_forward="-Z", axis_up="Y", embed_textures=False,
                             path_mode="COPY", bake_anim=False, use_custom_props=False)
    bpy.ops.export_scene.gltf(filepath=os.path.join(OUT, f"{KIND}_built.glb"), use_selection=True, export_format="GLB")
log("done: %d tris, materials %s" % (checks["triangles"], checks["materials"]))

"""Blender (headless): model the quartet's instruments and bows procedurally and export GLBs (metres, +Y up).
blender -b --python build_instruments.py -- <texture_dir> <out_dir>
Writes violin.glb, viola.glb, cello.glb, violin_bow.glb, viola_bow.glb, cello_bow.glb and renders a check still of each.

glTF axes of the instruments: strings/top plate face +Y, the scroll points to -Z, +X is the treble side.
  violin / viola: origin at the bottom end of the body (end button side, middle of the ribs) = the point at the player's neck.
  cello: origin at the tip of the endpin.
Bows: origin on the stick at the front of the frog (where the thumb sits), the stick runs to -Z (tip), the hair is on the -Y side.
Child empties mark attachment points (see README)."""
import bpy, bmesh, sys, os, math
import numpy as np
from mathutils import Vector
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from instr_common import params, half_outline, full_outline, plate_uv

argv = sys.argv[sys.argv.index("--") + 1:]
TEX, OUT = argv[0], argv[1]
os.makedirs(OUT, exist_ok=True)


class Builder:
    def __init__(self):
        self.bm = bmesh.new()
        self.uv = self.bm.loops.layers.uv.new("UVMap")
        self.mats = []

    def mat(self, m):
        if m not in self.mats:
            self.mats.append(m)
        return self.mats.index(m)

    def loft(self, rings, m, uvf=None, closed=True, caps=True):
        """rings: list of equal-length lists of 3D points; quads between consecutive rings."""
        mi = self.mat(m)
        vr = [[self.bm.verts.new(Vector(q)) for q in r] for r in rings]
        n = len(rings[0])
        faces = []
        for a, b in zip(vr[:-1], vr[1:]):
            for i in range(n if closed else n - 1):
                j = (i + 1) % n
                try:
                    faces.append(self.bm.faces.new((a[i], a[j], b[j], b[i])))
                except ValueError:
                    pass
        if caps and closed:
            for r in (vr[0], vr[-1]):
                try:
                    faces.append(self.bm.faces.new(r))
                except ValueError:
                    pass
        for f in faces:
            f.material_index = mi
            f.smooth = True
            for l in f.loops:
                c = l.vert.co
                l[self.uv].uv = uvf(c) if uvf else (c.y * 0.004, (c.x + c.z) * 0.004)
        return faces

    def tube(self, path, radii, m, sides=8, uvf=None):
        """Round tube along a list of points (radius per point)."""
        path = [Vector(q) for q in path]
        rings = []
        for i, q in enumerate(path):
            t = (path[min(i + 1, len(path) - 1)] - path[max(i - 1, 0)]).normalized()
            a = t.cross(Vector((1, 0, 0)))
            if a.length < 1e-3:
                a = t.cross(Vector((0, 0, 1)))
            a.normalize(); b = t.cross(a)
            r = float(radii[i] if hasattr(radii, "__len__") else radii)
            rings.append([q + r * (math.cos(k * 2 * math.pi / sides) * a + math.sin(k * 2 * math.pi / sides) * b) for k in range(sides)])
        return self.loft(rings, m, uvf)

    def box(self, lo, hi, m):
        (x0, y0, z0), (x1, y1, z1) = lo, hi
        fs = self.loft([[(x0, y0, z0), (x1, y0, z0), (x1, y0, z1), (x0, y0, z1)], [(x0, y1, z0), (x1, y1, z0), (x1, y1, z1), (x0, y1, z1)]], m)
        for f in fs:
            f.smooth = False

    def ellipsoid(self, c, r, m, n=10, zmin=-1.0):
        rings = []
        for i in range(n + 1):
            u = max(zmin, -1 + 2 * i / n)
            w = math.sqrt(max(0.0, 1 - u * u)) + 1e-4
            rings.append([(c[0] + r[0] * w * math.cos(k * math.pi / 8), c[1] + r[1] * w * math.sin(k * math.pi / 8), c[2] + r[2] * u) for k in range(16)])
        self.loft(rings, m)

    def finish(self, name, origin=(0, 0, 0)):
        bm = self.bm
        bmesh.ops.remove_doubles(bm, verts=bm.verts, dist=1e-4)
        bmesh.ops.dissolve_degenerate(bm, edges=bm.edges, dist=1e-5)
        bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
        o = Vector(origin)
        for v in bm.verts:
            v.co = (v.co - o) * 0.001
        me = bpy.data.meshes.new(name)
        bm.to_mesh(me); bm.free()
        for m in self.mats:
            me.materials.append(m)
        ob = bpy.data.objects.new(name, me)
        bpy.context.scene.collection.objects.link(ob)
        self.origin = o
        self.ob = ob
        return ob

    def marker(self, name, pos):
        e = bpy.data.objects.new(name, None)
        e.empty_display_size = 0.01
        e.location = (Vector(pos) - self.origin) * 0.001
        e.parent = self.ob
        bpy.context.scene.collection.objects.link(e)


def material(name, color=(0.5, 0.5, 0.5), rough=0.5, metal=0.0, tex=None, coat=0.0):
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    b = m.node_tree.nodes["Principled BSDF"]
    b.inputs["Base Color"].default_value = (*color, 1)
    b.inputs["Roughness"].default_value = rough
    b.inputs["Metallic"].default_value = metal
    if coat:
        b.inputs["Coat Weight"].default_value = coat
        b.inputs["Coat Roughness"].default_value = 0.08
    if tex:
        t = m.node_tree.nodes.new("ShaderNodeTexImage")
        t.image = bpy.data.images.load(tex)
        m.node_tree.links.new(t.outputs["Color"], b.inputs["Base Color"])
    return m


def smooth(t):
    t = min(1.0, max(0.0, t))
    return t * t * (3 - 2 * t)


def build_instrument(kind):
    p = params(kind)
    s, h = p["s"], p["rib"]
    L = p["body"]
    B = Builder()
    M = dict(top=material(kind + "_top", rough=0.28, tex=os.path.join(TEX, kind + "_top.png"), coat=0.6),
             back=material(kind + "_back", rough=0.26, tex=os.path.join(TEX, kind + "_back.png"), coat=0.6),
             maple=material(kind + "_maple", rough=0.28, tex=os.path.join(TEX, kind + "_maple.png"), coat=0.6),
             ebony=material(kind + "_ebony", (0.012, 0.011, 0.010), 0.32),
             bridge=material(kind + "_bridge", (0.62, 0.45, 0.25), 0.6),
             string=material(kind + "_strings", (0.75, 0.75, 0.78), 0.3, 1.0),
             metal=material(kind + "_metal", (0.08, 0.08, 0.09), 0.35, 1.0))
    out = full_outline(p, 8)
    n = len(out)
    # outward normals of the outline (it runs counter-clockwise)
    tang = np.roll(out, -1, 0) - np.roll(out, 1, 0)
    nrm = np.stack([tang[:, 1], -tang[:, 0]], 1)
    nrm /= np.linalg.norm(nrm, axis=1, keepdims=True) + 1e-9
    over = out + nrm * p["overhang"]
    spine = np.stack([np.zeros(n), np.clip(out[:, 1], 0.2 * L, 0.8 * L)], 1)
    puv = lambda c: plate_uv(p, c.x, c.y)
    per = np.concatenate([[0], np.cumsum(np.linalg.norm(np.diff(out, axis=0), axis=1))])
    # ribs
    rib_faces = B.loft([[(x, y, -h / 2) for x, y in out], [(x, y, h / 2) for x, y in out]], M["maple"], caps=False)
    for f in rib_faces:
        for l in f.loops:
            c = l.vert.co
            i = int(np.argmin((out[:, 0] - c.x) ** 2 + (out[:, 1] - c.y) ** 2))
            l[B.uv].uv = (c.z / (200 * s) + 0.5, per[i] / (200 * s))
    # plates
    ts = [0.0, 0.06, 0.14, 0.24, 0.36, 0.5, 0.64, 0.78, 0.9, 1.0]
    for sg, m in ((1, M["top"]), (-1, M["back"])):
        rings = [[(x, y, sg * h / 2) for x, y in out], [(x, y, sg * h / 2) for x, y in over],
                 [(x, y, sg * (h / 2 + p["edge"])) for x, y in over]]
        for t in ts[1:]:
            q = over * (1 - t) + spine * t
            z = h / 2 + p["edge"] + p["arch"] * smooth(t * 1.2)
            rings.append([(x, y, sg * z) for x, y in q])
        B.loft(rings, m, puv, caps=False)

    def halfwidth(y):
        sel = np.abs(out[:, 1] - y) < 6 * s
        return float(np.abs(out[sel, 0]).max()) if sel.any() else 50 * s

    def plate_z(x, y):
        t = 1 - min(1.0, abs(x) / halfwidth(y))
        return h / 2 + p["edge"] + p["arch"] * smooth(t * 1.2)

    # ---- neck, fingerboard, nut, pegbox, scroll, pegs
    y_nut = L + p["neck"]
    z_root = h / 2 + p["overstand"] + p["fb_th"]
    z_bproj = h / 2 + p["edge"] + p["arch"] + p["proj"]
    slope = (z_bproj - z_root) / (L - p["bridge_y"])
    zfb = lambda y: z_root - (y - L) * slope            # top (centre line) of the fingerboard
    y_fbe = y_nut - p["fb_len"]
    fbw = lambda y: p["fb_w0"] + (p["fb_w1"] - p["fb_w0"]) * (y_nut - y) / p["fb_len"]

    def fb_ring(y):
        w, R = fbw(y), p["fb_r"]
        r = [(x, y, zfb(y) - (R - math.sqrt(R * R - x * x))) for x in np.linspace(-w / 2, w / 2, 9)]
        zb = zfb(y) - p["fb_th"] - (R - math.sqrt(R * R - (w / 2) ** 2))
        return r + [(w / 2, y, zb), (-w / 2, y, zb)]
    B.loft([fb_ring(y) for y in np.linspace(y_fbe, y_nut, 5)], M["ebony"])

    def neck_ring(y):
        w = fbw(y) * 0.98
        zt = zfb(y) - p["fb_th"] * 0.9
        d = (13.5 + 2.5 * (y_nut - y) / p["neck"]) * s if kind != "cello" else (24 + 6 * (y_nut - y) / p["neck"])
        k = smooth((L + 32 * s - y) / (30 * s))           # the heel sweeps down to the back plate
        zb = (zt - d) * (1 - k) + (-h / 2 - p["edge"]) * k
        r = [(w / 2 * math.cos(a), y, zt + (zt - zb) * -math.sin(a)) for a in np.linspace(0, math.pi, 11)]
        return r
    B.loft([neck_ring(y) for y in np.linspace(L - 4 * s, y_nut, 12)], M["maple"])
    B.box((-p["fb_w0"] / 2, y_nut, zfb(y_nut) - p["fb_th"]), (p["fb_w0"] / 2, y_nut + 5 * s, zfb(y_nut) + 1.0 * s), M["ebony"])
    y_pb, pb_len = y_nut + 5 * s, 72 * s
    zb_pb = lambda d: zfb(y_nut) - 21 * s - 0.22 * d
    zt_pb = lambda d: zfb(y_nut) - 1 * s - 0.27 * d
    rings = []
    for d in np.linspace(0, pb_len, 5):
        w = (26 - 7 * d / pb_len) * s if kind != "cello" else (34 - 9 * d / pb_len) * s / 2.127 * 2.0
        rings.append([(-w / 2, y_pb + d, zb_pb(d)), (w / 2, y_pb + d, zb_pb(d)), (w / 2, y_pb + d, zt_pb(d)), (-w / 2, y_pb + d, zt_pb(d))])
    B.loft(rings, M["maple"])
    cy, cz = y_pb + pb_len, zb_pb(pb_len) + 21 * s
    rings = []
    turns = 1.75
    for a in np.linspace(0, 1, 44):
        th = -math.pi / 2 + a * turns * 2 * math.pi
        r1 = (21 - 16 * a) * s
        r0 = r1 - (8.5 - 4.5 * a) * s
        hw = (10 + 9 * a) * s
        cth, sth = math.cos(th), math.sin(th)
        rings.append([(-hw, cy + r1 * cth, cz + r1 * sth), (hw, cy + r1 * cth, cz + r1 * sth), (hw, cy + r0 * cth, cz + r0 * sth), (-hw, cy + r0 * cth, cz + r0 * sth)])
    B.loft(rings, M["maple"])
    B.tube([(-20 * s, cy, cz), (20 * s, cy, cz)], 5.5 * s, M["maple"], 12)   # the eye
    peg_d = [16 * s, 32 * s, 48 * s, 64 * s]
    for i, d in enumerate(peg_d):
        sg = -1 if i % 2 == 0 else 1
        zc = (zb_pb(d) + zt_pb(d)) / 2
        B.tube([(-sg * 17 * s, y_pb + d, zc), (sg * 24 * s, y_pb + d, zc)], [3.0 * s, 3.6 * s], M["ebony"], 8)
        B.ellipsoid((sg * 31 * s, y_pb + d, zc), (8 * s, 3.2 * s, 10 * s), M["ebony"], 8)

    # ---- bridge, strings, tailpiece, saddle, end button / endpin, chinrest
    yb = p["bridge_y"]
    zbt = h / 2 + p["edge"] + p["arch"] + p["bridge_h"]
    Rb = p["bridge_r"]
    btop = lambda x: zbt - (Rb - math.sqrt(Rb * Rb - x * x))
    rings = []
    for x in np.linspace(-p["bridge_w"] / 2, p["bridge_w"] / 2, 13):
        zl = plate_z(x, yb) - 2 * s
        rings.append([(x, yb - 2.3 * s, zl), (x, yb + 2.3 * s, zl), (x, yb + 0.8 * s, btop(x)), (x, yb - 0.8 * s, btop(x))])
    B.loft(rings, M["bridge"])
    y_tf = yb - 55 * s
    z_tf = h / 2 + p["edge"] + p["arch"] + p["bridge_h"] * 0.6
    y_te, z_te = 9 * s, h / 2 + p["edge"] + 11 * s
    order_peg = [0, 2, 3, 1]   # string i (low -> high) goes to this peg (G low-left, D up-left, A up-right, E low-right)
    for i in range(4):
        r = max(0.35, p["string_d"][i] / 2) * (1.0 if kind == "cello" else 1.25)
        xn, xb, xt = (i - 1.5) * p["nut_sp"], (i - 1.5) * p["bridge_sp"], (i - 1.5) * 6.5 * s
        d = peg_d[order_peg[i]]
        path = [(xn * 0.5, y_pb + d, (zb_pb(d) + zt_pb(d)) / 2), (xn, y_nut + 2.5 * s, zfb(y_nut) + 1.0 * s + r),
                (xb, yb, btop(xb) + r), (xt, y_tf, z_tf + 3.0 * s)]
        B.tube(path, r, M["string"], 6)
    rings = []
    for a in np.linspace(0, 1, 6):
        y = y_tf + (y_te - y_tf) * a
        w = (40 - 21 * a ** 1.3) * s
        z = z_tf + (z_te - z_tf) * a
        rings.append([(-w / 2, y, z), (-w / 4, y, z + 3.2 * s), (w / 4, y, z + 3.2 * s), (w / 2, y, z), (w / 4, y, z - 1.5 * s), (-w / 4, y, z - 1.5 * s)])
    B.loft(rings, M["ebony"])
    B.tube([(-3 * s, y_te, z_te), (-3 * s, 1 * s, h / 2 + p["edge"] + 4 * s), (-3 * s, -1.5 * s, 2 * s)], 0.7 * s, M["ebony"], 6)   # tailgut
    B.tube([(3 * s, y_te, z_te), (3 * s, 1 * s, h / 2 + p["edge"] + 4 * s), (3 * s, -1.5 * s, 2 * s)], 0.7 * s, M["ebony"], 6)
    B.box((-17 * s, -1 * s, h / 2), (17 * s, 6 * s, h / 2 + p["edge"] + 4 * s), M["ebony"])   # saddle
    origin = (0, 0, 0)
    if p["endpin"]:
        B.tube([(0, 2, 0), (0, -28, 0)], [15, 11], M["ebony"], 12)
        B.tube([(0, -28, 0), (0, -28 - p["endpin"] + 12, 0)], 4.0, M["metal"], 8)
        B.tube([(0, -28 - p["endpin"] + 12, 0), (0, -28 - p["endpin"], 0)], [6, 3], M["ebony"], 8)
        origin = (0, -28 - p["endpin"], 0)
    else:
        B.tube([(0, 2 * s, 0), (0, -7 * s, 0), (0, -12 * s, 0)], [4.5 * s, 7.5 * s, 6 * s], M["ebony"], 12)
    if p["chinrest"]:
        cx, cyy = -46 * s, 42 * s
        zc = plate_z(cx, cyy) + 9 * s
        rings = []
        for i, (rr, dz) in enumerate([(0.15, -2.5), (0.6, -3.5), (0.9, -1.5), (1.0, 2.0), (0.93, 4.0), (0.75, 1.2), (0.4, -0.3), (0.05, -0.8)]):
            rings.append([(cx + 31 * s * rr * math.cos(k * math.pi / 10), cyy + 40 * s * rr * math.sin(k * math.pi / 10), zc + dz * s) for k in range(20)])
        B.loft(rings, M["ebony"])
        for dx in (-8 * s, 8 * s):   # the clamp legs at the bottom edge
            B.tube([(dx - 30 * s, 6 * s, zc - 2 * s), (dx - 30 * s, 1.5 * s, h / 2 + p["edge"]), (dx - 30 * s, 1.5 * s, -h / 2 - p["edge"])], 1.2 * s, M["metal"], 6)
    ob = B.finish(kind, origin)
    zs = lambda y: zfb(y) + 2 * s
    B.marker("grip_neck", (0, y_nut - 45 * s, zfb(y_nut - 45 * s) - p["fb_th"] - 8 * s))   # left hand, first position (centre of the neck)
    B.marker("nut", (0, y_nut, zfb(y_nut)))
    B.marker("bow_contact", (0, yb + (30 * s if kind != "cello" else 75), btop(0) + 1.5 * s))      # where the bow hair meets the strings
    B.marker("bridge_top", (0, yb, btop(0)))
    B.marker("scroll", (0, cy, cz))
    B.marker("body_center", (0, L / 2, 0))
    if p["chinrest"]:
        B.marker("chin", (-46 * s, 42 * s, plate_z(-46 * s, 42 * s) + 12 * s))
        B.marker("shoulder", (10 * s, 45 * s, -h / 2 - p["edge"] - p["arch"] * 0.6))               # back plate, rests on the collarbone / shoulder
    else:
        B.marker("endpin_tip", origin)
        B.marker("knee_left", (-0.45 * 440, 0.30 * L, 0))     # lower-bout ribs where the knees hold the cello
        B.marker("knee_right", (0.45 * 440, 0.30 * L, 0))
        B.marker("chest", (0, L - 40, -h / 2 - p["edge"] - 10))  # upper back edge leans against the sternum
    return ob


def build_bow(kind):
    q = dict(violin=dict(total=745, r0=4.3, r1=2.7, frog=(45, 20, 13), hair=9.5, head=22),
             viola=dict(total=742, r0=4.5, r1=2.9, frog=(46, 21, 14), hair=10.5, head=23),
             cello=dict(total=715, r0=4.9, r1=3.1, frog=(50, 23, 15.5), hair=11.5, head=25))[kind]
    B = Builder()
    M = dict(stick=material(kind + "_bow_stick", (0.20, 0.075, 0.035), 0.25, coat=0.5), ebony=material(kind + "_bow_ebony", (0.012, 0.011, 0.010), 0.3),
             silver=material(kind + "_bow_silver", (0.8, 0.8, 0.82), 0.25, 1.0), hair=material(kind + "_bow_hair", (0.85, 0.80, 0.68), 0.8),
             ivory=material(kind + "_bow_tip", (0.9, 0.88, 0.8), 0.4))
    fl, fh, fw = q["frog"]
    y0, y1 = -fl - 3, q["total"] - fl - 3 - 14
    camber = 8.5
    zst = lambda y: -camber * math.sin(math.pi * max(0.0, min(1.0, y / y1))) ** 1.3
    ys = np.linspace(y0, y1, 28)
    B.tube([(0, y, zst(y)) for y in ys], [q["r0"] + (q["r1"] - q["r0"]) * smooth((y - 60) / (y1 - 60)) for y in ys], M["stick"], 8)
    B.tube([(0, y0 - 14, 0), (0, y0, 0)], q["r0"] + 0.5, M["silver"], 8)                 # screw button
    B.tube([(0, 2, zst(2)), (0, 24, zst(24))], q["r0"] + 0.9, M["ebony"], 8)             # thumb leather
    B.tube([(0, 24, zst(24)), (0, 78, zst(78))], q["r0"] + 0.45, M["silver"], 8)         # silver winding
    # frog: ebony block under the stick, slanted throat at the front
    zt, zb = -q["r0"] + 0.5, -fh
    B.loft([[(-fw / 2, -fl, zt), (fw / 2, -fl, zt), (fw / 2, -fl, zb + 3), (-fw / 2, -fl, zb + 3)],
            [(-fw / 2, -fl + 5, zt), (fw / 2, -fl + 5, zt), (fw / 2, -fl + 5, zb), (-fw / 2, -fl + 5, zb)],
            [(-fw / 2, -8, zt), (fw / 2, -8, zt), (fw / 2, -8, zb), (-fw / 2, -8, zb)],
            [(-fw / 2, 0, zt), (fw / 2, 0, zt), (fw / 2, -3, zb + 9), (-fw / 2, -3, zb + 9)]], M["ebony"])
    B.box((-fw / 2 - 0.3, -12, zb - 0.3), (fw / 2 + 0.3, -3, zb + 6), M["silver"])       # ferrule
    # head
    hy = y1
    hz = zst(y1)
    hh = q["head"]
    B.loft([[(-q["r1"], hy - 16, hz), (q["r1"], hy - 16, hz), (q["r1"], hy - 16, hz - 2), (-q["r1"], hy - 16, hz - 2)],
            [(-4.5, hy - 6, hz + 1), (4.5, hy - 6, hz + 1), (5, hy - 14, hz - hh), (-5, hy - 14, hz - hh)],
            [(-1.5, hy + 12, hz - hh + 4), (1.5, hy + 12, hz - hh + 4), (2.5, hy + 9, hz - hh), (-2.5, hy + 9, hz - hh)]], M["stick"])
    B.box((-5, hy - 14, hz - hh - 1.0), (5, hy + 9, hz - hh), M["ivory"])
    # hair ribbon
    hw = q["hair"] / 2
    ya, yb_ = -6, hy - 10
    za, zb2 = zb + 1.5, hz - hh + 0.5
    B.box((-hw, ya, min(za, zb2) - 0.01), (hw, ya + 0.01, min(za, zb2)), M["hair"])
    B.loft([[(-hw, ya, za - 0.35), (hw, ya, za - 0.35), (hw, ya, za + 0.35), (-hw, ya, za + 0.35)],
            [(-hw, yb_, zb2 - 0.35), (hw, yb_, zb2 - 0.35), (hw, yb_, zb2 + 0.35), (-hw, yb_, zb2 + 0.35)]], M["hair"])
    ob = B.finish(kind + "_bow", (0, 0, 0))
    B.marker("tip", (0, hy + 12, hz - hh + 4))
    B.marker("hair_frog", (0, ya, za))
    B.marker("hair_tip", (0, yb_, zb2))
    B.marker("hair_mid", (0, (ya + yb_) / 2, (za + zb2) / 2))
    B.marker("balance", (0, 190, zst(190)))
    return ob


def export(ob, name):
    bpy.ops.object.select_all(action="DESELECT")
    ob.select_set(True)
    for c in ob.children:
        c.select_set(True)
    bpy.context.view_layer.objects.active = ob
    bpy.ops.export_scene.gltf(filepath=os.path.join(OUT, name + ".glb"), export_format="GLB", use_selection=True, export_yup=True,
                              export_image_format="JPEG", export_jpeg_quality=92, export_animations=False)
    tris = sum(len(f.vertices) - 2 for f in ob.data.polygons)
    dims = [round(d, 4) for d in ob.dimensions]
    print("EXPORTED", name, "tris", tris, "dims(m, blender xyz)", dims)


def render(ob, name):
    sc = bpy.context.scene
    for o in sc.objects:
        if o.type == "MESH":
            o.hide_render = o is not ob
    lo = Vector((min(v.co.x for v in ob.data.vertices), min(v.co.y for v in ob.data.vertices), min(v.co.z for v in ob.data.vertices)))
    hi = Vector((max(v.co.x for v in ob.data.vertices), max(v.co.y for v in ob.data.vertices), max(v.co.z for v in ob.data.vertices)))
    c = (lo + hi) / 2
    span = (hi - lo).length
    cam = sc.camera
    cam.data.type = "ORTHO"
    for tag, d, up in (("front", Vector((0, 0, 1)), "Y"), ("side", Vector((-1, 0, 0.0)), "Z"), ("q34", Vector((0.55, -0.35, 0.75)), "Y"), ("back", Vector((0, 0, -1)), "Y")):
        cam.location = c + d.normalized() * 3
        cam.rotation_euler = (c - cam.location).to_track_quat("-Z", up).to_euler()
        cam.data.ortho_scale = span * 1.05
        sc.render.resolution_x, sc.render.resolution_y = (700, 1400)
        sc.render.filepath = os.path.join(OUT, "check_%s_%s.png" % (name, tag))
        bpy.ops.render.render(write_still=True)


bpy.ops.wm.read_factory_settings(use_empty=True)
sc = bpy.context.scene
for e in ("BLENDER_EEVEE_NEXT", "BLENDER_EEVEE"):
    try:
        sc.render.engine = e; break
    except Exception:
        pass
w = bpy.data.worlds.new("w"); sc.world = w; w.use_nodes = True
w.node_tree.nodes["Background"].inputs[0].default_value = (0.7, 0.7, 0.7, 1)
for rot, en in (((math.radians(40), 0, math.radians(-30)), 2.5), ((math.radians(-140), 0, math.radians(40)), 2.0), ((math.radians(80), 0, math.radians(120)), 1.5)):
    l = bpy.data.lights.new("s", "SUN"); l.energy = en; l.angle = 0.8
    o = bpy.data.objects.new("s", l); o.rotation_euler = rot; sc.collection.objects.link(o)
cam = bpy.data.objects.new("cam", bpy.data.cameras.new("cam")); sc.collection.objects.link(cam); sc.camera = cam
try:
    sc.view_settings.view_transform = "Standard"
except Exception:
    pass
for kind in ("violin", "viola", "cello"):
    ob = build_instrument(kind); export(ob, kind); render(ob, kind)
    bw = build_bow(kind); export(bw, kind + "_bow"); render(bw, kind + "_bow")

"""Procedural mid-century passenger coach for the Different Trains VR scene (Blender 5.2, Cycles).

Modelled on the carriage of the quartet composite: worn olive mohair high-back benches with piped edges on
greige steel frames (flat-bar aisle brackets, pedestals, grab handles), greige/cream painted walls and window
posts, an olive-brown lower wall with a louvred heater duct, cast-aluminium windows with rounded panes, rubber
gaskets and four-pane transoms, a ribbed cream ceiling with globe lamps and luggage racks, and a plank floor.

Real-time photorealism:
  * every static surface carries a second UV set ("LM"); the coach is split into lightmap groups (near-zone
    seats, near-zone shell, the rest), each with its own atlas, so the texels go where the viewer is;
  * Cycles bakes the diffuse lighting (sky through the windows + lamps) into each atlas, plus a procedural
    grime/wear pass (cavity dirt, worn edges, stains) that the encoder multiplies into the lightmap;
  * an equirectangular HDR reflection probe is rendered from the viewer's position for speculars;
  * materials are exported by name only; the viewer (src/train/coach.js) assigns the KTX2 texture sets
    listed in public/train/coach.json.

  blender --background --factory-startup --python tools/train3d/build_coach.py -- [--samples 1536] [--lm 3072]
          [--no-bake] [--preview] [--no-probe] [--no-export] [--cpu] [--dev (write to public/train/coach_dev)]
Outputs: public/train/coach.glb (Draco), public/train/coach.json, .work/train3d/lm_<group>.npy,
         .work/train3d/grime_<group>.npy, .work/train3d/coach_probe.exr, .work/train3d/coach.blend
Then: python tools/train3d/encode_lightmap.py   (denoise, combine, write public/train/coach_lm_*.ktx2 + probe)
"""
import json
import math
import random
import sys
import time
from pathlib import Path

import bmesh
import bpy
import numpy as np
from mathutils import Matrix, Vector, noise

ROOT = Path(__file__).resolve().parents[2]
TEX = ROOT / "public" / "textures" / "coach"
OUT = ROOT / "public" / "train" / ("coach_dev" if "--dev" in sys.argv else "")
WORK = ROOT / ".work" / "train3d"

argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
def arg(name, default):
    return type(default)(argv[argv.index(name) + 1]) if name in argv else default
SAMPLES = arg("--samples", 1536)
LM_SIZE = arg("--lm", 3072)   # the WASM KTX2 encoder takes at most ~3500 x 3500
NO_BAKE = "--no-bake" in argv
PREVIEW = "--preview" in argv
NO_PROBE = "--no-probe" in argv
NO_EXPORT = "--no-export" in argv
T0 = time.time()
def log(*a):
    print(f"[{time.time() - T0:6.1f}s]", *a, flush=True)

# ----------------------------------------------------------------------------- dimensions (metres, Z up)
L = 14.0          # interior length (x from -L/2 to L/2)
HW = 1.45         # half width: window walls at y = -HW (far, the quartet side) and +HW
WALL_H = 2.0      # side wall height where the ceiling arc starts
APEX = 2.55       # ceiling apex
PITCH = 1.0       # window / seat-row pitch
SILL = 0.80       # bottom of the window opening
WIN_TOP = 1.82    # top of the window opening
TRANSOM = 1.50    # centre of the transom bar
WIN_W = 0.80      # opening width
AISLE = 0.47      # half aisle width (bench aisle edge at |y| = AISLE)
VIEW = (0.95, 0.42, 1.2)      # the viewer (three.js (0.95, 1.2, -0.42))
NEAR = (-2.0, 4.0)            # x range of the high-detail / high-texel zone around the viewer

random.seed(7)
bpy.ops.wm.read_factory_settings(use_empty=True)
WORK.mkdir(parents=True, exist_ok=True)
scene = bpy.context.scene
scene.unit_settings.system = "METRIC"

# ----------------------------------------------------------------------------- materials
# Runtime definition (exported to coach.json) + Blender preview/bake material + grime parameters.
#   tex: texture set in public/train/coach_tex (<tex>_albedo.ktx2, <tex>_nr.ktx2), tile: metres per repeat
#   grime: (cavity dirt, edge wear amount, edge wear value (x2 encoding: >1 lighter, <1 darker), stains)
MATS = {
    "Mohair":      dict(tex="mohair", tile=0.50, color=(1.0, 1.0, 1.0), rough=0.95, metal=0.0, sheen=0.55, grime=(0.55, 0.65, 1.45, 0.16)),
    "Piping":      dict(tex="mohair", tile=0.50, color=(1.25, 1.2, 1.1), rough=0.9, metal=0.0, sheen=0.4, grime=(0.45, 0.3, 1.3, 0.1)),
    "PaintGreige": dict(tex="paint_greige", tile=0.6, color=(1, 1, 1), rough=0.45, metal=0.0, nr=True, grime=(0.65, 0.5, 0.5, 0.10)),
    "WallCream":   dict(tex="paint_cream", tile=1.0, color=(1, 1, 1), rough=0.5, metal=0.0, nr=True, grime=(0.55, 0.2, 0.6, 0.08)),
    "Ceiling":     dict(tex="paint_cream", tile=1.3, color=(1.04, 1.03, 1.0), rough=0.6, metal=0.0, grime=(0.5, 0.1, 0.6, 0.10)),
    "WallOlive":   dict(tex="paint_olive", tile=1.0, color=(1, 1, 1), rough=0.45, metal=0.0, nr=True, grime=(0.6, 0.35, 1.35, 0.12)),
    "Aluminium":   dict(tex="aluminium", tile=0.3, color=(1.15, 1.15, 1.12), rough=0.48, metal=0.55, grime=(0.7, 0.25, 1.25, 0.08)),
    "Chrome":      dict(color=(0.80, 0.80, 0.77), rough=0.16, metal=1.0, grime=(0.4, 0.0, 1.0, 0.04)),
    "Brass":       dict(color=(0.70, 0.54, 0.30), rough=0.32, metal=1.0, grime=(0.5, 0.0, 1.0, 0.05)),
    "DarkSteel":   dict(color=(0.085, 0.082, 0.075), rough=0.5, metal=0.5, grime=(0.4, 0.3, 1.5, 0.05)),
    "Rubber":      dict(color=(0.025, 0.025, 0.024), rough=0.75, metal=0.0, grime=(0.3, 0.0, 1.0, 0.1)),
    "Black":       dict(color=(0.008, 0.008, 0.008), rough=1.0, metal=0.0, grime=(0.0, 0.0, 1.0, 0.0)),
    "Floor":       dict(tex="floor_wood", tile=1.6, color=(1, 1, 1), rough=0.55, metal=0.0, nr=True, grime=(0.75, 0.35, 1.3, 0.22)),
    "DoorGlass":   dict(color=(0.16, 0.18, 0.18), rough=0.12, metal=0.0, grime=(0.4, 0.0, 1.0, 0.05)),
    "Glass":       dict(color=(0.8, 0.85, 0.85), rough=0.05, metal=0.0),
    "LampGlobe":   dict(color=(1.0, 0.9, 0.75), rough=0.3, metal=0.0, emission=(1.0, 0.86, 0.66), emission_strength=4.0),
}
# fallback flat colours when a texture set is missing (and for the Cycles bounce light)
FLAT = {"mohair": (0.19, 0.15, 0.05), "paint_greige": (0.30, 0.27, 0.21), "paint_cream": (0.55, 0.52, 0.42),
        "paint_olive": (0.10, 0.07, 0.035), "aluminium": (0.31, 0.31, 0.29), "floor_wood": (0.075, 0.042, 0.025)}


def make_material(name, d):
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    nt = m.node_tree
    bsdf = nt.nodes["Principled BSDF"]
    bsdf.inputs["Roughness"].default_value = d.get("rough", 0.6)
    bsdf.inputs["Metallic"].default_value = d.get("metal", 0.0)
    col = d.get("color", (1, 1, 1))
    tex = d.get("tex")
    p = TEX / f"{tex}_albedo.jpg" if tex else None
    if p and p.exists():
        t = nt.nodes.new("ShaderNodeTexImage")
        t.image = bpy.data.images.load(str(p), check_existing=True)
        mul = nt.nodes.new("ShaderNodeVectorMath")
        mul.operation = "MULTIPLY"
        mul.inputs[1].default_value = col
        nt.links.new(t.outputs["Color"], mul.inputs[0])
        nt.links.new(mul.outputs["Vector"], bsdf.inputs["Base Color"])
    else:
        f = FLAT.get(tex, (1, 1, 1)) if tex else (1, 1, 1)
        bsdf.inputs["Base Color"].default_value = (min(1, f[0] * col[0]), min(1, f[1] * col[1]), min(1, f[2] * col[2]), 1)
    if d.get("emission"):
        bsdf.inputs["Emission Color"].default_value = (*d["emission"], 1)
        bsdf.inputs["Emission Strength"].default_value = d["emission_strength"]
    return m


BMAT = {k: make_material(k, d) for k, d in MATS.items()}


def make_grime(name, params):
    """Emission = lightmap multiplier / 2: cavity dirt (AO x noise), worn edges (Bevel normal), large stains."""
    dirt, edge_amt, edge_val, stain = params
    m = bpy.data.materials.new("G_" + name)
    m.use_nodes = True
    nt = m.node_tree
    nt.nodes.clear()
    N = nt.nodes.new
    def math_(op, a, b=None, clamp=False):
        n = N("ShaderNodeMath"); n.operation = op; n.use_clamp = clamp
        for i, v in enumerate((a, b)):
            if v is None:
                continue
            if isinstance(v, (int, float)):
                n.inputs[i].default_value = v
            else:
                nt.links.new(v, n.inputs[i])
        return n.outputs[0]
    geo = N("ShaderNodeNewGeometry")
    def noise_(scale, detail):
        n = N("ShaderNodeTexNoise"); n.inputs["Scale"].default_value = scale; n.inputs["Detail"].default_value = detail
        nt.links.new(geo.outputs["Position"], n.inputs["Vector"])
        return n.outputs["Factor"]
    n1, n2, n3, n4 = noise_(14.0, 5.0), noise_(55.0, 3.0), noise_(1.7, 4.0), noise_(160.0, 2.0)
    ao = N("ShaderNodeAmbientOcclusion"); ao.inputs["Distance"].default_value = 0.07; ao.samples = 16
    ao2 = N("ShaderNodeAmbientOcclusion"); ao2.inputs["Distance"].default_value = 0.35; ao2.samples = 16
    cav = math_("MULTIPLY", math_("SUBTRACT", 1.0, ao.outputs["AO"]), math_("ADD", math_("MULTIPLY", n1, 1.6), 0.35))
    cav = math_("MULTIPLY", cav, 2.2, clamp=True)
    wide = math_("MULTIPLY", math_("SUBTRACT", 1.0, ao2.outputs["AO"]), math_("MULTIPLY", n3, 0.9), clamp=True)
    dirtmix = math_("MULTIPLY", math_("ADD", cav, math_("MULTIPLY", wide, 0.5)), dirt, clamp=True)
    # worn edges: convex vertices (Pointiness is 0.5 on flat surfaces; every edge here is bevelled or rounded)
    e = math_("MULTIPLY", math_("SUBTRACT", geo.outputs["Pointiness"], 0.515), 14.0, clamp=True)
    chips = math_("MULTIPLY", math_("SUBTRACT", math_("ADD", math_("MULTIPLY", n2, 0.6), math_("MULTIPLY", n4, 0.4)), 0.40), 6.0, clamp=True)
    edge = math_("MULTIPLY", math_("MULTIPLY", e, chips), edge_amt, clamp=True)
    stainmul = math_("ADD", 1.0, math_("MULTIPLY", math_("SUBTRACT", n3, 0.5), 2.0 * stain))
    # colour = mix(stain, dirt colour, dirtmix) then mix(., edge_val, edge); all x0.5
    def mixc(a_rgb, b_rgb, t):   # per-channel scalars
        return [math_("ADD", math_("MULTIPLY", a, math_("SUBTRACT", 1.0, t)), math_("MULTIPLY", b, t)) for a, b in zip(a_rgb, b_rgb)]
    base = [stainmul, stainmul, stainmul]
    dcol = [0.52, 0.44, 0.34]
    c = mixc(base, dcol, dirtmix)
    c = mixc(c, [edge_val] * 3, edge)
    comb = N("ShaderNodeCombineColor")
    for i in range(3):
        nt.links.new(math_("MULTIPLY", c[i], 0.5), comb.inputs[i])
    em = N("ShaderNodeEmission")
    nt.links.new(comb.outputs[0], em.inputs["Color"])
    out = N("ShaderNodeOutputMaterial")
    nt.links.new(em.outputs[0], out.inputs["Surface"])
    return m


# ----------------------------------------------------------------------------- mesh helpers (bmesh, no bpy.ops)
ALL = []   # every piece: object with ["mat"]


def obj_from_bm(name, bm, mat, M=None, recalc=True, toward=None, smooth=True):
    if recalc:
        bmesh.ops.recalc_face_normals(bm, faces=bm.faces[:])
    if toward is not None:   # open sheets: make the (area-weighted) normals face this direction
        bm.normal_update()
        s = sum((f.normal * f.calc_area()).dot(Vector(toward)) for f in bm.faces)
        if s < 0:
            bmesh.ops.reverse_faces(bm, faces=bm.faces[:])
    if smooth:
        for f in bm.faces:
            f.smooth = True
    me = bpy.data.meshes.new(name)
    bm.to_mesh(me)
    bm.free()
    if M is not None:
        me.transform(M)
    me.materials.append(BMAT[mat])
    o = bpy.data.objects.new(name, me)
    scene.collection.objects.link(o)
    o["mat"] = mat
    ALL.append(o)
    return o


def rbox(name, size, loc, mat, r=0.003, seg=1, rot=None, M=None):
    """Box with bevelled edges."""
    bm = bmesh.new()
    bmesh.ops.create_cube(bm, size=1.0)
    for v in bm.verts:
        v.co = Vector((v.co.x * size[0], v.co.y * size[1], v.co.z * size[2]))
    r = min(r, 0.45 * min(size))
    if r > 0:
        bmesh.ops.bevel(bm, geom=bm.edges[:], offset=r, segments=seg, affect="EDGES", profile=0.5)
    T = Matrix.Translation(loc)
    if rot is not None:
        from mathutils import Euler
        T = T @ Euler(rot).to_matrix().to_4x4()
    if M is not None:
        T = M @ T
    return obj_from_bm(name, bm, mat, T)


def fillet(pts, radius, seg=6):
    """Round the interior corners of an open polyline (quadratic Bezier arcs)."""
    pts = [Vector(p) for p in pts]
    out = [pts[0]]
    for i in range(1, len(pts) - 1):
        a, p, b = pts[i - 1], pts[i], pts[i + 1]
        u, v = (a - p), (b - p)
        d = min(radius, 0.45 * u.length, 0.45 * v.length)
        p0, p1 = p + u.normalized() * d, p + v.normalized() * d
        for k in range(seg + 1):
            t = k / seg
            out.append((1 - t) ** 2 * p0 + 2 * t * (1 - t) * p + t * t * p1)
    out.append(pts[-1])
    return out


def rrect(w, h, r, seg=8):
    """Closed rounded rectangle outline, CCW, centred on the origin: list of (a, b)."""
    pts = []
    for cx, cy, a0 in ((w / 2 - r, h / 2 - r, 0), (-w / 2 + r, h / 2 - r, 90), (-w / 2 + r, -h / 2 + r, 180), (w / 2 - r, -h / 2 + r, 270)):
        for k in range(seg + 1):
            a = math.radians(a0 + 90 * k / seg)
            pts.append((cx + r * math.cos(a), cy + r * math.sin(a)))
    return pts


def circle(r, n=8):
    return [(r * math.cos(2 * math.pi * k / n), r * math.sin(2 * math.pi * k / n)) for k in range(n)]


def sweep(name, path, profile, mat, closed=False, normal=None, M=None):
    """Extrude a closed 2D profile [(a, b)] along a 3D path. With `normal` (planar paths) b runs along the plane
    normal and a across the path in the plane (mitred); otherwise the frame is parallel-transported."""
    P = [Vector(p) for p in path]
    n = len(P)
    bm = bmesh.new()
    rings = []
    A_prev = None
    for i in range(n):
        if closed:
            d0, d1 = P[i] - P[i - 1], P[(i + 1) % n] - P[i]
        else:
            d0 = P[i] - P[i - 1] if i > 0 else P[1] - P[0]
            d1 = P[i + 1] - P[i] if i < n - 1 else P[-1] - P[-2]
        d0, d1 = d0.normalized(), d1.normalized()
        T = (d0 + d1)
        T = T.normalized() if T.length > 1e-6 else d1
        mitre = 1.0 / max(0.35, math.sqrt(max(0.0, (1 + d0.dot(d1)) / 2)))
        if normal is not None:
            B = Vector(normal).normalized()
            A = B.cross(T).normalized()
        else:
            if A_prev is None:
                ref = Vector((0, 0, 1)) if abs(T.z) < 0.9 else Vector((1, 0, 0))
                A = (ref - T * ref.dot(T)).normalized()
            else:
                A = (A_prev - T * A_prev.dot(T)).normalized()
            B = T.cross(A)
            mitre = 1.0
        A_prev = A
        rings.append([bm.verts.new(P[i] + A * (a * mitre) + B * b) for a, b in profile])
    m = len(profile)
    for i in range(n if closed else n - 1):
        r0, r1 = rings[i], rings[(i + 1) % n]
        for k in range(m):
            bm.faces.new((r0[k], r0[(k + 1) % m], r1[(k + 1) % m], r1[k]))
    if not closed:
        bm.faces.new(rings[0][::-1])
        bm.faces.new(rings[-1])
    return obj_from_bm(name, bm, mat, M)


def tube(name, path, r, mat, n=8, closed=False, M=None):
    return sweep(name, path, circle(r, n), mat, closed=closed, M=M)


def bar_profile(w, t, c=0.0015):
    """Flat bar cross-section (a = width, b = thickness) with chamfered corners."""
    a, b = w / 2, t / 2
    return [(a - c, -b), (a, -b + c), (a, b - c), (a - c, b), (-a + c, b), (-a, b - c), (-a, -b + c), (-a + c, -b)]


def lathe(name, prof, loc, mat, n=20, M=None):
    """Surface of revolution about z: prof = [(radius, z)] bottom to top."""
    bm = bmesh.new()
    rings = []
    for r, z in prof:
        if r < 1e-6:
            rings.append([bm.verts.new((0, 0, z))])
        else:
            rings.append([bm.verts.new((r * math.cos(2 * math.pi * k / n), r * math.sin(2 * math.pi * k / n), z)) for k in range(n)])
    for a, b in zip(rings, rings[1:]):
        for k in range(n):
            k2 = (k + 1) % n
            if len(a) == 1 and len(b) == 1:
                continue
            if len(a) == 1:
                bm.faces.new((a[0], b[k], b[k2]))
            elif len(b) == 1:
                bm.faces.new((a[k], a[k2], b[0]))
            else:
                bm.faces.new((a[k], a[k2], b[k2], b[k]))
    T = Matrix.Translation(loc)
    return obj_from_bm(name, bm, mat, (M @ T) if M is not None else T)


def rivets(name, items, mat, n=6, M=None):
    """Low-poly domed heads: items = [(position, normal, radius)]."""
    bm = bmesh.new()
    for pos, nrm, r in items:
        nrm = Vector(nrm).normalized()
        ref = Vector((0, 0, 1)) if abs(nrm.z) < 0.9 else Vector((1, 0, 0))
        u = nrm.cross(ref).normalized()   # u x v = nrm (right handed)
        v = nrm.cross(u)
        p = Vector(pos)
        base = [bm.verts.new(p + (u * math.cos(2 * math.pi * k / n) + v * math.sin(2 * math.pi * k / n)) * r) for k in range(n)]
        mid = [bm.verts.new(p + (u * math.cos(2 * math.pi * k / n) + v * math.sin(2 * math.pi * k / n)) * r * 0.62 + nrm * r * 0.42) for k in range(n)]
        top = bm.verts.new(p + nrm * r * 0.55)
        for k in range(n):
            k2 = (k + 1) % n
            bm.faces.new((base[k], base[k2], mid[k2], mid[k]))
            bm.faces.new((mid[k], mid[k2], top))
    return obj_from_bm(name, bm, mat, M, recalc=False)


def pillow(name, size, r, n, mat, crown=(0, 0, 0), lump=0.0, seed=0.0, sag=None, K=4, M=None, bottom=True):
    """Upholstered slab: a rounded box on a lattice (n = inner divisions per axis, K = fillet segments per side)
    with crowned faces, low-frequency lumps and optional seat dips (sag = (depth, [(x, y)], sx, sy) on +z)."""
    h = [s / 2 for s in size]
    axes = []
    for a in range(3):
        inner = h[a] - r
        c = [-inner + 2 * inner * i / n[a] for i in range(n[a] + 1)]
        f = [inner + r * math.tan(math.radians(45 * k / K)) for k in range(1, K + 1)]
        axes.append([-x for x in reversed(f)] + c + f)
    dims = [len(a) for a in axes]
    bm = bmesh.new()
    cache = {}
    def vert(i, j, k):
        key = (i, j, k)
        if key in cache:
            return cache[key]
        p = Vector((axes[0][i], axes[1][j], axes[2][k]))
        inner = Vector((max(-(h[0] - r), min(h[0] - r, p.x)), max(-(h[1] - r), min(h[1] - r, p.y)), max(-(h[2] - r), min(h[2] - r, p.z))))
        d = p - inner
        nd = d.normalized() if d.length > 1e-9 else Vector((0, 0, 0))
        q = inner + nd * r
        w = [1 - (inner[a] / (h[a] - r)) ** 2 for a in range(3)]
        for a in range(3):   # crown: bulge the faces
            b, c2 = (a + 1) % 3, (a + 2) % 3
            q[a] += crown[a] * w[b] * w[c2] * nd[a]
        if lump:
            q += nd * lump * noise.noise(Vector((q.x * 5.0 + seed, q.y * 5.0 - seed, q.z * 5.0 + 2 * seed)))
        if sag and nd.z > 0:
            depth, spots, sx, sy = sag
            q.z -= depth * nd.z * sum(math.exp(-((q.x - px) / sx) ** 2 - ((q.y - py) / sy) ** 2) for px, py in spots)
        cache[key] = bm.verts.new(q)
        return cache[key]
    I, J, Kz = dims[0] - 1, dims[1] - 1, dims[2] - 1
    for k in ((0, Kz) if bottom else (Kz,)):
        for i in range(I):
            for j in range(J):
                bm.faces.new((vert(i, j, k), vert(i + 1, j, k), vert(i + 1, j + 1, k), vert(i, j + 1, k)))
    for j in (0, J):
        for i in range(I):
            for k in range(Kz):
                bm.faces.new((vert(i, j, k), vert(i + 1, j, k), vert(i + 1, j, k + 1), vert(i, j, k + 1)))
    for i in (0, I):
        for j in range(J):
            for k in range(Kz):
                bm.faces.new((vert(i, j, k), vert(i, j + 1, k), vert(i, j + 1, k + 1), vert(i, j, k + 1)))
    return obj_from_bm(name, bm, mat, M)


def rrect_sd(x, z, w, h, r):
    qx, qz = abs(x) - (w / 2 - r), abs(z) - (h / 2 - r)
    return math.hypot(max(qx, 0), max(qz, 0)) + min(max(qx, qz), 0) - r


def hole_plate(name, cell, hole, y_front, y_back, inward, mat, n=64):
    """A plate in the xz plane filling `cell` (x0, x1, z0, z1) with a rounded-rectangular hole
    (cx, cz, w, h, r); the front face is at y_front and the hole's wall runs back to y_back.
    Returns the hole outline (for gaskets)."""
    x0, x1, z0, z1 = cell
    cx, cz, w, h, r = hole
    angs = set(2 * math.pi * k / n for k in range(n))
    for X in (x0, x1):
        for Z in (z0, z1):
            angs.add(math.atan2(Z - cz, X - cx) % (2 * math.pi))
    for sx in (1, -1):       # denser at the rounded corners
        for sz in (1, -1):
            for k in range(7):
                a = math.radians(90 * k / 6)
                angs.add(math.atan2(sz * (h / 2 - r + r * math.sin(a)), sx * (w / 2 - r + r * math.cos(a))) % (2 * math.pi))
    angs = sorted(angs)
    bm = bmesh.new()
    inner_f, inner_b, outer = [], [], []
    outline = []
    for a in angs:
        dx, dz = math.cos(a), math.sin(a)
        lo, hi = 0.0, max(w, h)
        for _ in range(40):
            mid = (lo + hi) / 2
            if rrect_sd(dx * mid, dz * mid, w, h, r) < 0:
                lo = mid
            else:
                hi = mid
        t = lo
        tx = min(((x1 - cx) / dx) if dx > 1e-9 else 1e9, ((x0 - cx) / dx) if dx < -1e-9 else 1e9)
        tz = min(((z1 - cz) / dz) if dz > 1e-9 else 1e9, ((z0 - cz) / dz) if dz < -1e-9 else 1e9)
        T = min(tx, tz)
        outline.append((cx + dx * t, cz + dz * t))
        inner_f.append(bm.verts.new((cx + dx * t, y_front, cz + dz * t)))
        inner_b.append(bm.verts.new((cx + dx * t, y_back, cz + dz * t)))
        outer.append(bm.verts.new((cx + dx * T, y_front, cz + dz * T)))
    m = len(angs)
    front = []
    for i in range(m):
        j = (i + 1) % m
        front.append(bm.faces.new((inner_f[i], outer[i], outer[j], inner_f[j])))
        bm.faces.new((inner_b[i], inner_f[i], inner_f[j], inner_b[j]))
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces[:])
    bm.normal_update()
    if sum(f.normal.y for f in front) * inward < 0:
        bmesh.ops.reverse_faces(bm, faces=bm.faces[:])
    obj_from_bm(name, bm, mat, recalc=False)
    return outline


# ----------------------------------------------------------------------------- modules
def take():
    """Pieces created since the last take()."""
    global _mark
    out = ALL[_mark:]
    _mark = len(ALL)
    return out
_mark = 0


def wall_bay(s, hi=True):
    """One window bay on side s (-1: far wall at y = -HW, +1: near), centred on x = 0."""
    inw = -s                               # inward direction along y
    Y = lambda d: s * (HW - d)             # y at d metres inside the wall plane
    x0, x1 = -PITCH / 2, PITCH / 2
    nrm = (0, inw, 0)
    # lower wall, seam strip under the post, heater duct with a louvred grille
    rbox("lower", (PITCH, 0.03, SILL), (0, Y(-0.015), SILL / 2), "WallOlive", r=0)
    rbox("seam", (0.045, 0.006, 0.56), (x0, Y(0.003), 0.50), "WallOlive", r=0.002)
    rivets("seam_rivets", [((x0, Y(0.006), 0.26 + 0.08 * k), nrm, 0.005) for k in range(7)], "WallOlive")
    rbox("duct", (PITCH, 0.085, 0.20), (0, Y(0.0425), 0.10), "PaintGreige", r=0.006, seg=2)
    gx, gw, gz, gh = 0.24, 0.42, 0.105, 0.12
    rbox("grille_back", (gw, 0.004, gh), (gx, Y(0.086), gz), "Black", r=0)
    for dz in (-gh / 2 - 0.006, gh / 2 + 0.006):
        rbox("grille_frame", (gw + 0.036, 0.007, 0.014), (gx, Y(0.088), gz + dz), "PaintGreige", r=0.002)
    for dx in (-gw / 2 - 0.009, gw / 2 + 0.009):
        rbox("grille_frame", (0.018, 0.007, gh + 0.004), (gx + dx, Y(0.088), gz), "PaintGreige", r=0.002)
    nsl = 9 if hi else 5
    for k in range(nsl):
        rbox("louvre", (gw, 0.003, gh / nsl * 1.15), (gx, Y(0.090), gz - gh / 2 + gh * (k + 0.5) / nsl), "DarkSteel", r=0,
             rot=(s * math.radians(38), 0, 0))
    rivets("grille_screws", [((gx + sx * (gw / 2 + 0.009), Y(0.0915), gz + sz * (gh / 2 + 0.004)), nrm, 0.004)
                             for sx in (-1, 1) for sz in (-1, 1)], "DarkSteel")
    # sill ledge under the window
    rbox("sill", (PITCH, 0.085, 0.045), (0, Y(0.028), SILL - 0.018), "WallOlive", r=0.012, seg=3 if hi else 1)
    # post (centred on the bay's left edge) with a raised pilaster and screws; header and cornice
    ph = WIN_TOP - SILL
    rbox("post", (PITCH - WIN_W, 0.042, ph), (x0, Y(0.0), SILL + ph / 2), "WallCream", r=0.005, seg=2)
    rbox("pilaster", (0.07, 0.010, ph - 0.02), (x0, Y(0.0255), SILL + ph / 2), "WallCream", r=0.003)
    rivets("post_screws", [((x0, Y(0.0305), z), nrm, 0.0045) for z in (0.87, 1.12, 1.37, 1.62, 1.78)], "WallCream")
    rbox("header", (PITCH, 0.035, WALL_H - WIN_TOP), (0, Y(0.0), (WIN_TOP + WALL_H) / 2), "WallCream", r=0)
    rbox("cornice", (PITCH, 0.05, 0.03), (0, Y(0.02), WALL_H - 0.012), "WallCream", r=0.008, seg=2)
    rbox("header_strip", (PITCH, 0.008, 0.022), (0, Y(0.02), WIN_TOP + 0.045), "WallCream", r=0.003)
    # window: cast frame plates with rounded pane openings, rubber gaskets, raised rim, transom bar, latches
    yf, yb = Y(0.004), Y(-0.022)
    n = 64 if hi else 28
    wx0, wx1 = -WIN_W / 2, WIN_W / 2
    holes = [hole_plate("sash_low", (wx0, wx1, SILL, TRANSOM), (0, (SILL + TRANSOM) / 2 + 0.005, 0.69, 0.60, 0.065), yf, yb, inw, "Aluminium", n)]
    pw = WIN_W / 4
    for k in range(4):
        cx = wx0 + pw * (k + 0.5)
        holes.append(hole_plate("sash_up", (cx - pw / 2, cx + pw / 2, TRANSOM, WIN_TOP),
                                (cx, (TRANSOM + WIN_TOP) / 2 + 0.008, 0.152, 0.235, 0.03), yf, yb, inw, "Aluminium", max(20, n // 2)))
    if hi:
        for ol in holes:
            sweep("gasket", [(x, Y(-0.015), z) for x, z in ol], circle(0.006, 6), "Rubber", closed=True, normal=(0, 1, 0))
    rim = [(x, Y(0.004), (SILL + WIN_TOP) / 2 + z) for x, z in rrect(WIN_W - 0.024, WIN_TOP - SILL - 0.024, 0.035, 6 if hi else 3)]
    sweep("rim", rim, [(-0.012, -0.004), (-0.012, 0.004), (-0.006, 0.010), (0.006, 0.010), (0.012, 0.004), (0.012, -0.004)] if s < 0 else
          [(-0.012, 0.004), (-0.012, -0.004), (-0.006, -0.010), (0.006, -0.010), (0.012, -0.004), (0.012, 0.004)],
          "Aluminium", closed=True, normal=(0, 1, 0))
    rbox("transom", (WIN_W - 0.03, 0.026, 0.048), (0, Y(0.014), TRANSOM), "Aluminium", r=0.006, seg=2)
    for lx in (-WIN_W * 0.27, WIN_W * 0.27):   # latches on the transom, finger lifts on the bottom rail
        rbox("latch_base", (0.045, 0.012, 0.034), (lx, Y(0.032), TRANSOM), "DarkSteel", r=0.003)
        rbox("latch", (0.016, 0.022, 0.052), (lx, Y(0.044), TRANSOM + 0.012), "Brass", r=0.004, seg=2)
        rbox("lift", (0.07, 0.016, 0.014), (lx, Y(0.014), SILL + 0.058), "Aluminium", r=0.004)
    rivets("rim_screws", [((sx * (WIN_W / 2 - 0.03), Y(0.006), z), nrm, 0.004) for sx in (-1, 1)
                          for z in (SILL + 0.035, SILL + 0.33, TRANSOM - 0.05, TRANSOM + 0.05, WIN_TOP - 0.03)], "Aluminium")
    # luggage rack: flat-bar bracket on the post, longitudinal tubes
    bp = fillet([(x0, Y(0.018), 1.80), (x0, Y(0.05), 1.865), (x0, Y(0.34), 1.915), (x0, Y(0.375), 1.975)], 0.03, 4)
    sweep("rack_bracket", bp, bar_profile(0.007, 0.028), "PaintGreige", normal=(1, 0, 0))
    for d, z, r in ((0.10, 1.886, 0.007), (0.18, 1.90, 0.007), (0.26, 1.914, 0.007), (0.372, 1.972, 0.011)):
        tube("rack_tube", [(x0, Y(d), z), (x1, Y(d), z)], r, "Chrome", n=8 if hi else 5)
    pieces = take()
    # glass: one quad behind all the panes
    bm = bmesh.new()
    vs = [bm.verts.new(p) for p in ((wx0, Y(-0.024), SILL), (wx1, Y(-0.024), SILL), (wx1, Y(-0.024), WIN_TOP), (wx0, Y(-0.024), WIN_TOP))]
    bm.faces.new(vs)
    g = obj_from_bm("glass", bm, "Glass", recalc=False, toward=(0, inw, 0), smooth=False)
    take()
    return pieces, g


def arc_point(t):
    a = math.pi * t
    return -HW * math.cos(a), WALL_H + (APEX - WALL_H) * math.sin(a)


def ceiling_bay(hi=True):
    """Ceiling panel for one bay (x in -0.5..0.5) with a rib at x = -0.5 and two longitudinal battens."""
    n = 28 if hi else 14
    bm = bmesh.new()
    rows = [[bm.verts.new((x, *arc_point(i / n))) for i in range(n + 1)] for x in (-PITCH / 2, PITCH / 2)]
    for i in range(n):
        bm.faces.new((rows[0][i], rows[0][i + 1], rows[1][i + 1], rows[1][i]))
    obj_from_bm("ceiling", bm, "Ceiling", recalc=True, toward=(0, 0, -1))
    path = [(-PITCH / 2, *arc_point(0.004 + 0.992 * i / n)) for i in range(n + 1)]
    sweep("rib", path, bar_profile(0.014, 0.045, 0.004), "Ceiling", normal=(1, 0, 0))
    scr = []
    for t in (0.1, 0.22, 0.36, 0.64, 0.78, 0.9):
        y, z = arc_point(t)
        c = Vector((0, 0, WALL_H - 0.6)) - Vector((0, y, z))
        scr.append((Vector((-PITCH / 2, y, z)) + c.normalized() * 0.007, c, 0.004))
    rivets("rib_screws", [(Vector(p), nn, r) for p, nn, r in scr], "Ceiling")
    for t in (0.33, 0.67):
        y, z = arc_point(t)
        rbox("batten", (PITCH, 0.03, 0.008), (0, y, z - 0.003), "Ceiling", r=0.003, rot=(math.atan2((APEX - WALL_H) * math.cos(math.pi * t), HW * math.sin(math.pi * t)) , 0, 0))
    return take()


def floor_zone(xa, xb):
    """Planks along x between xa and xb, with gaps; a dark sub-floor shows through the gaps."""
    w, gap = 0.145, 0.003
    ny = int(round(2 * HW / w))
    w = 2 * HW / ny
    for j in range(ny):
        yc = -HW + w * (j + 0.5)
        x = xa
        first = True
        while x < xb - 1e-6:
            ln = random.uniform(1.6, 3.4) if not first else random.uniform(0.6, 3.0)
            first = False
            xe = min(xb, x + ln)
            if xb - xe < 0.5:
                xe = xb
            o = rbox("plank", (xe - x - gap, w - gap, 0.022), ((x + xe) / 2, yc, -0.011 + random.uniform(-0.0006, 0.0006)), "Floor", r=0.0015)
            o["uvoff"] = (random.random() * 7.0, random.random() * 7.0)
            x = xe
    rbox("subfloor", (xb - xa, 2 * HW, 0.004), ((xa + xb) / 2, 0, -0.016), "Black", r=0)
    return take()


def bench(s, hi=True, seed=0.0):
    """High-back two-seat bench facing +x on side s; the back's reference x is 0 (cushion centre at +0.29)."""
    y_wall = s * (HW - 0.085)
    y_aisle = s * AISLE
    yc = (y_wall + y_aisle) / 2
    wy = abs(y_wall - y_aisle)
    r = 0.06
    K = 5 if hi else 2
    # cushion (top of the crown ~0.47)
    cn = (10, 22, 2) if hi else (4, 8, 1)
    Mc = Matrix.Translation((0.29, yc, 0.39))
    pillow("cushion", (0.50, wy, 0.15), r, cn, "Mohair", crown=(0.006, 0.006, 0.022), lump=0.006 if hi else 0.0, seed=seed,
           sag=(0.012, [(0.02, -wy / 4), (0.02, wy / 4)], 0.20, 0.17), K=K, M=Mc, bottom=False)
    # backrest: thick padded slab, tilted 10 degrees
    tilt = math.radians(10)
    Mb = Matrix.Translation((-0.02, yc, 0.80)) @ Matrix.Rotation(-tilt, 4, "Y")
    bn = (2, 22, 14) if hi else (1, 8, 5)
    pillow("back", (0.15, wy, 0.68), r, bn, "Mohair", crown=(0.022, 0.006, 0.006), lump=0.006 if hi else 0.0, seed=seed + 3.1, K=K, M=Mb)
    # piping along the upholstery seams
    k45 = r * (1 - math.sqrt(0.5))
    pr, pn = (0.0055, 6) if hi else (0.0055, 4)
    cs = 5 if hi else 2
    for zz in (0.075 - k45 + 0.002, -0.075 + k45 - 0.002):
        path = [(a, b, zz) for a, b in rrect(0.50 - 2 * k45 + 0.004, wy - 2 * k45 + 0.004, r * 0.72, cs)]
        tube("piping", path, pr, "Piping", n=pn, closed=True, M=Mc)
    for xx in (0.075 - k45 + 0.002, -0.075 + k45 - 0.002):
        path = [(xx, a, b) for a, b in rrect(wy - 2 * k45 + 0.004, 0.68 - 2 * k45 + 0.004, r * 0.72, cs)]
        tube("piping", path, pr, "Piping", n=pn, closed=True, M=Mb)
    # seat pan and wall bracket
    rbox("pan", (0.52, wy + 0.004, 0.032), (0.29, yc, 0.299), "PaintGreige", r=0.008, seg=2)
    rbox("wall_bracket", (0.44, 0.03, 0.06), (0.29, y_wall + s * 0.03, 0.27), "PaintGreige", r=0.006)
    # aisle bracket: flat bar along the cushion's lower edge, turning up at the front and up the back's edge
    ya = s * (AISLE - 0.006)
    pts = [(0.565, ya, 0.405), (0.565, ya, 0.312), (0.075, ya, 0.312), (0.035, ya, 0.50), (-0.035, ya, 0.90)]
    bar = sweep("aisle_bar", fillet(pts, 0.045, 6 if hi else 3), bar_profile(0.046, 0.008), "PaintGreige", normal=(0, 1, 0))
    brace = sweep("aisle_brace", [(0.20, ya - s * 0.006, 0.305), (0.035, ya - s * 0.006, 0.63)], bar_profile(0.032, 0.006), "PaintGreige", normal=(0, 1, 0))
    nrm = (0, -s, 0)
    bolts = [((0.565, ya - s * 0.004, 0.385), nrm, 0.007), ((0.50, ya - s * 0.004, 0.312), nrm, 0.007), ((0.30, ya - s * 0.004, 0.312), nrm, 0.007),
             ((0.11, ya - s * 0.004, 0.312), nrm, 0.007), ((0.022, ya - s * 0.004, 0.58), nrm, 0.007), ((-0.022, ya - s * 0.004, 0.84), nrm, 0.007)]
    rivets("bolts", bolts, "PaintGreige", n=6)
    # pedestal with floor flange
    py = y_aisle + s * 0.10
    rbox("pedestal", (0.25, 0.085, 0.285), (0.29, py, 0.1425), "PaintGreige", r=0.012, seg=2)
    rbox("flange", (0.34, 0.15, 0.008), (0.29, py, 0.004), "PaintGreige", r=0.003)
    rivets("flange_bolts", [((0.29 + sx * 0.15, py + sy * 0.055, 0.008), (0, 0, 1), 0.008) for sx in (-1, 1) for sy in (-1, 1)], "DarkSteel")
    # grab handle on the aisle corner of the back
    gy = s * (AISLE - 0.014)
    gp = fillet([(-0.105, gy, 1.045), (-0.125, gy, 1.15), (-0.065, gy, 1.172), (-0.012, gy, 1.15), (-0.03, gy, 1.045)], 0.03, 6 if hi else 2)
    tube("grab", gp, 0.009, "Chrome", n=10 if hi else 5)
    for gx in (-0.105, -0.03):
        rbox("grab_mount", (0.03, 0.012, 0.044), (gx, s * (AISLE - 0.004), 1.05), "Chrome", r=0.004)
    return take()


def lamp():
    base = [(0.0, 0.0), (0.105, 0.0), (0.105, -0.012), (0.085, -0.03), (0.07, -0.036), (0.0, -0.036)]
    lathe("lamp_base", base[::-1], (0, 0, 0), "Brass", n=24)
    pieces = take()
    prof = [(0.0, -0.215)] + [(0.092 * math.sin(a), -0.125 - 0.092 * math.cos(a) * (1.0 if a < math.pi / 2 else 0.95))
                              for a in [math.pi * k / 12 for k in range(1, 12)]] + [(0.05, -0.034)]
    g = lathe("lamp_globe", prof, (0, 0, 0), "LampGlobe", n=24)
    take()
    return pieces, g


def end_wall(sd):
    """End wall at x = sd * L/2 with a door (window, kick plate, handle)."""
    x = sd * L / 2
    X = lambda d: x - sd * d          # d metres inside
    rbox("end_wall", (0.03, 2 * HW, WALL_H), (X(-0.015), 0, WALL_H / 2), "WallCream", r=0)
    rbox("end_lintel", (0.03, 2 * HW, APEX - WALL_H + 0.05), (X(-0.015), 0, WALL_H + (APEX - WALL_H) / 2), "WallCream", r=0)
    rbox("end_skirt", (0.02, 2 * HW, 0.12), (X(0.01), 0, 0.06), "WallOlive", r=0.004)
    for sy in (-1, 1):
        rbox("end_dado", (0.012, HW - 0.52, 0.72), (X(0.006), sy * (HW + 0.52) / 2, 0.48), "WallOlive", r=0.003)
        rbox("end_jamb", (0.05, 0.07, 2.0), (X(0.025), sy * 0.485, 1.0), "PaintGreige", r=0.006)
        rbox("end_panel", (0.008, HW - 0.62, 0.9), (X(0.004), sy * (HW + 0.52) / 2, 1.38), "WallCream", r=0.003)
    rbox("end_head", (0.05, 1.04, 0.07), (X(0.025), 0, 2.0), "PaintGreige", r=0.006)
    rbox("door", (0.035, 0.90, 1.96), (X(0.012), 0, 0.98), "PaintGreige", r=0.004)
    rbox("door_panel", (0.012, 0.70, 0.62), (X(0.034), 0, 0.52), "PaintGreige", r=0.006)
    rbox("door_kick", (0.006, 0.86, 0.16), (X(0.033), 0, 0.10), "Aluminium", r=0.002)
    rbox("door_glass", (0.006, 0.52, 0.72), (X(0.031), 0, 1.42), "DoorGlass", r=0)
    fr = [(X(0.034), a, 1.42 + b) for a, b in rrect(0.56, 0.76, 0.05, 5)]
    sweep("door_winframe", fr, bar_profile(0.03, 0.012, 0.003), "Aluminium", closed=True, normal=(1, 0, 0))
    tube("door_handle", fillet([(X(0.032), 0.34, 0.93), (X(0.085), 0.34, 0.96), (X(0.085), 0.34, 1.10), (X(0.032), 0.34, 1.13)], 0.02, 4), 0.009, "Chrome", n=8)
    rbox("door_plate", (0.004, 0.06, 0.26), (X(0.032), 0.34, 1.03), "Chrome", r=0.001)
    rbox("threshold", (0.10, 0.92, 0.008), (X(0.05), 0, 0.004), "Aluminium", r=0.002)
    return take()


# ----------------------------------------------------------------------------- UVs (box mapping, metres / tile)
def box_uv(o):
    tile = MATS[o["mat"]].get("tile", 0.5)
    off = o.get("uvoff", (0.0, 0.0))
    me = o.data
    if not me.uv_layers:
        me.uv_layers.new(name="UVMap")
    nl = len(me.loops)
    co = np.empty(len(me.vertices) * 3, dtype=np.float32); me.vertices.foreach_get("co", co); co = co.reshape(-1, 3)
    lv = np.empty(nl, dtype=np.int32); me.loops.foreach_get("vertex_index", lv)
    pn = np.empty(len(me.polygons) * 3, dtype=np.float32); me.polygons.foreach_get("normal", pn); pn = pn.reshape(-1, 3)
    ls = np.empty(len(me.polygons), dtype=np.int32); me.polygons.foreach_get("loop_start", ls)
    lt = np.empty(len(me.polygons), dtype=np.int32); me.polygons.foreach_get("loop_total", lt)
    ax = np.repeat(np.abs(pn).argmax(1), lt)   # loops are stored polygon by polygon
    p = co[lv]
    u = np.where(ax == 0, p[:, 1], p[:, 0])
    v = np.where(ax == 2, p[:, 1], p[:, 2])
    uv = np.stack([u / tile + off[0], v / tile + off[1]], 1)
    uv -= np.floor(uv.min(0))
    me.uv_layers["UVMap"].data.foreach_set("uv", uv.astype(np.float32).ravel())


def join(objs, name):
    objs = [o for o in objs]
    if len(objs) == 1:
        objs[0].name = name
        return objs[0]
    bpy.ops.object.select_all(action="DESELECT")
    for o in objs:
        o.select_set(True)
    bpy.context.view_layer.objects.active = objs[0]
    bpy.ops.object.join()
    o = bpy.context.active_object
    o.name = name
    o.data.name = name
    return o


def module(pieces, name):
    for o in pieces:
        box_uv(o)
    return join(pieces, name)


def instance(proto, loc, shift_uv=True):
    o = proto.copy()
    o.data = proto.data.copy()
    scene.collection.objects.link(o)
    o.data.transform(Matrix.Translation(loc))
    if shift_uv:
        uvl = o.data.uv_layers["UVMap"].data
        uv = np.empty(len(uvl) * 2, dtype=np.float32)
        uvl.foreach_get("uv", uv)
        uv = uv.reshape(-1, 2) + np.array([random.random(), random.random()], dtype=np.float32)
        uvl.foreach_set("uv", uv.ravel())
    return o


# ----------------------------------------------------------------------------- build
GROUPS = {"S1": [], "S2": [], "N": [], "B1": [], "B2": []}   # near seats (far side, near side), near shell, other seats, other shell
glass_objs, lamp_objs = [], []
xs_bays = [(-L / 2 + PITCH * (i + 0.5)) for i in range(int(L / PITCH))]
row_backs = [cx - PITCH / 2 + 0.10 for cx in xs_bays][1:]
is_near = lambda x: NEAR[0] <= x < NEAR[1]

log("prototypes")
protos = []
for hi in (True, False):
    for s in (-1, 1):
        pieces, g = wall_bay(s, hi)
        wall = module(pieces, f"wall_{s}_{hi}")
        protos += [wall, g]
        for cx in xs_bays:
            if is_near(cx) == hi:
                GROUPS["N" if hi else "B2"].append(instance(wall, (cx, 0, 0)))
                glass_objs.append(instance(g, (cx, 0, 0), shift_uv=False))
        b = module(bench(s, hi, seed=1.7 * s), f"bench_{s}_{hi}")
        protos.append(b)
        for xb in row_backs:
            if is_near(xb) == hi:
                GROUPS[("S1" if s < 0 else "S2") if hi else "B1"].append(instance(b, (xb, 0, 0)))
    c = module(ceiling_bay(hi), f"ceiling_{hi}")
    protos.append(c)
    for cx in xs_bays:
        if is_near(cx) == hi:
            GROUPS["N" if hi else "B2"].append(instance(c, (cx, 0, 0)))
# closing posts at the +x end (each bay carries its left post only)
for s in (-1, 1):
    ph = WIN_TOP - SILL
    rbox("post", (PITCH - WIN_W, 0.042, ph), (L / 2, s * HW, SILL + ph / 2), "WallCream", r=0.005, seg=2)
GROUPS["B2"].append(module(take(), "end_posts"))
lp, lg = lamp()
lpm = module(lp, "lamp_base")
box_uv(lg)
protos += [lpm, lg]
for lx in [(-L / 2 + 1.0 + i * 2.0) for i in range(int(L / 2))]:
    GROUPS["N" if is_near(lx) else "B2"].append(instance(lpm, (lx, 0, APEX - 0.004)))
    lamp_objs.append(instance(lg, (lx, 0, APEX - 0.004), shift_uv=False))
log("floor, end walls")
for xa, xb in ((-L / 2, NEAR[0]), (NEAR[0], NEAR[1]), (NEAR[1], L / 2)):
    GROUPS["N" if is_near(xa) else "B2"].append(module(floor_zone(xa, xb), "floor"))
for sd in (-1, 1):
    GROUPS["B2"].append(module(end_wall(sd), "end"))
for p in protos:
    bpy.data.objects.remove(p)

coach = {}
for gname, objs in GROUPS.items():
    o = join(objs, "Coach_" + gname)
    o.data.set_sharp_from_angle(angle=math.radians(50))
    coach[gname] = o
glass_o = join(glass_objs, "Glass")
lamps_o = join(lamp_objs, "Lamps")
tri = {g: sum(len(p.vertices) - 2 for p in o.data.polygons) for g, o in coach.items()}
log("triangles", tri, sum(tri.values()))

# weighted normals (flat faces stay flat next to bevels), then lightmap UVs per group
def run_on(o, fn):
    bpy.ops.object.select_all(action="DESELECT")
    o.select_set(True)
    bpy.context.view_layer.objects.active = o
    return fn()

VENV_PY = "C:/Users/Kiha Ahn/code/dt-work/venv/Scripts/python.exe"   # has xatlas (see coach_xatlas.py)
import subprocess
for gname, o in coach.items():
    me = o.data
    bm = bmesh.new()
    bm.from_mesh(me)
    bmesh.ops.triangulate(bm, faces=bm.faces[:])
    bm.to_mesh(me)
    bm.free()
    def wn():
        m = o.modifiers.new("wn", "WEIGHTED_NORMAL")
        m.keep_sharp = True
        m.weight = 60
        bpy.ops.object.modifier_apply(modifier=m.name)
    run_on(o, wn)
    # lightmap UVs: xatlas charts and packs each group into its own atlas
    me = o.data
    co = np.empty(len(me.vertices) * 3, dtype=np.float32); me.vertices.foreach_get("co", co)
    lv = np.empty(len(me.loops), dtype=np.int32); me.loops.foreach_get("vertex_index", lv)
    assert len(lv) == 3 * len(me.polygons)
    src, dst = WORK / f"xatlas_{gname}.npz", WORK / f"xatlas_{gname}.npy"
    np.savez(src, positions=co.reshape(-1, 3), indices=lv.reshape(-1, 3).astype(np.uint32))
    r = subprocess.run([VENV_PY, str(ROOT / "tools/train3d/coach_xatlas.py"), str(src), str(dst), "--res", str(LM_SIZE),
                        "--padding", "4"], capture_output=True, text=True)
    log(gname, r.stdout.strip() or r.stderr.strip()[-400:])
    uv = np.load(dst).reshape(-1, 2)
    uv[:, 1] = 1.0 - uv[:, 1]
    lm = me.uv_layers.new(name="LM")
    lm.data.foreach_set("uv", uv.astype(np.float32).ravel())
    me.uv_layers["UVMap"].active_render = True
    me.uv_layers.active = lm
    t = uv.reshape(-1, 3, 2)
    area = np.abs((t[:, 1, 0] - t[:, 0, 0]) * (t[:, 2, 1] - t[:, 0, 1]) - (t[:, 2, 0] - t[:, 0, 0]) * (t[:, 1, 1] - t[:, 0, 1])).sum() / 2
    log("unwrapped", gname, "atlas coverage %.2f" % area)

# ----------------------------------------------------------------------------- lighting
world = bpy.data.worlds.new("Overcast")
scene.world = world
world.use_nodes = True
wn_ = world.node_tree
bg = wn_.nodes["Background"]
geo = wn_.nodes.new("ShaderNodeNewGeometry")     # view direction: sky above the horizon, pale ground below
sep = wn_.nodes.new("ShaderNodeSeparateXYZ")
wn_.links.new(geo.outputs["Incoming"], sep.inputs[0])
ramp = wn_.nodes.new("ShaderNodeValToRGB")
ramp.color_ramp.elements[0].position = 0.46
ramp.color_ramp.elements[0].color = (1.0, 1.02, 1.06, 1)       # sky (Incoming points back at the camera: z < 0 = up)
ramp.color_ramp.elements[1].position = 0.52
ramp.color_ramp.elements[1].color = (0.30, 0.31, 0.24, 1)      # ground
mapz = wn_.nodes.new("ShaderNodeMath"); mapz.operation = "MULTIPLY_ADD"
mapz.inputs[1].default_value = 0.5; mapz.inputs[2].default_value = 0.5
wn_.links.new(sep.outputs["Z"], mapz.inputs[0])
wn_.links.new(mapz.outputs[0], ramp.inputs[0])
wn_.links.new(ramp.outputs["Color"], bg.inputs["Color"])
bg.inputs["Strength"].default_value = 1.0
for i, lx in enumerate([(-L / 2 + 1.0 + i * 2.0) for i in range(int(L / 2))]):     # dim warm lamps
    pl = bpy.data.lights.new(f"LampLight{i}", "POINT")
    pl.energy = 9
    pl.color = (1.0, 0.80, 0.56)
    pl.shadow_soft_size = 0.09
    o = bpy.data.objects.new(f"LampLight{i}", pl)
    scene.collection.objects.link(o)
    o.location = (lx, 0, APEX - 0.13)
for s in (-1, 1):                                                                 # sky portals at the windows
    for cx in xs_bays:
        al = bpy.data.lights.new("Portal", "AREA")
        al.shape = "RECTANGLE"
        al.size, al.size_y = WIN_W, WIN_TOP - SILL
        al.cycles.is_portal = True
        o = bpy.data.objects.new("Portal", al)
        scene.collection.objects.link(o)
        o.location = (cx, s * (HW + 0.03), (SILL + WIN_TOP) / 2)
        o.rotation_euler = (math.radians(90) * s, 0, 0)    # emit toward the inside (-y for s=+1)
glass_o.hide_render = True
lamps_o.hide_render = True

scene.render.engine = "CYCLES"
prefs = bpy.context.preferences.addons["cycles"].preferences
for dev_type in ("OPTIX", "CUDA"):
    try:
        prefs.compute_device_type = dev_type
        prefs.get_devices()
        for d in prefs.devices:
            d.use = d.type == dev_type
        break
    except Exception:
        continue
scene.cycles.device = "CPU" if "--cpu" in argv else "GPU"
scene.cycles.samples = SAMPLES
scene.cycles.use_adaptive_sampling = False
scene.cycles.use_denoising = False
scene.cycles.max_bounces = 8
scene.cycles.diffuse_bounces = 5
scene.cycles.sample_clamp_indirect = 8.0

layout = dict(length=L, half_width=HW, wall_h=WALL_H, apex=APEX, pitch=PITCH, sill=SILL, win_top=WIN_TOP,
              transom=TRANSOM, win_w=WIN_W, aisle=AISLE, bays=xs_bays, row_backs=row_backs,
              cushion_top=0.465, view=[VIEW[0], VIEW[2], -VIEW[1]], near_zone=list(NEAR),
              groups={g: dict(mesh="Coach_" + g, lightmap=f"coach_lm_{g}.ktx2", triangles=tri[g]) for g in coach},
              coach_triangles=sum(tri.values()), probe="coach_probe.exr",
              materials={k: {kk: vv for kk, vv in d.items() if kk != "grime"} for k, d in MATS.items()})
OUT.mkdir(parents=True, exist_ok=True)


def float_image(name, size):
    img = bpy.data.images.new(name, size, size, float_buffer=True, alpha=False)
    for cs in ("Linear Rec.709", "Linear"):
        try:
            img.colorspace_settings.name = cs
            break
        except TypeError:
            continue
    return img


def save_linear(img, path):
    """The baked float buffer as it is (Image.save() would write display-encoded values): rows top first, RGB."""
    w, h = img.size
    px = np.empty(w * h * 4, dtype=np.float32)
    img.pixels.foreach_get(px)
    np.save(path, px.reshape(h, w, 4)[::-1, :, :3].astype(np.float16))


def set_targets(o, img):
    for slot in o.material_slots:
        nt = slot.material.node_tree
        n = nt.nodes.get("BAKE_TARGET") or nt.nodes.new("ShaderNodeTexImage")
        n.name = "BAKE_TARGET"
        n.image = img
        for other in nt.nodes:
            other.select = False
        n.select = True
        nt.nodes.active = n


if not NO_BAKE:
    scene.render.bake.target = "IMAGE_TEXTURES"
    scene.render.bake.use_clear = True
    metal = {}
    for m in BMAT.values():     # metals have no diffuse lobe: bake their irradiance as if painted
        b = m.node_tree.nodes["Principled BSDF"]
        metal[m.name] = b.inputs["Metallic"].default_value
        b.inputs["Metallic"].default_value = 0.0
    for gname, o in coach.items():
        img = float_image("LM_" + gname, LM_SIZE)
        set_targets(o, img)
        log("baking lightmap", gname, LM_SIZE, "samples", SAMPLES)
        run_on(o, lambda: bpy.ops.object.bake(type="DIFFUSE", pass_filter={"DIRECT", "INDIRECT"}, margin=6, uv_layer="LM"))
        save_linear(img, WORK / f"lm_{gname}.npy")
        bpy.data.images.remove(img)
    for m in BMAT.values():
        m.node_tree.nodes["Principled BSDF"].inputs["Metallic"].default_value = metal[m.name]
    # grime pass: swap every slot for its grime material, bake emission
    GM = {k: make_grime(k, d["grime"]) for k, d in MATS.items() if "grime" in d}
    scene.cycles.samples = 24
    for gname, o in coach.items():
        orig = [s.material for s in o.material_slots]
        for s in o.material_slots:
            s.material = GM[s.material.name]
        img = float_image("GR_" + gname, LM_SIZE)
        set_targets(o, img)
        log("baking grime", gname)
        run_on(o, lambda: bpy.ops.object.bake(type="EMIT", margin=6, uv_layer="LM"))
        save_linear(img, WORK / f"grime_{gname}.npy")
        bpy.data.images.remove(img)
        for s, m in zip(o.material_slots, orig):
            s.material = m
    scene.cycles.samples = SAMPLES
    for m in BMAT.values():
        n = m.node_tree.nodes.get("BAKE_TARGET")
        if n:
            m.node_tree.nodes.remove(n)

lamps_o.hide_render = False
if not NO_PROBE:   # equirectangular HDR reflection probe at the viewer's head, in the aisle
    cam = bpy.data.cameras.new("Probe")
    cam.type = "PANO"
    cam.panorama_type = "EQUIRECTANGULAR"
    cam_o = bpy.data.objects.new("Probe", cam)
    scene.collection.objects.link(cam_o)
    cam_o.location = (VIEW[0], 0.15, 1.25)
    cam_o.rotation_euler = (math.radians(90), 0, math.radians(-90))   # centre of the image = +x (three.js equirect)
    scene.camera = cam_o
    scene.render.resolution_x, scene.render.resolution_y = 1024, 512
    scene.render.resolution_percentage = 100
    scene.cycles.samples = 256
    scene.cycles.use_denoising = True
    scene.render.image_settings.file_format = "OPEN_EXR"
    scene.render.image_settings.color_depth = "16"
    scene.render.image_settings.exr_codec = "ZIP"
    scene.render.filepath = str(WORK / "coach_probe.exr")
    bpy.ops.render.render(write_still=True)
    log("probe written")

if PREVIEW:  # path-traced still from the viewer's position (glass hidden, sky visible through the windows)
    cam = bpy.data.cameras.new("Cam")
    cam.lens = 16
    cam_o = bpy.data.objects.new("Cam", cam)
    scene.collection.objects.link(cam_o)
    cam_o.location = (VIEW[0], VIEW[1], VIEW[2])
    cam_o.rotation_euler = (math.radians(80), 0, math.radians(180))  # looking along -y at the far wall
    if "--cam" in argv:      # --cam x,y,z --look x,y,z [--lens mm]
        cam_o.location = [float(v) for v in arg("--cam", "").split(",")]
        d = Vector([float(v) for v in arg("--look", "0,0,1").split(",")]) - cam_o.location
        cam_o.rotation_euler = d.to_track_quat("-Z", "Y").to_euler()
        cam.lens = arg("--lens", 16.0)
    scene.camera = cam_o
    scene.render.resolution_x, scene.render.resolution_y = 1600, 900
    scene.cycles.samples = arg("--preview-samples", 128)
    scene.cycles.use_denoising = True
    scene.render.image_settings.file_format = "PNG"
    scene.render.image_settings.color_depth = "8"
    scene.view_settings.view_transform = "AgX"
    scene.view_settings.exposure = arg("--preview-exposure", 2.0)
    scene.render.filepath = str(WORK / arg("--preview-name", "preview.png"))
    bpy.ops.render.render(write_still=True)
    log("preview written")

glass_o.hide_render = False
bpy.ops.wm.save_as_mainfile(filepath=str(WORK / "coach.blend"))

if not NO_EXPORT:
    bpy.ops.object.select_all(action="DESELECT")
    for o in (*coach.values(), glass_o, lamps_o):
        o.select_set(True)
    bpy.ops.export_scene.gltf(filepath=str(OUT / "coach.glb"), export_format="GLB", use_selection=True,
                              export_texcoords=True, export_normals=True, export_materials="EXPORT",
                              export_image_format="NONE", export_yup=True, export_apply=True,
                              export_draco_mesh_compression_enable=True, export_draco_mesh_compression_level=6,
                              export_draco_position_quantization=16, export_draco_normal_quantization=10,
                              export_draco_texcoord_quantization=16)
    (OUT / "coach.json").write_text(json.dumps(layout, indent=2))
log("done; coach triangles", sum(tri.values()))

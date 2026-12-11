"""Blender: the land's geometry from the plan (land_plan.py) -> FBX files for Unreal.

  blender -b --factory-startup -P tools/unreal/land/bl_land_build.py -- [--plan T:/unreal/musician/landscape/plan] [--out T:/unreal/musician/landscape/fbx] [--only terrain,track,...]

Groups (--only): terrain (near strip in chunks, mid, far), track (sleepers + rails, both tracks), line (telegraph poles in place +
wires), fences, protos (one FBX per building / prop prototype at the origin, placed by the Unreal install), structs (platform, crossing,
bridge, river, roads), under (the coach's underframe and bogies: NOT on the land rig).
Everything is built in the plan frame (Unreal axes, metres, local to Land_Rig) and mirrored to Blender (y -> -y, winding reversed),
which the FBX import into Unreal mirrors back. UVs: box projection in metres (materials tile by metres). Writes <out>/build_manifest.json.
"""
import bpy, bmesh, json, math, os, sys, time
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import land_plan as LP

argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
def arg(k, d):
    return argv[argv.index(k) + 1] if k in argv else d
PLAN = arg("--plan", "T:/unreal/musician/landscape/plan")
OUT = arg("--out", "T:/unreal/musician/landscape/fbx")
ONLY = set(filter(None, arg("--only", "").split(",")))
os.makedirs(OUT, exist_ok=True)
plan = json.load(open(PLAN + "/plan.json"))
META = plan["meta"]
RNG = np.random.default_rng(7)
MANIFEST = {"terrain": [], "track": [], "line": [], "fences": [], "protos": {}, "structs": [], "under": [], "nonanite": []}
T0 = time.time()


def say(*a):
    print(f"[land {time.time() - T0:6.1f}s]", *a, flush=True)


# ------------------------------------------------------------------------------------------------------------- mesh builder
class MB:
    """accumulates parts (verts, faces, material) in the plan frame; obj() makes the mirrored Blender object"""

    def __init__(self):
        self.parts = []

    def add(self, verts, faces, mat):
        self.parts.append((np.asarray(verts, float), [tuple(f) for f in faces], mat))

    def extend(self, other, xf=None):
        for V, F, m in other.parts:
            self.parts.append((V if xf is None else xf(V), F, m))

    def obj(self, name, uv_scale=1.0):
        if not self.parts:
            return None
        V = np.concatenate([p[0] for p in self.parts], 0).copy()
        V[:, 1] *= -1.0                                           # plan (Unreal axes) -> Blender
        faces = []; fm = []; off = 0
        for Vp, F, m in self.parts:
            faces += [[off + i for i in reversed(f)] for f in F]  # mirroring flips the winding back
            fm += [m] * len(F); off += len(Vp)
        self.m = fm
        mats = sorted(set(fm))
        me = bpy.data.meshes.new(name)
        me.from_pydata(V.tolist(), [], faces)
        me.update()
        for mn in mats:
            mat = bpy.data.materials.get(mn) or bpy.data.materials.new(mn)
            me.materials.append(mat)
        idx = {mn: i for i, mn in enumerate(mats)}
        me.polygons.foreach_set("material_index", [idx[x] for x in self.m])
        # box-projected UVs in metres (in the plan frame: undo the mirror for u along y)
        uvl = me.uv_layers.new(name="UV0")
        loops_uv = np.zeros((len(me.loops), 2))
        P = np.array([v.co[:] for v in me.vertices]); P[:, 1] *= -1
        for poly in me.polygons:
            n = np.array(poly.normal[:]); n[1] *= -1
            ax = int(np.argmax(np.abs(n)))
            for li in poly.loop_indices:
                p = P[me.loops[li].vertex_index]
                if ax == 2:
                    u, v = p[0], p[1]
                elif ax == 1:
                    u, v = p[0] * np.sign(n[1] or 1), p[2]
                else:
                    u, v = -p[1] * np.sign(n[0] or 1), p[2]
                loops_uv[li] = (u / uv_scale, v / uv_scale)
        loops_uv -= np.floor(loops_uv.min(0))                    # small UV values (precision of the stored UVs, tangents)
        uvl.data.foreach_set("uv", loops_uv.ravel())
        ob = bpy.data.objects.new(name, me)
        bpy.context.scene.collection.objects.link(ob)
        return ob


def export(objs, path, colors=False):
    objs = [o for o in objs if o is not None]
    if not objs:
        return None
    bpy.ops.object.select_all(action="DESELECT")
    for o in objs:
        o.select_set(True)
    bpy.context.view_layer.objects.active = objs[0]
    bpy.ops.export_scene.fbx(filepath=path, use_selection=True, object_types={"MESH"}, apply_unit_scale=True, apply_scale_options="FBX_SCALE_ALL",
                             mesh_smooth_type="FACE", use_mesh_modifiers=False, use_tspace=False, colors_type="LINEAR" if colors else "NONE",
                             bake_anim=False, use_custom_props=False, axis_forward="-Z", axis_up="Y")
    for o in objs:
        bpy.data.objects.remove(o, do_unlink=True)
    return path


def reset():
    bpy.ops.wm.read_factory_settings(use_empty=True)


# ------------------------------------------------------------------------------------------------------------- primitives
def box(x0, x1, y0, y1, z0, z1):
    v = [(x0, y0, z0), (x1, y0, z0), (x1, y1, z0), (x0, y1, z0), (x0, y0, z1), (x1, y0, z1), (x1, y1, z1), (x0, y1, z1)]
    f = [(0, 3, 2, 1), (4, 5, 6, 7), (0, 1, 5, 4), (1, 2, 6, 5), (2, 3, 7, 6), (3, 0, 4, 7)]
    return v, f


def cyl(r0, r1, z0, z1, n=8, cx=0.0, cy=0.0, cap=True):
    v = []; f = []
    for i in range(n):
        a = 2 * math.pi * i / n
        v.append((cx + r0 * math.cos(a), cy + r0 * math.sin(a), z0))
    for i in range(n):
        a = 2 * math.pi * i / n
        v.append((cx + r1 * math.cos(a), cy + r1 * math.sin(a), z1))
    for i in range(n):
        j = (i + 1) % n
        f.append((i, j, n + j, n + i))
    if cap:
        f.append(tuple(range(n - 1, -1, -1)))
        if r1 > 1e-4:
            f.append(tuple(range(n, 2 * n)))
    return v, f


def tube(pts, r, n=4):
    """polyline tube (wires): pts (k, 3)"""
    pts = np.asarray(pts, float)
    v = []; f = []
    for i, p in enumerate(pts):
        t = pts[min(i + 1, len(pts) - 1)] - pts[max(i - 1, 0)]
        t /= np.linalg.norm(t) + 1e-9
        a = np.cross(t, [0, 0, 1.0]);
        if np.linalg.norm(a) < 1e-6:
            a = np.cross(t, [0, 1.0, 0])
        a /= np.linalg.norm(a); b = np.cross(t, a)
        for k in range(n):
            ang = 2 * math.pi * k / n
            v.append(tuple(p + r * (math.cos(ang) * a + math.sin(ang) * b)))
    for i in range(len(pts) - 1):
        for k in range(n):
            k2 = (k + 1) % n
            f.append((i * n + k, i * n + k2, (i + 1) * n + k2, (i + 1) * n + k))
    return v, f


def xform(verts, yaw=0.0, t=(0, 0, 0), s=1.0, rx=0.0, ry=0.0):
    V = np.asarray(verts, float) * s
    if rx:
        c, sn = math.cos(math.radians(rx)), math.sin(math.radians(rx))
        V = V @ np.array([[1, 0, 0], [0, c, sn], [0, -sn, c]])
    if ry:
        c, sn = math.cos(math.radians(ry)), math.sin(math.radians(ry))
        V = V @ np.array([[c, 0, -sn], [0, 1, 0], [sn, 0, c]])
    if yaw:
        c, sn = math.cos(math.radians(yaw)), math.sin(math.radians(yaw))
        V = V @ np.array([[c, sn, 0], [-sn, c, 0], [0, 0, 1]])
    return V + np.asarray(t, float)


def gable(mb, l, w, h, rise, o, mat_roof, mat_wall, x0=0.0, y0=0.0, z0=0.0, thick=0.12):
    """gable roof along x over a l x w box whose walls end at z0 + h; rise above the eaves; overhang o"""
    xa, xb = x0 - l / 2 - o, x0 + l / 2 + o
    ya, yb = y0 - w / 2 - o, y0 + w / 2 + o
    ze = z0 + h - o * rise / (w / 2); zr = z0 + h + rise
    for side in (-1, 1):
        ye = ya if side < 0 else yb
        v = [(xa, ye, ze), (xb, ye, ze), (xb, y0, zr), (xa, y0, zr)]
        v2 = [(p[0], p[1], p[2] + thick) for p in v]
        f = [(0, 1, 2, 3)] if side < 0 else [(0, 3, 2, 1)]
        mb.add(v2, f, mat_roof)
        mb.add(v, [tuple(reversed(f[0]))], mat_roof)
        mb.add(v + v2, [(0, 1, 5, 4)] if side < 0 else [(1, 0, 4, 5)], mat_roof)
    for ex in (x0 - l / 2, x0 + l / 2):                          # gable triangles
        s = -1 if ex < x0 else 1
        v = [(ex, y0 - w / 2, z0 + h), (ex, y0 + w / 2, z0 + h), (ex, y0, zr)]
        mb.add(v, [(0, 1, 2)] if s < 0 else [(0, 2, 1)], mat_wall)


def walls(mb, l, w, h, mat, x0=0.0, y0=0.0, z0=-1.2, found_mat="L_Concrete", found_h=0.5):
    v, f = box(x0 - l / 2, x0 + l / 2, y0 - w / 2, y0 + w / 2, z0 + 1.2 + found_h, z0 + 1.2 + h)
    mb.add(v, f[2:], mat)
    v, f = box(x0 - l / 2 - 0.05, x0 + l / 2 + 0.05, y0 - w / 2 - 0.05, y0 + w / 2 + 0.05, z0, z0 + 1.2 + found_h)
    mb.add(v, f[2:], found_mat)


def window(mb, x, y, z, wd, ht, normal_axis, sign, mat_glass="L_Window", mat_trim="L_Trim"):
    """a window on a wall face: dark glass inset with a trim frame; normal_axis 'x' or 'y', sign = outward"""
    d = 0.04 * sign
    if normal_axis == "y":
        v, f = box(x - wd / 2, x + wd / 2, y + d - 0.01, y + d, z - ht / 2, z + ht / 2)
        mb.add(v, f, mat_glass)
        for (a, b, c, e) in ((x - wd / 2 - 0.08, x - wd / 2, z - ht / 2 - 0.08, z + ht / 2 + 0.08), (x + wd / 2, x + wd / 2 + 0.08, z - ht / 2 - 0.08, z + ht / 2 + 0.08),
                             (x - wd / 2, x + wd / 2, z + ht / 2, z + ht / 2 + 0.1), (x - wd / 2 - 0.1, x + wd / 2 + 0.1, z - ht / 2 - 0.1, z - ht / 2),
                             (x - 0.025, x + 0.025, z - ht / 2, z + ht / 2), (x - wd / 2, x + wd / 2, z - 0.025, z + 0.025)):
            v, f = box(a, b, min(y, y + 2 * d), max(y, y + 2 * d), c, e)
            mb.add(v, f, mat_trim)
    else:
        v, f = box(x + d - 0.01, x + d, y - wd / 2, y + wd / 2, z - ht / 2, z + ht / 2)
        mb.add(v, f, mat_glass)
        for (a, b, c, e) in ((y - wd / 2 - 0.08, y - wd / 2, z - ht / 2 - 0.08, z + ht / 2 + 0.08), (y + wd / 2, y + wd / 2 + 0.08, z - ht / 2 - 0.08, z + ht / 2 + 0.08),
                             (y - wd / 2, y + wd / 2, z + ht / 2, z + ht / 2 + 0.1), (y - wd / 2 - 0.1, y + wd / 2 + 0.1, z - ht / 2 - 0.1, z - ht / 2),
                             (y - 0.025, y + 0.025, z - ht / 2, z + ht / 2), (y - wd / 2, y + wd / 2, z - 0.025, z + 0.025)):
            v, f = box(min(x, x + 2 * d), max(x, x + 2 * d), a, b, c, e)
            mb.add(v, f, mat_trim)


# ------------------------------------------------------------------------------------------------------------- terrain
def grid_mesh(name, xs, ys, keep=None, colors=True):
    X, Y = np.meshgrid(xs, ys)
    Z = LP.terrain_z(X, Y)
    nx, ny = len(xs), len(ys)
    V = np.stack([X, -Y, Z], -1).reshape(-1, 3)                 # mirrored to Blender directly
    ii, jj = np.meshgrid(np.arange(nx - 1), np.arange(ny - 1))
    a = (jj * nx + ii).ravel(); b = a + 1; c = a + nx + 1; d = a + nx
    if keep is not None:
        cx = (X[:-1, :-1] + X[1:, 1:]) / 2; cy = (Y[:-1, :-1] + Y[1:, 1:]) / 2
        k = keep(cx, cy).ravel()
        a, b, c, d = a[k], b[k], c[k], d[k]
    F = np.stack([a, d, c, b], -1)                              # winding for the mirrored frame (normal up)
    me = bpy.data.meshes.new(name)
    me.vertices.add(len(V)); me.vertices.foreach_set("co", V.astype(np.float32).ravel())
    me.loops.add(len(F) * 4); me.loops.foreach_set("vertex_index", F.astype(np.int32).ravel())
    me.polygons.add(len(F)); me.polygons.foreach_set("loop_start", np.arange(0, len(F) * 4, 4, dtype=np.int32)); me.polygons.foreach_set("loop_total", np.full(len(F), 4, np.int32))
    me.update(calc_edges=True); me.validate()
    me.materials.append(bpy.data.materials.get("L_Terrain") or bpy.data.materials.new("L_Terrain"))
    me.polygons.foreach_set("use_smooth", np.ones(len(F), bool))
    ca = me.color_attributes.new("Col", "BYTE_COLOR", "POINT")
    if colors:
        C = LP.ground_class(X, Y).reshape(-1, 4)
        wz = META["water_z"]
        damp_r = np.clip((wz + 1.6 - Z.reshape(-1)) / 1.6, 0, 1)    # river banks
        C[:, 2] = np.maximum(C[:, 2], damp_r)
    else:
        C = np.zeros((len(V), 4))
    ca.data.foreach_set("color", C.astype(np.float32).ravel())
    ob = bpy.data.objects.new(name, me)
    bpy.context.scene.collection.objects.link(ob)
    return ob


def axis(a, b, steps):
    """piecewise axis: steps = [(until, spacing), ...] from a"""
    out = [a]; x = a
    for until, dx in steps:
        while x + dx <= until + 1e-6:
            x += dx; out.append(x)
        if x < until - 1e-6:
            out.append(until); x = until
    return np.array(out)


def build_terrain():
    xd = META["x_det"] + 300.0
    ys_near = axis(-40.0, None, [(-12.0, 1.0), (9.5, 0.25), (20.0, 0.5), (60.0, 1.5)])
    nchunk = 6
    edges = np.linspace(-xd, xd, nchunk + 1)
    for i in range(nchunk):
        xs = np.arange(edges[i], edges[i + 1] + 1e-6, 0.5)
        ob = grid_mesh(f"terrain_near_{i}", xs, ys_near)
        p = export([ob], f"{OUT}/terrain_near_{i}.fbx", colors=True)
        MANIFEST["terrain"].append(p); say("terrain near", i, len(xs), "x", len(ys_near))
    xm = META["x_mid"]
    def geo(a, b, d0, g):
        out = [a]; d = d0
        while out[-1] < b - 1e-6:
            out.append(min(b, out[-1] + d)); d *= g
        return np.array(out)
    ys_pos = geo(60.0, 1500.0, 1.5, 1.07)
    ys_neg = -geo(40.0, 1500.0, 1.0, 1.07)[::-1]
    for nm, ys, xs in (("mid_p", ys_pos, None), ("mid_n", ys_neg, None)):
        for half, (xa, xb) in enumerate(((-xm, -xd), (xd, xm))):        # beside the near strip
            pass
        xs_all = np.arange(-xm, xm + 1e-6, 3.0)
        ob = grid_mesh(f"terrain_{nm}", xs_all, ys, colors=False)
        MANIFEST["terrain"].append(export([ob], f"{OUT}/terrain_{nm}.fbx", colors=True)); say("terrain", nm, len(xs_all), "x", len(ys))
    # the near strip's y range beyond its x ends (x_det+300 .. x_mid), both sides of the line
    ys = axis(-40.0, None, [(-12.0, 2.0), (10.0, 1.0), (60.0, 2.0)])
    for k, (xa, xb) in enumerate(((-xm, -xd), (xd, xm))):
        ob = grid_mesh(f"terrain_end_{k}", np.arange(xa, xb + 1e-6, 1.5), ys)
        MANIFEST["terrain"].append(export([ob], f"{OUT}/terrain_end_{k}.fbx", colors=True)); say("terrain end", k)
    # far: whole area at coarse spacing with a hole over the mid / near pieces
    xf = META["x_far"]
    xs = np.unique(np.concatenate([np.arange(-xf, xf + 1, 100.0), [-xm, xm]]))
    yf = np.unique(np.concatenate([-geo(1500.0, 12000.0, 40.0, 1.08)[::-1], geo(1500.0, 12000.0, 40.0, 1.08), np.arange(-1500.0, 1500.1, 100.0)]))
    keep = lambda cx, cy: ~((np.abs(cx) < xm) & (np.abs(cy) < 1500.0))
    ob = grid_mesh("terrain_far", xs, yf, keep=keep, colors=False)
    MANIFEST["terrain"].append(export([ob], f"{OUT}/terrain_far.fbx", colors=True)); say("terrain far", len(xs), "x", len(yf))


# ------------------------------------------------------------------------------------------------------------- track
RAIL = [(-0.07, 0.0), (0.07, 0.0), (0.07, 0.012), (0.012, 0.03), (0.008, 0.115), (0.034, 0.122), (0.036, 0.152), (-0.036, 0.152), (-0.034, 0.122), (-0.008, 0.115), (-0.012, 0.03), (-0.07, 0.012)]


def rail_mesh(mb, y, x0, x1, z0):
    n = len(RAIL)
    v = [(x0, y + p[0], z0 + p[1]) for p in RAIL] + [(x1, y + p[0], z0 + p[1]) for p in RAIL]
    for i in range(n):
        j = (i + 1) % n
        mat = "L_RailTop" if (i == 6) else "L_Rail"
        mb.add([v[i], v[j], v[n + j], v[n + i]], [(0, 3, 2, 1)], mat)


def build_track():
    xd = META["x_det"] + 300.0
    xr = plan["landmarks"]["river"]["x"]; xc = plan["landmarks"]["crossing"]["x"]
    edges = np.arange(-xd, xd + 1, 250.0)
    for ci in range(len(edges) - 1):
        mb = MB()
        for ty in META["tracks"]:
            x = edges[ci]
            while x < edges[ci + 1]:
                jit = RNG.normal(0, 0.02)
                yaw = RNG.normal(0, 0.6)
                z1 = META["sleeper_top"]; z0 = z1 - 0.18
                v, f = box(-0.115, 0.115, -1.3, 1.3, z0, z1)
                mb.add(xform(v, yaw=yaw, t=(x + jit, ty + RNG.normal(0, 0.01), RNG.normal(0, 0.004))), f, "L_Sleeper")
                x += 0.55
            for s in (-1, 1):
                rail_mesh(mb, ty + s * (META["gauge"] / 2 + 0.036), edges[ci], edges[ci + 1], META["sleeper_top"])
        # crossing planks between and beside the rails
        if edges[ci] <= xc < edges[ci + 1]:
            for ty in META["tracks"]:
                for y0, y1 in ((-0.62, 0.62), (0.82, 1.4), (-1.4, -0.82)):
                    for k in range(-6, 6):
                        v, f = box(xc + k * 0.6 + 0.02, xc + k * 0.6 + 0.57, ty + y0, ty + y1, META["sleeper_top"], META["sleeper_top"] + 0.14)
                        mb.add(v, f, "L_Wood")
        ob = mb.obj(f"track_{ci}")
        MANIFEST["track"].append(export([ob], f"{OUT}/track_{ci}.fbx")); say("track chunk", ci)


# ------------------------------------------------------------------------------------------------------------- telegraph line
ARMS = [(8.15, 10), (7.5, 10), (6.85, 6)]
PINS10 = [-1.40, -1.10, -0.80, -0.50, -0.30, 0.30, 0.50, 0.80, 1.10, 1.40]
PINS6 = [-1.10, -0.80, -0.50, 0.50, 0.80, 1.10]


def pole_geo(mb):
    v, f = cyl(0.15, 0.11, -0.3, 8.6, n=10)
    mb.add(v, f, "L_Wood_Dark")
    pins = []
    for z, n in ARMS:
        L = 1.55 if n == 10 else 1.25
        v, f = box(-0.05, 0.05, -L, L, z - 0.06, z + 0.06)
        mb.add(v, f, "L_Wood")
        for k, py in enumerate(PINS10 if n == 10 else PINS6):
            v, f = cyl(0.012, 0.012, z + 0.06, z + 0.13, n=4, cy=py)
            mb.add(v, f, "L_Wood")
            v, f = cyl(0.045, 0.03, z + 0.1, z + 0.2, n=8, cy=py)
            mb.add(v, f, "L_Insulator")
            pins.append((0.0, py, z + 0.17))
        for s in (-1, 1):                                          # braces
            v, f = box(-0.02, 0.02, s * 0.05, s * 0.75, z - 0.75, z - 0.06)
            mb.add(xform(v, rx=-s * 40, t=(0, 0, 0)), f, "L_Metal_Dark")
    return np.array(pins)


def build_line():
    poles = [p for p in plan["protos"] if p["proto"] == "pole"]
    poles.sort(key=lambda p: p["x"])
    proto = MB(); pins = pole_geo(proto)
    world_pins = []
    for k0 in range(0, len(poles), 20):
        mb = MB()
        for p in poles[k0:k0 + 20]:
            lean = p.get("lean", [0, 0])
            X = lambda V: xform(V, yaw=p["yaw"], t=(p["x"], p["y"], p["z"]), rx=lean[0], ry=lean[1])
            mb.extend(proto, X)
        ob = mb.obj(f"poles_{k0 // 20}")
        MANIFEST["line"].append(export([ob], f"{OUT}/poles_{k0 // 20}.fbx")); say("poles", k0)
    for p in poles:
        lean = p.get("lean", [0, 0])
        world_pins.append(xform(pins, yaw=p["yaw"], t=(p["x"], p["y"], p["z"]), rx=lean[0], ry=lean[1]))
    # wires: parabolic sag between consecutive poles, 4-sided tubes r = 4 mm
    for k0 in range(0, len(poles) - 1, 12):
        mb = MB()
        for i in range(k0, min(k0 + 12, len(poles) - 1)):
            A, B = world_pins[i], world_pins[i + 1]
            span = abs(poles[i + 1]["x"] - poles[i]["x"])
            for w in range(len(A)):
                sag = (0.22 + 0.06 * RNG.uniform()) * (span / 40.0) ** 2
                t = np.linspace(0, 1, 17)[:, None]
                P = A[w] * (1 - t) + B[w] * t
                P[:, 2] -= 4 * sag * (t[:, 0] * (1 - t[:, 0]))
                v, f = tube(P, 0.004, 4)
                mb.add(v, f, "L_Wire")
        ob = mb.obj(f"wires_{k0 // 12}")
        p = export([ob], f"{OUT}/wires_{k0 // 12}.fbx")
        MANIFEST["line"].append(p); MANIFEST["nonanite"].append(os.path.basename(p)); say("wires", k0)


# ------------------------------------------------------------------------------------------------------------- fences
def build_fences():
    k = 0
    for s in plan["structs"]:
        if s["kind"] != "fence":
            continue
        posts = s["posts"]
        for c0 in range(0, len(posts), 120):
            chunk = posts[max(0, c0 - 1):c0 + 120]
            mb = MB(); mw = MB()
            for px, py, pz in chunk:
                v, f = cyl(0.065, 0.055, -0.3, 1.35 + RNG.normal(0, 0.05), n=6)
                mb.add(xform(v, t=(px, py, pz), rx=RNG.normal(0, 2.0), ry=RNG.normal(0, 2.0)), f, "L_Wood")
            for h in s["strands"]:
                P = np.array([[px, py, pz + h] for px, py, pz in chunk])
                Q = [P[0]]
                for a, b in zip(P[:-1], P[1:]):
                    for t in np.linspace(0, 1, 5)[1:]:
                        q = a * (1 - t) + b * t; q[2] -= 0.03 * 4 * t * (1 - t); Q.append(q)
                v, f = tube(np.array(Q), 0.0025, 3)
                mw.add(v, f, "L_Wire")
            ob = mb.obj(f"fence_{k}")
            MANIFEST["fences"].append(export([ob], f"{OUT}/fence_{k}.fbx"))
            ow = mw.obj(f"fencewire_{k}")
            p = export([ow], f"{OUT}/fencewire_{k}.fbx"); MANIFEST["fences"].append(p); MANIFEST["nonanite"].append(os.path.basename(p))
            k += 1
    say("fences", k)


# ------------------------------------------------------------------------------------------------------------- prototypes
def p_barn():
    mb = MB(); l, w, h = 20.0, 12.0, 5.0
    walls(mb, l, w, h, "L_Siding_Red")
    # gambrel: lower steep slopes then upper shallow ones
    zs, zk, zr = h, h + 3.6, h + 6.4
    yk = w / 2 - 1.6
    for side in (-1, 1):
        for (ya, za, yb, zb) in ((side * (w / 2 + 0.4), zs - 0.3, side * yk, zk), (side * yk, zk, 0.0, zr)):
            v = [(-l / 2 - 0.5, ya, za), (l / 2 + 0.5, ya, za), (l / 2 + 0.5, yb, zb), (-l / 2 - 0.5, yb, zb)]
            mb.add(v, [(0, 1, 2, 3)] if side < 0 else [(0, 3, 2, 1)], "L_Roof_Iron")
            mb.add([(p[0], p[1], p[2] - 0.1) for p in v], [(0, 3, 2, 1)] if side < 0 else [(0, 1, 2, 3)], "L_Roof_Iron")
    for ex in (-l / 2, l / 2):
        s = 1 if ex > 0 else -1
        v = [(ex, -w / 2, zs), (ex, w / 2, zs), (ex, yk, zk), (ex, 0, zr), (ex, -yk, zk)]
        mb.add(v, [(0, 1, 2, 3, 4)] if s > 0 else [(4, 3, 2, 1, 0)], "L_Siding_Red")
        # big doors with white X braces, hay door
        v, f = box(ex - 0.06 * -s, ex + 0.06 * s, -2.2, 2.2, 0.0, 4.2) if s > 0 else box(ex - 0.06, ex, -2.2, 2.2, 0.0, 4.2)
        mb.add(v, f, "L_Siding_Red")
        for (ya, yb, za, zb) in ((-2.3, -2.15, 0, 4.3), (2.15, 2.3, 0, 4.3), (-2.3, 2.3, 4.15, 4.3), (-0.05, 0.05, 0, 4.2)):
            v, f = box(ex + s * 0.06, ex + s * 0.1, ya, yb, za, zb); mb.add(v, f, "L_Trim")
        window(mb, ex, 0.0, 7.2, 1.6, 1.4, "x", s)
    for x in (-6, 0, 6):
        for s in (-1, 1):
            window(mb, x, s * w / 2, 2.6, 0.9, 0.9, "y", s)
    v, f = box(-1.0, 1.0, -1.0, 1.0, zr - 0.2, zr + 1.4); mb.add(v, f, "L_Siding_White")   # cupola
    gable(mb, 2.0, 2.0, 0.0, 0.9, 0.2, "L_Roof_Iron", "L_Siding_White", z0=zr + 1.4)
    return mb


def p_house(two=False):
    mb = MB(); l, w = (11.0, 9.0) if two else (10.0, 8.0); h = 6.3 if two else 4.2
    walls(mb, l, w, h, "L_Siding_White", found_mat="L_Brick")
    gable(mb, l, w, h, 3.6 if two else 3.4, 0.45, "L_Roof_Slate", "L_Siding_White")
    rows = (1.6, 4.6) if two else (1.6,)
    for z in rows:
        for x in np.linspace(-l / 2 + 1.6, l / 2 - 1.6, 4 if two else 3):
            for s in (-1, 1):
                window(mb, float(x), s * w / 2, z, 0.9, 1.4, "y", s)
        for s in (-1, 1):
            window(mb, s * l / 2, -1.6, z, 0.9, 1.4, "x", s); window(mb, s * l / 2, 1.6, z, 0.9, 1.4, "x", s)
    if not two:
        for s in (-1, 1):
            window(mb, s * l / 2, 0.0, h + 1.3, 0.8, 1.1, "x", s)
    v, f = box(2.0, 2.8, 0.8, 1.6, h - 1.0, h + 4.6); mb.add(v, f, "L_Brick")           # chimney
    # porch on the -y side
    v, f = box(-l / 2 + 0.6, l / 2 - 0.6, -w / 2 - 2.4, -w / 2, -0.6, 0.45); mb.add(v, f, "L_Wood")
    for x in np.linspace(-l / 2 + 0.8, l / 2 - 0.8, 5):
        v, f = cyl(0.08, 0.08, 0.45, 2.9, n=8, cx=float(x), cy=-w / 2 - 2.2); mb.add(v, f, "L_Trim")
    v = [(-l / 2 + 0.4, -w / 2 - 2.6, 2.95), (l / 2 - 0.4, -w / 2 - 2.6, 2.95), (l / 2 - 0.4, -w / 2, 3.6), (-l / 2 + 0.4, -w / 2, 3.6)]
    mb.add(v, [(0, 1, 2, 3)], "L_Roof_Slate"); mb.add([(p[0], p[1], p[2] - 0.08) for p in v], [(0, 3, 2, 1)], "L_Roof_Slate")
    v, f = box(-0.6, 0.6, -w / 2 - 0.05, -w / 2, 0.45, 2.6); mb.add(v, f, "L_Window")
    return mb


def p_silo():
    mb = MB()
    v, f = cyl(2.8, 2.8, -1.0, 14.0, n=24, cap=False); mb.add(v, f, "L_Concrete")
    for z in np.arange(1.0, 14.0, 1.4):                         # hoops
        v, f = cyl(2.84, 2.84, z, z + 0.06, n=24, cap=False); mb.add(v, f, "L_Metal_Rust")
    for i in range(6):                                          # dome
        a0, a1 = math.pi / 2 * i / 6, math.pi / 2 * (i + 1) / 6
        v, f = cyl(2.85 * math.cos(a0), 2.85 * math.cos(a1), 14.0 + 2.2 * math.sin(a0), 14.0 + 2.2 * math.sin(a1), n=24, cap=(i == 5)); mb.add(v, f, "L_Metal_Rust")
    v, f = box(2.7, 3.4, -0.6, 0.6, 0.0, 15.0); mb.add(v, f, "L_Siding_Red")             # chute
    return mb


def p_windpump():
    mb = MB(); H = 10.0
    for sx in (-1, 1):
        for sy in (-1, 1):
            P = np.array([[sx * 1.4, sy * 1.4, 0.0], [sx * 0.25, sy * 0.25, H]])
            v, f = tube(P, 0.035, 4); mb.add(v, f, "L_Metal_Dark")
    for z in np.arange(1.5, H, 2.0):
        r = 1.4 - (1.15 * z / H)
        for (a, b) in (((-r, -r), (r, -r)), ((r, -r), (r, r)), ((r, r), (-r, r)), ((-r, r), (-r, -r))):
            v, f = tube(np.array([[a[0], a[1], z], [b[0], b[1], z]]), 0.02, 4); mb.add(v, f, "L_Metal_Dark")
    v, f = box(-0.3, 0.3, -0.2, 0.2, H, H + 0.5); mb.add(v, f, "L_Metal_Dark")
    for i in range(18):                                          # wheel, facing -x
        a = 2 * math.pi * i / 18
        P = np.array([[-0.5, 0.35 * math.cos(a), H + 0.4 + 0.35 * math.sin(a)], [-0.5, 1.5 * math.cos(a), H + 0.4 + 1.5 * math.sin(a)]])
        v, f = tube(P, 0.11, 2); mb.add(v, f, "L_Metal_Rust")
    v, f = tube(np.array([[-0.5, 1.55 * math.cos(2 * math.pi * k / 24), H + 0.4 + 1.55 * math.sin(2 * math.pi * k / 24)] for k in range(25)]), 0.025, 4); mb.add(v, f, "L_Metal_Dark")
    v, f = box(0.3, 2.6, -0.02, 0.02, H + 0.1, H + 0.9); mb.add(v, f, "L_Metal_Rust")   # tail
    return mb


def p_shed():
    mb = MB(); l, w, h = 8.0, 6.0, 3.0
    walls(mb, l, w, h, "L_Siding_Grey", found_mat="L_Concrete", found_h=0.2)
    v = [(-l / 2 - 0.3, -w / 2 - 0.4, h - 0.1), (l / 2 + 0.3, -w / 2 - 0.4, h - 0.1), (l / 2 + 0.3, w / 2 + 0.4, h + 1.0), (-l / 2 - 0.3, w / 2 + 0.4, h + 1.0)]
    mb.add(v, [(0, 1, 2, 3)], "L_Roof_Iron"); mb.add([(p[0], p[1], p[2] - 0.08) for p in v], [(0, 3, 2, 1)], "L_Roof_Iron")
    for ex in (-l / 2, l / 2):
        s = 1 if ex > 0 else -1
        v = [(ex, -w / 2, h), (ex, w / 2, h), (ex, w / 2, h + 0.95)]
        mb.add(v, [(0, 1, 2)] if s > 0 else [(2, 1, 0)], "L_Siding_Grey")
    v, f = box(-1.4, 1.4, -w / 2 - 0.05, -w / 2, 0.0, 2.4); mb.add(v, f, "L_Wood_Dark")
    return mb


def p_depot():
    mb = MB(); l, w, h = 22.0, 7.0, 4.0
    walls(mb, l, w, h, "L_Siding_Ochre", found_mat="L_Brick", z0=-0.8, found_h=0.3)
    gable(mb, l, w, h, 2.6, 2.4, "L_Roof_Slate", "L_Siding_Ochre", thick=0.15)
    for x in np.linspace(-9, 9, 7):
        for s in (-1, 1):
            if abs(x) < 1:
                v, f = box(x - 0.6, x + 0.6, s * w / 2 - 0.02, s * w / 2 + 0.04 * s, 0.0, 2.4) if s > 0 else box(x - 0.6, x + 0.6, s * w / 2 - 0.04, s * w / 2 + 0.02, 0.0, 2.4)
                mb.add(v, f, "L_Wood_Dark")
            else:
                window(mb, float(x), s * w / 2, 1.6, 1.0, 1.7, "y", s)
    for x in np.linspace(-10, 10, 6):                            # brackets under the eaves (track side -y)
        for s in (-1, 1):
            v, f = tube(np.array([[x, s * w / 2, h - 1.3], [x, s * (w / 2 + 1.6), h - 0.05]]), 0.06, 4); mb.add(v, f, "L_Trim")
    # bay window for the agent (towards the track: -y)
    v, f = box(-1.5, 1.5, -w / 2 - 1.1, -w / 2, 0.0, h - 0.4); mb.add(v, f, "L_Siding_Ochre")
    for x in (-1.0, 0.0, 1.0):
        window(mb, x, -w / 2 - 1.1, 1.7, 0.75, 1.5, "y", -1)
    v, f = box(-4.0, 4.0, -w / 2 - 0.4, -w / 2 - 0.1, h + 0.3, h + 1.1); mb.add(v, f, "L_Sign")   # name board
    v, f = box(4.0, 8.0, -1.2, 1.2, h + 1.3, h + 4.0); mb.add(v, f, "L_Brick")                   # chimney stack
    return mb


def p_watertower():
    mb = MB()
    for sx in (-1, 1):
        for sy in (-1, 1):
            v, f = tube(np.array([[sx * 2.4, sy * 2.4, -0.5], [sx * 1.9, sy * 1.9, 8.0]]), 0.15, 6); mb.add(v, f, "L_Wood_Dark")
    v, f = box(-2.6, 2.6, -2.6, 2.6, 8.0, 8.4); mb.add(v, f, "L_Wood_Dark")
    v, f = cyl(3.2, 3.0, 8.4, 13.4, n=24); mb.add(v, f, "L_Siding_Grey")
    for z in np.arange(8.8, 13.4, 1.1):
        v, f = cyl(3.25, 3.25, z, z + 0.07, n=24, cap=False); mb.add(v, f, "L_Metal_Dark")
    v, f = cyl(3.5, 0.2, 13.4, 15.2, n=12); mb.add(v, f, "L_Roof_Slate")
    v, f = tube(np.array([[0, -3.0, 9.5], [0, -5.5, 8.0], [0, -5.9, 6.8]]), 0.18, 8); mb.add(v, f, "L_Metal_Dark")    # spout towards the track (-y)
    return mb


def p_elevator():
    mb = MB(); l, w, h = 12.0, 10.0, 24.0
    walls(mb, l, w, h, "L_Siding_Grey", found_mat="L_Concrete", found_h=0.6)
    gable(mb, l, w, h, 2.0, 0.3, "L_Roof_Iron", "L_Siding_Grey")
    v, f = box(-3.0, 3.0, -2.5, 2.5, h + 1.0, h + 7.0); mb.add(v, f, "L_Siding_Grey")          # headhouse
    gable(mb, 6.0, 5.0, 0.0, 1.5, 0.3, "L_Roof_Iron", "L_Siding_Grey", z0=h + 7.0)
    v, f = box(6.0, 16.0, -4.0, 4.0, -0.8, 7.0); mb.add(v, f, "L_Siding_Red")                  # annex
    gable(mb, 10.0, 8.0, 7.8, 1.2, 0.3, "L_Roof_Iron", "L_Siding_Red", x0=11.0, z0=-0.8)
    v, f = box(-4.0, 4.0, -w / 2 - 0.08, -w / 2, h - 3.0, h - 1.4); mb.add(v, f, "L_Sign")
    return mb


def p_church():
    mb = MB(); l, w, h = 20.0, 10.0, 6.5
    walls(mb, l, w, h, "L_Siding_White", found_mat="L_Brick")
    gable(mb, l, w, h, 5.0, 0.4, "L_Roof_Slate", "L_Siding_White")
    for x in np.linspace(-7, 7, 5):
        for s in (-1, 1):
            window(mb, float(x), s * w / 2, 3.4, 1.0, 3.0, "y", s)
    tx = l / 2 + 2.0
    v, f = box(tx - 2.0, tx + 2.0, -2.0, 2.0, -1.0, 14.0); mb.add(v, f[2:], "L_Siding_White")
    v, f = box(tx - 2.2, tx + 2.2, -2.2, 2.2, 14.0, 14.5); mb.add(v, f, "L_Trim")
    v, f = box(tx - 1.6, tx + 1.6, -1.6, 1.6, 14.5, 18.0); mb.add(v, f, "L_Siding_White")
    for s in (-1, 1):
        window(mb, tx, s * 1.6, 16.2, 0.9, 2.2, "y", s); window(mb, tx + s * 1.6, 0.0, 16.2, 0.9, 2.2, "x", s)
    v, f = cyl(2.3, 0.05, 18.0, 30.0, n=8); mb.add(v, f, "L_Roof_Slate")
    v, f = box(tx + 2.0, tx + 2.08, -0.9, 0.9, 0.0, 3.0); mb.add(v, f, "L_Wood_Dark")
    return mb


def p_crossbuck():
    mb = MB()
    v, f = box(-0.07, 0.07, -0.07, 0.07, -0.4, 3.9); mb.add(v, f, "L_Trim")
    for a in (35, -35):
        v, f = box(-0.03, 0.03, -0.75, 0.75, -0.11, 0.11); mb.add(xform(v, rx=a, t=(0.08, 0, 3.4)), f, "L_Sign")
    return mb


def p_signal():
    mb = MB()
    v, f = cyl(0.12, 0.09, -0.3, 7.5, n=8); mb.add(v, f, "L_Metal_Dark")
    v, f = box(-0.06, 0.06, 0.1, 1.4, 6.6, 6.9); mb.add(xform(v, rx=-45, t=(0.15, 0, 0)), f, "L_Sign")
    v, f = box(0.1, 0.35, -0.2, 0.2, 6.3, 6.9); mb.add(v, f, "L_Metal_Dark")
    for z in np.arange(0.5, 6.0, 0.4):
        v, f = box(-0.2, -0.16, -0.2, 0.2, z, z + 0.04); mb.add(v, f, "L_Metal_Dark")
    return mb


def p_post(board=None):
    mb = MB()
    v, f = box(-0.07, 0.07, -0.07, 0.07, -0.3, 1.5 if board else 1.1); mb.add(v, f, "L_Trim")
    if board:
        v, f = box(-0.04, 0.04, -0.35, 0.35, 1.2, 1.9); mb.add(v, f, "L_Sign")
    return mb


def p_station_sign():
    mb = MB()
    for y in (-1.8, 1.8):
        v, f = box(-0.06, 0.06, y - 0.06, y + 0.06, 0.0, 2.6); mb.add(v, f, "L_Trim")
    v, f = box(-0.05, 0.05, -2.2, 2.2, 2.0, 2.6); mb.add(v, f, "L_Sign")
    return mb


def p_lamp():
    mb = MB()
    v, f = cyl(0.06, 0.05, 0.0, 3.2, n=8); mb.add(v, f, "L_Metal_Dark")
    v, f = box(-0.18, 0.18, -0.18, 0.18, 3.2, 3.6); mb.add(v, f, "L_Window")
    v, f = cyl(0.3, 0.02, 3.6, 3.85, n=8); mb.add(v, f, "L_Metal_Dark")
    return mb


def p_cart():
    mb = MB()
    v, f = box(-1.6, 1.6, -0.75, 0.75, 0.55, 0.65); mb.add(v, f, "L_Wood")
    for sx in (-1.2, 1.2):
        for sy in (-0.8, 0.8):
            v, f = cyl(0.3, 0.3, -0.04, 0.04, n=12); mb.add(xform(v, rx=90, t=(sx, sy, 0.3)), f, "L_Metal_Dark")
    v, f = box(-1.6, -1.5, -0.75, 0.75, 0.65, 1.1); mb.add(v, f, "L_Wood")
    return mb


def p_shock():
    """a shock of wheat: ten sheaves stood together, heads up"""
    mb = MB(); n = 10
    for i in range(n):
        a = 2 * math.pi * i / n + RNG.normal(0, 0.1)
        v, f = cyl(0.13, 0.17, 0.0, 1.25, n=7)
        mb.add(xform(v, rx=12 * math.sin(a), ry=-12 * math.cos(a), t=(0.22 * math.cos(a), 0.22 * math.sin(a), 0.0)), f, "L_Straw")
    v, f = cyl(0.45, 0.05, 1.05, 1.6, n=9); mb.add(v, f, "L_Straw")
    return mb


PROTOS = {"barn": p_barn, "house_a": lambda: p_house(False), "house_b": lambda: p_house(True), "silo": p_silo, "windpump": p_windpump,
          "shed": p_shed, "depot": p_depot, "watertower": p_watertower, "elevator": p_elevator, "church": p_church, "crossbuck": p_crossbuck,
          "signal": p_signal, "whistle_post": lambda: p_post(True), "milepost": lambda: p_post(False), "station_sign": p_station_sign,
          "lamp_post": p_lamp, "baggage_cart": p_cart, "shock": p_shock}


def build_protos():
    for name, fn in PROTOS.items():
        mb = fn()
        ob = mb.obj(f"P_{name}")
        MANIFEST["protos"][name] = export([ob], f"{OUT}/P_{name}.fbx"); say("proto", name)


# ------------------------------------------------------------------------------------------------------------- structures
def build_structs():
    L = plan["landmarks"]
    out = []
    for s in plan["structs"]:
        if s["kind"] == "platform":
            mb = MB()
            v, f = box(s["x0"], s["x1"], s["y0"], s["y1"], s["h"] - 1.6, s["h"]); mb.add(v, f[1:], "L_Platform")
            v, f = box(s["x0"], s["x1"], s["y0"] - 0.05, s["y0"] + 0.25, s["h"] - 0.12, s["h"] + 0.02); mb.add(v, f, "L_Concrete")
            out.append(mb.obj("platform"))
        elif s["kind"] == "bridge":
            mb = MB(); xr, hs = s["x"], s["half"]; RT = META["rail_top"]
            for gy in (-2.35, 2.0, 6.35):                            # through plate girders
                z0, z1 = RT - 1.0, RT + 1.9
                v, f = box(xr - hs, xr + hs, gy - 0.012, gy + 0.012, z0, z1); mb.add(v, f, "L_Metal_Dark")
                for fz in (z0, z1 - 0.04):
                    v, f = box(xr - hs, xr + hs, gy - 0.22, gy + 0.22, fz, fz + 0.04); mb.add(v, f, "L_Metal_Dark")
                for x in np.arange(xr - hs + 0.6, xr + hs, 1.5):
                    for sgn in (-1, 1):
                        v, f = box(x - 0.06, x + 0.06, gy + sgn * 0.012, gy + sgn * 0.13, z0 + 0.04, z1 - 0.04); mb.add(v, f, "L_Metal_Dark")
                for xe in (xr - hs, xr + hs):                            # curved girder ends
                    v, f = box(xe - 0.6, xe + 0.6, gy - 0.25, gy + 0.25, z0, z1 - 0.4); mb.add(v, f, "L_Metal_Dark")
            for x in np.arange(xr - hs, xr + hs, 2.0):               # floor beams + deck plate
                v, f = box(x - 0.1, x + 0.1, -2.4, 6.4, RT - 1.0, RT - 0.35); mb.add(v, f, "L_Metal_Dark")
            v, f = box(xr - hs, xr + hs, -2.35, 6.35, RT - 0.42, RT - 0.36); mb.add(v, f, "L_Metal_Dark")
            v, f = box(xr - hs, xr + hs, -2.35, 6.35, RT - 0.36, META["sleeper_top"] - 0.15); mb.add(v, f, "L_Concrete")
            wz = META["water_z"]
            for px in (xr - hs / 3, xr + hs / 3):                    # piers
                v, f = box(px - 1.4, px + 1.4, -3.4, 7.4, wz - 3.0, RT - 1.0); mb.add(v, f, "L_Brick")
                v, f = box(px - 1.6, px + 1.6, -3.6, 7.6, RT - 1.2, RT - 1.0); mb.add(v, f, "L_Concrete")
            for ax in (xr - hs - 3.0, xr + hs + 3.0):                # abutments
                v, f = box(ax - 3.0, ax + 3.0, -5.0, 9.0, wz - 2.0, RT - 1.0); mb.add(v, f, "L_Brick")
            out.append(mb.obj("bridge"))
        elif s["kind"] == "river":
            mb = MB(); z = s["z"]
            v = [(s["x"] - 160, -2600, z), (s["x"] + 160, -2600, z), (s["x"] + 160, 2600, z), (s["x"] - 160, 2600, z)]
            mb.add(v, [(0, 1, 2, 3)], "L_Water")
            out.append(mb.obj("river", uv_scale=1.0))
        elif s["kind"] == "crossing":
            pass
    # roads: strips on the terrain, 6 cm above. Off by default: the strips rendered with broken shading (white, NaN normals)
    # and the roads are already in the field map (type yard), which the terrain material draws.
    k = 0
    for rd in (plan["roads"] if os.environ.get("LAND_ROAD_MESHES") == "1" else []):
        pts = np.array(rd["pts"], float)
        P = [pts[0]]
        for a, b in zip(pts[:-1], pts[1:]):
            n = max(1, int(np.linalg.norm(b - a) / 2.0))
            for t in np.linspace(0, 1, n + 1)[1:]:
                P.append(a * (1 - t) + b * t)
        P = np.array(P)
        T = np.gradient(P, axis=0); T /= np.linalg.norm(T, axis=1)[:, None] + 1e-9
        N = np.stack([-T[:, 1], T[:, 0]], -1)
        Lp = P + N * rd["w"] / 2; Rp = P - N * rd["w"] / 2
        zl = LP.terrain_z(Lp[:, 0], Lp[:, 1]) + 0.06; zr = LP.terrain_z(Rp[:, 0], Rp[:, 1]) + 0.06
        zc = LP.terrain_z(P[:, 0], P[:, 1]) + 0.08
        # on the railway formation the road is at rail level (crossing): keep it above the sleepers there
        mb = MB()
        V = []
        for i in range(len(P)):
            V += [(Lp[i, 0], Lp[i, 1], zl[i]), (P[i, 0], P[i, 1], zc[i]), (Rp[i, 0], Rp[i, 1], zr[i])]
        F = []
        for i in range(len(P) - 1):
            a = 3 * i
            F += [(a, a + 3, a + 4, a + 1), (a + 1, a + 4, a + 5, a + 2)]
        mb.add(V, [tuple(reversed(f)) for f in F], "L_Road")
        out.append(mb.obj(f"road_{k}")); k += 1
    for o in out:
        if o is None:
            continue
        nm = o.name
        p = export([o], f"{OUT}/S_{nm}.fbx")
        MANIFEST["structs"].append(p)
        if nm == "river":
            MANIFEST["nonanite"].append(os.path.basename(p))
    say("structs", len(MANIFEST["structs"]))


# ------------------------------------------------------------------------------------------------------------- under the coach
def build_under():
    """underframe, bogies and wheels of the coach (14 m), in the WORLD frame at the coach (not on the land rig)"""
    mb = MB(); RT = META["rail_top"]; half = 7.0
    for s in (-1, 1):
        v, f = box(-half, half, s * 1.25 - 0.1, s * 1.25 + 0.1, -0.42, -0.02); mb.add(v, f, "L_Metal_Dark")          # solebars
        v, f = box(-half, half, s * 0.55 - 0.08, s * 0.55 + 0.08, -0.35, -0.02); mb.add(v, f, "L_Metal_Dark")
    v, f = box(-half, half, -1.35, 1.35, -0.06, -0.01); mb.add(v, f, "L_Metal_Dark")                                       # floor pan
    for x in (-2.2, 0.4, 2.6):                                                                                             # equipment boxes
        v, f = box(x - 0.7, x + 0.7, -1.0, 1.0, -0.75, -0.06); mb.add(v, f, "L_Metal_Dark")
    for s in (-1, 1):                                                                                                      # truss rods
        v, f = tube(np.array([[-4.6, s * 1.0, -0.3], [-1.6, s * 1.0, -0.85], [1.6, s * 1.0, -0.85], [4.6, s * 1.0, -0.3]]), 0.025, 6); mb.add(v, f, "L_Metal_Dark")
    for bx in (-4.6, 4.6):                                                                                                 # bogies
        v, f = box(bx - 1.5, bx + 1.5, -1.05, 1.05, RT + 0.42, RT + 0.62); mb.add(v, f, "L_Metal_Dark")
        for s in (-1, 1):
            v, f = box(bx - 1.6, bx + 1.6, s * 0.95 - 0.08, s * 0.95 + 0.08, RT + 0.25, RT + 0.75); mb.add(v, f, "L_Metal_Dark")
            for wx in (bx - 1.1, bx + 1.1):
                v, f = cyl(0.46, 0.46, -0.07, 0.07, n=24); mb.add(xform(v, rx=90, t=(wx, s * 0.7175, RT + 0.46)), f, "L_Metal_Rust")
                for sx in (-0.25, 0.25):
                    v, f = cyl(0.12, 0.12, -0.04, 0.04, n=10); mb.add(xform(v, rx=90, t=(wx + sx, s * 0.95, RT + 0.7)), f, "L_Metal_Dark")   # springs
            v, f = cyl(0.08, 0.08, -0.8, 0.8, n=8); mb.add(xform(v, rx=90, t=(bx - 1.1, 0, RT + 0.46)), f, "L_Metal_Dark")
            v, f = cyl(0.08, 0.08, -0.8, 0.8, n=8); mb.add(xform(v, rx=90, t=(bx + 1.1, 0, RT + 0.46)), f, "L_Metal_Dark")
    for ex in (-half, half):                                                                                               # end steps
        for s in (-1, 1):
            for z in (-0.35, -0.7):
                v, f = box(ex - 0.5 * np.sign(ex) - 0.35, ex - 0.5 * np.sign(ex) + 0.35, s * 1.3 - 0.2, s * 1.3 + 0.2, z - 0.03, z) if True else None
                mb.add(v, f, "L_Metal_Dark")
    ob = mb.obj("coach_under")
    MANIFEST["under"].append(export([ob], f"{OUT}/U_coach_under.fbx")); say("under")


# ------------------------------------------------------------------------------------------------------------- main
reset()
for g, fn in (("protos", build_protos), ("under", build_under), ("structs", build_structs), ("line", build_line), ("fences", build_fences),
              ("track", build_track), ("terrain", build_terrain)):
    if ONLY and g not in ONLY:
        continue
    fn()
mp = f"{OUT}/build_manifest.json"
old = json.load(open(mp)) if os.path.exists(mp) and ONLY else {}
for k, v in MANIFEST.items():
    if (not ONLY) or k in ONLY or (k == "nonanite" and v):
        if k == "nonanite" and k in old:
            old[k] = sorted(set(old[k]) | set(v))
        else:
            old[k] = v
json.dump(old, open(mp, "w"), indent=1)
say("DONE", {k: (len(v) if hasattr(v, "__len__") else v) for k, v in old.items()})

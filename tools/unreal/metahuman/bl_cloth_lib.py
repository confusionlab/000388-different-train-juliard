"""Shared helpers of the garment pipeline (bl_cloth_build.py / bl_cloth_sim.py / bl_cloth_export.py). Blender-side only (bpy, numpy).

Conventions: garment objects live in Blender WORLD space, metres, identity matrix, deformed by an Armature modifier on `mh_cellist`
(the retarget scene's MetaHuman rig; its world matrix carries the 0.01 cm->m scale). Unreal space = (x, -y, z) * 100 in the MH actor frame.
"""
import os, json, time, struct
import numpy as np
import bpy, bmesh
from mathutils import Vector
from mathutils.bvhtree import BVHTree

# Player: env MH_PLAYER (default cellist, whose files keep their round-1..4 paths); the other players live in cloth\<player>\
PLAYER = os.environ.get("MH_PLAYER", "cellist")
BASE_WORK = r"T:\unreal\metahuman\cloth" if PLAYER == "cellist" else os.path.join(r"T:\unreal\metahuman\cloth", PLAYER)
# MH_CLOTH_DIR: a separate work folder (work/, cache/, qa/, abc/, logs/) for a variant, e.g. garments simulated on a [motion] bake
# (cloth_sim_all.ps1 -Bake: T:\unreal\metahuman\cloth\motion\<player>_<bake>); the deployed folders above stay untouched
WORK = os.environ.get("MH_CLOTH_DIR") or BASE_WORK
SRC_BLEND = r"T:\unreal\metahuman\anim\%s_retarget.blend" % PLAYER
GARMENT_BLEND = os.path.join(WORK, "work", "garments.blend")
CACHE = os.path.join(WORK, "cache")
FACE_FBX = r"T:\unreal\metahuman\body\%s_built_face.fbx" % PLAYER
ARM_NAME = "mh_" + PLAYER                  # the retarget scene's MetaHuman rig / body, source rig, instrument, bow
BODY_NAME = "mh_%s_body" % PLAYER
SRC_ARM_NAME = PLAYER
INSTR_NAME = PLAYER + "_instrument"
BOW_NAME = PLAYER + "_bow"
def _work_file(name):                      # variant folders fall back to the player's own work files (bench, shoes)
    p = os.path.join(WORK, "work", name)
    return p if os.path.exists(p) else os.path.join(BASE_WORK, "work", name)
SHOES_BLEND = _work_file("shoes_tights.blend")
BENCH_NPZ = _work_file("bench_retarget.npz")
T0 = 60                      # sim frame of animation frame 0 (rest -> seated transition in front of it)
T_POSE = 40                  # sim frame where the seated frame-0 pose is reached
N_ANIM = 1700                # the procplay take; a [motion] bake writes its own length to <work>/work/take.json (bl_motion_anim.py)
FPS = 30
TAKE = {}
if os.path.exists(os.path.join(WORK, "work", "take.json")):
    TAKE = json.load(open(os.path.join(WORK, "work", "take.json")))
    N_ANIM = int(TAKE["n_anim"])
if os.environ.get("MH_NANIM"):
    N_ANIM = int(os.environ["MH_NANIM"])

_t0 = time.time()


def log(*a):
    print("[cloth %7.1fs]" % (time.time() - _t0), *a, flush=True)


def smoothstep(a, b, x):
    t = np.clip((np.asarray(x, float) - a) / (b - a), 0, 1)
    return t * t * (3 - 2 * t)


def world_verts(obj, evaluated=False):
    if evaluated:
        dg = bpy.context.evaluated_depsgraph_get()
        e = obj.evaluated_get(dg); m = e.to_mesh()
        M = np.array(e.matrix_world)
        co = np.empty(len(m.vertices) * 3, np.float32); m.vertices.foreach_get("co", co)
        e.to_mesh_clear()
    else:
        M = np.array(obj.matrix_world)
        co = np.empty(len(obj.data.vertices) * 3, np.float32); obj.data.vertices.foreach_get("co", co)
    co = co.reshape(-1, 3).astype(np.float64)
    return co @ M[:3, :3].T + M[:3, 3]


def tris_of(me):
    me.calc_loop_triangles()
    t = np.empty(len(me.loop_triangles) * 3, np.int32); me.loop_triangles.foreach_get("vertices", t)
    return t.reshape(-1, 3)


def bvh(V, F):
    return BVHTree.FromPolygons([Vector(p) for p in V], np.asarray(F).tolist(), all_triangles=True)


def nearest(tree, P, maxd=1.0):
    """-> loc (n,3), normal (n,3), face (n,), dist (n,)  (face -1 when nothing within maxd)"""
    n = len(P)
    L = np.zeros((n, 3)); N = np.zeros((n, 3)); Fi = -np.ones(n, int); D = np.full(n, 9.0)
    for i, p in enumerate(P):
        r = tree.find_nearest(Vector(p), maxd)
        if r[0] is not None:
            L[i] = r[0]; N[i] = r[1]; Fi[i] = r[2]; D[i] = r[3]
    return L, N, Fi, D


def barycentric(P, A, B, C):
    v0, v1, v2 = B - A, C - A, P - A
    d00 = (v0 * v0).sum(1); d01 = (v0 * v1).sum(1); d11 = (v1 * v1).sum(1)
    d20 = (v2 * v0).sum(1); d21 = (v2 * v1).sum(1)
    den = d00 * d11 - d01 * d01; den[np.abs(den) < 1e-20] = 1e-20
    v = (d11 * d20 - d01 * d21) / den; w = (d00 * d21 - d01 * d20) / den
    u = 1 - v - w
    b = np.stack([u, v, w], 1); b = np.clip(b, 0, 1); b /= b.sum(1, keepdims=True)
    return b


def neighbours(F, n, edges=None):
    """padded neighbour table (n, k) with index n = padding, + degree"""
    if edges is None:
        F = np.asarray(F)
        if F.shape[1] == 3:
            e = np.concatenate([F[:, [0, 1]], F[:, [1, 2]], F[:, [2, 0]]])
        else:
            e = np.concatenate([F[:, [i, (i + 1) % F.shape[1]]] for i in range(F.shape[1])])
    else:
        e = np.asarray(edges)
    e = np.unique(np.sort(e, 1), axis=0)
    e = np.concatenate([e, e[:, ::-1]])
    order = np.argsort(e[:, 0], kind="stable"); e = e[order]
    deg = np.bincount(e[:, 0], minlength=n)
    k = max(1, deg.max())
    tab = np.full((n, k), n, np.int64)
    start = np.r_[0, np.cumsum(deg)[:-1]]
    pos = np.arange(len(e)) - start[e[:, 0]]
    tab[e[:, 0], pos] = e[:, 1]
    return tab, deg


def smooth_field(X, tab, deg, iters, alpha=0.5, fixed=None):
    X = np.asarray(X, float).copy()
    pad = np.zeros((1,) + X.shape[1:])
    d = np.maximum(deg, 1).reshape((-1,) + (1,) * (X.ndim - 1))
    for _ in range(iters):
        Xp = np.concatenate([X, pad])
        avg = Xp[tab].sum(1) / d
        Xn = X + alpha * (avg - X)
        if fixed is not None:
            Xn[fixed] = X[fixed]
        X = Xn
    return X


def make_mesh_object(name, V, F, coll=None, uv=None, uv_name="UVMap"):
    me = bpy.data.meshes.new(name)
    me.from_pydata([tuple(p) for p in V], [], [tuple(f) for f in F])
    me.update()
    if uv is not None:
        lay = me.uv_layers.new(name=uv_name)
        loops_v = np.empty(len(me.loops), np.int32); me.loops.foreach_get("vertex_index", loops_v)
        lay.data.foreach_set("uv", np.asarray(uv, np.float32)[loops_v].ravel())
    ob = bpy.data.objects.new(name, me)
    (coll or bpy.context.scene.collection).objects.link(ob)
    return ob


def set_corner_uv(ob, corner_uv, name="UVMap"):
    me = ob.data
    lay = me.uv_layers.get(name) or me.uv_layers.new(name=name)
    lay.data.foreach_set("uv", np.asarray(corner_uv, np.float32).ravel())


def set_weights(ob, W, names, thresh=1e-3, maxinf=8):
    """W (n, k) dense weights for bone names -> vertex groups (top `maxinf`, renormalised)"""
    W = np.asarray(W, float).copy()
    if W.shape[1] > maxinf:
        idx = np.argsort(-W, 1)[:, maxinf:]
        np.put_along_axis(W, idx, 0.0, 1)
    W[W < thresh] = 0
    s = W.sum(1, keepdims=True); s[s == 0] = 1; W /= s
    for j, nm in enumerate(names):
        nz = np.nonzero(W[:, j])[0]
        if len(nz) == 0:
            continue
        g = ob.vertex_groups.get(nm) or ob.vertex_groups.new(name=nm)
        for w in np.unique(np.round(W[nz, j], 4)):
            ids = nz[np.round(W[nz, j], 4) == w]
            g.add(ids.tolist(), float(w), "REPLACE")


def set_group(ob, name, w):
    g = ob.vertex_groups.get(name) or ob.vertex_groups.new(name=name)
    w = np.asarray(w, float)
    for val in np.unique(np.round(w, 3)):
        ids = np.nonzero(np.round(w, 3) == val)[0]
        if val > 0:
            g.add(ids.tolist(), float(val), "REPLACE")
    return g


def get_group(ob, name):
    g = ob.vertex_groups.get(name)
    n = len(ob.data.vertices); w = np.zeros(n)
    if g is None:
        return w
    gi = g.index
    for v in ob.data.vertices:
        for e in v.groups:
            if e.group == gi:
                w[v.index] = e.weight
    return w


def armature_mod(ob, arm):
    m = ob.modifiers.new("Armature", "ARMATURE")
    m.object = arm
    m.use_vertex_groups = True
    return m


# ------------------------------------------------------------------ PC2 point caches (Mesh Cache modifier format)
class PC2Writer:
    def __init__(self, path, npts, start=0.0, rate=1.0):
        self.f = open(path, "wb"); self.n = npts; self.count = 0
        self.f.write(struct.pack("<12siiffi", b"POINTCACHE2\0", 1, npts, float(start), float(rate), 0))

    def add(self, P):
        self.f.write(np.asarray(P, np.float32).reshape(self.n, 3).tobytes()); self.count += 1
        pos = self.f.tell(); self.f.seek(28); self.f.write(struct.pack("<i", self.count)); self.f.seek(pos); self.f.flush()

    def close(self):
        self.f.close()


def pc2_read(path):
    with open(path, "rb") as f:
        hdr = f.read(32)
        _, ver, n, start, rate, cnt = struct.unpack("<12siiffi", hdr)
        data = np.frombuffer(f.read(), np.float32)
    cnt = min(cnt, len(data) // (n * 3))
    return data[:cnt * n * 3].reshape(cnt, n, 3), start


# ------------------------------------------------------------------ actions (Blender 5 slotted actions or legacy)
def shift_all_actions(dt):
    """shift every object action in the file by dt frames, each action once (MetaHuman rig, source rig, a keyed instrument / bow)"""
    seen = []
    for ob in bpy.data.objects:
        ad = ob.animation_data
        if ad is None or ad.action is None or ad.action.name in seen: continue
        seen.append(ad.action.name)
        for fc in fcurves_of(ad.action):
            for kp in fc.keyframe_points:
                kp.co.x += dt; kp.handle_left.x += dt; kp.handle_right.x += dt
    return seen


def fcurves_of(action):
    try:
        out = []
        for layer in action.layers:
            for strip in layer.strips:
                for cb in strip.channelbags:
                    out.extend(cb.fcurves)
        if out:
            return out
    except Exception:
        pass
    return list(action.fcurves)

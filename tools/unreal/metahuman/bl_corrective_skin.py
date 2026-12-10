"""Skin of the Unreal body WITH the RigLogic body correctives (post-process ABP on), reconstructed in Blender from two runtime-hook
probes of the same frames: correctives off (= the retarget rig) and on. Per bone: Delta = T_on * T_off^-1 (Unreal component space,
mirrored to Blender armature space); skinned vertex = sum_b w_b * Delta_b * Skin_b(rest), Skin_b = Blender pose * rest^-1 (axis-convention free).
    blender -b T:/unreal/metahuman/anim/cellist_retarget.blend -P bl_corrective_skin.py -- <probe_off> <probe_on> [--frames 200,660,1100]
              [--bake <out.npz>]
Prints the skin displacement (cm) per region (normal component: + = outward); --bake writes Delta per bone for every animation frame
(Blender armature space 4x4, bones that move) for the corrective-aware cloth sim (bl_corrective_bake.py)."""
import os, sys
import bpy
import numpy as np
from mathutils import Quaternion
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import rt_read

A = sys.argv[sys.argv.index("--") + 1:]
p_off, p_on = A[0], A[1]
def opt(k, d): return A[A.index(k) + 1] if k in A else d
FR = [int(x) for x in opt("--frames", "200,660,1100").split(",")]
BAKE = opt("--bake", "")
S = np.diag([1.0, -1.0, 1.0, 1.0])


def mats(d, h, k):
    B = d["body"][k]; out = np.zeros((len(B), 4, 4))
    for i, r in enumerate(B):
        R = np.array(Quaternion((r[6], r[3], r[4], r[5])).to_matrix())
        if len(r) >= 10:
            R = R @ np.diag(r[7:10])
        out[i, :3, :3] = R; out[i, :3, 3] = r[:3]; out[i, 3, 3] = 1
    return out


def by_frame(d):
    m = d["meta"]; res = {}
    for k in range(len(m)):
        if m[k, 5] == 3 and m[k, 2] < 1700 and int(m[k, 2]) not in res:      # first job only (first occurrence)
            res[int(m[k, 2])] = k
    return res


hoff, doff = rt_read.load(p_off); hon, don = rt_read.load(p_on)
ub = hoff["body_bones"]; assert ub == hon["body_bones"]
foff, fon = by_frame(doff), by_frame(don)
arm = bpy.data.objects["mh_cellist"]; body = bpy.data.objects["mh_cellist_body"]
bn = [b.name for b in arm.data.bones]; bi = {n: i for i, n in enumerate(bn)}
rest = np.array([np.array(b.matrix_local) for b in arm.data.bones])
gname = [g.name for g in body.vertex_groups]
_L = np.linalg.inv(np.array(arm.matrix_world)) @ np.array(body.matrix_world)       # mesh local -> armature space (cm)
V0 = np.array([v.co[:] for v in body.data.vertices]) @ _L[:3, :3].T + _L[:3, 3]
Wi, Wb, Ww = [], [], []
for v in body.data.vertices:
    for g in v.groups:
        if g.weight > 1e-5 and gname[g.group] in bi:
            Wi.append(v.index); Wb.append(bi[gname[g.group]]); Ww.append(g.weight)
Wi, Wb, Ww = np.array(Wi), np.array(Wb), np.array(Ww)
ue_of = np.array([ub.index(n) if n in ub else -1 for n in bn])


def region(names):
    s = set(); [s.update({n} | {c.name for c in arm.data.bones[n].children_recursive}) for n in names]
    w = np.zeros(len(V0)); m = np.isin(Wb, [bi[n] for n in s]); np.add.at(w, Wi[m], Ww[m]); return w > 0.5
REG = {"hand_l": region(["hand_l"]), "hand_r": region(["hand_r"]),
       "forearm_l": region(["lowerarm_l"]) & ~region(["hand_l"]), "forearm_r": region(["lowerarm_r"]) & ~region(["hand_r"]),
       "upperarm_l": region(["upperarm_l"]) & ~region(["lowerarm_l"]), "upperarm_r": region(["upperarm_r"]) & ~region(["lowerarm_r"]),
       "thighs": region(["thigh_l", "thigh_r"]) & ~region(["calf_l", "calf_r"]), "calves": region(["calf_l", "calf_r"]) & ~region(["foot_l", "foot_r"])}


def skin(f, use_on):
    bpy.context.scene.frame_set(f)
    P = np.array([np.array(pb.matrix) for pb in arm.pose.bones])          # same order as data.bones
    Sk = P @ np.linalg.inv(rest)
    if use_on:
        To, Tn = mats(doff, hoff, foff[f]), mats(don, hon, fon[f])
        D = np.einsum("bij,bjk->bik", Tn, np.linalg.inv(To))
        Db = np.array([S @ D[u] @ S if u >= 0 else np.eye(4) for u in ue_of])
        Sk = np.einsum("bij,bjk->bik", Db, Sk)
    Vh = np.c_[V0, np.ones(len(V0))]
    out = np.zeros((len(V0), 3))
    np.add.at(out, Wi, (Ww[:, None] * np.einsum("nij,nj->ni", Sk[Wb][:, :3, :], Vh[Wi])))
    return out


def normals(V):
    me = body.data; F = np.array([p.vertices[:] for p in me.polygons if len(p.vertices) == 3] +
                                 [[p.vertices[0], p.vertices[i], p.vertices[i + 1]] for p in me.polygons if len(p.vertices) > 3 for i in range(1, len(p.vertices) - 1)])
    fn = np.cross(V[F[:, 1]] - V[F[:, 0]], V[F[:, 2]] - V[F[:, 0]]); N = np.zeros_like(V)
    for k in range(3): np.add.at(N, F[:, k], fn)
    return N / (np.linalg.norm(N, axis=1, keepdims=True) + 1e-12)


for f in FR:
    Voff, Von = skin(f, False), skin(f, True)
    dv = Von - Voff; nrm = (dv * normals(Voff)).sum(1)
    row = []
    for k, r in REG.items():
        mag = np.linalg.norm(dv[r], axis=1)
        row.append(f"{k}: |d| p50 {np.median(mag):.2f} p95 {np.percentile(mag, 95):.2f} max {mag.max():.2f}, out p95 {np.percentile(nrm[r], 95):.2f}")
    print("CORR frame", f, "(cm)\n   " + "\n   ".join(row), flush=True)

if BAKE:
    frames = sorted(set(foff) & set(fon))
    moving = None; Ds = []
    for f in frames:
        To, Tn = mats(doff, hoff, foff[f]), mats(don, hon, fon[f])
        D = np.einsum("bij,bjk->bik", Tn, np.linalg.inv(To))
        Ds.append(np.array([S @ D[u] @ S if u >= 0 else np.eye(4) for u in ue_of]))
    Ds = np.array(Ds, np.float32)
    dev = np.abs(Ds - np.eye(4)).max(axis=(0, 2, 3))
    keep = np.where(dev > 1e-3)[0]
    np.savez_compressed(BAKE, frames=np.array(frames), bones=np.array([bn[i] for i in keep]), D=Ds[:, keep])
    print("CORR BAKE", BAKE, len(frames), "frames", len(keep), "bones")

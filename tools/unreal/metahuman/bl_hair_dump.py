"""Dump the geometry the groom generator needs (run once; output T:/unreal/metahuman/hair/tmp/geo.npz).

  blender -b --factory-startup -P bl_hair_dump.py
head_v/head_t/head_mat : B head mesh in world metres (rest pose), triangle material slot index, slot names
head_occl              : star test from the head centre head_c0 (metres of skin in front of the vertex; ears > 0)
head_col               : per head vertex albedo transferred from the scan-like mesh (as bl_compare_views.py)
scan_v/scan_t/scan_col : the scan-like mesh (with the hair lump) aligned onto the B head, per-vertex texture colour
joints                 : head, FACIAL_L_Eye, FACIAL_R_Eye world positions (metres)
"""
import json, os, sys
import bpy
import numpy as np
from mathutils import Vector
from mathutils.bvhtree import BVHTree

W = "T:/unreal/metahuman"
PLAYER = os.environ.get("HAIR_PLAYER", "cellist")
if PLAYER == "cellist":
    HEAD = f"{W}/body/cellist_B_mh_head.fbx"
    REF_HEAD = f"{W}/body/cellist_mh_head.fbx"
    GLB = f"{W}/head/meshy_a/model.glb"
    XFORM = f"{W}/head/a_xform.json"
    OUT = f"{W}/hair/tmp/geo.npz"
else:   # the other players: grow on the assembled (built) face the groom will be bound to; the source model is aligned by the head fit's xform
    HEAD = os.environ.get("HAIR_HEAD", f"{W}/body/{PLAYER}_built_face.fbx")
    REF_HEAD = f"{W}/body/{PLAYER}_mh_head.fbx"
    GLB = os.environ.get("HAIR_GLB", f"T:/dt-work/chars/{PLAYER}/character.glb")
    XFORM = f"{W}/head/{PLAYER}_a_xform.json"
    OUT = f"{W}/hair/{PLAYER}/tmp/geo.npz"
os.makedirs(os.path.dirname(OUT), exist_ok=True)

bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.ops.import_scene.gltf(filepath=GLB)
bpy.context.view_layer.update()
X = np.array(json.load(open(XFORM)))
tv, tris, tuv, off = [], [], [], 0
img = None
for tg in [o for o in bpy.context.scene.objects if o.type == "MESH"]:
    M = X @ np.array(tg.matrix_world)
    me = tg.data
    me.calc_loop_triangles()
    co = np.array([v.co for v in me.vertices]) @ M[:3, :3].T + M[:3, 3]
    uvl = np.array([d.uv[:] for d in me.uv_layers.active.data])
    for m in me.materials:
        for n in m.node_tree.nodes:
            if n.type == "TEX_IMAGE" and n.image and (img is None or "color" in n.image.name.lower() or "base" in n.image.name.lower()):
                img = n.image
    for t in me.loop_triangles:
        tris.append([v + off for v in t.vertices]); tuv.append([uvl[l] for l in t.loops])
    tv.append(co); off += len(co)
tv = np.concatenate(tv); tris = np.array(tris); tuv = np.array(tuv)
w, h = img.size
PX = np.array(img.pixels[:], dtype=np.float32).reshape(h, w, 4)
def samp(u):
    return PX[min(h - 1, max(0, int(u[1] % 1.0 * h))), min(w - 1, max(0, int(u[0] % 1.0 * w)))][:3]

def load_head(f):
    b4 = set(bpy.data.objects)
    bpy.ops.import_scene.fbx(filepath=f, automatic_bone_orientation=False)
    bpy.context.view_layer.update()
    new = [o for o in bpy.data.objects if o not in b4]
    arm = next(o for o in new if o.type == "ARMATURE")
    J = {n: np.array(arm.matrix_world @ arm.data.bones[n].head_local) for n in ("head", "FACIAL_L_Eye", "FACIAL_R_Eye")}
    return new, arm, J

new, arm, Jref = load_head(REF_HEAD)
for o in new:
    bpy.data.objects.remove(o)
new, arm, J = load_head(HEAD)
shift = (J["FACIAL_L_Eye"] + J["FACIAL_R_Eye"]) / 2 - (Jref["FACIAL_L_Eye"] + Jref["FACIAL_R_Eye"]) / 2
tv = tv + shift
print("scan shift", shift, "scan bbox", tv.min(0), tv.max(0))
if PLAYER != "cellist":       # full-body source model: keep the head and neck only
    eyez = ((J["FACIAL_L_Eye"] + J["FACIAL_R_Eye"]) / 2)[2]
    keep = (tv[tris][:, :, 2] > eyez - 0.20).all(1)
    tris, tuv = tris[keep], tuv[keep]
    print("head crop: triangles kept", int(keep.sum()))
    # tmp/scan_fix.npy (4x4, optional): rigid ICP of the source's face onto the head (scratch icp.py, hair_quiff.py --stage icp); the head
    # fit's xform does not land the full-body model on the built face (4-5 cm off for violin_right)
    _fx = os.path.join(os.path.dirname(OUT), "scan_fix.npy")
    if os.path.exists(_fx):
        FX = np.load(_fx); tv = tv @ FX[:3, :3].T + FX[:3, 3]
        print("scan_fix applied")
    else:
        FX = np.eye(4)
    _sh = np.eye(4); _sh[:3, 3] = shift
    np.save(os.path.join(os.path.dirname(OUT), "source_xform.npy"), FX @ _sh @ X)    # source glb object space -> head space (QA renders)
scan_col = np.zeros((len(tv), 3), np.float32); cnt = np.zeros(len(tv))
for t, uv in zip(tris, tuv):
    for k in range(3):
        scan_col[t[k]] += samp(uv[k]); cnt[t[k]] += 1
scan_col /= np.maximum(cnt, 1)[:, None]

head = max((o for o in new if o.type == "MESH"), key=lambda o: len(o.data.vertices))
HM = np.array(head.matrix_world)
e = head.evaluated_get(bpy.context.evaluated_depsgraph_get())
me = e.to_mesh(); me.calc_loop_triangles()
hv = np.array([v.co for v in me.vertices]) @ HM[:3, :3].T + HM[:3, 3]
ht = np.array([t.vertices[:] for t in me.loop_triangles])
hm = np.array([t.material_index for t in me.loop_triangles])
names = [m.name if m else "" for m in head.data.materials]
print("head", head.name, len(hv), "verts", len(ht), "tris", "bbox", hv.min(0), hv.max(0))
print("slots", names, "tri counts", np.bincount(hm))
print("joints", {k: np.round(v, 4).tolist() for k, v in J.items()})
bvh = BVHTree.FromPolygons([Vector(v) for v in tv], [tuple(t) for t in tris])
col = np.zeros((len(hv), 3), np.float32); dist = np.zeros(len(hv), np.float32)
for i, p in enumerate(hv):
    loc, nrm, idx, d = bvh.find_nearest(Vector(p))
    t = tris[idx]; A, B, C = tv[t[0]], tv[t[1]], tv[t[2]]
    v0, v1, v2 = B - A, C - A, np.array(loc) - A
    d00, d01, d11, d20, d21 = v0 @ v0, v0 @ v1, v1 @ v1, v2 @ v0, v2 @ v1
    den = d00 * d11 - d01 * d01 + 1e-20
    bv = (d11 * d20 - d01 * d21) / den; bw = (d00 * d21 - d01 * d20) / den
    col[i] = samp(tuv[idx][0] * (1 - bv - bw) + tuv[idx][1] * bv + tuv[idx][2] * bw)
    dist[i] = d
# star test from the head centre: a skin vertex hidden behind another skin surface (ear flap, nostril...) is not scalp
eye = (J["FACIAL_L_Eye"] + J["FACIAL_R_Eye"]) / 2
C0 = Vector((eye[0], eye[1] + 0.09, eye[2] + 0.02))
skin_t = ht[hm == 0]
bvh2 = BVHTree.FromPolygons([Vector(v) for v in hv], [tuple(int(i) for i in t) for t in skin_t])
occl = np.zeros(len(hv), np.float32)
for i in np.unique(skin_t):
    d = Vector(hv[i]) - C0; L = d.length
    hit = bvh2.ray_cast(C0, d / L, L + 0.01)
    occl[i] = (L - hit[3]) if hit[0] is not None else 0.0      # metres of surface in front of this vertex (0 = first hit)
print("occluded skin verts (> 3 mm):", int((occl > 0.003).sum()))
extra = {}
if PLAYER != "cellist":
    # hair shell of the source model: per skin vertex, distance along the outward normal to the OUTER surface of the source mesh
    # (ray from 25 cm out towards the vertex, first hit), and the source colour there (the hair's colour over the scalp)
    me.calc_normals_split() if hasattr(me, "calc_normals_split") else None
    vn = np.array([v.normal for v in me.vertices]) @ np.linalg.inv(HM[:3, :3])
    vn /= np.linalg.norm(vn, axis=1, keepdims=True) + 1e-12
    cc = np.array(C0)
    if (np.sum((hv - cc) * vn, 1) < 0).mean() > 0.5:
        vn = -vn
    shell = np.full(len(hv), np.nan, np.float32); shell_col = np.zeros((len(hv), 3), np.float32)
    for i in np.unique(skin_t):
        o = Vector(hv[i] + vn[i] * 0.25)
        loc, nrm, idx, d = bvh.ray_cast(o, Vector(-vn[i]), 0.40)
        if loc is None:
            continue
        shell[i] = 0.25 - d
        t = tris[idx]; A, B, Cc = tv[t[0]], tv[t[1]], tv[t[2]]
        v0, v1, v2 = B - A, Cc - A, np.array(loc) - A
        d00, d01, d11, d20, d21 = v0 @ v0, v0 @ v1, v1 @ v1, v2 @ v0, v2 @ v1
        den = d00 * d11 - d01 * d01 + 1e-20
        bv = (d11 * d20 - d01 * d21) / den; bw = (d00 * d21 - d01 * d20) / den
        shell_col[i] = samp(tuv[idx][0] * (1 - bv - bw) + tuv[idx][1] * bv + tuv[idx][2] * bw)
    extra = dict(head_vn=vn.astype(np.float32), head_shell=shell, head_shell_col=shell_col)
    print("shell (m) pcts", np.nanpercentile(shell, [5, 50, 95]))
np.savez_compressed(OUT, **extra, head_occl=occl, head_c0=np.array(C0), head_v=hv, head_t=ht, head_mat=hm, head_slots=np.array(names), head_col=col, head_scan_dist=dist,
                    scan_v=tv, scan_t=tris, scan_col=scan_col,
                    j_head=J["head"], j_leye=J["FACIAL_L_Eye"], j_reye=J["FACIAL_R_Eye"])
print("wrote", OUT)

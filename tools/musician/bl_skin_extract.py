"""Collision skin of a MetaHuman character for the musician engine: the body and head surfaces as voxel-thinned point sets,
each point carried rigidly by its dominant bone (in that bone's REST frame), with outward normals. Used by the motion layer
for instrument holds and clearances (cello neck / pegbox past the head, cello body between the knees and against the chest,
violin on the collarbone under the jaw, bows and arms clear of the body). The hands have their own exact skin in the rig file.

  blender -b -P tools/musician/bl_skin_extract.py -- <character> --body <mh_body.fbx> [--head <mh_head.fbx>]
          [--out tools/musician/rigs/<character>_skin.json] [--voxel 0.008] [--voxel-head 0.005]

Frame: the rig frame of tools/musician/bl_rig_extract.py (FBX armature space in metres; +x the character's left, -y forward).
Output: { character, bones: { <bone>: { pts: [[x,y,z]...], nrm: [[x,y,z]...] } } } with points in the bone's rest frame
(q = R_rest^T (p - p_rest)), plus `head_check` (the head FBX's head bone vs the body FBX's, should be 0).
"""
import json, os, sys
import bpy
import numpy as np

own = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
CHAR = own[0]
def opt(name, default=None):
    return own[own.index(name) + 1] if name in own else default
BODY = opt("--body")
HEAD = opt("--head", BODY.replace("_mh_body.fbx", "_mh_head.fbx") if BODY else None)
OUT = opt("--out", os.path.join(os.path.dirname(os.path.abspath(__file__)), "rigs", f"{CHAR}_skin.json"))
VOX = float(opt("--voxel", "0.008")); VOXH = float(opt("--voxel-head", "0.005"))
U = 0.01

bpy.ops.wm.read_factory_settings(use_empty=True)

def load(fbx):
    before = set(bpy.data.objects)
    bpy.ops.import_scene.fbx(filepath=fbx, automatic_bone_orientation=False, ignore_leaf_bones=False)
    new = [o for o in bpy.data.objects if o not in before]
    arm = next(o for o in new if o.type == "ARMATURE")
    meshes = [o for o in new if o.type == "MESH"]
    return arm, meshes

def skin_points(arm, me, vox, keep=None):
    """voxel-thinned (centroid of each voxel) points in the armature space (m) with normals and dominant bone"""
    Mm = np.linalg.inv(np.array(arm.matrix_world)) @ np.array(me.matrix_world)
    bones = {b.name for b in arm.data.bones}
    vg = {g.index: g.name for g in me.vertex_groups}
    co = np.array([v.co[:] for v in me.data.vertices]); co = (co @ Mm[:3, :3].T + Mm[:3, 3]) * U
    nm = np.array([v.normal[:] for v in me.data.vertices]); nm = nm @ Mm[:3, :3].T
    nm /= np.linalg.norm(nm, axis=1, keepdims=True) + 1e-12
    dom = []
    for v in me.data.vertices:
        best, bw = None, 0.0
        for g in v.groups:
            n = vg.get(g.group)
            if n in bones and g.weight > bw: best, bw = n, g.weight
        dom.append(best)
    cells = {}
    for i, b in enumerate(dom):
        if b is None or (keep and not keep(b)): continue
        k = (b,) + tuple(np.floor(co[i] / vox).astype(int))
        cells.setdefault(k, []).append(i)
    out = {}
    for k, ids in cells.items():
        p = co[ids].mean(0); n = nm[ids].sum(0); n /= np.linalg.norm(n) + 1e-12
        out.setdefault(k[0], []).append((p, n))
    return out

def rest(arm):
    return {b.name: (np.array(b.matrix_local)[:3, 3] * U, np.array(b.matrix_local)[:3, :3]) for b in arm.data.bones}

armB, meshB = load(BODY)
body = max(meshB, key=lambda o: len(o.data.vertices))
R = rest(armB)
# hands are in the rig file (exact skin); skip hand / finger bones here
HANDISH = ("hand_", "thumb_", "index_", "middle_", "ring_", "pinky_")
pts = skin_points(armB, body, VOX, keep=lambda b: not b.startswith(HANDISH))
head_check = None
if HEAD and os.path.exists(HEAD):
    armH, meshH = load(HEAD)
    RH = rest(armH)
    head_check = float(np.linalg.norm(RH["head"][0] - R["head"][0])) if "head" in RH else None
    face = max(meshH, key=lambda o: len(o.data.vertices))
    hp = skin_points(armH, face, VOXH, keep=lambda b: True)
    # the head mesh is skinned to many facial joints: carry every point by the nearest body-skeleton ancestor in the body rig
    parent = {b.name: (b.parent.name if b.parent else None) for b in armH.data.bones}
    def body_bone(n):
        while n and n not in R: n = parent.get(n)
        return n
    # The head mesh's collar overlaps the body only partly: the MetaHuman body mesh ends low at the neck, so the neck's sides,
    # the top of the trapezius and the collarbones exist ONLY in the head mesh. Keep head points carried by spine / clavicle
    # bones where the body has no surface within 12 mm (round 2 dropped them all: the violin's collarbone landmark then fell
    # 8 cm low onto the chest).
    bodyP = np.array([q for lst in pts.values() for q, _ in lst])
    cellB = {}
    for i, q in enumerate(bodyP): cellB.setdefault(tuple(np.floor(q / 0.012).astype(int)), []).append(i)
    def body_near(q, r=0.012):
        c = np.floor(q / 0.012).astype(int)
        for a in (-1, 0, 1):
            for b2 in (-1, 0, 1):
                for e in (-1, 0, 1):
                    for i in cellB.get((c[0] + a, c[1] + b2, c[2] + e), ()):
                        if np.linalg.norm(bodyP[i] - q) < r: return True
        return False
    kept = 0
    for b, lst in hp.items():
        bb = body_bone(b) or "head"
        if bb.startswith(("spine_", "clavicle")):
            lst = [(q, n) for q, n in lst if not body_near(q)]
            kept += len(lst)
        pts.setdefault(bb, []).extend(lst)
    print("SKIN head-mesh collar points kept (no body surface within 12 mm):", kept)
res = {"character": CHAR, "body_fbx": BODY, "head_fbx": HEAD, "voxel": VOX, "voxel_head": VOXH, "head_check_m": head_check, "bones": {}}
total = 0
for b, lst in sorted(pts.items()):
    p0, R0 = R[b]
    P = np.array([q for q, _ in lst]); Nn = np.array([n for _, n in lst])
    loc = (P - p0) @ R0; nl = Nn @ R0
    res["bones"][b] = {"pts": np.round(loc, 4).tolist(), "nrm": np.round(nl, 3).tolist()}
    total += len(lst)
json.dump(res, open(OUT, "w"), separators=(",", ":"))
print("SKIN", CHAR, total, "points,", len(res["bones"]), "bones; head check", head_check, "->", OUT)

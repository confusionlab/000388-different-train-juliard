"""Retarget the solved performance from the Meshy / Mixamo rig to the fitted MetaHuman body skeleton. Blender, read-only on the sources.

  blender --background <perf>/blend/<player>_anim.blend --python bl_retarget.py -- <player> [--work T:/unreal/metahuman] [--frames a b] [--qa]
          [--action <name>] [--tag <tag>]
  --action: the source action (default <player>_human, else <player>_play), e.g. cellist_procplay (the procedural engine's bake,
  tools/unreal/blender_procplay_keys.py); --tag: suffix of every output (<player>_body_anim_<tag>.json, _retarget_<tag>.blend, ...)

In : <work>/body/<player>_mh_body.fbx, _mh_head.fbx (ue_body.py), the opened .blend (clip <player>_human), look-dev eye centres (optional).
Out: <work>/anim/<player>_body_anim.json   local bone transforms per frame in Unreal axes (cm, quaternion xyzw) for ue_anim.py
     <work>/anim/<player>_retarget.blend   source rig (scaled to the scene) + MetaHuman body with the baked animation (cloth sim, QA)
     <work>/anim/<player>_retarget_report.json, qa_<frame>.png

Method (everything in the scene's metres: source * SCALE; both characters stand at the origin facing -Y in their rest poses):
  * rotations: for each mapped bone a rest frame (bone direction + a second anatomical axis) is defined on both rigs; the MetaHuman bone
    gets the source bone's world rotation applied to that frame, so segment directions and twists agree although bone axes differ;
  * pelvis: placed so that the midpoint of the hip joints coincides (the seat contact); spine by FK, then bent a little so the EYES land
    where the source's eyes are (cello neck / bow clearances and camera framing depend on the head, not on a joint);
  * hands: fingers get the source finger rotations, then the whole hand is placed by a weighted rigid fit of its joints and fingertips
    to the source's (finger contacts on string and bow survive a different hand skeleton); arms by analytic two-bone IK, pole from the
    source elbow; legs the same to the source ankles (feet stay planted, in the pitch of the heeled shoe).
"""
import json
import math
import os
import sys
import time

import bpy
import numpy as np
from mathutils import Matrix

own = sys.argv[sys.argv.index("--") + 1:]
PLAYER = own[0]
def opt(name, default=None):
    return own[own.index(name) + 1] if name in own else default
WORK = opt("--work", "T:/unreal/metahuman")
MH = opt("--mh", PLAYER)                         # prefix of the exported MetaHuman FBX files, e.g. cellist_C
SCALE = float(opt("--scale", "0.95"))
QA = "--qa" in own
TAG = opt("--tag", "")
SFX = f"_{TAG}" if TAG else ""
os.makedirs(f"{WORK}/anim", exist_ok=True)
T0 = time.time()
def log(*a):
    print(f"[retarget {time.time() - T0:6.1f}s]", *a, flush=True)

# ---------------------------------------------------------------------------------------------------------------- scene
src = next(o for o in bpy.data.objects if o.type == "ARMATURE")
act = bpy.data.actions[opt("--action")] if opt("--action") else (bpy.data.actions.get(PLAYER + "_human") or bpy.data.actions.get(PLAYER + "_play"))
ad = src.animation_data or src.animation_data_create()
ad.action = act
if hasattr(ad, "action_slot") and act.slots:
    ad.action_slot = act.slots[0]
F0, F1 = (int(own[own.index("--frames") + 1]), int(own[own.index("--frames") + 2])) if "--frames" in own else (int(act.frame_range[0]), int(act.frame_range[1]))
log("source", src.name, "action", act.name, "frames", F0, F1)

before = set(bpy.data.objects)
bpy.ops.import_scene.fbx(filepath=f"{WORK}/body/{MH}_mh_body.fbx", automatic_bone_orientation=False, ignore_leaf_bones=False)
new = [o for o in bpy.data.objects if o not in before]
mh = next(o for o in new if o.type == "ARMATURE")
mh.name = "mh_" + PLAYER
mh_mesh = max((o for o in new if o.type == "MESH"), key=lambda o: len(o.data.vertices))
for o in new:
    if o.type == "MESH" and o is not mh_mesh:
        bpy.data.objects.remove(o)
mh_mesh.name = "mh_" + PLAYER + "_body"
MW = np.array(mh.matrix_world)
log("MetaHuman armature world matrix", np.round(MW, 4).tolist())

# eyes of the MetaHuman from the head FBX (rest pose, same space as the body)
before = set(bpy.data.objects)
bpy.ops.import_scene.fbx(filepath=f"{WORK}/body/{MH}_mh_head.fbx", automatic_bone_orientation=False, ignore_leaf_bones=False)
hnew = [o for o in bpy.data.objects if o not in before]
harm = next(o for o in hnew if o.type == "ARMATURE")
HM = np.array(harm.matrix_world)
mh_eyes = [(HM @ np.append(np.array(harm.data.bones[n].head_local), 1))[:3] for n in ("FACIAL_L_Eye", "FACIAL_R_Eye")]
mh_head_in_headfbx = (HM @ np.append(np.array(harm.data.bones["head"].head_local), 1))[:3]
for o in hnew:
    bpy.data.objects.remove(o)

def N(v):
    v = np.asarray(v, float)
    return v / (np.linalg.norm(v) + 1e-12)

def frame(d, s):
    """Right-handed orthonormal frame with x = d, y = s made perpendicular to d."""
    x = N(d)
    y = N(s - x * np.dot(s, x))
    return np.stack([x, y, np.cross(x, y)], axis=1)

def rot_between(a, b):
    """Minimal rotation taking direction a to direction b."""
    a, b = N(a), N(b)
    v = np.cross(a, b)
    c = float(np.dot(a, b))
    if np.linalg.norm(v) < 1e-9:
        return np.eye(3)
    k = np.array([[0, -v[2], v[1]], [v[2], 0, -v[0]], [-v[1], v[0], 0]])
    return np.eye(3) + k + k @ k / (1 + c)

# ---------------------------------------------------------------------------------------------------------------- rest poses
SW = np.array(src.matrix_world)
def src_name(n):
    return n if n in src.data.bones else "mixamorig:" + n
s_rest_R, s_rest_p = {}, {}
for b in src.data.bones:
    m = SW @ np.array(b.matrix_local)
    s_rest_R[b.name] = m[:3, :3] / np.linalg.norm(m[:3, 0])
    s_rest_p[b.name] = m[:3, 3] * SCALE
m_rest_R, m_rest_p, m_parent = {}, {}, {}
order = []
for b in mh.data.bones:                       # parents come first in Blender's bone order
    m = MW @ np.array(b.matrix_local)
    m_rest_R[b.name] = m[:3, :3] / np.linalg.norm(m[:3, 0])
    m_rest_p[b.name] = m[:3, 3].copy()
    m_parent[b.name] = b.parent.name if b.parent else None
    order.append(b.name)
m_off = {n: (m_rest_R[p].T @ (m_rest_p[n] - m_rest_p[p]) if p else m_rest_p[n]) for n, p in m_parent.items()}
m_relR = {n: (m_rest_R[p].T @ m_rest_R[n] if p else m_rest_R[n]) for n, p in m_parent.items()}
sp = lambda n: s_rest_p[src_name(n)]
mp = lambda n: m_rest_p[n]
X, Y, Z = np.eye(3)

# fingertips of the MetaHuman: the farthest skinned vertex along each last phalanx
tips = {}
vg = {g.index: g.name for g in mh_mesh.vertex_groups}
MM = np.array(mh_mesh.matrix_world)
co = np.array([MM[:3, :3] @ np.array(v.co) + MM[:3, 3] for v in mh_mesh.data.vertices])
wmap = {}
for v in mh_mesh.data.vertices:
    for g in v.groups:
        if g.weight > 0.5:
            wmap.setdefault(vg[g.group], []).append(v.index)
FINGERS = ["thumb", "index", "middle", "ring", "pinky"]
for side in "lr":
    for f in FINGERS:
        b3, b2 = f"{f}_03_{side}", f"{f}_02_{side}"
        d = N(mp(b3) - mp(b2))
        idx = wmap.get(b3, [])
        ext = max(float(np.dot(co[i] - mp(b3), d)) for i in idx) if idx else 0.02
        tips[b3] = mp(b3) + d * max(ext - 0.004, 0.01)        # a little inside the pad
log("fingertip lengths (cm)", {k: round(float(np.linalg.norm(v - mp(k))) * 100, 2) for k, v in tips.items() if k.endswith("_l")})

# ---------------------------------------------------------------------------------------------------------------- mapping
PAIRS = {}                                    # mh bone -> (source bone, mh rest frame, source rest frame)
def pair(m, s, md, ms, sd, ss):
    PAIRS[m] = (src_name(s), frame(md, ms), frame(sd, ss))
FWD = -Y
pair("pelvis", "Hips", Z, X, Z, X)
for m, s in (("spine_01", "Spine"), ("spine_02", "Spine"), ("spine_03", "Spine1"), ("spine_04", "Spine2"), ("spine_05", "Spine2"),
             ("neck_01", "Neck"), ("neck_02", "Neck"), ("head", "Head")):
    pair(m, s, Z, X, Z, X)
SIDE = {"l": "Left", "r": "Right"}
MIX_F = {"thumb": "Thumb", "index": "Index", "middle": "Middle", "ring": "Ring", "pinky": "Pinky"}
for sd, S_ in SIDE.items():
    pair(f"clavicle_{sd}", S_ + "Shoulder", mp(f"upperarm_{sd}") - mp(f"clavicle_{sd}"), Z, sp(S_ + "Arm") - sp(S_ + "Shoulder"), Z)
    pair(f"upperarm_{sd}", S_ + "Arm", mp(f"lowerarm_{sd}") - mp(f"upperarm_{sd}"), FWD, sp(S_ + "ForeArm") - sp(S_ + "Arm"), FWD)
    pair(f"lowerarm_{sd}", S_ + "ForeArm", mp(f"hand_{sd}") - mp(f"lowerarm_{sd}"), FWD, sp(S_ + "Hand") - sp(S_ + "ForeArm"), FWD)
    m_across = mp(f"pinky_01_{sd}") - mp(f"index_01_{sd}")
    s_across = sp(S_ + "HandPinky1") - sp(S_ + "HandIndex1")
    pair(f"hand_{sd}", S_ + "Hand", mp(f"middle_01_{sd}") - mp(f"hand_{sd}"), m_across, sp(S_ + "HandMiddle1") - sp(S_ + "Hand"), s_across)
    for f in FINGERS:
        for k in (1, 2, 3):
            mb = f"{f}_0{k}_{sd}"
            m_next = mp(f"{f}_0{k + 1}_{sd}") if k < 3 else tips[mb]
            pair(mb, f"{S_}Hand{MIX_F[f]}{k}", m_next - mp(mb), m_across, sp(f"{S_}Hand{MIX_F[f]}{k + 1}") - sp(f"{S_}Hand{MIX_F[f]}{k}"), s_across)
    pair(f"thigh_{sd}", S_ + "UpLeg", mp(f"calf_{sd}") - mp(f"thigh_{sd}"), FWD, sp(S_ + "Leg") - sp(S_ + "UpLeg"), FWD)
    pair(f"calf_{sd}", S_ + "Leg", mp(f"foot_{sd}") - mp(f"calf_{sd}"), FWD, sp(S_ + "Foot") - sp(S_ + "Leg"), FWD)
    pair(f"foot_{sd}", S_ + "Foot", mp(f"ball_{sd}") - mp(f"foot_{sd}"), X, sp(S_ + "ToeBase") - sp(S_ + "Foot"), X)
    pair(f"ball_{sd}", S_ + "ToeBase", FWD, X, FWD, X)
# A[m]: rotation with  R_mh(t) = D(t) @ A[m] @ R_mh_rest,  D(t) = R_src(t) @ R_src_rest^T
A = {m: fs @ fm.T for m, (s, fm, fs) in PAIRS.items()}
ANIMATED = list(PAIRS)

# eyes: source eye midpoint in the source head's rest frame, MetaHuman eye midpoint in its head's rest frame
eyes_file = opt("--eyes", f"T:/dt-work/lookdev/tex/{PLAYER}_eyes.json")
if os.path.exists(eyes_file):
    e = json.load(open(eyes_file))["eyes"]
    c = np.mean([[q["centre"][0], -q["centre"][2], q["centre"][1]] for q in e], axis=0) * SCALE       # glTF (x, y up, z front) -> Blender
else:
    c = sp("Head") + np.array([0, -0.10, 0.085]) * SCALE
SRC_HEAD = src_name("Head")
eye_src_local = s_rest_R[SRC_HEAD].T @ (c - sp("Head"))
eye_mh_local = m_rest_R["head"].T @ (np.mean(mh_eyes, axis=0) - mh_head_in_headfbx)
log("eye midpoint above the head joint (cm): source", np.round((c - sp("Head")) * 100, 1), "MetaHuman", np.round((np.mean(mh_eyes, axis=0) - mh_head_in_headfbx) * 100, 1))

# ---------------------------------------------------------------------------------------------------------------- source animation
for o in bpy.data.objects:                    # evaluate bones only
    if o.type == "MESH":
        o.hide_viewport = True
sc = bpy.context.scene
SB = [b.name for b in src.data.bones]
nF = F1 - F0 + 1
sR = np.zeros((nF, len(SB), 3, 3))
sP = np.zeros((nF, len(SB), 3))
for i, f in enumerate(range(F0, F1 + 1)):
    sc.frame_set(f)
    for j, n in enumerate(SB):
        m = SW @ np.array(src.pose.bones[n].matrix)
        sR[i, j] = m[:3, :3] / np.linalg.norm(m[:3, 0])
        sP[i, j] = m[:3, 3] * SCALE
SI = {n: j for j, n in enumerate(SB)}
log("source sampled", nF, "frames")

def two_bone(root, target, pole_pt, l1, l2):
    """Positions of the middle joint and the (reach-clamped) end for a two-bone chain; pole_pt = a point on the bend side."""
    d = target - root
    dist = np.linalg.norm(d)
    reach = min(dist, (l1 + l2) * 0.999)
    reach = max(reach, abs(l1 - l2) * 1.001 + 1e-6)
    dn = d / (dist + 1e-12)
    end = root + dn * reach
    a = (l1 * l1 - l2 * l2 + reach * reach) / (2 * reach)
    h = math.sqrt(max(l1 * l1 - a * a, 0.0))
    pv = pole_pt - root
    pv = pv - dn * np.dot(pv, dn)
    if np.linalg.norm(pv) < 1e-6:
        pv = np.cross(dn, X)
    return root + dn * a + N(pv) * h, end, dist - reach

def kabsch(P, Q, w):
    w = w / w.sum()
    pc, qc = (P * w[:, None]).sum(0), (Q * w[:, None]).sum(0)
    H = ((P - pc) * w[:, None]).T @ (Q - qc)
    U, S_, Vt = np.linalg.svd(H)
    d = np.sign(np.linalg.det(Vt.T @ U.T))
    R = Vt.T @ np.diag([1, 1, d]) @ U.T
    return R, qc - R @ pc

# chains
SPINE = ["spine_01", "spine_02", "spine_03", "spine_04", "spine_05", "neck_01", "neck_02", "head"]
hip_c_local = m_rest_R["pelvis"].T @ ((mp("thigh_l") + mp("thigh_r")) / 2 - mp("pelvis"))
children = {}
for n, p in m_parent.items():
    children.setdefault(p, []).append(n)
def descendants(n):
    out = []
    for c_ in children.get(n, []):
        out.append(c_)
        out += descendants(c_)
    return out
HAND_DESC = {sd: descendants(f"hand_{sd}") for sd in "lr"}

WR = np.zeros((nF, len(order), 3, 3))         # world rotations / positions of every MetaHuman bone
WP = np.zeros((nF, len(order), 3))
OI = {n: j for j, n in enumerate(order)}
rep = {"tip_err": [], "reach_short": {"l": [], "r": []}, "leg_short": {"l": [], "r": []}, "eye_err": [], "hand_fit_rms": {"l": [], "r": []}}

HAND_SCALE = {"l": float(opt("--hand-scale", "1.0")), "r": float(opt("--hand-scale", "1.0"))}
TIP_W = {"l": {"thumb": 0.5, "index": 3.0, "middle": 3.0, "ring": 3.0, "pinky": 3.0},      # left: the stopping fingers; right: the bow hold
         "r": {"thumb": 3.0, "index": 3.0, "middle": 3.0, "ring": 3.0, "pinky": 3.0}}
REG_W = float(opt("--hand-reg", "2.0"))
FINGER_IK = float(opt("--finger-ik", "1.0"))
# fingertips of the source skin, rigid to the last phalanx bone
src_body = bpy.data.objects.get(PLAYER + "_body")
src_tip_local = {}
svg = {g.index: g.name for g in src_body.vertex_groups}
sco = np.array([SW[:3, :3] @ np.array(v.co) + SW[:3, 3] for v in src_body.data.vertices]) * SCALE
for S_ in SIDE.values():
    for f in FINGERS:
        names = [src_name(f"{S_}Hand{MIX_F[f]}{k}") for k in (1, 2, 3, 4)]
        idx = [v.index for v in src_body.data.vertices if any(svg[g.group] in names and g.weight > 0.3 for g in v.groups)]
        d = N(s_rest_p[names[3]] - s_rest_p[names[0]])
        pr = (sco[idx] - s_rest_p[names[0]]) @ d
        top = np.array(idx)[pr > pr.max() - 0.006]                       # the pad: the last 6 mm
        tip = sco[top].mean(0)
        src_tip_local[names[2]] = s_rest_R[names[2]].T @ (tip - s_rest_p[names[2]])
log("source fingertip beyond joint 3 (cm)", {k.split("Hand")[-1]: round(float(np.linalg.norm(v)) * 100, 2) for k, v in src_tip_local.items() if "Left" in k})
def solve_frame(i):
    R, P = {}, {}
    D = lambda m: sR[i, SI[PAIRS[m][0]]] @ s_rest_R[PAIRS[m][0]].T
    spos = lambda n: sP[i, SI[src_name(n)]]
    tr = lambda m: D(m) @ A[m] @ m_rest_R[m]
    # pelvis and spine
    R["pelvis"] = tr("pelvis")
    P["pelvis"] = (spos("LeftUpLeg") + spos("RightUpLeg")) / 2 - R["pelvis"] @ hip_c_local
    for b in SPINE:
        R[b] = tr(b)
    def spine_fk():
        for b in SPINE:
            P[b] = P[m_parent[b]] + R[m_parent[b]] @ m_off[b]
    spine_fk()
    # bend the spine so the eyes meet the source's eyes (head orientation is kept)
    eye_t = spos("Head") + sR[i, SI[SRC_HEAD]] @ eye_src_local
    for it in range(4):
        for pivot, gain in (("spine_01", 0.5), ("spine_04", 0.6), ("neck_01", 1.0)):
            eye = P["head"] + R["head"] @ eye_mh_local
            q = rot_between(eye - P[pivot], eye_t - P[pivot])
            ang = math.acos(max(-1.0, min(1.0, (np.trace(q) - 1) / 2)))
            if ang > 1e-6:
                q = Matrix.Rotation(ang * gain, 3, N(np.array([q[2, 1] - q[1, 2], q[0, 2] - q[2, 0], q[1, 0] - q[0, 1]])).tolist())
                q = np.array(q)
                for b in SPINE[SPINE.index(pivot):-1]:
                    R[b] = q @ R[b]
                spine_fk()
    resid = eye_t - (P["head"] + R["head"] @ eye_mh_local)
    rep["eye_err"].append(float(np.linalg.norm(resid)))
    for k, b in enumerate(SPINE):                      # what bending cannot reach: a few millimetres of stretch per spine joint
        P[b] = P[b] + resid * min(1.0, (k + 1) / 6.0)
    for sd, S_ in SIDE.items():
        # clavicle
        cl = f"clavicle_{sd}"
        R[cl] = tr(cl)
        P[cl] = P[m_parent[cl]] + R[m_parent[cl]] @ m_off[cl]
        sh = P[cl] + R[cl] @ m_off[f"upperarm_{sd}"]
        # hand: finger rotations from the source, rigid fit of the hand's points
        hb = f"hand_{sd}"
        Rh0 = tr(hb)
        lr, lp = {hb: Rh0}, {hb: np.zeros(3)}
        for b in HAND_DESC[sd]:
            p = m_parent[b]
            lr[b] = tr(b) if b in PAIRS else lr[p] @ m_relR[b]
            lp[b] = lp[p] + lr[p] @ m_off[b] * HAND_SCALE[sd]
        # MetaHuman fingertips (hand space) against the source MESH fingertips: the Mixamo finger joints are not anatomical
        # (they span 4.8 cm of a 7.8 cm finger), the skin is what touches string and bow
        tipsP, tipsQ, tw = [], [], []
        for f in FINGERS:
            b3 = f"{f}_03_{sd}"
            tipsP.append(lp[b3] + lr[b3] @ (m_rest_R[b3].T @ (tips[b3] - mp(b3))) * HAND_SCALE[sd])
            sb = src_name(f"{S_}Hand{MIX_F[f]}3")
            tipsQ.append(sP[i, SI[sb]] + sR[i, SI[sb]] @ src_tip_local[sb])
            tw.append(TIP_W[sd][f])
        tipsP, tipsQ, tw = np.array(tipsP), np.array(tipsQ), np.array(tw)
        t0 = ((tipsQ - tipsP) * tw[:, None]).sum(0) / tw.sum()          # orientation from the hand bone, position from the tips
        d_ax = Rh0 @ (m_rest_R[hb].T @ N(mp(f"middle_01_{sd}") - mp(hb))); a_ax = Rh0 @ (m_rest_R[hb].T @ N(mp(f"pinky_01_{sd}") - mp(f"index_01_{sd}")))
        regP = np.array([0.08 * d_ax, 0.04 * d_ax + 0.04 * a_ax, 0.04 * d_ax - 0.04 * a_ax])
        Pm = np.concatenate([tipsP, regP]); Qs = np.concatenate([tipsQ, regP + t0]); w = np.concatenate([tw, np.full(3, REG_W)])
        K, t = kabsch(Pm, Qs, w)
        fit = (K @ tipsP.T).T + t
        rep["hand_fit_rms"][sd].append(float(np.sqrt((tw * ((fit - tipsQ) ** 2).sum(1)).sum() / tw.sum())))
        if sd == "l":
            rep["tip_err"].append([float(np.linalg.norm(fit[j] - tipsQ[j])) for j in range(5)])
        else:
            rep.setdefault("tip_err_r", []).append([float(np.linalg.norm(fit[j] - tipsQ[j])) for j in range(5)])
        # arm IK to the fitted wrist
        l1 = np.linalg.norm(m_off[f"lowerarm_{sd}"]); l2 = np.linalg.norm(m_off[hb])
        elbow, wrist, short = two_bone(sh, t, spos(S_ + "ForeArm"), l1, l2)
        rep["reach_short"][sd].append(float(short))
        ua, la = f"upperarm_{sd}", f"lowerarm_{sd}"
        R0 = tr(ua); R[ua] = rot_between(R0 @ N(m_off[la]), elbow - sh) @ R0; P[ua] = sh
        R0 = tr(la); R[la] = rot_between(R0 @ N(m_off[hb]), wrist - elbow) @ R0; P[la] = elbow
        R[hb] = K @ Rh0; P[hb] = wrist
        # finger IK: every finger is curled / swung at its knuckle until its pad is on the source's pad
        ik = {}
        across = R[hb] @ (m_rest_R[hb].T @ N(mp(f"pinky_01_{sd}") - mp(f"index_01_{sd}")))
        for j, f in enumerate(FINGERS):
            b1, b2, b3 = (f"{f}_0{k}_{sd}" for k in (1, 2, 3))
            R1, R2, R3 = K @ lr[b1], K @ lr[b2], K @ lr[b3]
            p1 = wrist + K @ lp[b1]
            o2, o3 = m_off[b2] * HAND_SCALE[sd], m_off[b3] * HAND_SCALE[sd]
            ot = (m_rest_R[b3].T @ (tips[b3] - mp(b3))) * HAND_SCALE[sd]
            def chain(a):
                ax2 = N(across - (R1 @ N(o2)) * np.dot(across, R1 @ N(o2)))
                Q2 = np.array(Matrix.Rotation(a, 3, ax2.tolist()))
                R2a = Q2 @ R2
                d3 = R2a @ N(o3)
                ax3 = N(across - d3 * np.dot(across, d3))
                R3a = np.array(Matrix.Rotation(0.7 * a, 3, ax3.tolist())) @ Q2 @ R3
                p2 = p1 + R1 @ o2; p3 = p2 + R2a @ o3
                return R2a, R3a, p3 + R3a @ ot
            target = tipsQ[j]
            want = np.linalg.norm(target - p1)
            cand = np.linspace(-1.0, 1.0, 21)
            dist = np.array([np.linalg.norm(chain(a)[2] - p1) for a in cand])
            k0 = int(np.argmin(np.abs(dist - want)))
            lo, hi = cand[max(k0 - 1, 0)], cand[min(k0 + 1, 20)]
            for _ in range(12):                                  # refine around the best sample
                mid = (lo + hi) / 2
                dl, dm = np.linalg.norm(chain(lo)[2] - p1) - want, np.linalg.norm(chain(mid)[2] - p1) - want
                if dl * dm <= 0:
                    hi = mid
                else:
                    lo = mid
            a = (lo + hi) / 2 if abs(np.linalg.norm(chain((lo + hi) / 2)[2] - p1) - want) < abs(dist[k0] - want) else cand[k0]
            a *= FINGER_IK
            R2a, R3a, tip = chain(a)
            Sw = rot_between(tip - p1, target - p1)
            ang = math.acos(max(-1.0, min(1.0, (np.trace(Sw) - 1) / 2)))
            lim = math.radians(75 if f == "thumb" else 40) * FINGER_IK
            if ang > 1e-6:
                axis = N(np.array([Sw[2, 1] - Sw[1, 2], Sw[0, 2] - Sw[2, 0], Sw[1, 0] - Sw[0, 1]]))
                Sw = np.array(Matrix.Rotation(min(ang, lim) if FINGER_IK >= 1 else ang * FINGER_IK, 3, axis.tolist()))
            ik[b1], ik[b2], ik[b3] = Sw @ R1, Sw @ R2a, Sw @ R3a
            tip_after = p1 + Sw @ (tip - p1)
            (rep["tip_err"] if sd == "l" else rep["tip_err_r"])[-1][j] = float(np.linalg.norm(tip_after - target))
            rep["curl"][sd].append(float(a))
        for b in HAND_DESC[sd]:
            p = m_parent[b]
            R[b] = ik[b] if b in ik else (K @ lr[b] if b in PAIRS and b[:-2].endswith("_01") else R[p] @ m_relR[b])
            P[b] = P[p] + R[p] @ m_off[b] * HAND_SCALE[sd]
        # leg IK to the source ankle
        th, ca, fo, ba = f"thigh_{sd}", f"calf_{sd}", f"foot_{sd}", f"ball_{sd}"
        hip = P["pelvis"] + R["pelvis"] @ m_off[th]
        l1 = np.linalg.norm(m_off[ca]); l2 = np.linalg.norm(m_off[fo])
        knee, ankle, short = two_bone(hip, spos(S_ + "Foot"), spos(S_ + "Leg"), l1, l2)
        rep["leg_short"][sd].append(float(short))
        R0 = tr(th); R[th] = rot_between(R0 @ N(m_off[ca]), knee - hip) @ R0; P[th] = hip
        R0 = tr(ca); R[ca] = rot_between(R0 @ N(m_off[fo]), ankle - knee) @ R0; P[ca] = knee
        R[fo] = tr(fo); P[fo] = ankle
        R[ba] = tr(ba); P[ba] = ankle + R[fo] @ m_off[ba]
    # everything else follows its parent rigidly
    for n in order:
        if n not in R:
            p = m_parent[n]
            if p is None:
                R[n], P[n] = m_rest_R[n], m_rest_p[n]
            else:
                R[n] = R[p] @ m_relR[n]; P[n] = P[p] + R[p] @ m_off[n]
        WR[i, OI[n]] = R[n]; WP[i, OI[n]] = P[n]

rep = {"tip_err": [], "tip_err_r": [], "curl": {"l": [], "r": []}, "reach_short": {"l": [], "r": []}, "leg_short": {"l": [], "r": []}, "eye_err": [], "hand_fit_rms": {"l": [], "r": []}}
for i in range(nF):
    solve_frame(i)
    if i % 300 == 0:
        log("frame", F0 + i)

# ---------------------------------------------------------------------------------------------------------------- report
r = {"frames": [F0, F1], "scale": SCALE, "hand_scale": HAND_SCALE}
te = np.array(rep["tip_err"]) * 1000
tr_ = np.array(rep["tip_err_r"]) * 1000
r["right_fingertip_err_mm"] = {f: {"mean": round(float(tr_[:, j].mean()), 2), "max": round(float(tr_[:, j].max()), 2)} for j, f in enumerate(FINGERS)}
r["finger_curl_added_deg"] = {sd: {"mean": round(float(np.degrees(np.mean(v))), 1), "min": round(float(np.degrees(np.min(v))), 1), "max": round(float(np.degrees(np.max(v))), 1)} for sd, v in rep["curl"].items()}
r["left_fingertip_err_mm"] = {f: {"mean": round(float(te[:, j].mean()), 2), "p95": round(float(np.percentile(te[:, j], 95)), 2), "max": round(float(te[:, j].max()), 2)} for j, f in enumerate(FINGERS)}
for k in ("reach_short", "leg_short", "hand_fit_rms"):
    r[k + "_mm"] = {sd: {"mean": round(float(np.mean(v)) * 1000, 2), "max": round(float(np.max(v)) * 1000, 2), "frames_over_1mm": int((np.array(v) > 0.001).sum())} for sd, v in rep[k].items()}
r["eye_err_mm"] = {"mean": round(float(np.mean(rep["eye_err"])) * 1000, 2), "max": round(float(np.max(rep["eye_err"])) * 1000, 2)}
for a_, b_, n_ in (("LeftForeArm", "lowerarm_l", "elbow_l"), ("RightForeArm", "lowerarm_r", "elbow_r"), ("LeftLeg", "calf_l", "knee_l"), ("RightLeg", "calf_r", "knee_r"),
                   ("LeftArm", "upperarm_l", "shoulder_l"), ("RightArm", "upperarm_r", "shoulder_r"), ("Head", "head", "head_joint")):
    d = np.linalg.norm(WP[:, OI[b_]] - sP[:, SI[src_name(a_)]], axis=1) * 100
    r[n_ + "_offset_cm"] = {"mean": round(float(d.mean()), 2), "max": round(float(d.max()), 2)}
json.dump(r, open(f"{WORK}/anim/{PLAYER}_retarget_report{SFX}.json", "w"), indent=1)
log("REPORT", json.dumps(r))

# ---------------------------------------------------------------------------------------------------------------- Unreal JSON
# armature space of the imported FBX = Unreal component space with y mirrored; lengths to cm
MWi = np.linalg.inv(MW)
unit = 100.0 * np.linalg.norm(MW[:3, 0])                # metres of the Blender world -> cm
Sm = np.diag([1.0, -1.0, 1.0])
def quat(Rm):
    q = Matrix(Rm.tolist()).to_quaternion()
    return [q.x, q.y, q.z, q.w]
Rmw = MW[:3, :3] / np.linalg.norm(MW[:3, 0])
def to_ue(Rw, Pw):
    Ra = Rmw.T @ Rw
    Pa = (MWi[:3, :3] @ Pw + MWi[:3, 3]) * np.linalg.norm(MW[:3, 0]) * 100.0
    return Sm @ Ra @ Sm, Sm @ Pa
KEYED = [n for n in order if n in PAIRS]
HAND_CHILD = set(HAND_DESC["l"]) | set(HAND_DESC["r"])
out = {"fps": 30, "frames": nF, "first_frame": F0, "player": PLAYER, "scale": 1.0, "bones": {}, "bone_scale": {f"hand_{sd}": HAND_SCALE[sd] for sd in "lr"}}
rest_ue = {}
for n in order:
    rest_ue[n] = to_ue(m_rest_R[n], m_rest_p[n])
out["rest"] = {n: {"parent": m_parent[n], "p": [round(float(v), 4) for v in rest_ue[n][1]], "q": [round(float(v), 6) for v in quat(rest_ue[n][0])]} for n in order}
for n in KEYED:
    p = m_parent[n]
    lq, lpz = [], []
    prev = None
    for i in range(nF):
        Ru, Pu = to_ue(WR[i, OI[n]], WP[i, OI[n]])
        if p is None:
            Rl, Pl = Ru, Pu
        else:
            Rp, Pp = to_ue(WR[i, OI[p]], WP[i, OI[p]])
            Rl, Pl = Rp.T @ Ru, Rp.T @ (Pu - Pp)
            if n in HAND_CHILD:
                Pl = Pl / HAND_SCALE[n[-1]]
        q = np.array(quat(Rl))
        if prev is not None and np.dot(q, prev) < 0:
            q = -q
        prev = q
        lq.append([round(float(v), 6) for v in q]); lpz.append([round(float(v), 4) for v in Pl])
    out["bones"][n] = {"q": lq, "p": lpz}
json.dump(out, open(f"{WORK}/anim/{PLAYER}_body_anim{SFX}.json", "w"))
log("wrote", f"{WORK}/anim/{PLAYER}_body_anim{SFX}.json", len(KEYED), "bones")

# ---------------------------------------------------------------------------------------------------------------- Blender bake
src.scale = (SCALE, SCALE, SCALE)             # the source rig in scene size next to the MetaHuman
rest_arm = {b.name: np.array(b.matrix_local) for b in mh.data.bones}
new_act = bpy.data.actions.new(PLAYER + "_mh")
mad = mh.animation_data or mh.animation_data_create()
mad.action = new_act
if hasattr(new_act, "slots"):
    slot = new_act.slots.new(id_type="OBJECT", name=mh.name)
    mad.action_slot = slot
frames = np.arange(F0, F1 + 1, dtype=float)
sclw = np.linalg.norm(MW[:3, 0])
for n in KEYED:
    pb = mh.pose.bones[n]
    pb.rotation_mode = "QUATERNION"
    p = m_parent[n]
    vals_q = np.zeros((nF, 4)); vals_l = np.zeros((nF, 3))
    prev = None
    for i in range(nF):
        Ma = np.eye(4); Ma[:3, :3] = Rmw.T @ WR[i, OI[n]]; Ma[:3, 3] = MWi[:3, :3] @ WP[i, OI[n]] + MWi[:3, 3]
        if p:
            Mp = np.eye(4); Mp[:3, :3] = Rmw.T @ WR[i, OI[p]]; Mp[:3, 3] = MWi[:3, :3] @ WP[i, OI[p]] + MWi[:3, 3]
            basis = np.linalg.inv(np.linalg.inv(rest_arm[p]) @ rest_arm[n]) @ (np.linalg.inv(Mp) @ Ma)
        else:
            basis = np.linalg.inv(rest_arm[n]) @ Ma
        q = Matrix(basis[:3, :3].tolist()).to_quaternion()
        q = np.array([q.w, q.x, q.y, q.z])
        if prev is not None and np.dot(q, prev) < 0:
            q = -q
        prev = q
        vals_q[i] = q; vals_l[i] = basis[:3, 3] / (HAND_SCALE[n[-1]] if n in HAND_CHILD else 1.0)
    for path, vals, cnt in ((f'pose.bones["{n}"].rotation_quaternion', vals_q, 4), (f'pose.bones["{n}"].location', vals_l, 3)):
        for k in range(cnt):
            fc = new_act.fcurve_ensure_for_datablock(mh, path, index=k) if hasattr(new_act, "fcurve_ensure_for_datablock") else new_act.fcurves.new(path, index=k)
            fc.keyframe_points.add(nF)
            fc.keyframe_points.foreach_set("co", np.stack([frames, vals[:, k]], axis=1).ravel())
            fc.update()
for sd in "lr":
    mh.pose.bones[f"hand_{sd}"].scale = (HAND_SCALE[sd],) * 3
sc.frame_start, sc.frame_end = F0, F1
for o in bpy.data.objects:
    if o.type == "MESH":
        o.hide_viewport = False
log("baked to", mh.name)

if QA:
    sc.render.engine = "BLENDER_WORKBENCH"
    sc.display.shading.light = "STUDIO"; sc.display.shading.color_type = "OBJECT"
    sc.render.resolution_x, sc.render.resolution_y = 1400, 1000
    sc.render.film_transparent = False
    body = bpy.data.objects.get(PLAYER + "_body")
    mh_mesh.color = (0.85, 0.65, 0.55, 1)
    cam = bpy.data.objects.new("qa_cam", bpy.data.cameras.new("qa_cam")); sc.collection.objects.link(cam); sc.camera = cam
    cam.data.lens = 35
    views = {"front": ((0.0, -2.2, 0.75), (math.radians(90), 0, 0)), "left": ((1.6, -1.2, 0.95), (math.radians(85), 0, math.radians(53))),
             "right": ((-1.6, -1.2, 0.95), (math.radians(85), 0, math.radians(-53)))}
    for f in [int(x) for x in opt("--qa-frames", "200,761,1300").split(",")]:
        if not F0 <= f <= F1:
            continue
        sc.frame_set(f)
        for vn, (loc, rot) in views.items():
            cam.location, cam.rotation_euler = loc, rot
            for tag, show_src in (("mh", False), ("src", True)):
                if body:
                    body.hide_render = not show_src
                mh_mesh.hide_render = show_src
                sc.render.filepath = f"{WORK}/anim/qa_{PLAYER}_{f:04d}_{vn}_{tag}{SFX}.png"
                bpy.ops.render.render(write_still=True)
    if body:
        body.hide_render = False
    mh_mesh.hide_render = False
bpy.ops.wm.save_as_mainfile(filepath=f"{WORK}/anim/{PLAYER}_retarget{SFX}.blend", copy=True)
log("DONE")

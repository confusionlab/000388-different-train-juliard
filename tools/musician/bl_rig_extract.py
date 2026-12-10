"""Extract a MetaHuman character's skeleton and real hand surface into a rig file for the musician engine (src/musician/motion).
One script for every MetaHuman: the cellist first, the violin / viola players when their bodies are exported.

  blender -b -P tools/musician/bl_rig_extract.py -- <character> --fbx <body.fbx> [--out tools/musician/rigs/<character>.json]

Rig frame (everything in the file): the imported FBX armature space in METRES: +x = the character's left, -y = forward (the
character faces -y), +z up, origin on the floor between the feet. Unreal component space is this frame with y mirrored, in cm:
p_ue = (x, -y, z) * 100, bone rotation R_ue = S R S (S = diag(1, -1, 1)), i.e. quaternion (x, y, z, w) -> (-x, y, -z, w).
Bone rotations are the Blender bone frames (matrix_local), the same convention tools/unreal/metahuman/bl_retarget.py uses.

Contents:
  bones[]      name, parent, rest head position and rest rotation (3x3, columns = bone axes) in the rig frame, for all bones
  hands.l / .r the skin of each hand and wrist (every vertex with weight on hand_* or its descendants): rest position,
               normal, up to 4 (bone index, weight) for linear-blend skinning in JS
  segments     per finger (thumb, index, middle, ring, pinky) and phalanx 1..3: the vertices rigid with that phalanx
               (weight >= 0.85 on the phalanx bone or its bulge / side / palmMid helpers), the pad (palmar surface centre,
               normal, radius across and along), the fingertip and nail direction for phalanx 3; in the phalanx bone's frame
  palm         palm centre and normal, the radial side of the index base (violin neck contact), thenar pad; hand-bone frame
  palmar       the palmar direction of each hand in the rig frame (rest), from the fingers' rest curl
  body         capsules (torso, thighs, calves, upper arms, forearms) and landmarks (sternum, inner knees, collarbone tops,
               seat) for collisions and instrument holds
"""
import json, os, sys, math
import bpy
import numpy as np

own = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
CHAR = own[0] if own else "cellist"
def opt(name, default=None):
    return own[own.index(name) + 1] if name in own else default
FBX = opt("--fbx", f"T:/unreal/metahuman/body/{CHAR}_C_mh_body.fbx")
OUT = opt("--out", os.path.join(os.path.dirname(os.path.abspath(__file__)), "rigs", f"{CHAR}.json"))

bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.ops.import_scene.fbx(filepath=FBX, automatic_bone_orientation=False, ignore_leaf_bones=False)
arm = next(o for o in bpy.data.objects if o.type == "ARMATURE")
me = max((o for o in bpy.data.objects if o.type == "MESH"), key=lambda o: len(o.data.vertices))
U = 0.01                                                     # armature units (cm) -> m

def N(v):
    v = np.asarray(v, float); return v / (np.linalg.norm(v) + 1e-12)

bones, BI = [], {}
for b in arm.data.bones:
    m = np.array(b.matrix_local)
    BI[b.name] = len(bones)
    bones.append({"name": b.name, "parent": b.parent.name if b.parent else None,
                  "p": [round(float(x) * U, 6) for x in m[:3, 3]], "R": [[round(float(x), 7) for x in row] for row in m[:3, :3]]})
P = {b["name"]: np.array(b["p"]) for b in bones}
R = {b["name"]: np.array(b["R"]) for b in bones}
children = {}
for b in bones:
    children.setdefault(b["parent"], []).append(b["name"])
def desc(n):
    out = [n]
    for c in children.get(n, []):
        out += desc(c)
    return out

# skin in the armature's space (mesh and armature share the FBX root transform)
Mm = np.linalg.inv(np.array(arm.matrix_world)) @ np.array(me.matrix_world)
vg = {g.index: g.name for g in me.vertex_groups}
me.data.calc_loop_triangles() if hasattr(me.data, "calc_loop_triangles") else None
co = np.array([(Mm[:3, :3] @ np.array(v.co) + Mm[:3, 3]) * U for v in me.data.vertices])
nm = np.array([N(Mm[:3, :3] @ np.array(v.normal)) for v in me.data.vertices])
W = [{vg[g.group]: g.weight for g in v.groups if g.weight > 1e-4 and vg[g.group] in BI} for v in me.data.vertices]

FINGERS = ["thumb", "index", "middle", "ring", "pinky"]
out = {"character": CHAR, "fbx": FBX, "units": "m", "frame": "FBX armature space in metres: +x character's left, -y forward, +z up; UE = (x,-y,z)*100, quat (-x,y,-z,w)",
       "bones": bones, "hands": {}, "segments": {}, "palm": {}, "palmar": {}, "body": {}}

for sd in "lr":
    hand_set = set(desc(f"hand_{sd}"))
    ids = [i for i, w in enumerate(W) if sum(v for k, v in w.items() if k in hand_set) > 0.01]
    local = {v: k for k, v in enumerate(ids)}
    verts = []
    for i in ids:
        w = sorted(W[i].items(), key=lambda kv: -kv[1])[:4]
        s = sum(x for _, x in w)
        verts.append([round(float(x), 5) for x in co[i]] + [round(float(x), 3) for x in nm[i]] + sum([[BI[k], round(x / s, 4)] for k, x in w], []))
    out["hands"][sd] = {"count": len(ids), "layout": "x y z nx ny nz (bone weight) x <= 4", "verts": verts}

    # palmar direction from the rest curl of the four fingers (the PIP knuckle lies dorsal of the MCP -> DIP chord)
    dors = []
    for f in FINGERS[1:]:
        a, b, c = P[f"{f}_01_{sd}"], P[f"{f}_02_{sd}"], P[f"{f}_03_{sd}"]
        ch = N(c - a); off = (b - a) - ch * np.dot(b - a, ch)
        dors.append(off)
    palm_n_curl = -N(np.sum(dors, axis=0))
    pl = N(np.cross(P[f"index_01_{sd}"] - P[f"pinky_01_{sd}"], P[f"middle_01_{sd}"] - P[f"hand_{sd}"]))
    if np.dot(pl, palm_n_curl) < 0:
        pl = -pl
    palmar = N(pl + 0.0 * palm_n_curl)
    out["palmar"][sd] = {"rig": [round(float(x), 5) for x in palmar], "curl_estimate": [round(float(x), 5) for x in palm_n_curl],
                         "angle_between_deg": round(math.degrees(math.acos(max(-1, min(1, float(np.dot(palmar, palm_n_curl)))))), 1)}

    def rigid_ids(bone, extra_ok=("bulge", "side_out", "side_inn", "palmMid")):
        group = {bone} | {c for c in children.get(bone, []) if any(k in c for k in extra_ok)}
        return [local[i] for i in ids if sum(v for k, v in W[i].items() if k in group) >= 0.85], group

    seg_out = {}
    for f in FINGERS:
        for k in (1, 2, 3):
            bn = f"{f}_0{k}_{sd}"
            rid, group = rigid_ids(bn)
            Rb, Pb = R[bn], P[bn]
            nxt = P[f"{f}_0{k + 1}_{sd}"] if k < 3 else None
            pts = co[[ids[j] for j in rid]]; nrm = nm[[ids[j] for j in rid]]
            if k < 3:
                axis = N(nxt - Pb)
            else:
                axis = N(Pb - P[f"{f}_02_{sd}"])
            along = (pts - Pb) @ axis
            length = float(np.linalg.norm(nxt - Pb)) if k < 3 else float(along.max())
            # palmar side of this phalanx: the hand's palmar direction made perpendicular to the axis (the thumb: its own
            # pad faces across the palm, towards the fingers -> use the direction from the thumb to the middle finger's base)
            pd = palmar if f != "thumb" else N(P[f"middle_01_{sd}"] - Pb)
            pd = N(pd - axis * np.dot(pd, axis))
            sel = (nrm @ pd > 0.55) & (along > 0.15 * length) & (along < 0.92 * length)
            sp = pts[sel] if sel.sum() > 5 else pts
            depth = (sp - Pb) @ pd
            top = sp[depth >= np.quantile(depth, 0.7)]
            pad = top.mean(axis=0)
            lat = N(np.cross(axis, pd))
            wid = float(np.ptp((pts[(along > 0.3 * length) & (along < 0.7 * length)] - Pb) @ lat)) if len(pts) else 0.0
            thick = float(np.ptp((pts[(along > 0.3 * length) & (along < 0.7 * length)] - Pb) @ pd)) if len(pts) else 0.0
            toLocal = lambda v: [round(float(x), 6) for x in Rb.T @ v]
            s = {"bone": bn, "verts": rid, "group": sorted(group), "length": round(length, 5),
                 "axis": toLocal(axis), "palmar": toLocal(pd), "pad": toLocal(pad - Pb), "pad_n": toLocal(N(nrm[sel].mean(axis=0)) if sel.sum() > 5 else pd),
                 "width": round(wid, 5), "thickness": round(thick, 5)}
            if k == 3:
                tip = pts[np.argmax(along)]
                s["tip"] = toLocal(tip - Pb)
                s["nail"] = toLocal(-pd)
                # palmar profile of the end phalanx in its sagittal plane: (along, palmar depth) of the outermost skin, 16 bins
                prof = []
                for a0 in np.linspace(0.1, 1.0, 16):
                    m_ = np.abs(along - a0 * length) < length / 16
                    if m_.sum():
                        d_ = (pts[m_] - Pb) @ pd
                        prof.append([round(float(a0 * length), 5), round(float(d_.max()), 5)])
                s["profile"] = prof
            seg_out[f"{f}{k}"] = s
    out["segments"][sd] = seg_out

    # palm: vertices rigid with the hand / metacarpals whose normal is palmar
    pid, _ = rigid_ids(f"hand_{sd}", extra_ok=("metacarpal",))
    hp = co[[ids[j] for j in pid]]; hn = nm[[ids[j] for j in pid]]
    mc = [f"{f}_metacarpal_{sd}" for f in FINGERS[1:]]
    mset = set(mc) | {f"hand_{sd}"} | {f"{f}_metacarpal_slide_{sd}" for f in FINGERS[1:]}
    pid2 = [local[i] for i in ids if sum(v for k, v in W[i].items() if k in mset) >= 0.85]
    hp = co[[ids[j] for j in pid2]]; hn = nm[[ids[j] for j in pid2]]
    sel = hn @ palmar > 0.6
    Rh, Ph = R[f"hand_{sd}"], P[f"hand_{sd}"]
    toH = lambda v: [round(float(x), 6) for x in Rh.T @ v]
    pc = hp[sel]
    dep = (pc - Ph) @ palmar
    palm_c = pc[dep >= np.quantile(dep, 0.6)].mean(axis=0)
    radial = N(P[f"index_01_{sd}"] - P[f"pinky_01_{sd}"])
    ip = co[ids]
    ax = N(P[f"index_02_{sd}"] - P[f"index_01_{sd}"])
    rel = ip - P[f"index_01_{sd}"]
    near = ip[(np.abs(rel @ ax) < 0.01) & (np.linalg.norm(rel - np.outer(rel @ ax, ax), axis=1) < 0.03)]
    rad_pt = near[np.argmax((near - P[f"index_01_{sd}"]) @ radial)]
    out["palm"][sd] = {"centre": toH(palm_c - Ph), "normal": toH(palmar), "radial": toH(radial),
                       "index_base_radial": toH(rad_pt - Ph), "verts": pid2}

# body capsules and landmarks (rest pose, rig frame)
def cap(a, b, bset=None, pct=0.25, shrink=0.0):
    if not bset or True:
        bset = (set(desc(a)) - set(desc(b))) | (set(bset or []) - set(desc(b)))
    pa, pb = P[a], P[b]
    d = pb - pa; L = np.linalg.norm(d); u = d / L
    idx = [i for i, w in enumerate(W) if sum(v for k, v in w.items() if k in bset) > 0.5]
    pts = co[idx]
    t = np.clip((pts - pa) @ u, 0, L)
    r = np.linalg.norm(pts - (pa + np.outer(t, u)), axis=1)
    return {"a": a, "b": b, "radius": round(float(np.quantile(r, pct)), 4), "shrink_b": shrink}
body = {"capsules": {}, "landmarks": {}}
for sd in "lr":
    body["capsules"][f"upperarm_{sd}"] = cap(f"upperarm_{sd}", f"lowerarm_{sd}", {f"upperarm_{sd}", f"upperarm_twist_01_{sd}", f"upperarm_twist_02_{sd}"})
    body["capsules"][f"lowerarm_{sd}"] = cap(f"lowerarm_{sd}", f"hand_{sd}", {f"lowerarm_{sd}", f"lowerarm_twist_01_{sd}", f"lowerarm_twist_02_{sd}"})
    body["capsules"][f"thigh_{sd}"] = cap(f"thigh_{sd}", f"calf_{sd}", {f"thigh_{sd}", f"thigh_twist_01_{sd}", f"thigh_twist_02_{sd}"})
    body["capsules"][f"calf_{sd}"] = cap(f"calf_{sd}", f"foot_{sd}", {f"calf_{sd}", f"calf_twist_01_{sd}", f"calf_twist_02_{sd}"})
body["capsules"]["torso"] = cap("spine_02", "spine_05", {"spine_02", "spine_03", "spine_04", "spine_05"}, pct=0.2)
body["capsules"]["chest"] = cap("spine_04", "neck_01", {"spine_04", "spine_05"}, pct=0.2)
# sternum: the most forward torso vertex near the midline at the height of spine_05
tor = [i for i, w in enumerate(W) if sum(v for k, v in w.items() if k in ("spine_04", "spine_05")) > 0.6]
tp = co[tor]
z5 = P["spine_05"][2]
m_ = (np.abs(tp[:, 0]) < 0.03) & (np.abs(tp[:, 2] - z5) < 0.05)
st = tp[m_][np.argmin(tp[m_][:, 1])]
body["landmarks"]["sternum"] = [round(float(x), 5) for x in st]
for sd, sg in (("l", 1), ("r", -1)):
    th = [i for i, w in enumerate(W) if sum(v for k, v in w.items() if k.startswith(f"thigh") and k.endswith(sd) or k.startswith("calf") and k.endswith(sd)) > 0.5]
    tp = co[th]
    kz = P[f"calf_{sd}"]
    m_ = np.linalg.norm(tp - kz, axis=1) < 0.12
    inner = tp[m_][np.argmin(sg * tp[m_][:, 0])]
    body["landmarks"][f"knee_inner_{sd}"] = [round(float(x), 5) for x in inner]
    cl = [i for i, w in enumerate(W) if w.get(f"clavicle_{sd}", 0) > 0.5]
    cp = co[cl]
    body["landmarks"][f"clavicle_top_{sd}"] = [round(float(x), 5) for x in cp[np.argmax(cp[:, 2])]]
out["body"] = body
os.makedirs(os.path.dirname(OUT), exist_ok=True)
json.dump(out, open(OUT, "w"), separators=(",", ":"))
print("RIG", OUT, os.path.getsize(OUT) // 1024, "KB; hand verts", {s: out["hands"][s]["count"] for s in "lr"}, "palmar", out["palmar"])
for sd in "l":
    for k, s in out["segments"][sd].items():
        print(k, "len", s["length"], "w", s["width"], "t", s["thickness"], "nverts", len(s["verts"]), "pad", s["pad"])
print("body", json.dumps(body))

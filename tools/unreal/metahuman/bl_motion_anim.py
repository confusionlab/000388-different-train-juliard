"""A [motion] engine bake (tools/musician/bake.mjs) as the body animation of the garment pipeline: anim JSON -> Blender action on the
player's MetaHuman rig in a copy of the retarget scene, the instrument and the bow keyed from the bake. Blender, read-only on the inputs.

    set MH_PLAYER=<player>; blender -b T:/unreal/metahuman/anim/<player>_retarget.blend -P bl_motion_anim.py --
        --bake <bake folder> --out <blend> --take <work>/work/take.json [--anim <name>_anim.json] [--body <mh_body.fbx>] [--frames N]

--bake  : T:/unreal/musician/motion/bake/<bake>; the anim JSON is the one whose "player" field is MH_PLAYER (or --anim)
--body  : replace the scene's MetaHuman rig + body by this FBX (e.g. the cellist's longer-armed body cellist_E_mh_body.fbx)
--frames: use only the first N frames (quick tests)
Out: --out (a new .blend; the retarget scene is never saved over) with mh_<p> animated over frames 0..N-1 (30 fps), <p>_instrument /
     <p>_bow = the instrument agent's built meshes (decimated colliders) keyed per frame; --take = {n_anim, fps, bake, anim, ...}, which
     bl_cloth_lib.py reads for the take length (the procplay take is 1700 frames, bakes are longer).
Bones: the bake's <name>_qa.json "blender" block when present (Blender pose-bone bases of every keyed bone incl. the MetaHuman half /
     twist helpers, made by bake.mjs for the same FBX), else the anim JSON's UE local rotations converted to pose bases on this rig
     (translations only for the pelvis, so a body with other bone lengths keeps its own). Checked against the bake's "checks"
     (component-space joint positions the bake expects) -> logged as the max joint error in cm.
"""
import bpy, sys, os, re, json, glob, math
import numpy as np
from mathutils import Matrix, Quaternion
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from bl_cloth_lib import PLAYER, ARM_NAME, BODY_NAME, SRC_ARM_NAME, INSTR_NAME, BOW_NAME, FPS, log, fcurves_of

A = sys.argv[sys.argv.index("--") + 1:]
def opt(k, d=None):
    return A[A.index(k) + 1] if k in A else d
BAKE = opt("--bake"); OUT = opt("--out"); TAKE_F = opt("--take"); BODY = opt("--body")
INSTR_ROOT = "T:/unreal/musician/instrument"
REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

# ---------------------------------------------------------------- bake files
anim_f = opt("--anim")
if anim_f and not os.path.isabs(anim_f): anim_f = os.path.join(BAKE, anim_f)
if not anim_f:
    for f in sorted(glob.glob(os.path.join(BAKE, "*_anim.json"))):
        with open(f) as fh: head = fh.read(400)
        if re.search(r'"player"\s*:\s*"%s"' % PLAYER, head):
            anim_f = f; break
if not anim_f: raise SystemExit("no anim JSON for player %s in %s" % (PLAYER, BAKE))
kind = os.path.basename(anim_f)[:-len("_anim.json")]
AJ = json.load(open(anim_f))
props_f = os.path.join(BAKE, kind + "_props.json"); qa_f = os.path.join(BAKE, kind + "_qa.json")
PJ = json.load(open(props_f)) if os.path.exists(props_f) else None
QJ = json.load(open(qa_f)) if os.path.exists(qa_f) else None
NF = int(AJ["frames"])
if opt("--frames"): NF = min(NF, int(opt("--frames")))
assert int(AJ.get("fps", 30)) == FPS, "bake fps %s != %s" % (AJ.get("fps"), FPS)
log("bake", anim_f, "kind", kind, "frames", NF, "qa", bool(QJ), "props", bool(PJ))

sc = bpy.context.scene

# ---------------------------------------------------------------- optional body swap
if BODY:
    old = [o for o in bpy.data.objects if o.name in (ARM_NAME, BODY_NAME) or (o.parent and o.parent.name == ARM_NAME)]
    before = set(bpy.data.objects)
    bpy.ops.import_scene.fbx(filepath=BODY, automatic_bone_orientation=False, ignore_leaf_bones=False)
    new = [o for o in bpy.data.objects if o not in before]
    for o in old: bpy.data.objects.remove(o)
    arm_n = next(o for o in new if o.type == "ARMATURE")
    body_n = max((o for o in new if o.type == "MESH"), key=lambda o: len(o.data.vertices))
    for o in new:
        if o.type == "MESH" and o is not body_n: bpy.data.objects.remove(o)
    arm_n.name = ARM_NAME; arm_n.data.name = ARM_NAME; body_n.name = BODY_NAME
    log("body swapped ->", BODY, len(body_n.data.vertices), "verts")
mh = bpy.data.objects[ARM_NAME]
MW = np.array(mh.matrix_world)
Sm = np.diag([1.0, -1.0, 1.0]); S4 = np.diag([1.0, -1.0, 1.0, 1.0])
rest = {b.name: np.array(b.matrix_local) for b in mh.data.bones}
parent = {b.name: (b.parent.name if b.parent else None) for b in mh.data.bones}

# ---------------------------------------------------------------- pose bases per frame
bases = {}                       # bone -> (NF, 7) w x y z lx ly lz
if opt("--bones", "qa") == "qa" and QJ and QJ.get("blender") and len(QJ["blender"].get("pelvis", [])) >= NF:
    src_fbx = os.path.basename(QJ.get("fbx", ""))
    for n, vals in QJ["blender"].items():
        if n in rest: bases[n] = np.array(vals[:NF], float)
    log("bases from the qa JSON (%d bones; bake FBX %s)" % (len(bases), src_fbx))
else:
    for n, d in AJ["bones"].items():
        if n not in rest: continue
        q = np.array(d["q"][:NF], float); p = np.array(d["p"][:NF], float)
        p_ = parent[n]
        rel = rest[n] if p_ is None else np.linalg.inv(rest[p_]) @ rest[n]
        reli = np.linalg.inv(rel)
        out = np.zeros((NF, 7)); prev = None
        for i in range(NF):
            Rl = np.array(Quaternion((q[i, 3], q[i, 0], q[i, 1], q[i, 2])).to_matrix())
            L = np.eye(4); L[:3, :3] = Sm @ Rl @ Sm
            L[:3, 3] = Sm @ p[i] if n == "pelvis" or p_ is None else rel[:3, 3]
            B = reli @ L
            qq = Matrix(B[:3, :3].tolist()).to_quaternion(); qq = np.array([qq.w, qq.x, qq.y, qq.z])
            if prev is not None and np.dot(qq, prev) < 0: qq = -qq
            prev = qq; out[i, :4] = qq; out[i, 4:] = B[:3, 3]
        bases[n] = out
    log("bases from the anim JSON (%d bones)" % len(bases))

# ---------------------------------------------------------------- action
for pb in mh.pose.bones:
    pb.rotation_mode = "QUATERNION"; pb.rotation_quaternion = (1, 0, 0, 0); pb.location = (0, 0, 0); pb.scale = (1, 1, 1)
act = bpy.data.actions.new(PLAYER + "_motion_" + kind)
ad = mh.animation_data or mh.animation_data_create()
ad.action = act
if hasattr(act, "slots"):
    ad.action_slot = act.slots.new(id_type="OBJECT", name=mh.name)
frames = np.arange(NF, dtype=float)
def key(owner, act, path, vals):
    for k in range(vals.shape[1]):
        fc = act.fcurve_ensure_for_datablock(owner, path, index=k) if hasattr(act, "fcurve_ensure_for_datablock") else act.fcurves.new(path, index=k)
        fc.keyframe_points.add(len(vals))
        fc.keyframe_points.foreach_set("co", np.stack([frames[:len(vals)], vals[:, k]], axis=1).ravel())
        for kp in fc.keyframe_points: kp.interpolation = "LINEAR"
        fc.update()
for n, v in bases.items():
    key(mh, act, 'pose.bones["%s"].rotation_quaternion' % n, v[:, :4])
    key(mh, act, 'pose.bones["%s"].location' % n, v[:, 4:7])
log("action", act.name, len(bases), "bones x", NF, "frames")

# ---------------------------------------------------------------- instrument + bow
def colmajor(a):
    return np.array(a, float).reshape(4, 4).T
def frames_of(name):
    """per-frame world matrices of the instrument frame (IF) / bow frame (BF), metres, Blender world of the rig"""
    if QJ and QJ.get({"IF": "instrument", "BF": "bowT"}[name]):
        out = []
        for a in QJ[{"IF": "instrument", "BF": "bowT"}[name]][:NF]:
            M = np.eye(4); M[:3, :3] = np.array(a[:9]).reshape(3, 3).T; M[:3, 3] = a[9:12]; out.append(M)
        return out
    key_ = {"IF": ("instrument", "if_to_component"), "BF": ("bow", "bf_to_component")}[name]
    return [MW @ S4 @ colmajor(a) for a in PJ["props"][key_[0]][key_[1]][:NF]]
def spec_file(nm):
    f = os.path.join(REPO, "tools", "musician", "instruments", nm + ".json")
    return json.load(open(f)) if os.path.exists(f) else {}
ikind = (QJ or {}).get("spec", {}).get("kind") or os.path.basename((PJ or {}).get("instrument_spec", kind + ".json"))[:-5]
m2if = colmajor((QJ or {}).get("spec", {}).get("mesh_to_if") or spec_file(ikind)["mesh_to_if"])
m2bf = colmajor((QJ or {}).get("bow", {}).get("mesh_to_bf") or spec_file(ikind + "_bow")["mesh_to_bf"])
def append_mesh(blend, objname):
    with bpy.data.libraries.load(blend) as (src, dst):
        dst.objects = [n for n in src.objects if n == objname]
    o = dst.objects[0]
    me = o.data.copy(); ob = bpy.data.objects.new("tmp_" + objname, me); sc.collection.objects.link(ob)
    nf = len(me.polygons)
    if nf > 40000:                        # a collider + QA prop: decimate the built mesh (strings, purfling ... are not needed)
        m = ob.modifiers.new("dec", "DECIMATE"); m.ratio = 40000.0 / nf
        bpy.context.view_layer.objects.active = ob
        with bpy.context.temp_override(object=ob, active_object=ob):
            bpy.ops.object.modifier_apply(modifier=m.name)
    log("prop mesh", objname, nf, "->", len(ob.data.polygons), "faces")
    return ob
def replace_prop(name, blend, objname, Fr, m2f):
    oldo = bpy.data.objects.get(name)
    coll = oldo.users_collection[0] if oldo else sc.collection
    if oldo: bpy.data.objects.remove(oldo)
    ob = append_mesh(blend, objname); ob.name = name
    if ob.name not in coll.objects:
        for c in ob.users_collection: c.objects.unlink(ob)
        coll.objects.link(ob)
    ob.rotation_mode = "QUATERNION"
    a = bpy.data.actions.new(name + "_motion"); ob.animation_data_create().action = a
    if hasattr(a, "slots"): ob.animation_data.action_slot = a.slots.new(id_type="OBJECT", name=ob.name)
    L = np.zeros((NF, 3)); Q = np.zeros((NF, 4)); prev = None
    for i, M in enumerate(Fr):
        Mo = Matrix((M @ m2f).tolist())
        loc, rot, scl = Mo.decompose()
        q = np.array([rot.w, rot.x, rot.y, rot.z])
        if prev is not None and np.dot(q, prev) < 0: q = -q
        prev = q; L[i] = loc; Q[i] = q
    ob.scale = scl
    key(ob, a, "location", L); key(ob, a, "rotation_quaternion", Q)
    log("prop", name, "keyed", NF, "frames, scale", tuple(round(x, 4) for x in scl))
    return ob
if PJ or QJ:
    K = ikind.capitalize()
    replace_prop(INSTR_NAME, f"{INSTR_ROOT}/{ikind}/{ikind}_built.blend", f"SM_{K}", frames_of("IF"), m2if)
    replace_prop(BOW_NAME, f"{INSTR_ROOT}/{ikind}_bow/{ikind}_bow_built.blend", f"SM_{K}Bow", frames_of("BF"), m2bf)

# the procplay source rig stays in the file (the builders expect it) but is not the motion any more: hide it
src = bpy.data.objects.get(SRC_ARM_NAME)
if src:
    for o in [src] + list(src.children_recursive):
        if o.name in (INSTR_NAME, BOW_NAME): continue
        o.hide_render = True; o.hide_viewport = True
    if src.animation_data: src.animation_data.action = None

# ---------------------------------------------------------------- check against the bake's expected joint positions
MWi = np.linalg.inv(MW)
errs = []
for c in (PJ or {}).get("checks", []):
    f = int(c["frame"])
    if f >= NF: continue
    sc.frame_set(f)
    for n, pu in c["component"].items():
        pb = mh.pose.bones.get(n)
        if not pb: continue
        pa = np.array(pb.head)                         # armature space (cm units of the FBX armature)
        errs.append(float(np.linalg.norm(Sm @ pa - np.array(pu))))
if errs: log("joint check vs the bake: %d joints, max %.3f cm, mean %.3f cm" % (len(errs), max(errs), float(np.mean(errs))))

sc.frame_start = 0; sc.frame_end = NF - 1; sc.render.fps = FPS; sc.render.fps_base = 1.0
sc.frame_set(0)
os.makedirs(os.path.dirname(OUT), exist_ok=True)
bpy.ops.wm.save_as_mainfile(filepath=OUT, copy=True)
if TAKE_F:
    os.makedirs(os.path.dirname(TAKE_F), exist_ok=True)
    json.dump(dict(n_anim=NF, fps=FPS, player=PLAYER, bake=os.path.basename(os.path.normpath(BAKE)), bake_dir=BAKE, anim=anim_f, kind=kind,
                   body=BODY or "", blend=OUT, bones="qa" if (QJ and QJ.get("blender")) else "anim", joint_err_max_cm=max(errs) if errs else None),
              open(TAKE_F, "w"), indent=1)
log("MOTION DONE", OUT, NF, "frames")

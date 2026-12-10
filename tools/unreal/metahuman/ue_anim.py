"""Body animation of the MetaHuman from the retarget (bl_retarget.py): <work>/anim/<player>_body_anim.json -> AnimSequence
/Game/MH/<player>/anim/A_<player>_body on the assembled body skeleton (30 fps keys, one per source frame).   mh.ps1 ue_anim.py -Cmd [-Set MH_ANIM_JSON=<file>]  (MH_ANIM_JSON: another retarget, e.g. anim/cellist_body_anim_procplayE.json)"""
import json, os, sys, traceback
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import unreal
from mh_common import *
try:
    d = json.load(open(os.environ.get("MH_ANIM_JSON") or f"{WORK}/anim/{PLAYER}_body_anim.json"))
    mesh = unreal.load_asset(f"{ROOT}/built/MHC_{PV}/Body/SKM_MHC_{PV}_BodyMesh")
    skel = mesh.skeleton
    dest, name = f"{ROOT}/{PV}/anim", f"A_{PV}_body"
    if EAL.does_asset_exist(f"{dest}/{name}"):
        EAL.delete_asset(f"{dest}/{name}")
    fac = unreal.AnimSequenceFactory()
    fac.set_editor_property("target_skeleton", skel)
    try:
        fac.set_editor_property("preview_skeletal_mesh", mesh)
    except Exception:
        pass
    seq = TOOLS.create_asset(name, dest, unreal.AnimSequence, fac)
    n = d["frames"]
    c = seq.controller
    c.open_bracket(unreal.Text("retarget"), False)
    c.set_frame_rate(unreal.FrameRate(int(d["fps"]), 1), False)
    c.set_number_of_frames(unreal.FrameNumber(n - 1), False)
    scl = d.get("bone_scale", {})
    # the assembled mesh's root bone is not at the origin (the head conform leaves an offset there); the retarget is in component space
    c.add_bone_curve("root", False)
    c.set_bone_track_keys("root", [unreal.Vector(0, 0, 0)] * n, [unreal.Quat(0, 0, 0, 1)] * n, [unreal.Vector(1, 1, 1)] * n, False)
    for bone, tr in d["bones"].items():
        c.add_bone_curve(bone, False)
        s = float(scl.get(bone, 1.0))
        ok = c.set_bone_track_keys(bone, [unreal.Vector(*p) for p in tr["p"]], [unreal.Quat(q[0], q[1], q[2], q[3]) for q in tr["q"]],
                                   [unreal.Vector(s, s, s)] * n, False)
        if not ok:
            log("track failed", bone)
    c.close_bracket(False)
    seq.set_editor_property("interpolation", unreal.AnimInterpolationType.LINEAR)
    # the MetaHuman skeleton retargets bone translations (pelvis: animation-relative, most others: skeleton) against the retarget source's
    # reference pose; with THIS mesh as the source the keyed pelvis position is used as it is (otherwise she sits 11 cm low)
    try:
        seq.set_editor_property("retarget_source_asset", mesh)
    except Exception as e:
        log("retarget_source_asset:", e)
    try:
        seq.set_preview_skeletal_mesh(mesh)
    except Exception:
        pass
    EAL.save_asset(seq.get_path_name(), only_if_is_dirty=False)
    # check: evaluate a frame and compare a few bones with the retarget's own world positions (component space)
    X = unreal.AnimPoseExtensions
    opt = unreal.AnimPoseEvaluationOptions()
    opt.set_editor_property("optional_skeletal_mesh", mesh)
    pose = X.get_anim_pose_at_frame(seq, 200, opt)
    for b in ("pelvis", "head", "hand_l", "hand_r", "index_03_l", "foot_l"):
        t = X.get_bone_pose(pose, b, unreal.AnimPoseSpaces.WORLD)
        log("frame 200", b, [round(v, 2) for v in (t.translation.x, t.translation.y, t.translation.z)])
    log("ANIM OK", seq.get_path_name(), n, "frames", len(d["bones"]), "bones; skeleton", skel.get_path_name())
except Exception:
    log("ANIM FAILED\n" + traceback.format_exc())

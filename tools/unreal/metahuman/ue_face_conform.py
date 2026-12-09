"""Candidate B: MetaHuman 5.8 "From Custom Mesh" conform of the HEAD to a target mesh (head_fit.py prep), headless.

  mh.ps1 ue_face_conform.py -Set "MH_VARIANT=B;MH_TARGET=a"
The body keeps the parametric fit of <player>_body.json. The engine's landmark tracker runs on the target's portrait render; its curves
and the portrait camera go into the solve together with the target geometry. Result: /Game/MH/MHC_<player>_<variant>, exported
head / body FBX in <work>/body.
"""
import json, os, sys, traceback
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import unreal
from mh_common import *

try:
    tgt = json.load(open(f"{WORK}/head/{os.environ.get('MH_TARGET', 'a')}_target.json"))
    ch = character()
    with Editing(ch) as s:
        apply_body(ch, s)
        size, px = unreal.PromotedFrameUtils.get_promoted_frame_as_pixel_array_from_disk(tgt["image"])
        r = s.track_face_landmarks_from_image(px, size.x, size.y)
        if isinstance(r, tuple) and len(r) == 1:
            r = r[0]
        if not r:
            raise RuntimeError("the landmark tracker found no face in " + tgt["image"])
        log("tracked", len(r), "curves on", tgt["image"])
        cp = unreal.ConformTargetParams()
        m = cp.conform_target_mesh
        m.target_parts_type = unreal.TargetPartsType.HEAD_ONLY
        v = tgt["vertices"]
        m.head_vertices = [unreal.Vector3f(p[0], p[1], p[2]) for p in v]
        m.head_vertex_indices = tgt["indices"]
        cp.conform_target_mesh = m
        cp.estimate_body_joints_from_mesh = False
        cp.auto_solve = True
        ss = cp.body_conform_solve_settings
        ss.pipeline_name = os.environ.get("MH_CONFORM_PIPELINE", "head_only")
        cp.body_conform_solve_settings = ss
        vi = unreal.MinimalViewInfo()
        c = tgt["camera"]
        vi.location = unreal.Vector(*c["location"])
        vi.rotation = unreal.Rotator(pitch=c["rotation"]["pitch"], yaw=c["rotation"]["yaw"], roll=c["rotation"]["roll"])
        vi.fov = c["fov"]
        vi.aspect_ratio = float(size.x) / float(size.y)
        vi.projection_mode = unreal.CameraProjectionMode.PERSPECTIVE
        cp.curve_tracking_points = r
        cp.camera_view_info = vi
        cp.image_size = size
        key = unreal.MetaHumanCharacterTargetMeshKey()
        log("target key fields:", [n for n in dir(key) if not n.startswith("_") and "mesh" in n])
        holder = os.environ.get("MH_KEY_MESH")
        if holder:
            key.head_mesh = unreal.load_asset(holder)
        log("conform: head only,", len(v), "vertices ...")
        ok = s.conform_to_target_meshes(ch, key, cp)
        log("conform returned", ok)
        if not ok:
            raise RuntimeError("conform_to_target_meshes failed")
        try:
            s.commit_posed_state_as_a_pose(ch, key)
        except Exception as e:
            log("commit_posed_state_as_a_pose:", str(e)[:200])
        s.commit_face_state(ch)
        # the head-only solve also rescales / moves the body to suit the head: put the seated-proportion body back
        res = apply_body(ch, s)
        log("body after conform:", {k: res[k]["value"] for k in ("Height", "Shoulder Height", "Inseam")})
        export_geometry(ch)
    EAL.save_asset(ch.get_path_name(), only_if_is_dirty=False)
    EAL.save_directory(ROOT, only_if_is_dirty=True, recursive=True)
    log("CONFORM OK", ch.get_name())
except Exception:
    log("CONFORM FAILED\n" + traceback.format_exc())

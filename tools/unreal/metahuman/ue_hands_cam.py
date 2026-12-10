"""Hand close-up cameras for the MetaHuman project (round 3): Cam_HandBow (the bow hand) and Cam_HandNeck (the left hand on the neck).
    mh.ps1 ue_hands_cam.py [-Set "MH_HANDS=T:/unreal/metahuman/r3/hands_targets.json;MH_HAND_LOOKS=Warm"]
MH_HANDS: {frame: {"bow": [x,y,z], "neck": [x,y,z]}} world cm (from a runtime-hook probe: hand + finger joints). The camera sits at a fixed
position (MH_HAND_FROM=Close: the Close camera's position, zoomed in; =offset: a fixed offset from the hand) and looks at it; its transform
is keyed (constant) at every listed frame, so one sequence serves all frames. MH_HAND_FOCAL (100 mm) / MH_HAND_FSTOP (4), manual focus on the hand
(distance of the first frame; both frames are within a few cm). Sequences: /Game/DT/Seq/SEQ_<Look>[_PT]_Hand{Bow,Neck} = copies of
the Close sequences re-bound to the hand camera (same players, garments, MetaHuman subsequence). Round 4: with train motion the hand
cameras ride CoachRig (targets are taken in the coach frame: MH_HANDS from a probe minus the rig motion, see r4 hands_targets)."""
import json, os, sys, traceback
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import unreal
from mh_common import *

LES = unreal.get_editor_subsystem(unreal.LevelEditorSubsystem)
EAS = unreal.get_editor_subsystem(unreal.EditorActorSubsystem)
V = unreal.Vector
OFF = {"bow": V(40, 22, 8), "neck": V(38, -22, 6)}
for _k in ("bow", "neck"):                                 # MH_HAND_OFF_BOW / _NECK="x,y,z" (cm, offset mode)
    if os.environ.get("MH_HAND_OFF_" + _k.upper()):
        OFF[_k] = V(*[float(x) for x in os.environ["MH_HAND_OFF_" + _k.upper()].split(",")])
SUF = os.environ.get("MH_HAND_SUFFIX", "")
NAME = {"bow": "HandBow" + SUF, "neck": "HandNeck" + SUF}


DT = json.load(open(os.path.join(HERE, "..", "dt_config.json")))
FROM = os.environ.get("MH_HAND_FROM", "Close")          # a configured camera position (zoomed in on the hand) or "offset"
FOCAL, FSTOP = float(os.environ.get("MH_HAND_FOCAL", "100")), float(os.environ.get("MH_HAND_FSTOP", "4"))


def pose(target, key):
    t = V(*target)
    if FROM == "offset":
        p = t + OFF[key]
    else:
        c = DT["cameras"][FROM]["pos"]; p = V(c[0] * 100.0, c[2] * 100.0, c[1] * 100.0)
    return p, unreal.MathLibrary.find_look_at_rotation(p, t), (t - p).length()


try:
    tg = {int(k): v for k, v in json.load(open(os.environ.get("MH_HANDS", f"{WORK}/r3/hands_targets.json"))).items()}
    looks = os.environ.get("MH_HAND_LOOKS", "Warm").split(",")
    f0 = min(tg)
    LES.load_level("/Game/DT/Maps/DT_Main")
    cams = {}
    for key in OFF:
        lab = "Cam_" + NAME[key]
        for a in EAS.get_all_level_actors():
            if a.get_actor_label() == lab:
                EAS.destroy_actor(a)
        p, r, dist = pose(tg[f0][key], key)
        cam = EAS.spawn_actor_from_class(unreal.CineCameraActor, p, r)
        cam.set_actor_label(lab); cam.set_folder_path("Cameras")
        cam.root_component.set_editor_property("mobility", unreal.ComponentMobility.MOVABLE)
        c = cam.get_cine_camera_component()
        fb = c.get_editor_property("filmback"); fb.set_editor_property("sensor_width", 36.0); fb.set_editor_property("sensor_height", 20.25)
        c.set_editor_property("filmback", fb)
        c.set_editor_property("current_focal_length", FOCAL); c.set_editor_property("current_aperture", FSTOP)
        fs = c.get_editor_property("focus_settings")
        fs.set_editor_property("focus_method", unreal.CameraFocusMethod.MANUAL); fs.set_editor_property("manual_focus_distance", dist)
        c.set_editor_property("focus_settings", fs)
        rig = ride_coach(cam, EAS)                       # round 4: coach-mounted like Cam_Close (train motion)
        log("hand camera", lab, "at", p, "focus %.1f cm" % dist, "on CoachRig" if rig else "")
    LES.save_current_level()
    made = []
    for key in OFF:
        cam = next(a for a in EAS.get_all_level_actors() if a.get_actor_label() == "Cam_" + NAME[key])
        for look in looks:
            for src_n in (f"SEQ_{look}_Close", f"SEQ_{look}_PT_Close"):
                src = f"/Game/DT/Seq/{src_n}"
                if not EAL.does_asset_exist(src):
                    continue
                dst = src.replace("_Close", "_" + NAME[key])
                if EAL.does_asset_exist(dst):
                    EAL.delete_asset(dst)
                seq = EAL.duplicate_asset(src, dst)
                for b in list(seq.get_possessables()):
                    if str(b.get_display_name()).startswith("Cam_"):
                        b.remove()
                cb = seq.add_possessable(cam)
                for t in seq.get_tracks():
                    if isinstance(t, unreal.MovieSceneCameraCutTrack):
                        for s in t.get_sections():
                            s.set_camera_binding_id(seq.get_binding_id(cb))
                # focus follows the hand distance per frame (float track on the camera component)
                ccb = seq.add_possessable(cam.get_cine_camera_component())
                try:
                    ccb.set_parent(cb)
                except Exception:
                    pass
                ft = ccb.add_track(unreal.MovieSceneFloatTrack)
                ft.set_property_name_and_path("ManualFocusDistance", "FocusSettings.ManualFocusDistance")
                fsec = ft.add_section(); fsec.set_range(0, seq.get_playback_end())
                fch = fsec.get_all_channels()[0]
                for f in sorted(tg):
                    fch.add_key(unreal.FrameNumber(f - 2 if f > 2 else 0), pose(tg[f][key], key)[2], 0.0, unreal.MovieSceneTimeUnit.DISPLAY_RATE, unreal.MovieSceneKeyInterpolation.CONSTANT)
                tt = cb.add_track(unreal.MovieScene3DTransformTrack)
                ts = tt.add_section(); ts.set_range(0, seq.get_playback_end())
                ch = ts.get_all_channels()
                par = cam.get_attach_parent_actor()             # attached to CoachRig: keys are relative to the rig's rest transform
                pt = par.get_actor_transform() if par else None
                for f in sorted(tg):
                    p, r, _ = pose(tg[f][key], key)
                    if pt is not None:
                        rel = unreal.Transform(p, r, V(1, 1, 1)).make_relative(pt)
                        p, r = rel.translation, rel.rotation.rotator()
                    for i, v in enumerate((p.x, p.y, p.z, r.roll, r.pitch, r.yaw, 1.0, 1.0, 1.0)):
                        ch[i].add_key(unreal.FrameNumber(f - 2 if f > 2 else 0), v, 0.0, unreal.MovieSceneTimeUnit.DISPLAY_RATE, unreal.MovieSceneKeyInterpolation.CONSTANT)
                EAL.save_asset(dst); made.append(dst.split("/")[-1])
    log("HANDS CAM OK", made)
except Exception:
    log("HANDS CAM FAILED\n" + traceback.format_exc())

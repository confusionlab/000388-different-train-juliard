"""Add the Window camera (tools/unreal/dt_config.json -> cameras.Window) to the MetaHuman project's carriage without rebuilding it.

  mh.ps1 ue_window_cam.py [-Set "MH_CAM=Window;MH_HIDE_PANE=0|1"]
* DT_Main: Cam_<cam> spawned like tools/unreal/ue_scene.py (36 x 20.25 filmback, focal, f-stop, manual focus on the configured point)
* /Game/DT/Seq/SEQ_<Look>_<cam> for every existing SEQ_<Look>_Close (Warm, Noir and their _PT variants): a copy of the Close
  sequence (players, audio, passing exterior, look visibility, the MetaHuman subsequence with body / face / hat / garments) whose
  camera cut is re-bound to Cam_<cam>.
* MH_HIDE_PANE=1: the window pane nearest to the camera is hidden in the <cam> sequences only (spawnable visibility track), against
  the bright exterior reflection seen from outside the wall.
"""
import json, os, sys, traceback
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import unreal
from mh_common import *

LES = unreal.get_editor_subsystem(unreal.LevelEditorSubsystem)
EAS = unreal.get_editor_subsystem(unreal.EditorActorSubsystem)
CAM = os.environ.get("MH_CAM", "Window")
DT = json.load(open(os.path.join(HERE, "..", "dt_config.json")))
V = unreal.Vector


def web(p):
    return V(p[0] * 100.0, p[2] * 100.0, p[1] * 100.0)


try:
    d = DT["cameras"][CAM]
    LES.load_level("/Game/DT/Maps/DT_Main")
    for a in EAS.get_all_level_actors():
        if a.get_actor_label() == "Cam_" + CAM:
            EAS.destroy_actor(a)
    pos, look = web(d["pos"]), web(d["look"])
    rot = unreal.MathLibrary.find_look_at_rotation(pos, look)
    cam = EAS.spawn_actor_from_class(unreal.CineCameraActor, pos, rot)
    cam.set_actor_label("Cam_" + CAM); cam.set_folder_path("Cameras")
    c = cam.get_cine_camera_component()
    fb = c.get_editor_property("filmback"); fb.set_editor_property("sensor_width", 36.0); fb.set_editor_property("sensor_height", 20.25)
    c.set_editor_property("filmback", fb)
    ls = c.get_editor_property("lens_settings")
    for k, v in (("min_focal_length", 8.0), ("max_focal_length", 300.0), ("min_f_stop", 1.2), ("max_f_stop", 22.0), ("diaphragm_blade_count", 9)):
        ls.set_editor_property(k, v)
    c.set_editor_property("lens_settings", ls)
    c.set_editor_property("current_focal_length", float(d["focal"])); c.set_editor_property("current_aperture", float(d["fstop"]))
    fs = c.get_editor_property("focus_settings")
    fs.set_editor_property("focus_method", unreal.CameraFocusMethod.MANUAL)
    fs.set_editor_property("manual_focus_distance", (web(d["focus"]) - pos).length())
    c.set_editor_property("focus_settings", fs)
    # the pane nearest the camera (glass actors / static meshes named *glass*)
    pane = None
    best = 1e9
    for a in EAS.get_all_level_actors():
        if "glass" in a.get_actor_label().lower():
            dd = (a.get_actor_location() - pos).length() if a.get_actor_location().length() > 1 else 1e9
            o, ext = a.get_actor_bounds(False)
            dd = (o - pos).length()
            if dd < best: best, pane = dd, a
    log("camera", CAM, "at", pos, "nearest glass", pane.get_actor_label() if pane else None, "%.0f cm" % best)
    LES.save_current_level()
    cam = next(a for a in EAS.get_all_level_actors() if a.get_actor_label() == "Cam_" + CAM)
    pane = next((a for a in EAS.get_all_level_actors() if pane and a.get_actor_label() == pane.get_actor_label()), None)
    made = []
    for a in EAL.list_assets("/Game/DT/Seq", recursive=False):
        nm = a.split(".")[0].split("/")[-1]
        if not nm.endswith("_Close"):
            continue
        dst = f"/Game/DT/Seq/{nm[:-len('_Close')]}_{CAM}"
        if EAL.does_asset_exist(dst):
            EAL.delete_asset(dst)
        seq = EAL.duplicate_asset(a.split(".")[0], dst)
        for b in list(seq.get_possessables()):
            if str(b.get_display_name()).startswith("Cam_"):
                b.remove()
        cb = seq.add_possessable(cam)
        for t in seq.get_tracks():
            if isinstance(t, unreal.MovieSceneCameraCutTrack):
                for s in t.get_sections():
                    s.set_camera_binding_id(seq.get_binding_id(cb))
        if pane is not None and os.environ.get("MH_HIDE_PANE", "0") == "1":
            pb = seq.add_possessable(pane)
            vt = pb.add_track(unreal.MovieSceneVisibilityTrack)
            vs = vt.add_section(); vs.set_range(0, seq.get_playback_end())
            ch = vs.get_all_channels()[0]; ch.set_default(False)
            log("near pane hidden in", dst, pane.get_actor_label())
        EAL.save_asset(dst); made.append(dst.split("/")[-1])
    log("WINDOW CAM OK", made)
except Exception:
    log("WINDOW CAM FAILED\n" + traceback.format_exc())

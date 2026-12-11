"""QA cameras for the land (lab project only; never in the MH project): copies of SEQ_<Look>_Default with the camera cut on
  Cam_LandOut   inside, at a quartet window, looking straight out (+y), 35 mm, eye height
  Cam_LandBack  inside, at a quartet window, looking back along the train at 35 degrees, 24 mm
  Cam_LandSide  outside on the aisle side, 6 m out and 3 m up, looking along the train (the coach, its underframe, both tracks)
  Cam_LandHigh  above the roof, looking out over the land to the quartet's side, 24 mm
-> /Game/DT/Seq/SEQ_<Look>_Land<Name> (render with land_render.sh "Warm:LandOut:200-260,...")."""
import os, sys, traceback
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import unreal
from land_common import *

CAMS = {
    "LandOut":  ((-350.0, 60.0, 125.0), (0.0, -4.0, 90.0), 35.0),
    "LandBack": ((-250.0, 80.0, 128.0), (0.0, -3.0, 125.0), 24.0),
    "LandSide": ((900.0, -620.0, 300.0), (0.0, -10.0, 205.0), 28.0),
    "LandHigh": ((0.0, 160.0, 420.0), (0.0, -6.0, 90.0), 24.0),
}
try:
    LES.load_level(MAIN)
    actors = {a.get_actor_label(): a for a in EAS.get_all_level_actors()}
    world = unreal.get_editor_subsystem(unreal.UnrealEditorSubsystem).get_editor_world()
    LES.set_current_level_by_name("DT_Main")
    for name, (p, r, f) in CAMS.items():
        lab = "Cam_" + name
        if lab in actors:
            EAS.destroy_actor(actors[lab])
        c = EAS.spawn_actor_from_class(unreal.CineCameraActor, V(*p), R(r[0], r[1], r[2]))
        c.set_actor_label(lab); c.set_folder_path("LandQA")
        cc = c.get_cine_camera_component()
        fb = cc.get_editor_property("filmback"); fb.set_editor_property("sensor_width", 36.0); fb.set_editor_property("sensor_height", 20.25)
        cc.set_editor_property("filmback", fb)
        cc.set_editor_property("current_focal_length", f)
        cc.set_editor_property("current_aperture", 8.0)
        fs = cc.get_editor_property("focus_settings"); fs.set_editor_property("focus_method", unreal.CameraFocusMethod.DISABLE); cc.set_editor_property("focus_settings", fs)
        if name in ("LandOut", "LandBack", "LandHigh") and "CoachRig" in actors:
            c.attach_to_actor(actors["CoachRig"], "", unreal.AttachmentRule.KEEP_WORLD, unreal.AttachmentRule.KEEP_WORLD, unreal.AttachmentRule.KEEP_WORLD, False)
        actors[lab] = c
        for look in ("Warm", "Noir"):
            src = f"{SEQ}/SEQ_{look}_Default"; dst = f"{SEQ}/SEQ_{look}_{name}"
            if exists(dst):
                EAL.delete_asset(dst)
            seq = EAL.duplicate_asset(src, dst)
            for t in seq.get_tracks():
                if isinstance(t, unreal.MovieSceneCameraCutTrack):
                    b = seq.add_possessable(c)
                    for s in t.get_sections():
                        s.set_camera_binding_id(seq.get_binding_id(b))
            save(seq)
    LES.save_all_dirty_levels()
    log("CAMS OK", list(CAMS))
except Exception:
    log("CAMS FAILED\n" + traceback.format_exc())

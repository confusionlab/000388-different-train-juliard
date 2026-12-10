"""Neutral studio for likeness portraits of the assembled MetaHuman: level /Game/MH/Maps/MH_Studio, one sequence with a camera per yaw,
and a render queue.   mh.ps1 ue_studio.py -Set "MH_QUALITY=pathtraced;MH_YAWS=0,30,60,90;MH_RES=1100x1466;MH_SPP=256"
Then render:   mh_render.ps1 (the -game Movie Render Queue run) -> <work>/renders/studio/<quality>/render_y###.png
+yaw = head turned to HER left (the camera moves to her right), as in the reference set. Soft key from the front-left, fill, top / back
kicker, grey backdrop; manual exposure; no bloom, vignette or grain.
MH_SKINS=mh,photo builds one identical set per skin option (Option 1 MetaHuman skin, Option 2 photo albedo; mh_dress.spawn) 50 m apart,
frames = skins x yaws in that order; MH_HAT=1 puts the hat on. Output frames: <out>/SEQ_Studio_<p>.<frame>.png, frame list in renders/studio_job.json."""
import json, math, os, sys, traceback
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import unreal
from mh_common import *
import mh_render
import mh_dress

V, Rr = unreal.Vector, unreal.Rotator
LES = unreal.get_editor_subsystem(unreal.LevelEditorSubsystem)
EAS = unreal.get_editor_subsystem(unreal.EditorActorSubsystem)
MAP = f"{ROOT}/Maps/MH_Studio"
SEQ = f"{ROOT}/Seq/SEQ_Studio_{PV}"
yaws = [int(v) for v in os.environ.get("MH_YAWS", "0,30,60,90").split(",")]
quality = os.environ.get("MH_QUALITY", "pathtraced")
skins = os.environ.get("MH_SKINS", "mh").split(",")
hat = os.environ.get("MH_HAT", "0") == "1"
res = [int(v) for v in os.environ.get("MH_RES", "1100x1466").split("x")]

try:
    if EAL.does_asset_exist(MAP):
        LES.load_level(MAP)
        for a in EAS.get_all_level_actors():
            if not isinstance(a, (unreal.WorldSettings, unreal.Brush)) and a.get_class().get_name() not in ("WorldDataLayers", "WorldPartitionMiniMap", "DefaultPhysicsVolume", "GameplayDebuggerPlayerManager", "AbstractNavData"):
                try:
                    EAS.destroy_actor(a)
                except Exception:
                    pass
    else:
        LES.new_level(MAP)
    def build_set(skin, ox):
        sk, _, extra = skin.partition("+")                     # "mh+hat": this set wears the hat
        mh, hm = mh_dress.spawn(sk, V(ox, 0, 0), Rr(0, 0, 0), hat=hat or extra == "hat", label=f"MH_{PV}_{skin.replace('+', '_')}")
        comps = {c.get_name(): c for c in mh.get_components_by_class(unreal.SceneComponent)}
        face = comps["Face"]
        eye = (face.get_socket_location("FACIAL_L_Eye") + face.get_socket_location("FACIAL_R_Eye")) * 0.5
        log("eyes at", eye, "components", list(comps))
        c = V(eye.x, eye.y - 9.0, eye.z - 3.0)                 # about the head's centre
        # backdrop + lights
        mat_path = f"{ROOT}/Materials/M_Backdrop2"
        if not EAL.does_asset_exist(mat_path):
            m = TOOLS.create_asset("M_Backdrop2", f"{ROOT}/Materials", unreal.Material, unreal.MaterialFactoryNew())
            m.set_editor_property("two_sided", True)
            MEL = unreal.MaterialEditingLibrary
            k = MEL.create_material_expression(m, unreal.MaterialExpressionConstant3Vector, -300, 0)
            k.set_editor_property("constant", unreal.LinearColor(0.60, 0.60, 0.60, 1))
            MEL.connect_material_property(k, "", unreal.MaterialProperty.MP_BASE_COLOR)
            r = MEL.create_material_expression(m, unreal.MaterialExpressionConstant, -300, 200); r.set_editor_property("r", 0.9)
            MEL.connect_material_property(r, "", unreal.MaterialProperty.MP_ROUGHNESS)
            MEL.recompile_material(m); EAL.save_asset(mat_path)
        cyc = EAS.spawn_actor_from_object(unreal.load_asset("/Engine/BasicShapes/Cylinder"), V(c.x, c.y, 250), Rr(0, 0, 0))   # a round room: backdrop for every yaw
        cyc.set_actor_label("Cyc"); cyc.set_actor_scale3d(V(9, 9, 6))
        cyc.static_mesh_component.set_material(0, unreal.load_asset(mat_path))
        # a dome of light: big soft rect lights (lumens tuned for EV100 ~ 9.5)
        def rect(label, off, w, h, lm, temp=5600):
            loc = V(c.x + off[0], c.y + off[1], c.z + off[2])
            rot = unreal.MathLibrary.find_look_at_rotation(loc, c)
            a = EAS.spawn_actor_from_class(unreal.RectLight, loc, rot); a.set_actor_label(label)
            l = a.light_component
            l.set_editor_property("mobility", unreal.ComponentMobility.MOVABLE)
            l.set_editor_property("intensity_units", unreal.LightUnits.LUMENS)
            l.set_intensity(lm); l.set_source_width(w); l.set_source_height(h)
            l.set_editor_property("use_temperature", True); l.set_editor_property("temperature", temp)
            l.set_editor_property("barn_door_angle", 90.0)
            return a
        rect("Key", (60, 190, 70), 160, 160, 5200)
        rect("Fill", (-170, 120, 10), 180, 180, 2600)
        rect("FillR", (190, 40, 0), 160, 160, 1500)
        rect("Top", (0, -20, 190), 150, 150, 1800)
        rect("Back", (-40, -200, 60), 120, 120, 900)
        # cameras
        dist = 165.0
        cams = []
        if hm:
            hats.append((mh.get_actor_label(), hm.get_actor_label()))
        accs.append(mh.get_actor_label())
        for yv in yaws:
            t = math.radians(yv)
            loc = V(c.x - math.sin(t) * dist, c.y + math.cos(t) * dist, c.z)
            cam = EAS.spawn_actor_from_class(unreal.CineCameraActor, loc, unreal.MathLibrary.find_look_at_rotation(loc, c))
            cam.set_actor_label(f"Cam_y{yv:03d}" if yv >= 0 else f"Cam_y{yv}")
            cc = cam.get_cine_camera_component()
            fb = cc.filmback; fb.sensor_width = 24.0; fb.sensor_height = 32.0; cc.filmback = fb
            cc.current_focal_length = float(os.environ.get("MH_FOCAL", "125")); cc.current_aperture = 8.0
            fs = cc.focus_settings; fs.focus_method = unreal.CameraFocusMethod.MANUAL; fs.manual_focus_distance = dist - 8; cc.focus_settings = fs
            cams.append(cam)
        return cams
    cams = []
    hats = []
    accs = []
    for k, skin in enumerate(skins):
        cams += build_set(skin, 5000.0 * k)
    sky = EAS.spawn_actor_from_class(unreal.SkyLight, V(0, 0, 300)); sky.set_actor_label("Sky")
    sl = sky.light_component
    sl.set_editor_property("mobility", unreal.ComponentMobility.MOVABLE)
    sl.set_editor_property("source_type", unreal.SkyLightSourceType.SLS_SPECIFIED_CUBEMAP)
    sl.set_editor_property("cubemap", unreal.load_asset("/Engine/EngineResources/GrayLightTextureCube"))
    sl.set_intensity(1.2)
    pp = EAS.spawn_actor_from_class(unreal.PostProcessVolume, V(0, 0, 0)); pp.set_actor_label("Post")
    pp.set_editor_property("unbound", True)
    st = pp.settings
    for k, v in dict(auto_exposure_method=unreal.AutoExposureMethod.AEM_MANUAL, auto_exposure_bias=float(os.environ.get("MH_EV", "9.6")), auto_exposure_apply_physical_camera_exposure=False,
                     bloom_intensity=0.0, vignette_intensity=0.0, film_grain_intensity=0.0, scene_fringe_intensity=0.0, motion_blur_amount=0.0,
                     path_tracing_max_bounces=24, path_tracing_samples_per_pixel=256).items():
        try:
            st.set_editor_property("override_" + k, True)
        except Exception:
            pass
        st.set_editor_property(k, v)
    st.set_editor_property("auto_exposure_bias", -float(os.environ.get("MH_EV", "9.6")) + 0.0)
    log("exposure bias", st.get_editor_property("auto_exposure_bias"))
    pp.set_editor_property("settings", st)
    LES.save_current_level()
    # one sequence: frame i = camera i
    if EAL.does_asset_exist(SEQ):
        EAL.delete_asset(SEQ)
    seq = TOOLS.create_asset(SEQ.split("/")[-1], f"{ROOT}/Seq", unreal.LevelSequence, unreal.LevelSequenceFactoryNew())
    seq.set_display_rate(unreal.FrameRate(30, 1)); seq.set_playback_start(0); seq.set_playback_end(len(cams))
    ct = seq.add_track(unreal.MovieSceneCameraCutTrack)
    for i, cam in enumerate(cams):
        b = seq.add_possessable(cam)
        s = ct.add_section(); s.set_range(i, i + 1); s.set_camera_binding_id(seq.get_binding_id(b))
    lab = {a.get_actor_label(): a for a in EAS.get_all_level_actors()}
    for ml, hl in hats:                                     # the posed head (the -game render runs the body's anim BP): attach the hat
        mb = seq.add_possessable(lab[ml])
        mh_dress.attach_hat_in_sequence(seq, mb, lab[hl], len(cams))
    for ml in accs:                                         # round 2 accessories follow their bones the same way (ue_acc.py)
        if any(l.startswith(ml + "_acc_") for l in lab):
            mb = next((b for b in seq.get_possessables() if str(b.get_display_name()) == ml), None) or seq.add_possessable(lab[ml])
            mh_dress.attach_acc_in_sequence(seq, mb, ml, len(cams))
    EAL.save_asset(SEQ)
    out = f"{WORK}/renders/studio/{quality}" + ("_" + os.environ["MH_TAG"] if os.environ.get("MH_TAG") else "")
    q = mh_render.write_queue([{"name": "studio", "sequence": SEQ, "map": MAP, "out": out, "frames": (0, len(cams))}], quality, res,
                              spatial=int(os.environ.get("MH_SPP", "256")), warmup=48)
    json.dump({"yaws": yaws, "skins": skins, "hat": hat, "out": out, "sequence": SEQ.split("/")[-1], "queue": q}, open(f"{WORK}/renders/studio_job.json", "w"))
    log("STUDIO OK", q)
except Exception:
    log("STUDIO FAILED\n" + traceback.format_exc())

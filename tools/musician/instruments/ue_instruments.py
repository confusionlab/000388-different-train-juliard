"""Import the built instruments and bows into the MetaHuman project and set up a studio still (hidden editor run):

    powershell -File tools/unreal/metahuman/mh.ps1 ../../musician/instruments/ue_instruments.py -NoGpu -Set "MI_KINDS=cello,violin,viola"
    powershell -File tools/unreal/metahuman/mh_render.ps1 -Map /Game/Musician/Maps/MI_InstrumentStudio -Queue T:/unreal/musician/instrument/render_queue.txt -Res 1600x1200

* static meshes /Game/Musician/Instruments/SM_<Kind> and SM_<Kind>Bow from T:/unreal/musician/instrument/<kind>[_bow]/*.fbx
  (FBX -Z forward / Y up: Unreal local u = 100 * diag(1, -1, 1) * b for a Blender-frame vertex b, metres -> cm);
* materials: the body / bow stick keep the main build's look (/Game/DT/Players/<player>/MI_<player>_instrument_0 / _bow_0: M_Instrument
  clear coat over the Meshy textures); new parts get /Game/Musician/Instruments/Materials/*: ebony, bridge maple, pegbox, tuner metal,
  strings (wound: a winding normal from UV u = metres / 0.01, 0.25 mm pitch; plain steel), silk, bow hair (matt);
  each string keeps its own slot M_String_<name> (vibration shaders can address it);
* checks: the imported bounds against the Blender bounds (axes / units), written to T:/unreal/musician/instrument/ue_import.json;
* stage: /Game/Musician/Maps/MI_InstrumentStudio (grey floor, sky light, key / fill / rim rect lights), cello and violin upright with
  their bows, cameras and one-frame sequences /Game/Musician/Seq/SEQ_Inst_<shot>, render queue -> <work>/render_queue.txt.
Touches only /Game/Musician/Instruments, /Game/Musician/Maps/MI_InstrumentStudio, /Game/Musician/Seq/SEQ_Inst_*, /Game/Musician/Render/Q_INST_*.
"""
import json, math, os, sys, time, traceback
HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.abspath(os.path.join(HERE, "..", "..", ".."))
sys.path.insert(0, os.path.join(REPO, "tools", "musician", "unreal"))
import unreal
from hl_common import EAL, TOOLS, LES, EAS, MEL, V, R, delete, import_static_mesh, mh_render   # noqa: E402

WORK = "T:/unreal/musician/instrument"
DEST, MATD = "/Game/Musician/Instruments", "/Game/Musician/Instruments/Materials"
MAP, SEQD, QDIR = "/Game/Musician/Maps/MI_InstrumentStudio", "/Game/Musician/Seq", "/Game/Musician/Render"
PLAYER = {"cello": "cellist", "violin": "violin_left", "viola": "viola_right"}
KINDS = [k for k in os.environ.get("MI_KINDS", "cello,violin,viola").split(",") if k]
T0 = time.time()
os.makedirs(f"{WORK}/logs", exist_ok=True)


def log(*a):
    s = " ".join(str(x) for x in a)
    unreal.log("[INST] " + s)
    with open(f"{WORK}/logs/ue.log", "a", encoding="utf-8") as f:
        f.write(f"[{time.strftime('%m-%d %H:%M:%S')} {time.time() - T0:6.1f}s] {s}\n")


# ------------------------------------------------------------------------------------------------------------ materials
def basic(name, rgb, rough, metal=0.0, coat=0.0, two_sided=False):
    p = f"{MATD}/{name}"
    delete(p)
    m = TOOLS.create_asset(name, MATD, unreal.Material, unreal.MaterialFactoryNew())
    m.set_editor_property("two_sided", two_sided)
    k = MEL.create_material_expression(m, unreal.MaterialExpressionConstant3Vector, -400, 0)
    k.set_editor_property("constant", unreal.LinearColor(rgb[0], rgb[1], rgb[2], 1))
    MEL.connect_material_property(k, "", unreal.MaterialProperty.MP_BASE_COLOR)
    for val, prop, y in ((rough, unreal.MaterialProperty.MP_ROUGHNESS, 150), (metal, unreal.MaterialProperty.MP_METALLIC, 250)):
        c = MEL.create_material_expression(m, unreal.MaterialExpressionConstant, -400, y)
        c.set_editor_property("r", float(val))
        MEL.connect_material_property(c, "", prop)
    if coat:
        m.set_editor_property("shading_model", unreal.MaterialShadingModel.MSM_CLEAR_COAT)
        c = MEL.create_material_expression(m, unreal.MaterialExpressionConstant, -400, 350)
        c.set_editor_property("r", float(coat))
        MEL.connect_material_property(c, "", unreal.MaterialProperty.MP_CUSTOM_DATA0)
        c2 = MEL.create_material_expression(m, unreal.MaterialExpressionConstant, -400, 420)
        c2.set_editor_property("r", 0.08)
        MEL.connect_material_property(c2, "", unreal.MaterialProperty.MP_CUSTOM_DATA1)
    MEL.recompile_material(m)
    EAL.save_asset(p)
    return m


def wound(name, rgb, rough):
    """metal string with a winding: tangent-space normal tilted along u by a cosine of 40 bands per UV unit (u = metres / 0.01)"""
    p = f"{MATD}/{name}"
    delete(p)
    m = TOOLS.create_asset(name, MATD, unreal.Material, unreal.MaterialFactoryNew())
    k = MEL.create_material_expression(m, unreal.MaterialExpressionConstant3Vector, -600, 0)
    k.set_editor_property("constant", unreal.LinearColor(rgb[0], rgb[1], rgb[2], 1))
    MEL.connect_material_property(k, "", unreal.MaterialProperty.MP_BASE_COLOR)
    c = MEL.create_material_expression(m, unreal.MaterialExpressionConstant, -600, 100); c.set_editor_property("r", rough)
    MEL.connect_material_property(c, "", unreal.MaterialProperty.MP_ROUGHNESS)
    c = MEL.create_material_expression(m, unreal.MaterialExpressionConstant, -600, 170); c.set_editor_property("r", 1.0)
    MEL.connect_material_property(c, "", unreal.MaterialProperty.MP_METALLIC)
    tc = MEL.create_material_expression(m, unreal.MaterialExpressionTextureCoordinate, -1200, 400)
    msk = MEL.create_material_expression(m, unreal.MaterialExpressionComponentMask, -1050, 400)
    msk.set_editor_property("r", True); msk.set_editor_property("g", False)
    MEL.connect_material_expressions(tc, "", msk, "")
    mul = MEL.create_material_expression(m, unreal.MaterialExpressionMultiply, -900, 400)
    mul.set_editor_property("const_b", 40.0)
    MEL.connect_material_expressions(msk, "", mul, "A")
    cs = MEL.create_material_expression(m, unreal.MaterialExpressionCosine, -750, 400)
    cs.set_editor_property("period", 1.0)
    MEL.connect_material_expressions(mul, "", cs, "")
    amp = MEL.create_material_expression(m, unreal.MaterialExpressionMultiply, -600, 400)
    amp.set_editor_property("const_b", -0.45)
    MEL.connect_material_expressions(cs, "", amp, "A")
    zero = MEL.create_material_expression(m, unreal.MaterialExpressionConstant2Vector, -600, 520)
    zero.set_editor_property("r", 0.0); zero.set_editor_property("g", 1.0)
    app = MEL.create_material_expression(m, unreal.MaterialExpressionAppendVector, -450, 450)
    MEL.connect_material_expressions(amp, "", app, "A")
    MEL.connect_material_expressions(zero, "", app, "B")
    nrm = MEL.create_material_expression(m, unreal.MaterialExpressionNormalize, -300, 450)
    MEL.connect_material_expressions(app, "", nrm, "")
    MEL.connect_material_property(nrm, "", unreal.MaterialProperty.MP_NORMAL)
    MEL.recompile_material(m)
    EAL.save_asset(p)
    return m


def hexrgb(h):
    h = h.lstrip("#"); return tuple((int(h[k:k + 2], 16) / 255.0) ** 2.2 for k in (0, 2, 4))


def make_materials():
    M = {
        "M_Ebony": basic("M_MI_Ebony", (0.018, 0.016, 0.015), 0.30),
        "M_BridgeMaple": basic("M_MI_BridgeMaple", (0.78, 0.60, 0.38), 0.55),
        "M_PegboxInner": basic("M_MI_PegboxInner", (0.20, 0.075, 0.03), 0.55),
        "M_TunerMetal": basic("M_MI_TunerMetal", (0.30, 0.29, 0.28), 0.30, metal=1.0),
        "M_Endpin": basic("M_MI_Endpin", (0.55, 0.55, 0.56), 0.30, metal=1.0),
        "M_BowHair": basic("M_MI_BowHair", (0.80, 0.77, 0.68), 0.80),
        "plain": basic("M_MI_StringPlain", (0.80, 0.80, 0.80), 0.22, metal=1.0),
        "wound": wound("M_MI_StringWound", (0.66, 0.66, 0.68), 0.34),
    }
    return M


def assign(sm, kind, M, specs, bow=False):
    out = []
    pl = PLAYER[kind]
    for i, slot in enumerate(sm.static_materials):
        nm = str(slot.material_slot_name)
        mat = None
        if nm.endswith("_Body") or (bow and nm.endswith("Bow")):
            mat = unreal.load_asset(f"/Game/DT/Players/{pl}/MI_{pl}_{'bow' if bow else 'instrument'}_0")
        elif nm.startswith("M_String_"):
            s = next(t for t in specs["strings"] if t["name"] == nm[len("M_String_"):])
            mat = M["wound"] if s.get("wound") else M["plain"]
        elif nm.startswith("M_Silk_"):
            name = nm[len("M_Silk_"):]
            i_ = [t["name"] for t in specs["strings"]].index(name)
            key = "silk_" + specs["build"]["design"]["silk"][i_]
            if key not in M:
                M[key] = basic("M_MI_Silk_" + specs["build"]["design"]["silk"][i_].lstrip("#"), hexrgb(specs["build"]["design"]["silk"][i_]), 0.85)
            mat = M[key]
        else:
            mat = M.get(nm)
        if mat is not None:
            sm.set_material(i, mat)
        out.append((nm, mat.get_name() if mat else None))
    EAL.save_asset(sm.get_path_name(), only_if_is_dirty=False)
    return out


# ---------------------------------------------------------------------------------------------------------------- stage
def clear_level():
    if EAL.does_asset_exist(MAP):
        LES.load_level(MAP)
        for a in EAS.get_all_level_actors():
            if isinstance(a, (unreal.WorldSettings, unreal.Brush)) or a.get_class().get_name() in (
                    "WorldDataLayers", "WorldPartitionMiniMap", "DefaultPhysicsVolume", "GameplayDebuggerPlayerManager", "AbstractNavData"):
                continue
            try: EAS.destroy_actor(a)
            except Exception: pass
    else:
        LES.new_level(MAP)


def rect(label, loc, target, w, h, lm, temp=5600):
    a = EAS.spawn_actor_from_class(unreal.RectLight, V(*loc), unreal.MathLibrary.find_look_at_rotation(V(*loc), V(*target)))
    a.set_actor_label(label)
    l = a.light_component
    l.set_editor_property("mobility", unreal.ComponentMobility.MOVABLE)
    l.set_editor_property("intensity_units", unreal.LightUnits.LUMENS)
    l.set_intensity(lm); l.set_source_width(w); l.set_source_height(h)
    l.set_editor_property("use_temperature", True); l.set_editor_property("temperature", temp)
    return a


def stage(meshes):
    clear_level()
    sky = EAS.spawn_actor_from_class(unreal.SkyLight, V(0, 0, 300)); sky.set_actor_label("Sky")
    sl = sky.light_component
    sl.set_editor_property("mobility", unreal.ComponentMobility.MOVABLE)
    sl.set_editor_property("source_type", unreal.SkyLightSourceType.SLS_SPECIFIED_CUBEMAP)
    sl.set_editor_property("cubemap", unreal.load_asset("/Engine/EngineResources/GrayLightTextureCube"))
    sl.set_intensity(0.8)
    pp = EAS.spawn_actor_from_class(unreal.PostProcessVolume, V(0, 0, 0)); pp.set_actor_label("Post")
    pp.set_editor_property("unbound", True)
    st = pp.settings
    for k, v in dict(auto_exposure_method=unreal.AutoExposureMethod.AEM_MANUAL, auto_exposure_bias=-9.0,
                     auto_exposure_apply_physical_camera_exposure=False, bloom_intensity=0.0, vignette_intensity=0.0,
                     motion_blur_amount=0.0).items():
        try: st.set_editor_property("override_" + k, True)
        except Exception: pass
        st.set_editor_property(k, v)
    pp.set_editor_property("settings", st)
    floor = EAS.spawn_actor_from_object(unreal.load_asset("/Engine/BasicShapes/Plane"), V(0, 0, 0), R(0, 0, 0))
    floor.set_actor_scale3d(V(40, 40, 1)); floor.set_actor_label("Floor")
    floor.static_mesh_component.set_material(0, basic("M_MI_Floor", (0.06, 0.06, 0.065), 0.7))
    back = EAS.spawn_actor_from_object(unreal.load_asset("/Engine/BasicShapes/Plane"), V(400, 0, 0), R(0, 90, 0))
    back.set_actor_scale3d(V(40, 40, 1)); back.set_actor_label("Backdrop")
    back.static_mesh_component.set_material(0, basic("M_MI_Floor", (0.06, 0.06, 0.065), 0.7))
    # the instruments stand with their tops towards -X (the cameras), necks up (+Z): local -Y (Blender +y) -> world +Z,
    # local +Z (out of the top) -> world -X
    rot = unreal.MathLibrary.make_rot_from_yz(V(0, 0, -1), V(-1, 0, 0))
    acts = {}
    place = {"cello": (0, -45, 0), "violin": (0, 45, 70), "viola": (0, 110, 70),
             "cello_bow": (8, -95, 0), "violin_bow": (8, 80, 30), "viola_bow": (8, 150, 30)}
    for name, sm in meshes.items():
        if name not in place: continue
        a = EAS.spawn_actor_from_object(sm, V(*place[name]), rot)
        a.set_actor_label(name)
        a.static_mesh_component.set_editor_property("mobility", unreal.ComponentMobility.MOVABLE)
        acts[name] = a
    rect("Key", (-260, -220, 260), (0, 0, 70), 120, 120, 9000, 5200)
    rect("Fill", (-280, 260, 140), (0, 0, 70), 160, 160, 3500, 6000)
    rect("Rim", (220, 140, 260), (0, 0, 80), 60, 140, 7000, 6500)
    rect("Rim2", (200, -220, 200), (0, -45, 80), 60, 140, 6000, 6500)
    return acts


def camera(label, pos, target, focal, fstop=5.6):
    cam = EAS.spawn_actor_from_class(unreal.CineCameraActor, V(*pos), unreal.MathLibrary.find_look_at_rotation(V(*pos), V(*target)))
    cam.set_actor_label(label)
    cc = cam.get_cine_camera_component()
    fb = cc.get_editor_property("filmback"); fb.set_editor_property("sensor_width", 36.0); fb.set_editor_property("sensor_height", 27.0)
    cc.set_editor_property("filmback", fb)
    cc.set_editor_property("current_focal_length", float(focal)); cc.set_editor_property("current_aperture", float(fstop))
    fs = cc.get_editor_property("focus_settings")
    fs.set_editor_property("focus_method", unreal.CameraFocusMethod.MANUAL)
    fs.set_editor_property("manual_focus_distance", float(math.dist(pos, target)))
    cc.set_editor_property("focus_settings", fs)
    return cam


def shot_sequence(name, cam):
    p = f"{SEQD}/SEQ_Inst_{name}"
    delete(p)
    seq = TOOLS.create_asset(f"SEQ_Inst_{name}", SEQD, unreal.LevelSequence, unreal.LevelSequenceFactoryNew())
    seq.set_display_rate(unreal.FrameRate(30, 1)); seq.set_playback_start(0); seq.set_playback_end(2)
    b = seq.add_possessable(cam)
    ct = seq.add_track(unreal.MovieSceneCameraCutTrack)
    s = ct.add_section(); s.set_range(0, 2); s.set_camera_binding_id(seq.get_binding_id(b))
    EAL.save_asset(p)
    return p


def write_queue(jobs, res=(1600, 1200)):
    sub_ = unreal.get_editor_subsystem(unreal.MoviePipelineQueueSubsystem)
    queue = sub_.get_queue(); queue.delete_all_jobs()
    for j in jobs:
        job = queue.allocate_new_job(unreal.MoviePipelineExecutorJob)
        job.job_name = j["name"]
        job.sequence = unreal.SoftObjectPath(j["sequence"] + "." + j["sequence"].split("/")[-1])
        job.map = unreal.SoftObjectPath(MAP + "." + MAP.split("/")[-1])
        cfg = job.get_configuration()
        out = cfg.find_or_add_setting_by_class(unreal.MoviePipelineOutputSetting)
        out.output_directory = unreal.DirectoryPath(j["out"]); out.file_name_format = "{sequence_name}"
        out.output_resolution = unreal.IntPoint(res[0], res[1]); out.override_existing_output = True
        out.use_custom_playback_range = True; out.custom_start_frame, out.custom_end_frame = 0, 1
        cfg.find_or_add_setting_by_class(unreal.MoviePipelineDeferredPassBase)
        cfg.find_or_add_setting_by_class(unreal.MoviePipelineImageSequenceOutput_PNG)
        aa = cfg.find_or_add_setting_by_class(unreal.MoviePipelineAntiAliasingSetting)
        aa.spatial_sample_count = 4; aa.temporal_sample_count = 8; aa.override_anti_aliasing = False
        aa.render_warm_up_frames = True; aa.render_warm_up_count = 48; aa.engine_warm_up_count = 48
        cv = cfg.find_or_add_setting_by_class(unreal.MoviePipelineConsoleVariableSetting)
        for k, v in mh_render.CVARS["final"].items(): cv.add_or_update_console_variable(k, float(v))
        go = cfg.find_or_add_setting_by_class(unreal.MoviePipelineGameOverrideSetting); go.cinematic_quality_settings = True
    name = "Q_INST_" + time.strftime("%m%d_%H%M%S")
    for old in EAL.list_assets(QDIR, recursive=False) if EAL.does_directory_exist(QDIR) else []:
        if "/Q_INST_" in old:
            try: EAL.delete_asset(old.split(".")[0])
            except Exception: pass
    asset = TOOLS.duplicate_asset(name, QDIR, queue)
    if asset is None:
        raise RuntimeError("could not save the queue asset")
    EAL.save_asset(f"{QDIR}/{name}", only_if_is_dirty=False)
    open(f"{WORK}/render_queue.txt", "w").write(f"{QDIR}/{name}.{name}")
    return f"{QDIR}/{name}"


# ----------------------------------------------------------------------------------------------------------------- main
class MeshesOnly(Exception):
    pass


try:
    report = {"kinds": KINDS, "meshes": {}}
    M = make_materials()
    meshes = {}
    S = [[0.01, 0, 0, 0], [0, -0.01, 0, 0], [0, 0, 0.01, 0], [0, 0, 0, 1]]     # Unreal local cm -> Blender-frame metres
    for kind in KINDS:
        spec = json.load(open(f"{REPO}/tools/musician/instruments/{kind}.json"))
        built = json.load(open(f"{WORK}/{kind}/{kind}_built.json"))
        KC = kind[0].upper() + kind[1:]
        for part, fbx, ref in ((kind, f"{WORK}/{kind}/SM_{KC}.fbx", built.get("bounds_mesh")),
                               (f"{kind}_bow", f"{WORK}/{kind}_bow/SM_{KC}Bow.fbx", None)):
            name = f"SM_{KC}" if part == kind else f"SM_{KC}Bow"
            sm = import_static_mesh(fbx, DEST, name)
            mats = assign(sm, kind, M, spec, bow=part != kind)
            b = sm.get_bounding_box()
            ue = [[b.min.x, b.min.y, b.min.z], [b.max.x, b.max.y, b.max.z]]
            chk = None
            if ref:
                exp = [[100 * ref[0][0], -100 * ref[1][1], 100 * ref[0][2]], [100 * ref[1][0], -100 * ref[0][1], 100 * ref[1][2]]]
                chk = max(abs(ue[i][k] - exp[i][k]) for i in range(2) for k in range(3))
            report["meshes"][name] = {"path": f"{DEST}/{name}", "materials": mats, "bounds_cm": ue, "bounds_err_cm_vs_blender": chk,
                                      "unreal_local_to_mesh": S}
            meshes[part] = sm
            log(name, "bounds", ue, "err vs blender", chk, "materials", mats)
    if os.environ.get("MI_STAGE", "1") == "0":            # meshes only (keep the studio map, sequences and queue)
        json.dump(report, open(f"{WORK}/ue_import.json", "w"), indent=1, default=str)
        log("INST UE OK (meshes only)")
        raise MeshesOnly()
    acts = stage(meshes)
    jobs = []
    shots = {
        "Wide": camera("Cam_Wide", (-330, 0, 95), (0, 0, 75), 40),
        "CelloBridge": camera("Cam_CelloBridge", (-55, -75, 75), (-17, -45, 62), 85, 8),
        "CelloNut": camera("Cam_CelloNut", (-45, -60, 145), (-9, -45, 133), 85, 8),
        "Violin": camera("Cam_Violin", (-95, 60, 120), (-6, 45, 92), 70, 8),
    }
    LES.save_current_level()
    for nm, cam in shots.items():
        jobs.append({"name": nm, "sequence": shot_sequence(nm, cam), "out": f"{WORK}/ue_renders"})
    LES.save_current_level()
    report["queue"] = write_queue(jobs)
    report["actors"] = {k: [a.get_actor_location().x, a.get_actor_location().y, a.get_actor_location().z] for k, a in acts.items()}
    json.dump(report, open(f"{WORK}/ue_import.json", "w"), indent=1, default=str)
    log("INST UE OK", report["queue"])
except MeshesOnly:
    pass
except Exception:
    log("INST UE FAILED\n" + traceback.format_exc())

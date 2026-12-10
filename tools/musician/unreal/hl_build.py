"""Hands lab build, one hidden-editor run in the MH project (DifferentTrains_MH):
    mh.ps1 ../../musician/unreal/hl_build.py -Set "MH_HL_JOB=T:/unreal/musician/unreal/job_<round>.json"     (handslab.ps1 does this)

For every placement of the job (handslab.json "placements"; e.g. cello at the origin, the violin test set 20 m away):
  * anim JSON -> /Game/Musician/Anim/A_HL_<placement> (hl_common.import_anim, the ue_anim.py method) on the character's body skeleton;
  * props: the static meshes named in props.json ("static_mesh"; imported from props[p].mesh.fbx when the asset does not exist yet or
    the job says reimport) as separate actors, keyed every frame from props.json (world = placement offset + component-space transform);
  * checks: the mesh bounds against the bake's expectation (FBX axes/units) and the bake's "checks" (bone positions at known frames)
    against the editor's own evaluation of the imported AnimSequence (frame index, axes, units, root offset);
  * stage: dark grey cyc (a closed cylinder, its floor at z 0), a seat under the pelvis, key / fill / two rims (rect lights), the
    character (BP_MHC_<character>), the follow cameras (handslab.json "cameras"; positions keyed per frame from the smoothed targets);
  * sequences: /Game/Musician/Seq/SEQ_HandsLab_<score>_<placement> (body animation, props, cameras; cut to Wide) and one copy per camera
    SEQ_HandsLab_<score>_<placement>_<Cam> (camera cut to that camera) for the Movie Render Queue.
Then a render queue (hl_common.write_queue -> T:/unreal/musician/unreal/render_queue.txt) and <out>/build.json (all checks)."""
import json, os, sys, traceback
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import unreal
from hl_common import *
import hl_cams

MAP = CFG["map"]
ADIR, SDIR, MDIR, MATDIR = "/Game/Musician/Anim", "/Game/Musician/Seq", "/Game/Musician/Instruments/Interim", "/Game/Musician/Materials"
FPS = unreal.FrameRate(30, 1)
LIN = unreal.MovieSceneKeyInterpolation.LINEAR
DISP = unreal.MovieSceneTimeUnit.DISPLAY_RATE
BONES = hl_cams.BONES
CLOSEUPS = ("LeftHand", "LeftHandThumb", "Fingerboard", "BowContact", "BowHand")


def material(name, rgb, rough):
    p = f"{MATDIR}/{name}"
    if EAL.does_asset_exist(p):
        return unreal.load_asset(p)
    m = TOOLS.create_asset(name, MATDIR, unreal.Material, unreal.MaterialFactoryNew())
    m.set_editor_property("two_sided", True)
    k = MEL.create_material_expression(m, unreal.MaterialExpressionConstant3Vector, -300, 0)
    k.set_editor_property("constant", unreal.LinearColor(rgb[0], rgb[1], rgb[2], 1))
    MEL.connect_material_property(k, "", unreal.MaterialProperty.MP_BASE_COLOR)
    r = MEL.create_material_expression(m, unreal.MaterialExpressionConstant, -300, 200)
    r.set_editor_property("r", rough)
    MEL.connect_material_property(r, "", unreal.MaterialProperty.MP_ROUGHNESS)
    MEL.recompile_material(m)
    EAL.save_asset(p)
    return m


def clear_level():
    if EAL.does_asset_exist(MAP):
        LES.load_level(MAP)
        for a in EAS.get_all_level_actors():
            if isinstance(a, (unreal.WorldSettings, unreal.Brush)) or a.get_class().get_name() in (
                    "WorldDataLayers", "WorldPartitionMiniMap", "DefaultPhysicsVolume", "GameplayDebuggerPlayerManager", "AbstractNavData"):
                continue
            try:
                EAS.destroy_actor(a)
            except Exception:
                pass
    else:
        LES.new_level(MAP)


def rect_light(label, loc, target, w, h, lm, temp=5600):
    a = EAS.spawn_actor_from_class(unreal.RectLight, V(*loc), unreal.MathLibrary.find_look_at_rotation(V(*loc), V(*target)))
    a.set_actor_label(label)
    l = a.light_component
    l.set_editor_property("mobility", unreal.ComponentMobility.MOVABLE)
    l.set_editor_property("intensity_units", unreal.LightUnits.LUMENS)
    l.set_intensity(lm)
    l.set_source_width(w)
    l.set_source_height(h)
    l.set_editor_property("use_temperature", True)
    l.set_editor_property("temperature", temp)
    l.set_editor_property("barn_door_angle", 90.0)
    return a


def globals_():
    sky = EAS.spawn_actor_from_class(unreal.SkyLight, V(0, 0, 300))
    sky.set_actor_label("Sky")
    sl = sky.light_component
    sl.set_editor_property("mobility", unreal.ComponentMobility.MOVABLE)
    sl.set_editor_property("source_type", unreal.SkyLightSourceType.SLS_SPECIFIED_CUBEMAP)
    sl.set_editor_property("cubemap", unreal.load_asset("/Engine/EngineResources/GrayLightTextureCube"))
    sl.set_intensity(float(JOB.get("sky", 1.0)))
    pp = EAS.spawn_actor_from_class(unreal.PostProcessVolume, V(0, 0, 0))
    pp.set_actor_label("Post")
    pp.set_editor_property("unbound", True)
    st = pp.settings
    ev = float(JOB.get("ev", 8.9))
    for k, v in dict(auto_exposure_method=unreal.AutoExposureMethod.AEM_MANUAL, auto_exposure_bias=-ev,
                     auto_exposure_apply_physical_camera_exposure=False, bloom_intensity=0.0, vignette_intensity=0.0,
                     film_grain_intensity=0.0, scene_fringe_intensity=0.0, motion_blur_amount=0.0).items():
        try:
            st.set_editor_property("override_" + k, True)
        except Exception:
            pass
        st.set_editor_property(k, v)
    pp.set_editor_property("settings", st)


def key_transform(binding, n_or_frames, values):
    """values: per key (frame, (x, y, z), (roll, pitch, yaw)) -> a transform track with linear keys"""
    tt = binding.add_track(unreal.MovieScene3DTransformTrack)
    ts = tt.add_section()
    ts.set_range(0, n_or_frames)
    ch = ts.get_all_channels()
    for c in ch[6:9]:
        c.set_default(1.0)
    for f, p, r in values:
        fn = unreal.FrameNumber(int(f))
        for i, v in enumerate((p[0], p[1], p[2], r[0], r[1], r[2])):
            ch[i].add_key(fn, float(v), 0.0, DISP, LIN)


def prop_rot(q):
    r = unreal.Quat(*q).rotator()
    return (r.roll, r.pitch, r.yaw)


def placement_cfg(pl, spec, index):
    """handslab.json "placements" entry, else defaults: character = the anim JSON's "player", sets 20 m apart, cameras by instrument"""
    pc = dict(CFG["placements"].get(pl, {}))
    pc.setdefault("offset", [6000.0 + 2000.0 * index, 0, 0])
    if "cams" not in pc:
        k = spec.get("kind") or pl.split("_")[0]
        pc["cams"] = "cello" if k == "cello" else "violin"
    return pc


def build_placement(pl, spec, out_dir, report, index=0):
    pc = placement_cfg(pl, spec, index)
    adata = json.load(open(spec["anim"]))
    chname = spec.get("character") or (adata.get("player") if spec.get("character_from_anim") else None) or pc.get("character") or adata.get("player")
    ch = character(chname)
    off = tuple(float(v) for v in pc.get("offset", [0, 0, 0]))
    rep = report[pl] = {"character": chname, "bp": ch["bp"], "anim_json": spec["anim"], "props_json": spec["props"], "offset": off}
    # ---- body animation
    anim, n_anim = import_anim(spec["anim"], ADIR, f"A_HL_{pl}", ch["body_mesh"])
    props = json.load(open(spec["props"]))
    n = min(n_anim, int(props["frames"]))
    rep["frames"] = {"anim": n_anim, "props": int(props["frames"]), "used": n}
    poser = Poser(anim, ch["body_mesh"])
    # ---- conventions check at the bake's known frames
    conv = []
    for c in props.get("checks", []):
        if c["frame"] >= n_anim:
            continue
        got = poser.bones(c["frame"], list(c["component"]))
        d = {b: sub(got[b], tuple(c["component"][b])) for b in c["component"]}
        mean = tuple(sum(v[i] for v in d.values()) / len(d) for i in range(3))
        conv.append({"frame": c["frame"], "max_cm": round(max(norm(v) for v in d.values()), 4), "mean_offset_cm": [round(v, 4) for v in mean],
                     "max_after_offset_cm": round(max(norm(sub(v, mean)) for v in d.values()), 4),
                     "per_bone_cm": {b: round(norm(v), 4) for b, v in d.items()}})
        log(pl, "conventions frame", c["frame"], "max", conv[-1]["max_cm"], "cm; mean offset", conv[-1]["mean_offset_cm"], "after offset", conv[-1]["max_after_offset_cm"])
    rep["conventions"] = conv
    fix = (0.0, 0.0, 0.0)
    if conv and JOB.get("auto_offset", True):
        m = tuple(sum(c["mean_offset_cm"][i] for c in conv) / len(conv) for i in range(3))
        if norm(m) > 0.05 and all(c["max_after_offset_cm"] < 0.1 for c in conv):
            fix = m
            log(pl, "WARNING: constant offset between the bake's component space and the imported AnimSequence:", m, "cm -> applied to the props")
    rep["props_offset_applied_cm"] = list(fix)
    # ---- prop meshes
    pmesh = {}
    for p, pd in props["props"].items():
        path = pd["static_mesh"]
        fbx = pd.get("mesh", {}).get("fbx")
        if fbx and (JOB.get("reimport_meshes", True) or not EAL.does_asset_exist(path)):
            sm = import_static_mesh(fbx, path.rsplit("/", 1)[0], path.rsplit("/", 1)[1])
        else:
            sm = unreal.load_asset(path)
        if sm is None:
            raise RuntimeError(f"missing static mesh {path} for {p}")
        # interim meshes (bl_props_interim.py: "mesh" block) reuse the main build's instances; the instrument agent's assets keep their own
        mats = assign_materials(sm, props.get("player", chname), p) if pd.get("mesh") else "own"
        got = mesh_bounds(sm)
        exp = pd.get("mesh", {}).get("ue_bounds_cm")
        err = max(abs(a - b) for u, v in zip(got, exp) for a, b in zip(u, v)) if exp else None
        rep.setdefault("meshes", {})[p] = {"asset": path, "bounds_cm": [[round(v, 3) for v in b] for b in got], "expected": exp,
                                         "bounds_err_cm": None if err is None else round(err, 4), "materials": mats}
        log(pl, "mesh", p, path, "bounds", rep["meshes"][p]["bounds_cm"], "expected", exp, "err", err, "materials", mats)
        if err is not None and err > 0.5:
            log(pl, "ERROR mesh bounds mismatch (FBX axes / units?)", p, got, exp)
        pmesh[p] = sm
    # ---- per-frame data for cameras and the stage
    rng = JOB.get("frames") or [0, n - 1]
    a, b = max(0, int(rng[0])), min(n - 1, int(rng[1]))
    if a > b:
        log(pl, f"WARNING frames {rng} outside the bake's 0-{n - 1}: rendering all of it")
        a, b = 0, n - 1
    pad = 30
    fr = list(range(max(0, a - pad), min(n - 1, b + pad) + 1))
    if JOB.get("stills"):
        fr = list(range(max(0, min(JOB["stills"]) - 60), min(n - 1, max(JOB["stills"]) + 60) + 1))
    bones = {f: poser.bones(f, BONES) for f in fr}
    tr = props["props"]
    bake = hl_cams.Bake(spec["props"], REPO, props=props)
    rig = hl_cams.CamRig(bake, bones, fr)
    if bake.motion and bake.spec:
        bw = bake.bow_track()
        st_ = bake.stop_track()
        on = [bw["on"][f] > 0.5 for f in fr]
        rep["bow_on_string_share"] = round(sum(on) / len(on), 3)
        rep["bow_on_off_changes"] = sum(1 for x, y in zip(on, on[1:]) if x != y)
        rep["stop_frames_share"] = round(sum(1 for f in fr if st_["stops"][f]) / len(fr), 3)
        rep["qa_json"] = bool(bake.qa)

    def W(v):
        return add(add(v, off), fix)

    Fax, Lax, Uax = rig.F, rig.L, rig.U
    B0 = bones[fr[0]]
    rep["player_frame"] = {"forward": Fax, "left": Lax}
    log(pl, "player frame forward", [round(v, 3) for v in Fax], "left", [round(v, 3) for v in Lax])

    def frame_off(o):
        return add(add(mul(Fax, o[0]), mul(Lax, o[1])), mul(Uax, o[2]))

    C = W(mul(add(B0["pelvis"], B0["head"]), 0.5))
    pel = W(tuple(sum(bones[f]["pelvis"][i] for f in fr) / len(fr) for i in range(3)))
    # ---- stage
    cyc = EAS.spawn_actor_from_object(unreal.load_asset("/Engine/BasicShapes/Cylinder"), V(C[0], C[1], 400), R(0, 0, 0))
    cyc.set_actor_label(f"{pl}_Cyc")
    cyc.set_actor_scale3d(V(12, 12, 8))
    cyc.static_mesh_component.set_material(0, material("M_HL_Cyc", (0.12, 0.12, 0.125), 0.85))
    seat_top = pel[2] - float(JOB.get("seat_below_pelvis", 9.0))
    sp = sub(pel, mul(Fax, 4.0))
    seat = EAS.spawn_actor_from_object(unreal.load_asset("/Engine/BasicShapes/Cube"), V(sp[0], sp[1], seat_top / 2), R(0, 0, 0))
    seat.set_actor_label(f"{pl}_Seat")
    seat.set_actor_scale3d(V(0.42, 0.42, seat_top / 100.0))
    seat.static_mesh_component.set_material(0, material("M_HL_Seat", (0.03, 0.03, 0.03), 0.6))
    for lab, o, wh, lm in (("Key", (250, 170, 160), 220, 14000), ("Fill", (260, -200, 20), 260, 6000),
                           ("Rim", (-230, -80, 200), 160, 6000), ("RimL", (-200, 160, 120), 140, 3000)):
        l = rect_light(f"{pl}_{lab}", add(C, frame_off(o)), C, wh, wh, lm * float(JOB.get("light_gain", 1.0)))
        l.set_folder_path(f"HandsLab/{pl}")
    mh = EAS.spawn_actor_from_object(unreal.load_asset(ch["bp"]), V(*off), R(0, 0, 0))
    mh.set_actor_label(f"{pl}_MH")
    for c in mh.get_components_by_class(unreal.SkeletalMeshComponent):
        c.set_editor_property("bounds_scale", 3.0)
    extra = []
    if JOB.get("clothes", True):
        try:
            extra += clothes(pl, mh, ch, adata, rep)
        except Exception:
            log(pl, "clothes FAILED (render goes on without):\n" + traceback.format_exc())
            rep["clothes"] = {"error": traceback.format_exc()[-400:]}
    pa = {}
    for p, sm in pmesh.items():
        act = EAS.spawn_actor_from_object(sm, V(*W(tr[p]["p"][0])), unreal.Quat(*tr[p]["q"][0]).rotator())
        act.set_actor_label(f"{pl}_{p}")
        act.static_mesh_component.set_editor_property("mobility", unreal.ComponentMobility.MOVABLE)
        pa[p] = act
    if "instrument" in pa and bake.spec and JOB.get("endpin", True):
        try:
            extra += endpin(pl, pa["instrument"], bake, props, fr, W, rep)
        except Exception:
            log(pl, "endpin FAILED:\n" + traceback.format_exc())
            rep["endpin"] = {"error": traceback.format_exc()[-400:]}
    cspec = CFG["cameras"][pc["cams"]]
    cams = [c for c in (JOB.get("cams") or list(cspec)) if c in cspec]
    if not (bake.motion and bake.spec):          # interim bakes: no IF / BF matrices, no instrument-fixed cameras
        cams = [c for c in cams if not cspec[c].get("anchor_if") and cspec[c]["target"] != "board_stops"]
    if JOB.get("stills"):
        cams = [c for c in cams if c in CLOSEUPS] or [c for c in CLOSEUPS if c in cspec]
    paths = {}
    for cn in cams:
        pos, look = rig.camera(cn, cspec[cn])
        paths[cn] = ([W(v) for v in pos], [W(v) for v in look])
        log(pl, "camera", cn, json.dumps(rig.report[cn]))
    rep["camera_rig"] = rig.report
    for cn in cams:
        cam = EAS.spawn_actor_from_class(unreal.CineCameraActor, V(*C), R(0, 0, 0))
        cam.set_actor_label(f"{pl}_Cam_{cn}")
        cam.root_component.set_editor_property("mobility", unreal.ComponentMobility.MOVABLE)
        cc = cam.get_cine_camera_component()
        fb = cc.get_editor_property("filmback")
        fb.set_editor_property("sensor_width", 36.0)
        fb.set_editor_property("sensor_height", 20.25)
        cc.set_editor_property("filmback", fb)
        cc.set_editor_property("current_focal_length", float(cspec[cn]["focal"]))
        cc.set_editor_property("current_aperture", float(cspec[cn]["fstop"]))
        fs = cc.get_editor_property("focus_settings")
        fs.set_editor_property("focus_method", unreal.CameraFocusMethod.MANUAL)
        cc.set_editor_property("focus_settings", fs)
    for a_ in [cyc, seat, mh, *pa.values(), *extra]:
        a_.set_folder_path(f"HandsLab/{pl}")
    return {"n": n, "anim": anim, "fr": fr, "range": (a, b), "cams": cams, "cspec": cspec, "paths": paths, "W": W,
            "frame_off": frame_off, "tr": tr, "anim_actors": [x for x in extra if isinstance(x, unreal.SkeletalMeshActor)]}


# ------------------------------------------------------------------------------------------------ interim clothes (-Clothes on)
GARMENT_HLSL = """
float3 q = P;
float4 col = float4(Top, 1);
if (q.z < Cut.z) col = float4(Bottom, 1);
if (q.z < Cut.y) col = float4(Shoe, 1);
if (q.z > Cut.x) col.a = 0;
// sleeves end at SleeveT of the shoulder -> elbow joint line; forearm and hand stay bare (the wrist is never covered)
float3 e = EL - SL; float t = dot(q - SL, e) / dot(e, e);
if (t > SleeveT && t <= 1.0 && length(q - (SL + e * t)) < 11.0) col.a = 0;
float3 h = WL + (WL - EL) * 0.9; float3 g = h - EL; float u = saturate(dot(q - EL, g) / dot(g, g));
if (length(q - (EL + g * u)) < 12.0 && dot(q - SL, e) > 0) col.a = 0;
e = ER - SR; t = dot(q - SR, e) / dot(e, e);
if (t > SleeveT && t <= 1.0 && length(q - (SR + e * t)) < 11.0) col.a = 0;
h = WR + (WR - ER) * 0.9; g = h - ER; u = saturate(dot(q - ER, g) / dot(g, g));
if (length(q - (ER + g * u)) < 12.0 && dot(q - SR, e) > 0) col.a = 0;
return col;
"""


def garment_material():
    """M_HL_Garment: masked, worn over the body as a second copy of the body mesh pushed out along the normal (Inflate cm); the
    regions come from the PRE-SKINNED (bind pose) position, so the hems follow the skeleton exactly: top above the waist with sleeves
    ending at SleeveT of the upper arm, trousers below, dark shoes below the ankle, nothing above the neckline or on forearms / hands."""
    p = f"{MATDIR}/M_HL_Garment"
    if EAL.does_asset_exist(p) and not JOB.get("rebuild_garment_material"):
        return unreal.load_asset(p)
    delete(p)
    m = TOOLS.create_asset("M_HL_Garment", MATDIR, unreal.Material, unreal.MaterialFactoryNew())
    m.set_editor_property("blend_mode", unreal.BlendMode.BLEND_MASKED)
    m.set_editor_property("used_with_skeletal_mesh", True)
    pre = MEL.create_material_expression(m, unreal.MaterialExpressionPreSkinnedPosition, -1400, 0)
    vi = MEL.create_material_expression(m, unreal.MaterialExpressionVertexInterpolator, -1200, 0)
    MEL.connect_material_expressions(pre, "", vi, "VS")
    cu = MEL.create_material_expression(m, unreal.MaterialExpressionCustom, -700, 0)
    cu.set_editor_property("code", GARMENT_HLSL)
    cu.set_editor_property("output_type", unreal.CustomMaterialOutputType.CMOT_FLOAT4)
    names = ["P", "SL", "EL", "WL", "SR", "ER", "WR", "Cut", "SleeveT", "Top", "Bottom", "Shoe"]
    ins = []
    for nm in names:
        ci = unreal.CustomInput()
        ci.set_editor_property("input_name", nm)
        ins.append(ci)
    cu.set_editor_property("inputs", ins)
    MEL.connect_material_expressions(vi, "", cu, "P")
    y = 200
    defaults = {"SL": (20, 0, 140), "EL": (40, 0, 115), "WL": (55, 0, 95), "SR": (-20, 0, 140), "ER": (-40, 0, 115), "WR": (-55, 0, 95),
                "Cut": (140, 8, 100), "Top": (0.085, 0.09, 0.105), "Bottom": (0.03, 0.03, 0.035), "Shoe": (0.012, 0.012, 0.012)}
    for nm, v in defaults.items():
        e = MEL.create_material_expression(m, unreal.MaterialExpressionVectorParameter, -1100, y)
        e.set_editor_property("parameter_name", nm)
        e.set_editor_property("default_value", unreal.LinearColor(v[0], v[1], v[2], 1))
        MEL.connect_material_expressions(e, "", cu, nm)
        y += 120
    st = MEL.create_material_expression(m, unreal.MaterialExpressionScalarParameter, -1100, y)
    st.set_editor_property("parameter_name", "SleeveT")
    st.set_editor_property("default_value", 0.62)
    MEL.connect_material_expressions(st, "", cu, "SleeveT")
    rgb = MEL.create_material_expression(m, unreal.MaterialExpressionComponentMask, -300, 0)
    for k, v in (("r", True), ("g", True), ("b", True), ("a", False)):
        rgb.set_editor_property(k, v)
    MEL.connect_material_expressions(cu, "", rgb, "")
    MEL.connect_material_property(rgb, "", unreal.MaterialProperty.MP_BASE_COLOR)
    al = MEL.create_material_expression(m, unreal.MaterialExpressionComponentMask, -300, 200)
    for k, v in (("r", False), ("g", False), ("b", False), ("a", True)):
        al.set_editor_property(k, v)
    MEL.connect_material_expressions(cu, "", al, "")
    MEL.connect_material_property(al, "", unreal.MaterialProperty.MP_OPACITY_MASK)
    ro = MEL.create_material_expression(m, unreal.MaterialExpressionConstant, -300, 400)
    ro.set_editor_property("r", 0.82)
    MEL.connect_material_property(ro, "", unreal.MaterialProperty.MP_ROUGHNESS)
    nw = MEL.create_material_expression(m, unreal.MaterialExpressionVertexNormalWS, -600, 600)
    inf = MEL.create_material_expression(m, unreal.MaterialExpressionScalarParameter, -600, 750)
    inf.set_editor_property("parameter_name", "Inflate")
    inf.set_editor_property("default_value", 0.6)
    mu = MEL.create_material_expression(m, unreal.MaterialExpressionMultiply, -300, 650)
    MEL.connect_material_expressions(nw, "", mu, "A")
    MEL.connect_material_expressions(inf, "", mu, "B")
    MEL.connect_material_property(mu, "", unreal.MaterialProperty.MP_WORLD_POSITION_OFFSET)
    MEL.recompile_material(m)
    EAL.save_asset(p)
    return m


def clothes(pl, mh, ch, adata, rep):
    """a second copy of the character's body mesh on its own SkeletalMeshActor, playing the same AnimSequence (keyed in the sequence),
    wearing M_HL_Garment with the hem positions taken from the anim JSON's "rest" (component-space bind pose of that body)"""
    rest = adata.get("rest")
    if not rest:
        rep["clothes"] = {"skipped": "anim JSON has no rest block"}
        return []
    mesh = unreal.load_asset(ch["body_mesh"])
    base = garment_material()
    mi_path = f"{MATDIR}/MI_HL_Garment_{ch['name'] if 'name' in ch else pl}"
    delete(mi_path)
    mi = TOOLS.create_asset(mi_path.rsplit("/", 1)[1], MATDIR, unreal.MaterialInstanceConstant, unreal.MaterialInstanceConstantFactoryNew())
    MEL.set_material_instance_parent(mi, base)
    P = {k: tuple(v["p"]) for k, v in rest.items()}
    vec = {"SL": P["upperarm_l"], "EL": P["lowerarm_l"], "WL": P["hand_l"], "SR": P["upperarm_r"], "ER": P["lowerarm_r"], "WR": P["hand_r"],
           "Cut": (P["neck_01"][2] - 2.0, P["foot_l"][2] + 1.5, P["pelvis"][2] + 7.0)}
    for k, v in vec.items():
        MEL.set_material_instance_vector_parameter_value(mi, k, unreal.LinearColor(v[0], v[1], v[2], 1))
    MEL.set_material_instance_scalar_parameter_value(mi, "SleeveT", float(JOB.get("sleeve", 0.62)))
    MEL.set_material_instance_scalar_parameter_value(mi, "Inflate", float(JOB.get("garment_inflate", 0.6)))
    EAL.save_asset(mi_path)
    body = next(c for c in mh.get_components_by_class(unreal.SkeletalMeshComponent) if c.get_name() == "Body")
    t = body.get_world_transform()
    act = EAS.spawn_actor_from_class(unreal.SkeletalMeshActor, t.translation, t.rotation.rotator())
    act.set_actor_label(f"{pl}_Garment")
    sk = act.skeletal_mesh_component
    try:
        sk.set_skeletal_mesh_asset(mesh)
    except Exception:
        sk.set_skeletal_mesh(mesh)
    for i in range(len(mesh.materials)):
        sk.set_material(i, mi)
    sk.set_editor_property("bounds_scale", 3.0)
    try:
        sk.set_forced_lod(1)
    except Exception:
        pass
    sk.set_editor_property("cast_shadow", True)
    rep["clothes"] = {"actor": act.get_actor_label(), "mesh": ch["body_mesh"], "mi": mi_path, "slots": len(mesh.materials),
                      "hems_cm": {k: [round(x, 2) for x in v] for k, v in vec.items()}, "sleeve_t": float(JOB.get("sleeve", 0.62))}
    log(pl, "clothes", rep["clothes"])
    return [act]


# ------------------------------------------------------------------------------------------------ cello endpin part
def endpin(pl, inst_actor, bake, props, fr, W, rep):
    """[instrument]'s separate SM_CelloEndpin (spec body.endpin_part), attached to the cello actor at props.hold.endpin_length_m"""
    ep = bake.spec.get("body", {}).get("endpin_part")
    L = (props.get("hold") or {}).get("endpin_length_m")
    if not ep or L is None:
        rep["endpin"] = {"skipped": "no endpin_part in the spec" if not ep else "no props.hold.endpin_length_m"}
        return []
    sm = unreal.load_asset(ep["static_mesh"]) if EAL.does_asset_exist(ep["static_mesh"]) else None
    cello = inst_actor.static_mesh_component.static_mesh
    bmax_y = mesh_bounds(cello)[1][1]
    u = ep["unreal"]
    rel = add(tuple(u["u_button"]), mul(tuple(u["u_axis"]), float(L) * 100.0))
    # the floor check: endpin tip in component space per frame (IF tip = button + axis * L)
    tip_if = add(tuple(ep["button"]), mul(tuple(ep["axis"]), float(L)))
    zs = [W(mat_pt(bake.Mi[f], tip_if))[2] for f in fr] if bake.Mi else []
    info = {"asset": ep["static_mesh"], "length_m": L, "relative_cm": [round(v, 3) for v in rel],
            "tip_z_cm": [round(min(zs), 2), round(max(zs), 2)] if zs else None, "sm_cello_bounds_max_y": round(bmax_y, 2)}
    if bmax_y > float(u["u_button"][1]) + 5.0:
        info["warning"] = "SM_Cello still carries its own endpin (bounds reach past the end button): not re-imported by [instrument] yet"
    if sm is None:
        info["skipped"] = "asset missing"
        rep["endpin"] = info
        log(pl, "endpin", info)
        return []
    a = EAS.spawn_actor_from_object(sm, inst_actor.get_actor_location(), inst_actor.get_actor_rotation())
    a.set_actor_label(f"{pl}_endpin")
    a.static_mesh_component.set_editor_property("mobility", unreal.ComponentMobility.MOVABLE)
    a.attach_to_actor(inst_actor, "", unreal.AttachmentRule.KEEP_WORLD, unreal.AttachmentRule.KEEP_WORLD, unreal.AttachmentRule.KEEP_WORLD, False)
    a.root_component.set_relative_location_and_rotation(V(*rel), R(0, 0, 0), False, False)
    rep["endpin"] = info
    log(pl, "endpin", info)
    return [a]


def build_sequences(pl, st, score, report):
    lab = {x.get_actor_label(): x for x in EAS.get_all_level_actors()}
    n = st["n"]
    base = f"{SDIR}/SEQ_HandsLab_{score}_{pl}"
    for c in [base] + [f"{base}_{cn}" for cn in st["cams"]]:
        delete(c)
    seq = TOOLS.create_asset(base.split("/")[-1], SDIR, unreal.LevelSequence, unreal.LevelSequenceFactoryNew())
    seq.set_display_rate(FPS)
    seq.set_tick_resolution(unreal.FrameRate(30000, 1))
    seq.set_playback_start(0)
    seq.set_playback_end(n)
    mh = lab[f"{pl}_MH"]
    body = next(c for c in mh.get_components_by_class(unreal.SkeletalMeshComponent) if c.get_name() == "Body")
    ab = seq.add_possessable(mh)
    bb = seq.add_possessable(body)
    try:
        bb.set_parent(ab)
    except Exception as e:
        log("set_parent:", e)
    t = bb.add_track(unreal.MovieSceneSkeletalAnimationTrack)
    sec = t.add_section()
    sec.set_range(0, n)
    prm = sec.get_editor_property("params")
    prm.set_editor_property("animation", st["anim"])
    sec.set_editor_property("params", prm)
    # props: one key per frame
    for p, d in st["tr"].items():
        b = seq.add_possessable(lab[f"{pl}_{p}"])
        prev, vals = None, []
        for f in range(n):
            r = unwind(prev, prop_rot(d["q"][f]))
            prev = r
            vals.append((f, st["W"](d["p"][f]), r))
        key_transform(b, n, vals)
    log(pl, "props keyed", list(st["tr"]), n, "frames")
    # garment copy of the body: the same AnimSequence on its own track
    for ga in st.get("anim_actors", []):
        gb = seq.add_possessable(ga)
        gt = gb.add_track(unreal.MovieSceneSkeletalAnimationTrack)
        gs = gt.add_section()
        gs.set_range(0, n)
        gp = gs.get_editor_property("params")
        gp.set_editor_property("animation", st["anim"])
        gs.set_editor_property("params", gp)
    # cameras: paths from hl_cams (critically damped, zero lag), one key per frame
    fr = st["fr"]
    cam_b = {}
    for cn in st["cams"]:
        cs = st["cspec"][cn]
        pos_l, look_l = st["paths"][cn]
        cam = lab[f"{pl}_Cam_{cn}"]
        b = seq.add_possessable(cam)
        cam_b[cn] = b
        prev, vals, foc = None, [], []
        for f, pos, t_ in zip(fr, pos_l, look_l):
            rot = unreal.MathLibrary.find_look_at_rotation(V(*pos), V(*t_))
            r = unwind(prev, (rot.roll, rot.pitch, rot.yaw))
            prev = r
            vals.append((f, pos, r))
            foc.append((f, norm(sub(t_, pos))))
        key_transform(b, n, vals)
        cam.set_actor_location(V(*vals[0][1]), False, False)
        ccb = seq.add_possessable(cam.get_cine_camera_component())
        try:
            ccb.set_parent(b)
        except Exception:
            pass
        ft = ccb.add_track(unreal.MovieSceneFloatTrack)
        ft.set_property_name_and_path("ManualFocusDistance", "FocusSettings.ManualFocusDistance")
        fsec = ft.add_section()
        fsec.set_range(0, n)
        fch = fsec.get_all_channels()[0]
        for f, d in foc:
            fch.add_key(unreal.FrameNumber(f), float(d), 0.0, DISP, LIN)
        report[pl].setdefault("cameras", {})[cn] = {"target": cs["target"], "keys": [fr[0], fr[-1]],
                                                    "focus_cm": [round(min(d for _, d in foc), 1), round(max(d for _, d in foc), 1)]}
    ct = seq.add_track(unreal.MovieSceneCameraCutTrack)
    cs_ = ct.add_section()
    cs_.set_range(0, n)
    cs_.set_camera_binding_id(seq.get_binding_id(cam_b[st["cams"][0]]))
    EAL.save_asset(base)
    seqs = {}
    for cn in st["cams"]:
        dst = f"{base}_{cn}"
        d = EAL.duplicate_asset(base, dst)
        cb = next(x for x in d.get_possessables() if str(x.get_display_name()) == f"{pl}_Cam_{cn}")
        for t_ in d.get_tracks():
            if isinstance(t_, unreal.MovieSceneCameraCutTrack):
                for s_ in t_.get_sections():
                    s_.set_camera_binding_id(d.get_binding_id(cb))
        EAL.save_asset(dst)
        seqs[cn] = dst
    report[pl]["sequences"] = {"base": base, **seqs}
    log(pl, "sequences", base, list(seqs))
    return seqs


try:
    score = JOB["score"]
    out = JOB["out"]
    os.makedirs(out, exist_ok=True)
    report = {"job": JOB, "map": MAP}
    clear_level()
    globals_()
    states = {}
    for i, (pl, spec) in enumerate(JOB["placements"].items()):
        states[pl] = build_placement(pl, spec, out, report, i)
    LES.save_current_level()
    jobs = []
    for pl, st in states.items():
        seqs = build_sequences(pl, st, score, report)
        a, b = st["range"]
        for cn, s in seqs.items():
            if JOB.get("stills"):
                for f in JOB["stills"]:
                    if 0 <= f < st["n"]:
                        jobs.append({"name": f"{pl}_{cn}_f{f}", "sequence": s, "map": MAP, "out": f"{out}/stills/{pl}_{cn}", "frames": (f, f + 1),
                                     "spatial": int(JOB.get("spp", 256)), "file": "{sequence_name}.{frame_number}"})
            else:
                jobs.append({"name": f"{pl}_{cn}", "sequence": s, "map": MAP, "out": f"{out}/png/{pl}_{cn}", "frames": (a, b + 1)})
    LES.save_current_level()
    res = [int(v) for v in JOB.get("res", "1280x720").split("x")]
    q = write_queue(jobs, JOB.get("quality", "final"), res, temporal=JOB.get("temporal"), warmup=int(JOB.get("warmup", 8 if JOB.get("stills") else 32)))
    report["queue"] = q
    report["render_jobs"] = jobs
    # stills runs keep the clip build's report (build.json) and write their own
    json.dump(report, open(f"{out}/{'build_stills.json' if JOB.get('stills') else 'build.json'}", "w"), indent=1, default=str)
    log("HL BUILD OK", q, len(jobs), "jobs")
except Exception:
    log("HL BUILD FAILED\n" + traceback.format_exc())

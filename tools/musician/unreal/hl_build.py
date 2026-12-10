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

MAP = CFG["map"]
ADIR, SDIR, MDIR, MATDIR = "/Game/Musician/Anim", "/Game/Musician/Seq", "/Game/Musician/Instruments/Interim", "/Game/Musician/Materials"
FPS = unreal.FrameRate(30, 1)
LIN = unreal.MovieSceneKeyInterpolation.LINEAR
DISP = unreal.MovieSceneTimeUnit.DISPLAY_RATE
BONES = ["pelvis", "head", "spine_05", "clavicle_l", "clavicle_r", "hand_l", "hand_r", "index_03_l", "middle_03_l", "ring_03_l",
         "thumb_03_l", "middle_01_l", "index_02_r", "middle_02_r", "thumb_03_r", "index_03_r", "middle_03_r", "thumb_03_r"]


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


def build_placement(pl, spec, out_dir, report):
    pc = CFG["placements"][pl]
    chname = spec.get("character", pc["character"])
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
    pad = 20
    fr = list(range(max(0, a - pad), min(n - 1, b + pad) + 1))
    bones = {f: poser.bones(f, BONES) for f in fr}
    tr = props["props"]
    mk = props.get("markers", {})

    def W(v):
        return add(add(v, off), fix)

    def target(kind, f):
        B = bones[f]
        if kind == "fingers_l":
            return mul(add(add(B["index_03_l"], B["middle_03_l"]), B["ring_03_l"]), 1 / 3)
        if kind == "thumb_l":
            return add(mul(B["thumb_03_l"], 0.6), mul(B["middle_01_l"], 0.4))
        if kind == "frog":
            return mul(add(add(B["index_02_r"], B["middle_02_r"]), B["thumb_03_r"]), 1 / 3)
        if kind == "hand_r":
            return B["hand_r"]
        if kind == "contact" and "if_to_component" in tr["instrument"] and "bf_to_component" in tr["bow"]:
            # motion bakes: IF / BF metres -> component cm per frame; string centre line = IF y axis from the bridge (origin) towards
            # the nut, hair = BF x axis from the hair start over the hair length (markers.bow.hair_end_bf)
            Mi, Mb = tr["instrument"]["if_to_component"][f], tr["bow"]["bf_to_component"][f]
            hl = (mk.get("bow", {}).get("hair_end_bf") or [0.62, 0, 0])
            s0, s1 = mat_pt(Mi, (0, 0, 0)), mat_pt(Mi, (0, 0.6, 0))
            h0, h1 = mat_pt(Mb, (0, 0, 0)), mat_pt(Mb, hl)
            pa, pb = closest_between_segments(s0, s1, h0, h1)
            return mul(add(pa, pb), 0.5)
        if kind == "contact" and "bridge_top" in mk.get("instrument", {}) and "hair_frog" in mk.get("bow", {}):
            ip, iq = tr["instrument"]["p"][f], tr["instrument"]["q"][f]
            bp, bq = tr["bow"]["p"][f], tr["bow"]["q"][f]
            s0, s1 = xform(ip, iq, mk["instrument"]["bridge_top"]), xform(ip, iq, mk["instrument"]["nut"])
            h0, h1 = xform(bp, bq, mk["bow"]["hair_frog"]), xform(bp, bq, mk["bow"]["hair_tip"])
            pa, pb = closest_between_segments(s0, s1, h0, h1)
            return mul(add(pa, pb), 0.5)
        if kind == "contact":
            return target("frog", f)
        if kind == "chest":
            return B["spine_05"]
        return mul(add(B["pelvis"], B["head"]), 0.5)            # body

    B0 = bones[fr[0]]
    Lax = unit((B0["clavicle_l"][0] - B0["clavicle_r"][0], B0["clavicle_l"][1] - B0["clavicle_r"][1], 0.0))
    Fax = unit(cross((0.0, 0.0, 1.0), Lax))
    hands = mul(add(B0["hand_l"], B0["hand_r"]), 0.5)
    if dot(Fax, sub(hands, B0["pelvis"])) < 0:
        Fax = mul(Fax, -1.0)
    Uax = (0.0, 0.0, 1.0)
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
    pa = {}
    for p, sm in pmesh.items():
        act = EAS.spawn_actor_from_object(sm, V(*W(tr[p]["p"][0])), unreal.Quat(*tr[p]["q"][0]).rotator())
        act.set_actor_label(f"{pl}_{p}")
        act.static_mesh_component.set_editor_property("mobility", unreal.ComponentMobility.MOVABLE)
        pa[p] = act
    cams = JOB.get("cams") or list(CFG["cameras"][pc["cams"]])
    cspec = CFG["cameras"][pc["cams"]]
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
    for a_ in [cyc, seat, mh, *pa.values()]:
        a_.set_folder_path(f"HandsLab/{pl}")
    return {"n": n, "anim": anim, "fr": fr, "range": (a, b), "cams": cams, "cspec": cspec, "target": target, "W": W,
            "frame_off": frame_off, "tr": tr}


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
    # cameras: smoothed targets over the camera range, one key per frame
    fr = st["fr"]
    cam_b = {}
    for cn in st["cams"]:
        cs = st["cspec"][cn]
        raw = [st["W"](st["target"](cs["target"], f)) for f in fr]
        if int(cs.get("smooth", 0)) == 0:
            m = tuple(sum(v[i] for v in raw) / len(raw) for i in range(3))
            tg = [m] * len(raw)
        else:
            tg = smooth(raw, int(cs["smooth"]))
        cam = lab[f"{pl}_Cam_{cn}"]
        b = seq.add_possessable(cam)
        cam_b[cn] = b
        prev, vals, foc = None, [], []
        for f, t_ in zip(fr, tg):
            pos = add(t_, st["frame_off"](cs["offset"]))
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
    for pl, spec in JOB["placements"].items():
        states[pl] = build_placement(pl, spec, out, report)
    LES.save_current_level()
    jobs = []
    for pl, st in states.items():
        seqs = build_sequences(pl, st, score, report)
        a, b = st["range"]
        for cn, s in seqs.items():
            jobs.append({"name": f"{pl}_{cn}", "sequence": s, "map": MAP, "out": f"{out}/png/{pl}_{cn}", "frames": (a, b + 1)})
    LES.save_current_level()
    res = [int(v) for v in JOB.get("res", "1280x720").split("x")]
    q = write_queue(jobs, JOB.get("quality", "final"), res, temporal=JOB.get("temporal"), warmup=int(JOB.get("warmup", 32)))
    report["queue"] = q
    report["render_jobs"] = jobs
    json.dump(report, open(f"{out}/build.json", "w"), indent=1, default=str)
    log("HL BUILD OK", q, len(jobs), "jobs")
except Exception:
    log("HL BUILD FAILED\n" + traceback.format_exc())

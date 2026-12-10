"""The musician engine's carriage bake in DT_Main (MetaHuman project DifferentTrains_MH): instrument and bow actors per player, driven by
the bake's props, and the old players hidden. Run AFTER ue_anim.py (body animation from the bake) and ue_mh_scene.py (which rebuilds
SEQ_MH_<player>) for the same player:

    mh.ps1 ../../musician/perf/ue_perf_scene.py -NoGpu -Set "MH_PERF_BAKE=T:/unreal/musician/integration/bake/<name>;MH_PERF_PLAYERS=cellist,..."
    MH_PERF_STEP=backup  : copies of A_<player>_body (-> A_<player>_body_procplay, only if missing) before ue_anim.py replaces it
    MH_PERF_STEP=props   : (default) the props, see below
    MH_PERF_STEP=check   : read back: A_<player>_body against the bake's checks (component cm), the keyed prop channels against props.json

props, per player (bake files <label>_props.json, label cello | violin_right | violin_left | viola_right; "player" in the file):
  * the old (Meshy) character: every material slot invisible (it used to draw the instrument and bow; ue_mh_scene.py hid only its body);
  * actors MH_<player>_instrument / MH_<player>_bow (the instrument agent's static meshes, props.json "static_mesh") and, for the cello,
    MH_<player>_endpin (SM_CelloEndpin, attached to the cello at u_button + u_axis x the hold's endpin length, as in the hands lab);
  * in /Game/MH/Seq/SEQ_MH_<player>: each prop attached to the MetaHuman's Body component (attach track, like the hat: a level attachment
    to the blueprint's components is lost on save) with a transform track keyed on every frame from props.json (component space of the
    MetaHuman = the Body component's frame, cm, Unreal axes). The MetaHuman rides CoachRig, so the props ride the coach with it.
Writes <bake>/ue_scene_<step>.json with what was done / measured."""
import json, math, os, sys, traceback
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "unreal", "metahuman"))
import unreal
from mh_common import EAL, TOOLS, log, ROOT

LES = unreal.get_editor_subsystem(unreal.LevelEditorSubsystem)
EAS = unreal.get_editor_subsystem(unreal.EditorActorSubsystem)
MAIN = "/Game/DT/Maps/DT_Main"
BAKE = os.environ["MH_PERF_BAKE"].replace("\\", "/")
STEP = os.environ.get("MH_PERF_STEP", "props")
PLAYERS = [p for p in os.environ.get("MH_PERF_PLAYERS", "cellist,violin_right,violin_left,viola_right").split(",") if p]
LABEL = {"cellist": "cello"}
REPO = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", ".."))
LIN = unreal.MovieSceneKeyInterpolation.LINEAR
DISP = unreal.MovieSceneTimeUnit.DISPLAY_RATE
V, R = unreal.Vector, unreal.Rotator


def props_of(p):
    return json.load(open(f"{BAKE}/{LABEL.get(p, p)}_props.json"))


def unwind(prev, r):
    if prev is None:
        return r
    return tuple(v + 360.0 * round((q - v) / 360.0) for q, v in zip(prev, r))


def rot_of(q):
    r = unreal.Quat(q[0], q[1], q[2], q[3]).rotator()
    return (r.roll, r.pitch, r.yaw)


def invisible():
    return unreal.load_asset(f"{ROOT}/Materials/M_Invisible")


def actors():
    return {a.get_actor_label(): a for a in EAS.get_all_level_actors()}


def key_props(seq, mh_binding, act, pd, n):
    b = seq.add_possessable(act)
    at = b.add_track(unreal.MovieScene3DAttachTrack)
    s = at.add_section(); s.set_range(0, n)
    s.set_constraint_binding_id(seq.get_binding_id(mh_binding))
    s.set_editor_property("attach_component_name", "Body")
    tt = b.add_track(unreal.MovieScene3DTransformTrack)
    ts = tt.add_section(); ts.set_range(0, n)
    ch = ts.get_all_channels()
    for c in ch[6:9]:
        c.set_default(1.0)
    prev = None
    for f in range(n):
        p, r = pd["p"][f], unwind(prev, rot_of(pd["q"][f]))
        prev = r
        fn = unreal.FrameNumber(f)
        for i, v in enumerate((p[0], p[1], p[2], r[0], r[1], r[2])):
            ch[i].add_key(fn, float(v), 0.0, DISP, LIN)
    return b


def step_backup(rep):
    for p in PLAYERS:
        src, dst = f"{ROOT}/{p}/anim/A_{p}_body", f"{ROOT}/{p}/anim/A_{p}_body_procplay"
        if EAL.does_asset_exist(dst):
            rep[p] = "backup exists: " + dst
        elif EAL.does_asset_exist(src):
            ok = EAL.duplicate_asset(src, dst) is not None
            EAL.save_asset(dst) if ok else None
            rep[p] = ("copied " if ok else "FAILED copy ") + src + " -> " + dst
        else:
            rep[p] = "no " + src
        log("perf backup", p, rep[p])


def step_props(rep):
    LES.load_level(MAIN)
    inv = invisible()
    for p in PLAYERS:
        pr = props_of(p)
        n = int(pr["frames"])
        A = actors()
        mh = A.get(f"MH_{p}")
        if mh is None:
            raise RuntimeError(f"no MH_{p} in DT_Main (run ue_mh_scene.py first)")
        old = A.get(p)
        r = rep[p] = {"frames": n, "old_hidden": None}
        if old is not None:
            oc = old.skeletal_mesh_component
            for i in range(len(oc.get_material_slot_names())):
                oc.set_material(i, inv)
            r["old_hidden"] = [str(x) for x in oc.get_material_slot_names()]
        for suf in ("instrument", "bow", "endpin"):
            if f"MH_{p}_{suf}" in A:
                EAS.destroy_actor(A[f"MH_{p}_{suf}"])
        loc, rot = mh.get_actor_location(), mh.get_actor_rotation()
        pa = {}
        for k in ("instrument", "bow"):
            sm = unreal.load_asset(pr["props"][k]["static_mesh"])
            if sm is None:
                raise RuntimeError("missing " + pr["props"][k]["static_mesh"])
            a = EAS.spawn_actor_from_object(sm, loc, rot)
            a.set_actor_label(f"MH_{p}_{k}")
            a.set_folder_path("Players")
            a.static_mesh_component.set_editor_property("mobility", unreal.ComponentMobility.MOVABLE)
            try:
                a.static_mesh_component.set_editor_property("bounds_scale", 2.0)
            except Exception:
                pass
            pa[k] = a
        r["meshes"] = {k: pr["props"][k]["static_mesh"] for k in pa}
        spec = json.load(open(os.path.join(REPO, "tools", "musician", "instruments", f"{pr['kind']}.json")))
        ep = spec.get("body", {}).get("endpin_part")
        L = (pr.get("hold") or {}).get("endpin_length_m")
        if ep and L is not None and EAL.does_asset_exist(ep["static_mesh"]):
            u = ep["unreal"]
            rel = [u["u_button"][i] + u["u_axis"][i] * float(L) * 100.0 for i in range(3)]
            e = EAS.spawn_actor_from_object(unreal.load_asset(ep["static_mesh"]), loc, rot)
            e.set_actor_label(f"MH_{p}_endpin"); e.set_folder_path("Players")
            e.static_mesh_component.set_editor_property("mobility", unreal.ComponentMobility.MOVABLE)
            k = unreal.AttachmentRule.KEEP_WORLD
            e.attach_to_actor(pa["instrument"], "", k, k, k, False)
            e.root_component.set_relative_location_and_rotation(V(*rel), R(0, 0, 0), False, False)
            r["endpin"] = {"length_m": L, "relative_cm": [round(v, 3) for v in rel]}
        LES.save_current_level()
        # the sequence (rebuilt by ue_mh_scene.py): attach + transform tracks
        sp = f"{ROOT}/Seq/SEQ_MH_{p}"
        seq = unreal.load_asset(sp)
        A = actors()
        mh = A[f"MH_{p}"]
        mhb = next((b for b in seq.get_possessables() if b.get_display_name() in (f"MH_{p}", mh.get_actor_label())), None)
        if mhb is None:
            mhb = seq.add_possessable(mh)
        for b in list(seq.get_possessables()):
            if b.get_display_name() in (f"MH_{p}_instrument", f"MH_{p}_bow"):
                b.remove()
        for k in ("instrument", "bow"):
            key_props(seq, mhb, A[f"MH_{p}_{k}"], pr["props"][k], n)
        if seq.get_playback_end() < n:
            seq.set_playback_end(n)
        EAL.save_asset(sp)
        r["sequence"] = sp
        log("perf props", p, json.dumps(r)[:400])


def step_check(rep):
    X = unreal.AnimPoseExtensions
    for p in PLAYERS:
        pr = props_of(p)
        r = rep[p] = {}
        mesh = unreal.load_asset(f"{ROOT}/built/MHC_{p}/Body/SKM_MHC_{p}_BodyMesh")
        anim = unreal.load_asset(f"{ROOT}/{p}/anim/A_{p}_body")
        opt = unreal.AnimPoseEvaluationOptions()
        opt.set_editor_property("optional_skeletal_mesh", mesh)
        worst = 0.0
        per = []
        for c in pr.get("checks", []):
            pose = X.get_anim_pose_at_frame(anim, int(c["frame"]), opt)
            dm = 0.0
            for b, e in c["component"].items():
                t = X.get_bone_pose(pose, b, unreal.AnimPoseSpaces.WORLD).translation
                dm = max(dm, math.dist((t.x, t.y, t.z), e))
            per.append([c["frame"], round(dm, 4)]); worst = max(worst, dm)
        r["bones_vs_bake_max_cm"] = round(worst, 4)
        r["bones_per_frame"] = per
        r["anim_frames"] = anim.get_editor_property("number_of_sampled_frames") if hasattr(anim, "number_of_sampled_frames") else None
        # keyed prop channels read back against props.json (every 10th frame)
        seq = unreal.load_asset(f"{ROOT}/Seq/SEQ_MH_{p}")
        for k in ("instrument", "bow"):
            b = next((x for x in seq.get_possessables() if x.get_display_name() == f"MH_{p}_{k}"), None)
            if b is None:
                r[k] = "no binding"; continue
            tr = next(t for t in b.get_tracks() if isinstance(t, unreal.MovieScene3DTransformTrack))
            ch = tr.get_sections()[0].get_all_channels()
            keys = [c.get_keys() for c in ch[:6]]
            dp, dq = 0.0, 0.0
            for f in range(0, int(pr["frames"]), 10):
                vals = [keys[i][f].get_value() for i in range(6)]
                e = pr["props"][k]["p"][f]
                dp = max(dp, math.dist(vals[:3], e))
                qa = unreal.Rotator(roll=vals[3], pitch=vals[4], yaw=vals[5]).quaternion()
                qe = pr["props"][k]["q"][f]
                d = abs(qa.x * qe[0] + qa.y * qe[1] + qa.z * qe[2] + qa.w * qe[3])
                dq = max(dq, math.degrees(2 * math.acos(min(1.0, d))))
            r[k] = {"keys": len(keys[0]), "pos_err_cm": round(dp, 5), "rot_err_deg": round(dq, 5)}
        log("perf check", p, json.dumps(r)[:400])


try:
    rep = {"bake": BAKE, "step": STEP, "players": PLAYERS}
    {"backup": step_backup, "props": step_props, "check": step_check}[STEP](rep)
    json.dump(rep, open(f"{BAKE}/ue_scene_{STEP}.json", "w"), indent=1)
    log("PERF SCENE OK", STEP)
except Exception:
    log("PERF SCENE FAILED\n" + traceback.format_exc())

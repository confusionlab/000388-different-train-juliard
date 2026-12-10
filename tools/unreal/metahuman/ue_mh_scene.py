"""Put the MetaHuman in the carriage (the coach, looks, cameras and master sequences come from tools/unreal/ue_build.py run in this project).

  mh.ps1 ue_mh_scene.py [-Set "MH_FACE=1;MH_SKIN=mh|photo;MH_HAT=1|0"]
MH_SKIN picks the skin option (Option 1 MetaHuman skin = BP_MHC_<p>[_Hat], Option 2 photo = BP_MHC_<p>_Photo[_Hat], ue_dress.py);
MH_HAT=1 (default) adds the pillbox hat, attached to the face's 'head' socket by an attach track in SEQ_MH_<player>.
* DT_Main: actor MH_<player> (BP_MHC_<player>) at the player's seat (attached to CoachRig when the build has train motion), scale 1 (the retarget is already in scene size); the old character
  keeps playing its animation but only its instrument, strings and bow are drawn (body sections get an invisible material).
* /Game/MH/Seq/SEQ_MH_<player>: body animation (A_<player>_body, 30 fps keys at 0.999 like the others) and the procedural face animation
  (<work>/face/<player>_face_anim.json keyed on the Face_ControlBoard_CtrlRig); it is added to every /Game/DT/Seq/SEQ_* as a subsequence.
"""
import json, os, sys, traceback
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import unreal
from mh_common import *
import mh_dress

LES = unreal.get_editor_subsystem(unreal.LevelEditorSubsystem)
EAS = unreal.get_editor_subsystem(unreal.EditorActorSubsystem)
MEL = unreal.MaterialEditingLibrary
MAIN = "/Game/DT/Maps/DT_Main"
SUB = f"{ROOT}/Seq/SEQ_MH_{PV}"
FPS = unreal.FrameRate(30000, 1001)


def invisible():
    p = f"{ROOT}/Materials/M_Invisible"
    if EAL.does_asset_exist(p):
        return unreal.load_asset(p)
    m = TOOLS.create_asset("M_Invisible", f"{ROOT}/Materials", unreal.Material, unreal.MaterialFactoryNew())
    m.set_editor_property("blend_mode", unreal.BlendMode.BLEND_MASKED)
    k = MEL.create_material_expression(m, unreal.MaterialExpressionConstant, -300, 0)
    k.set_editor_property("r", 0.0)
    MEL.connect_material_property(k, "", unreal.MaterialProperty.MP_OPACITY_MASK)
    try:
        m.set_editor_property("used_with_skeletal_mesh", True)
    except Exception:
        pass
    MEL.recompile_material(m)
    EAL.save_asset(p)
    return m


try:
    LES.load_level(MAIN)
    actors = {a.get_actor_label(): a for a in EAS.get_all_level_actors()}
    old = actors[PLAYER]
    label = "MH_" + PV
    for l in (label, label + "_hatmesh"):
        if l in actors:
            EAS.destroy_actor(actors[l])
    for l, x in actors.items():
        if l.startswith(label + "_acc_"):
            EAS.destroy_actor(x)
    skin, hat = os.environ.get("MH_SKIN", "mh"), os.environ.get("MH_HAT", "1") == "1"
    mh, hat_actor = mh_dress.spawn(skin, old.get_actor_location(), old.get_actor_rotation(), hat=hat, label=label)
    mh.set_folder_path("Players")
    if hat_actor:
        hat_actor.set_folder_path("Players")
    rig = ride_coach(mh, EAS)                # round 4: train motion - the MetaHuman rides CoachRig like the other players (the hat follows
    ride_coach(hat_actor, EAS)               # her head through the sequence's attach track; garments: mh_cloth.spawn_actors)
    for x in EAS.get_all_level_actors():      # round 2 accessories (mh_dress.spawn_acc): follow their bones through attach tracks
        if x.get_actor_label().startswith(label + "_acc_"):
            x.set_folder_path("Players"); ride_coach(x, EAS)
    log("train motion:", "riding CoachRig" if rig else "no CoachRig in this level")
    comps = {c.get_name(): c for c in mh.get_components_by_class(unreal.SceneComponent)}
    body, face = comps["Body"], comps["Face"]
    for c in (body, face):
        c.set_editor_property("bounds_scale", 3.0)
        try:
            c.set_editor_property("visible_in_ray_tracing", True)
        except Exception:
            pass
    # the old character: instrument and bow only
    oc = old.skeletal_mesh_component
    names = [str(n) for n in oc.get_material_slot_names()]
    inv = invisible()
    hidden = []
    for i, n in enumerate(names):
        if not any(k in n.lower() for k in ("instrument", "bow", "string", "hair_ribbon", "bowhair")):
            oc.set_material(i, inv); hidden.append(n)
    log("old character slots", names, "hidden:", hidden)
    LES.save_current_level()

    # ---- the MetaHuman's own sequence ----
    place = json.load(open(os.environ.get("DT_SRC", f"{WORK}/src") + "/players/placement.json"))
    n = int(place["frames"])
    if EAL.does_asset_exist(SUB):
        EAL.delete_asset(SUB)
    seq = TOOLS.create_asset(SUB.split("/")[-1], f"{ROOT}/Seq", unreal.LevelSequence, unreal.LevelSequenceFactoryNew())
    seq.set_display_rate(FPS); seq.set_playback_start(0); seq.set_playback_end(n)
    mh = next(a for a in EAS.get_all_level_actors() if a.get_actor_label() == label)        # fresh references after the save
    comps = {c.get_name(): c for c in mh.get_components_by_class(unreal.SkeletalMeshComponent)}
    body, face = comps["Body"], comps["Face"]
    ab = seq.add_possessable(mh)
    bb = seq.add_possessable(body)
    fb = seq.add_possessable(face)
    for b in (bb, fb):
        try:
            b.set_parent(ab)
        except Exception as e:
            log("set_parent:", e)
    if hat:                                       # the hat follows the head (attach track to Face / 'head')
        hat_actor = next(a for a in EAS.get_all_level_actors() if a.get_actor_label() == label + "_hatmesh")
        mh_dress.attach_hat_in_sequence(seq, ab, hat_actor, n)
    mh_dress.attach_acc_in_sequence(seq, ab, label, n)       # necklace / earrings / headband / watch (ue_acc.py), if any
    anim = unreal.load_asset(f"{ROOT}/{PV}/anim/A_{PV}_body")
    tr = bb.add_track(unreal.MovieSceneSkeletalAnimationTrack)
    sec = tr.add_section(); sec.set_range(0, n)
    prm = sec.get_editor_property("params")
    prm.set_editor_property("animation", anim)
    rate = (n / 30.0) / (n * 1001 / 30000)
    try:
        pr = prm.get_editor_property("play_rate"); pr.set_fixed_play_rate(rate); prm.set_editor_property("play_rate", pr)
    except Exception:
        prm.set_editor_property("play_rate", rate)
    sec.set_editor_property("params", prm)
    log("body animation track", anim.get_name(), "rate %.5f" % rate)

    if os.environ.get("MH_FACE", "1") == "1":
        fa = json.load(open(f"{WORK}/face/{PLAYER}_face_anim.json"))
        rig_bp = unreal.load_asset(f"{ROOT}/built/Common/Face/Face_ControlBoard_CtrlRig")
        rig_cls = rig_bp.generated_class()
        world = unreal.get_editor_subsystem(unreal.UnrealEditorSubsystem).get_editor_world()
        L = unreal.ControlRigSequencerLibrary
        track = L.find_or_create_control_rig_track(world, seq, rig_cls, fb)
        sections = track.get_sections()
        chans = {}
        for s_ in sections:
            s_.set_range(0, n)
            for ch in s_.get_all_channels():
                chans[str(ch.get_editor_property("channel_name")) if hasattr(ch, "channel_name") else str(ch.get_name())] = ch
        log("control rig channels:", len(chans), list(chans)[:12])
        keyed = 0
        missing = []
        for name, v in fa["controls"].items():
            parts = {"": v} if isinstance(v, list) else v
            for ax, vals in parts.items():
                cands = [name + ("." + ax.upper() if ax else ""), name + ("." + ax if ax else ""), name]
                ch = next((chans[c] for c in cands if c in chans), None)
                if ch is None:
                    missing.append(cands[0]); continue
                prev = None
                for f, val in enumerate(vals):
                    if prev is not None and abs(val - prev) < 1e-5 and f not in (0, len(vals) - 1) and abs(vals[min(f + 1, len(vals) - 1)] - val) < 1e-5:
                        continue                                  # flat stretches need no keys
                    ch.add_key(unreal.FrameNumber(f), float(val), 0.0, unreal.MovieSceneTimeUnit.DISPLAY_RATE, unreal.MovieSceneKeyInterpolation.LINEAR)
                    prev = val; keyed += 1
        log("face keys:", keyed, "missing channels:", missing[:20])
    EAL.save_asset(SUB)

    # ---- into every master sequence ----
    added = []
    for a in EAL.list_assets("/Game/DT/Seq", recursive=False):
        m = unreal.load_asset(a.split(".")[0])
        if not isinstance(m, unreal.LevelSequence):
            continue
        # remove only THIS player's subsequence (several MetaHumans share the master sequences: one sub track each)
        for t in m.get_tracks():
            if isinstance(t, unreal.MovieSceneSubTrack) and not isinstance(t, unreal.MovieSceneCinematicShotTrack):
                secs = list(t.get_sections())
                mine = [x for x in secs if x.get_sequence() is None or x.get_sequence().get_path_name().split(".")[0] == SUB]
                if mine and len(mine) == len(secs):
                    m.remove_track(t)
                else:
                    for x in mine:
                        t.remove_section(x)
        st = m.add_track(unreal.MovieSceneSubTrack)
        ss = st.add_section(); ss.set_sequence(seq); ss.set_range(0, n)
        EAL.save_asset(m.get_path_name()); added.append(m.get_name())
    log("SCENE OK; subsequence in", added)
except Exception:
    log("SCENE FAILED\n" + traceback.format_exc())

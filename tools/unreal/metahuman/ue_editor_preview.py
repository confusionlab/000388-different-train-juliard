"""Editor-preview check (round 4): do the garments, shoes and body follow Sequencer when a sequence is scrubbed IN THE EDITOR (not only in
Movie Render Queue)? Opens a sequence in the Sequencer editor, sets the time to a few frames and reads, per frame: every garment cache's
animation time (Sequencer drives it through TickAtThisTime), the CoachRig / MetaHuman / shoe actor locations and the feet sockets.
    mh.ps1 ue_editor_preview.py -Timeout 600 -Set "MH_PREVIEW_SEQ=/Game/DT/Seq/SEQ_Warm_Close;MH_PREVIEW_OUT=T:/unreal/metahuman/r4/editor_preview.json"
Nothing is saved (the level is not marked for saving; the sequence is closed again)."""
import json, os, sys, traceback
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import unreal
from mh_common import *

LES = unreal.get_editor_subsystem(unreal.LevelEditorSubsystem)
EAS = unreal.get_editor_subsystem(unreal.EditorActorSubsystem)
LSE = unreal.LevelSequenceEditorBlueprintLibrary
SEQ = os.environ.get("MH_PREVIEW_SEQ", "/Game/DT/Seq/SEQ_Warm_Close")
OUT = os.environ.get("MH_PREVIEW_OUT", f"{WORK}/r4/editor_preview.json")
FR = [int(x) for x in os.environ.get("MH_PREVIEW_FRAMES", "0,120,400,660,1100,1500").split(",")]
MAP = os.environ.get("MH_PREVIEW_MAP", "/Game/DT/Maps/DT_Main")


def v3(v):
    return [round(v.x, 3), round(v.y, 3), round(v.z, 3)]


try:
    LES.load_level(MAP)
    seq = unreal.load_asset(SEQ)
    LSE.open_level_sequence(seq)
    acts = {a.get_actor_label(): a for a in EAS.get_all_level_actors()}
    mh = acts.get("MH_" + PV)
    gcs = [a for l, a in acts.items() if l.startswith("MH_" + PV + "_cloth_") and isinstance(a, unreal.GeometryCacheActor)]
    shoes = acts.get("MH_" + PV + "_cloth_shoes")
    rig = acts.get("CoachRig")
    out = {"seq": SEQ, "frames": {}, "attach": {}}
    for a in gcs + [mh, shoes]:
        if a:
            p = a.get_attach_parent_actor()
            out["attach"][a.get_actor_label()] = p.get_actor_label() if p else None
    for a in gcs:
        out["attach"][a.get_actor_label() + ".running"] = bool(a.get_geometry_cache_component().get_editor_property("running"))
    body = next((c for c in mh.get_components_by_class(unreal.SkeletalMeshComponent) if c.get_name() == "Body"), None) if mh else None
    for f in FR:
        LSE.set_current_time(f)
        for fn in ("force_update", "refresh_current_level_sequence"):
            if hasattr(LSE, fn):
                try:
                    getattr(LSE, fn)()
                except Exception:
                    pass
        r = {"seq_time": LSE.get_current_time()}
        for a in gcs:
            c = a.get_geometry_cache_component()
            r[a.get_actor_label()] = {"anim_time": round(c.get_animation_time(), 4), "elapsed": round(c.get_elapsed_time(), 4), "playing": c.is_playing(),
                                      "loc": v3(a.get_actor_location())}
        if rig: r["CoachRig"] = v3(rig.get_actor_location())
        if mh: r["MH"] = v3(mh.get_actor_location())
        if shoes: r["shoes"] = v3(shoes.get_actor_location())
        if body:
            for s in ("foot_l", "foot_r", "hand_l"):
                r[s] = v3(body.get_socket_location(s))
                if shoes:                                    # the foot in the shoe actor's own frame: constant = the shoes follow the feet
                    r[s + "_in_shoes"] = v3(shoes.get_actor_transform().inverse_transform_location(body.get_socket_location(s)))
        out["frames"][f] = r
        log("PREVIEW f", f, json.dumps(r)[:400])
    LSE.close_level_sequence()
    json.dump(out, open(OUT, "w"), indent=1)
    log("PREVIEW OK", OUT, json.dumps(out["attach"]))
except Exception:
    log("PREVIEW FAILED\n" + traceback.format_exc())

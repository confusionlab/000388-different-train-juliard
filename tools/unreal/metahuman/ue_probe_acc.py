"""Accessory probe (characters round 4): where do MH_<p>_acc_* actors sit while a carriage sequence plays, relative to the bones
they should follow? Opens the sequence in Sequencer, sets a few frames, logs each accessory's world bounds, its attach parent /
socket, and the world positions of head / neck_01 / spine_04 / spine_05 / clavicles of MH_<p>'s Body + the Face 'head' socket.
Also lists every material on the accessory meshes and any other actor whose label contains the player name.
    mh.ps1 ue_probe_acc.py -NoLock -Timeout 600 -Set "MH_PLAYER=viola_right;MH_PREVIEW_SEQ=/Game/DT/Seq/SEQ_Warm_Aisle"
Nothing is saved."""
import json, os, sys, traceback
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import unreal
from mh_common import *

LES = unreal.get_editor_subsystem(unreal.LevelEditorSubsystem)
EAS = unreal.get_editor_subsystem(unreal.EditorActorSubsystem)
LSE = unreal.LevelSequenceEditorBlueprintLibrary
SEQ = os.environ.get("MH_PREVIEW_SEQ", "/Game/DT/Seq/SEQ_Warm_Aisle")
OUT = os.environ.get("MH_PREVIEW_OUT", f"{WORK}/logs/probe_acc_{PV}.json")
FR = [int(x) for x in os.environ.get("MH_PREVIEW_FRAMES", "0,660").split(",")]
MAP = os.environ.get("MH_PREVIEW_MAP", "/Game/DT/Maps/DT_Main")
BONES = ["head", "neck_01", "neck_02", "spine_05", "spine_04", "clavicle_l", "clavicle_r"]


def v3(v):
    return [round(v.x, 2), round(v.y, 2), round(v.z, 2)]


try:
    LES.load_level(MAP)
    acts = {a.get_actor_label(): a for a in EAS.get_all_level_actors()}
    out = {"seq": SEQ, "actors": {}, "frames": {}}
    for l, a in acts.items():
        if PV in l:
            p = a.get_attach_parent_actor()
            info = {"class": a.get_class().get_name(), "parent": p.get_actor_label() if p else None,
                    "socket": str(a.get_attach_parent_socket_name()), "hidden": a.is_hidden_ed()}
            if isinstance(a, unreal.StaticMeshActor):
                c = a.static_mesh_component
                sm = c.get_editor_property("static_mesh")
                info["mesh"] = sm.get_path_name() if sm else None
                info["mats"] = [m.get_path_name() if m else None for m in c.get_materials()]
            out["actors"][l] = info
    log("PROBE actors", json.dumps(out["actors"])[:3000])
    seq = unreal.load_asset(SEQ)
    LSE.open_level_sequence(seq)
    mh = acts.get("MH_" + PV)
    comps = {c.get_name(): c for c in mh.get_components_by_class(unreal.SkeletalMeshComponent)} if mh else {}
    log("PROBE comps", list(comps.keys()))
    for f in FR:
        LSE.set_current_time(f)
        for fn in ("force_update", "refresh_current_level_sequence"):
            if hasattr(LSE, fn):
                try: getattr(LSE, fn)()
                except Exception: pass
        r = {}
        for l, a in acts.items():
            if l.startswith("MH_" + PV + "_acc_"):
                o, e = a.get_actor_bounds(False)
                p = a.get_attach_parent_actor()
                r[l] = {"center": v3(o), "extent": v3(e), "loc": v3(a.get_actor_location()),
                        "parent": p.get_actor_label() if p else None, "socket": str(a.get_attach_parent_socket_name())}
        for cn in ("Body", "Face"):
            c = comps.get(cn)
            if c is None:
                continue
            for b in BONES:
                if c.does_socket_exist(b):
                    r[f"{cn}.{b}"] = v3(c.get_socket_location(b))
        for l, a in acts.items():
            if isinstance(a, unreal.CineCameraActor):
                cc = a.get_cine_camera_component()
                r["cam:" + l] = {"loc": v3(cc.get_world_location()), "rot": [round(x, 3) for x in (cc.get_world_rotation().roll, cc.get_world_rotation().pitch, cc.get_world_rotation().yaw)],
                                 "fov": round(cc.get_editor_property("field_of_view"), 3), "aspect": round(cc.get_editor_property("aspect_ratio"), 4)}
        old = acts.get(PV)
        if old:
            o, e = old.get_actor_bounds(False)
            r["old_actor"] = {"center": v3(o), "extent": v3(e)}
        out["frames"][f] = r
        log("PROBE f", f, json.dumps(r)[:3000])
    LSE.close_level_sequence()
    json.dump(out, open(OUT, "w"), indent=1)
    log("PROBE ACC OK", OUT)
except Exception:
    log("PROBE ACC FAILED\n" + traceback.format_exc())

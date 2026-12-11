"""[look] read-only diagnosis in the MH project: body / face materials of the MetaHuman blueprints and of the DT_Main actors,
garment cache slots, instrument slots. Writes T:/unreal/musician/look/diag/ue_diag.json. Nothing is saved.
    powershell -File tools/unreal/metahuman/mh.ps1 ../look/ue_look_diag.py -Cmd"""
import json, os, sys, traceback
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "metahuman"))
import unreal
from mh_common import log, ROOT, EAL
OUT = os.environ.get("LK_OUT", "T:/unreal/musician/look/diag/ue_diag.json")
SDS = unreal.get_engine_subsystem(unreal.SubobjectDataSubsystem)
R = {}
def nm(o): return o.get_path_name() if o else None
def comp_mats(c):
    out = {}
    try:
        names = [str(n) for n in c.get_material_slot_names()]
    except Exception:
        names = []
    for i in range(c.get_num_materials()):
        out[f"{i}:{names[i] if i < len(names) else ''}"] = nm(c.get_material(i))
    return out
try:
    for p in ("cellist", "violin_right", "violin_left", "viola_right"):
        bp = unreal.load_asset(f"{ROOT}/built/MHC_{p}/BP_MHC_{p}")
        d = {}
        if bp:
            for h in SDS.k2_gather_subobject_data_for_blueprint(bp):
                o = unreal.SubobjectDataBlueprintFunctionLibrary.get_object(SDS.k2_find_subobject_data_from_handle(h))
                if o and o.get_name().replace("_GEN_VARIABLE", "") in ("Body", "Face", "Torso", "Legs", "Feet"):
                    e = {"override": [nm(x) for x in (o.get_editor_property("override_materials") or [])]}
                    try:
                        skm = o.get_editor_property("skeletal_mesh_asset")
                        e["mesh"] = nm(skm); e["mesh_mats"] = [nm(s.material_interface) for s in skm.materials]
                    except Exception as ex: e["err"] = str(ex)
                    try: e["pp_disabled"] = o.get_editor_property("disable_post_process_blueprint")
                    except Exception: pass
                    d[o.get_name()] = e
        R["bp_" + p] = d
    unreal.EditorLoadingAndSavingUtils.load_map("/Game/DT/Maps/DT_Main")
    EAS = unreal.get_editor_subsystem(unreal.EditorActorSubsystem)
    acts = {}
    for a in EAS.get_all_level_actors():
        lab = a.get_actor_label()
        if not (lab.startswith("MH_") or "BP_MHC" in lab or "cloth" in lab):
            continue
        e = {"class": a.get_class().get_name(), "hidden": a.is_hidden_ed()}
        for c in a.get_components_by_class(unreal.MeshComponent):
            k = c.get_name()
            e[k] = comp_mats(c)
            if isinstance(c, unreal.GeometryCacheComponent):
                e[k + "_gc"] = nm(c.get_editor_property("geometry_cache"))
            if isinstance(c, unreal.SkeletalMeshComponent):
                try: e[k + "_mesh"] = nm(c.get_editor_property("skeletal_mesh_asset"))
                except Exception: pass
        acts[lab] = e
    R["actors"] = acts
    log("LOOK DIAG OK", len(acts))
except Exception:
    R["error"] = traceback.format_exc(); log("LOOK DIAG FAILED", R["error"][-400:])
os.makedirs(os.path.dirname(OUT), exist_ok=True)
json.dump(R, open(OUT, "w"), indent=1)

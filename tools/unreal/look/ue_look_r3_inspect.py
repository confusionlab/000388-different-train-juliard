"""[look r3] read-only inventory: groom components (asset, rendering / geometry settings) and the parameter names + values of the hair,
eyelash and face-skin materials on the four scene MetaHumans in DT_Main (nothing saved). -> T:/unreal/musician/look/r3/ue_r3_inspect.json"""
import json, os, sys, traceback
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "metahuman"))
import unreal
from mh_common import log
MEL = unreal.MaterialEditingLibrary
R = {}


def plain(v):
    try:
        if isinstance(v, (int, float, bool, str)) or v is None: return v
        if isinstance(v, unreal.Object): return v.get_path_name()
        if isinstance(v, (unreal.LinearColor,)): return [v.r, v.g, v.b, v.a]
        if hasattr(v, "export_text"): return v.export_text()
    except Exception: pass
    return str(v)


def mat_params(mi):
    out = {"path": mi.get_path_name(), "sc": {}, "vec": {}}
    try:
        for n in MEL.get_scalar_parameter_names(mi): out["sc"][str(n)] = MEL.get_material_instance_scalar_parameter_value(mi, n) if isinstance(mi, unreal.MaterialInstance) else None
        for n in MEL.get_vector_parameter_names(mi):
            out["vec"][str(n)] = plain(MEL.get_material_instance_vector_parameter_value(mi, n)) if isinstance(mi, unreal.MaterialInstance) else None
    except Exception as e: out["err"] = str(e)
    return out


try:
    unreal.EditorLoadingAndSavingUtils.load_map("/Game/DT/Maps/DT_Main")
    for a in unreal.get_editor_subsystem(unreal.EditorActorSubsystem).get_all_level_actors():
        if not a.get_actor_label().startswith("MH_") or "_instrument" in a.get_actor_label() or "_bow" in a.get_actor_label() or "_chair" in a.get_actor_label(): continue
        A = R.setdefault(a.get_actor_label(), {"class": a.get_class().get_name(), "grooms": {}, "mats": {}})
        for g in a.get_components_by_class(unreal.GroomComponent):
            ga = g.get_editor_property("groom_asset"); d = {"asset": ga.get_path_name() if ga else None}
            try:
                d["binding"] = plain(g.get_editor_property("binding_asset"))
                if ga:
                    for i, hg in enumerate(ga.get_editor_property("hair_groups_rendering")):
                        d[f"rendering_{i}"] = plain(hg)
                    for i, hg in enumerate(ga.get_editor_property("hair_groups_info")):
                        d[f"info_{i}"] = plain(hg)
                    for i, hg in enumerate(ga.get_editor_property("hair_groups_interpolation")):
                        d[f"interp_{i}"] = plain(hg)
                    for i, hg in enumerate(ga.get_editor_property("hair_groups_lod")):
                        d[f"lod_{i}"] = plain(hg)
            except Exception as e: d["err"] = str(e)
            for k in range(g.get_num_materials()):
                m = g.get_material(k)
                if m: d[f"mat_{k}"] = mat_params(m)
            A["grooms"][g.get_name()] = d
        for c in a.get_components_by_class(unreal.SkeletalMeshComponent):
            if c.get_name() not in ("Face", "Body"): continue
            for k in range(c.get_num_materials()):
                m = c.get_material(k)
                if m and any(t in m.get_name() for t in ("Face_Clothed", "LK_Body", "Eyelash", "Eye")) and f"{c.get_name()}:{m.get_name()}" not in A["mats"]:
                    A["mats"][f"{c.get_name()}:{k}:{m.get_name()}"] = mat_params(m)
    os.makedirs("T:/unreal/musician/look/r3", exist_ok=True)
    json.dump(R, open("T:/unreal/musician/look/r3/ue_r3_inspect.json", "w"), indent=1)
    log("LOOK R3 INSPECT OK", list(R))
except Exception:
    log("LOOK R3 INSPECT FAILED", traceback.format_exc())

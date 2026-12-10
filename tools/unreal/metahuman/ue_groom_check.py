"""List the groom components of every MetaHuman blueprint variant (groom, binding, binding target / source mesh, attach parent) ->
<work>/logs/groom_check.json - checks that grooms follow the animated face in renders.   mh.ps1 ue_groom_check.py -Cmd"""
import json, os, sys, traceback
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import unreal
from mh_common import *
SDS = unreal.get_engine_subsystem(unreal.SubobjectDataSubsystem)
out = {}
try:
    for p in ("cellist", "violin_right", "violin_left", "viola_right"):
        for suf in ("", "_Clothed", "_Hat"):
            bp = unreal.load_asset(f"{ROOT}/built/MHC_{p}/BP_MHC_{p}{suf}")
            if bp is None: continue
            rec = {}
            for h in SDS.k2_gather_subobject_data_for_blueprint(bp):
                o = unreal.SubobjectDataBlueprintFunctionLibrary.get_object(SDS.k2_find_subobject_data_from_handle(h))
                if isinstance(o, unreal.GroomComponent):
                    b = o.get_editor_property("binding_asset")
                    rec[o.get_name()] = {"groom": str(o.get_editor_property("groom_asset").get_name()) if o.get_editor_property("groom_asset") else None,
                                         "binding": b.get_path_name() if b else None,
                                         "target": b.get_editor_property("target_skeletal_mesh").get_path_name() if b and b.get_editor_property("target_skeletal_mesh") else None,
                                         "source": b.get_editor_property("source_skeletal_mesh").get_path_name() if b and b.get_editor_property("source_skeletal_mesh") else None,
                                         "attach": str(o.get_attach_parent().get_name()) if o.get_attach_parent() else None}
            out[f"{p}{suf}"] = rec
    json.dump(out, open(f"{WORK}/logs/groom_check.json", "w"), indent=1)
    log("GROOM CHECK OK")
except Exception:
    log("GROOM CHECK FAILED\n" + traceback.format_exc())

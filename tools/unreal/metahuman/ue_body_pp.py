"""Switch ONLY the body post-process anim BP (RigLogic body correctives) on a MetaHuman blueprint, nothing else (materials stay).
    mh.ps1 ue_body_pp.py -Cmd -Set "MH_BODY_PP=1|0;MH_BODY_BPS=BP_MHC_cellist_Hat"      (1 = correctives ON at render time)
(ue_body_clothed.py switches it OFF unless MH_BODY_PP=1; a runtime toggle in a -game run breaks the sequencer anim instance.)"""
import os, sys, traceback
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import unreal
from mh_common import *
SDS = unreal.get_engine_subsystem(unreal.SubobjectDataSubsystem)
BASE = f"{ROOT}/built/MHC_{PV}"
try:
    on = os.environ.get("MH_BODY_PP", "1") == "1"
    for bpn in os.environ.get("MH_BODY_BPS", f"BP_MHC_{PV}_Hat").split(","):
        bp = unreal.load_asset(f"{BASE}/{bpn}")
        for h in SDS.k2_gather_subobject_data_for_blueprint(bp):
            o = unreal.SubobjectDataBlueprintFunctionLibrary.get_object(SDS.k2_find_subobject_data_from_handle(h))
            if o and o.get_name().replace("_GEN_VARIABLE", "") == "Body":
                o.set_editor_property("disable_post_process_blueprint", not on)
                log("body post-process", "ON" if on else "OFF", "on", bpn)
        unreal.BlueprintEditorLibrary.compile_blueprint(bp); EAL.save_asset(bp.get_path_name(), only_if_is_dirty=False)
    log("BODY PP OK")
except Exception:
    log("BODY PP FAILED\n" + traceback.format_exc())

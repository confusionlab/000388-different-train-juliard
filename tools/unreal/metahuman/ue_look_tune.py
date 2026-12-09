"""Material-instance tuning of the assembled character from <work>/look/<player>_materials.json:
  {"<folder>/<MI name>": {"scalar": {"Param": 1.0}, "vector": {"Param": [r, g, b, a]}}}   (folders under /Game/MH/built/MHC_<player>/)
Always writes <work>/look/<player>_material_params.json: every instance with its parent's parameter names and current values.   mh.ps1 ue_look_tune.py -Cmd"""
import json, os, sys, traceback
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import unreal
from mh_common import *
MEL = unreal.MaterialEditingLibrary
try:
    base = f"{ROOT}/built/MHC_{PV}"
    f = f"{WORK}/look/{PLAYER}_materials.json"
    want = json.load(open(f)) if os.path.exists(f) else {}
    dump = {}
    for a in EAL.list_assets(base, recursive=True):
        mi = unreal.load_asset(a.split(".")[0])
        if not isinstance(mi, unreal.MaterialInstanceConstant):
            continue
        key = mi.get_path_name().split(".")[0].replace(base + "/", "")
        bm = mi.get_base_material()
        d = {"parent": mi.parent.get_name() if mi.parent else None, "scalar": {}, "vector": {}}
        for n in MEL.get_scalar_parameter_names(bm):
            n = str(n)
            if not n.startswith("head_"):
                d["scalar"][n] = round(MEL.get_material_instance_scalar_parameter_value(mi, n), 4)
        for n in MEL.get_vector_parameter_names(bm):
            c = MEL.get_material_instance_vector_parameter_value(mi, str(n))
            d["vector"][str(n)] = [round(v, 4) for v in (c.r, c.g, c.b, c.a)]
        dump[key] = d
        w = want.get(key) or want.get(mi.get_name())
        if w:
            for n, v in w.get("scalar", {}).items():
                ok = MEL.set_material_instance_scalar_parameter_value(mi, n, float(v)); log("set", key, n, v, ok)
            for n, v in w.get("vector", {}).items():
                ok = MEL.set_material_instance_vector_parameter_value(mi, n, unreal.LinearColor(*v)); log("set", key, n, v, ok)
            MEL.update_material_instance(mi); EAL.save_asset(mi.get_path_name())
    json.dump(dump, open(f"{WORK}/look/{PLAYER}_material_params.json", "w"), indent=1)
    log("TUNE OK", len(dump), "instances")
except Exception:
    log("TUNE FAILED\n" + traceback.format_exc())

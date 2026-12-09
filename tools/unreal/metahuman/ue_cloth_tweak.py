"""Quick garment material tweaks on existing instances (no re-import).   mh.ps1 ue_cloth_tweak.py -Cmd -Set "MH_TWEAK=<json>"
MH_TWEAK = {"MI_cloth_tulle": {"scalars": {...}, "textures": {"NetNormal": "/Engine/EngineMaterials/FlatNormal"}}, ...}"""
import json, os, sys, traceback
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import unreal
from mh_common import *
MEL = unreal.MaterialEditingLibrary
try:
    tw = json.loads(os.environ["MH_TWEAK"]) if os.environ.get("MH_TWEAK", "").startswith("{") else json.load(open(os.environ["MH_TWEAK"]))
    for name, d in tw.items():
        p = f"{ROOT}/{PV}/cloth/mat/{name}"
        mi = unreal.load_asset(p)
        for k, v in d.get("scalars", {}).items(): MEL.set_material_instance_scalar_parameter_value(mi, k, float(v))
        for k, v in d.get("vectors", {}).items(): MEL.set_material_instance_vector_parameter_value(mi, k, unreal.LinearColor(*v))
        for k, v in d.get("textures", {}).items(): MEL.set_material_instance_texture_parameter_value(mi, k, unreal.load_asset(v))
        MEL.update_material_instance(mi); EAL.save_asset(p)
        log("tweak", name, d)
    log("TWEAK OK")
except Exception:
    log("TWEAK FAILED\n" + traceback.format_exc())

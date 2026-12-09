"""Probe the MetaHuman body material chain.   mh.ps1 ue_probe_bodymat.py -Cmd"""
import os, sys, traceback
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import unreal
from mh_common import *
MEL = unreal.MaterialEditingLibrary
try:
    mi = unreal.load_asset(f"{ROOT}/built/MHC_{PV}/Body/Materials/MI_Body_Baked_VT")
    chain = []; p = mi
    while isinstance(p, unreal.MaterialInstance):
        chain.append(p.get_path_name()); p = p.get_editor_property("parent")
    base = p
    log("BODY chain", chain, "base", base.get_path_name())
    for k in ("use_material_attributes", "blend_mode", "shading_model", "two_sided"):
        try: log("BASE", k, base.get_editor_property(k))
        except Exception as e: log("BASE", k, "n/a", e)
    for prop in ("MP_BASE_COLOR", "MP_ROUGHNESS", "MP_OPACITY_MASK", "MP_MATERIAL_ATTRIBUTES", "MP_SPECULAR"):
        try:
            n = MEL.get_material_property_input_node(base, getattr(unreal.MaterialProperty, prop))
            o = MEL.get_material_property_input_node_output_name(base, getattr(unreal.MaterialProperty, prop)) if n else None
            log("PIN", prop, n.get_class().get_name() if n else None, o)
        except Exception as e:
            log("PIN", prop, "err", str(e)[:120])
    log("num expressions", MEL.get_num_material_expressions(base))
    try:
        log("substrate", unreal.SystemLibrary.get_console_variable_int_value("r.Substrate"))
    except Exception as e:
        log("substrate cvar", e)
except Exception:
    log("PROBE FAILED\n" + traceback.format_exc())

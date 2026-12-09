"""Probe the garment materials' usage flags / blend modes.   mh.ps1 ue_probe_mat.py -Cmd"""
import os, sys, traceback
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import unreal
from mh_common import *
try:
    for n in ("M_cloth_fabric", "M_cloth_tulle", "M_cloth_tights", "M_cloth_leather"):
        m = unreal.load_asset(f"{ROOT}/{PV}/cloth/mat/{n}")
        props = {}
        for k in ("used_with_geometry_cache", "used_with_skeletal_mesh", "blend_mode", "shading_model", "two_sided"):
            try: props[k] = str(m.get_editor_property(k))
            except Exception as e: props[k] = "n/a " + str(e)[:60]
        log("MAT", n, props)
    gc = unreal.load_asset(f"{ROOT}/{PV}/cloth/GC_{PV}_blouse")
    log("GC blouse materials", [m.get_path_name() if m else None for m in gc.get_editor_property("materials")])
except Exception:
    log("PROBE FAILED\n" + traceback.format_exc())

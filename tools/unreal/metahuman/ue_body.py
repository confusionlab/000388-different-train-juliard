"""Body of the MetaHuman: parametric constraints from <work>/body/<player>_body.json -> character asset, skeletal meshes, FBX.

  mh.ps1 ue_body.py [-Set "MH_PLAYER=cellist;MH_VARIANT=B"]
Reads  {"constraints": {"Height": 150.0, "Across Shoulder": 31.0, ...}}   (names as in the Creator UI; cm)
Writes /Game/MH/<player>/geo/MHC_<player>_Body|_Head (skeletal meshes), <work>/body/<player>_mh_body.fbx, _mh_head.fbx and
<work>/body/<player>_body_result.json (every measurement of the resulting body with its allowed range).
"""
import json, os, sys, traceback
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import unreal
from mh_common import *

try:
    ch = character()
    with Editing(ch) as s:
        res = apply_body(ch, s)
        json.dump(res, open(f"{WORK}/body/{PV}_body_result.json", "w"), indent=1)
        log("body:", {k: v["value"] for k, v in res.items()})
        export_geometry(ch)
    EAL.save_asset(ch.get_path_name(), only_if_is_dirty=False)
    EAL.save_directory(ROOT, only_if_is_dirty=True, recursive=True)
    log("BODY OK")
except Exception:
    log("BODY FAILED\n" + traceback.format_exc())

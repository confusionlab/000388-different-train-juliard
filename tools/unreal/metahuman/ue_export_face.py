"""Export the ASSEMBLED face skeletal mesh (what renders, after auto-rig + build) to <work>/body/<p>_built_face.fbx.   mh.ps1 ue_export_face.py -Cmd"""
import os, sys, traceback
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import unreal
from mh_common import *
try:
    skm = unreal.load_asset(f"{ROOT}/built/MHC_{PV}/Face/SKM_MHC_{PV}_FaceMesh")
    export_fbx(skm, f"{WORK}/body/{PV}_built_face.fbx")
    log("EXPORT FACE OK", [str(m.material_slot_name) for m in skm.materials])
except Exception:
    log("EXPORT FACE FAILED\n" + traceback.format_exc())

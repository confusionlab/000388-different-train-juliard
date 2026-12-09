"""Export the ASSEMBLED body skeletal mesh (what renders) to <work>/body/<p>_built_body.fbx (garment fit check).   mh.ps1 ue_export_body.py"""
import os, sys, traceback
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import unreal
from mh_common import *
try:
    skm = unreal.load_asset(f"{ROOT}/built/MHC_{PV}/Body/SKM_MHC_{PV}_BodyMesh")
    export_fbx(skm, f"{WORK}/body/{PV}_built_body.fbx")
    log("EXPORT BODY OK", [str(m.material_slot_name) for m in skm.materials])
except Exception:
    log("EXPORT BODY FAILED\n" + traceback.format_exc())

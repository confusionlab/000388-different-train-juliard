"""Delete test MetaHuman characters and their built folders:  mh.ps1 ue_del.py -Cmd -Set "MH_DEL=MHC_viola_right_T,MHC_viola_right_D" """
import os, sys, traceback
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import unreal
from mh_common import *
try:
    for n in [x for x in os.environ.get("MH_DEL", "").split(",") if x]:
        for p in (f"{ROOT}/built/{n}", f"{ROOT}/{n[4:]}" if n.startswith("MHC_") else ""):
            if p and EAL.does_directory_exist(p):
                log("delete dir", p, EAL.delete_directory(p))
        if EAL.does_asset_exist(f"{ROOT}/{n}"):
            log("delete", n, EAL.delete_asset(f"{ROOT}/{n}"))
    log("DEL OK")
except Exception:
    log("DEL FAILED\n" + traceback.format_exc())

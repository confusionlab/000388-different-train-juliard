"""Duplicate a MetaHuman character asset: mh.ps1 ue_dup.py -Cmd -Set "MH_SRC=MHC_cellist_B;MH_DST=MHC_cellist_C" """
import os, sys, traceback
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import unreal
from mh_common import *
try:
    src, dst = os.environ["MH_SRC"], os.environ["MH_DST"]
    if EAL.does_asset_exist(f"{ROOT}/{dst}"):
        EAL.delete_asset(f"{ROOT}/{dst}")
    a = EAL.duplicate_asset(f"{ROOT}/{src}", f"{ROOT}/{dst}")
    EAL.save_asset(f"{ROOT}/{dst}", only_if_is_dirty=False)
    log("DUP OK", src, "->", a.get_path_name())
except Exception:
    log("DUP FAILED\n" + traceback.format_exc())

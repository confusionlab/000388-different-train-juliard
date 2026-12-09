"""Measure the hat's transform relative to the face 'head' socket on a fresh actor in the reference pose -> <work>/hair/hat_attach.json
  mh.ps1 ue_hat_measure.py      (re-run after a rebuild that changes the head)"""
import os, sys, traceback
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import unreal
from mh_common import *
import mh_dress
try:
    if os.path.exists(mh_dress.ATTACH):
        os.remove(mh_dress.ATTACH)
    a = mh_dress.EAS.spawn_actor_from_object(unreal.load_asset(f"{ROOT}/built/MHC_{PV}/BP_MHC_{PV}"), unreal.Vector(0, 0, 0), unreal.Rotator(0, 0, 0))
    rel = mh_dress._rel_from_ref(mh_dress.comps(a)["Face"])
    log("HAT MEASURE OK", rel)
except Exception:
    log("HAT MEASURE FAILED\n" + traceback.format_exc())

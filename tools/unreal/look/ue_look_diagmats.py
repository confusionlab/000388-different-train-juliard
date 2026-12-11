"""[look] diagnostic materials: /Game/Look/Diag/M_LK_Flat (unlit, two-sided, emissive = Color param)."""
import os, sys, traceback
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "metahuman"))
import unreal
from mh_common import log
from lk_mat import *
try:
    g = G("/Game/Look/Diag/M_LK_Flat", unreal.MaterialShadingModel.MSM_UNLIT, two_sided=True)
    g.out(g.vector("Color", (1, 0, 1)), MP.MP_EMISSIVE_COLOR)
    g.done()
    log("LOOK DIAGMATS OK")
except Exception:
    log("LOOK DIAGMATS FAILED", traceback.format_exc())

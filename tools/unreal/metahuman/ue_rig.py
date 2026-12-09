"""Epic MetaHuman service: auto-rig the face (joints + blend shapes) and download the texture sources.

  mh.ps1 ue_rig.py [-Set "MH_CHAR=MHC_cellist;MH_STEPS=rig,textures"]
Needs the Epic sign-in: with an expired token the engine opens the Epic account page in the default browser (device-code flow, 10 minutes).
"""
import os, sys, traceback
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import unreal
from mh_common import *

try:
    ch = character(os.environ.get("MH_CHAR") or None, create=False)
    steps = os.environ.get("MH_STEPS", "rig").split(",")
    with Editing(ch) as s:
        if "rig" in steps:
            rq = unreal.MetaHumanCharacterAutoRiggingRequestParams()
            rq.blocking = True
            rq.report_progress = False
            rq.rig_type = unreal.MetaHumanRigType.JOINTS_AND_BLEND_SHAPES
            log("auto-rig request for", ch.get_name(), "...")
            s.request_auto_rigging(ch, rq)
            log("auto-rig returned; can build:", s.can_build_meta_human(ch, True))
        if "textures" in steps:
            tq = unreal.MetaHumanCharacterTextureRequestParams()
            tq.blocking = True
            tq.report_progress = False
            log("texture sources request ...")
            s.request_texture_sources(ch, tq)
            log("textures returned; high-res:", ch.has_high_resolution_textures)
    EAL.save_asset(ch.get_path_name(), only_if_is_dirty=False)
    log("RIG DONE")
except Exception:
    log("RIG FAILED\n" + traceback.format_exc())

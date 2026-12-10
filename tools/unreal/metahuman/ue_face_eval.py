"""Face evaluation settings of a character (characters round 4): GlobalDelta / HighFrequencyDelta / HeadScale, then export the head / body FBX
(<work>/body/<pv>_mh_head.fbx) so the geometry can be compared. Use on a duplicate (ue_dup.py) to test before touching the real character.
    mh.ps1 ue_face_eval.py -NoLock -Set "MH_PLAYER=viola_right;MH_VARIANT=T;MH_FACE_EVAL=HighFrequencyDelta=1.0"
MH_FACE_EVAL empty = only log the current values and the model coefficient count, and export."""
import json, os, sys, traceback
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import unreal
from mh_common import *

try:
    ch = character(create=False)
    with Editing(ch) as s:
        fe = ch.get_editor_property("face_evaluation_settings")
        log("face eval before", ch.get_name(), fe.export_text(), "coefficients", len(s.get_face_model_coefficients(ch)))
        want = os.environ.get("MH_FACE_EVAL", "")
        if want:
            for kv in want.split(","):
                k, v = kv.split("=")
                fe.set_editor_property({"GlobalDelta": "global_delta", "HighFrequencyDelta": "high_frequency_delta", "HeadScale": "head_scale"}[k], float(v))
            ch.set_editor_property("face_evaluation_settings", fe)
            for fn in ("commit_face_evaluation_settings", "commit_face_state"):
                f = getattr(s, fn, None)
                if f:
                    try:
                        f(ch) if fn == "commit_face_state" else f(ch, fe)
                        log("committed via", fn)
                    except Exception as e:
                        log(fn, "failed:", str(e)[:200])
        log("face eval after", ch.get_editor_property("face_evaluation_settings").export_text())
        export_geometry(ch)
    EAL.save_asset(ch.get_path_name(), only_if_is_dirty=False)
    log("FACE EVAL OK", ch.get_name())
except Exception:
    log("FACE EVAL FAILED\n" + traceback.format_exc())

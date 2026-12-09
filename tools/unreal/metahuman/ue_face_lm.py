"""Face sculpt landmarks of a character: optionally move them (MH_LM_APPLY = JSON {"indices": [...], "deltas": [[x, y, z] cm, Unreal axes]}),
then write the 79 landmark positions to <work>/head/<pv>_lm79.json and export the head / body FBX.
  mh.ps1 ue_face_lm.py -Set "MH_VARIANT=A[;MH_LM_APPLY=T:/.../deltas.json][;MH_RESET=1]"
"""
import json, os, sys, traceback
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import unreal
from mh_common import *

try:
    ch = character()
    with Editing(ch) as s:
        if os.environ.get("MH_BODY", "1") == "1":
            apply_body(ch, s)
        f = os.environ.get("MH_LM_APPLY")
        if f:
            d = json.load(open(f))
            s.translate_face_landmarks(character=ch, landmark_indices=[int(i) for i in d["indices"]], deltas=[unreal.Vector(*v) for v in d["deltas"]])
            s.commit_face_state(character=ch)
            log("moved", len(d["indices"]), "landmarks")
        lm = s.get_face_landmarks(character=ch)
        json.dump([[p.x, p.y, p.z] for p in lm], open(f"{WORK}/head/{PV}_lm79.json", "w"))
        export_geometry(ch)
    EAL.save_asset(ch.get_path_name(), only_if_is_dirty=False)
    log("LM OK", ch.get_name(), len(lm))
except Exception:
    log("LM FAILED\n" + traceback.format_exc())

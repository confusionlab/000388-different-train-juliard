"""Probe: the character's palette collection API (slots / items / selections) and makeup enums.   mh.ps1 ue_probe_coll.py -Cmd"""
import os, sys, traceback
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import unreal
from mh_common import *
try:
    ch = character(create=False)
    col = ch.internal_collection
    log("COLL methods", [m for m in dir(col) if not m.startswith("_")])
    log("INST methods", [m for m in dir(col.default_instance) if not m.startswith("_")])
    for slot in ("Eyebrows", "Peachfuzz", "Hair", "Eyelashes"):
        try:
            keys = col.get_item_keys_for_slot(slot); log("slot", slot, [str(k) for k in keys])
        except Exception as e:
            log("slot", slot, "err", e)
    log("selections", [str(s) for s in col.default_instance.get_slot_selections_data()] if hasattr(col.default_instance, "get_slot_selections_data") else "n/a")
    log("LIPS makeup types", [m for m in dir(unreal.MetaHumanCharacterLipsMakeupType) if m.isupper()])
    mk = ch.makeup_settings
    log("lips makeup props", [p for p in dir(mk.lips) if not p.startswith("_")])
    log("lips accent props", [p for p in dir(ch.skin_settings.accents.lips) if not p.startswith("_")])
    log("lips makeup now", {p: str(getattr(mk.lips, p)) for p in dir(mk.lips) if not p.startswith("_") and not callable(getattr(mk.lips, p))})
except Exception:
    log("PROBE FAILED\n" + traceback.format_exc())

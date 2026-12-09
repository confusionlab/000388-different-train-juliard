"""Writes the animatable controls of the MetaHuman face control board (name, type, limits) to <work>/face/controls.json."""
import json, os, sys, traceback
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import unreal
from mh_common import *

try:
    rig = unreal.load_asset("/MetaHumanCharacter/Face/Face_ControlBoard_CtrlRig")
    h = rig.hierarchy if hasattr(rig, "hierarchy") else rig.get_editor_property("hierarchy")
    out = []
    for k in h.get_controls(True):
        el = h.find_control(k)
        st = el.settings
        if st.animation_type != unreal.RigControlAnimationType.ANIMATION_CONTROL:
            continue
        ct = st.control_type
        d = {"name": str(k.name), "type": ct.name}
        try:
            if ct == unreal.RigControlType.FLOAT:
                d["min"] = round(h.get_float_from_control_value(h.get_control_value(k, unreal.RigControlValueType.MINIMUM)), 3)
                d["max"] = round(h.get_float_from_control_value(h.get_control_value(k, unreal.RigControlValueType.MAXIMUM)), 3)
            elif ct == unreal.RigControlType.VECTOR2D:
                a_ = h.get_vector2d_from_control_value(h.get_control_value(k, unreal.RigControlValueType.MINIMUM))
                b_ = h.get_vector2d_from_control_value(h.get_control_value(k, unreal.RigControlValueType.MAXIMUM))
                d["min"] = [round(a_.x, 3), round(a_.y, 3)]; d["max"] = [round(b_.x, 3), round(b_.y, 3)]
        except Exception as e:
            d["lim_err"] = str(e)[:80]
        out.append(d)
    os.makedirs(WORK + "/face", exist_ok=True)
    json.dump(out, open(WORK + "/face/controls.json", "w"), indent=0)
    log("controls:", len(out), [d["name"] for d in out][:400])
except Exception:
    log("FAILED\n" + traceback.format_exc())

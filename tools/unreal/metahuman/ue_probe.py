import os, sys, traceback
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import unreal
from mh_common import *
try:
    for n in "Ada Aera Aoi Asha Bo Bruce Cameron Celeste Dominic Etta Grace Isaiah Jelena Jorge Kelvin Lani Lorenzo Mateo Mikel Omari Orlando Sook-ja Sunita Trey Tuya Victor Vivian Walter Zuri".split():
        p = unreal.load_asset(f"/MetaHumanCharacter/Optional/Presets/{n}")
        s = p.skin_settings.skin; f = p.skin_settings.freckles; i = p.eyes_settings.eye_left.iris
        bc = {str(c.name): round(c.target_measurement, 1) for c in []}
        log(f"{n:9s} face_idx {s.face_texture_index:2d} body_idx {s.body_texture_index} u {s.u:.2f} v {s.v:.2f} rough {s.roughness:.2f} freckles {f.mask.name} iris {i.pattern.name} uv {i.primary_color_u:.2f},{i.primary_color_v:.2f} lashes {p.head_model_settings.eyelashes.type.name}")
    log("PROBE OK")
except Exception:
    log("PROBE FAILED\n" + traceback.format_exc())

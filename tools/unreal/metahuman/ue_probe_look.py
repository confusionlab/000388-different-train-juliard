"""Probe of the MetaHuman look API (skin / freckles / accents / makeup / eyes) and groom thumbnails.   mh.ps1 ue_probe_look.py -Cmd
-> <work>/look/probe_look.json, <work>/look/thumbs/*.png"""
import json, os, sys, traceback
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import unreal
from mh_common import *


def dump(o, depth=0):
    if depth > 4:
        return str(o)
    if isinstance(o, (int, float, str, bool)) or o is None:
        return o
    if isinstance(o, unreal.EnumBase):
        return str(o)
    if isinstance(o, (unreal.LinearColor, unreal.Color, unreal.Vector, unreal.Vector2D)):
        return str(o)
    if isinstance(o, (list, tuple, unreal.Array)):
        return [dump(x, depth + 1) for x in list(o)[:12]]
    if isinstance(o, unreal.StructBase) or isinstance(o, unreal.Object):
        d = {"_type": type(o).__name__}
        for k in dir(o):
            if k.startswith("_") or k in ("cast", "static_struct", "static_class", "get_class", "get_outer", "get_name", "get_fname", "get_path_name",
                                          "get_full_name", "get_typed_outer", "get_world", "modify", "rename", "export_text", "import_text", "to_tuple",
                                          "get_editor_property", "set_editor_property", "set_editor_properties", "call_method", "copy", "is_package_external",
                                          "get_outermost", "assign", "is_a", "acquire_editor_element_handle", "get_package"):
                continue
            try:
                v = getattr(o, k)
            except Exception:
                continue
            if callable(v):
                continue
            d[k] = dump(v, depth + 1)
        return d
    return str(o)


try:
    out = {}
    ch = character("MHC_cellist", create=False)
    out["skin_settings"] = dump(ch.skin_settings)
    for k in ("makeup_settings", "eyes_settings", "head_model_settings"):
        try:
            out[k] = dump(getattr(ch, k))
        except Exception as e:
            out[k] = "ERR " + str(e)
    out["character_props"] = [k for k in dir(ch) if not k.startswith("_")]
    out["subsystem_methods"] = [k for k in dir(subsystem()) if not k.startswith("_")]
    pres = {}
    for p in ("Aera", "Aoi", "Sook-ja", "Tuya", "Bo", "Lani", "Vivian", "Celeste", "Ada"):
        a = unreal.load_asset(f"/MetaHumanCharacter/Optional/Presets/{p}")
        if a:
            sk = a.skin_settings
            pres[p] = {"skin": dump(sk.skin), "freckles": dump(getattr(sk, "freckles", None)), "accents": dump(getattr(sk, "accents", None))}
            try:
                pres[p]["makeup"] = dump(a.makeup_settings)
            except Exception:
                pass
    out["presets"] = pres
    json.dump(out, open(f"{WORK}/look/probe_look.json", "w"), indent=1, default=str)
    os.makedirs(f"{WORK}/look/thumbs", exist_ok=True)
    T = "/MetaHumanCharacter/Optional/Grooms/Thumbnails"
    names = ["Hair/Hair_S_Updo_Thumb", "Hair/Hair_S_Short_Pulled_Back_Thumb", "Hair/Hair_S_LowPonytail_Thumb", "Hair/Hair_S_SlickBack_Thumb",
             "Hair/Hair_Updo_Buns", "Hair/Hair_M_UpdoBun_Messy_Thumb", "Hair/Hair_S_Swept_Up_Thumb", "Hair/Hair_M_SlickPonytail_Thumb", "Hair/Hair_S_UpdoBraids_Thumb",
             "Eyebrows/Eyebrows_S_FlatThin_Thumb", "Eyebrows/Eyebrows_M_Fine_Thumb", "Eyebrows/Eyebrows_M_Thin_Thumb", "Eyebrows/Eyebrows_M_Natural_Thumb",
             "Eyebrows/Eyebrows_Shaded_S_Thumb", "Eyebrows/Eyebrows_Shaded_M_Thumb", "Eyebrows/Eyebrows_M_Slit_Thumb", "Eyebrows/Eyebrows_FlatThick_Thumb",
             "Eyelashes/ShortFine_Thumb", "Eyelashes/Eyelashes_S_Thin_Thumb", "Eyelashes/Eyelashes_S_Sparse_Thumb", "Eyelashes/Eyelashes_L_SlightCurl_Thumb"]
    for n in names:
        tex = unreal.load_asset(f"{T}/{n}")
        if not tex:
            log("no thumb", n); continue
        t = unreal.AssetExportTask()
        t.object = tex; t.filename = f"{WORK}/look/thumbs/{n.split('/')[-1]}.png"; t.automated = True; t.replace_identical = True; t.prompt = False
        t.exporter = unreal.TextureExporterPNG()
        unreal.Exporter.run_asset_export_task(t)
    log("PROBE LOOK OK")
except Exception:
    log("PROBE LOOK FAILED\n" + traceback.format_exc())

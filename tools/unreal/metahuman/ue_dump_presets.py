"""Dump the skin / eye settings of every MetaHuman Core preset -> <work>/look/presets.json (tone u/v, texture variants, iris) - for picking a
look per player.   mh.ps1 ue_dump_presets.py -Cmd"""
import json, os, sys, traceback
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import unreal
from mh_common import *
try:
    out = {}
    pdir = os.path.join(unreal.Paths.engine_plugins_dir(), "MetaHuman/MetaHumanCharacter/Content/Optional/Presets")
    for f in sorted(os.listdir(pdir)):           # the asset registry does not scan plugin content in the commandlet
        if not f.endswith(".uasset"):
            continue
        p = unreal.load_asset("/MetaHumanCharacter/Optional/Presets/" + f[:-7])
        if not isinstance(p, unreal.MetaHumanCharacter):
            continue
        s = p.skin_settings.skin
        e = p.eyes_settings.eye_left.iris
        d = {k: getattr(s, k) for k in ("u", "v", "face_texture_index", "body_texture_index", "roughness")}
        try:
            d["iris"] = {k: (str(getattr(e, k)) if not isinstance(getattr(e, k), (int, float)) else getattr(e, k)) for k in dir(e) if not k.startswith("_") and not callable(getattr(e, k))}
        except Exception as ex:
            d["iris"] = str(ex)[:100]
        out[p.get_name()] = d
    json.dump(out, open(f"{WORK}/look/presets.json", "w"), indent=1, default=str)
    log("PRESETS OK", len(out))
except Exception:
    log("PRESETS FAILED\n" + traceback.format_exc())

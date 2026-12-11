"""Lab only: lay the [look] agent's light / post trims (tools/unreal/look/look_mh.json, "levels" part) over the lab's look sublevels,
so the land is tuned under the same sun, sky and exposure as the MH project. Materials (mohair, wood) are not touched.
  land.ps1 land_lab_trims.py -Cmd"""
import fnmatch, json, os, sys, traceback
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import unreal
from land_common import *

try:
    if "DT_LandLab" not in os.environ.get("LAND_PROJECT", ""):
        raise RuntimeError("lab only")
    cfg = json.load(open(os.path.join(HERE, "..", "look", "look_mh.json")))
    LES.load_level(MAIN)
    acts = EAS.get_all_level_actors()
    lc = lambda v: unreal.LinearColor(v[0], v[1], v[2], v[3] if len(v) > 3 else 1.0)
    for lvl, spec in cfg.get("levels", {}).items():
        mine = [a for a in acts if a.get_level() and a.get_level().get_outer().get_name() == lvl]
        for pat, props in spec.items():
            for a in [a for a in mine if fnmatch.fnmatch(a.get_actor_label(), pat)]:
                if isinstance(a, unreal.PostProcessVolume):
                    s = a.get_editor_property("settings")
                    for k, v in props.get("post", {}).items():
                        s.set_editor_property(k, lc(v) if isinstance(v, list) else v)
                        try:
                            s.set_editor_property("override_" + k, True)
                        except Exception:
                            pass
                    a.set_editor_property("settings", s)
                else:
                    c = a.get_component_by_class(unreal.LightComponentBase)
                    for k, v in props.items():
                        c.set_editor_property(k, lc(v) if isinstance(v, list) else v)
                log("trim", lvl, a.get_actor_label(), props)
    unreal.EditorLoadingAndSavingUtils.save_dirty_packages(True, True)
    log("TRIMS OK")
except Exception:
    log("TRIMS FAILED\n" + traceback.format_exc())

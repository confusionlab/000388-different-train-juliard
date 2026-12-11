"""[look] Apply the MH project's look trims (tools/unreal/look/look_mh.json) to the EXISTING look sublevels of DT_Main and to the coach /
instrument material instances. Persistent; rerun after any rebuild of the looks (ue_scene.py) or of the coach materials (ue_materials.py),
which regenerate them from tools/unreal/looks.json (shared with the main project; not changed by [look]).

    mh.ps1 ../look/ue_look_apply.py -Cmd [-Set "LK_LOOK_JSON=...;LK_DRY=1"]

look_mh.json:
  "levels": {"DT_Look_Warm": {"Sun": {"intensity": 18}, "SkyLight": {...}, "Window_*": {...}, "Look": {"post": {...}}}, ...}
      actor label (fnmatch) -> light component properties (Python names), or for the post-process volume "post" = settings
  "materials": {"/Game/DT/Materials/MI_Mohair": {"sc": {...}, "vec": {...}}, ...}
Every value it replaces is written to T:/unreal/musician/look/apply_log/<stamp>.json (undo = apply that file's "before")."""
import fnmatch, json, os, sys, time, traceback
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "metahuman"))
import unreal
from mh_common import log, EAL
MEL = unreal.MaterialEditingLibrary
CFG = json.load(open(os.environ.get("LK_LOOK_JSON", os.path.join(os.path.dirname(os.path.abspath(__file__)), "look_mh.json"))))
DRY = os.environ.get("LK_DRY") == "1"
OUT = "T:/unreal/musician/look/apply_log"; os.makedirs(OUT, exist_ok=True)
LOG = {"before": {"levels": {}, "materials": {}}, "after": CFG}


def lc(v): return unreal.LinearColor(v[0], v[1], v[2], v[3] if len(v) > 3 else 1.0)
def plain(v):
    if isinstance(v, unreal.LinearColor): return [v.r, v.g, v.b, v.a]
    if isinstance(v, unreal.Color): return [v.r, v.g, v.b, v.a]
    if isinstance(v, (int, float, bool, str)): return v
    return str(v)


try:
    unreal.EditorLoadingAndSavingUtils.load_map("/Game/DT/Maps/DT_Main")
    EAS = unreal.get_editor_subsystem(unreal.EditorActorSubsystem)
    acts = EAS.get_all_level_actors()
    for lvl, spec in CFG.get("levels", {}).items():
        mine = [a for a in acts if a.get_level() and a.get_level().get_outer().get_name() == lvl]
        log("level", lvl, len(mine), "actors")
        for pat, props in spec.items():
            hit = [a for a in mine if fnmatch.fnmatch(a.get_actor_label(), pat)]
            if not hit: log("  no actor", pat)
            for a in hit:
                key = f"{lvl}/{a.get_actor_label()}"; b = LOG["before"]["levels"].setdefault(key, {})
                if isinstance(a, unreal.PostProcessVolume):
                    s = a.get_editor_property("settings")
                    for k, v in props.get("post", {}).items():
                        b[k] = plain(s.get_editor_property(k))
                        s.set_editor_property(k, lc(v) if isinstance(v, list) else v)
                        try: s.set_editor_property("override_" + k, True)
                        except Exception: pass
                    if not DRY: a.set_editor_property("settings", s)
                else:
                    c = a.get_component_by_class(unreal.LightComponentBase)
                    for k, v in props.items():
                        b[k] = plain(c.get_editor_property(k))
                        if not DRY: c.set_editor_property(k, lc(v) if isinstance(v, list) else v)
                log("  ", key, b, "->", props)
    for path, spec in CFG.get("materials", {}).items():
        mi = unreal.load_asset(path); b = LOG["before"]["materials"].setdefault(path, {"sc": {}, "vec": {}})
        for k, v in spec.get("sc", {}).items():
            b["sc"][k] = MEL.get_material_instance_scalar_parameter_value(mi, k)
            if not DRY: MEL.set_material_instance_scalar_parameter_value(mi, k, float(v))
        for k, v in spec.get("vec", {}).items():
            b["vec"][k] = plain(MEL.get_material_instance_vector_parameter_value(mi, k))
            if not DRY: MEL.set_material_instance_vector_parameter_value(mi, k, lc(v))
        if not DRY: MEL.update_material_instance(mi); EAL.save_asset(path, only_if_is_dirty=False)
        log("  material", path, b, "->", spec)
    if not DRY: unreal.EditorLoadingAndSavingUtils.save_dirty_packages(True, True)
    fn = f"{OUT}/{time.strftime('%m%d_%H%M%S')}{'_dry' if DRY else ''}.json"; json.dump(LOG, open(fn, "w"), indent=1)
    log("LOOK APPLY OK", fn)
except Exception:
    log("LOOK APPLY FAILED", traceback.format_exc())

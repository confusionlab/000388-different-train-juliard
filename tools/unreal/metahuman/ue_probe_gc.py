"""Probe a geometry cache: frames, slots, bounds in component space (MH_GC = asset path).   mh.ps1 ue_probe_gc.py"""
import os, sys, traceback
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import unreal
from mh_common import *
try:
    p = os.environ.get("MH_GC", f"{ROOT}/{PV}/cloth/GC_{PV}_skirt")
    gc = unreal.load_asset(p)
    log("GC props", [x for x in dir(gc) if not x.startswith("_")][:80])
    for k in ("materials", "material_slot_names", "tracks", "start_frame", "end_frame"):
        try: log("GC", k, gc.get_editor_property(k))
        except Exception as e: log("GC", k, "n/a", str(e)[:80])
    EAS = unreal.get_editor_subsystem(unreal.EditorActorSubsystem)
    a = EAS.spawn_actor_from_class(unreal.GeometryCacheActor, unreal.Vector(0, 0, 0), unreal.Rotator(0, 0, 0))
    c = a.get_geometry_cache_component(); c.set_editor_property("geometry_cache", gc)
    for f in ("get_number_of_frames", "get_duration", "get_start_time_offset", "get_playback_speed"):
        try: log("GCC", f, getattr(c, f)())
        except Exception as e: log("GCC", f, "n/a", str(e)[:60])
    try:
        c.set_manual_tick(True) if hasattr(c, "set_manual_tick") else None
    except Exception: pass
    for t in (0.0, 0.5):
        try:
            c.tick_at_this_time(t, False, False, False)
        except Exception as e:
            log("tick", e)
        o, ext, r = unreal.SystemLibrary.get_component_bounds(c)
        log("BOUNDS t=%.2f origin" % t, o, "extent", ext)
    EAS.destroy_actor(a)
except Exception:
    log("PROBE FAILED\n" + traceback.format_exc())

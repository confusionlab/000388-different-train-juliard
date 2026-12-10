# DifferentTrains_MH start-up script. Does nothing unless MH_RT is set (round-3 runtime hook of the MetaHuman pilot:
# repo tools/unreal/metahuman/ue_rt_hook.py, path in MH_RT_HOOK). Only acts in -game runs (the Movie Render Queue renders).
import os
if os.environ.get("MH_RT") and os.environ.get("MH_RT_HOOK"):
    import importlib.util, sys
    import unreal
    try:
        if "-game" in unreal.SystemLibrary.get_command_line().lower():
            spec = importlib.util.spec_from_file_location("mh_rt_hook", os.environ["MH_RT_HOOK"])
            mod = importlib.util.module_from_spec(spec)
            sys.modules["mh_rt_hook"] = mod
            spec.loader.exec_module(mod)
    except Exception as e:
        unreal.log_warning("[RT] init_unreal hook failed: %s" % e)

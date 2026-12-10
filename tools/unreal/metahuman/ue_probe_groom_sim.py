"""Groom simulation probe (characters round 4): the Hair groom's physics settings per group (asset) and, in DT_Main, the MH_<p> actor's
Hair component (groom, physics asset, simulation settings).   mh.ps1 ue_probe_groom_sim.py -NoGpu -Set "MH_PLAYER=viola_right" """
import os, sys, traceback
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import unreal
from mh_common import *

LES = unreal.get_editor_subsystem(unreal.LevelEditorSubsystem)
EAS = unreal.get_editor_subsystem(unreal.EditorActorSubsystem)
try:
    LES.load_level("/Game/DT/Maps/DT_Main")
    a = next(x for x in EAS.get_all_level_actors() if x.get_actor_label() == "MH_" + PV)
    for c in a.get_components_by_class(unreal.GroomComponent):
        if c.get_name() != "Hair":
            continue
        g = c.get_editor_property("groom_asset")
        log("GROOM SIM comp", c.get_name(), "groom", g.get_path_name() if g else None)
        for k in ("physics_asset", "simulation_settings", "binding_asset"):
            try:
                v = c.get_editor_property(k)
                log("GROOM SIM comp", k, v.get_path_name() if hasattr(v, "get_path_name") else (v.export_text()[:400] if hasattr(v, "export_text") else v))
            except Exception as e:
                log("GROOM SIM comp", k, "n/a", str(e)[:120])
        if g:
            for i, p in enumerate(g.get_editor_property("hair_groups_physics")):
                log("GROOM SIM group", i, p.get_editor_property("solver_settings").export_text(), p.get_editor_property("external_forces").export_text())
            for i, it in enumerate(g.get_editor_property("hair_groups_interpolation")):
                log("GROOM SIM interp", i, it.get_editor_property("interpolation_settings").export_text()[:300])
    log("GROOM SIM PROBE OK")
except Exception:
    log("GROOM SIM PROBE FAILED\n" + traceback.format_exc())

"""Hide / show level actors in game (renders) by label, then save the level (characters round 4: A/B test renders).
    mh.ps1 ue_actor_vis.py -NoLock -Set "MH_VIS_HIDE=MH_viola_right_acc_necklace;MH_VIS_SHOW=..."   (comma-separated labels)
MH_VIS_MAP defaults to /Game/DT/Maps/DT_Main."""
import os, sys, traceback
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import unreal
from mh_common import *

LES = unreal.get_editor_subsystem(unreal.LevelEditorSubsystem)
EAS = unreal.get_editor_subsystem(unreal.EditorActorSubsystem)
try:
    LES.load_level(os.environ.get("MH_VIS_MAP", "/Game/DT/Maps/DT_Main"))
    hide = [x for x in os.environ.get("MH_VIS_HIDE", "").split(",") if x]
    show = [x for x in os.environ.get("MH_VIS_SHOW", "").split(",") if x]
    done = []
    for a in EAS.get_all_level_actors():
        l = a.get_actor_label()
        if l in hide or l in show:
            h = l in hide
            a.set_actor_hidden_in_game(h)
            a.set_is_temporarily_hidden_in_editor(False)
            done.append((l, "hidden" if h else "shown"))
    LES.save_current_level()
    log("VIS OK", done)
except Exception:
    log("VIS FAILED\n" + traceback.format_exc())

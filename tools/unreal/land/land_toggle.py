"""Switch between the 3D land and the old picture cards (for before / after renders and for backing out):
  land.ps1 land_toggle.py -Cmd -Set "LAND_MODE=cards|land"
cards: DT_Land's actors hidden, the old Ext_* cards and Ground shown again; land: the reverse (the install's state)."""
import os, sys, traceback, json
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import unreal
from land_common import *


def show(a, on):
    a.modify()
    a.set_actor_hidden_in_game(not on)
    a.set_is_temporarily_hidden_in_editor(not on)
    try:
        a.root_component.set_visibility(on, True)
    except Exception:
        pass


try:
    mode = os.environ.get("LAND_MODE", "land")
    LES.load_level(MAIN)
    land = level_actors()
    cards = [a for a in EAS.get_all_level_actors() if a.get_actor_label().startswith("Ext_") or a.get_actor_label() == "Ground"]
    for a in land:
        if a.get_actor_label().startswith("Coach_"):         # the underframe belongs to the coach in both modes
            continue
        show(a, mode == "land")
    for a in cards:
        show(a, mode == "cards")
    LES.save_all_dirty_levels()
    unreal.EditorLoadingAndSavingUtils.save_dirty_packages(True, False)
    log("TOGGLE OK", mode, len(land), "land actors,", len(cards), "cards")
except Exception:
    log("TOGGLE FAILED\n" + traceback.format_exc())

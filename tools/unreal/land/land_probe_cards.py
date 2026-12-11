"""Debug: state of the old picture cards / ground in the look sublevels."""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import unreal
from land_common import *
LES.load_level(MAIN)
for a in EAS.get_all_level_actors():
    l = a.get_actor_label()
    if l.startswith("Ext_") or l == "Ground":
        c = a.root_component
        log("CARD", l, a.get_level().get_outer().get_name(), "hidden_in_game", a.is_hidden_ed(), a.get_editor_property("hidden"), "visible", c.get_editor_property("visible") if c else None, "z", a.get_actor_location().z)

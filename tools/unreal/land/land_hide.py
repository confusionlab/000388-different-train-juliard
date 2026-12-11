"""Debug / perf: hide (LAND_HIDE=prefix1,prefix2) or show again (LAND_SHOW=...) DT_Land actors by label prefix; saves DT_Land."""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import unreal
from land_common import *
LES.load_level(MAIN)
for env, on in (("LAND_HIDE", False), ("LAND_SHOW", True)):
    pre = [p for p in os.environ.get(env, "").split(",") if p]
    n = 0
    for a in level_actors():
        if any(a.get_actor_label().startswith(p) for p in pre):
            a.modify(); a.set_actor_hidden_in_game(not on); n += 1
    if pre:
        log("HIDE" if not on else "SHOW", pre, n)
LES.save_all_dirty_levels()

"""Print the bounds of a few land meshes (debug)."""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import unreal
from land_common import *
for p in ("/Game/Land/Mesh/terrain_near_0", "/Game/Land/Mesh/P_barn", "/Game/Land/Mesh/track_0", "/Game/Land/Veg/tree_small_02", "/Game/Land/Veg/grass_medium_01_tall_a", "/Game/DT/Coach/SM_floor_01"):
    m = unreal.load_asset(p)
    if m:
        b = m.get_bounding_box()
        log("BOUNDS", p, [round(v, 1) for v in (b.min.x, b.min.y, b.min.z)], [round(v, 1) for v in (b.max.x, b.max.y, b.max.z)])
    else:
        log("BOUNDS missing", p)

"""Debug: set the default values of MPC_Land (LAND_MPC="Albedo=0.2,Glow=0")."""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import unreal
from land_common import *
c = load(ROOT + "/Mat/MPC_Land")
want = dict(kv.split("=") for kv in os.environ.get("LAND_MPC", "Albedo=1,Glow=0").split(","))
ps = list(c.get_editor_property("scalar_parameters"))
for p in ps:
    n = str(p.get_editor_property("parameter_name"))
    if n in want:
        p.set_editor_property("default_value", float(want[n]))
c.set_editor_property("scalar_parameters", ps)
save(c)
log("MPC defaults", [(str(p.get_editor_property("parameter_name")), p.get_editor_property("default_value")) for p in c.get_editor_property("scalar_parameters")])

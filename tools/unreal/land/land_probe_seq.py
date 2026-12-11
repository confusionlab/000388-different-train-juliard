"""Debug: list the land-related tracks of one sequence (LAND_SEQ)."""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import unreal
from land_common import *
seq = load(f"{SEQ}/" + os.environ.get("LAND_SEQ", "SEQ_Warm_LandHigh"))
for t in seq.get_tracks():
    log("TRACK", t.get_class().get_name(), t.get_display_name())
    if isinstance(t, unreal.MovieSceneMaterialParameterCollectionTrack):
        log("  mpc", t.get_editor_property("mpc"))
        for s in t.get_sections():
            log("  section", s.get_start_frame(), s.get_end_frame(), [str(p) for p in dir(s) if "param" in p.lower()][:20])
            try:
                log("  scalars", [(str(p.get_editor_property("parameter_name")), [k.get_value() for k in p.get_editor_property("parameter_curve").get_keys()] if False else "") for p in s.get_editor_property("scalar_parameter_names_and_curves")])
            except Exception as e:
                log("  scalars?", e)
            for ch in s.get_all_channels():
                log("  channel", ch.get_name(), [(k.get_time().frame_number.value, k.get_value()) for k in ch.get_keys()])

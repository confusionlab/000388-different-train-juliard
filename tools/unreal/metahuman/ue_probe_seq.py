"""Probe SEQ_MH_<p>: section ranges and params of every track (timing check).   mh.ps1 ue_probe_seq.py -Cmd"""
import os, sys, traceback
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import unreal
from mh_common import *
try:
    seq = unreal.load_asset(f"{ROOT}/Seq/SEQ_MH_{PV}")
    log("SEQ rate", seq.get_display_rate().numerator, seq.get_display_rate().denominator, "tick", seq.get_tick_resolution().numerator, "range", seq.get_playback_start(), seq.get_playback_end())
    for b in seq.get_bindings():
        for t in b.get_tracks():
            for s in t.get_sections():
                txt = ""
                try: txt = s.get_editor_property("params").export_text()
                except Exception: pass
                log("SEC", str(b.get_display_name()), type(t).__name__, s.get_start_frame(), s.get_end_frame(), txt[:600])
    gc = unreal.load_asset(f"{ROOT}/{PV}/cloth/GC_{PV}_sleeves")
    log("GC frames", gc.get_editor_property("start_frame"), gc.get_editor_property("end_frame"))
except Exception:
    log("PROBE FAILED\n" + traceback.format_exc())

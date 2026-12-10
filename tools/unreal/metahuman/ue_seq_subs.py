"""List the subsequences of every master sequence /Game/DT/Seq/SEQ_* (check that every MetaHuman player's SEQ_MH_<p> is in).   mh.ps1 ue_seq_subs.py -Cmd"""
import json, os, sys, traceback
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import unreal
from mh_common import *
try:
    out = {}
    for a in EAL.list_assets("/Game/DT/Seq", recursive=False):
        m = unreal.load_asset(a.split(".")[0])
        if isinstance(m, unreal.LevelSequence):
            out[m.get_name()] = [s.get_sequence().get_name() if s.get_sequence() else None for t in m.get_tracks()
                                 if isinstance(t, unreal.MovieSceneSubTrack) and not isinstance(t, unreal.MovieSceneCinematicShotTrack) for s in t.get_sections()]
    json.dump(out, open(f"{WORK}/logs/seq_subs.json", "w"), indent=1)
    log("SUBS", json.dumps(out)[:1500])
except Exception:
    log("SUBS FAILED\n" + traceback.format_exc())

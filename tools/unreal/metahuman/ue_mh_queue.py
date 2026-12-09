"""Render queue for the carriage with the MetaHuman (same job syntax as tools/unreal/dt.ps1 render).
  mh.ps1 ue_mh_queue.py -Cmd -Set "MH_JOBS=Warm:Close:still,Noir:Close:still,Warm:Close:150-449;MH_QUALITY=final;MH_RES=1920x1080"
  then  mh_render.ps1 -Map /Game/DT/Maps/DT_Main [-Shaders]
Output: <work>/renders/<Look>/stills[_quality]/SEQ_<Look>_<Camera>.<frame>.png, clips in <what>_<Camera>[_quality]/."""
import json, os, sys, traceback
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import unreal
from mh_common import *
import mh_render
try:
    dt = json.load(open(os.path.join(HERE, "..", "dt_config.json")))
    quality = os.environ.get("MH_QUALITY", "final")
    res = [int(v) for v in os.environ.get("MH_RES", "1920x1080").split("x")]
    jobs = []
    for spec in os.environ.get("MH_JOBS", "Warm:Close:still").split(","):
        look, cam, what = spec.split(":")
        seq = f"/Game/DT/Seq/SEQ_{look}_{cam}"
        if quality == "pathtraced" and EAL.does_asset_exist(f"/Game/DT/Seq/SEQ_{look}_PT_{cam}"):
            seq = f"/Game/DT/Seq/SEQ_{look}_PT_{cam}"
        tag = ("" if quality == "review" else "_" + quality) + ("_" + os.environ["MH_TAG"] if os.environ.get("MH_TAG") else "")
        if what == "still":
            fr = (dt["still_frame"], dt["still_frame"] + 1); d = "stills" + tag
        elif what == "clip":
            fr = tuple(dt["clip_range"]); d = f"clip_{cam}{tag}"
        elif what == "all":
            fr = None; d = f"all_{cam}{tag}"
        else:
            a, b = what.split("-"); fr = (int(a), int(b) + 1)
            d = ("stills" + tag) if int(a) == int(b) else f"frames_{cam}{tag}"
        jobs.append({"name": f"{look}_{cam}_{what}", "sequence": seq, "map": "/Game/DT/Maps/DT_Main", "out": f"{WORK}/renders/{look}/{d}", "frames": fr})
    q = mh_render.write_queue(jobs, quality, res, spatial=int(os.environ.get("MH_SPP", "128")) if quality == "pathtraced" else None)
    log("QUEUE OK", q, len(jobs))
except Exception:
    log("QUEUE FAILED\n" + traceback.format_exc())

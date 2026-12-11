"""Render queue for land checks (inside Unreal, -Cmd): LAND_JOBS="Warm:Default:200-260,Warm:Window:200-260" LAND_QUALITY=review|final|pathtraced
LAND_RES=960x540 LAND_OUT=<folder> [LAND_SPP=64] [LAND_TEMPORAL=n] [LAND_WARMUP=n] [LAND_TAG=x]. Writes <work>/render_queue.txt (land.ps1 render step)."""
import os, sys, traceback
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import unreal
from land_common import *

try:
    q = os.environ.get("LAND_QUALITY", "review")
    res = tuple(int(v) for v in os.environ.get("LAND_RES", "960x540").split("x"))
    out = os.environ.get("LAND_OUT", WORK + "/renders/quick")
    tag = os.environ.get("LAND_TAG", "")
    jobs = []
    for spec in os.environ["LAND_JOBS"].split(","):
        look, cam, fr = spec.split(":")
        a, b = (int(v) for v in fr.split("-"))
        seq = f"{SEQ}/SEQ_{look}_{cam}"
        if q == "pathtraced" and exists(f"{SEQ}/SEQ_{look}_PT_{cam}"):
            seq = f"{SEQ}/SEQ_{look}_PT_{cam}"
        j = {"name": f"{look}_{cam}_{fr}", "sequence": seq, "map": MAIN, "out": f"{out}/{look}_{cam}{('_' + tag) if tag else ''}", "frames": (a, b + 1)}
        for env, key in (("LAND_TEMPORAL", "temporal"), ("LAND_WARMUP", "warmup"), ("LAND_STEP", "step")):
            if os.environ.get(env):
                j[key] = int(os.environ[env])
        jobs.append(j)
    write_queue(jobs, q, res, spatial=int(os.environ.get("LAND_SPP", "64")) if q == "pathtraced" else None)
    log("QUEUE OK", len(jobs))
except Exception:
    log("QUEUE FAILED\n" + traceback.format_exc())

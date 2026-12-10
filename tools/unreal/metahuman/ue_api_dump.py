"""List the Python API of the MetaHuman Character editor subsystem (+ DNA / skeletal-mesh helpers) to <work>/logs/api_dump.txt.
    mh.ps1 ue_api_dump.py -Cmd"""
import os, sys, inspect
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import unreal
from mh_common import *
out = []
for name in ("MetaHumanCharacterEditorSubsystem", "MetaHumanCharacter", "DNAAsset", "SkeletalMeshEditorSubsystem", "GroomAsset",
             "HairGroupsPhysics", "HairSolverSettings", "HairSimulationSettings", "HairExternalForces", "GroomComponent"):
    c = getattr(unreal, name, None)
    if c is None:
        out.append(f"## {name}: missing"); continue
    out.append(f"## {name}")
    for k in sorted(dir(c)):
        if k.startswith("_"): continue
        try:
            d = (getattr(c, k).__doc__ or "").strip().splitlines()
        except Exception:
            d = []
        out.append(f"  {k}: {d[0][:220] if d else ''}")
for k in sorted(dir(unreal)):
    if any(s in k.lower() for s in ("dna", "metahumancharacter", "hairgroup", "groomcache")):
        out.append("unreal." + k)
open(f"{WORK}/logs/api_dump.txt", "w").write("\n".join(out))
log("API DUMP OK", len(out))

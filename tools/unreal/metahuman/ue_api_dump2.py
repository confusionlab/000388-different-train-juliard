"""Default field values of a few structs (characters round 4: DNA import / fit / head model / groom physics) -> <work>/logs/api_dump2.txt
    mh.ps1 ue_api_dump2.py -Cmd"""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import unreal
from mh_common import *
out = []
for name in ("ImportFromDNAParams", "MetaHumanCharacterFitToVerticesParams", "MetaHumanCharacterHeadModelSettings",
             "MetaHumanCharacterFaceEvaluationSettings", "HairGroupsPhysics", "HairGroupsInterpolation", "HairSolverSettings",
             "HairSimulationSettings", "HairCollisionConstraint" , "HairSimulationSetup", "MetaHumanDNAExportParams", "MetaHumanCharacterTemplateType"):
    c = getattr(unreal, name, None)
    if c is None:
        out.append(f"## {name}: missing"); continue
    try:
        o = c()
        out.append(f"## {name}\n{o.export_text() if hasattr(o, 'export_text') else o}")
    except Exception as e:
        out.append(f"## {name}: {e}  members: {[k for k in dir(c) if not k.startswith('_')][:60]}")
ch = unreal.load_asset(f"{ROOT}/MHC_viola_right")
if ch:
    for k in ("head_model_settings", "face_evaluation_settings", "skin_settings"):
        try: out.append(f"## MHC_viola_right.{k}\n{ch.get_editor_property(k).export_text()}")
        except Exception as e: out.append(f"## MHC_viola_right.{k}: {e}")
g = unreal.load_asset("/Game/MH/violin_right/hair/GR_violin_right_hair") or None
for p in unreal.EditorAssetLibrary.list_assets(f"{ROOT}/built/MHC_viola_right", recursive=True):
    if "Hair" in p and ("GR_" in p or "Groom" in p):
        out.append("groom asset: " + p)
open(f"{WORK}/logs/api_dump2.txt", "w").write("\n".join(out))
log("API DUMP2 OK", len(out))

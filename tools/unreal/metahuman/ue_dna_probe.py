"""Probe the DNA export / import API of the MetaHuman Character (characters round 5).
    mh.ps1 ue_dna_probe.py -Cmd -Set "MH_PLAYER=viola_right"
Writes <work>/logs/dna_probe.txt: every reflected function whose name mentions dna / export / import on the relevant classes,
and the DNA asset user data of the built face skeletal mesh."""
import os, sys, traceback
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import unreal
from mh_common import *

out = []
try:
    for cn in ("MetaHumanCharacterExportBlueprintLibrary", "MetaHumanCharacterEditorSubsystem", "DNAImporterLibrary", "DNAAsset",
               "DNAAssetUserData", "DNA", "MetaHumanDNAExportParams", "MetaHumanPosedDNAExportParams", "ImportFromDNAParams",
               "DNACalibVectorOperation", "MetaHumanCharacter"):
        c = getattr(unreal, cn, None)
        if c is None:
            out.append(f"## {cn}: missing"); continue
        out.append(f"## {cn}")
        for k in dir(c):
            if k.startswith("_"):
                continue
            kl = k.lower()
            if cn.endswith("Params") or cn in ("DNA", "DNAAsset", "DNAAssetUserData", "DNACalibVectorOperation", "DNAImporterLibrary",
                                               "MetaHumanCharacterExportBlueprintLibrary") or any(w in kl for w in ("dna", "export", "import", "rig", "fixed")):
                try:
                    doc = (getattr(c, k).__doc__ or "").split("\n")[0][:220]
                except Exception:
                    doc = ""
                out.append(f"  {k}: {doc}")
    for k in dir(unreal):
        if any(w in k.lower() for w in ("dna", "riglogic")):
            out.append("unreal." + k)
    ch = character(create=False)
    out.append("character " + ch.get_path_name())
    for p in ("fixed_body_type",):
        try:
            out.append(f"  {p} = {ch.get_editor_property(p)}")
        except Exception as e:
            out.append(f"  {p}: {e}")
    reg = unreal.AssetRegistryHelpers.get_asset_registry()
    for a in reg.get_assets_by_path(f"{ROOT}/built/{ch.get_name()}", recursive=True):
        n = str(a.asset_name)
        if "Face" in n or "DNA" in n.upper():
            out.append(f"  built: {a.package_name} {a.asset_class_path.asset_name}")
    log("DNA PROBE OK")
except Exception:
    out.append(traceback.format_exc())
    log("DNA PROBE FAILED")
open(f"{WORK}/logs/dna_probe.txt", "w", encoding="utf-8").write("\n".join(out))

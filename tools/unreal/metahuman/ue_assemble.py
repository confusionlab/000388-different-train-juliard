"""Assemble the MetaHuman (texture sources from Epic's service if missing, then the build pipeline) into /Game/MH/built.

  mh.ps1 ue_assemble.py [-Set "MH_CHAR=MHC_cellist"]
Writes <work>/assembled_<char>.json: the generated assets (blueprint, meshes, skeletons, materials)."""
import json, os, sys, traceback
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import unreal
from mh_common import *

try:
    ch = character(os.environ.get("MH_CHAR") or None, create=False)
    name = ch.get_name()
    dest = f"{ROOT}/built"
    log("pipeline types", [n for n in dir(unreal.MetaHumanDefaultPipelineType) if n.isupper()], "quality", [n for n in dir(unreal.MetaHumanQualityLevel) if n.isupper()])
    with Editing(ch) as s:
        if not ch.has_high_resolution_textures or os.environ.get("MH_TEXTURES") == "1":
            tq = unreal.MetaHumanCharacterTextureRequestParams()
            tq.blocking = True
            tq.report_progress = False
            log("texture sources request ...")
            s.request_texture_sources(ch, tq)
            log("textures returned; high-res:", ch.has_high_resolution_textures)
        if not s.can_build_meta_human(ch, True):
            raise RuntimeError("character cannot be built (see the engine log)")
        bp = unreal.MetaHumanCharacterEditorBuildParameters()
        bp.pipeline_type = getattr(unreal.MetaHumanDefaultPipelineType, os.environ.get("MH_PIPELINE", "CINEMATIC"))
        bp.pipeline_quality = getattr(unreal.MetaHumanQualityLevel, os.environ.get("MH_QUALITY", "CINEMATIC"))
        bp.absolute_build_path = dest
        bp.common_folder_path = dest + "/Common"
        bp.enable_wardrobe_item_validation = False
        log("build", name, "...")
        try:
            s.build_meta_human(character=ch, params=bp)
        except Exception as e:                     # control-rig "cannot break link" messages of the duplicated Common assets arrive as errors
            log("build raised (continuing):", str(e)[:300])
    EAL.save_asset(ch.get_path_name(), only_if_is_dirty=False)
    EAL.save_directory(dest, only_if_is_dirty=True, recursive=True)
    assets = sorted(str(a) for a in EAL.list_assets(dest, recursive=True))
    info = {"assets": assets}
    json.dump(info, open(f"{WORK}/assembled_{name}.json", "w"), indent=1)
    log("assembled:", len(assets), "assets;", [a for a in assets if "/BP_" in a or "SKM_" in a or "skel" in a.lower()][:40])
    log("ASSEMBLE OK")
except Exception:
    log("ASSEMBLE FAILED\n" + traceback.format_exc())

"""Export the assembled character's baked skin textures to <work>/skin/<player>_<name>.png    mh.ps1 ue_export_tex.py"""
import os, sys, traceback
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import unreal
from mh_common import *
try:
    base = f"{ROOT}/built/MHC_{PV}"
    for sub, name in (("Face/Baked", "T_Head_BC_VT"), ("Face/Baked", "T_Head_SRMF_VT"), ("Face/Baked", "T_Head_N_VT"), ("Face/Baked", "T_Head_Scatter_VT"),
                      ("Body/Baked", "T_Body_BC_VT"), ("Face/Baked", "T_EyeIrisL_BC"), ("Face/Baked", "T_EyeScleraL_BC")):
        tex = unreal.load_asset(f"{base}/{sub}/{name}")
        t = unreal.AssetExportTask()
        t.object = tex; t.filename = f"{WORK}/skin/{PV}_{name}.png"; t.automated = True; t.replace_identical = True; t.prompt = False
        t.exporter = unreal.TextureExporterPNG()
        ok = unreal.Exporter.run_asset_export_task(t)
        log("export", name, ok, tex.blueprint_get_size_x(), tex.blueprint_get_size_y(), "srgb", tex.srgb, tex.compression_settings, "vt", tex.virtual_texture_streaming)
    mi = unreal.load_asset(f"{base}/Face/Materials/MI_Face_Skin_Baked_LOD0_VT")
    log("face MI parent", mi.parent.get_path_name())
    log("tex params", [(str(p.parameter_info.name), p.parameter_value.get_name() if p.parameter_value else None) for p in mi.texture_parameter_values])
    log("scalar params", [(str(p.parameter_info.name), round(p.parameter_value, 3)) for p in mi.scalar_parameter_values])
    MEL = unreal.MaterialEditingLibrary
    log("all tex names", [str(n) for n in MEL.get_texture_parameter_names(mi.get_base_material())])
    log("all scalar names", [str(n) for n in MEL.get_scalar_parameter_names(mi.get_base_material())])
    bp = unreal.load_asset(f"{base}/BP_MHC_{PV}")
    log("BP", bp, bp.generated_class())
    sds = unreal.get_engine_subsystem(unreal.SubobjectDataSubsystem)
    for h in sds.k2_gather_subobject_data_for_blueprint(bp):
        d = sds.k2_find_subobject_data_from_handle(h)
        o = unreal.SubobjectDataBlueprintFunctionLibrary.get_object(d)
        log("  comp", o.get_name() if o else None, type(o).__name__)
    log("EXPORT OK")
except Exception:
    log("EXPORT FAILED\n" + traceback.format_exc())

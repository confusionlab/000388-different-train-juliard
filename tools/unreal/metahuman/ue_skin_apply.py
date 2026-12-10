"""Put the composed base-colour maps on the assembled character.   mh.ps1 ue_skin_apply.py -Cmd
<work>/skin/<p>_head_albedo.png, _body_albedo.png -> /Game/MH/<p>/skin/T_<p>_head_albedo, _body_albedo (virtual textures, sRGB),
set as 'Basecolor Baked VT' on the face skin material instances (all LODs) and on the body material instance.
<work>/skin/<p>_head_normal.png (skin_young.py: Epic's normal with the wrinkle band attenuated) -> T_<p>_head_normal, 'Normal Baked VT'.
Re-run after every ue_character.py build (the build regenerates the baked materials)."""
import os, sys, traceback
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import unreal
from mh_common import *
MEL = unreal.MaterialEditingLibrary
try:
    base = f"{ROOT}/built/MHC_{PV}"
    dest = f"{ROOT}/{PV}/skin"
    texs = {}
    for part in ("head", "body"):
        f = f"{WORK}/skin/{PV}_{part}_albedo.png"
        if not os.path.exists(f):
            continue
        t = unreal.AssetImportTask()
        t.filename = f; t.destination_path = dest; t.destination_name = f"T_{PV}_{part}_albedo"; t.automated = True; t.replace_existing = True; t.save = True
        TOOLS.import_asset_tasks([t])
        tex = unreal.load_asset(f"{dest}/T_{PV}_{part}_albedo")
        tex.set_editor_properties(dict(srgb=True, compression_settings=unreal.TextureCompressionSettings.TC_DEFAULT, virtual_texture_streaming=True,
                                       mip_gen_settings=unreal.TextureMipGenSettings.TMGS_FROM_TEXTURE_GROUP, lod_group=unreal.TextureGroup.TEXTUREGROUP_CHARACTER))
        EAL.save_asset(tex.get_path_name())
        texs[part] = tex
        log("imported", part, tex.blueprint_get_size_x())
    f = f"{WORK}/skin/{PV}_head_normal.png"
    if os.path.exists(f):
        t = unreal.AssetImportTask()
        t.filename = f; t.destination_path = dest; t.destination_name = f"T_{PV}_head_normal"; t.automated = True; t.replace_existing = True; t.save = True
        TOOLS.import_asset_tasks([t])
        tex = unreal.load_asset(f"{dest}/T_{PV}_head_normal")
        tex.set_editor_properties(dict(srgb=False, compression_settings=unreal.TextureCompressionSettings.TC_NORMALMAP, flip_green_channel=False,
                                       virtual_texture_streaming=True, lod_group=unreal.TextureGroup.TEXTUREGROUP_CHARACTER_NORMAL_MAP))
        EAL.save_asset(tex.get_path_name())
        texs["normal"] = tex
        log("imported normal", tex.blueprint_get_size_x())
    for a in EAL.list_assets(f"{base}/Face/Materials", recursive=False):
        mi = unreal.load_asset(a.split(".")[0])
        if isinstance(mi, unreal.MaterialInstanceConstant) and "Skin_Baked" in mi.get_name() and ("head" in texs or "normal" in texs):
            names = [str(p.parameter_info.name) for p in mi.texture_parameter_values]
            for n, key in (("Basecolor Baked VT", "head"), ("Basecolor Baked", "head"), ("Normal Baked VT", "normal")):
                if n in names and key in texs:
                    MEL.set_material_instance_texture_parameter_value(mi, n, texs[key])
                    log("set", mi.get_name(), n)
            MEL.update_material_instance(mi); EAL.save_asset(mi.get_path_name())
    mb = unreal.load_asset(f"{base}/Body/Materials/MI_Body_Baked_VT")
    log("body params", [(str(p.parameter_info.name), p.parameter_value.get_name() if p.parameter_value else None) for p in mb.texture_parameter_values])
    if "body" in texs:
        for p in mb.texture_parameter_values:
            if p.parameter_value and p.parameter_value.get_name() == "T_Body_BC_VT" or "asecolor" in str(p.parameter_info.name) and "VT" in str(p.parameter_info.name):
                MEL.set_material_instance_texture_parameter_value(mb, str(p.parameter_info.name), texs["body"])
                log("set body", str(p.parameter_info.name))
        MEL.update_material_instance(mb); EAL.save_asset(mb.get_path_name())
    log("SKIN OK")
except Exception:
    log("SKIN FAILED\n" + traceback.format_exc())

"""Assets for the skin-visibility metric (round 3): coverage textures + unlit mask materials under /Game/MH/R3.
    mh.ps1 ue_mask_mats.py -Cmd      (after bl_cover_mask.py; then mh_render.ps1 ... -Shaders once)
T_R3_body_cover / T_R3_face_cover  <- <work>/r3/mask/*_cover.png (R must be covered, G hidden by the clothed-body opacity mask)
M_R3_MaskSkin  unlit, masked: emissive = Gain * (red where R, green elsewhere), opacity mask = 1 - G;  MI_R3_Body / MI_R3_Face
M_R3_Black     unlit black, two-sided, every usage flag the carriage needs (static / instanced / skeletal / geometry cache / hair / Nanite)
"""
import os, sys, traceback
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import unreal
from mh_common import *

MEL = unreal.MaterialEditingLibrary
DST = f"{ROOT}/R3"
USAGE = ["used_with_skeletal_mesh", "used_with_morph_targets", "used_with_geometry_cache", "used_with_hair_strands", "used_with_instanced_static_meshes",
         "used_with_nanite", "used_with_static_lighting", "used_with_clothing", "used_with_splines", "used_with_geometry_collections"]


def tex(name, png):
    path = f"{DST}/{name}"
    t = unreal.AssetImportTask()
    t.filename = png; t.destination_path = DST; t.destination_name = name
    t.automated = True; t.replace_existing = True; t.save = False
    TOOLS.import_asset_tasks([t])
    tx = unreal.load_asset(path)
    tx.set_editor_property("srgb", False)
    tx.set_editor_property("compression_settings", unreal.TextureCompressionSettings.TC_VECTOR_DISPLACEMENTMAP)
    tx.set_editor_property("mip_gen_settings", unreal.TextureMipGenSettings.TMGS_NO_MIPMAPS)
    tx.set_editor_property("filter", unreal.TextureFilter.TF_NEAREST)
    EAL.save_asset(path)
    return tx


def material(name, setup):
    path = f"{DST}/{name}"
    if EAL.does_asset_exist(path):
        EAL.delete_asset(path)
    m = TOOLS.create_asset(name, DST, unreal.Material, unreal.MaterialFactoryNew())
    m.set_editor_property("shading_model", unreal.MaterialShadingModel.MSM_UNLIT)
    for u in USAGE:
        try:
            m.set_editor_property(u, True)
        except Exception as e:
            log("usage flag", u, e)
    setup(m)
    MEL.recompile_material(m)
    EAL.save_asset(path)
    return m


def skin_setup(m):
    m.set_editor_property("blend_mode", unreal.BlendMode.BLEND_MASKED)
    t = MEL.create_material_expression(m, unreal.MaterialExpressionTextureSampleParameter2D, -800, 0)
    t.set_editor_property("parameter_name", "Cov")
    t.set_editor_property("texture", unreal.load_asset(f"{DST}/T_R3_body_cover"))
    t.set_editor_property("sampler_type", unreal.MaterialSamplerType.SAMPLERTYPE_LINEAR_COLOR)
    red = MEL.create_material_expression(m, unreal.MaterialExpressionConstant3Vector, -800, 300); red.set_editor_property("constant", unreal.LinearColor(1, 0, 0, 1))
    grn = MEL.create_material_expression(m, unreal.MaterialExpressionConstant3Vector, -800, 450); grn.set_editor_property("constant", unreal.LinearColor(0, 1, 0, 1))
    lerp = MEL.create_material_expression(m, unreal.MaterialExpressionLinearInterpolate, -500, 300)
    MEL.connect_material_expressions(grn, "", lerp, "A"); MEL.connect_material_expressions(red, "", lerp, "B")
    MEL.connect_material_expressions(t, "R", lerp, "Alpha")
    gain = MEL.create_material_expression(m, unreal.MaterialExpressionScalarParameter, -500, 500)
    gain.set_editor_property("parameter_name", "Gain"); gain.set_editor_property("default_value", 4.0)
    mul = MEL.create_material_expression(m, unreal.MaterialExpressionMultiply, -300, 300)
    MEL.connect_material_expressions(lerp, "", mul, "A"); MEL.connect_material_expressions(gain, "", mul, "B")
    MEL.connect_material_property(mul, "", unreal.MaterialProperty.MP_EMISSIVE_COLOR)
    inv = MEL.create_material_expression(m, unreal.MaterialExpressionOneMinus, -500, 100)
    MEL.connect_material_expressions(t, "G", inv, "")
    MEL.connect_material_property(inv, "", unreal.MaterialProperty.MP_OPACITY_MASK)


def black_setup(m):
    m.set_editor_property("two_sided", True)
    k = MEL.create_material_expression(m, unreal.MaterialExpressionConstant3Vector, -400, 0); k.set_editor_property("constant", unreal.LinearColor(0, 0, 0, 1))
    MEL.connect_material_property(k, "", unreal.MaterialProperty.MP_EMISSIVE_COLOR)


try:
    if not EAL.does_directory_exist(DST):
        EAL.make_directory(DST)
    tb = tex("T_R3_body_cover", f"{WORK}/r3/mask/body_cover.png")
    tf = tex("T_R3_face_cover", f"{WORK}/r3/mask/face_cover.png")
    skin = material("M_R3_MaskSkin", skin_setup)
    material("M_R3_Black", black_setup)
    for n, t in (("MI_R3_Body", tb), ("MI_R3_Face", tf)):
        p = f"{DST}/{n}"
        if EAL.does_asset_exist(p):
            EAL.delete_asset(p)
        mi = TOOLS.create_asset(n, DST, unreal.MaterialInstanceConstant, unreal.MaterialInstanceConstantFactoryNew())
        MEL.set_material_instance_parent(mi, skin)
        MEL.set_material_instance_texture_parameter_value(mi, "Cov", t)
        EAL.save_asset(p)
    log("MASK MATS OK", EAL.list_assets(DST))
except Exception:
    log("MASK MATS FAILED\n" + traceback.format_exc())

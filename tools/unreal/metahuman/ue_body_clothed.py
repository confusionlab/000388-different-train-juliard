"""Clothed body for the garment caches (run after every ue_dress.py): the MetaHuman body hides what the opaque garments cover and wears
the sheer tights as a skin shader. Mask: <work>/cloth/tex/body_cloth_mask.png (bl_body_mask.py; R = hide, G = tights).

  mh.ps1 ue_body_clothed.py [-Set "MH_BODY_BPS=BP_MHC_cellist,BP_MHC_cellist_Hat"]
* M_Body_Clothed = copy of the body's base skin material (material attributes): Break -> Make with Opacity Mask = 1 - R (masked blend),
  BaseColor on G = lerp(skin, skin x TightsTint, darkening towards grazing angles (nylon denier effect)), Roughness on G -> TightsRough
* MI_Head_Baked_LOD0_VT_Clothed / MI_Body_Clothed_VT = copies of the build's instances re-parented onto it (all skin values kept)
* the Option 1 blueprints get MI_Body_Clothed_VT on the Body component (Option 2 blueprints keep their photo skin)
Uses the tights look values of <work>/look/<p>_cloth_look.json ("body_tights")."""
import json, os, sys, traceback
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import unreal
from mh_common import *
import mh_cloth as C

MEL = unreal.MaterialEditingLibrary
SDS = unreal.get_engine_subsystem(unreal.SubobjectDataSubsystem)
BASE = f"{ROOT}/built/MHC_{PV}"
DST = f"{ROOT}/{PV}/cloth/mat"
PINS = ["BaseColor", "Metallic", "Specular", "Roughness", "Anisotropy", "EmissiveColor", "Opacity", "Normal", "Tangent",
        "WorldPositionOffset", "SubsurfaceColor", "ClearCoat", "ClearCoatRoughness", "AmbientOcclusion", "Refraction",
        "PixelDepthOffset", "ShadingModel", "Displacement"] + [f"CustomizedUVs{i}" for i in range(8)]


def E(m, cls, x, y, **kw):
    e = MEL.create_material_expression(m, cls, x, y)
    for k, v in kw.items(): e.set_editor_property(k, v)
    return e


def clothed_base(base, look):
    path = f"{DST}/M_Body_Clothed"
    if EAL.does_asset_exist(path):
        EAL.delete_asset(path)
    m = EAL.duplicate_asset(base.get_path_name().split(".")[0], path)
    src = MEL.get_material_property_input_node(m, unreal.MaterialProperty.MP_MATERIAL_ATTRIBUTES)
    out_name = MEL.get_material_property_input_node_output_name(m, unreal.MaterialProperty.MP_MATERIAL_ATTRIBUTES) or ""
    brk = E(m, unreal.MaterialExpressionBreakMaterialAttributes, 600, 0)
    MEL.connect_material_expressions(src, out_name, brk, "")
    mk = E(m, unreal.MaterialExpressionMakeMaterialAttributes, 1400, 0)
    done = [p for p in PINS if p not in ("BaseColor", "Roughness") and MEL.connect_material_expressions(brk, p, mk, p)]
    # mask (UV0 = the body's UV; the UDIM tile is sampled wrapped)
    tex = C.import_textures_extra("body_cloth_mask")
    tc = E(m, unreal.MaterialExpressionTextureCoordinate, 400, 500)
    ms = E(m, unreal.MaterialExpressionTextureSampleParameter2D, 600, 500, parameter_name="ClothMask", texture=tex)
    ms.set_editor_property("sampler_type", unreal.MaterialSamplerType.SAMPLERTYPE_LINEAR_COLOR)
    MEL.connect_material_expressions(tc, "", ms, "UVs")
    om = E(m, unreal.MaterialExpressionOneMinus, 900, 500)
    MEL.connect_material_expressions(ms, "R", om, "")
    MEL.connect_material_expressions(om, "", mk, "OpacityMask")
    # tights on G
    T = look["body_tights"]
    tint = E(m, unreal.MaterialExpressionVectorParameter, 700, 700, parameter_name="TightsTint", default_value=unreal.LinearColor(*T["tint"], 1))
    edge = E(m, unreal.MaterialExpressionVectorParameter, 700, 800, parameter_name="TightsEdge", default_value=unreal.LinearColor(*T["edge"], 1))
    mul = E(m, unreal.MaterialExpressionMultiply, 900, 650)
    MEL.connect_material_expressions(brk, "BaseColor", mul, "A"); MEL.connect_material_expressions(tint, "", mul, "B")
    fr = E(m, unreal.MaterialExpressionFresnel, 700, 900); fr.set_editor_property("exponent", T["edge_exp"]); fr.set_editor_property("base_reflect_fraction", 0.0)
    ea = E(m, unreal.MaterialExpressionScalarParameter, 700, 980, parameter_name="TightsEdgeAmount", default_value=T["edge_amount"])
    fm = E(m, unreal.MaterialExpressionMultiply, 900, 900)
    MEL.connect_material_expressions(fr, "", fm, "A"); MEL.connect_material_expressions(ea, "", fm, "B")
    tl = E(m, unreal.MaterialExpressionLinearInterpolate, 1050, 700)
    MEL.connect_material_expressions(mul, "", tl, "A"); MEL.connect_material_expressions(edge, "", tl, "B"); MEL.connect_material_expressions(fm, "", tl, "Alpha")
    amt = E(m, unreal.MaterialExpressionScalarParameter, 900, 1050, parameter_name="TightsAmount", default_value=1.0)
    ga = E(m, unreal.MaterialExpressionMultiply, 1050, 1000)
    MEL.connect_material_expressions(ms, "G", ga, "A"); MEL.connect_material_expressions(amt, "", ga, "B")
    bl = E(m, unreal.MaterialExpressionLinearInterpolate, 1200, 600)
    MEL.connect_material_expressions(brk, "BaseColor", bl, "A"); MEL.connect_material_expressions(tl, "", bl, "B"); MEL.connect_material_expressions(ga, "", bl, "Alpha")
    MEL.connect_material_expressions(bl, "", mk, "BaseColor")
    tr = E(m, unreal.MaterialExpressionScalarParameter, 1050, 1150, parameter_name="TightsRough", default_value=T["rough"])
    rl = E(m, unreal.MaterialExpressionLinearInterpolate, 1200, 1100)
    MEL.connect_material_expressions(brk, "Roughness", rl, "A"); MEL.connect_material_expressions(tr, "", rl, "B"); MEL.connect_material_expressions(ga, "", rl, "Alpha")
    MEL.connect_material_expressions(rl, "", mk, "Roughness")
    MEL.connect_material_property(mk, "", unreal.MaterialProperty.MP_MATERIAL_ATTRIBUTES)
    m.set_editor_property("blend_mode", unreal.BlendMode.BLEND_MASKED)
    m.set_editor_property("opacity_mask_clip_value", 0.5)
    MEL.recompile_material(m); EAL.save_asset(path)
    log("clothed base", path, "pins passed", done)
    return m


def bp_components(bp):
    res = {}
    for h in SDS.k2_gather_subobject_data_for_blueprint(bp):
        d = SDS.k2_find_subobject_data_from_handle(h)
        o = unreal.SubobjectDataBlueprintFunctionLibrary.get_object(d)
        if o: res[o.get_name().replace("_GEN_VARIABLE", "")] = o
    return res


try:
    look = json.load(open(f"{WORK}/look/{PLAYER}_cloth_look.json"))
    mi_body = unreal.load_asset(f"{BASE}/Body/Materials/MI_Body_Baked_VT")
    mi_mid = mi_body.get_editor_property("parent")
    base = mi_mid
    while isinstance(base, unreal.MaterialInstance):
        base = base.get_editor_property("parent")
    if os.environ.get("MH_BODY_UNDO", "0") == "1":      # back to the build's own body (bare studio portraits)
        for bpn in os.environ.get("MH_BODY_BPS", f"BP_MHC_{PV}").split(","):
            bp = unreal.load_asset(f"{BASE}/{bpn}"); c = bp_components(bp)["Body"]
            c.set_editor_property("override_materials", []); c.set_editor_property("disable_post_process_blueprint", False)
            unreal.BlueprintEditorLibrary.compile_blueprint(bp); EAL.save_asset(bp.get_path_name(), only_if_is_dirty=False)
            log("body restored on", bpn)
        log("BODY CLOTHED OK (undo)"); raise SystemExit
    rebuild = os.environ.get("MH_BODY_REBUILD", "0") == "1" or not EAL.does_asset_exist(f"{DST}/MI_Body_Clothed_VT")
    def dup(src, name, parent):
        p = f"{DST}/{name}"
        if EAL.does_asset_exist(p): EAL.delete_asset(p)
        d = EAL.duplicate_asset(src.get_path_name().split(".")[0], p)
        MEL.set_material_instance_parent(d, parent); MEL.update_material_instance(d); EAL.save_asset(p)
        return d
    if rebuild or not EAL.does_asset_exist(f"{DST}/M_Body_Clothed"):   # (deleting the material while instances use it can crash: only on request)
        newbase = clothed_base(base, look)
    else:
        newbase = unreal.load_asset(f"{DST}/M_Body_Clothed")
    # the instances are ALWAYS re-derived from the current build (every ue_character.py assembly regenerates the baked textures;
    # instances copied from an earlier build point at stale textures and render white)
    mid = dup(mi_mid, mi_mid.get_name() + "_Clothed", newbase) if isinstance(mi_mid, unreal.MaterialInstance) else newbase
    body_mi = dup(mi_body, "MI_Body_Clothed_VT", mid)
    for bpn in os.environ.get("MH_BODY_BPS", f"BP_MHC_{PV},BP_MHC_{PV}_Hat").split(","):
        bp = unreal.load_asset(f"{BASE}/{bpn}")
        if bp is None: log("missing", bpn); continue
        c = bp_components(bp)["Body"]
        skm = c.get_editor_property("skeletal_mesh_asset") if hasattr(c, "skeletal_mesh_asset") else c.get_editor_property("skeletal_mesh")
        n = len(skm.materials)
        ov = [None] * n
        for i, sm_ in enumerate(skm.materials):
            if sm_.material_interface and "Body" in sm_.material_interface.get_name():
                ov[i] = body_mi
        c.set_editor_property("override_materials", ov)
        # the garments were simulated against plain linear-blend skinning (the Blender rig has no RigLogic body correctives / twist
        # distribution); the body's post-process anim BP adds those in Unreal and pushes the skin up to ~1 cm through the cloth
        if os.environ.get("MH_BODY_PP", "0") == "0":
            try:
                c.set_editor_property("disable_post_process_blueprint", True); log("body post-process anim BP disabled on", bpn)
            except Exception as e:
                log("post-process flag", e)
        unreal.BlueprintEditorLibrary.compile_blueprint(bp); EAL.save_asset(bp.get_path_name(), only_if_is_dirty=False)
        log("clothed body on", bpn, sum(1 for o in ov if o), "of", n)
    log("BODY CLOTHED OK")
except SystemExit:
    pass
except Exception:
    log("BODY CLOTHED FAILED\n" + traceback.format_exc())

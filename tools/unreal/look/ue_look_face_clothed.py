"""[look] Masked HEAD skin for the scene MetaHumans: the head mesh's neck / shoulder skirt under the garments is hidden (it showed
through collars and shoulders as skin-coloured patches; diagnosis T:/unreal/musician/look/renders/diag1).

    mh.ps1 ../look/ue_look_face_clothed.py -Cmd [-Set "LK_PLAYERS=cellist,violin_right,violin_left,viola_right;LK_UNDO=1"]

* T_LK_FaceMask_<p> <- T:/unreal/musician/look/facemask/<p>_face_cloth_mask.png (bl_face_cloth_mask.py; R = hide)
* M_LK_FaceSkin_Clothed = copy of the face skin's base material: Break -> Make Material Attributes with OpacityMask = 1 - mask.R
  (masked blend, clip 0.5); everything else passed through unchanged
* /Game/Look/People/<p>/MI_LK_Face_Clothed_mid / MI_LK_Face_Clothed = copies of the character's own face instances, re-parented
  (all skin values / textures kept), FaceClothMask = the player's mask
* the SCENE blueprints (BP_MHC_<p>_Clothed; cellist BP_MHC_cellist_Hat) get it as Face override on every head-skin slot; the studio
  blueprints BP_MHC_<p> are not touched. The DT_Main actors' Face components get the same per-instance material (their saved MIDs
  otherwise win). LK_UNDO=1 clears those overrides again."""
import json, os, sys, traceback
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "metahuman"))
import unreal
from mh_common import log, ROOT, EAL, TOOLS
MEL = unreal.MaterialEditingLibrary
SDS = unreal.get_engine_subsystem(unreal.SubobjectDataSubsystem)
D = "/Game/Look/People"
MASKS = "T:/unreal/musician/look/facemask"
PLAYERS = os.environ.get("LK_PLAYERS", "cellist,violin_right,violin_left,viola_right").split(",")
SCENE_BP = {"cellist": "BP_MHC_cellist_Hat", "violin_right": "BP_MHC_violin_right_Clothed", "violin_left": "BP_MHC_violin_left_Clothed",
            "viola_right": "BP_MHC_viola_right_Clothed"}
PINS = ["BaseColor", "Metallic", "Specular", "Roughness", "Anisotropy", "EmissiveColor", "Opacity", "Normal", "Tangent",
        "WorldPositionOffset", "SubsurfaceColor", "ClearCoat", "ClearCoatRoughness", "AmbientOcclusion", "Refraction",
        "PixelDepthOffset", "ShadingModel", "Displacement"] + [f"CustomizedUVs{i}" for i in range(8)]


def E(m, cls, x, y, **kw):
    e = MEL.create_material_expression(m, cls, x, y)
    for k, v in kw.items(): e.set_editor_property(k, v)
    return e


def import_mask(p):
    path = f"{D}/T_LK_FaceMask_{p}"
    t = unreal.AssetImportTask(); t.filename = f"{MASKS}/{p}_face_cloth_mask.png"; t.destination_path = D; t.destination_name = f"T_LK_FaceMask_{p}"
    t.automated = True; t.replace_existing = True; t.save = False
    TOOLS.import_asset_tasks([t])
    tx = unreal.load_asset(path)
    tx.set_editor_property("srgb", False)
    tx.set_editor_property("compression_settings", unreal.TextureCompressionSettings.TC_GRAYSCALE)
    EAL.save_asset(path)
    return tx


def masked_base(base, tex):
    path = f"{D}/M_LK_FaceSkin_Clothed"
    if EAL.does_asset_exist(path):
        EAL.delete_asset(path)
    m = EAL.duplicate_asset(base.get_path_name().split(".")[0], path)
    use_attr = bool(m.get_editor_property("use_material_attributes"))
    log("face base", base.get_path_name(), "material attributes", use_attr, "blend", m.get_editor_property("blend_mode"))
    tc = E(m, unreal.MaterialExpressionTextureCoordinate, 400, 900)
    ms = E(m, unreal.MaterialExpressionTextureSampleParameter2D, 600, 900, parameter_name="FaceClothMask", texture=tex)
    ms.set_editor_property("sampler_type", unreal.MaterialSamplerType.SAMPLERTYPE_LINEAR_GRAYSCALE)
    MEL.connect_material_expressions(tc, "", ms, "UVs")
    om = E(m, unreal.MaterialExpressionOneMinus, 900, 900)
    MEL.connect_material_expressions(ms, "R", om, "")
    if use_attr:
        src = MEL.get_material_property_input_node(m, unreal.MaterialProperty.MP_MATERIAL_ATTRIBUTES)
        on = MEL.get_material_property_input_node_output_name(m, unreal.MaterialProperty.MP_MATERIAL_ATTRIBUTES) or ""
        brk = E(m, unreal.MaterialExpressionBreakMaterialAttributes, 600, 0)
        MEL.connect_material_expressions(src, on, brk, "")
        mk = E(m, unreal.MaterialExpressionMakeMaterialAttributes, 1400, 0)
        done = [p for p in PINS if MEL.connect_material_expressions(brk, p, mk, p)]
        MEL.connect_material_expressions(om, "", mk, "OpacityMask")
        MEL.connect_material_property(mk, "", unreal.MaterialProperty.MP_MATERIAL_ATTRIBUTES)
        log("face base pins", done)
    else:
        MEL.connect_material_property(om, "", unreal.MaterialProperty.MP_OPACITY_MASK)
    m.set_editor_property("blend_mode", unreal.BlendMode.BLEND_MASKED)
    m.set_editor_property("opacity_mask_clip_value", 0.5)
    MEL.recompile_material(m); EAL.save_asset(path)
    return m


def bp_comp(bp, name):
    for h in SDS.k2_gather_subobject_data_for_blueprint(bp):
        o = unreal.SubobjectDataBlueprintFunctionLibrary.get_object(SDS.k2_find_subobject_data_from_handle(h))
        if o and o.get_name().replace("_GEN_VARIABLE", "") == name: return o
    return None


def skin_slots(skm):
    return [i for i, s in enumerate(skm.materials) if s.material_interface and "Face_Skin" in s.material_interface.get_name()]


R = {}
try:
    undo = os.environ.get("LK_UNDO") == "1"
    base = None; newbase = None
    for p in PLAYERS:
        bp = unreal.load_asset(f"{ROOT}/built/MHC_{p}/{SCENE_BP[p]}")
        face = bp_comp(bp, "Face")
        skm = face.get_editor_property("skeletal_mesh_asset")
        slots = skin_slots(skm)
        if undo:
            face.set_editor_property("override_materials", [])
            mi = None
        else:
            mi0 = unreal.load_asset(f"{ROOT}/built/MHC_{p}/Face/Materials/MI_Face_Skin_Baked_LOD0_VT")
            chain = [mi0]
            while isinstance(chain[-1], unreal.MaterialInstance): chain.append(chain[-1].get_editor_property("parent"))
            if newbase is None:
                base = chain[-1]; newbase = masked_base(base, import_mask(p))
            elif chain[-1] != base:
                log("WARNING different face base", chain[-1].get_path_name())
            tex = import_mask(p)
            parent = newbase
            for k, inst in reversed(list(enumerate(chain[:-1]))):          # copies, deepest parent first
                nm = "MI_LK_Face_Clothed" if k == 0 else f"MI_LK_Face_Clothed_p{k}"
                dst = f"{D}/{p}/{nm}"
                if EAL.does_asset_exist(dst): EAL.delete_asset(dst)
                d = EAL.duplicate_asset(inst.get_path_name().split(".")[0], dst)
                MEL.set_material_instance_parent(d, parent); parent = d
            mi = parent
            MEL.set_material_instance_texture_parameter_value(mi, "FaceClothMask", tex)
            MEL.update_material_instance(mi); EAL.save_asset(mi.get_path_name())
            ov = [None] * len(skm.materials)
            for i in slots: ov[i] = mi
            face.set_editor_property("override_materials", ov)
        unreal.BlueprintEditorLibrary.compile_blueprint(bp); EAL.save_asset(bp.get_path_name(), only_if_is_dirty=False)
        R[p] = {"bp": SCENE_BP[p], "slots": slots, "mi": mi.get_path_name() if mi else None, "chain": [] if undo else [c.get_path_name() for c in chain]}
        log("face clothed", p, R[p])
    # the level actors' Face components (their saved per-instance MIDs win over the blueprint default)
    unreal.EditorLoadingAndSavingUtils.load_map("/Game/DT/Maps/DT_Main")
    EAS = unreal.get_editor_subsystem(unreal.EditorActorSubsystem)
    for a in EAS.get_all_level_actors():
        cn = a.get_class().get_name()
        p = next((q for q in PLAYERS if cn.startswith(SCENE_BP[q] + "_C")), None)
        if p is None: continue
        f = next(c for c in a.get_components_by_class(unreal.SkeletalMeshComponent) if c.get_name() == "Face")
        before = [f.get_material(i).get_name() if f.get_material(i) else None for i in R[p]["slots"]]
        for i in R[p]["slots"]:
            f.set_material(i, unreal.load_asset(R[p]["mi"]) if R[p]["mi"] else None)
        R[p]["actor"] = a.get_actor_label(); R[p]["actor_before"] = before
        R[p]["actor_after"] = [f.get_material(i).get_name() if f.get_material(i) else None for i in R[p]["slots"]]
        log("level face", a.get_actor_label(), before, "->", R[p]["actor_after"])
    unreal.EditorLoadingAndSavingUtils.save_dirty_packages(True, True)
    json.dump(R, open("T:/unreal/musician/look/facemask/ue_face_clothed.json", "w"), indent=1)
    log("LOOK FACE CLOTHED OK")
except Exception:
    log("LOOK FACE CLOTHED FAILED", traceback.format_exc())

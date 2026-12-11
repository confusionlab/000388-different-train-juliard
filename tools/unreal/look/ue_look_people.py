"""[look] Persistent people-material changes in the MH project (after the characters' own scripts; rerun after ue_body_clothed.py /
ue_cloth.py rebuilds of the cellist's materials):

    mh.ps1 ../look/ue_look_people.py -Cmd [-Set "LK_TULLE_COVER=0.2"]

* the cellist's sheer sleeves: MI_Body_Clothed_VT (her clothed body) takes ClothMask = T_LK_BodyMask_cellist
  (T:/unreal/musician/look/people/cellist_body_mask_sleeves.png from bl_sleeve_tint_mask.py: her body mask + the arms under the tulle in G,
  so the arm gets the sheer-nylon tint like the legs); MI_cloth_tulle Cover (net opacity) LK_TULLE_COVER (default 0.2; was 0.4): most of the
  darkening is now on the skin itself, so a poke-through looks like the covered arm. Previous values are logged (undo = set them back)."""
import json, os, sys, traceback
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "metahuman"))
import unreal
from mh_common import log, ROOT, EAL, TOOLS
MEL = unreal.MaterialEditingLibrary
D = "/Game/Look/People"
R = {}
try:
    t = unreal.AssetImportTask(); t.filename = "T:/unreal/musician/look/people/cellist_body_mask_sleeves.png"; t.destination_path = D
    t.destination_name = "T_LK_BodyMask_cellist"; t.automated = True; t.replace_existing = True; t.save = False
    TOOLS.import_asset_tasks([t])
    tx = unreal.load_asset(f"{D}/T_LK_BodyMask_cellist")
    old = unreal.load_asset(f"{ROOT}/cellist/cloth/tex/T_body_cloth_mask") if EAL.does_asset_exist(f"{ROOT}/cellist/cloth/tex/T_body_cloth_mask") else None
    for k in ("srgb", "compression_settings", "mip_gen_settings", "filter"):
        if old is not None:
            try: tx.set_editor_property(k, old.get_editor_property(k))
            except Exception as e: log("tex prop", k, e)
    if old is None:
        tx.set_editor_property("srgb", False)
    EAL.save_asset(tx.get_path_name())
    found = {"MI_Body_Clothed_VT": [], "MI_cloth_tulle": []}
    for a in unreal.AssetRegistryHelpers.get_asset_registry().get_assets_by_path(f"{ROOT}/cellist", recursive=True):
        n = str(a.asset_name)
        if n in found: found[n].append(str(a.package_name))
    R["found"] = found; R["ClothMask_before"] = {}; R["Cover_before"] = {}
    for pth in found["MI_Body_Clothed_VT"]:
        mib = unreal.load_asset(pth)
        R["ClothMask_before"][pth] = str(MEL.get_material_instance_texture_parameter_value(mib, "ClothMask").get_path_name())
        MEL.set_material_instance_texture_parameter_value(mib, "ClothMask", tx); MEL.update_material_instance(mib); EAL.save_asset(pth)
    cover = float(os.environ.get("LK_TULLE_COVER", "0.2"))
    for pth in found["MI_cloth_tulle"]:
        mit = unreal.load_asset(pth)
        R["Cover_before"][pth] = MEL.get_material_instance_scalar_parameter_value(mit, "Cover")
        MEL.set_material_instance_scalar_parameter_value(mit, "Cover", cover); MEL.update_material_instance(mit); EAL.save_asset(pth)
    R["Cover_after"] = cover
    log("LOOK PEOPLE OK", R)
except Exception:
    log("LOOK PEOPLE FAILED", traceback.format_exc(), R)

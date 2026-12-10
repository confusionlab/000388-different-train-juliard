"""Head accessory of a player that wears MetaHuman Core grooms (viola_right's glasses from bl_glasses.py) through the hat pipeline:
<work>/hair/<p>_hat_ue.fbx -> /Game/MH/<p>/acc/SM_<p>_hat (+ material from look/<p>_look.json "accessory"), its transform relative to the
face 'head' socket measured on a fresh reference-pose actor (-> hair/<p>_hat_attach.json), path in dress_<p>.json "hat".
Then ue_mh_scene.py with MH_HAT=1 attaches it in SEQ_MH_<p> (mh_dress.attach_hat_in_sequence), the studio likewise.
  mh.ps1 ue_accessory.py -NoLock -Set "MH_PLAYER=viola_right" """
import json, os, sys, traceback
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import unreal
from mh_common import *
import mh_dress
MEL = unreal.MaterialEditingLibrary
DST = f"{ROOT}/{PV}/acc"
try:
    look = json.load(open(f"{WORK}/look/{PLAYER}_look.json")).get("accessory", {})
    path = f"{DST}/SM_{PV}_hat"
    t = unreal.AssetImportTask()
    t.filename = f"{WORK}/hair/{PV}_hat_ue.fbx"; t.destination_path = DST; t.destination_name = f"SM_{PV}_hat"
    t.automated = True; t.replace_existing = True; t.save = True
    o = unreal.FbxImportUI()
    o.import_mesh = True; o.import_as_skeletal = False; o.import_materials = False; o.import_textures = False; o.import_animations = False
    o.mesh_type_to_import = unreal.FBXImportType.FBXIT_STATIC_MESH
    sm = o.static_mesh_import_data
    sm.combine_meshes = True; sm.generate_lightmap_u_vs = False; sm.auto_generate_collision = False
    sm.import_translation = unreal.Vector(0, 0, 0); sm.import_rotation = unreal.Rotator(0, 0, 0); sm.import_uniform_scale = 1.0
    t.options = o
    TOOLS.import_asset_tasks([t])
    m = unreal.load_asset(path)
    mp = f"{DST}/M_{PV}_accessory"
    if EAL.does_asset_exist(mp):
        EAL.delete_asset(mp)
    mat = TOOLS.create_asset(f"M_{PV}_accessory", DST, unreal.Material, unreal.MaterialFactoryNew())
    for prop, val, x in ((unreal.MaterialProperty.MP_BASE_COLOR, look.get("color", [0.16, 0.21, 0.23]), 0),
                         (unreal.MaterialProperty.MP_METALLIC, look.get("metallic", 0.9), 200), (unreal.MaterialProperty.MP_ROUGHNESS, look.get("roughness", 0.32), 300)):
        if isinstance(val, list):
            e = MEL.create_material_expression(mat, unreal.MaterialExpressionConstant3Vector, -400, x); e.set_editor_property("constant", unreal.LinearColor(*val, 1))
        else:
            e = MEL.create_material_expression(mat, unreal.MaterialExpressionConstant, -400, x); e.set_editor_property("r", float(val))
        MEL.connect_material_property(e, "", prop)
    MEL.recompile_material(mat); EAL.save_asset(mp)
    for i in range(len(m.static_materials)):
        m.set_material(i, mat)
    EAL.save_asset(path, only_if_is_dirty=False)
    d = json.load(open(mh_dress._DF)) if os.path.exists(mh_dress._DF) else {}
    d["hat"] = m.get_path_name(); json.dump(d, open(mh_dress._DF, "w"), indent=1)
    if os.path.exists(mh_dress.ATTACH):
        os.remove(mh_dress.ATTACH)
    a = mh_dress.EAS.spawn_actor_from_object(unreal.load_asset(f"{ROOT}/built/MHC_{PV}/BP_MHC_{PV}"), unreal.Vector(0, 0, 0), unreal.Rotator(0, 0, 0))
    rel = mh_dress._rel_from_ref(mh_dress.comps(a)["Face"])
    mh_dress.EAS.destroy_actor(a)
    bb = m.get_bounding_box()
    log("ACCESSORY OK", path, "bbox", bb.min, bb.max, "attach", rel)
except Exception:
    log("ACCESSORY FAILED\n" + traceback.format_exc())

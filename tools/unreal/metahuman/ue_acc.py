"""Round 2 accessories into Unreal (meshes from bl_accessory.py: <work>/acc/<p>/<item>_ue.fbx + <item>.json).

  mh.ps1 ue_acc.py -NoLock -Set "MH_PLAYER=viola_right[;MH_ACC_STEPS=import,measure,scene]"
import   every <item>.json of the player -> static mesh /Game/MH/<p>/acc/SM_<p>_<item> + one material per slot M_<p>_acc_<slot>
         (params from the json: color, metallic, roughness, specular, clear coat (pearl, watch glass), fuzz (headband), sheen_tint (pearl))
measure  the item's transform relative to its socket (Face 'head' or a Body bone = the dominant skin bone under it) on a fresh
         reference-pose actor: inverse of the socket's component-space transform -> <work>/acc/<p>/acc_ue.json (read by mh_dress)
scene    DT_Main: actors MH_<p>_acc_<item> (riding CoachRig) + attach tracks in the existing SEQ_MH_<p>, without rebuilding it.
After a character rebuild (ue_character -> ... -> ue_mh_scene.py) the accessories come back by themselves (ue_mh_scene / ue_studio call
mh_dress.spawn_acc / attach_acc_in_sequence); re-run "measure" (or everything) only if the skeleton's reference pose changed.
"""
import glob, json, os, sys, traceback
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import unreal
from mh_common import *
import mh_dress
MEL = unreal.MaterialEditingLibrary
EAS = unreal.get_editor_subsystem(unreal.EditorActorSubsystem)
DST = f"{ROOT}/{PV}/acc"
ADIR = f"{WORK}/acc/{PV}"
steps = os.environ.get("MH_ACC_STEPS", "import,measure,scene").split(",")


def _c(m, cls, x, y, **kw):
    e = MEL.create_material_expression(m, cls, x, y)
    for k, v in kw.items():
        e.set_editor_property(k, v)
    return e


def material(slot, p):
    """one material per slot; MakeMaterialAttributes (the Python MaterialProperty enum has no CustomData0/1 = clear coat, as ue_materials.py)"""
    name = f"M_{PV}_acc_{slot[2:] if slot.startswith('M_') else slot}"
    path = f"{DST}/{name}"
    if EAL.does_asset_exist(path):
        EAL.delete_asset(path)
    m = TOOLS.create_asset(name, DST, unreal.Material, unreal.MaterialFactoryNew())
    m.set_editor_property("use_material_attributes", True)
    if p.get("clearcoat"):
        m.set_editor_property("shading_model", unreal.MaterialShadingModel.MSM_CLEAR_COAT)
    mk = _c(m, unreal.MaterialExpressionMakeMaterialAttributes, -200, 0)
    col = _c(m, unreal.MaterialExpressionConstant3Vector, -700, -200, constant=unreal.LinearColor(*p.get("color", [0.5, 0.5, 0.5]), 1))
    base = col
    if "sheen_tint" in p or "fuzz" in p:              # grazing-angle term: pearl orient (tinted), fabric fuzz
        fr = _c(m, unreal.MaterialExpressionFresnel, -700, -350)
        fr.set_editor_property("exponent", 3.0); fr.set_editor_property("base_reflect_fraction", 0.0)
        tint = p.get("fuzz") or [v * 0.25 for v in p["sheen_tint"]]
        tc = _c(m, unreal.MaterialExpressionConstant3Vector, -700, -450, constant=unreal.LinearColor(*tint, 1))
        mu = _c(m, unreal.MaterialExpressionMultiply, -500, -400)
        MEL.connect_material_expressions(fr, "", mu, "A"); MEL.connect_material_expressions(tc, "", mu, "B")
        ad = _c(m, unreal.MaterialExpressionAdd, -350, -250)
        MEL.connect_material_expressions(col, "", ad, "A"); MEL.connect_material_expressions(mu, "", ad, "B")
        base = ad
    MEL.connect_material_expressions(base, "", mk, "BaseColor")
    vals = [("Metallic", p.get("metallic", 0.0)), ("Roughness", p.get("roughness", 0.5)), ("Specular", p.get("specular", 0.5))]
    if p.get("clearcoat"):
        vals += [("ClearCoat", p["clearcoat"]), ("ClearCoatRoughness", p.get("clearcoat_roughness", 0.05))]
    for k, (pin, v) in enumerate(vals):
        MEL.connect_material_expressions(_c(m, unreal.MaterialExpressionConstant, -450, k * 80, r=float(v)), "", mk, pin)
    MEL.connect_material_property(mk, "", unreal.MaterialProperty.MP_MATERIAL_ATTRIBUTES)
    MEL.recompile_material(m); EAL.save_asset(path)
    return m


def import_item(info):
    item = info["item"]
    t = unreal.AssetImportTask()
    t.filename = info["fbx"]; t.destination_path = DST; t.destination_name = f"SM_{PV}_{item}"
    t.automated = True; t.replace_existing = True; t.save = True
    o = unreal.FbxImportUI()
    o.import_mesh = True; o.import_as_skeletal = False; o.import_materials = False; o.import_textures = False; o.import_animations = False
    o.mesh_type_to_import = unreal.FBXImportType.FBXIT_STATIC_MESH
    sm = o.static_mesh_import_data
    sm.combine_meshes = True; sm.generate_lightmap_u_vs = False; sm.auto_generate_collision = False
    sm.import_translation = unreal.Vector(0, 0, 0); sm.import_rotation = unreal.Rotator(0, 0, 0); sm.import_uniform_scale = 1.0
    t.options = o
    TOOLS.import_asset_tasks([t])
    path = f"{DST}/SM_{PV}_{item}"
    m = unreal.load_asset(path)
    slots = [str(s.material_slot_name) for s in m.static_materials]
    for i, s in enumerate(slots):
        key = next((k for k in info["materials"] if s.startswith(k) or k.startswith(s)), None)
        m.set_material(i, material(key or s, info["materials"].get(key, {})))
    EAL.save_asset(path, only_if_is_dirty=False)
    bb = m.get_bounding_box()
    log("acc mesh", path, "slots", slots, "bbox", bb.min, bb.max)
    return m.get_path_name()


try:
    items = [json.load(open(f)) for f in sorted(glob.glob(f"{ADIR}/*.json")) if os.path.basename(f) != "acc_ue.json"]
    items = [i for i in items if "fbx" in i and "item" in i]
    want = os.environ.get("MH_ACC_ITEMS")
    if want:
        items = [i for i in items if i["item"] in want.split(",")]
    db = json.load(open(mh_dress.ACC_UE)) if os.path.exists(mh_dress.ACC_UE) else {"items": []}
    cur = {i["name"]: i for i in db["items"]}
    if "import" in steps:
        for info in items:
            cur.setdefault(info["item"], {})
            cur[info["item"]].update({"name": info["item"], "mesh": import_item(info), "comp": info["comp"], "socket": info["socket"]})
    if "measure" in steps:
        a = EAS.spawn_actor_from_object(unreal.load_asset(f"{ROOT}/built/MHC_{PV}/BP_MHC_{PV}"), unreal.Vector(0, 0, 0), unreal.Rotator(0, 0, 0))
        comps = mh_dress.comps(a)
        for name, it in cur.items():
            st = comps[it["comp"]].get_socket_transform(it["socket"], unreal.RelativeTransformSpace.RTS_COMPONENT)
            rel = st.inverse(); r = rel.rotation.rotator()
            it["loc"] = [rel.translation.x, rel.translation.y, rel.translation.z]; it["rot"] = [r.roll, r.pitch, r.yaw]
            it["socket_ref_cm"] = [st.translation.x, st.translation.y, st.translation.z]
            log("acc measure", name, it["comp"], it["socket"], "socket (component cm)", st.translation, "rel", it["loc"], it["rot"])
        EAS.destroy_actor(a)
    db["items"] = list(cur.values())
    db["note"] = "accessory mesh transform relative to its socket (inverse of the reference socket transform, component space); ue_acc.py"
    json.dump(db, open(mh_dress.ACC_UE, "w"), indent=1)
    if "scene" in steps:
        LES = unreal.get_editor_subsystem(unreal.LevelEditorSubsystem)
        LES.load_level("/Game/DT/Maps/DT_Main")
        label = "MH_" + PV
        mh = next(x for x in EAS.get_all_level_actors() if x.get_actor_label() == label)
        acc = mh_dress.spawn_acc(mh)
        for x in acc:
            x.set_folder_path("Players"); ride_coach(x, EAS)
        LES.save_current_level()
        seq = unreal.load_asset(f"{ROOT}/Seq/SEQ_MH_{PV}")
        n = seq.get_playback_end()
        ab = next(b for b in seq.get_possessables() if str(b.get_display_name()) == label)
        mh_dress.attach_acc_in_sequence(seq, ab, label, n)
        EAL.save_asset(seq.get_path_name())
        LES.save_current_level()
    log("ACC OK", [(i["name"], i["comp"], i["socket"]) for i in db["items"]])
except Exception:
    log("ACC FAILED\n" + traceback.format_exc())

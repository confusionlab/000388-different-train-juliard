"""Hair groom candidates on a built MetaHuman, for a side-by-side studio render (pick the stock groom closest to the source model).

  mh.ps1 ue_groom_test.py -NoLock -Set "MH_PLAYER=violin_right;MH_GROOMS=Hair_S_Messy,Hair_M_BobCurly"
Per candidate: a copy of BP_MHC_<p> (BP_MHC_<p>_G<k>) whose Hair component wears the MetaHuman Core groom, bound to the character's face
mesh (new GroomBinding /Game/MH/<p>/hair/GB_test_<groom>), with the player's hair colour instance (ue_dress_stock.py MI_<p>_Hair_0).
Then:  mh.ps1 ue_studio.py -Set "MH_PLAYER=<p>;MH_SKINS=bp:BP_MHC_<p>_G0,bp:BP_MHC_<p>_G1,...;MH_YAWS=0,60"  (mh_dress.bp_path 'bp:')
List: <work>/groom_test_<p>.json."""
import json, os, sys, traceback
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import unreal
from mh_common import *
SDS = unreal.get_engine_subsystem(unreal.SubobjectDataSubsystem)


def bp_components(bp):
    res = {}
    for h in SDS.k2_gather_subobject_data_for_blueprint(bp):
        o = unreal.SubobjectDataBlueprintFunctionLibrary.get_object(SDS.k2_find_subobject_data_from_handle(h))
        if o: res[o.get_name().replace("_GEN_VARIABLE", "")] = o
    return res

BASE = f"{ROOT}/built/MHC_{PV}"
DST = f"{ROOT}/{PV}/hair"
try:
    skm = unreal.load_asset(f"{BASE}/Face/SKM_MHC_{PV}_FaceMesh")
    mi = unreal.load_asset(f"{DST}/MI_{PV}_Hair_0")
    out = {}
    for k, gname in enumerate(os.environ["MH_GROOMS"].split(",")):
        g = unreal.load_asset(f"/MetaHumanCharacter/Optional/Grooms/GroomAssets/Hair/{gname}/{gname}")
        if g is None:
            log("missing groom", gname); continue
        bpath = f"{DST}/GB_test_{gname}"
        if EAL.does_asset_exist(bpath):
            EAL.delete_asset(bpath)
        b = unreal.GroomLibrary.create_new_groom_binding_asset_with_path(bpath, g, skm, 100, None, 0)
        EAL.save_asset(b.get_path_name(), only_if_is_dirty=False)
        p2 = f"{BASE}/BP_MHC_{PV}_G{k}"
        if EAL.does_asset_exist(p2):
            EAL.delete_asset(p2)
        bp = EAL.duplicate_asset(f"{BASE}/BP_MHC_{PV}", p2)
        c = bp_components(bp)["Hair"]
        c.set_editor_property("groom_asset", g); c.set_editor_property("binding_asset", b)
        n = len(g.get_editor_property("hair_groups_materials"))
        c.set_editor_property("override_materials", [mi] * max(1, n) if mi else [])
        unreal.BlueprintEditorLibrary.compile_blueprint(bp)
        EAL.save_asset(p2, only_if_is_dirty=False)
        out[f"G{k}"] = {"groom": gname, "bp": p2, "binding": b.get_path_name()}
        log("groom test", k, gname)
    json.dump(out, open(f"{WORK}/groom_test_{PV}.json", "w"), indent=1)
    log("GROOM TEST OK", out)
except Exception:
    log("GROOM TEST FAILED\n" + traceback.format_exc())

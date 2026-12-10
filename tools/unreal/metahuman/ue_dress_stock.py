"""Post-assembly dressing of a MetaHuman that wears MetaHuman Core grooms (violin_left, viola_right, violin_right; the cellist has her own
strand groom and hat: ue_dress.py). Re-run after every ue_character.py build (the build regenerates the blueprint and its groom instances).

  mh.ps1 ue_dress_stock.py -NoLock -Set "MH_PLAYER=violin_right"
1. colour: a child instance of every groom material the build made (hair strands / cards / helmet, brows, lashes, peach fuzz, beard)
   with the player's parameters from <work>/look/<player>_look.json "groom_mi": {"Hair": {"hairMelanin": .., ...}, "Eyebrows": {..}, ...}
   (the wardrobe's own parameter values are not exposed headless: ue_character.py logged "params []"), set as the groom component's
   override materials on BP_MHC_<player> (and the variants listed in MH_DRESS_BPS);
2. every groom of the build: ray-tracing geometry ON (the path tracer skips strand hair otherwise), strand simulation OFF (deterministic renders);
3. BP_MHC_<player>_Clothed: a copy for the carriage (ue_body_clothed.py puts the clothed body on it); MH_CLOTHED_COPY=0 skips it;
4. lists every groom component, its groom / binding and material parameters -> <work>/dress_<player>.json.
"""
import json, os, sys, traceback
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import unreal
from mh_common import *

MEL = unreal.MaterialEditingLibrary
SDS = unreal.get_engine_subsystem(unreal.SubobjectDataSubsystem)
BASE = f"{ROOT}/built/MHC_{PV}"
DST = f"{ROOT}/{PV}/hair"
GROOM_COMPS = ("Hair", "Eyebrows", "Eyelashes", "Peachfuzz", "Beard", "Mustache")
info = {"components": {}, "grooms": {}}


def bp_components(bp):
    res = {}
    for h in SDS.k2_gather_subobject_data_for_blueprint(bp):
        d = SDS.k2_find_subobject_data_from_handle(h)
        o = unreal.SubobjectDataBlueprintFunctionLibrary.get_object(d)
        if o:
            res[o.get_name().replace("_GEN_VARIABLE", "")] = o
    return res


def groom_setup(g):
    rend = list(g.get_editor_property("hair_groups_rendering")); out = []
    for r in rend:
        r2 = unreal.HairGroupsRendering(); r2.import_text(r.export_text().replace("bUseHairRaytracingGeometry=False", "bUseHairRaytracingGeometry=True")); out.append(r2)
    g.set_editor_property("hair_groups_rendering", out)
    try:
        phys = list(g.get_editor_property("hair_groups_physics"))
        for p in phys:
            ss = p.get_editor_property("solver_settings"); ss.set_editor_property("enable_simulation", False); p.set_editor_property("solver_settings", ss)
        g.set_editor_property("hair_groups_physics", phys)
    except Exception as e:
        log("groom physics:", str(e)[:200])
    EAL.save_asset(g.get_path_name(), only_if_is_dirty=False)
    return len(out)


def child_mi(src, name, params):
    path = f"{DST}/{name}"
    mi = unreal.load_asset(path) if EAL.does_asset_exist(path) else TOOLS.create_asset(name, DST, unreal.MaterialInstanceConstant, unreal.MaterialInstanceConstantFactoryNew())
    MEL.set_material_instance_parent(mi, src)
    known = [str(n) for n in MEL.get_scalar_parameter_names(src)]
    vecs = [str(n) for n in MEL.get_vector_parameter_names(src)]
    used = {}
    for k, v in params.items():
        if isinstance(v, (list, tuple)) and k in vecs:
            MEL.set_material_instance_vector_parameter_value(mi, k, unreal.LinearColor(*v)); used[k] = v
        elif k in known:
            MEL.set_material_instance_scalar_parameter_value(mi, k, float(v)); used[k] = v
    MEL.update_material_instance(mi); EAL.save_asset(path)
    return mi, used, known, vecs


try:
    look = json.load(open(f"{WORK}/look/{PLAYER}_look.json"))
    gmi = look.get("groom_mi", {})
    for a in EAL.list_assets(f"{BASE}/Grooms", recursive=False):
        o = unreal.load_asset(a.split(".")[0])
        if isinstance(o, unreal.GroomAsset):
            info["grooms"][o.get_name()] = groom_setup(o)
    log("grooms: rt geometry on, simulation off", info["grooms"])
    bps = [f"BP_MHC_{PV}"] + [b for b in os.environ.get("MH_DRESS_BPS", "").split(",") if b]
    made = {}
    for bpn in bps:
        bp = unreal.load_asset(f"{BASE}/{bpn}")
        if bp is None:
            log("missing blueprint", bpn); continue
        comps = bp_components(bp)
        for cname in GROOM_COMPS:
            c = comps.get(cname)
            g = c.get_editor_property("groom_asset") if c else None
            if not g:
                continue
            if c.get_editor_property("binding_asset") is None:
                # first builds (MH_STEPS with dup) left the groom components without their binding: the groom then stays in the
                # reference pose in animated renders (floating hair). The build made the bindings: assign <groom>_Binding.
                bpath = f"{BASE}/Grooms/{g.get_name()}_Binding"
                bnd = unreal.load_asset(bpath) if EAL.does_asset_exist(bpath) else None
                if bnd is None:
                    skm = unreal.load_asset(f"{BASE}/Face/SKM_MHC_{PV}_FaceMesh")
                    bnd = unreal.GroomLibrary.create_new_groom_binding_asset_with_path(f"{DST}/GB_{PV}_{cname}", g, skm, 100, None, 0)
                    EAL.save_asset(bnd.get_path_name(), only_if_is_dirty=False)
                c.set_editor_property("binding_asset", bnd)
                log(bpn, cname, "binding assigned", bnd.get_path_name())
            ov = []
            rec = {"groom": g.get_path_name(), "binding": (c.get_editor_property("binding_asset").get_path_name() if c.get_editor_property("binding_asset") else None), "slots": []}
            for i, hm in enumerate(g.get_editor_property("hair_groups_materials")):
                src = hm.get_editor_property("material")
                slot = str(hm.get_editor_property("slot_name"))
                if src is None or cname not in gmi:
                    ov.append(None); rec["slots"].append({"slot": slot, "material": src.get_path_name() if src else None}); continue
                key = (cname, src.get_path_name())
                if key not in made:
                    made[key] = child_mi(src, f"MI_{PV}_{cname}_{i}", gmi[cname])
                mi, used, known, vecs = made[key]
                ov.append(mi)
                rec["slots"].append({"slot": slot, "material": src.get_path_name(), "override": mi.get_path_name(), "set": used, "scalar_params": known, "vector_params": vecs})
            c.set_editor_property("override_materials", ov)
            info["components"].setdefault(bpn, {})[cname] = rec
            log(bpn, cname, g.get_name(), "slots", [(s["slot"], s.get("set")) for s in rec["slots"]])
        unreal.BlueprintEditorLibrary.compile_blueprint(bp)
        EAL.save_asset(bp.get_path_name(), only_if_is_dirty=False)
    if os.environ.get("MH_CLOTHED_COPY", "1") == "1":     # carriage variant (garments + clothed body: ue_body_clothed.py), the base stays bare (studio)
        p2 = f"{BASE}/BP_MHC_{PV}_Clothed"
        if EAL.does_asset_exist(p2):
            EAL.delete_asset(p2)
        EAL.duplicate_asset(f"{BASE}/BP_MHC_{PV}", p2)
        EAL.save_asset(p2, only_if_is_dirty=False)
        info["clothed_bp"] = p2
        log("clothed variant", p2)
    json.dump(info, open(f"{WORK}/dress_{PV}.json", "w"), indent=1)
    log("DRESS STOCK OK", PV)
except Exception:
    log("DRESS STOCK FAILED\n" + traceback.format_exc())

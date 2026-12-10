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
Custom strand groom (replaces the stock Hair groom; brows / lashes / peach fuzz stay stock): <work>/look/<player>_hair_look.json with
   {"custom": true, "abc": "hair/<player>_hair_ue.abc", "scalar": {MI_Hair parameters}} (groom from hair_quiff.py + hair_export.py, grown on the
   built face) -> /Game/MH/<player>/hair/GR_<player>_hair (import without conversion; MH_REIMPORT=1 re-imports), binding GB_<player>_hair to
   the face mesh, MI_<player>_hair (child of MetaHuman MI_Hair), ray-tracing strands on, simulation off; put on the Hair component of every
   dressed blueprint (and so on the _Clothed copy).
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


def hair_sim(g, c, prm):
    """round 4 (viola_right's long hair resting on the shoulders when seated): Niagara strand simulation on the groups in prm["groups"]
    (others stay rigid, e.g. the bangs), generated guides, gravity preloading (keeps the groomed shape at rest), collisions with the
    Body's physics asset (set on the groom component). look/<p>_look.json "hair_sim": {groups, guide_density, preload, bend, damping,
    drag, radius, friction, substeps, iterations}."""
    phys = list(g.get_editor_property("hair_groups_physics"))
    interp = list(g.get_editor_property("hair_groups_interpolation"))
    groups = prm.get("groups", list(range(len(phys))))
    for i, p in enumerate(phys):
        ss = p.get_editor_property("solver_settings")
        on = i in groups
        ss.set_editor_property("enable_simulation", on)
        if on:
            ss.set_editor_property("gravity_preloading", float(prm.get("preload", 0.8)))
            ss.set_editor_property("sub_steps", int(prm.get("substeps", 5))); ss.set_editor_property("iteration_count", int(prm.get("iterations", 5)))
            ef = p.get_editor_property("external_forces"); ef.set_editor_property("air_drag", float(prm.get("drag", 0.1))); p.set_editor_property("external_forces", ef)
            mc = p.get_editor_property("material_constraints")
            bc = mc.get_editor_property("bend_constraint")
            bc.set_editor_property("bend_stiffness", float(prm.get("bend", 0.01))); bc.set_editor_property("bend_damping", float(prm.get("damping", 0.005)))
            mc.set_editor_property("bend_constraint", bc)
            cc = mc.get_editor_property("collision_constraint")
            cc.set_editor_property("collision_radius", float(prm.get("radius", 0.1)))
            cc.set_editor_property("static_friction", float(prm.get("friction", 0.1))); cc.set_editor_property("kinetic_friction", float(prm.get("friction", 0.1)))
            mc.set_editor_property("collision_constraint", cc)
            p.set_editor_property("material_constraints", mc)
        p.set_editor_property("solver_settings", ss)
    g.set_editor_property("hair_groups_physics", phys)
    if prm.get("guide_density") is not None:
        for i, it in enumerate(interp):
            if i in groups:
                st = it.get_editor_property("interpolation_settings")
                st.set_editor_property("guide_type", unreal.GroomGuideType.GENERATED)
                st.set_editor_property("hair_to_guide_density", float(prm["guide_density"]))
                it.set_editor_property("interpolation_settings", st)
        g.set_editor_property("hair_groups_interpolation", interp)
    EAL.save_asset(g.get_path_name(), only_if_is_dirty=False)
    pa = None
    try:
        body = unreal.load_asset(f"{BASE}/Body/SKM_MHC_{PV}_BodyMesh") or None
        pa = body.get_editor_property("physics_asset") if body else None
    except Exception as e:
        log("hair sim: body physics asset:", str(e)[:200])
    for k, v in (("physics_asset", pa), ("simulation_enabled", True), ("enable_simulation", True)):
        if v is None:
            continue
        try:
            c.set_editor_property(k, v)
        except Exception as e:
            log("hair sim: component", k, str(e)[:160])
    log("hair sim on", g.get_name(), "groups", groups, "physics asset", pa.get_path_name() if pa else None)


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


def custom_groom():
    """-> (groom, binding, material) from look/<player>_hair_look.json, or None."""
    f = f"{WORK}/look/{PLAYER}_hair_look.json"
    if not os.path.exists(f):
        return None
    hl = json.load(open(f))
    if not hl.get("custom"):
        return None
    name = f"GR_{PV}_hair"; path = f"{DST}/{name}"
    if not EAL.does_asset_exist(path) or os.environ.get("MH_REIMPORT") == "1":
        t = unreal.AssetImportTask()
        t.filename = f"{WORK}/{hl['abc']}"; t.destination_path = DST; t.destination_name = name
        t.automated = True; t.replace_existing = True; t.save = True
        o = unreal.GroomImportOptions(); cs = o.conversion_settings
        cs.rotation = unreal.Vector(0, 0, 0); cs.scale = unreal.Vector(1, 1, 1); o.conversion_settings = cs     # file is in Unreal space
        t.options = o
        TOOLS.import_asset_tasks([t])
        log("custom groom imported", t.filename, t.imported_object_paths)
    g = unreal.load_asset(path)
    if g is None:
        raise RuntimeError("custom groom import failed")
    parent = unreal.load_asset("/MetaHumanCharacter/Optional/Grooms/Materials/MI_Hair")
    ref = unreal.load_asset(f"{BASE}/Grooms/MI_WI_Eyebrows_M_Full_Hair") or unreal.load_asset(f"{BASE}/Grooms/MI_WI_Eyelashes_S_Fine_Hair")
    if ref is not None and getattr(ref, "parent", None) is not None:
        parent = ref.parent
    mpath = f"{DST}/MI_{PV}_hair"
    mi = unreal.load_asset(mpath) if EAL.does_asset_exist(mpath) else TOOLS.create_asset(f"MI_{PV}_hair", DST, unreal.MaterialInstanceConstant, unreal.MaterialInstanceConstantFactoryNew())
    MEL.set_material_instance_parent(mi, parent)
    known = [str(n) for n in MEL.get_scalar_parameter_names(parent)]
    for k, v in hl.get("scalar", {}).items():
        if k in known:
            MEL.set_material_instance_scalar_parameter_value(mi, k, float(v))
        else:
            log("custom groom: unknown material parameter", k)
    MEL.update_material_instance(mi); EAL.save_asset(mpath)
    m = unreal.HairGroupsMaterial(); m.set_editor_property("material", mi); m.set_editor_property("slot_name", "Hair")
    g.set_editor_property("hair_groups_materials", [m])
    import re
    out = []
    for r in g.get_editor_property("hair_groups_rendering"):
        txt = r.export_text().replace("bUseHairRaytracingGeometry=False", "bUseHairRaytracingGeometry=True")
        txt = re.sub(r'MaterialSlotName="?[^,)"]*"?', 'MaterialSlotName="Hair"', txt) if "MaterialSlotName=" in txt else (txt[:-1] + ',MaterialSlotName="Hair")')
        r2 = unreal.HairGroupsRendering(); r2.import_text(txt); out.append(r2)
    g.set_editor_property("hair_groups_rendering", out)
    groom_setup(g)                       # rt on (again), simulation off, saved
    skm = unreal.load_asset(f"{BASE}/Face/SKM_MHC_{PV}_FaceMesh")
    bpath = f"{DST}/GB_{PV}_hair"
    if EAL.does_asset_exist(bpath):
        EAL.delete_asset(bpath)
    bnd = unreal.GroomLibrary.create_new_groom_binding_asset_with_path(bpath, g, skm, 100, None, 0)
    if bnd is None:
        raise RuntimeError("custom groom binding failed")
    EAL.save_asset(bnd.get_path_name(), only_if_is_dirty=False)
    log("custom groom", g.get_path_name(), "binding", bnd.get_path_name(), "material", mpath, "groups", len(out))
    info["custom_groom"] = {"groom": g.get_path_name(), "binding": bnd.get_path_name(), "material": mpath}
    return g, bnd, mi


try:
    look = json.load(open(f"{WORK}/look/{PLAYER}_look.json"))
    CUSTOM = custom_groom()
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
            if cname == "Hair" and CUSTOM and c is not None:
                c.set_editor_property("groom_asset", CUSTOM[0]); c.set_editor_property("binding_asset", CUSTOM[1])
                c.set_editor_property("override_materials", [CUSTOM[2]])
                info["components"].setdefault(bpn, {})[cname] = {"groom": CUSTOM[0].get_path_name(), "binding": CUSTOM[1].get_path_name(), "custom": True}
                log(bpn, "Hair: custom groom", CUSTOM[0].get_name())
                continue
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
            if cname == "Hair" and look.get("hair_sim"):
                try:
                    hair_sim(g, c, look["hair_sim"])
                except Exception:
                    log("hair sim FAILED " + traceback.format_exc()[-1500:])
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
    _df = f"{WORK}/dress_{PV}.json"                   # keep entries other steps own (ue_accessory.py's "hat": viola_right's glasses)
    if os.path.exists(_df):
        for k, v in json.load(open(_df)).items():
            info.setdefault(k, v)
    json.dump(info, open(_df, "w"), indent=1)
    log("DRESS STOCK OK", PV)
except Exception:
    log("DRESS STOCK FAILED\n" + traceback.format_exc())

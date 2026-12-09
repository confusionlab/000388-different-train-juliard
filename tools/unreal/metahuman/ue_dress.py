"""Post-assembly dressing of the cellist MetaHuman (re-run after every ue_character.py / ue_assemble.py build, which regenerates the blueprint):

  mh.ps1 ue_dress.py [-Set "MH_REIMPORT=1"]      (hidden editor; groom builds need the GPU-less editor at least)
1. real strand hair: <work>/hair/cellist_hair_ue.abc (+ _ue_hat.abc without the flyaways under the hat) -> /Game/MH/cellist/hair/GR_cellist_hair(_hat),
   bound to the face mesh (GroomBinding, head-skin section 0), MetaHuman hair material instance MI_cellist_hair (melanin from look/cellist_hair_look.json)
2. the pillbox hat with its rose: <work>/hair/cellist_hat_ue.fbx -> /Game/MH/cellist/hat/SM_cellist_hat (+ felt / fabric materials); it is attached per actor to the
   'head' socket by mh_dress.attach_hat (studio + carriage scripts), relative transform stored in <work>/hair/hat_attach.json
3. skin options on the same character:
   Option 1 = MetaHuman skin (the assembled baked maps, synthesized, no baked light): BP_MHC_cellist
   Option 2 = photo-mapped delit albedo (<work>/skin/cellist_head_albedo_photo.png, _body_albedo_photo.png) on child material instances
              MI_*_Photo of every face-skin LOD and the body: BP_MHC_cellist_Photo (a copy of the blueprint with those overrides)
   Hat variants BP_MHC_cellist_Hat / _Photo_Hat carry the groom without the flyaways under the hat (the hat mesh itself is a separate actor:
   placed in reference-pose space in the studio, attached to the 'head' socket by a Sequencer attach track in the carriage, see ue_mh_scene.py).
Writes <work>/dress.json."""
import json, os, sys, traceback
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import unreal
from mh_common import *

MEL = unreal.MaterialEditingLibrary
SDS = unreal.get_engine_subsystem(unreal.SubobjectDataSubsystem)
BASE = f"{ROOT}/built/MHC_{PV}"
DST = f"{ROOT}/{PV}"
REIMPORT = os.environ.get("MH_REIMPORT") == "1"
MH_FRESH = os.environ.get("MH_FRESH") == "1"
info = {}
FACIAL = {}


def import_groom(abc, name):
    path = f"{DST}/hair/{name}"
    if EAL.does_asset_exist(path) and not REIMPORT:
        return unreal.load_asset(path)
    t = unreal.AssetImportTask()
    t.filename = abc; t.destination_path = f"{DST}/hair"; t.destination_name = name
    t.automated = True; t.replace_existing = True; t.save = True
    o = unreal.GroomImportOptions()
    cs = o.conversion_settings
    cs.rotation = unreal.Vector(0, 0, 0); cs.scale = unreal.Vector(1, 1, 1)       # the file is already in Unreal space (cm, (x,-y,z))
    o.conversion_settings = cs
    t.options = o
    TOOLS.import_asset_tasks([t])
    g = unreal.load_asset(path)
    if g is None:
        raise RuntimeError("groom import failed " + abc)
    log("groom imported", name, t.imported_object_paths)
    return g


def setup_groom(g, mi):
    # no simulation (sleek, pinned hair), strands everywhere, the hair material on every group
    try:
        mats = g.get_editor_property("hair_groups_materials")
        m = unreal.HairGroupsMaterial(); m.set_editor_property("material", mi); m.set_editor_property("slot_name", "Hair")
        g.set_editor_property("hair_groups_materials", [m])
        rend = list(g.get_editor_property("hair_groups_rendering"))
        out = []
        for r in rend:                                     # MaterialSlotName is a plain UPROPERTY(): set it through the struct's text form
            txt = r.export_text()
            txt = txt.replace("bUseHairRaytracingGeometry=False", "bUseHairRaytracingGeometry=True")   # the path tracer only sees ray-tracing hair
            if "MaterialSlotName=" in txt:
                import re
                txt = re.sub(r'MaterialSlotName="?[^,)"]*"?', 'MaterialSlotName="Hair"', txt)
            else:
                txt = txt[:-1] + ',MaterialSlotName="Hair")' if txt.endswith(")") else txt
            r2 = unreal.HairGroupsRendering(); r2.import_text(txt)
            out.append(r2)
        log("rendering text", rend[0].export_text()[:300], "->", out[0].export_text()[:300])
        g.set_editor_property("hair_groups_rendering", out)
    except Exception as e:
        log("groom material:", str(e)[:300])
    try:
        phys = list(g.get_editor_property("hair_groups_physics"))
        for p in phys:
            ss = p.get_editor_property("solver_settings"); ss.set_editor_property("enable_simulation", False); p.set_editor_property("solver_settings", ss)
        g.set_editor_property("hair_groups_physics", phys)
    except Exception as e:
        log("groom physics:", str(e)[:300])
    EAL.save_asset(g.get_path_name(), only_if_is_dirty=False)
    log("groom", g.get_name(), "groups", g.get_editor_property("hair_groups_rendering").__len__())


def binding(g, skm, name):
    path = f"{DST}/hair/{name}"
    if EAL.does_asset_exist(path):
        if not REIMPORT:
            b = unreal.load_asset(path)
            if b.get_editor_property("groom") == g and b.get_editor_property("target_skeletal_mesh") == skm:
                return b
        EAL.delete_asset(path)
    b = unreal.GroomLibrary.create_new_groom_binding_asset_with_path(path, g, skm, 100, None, 0)
    if b is None:
        raise RuntimeError("binding failed " + name)
    EAL.save_asset(b.get_path_name(), only_if_is_dirty=False)
    log("binding", b.get_path_name())
    return b


def hair_material():
    look = {"hairMelanin": 0.93, "hairRedness": 0.22, "HairRoughness": 0.30, "RoughnessOverall": 0.45, "MelaninVariationFine": 0.5, "MelaninVariationRough": 0.25}
    f = f"{WORK}/look/{PLAYER}_hair_look.json"
    if os.path.exists(f):
        look.update(json.load(open(f)).get("scalar", {}))
    else:
        json.dump({"_": "MetaHuman hair material (MI_Hair) parameters of the strand groom", "scalar": look}, open(f, "w"), indent=1)
    ref = unreal.load_asset(f"{BASE}/Grooms/MI_WI_Eyebrows_S_FlatThin_Hair")
    parent = ref.parent if ref else unreal.load_asset("/MetaHumanCharacter/Optional/Grooms/Materials/MI_Hair")
    path = f"{DST}/hair/MI_{PV}_hair"
    mi = unreal.load_asset(path) if EAL.does_asset_exist(path) else TOOLS.create_asset(f"MI_{PV}_hair", f"{DST}/hair", unreal.MaterialInstanceConstant, unreal.MaterialInstanceConstantFactoryNew())
    MEL.set_material_instance_parent(mi, parent)
    for k, v in look.items():
        MEL.set_material_instance_scalar_parameter_value(mi, k, float(v))
    MEL.update_material_instance(mi); EAL.save_asset(path)
    log("hair material", path, "parent", parent.get_path_name(), look)
    return mi


def facial_hair_material(name, look):
    """MetaHuman hair material instance for brows / lashes (her brows and lashes are near-black)"""
    ref = unreal.load_asset(f"{BASE}/Grooms/MI_WI_Eyelashes_S_Fine_Hair")
    parent = ref.parent if ref else unreal.load_asset(f"{ROOT}/built/Common/Materials/MI_Hair")
    path = f"{DST}/hair/{name}"
    mi = unreal.load_asset(path) if EAL.does_asset_exist(path) else TOOLS.create_asset(name, f"{DST}/hair", unreal.MaterialInstanceConstant, unreal.MaterialInstanceConstantFactoryNew())
    MEL.set_material_instance_parent(mi, parent)
    for k, v in look.items():
        MEL.set_material_instance_scalar_parameter_value(mi, k, float(v))
    MEL.update_material_instance(mi); EAL.save_asset(path)
    return mi


def simple_mat(name, base, rough, spec, sheen=None):
    path = f"{DST}/hat/{name}"
    if EAL.does_asset_exist(path):
        if not REIMPORT:
            return unreal.load_asset(path)
        EAL.delete_asset(path)
    m = TOOLS.create_asset(name, f"{DST}/hat", unreal.Material, unreal.MaterialFactoryNew())
    c = MEL.create_material_expression(m, unreal.MaterialExpressionConstant3Vector, -500, 0); c.set_editor_property("constant", unreal.LinearColor(*base, 1))
    if sheen:                                  # felt: a soft fibre rim (brighter at grazing angles), not a specular highlight
        fr = MEL.create_material_expression(m, unreal.MaterialExpressionFresnel, -700, 200)
        fr.set_editor_property("exponent", 3.0); fr.set_editor_property("base_reflect_fraction", 0.0)
        mul = MEL.create_material_expression(m, unreal.MaterialExpressionMultiply, -500, 200); mul.set_editor_property("const_b", sheen)
        MEL.connect_material_expressions(fr, "", mul, "A")
        add = MEL.create_material_expression(m, unreal.MaterialExpressionAdd, -300, 100)
        MEL.connect_material_expressions(c, "", add, "A"); MEL.connect_material_expressions(mul, "", add, "B")
        MEL.connect_material_property(add, "", unreal.MaterialProperty.MP_BASE_COLOR)
    else:
        MEL.connect_material_property(c, "", unreal.MaterialProperty.MP_BASE_COLOR)
    r = MEL.create_material_expression(m, unreal.MaterialExpressionConstant, -500, 300); r.set_editor_property("r", rough)
    MEL.connect_material_property(r, "", unreal.MaterialProperty.MP_ROUGHNESS)
    s = MEL.create_material_expression(m, unreal.MaterialExpressionConstant, -500, 400); s.set_editor_property("r", spec)
    MEL.connect_material_property(s, "", unreal.MaterialProperty.MP_SPECULAR)
    MEL.recompile_material(m); EAL.save_asset(path)
    return m


def import_hat():
    path = f"{DST}/hat/SM_{PV}_hat"
    if not EAL.does_asset_exist(path) or REIMPORT:
        t = unreal.AssetImportTask()
        t.filename = f"{WORK}/hair/{PV}_hat_ue.fbx"; t.destination_path = f"{DST}/hat"; t.destination_name = f"SM_{PV}_hat"
        t.automated = True; t.replace_existing = True; t.save = True
        o = unreal.FbxImportUI()
        o.import_mesh = True; o.import_as_skeletal = False; o.import_materials = False; o.import_textures = False; o.import_animations = False
        o.mesh_type_to_import = unreal.FBXImportType.FBXIT_STATIC_MESH
        sm = o.static_mesh_import_data
        sm.combine_meshes = True; sm.generate_lightmap_u_vs = False; sm.auto_generate_collision = False
        sm.import_translation = unreal.Vector(0, 0, 0); sm.import_rotation = unreal.Rotator(0, 0, 0); sm.import_uniform_scale = 1.0
        sm.convert_scene = True; sm.force_front_x_axis = False; sm.convert_scene_unit = False
        t.options = o
        TOOLS.import_asset_tasks([t])
    m = unreal.load_asset(path)
    felt = simple_mat("M_hat_felt", (0.010, 0.0095, 0.009), 0.85, 0.35, sheen=0.035)
    rose = simple_mat("M_hat_rose", (0.008, 0.0075, 0.0072), 0.62, 0.45, sheen=0.02)
    for i, sm_ in enumerate(m.static_materials):
        n = str(sm_.material_slot_name)
        m.set_material(i, rose if "rose" in n.lower() else felt)
    EAL.save_asset(path, only_if_is_dirty=False)
    bb = m.get_bounding_box()
    log("hat", path, "slots", [str(s.material_slot_name) for s in m.static_materials], "bbox", bb.min, bb.max)
    info["hat_bbox_cm"] = [[bb.min.x, bb.min.y, bb.min.z], [bb.max.x, bb.max.y, bb.max.z]]
    return m


def import_tex(png, name):
    path = f"{DST}/skin/{name}"
    t = unreal.AssetImportTask()
    t.filename = png; t.destination_path = f"{DST}/skin"; t.destination_name = name; t.automated = True; t.replace_existing = True; t.save = True
    TOOLS.import_asset_tasks([t])
    tex = unreal.load_asset(path)
    tex.set_editor_properties(dict(srgb=True, compression_settings=unreal.TextureCompressionSettings.TC_DEFAULT, virtual_texture_streaming=True,
                                   mip_gen_settings=unreal.TextureMipGenSettings.TMGS_FROM_TEXTURE_GROUP, lod_group=unreal.TextureGroup.TEXTUREGROUP_CHARACTER))
    EAL.save_asset(path)
    return tex


def photo_materials():
    """Option 2: child instances of the assembled skin instances with the delit photo albedo -> {original MI path: photo MI}"""
    hp, bp = f"{WORK}/skin/{PV}_head_albedo_photo.png", f"{WORK}/skin/{PV}_body_albedo_photo.png"
    if not os.path.exists(hp):
        log("no photo albedo yet:", hp); return {}
    th = import_tex(hp, f"T_{PV}_head_albedo_photo")
    tb = import_tex(bp, f"T_{PV}_body_albedo_photo") if os.path.exists(bp) else None
    out = {}
    srcs = [a.split(".")[0] for a in EAL.list_assets(f"{BASE}/Face/Materials", recursive=False) if "Skin_Baked" in a] + [f"{BASE}/Body/Materials/MI_Body_Baked_VT"]
    for sp in srcs:
        src = unreal.load_asset(sp)
        is_body = "Body" in sp
        tex = tb if is_body else th
        if tex is None:
            continue
        name = src.get_name().replace("_Baked", "_Photo")
        path = f"{DST}/skin/{name}"
        mi = unreal.load_asset(path) if EAL.does_asset_exist(path) else TOOLS.create_asset(name, f"{DST}/skin", unreal.MaterialInstanceConstant, unreal.MaterialInstanceConstantFactoryNew())
        MEL.set_material_instance_parent(mi, src)
        names = [str(n) for n in MEL.get_texture_parameter_names(mi.get_base_material())]
        done = []
        for n in names:
            v = MEL.get_material_instance_texture_parameter_value(src, n)
            if v and v.get_name() in ("T_Head_BC_VT", "T_Body_BC_VT", "T_Head_LOD5to7_BC_VT"):
                MEL.set_material_instance_texture_parameter_value(mi, n, tex); done.append(n)
        MEL.update_material_instance(mi); EAL.save_asset(path)
        out[sp] = mi
        log("photo MI", name, "albedo params", done)
    return out


def bp_components(bp):
    res = {}
    for h in SDS.k2_gather_subobject_data_for_blueprint(bp):
        d = SDS.k2_find_subobject_data_from_handle(h)
        o = unreal.SubobjectDataBlueprintFunctionLibrary.get_object(d)
        if o:
            res[o.get_name().replace("_GEN_VARIABLE", "")] = o
    return res


def dress_bp(bp, groom, bind, photo):
    comps = bp_components(bp)
    log("bp", bp.get_name(), "components", {k: type(v).__name__ for k, v in comps.items()})
    hair = comps.get("Hair")
    hair.set_editor_property("groom_asset", groom)
    hair.set_editor_property("binding_asset", bind)
    for cname in ("Face", "Body"):                     # start from the build's own materials (Option 1)
        comps[cname].set_editor_property("override_materials", [])
    if photo:
        for cname in ("Face", "Body"):
            c = comps[cname]
            skm = c.get_editor_property("skeletal_mesh_asset") if hasattr(c, "skeletal_mesh_asset") else c.get_editor_property("skeletal_mesh")
            ov = list(c.get_editor_property("override_materials"))
            mats = skm.materials
            ov += [None] * (len(mats) - len(ov))
            n = 0
            for i, sm_ in enumerate(mats):
                cur = ov[i] or sm_.material_interface
                if cur and cur.get_path_name().split(".")[0] in photo:
                    ov[i] = photo[cur.get_path_name().split(".")[0]]; n += 1
            c.set_editor_property("override_materials", ov)
            log("photo overrides", cname, n, "of", len(mats))
    for cname, mi in (("Eyebrows", FACIAL["brows"]), ("Eyelashes", FACIAL["lashes"])):
        c = comps.get(cname)
        g_ = c.get_editor_property("groom_asset") if c else None
        if g_:
            n = max(1, len(g_.get_editor_property("hair_groups_materials")))
            c.set_editor_property("override_materials", [mi] * n)
            log("facial hair material", cname, g_.get_name(), n)
    unreal.BlueprintEditorLibrary.compile_blueprint(bp)
    EAL.save_asset(bp.get_path_name(), only_if_is_dirty=False)


try:
    skm = unreal.load_asset(f"{BASE}/Face/SKM_MHC_{PV}_FaceMesh")
    mi = hair_material()
    FACIAL["brows"] = facial_hair_material(f"MI_{PV}_brows", {"hairMelanin": 1.0, "hairRedness": 0.04, "HairRoughness": 0.4})
    FACIAL["lashes"] = facial_hair_material(f"MI_{PV}_lashes", {"hairMelanin": 1.0, "hairRedness": 0.0})
    g = import_groom(f"{WORK}/hair/{PV}_hair_ue.abc", f"GR_{PV}_hair")
    gh = import_groom(f"{WORK}/hair/{PV}_hair_ue_hat.abc", f"GR_{PV}_hair_hat")
    for x in (g, gh):
        setup_groom(x, mi)
    b = binding(g, skm, f"GB_{PV}_hair")
    bh = binding(gh, skm, f"GB_{PV}_hair_hat")
    info["groom"] = {"nohat": [g.get_path_name(), b.get_path_name()], "hat": [gh.get_path_name(), bh.get_path_name()], "material": mi.get_path_name()}
    for a in EAL.list_assets(f"{BASE}/Grooms", recursive=False):      # MetaHuman's own brows / lashes / fuzz: ray-tracing geometry on too
        o = unreal.load_asset(a.split(".")[0])
        if isinstance(o, unreal.GroomAsset):
            rend = list(o.get_editor_property("hair_groups_rendering")); out = []
            for r in rend:
                r2 = unreal.HairGroupsRendering(); r2.import_text(r.export_text().replace("bUseHairRaytracingGeometry=False", "bUseHairRaytracingGeometry=True")); out.append(r2)
            o.set_editor_property("hair_groups_rendering", out); EAL.save_asset(o.get_path_name(), only_if_is_dirty=False)
            log("rt geometry on", o.get_name(), len(out))
    hat = import_hat()
    info["hat"] = hat.get_path_name()
    photo = photo_materials()
    info["photo_mis"] = {k: v.get_path_name() for k, v in photo.items()}
    bp1 = unreal.load_asset(f"{BASE}/BP_MHC_{PV}")
    info["bp"] = {}
    if MH_FRESH and EAL.does_asset_exist(f"{ROOT}/Maps/MH_Studio"):      # the generated studio level references the variants (ue_studio.py recreates it)
        EAL.delete_asset(f"{ROOT}/Maps/MH_Studio")
    # variants: skin option x hat. The base blueprint is dressed last (the copies are made from its undressed state, then dressed).
    for suffix, photo_on, hat_on in (("_Photo", True, False), ("_Hat", False, True), ("_Photo_Hat", True, True)):
        if photo_on and not photo:
            continue
        p2 = f"{BASE}/BP_MHC_{PV}{suffix}"
        fresh = MH_FRESH or not EAL.does_asset_exist(p2)
        if fresh and EAL.does_asset_exist(p2):
            EAL.delete_asset(p2)
        # after a rebuild the copies must be remade (MH_FRESH=1, with no level open that uses them); otherwise they are re-dressed in place
        bp2 = EAL.duplicate_asset(bp1.get_path_name().split(".")[0], p2) if not EAL.does_asset_exist(p2) else unreal.load_asset(p2)
        if bp2 is None:
            raise RuntimeError("cannot create " + p2)
        dress_bp(bp2, gh if hat_on else g, bh if hat_on else b, photo if photo_on else None)
        info["bp"][("photo" if photo_on else "mh") + ("_hat" if hat_on else "")] = bp2.get_path_name()
    dress_bp(bp1, g, b, None)
    info["bp"]["mh"] = bp1.get_path_name()
    json.dump(info, open(f"{WORK}/dress.json", "w"), indent=1)
    log("DRESS OK", info)
except Exception:
    log("DRESS FAILED\n" + traceback.format_exc())

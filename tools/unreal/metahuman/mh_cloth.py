"""Garments in Unreal: Alembic (bl_cloth_export.py) -> GeometryCache assets, cloth materials, scene actors + Sequencer tracks.
Used by ue_cloth.py (import + materials + carriage), ue_mh_scene.py (re-adds the tracks when it rebuilds SEQ_MH_<p>) and ue_studio.py.

The caches are in the character's component space (Unreal cm, (x, -y, z) of the retarget scene), animation frame k = cache frame k,
so a GeometryCacheActor with the MetaHuman actor's transform plays in sync with A_<p>_body. List of assets: <work>/cloth/cloth_ue.json.
"""
import json, os
import unreal
from mh_common import ROOT, PV, WORK, EAL, TOOLS, log, ride_coach

DST = f"{ROOT}/{PV}/cloth" + os.environ.get("MH_CLOTH_DST", "")            # MH_CLOTH_DST: a variant asset folder suffix (e.g. _musicians_r4)
CDIR = f"{WORK}/cloth" if PV == "cellist" else f"{WORK}/cloth/{PV}"        # the other players: cloth/<player>/ (bl_suit_build.py)
CDIR = (os.environ.get("MH_CLOTH_DIR") or CDIR).replace("\\", "/")       # MH_CLOTH_DIR: a variant work folder (cloth_sim_all.ps1 -Bake)
ABC = f"{CDIR}/abc"
TEX = f"{WORK}/cloth/tex"                                                  # fabric textures shared by every player
INFO = f"{CDIR}/cloth_ue.json"
MEL = unreal.MaterialEditingLibrary
EAS = unreal.get_editor_subsystem(unreal.EditorActorSubsystem)
UV_SCALE = 2.5        # garment UVs = metres / UV_SCALE (bl_cloth_export.py): tile sizes in the look json are in metres
GROUPS = ["blouse", "sleeves", "skirt"]          # tights: skin shader on the clothed body (ue_body_clothed.py)          # + the static shoes (FBX -> static mesh)
_gj = f"{CDIR}/work/garments.json"
if PV != "cellist" and os.path.exists(_gj):        # suits: jacket, jsleeves, shirt, trousers (bl_suit_build.py "export")
    GROUPS = list(json.load(open(_gj))["export"]["groups"])

# material slot (Blender material name, Alembic face set) -> material instance
SLOT_MI = {"M_blouse_crepe": "MI_cloth_crepe", "M_blouse_placket": "MI_cloth_crepe_placket", "M_tulle_dots": "MI_cloth_tulle",
           "M_skirt_suiting": "MI_cloth_suiting", "M_skirt_band": "MI_cloth_suiting_band", "M_tights": "MI_cloth_tights",
           "M_button": "MI_cloth_button",
           "M_suit_wool": "MI_cloth_suiting", "M_trouser_band": "MI_cloth_suiting_band", "M_shirt": "MI_cloth_shirt", "M_tie": "MI_cloth_tie", "M_sock": "MI_cloth_sock",
           "M_shoe_leather": "MI_cloth_leather"}


# ------------------------------------------------------------------ import
def import_textures():
    out = {}
    for name, normal in (("crepe_normal", True), ("crepe_roughness", False), ("suiting_normal", True), ("suiting_roughness", False),
                         ("tulle_dot_mask", False), ("tulle_net_normal", True), ("leather_normal", True), ("leather_roughness", False)):
        path = f"{DST}/tex/T_{name}"
        if not EAL.does_asset_exist(path):
            t = unreal.AssetImportTask()
            t.filename = f"{TEX}/{name}.png"; t.destination_path = f"{DST}/tex"; t.destination_name = f"T_{name}"
            t.automated = True; t.replace_existing = True; t.save = False
            TOOLS.import_asset_tasks([t])
        tx = unreal.load_asset(path)
        if normal:
            tx.set_editor_property("compression_settings", unreal.TextureCompressionSettings.TC_NORMALMAP)
            tx.set_editor_property("srgb", False)
        else:
            tx.set_editor_property("compression_settings", unreal.TextureCompressionSettings.TC_GRAYSCALE)
            tx.set_editor_property("srgb", False)
        EAL.save_asset(path)
        out[name] = tx
    return out


def import_tweed():
    """violin_left's herringbone tweed (cloth_tweed_tex.py): colour multiplier (linear), normal (OpenGL -> flip green), roughness"""
    out = {}
    for name, kind in (("tweed_color", "color"), ("tweed_normal", "normal"), ("tweed_roughness", "gray")):
        path = f"{DST}/tex/T_{name}"
        t = unreal.AssetImportTask()
        t.filename = f"{TEX}/{name}.png"; t.destination_path = f"{DST}/tex"; t.destination_name = f"T_{name}"
        t.automated = True; t.replace_existing = True; t.save = False
        TOOLS.import_asset_tasks([t])
        tx = unreal.load_asset(path)
        tx.set_editor_property("srgb", False)
        if kind == "normal":
            tx.set_editor_property("compression_settings", unreal.TextureCompressionSettings.TC_NORMALMAP)
            tx.set_editor_property("flip_green_channel", True)
        elif kind == "gray":
            tx.set_editor_property("compression_settings", unreal.TextureCompressionSettings.TC_GRAYSCALE)
        else:
            tx.set_editor_property("compression_settings", unreal.TextureCompressionSettings.TC_DEFAULT)
        EAL.save_asset(path)
        out[name] = tx
    return out


def import_cache(group, conv):
    path = f"{DST}/GC_{PV}_{group}"
    f = f"{ABC}/{PV}_{group}.abc"
    if not os.path.exists(f):
        log("missing", f); return None
    if EAL.does_asset_exist(path):
        EAL.delete_asset(path)
    t = unreal.AssetImportTask()
    t.filename = f; t.destination_path = DST; t.destination_name = f"GC_{PV}_{group}"
    t.automated = True; t.replace_existing = True; t.save = True
    o = unreal.AbcImportSettings()
    o.import_type = unreal.AlembicImportType.GEOMETRY_CACHE
    gs = o.geometry_cache_settings
    for k, v in (("flatten_tracks", True), ("apply_constant_topology_optimizations", True), ("store_imported_vertex_numbers", False),
                 ("compressed_position_precision", 0.005), ("compressed_texture_coordinates_number_of_bits", 16)):
        try: gs.set_editor_property(k, v)
        except Exception as e: log("geometry cache setting", k, e)
    try:
        gs.set_editor_property("motion_vectors", unreal.AbcGeometryCacheMotionVectorsImport.NO_MOTION_VECTORS)      # calculated vectors came out in file units (x100 off): huge bogus blur
    except Exception as e:
        log("motion vectors setting", e)
    o.geometry_cache_settings = gs
    ms = o.material_settings
    ms.set_editor_property("create_materials", False); ms.set_editor_property("find_materials", False)
    o.material_settings = ms
    cs = o.conversion_settings
    cs.set_editor_property("flip_u", False); cs.set_editor_property("flip_v", conv["flip_v"])
    cs.set_editor_property("rotation", unreal.Vector(*conv["rotation"])); cs.set_editor_property("scale", unreal.Vector(*conv["scale"]))
    o.conversion_settings = cs
    ss = o.sampling_settings
    ss.set_editor_property("sampling_type", unreal.AlembicSamplingType.PER_FRAME)
    ss.set_editor_property("skip_empty", False)
    o.sampling_settings = ss
    t.options = o
    TOOLS.import_asset_tasks([t])
    gc = unreal.load_asset(path)
    if gc is None:
        raise RuntimeError("geometry cache import failed: " + f)
    return gc


# ------------------------------------------------------------------ materials
def _expr(m, cls, x, y, **props):
    e = MEL.create_material_expression(m, cls, x, y)
    for k, v in props.items():
        e.set_editor_property(k, v)
    return e


def _sp(m, name, val, x, y):
    return _expr(m, unreal.MaterialExpressionScalarParameter, x, y, parameter_name=name, default_value=float(val))


def _vp(m, name, col, x, y):
    return _expr(m, unreal.MaterialExpressionVectorParameter, x, y, parameter_name=name, default_value=unreal.LinearColor(*col))


def _tp(m, name, tex, x, y, normal=False):
    e = _expr(m, unreal.MaterialExpressionTextureSampleParameter2D, x, y, parameter_name=name, texture=tex)
    e.set_editor_property("sampler_type", unreal.MaterialSamplerType.SAMPLERTYPE_NORMAL if normal else unreal.MaterialSamplerType.SAMPLERTYPE_LINEAR_GRAYSCALE)
    return e


def _new_material(name):
    path = f"{DST}/mat/{name}"
    if EAL.does_asset_exist(path):
        EAL.delete_asset(path)
    m = TOOLS.create_asset(name, f"{DST}/mat", unreal.Material, unreal.MaterialFactoryNew())
    for k in ("used_with_geometry_cache", "used_with_skeletal_mesh", "used_with_static_lighting"):
        try: m.set_editor_property(k, True)
        except Exception: pass
    return m, path


def _uv_tiled(m, x, y, tile_param="TileM", tile=0.02):
    """texture coordinate in metres / tile size"""
    tc = _expr(m, unreal.MaterialExpressionTextureCoordinate, x - 400, y)
    tl = _sp(m, tile_param, tile, x - 400, y + 80)
    one = _expr(m, unreal.MaterialExpressionConstant, x - 300, y + 160, r=1.0)
    inv = _expr(m, unreal.MaterialExpressionDivide, x - 250, y + 80)
    MEL.connect_material_expressions(one, "", inv, "A"); MEL.connect_material_expressions(tl, "", inv, "B")
    mul = _expr(m, unreal.MaterialExpressionMultiply, x - 150, y)
    MEL.connect_material_expressions(tc, "", mul, "A"); MEL.connect_material_expressions(inv, "", mul, "B")
    return mul


def _ndotv(m, x, y):
    """|N . V| with the vertex normal (two-sided safe)"""
    vn = _expr(m, unreal.MaterialExpressionVertexNormalWS, x - 300, y)
    cv = _expr(m, unreal.MaterialExpressionCameraVectorWS, x - 300, y + 60)
    d = _expr(m, unreal.MaterialExpressionDotProduct, x - 200, y)
    MEL.connect_material_expressions(vn, "", d, "A"); MEL.connect_material_expressions(cv, "", d, "B")
    a = _expr(m, unreal.MaterialExpressionAbs, x - 100, y)
    MEL.connect_material_expressions(d, "", a, "")
    return a


def fabric_material(name, tex_n, tex_r, cloth=False, tex_c=None):
    """opaque woven black fabric, same recipe as the other players' clothes (ue_materials.py M_Player): DefaultLit, near-black base +
    a grazing-angle fuzz term (Fresnel) in the base colour, rough (>= 0.5) with a tiled weave / jacquard normal and roughness map."""
    m, path = _new_material(name)
    m.set_editor_property("two_sided", True)
    uv = _uv_tiled(m, -900, 0)
    n = _tp(m, "Normal", tex_n, -700, 0, normal=True)
    MEL.connect_material_expressions(uv, "", n, "UVs")
    flat = _expr(m, unreal.MaterialExpressionConstant3Vector, -600, 160, constant=unreal.LinearColor(0, 0, 1, 1))
    ns = _sp(m, "NormalStrength", 0.6, -600, 240)
    nl = _expr(m, unreal.MaterialExpressionLinearInterpolate, -450, 100)
    MEL.connect_material_expressions(flat, "", nl, "A"); MEL.connect_material_expressions(n, "RGB", nl, "B"); MEL.connect_material_expressions(ns, "", nl, "Alpha")
    MEL.connect_material_property(nl, "", unreal.MaterialProperty.MP_NORMAL)
    r = _tp(m, "Roughness", tex_r, -700, 320)
    MEL.connect_material_expressions(uv, "", r, "UVs")
    rmin = _sp(m, "RoughMin", 0.55, -600, 420); rmax = _sp(m, "RoughMax", 0.8, -600, 480)
    rl = _expr(m, unreal.MaterialExpressionLinearInterpolate, -450, 380)
    MEL.connect_material_expressions(rmin, "", rl, "A"); MEL.connect_material_expressions(rmax, "", rl, "B"); MEL.connect_material_expressions(r, "R", rl, "Alpha")
    MEL.connect_material_property(rl, "", unreal.MaterialProperty.MP_ROUGHNESS)
    fr = _expr(m, unreal.MaterialExpressionFresnel, -650, -300)
    fr.set_editor_property("exponent", 3.0); fr.set_editor_property("base_reflect_fraction", 0.0)
    fz = _vp(m, "FuzzColor", (0.20, 0.19, 0.18, 1), -650, -380)
    fa = _sp(m, "FuzzAmount", 0.25, -650, -450)
    f1 = _expr(m, unreal.MaterialExpressionMultiply, -500, -380)
    MEL.connect_material_expressions(fz, "", f1, "A"); MEL.connect_material_expressions(fr, "", f1, "B")
    f2 = _expr(m, unreal.MaterialExpressionMultiply, -400, -400)
    MEL.connect_material_expressions(f1, "", f2, "A"); MEL.connect_material_expressions(fa, "", f2, "B")
    bc = _vp(m, "BaseColor", (0.014, 0.014, 0.015, 1), -500, -200)
    if tex_c is not None:                          # woven colour (tweed): BaseColor * 2 * texture (texture mean 0.5 = the BaseColor)
        ct = _expr(m, unreal.MaterialExpressionTextureSampleParameter2D, -900, -200, parameter_name="ColorTex", texture=tex_c)
        ct.set_editor_property("sampler_type", unreal.MaterialSamplerType.SAMPLERTYPE_LINEAR_COLOR)
        MEL.connect_material_expressions(uv, "", ct, "UVs")
        two = _expr(m, unreal.MaterialExpressionConstant, -800, -100, r=2.0)
        c2 = _expr(m, unreal.MaterialExpressionMultiply, -700, -200)
        MEL.connect_material_expressions(ct, "RGB", c2, "A"); MEL.connect_material_expressions(two, "", c2, "B")
        cmul = _expr(m, unreal.MaterialExpressionMultiply, -400, -200)
        MEL.connect_material_expressions(bc, "", cmul, "A"); MEL.connect_material_expressions(c2, "", cmul, "B")
        bc = cmul
    ad = _expr(m, unreal.MaterialExpressionAdd, -300, -250)
    MEL.connect_material_expressions(bc, "", ad, "A"); MEL.connect_material_expressions(f2, "", ad, "B")
    MEL.connect_material_property(ad, "", unreal.MaterialProperty.MP_BASE_COLOR)
    MEL.connect_material_property(_sp(m, "Specular", 0.35, -450, -120), "", unreal.MaterialProperty.MP_SPECULAR)
    MEL.recompile_material(m); EAL.save_asset(path)
    return m


def sheer_material(name, dot_tex=None, net_tex=None):
    """thin translucent black: tulle (dots opaque, net ~45 % cover) or nylon tights (no dots). Cover thickens at grazing angles:
    opacity = 1 - (1 - cover)^(1 / max(|N.V|, k))  (the light path through a thin layer grows with 1/cos)"""
    m, path = _new_material(name)
    m.set_editor_property("blend_mode", unreal.BlendMode.BLEND_TRANSLUCENT)
    m.set_editor_property("two_sided", True)
    try:
        m.set_editor_property("translucency_lighting_mode", unreal.TranslucencyLightingMode.TLM_SURFACE_PER_PIXEL_LIGHTING)
    except Exception as e:
        log("translucency lighting mode", e)
    for k in ("allow_translucent_custom_depth_writes", "output_translucent_velocity"):
        try: m.set_editor_property(k, True)
        except Exception: pass
    cover = _sp(m, "Cover", 0.45, -700, 400)
    if dot_tex is not None:
        uv = _uv_tiled(m, -900, 600, "DotTileM", 0.016971)
        dt = _tp(m, "Dots", dot_tex, -700, 600)
        MEL.connect_material_expressions(uv, "", dt, "UVs")
        mx = _expr(m, unreal.MaterialExpressionMax, -550, 450)
        MEL.connect_material_expressions(cover, "", mx, "A"); MEL.connect_material_expressions(dt, "R", mx, "B")
        cov = mx
    else:
        cov = cover
    one = _expr(m, unreal.MaterialExpressionConstant, -550, 300, r=1.0)
    om = _expr(m, unreal.MaterialExpressionSubtract, -450, 350)              # 1 - cover
    MEL.connect_material_expressions(one, "", om, "A"); MEL.connect_material_expressions(cov, "", om, "B")
    nv = _ndotv(m, -450, 700)
    kmin = _sp(m, "GrazingMin", 0.18, -450, 800)
    mxv = _expr(m, unreal.MaterialExpressionMax, -350, 720)
    MEL.connect_material_expressions(nv, "", mxv, "A"); MEL.connect_material_expressions(kmin, "", mxv, "B")
    ex = _expr(m, unreal.MaterialExpressionDivide, -250, 720)
    MEL.connect_material_expressions(one, "", ex, "A"); MEL.connect_material_expressions(mxv, "", ex, "B")
    pw = _expr(m, unreal.MaterialExpressionPower, -250, 400)
    MEL.connect_material_expressions(om, "", pw, "Base"); MEL.connect_material_expressions(ex, "", pw, "Exp")
    op = _expr(m, unreal.MaterialExpressionSubtract, -150, 400)
    MEL.connect_material_expressions(one, "", op, "A"); MEL.connect_material_expressions(pw, "", op, "B")
    sat = _expr(m, unreal.MaterialExpressionSaturate, -50, 400)
    MEL.connect_material_expressions(op, "", sat, "")
    MEL.connect_material_property(sat, "", unreal.MaterialProperty.MP_OPACITY)
    bc = _vp(m, "BaseColor", (0.012, 0.012, 0.012, 1), -450, -200)
    MEL.connect_material_property(bc, "", unreal.MaterialProperty.MP_BASE_COLOR)
    MEL.connect_material_property(_sp(m, "Roughness", 0.55, -450, -100), "", unreal.MaterialProperty.MP_ROUGHNESS)
    MEL.connect_material_property(_sp(m, "Specular", 0.4, -450, -40), "", unreal.MaterialProperty.MP_SPECULAR)
    if net_tex is not None:
        uvn = _uv_tiled(m, -900, 950, "NetTileM", 0.008)
        nt = _tp(m, "NetNormal", net_tex, -700, 950, normal=True)
        MEL.connect_material_expressions(uvn, "", nt, "UVs")
        MEL.connect_material_property(nt, "RGB", unreal.MaterialProperty.MP_NORMAL)
    MEL.recompile_material(m); EAL.save_asset(path)
    return m


def simple_material(name, col, rough, spec=0.5, tex_n=None, tex_r=None, tile=0.05):
    m, path = _new_material(name)
    MEL.connect_material_property(_vp(m, "BaseColor", (*col, 1), -450, -200), "", unreal.MaterialProperty.MP_BASE_COLOR)
    MEL.connect_material_property(_sp(m, "Specular", spec, -450, -120), "", unreal.MaterialProperty.MP_SPECULAR)
    if tex_n is not None:
        uv = _uv_tiled(m, -900, 0, "TileM", tile)
        n = _tp(m, "Normal", tex_n, -700, 0, normal=True); MEL.connect_material_expressions(uv, "", n, "UVs")
        MEL.connect_material_property(n, "RGB", unreal.MaterialProperty.MP_NORMAL)
        r = _tp(m, "RoughTex", tex_r, -700, 300); MEL.connect_material_expressions(uv, "", r, "UVs")
        k = _sp(m, "Roughness", rough, -600, 400)
        mul = _expr(m, unreal.MaterialExpressionMultiply, -450, 350)
        MEL.connect_material_expressions(r, "R", mul, "A"); MEL.connect_material_expressions(k, "", mul, "B")
        MEL.connect_material_property(mul, "", unreal.MaterialProperty.MP_ROUGHNESS)
    else:
        MEL.connect_material_property(_sp(m, "Roughness", rough, -450, -40), "", unreal.MaterialProperty.MP_ROUGHNESS)
    MEL.recompile_material(m); EAL.save_asset(path)
    return m


def mi(name, parent, scalars=None, vectors=None):
    scalars = {k: (v / UV_SCALE if k.endswith("TileM") and "leather" not in name.lower() else v) for k, v in (scalars or {}).items()}
    path = f"{DST}/mat/{name}"
    if EAL.does_asset_exist(path):
        EAL.delete_asset(path)
    inst = TOOLS.create_asset(name, f"{DST}/mat", unreal.MaterialInstanceConstant, unreal.MaterialInstanceConstantFactoryNew())
    MEL.set_material_instance_parent(inst, parent)
    for k, v in (scalars or {}).items():
        MEL.set_material_instance_scalar_parameter_value(inst, k, float(v))
    for k, v in (vectors or {}).items():
        MEL.set_material_instance_vector_parameter_value(inst, k, unreal.LinearColor(*v))
    EAL.save_asset(path)
    return inst


def build_materials(look):
    tx = import_textures()
    M_fab = fabric_material("M_cloth_fabric", tx["crepe_normal"], tx["crepe_roughness"])
    M_sheer = sheer_material("M_cloth_tulle", tx["tulle_dot_mask"], tx["tulle_net_normal"])
    M_tights = sheer_material("M_cloth_tights")
    M_leather = simple_material("M_cloth_leather", (0.011, 0.0105, 0.0105), 0.55, 0.5, tx["leather_normal"], tx["leather_roughness"], 0.05)
    M_button = simple_material("M_cloth_button", (0.008, 0.008, 0.008), 0.22, 0.5)
    L = look
    out = {}
    out["MI_cloth_crepe"] = mi("MI_cloth_crepe", M_fab, L["crepe"]["s"], L["crepe"]["v"])
    out["MI_cloth_crepe_placket"] = mi("MI_cloth_crepe_placket", M_fab, {**L["crepe"]["s"], "NormalStrength": 0.6}, L["crepe"]["v"])
    sv = dict(L["suiting"]["s"]); vv = dict(L["suiting"]["v"])
    # "pattern": "tweed" (violin_left): a parent with the woven colour texture, tweed normal / roughness (cloth_tweed_tex.py)
    tw = import_tweed() if any(L.get(k, {}).get("pattern") == "tweed" for k in ("suiting", "tie")) else None
    M_tw = fabric_material("M_cloth_tweed", tw["tweed_normal"], tw["tweed_roughness"], tex_c=tw["tweed_color"]) if tw else None
    sp, sn, sr = (M_tw, tw["tweed_normal"], tw["tweed_roughness"]) if tw and L["suiting"].get("pattern") == "tweed" else (M_fab, tx["suiting_normal"], tx["suiting_roughness"])
    i = mi("MI_cloth_suiting", sp, sv, vv); out["MI_cloth_suiting"] = i
    MEL.set_material_instance_texture_parameter_value(i, "Normal", sn); MEL.set_material_instance_texture_parameter_value(i, "Roughness", sr)
    EAL.save_asset(i.get_path_name())
    j = mi("MI_cloth_suiting_band", sp, {**sv, "NormalStrength": 0.8}, vv); out["MI_cloth_suiting_band"] = j
    MEL.set_material_instance_texture_parameter_value(j, "Normal", sn); MEL.set_material_instance_texture_parameter_value(j, "Roughness", sr)
    EAL.save_asset(j.get_path_name())
    if "tulle" in L: out["MI_cloth_tulle"] = mi("MI_cloth_tulle", M_sheer, L["tulle"]["s"], L["tulle"]["v"])
    if "tights" in L: out["MI_cloth_tights"] = mi("MI_cloth_tights", M_tights, L["tights"]["s"], L["tights"]["v"])
    out["MI_cloth_sock"] = mi("MI_cloth_sock", M_fab, L["crepe"]["s"], L["crepe"]["v"])     # socks: black (the crepe recipe), whatever the shirt
    for key in ("shirt", "tie"):                   # suits: shirt / tie fabrics (crepe recipe, own colour), default = the crepe
        src = L.get(key, L["crepe"])
        out["MI_cloth_" + key] = mi("MI_cloth_" + key, M_tw if (M_tw and src.get("pattern") == "tweed") else M_fab, src["s"], src["v"])
    bt = L.get("button", {})                       # optional per-player override, e.g. viola_right: matte covered button (round 4: the glossy
    out["MI_cloth_button"] = mi("MI_cloth_button", M_button, bt.get("s"), bt.get("v"))   # black one mirrored the viola = orange ring in PT)
    out["MI_cloth_leather"] = mi("MI_cloth_leather", M_leather, L["leather"]["s"])
    return out


def assign(gc, mis):
    mats = list(gc.get_editor_property("materials"))
    names = []
    try:
        names = [str(n) for n in gc.get_editor_property("material_slot_names")]
    except Exception:
        pass
    new = []
    for k, cur in enumerate(mats):
        nm = names[k] if k < len(names) else (cur.get_name() if cur else "")
        key = next((s for s in SLOT_MI if s in nm), None)
        if key is None:
            low = nm.lower()
            key = "M_leather" if ("leather" in low or "shoe" in low or "sole" in low or "heel" in low) else None
        target = mis.get(SLOT_MI.get(key, ""), None) if key != "M_leather" else mis["MI_cloth_leather"]
        new.append(target or cur)
        log("slot", k, nm, "->", target.get_name() if target else "(kept)")
    gc.set_editor_property("materials", new)
    EAL.save_asset(gc.get_path_name())


# ------------------------------------------------------------------ scene / sequence
def apply_slot_materials(comp, gc, info):
    """per-slot material overrides on the component (setting the GeometryCache asset's 'materials' does not persist)"""
    mats = info.get("materials", {})
    names = [str(n) for n in gc.get_editor_property("material_slot_names")]
    for i, nm in enumerate(names):
        key = next((s for s in SLOT_MI if s in nm), None)
        p = mats.get(SLOT_MI.get(key, ""))
        if p:
            comp.set_material(i, unreal.load_asset(p))
    log("slot materials", gc.get_name(), names, [comp.get_material(i).get_name() if comp.get_material(i) else None for i in range(len(names))])


def spawn_actors(mh_actor, info, label_prefix=None):
    """GeometryCacheActors at the MetaHuman's transform (not attached to the MH blueprint, which would drop it); with train motion they are
    attached to CoachRig like the MetaHuman actor itself, so body and garments ride the coach together"""
    label_prefix = label_prefix or mh_actor.get_actor_label() + "_cloth_"
    out = []
    for a in EAS.get_all_level_actors():
        if a.get_actor_label().startswith(label_prefix):
            EAS.destroy_actor(a)
    for g, p in info["caches"].items():
        if g not in GROUPS: continue
        gc = unreal.load_asset(p)
        a = EAS.spawn_actor_from_class(unreal.GeometryCacheActor, mh_actor.get_actor_location(), mh_actor.get_actor_rotation())
        a.set_actor_label(label_prefix + g)
        c = a.get_geometry_cache_component()
        c.set_editor_property("geometry_cache", gc)
        apply_slot_materials(c, gc, info)
        c.set_editor_property("looping", False)
        # MUST be running: Sequencer drives a geometry cache through TickAtThisTime(), which UE 5.8 ignores while bRunning is false -
        # with running=False every cache stayed at elapsed time 0 (Alembic frame 0) for the whole take while the body animated
        # (round 3: the "body / garment drift"). The track still owns the time (manual tick); it does not free-run in renders.
        c.set_editor_property("running", True)
        for k, v in (("visible_in_ray_tracing", True), ("bounds_scale", 2.0), ("cast_shadow", True)):
            try: c.set_editor_property(k, v)
            except Exception: pass
        try:
            a.set_folder_path(str(mh_actor.get_folder_path()) or "Players")
        except Exception:
            pass
        ride_coach(a, EAS)                       # round 4: rides the moving coach with the MetaHuman (train motion)
        out.append(a)
    log("cloth actors", [a.get_actor_label() for a in out])
    return out


def add_tracks(seq, actors, n, rate):
    for a in actors:
        b = seq.add_possessable(a.get_geometry_cache_component())
        try:
            ab = seq.add_possessable(a); b.set_parent(ab)
        except Exception:
            pass
        tr = b.add_track(unreal.MovieSceneGeometryCacheTrack)
        sec = tr.add_section(); sec.set_range(0, n)
        prm = sec.get_editor_property("params")
        prm.set_editor_property("geometry_cache_asset", a.get_geometry_cache_component().get_editor_property("geometry_cache"))
        try:
            prm.set_editor_property("play_rate", rate)
        except Exception as e:
            log("geometry cache play rate", e)
        sec.set_editor_property("params", prm)
    log("geometry cache tracks", len(actors), "rate %.5f" % rate)


def load_info():
    return json.load(open(INFO)) if os.path.exists(INFO) else None


def import_shoes():
    """static shoes (posed at animation frame 0; FBX in Blender metres, the FBX importer converts to (x, -y, z) cm like the hat)"""
    path = f"{DST}/SM_{PV}_shoes"
    f = f"{ABC}/{PV}_shoes.fbx"
    if not os.path.exists(f):
        return None
    t = unreal.AssetImportTask()
    t.filename = f; t.destination_path = DST; t.destination_name = f"SM_{PV}_shoes"
    t.automated = True; t.replace_existing = True; t.save = True
    o = unreal.FbxImportUI()
    o.import_mesh = True; o.import_as_skeletal = False; o.import_materials = False; o.import_textures = False
    o.mesh_type_to_import = unreal.FBXImportType.FBXIT_STATIC_MESH
    sm = o.static_mesh_import_data
    sm.import_translation = unreal.Vector(0, 0, 0); sm.import_rotation = unreal.Rotator(0, 0, 0); sm.import_uniform_scale = 1.0
    sm.combine_meshes = True; sm.generate_lightmap_u_vs = False; sm.auto_generate_collision = False
    t.options = o
    TOOLS.import_asset_tasks([t])
    return unreal.load_asset(path)


def spawn_shoes(mh_actor, info):
    label = mh_actor.get_actor_label() + "_cloth_shoes"
    for a in EAS.get_all_level_actors():
        if a.get_actor_label() == label:
            EAS.destroy_actor(a)
    if not info.get("shoes"):
        return None
    a = EAS.spawn_actor_from_object(unreal.load_asset(info["shoes"]), mh_actor.get_actor_location(), mh_actor.get_actor_rotation())
    a.set_actor_label(label)
    a.static_mesh_component.set_editor_property("mobility", unreal.ComponentMobility.MOVABLE)
    try: a.set_folder_path(str(mh_actor.get_folder_path()) or "Players")
    except Exception: pass
    ride_coach(a, EAS)
    return a


def import_textures_extra(name, srgb=False):
    """one more linear texture from the player's cloth dir tex/ (e.g. body_cloth_mask)"""
    path = f"{DST}/tex/T_{name}"
    if EAL.does_asset_exist(path):
        EAL.delete_asset(path)
    t = unreal.AssetImportTask()
    t.filename = f"{CDIR}/tex/{name}.png"; t.destination_path = f"{DST}/tex"; t.destination_name = f"T_{name}"
    t.automated = True; t.replace_existing = True; t.save = False
    TOOLS.import_asset_tasks([t])
    tx = unreal.load_asset(path)
    tx.set_editor_property("srgb", srgb)
    tx.set_editor_property("compression_settings", unreal.TextureCompressionSettings.TC_DEFAULT)
    EAL.save_asset(path)
    return tx

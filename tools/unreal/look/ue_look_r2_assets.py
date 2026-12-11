"""[look] round 2: new look-dev assets under /Game/Look (nothing in the scene is reassigned here; see ue_look_r2_assign.py / the runtime
hook ops for that).

    mh.ps1 ../look/ue_look_r2_assets.py -Cmd [-Set "LK_PARTS=tex,paint,floor,glass,fabric"]

tex     T:/unreal/musician/look/tex (gen_look_tex.py: wear / glass masks, glass ripple normal, film LUTs) and the Poly Haven sets
        (ph_look_fetch.py: old_wood_floor, weave normals) -> /Game/Look/Tex
paint   M_LK_Paint: the coach paint (same Albedo / NR texture sets as M_Coach) with chipped paint (primer, bare steel at the centre of
        large chips) where hands, feet and luggage hit (low on the walls, window sills, a little everywhere), rust / dirt streaks running
        down from the sills, dust on up-facing surfaces, cavity dirt from the coach's vertex AO. MI_LK_<WallCream|WallOlive|PaintGreige|
        Ceiling> copy the coach instances' textures / values.
floor   M_LK_Floor + MI_LK_Floor: narrow worn planks (Poly Haven old_wood_floor, 3 m tile, world-projected along the coach), the aisle
        rubbed lighter and smoother by feet, dust along the walls, cavity dirt.
glass   M_LK_Glass + MI_LK_Glass: thin translucent window glass, world-projected onto each pane (the panes have no UVs; they sit on the
        1 m window grid): grime in the corners and along the bottom edge, wipe arcs, dried rain spots, dust, faint ripples of old drawn
        glass (normal), a green edge tint (Transmittance).
fabric  M_LK_Fabric (+ M_LK_FabricTweed with the woven colour texture): the garments' M_cloth_fabric recipe on the Cloth shading model
        (real sheen instead of a Fresnel term in the base colour) with a second, finer weave normal (herringbone / linen); same parameter
        names, so MI_LK_* copies of every garment instance keep their values. Mapping -> T:/unreal/musician/look/r2/fabric_map.json."""
import json, os, sys, traceback
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "metahuman"))
import unreal
from mh_common import log
from lk_mat import *

PARTS = os.environ.get("LK_PARTS", "tex,paint,floor,glass,fabric").split(",")
TD = "/Game/Look/Tex"; CD = "/Game/Look/Coach"; PD = "/Game/Look/People"
SRC = "T:/unreal/musician/look/tex"; PH = "T:/unreal/musician/look/ph"
R = {}
TC = unreal.TextureCompressionSettings


def imp(fn, name, kind="color"):
    """kind: color (sRGB), mask (linear), normal (OpenGL normal -> flip green), lut"""
    t = unreal.AssetImportTask(); t.filename = fn; t.destination_path = TD; t.destination_name = name
    t.replace_existing = True; t.automated = True; t.save = False
    TOOLS.import_asset_tasks([t])
    tex = unreal.load_asset(f"{TD}/{name}")
    if kind == "mask":
        tex.set_editor_property("srgb", False); tex.set_editor_property("compression_settings", TC.TC_MASKS)
    elif kind == "normal":
        tex.set_editor_property("srgb", False); tex.set_editor_property("compression_settings", TC.TC_NORMALMAP)
        tex.set_editor_property("flip_green_channel", True)
    elif kind == "lut":
        tex.set_editor_property("srgb", False); tex.set_editor_property("compression_settings", TC.TC_VECTOR_DISPLACEMENTMAP)
        tex.set_editor_property("lod_group", unreal.TextureGroup.TEXTUREGROUP_COLOR_LOOKUP_TABLE)
        tex.set_editor_property("mip_gen_settings", unreal.TextureMipGenSettings.TMGS_NO_MIPMAPS)
        tex.set_editor_property("address_x", unreal.TextureAddress.TA_CLAMP); tex.set_editor_property("address_y", unreal.TextureAddress.TA_CLAMP)
    EAL.save_asset(f"{TD}/{name}", only_if_is_dirty=False)
    return tex


def T(name): return unreal.load_asset(f"{TD}/{name}")


def textures():
    out = {}
    for fn, name, kind in [(f"{SRC}/T_LK_Wear.png", "T_LK_Wear", "mask"), (f"{SRC}/T_LK_Glass.png", "T_LK_Glass", "mask"),
                           (f"{SRC}/T_LK_GlassWave_N.png", "T_LK_GlassWave_N", "normal"),
                           (f"{SRC}/T_LK_LUT_Warm.png", "T_LK_LUT_Warm", "lut"), (f"{SRC}/T_LK_LUT_Noir.png", "T_LK_LUT_Noir", "lut"),
                           (f"{SRC}/T_LK_LUT_Identity.png", "T_LK_LUT_Identity", "lut"),
                           (f"{PH}/old_wood_floor/old_wood_floor_diff.jpg", "T_LK_Floor_D", "color"),
                           (f"{PH}/old_wood_floor/old_wood_floor_nor_gl.jpg", "T_LK_Floor_N", "normal"),
                           (f"{PH}/old_wood_floor/old_wood_floor_rough.jpg", "T_LK_Floor_R", "mask"),
                           (f"{PH}/poly_wool_herringbone/poly_wool_herringbone_nor_gl.jpg", "T_LK_Herringbone_N", "normal"),
                           (f"{PH}/rough_linen/rough_linen_nor_gl.jpg", "T_LK_Linen_N", "normal"),
                           (f"{PH}/cotton_jersey/cotton_jersey_nor_gl.jpg", "T_LK_Jersey_N", "normal")]:
        imp(fn, name, kind); out[name] = kind
    return out


def wpos_m(g):
    wp = g.world_pos()
    return g.mul(g.mask(wp, "r"), 0.01), g.mul(g.mask(wp, "g"), 0.01), g.mul(g.mask(wp, "b"), 0.01)


def boxproj(g, tex, x, y, z, scale_param, scale_default):
    """world box projection (metres / scale), weights |n|^4; returns RGBA node"""
    n = g.vnormal_ws()
    ax, ay, az = g.abs(g.mask(n, "r")), g.abs(g.mask(n, "g")), g.abs(g.mask(n, "b"))
    wx, wy, wz = g.pow(ax, 4.0), g.pow(ay, 4.0), g.pow(az, 4.0)
    s = g.div(1.0, g.scalar(scale_param, scale_default))
    sx = g.tex("Wear", tex, ST.SAMPLERTYPE_MASKS, g.mul(g.append(y, g.mul(z, -1.0)), s))
    sy = g.tex("Wear", tex, ST.SAMPLERTYPE_MASKS, g.mul(g.append(x, g.mul(z, -1.0)), s))
    sz = g.tex("Wear", tex, ST.SAMPLERTYPE_MASKS, g.mul(g.append(x, y), s))
    acc = g.add(g.add(g.mul((sx, "RGBA"), wx), g.mul((sy, "RGBA"), wy)), g.mul((sz, "RGBA"), wz))
    return g.div(acc, g.add(g.add(g.add(wx, wy), wz), 1e-4)), az, n


def paint():
    g = G(f"{CD}/M_LK_Paint", two_sided=True)
    x, y, z = wpos_m(g)
    alb = g.tex("Albedo", unreal.load_asset("/Game/DT/Tex/Coach/paint_cream_albedo"), ST.SAMPLERTYPE_COLOR)
    nr = g.tex("NR", unreal.load_asset("/Game/DT/Tex/Coach/paint_cream_nr"), ST.SAMPLERTYPE_MASKS)
    W, az, n = boxproj(g, T("T_LK_Wear"), x, y, z, "WearScale", 0.6)
    nz = g.mask(n, "b")
    ao = g.mask(g.node(E.MaterialExpressionVertexColor), "r")
    smudge = g.mask(W, "b")
    # chips: coverage by zone
    zone = g.add(g.scalar("ChipBase", 0.03), g.mul(g.scalar("ChipLow", 0.16), g.smooth(0.95, 0.25, z)))
    sill = g.mul(g.mul(g.smooth(0.5, 0.8, nz), g.smooth(0.70, 0.76, z)), g.smooth(0.90, 0.84, z))
    zone = g.add(zone, g.mul(g.scalar("ChipSill", 0.22), sill))
    zone = g.mul(zone, g.scalar("ChipAmount", 1.0))
    R_ = g.mask(W, "r")
    thr = g.sub(1.0, zone)
    chip = g.smooth(thr, g.add(thr, 0.015), R_)
    bare = g.smooth(g.sub(1.0, g.mul(zone, 0.3)), g.add(g.sub(1.0, g.mul(zone, 0.3)), 0.01), R_)
    rim = g.mul(g.smooth(g.sub(thr, 0.02), thr, R_), g.sub(1.0, chip))          # paint lifted at the chip's edge: a light rim
    base = g.mul((alb, "RGB"), g.vector("Tint", (1, 1, 1)))
    base = g.lerp(base, g.mul(base, 1.25), g.mul(rim, 0.6))
    base = g.lerp(base, g.vector("PrimerColor", (0.085, 0.060, 0.045)), chip)
    base = g.lerp(base, g.vector("SteelColor", (0.30, 0.29, 0.27)), bare)
    # streaks running down from the sills (vertical faces below the window line)
    drip = g.mul(g.mul(g.mask(W, "g"), g.scalar("DripAmount", 0.45)), g.mul(g.sub(1.0, az), g.smooth(0.86, 0.45, z)))
    base = g.lerp(base, g.mul(base, g.vector("DripColor", (0.62, 0.52, 0.40))), drip)
    # cavity dirt (vertex AO), stains
    cav = g.sat(g.mul(g.mul(g.pow(g.sub(1.0, ao), 1.3), g.scalar("DirtAmount", 1.0)), g.add(0.55, g.mul(smudge, 1.2))))
    base = g.lerp(base, g.mul(base, g.vector("DirtColor", (0.30, 0.24, 0.17))), cav)
    base = g.mul(base, g.lerp(g.sub(1.0, g.scalar("StainAmount", 0.12)), 1.04, smudge))
    # dust on up-facing surfaces
    dust = g.mul(g.mul(g.smooth(0.6, 0.9, nz), g.scalar("DustAmount", 0.35)), g.add(0.45, g.mul(g.mask(W, "a"), 1.5)))
    dust = g.sat(dust)
    base = g.lerp(base, g.vector("DustColor", (0.40, 0.37, 0.32)), dust)
    rough = g.add(g.mul((nr, "B"), g.scalar("RoughScale", 1.0)), g.scalar("RoughBias", 0.0))
    rough = g.add(rough, g.mul(g.sub(smudge, 0.5), g.scalar("RoughVariation", 0.22)))
    rough = g.lerp(rough, 0.75, chip); rough = g.lerp(rough, 0.38, bare); rough = g.lerp(rough, 0.9, g.mx(dust, g.mul(cav, 0.8)))
    g.out(base, MP.MP_BASE_COLOR)
    g.out(g.sat(rough), MP.MP_ROUGHNESS)
    g.out(g.lerp(g.scalar("Metallic", 0.0), 1.0, bare), MP.MP_METALLIC)
    g.out(g.scalar("Specular", 0.5), MP.MP_SPECULAR)
    g.out(g.lerp(1.0, g.pow(ao, 0.6), g.scalar("AOAmount", 0.6)), MP.MP_AO)
    xy = g.mul(g.sub(g.mul(g.mask(nr, "rg"), 2.0), 1.0), g.mul(g.append(1.0, -1.0), g.scalar("NormalStrength", 1.0)))
    xy = g.mul(xy, g.sub(1.0, g.mul(chip, 0.6)))
    g.out(g.op(E.MaterialExpressionDeriveNormalZ, ("InXY",), xy), MP.MP_NORMAL)
    M = g.done()
    out = {}
    for n_, extra in (("WallCream", {}), ("WallOlive", {"ChipLow": 0.22}), ("PaintGreige", {"ChipLow": 0.2, "ChipBase": 0.05}),
                      ("Ceiling", {"ChipBase": 0.0, "ChipLow": 0.0, "ChipSill": 0.0, "DripAmount": 0.0, "DustAmount": 0.0})):
        src = unreal.load_asset(f"/Game/DT/Mat/MI_{n_}")
        sc = {}
        for k in ("RoughScale", "RoughBias", "Metallic", "DirtAmount", "StainAmount", "NormalStrength", "AOAmount", "Specular"):
            try: sc[k] = MEL.get_material_instance_scalar_parameter_value(src, k)
            except Exception: pass
        sc.update(extra)
        t = MEL.get_material_instance_vector_parameter_value(src, "Tint")
        tex = {k: MEL.get_material_instance_texture_parameter_value(src, k) for k in ("Albedo", "NR")}
        out[n_] = instance(f"{CD}/MI_LK_{n_}", M, sc, {"Tint": (t.r, t.g, t.b)}, tex).get_path_name()
    return out


def floor():
    g = G(f"{CD}/M_LK_Floor", two_sided=True)
    x, y, z = wpos_m(g)
    s = g.div(1.0, g.scalar("Tile", 3.0))
    uv = g.mul(g.append(x, y), s)
    d = g.tex("Diffuse", T("T_LK_Floor_D"), ST.SAMPLERTYPE_COLOR, uv)
    nm = g.tex("Normal", T("T_LK_Floor_N"), ST.SAMPLERTYPE_NORMAL, uv)
    rt = g.tex("Rough", T("T_LK_Floor_R"), ST.SAMPLERTYPE_MASKS, uv)
    W = (g.tex("Wear", T("T_LK_Wear"), ST.SAMPLERTYPE_MASKS, g.mul(g.append(x, y), 0.8)), "RGBA")
    ao = g.mask(g.node(E.MaterialExpressionVertexColor), "r")
    ay = g.abs(y)
    aisle = g.mul(g.smooth(g.scalar("AisleHalf", 0.5), 0.25, ay), g.add(0.55, g.mul(g.mask(W, "b"), 0.9)))
    aisle = g.mul(g.sat(aisle), g.scalar("AisleWear", 0.7))
    base = g.mul((d, "RGB"), g.vector("Tint", (0.85, 0.80, 0.74)))
    lum = g.dot(base, (0.3, 0.59, 0.11))
    worn = g.mul(g.lerp(base, lum, 0.35), 1.35)
    base = g.lerp(base, worn, aisle)
    dustw = g.mul(g.smooth(1.0, 1.38, ay), g.scalar("WallDust", 0.5))
    base = g.lerp(base, g.vector("DustColor", (0.33, 0.30, 0.26)), g.mul(dustw, g.add(0.4, g.mask(W, "a"))))
    cav = g.sat(g.mul(g.pow(g.sub(1.0, ao), 1.2), g.scalar("DirtAmount", 1.2)))
    base = g.lerp(base, g.mul(base, (0.35, 0.30, 0.24)), cav)
    rough = g.mul(g.mask(rt, "r"), g.scalar("RoughScale", 0.95))
    rough = g.lerp(rough, g.mul(rough, 0.62), aisle)
    rough = g.lerp(rough, 0.95, g.mx(cav, dustw))
    g.out(base, MP.MP_BASE_COLOR); g.out(g.sat(rough), MP.MP_ROUGHNESS); g.out(0.0, MP.MP_METALLIC); g.out(0.5, MP.MP_SPECULAR)
    nxy = g.mul(g.mask(nm, "rg"), g.scalar("NormalStrength", 1.0))
    g.out(g.op(E.MaterialExpressionDeriveNormalZ, ("InXY",), nxy), MP.MP_NORMAL)
    g.out(g.lerp(1.0, g.pow(ao, 0.6), 0.6), MP.MP_AO)
    M = g.done()
    return instance(f"{CD}/MI_LK_Floor", M, {}).get_path_name()


def glass():
    g = G(f"{CD}/M_LK_Glass", shading=unreal.MaterialShadingModel.MSM_THIN_TRANSLUCENT, two_sided=True, blend=unreal.BlendMode.BLEND_TRANSLUCENT)
    for k, v in (("translucency_lighting_mode", unreal.TranslucencyLightingMode.TLM_SURFACE_PER_PIXEL_LIGHTING),
                 ("translucency_pass", unreal.MaterialTranslucencyPass.MTP_BEFORE_DOF)):
        try: g.m.set_editor_property(k, v)
        except Exception as e: log("glass prop", k, e)
    x, y, z = wpos_m(g)
    # pane coordinates: panes span x in [k + 0.1, k + 0.9] m, z in [0.80, 1.82] m (the coach's window grid)
    u = g.div(g.sub(g.frac(x), 0.1), 0.8); v = g.div(g.sub(g.scalar("PaneTop", 1.82), z), g.scalar("PaneH", 1.02))
    uv = g.append(u, v)
    M_ = (g.tex("Masks", T("T_LK_Glass"), ST.SAMPLERTYPE_MASKS, uv), "RGBA")
    grime = g.mul(g.mask(M_, "r"), g.scalar("Grime", 0.8)); smudge = g.mul(g.mask(M_, "g"), g.scalar("Smudge", 0.5))
    spots = g.mul(g.mask(M_, "b"), g.scalar("Spots", 0.7)); dust = g.mul(g.mask(M_, "a"), g.scalar("Dust", 0.3))
    dirt = g.sat(g.add(g.add(grime, g.mul(spots, 0.8)), g.mul(dust, 0.25)))
    g.out(g.lerp(g.vector("DirtColor", (0.42, 0.39, 0.33)), g.vector("SpotColor", (0.6, 0.58, 0.54)), g.sat(g.mul(spots, 2.0))), MP.MP_BASE_COLOR)
    rough = g.add(g.scalar("Roughness", 0.02), g.add(g.mul(smudge, 0.16), g.mul(dirt, 0.5)))
    g.out(g.sat(rough), MP.MP_ROUGHNESS)
    g.out(g.sat(g.add(g.scalar("OpacityClean", 0.03), g.add(g.mul(dirt, g.scalar("OpacityDirt", 0.55)), g.mul(smudge, 0.04)))), MP.MP_OPACITY)
    g.out(0.0, MP.MP_METALLIC); g.out(0.5, MP.MP_SPECULAR)
    wv = g.tex("Wave", T("T_LK_GlassWave_N"), ST.SAMPLERTYPE_NORMAL, g.mul(uv, g.append(1.0, 1.0)))
    g.out(g.op(E.MaterialExpressionDeriveNormalZ, ("InXY",), g.mul(g.mask(wv, "rg"), g.scalar("WaveStrength", 1.0))), MP.MP_NORMAL)
    try:
        tt = g.node(E.MaterialExpressionThinTranslucentMaterialOutput)
        g.link(g.vector("Transmittance", (0.90, 0.95, 0.92)), tt, "TransmittanceColor")
    except Exception as e:
        log("thin translucent output", e)
    M = g.done()
    return instance(f"{CD}/MI_LK_Glass", M, {}).get_path_name()


def fabric_parent(name, tweed=False):
    g = G(f"{PD}/{name}", shading=unreal.MaterialShadingModel.MSM_CLOTH, two_sided=True)
    tc = g.uv()
    uv = g.mul(tc, g.div(1.0, g.scalar("TileM", 0.02)))
    n1 = g.tex("Normal", unreal.load_asset("/Game/MH/cellist/cloth_carriage_r4/tex/T_crepe_normal"), ST.SAMPLERTYPE_NORMAL, uv)
    rt = g.tex("Roughness", unreal.load_asset("/Game/MH/cellist/cloth_carriage_r4/tex/T_crepe_roughness"), ST.SAMPLERTYPE_LINEAR_GRAYSCALE, uv)
    uv2 = g.mul(tc, g.div(1.0, g.scalar("WeaveTileM", 0.004)))
    n2 = g.tex("Weave", T("T_LK_Herringbone_N"), ST.SAMPLERTYPE_NORMAL, uv2)
    xy = g.add(g.mul(g.mask(n1, "rg"), g.scalar("NormalStrength", 0.6)), g.mul(g.mask(n2, "rg"), g.scalar("WeaveStrength", 0.35)))
    g.out(g.op(E.MaterialExpressionDeriveNormalZ, ("InXY",), xy), MP.MP_NORMAL)
    rough = g.lerp(g.scalar("RoughMin", 0.55), g.scalar("RoughMax", 0.8), g.mask(rt, "r"))
    g.out(rough, MP.MP_ROUGHNESS)
    bc = g.vector("BaseColor", (0.014, 0.014, 0.015))
    if tweed:
        ct = g.tex("ColorTex", unreal.load_asset("/Game/MH/violin_left/cloth/tex/T_tweed_color"), ST.SAMPLERTYPE_LINEAR_COLOR, uv)
        bc = g.mul(bc, g.mul((ct, "RGB"), 2.0))
    bc = g.mul(bc, g.scalar("BaseLift", 1.0))
    g.out(bc, MP.MP_BASE_COLOR)
    g.out(g.mul(g.vector("FuzzColor", (0.2, 0.19, 0.18)), g.mul(g.scalar("FuzzAmount", 0.25), g.scalar("SheenScale", 0.6))), MP.MP_SUBSURFACE_COLOR)
    g.out(g.scalar("Cloth", 1.0), MP.MP_CUSTOM_DATA0)
    g.out(g.scalar("Specular", 0.35), MP.MP_SPECULAR)
    return g.done()


def fabric():
    Mf = fabric_parent("M_LK_Fabric"); Mt = fabric_parent("M_LK_FabricTweed", tweed=True)
    unreal.EditorLoadingAndSavingUtils.load_map("/Game/DT/Maps/DT_Main")
    EAS = unreal.get_editor_subsystem(unreal.EditorActorSubsystem)
    seen = {}
    for a in EAS.get_all_level_actors():
        for c in a.get_components_by_class(unreal.GeometryCacheComponent):
            for i in range(c.get_num_materials()):
                m = c.get_material(i)
                if not isinstance(m, unreal.MaterialInstance): continue
                par = m.get_editor_property("parent")
                pn = par.get_name() if par else ""
                if pn not in ("M_cloth_fabric", "M_cloth_tweed"): continue
                seen[m.get_path_name()] = (m, pn, a.get_actor_label())
    mp = {}
    for path, (m, pn, lab) in seen.items():
        player = path.split("/Game/MH/")[1].split("/")[0]
        name = m.get_name()
        sc = {str(p.parameter_info.name): p.parameter_value for p in m.get_editor_property("scalar_parameter_values")}
        vec = {str(p.parameter_info.name): (p.parameter_value.r, p.parameter_value.g, p.parameter_value.b) for p in m.get_editor_property("vector_parameter_values")}
        tex = {str(p.parameter_info.name): p.parameter_value for p in m.get_editor_property("texture_parameter_values") if p.parameter_value}
        if "Normal" not in tex:          # parent default (the crepe weave of M_cloth_fabric)
            try: tex["Normal"] = MEL.get_material_default_texture_parameter_value(par, "Normal")
            except Exception: pass
        if "Roughness" not in tex:
            try: tex["Roughness"] = MEL.get_material_default_texture_parameter_value(par, "Roughness")
            except Exception: pass
        if pn == "M_cloth_tweed" and "ColorTex" not in tex:
            try: tex["ColorTex"] = MEL.get_material_default_texture_parameter_value(par, "ColorTex")
            except Exception: pass
        tex = {k: v for k, v in tex.items() if v}
        lname = name.lower()
        weave = "T_LK_Herringbone_N" if ("suiting" in lname or "tie" in lname) else ("T_LK_Linen_N" if "shirt" in lname else "T_LK_Jersey_N")
        tex["Weave"] = T(weave)
        sc.setdefault("WeaveTileM", 0.0016 if weave != "T_LK_Herringbone_N" else 0.0024)
        mi = instance(f"{PD}/{player}/MI_LK_{name[3:]}", Mt if pn == "M_cloth_tweed" else Mf, sc, vec, tex)
        mp[path] = {"new": mi.get_path_name(), "player": player, "weave": weave, "parent": pn}
    json.dump(mp, open("T:/unreal/musician/look/r2/fabric_map.json", "w"), indent=1)
    return mp


try:
    if "tex" in PARTS: R["tex"] = textures()
    if "paint" in PARTS: R["paint"] = paint()
    if "floor" in PARTS: R["floor"] = floor()
    if "glass" in PARTS: R["glass"] = glass()
    if "fabric" in PARTS: R["fabric"] = len(fabric())
    log("LOOK R2 ASSETS OK", json.dumps(R)[:1500])
except Exception:
    log("LOOK R2 ASSETS FAILED", traceback.format_exc()[-1500:])

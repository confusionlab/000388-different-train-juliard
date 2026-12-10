"""Stage `materials`: parent materials (built node by node), instances and assignment to the imported meshes.

Coach      M_Coach (texture set + cavity dirt from vertex AO + world-space stains and scratches), M_CoachFlat (metals,
           rubber), M_Mohair (cloth shading with fuzz), M_Glass (thin translucent, dust), M_Lamp (opal globe)
Players    M_Body (subsurface profile on the skin mask; per-region roughness / specular from the look-dev masks;
           micro-detail normals for skin and cloth; fuzz on cloth), M_Instrument (clear coat varnish)
Exterior   M_Exterior / M_ExteriorMasked (unlit picture cards; the sequences move them with the train speed), M_Ground, M_Sky (IsSky dome)
All standard (non-Substrate) shading models, which the path tracer supports as they are.
"""
import json
import os

import unreal

from dt_common import CFG, MEL, ROOT, SRC, TOOLS, create, exists, load, log, save, state

MAT = ROOT + "/Mat"
E = unreal


class P:
    """Pins of MakeMaterialAttributes (the Python MaterialProperty enum has no CustomData0 / 1 = clear coat / cloth)."""
    MP_BASE_COLOR = "BaseColor"; MP_METALLIC = "Metallic"; MP_SPECULAR = "Specular"; MP_ROUGHNESS = "Roughness"
    MP_NORMAL = "Normal"; MP_EMISSIVE_COLOR = "EmissiveColor"; MP_OPACITY = "Opacity"; MP_OPACITY_MASK = "OpacityMask"
    MP_SUBSURFACE_COLOR = "SubsurfaceColor"; MP_AMBIENT_OCCLUSION = "AmbientOcclusion"
    MP_CUSTOM_DATA0 = "ClearCoat"; MP_CUSTOM_DATA1 = "ClearCoatRoughness"

ST = unreal.MaterialSamplerType


class Graph:
    """A thin layer over MaterialEditingLibrary: values are expressions, (expression, output name), numbers or RGB tuples."""

    def __init__(self, name, fresh=False, **props):
        if fresh and exists(f"{MAT}/{name}"):                # custom output nodes survive delete_all_material_expressions
            unreal.EditorAssetLibrary.delete_asset(f"{MAT}/{name}")
        self.mat, new = create(name, MAT, unreal.Material, unreal.MaterialFactoryNew())
        if not new:
            MEL.delete_all_material_expressions(self.mat)
        props["use_material_attributes"] = True
        for k, v in props.items():
            self.mat.set_editor_property(k, v)
        self.name = name
        self.n = 0
        self.attrs = MEL.create_material_expression(self.mat, E.MaterialExpressionMakeMaterialAttributes, 0, 0)
        if not MEL.connect_material_property(self.attrs, "", unreal.MaterialProperty.MP_MATERIAL_ATTRIBUTES):
            log(f"!! {name}: material attributes not connected")

    def node(self, cls, **props):
        e = MEL.create_material_expression(self.mat, cls, -400 - 260 * (self.n % 6), 140 * (self.n // 6))
        self.n += 1
        for k, v in props.items():
            e.set_editor_property(k, v)
        return e

    def val(self, v):
        if isinstance(v, (int, float)):
            return self.node(E.MaterialExpressionConstant, r=float(v)), ""
        if isinstance(v, tuple) and len(v) >= 3:
            return self.node(E.MaterialExpressionConstant3Vector, constant=unreal.LinearColor(v[0], v[1], v[2], 1.0)), ""
        if isinstance(v, tuple):
            return v
        return v, ""

    def link(self, src, dst, pin):
        e, o = self.val(src)
        for name in ([pin] if not isinstance(pin, (list, tuple)) else pin):
            if MEL.connect_material_expressions(e, o, dst, name):
                return
        log(f"!! {self.name}: could not connect to pin {pin} of {dst.get_class().get_name()}")

    def op(self, cls, pins, *args, **props):
        n = self.node(cls, **props)
        for p, a in zip(pins, args):
            if a is not None:
                self.link(a, n, p)
        return n

    def mul(self, a, b): return self.op(E.MaterialExpressionMultiply, ("A", "B"), a, b)
    def add(self, a, b): return self.op(E.MaterialExpressionAdd, ("A", "B"), a, b)
    def sub(self, a, b): return self.op(E.MaterialExpressionSubtract, ("A", "B"), a, b)
    def div(self, a, b): return self.op(E.MaterialExpressionDivide, ("A", "B"), a, b)
    def max(self, a, b): return self.op(E.MaterialExpressionMax, ("A", "B"), a, b)
    def lerp(self, a, b, t): return self.op(E.MaterialExpressionLinearInterpolate, ("A", "B", "Alpha"), a, b, t)
    def sat(self, a): return self.op(E.MaterialExpressionSaturate, ("",), a)
    def inv(self, a): return self.op(E.MaterialExpressionOneMinus, ("",), a)
    def pow(self, a, b): return self.op(E.MaterialExpressionPower, ("Base", "Exp"), a, b)
    def append(self, a, b): return self.op(E.MaterialExpressionAppendVector, ("A", "B"), a, b)
    def normalize(self, a): return self.op(E.MaterialExpressionNormalize, (["VectorInput", ""],), a)
    def frac(self, a): return self.op(E.MaterialExpressionFrac, ("",), a)

    def mask(self, a, ch):
        return self.op(E.MaterialExpressionComponentMask, ("",), a, r="r" in ch, g="g" in ch, b="b" in ch, a="a" in ch)

    def scalar(self, name, default, group="DT"):
        return self.node(E.MaterialExpressionScalarParameter, parameter_name=name, default_value=float(default), group=group)

    def vector(self, name, rgb, group="DT"):
        return self.node(E.MaterialExpressionVectorParameter, parameter_name=name,
                         default_value=unreal.LinearColor(rgb[0], rgb[1], rgb[2], 1.0), group=group)

    def tex(self, name, default, sampler, uv=None):
        t = self.node(E.MaterialExpressionTextureSampleParameter2D, parameter_name=name, texture=default, sampler_type=sampler, group="Textures")
        if uv is not None:
            self.link(uv, t, ["UVs", "Coordinates"])
        return t

    def texfix(self, texture, sampler, uv=None):
        t = self.node(E.MaterialExpressionTextureSample, texture=texture, sampler_type=sampler)
        if uv is not None:
            self.link(uv, t, ["UVs", "Coordinates"])
        return t

    def uv(self, tile=1.0):
        return self.node(E.MaterialExpressionTextureCoordinate, u_tiling=float(tile), v_tiling=float(tile))

    def out(self, src, prop):
        self.link(src, self.attrs, prop)

    def done(self, skeletal=False):
        if skeletal:                                          # usage flags are not set automatically outside the editor UI
            MEL.set_material_usage(self.mat, unreal.MaterialUsage.MATUSAGE_SKELETAL_MESH)
        MEL.layout_material_expressions(self.mat)
        MEL.recompile_material(self.mat)
        save(self.mat)
        log("material", self.name, MEL.get_num_material_expressions(self.mat), "nodes")
        return self.mat


def T(path):
    return load(path)


def gen(n):
    return T(f"{ROOT}/Tex/Gen/{n}")


def instance(name, parent, scalars=None, vectors=None, textures=None, folder=MAT):
    mi, _ = create(name, folder, unreal.MaterialInstanceConstant, unreal.MaterialInstanceConstantFactoryNew())
    MEL.set_material_instance_parent(mi, parent)
    for k, v in (scalars or {}).items():
        MEL.set_material_instance_scalar_parameter_value(mi, k, float(v))
    for k, v in (vectors or {}).items():
        MEL.set_material_instance_vector_parameter_value(mi, k, unreal.LinearColor(v[0], v[1], v[2], 1.0))
    for k, v in (textures or {}).items():
        MEL.set_material_instance_texture_parameter_value(mi, k, v)
    MEL.update_material_instance(mi)
    save(mi)
    return mi


# ----------------------------------------------------------------------------------------------------------- coach
def wear_terms(g):
    """World-space stains / scratches and the vertex-AO cavity mask shared by the coach materials."""
    wp = g.node(E.MaterialExpressionWorldPosition)
    x, y, z = g.mask(wp, "r"), g.mask(wp, "g"), g.mask(wp, "b")
    uv_a = g.mul(g.append(g.add(x, g.mul(z, 0.83)), g.add(y, g.mul(z, 0.61))), 1.0 / 140.0)     # 1.4 m
    uv_b = g.mul(g.append(g.add(x, g.mul(z, 0.37)), g.add(y, g.mul(z, 0.91))), 1.0 / 47.0)
    wa = g.texfix(gen("T_Wear"), ST.SAMPLERTYPE_MASKS, uv_a)       # R fine noise, G scratches, B smudges
    wb = g.texfix(gen("T_Wear"), ST.SAMPLERTYPE_MASKS, uv_b)
    ao = g.mask(g.node(E.MaterialExpressionVertexColor), "r")
    dirt = g.scalar("DirtAmount", 1.0, "Wear")
    cav = g.sat(g.mul(g.mul(g.pow(g.inv(ao), 1.3), dirt), g.add(0.55, g.mul((wb, "B"), 1.6))))
    stain = g.lerp(g.sub(1.0, g.scalar("StainAmount", 0.12, "Wear")), g.add(1.0, g.scalar("StainLift", 0.06, "Wear")), (wa, "B"))
    scratch = g.mul(g.max((wa, "G"), (wb, "G")), g.scalar("ScratchAmount", 0.5, "Wear"))
    return dict(cav=cav, stain=stain, scratch=scratch, fine=(wb, "R"), smudge=(wa, "B"), ao=ao)


def finish_surface(g, base, rough, w):
    base = g.mul(base, w["stain"])
    base = g.lerp(base, g.mul(base, g.vector("DirtColor", (0.30, 0.24, 0.17), "Wear")), w["cav"])
    rough = g.add(rough, g.mul(g.sub(w["smudge"], 0.5), g.scalar("RoughVariation", 0.18, "Wear")))
    rough = g.add(rough, g.mul(w["scratch"], 0.25))
    rough = g.sat(g.lerp(rough, 0.92, g.mul(w["cav"], 0.8)))
    g.out(base, P.MP_BASE_COLOR)
    g.out(rough, P.MP_ROUGHNESS)
    g.out(g.lerp(1.0, g.pow(w["ao"], 0.6), g.scalar("AOAmount", 0.6, "Wear")), P.MP_AMBIENT_OCCLUSION)


def m_coach():
    g = Graph("M_Coach", two_sided=True)
    alb = g.tex("Albedo", gen("T_White"), ST.SAMPLERTYPE_COLOR)
    nr = g.tex("NR", gen("T_Black"), ST.SAMPLERTYPE_MASKS)               # R, G = normal x, y (OpenGL), B = roughness
    w = wear_terms(g)
    base = g.mul((alb, "RGB"), g.vector("Tint", (1, 1, 1)))
    rough = g.add(g.mul((nr, "B"), g.scalar("RoughScale", 1.0)), g.scalar("RoughBias", 0.0))
    finish_surface(g, base, rough, w)
    g.out(g.scalar("Metallic", 0.0), P.MP_METALLIC)
    g.out(g.scalar("Specular", 0.5), P.MP_SPECULAR)
    xy = g.mul(g.sub(g.mul(g.mask(nr, "rg"), 2.0), 1.0), g.mul(g.append(1.0, -1.0), g.scalar("NormalStrength", 1.0)))
    g.out(g.op(E.MaterialExpressionDeriveNormalZ, ("InXY",), xy), P.MP_NORMAL)
    return g.done()


def m_coach_flat():
    g = Graph("M_CoachFlat", two_sided=True)
    w = wear_terms(g)
    finish_surface(g, g.vector("Color", (0.5, 0.5, 0.5)), g.scalar("Roughness", 0.5), w)
    g.out(g.scalar("Metallic", 0.0), P.MP_METALLIC)
    g.out(g.scalar("Specular", 0.5), P.MP_SPECULAR)
    return g.done(skeletal=True)


def m_mohair():
    g = Graph("M_Mohair", two_sided=True, shading_model=unreal.MaterialShadingModel.MSM_CLOTH)
    alb = g.tex("Albedo", gen("T_White"), ST.SAMPLERTYPE_COLOR)
    w = wear_terms(g)
    base = g.mul((alb, "RGB"), g.vector("Tint", (1, 1, 1)))
    # worn pile: lighter and smoother where it is rubbed (convex, exposed = high AO), fine brightness variation
    worn = g.mul(g.sat(g.mul(g.sub(w["smudge"], 0.45), 3.0)), g.scalar("WornAmount", 0.35))
    base = g.mul(base, g.add(1.0, g.mul(worn, 0.5)))
    base = g.mul(base, w["stain"])
    base = g.lerp(base, g.mul(base, g.vector("DirtColor", (0.30, 0.24, 0.17), "Wear")), w["cav"])
    g.out(base, P.MP_BASE_COLOR)
    g.out(g.sub(g.scalar("Roughness", 0.9), g.mul(worn, 0.25)), P.MP_ROUGHNESS)
    g.out(g.mul(g.vector("FuzzColor", (0.42, 0.40, 0.22)), g.scalar("FuzzAmount", 1.0)), P.MP_SUBSURFACE_COLOR)
    g.out(g.scalar("Cloth", 0.9), P.MP_CUSTOM_DATA0)
    d = g.texfix(gen("T_PileDetail_N"), ST.SAMPLERTYPE_NORMAL, g.mul(g.uv(), g.scalar("PileTile", 9.0)))
    xy = g.mul(g.mask(d, "rg"), g.scalar("PileStrength", 0.6))
    g.out(g.normalize(g.append(xy, g.mask(d, "b"))), P.MP_NORMAL)
    g.out(g.lerp(1.0, g.pow(w["ao"], 0.6), 0.6), P.MP_AMBIENT_OCCLUSION)
    return g.done()


def m_glass():
    g = Graph("M_Glass", fresh=True, two_sided=True, blend_mode=unreal.BlendMode.BLEND_TRANSLUCENT,
              shading_model=unreal.MaterialShadingModel.MSM_THIN_TRANSLUCENT,
              translucency_lighting_mode=unreal.TranslucencyLightingMode.TLM_SURFACE_PER_PIXEL_LIGHTING,
              translucency_pass=unreal.MaterialTranslucencyPass.MTP_BEFORE_DOF)
    dust_t = g.texfix(T(ROOT + "/Tex/Coach/glass_dust"), ST.SAMPLERTYPE_MASKS, g.mul(g.uv(), 1.0))
    wp = g.node(E.MaterialExpressionWorldPosition)
    uvw = g.mul(g.append(g.mask(wp, "r"), g.mask(wp, "b")), 1.0 / 90.0)
    dust_w = g.texfix(T(ROOT + "/Tex/Coach/glass_dust"), ST.SAMPLERTYPE_MASKS, uvw)
    dust = g.sat(g.mul(g.mul((dust_t, "R"), g.add(0.4, (dust_w, "R"))), g.scalar("Dust", 1.0)))
    g.out(g.vector("DustColor", (0.55, 0.52, 0.46)), P.MP_BASE_COLOR)
    g.out(g.lerp(g.scalar("Roughness", 0.03), 0.55, dust), P.MP_ROUGHNESS)
    g.out(g.lerp(g.scalar("OpacityClean", 0.04), g.scalar("OpacityDust", 0.45), dust), P.MP_OPACITY)
    g.out(0.0, P.MP_METALLIC)
    g.out(0.5, P.MP_SPECULAR)
    try:
        tt = g.node(E.MaterialExpressionThinTranslucentMaterialOutput)
        g.link(g.vector("Transmittance", (0.93, 0.96, 0.94)), tt, ["TransmittanceColor", ""])
    except Exception as e:
        log("thin translucent output not available:", e)
    return g.done()


def m_lamp():
    g = Graph("M_Lamp")
    c = g.vector("Color", (1.0, 0.9, 0.75))
    g.out(c, P.MP_BASE_COLOR)
    g.out(0.35, P.MP_ROUGHNESS)
    g.out(g.mul(g.vector("Emissive", (1.0, 0.82, 0.58)), g.scalar("Glow", 0.4)), P.MP_EMISSIVE_COLOR)
    return g.done()


# ----------------------------------------------------------------------------------------------------------- players
def skin_profile():
    path = MAT + "/SSP_Skin"
    if exists(path):
        return load(path)
    fac = unreal.SubsurfaceProfileFactory() if hasattr(unreal, "SubsurfaceProfileFactory") else None
    ssp = TOOLS.create_asset("SSP_Skin", MAT, unreal.SubsurfaceProfile, fac)
    try:
        s = ssp.get_editor_property("settings")
        s.set_editor_property("mean_free_path_color", unreal.LinearColor(1.0, 0.53, 0.33, 1.0))
        s.set_editor_property("mean_free_path_distance", 1.0)
        s.set_editor_property("world_unit_scale", 0.1)
        s.set_editor_property("surface_albedo", unreal.LinearColor(0.91, 0.72, 0.60, 1.0))
        ssp.set_editor_property("settings", s)
    except Exception as e:
        log("subsurface profile left at defaults:", e)
    save(ssp)
    return ssp


def m_body():
    g = Graph("M_Body", shading_model=unreal.MaterialShadingModel.MSM_SUBSURFACE_PROFILE, subsurface_profile=skin_profile())
    uv = g.uv()
    alb = g.tex("Albedo", gen("T_White"), ST.SAMPLERTYPE_COLOR)
    nrm = g.tex("Normal", gen("T_SkinDetail_N"), ST.SAMPLERTYPE_NORMAL)
    orm = g.tex("ORM", gen("T_Black"), ST.SAMPLERTYPE_MASKS)             # G roughness, B metallic
    m1 = g.tex("Mask1", gen("T_Black"), ST.SAMPLERTYPE_MASKS)            # R skin, G hair, B eye opening
    m2 = g.tex("Mask2", gen("T_Black"), ST.SAMPLERTYPE_MASKS)            # R lips, G sheer sleeve, B gloss (shoes, pearls, buttons)
    skin, hair, eye = (m1, "R"), (m1, "G"), (m1, "B")
    lips, sheer, gloss = (m2, "R"), (m2, "G"), (m2, "B")
    cloth = g.sat(g.sub(g.sub(g.sub(g.sub(1.0, skin), hair), eye), gloss))
    # base colour: the Meshy albedo; cloth gets a grazing-angle fuzz, skin a slight saturation trim
    fres = g.node(E.MaterialExpressionFresnel, exponent=3.5, base_reflect_fraction=0.0)
    base = (alb, "RGB")
    fuzz = g.mul(g.mul(g.vector("FuzzColor", (0.20, 0.19, 0.18), "Cloth"), fres), g.mul(cloth, g.scalar("FuzzAmount", 0.5, "Cloth")))
    base = g.add(g.mul(base, g.lerp(1.0, g.scalar("ClothGain", 1.0, "Cloth"), cloth)), fuzz)
    base = g.mul(base, g.lerp((1, 1, 1), g.vector("SkinTint", (1.0, 0.97, 0.95), "Skin"), skin))
    # Meshy paints near-black patches into skin (nostrils, under the nose): bring very dark skin texels up to a shadowed skin tone
    lum = g.op(E.MaterialExpressionDotProduct, ("A", "B"), (alb, "RGB"), (0.3, 0.59, 0.11))
    dark = g.mul(g.sat(g.div(g.sub(g.scalar("SkinDarkLimit", 0.06, "Skin"), lum), 0.04)), g.sat(g.mul(g.sub(skin, 0.5), 4.0)))
    base = g.lerp(base, g.vector("SkinShadowTone", (0.20, 0.10, 0.07), "Skin"), g.mul(dark, g.scalar("SkinDarkFix", 0.0, "Skin")))
    g.out(base, P.MP_BASE_COLOR)
    # roughness per region
    r = g.max((orm, "G"), g.scalar("ClothRoughMin", 0.62, "Cloth"))
    r = g.lerp(r, g.scalar("SkinRough", 0.44, "Skin"), skin)
    r = g.lerp(r, g.scalar("LipRough", 0.30, "Skin"), lips)
    r = g.lerp(r, g.scalar("HairRough", 0.42, "Hair"), hair)
    r = g.lerp(r, 0.06, eye)
    r = g.lerp(r, g.scalar("GlossRough", 0.18, "Cloth"), gloss)
    g.out(r, P.MP_ROUGHNESS)
    g.out(g.mul((orm, "B"), gloss), P.MP_METALLIC)
    s = g.lerp(g.scalar("ClothSpecular", 0.35, "Cloth"), 0.38, skin)
    s = g.lerp(s, 0.55, g.sat(g.add(hair, g.add(eye, gloss))))
    g.out(s, P.MP_SPECULAR)
    # subsurface only on skin (opacity = profile strength)
    sss = g.sat(g.add(g.add(skin, lips), g.mul(sheer, 0.35)))
    g.out(g.mul(sss, g.scalar("Subsurface", 1.0, "Skin")), P.MP_OPACITY)
    # normal: mesh normal map + micro detail (pores on skin, weave on cloth)
    ds = g.texfix(gen("T_SkinDetail_N"), ST.SAMPLERTYPE_NORMAL, g.mul(uv, g.scalar("SkinDetailTile", 48.0, "Skin")))
    dc = g.texfix(gen("T_ClothDetail_N"), ST.SAMPLERTYPE_NORMAL, g.mul(uv, g.scalar("ClothDetailTile", 70.0, "Cloth")))
    xy = g.mask(nrm, "rg")
    xy = g.add(xy, g.mul(g.mask(ds, "rg"), g.mul(skin, g.scalar("SkinDetail", 0.35, "Skin"))))
    xy = g.add(xy, g.mul(g.mask(dc, "rg"), g.mul(cloth, g.scalar("ClothDetail", 0.45, "Cloth"))))
    g.out(g.normalize(g.append(xy, g.mask(nrm, "b"))), P.MP_NORMAL)
    return g.done(skeletal=True)


def m_instrument():
    g = Graph("M_Instrument", shading_model=unreal.MaterialShadingModel.MSM_CLEAR_COAT)
    alb = g.tex("Albedo", gen("T_White"), ST.SAMPLERTYPE_COLOR)
    nrm = g.tex("Normal", gen("T_SkinDetail_N"), ST.SAMPLERTYPE_NORMAL)
    orm = g.tex("ORM", gen("T_Black"), ST.SAMPLERTYPE_MASKS)
    wr = g.texfix(gen("T_Wear"), ST.SAMPLERTYPE_MASKS, g.mul(g.uv(), g.scalar("WearTile", 3.0)))
    g.out(g.mul((alb, "RGB"), g.vector("Tint", (1, 1, 1))), P.MP_BASE_COLOR)
    g.out(g.max((orm, "G"), g.scalar("BaseRoughMin", 0.45)), P.MP_ROUGHNESS)
    g.out(g.mul((orm, "B"), g.scalar("MetalAmount", 1.0)), P.MP_METALLIC)
    g.out(g.scalar("ClearCoat", 1.0), P.MP_CUSTOM_DATA0)
    cr = g.add(g.scalar("CoatRough", 0.07), g.add(g.mul((wr, "G"), 0.25), g.mul((wr, "B"), 0.10)))
    g.out(g.sat(cr), P.MP_CUSTOM_DATA1)
    g.out((nrm, "RGB"), P.MP_NORMAL)
    return g.done(skeletal=True)


def m_cornea():
    """Clear wet dome over the painted eye: almost invisible, but it reflects the windows (catchlights)."""
    g = Graph("M_Cornea", fresh=True, two_sided=False, blend_mode=unreal.BlendMode.BLEND_TRANSLUCENT,
              shading_model=unreal.MaterialShadingModel.MSM_THIN_TRANSLUCENT,
              translucency_lighting_mode=unreal.TranslucencyLightingMode.TLM_SURFACE_PER_PIXEL_LIGHTING,
              translucency_pass=unreal.MaterialTranslucencyPass.MTP_BEFORE_DOF)
    g.out((1.0, 1.0, 1.0), P.MP_BASE_COLOR)
    g.out(g.scalar("Roughness", 0.04), P.MP_ROUGHNESS)
    g.out(g.scalar("Specular", 0.6), P.MP_SPECULAR)
    g.out(0.0, P.MP_METALLIC)
    g.out(g.scalar("Opacity", 0.02), P.MP_OPACITY)
    tt = g.node(E.MaterialExpressionThinTranslucentMaterialOutput)
    g.link((1.0, 1.0, 1.0), tt, ["TransmittanceColor", ""])
    return g.done(skeletal=True)


# ----------------------------------------------------------------------------------------------------------- exterior
def exterior_uv(g):
    """u along the card (object space, so the picture travels with the actor: the sequences move the cards with the
    train speed, which gives real motion vectors and motion blur), v from the world height."""
    wp = g.node(E.MaterialExpressionWorldPosition)
    op = g.node(E.MaterialExpressionObjectPositionWS)
    x = g.sub(g.mask(wp, "r"), g.mask(op, "r"))
    u = g.add(g.div(x, g.scalar("TileLength", 10000.0)), g.scalar("Offset", 0.0))
    v = g.inv(g.div(g.sub(g.mask(wp, "b"), g.scalar("Bottom", 0.0)), g.scalar("Height", 1000.0)))
    return g.append(u, g.sat(v))


def m_exterior(masked):
    kw = dict(two_sided=True, shading_model=unreal.MaterialShadingModel.MSM_UNLIT)
    if masked:
        kw.update(blend_mode=unreal.BlendMode.BLEND_MASKED, dither_opacity_mask=True)
    g = Graph("M_ExteriorMasked" if masked else "M_Exterior", **kw)
    t = g.tex("Image", gen("T_White"), ST.SAMPLERTYPE_COLOR, exterior_uv(g))
    c = g.lerp(g.mul((t, "RGB"), g.vector("Tint", (1, 1, 1))), g.vector("WashColor", (0.9, 0.9, 0.9)), g.scalar("Wash", 0.0))   # haze
    g.out(g.mul(c, g.scalar("Brightness", 1.0)), P.MP_EMISSIVE_COLOR)
    if masked:
        g.out((t, "A"), P.MP_OPACITY_MASK)
    return g.done()


def m_ground():
    g = Graph("M_Ground")
    wp = g.node(E.MaterialExpressionWorldPosition)
    uv = g.mul(g.append(g.mask(wp, "r"), g.mask(wp, "g")), 1.0 / 400.0)
    w = g.texfix(gen("T_Wear"), ST.SAMPLERTYPE_MASKS, uv)
    g.out(g.mul(g.vector("Color", (0.33, 0.29, 0.20)), g.add(0.6, g.mul((w, "B"), 0.8))), P.MP_BASE_COLOR)
    g.out(0.95, P.MP_ROUGHNESS)
    return g.done()


def m_sky():
    g = Graph("M_Sky", two_sided=True, shading_model=unreal.MaterialShadingModel.MSM_UNLIT, is_sky=True)
    cv = g.node(E.MaterialExpressionCameraVectorWS)
    up = g.sat(g.mask(cv, "b"))                                               # 0 at the horizon, 1 at the zenith
    c = g.lerp(g.vector("Horizon", (1.0, 0.96, 0.9)), g.vector("Zenith", (0.75, 0.8, 0.9)), g.pow(up, g.scalar("Falloff", 0.6)))
    below = g.sat(g.mul(g.mask(cv, "b"), -8.0))
    c = g.lerp(c, g.vector("Ground", (0.3, 0.28, 0.22)), below)
    g.out(g.mul(c, g.scalar("Brightness", 1.0)), P.MP_EMISSIVE_COLOR)
    return g.done()


# ----------------------------------------------------------------------------------------------------------- assign
def coach_instances(parents):
    man = json.load(open(SRC + "/coach/coach_manifest.json"))
    tex = lambda n: T(f"{ROOT}/Tex/Coach/{n}")
    out = {}
    # per-material trims on top of build_coach.py's table (roughness here is absolute, the web multiplies two values)
    trim = {
        "PaintGreige": dict(RoughScale=0.95, DirtAmount=1.2, ScratchAmount=0.6),
        "WallCream": dict(RoughScale=0.95, DirtAmount=1.0, StainAmount=0.16),
        "Ceiling": dict(RoughScale=1.1, DirtAmount=0.8, StainAmount=0.2),
        "WallOlive": dict(RoughScale=0.9, DirtAmount=1.2, ScratchAmount=0.8),
        "Aluminium": dict(RoughScale=0.95, Metallic=0.9, DirtAmount=1.3, ScratchAmount=0.8),
        "Floor": dict(RoughScale=0.95, DirtAmount=1.4, StainAmount=0.25, ScratchAmount=1.0),
    }
    flat = {"Chrome": dict(Roughness=0.14, Metallic=1.0, ScratchAmount=0.7, DirtAmount=0.6),
            "Brass": dict(Roughness=0.30, Metallic=1.0, ScratchAmount=0.8),
            "DarkSteel": dict(Roughness=0.5, Metallic=0.6),
            "Rubber": dict(Roughness=0.8, Metallic=0.0),
            "Black": dict(Roughness=1.0, Metallic=0.0, ScratchAmount=0.0),
            "DoorGlass": dict(Roughness=0.1, Metallic=0.0)}
    for name, d in man["materials"].items():
        col = d.get("color", (1, 1, 1))
        if name in ("Mohair", "Piping"):
            k = 1.0 if name == "Mohair" else 1.12
            out[name] = instance("MI_" + name, parents["mohair"], dict(Roughness=d["rough"], FuzzAmount=1.0 if name == "Mohair" else 0.6),
                                 dict(Tint=(k, k, k)), dict(Albedo=tex("mohair_albedo")))
        elif d.get("tex"):
            sc = dict(Metallic=d.get("metal", 0.0))
            sc.update(trim.get(name, {}))
            out[name] = instance("MI_" + name, parents["coach"], sc, dict(Tint=col),
                                 dict(Albedo=tex(d["tex"] + "_albedo"), NR=tex(d["tex"] + "_nr")))
        elif name == "Glass":
            out[name] = instance("MI_Glass", parents["glass"])
        elif name == "LampGlobe":
            out[name] = instance("MI_LampGlobe", parents["lamp"])
        else:
            out[name] = instance("MI_" + name, parents["flat"], flat.get(name, dict(Roughness=d.get("rough", 0.5), Metallic=d.get("metal", 0.0))),
                                 dict(Color=col))
    n = 0
    for obj in man["objects"]:
        sm = load(f"{ROOT}/Coach/coach_{obj}")
        slots = [str(m.material_slot_name) for m in sm.static_materials]
        for i, s in enumerate(slots):
            key = s if s in out else next((k for k in out if s.startswith(k)), None)
            if key is None:
                log("!! no material for slot", s, "of", obj)
                continue
            sm.set_material(i, out[key])
            n += 1
        save(sm)
    log("coach: assigned", n, "slots on", len(man["objects"]), "meshes")


def player_instances(parents):
    tp = lambda n: T(f"{ROOT}/Tex/Players/{n}")
    st = state().get("players", {})
    for p in CFG["players"]:
        info = json.load(open(f"{SRC}/players/{p}.json"))
        mesh = load(st[p]["mesh"])
        by_slot = {}
        for part, d in info["parts"].items():
            for m in d["materials"]:
                tx = {k: tp(os.path.splitext(v[0])[0]) for k, v in m["textures"].items()}
                name = f"MI_{m['slot_name']}"
                if part == "body" and tx:
                    # the grafted hands (tools/train3d/hand_graft.py): own slot '<person>_hands', own UV space and masks
                    hands = m["name"].split(".")[0].endswith("_hands")
                    t = dict(Albedo=tx["albedo"], Normal=tx["normal"], ORM=tx["orm"])
                    if not hands and exists(f"{ROOT}/Tex/Players/fix_{p}_body_albedo"):      # prep_textures.py: dark skin patches inpainted
                        t["Albedo"] = T(f"{ROOT}/Tex/Players/fix_{p}_body_albedo")
                    for i in (1, 2):
                        mp = f"{ROOT}/Tex/Players/mask_{p}{'_hands' if hands else ''}_m{i}"
                        if exists(mp):
                            t[f"Mask{i}"] = T(mp)
                        else:
                            log("no look-dev mask", mp, "- whole body treated as cloth")
                    mi = instance(name, parents["body"], dict(SkinDetailTile=11.0, Subsurface=0.3) if hands else None, textures=t, folder=f"{ROOT}/Players/{p}")
                elif part == "eyes":
                    mi = instance(name, parents["cornea"], folder=f"{ROOT}/Players/{p}")
                elif tx:
                    bow = part == "bow"
                    mi = instance(name, parents["instrument"], dict(ClearCoat=0.5 if bow else 1.0, CoatRough=0.18 if bow else 0.07),
                                  textures=dict(Albedo=tx["albedo"], Normal=tx["normal"], ORM=tx["orm"]), folder=f"{ROOT}/Players/{p}")
                else:                                         # untextured extras (glasses frame, endpin rod)
                    mi = instance(name, parents["flat"], dict(Roughness=m.get("roughness", 0.4), Metallic=1.0 if "endpin" in m["name"] else m.get("metallic", 0.0), Specular=0.5,
                                                              DirtAmount=0.0, StainAmount=0.0, ScratchAmount=0.2),
                                  dict(Color=m.get("base_color", (0.5, 0.5, 0.5))[:3]), folder=f"{ROOT}/Players/{p}")
                by_slot[m["slot_name"]] = mi
        mats = list(mesh.materials)
        for i, sm in enumerate(mats):
            s = str(sm.material_slot_name)
            if s in by_slot:
                sm.material_interface = by_slot[s]
                mats[i] = sm
            else:
                log("!! no material for slot", s, "of", p)
        mesh.set_editor_property("materials", mats)
        save(mesh)
        log("player materials:", p, [str(m.material_slot_name) for m in mats])


def run():
    parents = dict(coach=m_coach(), flat=m_coach_flat(), mohair=m_mohair(), glass=m_glass(), lamp=m_lamp(),
                   body=m_body(), instrument=m_instrument(), cornea=m_cornea())
    m_exterior(False)
    m_exterior(True)
    m_ground()
    m_sky()
    coach_instances(parents)
    player_instances(parents)

"""Materials of the land (inside Unreal). Standard shading models only (Lumen and the path tracer take them as they are).

M_LandTerrain   fields from the field map (types: verge, pasture, wheat, stubble, ploughed, hay, yard, wood floor), crop rows / furrows,
                field margins, the railway's ballast / cess / damp ditch / verge from the terrain's vertex colours; UVs from the local
                position (metres in the land rig's frame, so the textures travel with the land); world-space normal.
M_LandPBR       Poly Haven texture set on box-projected UVs in metres (Tile), Tint + Desat, or a plain colour (UseTex 0). Two-sided.
M_LandFoliage   masked two-sided foliage (leaves, grass, nettles): colour, normal, ARM, cut-out mask, subsurface.
M_LandWater     the river: dark, smooth, rippled normal.
"""
import os
import unreal
from land_common import *

E = unreal
MAT = ROOT + "/Mat"
TEX = ROOT + "/Tex"


class Graph:
    def __init__(self, name, **props):
        if exists(f"{MAT}/{name}"):
            EAL.delete_asset(f"{MAT}/{name}")
        self.mat = TOOLS.create_asset(name, MAT, unreal.Material, unreal.MaterialFactoryNew())
        for k, v in props.items():
            self.mat.set_editor_property(k, v)
        self.name = name; self.n = 0

    def node(self, cls, **props):
        e = MEL.create_material_expression(self.mat, cls, -500 - 260 * (self.n % 5), 150 * (self.n // 5))
        self.n += 1
        for k, v in props.items():
            e.set_editor_property(k, v)
        return e

    def val(self, v):
        if isinstance(v, (int, float)):
            return self.node(E.MaterialExpressionConstant, r=float(v)), ""
        if isinstance(v, tuple) and len(v) == 3 and all(isinstance(c, (int, float)) for c in v):
            return self.node(E.MaterialExpressionConstant3Vector, constant=unreal.LinearColor(v[0], v[1], v[2], 1.0)), ""
        if isinstance(v, tuple):
            return v
        return v, ""

    def link(self, src, dst, pin):
        e, o = self.val(src)
        for p in (pin if isinstance(pin, (list, tuple)) else [pin]):
            if MEL.connect_material_expressions(e, o, dst, p):
                return
        log(f"!! {self.name}: could not connect to {pin} of {dst.get_class().get_name()}")

    def op(self, cls, pins, *args, **props):
        n = self.node(cls, **props)
        for p, a in zip(pins, args):
            if a is not None:
                self.link(a, n, p)
        return n

    def mul(self, a, b): return self.op(E.MaterialExpressionMultiply, ("A", "B"), a, b)
    def add(self, a, b): return self.op(E.MaterialExpressionAdd, ("A", "B"), a, b)
    def lerp(self, a, b, t): return self.op(E.MaterialExpressionLinearInterpolate, ("A", "B", "Alpha"), a, b, t)
    def div(self, a, b): return self.op(E.MaterialExpressionDivide, ("A", "B"), a, b)
    def mask(self, a, ch): return self.op(E.MaterialExpressionComponentMask, ("",), a, r="r" in ch, g="g" in ch, b="b" in ch, a="a" in ch)
    def scalar(self, name, d): return self.node(E.MaterialExpressionScalarParameter, parameter_name=name, default_value=float(d))
    def vector(self, name, c):                                   # RGB only (the parameter's first output is RGBA)
        return self.mask(self.node(E.MaterialExpressionVectorParameter, parameter_name=name, default_value=unreal.LinearColor(c[0], c[1], c[2], 1.0)), "rgb")

    def texp(self, name, default, sampler, uv=None):
        t = self.node(E.MaterialExpressionTextureSampleParameter2D, parameter_name=name, texture=default, sampler_type=sampler,
                      sampler_source=unreal.SamplerSourceMode.SSM_WRAP_WORLD_GROUP_SETTINGS)
        if uv is not None:
            self.link(uv, t, ["UVs", "Coordinates"])
        return t

    def out(self, src, prop):
        e, o = self.val(src)
        if not MEL.connect_material_property(e, o, prop):
            log(f"!! {self.name}: could not connect output {prop}")

    def albedo(self, base):
        """base colour x MPC_Land.Albedo: the land's overall reflectance per look (the sunlit land against the interior's exposure)"""
        return self.mul(base, self.node(E.MaterialExpressionCollectionParameter, collection=mpc(), parameter_name="Albedo"))

    def glow(self, base):
        """emissive = base colour x MPC_Land.Glow (0 in Warm: purely sun / sky lit; Noir keeps its bright, blown-out land)"""
        k = self.node(E.MaterialExpressionCollectionParameter, collection=mpc(), parameter_name="Glow")
        self.out(self.mul(base, k), unreal.MaterialProperty.MP_EMISSIVE_COLOR)

    def done(self, ism=True):
        for u in ([unreal.MaterialUsage.MATUSAGE_INSTANCED_STATIC_MESHES] if ism else []) + [unreal.MaterialUsage.MATUSAGE_NANITE]:
            try:
                MEL.set_material_usage(self.mat, u)
            except Exception as e:
                log("usage", u, "skipped:", e)
        MEL.layout_material_expressions(self.mat)
        MEL.recompile_material(self.mat)
        save(self.mat)
        log("material", self.name, MEL.get_num_material_expressions(self.mat), "nodes")
        return self.mat


def instance(name, parent, scalars=None, vectors=None, textures=None):
    p = f"{MAT}/{name}"
    mi = load(p) if exists(p) else TOOLS.create_asset(name, MAT, unreal.MaterialInstanceConstant, unreal.MaterialInstanceConstantFactoryNew())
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


MPC = ROOT + "/Mat/MPC_Land"


def mpc():
    """/Game/Land/Mat/MPC_Land: scalar Glow (keyed per look by the sequences, land_install.stage_sequences)"""
    if exists(MPC):
        c = load(MPC)
        if len(c.get_editor_property("scalar_parameters")) >= 2:
            return c
        EAL.delete_asset(MPC)
    c = TOOLS.create_asset("MPC_Land", ROOT + "/Mat", unreal.MaterialParameterCollection, unreal.MaterialParameterCollectionFactoryNew())
    ps = []
    for n, d in (("Glow", 0.0), ("Albedo", 1.0)):
        p = unreal.CollectionScalarParameter()
        p.set_editor_property("parameter_name", n)
        p.set_editor_property("default_value", d)
        ps.append(p)
    c.set_editor_property("scalar_parameters", ps)
    save(c)
    return c


WHITE = "/Engine/EngineResources/WhiteSquareTexture"
WHITE_LIN = ROOT + "/Tex/land_white_linear"
FLAT = "/Engine/EngineMaterials/DefaultNormal"
ST = unreal.MaterialSamplerType


def m_pbr():
    g = Graph("M_LandPBR", two_sided=True)
    uv = g.div(g.node(E.MaterialExpressionTextureCoordinate), g.scalar("Tile", 1.0))
    d = g.texp("BaseTex", load(WHITE), ST.SAMPLERTYPE_COLOR, uv)
    n = g.texp("NormalTex", load(FLAT), ST.SAMPLERTYPE_NORMAL, uv)
    a = g.texp("ARMTex", load(WHITE_LIN), ST.SAMPLERTYPE_MASKS, uv)
    use = g.scalar("UseTex", 1.0)
    lum = g.op(E.MaterialExpressionDesaturation, ("", "Fraction"), g.mask(d, "rgb"), g.scalar("Desat", 0.0))
    tint = g.vector("Tint", (1, 1, 1))
    base = g.albedo(g.lerp(tint, g.mul(g.mul(lum, tint), g.scalar("Bright", 1.0)), use))
    g.out(base, unreal.MaterialProperty.MP_BASE_COLOR)
    g.glow(base)
    g.out(g.op(E.MaterialExpressionMax, ("A", "B"), g.lerp(g.scalar("Rough", 0.6), g.mul(g.mask(a, "g"), g.scalar("RoughMul", 1.0)), use),
               g.scalar("RoughMin", 0.0)), unreal.MaterialProperty.MP_ROUGHNESS)
    g.out(g.lerp(g.scalar("Metal", 0.0), g.mask(a, "b"), g.mul(use, g.scalar("TexMetal", 0.0))), unreal.MaterialProperty.MP_METALLIC)
    g.out(g.lerp((0.0, 0.0, 1.0), g.mask(n, "rgb"), g.mul(use, g.scalar("NormalAmt", 1.0))), unreal.MaterialProperty.MP_NORMAL)
    g.out(g.lerp(1.0, g.mask(a, "r"), use), unreal.MaterialProperty.MP_AMBIENT_OCCLUSION)
    g.out(g.scalar("Specular", 0.5), unreal.MaterialProperty.MP_SPECULAR)
    return g.done()


def m_foliage():
    g = Graph("M_LandFoliage", two_sided=True, blend_mode=unreal.BlendMode.BLEND_MASKED,
              shading_model=unreal.MaterialShadingModel.MSM_TWO_SIDED_FOLIAGE)
    uv = g.node(E.MaterialExpressionTextureCoordinate)
    d = g.texp("BaseTex", load(WHITE), ST.SAMPLERTYPE_COLOR, uv)
    n = g.texp("NormalTex", load(FLAT), ST.SAMPLERTYPE_NORMAL, uv)
    a = g.texp("ARMTex", load(WHITE_LIN), ST.SAMPLERTYPE_MASKS, uv)
    m = g.texp("AlphaTex", load(WHITE_LIN), ST.SAMPLERTYPE_MASKS, uv)
    lum = g.op(E.MaterialExpressionDesaturation, ("", "Fraction"), g.mask(d, "rgb"), g.scalar("Desat", 0.0))
    base = g.albedo(g.mul(g.mul(lum, g.vector("Tint", (1, 1, 1))), g.scalar("Bright", 1.0)))
    g.out(base, unreal.MaterialProperty.MP_BASE_COLOR)
    g.glow(base)
    g.out(g.mul(g.mask(a, "g"), g.scalar("RoughMul", 1.0)), unreal.MaterialProperty.MP_ROUGHNESS)
    g.out(g.mask(n, "rgb"), unreal.MaterialProperty.MP_NORMAL)
    g.out(g.mask(a, "r"), unreal.MaterialProperty.MP_AMBIENT_OCCLUSION)
    g.out(g.mask(m, "r"), unreal.MaterialProperty.MP_OPACITY_MASK)
    g.out(g.mul(base, g.scalar("SSS", 0.6)), unreal.MaterialProperty.MP_SUBSURFACE_COLOR)
    g.out(0.35, unreal.MaterialProperty.MP_SPECULAR)
    g.mat.set_editor_property("opacity_mask_clip_value", 0.4)
    return g.done()


def m_water():
    g = Graph("M_LandWater")
    lp = g.mul(g.mask(g.node(E.MaterialExpressionLocalPosition), "rg"), 0.01)
    t = g.node(E.MaterialExpressionTime)
    uv1 = g.add(g.div(lp, 9.0), g.mul(t, 0.012))
    uv2 = g.add(g.div(lp, 23.0), g.mul(t, -0.007))
    nt = load(f"{TEX}/leafy_grass_nor_gl")
    n1 = g.node(E.MaterialExpressionTextureSample, texture=nt, sampler_type=ST.SAMPLERTYPE_NORMAL); g.link(uv1, n1, "UVs")
    n2 = g.node(E.MaterialExpressionTextureSample, texture=nt, sampler_type=ST.SAMPLERTYPE_NORMAL); g.link(uv2, n2, "UVs")
    nn = g.lerp((0.0, 0.0, 1.0), g.add(g.mask(n1, "rgb"), g.mask(n2, "rgb")), 0.08)
    wt = g.vector("Tint", (0.025, 0.035, 0.035))
    g.out(wt, unreal.MaterialProperty.MP_BASE_COLOR)
    g.glow(g.mul(wt, 4.0))
    g.out(0.05, unreal.MaterialProperty.MP_ROUGHNESS)
    g.out(0.5, unreal.MaterialProperty.MP_SPECULAR)
    g.out(nn, unreal.MaterialProperty.MP_NORMAL)
    return g.done(ism=False)


TERRAIN_SETS = {"G": "leafy_grass", "S": "sparse_grass", "D": "dry_ground_01", "P": "farm_soil", "R": "gravel_road", "B": "rocky_gravel", "W": "grass_path_2"}

TERRAIN_HLSL = r"""
struct LandFn {
  float h(float2 p) { return frac(sin(dot(p, float2(127.1, 311.7))) * 43758.5453); }
  float vn(float2 p) { float2 i = floor(p); float2 f = frac(p); float2 u = f * f * (3.0 - 2.0 * f);
    return lerp(lerp(h(i), h(i + float2(1, 0)), u.x), lerp(h(i + float2(0, 1)), h(i + float2(1, 1)), u.x), u.y); }
  float fbm(float2 p) { return 0.5 * vn(p) + 0.25 * vn(p * 2.03 + 7.1) + 0.125 * vn(p * 4.11 + 3.3) + 0.0625 * vn(p * 8.3 + 1.7); }
};
LandFn L;
float2 m = P.xy * 0.01;
// ---- field map (1 m / texel, nearest), boundaries dithered by noise
float2 j = (float2(L.vn(m * 0.12), L.vn(m * 0.12 + 17.3)) - 0.5) * 4.0 + (float2(L.vn(m * 1.7), L.vn(m * 1.7 + 5.1)) - 0.5) * 0.9;
float2 fuv = (m + j - float2(FMX0, FMY0)) / FMSIZE;
float4 fm = Texture2DSampleLevel(FM, FMSampler, fuv, 0);
float type = floor(fm.r * 255.0 / 32.0 + 0.01);
float var = fm.g; float dir = fm.b * 3.14159265; float edge = fm.a * 25.5;
if (any(fuv < 0.0) || any(fuv > 1.0)) {                          // beyond the map: large pseudo fields
  float2 c = floor((m + j * 6.0) / float2(230.0, 260.0));
  float r = L.h(c); type = (r < 0.28) ? 1.0 : (r < 0.5) ? 2.0 : (r < 0.64) ? 3.0 : (r < 0.76) ? 4.0 : (r < 0.93) ? 5.0 : 7.0;
  var = L.h(c + 3.7); dir = (L.h(c + 9.1) < 0.5) ? 0.0 : 1.5708; edge = 25.0;
}
// ---- texture sets (metres)
float3 gD = Texture2DSample(GD, GDSampler, m / 2.2).rgb;  float3 gA = Texture2DSample(GA, GASampler, m / 2.2).rgb;  float2 gN = Texture2DSample(GN, GNSampler, m / 2.2).rg * 2 - 1;
float3 sD = Texture2DSample(SD, SDSampler, m / 2.0).rgb;  float3 sA = Texture2DSample(SA, SASampler, m / 2.0).rgb;  float2 sN = Texture2DSample(SN, SNSampler, m / 2.0).rg * 2 - 1;
float3 dD = Texture2DSample(DD, DDSampler, m / 2.6).rgb;  float3 dA = Texture2DSample(DA, DASampler, m / 2.6).rgb;  float2 dN = Texture2DSample(DN, DNSampler, m / 2.6).rg * 2 - 1;
float3 pD = Texture2DSample(PD, PDSampler, m / 2.4).rgb;  float3 pA = Texture2DSample(PA, PASampler, m / 2.4).rgb;  float2 pN = Texture2DSample(PN, PNSampler, m / 2.4).rg * 2 - 1;
float3 rD = Texture2DSample(RD, RDSampler, m / 3.0).rgb;  float3 rA = Texture2DSample(RA, RASampler, m / 3.0).rgb;  float2 rN = Texture2DSample(RN, RNSampler, m / 3.0).rg * 2 - 1;
float3 bD = Texture2DSample(BD, BDSampler, m / 1.3).rgb;  float3 bA = Texture2DSample(BA, BASampler, m / 1.3).rgb;  float2 bN = Texture2DSample(BN, BNSampler, m / 1.3).rg * 2 - 1;
float3 wD = Texture2DSample(WD, WDSampler, m / 2.5).rgb;  float3 wA = Texture2DSample(WA, WASampler, m / 2.5).rgb;  float2 wN = Texture2DSample(WN, WNSampler, m / 2.5).rg * 2 - 1;
float lumG = dot(gD, float3(0.3, 0.59, 0.11)); float lumD = dot(dD, float3(0.3, 0.59, 0.11));
// ---- rows / furrows along the field direction, faded with distance
float2 ax = float2(cos(dir), sin(dir)); float2 pr = float2(-ax.y, ax.x);
float across = dot(m, pr);
float fade = saturate(1.0 - Depth / 25000.0);
float3 col; float rough; float2 nxy;
if (type < 0.5)      { col = lerp(gD * float3(0.62, 0.92, 0.50), sD * 1.6, 0.35); rough = sA.g; nxy = sN; }
else if (type < 1.5) { col = gD * lerp(float3(0.50, 0.85, 0.42), float3(0.72, 0.95, 0.50), var); rough = gA.g; nxy = gN; }
else if (type < 2.5) { float row = sin(across * 6.2832 / 0.18);
                       col = lumG * float3(1.62, 1.28, 0.62) * (0.85 + 0.3 * var) * (1.0 + 0.10 * row * fade) + 0.04 * L.vn(m * 3.0);
                       rough = 0.85; nxy = gN * 0.7 + pr * cos(across * 6.2832 / 0.18) * 0.25 * fade; }
else if (type < 3.5) { float row = sin(across * 6.2832 / 0.2);
                       col = lerp(dD, lumD * float3(1.45, 1.25, 0.82), 0.65) * (0.9 + 0.2 * var) * (1.0 + 0.08 * row * fade);
                       rough = dA.g; nxy = dN + pr * cos(across * 6.2832 / 0.2) * 0.2 * fade; }
else if (type < 4.5) { float row = sin(across * 6.2832 / 0.42);
                       col = pD * (0.82 + 0.25 * var) * (1.0 + 0.14 * row * fade); rough = pA.g; nxy = pN + pr * cos(across * 6.2832 / 0.42) * 0.55 * fade; }
else if (type < 5.5) { float row = sin(across * 6.2832 / 0.75); col = gD * float3(0.62, 1.0, 0.45) * (0.9 + 0.2 * var) * (1.0 + 0.18 * row * fade); rough = gA.g; nxy = gN + pr * cos(across * 6.2832 / 0.75) * 0.3 * fade; }
else if (type < 6.5) { col = rD * float3(1.0, 0.96, 0.9); rough = 0.88; nxy = rN; }
else                 { col = pD * 0.45 + gD * 0.25; rough = 0.9; nxy = pN * 0.5; }
// field margins: worn grass along the boundaries
float marg = (type > 0.5 && type < 5.5) ? saturate((1.4 - edge) / 1.4) : 0.0;
col = lerp(col, wD, marg); rough = lerp(rough, wA.g, marg); nxy = lerp(nxy, wN, marg);
// railway: verge grass, trodden cess, damp ditch, ballast (vertex colour of the near terrain)
col = lerp(col, lerp(gD * float3(0.66, 0.9, 0.52), sD * 1.5, 0.4 + 0.3 * L.vn(m * 0.7)), VC.a * 0.8); nxy = lerp(nxy, sN, VC.a * 0.8);
col = lerp(col, lerp(rD, wD, 0.4) * 0.92, VC.g); rough = lerp(rough, 0.9, VC.g); nxy = lerp(nxy, rN, VC.g);   // (gravel_road's ARM roughness is 0: not used)
col = lerp(col, col * float3(0.62, 0.72, 0.52), VC.b * 0.6); rough = lerp(rough, 0.75, VC.b * 0.5);
col = lerp(col, bD * float3(0.86, 0.82, 0.76), VC.r); rough = lerp(rough, bA.g, VC.r); nxy = lerp(nxy, bN * 1.3, VC.r);
// macro variation (breaks the tiling at a distance)
float mv = L.fbm(m / 70.0);
col *= 0.82 + 0.36 * mv;
col = lerp(col, col * float3(1.06, 1.0, 0.9), saturate(L.vn(m / 300.0 + 2.2) * 1.4 - 0.4));
Rough = saturate(rough);
float3 nw = normalize(N + float3(nxy.x, -nxy.y, 0.0) * NSTR);
Nrm = nw;
return saturate(col);
"""


def m_terrain(fieldmap):
    g = Graph("M_LandTerrain")
    g.mat.set_editor_property("tangent_space_normal", False)
    c = g.node(E.MaterialExpressionCustom)
    ins = []
    def inp(name, src):
        ci = unreal.CustomInput(); ci.set_editor_property("input_name", name); ins.append((ci, src))
    inp("P", g.node(E.MaterialExpressionLocalPosition))
    vcn = g.node(E.MaterialExpressionVertexColor)
    inp("VC", g.op(E.MaterialExpressionAppendVector, ("A", "B"), (vcn, ""), (vcn, "A")))
    inp("N", g.node(E.MaterialExpressionVertexNormalWS))
    inp("Depth", g.node(E.MaterialExpressionPixelDepth))
    fmn = g.node(E.MaterialExpressionTextureObjectParameter, parameter_name="FieldMap", texture=fieldmap, sampler_type=ST.SAMPLERTYPE_LINEAR_COLOR)
    inp("FM", fmn)
    for k, tid in TERRAIN_SETS.items():
        for suf, mp, st in (("D", "diff", ST.SAMPLERTYPE_COLOR), ("A", "arm", ST.SAMPLERTYPE_MASKS), ("N", "nor_gl", ST.SAMPLERTYPE_NORMAL)):
            t = load(f"{TEX}/{tid}_{mp}")
            tn = g.node(E.MaterialExpressionTextureObjectParameter, parameter_name=f"{k}{suf}", texture=t, sampler_type=st)
            inp(f"{k}{suf}", tn)
    import json
    fm = json.load(open(WORK + "/plan/plan.json"))["meta"]["fieldmap"]
    code = (TERRAIN_HLSL.replace("FMX0", f"{fm['x0']:.1f}").replace("FMY0", f"{fm['y0']:.1f}").replace("FMSIZE", f"{fm['size']:.1f}")
            .replace("NSTR", "0.65"))
    c.set_editor_property("code", code)
    c.set_editor_property("output_type", unreal.CustomMaterialOutputType.CMOT_FLOAT3)
    c.set_editor_property("description", "LandTerrain")
    outs = []
    for nm, ty in (("Rough", unreal.CustomMaterialOutputType.CMOT_FLOAT1), ("Nrm", unreal.CustomMaterialOutputType.CMOT_FLOAT3)):
        co = unreal.CustomOutput(); co.set_editor_property("output_name", nm); co.set_editor_property("output_type", ty); outs.append(co)
    c.set_editor_property("additional_outputs", outs)
    c.set_editor_property("inputs", [ci for ci, _ in ins])
    for ci, src in ins:
        g.link(src, c, ci.get_editor_property("input_name"))
    tb = g.albedo((c, ""))
    g.out(tb, unreal.MaterialProperty.MP_BASE_COLOR)
    g.glow(tb)
    g.out((c, "Rough"), unreal.MaterialProperty.MP_ROUGHNESS)
    g.out((c, "Nrm"), unreal.MaterialProperty.MP_NORMAL)
    g.out(0.35, unreal.MaterialProperty.MP_SPECULAR)
    return g.done(ism=False)


# --------------------------------------------------------------------------------------------------- the slot materials
def tex(tid, mp):
    return load(f"{TEX}/{tid}_{mp}")


def texset(tid):
    return dict(BaseTex=tex(tid, "diff"), NormalTex=tex(tid, "nor_gl"), ARMTex=tex(tid, "arm"))


SLOTS = {
    # slot name: (texture set or None, scalars, tint)
    "L_Siding_Red":   ("distressed_painted_planks", dict(Tile=2.4, Desat=1.0, Bright=1.5), (0.42, 0.10, 0.07)),
    "L_Siding_White": ("distressed_painted_planks", dict(Tile=2.4, Desat=1.0, Bright=1.6), (0.78, 0.76, 0.70)),
    "L_Siding_Grey":  ("rough_wood", dict(Tile=2.0, Desat=0.6, Bright=1.1), (0.62, 0.58, 0.52)),
    "L_Siding_Ochre": ("distressed_painted_planks", dict(Tile=2.4, Desat=1.0, Bright=1.6), (0.66, 0.50, 0.24)),
    "L_Roof_Slate":   ("roof_slates_02", dict(Tile=2.5), (0.85, 0.85, 0.85)),
    "L_Roof_Iron":    ("rusty_corrugated_iron", dict(Tile=2.5, TexMetal=1.0), (0.9, 0.85, 0.8)),
    "L_Brick":        ("large_red_bricks", dict(Tile=2.0), (1.0, 1.0, 1.0)),
    "L_Concrete":     ("concrete_floor_worn_001", dict(Tile=3.0), (0.95, 0.93, 0.9)),
    "L_Metal_Rust":   ("rusty_painted_metal", dict(Tile=2.0, TexMetal=1.0), (1.0, 1.0, 1.0)),
    "L_Metal_Dark":   ("rusty_painted_metal", dict(Tile=2.0, Desat=0.7, Bright=0.35, TexMetal=1.0), (0.6, 0.55, 0.5)),
    "L_Rail":         ("rusty_painted_metal", dict(Tile=1.0, Desat=1.0, Bright=0.8), (0.42, 0.26, 0.16)),
    "L_Wood":         ("rough_wood", dict(Tile=1.5), (1.0, 1.0, 1.0)),
    "L_Wood_Dark":    ("rough_wood", dict(Tile=1.5, Desat=0.5, Bright=0.55), (0.6, 0.5, 0.42)),
    "L_Sleeper":      ("rough_wood", dict(Tile=1.2, Desat=0.6, Bright=0.5), (0.55, 0.47, 0.40)),
    "L_Platform":     ("rough_wood", dict(Tile=2.0, Desat=0.5, Bright=0.8), (0.75, 0.70, 0.62)),
    "L_Road":         ("gravel_road", dict(Tile=3.0, RoughMin=0.85), (1.0, 0.97, 0.92)),     # its ARM map has roughness 0
    "L_Straw":        ("rough_wood", dict(Tile=0.35, Desat=1.0, Bright=1.9), (0.85, 0.68, 0.36)),
    "L_Trim":         (None, dict(Rough=0.55), (0.80, 0.79, 0.75)),
    "L_Sign":         (None, dict(Rough=0.6), (0.82, 0.81, 0.78)),
    "L_Window":       (None, dict(Rough=0.06, Specular=0.6), (0.015, 0.017, 0.02)),
    "L_Insulator":    (None, dict(Rough=0.12, Specular=0.6), (0.20, 0.42, 0.38)),
    "L_Wire":         (None, dict(Rough=0.45, Metal=0.7), (0.20, 0.14, 0.10)),
    "L_RailTop":      (None, dict(Rough=0.22, Metal=1.0), (0.62, 0.60, 0.58)),
}


def slot_materials(pbr, water, terrain):
    out = {"L_Water": water, "L_Terrain": terrain}
    for slot, (tid, sc, tint) in SLOTS.items():
        sc = dict(sc)
        if tid is None:
            sc["UseTex"] = 0.0
            out[slot] = instance("MI_" + slot, pbr, sc, dict(Tint=tint))
        else:
            out[slot] = instance("MI_" + slot, pbr, sc, dict(Tint=tint), texset(tid))
    return out


def veg_materials(foliage, pbr, veg_manifest, dl):
    """one instance per glTF material of the downloaded models (leaves / grass masked foliage, bark / trunks PBR)"""
    import json, glob
    out = {}
    for name, v in veg_manifest.items():
        aid = v["asset"]
        g = json.load(open(f"{dl}/{aid}/{aid}.gltf"))
        imgs = [os.path.splitext(os.path.basename(i["uri"]))[0] for i in g["images"]]
        texs = [t["source"] for t in g["textures"]]
        for m in g["materials"]:
            mn = m["name"]
            if mn in out:
                continue
            def img(idx):
                return imgs[texs[idx]] if idx is not None else None
            pb = m.get("pbrMetallicRoughness", {})
            d = img(pb.get("baseColorTexture", {}).get("index"))
            r = img(pb.get("metallicRoughnessTexture", {}).get("index"))
            n = img(m.get("normalTexture", {}).get("index"))
            # cut-out mask: <asset>_leaves_alpha / <asset>_Alpha
            alpha = None
            token = mn.replace(aid, "").strip("_").lower()          # "leaves", "twig", "" (single-material grass), ...
            cands = [os.path.splitext(os.path.basename(c))[0] for c in glob.glob(f"{dl}/{aid}/textures/*lpha*")]
            for b in cands:
                rest = b.lower().replace(aid.lower(), "").strip("_")   # e.g. "leaves_alpha_1k", "alpha_2k", "twig_alpha_1k"
                if token and rest.startswith(token + "_alpha"):
                    alpha = b
                elif not token and m.get("alphaMode") in ("BLEND", "MASK") and rest.startswith("alpha"):
                    alpha = b
            tx = dict(BaseTex=load(f"{TEX}/Veg/{d}"), NormalTex=load(f"{TEX}/Veg/{n}"), ARMTex=load(f"{TEX}/Veg/{r}"))
            if alpha:
                tx["AlphaTex"] = load(f"{TEX}/Veg/{alpha}")
                out[mn] = instance("MI_" + mn, foliage, dict(SSS=0.55), dict(Tint=(1.0, 1.0, 1.0)), tx)
            else:
                out[mn] = instance("MI_" + mn, pbr, dict(Tile=1.0), dict(Tint=(1.0, 1.0, 1.0)), tx)
            log("veg material", mn, "alpha" if alpha else "opaque", alpha or "")
    return out

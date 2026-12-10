"""Import the built instruments, bows and the cello endpin into the MetaHuman project, build their materials and a close-up
studio (hidden editor run; round 2):

    powershell -File tools/unreal/metahuman/mh.ps1 ../../musician/instruments/ue_instruments.py -NoGpu -Set "MI_KINDS=cello,violin,viola"
    powershell -File tools/unreal/metahuman/mh_render.ps1 -Map /Game/Musician/Maps/MI_InstrumentStudio -Queue T:/unreal/musician/instrument/render_queue.txt -Res 1600x1200 -Shaders

* static meshes /Game/Musician/Instruments/SM_<Kind>, SM_<Kind>Bow, SM_CelloEndpin from T:/unreal/musician/instrument/<kind>[_bow]/*.fbx
  (FBX -Z forward / Y up: Unreal local u = 100 * diag(1, -1, 1) * b for a Blender-frame vertex b; normals imported);
* textures /Game/Musician/Instruments/Textures (make_textures.py): bridge maple per kind, ebony, silk, string winding, noise, pernambuco;
* materials /Game/Musician/Instruments/Materials:
    M_MI_PBRTex       textured clear-coat surface (bridge maple: no coat; ebony: polished) -> MI_MI_Bridge_<Kind>, MI_MI_Ebony, ...
    M_MI_String       metal string: winding normal (flat-wound helix), rosin dusting near the bow, and the VIBRATION / PRESS world position
                      offset (docs/MUSICIAN.md "String vibration"): one instance per string slot, MI_MI_String_<Kind>_<Name>, with UNut,
                      UBridge (the slot's UV u at the nut / bridge), VibDir, PressDir (static mesh local); the animated parameters VibAmp (m),
                      StopF (0 open, else the stop as a share of nut -> bridge), PressDepth (m), Phase are set per frame (MIDs or tracks)
    M_MI_Silk         the silk wraps (weave texture, tinted)
    M_MI_BowHair      bow hair strands (pale, per-strand variation) with the optional DEFLECTION offset: HairContactU (0..1 frog -> tip),
                      HairDeflect (m, towards the stick), HairDir (static mesh local)
    M_MI_Basic*       metals, brass, gut, rubber, pearl, leather, bone, pegbox
  the bodies keep the main build's look (/Game/DT/Players/<player>/MI_<player>_instrument_0: M_Instrument clear coat over the Meshy textures);
* checks: imported bounds against the Blender bounds -> T:/unreal/musician/instrument/ue_import.json (with the string parameters per slot);
* stage /Game/Musician/Maps/MI_InstrumentStudio: the three instruments upright, the endpin attached to the cello (MI_ENDPIN_M, default 0.20 m),
  the bows, close-up cameras (85-100 mm), one-frame sequences /Game/Musician/Seq/SEQ_Inst_<shot>, a path-traced render queue.
Touches only /Game/Musician/Instruments, /Game/Musician/Maps/MI_InstrumentStudio, /Game/Musician/Seq/SEQ_Inst_*, /Game/Musician/Render/Q_INST_*.
"""
import json, math, os, sys, time, traceback
HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.abspath(os.path.join(HERE, "..", "..", ".."))
sys.path.insert(0, os.path.join(REPO, "tools", "musician", "unreal"))
import unreal
from hl_common import EAL, TOOLS, LES, EAS, MEL, V, R, delete, mh_render   # noqa: E402

WORK = "T:/unreal/musician/instrument"
DEST, MATD, TEXD = "/Game/Musician/Instruments", "/Game/Musician/Instruments/Materials", "/Game/Musician/Instruments/Textures"
MAP, SEQD, QDIR = "/Game/Musician/Maps/MI_InstrumentStudio", "/Game/Musician/Seq", "/Game/Musician/Render"
PLAYER = {"cello": "cellist", "violin": "violin_left", "viola": "viola_right"}
KINDS = [k for k in os.environ.get("MI_KINDS", "cello,violin,viola").split(",") if k]
OUTR = os.environ.get("MI_OUT", f"{WORK}/ue_renders_r2")
ENDPIN_M = float(os.environ.get("MI_ENDPIN_M", "0.20"))
T0 = time.time()
os.makedirs(f"{WORK}/logs", exist_ok=True)
E = unreal


class MP:       # outputs, as pins of a MakeMaterialAttributes node (the property enum has no clear-coat entries in Python)
    MP_BASE_COLOR = "BaseColor"; MP_METALLIC = "Metallic"; MP_SPECULAR = "Specular"; MP_ROUGHNESS = "Roughness"; MP_NORMAL = "Normal"
    MP_WORLD_POSITION_OFFSET = "WorldPositionOffset"; MP_CUSTOM_DATA0 = "ClearCoat"; MP_CUSTOM_DATA1 = "ClearCoatRoughness"


def log(*a):
    s = " ".join(str(x) for x in a)
    unreal.log("[INST] " + s)
    with open(f"{WORK}/logs/ue.log", "a", encoding="utf-8") as f:
        f.write(f"[{time.strftime('%m-%d %H:%M:%S')} {time.time() - T0:6.1f}s] {s}\n")


# ------------------------------------------------------------------------------------------------------------- vector math
def vadd(a, b): return [a[i] + b[i] for i in range(3)]
def vsub(a, b): return [a[i] - b[i] for i in range(3)]
def vmul(a, s): return [a[i] * s for i in range(3)]
def vdot(a, b): return sum(a[i] * b[i] for i in range(3))
def vcross(a, b): return [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]]
def vlen(a): return math.sqrt(vdot(a, a))
def vnorm(a): l = vlen(a) or 1.0; return [x / l for x in a]


def mat4(cm):           # column-major 16 -> rows
    return [[cm[c * 4 + r] for c in range(4)] for r in range(4)]


def inv_rigid(M):
    """inverse of [s R | t] (uniform scale s: the Unreal matrices carry the cm -> m factor 0.01)"""
    sc = math.sqrt(sum(M[r][0] ** 2 for r in range(3)))
    Rt = [[M[c][r] / (sc * sc) for c in range(3)] for r in range(3)]
    t = [M[r][3] for r in range(3)]
    ti = [-sum(Rt[r][k] * t[k] for k in range(3)) for r in range(3)]
    return [Rt[0] + [ti[0]], Rt[1] + [ti[1]], Rt[2] + [ti[2]], [0, 0, 0, 1]]


def xp(M, p): return [sum(M[r][k] * p[k] for k in range(3)) + M[r][3] for r in range(3)]
def xv(M, v): return [sum(M[r][k] * v[k] for k in range(3)) for r in range(3)]
def m2u(b): return [100 * b[0], -100 * b[1], 100 * b[2]]           # Blender mesh (m) -> Unreal static mesh local (cm)
def m2u_dir(b): return [b[0], -b[1], b[2]]


# --------------------------------------------------------------------------------------------------------------- import
def import_static_mesh(fbx, dest, name):
    delete(f"{dest}/{name}")
    t = unreal.AssetImportTask()
    t.filename, t.destination_path, t.destination_name = fbx, dest, name
    t.replace_existing = True; t.automated = True; t.save = True
    o = unreal.FbxImportUI()
    o.import_mesh = True; o.import_as_skeletal = False; o.import_animations = False; o.import_materials = False; o.import_textures = False
    o.mesh_type_to_import = unreal.FBXImportType.FBXIT_STATIC_MESH
    sm = o.static_mesh_import_data
    sm.combine_meshes = True; sm.auto_generate_collision = False; sm.generate_lightmap_u_vs = False; sm.remove_degenerates = False
    sm.normal_import_method = unreal.FBXNormalImportMethod.FBXNIM_IMPORT_NORMALS
    try: sm.set_editor_property("build_nanite", False)
    except Exception: pass
    t.options = o
    TOOLS.import_asset_tasks([t])
    a = unreal.load_asset(f"{dest}/{name}")
    if a is None: raise RuntimeError("static mesh import failed " + fbx)
    return a


def import_tex(fn, kind="color"):
    name = os.path.splitext(os.path.basename(fn))[0]
    delete(f"{TEXD}/{name}")
    t = unreal.AssetImportTask()
    t.filename, t.destination_path, t.destination_name = fn, TEXD, name
    t.replace_existing = True; t.automated = True; t.save = True
    TOOLS.import_asset_tasks([t])
    a = unreal.load_asset(f"{TEXD}/{name}")
    if kind == "normal":
        a.set_editor_property("compression_settings", unreal.TextureCompressionSettings.TC_NORMALMAP); a.set_editor_property("srgb", False)
    elif kind == "linear":
        a.set_editor_property("compression_settings", unreal.TextureCompressionSettings.TC_MASKS); a.set_editor_property("srgb", False)
    EAL.save_asset(f"{TEXD}/{name}", only_if_is_dirty=False)
    return a


# ------------------------------------------------------------------------------------------------------- material graphs
class G:
    """minimal material graph builder (values: expressions, (expression, output), numbers, 3-tuples)"""
    def __init__(self, name, shading=None, two_sided=False):
        delete(f"{MATD}/{name}")
        self.m = TOOLS.create_asset(name, MATD, unreal.Material, unreal.MaterialFactoryNew())
        if shading is not None: self.m.set_editor_property("shading_model", shading)
        self.m.set_editor_property("two_sided", two_sided)
        self.m.set_editor_property("use_material_attributes", True)
        self.name, self.n = name, 0
        self.attrs = MEL.create_material_expression(self.m, E.MaterialExpressionMakeMaterialAttributes, 0, 0)
        if not MEL.connect_material_property(self.attrs, "", unreal.MaterialProperty.MP_MATERIAL_ATTRIBUTES):
            log(f"!! {name}: material attributes not connected")

    def node(self, cls, **props):
        e = MEL.create_material_expression(self.m, cls, -300 - 240 * (self.n % 7), 120 * (self.n // 7)); self.n += 1
        for k, v in props.items(): e.set_editor_property(k, v)
        return e

    def v(self, x):
        if isinstance(x, (int, float)): return self.node(E.MaterialExpressionConstant, r=float(x)), ""
        if isinstance(x, tuple) and len(x) == 3 and all(isinstance(c, (int, float)) for c in x):
            return self.node(E.MaterialExpressionConstant3Vector, constant=unreal.LinearColor(x[0], x[1], x[2], 1.0)), ""
        if isinstance(x, tuple): return x
        return x, ""

    def link(self, src, dst, pin):
        e, o = self.v(src)
        for p in (pin if isinstance(pin, (list, tuple)) else [pin]):
            if MEL.connect_material_expressions(e, o, dst, p): return
        log(f"!! {self.name}: no pin {pin} on {dst.get_class().get_name()}")

    def op(self, cls, pins, *args, **props):
        n = self.node(cls, **props)
        for p, a in zip(pins, args):
            if a is not None: self.link(a, n, p)
        return n

    def mul(self, a, b): return self.op(E.MaterialExpressionMultiply, ("A", "B"), a, b)
    def add(self, a, b): return self.op(E.MaterialExpressionAdd, ("A", "B"), a, b)
    def sub(self, a, b): return self.op(E.MaterialExpressionSubtract, ("A", "B"), a, b)
    def div(self, a, b): return self.op(E.MaterialExpressionDivide, ("A", "B"), a, b)
    def mn(self, a, b): return self.op(E.MaterialExpressionMin, ("A", "B"), a, b)
    def mx(self, a, b): return self.op(E.MaterialExpressionMax, ("A", "B"), a, b)
    def lerp(self, a, b, t): return self.op(E.MaterialExpressionLinearInterpolate, ("A", "B", "Alpha"), a, b, t)
    def sat(self, a): return self.op(E.MaterialExpressionSaturate, ("",), a)
    def sin1(self, a): return self.op(E.MaterialExpressionSine, ("",), a, period=1.0)
    def append(self, a, b): return self.op(E.MaterialExpressionAppendVector, ("A", "B"), a, b)
    def mask(self, a, ch): return self.op(E.MaterialExpressionComponentMask, ("",), a, r="r" in ch, g="g" in ch, b="b" in ch, a="a" in ch)
    def scalar(self, name, d): return self.node(E.MaterialExpressionScalarParameter, parameter_name=name, default_value=float(d))
    def vector(self, name, d): return self.node(E.MaterialExpressionVectorParameter, parameter_name=name, default_value=unreal.LinearColor(d[0], d[1], d[2], 1.0))
    def uv(self): return self.node(E.MaterialExpressionTextureCoordinate)
    def time(self): return self.node(E.MaterialExpressionTime)

    def tex(self, name, tex, sampler, uv=None):
        t = self.node(E.MaterialExpressionTextureSampleParameter2D, parameter_name=name, texture=tex, sampler_type=sampler)
        if uv is not None: self.link(uv, t, ["UVs", "Coordinates"])
        return t

    def local_to_world(self, vec):
        return self.op(E.MaterialExpressionTransform, ("",), vec, transform_source_type=unreal.MaterialVectorCoordTransformSource.TRANSFORMSOURCE_LOCAL,
                       transform_type=unreal.MaterialVectorCoordTransform.TRANSFORM_WORLD)

    def out(self, src, pin):
        self.link(src, self.attrs, pin)

    def done(self):
        MEL.layout_material_expressions(self.m); MEL.recompile_material(self.m)
        EAL.save_asset(self.m.get_path_name(), only_if_is_dirty=False)
        return self.m


ST = unreal.MaterialSamplerType


def m_basic(name, rgb, rough, metal=0.0, coat=0.0, spec=0.5):
    g = G(name, unreal.MaterialShadingModel.MSM_CLEAR_COAT if coat else None)
    g.out(tuple(rgb), MP.MP_BASE_COLOR); g.out(rough, MP.MP_ROUGHNESS); g.out(metal, MP.MP_METALLIC); g.out(spec, MP.MP_SPECULAR)
    if coat: g.out(coat, MP.MP_CUSTOM_DATA0); g.out(0.08, MP.MP_CUSTOM_DATA1)
    return g.done()


def m_pbrtex(TX):
    """textured surface: BaseTex * Tint, RoughTex.r * RoughMul + RoughAdd, NormalTex; UV = TexCoord * (UVScaleU, UVScaleV); clear coat"""
    g = G("M_MI_PBRTex", unreal.MaterialShadingModel.MSM_CLEAR_COAT)
    uv = g.mul(g.uv(), g.append(g.scalar("UVScaleU", 1.0), g.scalar("UVScaleV", 1.0)))
    b = g.tex("BaseTex", TX["T_Ebony_D"], ST.SAMPLERTYPE_COLOR, uv)
    r = g.tex("RoughTex", TX["T_Ebony_R"], ST.SAMPLERTYPE_MASKS, uv)
    n = g.tex("NormalTex", TX["T_Ebony_N"], ST.SAMPLERTYPE_NORMAL, uv)
    g.out(g.mul((b, "RGB"), g.vector("Tint", (1, 1, 1))), MP.MP_BASE_COLOR)
    g.out(g.sat(g.add(g.mul((r, "R"), g.scalar("RoughMul", 1.0)), g.scalar("RoughAdd", 0.0))), MP.MP_ROUGHNESS)
    g.out(g.scalar("Metallic", 0.0), MP.MP_METALLIC)
    nz = g.lerp((0.0, 0.0, 1.0), (n, "RGB"), g.scalar("NormalStrength", 1.0))
    g.out(nz, MP.MP_NORMAL)
    g.out(g.scalar("ClearCoat", 0.0), MP.MP_CUSTOM_DATA0); g.out(g.scalar("CoatRough", 0.12), MP.MP_CUSTOM_DATA1)
    return g.done()


MPC_PATH = f"{MATD}/MPC_MI_Strings"


def make_mpc():
    """MPC_MI_Strings.StringPhase: a phase clock for the strings, keyed by the sequences (Sequencer evaluates it at every temporal
    sub-sample of a Movie Render Queue frame, the material Time does not advance there)"""
    delete(MPC_PATH)
    mpc = TOOLS.create_asset("MPC_MI_Strings", MATD, unreal.MaterialParameterCollection, unreal.MaterialParameterCollectionFactoryNew())
    sp = unreal.CollectionScalarParameter(); sp.set_editor_property("parameter_name", "StringPhase"); sp.set_editor_property("default_value", 0.0)
    mpc.set_editor_property("scalar_parameters", [sp])
    EAL.save_asset(MPC_PATH, only_if_is_dirty=False)
    return mpc


def m_string(TX):
    g = G("M_MI_String")
    uv = g.uv(); u = g.mask(uv, "r"); v = g.mask(uv, "g")
    # winding: a flat-wound helix (one band per 1/WindPerU of u, shifted by WindHelix per turn round the string)
    wu = g.add(g.mul(u, g.scalar("WindPerU", 40.0)), g.mul(v, g.scalar("WindHelix", 1.0)))
    n = g.tex("WindTex", TX["T_StringWound_N"], ST.SAMPLERTYPE_NORMAL, g.append(wu, v))
    nn = g.lerp((0.0, 0.0, 1.0), (n, "RGB"), g.scalar("Wound", 1.0))
    # rosin: white dusting between URosin0 and URosin1 (where the bow plays), broken up by noise
    r0, r1 = g.scalar("URosin0", 0.0), g.scalar("URosin1", 0.0)
    rw = g.sat(g.mul(g.sub(u, r0), g.sub(r1, u)))
    nz = g.tex("NoiseTex", TX["T_Noise"], ST.SAMPLERTYPE_MASKS, g.append(g.mul(u, 0.35), g.mul(v, 2.0)))
    ra = g.mul(g.mul(g.sat(g.mul(rw, 40.0)), g.scalar("Rosin", 0.0)), g.sat(g.add(g.mul((nz, "R"), 1.6), -0.25)))
    col = g.lerp(g.vector("Color", (0.66, 0.66, 0.68)), (0.78, 0.75, 0.68), ra)
    g.out(col, MP.MP_BASE_COLOR)
    g.out(g.lerp(g.scalar("Roughness", 0.30), 0.85, ra), MP.MP_ROUGHNESS)
    g.out(g.lerp(1.0, 0.0, ra), MP.MP_METALLIC)
    g.out(nn, MP.MP_NORMAL)
    # vibration and press (world position offset), string-local parameters in metres / static mesh local directions
    sN, sB, sf = g.scalar("UNut", 0.0), g.scalar("UBridge", 1.0), g.scalar("StopF", 0.0)
    sS = g.add(sN, g.mul(g.sub(sB, sN), sf))
    tv = g.div(g.sub(u, sS), g.mx(g.sub(sB, sS), 0.01))
    env = g.sat(g.mul(g.mul(tv, g.sub(1.0, tv)), 4.0))                      # 4 t (1 - t) on [stop, bridge], 0 elsewhere
    clock = g.node(E.MaterialExpressionCollectionParameter, collection=unreal.load_asset(MPC_PATH), parameter_name="StringPhase")
    osc = g.sin1(g.add(g.add(g.mul(g.time(), g.scalar("VisFreq", 0.0)), g.scalar("Phase", 0.0)), clock))
    vib = g.mul(g.mul(g.vector("VibDir", (1, 0, 0)), g.mul(g.scalar("VibAmp", 0.0), 100.0)), g.mul(env, osc))
    up = g.sat(g.div(g.sub(u, sN), g.mx(g.sub(sS, sN), 0.01)))
    dn = g.sat(g.div(g.sub(sB, u), g.mx(g.sub(sB, sS), 0.01)))
    inside = g.sat(g.mul(g.sub(u, sN), 1000.0))
    shape = g.mul(g.mn(up, dn), inside)
    press = g.mul(g.vector("PressDir", (0, 0, -1)), g.mul(g.mul(g.scalar("PressDepth", 0.0), 100.0), shape))
    g.out(g.local_to_world(g.add((vib, ""), (press, ""))), MP.MP_WORLD_POSITION_OFFSET)
    return g.done()


def m_silk(TX):
    g = G("M_MI_Silk")
    uv = g.uv()
    d = g.tex("SilkTex", TX["T_Silk_D"], ST.SAMPLERTYPE_COLOR, uv)
    n = g.tex("SilkN", TX["T_Silk_N"], ST.SAMPLERTYPE_NORMAL, uv)
    g.out(g.mul((d, "RGB"), g.vector("Color", (0.5, 0.1, 0.5))), MP.MP_BASE_COLOR)
    g.out(0.72, MP.MP_ROUGHNESS); g.out((n, "RGB"), MP.MP_NORMAL)
    return g.done()


def m_hair(TX):
    g = G("M_MI_BowHair")
    uv = g.uv(); u = g.mask(uv, "r"); v = g.mask(uv, "g")
    nz = g.tex("NoiseTex", TX["T_Noise"], ST.SAMPLERTYPE_MASKS, g.append(g.mul(v, 23.7), g.mul(u, 0.7)))
    var = g.add(0.86, g.mul((nz, "R"), 0.28))
    g.out(g.mul(g.vector("Color", (0.80, 0.76, 0.66)), var), MP.MP_BASE_COLOR)
    g.out(g.scalar("Roughness", 0.42), MP.MP_ROUGHNESS); g.out(0.45, MP.MP_SPECULAR)
    c = g.mx(g.mn(g.scalar("HairContactU", 0.5), 0.98), 0.02)
    tri = g.mn(g.sat(g.div(u, c)), g.sat(g.div(g.sub(1.0, u), g.sub(1.0, c))))
    off = g.mul(g.vector("HairDir", (0, 0, 1)), g.mul(g.mul(g.scalar("HairDeflect", 0.0), 100.0), tri))
    g.out(g.local_to_world(off), MP.MP_WORLD_POSITION_OFFSET)
    return g.done()


def m_body(TX):
    """the instrument body: the main build's M_Instrument look (Meshy albedo / normal / ORM under a clear coat) plus rosin dust on the
    top under the strings between the bridge and the board end, and worn varnish where the hands / chin touch. Masks in the
    Blender mesh frame (metres) from the static mesh's local position: RosinBox (x half-width, y0, y1), RosinZMin; WearA / WearB
    (x, y, radius) with WearZMin (top side only)."""
    g = G("M_MI_Body", unreal.MaterialShadingModel.MSM_CLEAR_COAT)
    uv = g.uv()
    alb = g.tex("Albedo", TX["T_Ebony_D"], ST.SAMPLERTYPE_COLOR, uv)
    nrm = g.tex("Normal", TX["T_Ebony_N"], ST.SAMPLERTYPE_NORMAL, uv)
    orm = g.tex("ORM", TX["T_Ebony_R"], ST.SAMPLERTYPE_MASKS, uv)
    lp = g.node(E.MaterialExpressionLocalPosition)
    bx = g.mul(g.mask(lp, "r"), 0.01); by = g.mul(g.mask(lp, "g"), -0.01); bz = g.mul(g.mask(lp, "b"), 0.01)
    nz = g.tex("NoiseTex", TX["T_Noise"], ST.SAMPLERTYPE_MASKS, g.append(g.mul(bx, 9.0), g.mul(by, 9.0)))
    nz2 = g.tex("NoiseTex2", TX["T_Noise"], ST.SAMPLERTYPE_MASKS, g.append(g.mul(bx, 90.0), g.mul(by, 14.0)))   # streaky along the strings
    rb = g.vector("RosinBox", (0.03, 0.0, 0.0)); rxh, ry0, ry1 = g.mask(rb, "r"), g.mask(rb, "g"), g.mask(rb, "b")
    fx = g.sat(g.div(g.sub(rxh, g.op(E.MaterialExpressionAbs, ("",), bx)), g.mul(rxh, 0.9)))
    fy = g.sat(g.mul(g.div(g.sub(by, ry0), g.sub(ry1, ry0)), g.div(g.sub(ry1, by), g.sub(ry1, ry0))))
    fy = g.sat(g.mul(fy, 2.5))
    fz = g.sat(g.mul(g.sub(bz, g.scalar("RosinZMin", 9.0)), 400.0))
    rosin = g.mul(g.mul(g.mul(fx, fy), fz), g.mul(g.scalar("Rosin", 0.35), g.sat(g.add(g.mul((nz2, "R"), 0.7), 0.35))))
    def wear(name):
        w = g.vector(name, (9.0, 9.0, 0.01))
        d = g.op(E.MaterialExpressionDistance, ("A", "B"), g.append(bx, by), g.mask(w, "rg"))
        return g.sat(g.sub(1.0, g.div(d, g.mask(w, "b"))))
    wz = g.sat(g.mul(g.sub(bz, g.scalar("WearZMin", 9.0)), 400.0))
    wm = g.mul(g.mul(g.mx(wear("WearA"), wear("WearB")), wz), g.sat(g.add(g.mul((nz, "R"), 1.8), -0.35)))
    wm = g.mul(wm, g.scalar("Wear", 0.8))
    base = g.mul((alb, "RGB"), g.vector("Tint", (1, 1, 1)))
    base = g.lerp(base, g.mul(base, (1.45, 1.30, 1.05)), wm)                       # varnish rubbed thin: lighter, more honey
    base = g.lerp(base, (0.50, 0.44, 0.36), g.mul(rosin, 0.45))
    g.out(base, MP.MP_BASE_COLOR)
    rough = g.mx((orm, "G"), g.scalar("BaseRoughMin", 0.45))
    g.out(g.lerp(rough, 0.7, rosin), MP.MP_ROUGHNESS)
    g.out(g.mul((orm, "B"), g.scalar("MetalAmount", 1.0)), MP.MP_METALLIC)
    g.out(g.lerp(g.scalar("ClearCoat", 1.0), 0.45, rosin), MP.MP_CUSTOM_DATA0)
    g.out(g.lerp(g.scalar("CoatRough", 0.07), 0.35, wm), MP.MP_CUSTOM_DATA1)
    g.out((nrm, "RGB"), MP.MP_NORMAL)
    return g.done()


def body_instance(kind, spec, parent):
    """instance of M_MI_Body with the player's Meshy textures and this instrument's rosin / wear zones (mesh metres)"""
    pl = PLAYER[kind]
    src = unreal.load_asset(f"/Game/DT/Players/{pl}/MI_{pl}_instrument_0")
    tex = {}
    for k in ("Albedo", "Normal", "ORM"):
        try:
            t = MEL.get_material_instance_texture_parameter_value(src, k)
            if t: tex[k] = t
        except Exception: pass
    sc = {}
    for k in ("BaseRoughMin", "MetalAmount", "ClearCoat", "CoatRough"):
        try: sc[k] = MEL.get_material_instance_scalar_parameter_value(src, k)
        except Exception: pass
    BMh = spec["build"]["mesh"]; D = spec["build"]["design"]
    K = spec["strings"][1]["vibrating_length"] / 0.69
    yb, ye, pz = BMh["bridge_y"], BMh["end_y"], BMh["plate_z_bridge"]
    xh = abs(spec["strings"][-1]["bridge"][0]) + 0.012 * K
    heel = BMh.get("heel_y", D["neck"]["heel_y"])
    if kind == "cello":
        wa, wb = (0.085, heel - 0.035, 0.055), (-0.15, yb - 0.21, 0.06)            # upper treble bout (thumb position), lower bass bout (knee)
    else:
        wa, wb = (0.042 * K / 0.475, heel - 0.018 * K / 0.475, 0.030 * K / 0.475), (-0.070 * K / 0.475, 0.035 * K / 0.475, 0.040 * K / 0.475)   # upper treble bout, chin
    vec = {"RosinBox": (xh, yb + 0.006 * K, ye + 0.02 * K), "WearA": wa, "WearB": wb, "Tint": (1, 1, 1)}
    sc.update({"RosinZMin": pz - 0.035 * K, "WearZMin": pz - 0.06 * K, "Rosin": 0.0, "Wear": 0.5})     # rosin haze off until tuned (it read as stains)
    tex["NoiseTex"] = unreal.load_asset(f"{TEXD}/T_Noise"); tex["NoiseTex2"] = tex["NoiseTex"]
    return instance(f"MI_MI_Body_{kind.capitalize()}", parent, sc, vec, tex)


def instance(name, parent, scalars=None, vectors=None, textures=None):
    p = f"{MATD}/{name}"
    delete(p)
    mi = TOOLS.create_asset(name, MATD, unreal.MaterialInstanceConstant, unreal.MaterialInstanceConstantFactoryNew())
    MEL.set_material_instance_parent(mi, parent)
    for k, v in (scalars or {}).items(): MEL.set_material_instance_scalar_parameter_value(mi, k, float(v))
    for k, v in (vectors or {}).items(): MEL.set_material_instance_vector_parameter_value(mi, k, unreal.LinearColor(v[0], v[1], v[2], 1.0))
    for k, v in (textures or {}).items(): MEL.set_material_instance_texture_parameter_value(mi, k, v)
    MEL.update_material_instance(mi)
    EAL.save_asset(p, only_if_is_dirty=False)
    return mi


def hexrgb(h):
    h = h.lstrip("#"); return tuple((int(h[k:k + 2], 16) / 255.0) ** 2.2 for k in (0, 2, 4))


# --------------------------------------------------------------------------------------------- per-string parameters
def path_u(path, k):
    """UV u of path point k (metres along the polyline from its start / 0.01): the tube's UVs start at the peg winding"""
    s = 0.0
    for i in range(k): s += vlen(vsub(path[i + 1], path[i]))
    return s / 0.01


def string_params(spec):
    """per string: UNut, UBridge, rosin zone, VibDir / PressDir in static mesh local (Unreal axes)"""
    M = mat4(spec["mesh_to_if"]); Mi = inv_rigid(M)
    out = {}
    lv = {round(l["level"], 2): l["angle_deg"] for l in spec.get("levels", [])}
    for i, s in enumerate(spec["strings"]):
        ni, bi = s["path_nut_index"], s["path_bridge_index"]
        uN, uB = path_u(s["path"], ni), path_u(s["path"], bi)
        t = vnorm(vsub(s["nut"], s["bridge"]))
        a = math.radians(lv.get(float(i), 0.0))
        b = [math.cos(a), 0.0, -math.sin(a)]                 # the bowing direction of a single string (bow-plane tilt for level i)
        b = vnorm(vsub(b, vmul(t, vdot(b, t))))
        dn = vnorm(vsub([0, 0, -1], vmul(t, vdot([0, 0, -1], t))))
        L = s["vibrating_length"]
        ub = (L - 0.012 * L / 0.69) / 0.01                    # rosin from ~12 mm (cello scale) off the bridge ...
        ur = 0.17 * L / 0.01                                  # ... to 17 % of the length (end of the board)
        out[s["name"]] = {"UNut": uN, "UBridge": uB, "URosin0": uB - ur, "URosin1": uB - 0.008 * L / 0.69 / 0.01,
                          "VibDir": m2u_dir(xv(Mi, b)), "PressDir": m2u_dir(xv(Mi, dn)), "wound": bool(s.get("wound"))}
    return out


STRING_LOOK = {   # colour (linear), roughness, wind pitch per u (u = 10 mm), wound flag
    "cello": {"C": ((0.50, 0.50, 0.52), 0.30, 50), "G": ((0.55, 0.55, 0.57), 0.28, 45), "D": ((0.70, 0.70, 0.72), 0.24, 40), "A": ((0.74, 0.74, 0.76), 0.22, 40)},
    "violin": {"G": ((0.62, 0.60, 0.58), 0.30, 60), "D": ((0.70, 0.70, 0.72), 0.28, 55), "A": ((0.74, 0.74, 0.76), 0.26, 55), "E": ((0.80, 0.80, 0.81), 0.18, 0)},
    "viola": {"C": ((0.52, 0.52, 0.54), 0.30, 55), "G": ((0.62, 0.60, 0.58), 0.30, 55), "D": ((0.70, 0.70, 0.72), 0.27, 50), "A": ((0.74, 0.74, 0.76), 0.24, 50)},
}


def assign(sm, kind, M, spec, bow=False, bowspec=None):
    out = []
    pl = PLAYER[kind]
    SP = string_params(spec) if not bow else {}
    KC = kind.capitalize()
    for i, slot in enumerate(sm.static_materials):
        nm = str(slot.material_slot_name)
        mat = None
        if nm.endswith("_Body"):
            mat = M.get(f"body_{kind}") or unreal.load_asset(f"/Game/DT/Players/{pl}/MI_{pl}_instrument_0")
        elif nm.startswith("M_String_"):
            name = nm[len("M_String_"):]
            p = SP[name]; col, rough, wind = STRING_LOOK[kind][name]
            mat = instance(f"MI_MI_String_{KC}_{name}", M["string"],
                           scalars={"UNut": p["UNut"], "UBridge": p["UBridge"], "URosin0": p["URosin0"], "URosin1": p["URosin1"], "Rosin": 0.55,
                                    "Wound": 1.0 if wind else 0.0, "WindPerU": wind or 40, "WindHelix": 1.0, "Roughness": rough,
                                    "Phase": 0.137 * i},
                           vectors={"Color": col, "VibDir": p["VibDir"], "PressDir": p["PressDir"]})
        elif nm.startswith("M_Silk_"):
            name = nm[len("M_Silk_"):]
            i_ = [t["name"] for t in spec["strings"]].index(name)
            mat = instance(f"MI_MI_Silk_{KC}_{name}", M["silk"], vectors={"Color": hexrgb(spec["build"]["design"]["silk"][i_])})
        elif nm == "M_BridgeMaple":
            mat = M[f"bridge_{kind}"]
        elif nm == "M_BowHair" and bowspec is not None:
            Mi = inv_rigid(mat4(bowspec["mesh_to_bf"]))
            mat = instance(f"MI_MI_BowHair_{KC}", M["hair"], vectors={"HairDir": m2u_dir(vnorm(xv(Mi, [0, 0, 1])))})
        else:
            mat = M.get(nm)
        if mat is not None: sm.set_material(i, mat)
        out.append((nm, mat.get_name() if mat else None))
    EAL.save_asset(sm.get_path_name(), only_if_is_dirty=False)
    return out, SP


def make_materials(TX):
    M = {}
    pbr = m_pbrtex(TX)
    make_mpc()
    M["string"] = m_string(TX); M["silk"] = m_silk(TX); M["hair"] = m_hair(TX); M["body"] = m_body(TX)
    M["M_Ebony"] = instance("MI_MI_Ebony", pbr, {"ClearCoat": 0.12, "CoatRough": 0.25, "RoughMul": 1.15, "RoughAdd": 0.08, "UVScaleU": 1.0, "UVScaleV": 1.0},
                            textures={"BaseTex": TX["T_Ebony_D"], "RoughTex": TX["T_Ebony_R"], "NormalTex": TX["T_Ebony_N"]})
    M["M_BowEbony"] = M["M_Ebony"]
    for k in ("cello", "violin", "viola"):
        KC = k.capitalize()
        if f"T_Bridge_{KC}_D" in TX:
            M[f"bridge_{k}"] = instance(f"MI_MI_Bridge_{KC}", pbr, {"ClearCoat": 0.0, "RoughMul": 1.0, "NormalStrength": 1.0},
                                        textures={"BaseTex": TX[f"T_Bridge_{KC}_D"], "RoughTex": TX[f"T_Bridge_{KC}_R"], "NormalTex": TX[f"T_Bridge_{KC}_N"]})
    M["M_BowStick"] = instance("MI_MI_Pernambuco", pbr, {"ClearCoat": 0.6, "CoatRough": 0.10, "RoughAdd": 0.25, "RoughMul": 0.0, "UVScaleU": 0.1, "UVScaleV": 1.0,
                                                          "NormalStrength": 0.0}, textures={"BaseTex": TX["T_Pernambuco_D"]})
    M["M_PegboxInner"] = m_basic("M_MI_PegboxInner", (0.20, 0.075, 0.03), 0.55)
    M["M_TunerMetal"] = m_basic("M_MI_TunerMetal", (0.62, 0.62, 0.60), 0.20, metal=1.0)
    M["M_BallBrass"] = m_basic("M_MI_BallBrass", (0.75, 0.55, 0.25), 0.32, metal=1.0)
    M["M_Tailgut"] = m_basic("M_MI_Tailgut", (0.26, 0.14, 0.06), 0.42, coat=0.3)
    M["M_EndpinMetal"] = m_basic("M_MI_EndpinMetal", (0.62, 0.62, 0.63), 0.25, metal=1.0)
    M["M_EndpinPoint"] = m_basic("M_MI_EndpinPoint", (0.32, 0.32, 0.33), 0.35, metal=1.0)
    M["M_Rubber"] = m_basic("M_MI_Rubber", (0.022, 0.022, 0.022), 0.75)
    M["M_BowMetal"] = m_basic("M_MI_BowSilver", (0.90, 0.89, 0.87), 0.16, metal=1.0)
    M["M_BowPearl"] = m_basic("M_MI_BowPearl", (0.78, 0.76, 0.74), 0.12, coat=1.0, spec=0.6)
    M["M_BowLeather"] = m_basic("M_MI_BowLeather", (0.10, 0.065, 0.045), 0.72)
    M["M_BowTipPlate"] = m_basic("M_MI_BowBone", (0.80, 0.77, 0.68), 0.32, coat=0.4)
    return M


# ---------------------------------------------------------------------------------------------------------------- stage
def clear_level():
    if EAL.does_asset_exist(MAP):
        LES.load_level(MAP)
        for a in EAS.get_all_level_actors():
            if isinstance(a, (unreal.WorldSettings, unreal.Brush)) or a.get_class().get_name() in (
                    "WorldDataLayers", "WorldPartitionMiniMap", "DefaultPhysicsVolume", "GameplayDebuggerPlayerManager", "AbstractNavData"):
                continue
            try: EAS.destroy_actor(a)
            except Exception: pass
    else:
        LES.new_level(MAP)


def rect(label, loc, target, w, h, lm, temp=5600):
    a = EAS.spawn_actor_from_class(unreal.RectLight, V(*loc), unreal.MathLibrary.find_look_at_rotation(V(*loc), V(*target)))
    a.set_actor_label(label)
    l = a.light_component
    l.set_editor_property("mobility", unreal.ComponentMobility.MOVABLE)
    l.set_editor_property("intensity_units", unreal.LightUnits.LUMENS)
    l.set_intensity(lm); l.set_source_width(w); l.set_source_height(h)
    l.set_editor_property("use_temperature", True); l.set_editor_property("temperature", temp)
    return a


def basic_floor():
    return m_basic("M_MI_Floor", (0.06, 0.06, 0.065), 0.7)


ROT = None


def stage(meshes):
    global ROT
    clear_level()
    sky = EAS.spawn_actor_from_class(unreal.SkyLight, V(0, 0, 300)); sky.set_actor_label("Sky")
    sl = sky.light_component
    sl.set_editor_property("mobility", unreal.ComponentMobility.MOVABLE)
    sl.set_editor_property("source_type", unreal.SkyLightSourceType.SLS_SPECIFIED_CUBEMAP)
    sl.set_editor_property("cubemap", unreal.load_asset("/Engine/EngineResources/GrayLightTextureCube"))
    sl.set_intensity(0.8)
    pp = EAS.spawn_actor_from_class(unreal.PostProcessVolume, V(0, 0, 0)); pp.set_actor_label("Post")
    pp.set_editor_property("unbound", True)
    st = pp.settings
    for k, v in dict(auto_exposure_method=unreal.AutoExposureMethod.AEM_MANUAL,
                     auto_exposure_apply_physical_camera_exposure=False, bloom_intensity=0.0, vignette_intensity=0.0, auto_exposure_bias=-8.3,
                     motion_blur_amount=0.5).items():          # 180 deg shutter: the strings' vibration blurs (nothing else moves)
        try: st.set_editor_property("override_" + k, True)
        except Exception: pass
        st.set_editor_property(k, v)
    pp.set_editor_property("settings", st)
    fm = basic_floor()
    floor = EAS.spawn_actor_from_object(unreal.load_asset("/Engine/BasicShapes/Plane"), V(0, 0, 0), R(0, 0, 0))
    floor.set_actor_scale3d(V(40, 40, 1)); floor.set_actor_label("Floor"); floor.static_mesh_component.set_material(0, fm)
    back = EAS.spawn_actor_from_object(unreal.load_asset("/Engine/BasicShapes/Plane"), V(400, 0, 0), R(0, 90, 0))
    back.set_actor_scale3d(V(40, 40, 1)); back.set_actor_label("Backdrop"); back.static_mesh_component.set_material(0, fm)
    # instruments stand with their tops towards -X (the cameras), necks up (+Z): local -Y (Blender +y) -> world +Z, local +Z -> world -X
    ROT = unreal.MathLibrary.make_rot_from_yz(V(0, 0, -1), V(-1, 0, 0))
    acts = {}
    place = {"cello": (0, -45, 0), "violin": (0, 45, 70), "viola": (0, 110, 70)}
    for name, sm in meshes.items():
        if name in place:
            a = EAS.spawn_actor_from_object(sm, V(*place[name]), ROT)
        elif name.endswith("_bow"):
            continue
        else:
            continue
        a.set_actor_label(name)
        c = a.static_mesh_component
        c.set_editor_property("mobility", unreal.ComponentMobility.MOVABLE)
        try: c.set_editor_property("evaluate_world_position_offset_in_ray_tracing", True)
        except Exception as ex: log("WPO in ray tracing flag:", ex)
        acts[name] = a
    # bows: lying horizontally in front of their instruments, hair down, stick up (BF +x along world +Y, +z world up)
    bowpos = {"cello_bow": (-10, -200, 45), "violin_bow": (-10, 175, 135), "viola_bow": (-10, 175, 35)}   # beside the instruments
    for name, (x, y, z) in bowpos.items():
        if name not in meshes: continue
        a = EAS.spawn_actor_from_object(meshes[name], V(x, y, z), R(0, 0, 0))
        a.set_actor_label(name); acts[name] = a
    rect("Key", (-260, -220, 260), (0, 0, 70), 120, 120, 9000, 5200)
    rect("Fill", (-280, 260, 140), (0, 0, 70), 160, 160, 3500, 6000)
    rect("Rim", (220, 140, 260), (0, 0, 80), 60, 140, 7000, 6500)
    rect("Rim2", (200, -220, 200), (0, -45, 80), 60, 140, 6000, 6500)
    # soft close-up keys near the cello's bridge / tail and the violin
    rect("KeyCello", (-95, -110, 105), (0, -45, 55), 70, 70, 2600, 5000)
    rect("KeyCelloNut", (-70, 10, 175), (0, -45, 130), 50, 50, 1400, 5200)
    rect("KeyViolin", (-80, -5, 150), (0, 45, 100), 50, 50, 1500, 5200)
    return acts


def orient_bow(act, spec):
    """rotate/translate a bow actor so BF +x runs along world +Y, BF +z world up (hair below the stick), BF origin at the actor's spot"""
    M = mat4(spec["unreal"]["mesh_to_bf"]); Mi = inv_rigid(M)        # BF -> local (cm)
    o = xp(Mi, [0, 0, 0]); ex = vnorm(xv(Mi, [1, 0, 0])); ey = vnorm(xv(Mi, [0, 1, 0])); ez = vnorm(xv(Mi, [0, 0, 1]))
    bx_w, bz_w = [0, 1, 0], [0, 0, 1]; by_w = vcross(bz_w, bx_w)
    lx = vadd(vadd(vmul(bx_w, ex[0]), vmul(by_w, ey[0])), vmul(bz_w, ez[0]))      # local axes in the world: R_w * R_l^T
    lz = vadd(vadd(vmul(bx_w, ex[2]), vmul(by_w, ey[2])), vmul(bz_w, ez[2]))
    rot = unreal.MathLibrary.make_rot_from_xz(V(*lx), V(*lz))
    loc = act.get_actor_location()
    act.set_actor_rotation(rot, False)
    off = act.get_actor_transform().transform_location(V(*o))
    act.set_actor_location(V(2 * loc.x - off.x, 2 * loc.y - off.y, 2 * loc.z - off.z), False, False)


def world_if(act, spec, p_if):
    Mi = inv_rigid(mat4(spec["unreal"]["mesh_to_if"]))
    u = xp(Mi, p_if)
    w = act.get_actor_transform().transform_location(V(*u))
    return [w.x, w.y, w.z]


def world_bf(act, spec, p_bf):
    Mi = inv_rigid(mat4(spec["unreal"]["mesh_to_bf"]))
    u = xp(Mi, p_bf)
    w = act.get_actor_transform().transform_location(V(*u))
    return [w.x, w.y, w.z]


def camera(label, pos, target, focal, fstop=8.0, up=None):
    cam = EAS.spawn_actor_from_class(unreal.CineCameraActor, V(*pos), unreal.MathLibrary.find_look_at_rotation(V(*pos), V(*target)))
    cam.set_actor_label(label)
    cc = cam.get_cine_camera_component()
    fb = cc.get_editor_property("filmback"); fb.set_editor_property("sensor_width", 36.0); fb.set_editor_property("sensor_height", 27.0)
    cc.set_editor_property("filmback", fb)
    cc.set_editor_property("current_focal_length", float(focal)); cc.set_editor_property("current_aperture", float(fstop))
    fs = cc.get_editor_property("focus_settings")
    fs.set_editor_property("focus_method", unreal.CameraFocusMethod.MANUAL)
    fs.set_editor_property("manual_focus_distance", float(math.dist(pos, target)))
    cc.set_editor_property("focus_settings", fs)
    return cam


def shot_sequence(name, cam):
    p = f"{SEQD}/SEQ_Inst_{name}"
    delete(p)
    seq = TOOLS.create_asset(f"SEQ_Inst_{name}", SEQD, unreal.LevelSequence, unreal.LevelSequenceFactoryNew())
    seq.set_display_rate(unreal.FrameRate(30, 1)); seq.set_playback_start(0); seq.set_playback_end(40)
    b = seq.add_possessable(cam)
    ct = seq.add_track(unreal.MovieSceneCameraCutTrack)
    s = ct.add_section(); s.set_range(0, 40); s.set_camera_binding_id(seq.get_binding_id(b))
    # the strings' phase clock: 2 cycles per frame (one cycle within a 180 deg shutter), linear
    try:
        mt = seq.add_track(unreal.MovieSceneMaterialParameterCollectionTrack)
        mt.set_editor_property("mpc", unreal.load_asset(MPC_PATH))
        ms = mt.add_section(); ms.set_range(0, 41)
        tr = seq.get_tick_resolution(); tpf = tr.numerator / tr.denominator / 30.0
        for k in (0, 40): ms.add_scalar_parameter_key("StringPhase", unreal.FrameNumber(int(round(k * tpf))), 2.0 * k)
        ch = [c for c in ms.get_all_channels() if "StringPhase" in str(c.get_name())]
        for c in ch:
            for key in c.get_keys(): key.set_interpolation_mode(unreal.RichCurveInterpMode.RCIM_LINEAR)
    except Exception as ex:
        log("string phase track:", ex)
    EAL.save_asset(p)
    return p


def write_queue(jobs, res=(1600, 1200), spatial=8):
    sub_ = unreal.get_editor_subsystem(unreal.MoviePipelineQueueSubsystem)
    queue = sub_.get_queue(); queue.delete_all_jobs()
    for j in jobs:
        job = queue.allocate_new_job(unreal.MoviePipelineExecutorJob)
        job.job_name = j["name"]
        job.sequence = unreal.SoftObjectPath(j["sequence"] + "." + j["sequence"].split("/")[-1])
        job.map = unreal.SoftObjectPath(MAP + "." + MAP.split("/")[-1])
        cfg = job.get_configuration()
        out = cfg.find_or_add_setting_by_class(unreal.MoviePipelineOutputSetting)
        out.output_directory = unreal.DirectoryPath(j["out"]); out.file_name_format = "{sequence_name}"
        out.output_resolution = unreal.IntPoint(res[0], res[1]); out.override_existing_output = True
        out.use_custom_playback_range = True; out.custom_start_frame, out.custom_end_frame = 10, 11   # inside the phase ramp
        if j.get("deferred"):
            cfg.find_or_add_setting_by_class(unreal.MoviePipelineDeferredPassBase)
        else:
            pt = cfg.find_or_add_setting_by_class(unreal.MoviePipelineDeferredPass_PathTracer)
            try: pt.reference_motion_blur = True
            except Exception: pass
        cfg.find_or_add_setting_by_class(unreal.MoviePipelineImageSequenceOutput_PNG)
        aa = cfg.find_or_add_setting_by_class(unreal.MoviePipelineAntiAliasingSetting)
        # 32 temporal x 8 spatial: the world ticks per temporal sample, so the strings' vibration (time-driven offset) fills its blur
        aa.spatial_sample_count = int(j.get("spatial", spatial)); aa.temporal_sample_count = int(j.get("temporal", 32)); aa.override_anti_aliasing = False
        aa.render_warm_up_frames = True; aa.render_warm_up_count = 32; aa.engine_warm_up_count = 32
        cv = cfg.find_or_add_setting_by_class(unreal.MoviePipelineConsoleVariableSetting)
        for k, v in {**mh_render.CVARS["pathtraced"], "r.PathTracing.MaxBounces": 12, "r.PathTracing.MaxPathIntensity": 6,
                     "r.RayTracing.Geometry.StaticMeshes.WPO": 1, "r.RayTracing.Geometry.StaticMeshes.WPO.Culling": 0}.items():
            cv.add_or_update_console_variable(k, float(v))
        go = cfg.find_or_add_setting_by_class(unreal.MoviePipelineGameOverrideSetting); go.cinematic_quality_settings = True
    name = "Q_INST_" + time.strftime("%m%d_%H%M%S")
    for old in EAL.list_assets(QDIR, recursive=False) if EAL.does_directory_exist(QDIR) else []:
        if "/Q_INST_" in old:
            try: EAL.delete_asset(old.split(".")[0])
            except Exception: pass
    asset = TOOLS.duplicate_asset(name, QDIR, queue)
    if asset is None: raise RuntimeError("could not save the queue asset")
    EAL.save_asset(f"{QDIR}/{name}", only_if_is_dirty=False)
    open(f"{WORK}/render_queue.txt", "w").write(f"{QDIR}/{name}.{name}")
    return f"{QDIR}/{name}"


def set_string_state(act, kind, spec, states):
    """a playing state on the actor's string slots (override materials: instances of the slot's string instance):
    states = {name: (VibAmp m, StopF, PressDepth m)}"""
    c = act.static_mesh_component
    sm = c.static_mesh
    for i, slot in enumerate(sm.static_materials):
        nm = str(slot.material_slot_name)
        if not nm.startswith("M_String_"): continue
        name = nm[len("M_String_"):]
        if name not in states: continue
        amp, sf, pd = states[name][:3]
        extra = states[name][3] if len(states[name]) > 3 else {}
        mi = instance(f"MI_MI_String_{kind.capitalize()}_{name}_Demo", sm.get_material(i), {"VibAmp": amp, "StopF": sf, "PressDepth": pd, **extra})
        c.set_material(i, mi)


# ----------------------------------------------------------------------------------------------------------------- main
class MeshesOnly(Exception):
    pass


try:
    report = {"kinds": KINDS, "meshes": {}, "strings": {}}
    TX = {}
    for fn in sorted(os.listdir(f"{WORK}/tex")):
        if not fn.endswith(".png"): continue
        k = "normal" if fn.endswith("_N.png") else ("linear" if fn.endswith("_R.png") or fn.startswith("T_Noise") else "color")
        TX[os.path.splitext(fn)[0]] = import_tex(f"{WORK}/tex/{fn}", k)
    log("textures", sorted(TX))
    M = make_materials(TX)
    meshes, specs, bows = {}, {}, {}
    for kind in KINDS:
        spec = json.load(open(f"{REPO}/tools/musician/instruments/{kind}.json"))
        bspec = json.load(open(f"{REPO}/tools/musician/instruments/{kind}_bow.json"))
        specs[kind], bows[kind] = spec, bspec
        try: M[f"body_{kind}"] = body_instance(kind, spec, M["body"])
        except Exception as ex: log("body instance failed", kind, ex)
        built = json.load(open(f"{WORK}/{kind}/{kind}_built.json"))
        KC = kind.capitalize()
        parts = [(kind, f"{WORK}/{kind}/SM_{KC}.fbx", built.get("bounds_mesh"), f"SM_{KC}"),
                 (f"{kind}_bow", f"{WORK}/{kind}_bow/SM_{KC}Bow.fbx", None, f"SM_{KC}Bow")]
        if kind == "cello": parts.append(("cello_endpin", f"{WORK}/cello/SM_CelloEndpin.fbx", None, "SM_CelloEndpin"))
        for part, fbx, ref, name in parts:
            sm = import_static_mesh(fbx, DEST, name)
            mats, SP = assign(sm, kind, M, spec, bow=part != kind, bowspec=bspec if part.endswith("_bow") else None)
            if part == kind: report["strings"][kind] = SP
            b = sm.get_bounding_box()
            ue = [[b.min.x, b.min.y, b.min.z], [b.max.x, b.max.y, b.max.z]]
            chk = None
            if ref:
                exp = [[100 * ref[0][0], -100 * ref[1][1], 100 * ref[0][2]], [100 * ref[1][0], -100 * ref[0][1], 100 * ref[1][2]]]
                chk = max(abs(ue[i][k] - exp[i][k]) for i in range(2) for k in range(3))
            report["meshes"][name] = {"path": f"{DEST}/{name}", "materials": mats, "bounds_cm": ue, "bounds_err_cm_vs_blender": chk}
            meshes[part] = sm
            log(name, "bounds", ue, "err vs blender", chk, "materials", mats)
    if os.environ.get("MI_STAGE", "1") == "0":
        json.dump(report, open(f"{WORK}/ue_import.json", "w"), indent=1, default=str)
        log("INST UE OK (meshes only)")
        raise MeshesOnly()
    acts = stage(meshes)
    for k in KINDS:
        if f"{k}_bow" in acts: orient_bow(acts[f"{k}_bow"], bows[k])
    # endpin: a child of the cello at u_button + u_axis * L * 100
    if "cello" in acts and "cello_endpin" in meshes:
        ep = specs["cello"]["body"]["endpin_part"]["unreal"]
        rel = vadd(ep["u_button"], vmul(ep["u_axis"], ENDPIN_M * 100))
        e = EAS.spawn_actor_from_object(meshes["cello_endpin"], V(0, 0, 0), R(0, 0, 0)); e.set_actor_label("cello_endpin")
        e.static_mesh_component.set_editor_property("mobility", unreal.ComponentMobility.MOVABLE)
        e.attach_to_actor(acts["cello"], "", unreal.AttachmentRule.KEEP_RELATIVE, unreal.AttachmentRule.KEEP_RELATIVE, unreal.AttachmentRule.KEEP_RELATIVE, False)
        e.set_actor_relative_location(V(*rel), False, False); e.set_actor_relative_rotation(R(0, 0, 0), False, False)
        acts["cello_endpin"] = e
        # lift the cello so the endpin tip stands on the floor
        tip = e.get_actor_location(); c0 = acts["cello"].get_actor_location()
        acts["cello"].set_actor_location(V(c0.x, c0.y, c0.z - tip.z), False, False)
        report["endpin"] = {"length_m": ENDPIN_M, "relative_location_cm": rel}
    # a playing state on the cello's strings for the vibration shot: C open (bowed, 2.4 mm), D stopped at 30 % (pressed 4 mm, 1.2 mm)
    if "cello" in acts:
        sp = specs["cello"]
        D_ = sp["strings"][2]
        f_stop = 0.30
        if os.environ.get("MI_DEMO_TEST"):      # exaggerated, static: proves the offset reaches the renderer
            set_string_state(acts["cello"], "cello", sp, {"C": (0.02, 0.0, 0.0, {"VisFreq": 0.0, "Phase": 0.25}), "D": (0.0, f_stop, 0.03)})
        else:
            set_string_state(acts["cello"], "cello", sp, {"C": (0.0024, 0.0, 0.0), "D": (0.0012, f_stop, 0.0042)})
        report["vibration_demo"] = {"C": {"VibAmp_m": 0.0024, "StopF": 0, "PressDepth_m": 0}, "D": {"VibAmp_m": 0.0012, "StopF": f_stop, "PressDepth_m": 0.0042}}
    jobs = []
    shots = {"Wide": camera("Cam_Wide", (-330, 0, 95), (0, 0, 75), 40)}
    if "cello" in acts:
        c, sp, bs = acts["cello"], specs["cello"], bows["cello"]
        W = lambda p: world_if(c, sp, p)
        nut = vmul(vadd(sp["strings"][1]["nut"], sp["strings"][2]["nut"]), 0.5)
        tail = vmul(vadd(sp["strings"][1]["tailpiece"], sp["strings"][2]["tailpiece"]), 0.5)
        shots["CelloBridge"] = camera("Cam_CelloBridge", W([0.17, -0.14, 0.13]), W([0.0, 0.0, -0.045]), 85, 8)
        shots["CelloBridgeProfile"] = camera("Cam_CelloBridgeProfile", W([0.30, 0.0, -0.03]), W([0.0, 0.0, -0.042]), 100, 11)
        shots["CelloNut"] = camera("Cam_CelloNut", W(vadd(nut, [0.06, -0.11, 0.09])), W(vadd(nut, [0.0, 0.004, 0.003])), 100, 11)
        shots["CelloPress"] = camera("Cam_CelloPress", W([0.26, 0.485, 0.010]), W([0.0, 0.485, -0.003]), 100, 16)
        shots["CelloTail"] = camera("Cam_CelloTail", W(vadd(tail, [0.13, 0.13, 0.17])), W(vadd(tail, [0.0, -0.02, -0.01])), 85, 8)
        shots["CelloVibration"] = camera("Cam_CelloVibration", W([0.02, 0.26, 0.32]), W([0.0, 0.24, 0.0]), 85, 11)
        if "cello_endpin" in acts:
            eb = W(sp["body"]["end_button"]); et = acts["cello_endpin"].get_actor_location()
            tgt = [0.5 * (eb[0] + et.x), 0.5 * (eb[1] + et.y), 0.5 * (eb[2] + et.z) + 4]
            shots["CelloEndpin"] = camera("Cam_CelloEndpin", vadd(tgt, [-60, 30, 25]), tgt, 85, 8)
        if "cello_bow" in acts:
            b = acts["cello_bow"]
            fr = bs["frog"]["back"]; tip = bs["tip"]
            fz = world_bf(b, bs, [fr[0] * 0.5, 0.0, 0.008])
            shots["CelloFrog"] = camera("Cam_CelloFrog", vadd(fz, [-22, -9, 7]), fz, 100, 8)
            tz = world_bf(b, bs, [tip[0] - 0.012, 0.0, 0.012])
            shots["CelloTip"] = camera("Cam_CelloTip", vadd(tz, [-20, 8, 6]), tz, 100, 8)
    if "violin" in acts:
        v_, sp = acts["violin"], specs["violin"]
        W = lambda p: world_if(v_, sp, p)
        tail = vmul(vadd(sp["strings"][1]["tailpiece"], sp["strings"][2]["tailpiece"]), 0.5)
        shots["ViolinBridge"] = camera("Cam_ViolinBridge", W([0.065, 0.07, 0.13]), W([0.0, 0.0, -0.016]), 100, 8)
        shots["ViolinTail"] = camera("Cam_ViolinTail", W(vadd(tail, [0.08, 0.06, 0.10])), W(vadd(tail, [0.0, -0.01, -0.005])), 85, 8)
    shots = {k: v for k, v in shots.items() if v is not None}
    LES.save_current_level()
    for nm, cam in shots.items():
        jobs.append({"name": nm, "sequence": shot_sequence(nm, cam), "out": OUTR, "spatial": 16 if nm in ("CelloVibration", "CelloPress") else 8})
    if "CelloVibration" in shots:      # the same shot rasterised (Lumen, 32 temporal samples): the offset is certain to animate there
        jobs.append({"name": "CelloVibrationLumen", "sequence": f"{SEQD}/SEQ_Inst_CelloVibration", "out": OUTR + "/lumen", "spatial": 1, "deferred": True})
    LES.save_current_level()
    report["queue"] = write_queue(jobs)
    report["shots"] = list(shots)
    report["actors"] = {k: [a.get_actor_location().x, a.get_actor_location().y, a.get_actor_location().z] for k, a in acts.items()}
    json.dump(report, open(f"{WORK}/ue_import.json", "w"), indent=1, default=str)
    log("INST UE OK", report["queue"])
except MeshesOnly:
    pass
except Exception:
    log("INST UE FAILED\n" + traceback.format_exc())

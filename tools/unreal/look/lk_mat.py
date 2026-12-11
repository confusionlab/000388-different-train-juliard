"""[look] small node-graph helper for building materials headlessly (UnrealEditor-Cmd python). Assets go under /Game/Look."""
import unreal
E = unreal
MEL = unreal.MaterialEditingLibrary
EAL = unreal.EditorAssetLibrary
TOOLS = unreal.AssetToolsHelpers.get_asset_tools()
class MP:        # outputs = pins of a MakeMaterialAttributes node (the Python property enum has no clear-coat entries)
    MP_BASE_COLOR = "BaseColor"; MP_METALLIC = "Metallic"; MP_SPECULAR = "Specular"; MP_ROUGHNESS = "Roughness"; MP_NORMAL = "Normal"
    MP_EMISSIVE_COLOR = "EmissiveColor"; MP_OPACITY = "Opacity"; MP_OPACITY_MASK = "OpacityMask"; MP_WORLD_POSITION_OFFSET = "WorldPositionOffset"
    MP_CUSTOM_DATA0 = "ClearCoat"; MP_CUSTOM_DATA1 = "ClearCoatRoughness"; MP_SUBSURFACE_COLOR = "SubsurfaceColor"; MP_AO = "AmbientOcclusion"
ST = unreal.MaterialSamplerType
USAGE = ["used_with_skeletal_mesh", "used_with_morph_targets", "used_with_geometry_cache", "used_with_instanced_static_meshes",
         "used_with_nanite", "used_with_static_lighting", "used_with_clothing", "used_with_splines"]


class G:
    def __init__(self, path, shading=None, two_sided=False, blend=None):
        d, n = path.rsplit("/", 1)
        if not EAL.does_directory_exist(d):
            EAL.make_directory(d)
        self.path = path
        if EAL.does_asset_exist(path):          # rebuilt IN PLACE: instances and meshes keep their references
            self.m = unreal.load_asset(path)
            MEL.delete_all_material_expressions(self.m)
        else:
            self.m = TOOLS.create_asset(n, d, unreal.Material, unreal.MaterialFactoryNew())
        if shading is not None: self.m.set_editor_property("shading_model", shading)
        if blend is not None: self.m.set_editor_property("blend_mode", blend)
        self.m.set_editor_property("two_sided", two_sided)
        for u in USAGE:
            try: self.m.set_editor_property(u, True)
            except Exception: pass
        self.y = 0
        self.m.set_editor_property("use_material_attributes", True)
        self.attrs = MEL.create_material_expression(self.m, E.MaterialExpressionMakeMaterialAttributes, 0, 0)
        MEL.connect_material_property(self.attrs, "", unreal.MaterialProperty.MP_MATERIAL_ATTRIBUTES)

    def node(self, cls, **props):
        e = MEL.create_material_expression(self.m, cls, -1200, self.y); self.y += 60
        for k, v in props.items(): e.set_editor_property(k, v)
        return e

    def v(self, x):
        """constant from a number / tuple / (node, pin)"""
        if isinstance(x, (int, float)): return (self.node(E.MaterialExpressionConstant, r=float(x)), "")
        if isinstance(x, tuple) and len(x) == 3 and all(isinstance(t, (int, float)) for t in x):
            return (self.node(E.MaterialExpressionConstant3Vector, constant=unreal.LinearColor(x[0], x[1], x[2], 1)), "")
        if isinstance(x, tuple) and len(x) == 2 and isinstance(x[0], (int, float)):
            return (self.node(E.MaterialExpressionConstant2Vector, r=float(x[0]), g=float(x[1])), "")
        if isinstance(x, tuple): return x
        return (x, "")

    def link(self, src, dst, pin):
        s, sp = self.v(src)
        MEL.connect_material_expressions(s, sp, dst, pin)

    def op(self, cls, pins, *args, **props):
        n = self.node(cls, **props)
        for p, a in zip(pins, args): self.link(a, n, p)
        return n

    def mul(self, a, b): return self.op(E.MaterialExpressionMultiply, ("A", "B"), a, b)
    def add(self, a, b): return self.op(E.MaterialExpressionAdd, ("A", "B"), a, b)
    def sub(self, a, b): return self.op(E.MaterialExpressionSubtract, ("A", "B"), a, b)
    def div(self, a, b): return self.op(E.MaterialExpressionDivide, ("A", "B"), a, b)
    def mn(self, a, b): return self.op(E.MaterialExpressionMin, ("A", "B"), a, b)
    def mx(self, a, b): return self.op(E.MaterialExpressionMax, ("A", "B"), a, b)
    def pow(self, a, b): return self.op(E.MaterialExpressionPower, ("Base", "Exponent"), a, b)
    def lerp(self, a, b, t): return self.op(E.MaterialExpressionLinearInterpolate, ("A", "B", "Alpha"), a, b, t)
    def sat(self, a): return self.op(E.MaterialExpressionSaturate, ("",), a)
    def abs(self, a): return self.op(E.MaterialExpressionAbs, ("",), a)
    def frac(self, a): return self.op(E.MaterialExpressionFrac, ("",), a)
    def sqrt(self, a): return self.op(E.MaterialExpressionSquareRoot, ("",), a)
    def sin(self, a, period=6.283185307): return self.op(E.MaterialExpressionSine, ("",), a, period=period)
    def dot(self, a, b): return self.op(E.MaterialExpressionDotProduct, ("A", "B"), a, b)
    def append(self, a, b): return self.op(E.MaterialExpressionAppendVector, ("A", "B"), a, b)
    def smooth(self, lo, hi, x): return self.op(E.MaterialExpressionSmoothStep, ("Min", "Max", "Value"), lo, hi, x)
    def mask(self, a, ch): return self.op(E.MaterialExpressionComponentMask, ("",), a, r="r" in ch, g="g" in ch, b="b" in ch, a="a" in ch)
    def scalar(self, name, d): return self.node(E.MaterialExpressionScalarParameter, parameter_name=name, default_value=float(d))
    def vector(self, name, d): return self.node(E.MaterialExpressionVectorParameter, parameter_name=name, default_value=unreal.LinearColor(d[0], d[1], d[2], 1.0))
    def uv(self, i=0): return self.node(E.MaterialExpressionTextureCoordinate, coordinate_index=i)
    def local_pos(self): return self.node(E.MaterialExpressionLocalPosition)
    def world_pos(self): return self.node(E.MaterialExpressionWorldPosition)
    def vnormal_ws(self): return self.node(E.MaterialExpressionVertexNormalWS)
    def noise(self, pos, scale=1.0, levels=4, func=None, turb=False, out_min=0.0, out_max=1.0):
        n = self.node(E.MaterialExpressionNoise, scale=scale, levels=levels, turbulence=turb, output_min=out_min, output_max=out_max)
        if func is not None: n.set_editor_property("noise_function", func)
        self.link(pos, n, "Position")
        return n

    def tex(self, name, tex, sampler, uv=None):
        n = self.node(E.MaterialExpressionTextureSampleParameter2D, parameter_name=name, texture=tex, sampler_type=sampler)
        if uv is not None: self.link(uv, n, "UVs")
        return n

    def l2w_vec(self, vec):
        n = self.node(E.MaterialExpressionTransform, transform_source_type=unreal.MaterialVectorCoordTransformSource.TRANSFORMSOURCE_LOCAL,
                      transform_type=unreal.MaterialVectorCoordTransform.TRANSFORM_WORLD)
        self.link(vec, n, ""); return n

    def t2w(self, vec):
        n = self.node(E.MaterialExpressionTransform, transform_source_type=unreal.MaterialVectorCoordTransformSource.TRANSFORMSOURCE_TANGENT,
                      transform_type=unreal.MaterialVectorCoordTransform.TRANSFORM_WORLD)
        self.link(vec, n, ""); return n

    def out(self, src, pin):
        self.link(src, self.attrs, pin)

    def done(self):
        MEL.layout_material_expressions(self.m); MEL.recompile_material(self.m)
        EAL.save_asset(self.path, only_if_is_dirty=False)
        return self.m


def instance(path, parent, scalars=None, vectors=None, textures=None):
    d, n = path.rsplit("/", 1)
    if EAL.does_asset_exist(path):               # updated in place (references kept)
        mi = unreal.load_asset(path)
    else:
        mi = TOOLS.create_asset(n, d, unreal.MaterialInstanceConstant, unreal.MaterialInstanceConstantFactoryNew())
    MEL.set_material_instance_parent(mi, parent)
    for k, v in (scalars or {}).items(): MEL.set_material_instance_scalar_parameter_value(mi, k, float(v))
    for k, v in (vectors or {}).items(): MEL.set_material_instance_vector_parameter_value(mi, k, unreal.LinearColor(v[0], v[1], v[2], v[3] if len(v) > 3 else 1))
    for k, v in (textures or {}).items(): MEL.set_material_instance_texture_parameter_value(mi, k, v)
    EAL.save_asset(path)
    return mi

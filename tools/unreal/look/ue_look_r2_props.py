"""[look] round 2: import the set-dressing props (bl_look_props.py -> T:/unreal/musician/look/props) into /Game/Look/Props with their
materials. LK_PLACE=1 also adds them to DT_Main (persistent level, folder Look/Props, labels LK_Prop_<name>, at the origin like the coach
meshes; existing LK_Prop_* actors are replaced). Without LK_PLACE nothing in the map changes (the runtime hook can spawn them).

    mh.ps1 ../look/ue_look_r2_props.py -Cmd [-Set "LK_PLACE=1"]
Materials: M_LK_Prop (base colour / normal / ARM textures, Tint, RoughScale) and M_LK_PropFlat (colour, roughness, a tiled detail normal);
instances per slot name of props.json (Poly Haven CC0: vintage_suitcase, brown_leather, poly_wool_herringbone, cotton_jersey)."""
import json, os, sys, traceback
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "metahuman"))
import unreal
from mh_common import log
from lk_mat import *

PD = "/Game/Look/Props"; TD = "/Game/Look/Tex"
SRC = "T:/unreal/musician/look/props"; PH = "T:/unreal/musician/look/ph"
PROPS = json.load(open(f"{SRC}/props.json"))
TC = unreal.TextureCompressionSettings
R = {}


def imp_tex(fn, name, kind):
    t = unreal.AssetImportTask(); t.filename = fn; t.destination_path = TD; t.destination_name = name
    t.replace_existing = True; t.automated = True; t.save = False
    TOOLS.import_asset_tasks([t]); tex = unreal.load_asset(f"{TD}/{name}")
    if kind == "mask": tex.set_editor_property("srgb", False); tex.set_editor_property("compression_settings", TC.TC_MASKS)
    if kind == "normal":
        tex.set_editor_property("srgb", False); tex.set_editor_property("compression_settings", TC.TC_NORMALMAP); tex.set_editor_property("flip_green_channel", True)
    EAL.save_asset(f"{TD}/{name}", only_if_is_dirty=False)
    return tex


def textures():
    T = {}
    sets = {"Suit1": f"{PH}/vintage_suitcase/textures/vintage_suitcase_01_%s_2k.jpg", "Suit2": f"{PH}/vintage_suitcase/textures/vintage_suitcase_02_%s_2k.jpg",
            "Leather": f"{PH}/brown_leather/brown_leather_%s.jpg", "Wool": f"{PH}/poly_wool_herringbone/poly_wool_herringbone_%s.jpg"}
    for k, pat in sets.items():
        T[k] = (imp_tex(pat % "diff", f"T_LK_{k}_D", "color"), imp_tex(pat % "nor_gl", f"T_LK_{k}_N", "normal"), imp_tex(pat % "arm", f"T_LK_{k}_ARM", "mask"))
    T["News"] = imp_tex(f"T:/unreal/musician/look/tex/T_LK_Newsprint.png", "T_LK_Newsprint", "color")
    return T


def m_prop(T):
    g = G(f"{PD}/M_LK_Prop", two_sided=True)
    uv = g.mul(g.uv(), g.scalar("UVScale", 1.0))
    d = g.tex("BaseTex", T["Leather"][0], ST.SAMPLERTYPE_COLOR, uv)
    n = g.tex("NormalTex", T["Leather"][1], ST.SAMPLERTYPE_NORMAL, uv)
    a = g.tex("ARMTex", T["Leather"][2], ST.SAMPLERTYPE_MASKS, uv)
    g.out(g.mul((d, "RGB"), g.vector("Tint", (1, 1, 1))), MP.MP_BASE_COLOR)
    g.out(g.sat(g.add(g.mul(g.mask(a, "g"), g.scalar("RoughScale", 1.0)), g.scalar("RoughBias", 0.0))), MP.MP_ROUGHNESS)
    g.out(g.mul(g.mask(a, "b"), g.scalar("MetalScale", 1.0)), MP.MP_METALLIC)
    g.out(g.lerp(1.0, g.mask(a, "r"), g.scalar("AOAmount", 1.0)), MP.MP_AO)
    g.out(g.op(E.MaterialExpressionDeriveNormalZ, ("InXY",), g.mul(g.mask(n, "rg"), g.scalar("NormalStrength", 1.0))), MP.MP_NORMAL)
    g.out(0.5, MP.MP_SPECULAR)
    return g.done()


def m_flat():
    g = G(f"{PD}/M_LK_PropFlat", two_sided=True)
    uv = g.mul(g.uv(), g.div(1.0, g.scalar("DetailTileM", 0.01)))
    n = g.tex("DetailN", unreal.load_asset(f"{TD}/T_LK_Jersey_N"), ST.SAMPLERTYPE_NORMAL, uv)
    W = (g.tex("Wear", unreal.load_asset(f"{TD}/T_LK_Wear"), ST.SAMPLERTYPE_MASKS, g.mul(g.uv(), 3.0)), "RGBA")
    col = g.mul(g.vector("Color", (0.05, 0.045, 0.04)), g.add(0.85, g.mul(g.mask(W, "b"), 0.3)))
    g.out(col, MP.MP_BASE_COLOR)
    g.out(g.add(g.scalar("Roughness", 0.8), g.mul(g.sub(g.mask(W, "b"), 0.5), 0.1)), MP.MP_ROUGHNESS)
    g.out(g.scalar("Metallic", 0.0), MP.MP_METALLIC); g.out(g.scalar("Specular", 0.4), MP.MP_SPECULAR)
    g.out(g.op(E.MaterialExpressionDeriveNormalZ, ("InXY",), g.mul(g.mask(n, "rg"), g.scalar("NormalStrength", 0.6))), MP.MP_NORMAL)
    g.out(g.scalar("Sheen", 0.0), MP.MP_SUBSURFACE_COLOR)
    return g.done()


def materials(T):
    Mp, Mf = m_prop(T), m_flat()
    flat_n = unreal.load_asset("/Engine/EngineMaterials/DefaultNormal")
    mi = {}
    def P(n, k, sc=None, vec=None, tex=None):
        t = {"BaseTex": T[k][0], "NormalTex": T[k][1], "ARMTex": T[k][2]} if k else {}
        t.update(tex or {})
        mi[n] = instance(f"{PD}/MI_LK_{n}", Mp, sc or {}, vec or {}, t).get_path_name()
    P("vintage_suitcase_01", "Suit1"); P("vintage_suitcase_02", "Suit2")
    P("Leather", "Leather", {"RoughScale": 0.9}, {"Tint": (0.78, 0.62, 0.48)})
    P("CaseBlack", "Leather", {"RoughScale": 0.75, "NormalStrength": 0.7}, {"Tint": (0.10, 0.09, 0.085)})
    P("Wool", "Wool", {"RoughScale": 1.0, "UVScale": 1.6, "NormalStrength": 1.2}, {"Tint": (0.36, 0.31, 0.27)})
    P("Newsprint", "Leather", {"RoughScale": 0.0, "RoughBias": 0.86, "MetalScale": 0.0, "AOAmount": 0.0, "NormalStrength": 0.0},
      None, {"BaseTex": T["News"], "NormalTex": flat_n})
    mi["Felt"] = instance(f"{PD}/MI_LK_Felt", Mf, {"Roughness": 0.85, "DetailTileM": 0.004, "NormalStrength": 0.5}, {"Color": (0.055, 0.045, 0.036)}).get_path_name()
    mi["HatBand"] = instance(f"{PD}/MI_LK_HatBand", Mf, {"Roughness": 0.45, "DetailTileM": 0.002, "NormalStrength": 0.3}, {"Color": (0.012, 0.011, 0.011)}).get_path_name()
    mi["Brass"] = "/Game/DT/Mat/MI_Brass.MI_Brass"
    return mi


def import_mesh(name, fbx):
    t = unreal.AssetImportTask(); t.filename = fbx; t.destination_path = PD; t.destination_name = name
    t.replace_existing = True; t.automated = True; t.save = True
    o = unreal.FbxImportUI(); o.import_mesh = True; o.import_as_skeletal = False; o.import_materials = False; o.import_textures = False
    o.import_animations = False; o.mesh_type_to_import = unreal.FBXImportType.FBXIT_STATIC_MESH
    s = o.static_mesh_import_data; s.combine_meshes = True; s.auto_generate_collision = False; s.generate_lightmap_u_vs = False
    s.normal_import_method = unreal.FBXNormalImportMethod.FBXNIM_IMPORT_NORMALS_AND_TANGENTS
    s.set_editor_property("transform_vertex_to_absolute", True)
    t.options = o
    TOOLS.import_asset_tasks([t])
    return unreal.load_asset(f"{PD}/{name}")


try:
    T = textures(); MI = materials(T)
    meshes = {}
    for name, p in PROPS.items():
        sm = import_mesh(name, p["fbx"])
        for i, s in enumerate(sm.static_materials):
            nm = str(s.material_slot_name)
            key = next((k for k in MI if nm.startswith(k) or nm == k), None)
            if key: sm.set_material(i, unreal.load_asset(MI[key]))
            else: log("prop slot without material", name, nm)
        EAL.save_asset(sm.get_path_name(), only_if_is_dirty=False)
        b = sm.get_bounding_box(); meshes[name] = {"path": sm.get_path_name(), "slots": [str(s.material_slot_name) for s in sm.static_materials],
                                                   "bounds_cm": [round(b.min.x, 1), round(b.min.y, 1), round(b.min.z, 1), round(b.max.x, 1), round(b.max.y, 1), round(b.max.z, 1)]}
    R["meshes"] = meshes; R["mi"] = MI
    json.dump(R, open(f"{SRC}/ue_props.json", "w"), indent=1)
    if os.environ.get("LK_PLACE") == "1":
        unreal.EditorLoadingAndSavingUtils.load_map("/Game/DT/Maps/DT_Main")
        EAS = unreal.get_editor_subsystem(unreal.EditorActorSubsystem)
        for a in EAS.get_all_level_actors():
            if a.get_actor_label().startswith("LK_Prop_"): EAS.destroy_actor(a)
        for name, m in meshes.items():
            a = EAS.spawn_actor_from_class(unreal.StaticMeshActor, unreal.Vector(0, 0, 0), unreal.Rotator(0, 0, 0))
            a.set_actor_label("LK_Prop_" + name[6:]); a.set_folder_path("Look/Props")
            a.static_mesh_component.set_static_mesh(unreal.load_asset(m["path"]))
        unreal.EditorLoadingAndSavingUtils.save_dirty_packages(True, True)
        R["placed"] = len(meshes)
    log("LOOK R2 PROPS OK", json.dumps({k: v["bounds_cm"] for k, v in meshes.items()})[:1200], R.get("placed"))
except Exception:
    log("LOOK R2 PROPS FAILED", traceback.format_exc()[-1500:])

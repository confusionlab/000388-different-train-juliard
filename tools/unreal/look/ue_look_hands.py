"""[look r3] Photoreal hands for the four scene MetaHumans: a hand detail layer on the clothed body material.

    mh.ps1 ../look/ue_look_hands.py -Cmd [-Set "LK_PLAYERS=cellist,violin_right,violin_left,viola_right;LK_ASSIGN=1;LK_UNDO=<log.json>"]

* textures (hand_tex.py, T:/unreal/musician/look/hands): T_LK_Hand_BC (albedo multiplier / 2 + nail mask), T_LK_Hand_N (detail normal),
  T_LK_Hand_M (roughness multiplier / 2, cavity, subsurface multiplier, white mix) -> /Game/Look/People/Hands (8192 x 4096, the body UV band
  v in [0, 0.5]; not virtual textures)
* /Game/Look/People/<p>/M_LK_Body_Hands = copy of the player's /Game/MH/<p>/cloth/mat/M_Body_Clothed (clothed mask, tights: unchanged), its
  output re-routed Break -> hand layer -> Make: BaseColor x multiplier (white mix on the nail free edge, cavity), Normal (whiteout blend of
  the detail normal), Roughness x multiplier, Specular (cavity, glossier nails), Opacity (= subsurface amount for the skin profile) x
  multiplier, AmbientOcclusion x cavity. Parameters: HandAmount, HandNormal, HandRough, HandSSS, HandCavity, NailSpecular, HandWhite.
* MI_LK_Body_p1 / MI_LK_Body = copies of the player's MI_Head_Baked_LOD0_VT_Clothed / MI_Body_Clothed_VT (every skin value / texture kept)
* LK_ASSIGN=1: the scene blueprints (BP_MHC_<p>_Clothed; cellist BP_MHC_cellist_Hat) and the DT_Main actors get MI_LK_Body on their Body
  slots. The previous materials are logged to T:/unreal/musician/look/hands/ue_hands_<stamp>.json (LK_UNDO=<that file> puts them back)."""
import json, os, sys, time, traceback
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "metahuman"))
import unreal
from mh_common import log, ROOT, EAL, TOOLS
MEL = unreal.MaterialEditingLibrary
SDS = unreal.get_engine_subsystem(unreal.SubobjectDataSubsystem)
D = "/Game/Look/People"
TEXDIR = "T:/unreal/musician/look/hands"
PLAYERS = os.environ.get("LK_PLAYERS", "cellist,violin_right,violin_left,viola_right").split(",")
SCENE_BP = {"cellist": "BP_MHC_cellist_Hat", "violin_right": "BP_MHC_violin_right_Clothed", "violin_left": "BP_MHC_violin_left_Clothed",
            "viola_right": "BP_MHC_viola_right_Clothed"}
PINS = ["BaseColor", "Metallic", "Specular", "Roughness", "Anisotropy", "EmissiveColor", "Opacity", "OpacityMask", "Normal", "Tangent",
        "WorldPositionOffset", "SubsurfaceColor", "ClearCoat", "ClearCoatRoughness", "AmbientOcclusion", "Refraction",
        "PixelDepthOffset", "ShadingModel", "Displacement"] + [f"CustomizedUVs{i}" for i in range(8)]
CHANGED = ("BaseColor", "Normal", "Roughness", "Specular", "Opacity", "AmbientOcclusion")
# arms poking through sheer sleeves: the arm skin under the sleeve is moved inwards along its normal (world position offset, cm x mask)
SHRINK = {"cellist": ("T:/unreal/musician/look/people/cellist_sleeve_shrink.png", float(os.environ.get("LK_SLEEVE_SHRINK", "0.8")))}
R = {"stamp": time.strftime("%m%d_%H%M%S")}


def E(m, cls, x, y, **kw):
    e = MEL.create_material_expression(m, cls, x, y)
    for k, v in kw.items(): e.set_editor_property(k, v)
    return e


def custom(m, x, y, code, inputs, otype=unreal.CustomMaterialOutputType.CMOT_FLOAT3, desc="LK"):
    c = E(m, unreal.MaterialExpressionCustom, x, y)
    c.set_editor_property("code", code); c.set_editor_property("output_type", otype); c.set_editor_property("description", desc)
    ins = []
    for n_ in inputs:
        ci = unreal.CustomInput(); ci.set_editor_property("input_name", n_); ins.append(ci)
    c.set_editor_property("inputs", ins)
    return c


def import_tex(name, kind):
    path = f"{D}/Hands/{name}"
    t = unreal.AssetImportTask(); t.filename = f"{TEXDIR}/{name}.png"; t.destination_path = f"{D}/Hands"; t.destination_name = name
    t.automated = True; t.replace_existing = True; t.save = False
    TOOLS.import_asset_tasks([t])
    tx = unreal.load_asset(path)
    tx.set_editor_property("virtual_texture_streaming", False)
    tx.set_editor_property("never_stream", True)          # fully resident: the path tracer does not request higher mips of streamed textures
    if kind == "normal":
        tx.set_editor_property("srgb", False); tx.set_editor_property("flip_green_channel", False)
        tx.set_editor_property("compression_settings", unreal.TextureCompressionSettings.TC_NORMALMAP)
        tx.set_editor_property("lod_group", unreal.TextureGroup.TEXTUREGROUP_CHARACTER_NORMAL_MAP)
    else:
        tx.set_editor_property("srgb", False)
        tx.set_editor_property("compression_settings", unreal.TextureCompressionSettings.TC_BC7)
        tx.set_editor_property("lod_group", unreal.TextureGroup.TEXTUREGROUP_CHARACTER)
    EAL.save_asset(path)
    log("hand tex", name, tx.blueprint_get_size_x(), tx.blueprint_get_size_y())
    return tx


def hand_base(p, src, tex):
    path = f"{D}/{p}/M_LK_Body_Hands"
    if EAL.does_asset_exist(path): EAL.delete_asset(path)
    m = EAL.duplicate_asset(src.get_path_name().split(".")[0], path)
    out = MEL.get_material_property_input_node(m, unreal.MaterialProperty.MP_MATERIAL_ATTRIBUTES)
    on = MEL.get_material_property_input_node_output_name(m, unreal.MaterialProperty.MP_MATERIAL_ATTRIBUTES) or ""
    X = 2200
    brk = E(m, unreal.MaterialExpressionBreakMaterialAttributes, X, 0)
    MEL.connect_material_expressions(out, on, brk, "")
    mk = E(m, unreal.MaterialExpressionMakeMaterialAttributes, X + 1400, 0)
    shrink = SHRINK.get(p)
    passed = [q for q in PINS if q not in CHANGED and not (shrink and q == "WorldPositionOffset") and MEL.connect_material_expressions(brk, q, mk, q)]
    if shrink:
        t = unreal.AssetImportTask(); t.filename = shrink[0]; t.destination_path = f"{D}/{p}"; t.destination_name = "T_LK_SleeveShrink"
        t.automated = True; t.replace_existing = True; t.save = False; TOOLS.import_asset_tasks([t])
        st = unreal.load_asset(f"{D}/{p}/T_LK_SleeveShrink"); st.set_editor_property("srgb", False)
        st.set_editor_property("compression_settings", unreal.TextureCompressionSettings.TC_DEFAULT); EAL.save_asset(st.get_path_name())
        tc2 = E(m, unreal.MaterialExpressionTextureCoordinate, X, 1300)
        sm = E(m, unreal.MaterialExpressionTextureSampleParameter2D, X + 200, 1300, parameter_name="SleeveShrinkMask", texture=st)
        sm.set_editor_property("sampler_type", unreal.MaterialSamplerType.SAMPLERTYPE_LINEAR_COLOR)
        sm.set_editor_property("mip_value_mode", unreal.TextureMipValueMode.TMVM_MIP_LEVEL)
        z = E(m, unreal.MaterialExpressionConstant, X, 1400, r=0.0); MEL.connect_material_expressions(z, "", sm, "MipValue")
        MEL.connect_material_expressions(tc2, "", sm, "UVs")
        vn = E(m, unreal.MaterialExpressionVertexNormalWS, X + 200, 1500)
        sa = E(m, unreal.MaterialExpressionScalarParameter, X + 200, 1560, parameter_name="SleeveShrink", default_value=shrink[1])
        wpo = custom(m, X + 900, 900, "return WPO - VN * Amount * M.r;", ["WPO", "VN", "Amount", "M"], desc="LK sleeve shrink")
        for pin, (src_, out_) in {"WPO": (brk, "WorldPositionOffset"), "VN": (vn, ""), "Amount": (sa, ""), "M": (sm, "RGBA")}.items():
            MEL.connect_material_expressions(src_, out_, wpo, pin)
        if not MEL.connect_material_expressions(wpo, "", mk, "WorldPositionOffset"): log("WARNING pin WPO")
        log("sleeve shrink", p, shrink)
    # band UV and the three samples
    tc = E(m, unreal.MaterialExpressionTextureCoordinate, X, 900)
    buv = custom(m, X + 200, 900, "float2 f = frac(UV); return float2(f.x, f.y * 2.0);", ["UV"], unreal.CustomMaterialOutputType.CMOT_FLOAT2, "LK hand band uv")
    MEL.connect_material_expressions(tc, "", buv, "UV")
    w = custom(m, X + 200, 1000, "return (frac(UV.y) < 0.5 ? 1.0 : 0.0) * Amount;", ["UV", "Amount"], unreal.CustomMaterialOutputType.CMOT_FLOAT1, "LK hand weight")
    MEL.connect_material_expressions(tc, "", w, "UV")
    amt = E(m, unreal.MaterialExpressionScalarParameter, X, 1100, parameter_name="HandAmount", default_value=1.0)
    MEL.connect_material_expressions(amt, "", w, "Amount")
    S = {}
    for i, (k, t, st) in enumerate((("BC", tex["BC"], unreal.MaterialSamplerType.SAMPLERTYPE_LINEAR_COLOR),
                                     ("N", tex["N"], unreal.MaterialSamplerType.SAMPLERTYPE_NORMAL),
                                     ("M", tex["M"], unreal.MaterialSamplerType.SAMPLERTYPE_LINEAR_COLOR))):
        s = E(m, unreal.MaterialExpressionTextureSampleParameter2D, X + 450, 800 + 260 * i, parameter_name=f"Hand{k}", texture=t)
        s.set_editor_property("sampler_type", st)
        MEL.connect_material_expressions(buv, "", s, "UVs"); S[k] = s
    def par(name, v, y):
        if isinstance(v, tuple):
            return E(m, unreal.MaterialExpressionVectorParameter, X + 450, y, parameter_name=name, default_value=unreal.LinearColor(v[0], v[1], v[2], 1))
        return E(m, unreal.MaterialExpressionScalarParameter, X + 450, y, parameter_name=name, default_value=float(v))
    pN = par("HandNormal", 1.0, 1700); pR = par("HandRough", 1.0, 1760); pS = par("HandSSS", 1.0, 1820); pC = par("HandCavity", 1.0, 1880)
    pNS = par("NailSpecular", 0.62, 1940); pW = par("HandWhite", (0.72, 0.66, 0.58), 2000); pAC = par("HandCavityAlbedo", 0.45, 2060)
    def wire(node, pairs):
        for pin, (src_, out_) in pairs.items(): MEL.connect_material_expressions(src_, out_, node, pin)
    bc = custom(m, X + 900, -200, """float3 mul = lerp(float3(1, 1, 1), HBC.rgb * 2.0, W);
float3 c = Base * mul;
c = lerp(c, White, saturate(HM.a * W));
c *= lerp(1.0, HM.g, W * CavA);
return c;""", ["Base", "HBC", "HM", "W", "White", "CavA"], desc="LK hand albedo")
    wire(bc, {"Base": (brk, "BaseColor"), "HBC": (S["BC"], "RGBA"), "HM": (S["M"], "RGBA"), "W": (w, ""), "White": (pW, ""), "CavA": (pAC, "")})
    nn = custom(m, X + 900, 0, """float3 d = normalize(lerp(float3(0, 0, 1), HN, saturate(W * K)));
float3 b = N;
return normalize(float3(b.xy + d.xy, b.z * d.z));""", ["N", "HN", "W", "K"], desc="LK hand normal (whiteout)")
    wire(nn, {"N": (brk, "Normal"), "HN": (S["N"], "RGB"), "W": (w, ""), "K": (pN, "")})
    ro = custom(m, X + 900, 200, "return saturate(Rough * lerp(1.0, HM.r * 2.0, W * K));", ["Rough", "HM", "W", "K"], unreal.CustomMaterialOutputType.CMOT_FLOAT1, "LK hand roughness")
    wire(ro, {"Rough": (brk, "Roughness"), "HM": (S["M"], "RGBA"), "W": (w, ""), "K": (pR, "")})
    sp = custom(m, X + 900, 400, "float s = Spec * lerp(1.0, HM.g, W * K); return lerp(s, NailSpec, saturate(HBC.a * W));", ["Spec", "HM", "HBC", "W", "K", "NailSpec"],
                unreal.CustomMaterialOutputType.CMOT_FLOAT1, "LK hand specular")
    wire(sp, {"Spec": (brk, "Specular"), "HM": (S["M"], "RGBA"), "HBC": (S["BC"], "RGBA"), "W": (w, ""), "K": (pC, ""), "NailSpec": (pNS, "")})
    op = custom(m, X + 900, 600, "return Op * lerp(1.0, HM.b, W * K);", ["Op", "HM", "W", "K"], unreal.CustomMaterialOutputType.CMOT_FLOAT1, "LK hand subsurface")
    wire(op, {"Op": (brk, "Opacity"), "HM": (S["M"], "RGBA"), "W": (w, ""), "K": (pS, "")})
    ao = custom(m, X + 900, 700, "return AO * lerp(1.0, HM.g, W * K);", ["AO", "HM", "W", "K"], unreal.CustomMaterialOutputType.CMOT_FLOAT1, "LK hand AO")
    wire(ao, {"AO": (brk, "AmbientOcclusion"), "HM": (S["M"], "RGBA"), "W": (w, ""), "K": (pC, "")})
    for pin, node in (("BaseColor", bc), ("Normal", nn), ("Roughness", ro), ("Specular", sp), ("Opacity", op), ("AmbientOcclusion", ao)):
        if not MEL.connect_material_expressions(node, "", mk, pin): log("WARNING pin", pin)
    MEL.connect_material_property(mk, "", unreal.MaterialProperty.MP_MATERIAL_ATTRIBUTES)
    MEL.recompile_material(m); EAL.save_asset(path)
    log("hand base", path, "passed", passed)
    return m


def bp_comp(bp, name):
    for h in SDS.k2_gather_subobject_data_for_blueprint(bp):
        o = unreal.SubobjectDataBlueprintFunctionLibrary.get_object(SDS.k2_find_subobject_data_from_handle(h))
        if o and o.get_name().replace("_GEN_VARIABLE", "") == name: return o
    return None


def body_slots(skm):
    return [i for i, s in enumerate(skm.materials) if s.material_interface and "Body" in s.material_interface.get_name()]


try:
    undo = os.environ.get("LK_UNDO")
    if undo:
        U = json.load(open(undo)); R["undo_of"] = undo
        for p, rec in U["players"].items():
            bp = unreal.load_asset(f"{ROOT}/built/MHC_{p}/{SCENE_BP[p]}"); body = bp_comp(bp, "Body")
            body.set_editor_property("override_materials", [unreal.load_asset(x) if x else None for x in rec["bp_override_before"]])
            unreal.BlueprintEditorLibrary.compile_blueprint(bp); EAL.save_asset(bp.get_path_name(), only_if_is_dirty=False)
        unreal.EditorLoadingAndSavingUtils.load_map("/Game/DT/Maps/DT_Main")
        for a in unreal.get_editor_subsystem(unreal.EditorActorSubsystem).get_all_level_actors():
            for p, rec in U["players"].items():
                if a.get_actor_label() == rec.get("actor"):
                    b = next(c for c in a.get_components_by_class(unreal.SkeletalMeshComponent) if c.get_name() == "Body")
                    for i, x in zip(rec["slots"], rec["actor_before"]): b.set_material(i, unreal.load_asset(x) if x else None)
        unreal.EditorLoadingAndSavingUtils.save_dirty_packages(True, True)
        log("LOOK HANDS OK (undo)", undo); raise SystemExit
    tex = {"BC": import_tex("T_LK_Hand_BC", "color"), "N": import_tex("T_LK_Hand_N", "normal"), "M": import_tex("T_LK_Hand_M", "color")}
    R["players"] = {}
    for p in PLAYERS:
        src = unreal.load_asset(f"{ROOT}/{p}/cloth/mat/M_Body_Clothed")
        leaf = unreal.load_asset(f"{ROOT}/{p}/cloth/mat/MI_Body_Clothed_VT")
        chain = [leaf]
        while isinstance(chain[-1], unreal.MaterialInstance): chain.append(chain[-1].get_editor_property("parent"))
        if chain[-1] != src: log("WARNING body chain base", chain[-1].get_path_name(), "!=", src.get_path_name())
        base = hand_base(p, chain[-1], tex)
        parent = base
        for k, inst in reversed(list(enumerate(chain[:-1]))):
            nm = "MI_LK_Body" if k == 0 else f"MI_LK_Body_p{k}"
            dst = f"{D}/{p}/{nm}"
            if EAL.does_asset_exist(dst): EAL.delete_asset(dst)
            d = EAL.duplicate_asset(inst.get_path_name().split(".")[0], dst)
            MEL.set_material_instance_parent(d, parent); MEL.update_material_instance(d); EAL.save_asset(dst); parent = d
        R["players"][p] = {"mi": parent.get_path_name(), "chain": [c.get_path_name() for c in chain]}
        log("hands mi", p, R["players"][p])
    if os.environ.get("LK_ASSIGN", "0") == "1":
        for p in PLAYERS:
            bp = unreal.load_asset(f"{ROOT}/built/MHC_{p}/{SCENE_BP[p]}"); body = bp_comp(bp, "Body")
            skm = body.get_editor_property("skeletal_mesh_asset")
            ov = list(body.get_editor_property("override_materials")) or [None] * len(skm.materials)
            ov += [None] * (len(skm.materials) - len(ov))
            R["players"][p]["bp_override_before"] = [o.get_path_name() if o else None for o in ov]
            slots = [i for i in range(len(skm.materials)) if (ov[i] and "Body" in ov[i].get_name()) or (skm.materials[i].material_interface and "Body" in skm.materials[i].material_interface.get_name())]
            mi = unreal.load_asset(R["players"][p]["mi"])
            for i in slots: ov[i] = mi
            body.set_editor_property("override_materials", ov)
            unreal.BlueprintEditorLibrary.compile_blueprint(bp); EAL.save_asset(bp.get_path_name(), only_if_is_dirty=False)
            R["players"][p]["slots"] = slots
            log("hands bp", p, SCENE_BP[p], slots)
        unreal.EditorLoadingAndSavingUtils.load_map("/Game/DT/Maps/DT_Main")
        for a in unreal.get_editor_subsystem(unreal.EditorActorSubsystem).get_all_level_actors():
            cn = a.get_class().get_name()
            p = next((q for q in PLAYERS if cn.startswith(SCENE_BP[q] + "_C")), None)
            if p is None: continue
            b = next((c for c in a.get_components_by_class(unreal.SkeletalMeshComponent) if c.get_name() == "Body"), None)
            if b is None: continue
            sl = R["players"][p]["slots"]
            R["players"][p]["actor"] = a.get_actor_label()
            R["players"][p]["actor_before"] = [b.get_material(i).get_path_name() if b.get_material(i) else None for i in sl]
            for i in sl: b.set_material(i, unreal.load_asset(R["players"][p]["mi"]))
            R["players"][p]["actor_after"] = [b.get_material(i).get_name() for i in sl]
            log("hands actor", a.get_actor_label(), R["players"][p]["actor_before"], "->", R["players"][p]["actor_after"])
        unreal.EditorLoadingAndSavingUtils.save_dirty_packages(True, True)
    fn = f"{TEXDIR}/ue_hands_{R['stamp']}.json"; json.dump(R, open(fn, "w"), indent=1)
    log("LOOK HANDS OK", fn)
except SystemExit:
    pass
except Exception:
    log("LOOK HANDS FAILED", traceback.format_exc(), json.dumps(R)[:2000])

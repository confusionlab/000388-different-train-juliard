"""Install the land outside the train into DT_Main (inside Unreal; land.ps1 land_install.py [-Project lab|mh] -Set "LAND_STAGES=...").

Stages (LAND_STAGES, default all): textures, meshes, materials, level, sequences.
  textures   Poly Haven maps -> /Game/Land/Tex (+ Veg/), the field map (uncompressed, nearest)
  meshes     land FBX (bl_land_build.py) -> /Game/Land/Mesh (Nanite except wires / water), vegetation FBX (bl_land_assets.py) -> /Game/Land/Veg
  materials  land_materials.py; slot -> instance assignment on every mesh
  level      sublevel DT_Land: Land_Rig (moved by the sequences) with terrain, track, poles, wires, fences, structures as attached actors,
             vegetation and prototypes as instanced static meshes; the coach's underframe (world, not on the rig). The old picture
             cards (Ext_* and Ground in the look sublevels) are hidden (not deleted; list in <work>/hidden_cards.json).
  sequences  every /Game/DT/Seq/SEQ_*: transform track on Land_Rig, x from +HALF (frame 0) to -HALF (last frame), linear.
Rerun `sequences` after any `dt.ps1 build -Stages sequences` (it rebuilds the master sequences without the land track).
"""
import glob, json, os, sys, traceback, random
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import unreal
from land_common import *
import land_materials as LM

FBX = WORK + "/fbx"
PLAN = WORK + "/plan"
CFGJ = json.load(open(os.path.join(HERE, "land_assets.json")))
DL = CFGJ["dl"]
STAGES = set(os.environ.get("LAND_STAGES", "textures,meshes,materials,level,sequences").split(","))
TEX = ROOT + "/Tex"
MESH = ROOT + "/Mesh"
VEG = ROOT + "/Veg"
VEGM = json.load(open(FBX + "/veg/veg_manifest.json"))
BM = json.load(open(FBX + "/build_manifest.json"))
PL = json.load(open(PLAN + "/plan.json"))
META = PL["meta"]


def stage_textures():
    for tid in CFGJ["textures"]:
        for mp in ("diff", "nor_gl", "arm"):
            f = f"{DL}/{tid}/{tid}_{mp}.jpg"
            if os.path.exists(f):
                import_texture(f, TEX, srgb=(mp == "diff"), normal=(mp == "nor_gl"))
    for aid in CFGJ["models"]:
        for f in glob.glob(f"{DL}/{aid}/textures/*"):
            b = os.path.basename(f).lower()
            import_texture(f, TEX + "/Veg", srgb=("diff" in b), normal=("nor" in b))
    import_texture(PLAN + "/land_white_linear.png", TEX, srgb=False)   # default of the linear texture parameters (ARM, cut-out)
    t = import_texture(PLAN + "/fieldmap.png", TEX, srgb=False)
    t.set_editor_property("compression_settings", unreal.TextureCompressionSettings.TC_VECTOR_DISPLACEMENTMAP)
    t.set_editor_property("filter", unreal.TextureFilter.TF_NEAREST)
    t.set_editor_property("mip_gen_settings", unreal.TextureMipGenSettings.TMGS_NO_MIPMAPS)
    t.set_editor_property("srgb", False)
    t.set_editor_property("never_stream", True)
    save(t)
    log("textures imported")


def mesh_path(fbx, folder):
    return f"{folder}/{os.path.splitext(os.path.basename(fbx))[0]}"


def stage_meshes():
    nonan = set(BM.get("nonanite", []))
    files = BM["terrain"] + BM["track"] + BM["line"] + BM["fences"] + list(BM["protos"].values()) + BM["structs"] + BM["under"]
    for f in files:
        if not f:
            continue
        import_mesh(f, MESH, nanite=os.path.basename(f) not in nonan)
    for name, v in VEGM.items():
        import_mesh(v["fbx"], VEG, nanite=True, foliage=True)
    log("meshes imported", len(files), "+", len(VEGM), "vegetation")


def assign(mesh, mats):
    sm = mesh.get_editor_property("static_materials")
    for i, s in enumerate(sm):
        n = str(s.get_editor_property("material_slot_name"))
        mi = mats.get(n)
        if mi is None:
            log("!! no material for slot", n, "on", mesh.get_name())
            continue
        mesh.set_material(i, mi)
    save(mesh)


def stage_materials():
    pbr = LM.m_pbr(); fol = LM.m_foliage(); water = LM.m_water()
    terr = LM.m_terrain(load(TEX + "/fieldmap"))
    mats = LM.slot_materials(pbr, water, terr)
    vm = LM.veg_materials(fol, pbr, VEGM, DL)
    g = vm["grass_medium_02"]                          # standing wheat: the dry grass clumps, gold
    LM.instance("MI_LandWheat", fol, dict(SSS=0.5, Desat=0.9, Bright=1.25), dict(Tint=(1.0, 0.78, 0.40)),
                {k: MEL.get_material_instance_texture_parameter_value(g, k) for k in ("BaseTex", "NormalTex", "ARMTex", "AlphaTex")})
    for p in EAL.list_assets(MESH, recursive=False):
        m = unreal.load_asset(p.split(".")[0])
        if isinstance(m, unreal.StaticMesh):
            assign(m, mats)
    for p in EAL.list_assets(VEG, recursive=False):
        m = unreal.load_asset(p.split(".")[0])
        if isinstance(m, unreal.StaticMesh):
            assign(m, vm)
    log("materials assigned")


def attach_mesh(label, mesh, rig, folder):
    a = EAS.spawn_actor_from_class(unreal.StaticMeshActor, V(0, 0, 0), R(0, 0, 0))
    a.set_actor_label(label)
    a.set_folder_path(folder)
    c = a.static_mesh_component
    c.set_editor_property("mobility", unreal.ComponentMobility.MOVABLE)
    c.set_static_mesh(mesh)
    if rig is not None:
        a.attach_to_actor(rig, "", unreal.AttachmentRule.KEEP_WORLD, unreal.AttachmentRule.KEEP_WORLD, unreal.AttachmentRule.KEEP_WORLD, False)
    return a


VEG_KINDS = {
    "tree_small_02": ["tree_small_02"],
    "island_tree_01": ["island_tree_01"],
    "fir": ["fir_tree_01_a", "fir_tree_01_b", "fir_tree_01_c"],
    "grass_a": ["grass_medium_01_tall_a", "grass_medium_01_tall_b", "grass_medium_01_tall_c", "grass_medium_01_mid_a", "grass_medium_01_mid_b",
                "grass_medium_01_large_a", "grass_medium_01_large_b", "grass_medium_01_large_c"],
    "grass_b": ["grass_medium_02_a", "grass_medium_02_b", "grass_medium_02_c", "grass_medium_02_d", "grass_medium_02_e"],
    "nettle": ["nettle_plant_tall_a", "nettle_plant_tall_b", "nettle_plant_medium_a", "nettle_plant_medium_b"],
    "shrub_04": ["shrub_04"],
    "wheat": ["grass_medium_02_c", "grass_medium_02_d", "grass_medium_02_e", "grass_medium_02_b"],
}
OVERRIDE = {"wheat": ROOT + "/Mat/MI_LandWheat"}       # kinds drawn with another material than their mesh's


def hide_cards(world):
    hidden = []
    for a in EAS.get_all_level_actors():
        l = a.get_actor_label()
        if l.startswith("Ext_") or l == "Ground":
            a.modify()                                    # marks the look sublevel dirty, so the save below keeps it
            a.set_actor_hidden_in_game(True)
            a.set_is_temporarily_hidden_in_editor(True)
            try:
                a.root_component.set_visibility(False, True)
            except Exception:
                pass
            hidden.append(l)
    json.dump(hidden, open(WORK + "/hidden_cards.json", "w"), indent=1)
    log("old picture cards hidden:", len(hidden))


def stage_level():
    world = main_world()
    land_level(world)
    old = level_actors()
    for a in old:
        EAS.destroy_actor(a)
    log("DT_Land cleared:", len(old), "actors")
    rig = spawn_rig()
    n = 0
    for grp in ("terrain", "track", "line", "fences", "structs"):
        for f in BM[grp]:
            m = load(mesh_path(f, MESH))
            attach_mesh("Land_" + m.get_name(), m, rig, "Land/" + grp)
            n += 1
    for f in BM["under"]:
        m = load(mesh_path(f, MESH))
        attach_mesh("Coach_" + m.get_name(), m, None, "Land/under")
    # prototypes (yaw only) and vegetation as instanced static meshes
    by = {}
    for p in PL["protos"]:
        if p["proto"] == "pole":
            continue
        by.setdefault(p["proto"], []).append(xf(p["x"], p["y"], p["z"], p["yaw"], p["s"]))
    for name, tr in by.items():
        ism_actor("LandP_" + name, load(f"{MESH}/P_{name}"), tr, rig, "Land/protos")
    rnd = random.Random(5)
    for kind, inst in PL["instances"].items():
        if kind == "shock":
            ism_actor("LandV_shock", load(f"{MESH}/P_shock"), [xf(q[0], q[1], q[2] - 0.05, q[3], q[4], q[5], q[6]) for q in inst], rig, "Land/veg")
            continue
        vars_ = VEG_KINDS[kind]
        buckets = {v: [] for v in vars_}
        for q in inst:
            v = vars_[rnd.randrange(len(vars_))]
            buckets[v].append(xf(q[0], q[1], q[2] - 0.08, q[3], q[4], q[5], q[6]))
        for v, tr in buckets.items():
            if tr:
                a, c = ism_actor(f"LandV_{kind}_{v}" if kind in OVERRIDE else "LandV_" + v, load(f"{VEG}/{v}"), tr, rig, "Land/veg")
                if kind in OVERRIDE:
                    c.set_material(0, load(OVERRIDE[kind]))
    log("DT_Land:", n, "mesh actors,", len(by), "prototype ISMs, vegetation", {k: len(v) for k, v in PL["instances"].items()})
    hide_cards(world)
    LES.set_current_level_by_name("DT_Main")
    LES.save_all_dirty_levels()
    unreal.EditorLoadingAndSavingUtils.save_dirty_packages(True, True)
    log("levels saved")


def look_land(key, default):
    """per look value of looks.json exterior.<key> (a look's 'pathtraced' block overrides it for <Look>_PT)"""
    looks = json.load(open(os.path.join(HERE, "..", "looks.json")))
    out = {}
    for k, v in looks.items():
        if k.startswith("_"):
            continue
        g = v.get("exterior", {}).get(key, default)
        out[k] = g
        out[k + "_PT"] = v.get("pathtraced", {}).get("exterior", {}).get(key, g)
    return out


def stage_sequences():
    glow = look_land("land_glow", 0.0)
    alb = look_land("land_albedo", 1.0)
    mpc = load(ROOT + "/Mat/MPC_Land")
    LES.load_level(MAIN)
    rig = [a for a in EAS.get_all_level_actors() if a.get_actor_label() == "Land_Rig"]
    if not rig:
        raise RuntimeError("Land_Rig not found (run the level stage)")
    rig = rig[0]
    half = META["half"] * 100.0
    made = []
    for p in EAL.list_assets(SEQ, recursive=False):
        seq = unreal.load_asset(p.split(".")[0])
        if not isinstance(seq, unreal.LevelSequence) or not seq.get_name().startswith("SEQ_"):
            continue
        n = seq.get_playback_end()
        for b in seq.get_bindings():
            if str(b.get_display_name()) == "Land_Rig":
                b.remove()
        b = seq.add_possessable(rig)
        t = b.add_track(unreal.MovieScene3DTransformTrack)
        s = t.add_section()
        s.set_range(0, n)
        ch = s.get_all_channels()
        # the land moves the full travel over the clip length the land plan was made for (FRAMES), at the train speed
        f = META["frames"]
        ch[0].add_key(unreal.FrameNumber(0), half, interpolation=unreal.MovieSceneKeyInterpolation.LINEAR)
        ch[0].add_key(unreal.FrameNumber(f), -half, interpolation=unreal.MovieSceneKeyInterpolation.LINEAR)
        for k in range(1, 9):
            ch[k].set_default(1.0 if k >= 6 else 0.0)
        # the look's exterior glow (MPC_Land.Glow), constant over the sequence
        for t in seq.get_master_tracks() if hasattr(seq, "get_master_tracks") else seq.get_tracks():
            if isinstance(t, unreal.MovieSceneMaterialParameterCollectionTrack):
                seq.remove_track(t) if hasattr(seq, "remove_track") else seq.remove_master_track(t)
        look = seq.get_name()[4:].rsplit("_", 1)[0]
        mt = seq.add_track(unreal.MovieSceneMaterialParameterCollectionTrack)
        mt.set_editor_property("mpc", mpc)
        ms = mt.add_section()
        ms.set_range(0, n)
        ms.add_scalar_parameter_key("Glow", unreal.FrameNumber(0), float(glow.get(look, 0.0)))
        ms.add_scalar_parameter_key("Albedo", unreal.FrameNumber(0), float(alb.get(look, 1.0)))
        save(seq)
        made.append(f"{seq.get_name()} (glow {glow.get(look, 0.0)}, albedo {alb.get(look, 1.0)})")
    log("land track in", len(made), "sequences:", made)


try:
    log("INSTALL start", os.environ.get("LAND_PROJECT"), sorted(STAGES))
    for st, fn in (("textures", stage_textures), ("meshes", stage_meshes), ("materials", stage_materials), ("level", stage_level), ("sequences", stage_sequences)):
        if st in STAGES:
            fn()
    log("INSTALL OK")
except Exception:
    log("INSTALL FAILED\n" + traceback.format_exc())

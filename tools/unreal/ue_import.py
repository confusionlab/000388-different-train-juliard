"""Stage `import`: textures, coach meshes, players (skeletal mesh + animation), audio -> /Game/DT."""
import glob
import json
import os

import unreal

from dt_common import CFG, ROOT, SRC, EAL, exists, import_files, load, log, save, state, texture


def import_textures():
    ct = CFG["coach_tex"]
    for f in sorted(glob.glob(ct + "/*_albedo.png")):
        texture(f, ROOT + "/Tex/Coach", "color")
    for f in sorted(glob.glob(ct + "/*_nr.png")):
        texture(f, ROOT + "/Tex/Coach", "masks")
    texture(ct + "/ext_far.png", ROOT + "/Tex/Coach", "color")
    texture(ct + "/ext_mid.png", ROOT + "/Tex/Coach", "alpha")
    texture(ct + "/ext_near.png", ROOT + "/Tex/Coach", "alpha")
    texture(ct + "/glass_dust.png", ROOT + "/Tex/Coach", "masks")
    g = SRC + "/gen"
    for n in ("T_SkinDetail_N", "T_ClothDetail_N", "T_PileDetail_N"):
        texture(f"{g}/{n}.png", ROOT + "/Tex/Gen", "normal")
    texture(g + "/T_Wear.png", ROOT + "/Tex/Gen", "masks")
    texture(g + "/T_White.png", ROOT + "/Tex/Gen", "color")
    texture(g + "/T_Black.png", ROOT + "/Tex/Gen", "masks")
    for f in sorted(glob.glob(g + "/fix_*_albedo.jpg")):
        texture(f, ROOT + "/Tex/Players", "color")
    for f in sorted(glob.glob(g + "/mask_*.png")):
        texture(f, ROOT + "/Tex/Players", "masks")
    for f in sorted(glob.glob(SRC + "/players/tex/*")):
        kind = "color" if "_albedo" in f else "normal" if "_normal" in f else "masks"
        texture(f, ROOT + "/Tex/Players", kind, flip_green=True)      # glTF normals are OpenGL (+Y)
    log("textures imported")


def import_coach():
    fbx = SRC + "/coach/coach.fbx"
    man = json.load(open(SRC + "/coach/coach_manifest.json"))
    dest = ROOT + "/Coach"
    mt = os.path.getmtime(fbx)
    names = ["coach_" + k for k in man["objects"]]     # the FBX importer prefixes the file name
    if state().get("coach_fbx") == mt and all(exists(f"{dest}/{n}") for n in names):
        log("coach up to date")
        return
    ui = unreal.FbxImportUI()
    ui.set_editor_properties(dict(import_mesh=True, import_as_skeletal=False, import_materials=False, import_textures=False,
                                  import_animations=False, mesh_type_to_import=unreal.FBXImportType.FBXIT_STATIC_MESH,
                                  automated_import_should_detect_type=False))
    d = ui.static_mesh_import_data
    d.set_editor_properties(dict(combine_meshes=False, generate_lightmap_u_vs=False, auto_generate_collision=False,
                                 normal_import_method=unreal.FBXNormalImportMethod.FBXNIM_IMPORT_NORMALS,
                                 vertex_color_import_option=unreal.VertexColorImportOption.REPLACE,
                                 remove_degenerates=False, build_nanite=False, import_uniform_scale=100.0,
                                 convert_scene=True, transform_vertex_to_absolute=True, bake_pivot_in_vertex=False))
    res = import_files([fbx], dest, options=ui, factory=unreal.FbxFactory())
    log("coach imported:", len(res[0]), "assets")
    missing = [n for n in names if not exists(f"{dest}/{n}")]
    if missing:
        raise RuntimeError("coach meshes missing after import: " + ", ".join(missing[:8]))
    # axis check: where did Blender's +y go? (a bench on the far side has its centre at y < 0)
    n = next(k for k in names if k.startswith("coach_SM_bench_far"))
    b = load(f"{dest}/{n}").get_bounds()
    c = man["objects"][n[6:]]["center"]
    sy = b.origin.y / (c[1] * 100.0)             # expect -1: Blender +y -> Unreal -y
    sx = b.origin.x / (c[0] * 100.0) if abs(c[0]) > 0.2 else 1.0
    log("coach axis check: unreal x = %.3f * blender x, unreal y = %.3f * blender y, z %.1f vs %.1f" % (sx, sy, b.origin.z, c[2] * 100))
    state({"coach_fbx": mt, "coach_y_sign": -1 if sy < 0 else 1, "coach_x_sign": -1 if sx < 0 else 1})


def import_players():
    done = state().get("players", {})
    for p in CFG["players"]:
        fbx = f"{SRC}/players/{p}.fbx"
        dest = f"{ROOT}/Players/{p}"
        mt = os.path.getmtime(fbx)
        if done.get(p, {}).get("mtime") == mt and exists(done[p].get("mesh", "/x")) and exists(done[p].get("anim", "/x")):
            log("player up to date:", p)
            continue
        if EAL.does_directory_exist(dest):                  # a clean import: importing over an existing mesh only reimports the mesh
            EAL.delete_directory(dest)
        ui = unreal.FbxImportUI()
        ui.set_editor_properties(dict(import_mesh=True, import_as_skeletal=True, import_materials=False, import_textures=False,
                                      import_animations=True, mesh_type_to_import=unreal.FBXImportType.FBXIT_SKELETAL_MESH,
                                      automated_import_should_detect_type=False, create_physics_asset=False, skeleton=None))
        ui.skeletal_mesh_import_data.set_editor_properties(dict(
            normal_import_method=unreal.FBXNormalImportMethod.FBXNIM_IMPORT_NORMALS, import_morph_targets=False,
            import_meshes_in_bone_hierarchy=False, use_t0_as_ref_pose=False, preserve_smoothing_groups=True,
            convert_scene=True, import_uniform_scale=100.0, update_skeleton_reference_pose=False))
        ui.anim_sequence_import_data.set_editor_properties(dict(
            import_bone_tracks=True, animation_length=unreal.FBXAnimationLengthImportType.FBXALIT_EXPORTED_TIME,
            use_default_sample_rate=False, custom_sample_rate=CFG["anim_fps"], remove_redundant_keys=False,
            import_custom_attribute=False, convert_scene=True, snap_to_closest_frame_boundary=True))
        res = import_files([fbx], dest, options=ui, factory=unreal.FbxFactory())[0]
        EAL.save_directory(dest, only_if_is_dirty=False, recursive=True)   # the task saves the mesh only
        found = {}
        for a in EAL.list_assets(dest, recursive=False):
            o = unreal.load_asset(a)
            for cls, key in ((unreal.SkeletalMesh, "mesh"), (unreal.AnimSequence, "anim"), (unreal.Skeleton, "skeleton")):
                if isinstance(o, cls):
                    found[key] = a.split(".")[0]
        if "mesh" not in found or "anim" not in found:
            raise RuntimeError(f"player import incomplete for {p}: {res} -> {found}")
        mesh = load(found["mesh"])
        anim = load(found["anim"])
        b = mesh.get_bounds()
        nf = anim.get_editor_property("number_of_sampled_keys") if hasattr(anim, "number_of_sampled_keys") else -1
        found.update(mtime=mt, height_cm=b.box_extent.z * 2, length_s=anim.get_play_length(),
                     slots=[str(m.material_slot_name) for m in mesh.materials])
        log("player", p, found)
        done[p] = found
        state({"players": done})


def import_audio():
    wav = SRC + "/audio/quartet.wav"
    dest = ROOT + "/Audio"
    mt = os.path.getmtime(wav)
    if state().get("audio") == mt and exists(dest + "/quartet"):
        return
    import_files([wav], dest)
    load(dest + "/quartet")
    state({"audio": mt})
    log("audio imported")


def run():
    import_textures()
    import_coach()
    import_players()
    import_audio()

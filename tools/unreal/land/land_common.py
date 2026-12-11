"""Shared helpers of the land scripts that run inside Unreal (land.ps1). Assets under /Game/Land, actors in the sublevel DT_Land."""
import json, os, time
import unreal

HERE = os.path.dirname(os.path.abspath(__file__))
WORK = "T:/unreal/musician/landscape"
LOGF = WORK + "/logs/land.log"
EAL = unreal.EditorAssetLibrary
TOOLS = unreal.AssetToolsHelpers.get_asset_tools()
LES = unreal.get_editor_subsystem(unreal.LevelEditorSubsystem)
EAS = unreal.get_editor_subsystem(unreal.EditorActorSubsystem)
MEL = unreal.MaterialEditingLibrary
V = unreal.Vector
R = unreal.Rotator
ROOT = "/Game/Land"
MAIN = "/Game/DT/Maps/DT_Main"
SUBLEVEL = "DT_Land"
SEQ = "/Game/DT/Seq"
T0 = time.time()


def log(*a):
    s = " ".join(str(x) for x in a)
    unreal.log("[LAND] " + s)
    os.makedirs(os.path.dirname(LOGF), exist_ok=True)
    with open(LOGF, "a", encoding="utf-8") as f:
        f.write(f"[{time.strftime('%m-%d %H:%M:%S')} {time.time() - T0:6.1f}s] {s}\n")


def load(p):
    a = unreal.load_asset(p)
    if a is None:
        raise RuntimeError("missing asset " + p)
    return a


def exists(p):
    return EAL.does_asset_exist(p)


def save(o):
    EAL.save_asset(o if isinstance(o, str) else o.get_path_name(), only_if_is_dirty=False)


def import_tasks(files, dest, options=None):
    tasks = []
    for f in files:
        t = unreal.AssetImportTask()
        t.set_editor_property("filename", f)
        t.set_editor_property("destination_path", dest)
        t.set_editor_property("automated", True)
        t.set_editor_property("replace_existing", True)
        t.set_editor_property("save", True)
        if options is not None:
            t.set_editor_property("options", options)
        tasks.append(t)
    TOOLS.import_asset_tasks(tasks)
    return [list(t.get_editor_property("imported_object_paths")) for t in tasks]


def fbx_static_options(nanite=True, combine=True):
    o = unreal.FbxImportUI()
    o.set_editor_property("import_mesh", True)
    o.set_editor_property("import_as_skeletal", False)
    o.set_editor_property("import_materials", False)
    o.set_editor_property("import_textures", False)
    o.set_editor_property("import_animations", False)
    o.set_editor_property("mesh_type_to_import", unreal.FBXImportType.FBXIT_STATIC_MESH)
    sm = o.get_editor_property("static_mesh_import_data")
    sm.set_editor_property("combine_meshes", combine)
    sm.set_editor_property("generate_lightmap_u_vs", False)
    sm.set_editor_property("auto_generate_collision", False)
    sm.set_editor_property("remove_degenerates", False)
    sm.set_editor_property("build_nanite", nanite)
    sm.set_editor_property("normal_import_method", unreal.FBXNormalImportMethod.FBXNIM_IMPORT_NORMALS_AND_TANGENTS)
    sm.set_editor_property("convert_scene", True)
    sm.set_editor_property("convert_scene_unit", False)
    sm.set_editor_property("import_uniform_scale", 1.0)          # FBX_SCALE_ALL files are already in cm
    return o


def import_mesh(fbx, dest, nanite=True, foliage=False):
    """FBX (metres, one object) -> StaticMesh; Nanite on (foliage: preserve area, so thinned leaves keep their coverage)."""
    paths = import_tasks([fbx], dest, fbx_static_options(nanite))[0]
    meshes = [load(p.split(".")[0]) for p in paths if isinstance(unreal.load_asset(p.split(".")[0]), unreal.StaticMesh)]
    if not meshes:
        raise RuntimeError("no mesh from " + fbx)
    m = meshes[0]
    try:                                                      # long roads / girders: box UVs in metres need full precision
        sms = unreal.get_editor_subsystem(unreal.StaticMeshEditorSubsystem)
        bs = sms.get_lod_build_settings(m, 0)
        bs.set_editor_property("use_full_precision_u_vs", True)
        sms.set_lod_build_settings(m, 0, bs)
    except Exception as e:
        log("full precision UVs skipped:", e)
    if nanite:
        ns = m.get_editor_property("nanite_settings")
        ns.set_editor_property("enabled", True)
        props = [("fallback_relative_error", 0.5 if foliage else 1.0)]
        if foliage:
            try:
                props.append(("shape_preservation", unreal.NaniteShapePreservation.PRESERVE_AREA))
            except Exception:
                props.append(("preserve_area", True))
        for k, v in props:
            try:
                ns.set_editor_property(k, v)
            except Exception as e:
                log("nanite setting", k, "skipped:", e)
        m.set_editor_property("nanite_settings", ns)
        save(m)
    return m


def import_texture(file, dest, srgb=True, normal=False, name=None):
    p = import_tasks([file], dest)[0]
    t = load(p[0].split(".")[0])
    if normal:
        t.set_editor_property("compression_settings", unreal.TextureCompressionSettings.TC_NORMALMAP)
        t.set_editor_property("srgb", False)
        t.set_editor_property("flip_green_channel", False)       # *_nor_gl = OpenGL: UE wants DirectX (green down) -> flip
        t.set_editor_property("flip_green_channel", True)
    elif not srgb:
        t.set_editor_property("compression_settings", unreal.TextureCompressionSettings.TC_MASKS)
        t.set_editor_property("srgb", False)
    save(t)
    return t


def main_world():
    LES.load_level(MAIN)
    return unreal.get_editor_subsystem(unreal.UnrealEditorSubsystem).get_editor_world()


def land_level(world, create=True):
    """the always-loaded sublevel DT_Land of DT_Main (created on first use) -> made current"""
    have = {sl.get_outermost().get_name().split("/")[-1] for sl in unreal.EditorLevelUtils.get_levels(world)}
    if SUBLEVEL not in have:
        if not create:
            return False
        st = unreal.EditorLevelUtils.create_new_streaming_level(unreal.LevelStreamingAlwaysLoaded, f"{ROOT}/Maps/{SUBLEVEL}")
        if st is None:
            raise RuntimeError("could not create sublevel " + SUBLEVEL)
        log("created sublevel", SUBLEVEL)
    if not LES.set_current_level_by_name(SUBLEVEL):
        raise RuntimeError("could not make current " + SUBLEVEL)
    return True


def level_actors(level_name=SUBLEVEL):
    out = []
    for a in EAS.get_all_level_actors():
        try:
            if a.get_level().get_outermost().get_name().split("/")[-1] == level_name:
                out.append(a)
        except Exception:
            pass
    return out


def spawn_rig(label="Land_Rig"):
    a = EAS.spawn_actor_from_class(unreal.StaticMeshActor, V(0, 0, 0), R(0, 0, 0))
    a.set_actor_label(label)
    a.set_folder_path("Land")
    a.static_mesh_component.set_editor_property("mobility", unreal.ComponentMobility.MOVABLE)
    return a


def add_component(actor, cls, name=None):
    """a new component on a level actor (SubobjectDataSubsystem), attached to its root"""
    sds = unreal.get_engine_subsystem(unreal.SubobjectDataSubsystem)
    root = sds.k2_gather_subobject_data_for_instance(actor)[0]
    p = unreal.AddNewSubobjectParams(parent_handle=root, new_class=cls, blueprint_context=None)
    h, fail = sds.add_new_subobject(p)
    if not fail.is_empty():
        raise RuntimeError(f"add component failed: {fail}")
    if name:
        sds.rename_subobject(h, unreal.Text(name))
    return unreal.SubobjectDataBlueprintFunctionLibrary.get_object(unreal.SubobjectDataBlueprintFunctionLibrary.get_data(h))


def ism_actor(label, mesh, transforms, rig=None, folder="Land", cast_shadow=True, cull=None):
    """one actor holding an InstancedStaticMeshComponent with the given transforms (local to the actor), attached to the rig"""
    a = EAS.spawn_actor_from_class(unreal.StaticMeshActor, V(0, 0, 0), R(0, 0, 0))
    a.set_actor_label(label)
    a.set_folder_path(folder)
    a.static_mesh_component.set_editor_property("mobility", unreal.ComponentMobility.MOVABLE)
    c = add_component(a, unreal.InstancedStaticMeshComponent, "ISM")
    c.set_editor_property("mobility", unreal.ComponentMobility.MOVABLE)
    c.set_static_mesh(mesh)
    c.set_editor_property("cast_shadow", cast_shadow)
    if cull:
        c.set_editor_property("instance_end_cull_distance", int(cull))
    c.add_instances(transforms, False, False)
    if rig is not None:
        a.attach_to_actor(rig, "", unreal.AttachmentRule.KEEP_WORLD, unreal.AttachmentRule.KEEP_WORLD, unreal.AttachmentRule.KEEP_WORLD, False)
    return a, c


def xf(x, y, z, yaw=0.0, s=1.0, pitch=0.0, roll=0.0):
    """metres -> Transform in cm"""
    return unreal.Transform(V(x * 100.0, y * 100.0, z * 100.0), R(roll, pitch, yaw), V(s, s, s))


def write_queue(jobs, quality, res, spatial=None, out_txt=WORK + "/render_queue.txt"):
    """mh_render.write_queue (same MRQ settings as every other render of the project) -> our own queue file; the shared
    T:/unreal/metahuman/render_queue.txt is put back as it was."""
    import sys
    sys.path.insert(0, os.path.join(HERE, "..", "metahuman"))
    import mh_render
    shared = mh_render.WORK + "/render_queue.txt"
    before = open(shared).read() if os.path.exists(shared) else None
    q = mh_render.write_queue(jobs, quality, res, spatial=spatial)
    if before is not None:
        open(shared, "w").write(before)
    open(out_txt, "w").write(q)
    log("queue", q, "->", out_txt, len(jobs), "job(s)")
    return q

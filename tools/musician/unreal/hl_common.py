"""Shared helpers of the hands lab (run inside the MH project's editor through tools/unreal/metahuman/mh.ps1; see handslab.ps1).

Paths: config tools/musician/unreal/handslab.json, the job (written by handslab.ps1) in $env:MH_HL_JOB, own log
T:/unreal/musician/unreal/logs/hl.log. Nothing here writes into /Game/MH or /Game/DT (only reads their assets)."""
import json
import math
import os
import sys
import time

import unreal

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.abspath(os.path.join(HERE, "..", "..", ".."))
sys.path.insert(0, os.path.join(REPO, "tools", "unreal", "metahuman"))
import mh_render                                   # noqa: E402  (CVARS / HAIR / TEMPORAL of the MetaHuman renders)

CFG = json.load(open(os.path.join(HERE, "handslab.json")))
WORK = CFG["work"]
JOB = json.load(open(os.environ["MH_HL_JOB"])) if os.environ.get("MH_HL_JOB") else {}
EAL = unreal.EditorAssetLibrary
TOOLS = unreal.AssetToolsHelpers.get_asset_tools()
LES = unreal.get_editor_subsystem(unreal.LevelEditorSubsystem)
EAS = unreal.get_editor_subsystem(unreal.EditorActorSubsystem)
MEL = unreal.MaterialEditingLibrary
V, R = unreal.Vector, unreal.Rotator
T0 = time.time()
os.makedirs(os.path.join(WORK, "logs"), exist_ok=True)
# own log and render-queue file; handslab.ps1 -Project lab gives the separate hands-lab project its own (MH_HL_LOG / MH_HL_QFILE), so a
# lab run and an MH-project run never read each other's lines or queue
HL_LOG = os.environ.get("MH_HL_LOG") or os.path.join(WORK, "logs", "hl.log")


def log(*a):
    s = " ".join(str(x) for x in a)
    unreal.log("[HL] " + s)
    with open(HL_LOG, "a", encoding="utf-8") as f:
        f.write(f"[{time.strftime('%m-%d %H:%M:%S')} {time.time() - T0:6.1f}s] {s}\n")


def character(name):
    """BP + body mesh of one of the four characters (handslab.json "characters", else the MetaHuman build layout /Game/MH/built/MHC_<name>)."""
    c = dict(CFG["characters"].get(name, {}))
    c["name"] = name
    c.setdefault("bp", f"/Game/MH/built/MHC_{name}/BP_MHC_{name}")
    c.setdefault("body_mesh", f"/Game/MH/built/MHC_{name}/Body/SKM_MHC_{name}_BodyMesh")
    return c


def delete(path):
    if EAL.does_asset_exist(path):
        if not EAL.delete_asset(path):
            log("could not delete", path)


# ------------------------------------------------------------------------------------------------ anim JSON -> AnimSequence
def import_anim(json_path, dest, name, mesh_path):
    """The motion bake / retarget anim JSON (UE local bone transforms per frame, cm, quaternion xyzw; bl_retarget.py format) ->
    AnimSequence dest/name on the body mesh's skeleton. Same method as tools/unreal/metahuman/ue_anim.py (root keyed at the origin,
    linear interpolation, the mesh as retarget source so the keyed pelvis translation is used as it is)."""
    d = json.load(open(json_path))
    mesh = unreal.load_asset(mesh_path)
    if mesh is None:
        raise RuntimeError("missing body mesh " + mesh_path)
    delete(f"{dest}/{name}")
    fac = unreal.AnimSequenceFactory()
    fac.set_editor_property("target_skeleton", mesh.skeleton)
    try:
        fac.set_editor_property("preview_skeletal_mesh", mesh)
    except Exception:
        pass
    seq = TOOLS.create_asset(name, dest, unreal.AnimSequence, fac)
    n = int(d["frames"])
    c = seq.controller
    c.open_bracket(unreal.Text("handslab import"), False)
    c.set_frame_rate(unreal.FrameRate(int(d.get("fps", 30)), 1), False)
    c.set_number_of_frames(unreal.FrameNumber(n - 1), False)
    scl = d.get("bone_scale", {})
    if "root" not in d["bones"]:
        c.add_bone_curve("root", False)
        c.set_bone_track_keys("root", [V(0, 0, 0)] * n, [unreal.Quat(0, 0, 0, 1)] * n, [V(1, 1, 1)] * n, False)
    bad = []
    for bone, tr in d["bones"].items():
        c.add_bone_curve(bone, False)
        s = float(scl.get(bone, 1.0))
        ok = c.set_bone_track_keys(bone, [V(*p) for p in tr["p"]], [unreal.Quat(*q) for q in tr["q"]], [V(s, s, s)] * n, False)
        if not ok:
            bad.append(bone)
    c.close_bracket(False)
    seq.set_editor_property("interpolation", unreal.AnimInterpolationType.LINEAR)
    try:
        seq.set_editor_property("retarget_source_asset", mesh)
    except Exception as e:
        log("retarget_source_asset:", e)
    try:
        seq.set_preview_skeletal_mesh(mesh)
    except Exception:
        pass
    EAL.save_asset(seq.get_path_name(), only_if_is_dirty=False)
    log("anim", seq.get_path_name(), n, "frames", len(d["bones"]), "bones", "FAILED tracks: %s" % bad if bad else "")
    return seq, n


class Poser:
    """component-space bone positions of an AnimSequence (the editor's own evaluation, with the mesh)"""

    def __init__(self, seq, mesh_path):
        self.seq = seq
        self.opt = unreal.AnimPoseEvaluationOptions()
        self.opt.set_editor_property("optional_skeletal_mesh", unreal.load_asset(mesh_path))
        self.cache = {}

    def bones(self, frame, names):
        X = unreal.AnimPoseExtensions
        pose = X.get_anim_pose_at_frame(self.seq, int(frame), self.opt)
        out = {}
        for b in names:
            t = X.get_bone_pose(pose, b, unreal.AnimPoseSpaces.WORLD).translation
            out[b] = (t.x, t.y, t.z)
        return out


# ------------------------------------------------------------------------------------------------ static meshes
def import_static_mesh(fbx, dest, name):
    delete(f"{dest}/{name}")
    t = unreal.AssetImportTask()
    t.filename = fbx
    t.destination_path = dest
    t.destination_name = name
    t.replace_existing = True
    t.automated = True
    t.save = True
    o = unreal.FbxImportUI()
    o.import_mesh = True
    o.import_as_skeletal = False
    o.import_animations = False
    o.import_materials = False
    o.import_textures = False
    o.mesh_type_to_import = unreal.FBXImportType.FBXIT_STATIC_MESH
    sm = o.static_mesh_import_data
    sm.combine_meshes = True
    sm.auto_generate_collision = False
    sm.generate_lightmap_u_vs = False
    sm.remove_degenerates = False
    t.options = o
    TOOLS.import_asset_tasks([t])
    a = unreal.load_asset(f"{dest}/{name}")
    if a is None:
        raise RuntimeError("static mesh import failed " + fbx)
    return a


def assign_materials(sm, player, part):
    """reuse the main build's instances /Game/DT/Players/<player>/MI_<player>_<part>_<i> (slot names <player>_<part>_<i>)"""
    done = []
    for i, slot in enumerate(sm.static_materials):
        nm = str(slot.material_slot_name)
        cands = [f"/Game/DT/Players/{player}/MI_{nm}", f"/Game/DT/Players/{player}/MI_{player}_{part}_{i}"]
        mi = next((unreal.load_asset(c) for c in cands if EAL.does_asset_exist(c)), None)
        if mi is not None:
            sm.set_material(i, mi)
            done.append((nm, mi.get_name()))
        else:
            done.append((nm, None))
    EAL.save_asset(sm.get_path_name(), only_if_is_dirty=False)
    return done


def mesh_bounds(sm):
    b = sm.get_bounding_box()
    return [[b.min.x, b.min.y, b.min.z], [b.max.x, b.max.y, b.max.z]]


# ------------------------------------------------------------------------------------------------ small math on tuples
def add(a, b):
    return tuple(x + y for x, y in zip(a, b))


def sub(a, b):
    return tuple(x - y for x, y in zip(a, b))


def mul(a, s):
    return tuple(x * s for x in a)


def dot(a, b):
    return sum(x * y for x, y in zip(a, b))


def norm(a):
    return math.sqrt(dot(a, a))


def cross(a, b):
    return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])


def unit(a):
    n = norm(a)
    return mul(a, 1.0 / n) if n > 1e-9 else a


def xform(p, q, v):
    """point v (prop-local cm) by the prop transform (p cm, q xyzw)"""
    t = unreal.Transform(V(*p), unreal.Quat(*q).rotator(), V(1, 1, 1))
    r = t.transform_location(V(*v))
    return (r.x, r.y, r.z)


def mat_pt(m, v):
    """column-major 4x4 (16 numbers) applied to a point"""
    return tuple(m[r] * v[0] + m[4 + r] * v[1] + m[8 + r] * v[2] + m[12 + r] for r in range(3))


def closest_between_segments(a0, a1, b0, b1):
    """closest points of segments a0-a1 and b0-b1 -> (pa, pb)"""
    d1, d2, r = sub(a1, a0), sub(b1, b0), sub(a0, b0)
    a, e, f = dot(d1, d1), dot(d2, d2), dot(d2, r)
    c, b = dot(d1, r), dot(d1, d2)
    den = a * e - b * b
    s = min(max((b * f - c * e) / den, 0.0), 1.0) if den > 1e-9 else 0.0
    t = (b * s + f) / e if e > 1e-9 else 0.0
    if t < 0:
        t, s = 0.0, min(max(-c / a, 0.0), 1.0)
    elif t > 1:
        t, s = 1.0, min(max((b - c) / a, 0.0), 1.0)
    return add(a0, mul(d1, s)), add(b0, mul(d2, t))


def smooth(vals, w):
    """centred moving average (window 2w+1) of a list of tuples"""
    if w <= 0:
        return list(vals)
    out = []
    n = len(vals)
    for i in range(n):
        lo, hi = max(0, i - w), min(n, i + w + 1)
        k = hi - lo
        out.append(tuple(sum(v[j] for v in vals[lo:hi]) / k for j in range(3)))
    return out


def unwind(prev, r):
    """Euler (roll, pitch, yaw) continuous with prev (no 360 jumps between keys)"""
    if prev is None:
        return r
    return tuple(v + 360.0 * round((p - v) / 360.0) for p, v in zip(prev, r))


# ------------------------------------------------------------------------------------------------ render queue (own asset folder + file)
QDIR = "/Game/Musician/Render"
QFILE = os.environ.get("MH_HL_QFILE") or os.path.join(WORK, "render_queue.txt")


def write_queue(jobs, quality="final", res=(1280, 720), temporal=None, warmup=32):
    """like mh_render.write_queue, but the queue asset lives in /Game/Musician/Render (only our own old queues are deleted) and its
    path goes to <work>/render_queue.txt (mh_render.ps1 -Queue <that file>)"""
    sub_ = unreal.get_editor_subsystem(unreal.MoviePipelineQueueSubsystem)
    queue = sub_.get_queue()
    queue.delete_all_jobs()
    for j in jobs:
        job = queue.allocate_new_job(unreal.MoviePipelineExecutorJob)
        job.job_name = j["name"]
        s, m = j["sequence"], j["map"]
        job.sequence = unreal.SoftObjectPath(s + "." + s.split("/")[-1])
        job.map = unreal.SoftObjectPath(m + "." + m.split("/")[-1])
        cfg = job.get_configuration()
        out = cfg.find_or_add_setting_by_class(unreal.MoviePipelineOutputSetting)
        out.output_directory = unreal.DirectoryPath(j["out"])
        out.file_name_format = j.get("file", "{sequence_name}.{frame_number}")
        out.output_resolution = unreal.IntPoint(res[0], res[1])
        out.zero_pad_frame_numbers = 4
        out.override_existing_output = True
        if j.get("frames"):
            out.use_custom_playback_range = True
            out.custom_start_frame, out.custom_end_frame = j["frames"]
        if quality == "pathtraced":
            cfg.find_or_add_setting_by_class(unreal.MoviePipelineDeferredPass_PathTracer)
        else:
            cfg.find_or_add_setting_by_class(unreal.MoviePipelineDeferredPassBase)
        cfg.find_or_add_setting_by_class(unreal.MoviePipelineImageSequenceOutput_PNG)
        aa = cfg.find_or_add_setting_by_class(unreal.MoviePipelineAntiAliasingSetting)
        aa.spatial_sample_count = int(j.get("spatial", 64 if quality == "pathtraced" else 1))
        aa.temporal_sample_count = int(temporal or mh_render.TEMPORAL[quality])
        aa.override_anti_aliasing = False
        aa.render_warm_up_frames = True
        aa.render_warm_up_count = warmup
        aa.engine_warm_up_count = warmup
        aa.use_camera_cut_for_warm_up = False
        cv = cfg.find_or_add_setting_by_class(unreal.MoviePipelineConsoleVariableSetting)
        for k, v in {**mh_render.CVARS[quality], **mh_render.HAIR, **j.get("cvars", {})}.items():
            cv.add_or_update_console_variable(k, float(v))
        go = cfg.find_or_add_setting_by_class(unreal.MoviePipelineGameOverrideSetting)
        go.cinematic_quality_settings = True
        log("render job", j["name"], "->", j["out"], j.get("frames"), quality, res)
    name = "Q_HL_" + time.strftime("%m%d_%H%M%S")
    for old in EAL.list_assets(QDIR, recursive=False) if EAL.does_directory_exist(QDIR) else []:
        if "/Q_HL_" in old:
            try:
                EAL.delete_asset(old.split(".")[0])
            except Exception:
                pass
    asset = TOOLS.duplicate_asset(name, QDIR, queue)
    if asset is None:
        raise RuntimeError("could not save the queue asset")
    EAL.save_asset(f"{QDIR}/{name}", only_if_is_dirty=False)
    open(QFILE, "w").write(f"{QDIR}/{name}.{name}")
    return f"{QDIR}/{name}.{name}"

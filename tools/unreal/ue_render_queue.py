"""Writes a Movie Render Queue asset for the requested jobs (headless), then tools/unreal/dt.ps1 renders it with
  UnrealEditor-Cmd <project> /Game/DT/Maps/DT_Main -game -MoviePipelineConfig="/Game/DT/Render/Q_<stamp>" ...

Environment:
  DT_JOBS     comma list of Look:Camera:what   what = still | clip | all | <first>-<last> (frames, last inclusive)
              e.g. "Warm:Default:still,Noir:Close:still,Warm:Default:clip"
  DT_QUALITY  review   Lumen, TSR, 8 temporal samples (motion blur of the land outside), ~seconds per frame
              final    Lumen, 16 temporal samples, higher Lumen / shadow / fog settings
              pathtraced  path tracer, 64 spatial x 16 temporal samples = 1024 spp (DT_PT_SPATIAL), bounces from the look's
              post-process volume, reference motion blur, denoised
  DT_RES      WxH (default 1920x1080)
Output: <renders>/<Look>/<what>_<Camera>[_<quality>]/<sequence>.<frame>.png ; the queue path is written to <src>/render_queue.txt
"""
import os
import sys

import unreal

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from dt_common import CFG, EAL, ROOT, SRC, TOOLS, exists, log

QDIR = ROOT + "/Render"
QUALITY = os.environ.get("DT_QUALITY", "review")
RES = [int(v) for v in os.environ.get("DT_RES", "1920x1080").split("x")]
JOBS = [j for j in os.environ.get("DT_JOBS", "Warm:Default:still").split(",") if j]

CVARS = {
    "review": {"r.ScreenPercentage": 100, "r.MotionBlurQuality": 4, "r.DepthOfFieldQuality": 4, "r.BloomQuality": 5,
               "r.VolumetricFog.GridPixelSize": 6, "r.VolumetricFog.GridSizeZ": 128, "r.RayTracing.Culling": 0,
               "r.Shadow.Virtual.SMRT.RayCountDirectional": 12, "r.Shadow.Virtual.SMRT.SamplesPerRayDirectional": 6},
    "final": {"r.ScreenPercentage": 100, "r.MotionBlurQuality": 4, "r.DepthOfFieldQuality": 4, "r.BloomQuality": 5,
              "r.VolumetricFog.GridPixelSize": 4, "r.VolumetricFog.GridSizeZ": 192, "r.VolumetricFog.HistoryMissSupersampleCount": 16,
              "r.RayTracing.Culling": 0, "r.Shadow.Virtual.SMRT.RayCountDirectional": 16, "r.Shadow.Virtual.SMRT.SamplesPerRayDirectional": 8,
              "r.Lumen.ScreenProbeGather.DownsampleFactor": 8, "r.Lumen.ScreenProbeGather.TracingOctahedronResolution": 16,
              "r.Lumen.Reflections.DownsampleFactor": 1, "r.Lumen.TraceMeshSDFs": 0, "r.SSS.Quality": 1, "r.SSS.Burley.Quality": 1},
    "pathtraced": {"r.PathTracing.Denoiser": 1, "r.RayTracing.Culling": 0, "r.BloomQuality": 5, "r.MotionBlurQuality": 4},
}
TEMPORAL = {"review": 8, "final": 16, "pathtraced": 16}


def frames_of(what):
    if what == "still":
        return CFG["still_frame"], CFG["still_frame"] + 1
    if what == "clip":
        return CFG["clip_range"][0], CFG["clip_range"][1]
    if what == "all":
        return None
    a, b = what.split("-")
    return int(a), int(b) + 1


sub = unreal.get_editor_subsystem(unreal.MoviePipelineQueueSubsystem)
queue = sub.get_queue()
queue.delete_all_jobs()
for spec in JOBS:
    look, cam, what = spec.split(":")
    seq = f"{ROOT}/Seq/SEQ_{look}_{cam}"
    if QUALITY == "pathtraced" and exists(f"{ROOT}/Seq/SEQ_{look}_PT_{cam}"):     # the look's path-tracer trim (looks.json)
        seq = f"{ROOT}/Seq/SEQ_{look}_PT_{cam}"
    if not exists(seq):
        raise RuntimeError("no sequence " + seq)
    job = queue.allocate_new_job(unreal.MoviePipelineExecutorJob)
    job.job_name = f"{look}_{cam}_{what}"
    job.sequence = unreal.SoftObjectPath(seq + "." + seq.split("/")[-1])
    job.map = unreal.SoftObjectPath(ROOT + "/Maps/DT_Main.DT_Main")
    cfg = job.get_configuration()
    out = cfg.find_or_add_setting_by_class(unreal.MoviePipelineOutputSetting)
    tag = "" if QUALITY == "review" else "_" + QUALITY
    kind = what if what in ("still", "clip", "all") else "frames"
    d = f"{CFG['renders']}/{look}/" + ("stills" + tag if kind == "still" else f"{kind}_{cam}{tag}")
    out.output_directory = unreal.DirectoryPath(d)
    out.file_name_format = "{sequence_name}.{frame_number}"
    out.output_resolution = unreal.IntPoint(RES[0], RES[1])
    out.zero_pad_frame_numbers = 4
    out.override_existing_output = True
    fr = frames_of(what)
    if fr:
        out.use_custom_playback_range = True
        out.custom_start_frame = fr[0]
        out.custom_end_frame = fr[1]
    if QUALITY == "pathtraced":
        pt = cfg.find_or_add_setting_by_class(unreal.MoviePipelineDeferredPass_PathTracer)
        pt.reference_motion_blur = True
    else:
        cfg.find_or_add_setting_by_class(unreal.MoviePipelineDeferredPassBase)
    cfg.find_or_add_setting_by_class(unreal.MoviePipelineImageSequenceOutput_PNG)
    aa = cfg.find_or_add_setting_by_class(unreal.MoviePipelineAntiAliasingSetting)
    # path tracer: every Movie Render Queue sample is one path-traced sample per pixel (the post-process volume's
    # sample count is not used), so spp = spatial x temporal; DT_PT_SPATIAL changes it (default 64 x 16 = 1024 spp)
    aa.spatial_sample_count = int(os.environ.get("DT_PT_SPATIAL", "64")) if QUALITY == "pathtraced" else 1
    aa.temporal_sample_count = TEMPORAL[QUALITY]
    aa.override_anti_aliasing = False
    aa.render_warm_up_frames = True
    aa.render_warm_up_count = 64
    aa.engine_warm_up_count = 64
    aa.use_camera_cut_for_warm_up = False
    cv = cfg.find_or_add_setting_by_class(unreal.MoviePipelineConsoleVariableSetting)
    for k, v in CVARS[QUALITY].items():
        cv.add_or_update_console_variable(k, float(v))
    go = cfg.find_or_add_setting_by_class(unreal.MoviePipelineGameOverrideSetting)
    go.cinematic_quality_settings = True
    log("render job", job.job_name, "->", d, fr, QUALITY, RES)

import time
name = "Q_" + time.strftime("%m%d_%H%M%S")                  # a fresh asset every time (older queues are removed when possible)
for old in EAL.list_assets(QDIR, recursive=False):
    try:
        EAL.delete_asset(old.split(".")[0])
    except Exception:
        pass
asset = TOOLS.duplicate_asset(name, QDIR, queue)
if asset is None:
    raise RuntimeError("could not save the queue asset")
EAL.save_asset(f"{QDIR}/{name}", only_if_is_dirty=False)
open(SRC + "/render_queue.txt", "w").write(f"{QDIR}/{name}.{name}")
log("queue saved:", f"{QDIR}/{name}", len(JOBS), "jobs")

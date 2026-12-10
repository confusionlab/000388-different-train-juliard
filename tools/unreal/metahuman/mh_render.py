"""Movie Render Queue helpers of the MetaHuman pilot (same settings as tools/unreal/ue_render_queue.py; own output folders)."""
import os, time
import unreal
from mh_common import CFG, EAL, ROOT, TOOLS, WORK, log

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
HAIR = {"r.HairStrands.Enable": 1, "r.HairStrands.Raytracing": 1, "r.HairStrands.Strands": 1, "r.HairStrands.Cards": 0, "r.HairStrands.Meshes": 0, "r.HairStrands.SkyLighting.IntegrationType": 2,
        "r.HairStrands.Visibility.MSAA.SamplePerPixel": 8, "r.SkeletalMeshLODBias": -10, "r.ForceLOD": 0, "foliage.ForceLOD": 0,
        "r.Streaming.FullyLoadUsedTextures": 1, "r.VT.MaxUploadsPerFrameInEditor": 512, "r.VT.MaxUploadsPerFrame": 512, "r.VT.MaxContinuousUpdatesPerFrame": 512, "r.VT.MaxAnisotropy": 16}
TEMPORAL = {"review": 8, "final": 16, "pathtraced": 1}
QDIR = ROOT + "/Render"


def write_queue(jobs, quality="review", res=(1920, 1080), spatial=None, warmup=64):
    """jobs: [{name, sequence (/Game/... path), map, out (folder), frames (first, last+1) or None, temporal (optional)}] -> queue object path"""
    sub = unreal.get_editor_subsystem(unreal.MoviePipelineQueueSubsystem)
    queue = sub.get_queue()
    queue.delete_all_jobs()
    for j in jobs:
        job = queue.allocate_new_job(unreal.MoviePipelineExecutorJob)
        job.job_name = j["name"]
        s = j["sequence"]; m = j["map"]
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
        if j.get("step"):
            out.output_frame_step = int(j["step"])
        if j.get("unlit"):
            cfg.find_or_add_setting_by_class(unreal.MoviePipelineDeferredPass_Unlit)
        elif quality == "pathtraced":
            pt = cfg.find_or_add_setting_by_class(unreal.MoviePipelineDeferredPass_PathTracer)
            pt.reference_motion_blur = True
        else:
            cfg.find_or_add_setting_by_class(unreal.MoviePipelineDeferredPassBase)
        cfg.find_or_add_setting_by_class(unreal.MoviePipelineImageSequenceOutput_PNG)
        aa = cfg.find_or_add_setting_by_class(unreal.MoviePipelineAntiAliasingSetting)
        aa.spatial_sample_count = int(spatial or (256 if quality == "pathtraced" else 1))
        aa.temporal_sample_count = int(j.get("temporal", TEMPORAL[quality]))
        aa.override_anti_aliasing = False
        aa.render_warm_up_frames = True
        aa.render_warm_up_count = int(j.get("warmup", warmup))
        aa.engine_warm_up_count = int(j.get("warmup", warmup))
        aa.use_camera_cut_for_warm_up = False
        cv = cfg.find_or_add_setting_by_class(unreal.MoviePipelineConsoleVariableSetting)
        for k, v in {**CVARS[quality], **HAIR, **j.get("cvars", {})}.items():
            cv.add_or_update_console_variable(k, float(v))
        go = cfg.find_or_add_setting_by_class(unreal.MoviePipelineGameOverrideSetting)
        go.cinematic_quality_settings = True
        log("render job", j["name"], "->", j["out"], j.get("frames"), quality, res)
    name = "Q_" + time.strftime("%m%d_%H%M%S")
    for old in EAL.list_assets(QDIR, recursive=False):
        try:
            EAL.delete_asset(old.split(".")[0])
        except Exception:
            pass
    asset = TOOLS.duplicate_asset(name, QDIR, queue)
    if asset is None:
        raise RuntimeError("could not save the queue asset")
    EAL.save_asset(f"{QDIR}/{name}", only_if_is_dirty=False)
    open(WORK + "/render_queue.txt", "w").write(f"{QDIR}/{name}.{name}")
    return f"{QDIR}/{name}.{name}"

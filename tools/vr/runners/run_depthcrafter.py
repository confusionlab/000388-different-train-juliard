"""DepthCrafter (Tencent, v1.0.1) runner -> depth/depthcrafter/<clip>.npz  (see DEPTH_SPEC.md)

Usage:
  envs/depthcrafter/Scripts/python.exe scripts/run_depthcrafter.py clips/a.mp4 [clips/b.mp4 ...]

Settings: max_res 1024 (1920x1080 -> 1024x576; low-res e.g. 720x540 -> 768x576, see target_size), 5 denoising steps (README high-res / v1.0.1 setting),
guidance 1.0, window 110, overlap 25, fp16, seed 42. All decoded frames at source fps
(no target_fps subsampling, no process_length cap).

Output: DepthCrafter's raw decoded output = mean over RGB of (VAE_decode(latents)+1)/2, *not* clamped and
*not* min-max normalized (upstream run.py clamps to [0,1] and min-max normalizes per video; we skip that).
It is relative disparity (affine-invariant, larger = nearer), roughly in [0,1].
"""
import argparse
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from diffdepth_common import GPU_LOCK, ROOT, read_frames, save_outputs, summarize, working_size  # noqa: E402

REPO = f"{ROOT}/models/DepthCrafter"
UNET = f"{ROOT}/models/weights/DepthCrafter"          # tencent/DepthCrafter
SVD = f"{ROOT}/models/weights/svd-xt"                 # stabilityai/stable-video-diffusion-img2vid-xt (fp16 subset)
os.environ.setdefault("HF_HUB_OFFLINE", "1")
os.environ.setdefault("HF_HUB_CACHE", f"{ROOT}/hf_cache")


def target_size(W0, H0, max_res, short):
    # 1920x1080 -> 1024x576, identical to depthcrafter.utils.read_video_frames(dataset="open", max_res=1024).
    # Low-res sources: aspect-preserving, short side -> `short` (<=1.5x upscale), multiples of 64
    # (upstream would give e.g. 704x512 for 720x540, a 3% aspect distortion).
    return working_size(W0, H0, 64, short=short, max_long=max_res)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("clips", nargs="+")
    ap.add_argument("--max_res", type=int, default=1024)
    ap.add_argument("--short", type=int, default=576, help="target short side (<=1.5x upscale, long<=max_res)")
    ap.add_argument("--steps", type=int, default=5)
    ap.add_argument("--guidance", type=float, default=1.0)
    ap.add_argument("--window", type=int, default=110)
    ap.add_argument("--overlap", type=int, default=25)
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--cpu_offload", choices=["none", "model", "sequential"], default="none")
    args = ap.parse_args()

    import numpy as np
    import torch
    from filelock import FileLock
    sys.path.insert(0, REPO)
    from diffusers.training_utils import set_seed
    from depthcrafter.depth_crafter_ppl import DepthCrafterPipeline
    from depthcrafter.unet import DiffusersUNetSpatioTemporalConditionModelDepthCrafter

    # decode clips before taking the GPU lock
    clips = []
    for c in args.clips:
        from diffdepth_common import probe
        W0, H0, fps, n = probe(c)
        w, h = target_size(W0, H0, args.max_res, args.short)
        frames, fps, _ = read_frames(c, w, h)
        print(f"[depthcrafter] {c}: {frames.shape[0]} frames {W0}x{H0} -> {w}x{h} @ {fps:.3f}", flush=True)
        clips.append((c, frames, fps, (W0, H0)))

    with FileLock(GPU_LOCK):
        print("[depthcrafter] acquired GPU lock", flush=True)
        t0 = time.time()
        unet = DiffusersUNetSpatioTemporalConditionModelDepthCrafter.from_pretrained(
            UNET, low_cpu_mem_usage=True, torch_dtype=torch.float16)
        pipe = DepthCrafterPipeline.from_pretrained(SVD, unet=unet, torch_dtype=torch.float16, variant="fp16")
        if args.cpu_offload == "model":
            pipe.enable_model_cpu_offload()
        elif args.cpu_offload == "sequential":
            pipe.enable_sequential_cpu_offload()
        else:
            pipe.to("cuda")
        # xformers unavailable -> diffusers default AttnProcessor2_0 (PyTorch SDPA). No attention slicing
        # (slicing would replace SDPA with a slower sliced processor).
        pipe.set_progress_bar_config(disable=False)
        t_load = time.time() - t0
        print(f"[depthcrafter] model loaded in {t_load:.1f}s", flush=True)

        results = []
        for c, frames, fps, (W0, H0) in clips:
            torch.cuda.synchronize()
            torch.cuda.reset_peak_memory_stats()
            t1 = time.time()
            set_seed(args.seed)
            video = frames.astype(np.float32) / 255.0
            with torch.inference_mode():
                latents = pipe(video, height=video.shape[1], width=video.shape[2], output_type="latent",
                               guidance_scale=args.guidance, num_inference_steps=args.steps,
                               window_size=args.window, overlap=args.overlap).frames
                if args.cpu_offload != "none":
                    pipe.vae.to("cuda")
                if pipe.vae.dtype != latents.dtype:
                    latents = latents.to(pipe.vae.dtype)
                dec = pipe.decode_latents(latents.to("cuda"), video.shape[0], 8)  # [1,3,T,H,W] ~[-1,1]
                disp = ((dec[0].float() + 1.0) / 2.0).mean(0).cpu().numpy()       # [T,H,W], no clamp
            torch.cuda.synchronize()
            secs = time.time() - t1
            peak_res = torch.cuda.max_memory_reserved() / 1024**3
            peak_alloc = torch.cuda.max_memory_allocated() / 1024**3
            print(f"[depthcrafter] {c}: {summarize(disp)} | {secs:.1f}s peak_reserved={peak_res:.2f}GB "
                  f"peak_alloc={peak_alloc:.2f}GB", flush=True)
            results.append((c, disp, fps, W0, H0, secs, peak_res, peak_alloc))
        del pipe, unet
        torch.cuda.empty_cache()

    for c, disp, fps, W0, H0, secs, peak_res, peak_alloc in results:
        assert disp.shape[0] == clips[[x[0] for x in clips].index(c)][1].shape[0]
        meta = {
            "model_id": "depthcrafter",
            "model_name": "DepthCrafter v1.0.1 (Tencent)",
            "checkpoint": "tencent/DepthCrafter (UNet, fp16) + stabilityai/stable-video-diffusion-img2vid-xt (VAE, CLIP image encoder, fp16 variant)",
            "native_output": "disparity",
            "input_resolution": [W0, H0],
            "seconds_total": round(secs, 2),
            "fps_throughput": round(disp.shape[0] / secs, 3),
            "peak_vram_gb": round(peak_res, 2),
            "notes": (f"steps={args.steps} guidance={args.guidance} window={args.window} overlap={args.overlap} "
                      f"seed={args.seed} fp16, PyTorch SDPA attention (no xformers), cpu_offload={args.cpu_offload}. "
                      f"All frames at source fps (no target_fps / process_length cap). Frames resized by ffmpeg "
                      f"bicubic to output res. disp = mean_rgb((VAE decode + 1)/2), unclamped, no per-video "
                      f"min-max normalization (upstream run.py does clamp+normalize). Relative affine-invariant "
                      f"disparity, larger=nearer; values can dip slightly <0 (unclamped). Windows are joined by upstream latent "
                      f"blending only (no explicit scale alignment), so some global scale/offset drift between "
                      f"110-frame windows is possible. 5 steps = README high-res default for v1.0.1 (v1.0 used 25). seconds_total excludes one-time model load "
                      f"({t_load:.1f}s). peak_vram_gb = torch max_memory_reserved (allocated {peak_alloc:.2f} GB)."),
        }
        p = save_outputs("depthcrafter", c, disp, fps, meta)
        print(f"[depthcrafter] saved {p}", flush=True)


if __name__ == "__main__":
    main()

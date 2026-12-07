"""DVD v1.1 (Deterministic Video Depth, EnVision-Research) runner -> depth/dvd/<clip>.npz  (see DEPTH_SPEC.md)

Usage:
  envs/dvd/Scripts/python.exe scripts/run_dvd.py clips/a.mp4 [clips/b.mp4 ...] [--short 576 | --height H --width W]

Follows models/DVD/test_script/test_single_video.py (README openworld.sh: window 81, overlap 21, single
deterministic forward pass per window, Wan2.1-T2V-1.3B backbone + DVD LoRA merged, bf16), with the official
sliding-window least-squares scale/shift stitching (generate_depth_sliced, imported unchanged).
Differences from upstream script: v1.1 weights (ckpt/dvd_1.1.safetensors), frames resized by ffmpeg directly to
the chosen 16:9 working resolution, no resize back to 1080p, no min-max normalization of the result.

DVD predicts affine-invariant relative *disparity* (trained on normalized GT disparity; their eval aligns the
prediction to GT disparity) -> stored as-is (larger = nearer). The pipeline's VAE output is clipped to [0,1]
per window (upstream vae_output_to_video), then windows are affinely stitched.
"""
import argparse
import importlib.util
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from diffdepth_common import GPU_LOCK, ROOT, probe, read_frames, save_outputs, summarize, working_size  # noqa: E402

REPO = f"{ROOT}/models/DVD"
os.environ.setdefault("HF_HUB_CACHE", f"{ROOT}/hf_cache")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("clips", nargs="+")
    ap.add_argument("--ckpt", default=f"{REPO}/ckpt/dvd_1.1.safetensors")
    ap.add_argument("--short", type=int, default=576,
                    help="auto working res: short side (<=1.5x upscale, long side <=1024, multiples of 16)")
    ap.add_argument("--height", type=int, default=None, help="explicit working height (overrides --short)")
    ap.add_argument("--width", type=int, default=None, help="explicit working width (overrides --short)")
    ap.add_argument("--window", type=int, default=81)
    ap.add_argument("--overlap", type=int, default=21)
    ap.add_argument("--model_id", default="dvd")
    args = ap.parse_args()
    clip_paths = [os.path.abspath(c) for c in args.clips]

    # decode clips before taking the GPU lock
    import numpy as np
    clips = []
    for c in clip_paths:
        W0, H0, _, _ = probe(c)
        if args.height and args.width:
            w, h = args.width, args.height
        else:
            w, h = working_size(W0, H0, 16, short=args.short)
        assert w % 16 == 0 and h % 16 == 0, (w, h)
        frames, fps, (W0, H0) = read_frames(c, w, h)
        print(f"[dvd] {c}: {frames.shape[0]} frames {W0}x{H0} -> {w}x{h} @ {fps:.3f}", flush=True)
        clips.append((c, frames, fps, (W0, H0)))

    os.chdir(REPO)  # DiffSynth ModelConfig resolves base weights under ./models/Wan-AI/...
    sys.path.insert(0, REPO)
    import torch
    from accelerate import Accelerator
    from filelock import FileLock
    from omegaconf import OmegaConf
    from safetensors.torch import load_file
    from examples.wanvideo.model_training.WanTrainingModule import WanTrainingModule
    spec = importlib.util.spec_from_file_location("dvd_tsv", f"{REPO}/test_script/test_single_video.py")
    tsv = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(tsv)

    yaml_args = OmegaConf.load(f"{REPO}/ckpt/model_config.yaml")
    with FileLock(GPU_LOCK):
        print("[dvd] acquired GPU lock", flush=True)
        t0 = time.time()
        model = WanTrainingModule(
            accelerator=Accelerator(),
            model_id_with_origin_paths=yaml_args.model_id_with_origin_paths,
            trainable_models=None,
            use_gradient_checkpointing=False,
            lora_rank=yaml_args.lora_rank,
            lora_base_model=yaml_args.lora_base_model,
            args=yaml_args,
        )
        sd = load_file(args.ckpt, device="cpu")
        dit_sd = {k.replace("pipe.dit.", ""): v for k, v in sd.items() if "pipe.dit." in k}
        model.pipe.dit.load_state_dict(dit_sd, strict=True)
        del sd, dit_sd
        model.merge_lora_layer()
        model = model.to("cuda")
        model.eval()
        t_load = time.time() - t0
        print(f"[dvd] model loaded in {t_load:.1f}s", flush=True)

        results = []
        for c, frames, fps, (W0, H0) in clips:
            torch.cuda.synchronize()
            torch.cuda.reset_peak_memory_stats()
            t1 = time.time()
            x = torch.from_numpy(frames).permute(0, 3, 1, 2).float().div(255.0).unsqueeze(0)  # [1,T,3,H,W]
            with torch.no_grad():
                depth = tsv.generate_depth_sliced(model, x, args.window, args.overlap)[0]  # [T,H,W,3]
            disp = np.asarray(depth, np.float32).mean(-1)
            torch.cuda.synchronize()
            secs = time.time() - t1
            peak_res = torch.cuda.max_memory_reserved() / 1024**3
            peak_alloc = torch.cuda.max_memory_allocated() / 1024**3
            print(f"[dvd] {c}: {summarize(disp)} | {secs:.1f}s peak_reserved={peak_res:.2f}GB "
                  f"peak_alloc={peak_alloc:.2f}GB", flush=True)
            assert disp.shape[0] == frames.shape[0], (disp.shape, frames.shape)
            results.append((c, disp, fps, W0, H0, secs, peak_res, peak_alloc))
        del model
        torch.cuda.empty_cache()

    for c, disp, fps, W0, H0, secs, peak_res, peak_alloc in results:
        meta = {
            "model_id": args.model_id,
            "model_name": "DVD v1.1 - Deterministic Video Depth (Wan2.1-T2V-1.3B backbone)",
            "checkpoint": f"FayeHongfeiZhang/DVD:{os.path.basename(args.ckpt)} + Wan-AI/Wan2.1-T2V-1.3B (DiT + Wan2.1_VAE)",
            "native_output": "disparity",
            "input_resolution": [W0, H0],
            "seconds_total": round(secs, 2),
            "fps_throughput": round(disp.shape[0] / secs, 3),
            "peak_vram_gb": round(peak_res, 2),
            "notes": (f"Working res {disp.shape[2]}x{disp.shape[1]} (aspect-preserving, short side {args.short}, <=1.5x "
                      f"upscale, multiples of 16; upstream default is 480x640-scale), "
                      f"window={args.window} overlap={args.overlap} (README openworld.sh), bf16, single deterministic "
                      f"forward per window (denoise_step 0.5, regression mode), PyTorch SDPA (no flash/sage attn). "
                      f"Official generate_depth_sliced stitching: per-window LSQ scale/shift to previous window "
                      f"(scale clipped to [0.7,1.5]), linear blend in overlap. Per-window VAE output clipped to [0,1] "
                      f"by upstream code. Output is relative affine-invariant disparity (larger=nearer), stored "
                      f"as-is, mean of 3 decoded channels; no min-max normalization. seconds_total excludes one-time "
                      f"model load ({t_load:.1f}s). peak_vram_gb = torch max_memory_reserved (allocated "
                      f"{peak_alloc:.2f} GB)."),
        }
        p = save_outputs(args.model_id, c, disp, fps, meta)
        print(f"[dvd] saved {p}", flush=True)


if __name__ == "__main__":
    main()

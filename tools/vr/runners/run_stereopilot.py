"""StereoPilot (KlingTeam, depth-free mono -> stereo) runner -> stereo/stereopilot/<clip>_right.mp4

There is no depth map anywhere: a Wan2.1-1.3B video DiT, fine-tuned for stereo conversion, maps the
(left-eye) input video latent to the right-eye latent in ONE forward pass (t=1, no iterative denoising).

Differences from the reference sample.py (which needs exactly 81 frames @ 16 fps, 832x480, center-cropped):
  * every frame at the clip's native fps is kept (no 16 fps resampling, audio stays in sync);
  * long clips are processed in overlapping 81-frame windows, cross-faded in pixel space;
  * the frame is resized (not cropped) to 480 px high, width rounded to 16 (16:9 -> 848x480, 4:3 -> 640x480),
    so the right eye covers exactly the same field of view as the left;
  * the T5 prompt encoder is run once, then freed before the DiT loads (peak VRAM ~11 GB, not ~23);
  * flash-attn is replaced by PyTorch SDPA (with the key-length mask the original relies on).

Usage:
  <work>/envs/stereopilot/Scripts/python.exe run_stereopilot.py clips/a.mp4 [clips/b.mp4 ...]
      [--domain 1] [--window 81] [--overlap 20] [--height 480] [--tag stereopilot]
domain 1 = "3D movie" (converged rigs, the default in the reference code); 0 = "Stereo4D" (parallel rig).
"""
import argparse
import json
import os
import subprocess
import sys
import time

import numpy as np
import torch
import torch.nn.functional as F
from filelock import FileLock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.append("C:/Users/Kiha Ahn/code/dt-work/scripts")  # depth_common.py (shared runner helpers) when run from the repo copy
from depth_common import DT_WORK, GPU_LOCK, read_frames  # noqa: E402

REPO = f"{DT_WORK}/models/StereoPilot"
CKPT = f"{REPO}/ckpt"
sys.path.insert(0, REPO)
CWD0 = os.getcwd()  # clip paths on the command line are relative to where the script was started
os.chdir(REPO)  # the repo uses relative imports from its root

PROMPTS = {
    "quartet_color": "A string quartet of four musicians playing violins, viola and cello inside a vintage "
                     "wood-panelled railway carriage, warm light, filmed in colour.",
    "quartet_bw": "A string quartet of four musicians playing violins, viola and cello inside a vintage "
                  "wood-panelled railway carriage, black and white film.",
    "usa_1940s": "Archival black and white film from the 1940s of a steam train on an American mainline railway.",
    "europe_1944": "Archival black and white film from 1944 of wounded soldiers getting off a hospital train "
                   "at a railway station in England.",
}
DEFAULT_PROMPT = "Archival film footage of a railway scene."


def sdpa_attention(q, k, v, q_lens=None, k_lens=None, dropout_p=0.0, softmax_scale=None, q_scale=None,
                   causal=False, window_size=(-1, -1), deterministic=False, dtype=torch.bfloat16, version=None):
    """flash_attention replacement. q,k,v: [B, L, N, D]. k_lens masks padded keys (text padding)."""
    out_dtype = q.dtype
    q, k, v = (t.transpose(1, 2).to(dtype) for t in (q, k, v))
    mask = None
    if k_lens is not None:
        Lk = k.shape[2]
        kl = k_lens.to(q.device).view(-1, 1)
        if bool((kl < Lk).any()):
            mask = (torch.arange(Lk, device=q.device).view(1, -1) < kl)[:, None, None, :]
    if q_scale is not None:
        q = q * q_scale
    out = F.scaled_dot_product_attention(q, k, v, attn_mask=mask, is_causal=causal, scale=softmax_scale)
    return out.transpose(1, 2).contiguous().to(out_dtype)


def model_size(w0, h0, height):
    return int(round(height * w0 / h0 / 16)) * 16, height


def windows(T, win, overlap):
    if T <= win:
        return [0]
    step = win - overlap
    starts = list(range(0, T - win + 1, step))
    if starts[-1] != T - win:
        starts.append(T - win)
    return starts


def write_video(path, frames, fps, crf=12):
    T, H, W, _ = frames.shape
    cmd = ["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}",
           "-r", f"{fps:.6f}", "-i", "-", "-c:v", "libx264", "-preset", "slow", "-crf", str(crf),
           "-pix_fmt", "yuv444p", str(path)]
    p = subprocess.Popen(cmd, stdin=subprocess.PIPE)
    p.stdin.write(np.ascontiguousarray(frames).tobytes())
    p.stdin.close()
    if p.wait() != 0:
        raise RuntimeError(f"ffmpeg failed for {path}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("clips", nargs="+")
    ap.add_argument("--domain", type=int, default=1, choices=[0, 1])
    ap.add_argument("--window", type=int, default=81, help="frames per pass (4k+1); the model was trained on 81")
    ap.add_argument("--overlap", type=int, default=20)
    ap.add_argument("--height", type=int, default=480)
    ap.add_argument("--tag", default="stereopilot")
    ap.add_argument("--max-frames", type=int, default=0, help="debug: only the first N frames")
    ap.add_argument("--ctx-cache", default=f"{DT_WORK}/stereo/_ctx", help="cache of T5 prompt embeddings (<name>.pt); when every clip has one, the 11 GB T5 encoder is never loaded")
    ap.add_argument("--no-text", action="store_true", help="experiment: zero text context instead of the prompt")
    ap.add_argument("--t5", default=None, help="T5 checkpoint (.pth, or Kijai/Comfy .safetensors incl. fp8) if the default is missing")
    args = ap.parse_args()
    assert (args.window - 1) % 4 == 0
    args.clips = [os.path.normpath(os.path.join(CWD0, c)) for c in args.clips]

    out_dir = f"{DT_WORK}/stereo/{args.tag}"
    os.makedirs(out_dir, exist_ok=True)

    from models import StereoPilot  # noqa: E402  (adds submodules/Wan2_1 to sys.path)
    import wan.modules.model as wan_model  # noqa: E402
    wan_model.flash_attention = sdpa_attention  # resolved at call time by Wan's attention modules

    config = {"model": {
        "type": "stereopilot", "ckpt_path": f"{CKPT}/Wan2.1-T2V-1.3B",
        "transformer_path": f"{CKPT}/StereoPilot.safetensors", "pretrained_path": f"{CKPT}/StereoPilot.safetensors",
        "dtype": torch.bfloat16, "transformer_dtype": torch.bfloat16}}

    clip_names = [os.path.splitext(os.path.basename(c))[0] for c in args.clips]
    dev = "cuda"
    with FileLock(GPU_LOCK):
        torch.cuda.reset_peak_memory_stats()
        t0 = time.time()
        os.makedirs(args.ctx_cache, exist_ok=True)
        cache_of = lambda n: os.path.join(args.ctx_cache, f"{n}.pt")
        need_t5 = not args.no_text and not all(os.path.exists(cache_of(n)) for n in clip_names)
        import models.wan as wanmod
        if not need_t5:  # skip loading the 11 GB encoder entirely
            class _NoT5:
                def __init__(self, *a, **k):
                    self.model = torch.nn.Identity()
            wanmod.T5EncoderModel = _NoT5
        elif args.t5:
            _T5 = wanmod.T5EncoderModel
            class _T5Cast(_T5):  # fp8 checkpoints: load, then cast to the compute dtype
                def __init__(self, *a, checkpoint_path=None, **k):
                    super().__init__(*a, checkpoint_path=args.t5, **k)
                    self.model.to(torch.bfloat16)
            wanmod.T5EncoderModel = _T5Cast
        pipe = StereoPilot.StereoPilotPipeline(config)  # T5 (unless cached) + VAE on CPU
        # 1) text: encode every prompt once (cached on disk), then drop T5 before the DiT goes to the GPU
        ctx = {}
        if args.no_text:
            for name in clip_names:
                ctx[name] = torch.zeros(1, 4096, dtype=torch.bfloat16)
        elif need_t5:
            pipe.text_encoder.model.to(dev)
            with torch.no_grad():
                for name in clip_names:
                    ctx[name] = pipe.text_encoder([PROMPTS.get(name, DEFAULT_PROMPT)], dev)[0].cpu()
                    torch.save(ctx[name], cache_of(name))
            pipe.text_encoder.model.to("cpu")
        else:
            for name in clip_names:
                ctx[name] = torch.load(cache_of(name))
        if hasattr(pipe, "text_encoder"):
            del pipe.text_encoder
        torch.cuda.empty_cache()
        # 2) DiT + VAE
        pipe.load_diffusion_model()
        pipe.register_custom_op()
        pipe.transformer.eval().to(dev)
        pipe.vae.model.to(dev)
        pipe.vae.mean, pipe.vae.std = pipe.vae.mean.to(dev), pipe.vae.std.to(dev)
        torch.set_grad_enabled(False)
        t_load = time.time() - t0
        print(f"loaded in {t_load:.1f}s, VRAM {torch.cuda.max_memory_allocated() / 1e9:.1f} GB", flush=True)

        for clip, name in zip(args.clips, clip_names):
            import cv2
            cap = cv2.VideoCapture(clip)
            w0, h0 = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH)), int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
            cap.release()
            W, H = model_size(w0, h0, args.height)
            frames, fps, n = read_frames(clip, size=(W, H))
            if args.max_frames:
                frames = frames[: args.max_frames]
            T = len(frames)
            src = frames
            if T < args.window:  # pad by holding the last frame; trimmed afterwards
                src = np.concatenate([frames, np.repeat(frames[-1:], args.window - T, 0)], 0)
            starts = windows(len(src), args.window, args.overlap)
            acc = np.zeros((len(src), H, W, 3), np.float32)
            wsum = np.zeros((len(src), 1, 1, 1), np.float32)
            torch.cuda.reset_peak_memory_stats()
            torch.cuda.synchronize()
            t1 = time.time()
            for wi, s in enumerate(starts):
                chunk = torch.from_numpy(src[s:s + args.window]).to(dev).permute(3, 0, 1, 2).float() / 127.5 - 1
                lat = pipe.vae.model.encode(chunk[None], [pipe.vae.mean, 1.0 / pipe.vae.std]).squeeze(0)
                c = ctx[name]
                vid = pipe.sample(video_condition=lat[None], context=[c], context_lens=[len(c)],
                                  domain_label=args.domain)  # (3, F, H, W) in [-1, 1]
                right = ((vid.clamp(-1, 1) + 1) * 127.5).permute(1, 2, 3, 0).float().cpu().numpy()
                # cross-fade weights: linear ramps inside the overlaps, 1 elsewhere
                w = np.ones(args.window, np.float32)
                if wi > 0:
                    ov = starts[wi - 1] + args.window - s
                    w[:ov] = np.linspace(0, 1, ov + 2, dtype=np.float32)[1:-1]
                if wi < len(starts) - 1:
                    ov = s + args.window - starts[wi + 1]
                    w[-ov:] = np.linspace(1, 0, ov + 2, dtype=np.float32)[1:-1]
                acc[s:s + args.window] += right * w[:, None, None, None]
                wsum[s:s + args.window] += w[:, None, None, None]
                print(f"  {name}: window {wi + 1}/{len(starts)} frames {s}-{s + args.window - 1}", flush=True)
            torch.cuda.synchronize()
            secs = time.time() - t1
            right = np.clip(acc / np.maximum(wsum, 1e-6), 0, 255).round().astype(np.uint8)[:T]
            path = f"{out_dir}/{name}_right.mp4"
            write_video(path, right, fps)
            meta = {
                "model_id": args.tag, "model_name": "StereoPilot (Wan2.1-T2V-1.3B, feed-forward)",
                "checkpoint": "KlingTeam/StereoPilot StereoPilot.safetensors", "native_output": "right_eye_rgb",
                "domain": {1: "3dmovie (converged)", 0: "stereo4d (parallel)"}[args.domain],
                "input_resolution": [w0, h0], "output_resolution": [W, H], "frames": T, "fps": fps,
                "window": args.window, "overlap": args.overlap, "windows": len(starts),
                "seconds_total": round(secs, 2), "fps_throughput": round(T / secs, 2), "load_seconds": round(t_load, 1),
                "peak_vram_gb": round(torch.cuda.max_memory_allocated() / 1e9, 2),
                "prompt": PROMPTS.get(name, DEFAULT_PROMPT),
                "notes": "Depth-free: right eye generated directly from the left (source) video in one DiT pass.",
            }
            with open(f"{out_dir}/{name}.json", "w") as f:
                json.dump(meta, f, indent=2)
            print(json.dumps(meta), flush=True)


if __name__ == "__main__":
    main()

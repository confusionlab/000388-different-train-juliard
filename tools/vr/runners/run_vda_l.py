"""Video Depth Anything (ViT-L, relative) runner -> depth/vda_l/<clip>.npz  (see DEPTH_SPEC.md)

Usage:
  envs/vda_l/Scripts/python.exe scripts/run_vda_l.py clips/a.mp4 [clips/b.mp4 ...] [--input_size 518]
"""
import argparse
import os
import sys
import time

import numpy as np
import torch
import torch.nn.functional as F
from filelock import FileLock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from depth_common import DT_WORK, GPU_LOCK, read_frames, save_outputs  # noqa: E402

REPO = f"{DT_WORK}/models/Video-Depth-Anything"
sys.path.insert(0, REPO)
from video_depth_anything import video_depth as vda_mod  # noqa: E402
from video_depth_anything.dinov2_layers import attention as dino_attn  # noqa: E402
from video_depth_anything.video_depth import VideoDepthAnything  # noqa: E402

CKPT = f"{REPO}/checkpoints/video_depth_anything_vitl.pth"


def _sdpa_forward(self, x):
    """Drop-in replacement for DINOv2 naive attention (xformers unavailable) using PyTorch SDPA."""
    B, N, C = x.shape
    qkv = self.qkv(x).reshape(B, N, 3, self.num_heads, C // self.num_heads).permute(2, 0, 3, 1, 4)
    x = F.scaled_dot_product_attention(qkv[0], qkv[1], qkv[2])
    x = x.transpose(1, 2).reshape(B, N, C)
    return self.proj_drop(self.proj(x))


dino_attn.Attention.forward = _sdpa_forward
dino_attn.MemEffAttention.forward = lambda self, x, attn_bias=None: _sdpa_forward(self, x)


def model_hw(input_size, w0, h0):
    """Replicates VDA's Resize(lower_bound, keep_aspect, multiple_of=14)."""
    scale = max(input_size / h0, input_size / w0)
    def c(v):
        y = int(np.round(v / 14) * 14)
        return y if y >= input_size else int(np.ceil(v / 14) * 14)
    return c(w0 * scale), c(h0 * scale)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("clips", nargs="+")
    ap.add_argument("--input_size", type=int, default=518, help="short side, multiple of 14")
    ap.add_argument("--fp32", action="store_true")
    ap.add_argument("--model_id", default="vda_l")
    ap.add_argument("--extra_note", default="", help="appended to json notes")
    args = ap.parse_args()
    assert args.input_size % 14 == 0

    dev = "cuda"
    with FileLock(GPU_LOCK):
        t0 = time.time()
        model = VideoDepthAnything(encoder="vitl", features=256, out_channels=[256, 512, 1024, 1024])
        model.load_state_dict(torch.load(CKPT, map_location="cpu"), strict=True)
        model = model.to(dev).eval()
        t_load = time.time() - t0
        for clip in args.clips:
            import cv2
            cap = cv2.VideoCapture(clip)
            w0, h0 = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH)), int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
            cap.release()
            W, H = model_hw(args.input_size, w0, h0)
            # Decode all frames (no fps resampling, no max_len) and resize straight to the network
            # resolution with INTER_AREA; VDA's own Resize then becomes a no-op and its final
            # interpolate-to-frame-size is an identity, so output stays at native network res.
            interp = cv2.INTER_AREA if W <= w0 else cv2.INTER_CUBIC
            frames, fps, n = read_frames(clip, size=(W, H), interp=interp)
            torch.cuda.reset_peak_memory_stats()
            torch.cuda.synchronize()
            t1 = time.time()
            depths, _ = model.infer_video_depth(frames, fps, input_size=args.input_size, device=dev,
                                                fp32=args.fp32)
            torch.cuda.synchronize()
            secs = time.time() - t1
            peak = torch.cuda.max_memory_allocated() / 1e9
            peak_res = torch.cuda.max_memory_reserved() / 1e9
            assert depths.shape[0] == n, (depths.shape, n)
            assert depths.shape[1:] == (H, W), (depths.shape, H, W)
            meta = {
                "model_name": "Video Depth Anything Large (relative)",
                "checkpoint": "depth-anything/Video-Depth-Anything-Large/video_depth_anything_vitl.pth",
                "native_output": "disparity",
                "input_resolution": [W, H],
                "seconds_total": round(secs, 2),
                "fps_throughput": round(n / secs, 2),
                "peak_vram_gb": round(peak, 2),
                "notes": (
                    f"Official repo offline mode (infer_video_depth: 32-frame windows, 10-frame overlap, "
                    f"keyframe scale/shift alignment). input_size={args.input_size} -> {W}x{H}. "
                    f"{'fp32' if args.fp32 else 'fp16 autocast'}. Frames decoded with cv2 at source fps "
                    f"(no resampling/max_len), resized {w0}x{h0}->{W}x{H} with "
                    f"{'INTER_AREA' if W <= w0 else 'INTER_CUBIC'}. "
                    f"Raw relative disparity stored as-is (larger=nearer). DINOv2 attention monkeypatched "
                    f"to torch SDPA (no xformers). seconds_total = inference only (excl. weight load "
                    f"{t_load:.1f}s and video decode). peak_vram = torch max_memory_allocated "
                    f"(reserved {peak_res:.2f} GB). {args.extra_note}").strip(),
            }
            save_outputs(args.model_id, clip, depths, fps, meta, rgb_frames=frames)
            print(f"[{args.model_id}] {clip}: {n} frames {W}x{H} in {secs:.1f}s, peak {peak:.2f} GB")


if __name__ == "__main__":
    main()

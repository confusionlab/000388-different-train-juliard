"""Per-frame depth baselines via Hugging Face transformers.

  python run_hf_perframe.py <model_id> <clip.mp4> [<clip.mp4> ...]

model_id:
  dav2_l    depth-anything/Depth-Anything-V2-Large-hf   (relative disparity)
  depthpro  apple/DepthPro-hf                           (metric depth -> stored as 1/Z)
Output follows DEPTH_SPEC.md.
"""
import json, sys, time
from pathlib import Path

import cv2
import numpy as np
import torch
from filelock import FileLock

ROOT = Path("C:/Users/Kiha Ahn/code/dt-work")
MODELS = {
    "dav2_l": ("Depth Anything V2 Large", "depth-anything/Depth-Anything-V2-Large-hf", "disparity"),
    "depthpro": ("Apple Depth Pro", "apple/DepthPro-hf", "metric_depth"),
}


def read_frames(path):
    cap = cv2.VideoCapture(str(path))
    fps = cap.get(cv2.CAP_PROP_FPS)
    frames = []
    while True:
        ok, f = cap.read()
        if not ok:
            break
        frames.append(cv2.cvtColor(f, cv2.COLOR_BGR2RGB))
    return frames, fps


def main():
    model_id, clips = sys.argv[1], sys.argv[2:]
    name, ckpt, native = MODELS[model_id]
    from transformers import AutoImageProcessor, AutoModelForDepthEstimation

    out_dir = ROOT / "depth" / model_id
    out_dir.mkdir(parents=True, exist_ok=True)
    with FileLock(str(ROOT / "gpu.lock")):
        proc = AutoImageProcessor.from_pretrained(ckpt)
        model = AutoModelForDepthEstimation.from_pretrained(ckpt, torch_dtype=torch.float16).cuda().eval()
        for clip in clips:
            clip = Path(clip)
            frames, fps = read_frames(clip)
            h0, w0 = frames[0].shape[:2]
            torch.cuda.reset_peak_memory_stats()
            t0 = time.time()
            outs = []
            if model_id == "dav2_l":
                # 518 short side in processor default; run at ~1036 short side for more detail (multiple of 14)
                th = 742 if w0 / h0 > 1.5 else 756
                tw = int(round(th * w0 / h0 / 14)) * 14
                bs = 8
                for i in range(0, len(frames), bs):
                    batch = frames[i:i + bs]
                    inp = proc(images=batch, return_tensors="pt", size={"height": th, "width": tw},
                               keep_aspect_ratio=False, do_resize=True)
                    with torch.no_grad():
                        pred = model(pixel_values=inp["pixel_values"].cuda().half()).predicted_depth
                    outs.append(pred.float().cpu().numpy())
                disp = np.concatenate(outs, 0)
            else:
                for f in frames:
                    inp = proc(images=f, return_tensors="pt")
                    with torch.no_grad():
                        o = model(pixel_values=inp["pixel_values"].cuda().half())
                    post = proc.post_process_depth_estimation(o, target_sizes=[(h0 // 2, w0 // 2)])[0]
                    z = post["predicted_depth"].float().cpu().numpy()
                    outs.append(1.0 / np.clip(z, 0.05, None))
                disp = np.stack(outs, 0)
            secs = time.time() - t0
            np.savez_compressed(out_dir / f"{clip.stem}.npz", disp=disp.astype(np.float16), fps=fps)
            meta = dict(model_id=model_id, model_name=name, checkpoint=ckpt, native_output=native,
                        input_resolution=[w0, h0], output_resolution=[disp.shape[2], disp.shape[1]],
                        frames=int(disp.shape[0]), seconds_total=round(secs, 1),
                        fps_throughput=round(disp.shape[0] / secs, 2),
                        peak_vram_gb=round(torch.cuda.max_memory_allocated() / 1e9, 2),
                        notes="independent per-frame inference, no temporal model")
            (out_dir / f"{clip.stem}.json").write_text(json.dumps(meta, indent=2))
            print(meta)


if __name__ == "__main__":
    main()

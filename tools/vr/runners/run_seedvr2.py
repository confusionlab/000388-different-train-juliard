"""SeedVR2 (ByteDance, one-step diffusion video restoration) upscaler for generated right-eye videos.

Upscales <work>/stereo/<src_tag>/<clip>_right.mp4 (e.g. StereoPilot's 848x480 output) to a 1080-px short
side, so the right eye matches the 1080p source left eye. The work happens in
<work>/stereo/<src_tag>_sr/<clip>_right.mp4. Wraps the numz/ComfyUI-SeedVR2_VideoUpscaler CLI
(models/SeedVR2/inference_cli.py) in the shared GPU file lock and records timings in a sidecar json.

  envs/seedvr2/Scripts/python.exe scripts/run_seedvr2.py quartet_color usa_1940s ... [--src-tag stereopilot]
      [--dit seedvr2_ema_7b_fp8_e4m3fn_mixed_block35_fp16.safetensors] [--batch 33] [--overlap 4] [--load-cap 0]
"""
import argparse
import json
import os
import subprocess
import sys
import time

from filelock import FileLock

DT_WORK = "C:/Users/Kiha Ahn/code/dt-work"
GPU_LOCK = f"{DT_WORK}/gpu.lock"
REPO = f"{DT_WORK}/models/SeedVR2"


def probe(path):
    out = subprocess.run(["ffprobe", "-v", "error", "-count_frames", "-select_streams", "v:0", "-show_entries",
                          "stream=width,height,nb_read_frames", "-of", "json", path],
                         capture_output=True, text=True, check=True).stdout
    s = json.loads(out)["streams"][0]
    return int(s["width"]), int(s["height"]), int(s["nb_read_frames"])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("clips", nargs="+")
    ap.add_argument("--src-tag", default="stereopilot")
    ap.add_argument("--dit", default="seedvr2_ema_7b_fp8_e4m3fn_mixed_block35_fp16.safetensors")
    ap.add_argument("--resolution", type=int, default=1080)
    ap.add_argument("--batch", type=int, default=33, help="frames per batch (4n+1); longer = steadier")
    ap.add_argument("--overlap", type=int, default=4, help="temporal overlap between batches")
    ap.add_argument("--load-cap", type=int, default=0, help="debug: only the first N frames")
    ap.add_argument("--out-tag", default=None)
    a = ap.parse_args()
    assert (a.batch - 1) % 4 == 0
    out_dir = f"{DT_WORK}/stereo/{a.out_tag or a.src_tag + '_sr'}"
    os.makedirs(out_dir, exist_ok=True)

    for clip in a.clips:
        src = f"{DT_WORK}/stereo/{a.src_tag}/{clip}_right.mp4"
        dst = f"{out_dir}/{clip}_right.mp4"
        w0, h0, n0 = probe(src)
        cmd = [sys.executable, "inference_cli.py", src, "--output", dst, "--output_format", "mp4",
               "--video_backend", "ffmpeg", "--dit_model", a.dit, "--resolution", str(a.resolution),
               "--batch_size", str(a.batch), "--uniform_batch_size", "--temporal_overlap", str(a.overlap),
               "--color_correction", "lab", "--vae_encode_tiled", "--vae_decode_tiled",
               "--seed", "42"]
        if a.load_cap:
            cmd += ["--load_cap", str(a.load_cap)]
        with FileLock(GPU_LOCK):
            t0 = time.time()
            r = subprocess.run(cmd, cwd=REPO, env={**os.environ, "PYTHONIOENCODING": "utf-8", "PYTHONUTF8": "1"})
            secs = time.time() - t0
        if r.returncode != 0 or not os.path.exists(dst):
            raise SystemExit(f"SeedVR2 failed for {clip} (exit {r.returncode})")
        w1, h1, n1 = probe(dst)
        expect = a.load_cap or n0
        if n1 != expect:
            raise SystemExit(f"{clip}: frame count {n1} != {expect}")
        meta = dict(model_id="seedvr2_7b", model_name="SeedVR2 7B (fp8 mixed), one-step diffusion VSR",
                    checkpoint=a.dit, source=src, input_resolution=[w0, h0], output_resolution=[w1, h1],
                    frames=n1, batch=a.batch, temporal_overlap=a.overlap, color_correction="lab",
                    seconds_total=round(secs, 1), fps_throughput=round(n1 / secs, 2))
        with open(f"{out_dir}/{clip}_sr.json", "w") as f:
            json.dump(meta, f, indent=2)
        print(json.dumps(meta), flush=True)


if __name__ == "__main__":
    main()

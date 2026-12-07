# Depth output spec (shared by all model runners)

Inputs: C:/Users/Kiha Ahn/code/dt-work/clips/<clip>.mp4  (1920x1080, 29.97 fps, ~300 frames)
More clips may appear later; runners must take clip paths as arguments.

Output per model + clip: C:/Users/Kiha Ahn/code/dt-work/depth/<model_id>/<clip>.npz
  np.savez_compressed(path, disp=<float16 array (T,H,W)>, fps=<float>)
  - T must equal the number of decoded frames of the input clip (no frame drops).
  - H,W: model's native output resolution keeping 16:9 aspect (do NOT upsample to 1080p; ~518-1024 px short side is fine).
  - `disp` = relative inverse depth ("disparity"): LARGER = NEARER. If the model outputs metric depth Z,
    store 1/Z (clip Z to >= 0.05 first). Do NOT normalize per frame. Keep raw values; consistent scale across
    the clip matters (temporal flicker is one of the comparison metrics).
And a sidecar  depth/<model_id>/<clip>.json :
  {"model_id":..., "model_name":..., "checkpoint":..., "native_output":"disparity|metric_depth|relative_depth",
   "input_resolution":[w,h], "output_resolution":[w,h], "frames":T, "seconds_total":..., "fps_throughput":...,
   "peak_vram_gb":..., "notes":"..."}

GPU: single RTX 5090 (32 GB, sm_120 Blackwell -> needs torch built for cu128+; torch 2.14.1+cu130 known good).
The GPU is shared by other agents. Wrap model load + inference in a file lock so only one job uses the GPU at a time:
    from filelock import FileLock
    with FileLock("C:/Users/Kiha Ahn/code/dt-work/gpu.lock"):  ...
(pip/uv install `filelock`). Waiting for the lock is expected.

Environments: create a separate venv per model repo under C:/Users/Kiha Ahn/code/dt-work/envs/<model_id>
using uv:  "C:/Users/Kiha Ahn/code/dt-work/venv/Scripts/python.exe" -m uv venv --python 3.12 envs/<id>
then   ... -m uv pip install --python envs/<id>/Scripts/python.exe torch torchvision --index-url https://download.pytorch.org/whl/cu130
(uv cache makes torch reinstall fast). Do not install into the shared venv.
Third-party repos go under C:/Users/Kiha Ahn/code/dt-work/models/<repo>. Your own runner scripts go in
C:/Users/Kiha Ahn/code/dt-work/scripts/run_<model_id>.py (keep them out of the third-party repo dirs).
ffmpeg/ffprobe are on PATH via ~/bin (C:/Users/Kiha Ahn/bin). Platform: Windows 11, use Git Bash / PowerShell.
xformers/flash-attn are usually unavailable on Windows for this torch; fall back to PyTorch SDPA.

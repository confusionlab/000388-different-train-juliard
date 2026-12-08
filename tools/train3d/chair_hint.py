"""Subject hint for CorridorKey: everything that is not green screen, minus the folding chairs.

The quartet sits on grey folding chairs that a green key keeps. In the 3D coach they sit on the coach's own
benches, so the chairs must go. SAM 2.1 (video, hiera-large) tracks each chair from a few clicks on the first
frame; tracking is occlusion-aware, so legs and skirts in front of a chair stay. The hint is
    rough_green_key  AND NOT  dilate(chairs)
and CorridorKey (--hint_video) turns it into a clean matte with proper hair/bow edges.

  python tools/train3d/chair_hint.py <eye.mp4> <points.json> <out_hint.mp4> [--preview out.jpg] [--src source.mp4]
With --src, the chairs are segmented on the source clip (where the clicks were made) and warped into the
eye with optical flow (eye -> source), so generated stereo views reuse the same clean chair masks.
points.json: {"chairs": [[[x, y], ...], ...], "neg": [[[x, y], ...], ...]}  (per chair: positive clicks;
optional negative clicks per chair), in pixels of the first frame.
"""
import json
import os
import subprocess
import sys

import cv2
import numpy as np
import torch

os.environ.setdefault("HF_HOME", "T:/hf_cache")
from transformers import Sam2VideoModel, Sam2VideoProcessor  # noqa: E402


def read_video(path):
    cap = cv2.VideoCapture(path)
    fps = cap.get(cv2.CAP_PROP_FPS)
    frames = []
    while True:
        ok, f = cap.read()
        if not ok:
            break
        frames.append(cv2.cvtColor(f, cv2.COLOR_BGR2RGB))
    return frames, fps


def green_key(rgb):
    """Rough key: 1 = not green screen. Catches the shadowed, low-saturation parts of the screen too, and
    drops small stray blobs (screen texture) that are not part of a musician."""
    hsv = cv2.cvtColor(rgb, cv2.COLOR_RGB2HSV).astype(np.float32)
    h, s = hsv[..., 0], hsv[..., 1] / 255
    r, g, b = [rgb[..., i].astype(np.float32) / 255 for i in range(3)]
    greenness = g - np.maximum(r, b)
    screen = (h > 33) & (h < 100) & (((s > 0.08) & (greenness > 0.015)) | (greenness > 0.06))
    m = (~screen).astype(np.uint8)
    m = cv2.morphologyEx(m, cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))
    n, lab, stats, _ = cv2.connectedComponentsWithStats(m, connectivity=8)
    keep = np.zeros(n, np.uint8)
    keep[1:] = stats[1:, cv2.CC_STAT_AREA] >= 2500
    return keep[lab]


def main():
    src, pts_path, out = sys.argv[1], sys.argv[2], sys.argv[3]
    preview = sys.argv[sys.argv.index("--preview") + 1] if "--preview" in sys.argv else None
    cfg = json.loads(open(pts_path).read())
    frames, fps = read_video(src)
    h, w = frames[0].shape[:2]
    seg_src = sys.argv[sys.argv.index("--src") + 1] if "--src" in sys.argv else None
    seg_frames = read_video(seg_src)[0] if seg_src else frames
    dev = "cuda"
    model = Sam2VideoModel.from_pretrained("facebook/sam2.1-hiera-large").to(dev, dtype=torch.bfloat16)
    proc = Sam2VideoProcessor.from_pretrained("facebook/sam2.1-hiera-large")
    sess = proc.init_video_session(video=seg_frames, inference_device=dev, dtype=torch.bfloat16)
    chairs = cfg["chairs"]
    negs = cfg.get("neg", [[] for _ in chairs])
    obj_ids = list(range(1, len(chairs) + 1))
    points = [[[list(p) for p in c] + [list(p) for p in n] for c, n in zip(chairs, negs)]]
    labels = [[[1] * len(c) + [0] * len(n) for c, n in zip(chairs, negs)]]
    proc.add_inputs_to_inference_session(inference_session=sess, frame_idx=0, obj_ids=obj_ids,
                                         input_points=points, input_labels=labels)
    model(inference_session=sess, frame_idx=0)
    chair_masks = {}
    with torch.inference_mode():
        for o in model.propagate_in_video_iterator(sess):
            m = proc.post_process_masks([o.pred_masks], original_sizes=[[h, w]], binarize=True)[0]
            chair_masks[o.frame_idx] = (m.any(0).squeeze().cpu().numpy() > 0).astype(np.uint8)
    del model
    torch.cuda.empty_cache()

    enc = subprocess.Popen(["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "gray", "-s", f"{w}x{h}",
                            "-r", f"{fps:.6f}", "-i", "-", "-c:v", "libx264", "-crf", "12", "-pix_fmt", "yuv420p", out],
                           stdin=subprocess.PIPE)
    k = np.ones((9, 9), np.uint8)
    dis = cv2.DISOpticalFlow_create(cv2.DISOPTICAL_FLOW_PRESET_MEDIUM)
    gx, gy = np.meshgrid(np.arange(w // 2, dtype=np.float32), np.arange(h // 2, dtype=np.float32))
    for i, f in enumerate(frames):
        fg = green_key(f)
        ch = chair_masks.get(min(i, len(seg_frames) - 1), np.zeros((h, w), np.uint8))
        if seg_src:  # warp the source chair mask into this view: flow eye -> source at half resolution
            a = cv2.cvtColor(cv2.resize(f, (w // 2, h // 2)), cv2.COLOR_RGB2GRAY)
            b = cv2.cvtColor(cv2.resize(seg_frames[min(i, len(seg_frames) - 1)], (w // 2, h // 2)), cv2.COLOR_RGB2GRAY)
            fl = dis.calc(a, b, None)
            m = cv2.remap(cv2.resize(ch, (w // 2, h // 2), interpolation=cv2.INTER_NEAREST), gx + fl[..., 0], gy + fl[..., 1],
                          cv2.INTER_NEAREST, borderMode=cv2.BORDER_CONSTANT)
            ch = cv2.resize(m, (w, h), interpolation=cv2.INTER_NEAREST)
        ch = cv2.dilate(ch, k)
        hint = (fg & (1 - ch)) * 255
        hint = cv2.GaussianBlur(hint.astype(np.uint8), (5, 5), 0)
        enc.stdin.write(hint.tobytes())
        if preview and i == 0:
            vis = f.copy()
            vis[ch > 0] = (vis[ch > 0] * 0.4 + np.array([255, 0, 0]) * 0.6).astype(np.uint8)
            vis[(hint > 127)] = (vis[(hint > 127)] * 0.6 + np.array([0, 255, 0]) * 0.4).astype(np.uint8)
            for c in chairs:
                for p in c:
                    cv2.circle(vis, tuple(int(v) for v in p), 8, (255, 255, 0), -1)
            cv2.imwrite(preview, cv2.cvtColor(vis, cv2.COLOR_RGB2BGR))
    enc.stdin.close()
    enc.wait()
    print("hint written", out, len(frames), "frames")


if __name__ == "__main__":
    main()

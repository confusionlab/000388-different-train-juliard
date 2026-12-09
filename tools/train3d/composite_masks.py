"""Per-musician masks for the layered composite (SAM 2.1 hiera-large, video).

Each musician (with instrument and bow) is tracked from a few clicks on frame 0 of the LEFT eye; for the right
eye the clicks are moved by the local left->right optical flow, so both eyes get the same objects. The output is
a lossless grey label video (0 = nobody, 25 * k = musician k in the order of people_clicks.json), used by
composite_pack.py to split the CorridorKey matte into an aisle-seat layer and a window-seat layer.

  python tools/train3d/composite_masks.py <eye.mp4> <clicks.json> <labels_out.mp4> [--ref eye_L.mp4] [--preview out.jpg]
clicks.json: {"people": [{"name": .., "layer": "front"|"back", "pos": [[x, y], ...], "neg": [[x, y], ...]}, ...]}
--ref: the eye the clicks were made on (when <eye.mp4> is the other eye).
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


def main():
    src, pts_path, out = sys.argv[1], sys.argv[2], sys.argv[3]
    opt = lambda k: sys.argv[sys.argv.index(k) + 1] if k in sys.argv else None  # noqa: E731
    people = json.loads(open(pts_path).read())["people"]
    frames, fps = read_video(src)
    h, w = frames[0].shape[:2]

    shift = lambda p: p  # noqa: E731
    if opt("--ref"):
        cap = cv2.VideoCapture(opt("--ref"))
        ref0 = cv2.cvtColor(cap.read()[1], cv2.COLOR_BGR2GRAY)
        cap.release()
        dis = cv2.DISOpticalFlow_create(cv2.DISOPTICAL_FLOW_PRESET_MEDIUM)
        fl = cv2.blur(dis.calc(ref0, cv2.cvtColor(frames[0], cv2.COLOR_RGB2GRAY), None), (15, 15))
        shift = lambda p: [float(p[0] + fl[int(p[1]), int(p[0]), 0]), float(p[1] + fl[int(p[1]), int(p[0]), 1])]  # noqa: E731

    dev = "cuda"
    model = Sam2VideoModel.from_pretrained("facebook/sam2.1-hiera-large").to(dev, dtype=torch.bfloat16)
    proc = Sam2VideoProcessor.from_pretrained("facebook/sam2.1-hiera-large")
    sess = proc.init_video_session(video=frames, inference_device=dev, dtype=torch.bfloat16)
    obj_ids = list(range(1, len(people) + 1))
    points = [[[shift(p) for p in pp["pos"]] + [shift(p) for p in pp.get("neg", [])] for pp in people]]
    labels = [[[1] * len(pp["pos"]) + [0] * len(pp.get("neg", [])) for pp in people]]
    # the processor wants every object to have the same number of points: pad by repeating the first click
    n = max(len(p) for p in points[0])
    for p, l in zip(points[0], labels[0]):
        while len(p) < n:
            p.append(p[0])
            l.append(l[0])
    proc.add_inputs_to_inference_session(inference_session=sess, frame_idx=0, obj_ids=obj_ids,
                                         input_points=points, input_labels=labels)
    model(inference_session=sess, frame_idx=0)

    enc = subprocess.Popen(["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "gray", "-s", f"{w}x{h}",
                            "-r", f"{fps:.6f}", "-i", "-", "-c:v", "libx264", "-qp", "0", "-preset", "veryfast",
                            "-pix_fmt", "gray", out], stdin=subprocess.PIPE)
    done = 0
    with torch.inference_mode():
        for o in model.propagate_in_video_iterator(sess):
            m = proc.post_process_masks([o.pred_masks], original_sizes=[[h, w]], binarize=False)[0]
            logit = m.float().squeeze(1)  # objects x h x w
            best, idx = logit.max(0)
            lab = torch.where(best > 0, (idx + 1) * 25, 0).to(torch.uint8).cpu().numpy()
            assert o.frame_idx == done, "frames out of order"
            enc.stdin.write(lab.tobytes())
            if done == 0 and opt("--preview"):
                vis = frames[0].copy()
                cols = [(255, 60, 60), (60, 120, 255), (60, 255, 120), (255, 220, 60)]
                for k in obj_ids:
                    sel = lab == k * 50
                    vis[sel] = (vis[sel] * 0.45 + np.array(cols[(k - 1) % 4]) * 0.55).astype(np.uint8)
                for k, (pts, ls) in enumerate(zip(points[0], labels[0])):
                    for p, l in zip(pts, ls):
                        cv2.circle(vis, (int(p[0]), int(p[1])), 7, cols[k % 4] if l else (0, 0, 0), -1)
                        cv2.circle(vis, (int(p[0]), int(p[1])), 7, (255, 255, 255), 1)
                cv2.imwrite(opt("--preview"), cv2.cvtColor(vis, cv2.COLOR_RGB2BGR))
            done += 1
    enc.stdin.close()
    enc.wait()
    print("labels written", out, done, "frames")


if __name__ == "__main__":
    main()

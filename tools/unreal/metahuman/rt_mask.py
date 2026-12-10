"""Skin-visibility metric from the mask renders (ue_rt_hook.py MH_RT=mask): red pixels = skin a garment must cover that is visible.
    python rt_mask.py <mask_root> [<mask_root_2> ...] [--min-px 150] [--sheet out.jpg]
<mask_root>/Warm/frames_<Camera>/*.png. A frame is DEFECTIVE when its largest red blob... simplified: when it has >= --min-px red pixels
(960x540: 150 px ~ a 12 x 12 px patch). Prints per camera: frames, defective frames, worst frames; writes <mask_root>/mask_metric.json.
"""
import glob
import json
import os
import sys

import numpy as np
from PIL import Image

args = sys.argv[1:]
def opt(k, d):
    return type(d)(args[args.index(k) + 1]) if k in args else d
MINPX = opt("--min-px", 150)
SHEET = opt("--sheet", "")
roots = [a for i, a in enumerate(args) if not a.startswith("--") and (i == 0 or not args[i - 1].startswith("--"))]


def classify(path):
    a = np.asarray(Image.open(path).convert("RGB")).astype(np.int16)
    r, g, b = a[..., 0], a[..., 1], a[..., 2]
    red = (r - np.maximum(g, b) > 60) & (r > 110)
    grn = (g - np.maximum(r, b) > 40) & (g > 90)
    return red, grn


summary = {}
for root in roots:
    res = {}
    for d in sorted(glob.glob(os.path.join(root, "Warm", "frames_*"))):
        cam = d.split("frames_")[-1]
        rows = []
        for f in sorted(glob.glob(os.path.join(d, "*.png"))):
            fr = int(f.split(".")[-2])
            if fr >= 1700:                       # past the take (the range end is inclusive)
                continue
            red, grn = classify(f)
            rows.append((fr, int(red.sum()), int(grn.sum())))
        rows = np.array(rows)
        bad = rows[rows[:, 1] >= MINPX]
        res[cam] = {"frames": int(len(rows)), "defective": int(len(bad)), "red_px_total": int(rows[:, 1].sum()),
                    "red_px_max": int(rows[:, 1].max()), "worst": [[int(a), int(b)] for a, b, _ in rows[np.argsort(-rows[:, 1])][:8]],
                    "defective_frames": [int(x) for x in bad[:, 0]]}
        print(f"{root} {cam}: {res[cam]['defective']}/{res[cam]['frames']} frames with >= {MINPX} red px; red px total {res[cam]['red_px_total']}, "
              f"max {res[cam]['red_px_max']}; worst {res[cam]['worst'][:5]}")
    json.dump({"min_px": MINPX, "cameras": res}, open(os.path.join(root, "mask_metric.json"), "w"), indent=1)
    summary[root] = res

if SHEET and roots:
    # worst frames of the first root next to the same frames of the others (+ red overlay)
    cams = list(summary[roots[0]])
    tiles = []
    for cam in cams:
        for fr, _ in summary[roots[0]][cam]["worst"][:3]:
            row = []
            for root in roots:
                p = glob.glob(os.path.join(root, "Warm", f"frames_{cam}", f"*.{fr:04d}.png"))
                im = Image.open(p[0]).convert("RGB").resize((480, 270)) if p else Image.new("RGB", (480, 270))
                row.append(im)
            tiles.append((f"{cam} {fr}", row))
    W = Image.new("RGB", (480 * len(roots), 270 * len(tiles)), (30, 30, 30))
    for i, (_, row) in enumerate(tiles):
        for j, im in enumerate(row):
            W.paste(im, (480 * j, 270 * i))
    W.save(SHEET, quality=88)
    print("sheet", SHEET)

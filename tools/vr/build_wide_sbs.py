"""Double-baseline stereo from a depth-free model (StereoPilot), with no warping: both eyes are generated.

StereoPilot has no depth/baseline input; it always produces one learned camera step to the right. Mirroring
gives the step to the left:
    right  = SP(source)                      one step right of the source
    left   = flip(SP(flip(source)))          one step left of the source
so (left, right) is a stereo pair with twice the baseline, centred on the original camera, and every
disoccluded area in both eyes is painted by the model (nothing is stretched).

Both eyes come out at the model's resolution (e.g. 848x480). Each is upscaled to the source size with the
same detail transfer as build_direct_sbs.py: Lanczos base + the 1080p source's high-frequency band warped
in by optical flow, skipped where the flow fails its forward/backward check.

  python tools/vr/build_wide_sbs.py --clip <work>/clips/quartet_color.mp4 \
      --right <work>/stereo/stereopilot/quartet_color_right.mp4 \
      --mirror-right <work>/stereo/stereopilot_mirror/quartet_color_right.mp4 \
      --model stereopilot_wide --out public/vr/media
"""
import argparse
import json
import sys
from pathlib import Path

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).parent))
import build_vr_media as bvm  # noqa: E402
from build_direct_sbs import Flow, detail_upscale, read_all  # noqa: E402
from build_vr_media import ffmpeg_writer, has_audio, read_frames  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--clip", required=True, help="source clip (the original camera, centre)")
    ap.add_argument("--right", required=True, help="model output for the source (one step right)")
    ap.add_argument("--mirror-right", required=True, help="model output for the mirrored source")
    ap.add_argument("--model", default="stereopilot_wide")
    ap.add_argument("--out", required=True)
    ap.add_argument("--name")
    ap.add_argument("--crf", type=int, default=19)
    a = ap.parse_args()

    clip = Path(a.clip)
    name = a.name or clip.stem
    out = Path(a.out) / name
    out.mkdir(parents=True, exist_ok=True)
    src, fps = read_frames(clip)
    W, H = bvm.W, bvm.H
    right = read_all(a.right)
    left = [np.ascontiguousarray(f[:, ::-1]) for f in read_all(a.mirror_right)]  # flip back: one step left
    n = min(len(src), len(right), len(left))
    if len({len(src), len(right), len(left)}) != 1:
        print(f"warning: frame counts source {len(src)}, right {len(right)}, left {len(left)} -> using {n}")
    h, w = right[0].shape[:2]
    flow = Flow()
    sbs = ffmpeg_writer(out / f"{a.model}_sbs.mp4", 2 * W, H, fps, clip if has_audio(clip) else None, a.crf)
    samples, confs = [], []
    for i in range(n):
        S = src[i]
        S_lo = cv2.resize(S, (w, h), interpolation=cv2.INTER_AREA)
        eyes = []
        for E in (left[i], right[i]):
            f_es = flow(E, S_lo)
            f_se = flow(S_lo, E)
            E_hi, conf = detail_upscale(E, S, S_lo, f_es, f_se)
            eyes.append(E_hi)
            confs.append(float(conf.mean()))
        if i % 10 == 0:
            f_rl = flow(right[i], left[i])  # right pixel -> its position in the left eye: x_left - x_right
            samples.append(np.percentile(f_rl[..., 0], [2, 50, 98]) / w)
        pair = np.concatenate(eyes, axis=1)
        sbs.stdin.write(pair.tobytes())
        if i == n // 2:
            cv2.imwrite(str(out / f"{a.model}_sbs_mid.jpg"), cv2.cvtColor(pair, cv2.COLOR_RGB2BGR), [cv2.IMWRITE_JPEG_QUALITY, 90])
    sbs.stdin.close()
    sbs.wait()
    dx = np.array(samples)
    meta = dict(clip=name, model=a.model, frames=n, fps=fps, sbs=True, sbsOnly=True,
                method="StereoPilot run on the source (right eye) and on the mirrored source (flipped back: left eye); "
                       "2x baseline, both eyes generated, detail transfer from the 1080p source",
                eye_resolution=[w, h], detail_confidence=round(float(np.mean(confs)), 3),
                disparity_frac_p2_p50_p98=[round(float(v), 4) for v in dx.mean(0)],
                disparity_range_frac=round(float((dx[:, 2] - dx[:, 0]).mean()), 4))
    (out / f"{a.model}.json").write_text(json.dumps(meta, indent=2))
    print(json.dumps(meta))


if __name__ == "__main__":
    main()

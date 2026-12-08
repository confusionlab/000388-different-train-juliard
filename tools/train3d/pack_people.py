"""Pack the keyed stereo quartet into one video for the viewer: public/train/quartet_stereo.mp4

    +-------------+-------------+
    | fg left     | fg right    |   CorridorKey foreground (despilled), graded out of the flat camera log
    +-------------+-------------+
    | alpha left  | alpha right |   CorridorKey matte (people only; chairs removed by the hint)
    +-------------+-------------+
One H.264 file keeps colour, matte and both eyes frame-locked on every headset (no VP9/HEVC alpha needed).

  python tools/train3d/pack_people.py --fg-l .. --a-l .. --fg-r .. --a-r .. --audio src.mp4 --out public/train/quartet_stereo.mp4
"""
import argparse
import subprocess

import cv2
import numpy as np


def frames(path):
    cap = cv2.VideoCapture(path)
    while True:
        ok, f = cap.read()
        if not ok:
            return
        yield f


def grade(bgr, contrast=1.28, sat=1.25, lift=-0.035):
    """Take the flat camera picture to a normal-contrast image (S-curve around mid grey, more saturation)."""
    x = bgr.astype(np.float32) / 255.0
    x = np.clip((x - 0.42) * contrast + 0.42 + lift, 0, 1)
    x = x * x * (3 - 2 * x) * 0.35 + x * 0.65  # gentle S
    l = x @ np.array([0.114, 0.587, 0.299], np.float32)
    x = np.clip(l[..., None] + (x - l[..., None]) * sat, 0, 1)
    return (x * 255 + 0.5).astype(np.uint8)


def main():
    ap = argparse.ArgumentParser()
    for k in ("fg-l", "a-l", "fg-r", "a-r", "audio", "out"):
        ap.add_argument(f"--{k}", required=True)
    ap.add_argument("--fps", type=float, default=30000 / 1001)
    ap.add_argument("--crf", type=int, default=17)
    a = ap.parse_args()
    cap = cv2.VideoCapture(a.fg_l)
    w, h = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH)), int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
    cap.release()
    cmd = ["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "bgr24", "-s", f"{2 * w}x{2 * h}",
           "-r", f"{a.fps:.6f}", "-i", "-", "-i", a.audio, "-map", "0:v", "-map", "1:a?", "-shortest",
           "-c:v", "libx264", "-preset", "slow", "-crf", str(a.crf), "-pix_fmt", "yuv420p", "-profile:v", "high",
           "-level", "5.1", "-maxrate", "40M", "-bufsize", "80M", "-c:a", "aac", "-b:a", "192k",
           "-movflags", "+faststart", a.out]
    enc = subprocess.Popen(cmd, stdin=subprocess.PIPE)
    n = 0
    for fl, al, fr, ar in zip(frames(a.fg_l), frames(a.a_l), frames(a.fg_r), frames(a.a_r)):
        top = np.concatenate([grade(fl), grade(fr)], 1)
        bot = np.concatenate([al, ar], 1)
        enc.stdin.write(np.concatenate([top, bot], 0).tobytes())
        n += 1
    enc.stdin.close()
    enc.wait()
    print("packed", n, "frames ->", a.out)


if __name__ == "__main__":
    main()

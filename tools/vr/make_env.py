"""Turn a generated panorama image into a 360° backdrop for the viewer: public/vr/env/<clip>.jpg

Image models return 3:2-ish "equirectangular" panoramas. This script:
  1. crops to a true 2:1 equirectangular frame centred on the horizon (keeps proportions; only sky and floor
     are trimmed, and they get stretched over the poles anyway);
  2. resizes to --width (Lanczos), optionally after an external upscale (e.g. SeedVR2 on the cropped PNG);
  3. makes the left/right edges wrap: the colour difference across the seam (vertically smoothed) is spread
     as a low-frequency correction over the outer eighth of each side, so colours meet without ghosting;
  4. calms the poles: the top/bottom rows fade toward their mean, so the sphere has no pinch at the zenith
     or nadir.

  python tools/vr/make_env.py --in .work/env_gen/quartet_color_raw.png --clip quartet_color [--width 4096]
      [--crop-only out.png]   # just write the 2:1 crop (to upscale externally first)
"""
import argparse
from pathlib import Path

import cv2
import numpy as np

HERE = Path(__file__).parent
ENV_DIR = HERE.parent.parent / "public" / "vr" / "env"


def crop_2to1(img):
    h, w = img.shape[:2]
    if abs(w / h - 2.0) < 0.01:
        return img
    if w / h < 2.0:
        nh = int(round(w / 2))
        y0 = (h - nh) // 2
        return img[y0:y0 + nh]
    nw = h * 2
    x0 = (w - nw) // 2
    return img[:, x0:x0 + nw]


def wrap_seam(img, frac=0.125):
    f = img.astype(np.float32)
    h, w = f.shape[:2]
    k = max(8, int(w * frac))
    d = f[:, :4].mean(1) - f[:, -4:].mean(1)  # (h, 3): left edge minus right edge
    d = cv2.GaussianBlur(np.ascontiguousarray(d[:, None, :]), (0, 0), sigmaX=0.1, sigmaY=h / 64)[:, 0, :]
    ramp = (1.0 - np.arange(k) / k)[None, :, None] ** 2 * 0.5
    f[:, :k] -= d[:, None, :] * ramp
    f[:, w - k:] += d[:, None, :] * ramp[:, ::-1]
    return np.clip(f, 0, 255).astype(np.uint8)


def calm_poles(img, frac=0.08):
    f = img.astype(np.float32)
    h = f.shape[0]
    k = max(4, int(h * frac))
    for rows, edge in ((range(k), 0), (range(h - k, h), h - 1)):
        mean = f[edge].mean(0)
        for y in rows:
            t = 1.0 - abs(y - edge) / k  # 1 at the pole row
            f[y] = f[y] * (1 - t ** 1.5) + mean * t ** 1.5
    return np.clip(f, 0, 255).astype(np.uint8)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--in", dest="src", required=True)
    ap.add_argument("--clip")
    ap.add_argument("--width", type=int, default=4096)
    ap.add_argument("--crop-only")
    ap.add_argument("--quality", type=int, default=90)
    ap.add_argument("--no-fix", action="store_true", help="skip seam/pole fixes (input is already a clean equirect, e.g. Skybox AI)")
    a = ap.parse_args()
    img = cv2.imread(a.src, cv2.IMREAD_COLOR)
    if img is None:
        raise SystemExit(f"cannot read {a.src}")
    img = crop_2to1(img)
    if a.crop_only:
        cv2.imwrite(a.crop_only, img)
        print(f"cropped {img.shape[1]}x{img.shape[0]} -> {a.crop_only}")
        return
    if img.shape[1] != a.width:
        interp = cv2.INTER_LANCZOS4 if a.width > img.shape[1] else cv2.INTER_AREA
        img = cv2.resize(img, (a.width, a.width // 2), interpolation=interp)
    if not a.no_fix:
        img = calm_poles(wrap_seam(img))
    ENV_DIR.mkdir(parents=True, exist_ok=True)
    out = ENV_DIR / f"{a.clip}.jpg"
    cv2.imwrite(str(out), img, [cv2.IMWRITE_JPEG_QUALITY, a.quality, cv2.IMWRITE_JPEG_PROGRESSIVE, 1])
    seam = float(np.abs(img[:, :2].astype(np.float32).mean(1) - img[:, -2:].astype(np.float32).mean(1)).mean())
    print(f"{out}  {img.shape[1]}x{img.shape[0]}  {out.stat().st_size / 1e6:.2f} MB  seam diff {seam:.1f}")


if __name__ == "__main__":
    main()

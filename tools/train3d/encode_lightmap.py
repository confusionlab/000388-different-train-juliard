"""Encode the baked HDR lightmap (linear irradiance, EXR) as an 8-bit sRGB JPEG for the browser.

    encoded = sRGB(clip(L / LMAX)),  LMAX = 99.7th percentile of the lit texels
The viewer decodes it (texture in sRGB colour space -> linear) and multiplies by lightMapIntensity = LMAX.
A light edge-preserving denoise (guided filter on luminance) removes residual path-tracing noise; the bake
margin keeps islands padded so bilinear filtering does not bleed.

  python tools/train3d/encode_lightmap.py .work/train3d/coach_lightmap.exr public/train/coach_lightmap.jpg
"""
import json
import os
import sys

os.environ["OPENCV_IO_ENABLE_OPENEXR"] = "1"
import cv2  # noqa: E402
import numpy as np  # noqa: E402


def srgb(x):
    return np.where(x <= 0.0031308, 12.92 * x, 1.055 * np.power(np.maximum(x, 0), 1 / 2.4) - 0.055)


def main():
    src, dst = sys.argv[1], sys.argv[2]
    hdr = cv2.imread(src, cv2.IMREAD_UNCHANGED)
    if hdr is None:  # OpenCV built without OpenEXR: read with the OpenEXR package
        import OpenEXR
        with OpenEXR.File(src) as f:
            ch = f.channels()
            if "RGBA" in ch or "RGB" in ch:
                px = ch["RGBA" if "RGBA" in ch else "RGB"].pixels
                hdr = px[..., [2, 1, 0]]
            else:
                hdr = np.stack([ch[c].pixels for c in ("B", "G", "R")], 2)
    hdr = hdr[..., :3].astype(np.float32)  # BGR linear
    lum = hdr.mean(2)
    lit = lum > 1e-5
    lmax = float(np.percentile(lum[lit], 99.7))
    # denoise: guided filter with the (smoothed) luminance as guide, per channel
    guide = cv2.GaussianBlur(lum, (0, 0), 1.0)
    den = np.stack([cv2.ximgproc.guidedFilter(guide, hdr[..., c], 3, (0.02 * lmax) ** 2) for c in range(3)], 2)
    enc = srgb(np.clip(den / lmax, 0, 1))
    cv2.imwrite(dst, (enc * 255 + 0.5).astype(np.uint8), [cv2.IMWRITE_JPEG_QUALITY, 93])
    meta = dict(lmax=round(lmax, 5), size=list(hdr.shape[:2]), lit_fraction=round(float(lit.mean()), 3))
    with open(os.path.splitext(dst)[0] + ".json", "w") as f:
        json.dump(meta, f, indent=2)
    print(meta)


if __name__ == "__main__":
    main()

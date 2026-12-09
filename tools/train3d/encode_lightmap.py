"""Encode the coach's baked lighting for the browser.

For every lightmap group written by build_coach.py (.work/train3d/lm_<g>.npy = linear diffuse irradiance / pi,
grime_<g>.npy = wear multiplier / 2):
  1. fill the texels between UV islands from their neighbours (so filtering and mipmaps never pull in black);
  2. denoise the irradiance with Open Image Denoise's RTLightmap filter (pip package `oidn`);
  3. multiply the grime / wear pass in;
  4. encode  sRGB(clip(L / LMAX))  as 8 bit and compress to KTX2 (UASTC) -> public/train/coach_lm_<g>.ktx2.
LMAX (shared by all groups) goes to public/train/coach_lightmap.json; the viewer multiplies by it.
The HDR reflection probe (.work/train3d/coach_probe.exr) is copied to public/train/coach_probe.exr with its
highlights soft-clipped (bright windows would otherwise sparkle in the prefiltered mips).

  python tools/train3d/encode_lightmap.py [--no-ktx] [--preview]
"""
import json
import os
import subprocess
import sys
from pathlib import Path

os.environ["OPENCV_IO_ENABLE_OPENEXR"] = "1"
import cv2  # noqa: E402
import numpy as np  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
WORK = ROOT / ".work" / "train3d"
OUT = ROOT / "public" / "train" / ("coach_dev" if "--dev" in sys.argv else "")


def read_exr(p):
    img = cv2.imread(str(p), cv2.IMREAD_UNCHANGED)
    if img is None:
        import OpenEXR
        with OpenEXR.File(str(p)) as f:
            ch = f.channels()
            key = "RGBA" if "RGBA" in ch else "RGB"
            img = ch[key].pixels[..., [2, 1, 0]]
    return np.ascontiguousarray(img[..., :3].astype(np.float32))  # BGR


def srgb(x):
    return np.where(x <= 0.0031308, 12.92 * x, 1.055 * np.power(np.maximum(x, 0), 1 / 2.4) - 0.055)


def fill_gaps(img, valid, iters=24):
    """Push colours from valid texels into invalid ones (normalised box blur, repeated)."""
    out = img * valid[..., None]
    w = valid.astype(np.float32)
    for _ in range(iters):
        if w.min() > 0:
            break
        b = cv2.blur(out, (3, 3))
        bw = cv2.blur(w, (3, 3))
        new = (w == 0) & (bw > 0)
        out[new] = b[new] / bw[new][:, None]
        w[new] = 1.0
    # whatever is still empty: a heavily blurred copy
    if w.min() == 0:
        k = 129
        b = cv2.blur(out, (k, k))
        bw = cv2.blur(w, (k, k))
        rest = w == 0
        out[rest] = b[rest] / np.maximum(bw[rest], 1e-4)[:, None]
    return out


def denoise(img):
    try:
        import oidn
    except ImportError:
        print("oidn not installed: guided filter fallback", flush=True)
        lum = img.mean(2)
        guide = cv2.GaussianBlur(lum, (0, 0), 1.0)
        return np.stack([cv2.ximgproc.guidedFilter(guide, img[..., c], 3, (0.02 * lum.max()) ** 2) for c in range(3)], 2)
    h, w = img.shape[:2]
    src = np.ascontiguousarray(img, dtype=np.float32)
    dst = np.zeros_like(src)
    dev = oidn.NewDevice()
    oidn.CommitDevice(dev)
    f = oidn.NewFilter(dev, "RTLightmap")
    oidn.SetSharedFilterImage(f, "color", src, oidn.FORMAT_FLOAT3, w, h)
    oidn.SetSharedFilterImage(f, "output", dst, oidn.FORMAT_FLOAT3, w, h)
    oidn.CommitFilter(f)
    oidn.ExecuteFilter(f)
    err = oidn.GetDeviceError(dev)
    if err and err[0]:
        print("oidn:", err, flush=True)
    oidn.ReleaseFilter(f)
    oidn.ReleaseDevice(dev)
    return dst


def main():
    groups = sorted(p.stem[3:] for p in WORK.glob("lm_*.npy"))
    data = {}
    for g in groups:
        lm = np.ascontiguousarray(np.load(WORK / f"lm_{g}.npy").astype(np.float32)[..., ::-1])       # BGR
        gr = np.ascontiguousarray(np.load(WORK / f"grime_{g}.npy").astype(np.float32)[..., ::-1])
        valid = gr.sum(2) > 1e-4                      # the grime pass is emissive everywhere a texel is used
        lm = fill_gaps(lm, valid)
        gr = fill_gaps(gr, valid)
        den = np.maximum(denoise(lm), 0)
        data[g] = (den, np.clip(gr * 2.0, 0, 2.0), valid)
        print(g, lm.shape, "used %.2f" % valid.mean(), "mean irradiance %.4f" % den[valid].mean(), flush=True)
    lum = np.concatenate([(d.mean(2) * gr.mean(2))[v] for d, gr, v in data.values()])
    lmax = float(np.percentile(lum, 99.9)) * 1.1
    meta = dict(lmax=round(lmax, 5), groups={})
    tmp = WORK / "lm_png"
    tmp.mkdir(exist_ok=True)
    jobs = ["--srgb", "--clamp", "--rdo", "0.6"] + (["--fast"] if "--fast" in sys.argv else [])
    for g, (den, gr, valid) in data.items():
        enc = srgb(np.clip(den * gr / lmax, 0, 1))
        png = tmp / f"coach_lm_{g}.png"
        cv2.imwrite(str(png), (enc * 255 + 0.5).astype(np.uint8))
        if "--preview" in sys.argv:
            cv2.imwrite(str(WORK / f"lm_preview_{g}.jpg"), cv2.resize((enc * 255).astype(np.uint8), (1536, 1536), interpolation=cv2.INTER_AREA))
        jobs += [str(png), str(OUT / f"coach_lm_{g}.ktx2")]
        meta["groups"][g] = dict(size=list(den.shape[:2]), used=round(float(valid.mean()), 3))
    probe = WORK / "coach_probe.exr"
    if probe.exists():
        p = read_exr(probe)
        knee = float(np.percentile(p.mean(2), 60)) * 12.0   # soft clip far above the interior's level
        l = p.max(2, keepdims=True)
        p = p * np.where(l > knee, (knee + (l - knee) / (1 + (l - knee) / (2 * knee))) / np.maximum(l, 1e-6), 1.0)
        import OpenEXR
        rgb = np.ascontiguousarray(p[..., ::-1]).astype(np.float16)
        with OpenEXR.File({"compression": OpenEXR.ZIP_COMPRESSION, "type": OpenEXR.scanlineimage}, {"RGB": rgb}) as f:
            f.write(str(OUT / "coach_probe.exr"))
        meta["probe"] = dict(size=list(p.shape[:2]), mean=round(float(p.mean()), 4), knee=round(knee, 3))
    (OUT / "coach_lightmap.json").write_text(json.dumps(meta, indent=2))
    print(meta, flush=True)
    if "--no-ktx" not in sys.argv:
        subprocess.run(["node", str(ROOT / "tools/train3d/coach_ktx2.cjs"), *jobs], check=True)


if __name__ == "__main__":
    main()

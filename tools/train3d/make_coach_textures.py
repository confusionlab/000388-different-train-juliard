"""Turn the FLUX source photographs (tools/train3d/gen_coach_textures.py) into the coach's texture sets.

Materials: crop the frame, flatten uneven lighting, make the tile seamless (noise-masked cross-blend with the
half-shifted copy), set the mean colour to the carriage palette, and derive a height-based normal map and a
roughness map packed as <name>_nr.png (R, G = normal x, y; B = roughness).
Exterior: a seamless far panorama (sky + horizon), and mid / near layers keyed from white with alpha.

Writes  public/textures/coach/<name>_albedo.jpg          (read by build_coach.py for the bake)
        <work>/coach/tex/<name>_{albedo,nr}.png, ext_*.png, glass_dust.png   (sources for KTX2)
and with --ktx encodes public/train/coach_tex/*.ktx2 with tools/train3d/coach_ktx2.cjs.

  python tools/train3d/make_coach_textures.py [--ktx] [name ...]
"""
import subprocess
import sys
from pathlib import Path

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[2]
RAW = Path("C:/Users/Kiha Ahn/code/dt-work/coach/tex_raw")
WORK = Path("C:/Users/Kiha Ahn/code/dt-work/coach/tex")
PUB = ROOT / "public" / "textures" / "coach"
KTX = ROOT / "public" / "train" / "coach_tex"

# name: (size, target mean sRGB, mean roughness, roughness contrast, normal strength, variation kept)
MATERIALS = {
    "mohair":       (2048, (98, 96, 60), 0.95, 0.0, 0.0, 0.7),
    "paint_greige": (2048, (150, 142, 124), 0.42, 0.9, 1.4, 1.0),
    "paint_cream":  (2048, (196, 190, 168), 0.48, 0.7, 0.8, 0.9),
    "paint_olive":  (2048, (86, 72, 48), 0.45, 0.9, 1.0, 1.0),
    "floor_wood":   (2048, (74, 56, 42), 0.55, 1.2, 1.6, 1.0),
    "aluminium":    (1024, (150, 150, 144), 0.40, 0.8, 0.8, 0.8),
}


def s2l(x):
    return np.where(x <= 0.04045, x / 12.92, ((x + 0.055) / 1.055) ** 2.4)


def l2s(x):
    x = np.clip(x, 0, 1)
    return np.where(x <= 0.0031308, 12.92 * x, 1.055 * x ** (1 / 2.4) - 0.055)


def seamless(img, band=0.24, seed=0, axes=(True, True)):
    """Blend the image with its half-shifted copy near the borders (noise-perturbed mask)."""
    h, w = img.shape[:2]
    rng = np.random.default_rng(seed)
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    dx = np.minimum(xx, w - 1 - xx) / w if axes[0] else np.full((h, w), 1.0, np.float32)
    dy = np.minimum(yy, h - 1 - yy) / h if axes[1] else np.full((h, w), 1.0, np.float32)
    d = np.minimum(dx, dy)
    n = cv2.GaussianBlur(rng.standard_normal((h, w)).astype(np.float32), (0, 0), w / 90)
    n = n / (np.abs(n).max() + 1e-6)
    t = np.clip((d + n * band * 0.35) / band, 0, 1)
    t = t * t * (3 - 2 * t)
    # keep the mask wrap-safe: exactly 0 on the border
    t[0, :] = t[-1, :] = 0 if axes[1] else t[0, :]
    if axes[0]:
        t[:, 0] = t[:, -1] = 0
    sh = np.roll(img, (h // 2 if axes[1] else 0, w // 2 if axes[0] else 0), axis=(0, 1))
    t = t[..., None] if img.ndim == 3 else t
    return img * t + sh * (1 - t)


def material(name):
    size, target, rough, rc, ns, keep = MATERIALS[name]
    src = cv2.imread(str(RAW / f"{name}.png")).astype(np.float32) / 255
    m = int(src.shape[0] * 0.08)
    src = src[m:-m, m:-m]
    lin = s2l(src)
    # flatten lighting: divide by a very low-pass of the luminance
    lum = lin.mean(2)
    low = cv2.GaussianBlur(lum, (0, 0), src.shape[0] / 9)
    lin = lin * (low.mean() / np.maximum(low, 1e-4))[..., None]
    lin = seamless(lin, seed=hash(name) % 1000)
    lin = cv2.resize(lin, (size, size), interpolation=cv2.INTER_AREA)
    mean = lin.reshape(-1, 3).mean(0)
    lin = mean + (lin - mean) * keep
    tgt = s2l(np.array(target[::-1], np.float32) / 255)
    lin = lin * (tgt / mean)
    alb = l2s(lin)
    WORK.mkdir(parents=True, exist_ok=True)
    PUB.mkdir(parents=True, exist_ok=True)
    cv2.imwrite(str(WORK / f"{name}_albedo.png"), (alb * 255 + 0.5).astype(np.uint8))
    cv2.imwrite(str(PUB / f"{name}_albedo.jpg"), (alb * 255 + 0.5).astype(np.uint8), [cv2.IMWRITE_JPEG_QUALITY, 90])
    # height from the band-passed luminance (tile-safe: wrap borders)
    g = alb.mean(2)
    pad = 64
    gp = cv2.copyMakeBorder(g, pad, pad, pad, pad, cv2.BORDER_WRAP)
    hgt = cv2.GaussianBlur(gp, (0, 0), 1.2) - cv2.GaussianBlur(gp, (0, 0), 14)
    hgt += 0.5 * (cv2.GaussianBlur(gp, (0, 0), 3.0) - cv2.GaussianBlur(gp, (0, 0), 30))
    gx = cv2.Sobel(hgt, cv2.CV_32F, 1, 0, ksize=3)[pad:-pad, pad:-pad]
    gy = cv2.Sobel(hgt, cv2.CV_32F, 0, 1, ksize=3)[pad:-pad, pad:-pad]
    k = ns * 6.0
    nx, ny = -gx * k, gy * k            # OpenGL convention (+y up), image y runs down
    nz = np.ones_like(nx)
    ln = np.sqrt(nx * nx + ny * ny + nz * nz)
    nx, ny = nx / ln, ny / ln
    # roughness: scuffed (lighter, low-pass) areas are rougher, dark clean paint glossier
    dev = cv2.GaussianBlur(gp, (0, 0), 2.0)[pad:-pad, pad:-pad]
    dev = (dev - dev.mean()) / (dev.std() + 1e-6)
    fine = np.abs(hgt[pad:-pad, pad:-pad])
    fine = fine / (fine.mean() + 1e-6)
    r = np.clip(rough + rc * (0.07 * dev + 0.05 * (fine - 1)), 0.08, 1.0)
    nr = np.stack([r, ny * 0.5 + 0.5, nx * 0.5 + 0.5], 2)   # BGR: B = roughness, G = ny, R = nx
    cv2.imwrite(str(WORK / f"{name}_nr.png"), (np.clip(nr, 0, 1) * 255 + 0.5).astype(np.uint8))
    print(name, "albedo mean", (alb.reshape(-1, 3).mean(0)[::-1] * 255).round(), "rough", r.mean().round(3), r.std().round(3), flush=True)


def horizon_row(img):
    """Row of the strongest sky-to-land brightness drop in the middle third."""
    row = cv2.GaussianBlur(img.mean(2).mean(1, keepdims=True), (0, 0), 6)[:, 0]
    h = len(row)
    d = row[:-8] - row[8:]
    lo, hi = int(h * 0.35), int(h * 0.9)
    return lo + int(np.argmax(d[lo:hi])) + 4


def join_wrap(imgs, overlap):
    """Concatenate strips horizontally with cross-faded overlaps, the last one wrapping onto the first."""
    h = imgs[0].shape[0]
    w = sum(i.shape[1] - overlap for i in imgs)
    out = np.zeros((h, w, imgs[0].shape[2]), np.float32)
    acc = np.zeros((h, w, 1), np.float32)
    x = 0
    for im in imgs:
        iw = im.shape[1]
        ramp = np.ones(iw, np.float32)
        t = (np.arange(overlap) + 0.5) / overlap
        t = t * t * (3 - 2 * t)
        ramp[:overlap] = t
        ramp[-overlap:] = t[::-1]
        idx = (x + np.arange(iw)) % w
        out[:, idx] += im * ramp[None, :, None]
        acc[:, idx] += ramp[None, :, None]
        x += iw - overlap
    return out / np.maximum(acc, 1e-6)


def exterior():
    WORK.mkdir(parents=True, exist_ok=True)
    # far: two panoramas with their horizons aligned at 62% of the height
    strips = []
    H = 768
    for n in ("ext_far_a", "ext_far_b"):
        im = cv2.imread(str(RAW / f"{n}.png")).astype(np.float32) / 255
        im = im[16:-16, 16:-16]
        hr = horizon_row(im)
        top = int(H * 0.62)
        scale = 1.0
        canvas = np.zeros((H, im.shape[1], 3), np.float32)
        y0 = top - hr
        src0, src1 = max(0, -y0), min(im.shape[0], H - y0)
        canvas[y0 + src0:y0 + src1] = im[src0:src1]
        if y0 > 0:
            canvas[:y0] = im[0:1]
        if y0 + src1 < H:                      # below the photograph: its last rows, smeared along the track
            canvas[y0 + src1:] = cv2.blur(im[src1 - 24:src1].mean(0, keepdims=True), (301, 1))
        strips.append(canvas)
        print(n, "horizon row", hr, flush=True)
    far = join_wrap(strips, 320)
    far = cv2.resize(far, (4096, 768), interpolation=cv2.INTER_AREA)
    cv2.imwrite(str(WORK / "ext_far.png"), (np.clip(far, 0, 1) * 255 + 0.5).astype(np.uint8))
    # mid / near: key from white
    def keyed(names, out, width, height=512):
        parts = []
        for n in names:
            im = cv2.imread(str(RAW / f"{n}.png")).astype(np.float32) / 255
            im = im[16:-16, 16:-16]
            white = im.min(2)
            sat = im.max(2) - im.min(2)
            a = np.clip((1.0 - white - 0.05) / 0.16, 0, 1)
            a = np.maximum(a, np.clip((sat - 0.06) / 0.10, 0, 1))
            a = cv2.GaussianBlur(a, (0, 0), 0.8)
            rgb = (im - (1 - a[..., None])) / np.maximum(a[..., None], 0.05)      # un-mix the white
            rgb = np.clip(rgb, 0, 1)
            solid = (a > 0.7).astype(np.float32)   # thin edges un-mix badly: take their colour from the solid parts
            fill = cv2.GaussianBlur(rgb * solid[..., None], (0, 0), 5) / np.maximum(cv2.GaussianBlur(solid, (0, 0), 5), 1e-3)[..., None]
            wgt = np.clip((a - 0.35) / 0.4, 0, 1)[..., None]
            rgb = np.clip(rgb * wgt + fill * (1 - wgt), 0, 1)
            # the ground strip: make everything below the lowest opaque band solid
            col = a.mean(1)
            rows = np.where(col > 0.9)[0]
            if len(rows):
                a[rows[0]:] = 1.0
                last = rows[-1]                      # below the painted ground: continue its colour
                if last < len(col) - 2:
                    rgb[last:] = rgb[max(0, last - 12):last].reshape(-1, 3).mean(0)
            parts.append(np.dstack([rgb, a]))
        strip = join_wrap(parts, 256)
        strip = cv2.resize(strip, (width, height), interpolation=cv2.INTER_AREA)
        cv2.imwrite(str(WORK / out), (np.clip(strip, 0, 1) * 255 + 0.5).astype(np.uint8))
    keyed(["ext_mid_a", "ext_mid_b"], "ext_mid.png", 4096)
    keyed(["ext_near", "ext_near"][:1] * 1, "ext_near.png", 2048)
    # glass dust: luminance on black
    d = cv2.imread(str(RAW / "glass_dust.png")).astype(np.float32) / 255
    m = int(d.shape[0] * 0.16)                 # the model drew a pane outline: keep the middle
    d = d[m:-m, m:-m].mean(2)
    d = seamless(d, band=0.2, seed=5)
    d = np.clip((d - np.percentile(d, 5)) / (np.percentile(d, 99.7) - np.percentile(d, 5)), 0, 1)
    d = cv2.resize(d, (1024, 1024), interpolation=cv2.INTER_AREA)
    cv2.imwrite(str(WORK / "glass_dust.png"), (d * 255 + 0.5).astype(np.uint8))
    print("exterior done", flush=True)


def ktx(names):
    jobs = []
    for n in names:
        if n in MATERIALS:
            jobs += ["--srgb", str(WORK / f"{n}_albedo.png"), str(KTX / f"{n}_albedo.ktx2"),
                     "--linear", str(WORK / f"{n}_nr.png"), str(KTX / f"{n}_nr.ktx2")]
    if "exterior" in names:
        jobs += ["--srgb", "--clamp"]
        for n in ("ext_far", "ext_mid", "ext_near"):
            jobs += [str(WORK / f"{n}.png"), str(KTX / f"{n}.ktx2")]
        jobs += ["--linear", str(WORK / "glass_dust.png"), str(KTX / "glass_dust.ktx2")]
    subprocess.run(["node", str(ROOT / "tools/train3d/coach_ktx2.cjs"), *jobs], check=True)


if __name__ == "__main__":
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    names = args or [*MATERIALS, "exterior"]
    for n in names:
        if n == "exterior":
            exterior()
        else:
            material(n)
    if "--ktx" in sys.argv:
        ktx(names)

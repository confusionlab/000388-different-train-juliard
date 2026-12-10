"""Tileable herringbone tweed textures for violin_left's grey-brown suit (sheet02 / character.glb): colour multiplier, normal, roughness.

    T:/dt-work/venv/Scripts/python.exe cloth_tweed_tex.py [--size 1024] [--tile-mm 40]
-> T:/unreal/metahuman/cloth/tex/tweed_color.png (linear RGB, value = colour / mean colour * 0.5: the material multiplies by 2 so the
   look json's BaseColor stays the mean colour), tweed_normal.png (OpenGL +Y, like cloth_textures.py), tweed_roughness.png
Structure (mm): herringbone columns 5 mm wide (period 10 mm), 2/2 twill ribs 1.18 mm apart, two yarn colours (warp brown-grey, weft lighter
warm grey) mixed by the twill, mottling (2-8 mm) and sparse yarn flecks (light / dark / rust / slate). Periodic by construction."""
import sys, os, math
import numpy as np
from PIL import Image

a = sys.argv[1:]
def opt(n, d): return type(d)(a[a.index(n) + 1]) if n in a else d
N, TILE = opt("--size", 1024), opt("--tile-mm", 40.0)
OUT = r"T:\unreal\metahuman\cloth\tex"
rng = np.random.default_rng(7)
mm = TILE / N
y, x = np.mgrid[0:N, 0:N] * mm                      # x across (weft), y along the grain (warp)


def pnoise(lo_mm, hi_mm):
    """periodic band-limited noise, unit std"""
    f = np.fft.fftfreq(N, d=mm)
    fx, fy = np.meshgrid(f, f); fr = np.hypot(fx, fy)
    band = (fr > 1 / hi_mm) & (fr < 1 / lo_mm)
    z = np.fft.ifft2(np.fft.fft2(rng.standard_normal((N, N))) * band).real
    return z / (z.std() + 1e-9)


COL = 5.0                                          # chevron column width
PITCH = TILE / round(TILE / 1.18)                  # twill rib spacing, integer count per tile
col = np.floor(x / COL).astype(int)
s = np.where(col % 2 == 0, 1.0, -1.0)
xl = np.mod(x, 2 * COL)
diag = y + s * xl                                  # rib coordinate (mirrored in alternate columns)
rib = 0.5 + 0.5 * np.cos(2 * math.pi * diag / PITCH)
# thread-level: warp / weft crossings 0.3 mm
th = 0.5 + 0.25 * np.cos(2 * math.pi * x / (TILE / round(TILE / 0.6))) + 0.25 * np.cos(2 * math.pi * y / (TILE / round(TILE / 0.6)))
# column seam: a fine groove where the twill reverses
seam = np.exp(-((np.mod(x + COL / 2, COL) - COL / 2) / 0.12) ** 2)
yarn = pnoise(0.25, 1.5) * 0.35                   # slub / yarn thickness variation
height = 0.65 * rib + 0.25 * th + 0.1 * yarn - 0.25 * seam

# colour: warp (the rib tops) brown-grey, weft lighter warm grey (linear)
warp = np.array([0.086, 0.072, 0.061]); weft = np.array([0.122, 0.108, 0.095])
m = np.clip(rib * 0.8 + 0.2 * th, 0, 1)[..., None]
colr = warp * m + weft * (1 - m)
mott = pnoise(2.0, 8.0)[..., None]
colr = colr * (1 + 0.08 * mott) * (1 + 0.10 * pnoise(0.08, 0.4))[..., None]      # mottling + melange (fibre colour mix)
# flecks: sparse yarn bits, ~1 mm long along the grain
fl = pnoise(0.15, 0.6)
for thr, tint in ((3.1, [1.9, 1.75, 1.55]), (-3.1, [0.45, 0.45, 0.45])):
    mask = (fl > thr) if thr > 0 else (fl < thr)
    colr = np.where(mask[..., None], colr * np.array(tint), colr)
fl2 = pnoise(0.15, 0.6)
colr = np.where((fl2 > 3.3)[..., None], colr * np.array([1.6, 1.0, 0.7]), colr)       # rust
colr = np.where((fl2 < -3.3)[..., None], colr * np.array([0.8, 0.95, 1.3]), colr)     # slate
mean = colr.reshape(-1, 3).mean(0)
mult = colr / mean
print("tweed mean colour (linear)", mean.round(4), "multiplier range", mult.min().round(2), mult.max().round(2))
Image.fromarray(np.clip(mult * 0.5 * 255 + 0.5, 0, 255).astype(np.uint8)).save(os.path.join(OUT, "tweed_color.png"))

# normal from height (central differences, periodic), strength: 0.25 mm relief
hmm = height * 0.25
gx = (np.roll(hmm, -1, 1) - np.roll(hmm, 1, 1)) / (2 * mm)
gy = (np.roll(hmm, -1, 0) - np.roll(hmm, 1, 0)) / (2 * mm)
n = np.dstack([-gx, gy, np.ones_like(gx)])        # +Y = towards image top (rows decrease)
n /= np.linalg.norm(n, axis=2, keepdims=True)
Image.fromarray(np.clip((n * 0.5 + 0.5) * 255 + 0.5, 0, 255).astype(np.uint8)).save(os.path.join(OUT, "tweed_normal.png"))
r = np.clip(0.55 + 0.35 * (1 - rib) * 0.6 + 0.1 * yarn, 0, 1)
Image.fromarray((r * 255).astype(np.uint8)).save(os.path.join(OUT, "tweed_roughness.png"))
print("TWEED OK", OUT)

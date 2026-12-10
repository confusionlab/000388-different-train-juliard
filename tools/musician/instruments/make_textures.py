"""Procedural textures for the instrument close-ups (round 2), written to T:/unreal/musician/instrument/tex/:

  T:/dt-work/venv/Scripts/python.exe tools/musician/instruments/make_textures.py [cello violin viola]

* T_Bridge_<Kind>_{D,R,N}.png  quarter-sawn maple of the bridge: cream base, faint vertical grain (the bridge's grain runs up),
  medullary-ray flecks (short horizontal flakes, a touch darker and browner, glossier than the wood around them), the string
  notches darkened with graphite and a little grime along the crown. UV = the bridge's planar map from <kind>_built.json
  ("bridge_uv": u = (x + S/2) / S, v = (z - P0 + 0.06 H) / S, mesh metres), so the notches land exactly under the strings.
* T_Ebony_{D,R,N}.png          ebony for board, nut, tailpiece, saddle, pegs: near-black brown, fine streaks along u (the board's
  length with the parts' box UVs: 1 UV unit = 100 mm), pores, polish variation.
* T_Silk_{D,N}.png             the silk wraps' weave (u along the string: metres / 0.01, v around): grey-scale, tinted per string.
* T_StringWound_N.png          a flat-wound string's winding: one helix band per texel row, tiled 40 x per u (0.25 mm pitch).
"""
import json, math, os, sys
import numpy as np
from PIL import Image, ImageDraw, ImageFilter
from scipy import ndimage

OUT = "T:/unreal/musician/instrument/tex"
WORK = "T:/unreal/musician/instrument/r2"
os.makedirs(OUT, exist_ok=True)
rng = np.random.default_rng(7)


def save(a, name, mode="RGB"):
    a = np.clip(a, 0, 1)
    Image.fromarray((a * 255 + 0.5).astype(np.uint8), mode).save(os.path.join(OUT, name))


def lin2srgb(c):
    return np.where(c <= 0.0031308, 12.92 * c, 1.055 * np.power(np.maximum(c, 0), 1 / 2.4) - 0.055)


def srgb2lin(c):
    c = np.asarray(c, dtype=np.float64) / 255.0
    return np.where(c <= 0.04045, c / 12.92, ((c + 0.055) / 1.055) ** 2.4)


def blurred(shape, sig, seed):
    """a random field blurred with gaussian sigma `sig` (pixels; scalar or (sy, sx)), wrapped; computed at reduced resolution"""
    r = np.random.default_rng(seed)
    sy, sx = (sig, sig) if np.isscalar(sig) else sig
    fy, fx = max(1, int(sy / 3)), max(1, int(sx / 3))
    small = r.random((max(4, shape[0] // fy), max(4, shape[1] // fx)))
    small = ndimage.gaussian_filter(small, (sy / fy, sx / fx), mode="wrap")
    f = ndimage.zoom(small, (shape[0] / small.shape[0], shape[1] / small.shape[1]), order=3, mode="grid-wrap")[:shape[0], :shape[1]]
    return (f - f.mean()) / (f.std() + 1e-9)


def noise(shape, scale, octaves=4, seed=0):
    """smooth value noise (sum of blurred random fields), ~0.5 +- 0.2"""
    acc = np.zeros(shape); amp = 1.0; tot = 0
    for o in range(octaves):
        acc += amp * blurred(shape, max(1.0, scale / (2 ** o)), seed * 31 + o); tot += amp; amp *= 0.5
    return 0.5 + 0.18 * acc / tot


def normal_from_height(h, strength):
    gy, gx = np.gradient(h)
    n = np.dstack([-gx * strength, gy * strength, np.ones_like(h)])
    n /= np.linalg.norm(n, axis=2, keepdims=True)
    return n * 0.5 + 0.5


# ------------------------------------------------------------------------------------------------------------- bridge maple
def bridge(kind, N=2048):
    built = json.load(open(f"{WORK}/{kind}/{kind}_built.json"))
    bi = built["bridge_uv"]; S, P0, H = bi["S"], bi["P0"], bi["H"]
    mm = N / (S * 1000)                                       # pixels per mm
    yy, xx = np.mgrid[0:N, 0:N].astype(np.float64)
    # base colour (sRGB 228 202 156 -> linear), low-frequency variation
    base = srgb2lin([228, 201, 154])
    low = noise((N, N), 8 * mm, 3, 1)
    col = np.ones((N, N, 3)) * base * (0.94 + 0.12 * (low[..., None] - 0.5) * 2)
    # vertical grain (the annual rings run up the bridge): fine lines, jittered spacing
    warp = (noise((N, N), 4 * mm, 3, 2) - 0.5) * 3 * mm
    period = 0.85 * mm
    g = 0.5 + 0.5 * np.cos(2 * np.pi * (xx + warp) / period)
    g = g ** 6                                                 # thin late-wood lines
    gv = noise((N, N), 6 * mm, 2, 3)
    col *= (1 - 0.055 * g * (0.6 + 0.8 * gv))[..., None]
    rough = 0.50 + 0.06 * (low - 0.5) + 0.03 * g
    height = -0.25 * g
    # medullary-ray flecks: short horizontal flakes
    fl = Image.new("L", (N, N), 0); dr = ImageDraw.Draw(fl)
    n_fl = int(38 * (N / mm) ** 2 / 100)                       # ~38 per cm^2
    for _ in range(n_fl):
        cx, cy = rng.random() * N, rng.random() * N
        L = (0.35 + rng.gamma(2.0, 0.45)) * mm; w = (0.07 + rng.random() * 0.20) * mm
        a = math.radians(rng.normal(0, 7))
        val = int(110 + rng.random() * 145)
        pts = []
        for k in range(14):
            t = 2 * math.pi * k / 14
            px, py = L / 2 * math.cos(t), w / 2 * math.sin(t) * (1 + 0.3 * math.cos(3 * t))
            pts.append((cx + px * math.cos(a) - py * math.sin(a), cy + px * math.sin(a) + py * math.cos(a)))
        dr.polygon(pts, fill=val)
    fl = np.asarray(fl.filter(ImageFilter.GaussianBlur(0.6)), dtype=np.float64) / 255.0
    fleck_col = srgb2lin([196, 160, 112])
    col = col * (1 - 0.75 * fl[..., None]) + fleck_col * (0.75 * fl[..., None])
    rough = rough - 0.20 * fl
    height += 0.6 * fl
    # graphite in the string notches and a little grime along the crown
    for (x, z) in bi["notches"]:
        u = (x + S / 2) / S * N; v = (1 - (z - P0 + 0.06 * H) / S) * N            # image rows run down
        d = np.hypot((xx - u) / (0.9 * mm), (yy - v) / (1.5 * mm))
        m = np.exp(-d ** 2) * 0.75
        col = col * (1 - m[..., None]) + srgb2lin([58, 54, 50]) * m[..., None]
        rough = rough * (1 - m) + 0.38 * m
    crown_v = (1 - (P0 + H - P0 + 0.06 * H) / S) * N
    gr = np.clip(1 - np.abs(yy - crown_v) / (5 * mm), 0, 1) ** 2 * 0.18 * noise((N, N), 8 * mm, 2, 5) * 2
    col *= (1 - gr[..., None])
    save(lin2srgb(col), f"T_Bridge_{kind.capitalize()}_D.png")
    save(np.clip(rough, 0.05, 1), f"T_Bridge_{kind.capitalize()}_R.png", "L")
    save(normal_from_height(ndimage.gaussian_filter(height, 0.8), 1.4), f"T_Bridge_{kind.capitalize()}_N.png")
    print("bridge", kind, "S %.1f mm, %.1f px/mm, flecks %d" % (S * 1000, mm, n_fl))


# ------------------------------------------------------------------------------------------------------------------ ebony
def ebony(N=2048):
    mm = N / 100.0                                             # 1 UV unit = 100 mm
    yy, xx = np.mgrid[0:N, 0:N].astype(np.float64)
    # streaks along u (x of the image): stretched noise
    r = np.random.default_rng(11)
    st = blurred((N, N), (0.35 * mm, 9 * mm), 11)
    st2 = blurred((N, N), (1.5 * mm, 30 * mm), 12)
    base = srgb2lin([24, 20, 18])
    col = np.ones((N, N, 3)) * base * (1 + 0.16 * st[..., None] + 0.12 * st2[..., None])
    brown = srgb2lin([46, 32, 24])
    bm = np.clip(0.5 + 0.5 * st2, 0, 1) ** 3 * 0.35
    col = col * (1 - bm[..., None]) + brown * bm[..., None]
    # pores: tiny elongated dark specks along u
    pm = Image.new("L", (N, N), 0); dr = ImageDraw.Draw(pm)
    for _ in range(int(60 * 100)):
        cx, cy = r.random() * N, r.random() * N; L = (0.3 + r.random() * 0.9) * mm; w = 0.06 * mm + r.random() * 0.05 * mm
        dr.ellipse((cx - L / 2, cy - w / 2, cx + L / 2, cy + w / 2), fill=int(150 + r.random() * 100))
    pm = np.asarray(pm.filter(ImageFilter.GaussianBlur(0.5)), dtype=np.float64) / 255
    col *= (1 - 0.6 * pm[..., None])
    rough = np.clip(0.30 + 0.05 * st + 0.10 * pm + 0.06 * (noise((N, N), 12 * mm, 3, 12) - 0.5) * 4, 0.12, 0.7)
    h = -0.6 * pm + 0.05 * st
    save(lin2srgb(col), "T_Ebony_D.png"); save(rough, "T_Ebony_R.png", "L"); save(normal_from_height(h, 1.0), "T_Ebony_N.png")
    print("ebony", N)


# -------------------------------------------------------------------------------------------------------------- silk, string
def silk(N=512):
    # u along the string (1 unit = 10 mm), v around: threads ~0.15 mm wide wound at a steep angle, two crossing layers
    yy, xx = np.mgrid[0:N, 0:N].astype(np.float64) / N
    t1 = np.abs(np.sin(np.pi * (xx * 66 + yy * 3)))            # 66 turns per 10 mm, 3 around (helix)
    t2 = np.abs(np.sin(np.pi * (xx * 66 - yy * 3)))
    weave = np.where((np.floor(xx * 66 + yy * 3) + np.floor(xx * 66 - yy * 3)) % 2 == 0, t1, t2)
    fib = noise((N, N), 2, 2, 21)
    d = 0.62 + 0.38 * weave ** 0.6 * (0.85 + 0.3 * fib)
    save(np.dstack([d, d, d]), "T_Silk_D.png"); save(normal_from_height(weave * 2.0, 3.0), "T_Silk_N.png")
    print("silk", N)


def wound(N=256):
    # one winding band per tile (the material tiles it 40 x per u = 0.25 mm pitch, plus v for the helix): flat-wound ribbons with a
    # narrow groove between them
    xx = (np.arange(N) + 0.5) / N
    prof = np.clip(1 - (np.abs(xx - 0.5) * 2) ** 10, 0, 1)    # flat top, groove at the tile edges
    h = np.tile(prof, (N, 1))
    save(normal_from_height(h * 3.0, 6.0), "T_StringWound_N.png")
    print("wound", N)


if __name__ == "__main__":
    kinds = [a for a in sys.argv[1:] if a in ("cello", "violin", "viola")] or ["cello", "violin", "viola"]
    for k in kinds: bridge(k)
    if len(sys.argv) <= 1 or "all" in sys.argv:
        ebony(); silk(); wound()


def extra(N=1024):
    """T_Noise (tileable fBm, linear) for dust / wear break-up and hair strand variation; T_Pernambuco_D (bow stick: u along)"""
    n = noise((N, N), 24, 5, 31)
    save(np.clip((n - 0.5) * 2.2 + 0.5, 0, 1), "T_Noise.png", "L")
    st = blurred((N, N), (2.0, 60.0), 41); st2 = blurred((N, N), (9.0, 200.0), 42)
    base = srgb2lin([118, 52, 28])
    col = np.ones((N, N, 3)) * base * (1 + 0.20 * st[..., None] + 0.14 * st2[..., None])
    dark = np.clip(0.5 + 0.5 * st, 0, 1) ** 4 * 0.35
    col = col * (1 - dark[..., None]) + srgb2lin([62, 24, 12]) * dark[..., None]
    save(lin2srgb(col), "T_Pernambuco_D.png")
    print("noise, pernambuco", N)


if __name__ == "__main__" and (len(sys.argv) <= 1 or "all" in sys.argv or "extra" in sys.argv):
    extra()

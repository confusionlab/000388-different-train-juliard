"""[look] round 2: generated textures (numpy, tileable) and film-stock colour-grading LUTs.
    T:/dt-work/venv/Scripts/python.exe tools/unreal/look/gen_look_tex.py [--preview]
-> T:/unreal/musician/look/tex/
  T_LK_Wear.png        RGBA masks, 2048 tileable: R paint-chip field, uniformly distributed (chip where R > 1 - coverage; clustered flakes), G vertical grime streaks (drips),
                       B fine smudge / fingerprint field, A dust speckle
  T_LK_Glass.png       RGBA 1024 (pane UV 0..1): R edge grime (corners + bottom edge, where a wiped pane keeps its dirt), G smudges /
                       wipe arcs, B rain-dried spots, A fine dust
  T_LK_GlassWave_N.png  normal map of old drawn glass (ripples along the pane, slow waviness), OpenGL green
  T_LK_LUT_Warm.png    256 x 16 colour-grading LUT (Unreal layout), display space: colour negative printed on print stock
  T_LK_LUT_Noir.png    the same for a panchromatic B/W negative (channel mix + characteristic curve); use with saturation 1
  T_LK_Newsprint.png   the folded newspaper's page (fictional masthead, illegible columns, a halftone photo)
  lut_preview.png      ramps / swatches through both LUTs (--preview)"""
import os, sys
import numpy as np
from PIL import Image

OUT = "T:/unreal/musician/look/tex"; os.makedirs(OUT, exist_ok=True)
rng = np.random.default_rng(7)


def pnoise(n, scale, aniso=(1.0, 1.0), octaves=1, gain=0.5, seed=0):
    """periodic band-limited noise in [-1, 1]-ish: white noise filtered in the Fourier domain (tiles exactly)"""
    r = np.random.default_rng(seed)
    fy = np.fft.fftfreq(n)[:, None] * n; fx = np.fft.fftfreq(n)[None, :] * n
    out = np.zeros((n, n)); amp = 1.0; tot = 0
    for o in range(octaves):
        f0 = scale * 2 ** o
        rad = np.sqrt((fx / aniso[0]) ** 2 + (fy / aniso[1]) ** 2)
        filt = np.exp(-(rad / f0) ** 2)
        w = np.fft.ifft2(np.fft.fft2(r.standard_normal((n, n))) * filt).real
        w /= w.std() + 1e-9
        out += amp * w; tot += amp; amp *= gain
    return out / tot


def sat(x): return np.clip(x, 0, 1)
def smooth(a, b, x):
    t = sat((x - a) / (b - a)); return t * t * (3 - 2 * t)


def wear():
    n = 2048
    clus = pnoise(n, 3, octaves=2, seed=1)                     # where chips cluster (large)
    flake = pnoise(n, 60, octaves=3, gain=0.55, seed=2)        # flake shapes
    edge = pnoise(n, 220, octaves=1, seed=3)                   # ragged rims
    f = flake + 0.25 * edge + 0.55 * clus
    chips = np.argsort(np.argsort(f.ravel())).reshape(f.shape) / (f.size - 1.0)    # uniform: threshold 1 - c -> coverage c
    drips = pnoise(n, 1.0, aniso=(14.0, 0.35), octaves=3, seed=4)        # long vertical streaks (v = down)
    drips = smooth(0.4, 1.6, drips + 0.4 * pnoise(n, 6, seed=5)) * smooth(-0.5, 1.0, pnoise(n, 2, seed=6))
    smudge = sat(0.5 + 0.28 * pnoise(n, 10, octaves=3, seed=8) + 0.12 * pnoise(n, 120, seed=9))
    dust = sat(smooth(2.2, 3.4, pnoise(n, 400, seed=10)) + 0.25 * smooth(0.6, 2.0, pnoise(n, 40, seed=11)))
    img = np.stack([chips, drips, smudge, dust], -1)
    Image.fromarray((img * 255 + 0.5).astype(np.uint8), "RGBA").save(f"{OUT}/T_LK_Wear.png")
    return img


def glass():
    n = 1024
    v, u = np.mgrid[0:n, 0:n] / (n - 1.0)                       # u across, v down the image = up the pane after import (V flipped)
    d_edge = np.minimum(np.minimum(u, 1 - u), np.minimum(v, 1 - v))
    corner = np.minimum(np.hypot(np.minimum(u, 1 - u), np.minimum(v, 1 - v)), 1)
    n1 = pnoise(n, 8, octaves=3, seed=21)
    grime = sat(smooth(0.06, 0.0, d_edge + 0.012 * n1) * 0.8 + smooth(0.16, 0.0, corner + 0.03 * n1) * 0.9)
    bottom = smooth(0.12, 0.0, (1 - v) + 0.02 * n1)               # the lower edge (image bottom) collects more
    grime = sat(grime + 0.6 * bottom)
    # wipe arcs: a cloth swept in arcs around a point below the pane, leaving faint streaks between passes
    cx, cy = 0.5, 1.35
    rr = np.hypot(u - cx, v - cy)
    arcs = 0.5 + 0.5 * np.sin(rr * 2 * np.pi * 9 + 2.0 * pnoise(n, 3, seed=22))
    smudge = sat(smooth(0.55, 1.0, arcs) * smooth(-0.6, 1.2, pnoise(n, 4, seed=23)) * 0.7 + 0.25 * smooth(0.5, 2.0, pnoise(n, 30, seed=24)))
    spots = np.zeros((n, n))
    for _ in range(260):                                          # dried rain spots: rings, denser near the top
        x0, y0 = rng.random(), rng.random() ** 1.6; r0 = 0.002 + 0.006 * rng.random() ** 2
        d = np.hypot((u - x0), (v - y0))
        m = d < r0 * 2.5
        if m.any(): spots[m] = np.maximum(spots[m], smooth(r0 * 1.15, r0 * 0.7, d[m]) * (0.4 + 0.6 * smooth(r0 * 0.4, r0 * 0.95, d[m])))
    dust = sat(0.35 + 0.3 * pnoise(n, 60, octaves=2, seed=25))
    img = np.stack([grime, smudge, spots, dust], -1)
    Image.fromarray((img * 255 + 0.5).astype(np.uint8), "RGBA").save(f"{OUT}/T_LK_Glass.png")


def glass_wave():
    """old drawn window glass: faint horizontal ripples (the drawing direction) + slow waviness -> normal map (OpenGL, tangent = pane)"""
    n = 1024
    h = 1.0 * pnoise(n, 1.5, aniso=(0.25, 3.0), octaves=3, seed=31) + 0.25 * pnoise(n, 6, aniso=(0.3, 2.0), seed=32) + 0.05 * pnoise(n, 30, seed=33)
    gy, gx = np.gradient(h)
    k = np.tan(np.radians(1.6)) / np.hypot(gx, gy).max()         # steepest ripple 1.6 deg (old glass distorts by a few mm at 1 m)
    nx, ny = -gx * k, -gy * k
    nz = np.sqrt(np.clip(1 - nx ** 2 - ny ** 2, 0, 1))
    img = np.stack([nx * 0.5 + 0.5, -ny * 0.5 + 0.5, nz], -1)
    Image.fromarray((np.clip(img, 0, 1) * 255 + 0.5).astype(np.uint8), "RGB").save(f"{OUT}/T_LK_GlassWave_N.png")
    print("glass wave max tilt deg", float(np.degrees(np.arcsin(np.sqrt(nx ** 2 + ny ** 2).max()))))


# ---------------------------------------------------------------- LUTs (display space, sRGB-encoded in / out)
def s2l(x): return np.where(x <= 0.04045, x / 12.92, ((x + 0.055) / 1.055) ** 2.4)
def l2s(x): x = np.clip(x, 0, 1); return np.where(x <= 0.0031308, x * 12.92, 1.055 * x ** (1 / 2.4) - 0.055)


def curve(x, contrast, pivot, black, white):
    """film-like S on display values: logistic around the pivot, renormalised to [black, white]"""
    def f(t): return 1 / (1 + np.exp(-contrast * (t - pivot)))
    y = (f(x) - f(0.0)) / (f(1.0) - f(0.0))
    return black + (white - black) * y


def warm_lut(c):
    """c: (..., 3) display sRGB in [0, 1]. A colour negative printed warm: gentle S (shadows keep detail, base fog lifts pure black to
    ~1.2 %), shadows a touch cyan-green, highlights a touch warm, saturation 0.94 with the strongest colours compressed most (film
    dyes cannot reach saturated reds / oranges), greens pulled to olive."""
    lin = s2l(c)
    Y = lin @ np.array([0.2126, 0.7152, 0.0722])
    # saturation: chroma compression (high chroma compressed more)
    d = lin - Y[..., None]; ch = np.abs(d).max(-1, keepdims=True)
    k = 0.95 / (1 + 0.6 * ch)
    lin = Y[..., None] + d * k
    # greens -> olive (hue rotation for g-dominant colours)
    gdom = sat((lin[..., 1] - np.maximum(lin[..., 0], lin[..., 2])) * 6)[..., None]
    lin = lin + gdom * (lin[..., 1:2] - lin[..., 0:1]) * np.array([0.25, 0.0, -0.1]) * 0.6
    s = l2s(np.clip(lin, 0, 1))
    # split tone in display space
    Ys = s @ np.array([0.2126, 0.7152, 0.0722])
    sh = smooth(0.45, 0.0, Ys)[..., None]; hi = smooth(0.5, 1.0, Ys)[..., None]
    s = s + sh * np.array([-0.012, 0.004, 0.010]) + hi * np.array([0.010, 0.002, -0.016])
    s = np.stack([curve(s[..., i], 3.0, 0.46, 0.012, 0.985) for i in range(3)], -1)
    return np.clip(s, 0, 1)


def noir_lut(c):
    """panchromatic B/W negative (Double-X-like): red-sensitive enough that lips / skin stay light, blue skies darker than eye; hard S on
    the print (rich blacks with a little shadow separation, paper white not clipped), faint cool-neutral silver tone."""
    lin = s2l(c)
    Y = lin @ np.array([0.34, 0.54, 0.12])
    s = l2s(Y)
    s = curve(s, 4.2, 0.45, 0.008, 0.975)
    return np.clip(np.stack([s * 0.995, s * 1.0, s * 1.012], -1), 0, 1)


def make_lut(fn, name):
    g = np.linspace(0, 1, 16)
    b, gg, r = np.meshgrid(g, g, g, indexing="ij")       # slice = blue, row = green, column = red
    c = np.stack([r, gg, b], -1)                          # (16 b, 16 g, 16 r, 3)
    o = fn(c)
    img = np.zeros((16, 256, 3))
    for bi in range(16):
        img[:, bi * 16:(bi + 1) * 16] = o[bi]
    Image.fromarray((img * 255 + 0.5).astype(np.uint8), "RGB").save(f"{OUT}/{name}")
    return fn


def preview():
    h = 40; ramp = np.linspace(0, 1, 512)
    rows = [np.stack([ramp] * 3, -1)]
    for col in ([1, 0.2, 0.1], [0.2, 0.8, 0.2], [0.1, 0.3, 1], [0.95, 0.7, 0.55], [0.55, 0.45, 0.25]):
        rows.append(ramp[:, None] * np.array(col))
    base = np.concatenate([np.repeat(r[None], h, 0) for r in rows], 0)
    out = np.concatenate([base, warm_lut(base), noir_lut(base)], 1)
    Image.fromarray((np.clip(out, 0, 1) * 255).astype(np.uint8)).save(f"{OUT}/lut_preview.png")


def newspaper_texture():
    from PIL import Image, ImageDraw, ImageFont
    rng = np.random.default_rng(3)
    Wp, Hp = 1536, 1946
    img = Image.new("RGB", (Wp, Hp), (222, 214, 192)); d = ImageDraw.Draw(img)
    def font(n, bold=False):
        for f in (("timesbd.ttf" if bold else "times.ttf"), ("georgiab.ttf" if bold else "georgia.ttf")):
            try: return ImageFont.truetype(f, n)
            except Exception: pass
        return ImageFont.load_default()
    rng = np.random.default_rng(3)
    d.text((Wp // 2, 70), "THE EVENING COURIER", font=font(118, True), fill=(28, 26, 24), anchor="mt")
    d.line((40, 210, Wp - 40, 210), fill=(30, 28, 26), width=4); d.line((40, 248, Wp - 40, 248), fill=(30, 28, 26), width=2)
    d.text((48, 218), "VOL. LXII  No. 61", font=font(24), fill=(40, 38, 35)); d.text((Wp // 2, 218), "THURSDAY, MARCH 6, 1941", font=font(24), fill=(40, 38, 35), anchor="mt")
    d.text((Wp - 48, 218), "FIVE CENTS", font=font(24), fill=(40, 38, 35), anchor="rt")
    d.text((Wp // 2, 280), "NEW LINE TO CHICAGO OPENS", font=font(92, True), fill=(25, 23, 21), anchor="mt")
    words = "the of and to in a was that for on as with by at from his it an were are which this be has had have one their not but all new been would who more city line train service said will when there station".split()
    cols = 6; cw = (Wp - 80) // cols; y0 = 420
    for c in range(cols):
        x0 = 40 + c * cw
        y = y0
        if c in (1, 2):
            if c == 1:
                d.rectangle((x0 + 6, y, x0 + 2 * cw - 6, y + 380), fill=(120, 115, 105))   # photo (halftone grey)
                for k in range(2000):
                    px, py = x0 + 6 + rng.integers(0, 2 * cw - 12), y + rng.integers(0, 380)
                    d.point((px, py), fill=(int(70 + 90 * rng.random()),) * 3)
            y += 400
        if c == 4:
            d.text((x0 + 6, y), "WAR NEWS", font=font(40, True), fill=(30, 28, 26)); y += 56
        while y < Hp - 40:
            line = " ".join(rng.choice(words, rng.integers(5, 9)))
            d.text((x0 + 6, y), line[:34], font=font(19), fill=(55, 52, 48)); y += 23
            if rng.random() < 0.04: y += 30; d.text((x0 + 6, y - 26), " ".join(rng.choice(words, 3)).upper(), font=font(26, True), fill=(35, 33, 30))
        if c < cols - 1: d.line((x0 + cw, y0, x0 + cw, Hp - 30), fill=(90, 86, 80), width=1)
    arr = np.asarray(img).astype(np.float32) / 255
    yy, xx = np.mgrid[0:Hp, 0:Wp]
    tone = 1 - 0.06 * np.exp(-((xx - Wp * 0.8) ** 2 + (yy - Hp * 0.2) ** 2) / (2 * 400 ** 2)) - 0.04 * (yy / Hp)
    arr = arr * tone[..., None] * np.array([1.0, 0.985, 0.95])
    Image.fromarray((np.clip(arr, 0, 1) * 255).astype(np.uint8)).save(f"{OUT}/T_LK_Newsprint.png")



if __name__ == "__main__":
    wear(); glass(); glass_wave(); newspaper_texture()
    make_lut(warm_lut, "T_LK_LUT_Warm.png"); make_lut(noir_lut, "T_LK_LUT_Noir.png")
    make_lut(lambda c: c, "T_LK_LUT_Identity.png")
    if "--preview" in sys.argv: preview()
    print("ok", os.listdir(OUT))

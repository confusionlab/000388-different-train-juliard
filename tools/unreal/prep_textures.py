"""Small generated textures for the Unreal build (run with any Python that has numpy + opencv):

  python tools/unreal/prep_textures.py [--out T:/unreal/src/gen] [--masks T:/dt-work/lookdev/tex]

  * detail normal maps (tileable, DirectX green): skin pores, cloth weave, fine scratches
  * neutral defaults (white, black) for texture parameters
  * the look-dev material masks of each character (<person>_m1.png: R skin, G hair, B eye opening;
    <person>_m2.png: R lips, G sheer sleeve, B gloss, A brows) as plain RGB files - the originals carry an alpha
    channel that Unreal's PNG importer would use to "fill" the colour channels.
"""
import glob
import os
import sys

import cv2
import numpy as np

def opt(name, default):
    return sys.argv[sys.argv.index(name) + 1] if name in sys.argv else default
OUT = opt("--out", "T:/unreal/src/gen")
MASKS = opt("--masks", "T:/dt-work/lookdev/tex")
os.makedirs(OUT, exist_ok=True)
rng = np.random.default_rng(3)


def tile_blur(a, sigma):
    p = int(sigma * 4) + 2                                  # wrap by hand (OpenCV filters do not take BORDER_WRAP)
    return cv2.GaussianBlur(np.pad(a, p, mode="wrap"), (0, 0), sigma)[p:-p, p:-p]


def tile_filter(a, k):
    p = k.shape[0]
    return cv2.filter2D(np.pad(a, p, mode="wrap"), -1, k)[p:-p, p:-p]


def normal_from_height(h, strength):
    dx = (np.roll(h, -1, 1) - np.roll(h, 1, 1)) * 0.5 * strength
    dy = (np.roll(h, -1, 0) - np.roll(h, 1, 0)) * 0.5 * strength
    n = np.stack([-dx, dy, np.ones_like(h)], -1)          # DirectX: green points down the image
    n /= np.linalg.norm(n, axis=-1, keepdims=True)
    return (np.clip(n * 0.5 + 0.5, 0, 1) * 255 + 0.5).astype(np.uint8)[..., ::-1]   # -> BGR for cv2


def save(name, img):
    cv2.imwrite(f"{OUT}/{name}.png", img)
    print("wrote", name, img.shape)


S = 512
# skin: pores (small dark dots) + fine criss-cross lines + soft bumps
h = tile_blur(rng.random((S, S)).astype(np.float32), 6.0)
h = (h - h.min()) / (h.max() - h.min())
pores = (rng.random((S, S)) > 0.985).astype(np.float32)
pores = tile_blur(pores, 1.1)
pores /= pores.max()
lines = np.zeros((S, S), np.float32)
for ang in (25, 75, 130):
    n = rng.random((S, S)).astype(np.float32)
    k = cv2.getGaborKernel((31, 31), 3.0, np.radians(ang), 9.0, 0.35, 0, ktype=cv2.CV_32F)
    lines += np.abs(tile_filter(n - 0.5, k))
lines /= lines.max()
save("T_SkinDetail_N", normal_from_height(0.5 * h - 0.9 * pores - 0.35 * lines, 6.0))

# cloth: plain weave (two sets of threads) with a little irregularity
y, x = np.mgrid[0:S, 0:S].astype(np.float32)
P = 16.0
warp = np.abs(np.sin(np.pi * x / P)) * (0.5 + 0.5 * np.sign(np.sin(np.pi * x / P) * np.sin(np.pi * y / P)))
weft = np.abs(np.sin(np.pi * y / P)) * (0.5 - 0.5 * np.sign(np.sin(np.pi * x / P) * np.sin(np.pi * y / P)))
h = np.maximum(warp, weft) + 0.25 * tile_blur(rng.random((S, S)).astype(np.float32), 1.2)
save("T_ClothDetail_N", normal_from_height(h, 5.0))

# mohair / velvet pile: short random fibres
h = tile_blur(rng.random((S, S)).astype(np.float32), 0.8) + 0.6 * tile_blur(rng.random((S, S)).astype(np.float32), 3.0)
save("T_PileDetail_N", normal_from_height(h, 10.0))

# scratches / handling marks for varnish, paint and metal roughness (single channel)
sc = np.zeros((1024, 1024), np.float32)
for _ in range(900):
    p = rng.random(2) * 1024
    a = rng.normal(0.2, 0.5)
    ln = rng.uniform(15, 160)
    q = p + ln * np.array([np.cos(a), np.sin(a)])
    for ox in (-1024, 0, 1024):
        for oy in (-1024, 0, 1024):
            cv2.line(sc, (int(p[0] + ox), int(p[1] + oy)), (int(q[0] + ox), int(q[1] + oy)), float(rng.uniform(0.2, 1.0)), 1, cv2.LINE_AA)
sm = tile_blur(rng.random((1024, 1024)).astype(np.float32), 24.0)
sm = (sm - sm.min()) / (sm.max() - sm.min())
fine = tile_blur(rng.random((1024, 1024)).astype(np.float32), 1.0)
wear = np.stack([np.clip(sm, 0, 1), np.clip(sc, 0, 1), np.clip((fine - 0.3) * 2.0, 0, 1)], -1)   # B smudges, G scratches, R fine noise (BGR)
save("T_Wear", (wear * 255 + 0.5).astype(np.uint8))

save("T_White", np.full((8, 8, 3), 255, np.uint8))
save("T_Black", np.zeros((8, 8, 3), np.uint8))

for f in sorted(glob.glob(f"{MASKS}/*_m[12].png")):
    im = cv2.imread(f, cv2.IMREAD_UNCHANGED)
    save("mask_" + os.path.basename(f)[:-4], np.ascontiguousarray(im[..., :3]))


# Meshy paints near-black patches into the skin (under the nose, nostrils, ear folds). Inpaint dark skin texels that are
# not brows, lashes, eyes or lips and blend the result in: gen/fix_<person>_body_albedo.jpg (used by ue_materials.py if present).
PLAYERS_TEX = opt("--players-tex", os.path.join(os.path.dirname(OUT.rstrip("/")), "players", "tex"))
for f1 in sorted(glob.glob(f"{MASKS}/*_m1.png")):
    person = os.path.basename(f1)[:-7]
    src = glob.glob(f"{PLAYERS_TEX}/{person}_body_albedo.*")
    if not src:
        continue
    alb = cv2.imread(src[0])
    H, W = alb.shape[:2]
    m1 = cv2.resize(cv2.imread(f1, cv2.IMREAD_UNCHANGED), (W, H), interpolation=cv2.INTER_LINEAR).astype(np.float32) / 255
    m2 = cv2.resize(cv2.imread(f1.replace("_m1", "_m2"), cv2.IMREAD_UNCHANGED), (W, H), interpolation=cv2.INTER_LINEAR).astype(np.float32) / 255
    skin, hair, eye = m1[..., 2], m1[..., 1], m1[..., 0]                 # BGR(A) = eye, hair, skin
    lips, brow = m2[..., 2], (m2[..., 3] if m2.shape[2] > 3 else np.zeros((H, W), np.float32))
    keep = cv2.dilate(((eye > 0.15) | (lips > 0.15) | (brow > 0.15)).astype(np.uint8), np.ones((25, 25), np.uint8)) > 0
    region = (skin + hair > 0.35) & (skin > 0.25) & ~keep
    lum = alb.astype(np.float32).mean(-1) / 255
    med = float(np.median(lum[skin > 0.9]))
    bad = region & (lum < 0.5 * med)
    bad = cv2.dilate(bad.astype(np.uint8), np.ones((9, 9), np.uint8))
    small = cv2.resize(alb, (W // 2, H // 2), interpolation=cv2.INTER_AREA)
    fixed = cv2.inpaint(small, cv2.resize(bad, (W // 2, H // 2), interpolation=cv2.INTER_NEAREST), 6, cv2.INPAINT_TELEA)
    fixed = cv2.resize(fixed, (W, H), interpolation=cv2.INTER_LINEAR)
    w = cv2.GaussianBlur(bad.astype(np.float32), (0, 0), 3.0)[..., None] * 0.85
    out = (alb * (1 - w) + fixed * w + 0.5).astype(np.uint8)
    cv2.imwrite(f"{OUT}/fix_{person}_body_albedo.jpg", out, [cv2.IMWRITE_JPEG_QUALITY, 96])
    print("skin fix", person, "median skin %.2f" % med, "texels fixed %.2f %%" % (100.0 * bad.mean()))

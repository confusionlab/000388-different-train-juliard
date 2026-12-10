"""Cellist throat patch fix (characters round 4): the composed head albedo has a fallback region at the bottom of the head UV (lower neck,
third panel of <p>_head_albedo_weights.jpg) that is lighter / pinker than the projected neck above it, with a dark outline at its edge
(the light irregular patch on the throat in the studio portraits). Re-grade the region's LOW band to the neck colour around it
(low-pass inpainted from outside the mask), keep its high band (pores), and fade the correction out towards the bottom rows that meet
the body map (unchanged there, so the head / body seam stays as it was).
    python skin_seam_fix.py --player cellist [--src <backup albedo>] [--fade0 3850 --fade1 4060] [--qa]"""
import argparse, os
import numpy as np, cv2
ap = argparse.ArgumentParser(); ap.add_argument("--player", default="cellist"); ap.add_argument("--src")
ap.add_argument("--fade0", type=int, default=3850); ap.add_argument("--fade1", type=int, default=4060); ap.add_argument("--qa", action="store_true")
a = ap.parse_args()
S = "T:/unreal/metahuman/skin"
src = a.src or f"{S}/backup_r4/{a.player}_head_albedo.png"
im = cv2.imread(src).astype(np.float32)
H, W = im.shape[:2]
wj = cv2.imread(f"{S}/{a.player}_head_albedo_weights.jpg", cv2.IMREAD_GRAYSCALE)
pw = wj.shape[1] // 3
m = cv2.resize(wj[:, 2 * pw:3 * pw], (W, H), interpolation=cv2.INTER_LINEAR).astype(np.float32) / 255
m[: H // 2] = 0                                                   # only the neck fallback (the panel also draws the scalp outline)
m = (m > 0.5).astype(np.uint8)
md = cv2.dilate(m, np.ones((61, 61), np.uint8))                   # include the dark outline (a 10-20 px shaded rim outside the mask)
# low band: blur at 1/8 size, inpaint the masked region from outside
s = 8
small = cv2.resize(im, (W // s, H // s), interpolation=cv2.INTER_AREA)
ms = cv2.resize(md, (W // s, H // s), interpolation=cv2.INTER_NEAREST)
ms = cv2.dilate(ms, np.ones((5, 5), np.uint8))
low = cv2.GaussianBlur(small, (0, 0), 6)
fill = cv2.inpaint(np.clip(low, 0, 255).astype(np.uint8), ms, 25, cv2.INPAINT_TELEA).astype(np.float32)
fill = cv2.GaussianBlur(fill, (0, 0), 4)
low_f = cv2.resize(low, (W, H), interpolation=cv2.INTER_CUBIC)
fill_f = cv2.resize(fill, (W, H), interpolation=cv2.INTER_CUBIC)
# inside the (dilated) region keep only the fine band (pores, < ~2 px): the outline rim and the stray curved line are mid-band
fine = im - cv2.GaussianBlur(im, (0, 0), 2.0)
mid_ref = cv2.GaussianBlur(im, (0, 0), 2.0) - low_f              # outside texture of the neck, for a light mid band (not flat skin)
edge = (cv2.dilate(m, np.ones((31, 31), np.uint8)) - cv2.erode(m, np.ones((31, 31), np.uint8))).astype(np.float32)
fine = fine * (1 - 0.85 * cv2.GaussianBlur(edge, (0, 0), 4)[..., None])   # the hairline edge of the old mask lives in the fine band
new = fill_f + fine + 0.25 * cv2.GaussianBlur(mid_ref, (0, 0), 3)
y = np.arange(H, dtype=np.float32)[:, None, None]
fade = np.clip((a.fade1 - y) / max(1, a.fade1 - a.fade0), 0, 1)
w = cv2.GaussianBlur(md.astype(np.float32), (0, 0), 20)[..., None] * fade
out = im * (1 - w) + new * w
cv2.imwrite(f"{S}/{a.player}_head_albedo.png", np.clip(out, 0, 255).astype(np.uint8))
if a.qa:
    c = slice(3200, 4096), slice(800, 3300)
    q = np.vstack([im[c], np.clip(out, 0, 255)[c]]).astype(np.uint8)
    cv2.imwrite(f"{S}/{a.player}_seam_fix_qa.jpg", cv2.resize(q, (q.shape[1] // 2, q.shape[0] // 2)))
print("seam fix", a.player, "mask px", int(m.sum()), "->", f"{S}/{a.player}_head_albedo.png")

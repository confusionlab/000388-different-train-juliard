"""Head (and body) base colour of the MetaHuman from the references.

  python skin_compose.py [--player cellist] [--photo face_flat_y000] [--res 4096]
In : <work>/skin/<p>_proj.png + _pos.npy (bl_bake_albedo.py: colours of the textured scan stand-in in the MetaHuman UV layout, position per texel),
     <work>/skin/<p>_T_Head_BC_VT.png, _T_Body_BC_VT.png (ue_export_tex.py: Epic's synthesized skin), <work>/head/<p>_mh_lm3d.json (head_fit.py),
     the flat-lit 4K front photo of the reference set.
Out: <work>/skin/<p>_head_albedo.png (4K sRGB), <p>_body_albedo.png, <p>_skin_report.json, QA jpgs.
Layers, bottom to top:
  1. Epic's synthesized albedo, gain-matched per channel to her skin (keeps inner lids, nostrils, mouth interior, everything below the collar);
  2. the scan stand-in's colours (whole head: ears, neck, hairline, the hair as a dark cap under the groom);
  3. the 4K front photo warped onto the face by thin-plate splines through 468 landmarks (moles, makeup, lips, brows at photo resolution),
     feathered out towards the face oval;
  then: specular highlights of the photo compressed (it is flat-lit, not cross-polarised), Epic's pore-scale colour variation multiplied back in.
"""
import argparse, json, os, sys
import cv2
import numpy as np
from scipy.interpolate import RBFInterpolator

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
CFG = json.load(open(os.path.join(HERE, "mh_config.json")))
ap = argparse.ArgumentParser()
ap.add_argument("--player", default=CFG["player"]); ap.add_argument("--photo", default="face_flat_y000"); ap.add_argument("--res", type=int, default=4096)
ap.add_argument("--photo-weight", type=float, default=1.0)
a = ap.parse_args()
W = CFG["work"]; S = f"{W}/skin/{a.player}"; R = a.res

def rd(p, size=None):
    im = cv2.imread(p, cv2.IMREAD_UNCHANGED)
    if im is None:
        raise FileNotFoundError(p)
    if im.dtype == np.uint16:
        im = (im / 257).astype(np.uint8)
    if size and im.shape[0] != size:
        im = cv2.resize(im, (size, size), interpolation=cv2.INTER_CUBIC)
    return im.astype(np.float32) / 255.0
lin = lambda c: np.where(c <= 0.04045, c / 12.92, ((c + 0.055) / 1.055) ** 2.4)
srgb = lambda c: np.where(c <= 0.0031308, c * 12.92, 1.055 * np.clip(c, 0, None) ** (1 / 2.4) - 0.055)
ss = lambda e0, e1, x: (lambda t: t * t * (3 - 2 * t))(np.clip((x - e0) / (e1 - e0), 0, 1))
blur = lambda im, s: cv2.GaussianBlur(im, (0, 0), s)

proj = rd(S + "_proj.png", R)
hit = proj[..., 3]; P = proj[..., 2::-1].copy()                       # RGB
pos = np.load(S + "_pos.npy")
if pos.shape[0] != R:
    pos = cv2.resize(pos, (R, R), interpolation=cv2.INTER_NEAREST)
valid = (np.abs(pos).sum(-1) > 1e-6)
mh = rd(S + "_T_Head_BC_VT.png", R)[..., 2::-1]
L3 = json.load(open(f"{W}/head/{a.player}_mh_lm3d.json"))
lm = np.array([p if p is not None else [np.nan] * 3 for p in L3["pts"]])
iris = np.array([p if p is not None else [np.nan] * 3 for p in L3["iris"]])
x, y, z = pos[..., 0], pos[..., 1], pos[..., 2]
lum = lambda c: c[..., 0] * 0.2126 + c[..., 1] * 0.7152 + c[..., 2] * 0.0722

# --- regions ------------------------------------------------------------------------------------------------------
chin = lm[152]; nose = lm[1]; brow_z = np.nanmean(lm[[105, 334], 2]); mouth_z = np.nanmean(lm[[13, 14], 2])
eyeL, eyeR = iris[0], iris[5]
eye_mid = (eyeL + eyeR) / 2
print("chin", chin, "eyes", eyeL, eyeR)
# skin sample for the tone match: cheeks
cheek = valid & (hit > 0.5) & (y < eye_mid[1] + 0.035) & (z < eye_mid[2] - 0.018) & (z > mouth_z + 0.004) & (np.abs(x - eye_mid[0]) > 0.022) & (np.abs(x - eye_mid[0]) < 0.05)
gain = lin(P[cheek]).mean(0) / lin(mh[cheek]).mean(0)
print("cheek texels", int(cheek.sum()), "gain", gain, "her skin sRGB", srgb(lin(P[cheek]).mean(0)), "Epic sRGB", srgb(lin(mh[cheek]).mean(0)))
mh_t = srgb(np.clip(lin(mh) * gain, 0, 1))

# clothing (the scan wears the blouse): dark, unsaturated, below the jaw
dark = (lum(P) < 0.16) & (z < chin[2] - 0.005) & valid
dark = cv2.dilate(dark.astype(np.uint8), np.ones((R // 256, R // 256), np.uint8)).astype(np.float32)
below = ss(chin[2] - 0.050, chin[2] - 0.085, z)                       # 1 well below the chin: Epic only
w_cloth = np.clip(blur(np.maximum(dark, below * valid), R / 400), 0, 1)
# inside the eye openings and their rims: Epic's (the scan has eyeball colours painted there)
def near(c, r0, r1):
    d = np.sqrt((x - c[0]) ** 2 + (z - c[2]) ** 2 + ((y - (c[1] + 0.011)) * 0.8) ** 2)
    return 1 - ss(r0, r1, d)
w_eye = np.maximum(near(eyeL, 0.0125, 0.0150), near(eyeR, 0.0125, 0.0150)) * valid
# nostrils / mouth interior: where Epic's map is much darker than its surroundings
mhl = lum(mh_t); w_hole = ss(0.45, 0.75, 1 - mhl / (blur(mhl, R / 60) + 1e-4) + 0.45) * 0
w_scan = hit * (1 - w_cloth) * (1 - w_eye)
w_scan = blur(w_scan, R / 800)
base = mh_t * (1 - w_scan[..., None]) + P * w_scan[..., None]

# --- the 4K photo through the landmarks ----------------------------------------------------------------------------
import likeness
img, _ = likeness.load(f"{W}/refs/{a.photo}.png")
r = likeness.landmarks(img)
src = lm[:, [0, 2]]
ok = ~np.isnan(src).any(1)
tps = RBFInterpolator(src[ok], r["pts"][ok], kernel="thin_plate_spline", smoothing=1e-9)
oval = likeness._mp()["oval_loop"]
ov = np.array([lm[i, [0, 2]] for i in oval if ok[i]])
# face region in (x, z): inside the oval, front side only
sel = valid & (y < np.nanmax(lm[oval, 1]) + 0.01) & (x > ov[:, 0].min() - 0.01) & (x < ov[:, 0].max() + 0.01) & (z > ov[:, 1].min() - 0.01) & (z < ov[:, 1].max() + 0.01)
ys, xs = np.nonzero(sel)
q = np.stack([x[ys, xs], z[ys, xs]], 1)
uvp = np.empty_like(q)
for i in range(0, len(q), 200000):
    uvp[i:i + 200000] = tps(q[i:i + 200000])
photo = img[..., ::-1].astype(np.float32) / 255.0
samp = np.concatenate([cv2.remap(photo, uvp[i:i + 30000, 0].astype(np.float32).reshape(-1, 1), uvp[i:i + 30000, 1].astype(np.float32).reshape(-1, 1), cv2.INTER_LANCZOS4).reshape(-1, 3)
                       for i in range(0, len(uvp), 30000)])
PH = np.zeros_like(P); PH[ys, xs] = samp
# weight: signed distance inside the oval (metres) in the x-z plane, and facing (steep sides stretch: fade with depth behind the cheeks' front)
poly = ov.astype(np.float32)
sc = 4000.0
dist = np.array([cv2.pointPolygonTest((poly * sc).astype(np.float32), (float(px_ * sc), float(pz_ * sc)), True) for px_, pz_ in q[::1]]) / sc if len(q) < 3e5 else None
if dist is None:
    # rasterise the polygon instead (fast)
    x0, x1, z0, z1 = ov[:, 0].min() - 0.02, ov[:, 0].max() + 0.02, ov[:, 1].min() - 0.02, ov[:, 1].max() + 0.02
    n = 1200
    canvas = np.zeros((n, n), np.uint8)
    pp = np.stack([(ov[:, 0] - x0) / (x1 - x0) * (n - 1), (ov[:, 1] - z0) / (z1 - z0) * (n - 1)], 1).astype(np.int32)
    cv2.fillPoly(canvas, [pp], 255)
    dt = cv2.distanceTransform(canvas, cv2.DIST_L2, 5) * (x1 - x0) / (n - 1)
    qi = np.clip(((q - [x0, z0]) / [x1 - x0, z1 - z0] * (n - 1)).round().astype(int), 0, n - 1)
    dist = dt[qi[:, 1], qi[:, 0]]
w = ss(0.004, 0.022, dist)
depth = y[ys, xs] - np.nanmin(lm[:, 1])                                # metres behind the nose tip
w *= 1 - ss(0.050, 0.075, depth)
# only what the front camera sees: frontmost surface at each (x, z) (not the inside of lips and nostrils) and facing it
cell = 0.0004
gx = ((q[:, 0] - q[:, 0].min()) / cell).astype(int); gz = ((q[:, 1] - q[:, 1].min()) / cell).astype(int)
depth_buf = np.full((gz.max() + 1, gx.max() + 1), 1e9, np.float32)
yy = y[ys, xs]
np.minimum.at(depth_buf, (gz, gx), yy)
depth_buf = cv2.erode(depth_buf, np.ones((3, 3), np.uint8))               # min filter: neighbours fill sparse cells
vis = (yy <= depth_buf[gz, gx] + 0.0025).astype(np.float32)
dpu = cv2.Sobel(pos, cv2.CV_32F, 1, 0, ksize=5); dpv = cv2.Sobel(pos, cv2.CV_32F, 0, 1, ksize=5)
nrm = np.cross(dpu, dpv); nrm /= (np.linalg.norm(nrm, axis=-1, keepdims=True) + 1e-12)
facing = np.abs(nrm[ys, xs, 1])                                           # |n . view|; the sign depends on the UV winding
w *= vis * ss(0.30, 0.62, facing)
Wp = np.zeros((R, R), np.float32); Wp[ys, xs] = w
Wp = cv2.erode(Wp, np.ones((5, 5), np.uint8))
Wp = blur(Wp, R / 1000) * (1 - w_eye) * a.photo_weight
# match the photo's colour to the scan colours at low frequency (two captures, slightly different exposure)
# the PHOTO is the colour authority (the sheet's skin tone): scan colours and Epic's map are gained to it
core = Wp > 0.6 * a.photo_weight
g2 = lin(PH[core]).mean(0) / lin(base[core]).mean(0)
print("photo skin sRGB", srgb(lin(PH[core]).mean(0)), "scan-to-photo gain", g2)
gain = gain * g2
mh_t = srgb(np.clip(lin(mh) * gain, 0, 1))
P = srgb(np.clip(lin(P) * g2, 0, 1))
base = mh_t * (1 - w_scan[..., None]) + P * w_scan[..., None]
# the photo is flat-lit, not delit: take its detail (moles, makeup edges, brows, lip texture) and mid-scale colour, leave the large-scale
# shading to the flatter scan colours
sg = R / 45
wsum = blur(Wp, sg)[..., None] + 1e-4
lowP = blur(PH * Wp[..., None], sg) / wsum; lowB = blur(base * Wp[..., None], sg) / wsum
keep = float(os.environ.get("SKIN_PHOTO_LOW", "0.35"))                   # how much of the photo's own low frequencies stays
PHc = np.clip(PH * (lowB / (lowP + 1e-4)) ** (1 - keep), 0, 1)
out = base * (1 - Wp[..., None]) + PHc * Wp[..., None]

# --- highlights of the photo, pore-scale variation --------------------------------------------------------------------
skin = (Wp > 0.3 * a.photo_weight)
l = lum(out); lo = blur(l, R / 100)
hi = np.clip(l / (lo + 1e-4) - 1.06, 0, None) * skin                   # brighter than the neighbourhood: sheen on nose, forehead, lip gloss
out = out / (1 + 1.6 * hi)[..., None]
detail = mh_t / (blur(mh_t, R / 500) + 1e-4)
out = np.clip(out * (1 + 0.5 * (np.clip(detail, 0.9, 1.1) - 1) * (w_scan * (lum(P) > 0.25))[..., None]), 0, 1)
out[~valid] = mh_t[~valid]
cv2.imwrite(S + "_head_albedo.png", (out[..., ::-1] * 255 + 0.5).astype(np.uint8))
qa = np.concatenate([cv2.resize(m, (1024, 1024)) for m in (mh_t, base, out)], 1)
cv2.imwrite(S + "_head_albedo_qa.jpg", (qa[..., ::-1] * 255).astype(np.uint8))
cv2.imwrite(S + "_head_albedo_weights.jpg", (np.concatenate([cv2.resize(m, (1024, 1024)) for m in (w_scan, Wp, w_cloth)], 1) * 255).astype(np.uint8))
# body: same gain
body = rd(S + "_T_Body_BC_VT.png")
ba = body[..., 3:] if body.shape[2] == 4 else None
# the body map must meet the lower edge of the head map (chest / shoulders of the head mesh, which is Epic's toned map there)
edge_ref = lin(out[(w_cloth > 0.9) & valid]).mean(0)
bl = lin(body[..., 2::-1])
skin_b = bl[(bl.sum(-1) > 0.15)]
gain_b = edge_ref / np.median(skin_b, axis=0)
print("body gain", gain_b, "(head gain", gain, ")")
bt = srgb(np.clip(bl * gain_b, 0, 1))
cv2.imwrite(S + "_body_albedo.png", (bt[..., ::-1] * 255 + 0.5).astype(np.uint8))
json.dump({"gain_linear": gain.tolist(), "skin_srgb": srgb(lin(P[cheek]).mean(0)).tolist(), "photo": a.photo, "res": R}, open(S + "_skin_report.json", "w"), indent=1)
print("wrote", S + "_head_albedo.png")

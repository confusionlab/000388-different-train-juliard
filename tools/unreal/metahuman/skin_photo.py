"""Option 2 skin: photo-mapped, DELIT head albedo in the MetaHuman head UV layout (+ a tone-matched body map).

  python skin_photo.py [--player cellist] [--base-head PNG] [--base-body PNG] [--views y000,y045,y-45,y090,y-90]
                       [--anchor 0.35] [--detail 0.5] [--ao 0.7]
In : <work>/skin/<p>_pos.npy (bl_bake_albedo.py), <p>_geo_nrm.npy + _geo_ao.npy (bl_bake_geo.py), <work>/head/<p>_mh_lm3d.json,
     <work>/refs/face_flat_<view>.png, <work>/hair/<p>_scalp_mask.png, base maps (default: skin/<p>_opt1_T_{Head,Body}_BC_VT.png when they
     exist, else skin/<p>_T_{Head,Body}_BC_VT.png).
Out: <work>/skin/<p>_head_albedo_photo.png, <p>_body_albedo_photo.png (4K sRGB), <p>_photo_report.json, qa_photo/*.jpg.
Per view: camera from the 3D landmarks of the final head (solvePnP, 85 mm) + a thin-plate residual through the photo's 468 landmarks,
z-buffer visibility, facing weight; photo-space masks (segmenter hair/clothes, eyes + lash margin, brows, mouth interior, dark holes =
nostrils / ear canals, baby hairs near the hairline); sampled into UV; delit = colour / (2nd-order SH irradiance fitted to the luminance on
clean skin texels x AO^k); colour-matched to the front view; blended by facing. Then: specular removal (luminance above the local diffuse
estimate, removed as white), a partial mid-frequency luminance anchor to the (delit) base, exposure matched to the base on the cheeks.
Masked areas (eyes, inner lids, mouth interior, nostrils, scalp) show the base gained by her global skin hue; brows / lash margins /
hairline get the base harmonised to the local photo colour; the base's pore-scale colour variation is multiplied back over the photo.
"""
import argparse, json, os, sys, time
import cv2
import numpy as np
from scipy.interpolate import RBFInterpolator

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
CFG = json.load(open(os.path.join(HERE, "mh_config.json")))
W = CFG["work"]
ap = argparse.ArgumentParser()
ap.add_argument("--player", default=CFG["player"]); ap.add_argument("--res", type=int, default=4096)
ap.add_argument("--base-head"); ap.add_argument("--base-body")
ap.add_argument("--views", default="y000,y045,y-45,y090,y-90")
ap.add_argument("--anchor", type=float, default=0.6, help="0..1: pull of the photo's mid-frequency luminance toward the base's")
ap.add_argument("--detail", type=float, default=0.5, help="strength of the base's pore-scale colour variation over the photo")
ap.add_argument("--ao", type=float, default=0.35, help="exponent of the baked AO divided out")
ap.add_argument("--tag", default="photo")
a = ap.parse_args()
S = f"{W}/skin/{a.player}"; R = a.res; L = 1024; QA = f"{W}/skin/qa_photo"
os.makedirs(QA, exist_ok=True)
pick = lambda arg, opt1, cur: arg or (opt1 if os.path.exists(opt1) else cur)
a.base_head = pick(a.base_head, S + "_opt1_T_Head_BC_VT.png", S + "_T_Head_BC_VT.png")
a.base_body = pick(a.base_body, S + "_opt1_T_Body_BC_VT.png", S + "_T_Body_BC_VT.png")
t0 = time.time()
log = lambda *m: print("[%5.1fs]" % (time.time() - t0), *m, flush=True)
log("base head", a.base_head, "| base body", a.base_body)

lin = lambda c: np.where(c <= 0.04045, c / 12.92, ((c + 0.055) / 1.055) ** 2.4).astype(np.float32)
srgb = lambda c: np.where(c <= 0.0031308, c * 12.92, 1.055 * np.clip(c, 0, None) ** (1 / 2.4) - 0.055).astype(np.float32)
ss = lambda e0, e1, x: (lambda t: t * t * (3 - 2 * t))(np.clip((x - e0) / (e1 - e0), 0, 1)).astype(np.float32)
blur = lambda im, s: cv2.GaussianBlur(im, (0, 0), s)
lum = lambda c: c[..., 0] * 0.2126 + c[..., 1] * 0.7152 + c[..., 2] * 0.0722
up = lambda im: cv2.resize(im, (R, R), interpolation=cv2.INTER_LINEAR)
dn = lambda im: cv2.resize(im, (L, L), interpolation=cv2.INTER_AREA)

def nblur(x, m, s):
    """normalised (masked) gaussian blur"""
    den = np.maximum(blur(m, s), 1e-5)
    if x.ndim == 3:
        return blur(x * m[..., None], s) / den[..., None]
    return blur(x * m, s) / den

def rd(p, size=None, gray=False):
    im = cv2.imread(p, cv2.IMREAD_UNCHANGED)
    if im is None:
        raise FileNotFoundError(p)
    if im.dtype == np.uint16:
        im = (im / 257).astype(np.uint8)
    if size and im.shape[0] != size:
        im = cv2.resize(im, (size, size), interpolation=cv2.INTER_CUBIC)
    im = im.astype(np.float32) / 255.0
    if gray and im.ndim == 3:
        im = im[..., 0]
    return im

# --- UV-space geometry ---------------------------------------------------------------------------------------------
pos = np.load(S + "_pos.npy")
if pos.shape[0] != R:
    pos = cv2.resize(pos, (R, R), interpolation=cv2.INTER_NEAREST)
valid = (np.abs(pos).sum(-1) > 1e-6)
validf = valid.astype(np.float32)
nrm = np.load(S + "_geo_nrm.npy").astype(np.float32); ao = np.load(S + "_geo_ao.npy").astype(np.float32)
nrm = up(nrm); nrm /= np.linalg.norm(nrm, axis=-1, keepdims=True) + 1e-8; ao = np.clip(up(ao), 0.05, 1)
baseH = rd(a.base_head, R); alphaH = baseH[..., 3] if baseH.shape[2] == 4 else None
base = lin(baseH[..., 2::-1].copy())                                     # linear RGB
scalp = rd(f"{W}/hair/{a.player}_scalp_mask.png", R, gray=True)
L3 = json.load(open(f"{W}/head/{a.player}_mh_lm3d.json"))
lm = np.array([p if p is not None else [np.nan] * 3 for p in L3["pts"]], np.float64)
ok3 = ~np.isnan(lm).any(1)
x, y, z = pos[..., 0], pos[..., 1], pos[..., 2]
chin_z = lm[152, 2]
eye_mid = np.nanmean(lm[[33, 133, 263, 362]], 0)
mouth_z = np.nanmean(lm[[13, 14], 2])
vy, vx = np.nonzero(valid)
P3 = pos[vy, vx].astype(np.float64)
log("valid texels", len(vy))

# --- photo-space landmark sets (MediaPipe 468 mesh) -------------------------------------------------------------
EYE_R = [33, 246, 161, 160, 159, 158, 157, 173, 133, 155, 154, 153, 145, 144, 163, 7]
EYE_L = [263, 466, 388, 387, 386, 385, 384, 398, 362, 382, 381, 380, 374, 373, 390, 249]
BROW_R = [46, 53, 52, 65, 55, 70, 63, 105, 66, 107]
BROW_L = [276, 283, 282, 295, 285, 300, 293, 334, 296, 336]
LIP_IN = [78, 191, 80, 81, 82, 13, 312, 311, 310, 415, 308, 324, 318, 402, 317, 14, 87, 178, 88, 95]
LIP_OUT = [61, 185, 40, 39, 37, 0, 267, 269, 270, 409, 291, 375, 321, 405, 314, 17, 84, 181, 91, 146]
NOSE_LOW = [48, 278, 98, 327, 2, 94, 64, 294, 240, 460, 219, 439]

def photo_masks(img, pts):
    """-> dict of float masks at photo resolution: use (clean skin), hard (eye opening, mouth interior, holes), brow, lip, lash"""
    H, Wd = img.shape[:2]
    import likeness
    iod = np.linalg.norm(pts[EYE_R].mean(0) - pts[EYE_L].mean(0))
    # segmentation on a head crop
    x0, y0 = pts.min(0); x1, y1 = pts.max(0); cx, cy = (x0 + x1) / 2, (y0 + y1) / 2; side = max(x1 - x0, y1 - y0) * 2.0
    X0, Y0 = int(max(0, cx - side / 2)), int(max(0, cy - side / 2)); X1, Y1 = int(min(Wd, cx + side / 2)), int(min(H, cy + side / 2))
    pr = likeness._seg_probs(img[Y0:Y1, X0:X1])
    full = np.zeros((H, Wd, pr.shape[2]), np.float32); full[..., 0] = 1; full[Y0:Y1, X0:X1] = pr
    skin = full[..., 2] + full[..., 3]; hair = full[..., 1]
    g = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY).astype(np.float32) / 255
    hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV).astype(np.float32) / 255
    # hair: segmenter + dark low-saturation pixels next to it; baby hairs = thin dark lines (black-hat) near the hair
    k = int(iod * 0.06) | 1
    bh = cv2.morphologyEx(g, cv2.MORPH_BLACKHAT, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k, k)))
    hairb = (hair > 0.5).astype(np.uint8)
    near_hair = cv2.dilate(hairb, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (int(iod * 0.35) | 1,) * 2)).astype(bool)
    strands = near_hair & (bh > 0.035)
    dark = near_hair & (g < 0.22) & (hsv[..., 1] < 0.55)
    hairm = np.maximum(hair, (strands | dark).astype(np.float32))
    hairm = cv2.dilate(hairm, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (int(iod * 0.04) | 1,) * 2))
    def poly(idx, grow=0.0, shift_up=0.0, hull=False):
        m = np.zeros((H, Wd), np.uint8)
        p = pts[idx].copy()
        if hull:
            p = cv2.convexHull(p.astype(np.float32)).reshape(-1, 2)
        cv2.fillPoly(m, [np.round(p).astype(np.int32)], 1)
        if shift_up:
            q = p.copy(); q[:, 1] -= shift_up * iod
            cv2.fillPoly(m, [np.round(q).astype(np.int32)], 1)
        if grow:
            r = int(grow * iod) | 1
            m = cv2.dilate(m, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (r, r)))
        return m.astype(np.float32)
    eye_hard = np.maximum(poly(EYE_R, 0.03), poly(EYE_L, 0.03))
    lash = np.maximum(poly(EYE_R, 0.10, 0.05), poly(EYE_L, 0.10, 0.05))       # lashes + lid margins (upper lashes reach higher)
    brow = np.maximum(poly(BROW_R, 0.10, hull=True), poly(BROW_L, 0.10, hull=True))
    mouth = poly(LIP_IN, 0.012)
    lip = poly(LIP_OUT, 0.01)
    lipzone = poly(LIP_OUT, 0.12)                                     # lips are dark in grey and the lip creases are shaded: no hole search there
    # dark holes (nostrils, ear canals): much darker than the neighbourhood, not mole-sized
    lo = blur(g, iod * 0.08)
    holes = ((g < 0.62 * lo) & (skin > 0.3) & (lipzone < 0.5)).astype(np.uint8)
    n, lab, st, _ = cv2.connectedComponentsWithStats(holes, 8)
    keep = np.zeros(n, bool); keep[1:] = st[1:, cv2.CC_STAT_AREA] > (0.05 * iod) ** 2
    holes = keep[lab].astype(np.uint8)
    nose_box = poly(NOSE_LOW, 0.02, hull=True)
    nos = ((g < 0.6 * lo) & (nose_box > 0) & (lipzone < 0.5)).astype(np.uint8)        # nostrils: looser threshold inside the nose base
    holes = cv2.dilate(np.maximum(holes, nos), cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (int(iod * 0.05) | 1,) * 2)).astype(np.float32)
    hard = np.maximum.reduce([eye_hard, mouth, holes])
    fe = iod * 0.015
    use = ss(0.35, 0.75, skin) * (1 - hairm) * (1 - np.maximum.reduce([hard, lash, brow]))
    use = np.clip(blur(use, fe), 0, 1) * (blur(use, fe) > 0.5)
    sm = lambda m: np.clip(blur(m, fe), 0, 1)
    return dict(use=use, hard=sm(hard), brow=sm(brow), lip=sm(lip), lash=sm(lash), hair=sm(hairm), iod=iod)

def remap_pts(im, u, v):
    """sample im at float pixel coords (u, v) of N points (bilinear, clamped)"""
    n = len(u); cols = 4096; rows = -(-n // cols); pad = rows * cols - n
    mu = np.pad(u.astype(np.float32), (0, pad)).reshape(rows, cols); mv = np.pad(v.astype(np.float32), (0, pad)).reshape(rows, cols)
    return cv2.remap(im, mu, mv, cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE).reshape(rows * cols, *im.shape[2:])[:n]

def sh9(n):
    X, Y, Z = n[..., 0], n[..., 1], n[..., 2]
    return np.stack([np.ones_like(X), X, Y, Z, X * Y, Y * Z, 3 * Z * Z - 1, X * Z, X * X - Y * Y], -1)

# photo region in 3D: face + jaw, not the ears, the neck or surfaces facing down
cx3 = (lm[234, 0] + lm[454, 0]) / 2; hw3 = abs(lm[234, 0] - lm[454, 0]) / 2
region = (ss(hw3 + 0.004, hw3 - 0.008, np.abs(x - cx3)) * ss(chin_z - 0.022, chin_z - 0.008, z) * ss(-0.45, -0.2, nrm[..., 2])).astype(np.float32)
# --- per view ------------------------------------------------------------------------------------------------------
import likeness
views = []
PRI = {"y000": 1.0, "y045": 0.6, "y-45": 0.6, "y090": 0.45, "y-90": 0.45}
rep_views = {}
for vname in a.views.split(","):
    f = f"{W}/refs/face_flat_{vname}.png"
    if not os.path.exists(f):
        continue
    img, _ = likeness.load(f)
    H, Wd = img.shape[:2]
    r = likeness.landmarks(img)
    if r is None:
        log(vname, "no landmarks: skipped"); rep_views[vname] = "no landmarks"; continue
    pts = r["pts"]
    fpx = 85 / 24 * Wd
    K = np.array([[fpx, 0, Wd / 2], [0, fpx, H / 2], [0, 0, 1]], np.float64)
    okp = ok3.copy()
    okk, rv, tv = cv2.solvePnP(lm[okp], pts[okp], K, None, flags=cv2.SOLVEPNP_EPNP)
    okk, rv, tv = cv2.solvePnP(lm[okp], pts[okp], K, None, rv, tv, True, flags=cv2.SOLVEPNP_ITERATIVE)
    Rm = cv2.Rodrigues(rv)[0]; tv = tv.ravel()
    def proj(Pw):
        c = Pw @ Rm.T + tv
        return np.stack([fpx * c[:, 0] / c[:, 2] + Wd / 2, fpx * c[:, 1] / c[:, 2] + H / 2], 1), c[:, 2]
    p2, _ = proj(lm[okp])
    res = pts[okp] - p2
    iod = np.linalg.norm(pts[EYE_R].mean(0) - pts[EYE_L].mean(0))
    rms = float(np.sqrt((res ** 2).sum(1).mean()))
    # residual: TPS on a coarse photo grid, faded outside the landmark cloud
    tps = RBFInterpolator(p2, res, kernel="thin_plate_spline", smoothing=5.0)
    gs = 16
    gy, gx = np.mgrid[0:H:gs, 0:Wd:gs]
    gq = np.stack([gx.ravel(), gy.ravel()], 1).astype(np.float64)
    gr = tps(gq).reshape(gy.shape + (2,)).astype(np.float32)
    hull = np.zeros(gy.shape, np.uint8)
    cv2.fillPoly(hull, [np.round(cv2.convexHull((p2 / gs).astype(np.float32))).astype(np.int32)], 1)
    dfade = cv2.distanceTransform(1 - hull, cv2.DIST_L2, 5) * gs
    gr *= (1 - ss(0, 0.6 * iod, dfade))[..., None]
    uv, zc = proj(P3)
    rx = remap_pts(gr[..., 0], uv[:, 0] / gs, uv[:, 1] / gs); ry = remap_pts(gr[..., 1], uv[:, 0] / gs, uv[:, 1] / gs)
    uv[:, 0] += rx; uv[:, 1] += ry
    # visibility: z-buffer at 1/4 photo resolution
    zs = 4
    ix = np.clip((uv[:, 0] / zs).astype(int), 0, Wd // zs); iy = np.clip((uv[:, 1] / zs).astype(int), 0, H // zs)
    zb = np.full((H // zs + 1, Wd // zs + 1), 1e9, np.float32)
    np.minimum.at(zb, (iy, ix), zc.astype(np.float32))
    zb = cv2.erode(zb, np.ones((3, 3), np.uint8))
    vis = (zc <= zb[iy, ix] + 0.0025) & (uv[:, 0] > 1) & (uv[:, 1] > 1) & (uv[:, 0] < Wd - 2) & (uv[:, 1] < H - 2)
    C = -Rm.T @ tv
    vdir = C[None] - P3; vdir /= np.linalg.norm(vdir, axis=1, keepdims=True)
    facing = (nrm[vy, vx] * vdir).sum(1)
    # sample colour + masks
    mx = np.full((R, R), -10, np.float32); my = np.full((R, R), -10, np.float32)
    mx[vy, vx] = uv[:, 0]; my[vy, vx] = uv[:, 1]
    photo = img[..., ::-1].astype(np.float32) / 255.0
    col = lin(cv2.remap(photo, mx, my, cv2.INTER_CUBIC, borderMode=cv2.BORDER_REPLICATE).clip(0, 1))
    M = photo_masks(img, pts)
    smp = lambda m: cv2.remap(m, mx, my, cv2.INTER_LINEAR, borderMode=cv2.BORDER_CONSTANT, borderValue=0)
    Mu = {k: smp(v) for k, v in M.items() if k != "iod"}
    w = np.zeros((R, R), np.float32)
    w[vy, vx] = (vis * ss(0.3, 0.6, facing) * np.clip(facing, 0, 1) ** 3).astype(np.float32)
    wvis = np.zeros((R, R), np.float32); wvis[vy, vx] = (vis & (facing > 0.2)).astype(np.float32)
    w *= Mu["use"] * validf
    # neck: the photo fades out above the collar (the seam to the body map stays on the base)
    # region: face + jaw (neck, under-jaw surfaces and ears stay on the harmonised base: photo shading / mapping there is unreliable)
    w *= region
    fitm = (wvis * Mu["use"] * region * (np.abs(nrm[..., 2]) < 0.8)).astype(np.float32)
    fitm[vy, vx] *= (facing > 0.3)
    w = cv2.erode(w, np.ones((5, 5), np.uint8))
    w = blur(w, 3)
    log(f"{vname}: pnp rms {rms:.1f}px ({100 * rms / iod:.1f}% iod) visible {vis.mean():.2f}")
    # --- delight: SH irradiance x AO^k fitted to the luminance on clean skin (low res) -------------------------------------
    wl = dn(w); cl = dn(col * w[..., None]) / np.maximum(wl, 1e-4)[..., None]
    nl = dn(nrm); nl /= np.linalg.norm(nl, axis=-1, keepdims=True) + 1e-8
    al = dn(ao) ** a.ao
    lipl = dn(Mu["lip"])
    fit = (dn(fitm) > 0.9) & (lipl < 0.1) & (dn(Mu["lash"]) < 0.1) & (dn(Mu["brow"]) < 0.1)
    log(vname, "fit texels", int(fit.sum()), "use mean", float(Mu["use"].mean()), "fitm mean", float(fitm.mean()), "nan in cl", int(np.isnan(cl).sum()))
    Y = np.maximum(lum(cl)[fit] / al[fit], 1e-3); B = sh9(nl[fit])
    sel = np.ones(len(Y), bool)
    for it in range(3):
        coef, *_ = np.linalg.lstsq(np.vstack([B[sel], np.diag([0, 0, 0, 0, 1, 1, 1, 1, 1]) * np.sqrt(sel.sum()) * 0.05]),
                                   np.concatenate([Y[sel], np.zeros(9)]), rcond=None)      # mild ridge on the 2nd-order bands
        rr = Y / np.maximum(B @ coef, 1e-4)
        sd = np.std(np.log(rr[sel]))
        sel = np.abs(np.log(rr)) < 2.0 * sd
    dirs = np.array([[0, -1, 0], [1, 0, 0], [-1, 0, 0], [0, 0, 1], [0, 0, -1]], np.float32)
    log(vname, "SH at front/+x/-x/up/down", (sh9(dirs) @ coef).round(3).tolist())
    shade = np.maximum(sh9(nrm) @ coef.astype(np.float32), 1e-3)
    med = np.median(B[sel] @ coef)
    shade = np.clip(shade / med, 0.6, 1.4) * np.clip(ao, 0.5, 1) ** a.ao
    dl = col / shade[..., None]
    log(f"{vname}: SH fit on {sel.sum()} texels, residual log-sd {sd:.3f}, shade range {np.percentile(shade[w > 0.3], [2, 50, 98]).round(2).tolist()}")
    views.append(dict(name=vname, w=w * PRI.get(vname, 0.5), d=dl, hard=Mu["hard"] * wvis, brow=Mu["brow"] * wvis, lash=Mu["lash"] * wvis,
                      hair=Mu["hair"] * wvis, lip=Mu["lip"] * wvis, wvis=wvis))
    rep_views[vname] = dict(pnp_rms_px=rms, pnp_rms_iod_pct=100 * rms / iod, sh=coef.tolist(), sh_fit_texels=int(sel.sum()), sh_logsd=float(sd))
    del col, photo, img, mx, my
    # QA per view: sampled photo | fitted shading | delit x weight
    cv2.imwrite(f"{QA}/view_{vname}.jpg", (np.concatenate([cv2.resize(srgb(np.clip(dl * shade[..., None], 0, 1)), (768, 768)),
                cv2.resize(np.repeat(np.clip(shade / 1.6, 0, 1)[..., None], 3, -1), (768, 768)),
                cv2.resize(srgb(np.clip(dl * 0.8, 0, 1)) * (0.25 + 0.75 * np.clip(w, 0, 1))[..., None], (768, 768))], 1)[..., ::-1] * 255).astype(np.uint8))

front = views[0]
assert front["name"] == "y000", "the front view must work"
# --- colour-match the other views to the front (per-channel gain on the overlap), blend by facing ---------------------------
wsum = np.zeros((R, R), np.float32); acc = np.zeros((R, R, 3), np.float32)
for v in views:
    if v is not front:
        ov = (v["w"] > 0.05) & (front["w"] > 0.05)
        if ov.sum() > 2000:
            g = (front["d"][ov] * front["w"][ov, None]).sum(0) / (v["d"][ov] * front["w"][ov, None]).sum(0)
        else:
            g = np.ones(3)
        g = np.clip(g, 0.6, 1.6); v["d"] *= g.astype(np.float32); rep_views[v["name"]]["gain_to_front"] = g.tolist()
        log(v["name"], "gain to front", g.round(3), "overlap", int(ov.sum()))
    acc += v["d"] * v["w"][..., None]; wsum += v["w"]
Pd = acc / np.maximum(wsum, 1e-5)[..., None]
cover = np.clip(wsum / 0.25, 0, 1)                                            # photo coverage 0..1
del acc
comb = lambda k: np.clip(np.max([v[k] for v in views], 0), 0, 1)
hard = comb("hard"); brow = comb("brow"); lash = comb("lash"); hairp = comb("hair"); lip = comb("lip")
# the eye openings in UV (the photo masks only cover what each camera saw): 3D ellipsoids around the eye contours of the head
def eye_uv(idx):
    c = np.nanmean(lm[idx], 0); half = np.nanmax(np.abs(lm[idx] - c), 0)
    d = np.sqrt(((x - c[0]) / (half[0] * 1.05 + 1e-4)) ** 2 + ((z - c[2]) / (half[2] * 1.4 + 0.0015)) ** 2 + ((y - c[1]) / 0.012) ** 2)
    return 1 - ss(0.9, 1.15, d)
eye3 = np.maximum(eye_uv(EYE_R), eye_uv(EYE_L)) * validf
# cavities (mouth interior, inner lids, nostril and ear-canal walls): low baked AO
mouth3 = (1 - ss(0.15, 0.3, ao)) * validf
hard = np.maximum.reduce([hard, eye3, mouth3])

# --- specular removal (white sheen above the local diffuse level) -----------------------------------------------------
m = (cover > 0.2).astype(np.float32)
lP = lum(Pd)
lD = nblur(lP, m, R / 160)
lD2 = nblur(lP, m, R / 400)
spec = np.maximum(np.clip(lP - 1.05 * lD, 0, None), np.clip(lP - 1.0 * lD2, 0, None) * (0.4 + 0.6 * lip)) * m   # lips: tighter
Pd = Pd - spec[..., None] * 0.9
Pd = np.maximum(Pd, 0.6 * nblur(Pd, m, R / 160))
# --- partial mid-frequency luminance anchor to the (delit) base ---------------------------------------------------------
lo_s = R / 128
mb = m * (1 - hard) * (1 - lip)
gl = (lum(base)[mb > 0.5].mean() / lum(Pd)[mb > 0.5].mean())
ratio = nblur(lum(base), mb, lo_s) / np.maximum(nblur(lum(Pd) * gl, mb, lo_s), 1e-4)
ratio = np.clip(ratio, 0.7, 1.4) ** a.anchor
Pd = Pd * ratio[..., None]
# --- exposure: her cheeks at the base's cheek luminance --------------------------------------------------------------------
cheek = valid & (cover > 0.8) & (y < eye_mid[1] + 0.035) & (z < eye_mid[2] - 0.018) & (z > mouth_z + 0.004) & (np.abs(x - eye_mid[0]) > 0.022) & (np.abs(x - eye_mid[0]) < 0.05)
k = lum(base[cheek]).mean() / lum(Pd[cheek]).mean()
Pd *= k
log("cheek texels", int(cheek.sum()), "exposure gain", round(float(k), 3), "photo cheek sRGB", srgb(Pd[cheek].mean(0)).round(3), "base cheek sRGB", srgb(base[cheek].mean(0)).round(3))
# her global hue on the base (masked areas, scalp, body): per-channel ratio on clean skin, luminance kept
sk = (cover > 0.8) & (lip < 0.1) & (hard < 0.1) & (brow < 0.1)
G = Pd[sk].mean(0) / base[sk].mean(0)
G = np.clip(G / (G @ [0.2126, 0.7152, 0.0722]), 0.7, 1.4).astype(np.float32)
log("global hue gain G", G.round(3))
# local harmonisation field for brows / lash margins / hairline: the photo/base colour ratio, pushed in from the photo region
wr = (cover * (1 - hard) * (1 - brow) * (1 - lash)).astype(np.float32)
rat = Pd / np.maximum(base, 1e-4)
wrl = dn(wr); ratl = dn(rat * wr[..., None]) / np.maximum(wrl, 1e-4)[..., None]
def pushpull(fl, wl, dflt):
    acc = np.zeros_like(fl); wacc = np.zeros((L, L), np.float32)
    for s in (4, 12, 36, 100):
        num = blur(fl * wl[..., None], s); den = blur(wl, s)
        t = np.clip(den / 0.3, 0, 1) * (1 - np.clip(wacc, 0, 1))
        acc += num / np.maximum(den, 1e-5)[..., None] * t[..., None]; wacc += t
    return acc + dflt[None, None] * (1 - np.clip(wacc, 0, 1))[..., None]
r_loc = up(np.clip(pushpull(ratl, wrl, G), 0.5, 2.0))
# brows / lash margins: her neighbouring skin colour pushed in (not the base's own painted brow tint) x the base's fine luminance detail
P_in = up(pushpull(dn(Pd * wr[..., None]) / np.maximum(wrl, 1e-4)[..., None], wrl, Pd[sk].mean(0)))
bhp = np.clip(lum(base) / np.maximum(nblur(lum(base), validf, R / 300), 1e-4), 0.85, 1.15)
fill_inp = P_in * bhp[..., None]
far = ss(chin_z - 0.09, chin_z - 0.065, z) * (1 - scalp)                  # away from the photo / below the neck / scalp: global hue only
r_loc = r_loc * far[..., None] + G * (1 - far[..., None])
fill_soft = base * r_loc
fill_hard = base * G
# --- composite ------------------------------------------------------------------------------------------------------------
Wp = cover * (1 - hard) * (1 - brow) * (1 - lash) * (1 - scalp)
Wp = np.clip(blur(Wp, R / 1200), 0, 1) * validf
Wh = np.clip(blur(np.maximum(hard, scalp * 0), R / 1500), 0, 1)
Wb = np.clip(blur(np.maximum(brow, lash) * (1 - scalp), R / 800), 0, 1)
fill = (fill_soft * (1 - Wb[..., None]) + fill_inp * Wb[..., None]) * (1 - Wh[..., None]) + fill_hard * Wh[..., None]
out = Pd * Wp[..., None] + fill * (1 - Wp[..., None])
out *= (1 - 0.05 * blur(brow * (1 - hard), R / 400) * validf)[..., None]   # faint brow-skin darkening
# pore-scale variation of the base, multiplied back where the photo is used
bl = lum(base); det = bl / np.maximum(nblur(bl, validf, R / 500), 1e-4)
out *= (1 + a.detail * (np.clip(det, 0.85, 1.15) - 1) * Wp)[..., None]
out[~valid] = base[~valid]
out_s = srgb(np.clip(out, 0, 1))
o8 = (out_s[..., ::-1] * 255 + 0.5).astype(np.uint8)
if alphaH is not None:
    o8 = np.dstack([o8, (alphaH * 255 + 0.5).astype(np.uint8)])
cv2.imwrite(f"{S}_head_albedo_{a.tag}.png", o8)
log("wrote", f"{S}_head_albedo_{a.tag}.png")
# --- body: the same global hue gain (the base head and body maps meet at the seam, and the head map is base x G there) ---------
bodyB = rd(a.base_body, R)
bt = srgb(np.clip(lin(bodyB[..., 2::-1].copy()) * G, 0, 1))
b8 = (bt[..., ::-1] * 255 + 0.5).astype(np.uint8)
if bodyB.shape[2] == 4:
    b8 = np.dstack([b8, (bodyB[..., 3] * 255 + 0.5).astype(np.uint8)])
cv2.imwrite(f"{S}_body_albedo_{a.tag}.png", b8)
seam = valid & (z < chin_z - 0.095)
seam_err = float(np.abs(out[seam] - base[seam] * G).mean()) if seam.any() else None
# --- QA ----------------------------------------------------------------------------------------------------------------------
sz = 1024
tri = np.concatenate([cv2.resize(srgb(np.clip(base, 0, 1)), (sz, sz)), cv2.resize(out_s, (sz, sz)),
                      cv2.resize(np.stack([Wp, hard, np.maximum(brow, lash)], -1) * 0.8 + 0.2 * scalp[..., None], (sz, sz))], 1)
cv2.imwrite(f"{QA}/triptych.jpg", (tri[..., ::-1] * 255).astype(np.uint8), [cv2.IMWRITE_JPEG_QUALITY, 92])
ys_, xs_ = np.nonzero(cover > 0.5); cy0, cy1, cx0, cx1 = ys_.min(), ys_.max(), xs_.min(), xs_.max()
cy0 = max(0, cy0 - 50); cx0 = max(0, cx0 - 50)
crop = lambda im: im[cy0:cy1 + 50, cx0:cx1 + 50]
fc = np.concatenate([cv2.resize(crop(srgb(np.clip(base, 0, 1))), (1200, int(1200 * (cy1 - cy0 + 50) / (cx1 - cx0 + 50)))),
                     cv2.resize(crop(out_s), (1200, int(1200 * (cy1 - cy0 + 50) / (cx1 - cx0 + 50))))], 1)
cv2.imwrite(f"{QA}/face_crop.jpg", (fc[..., ::-1] * 255).astype(np.uint8), [cv2.IMWRITE_JPEG_QUALITY, 92])
json.dump(dict(base_head=a.base_head, base_body=a.base_body, views=rep_views, exposure_gain=float(k), hue_gain_G=G.tolist(),
               anchor=a.anchor, detail=a.detail, ao_exp=a.ao, seam_err_lin=seam_err, res=R,
               photo_cheek_srgb=srgb(Pd[cheek].mean(0)).tolist(), base_cheek_srgb=srgb(base[cheek].mean(0)).tolist()),
          open(f"{S}_{a.tag}_report.json", "w"), indent=1)
log("done; seam err", seam_err)

"""Younger skin maps for a MetaHuman face: attenuate the wrinkle band of Epic's synthesized head normal and base colour.

  python skin_young.py --player violin_right [--k 0.2] [--k-albedo 0.3] [--qa]
In : <work>/skin/<p>_T_Head_N_VT.png (8K) and _T_Head_BC_VT.png (2K) from ue_export_tex.py (Epic's synthesized maps of the assembled character).
Out: <work>/skin/<p>_head_normal.png (16-bit RGB tangent normal), <p>_head_albedo.png (sRGB), <p>_young_qa.jpg.
     ue_skin_apply.py puts them on the built face materials ('Normal Baked VT', 'Basecolor Baked VT').

Why: the conformed head geometry under the source model's own albedo reads as young (bl_compare_views), but the MetaHuman renders read
20-30 years older. The age is in the synthesized maps: the normal map carries nasolabial folds, forehead / glabella lines, crow's feet,
under-eye bags and jowl lines; the base colour darkens the same creases. Frequency split per map: low band (> sigma_l: face forms,
regional tone such as cheek redness) and high band (< sigma_s: pores, fine texture) are kept; the middle band (wrinkles, folds, bags) is
multiplied by k inside a UV mask of the face and neck. Ears, nostrils, lips and the lash line keep their full detail.
"""
import argparse, json, os
import cv2
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
CFG = json.load(open(os.path.join(HERE, "mh_config.json")))
ap = argparse.ArgumentParser()
ap.add_argument("--player", required=True)
ap.add_argument("--k", type=float, default=0.2, help="normal-map wrinkle band gain inside the mask")
ap.add_argument("--k-albedo", type=float, default=0.5, help="base-colour crease band gain inside the mask")
ap.add_argument("--sigma-s", type=float, default=3.0, help="pore band edge, px at 8K")
ap.add_argument("--sigma-l", type=float, default=160.0, help="form band edge, px at 8K")
ap.add_argument("--sigma-s-albedo", type=float, default=2.5, help="pore / freckle band edge of the base colour, px of its own size (2K)")
ap.add_argument("--source", type=float, default=0.0, help="weight of the source model's mid-band colour (bl_src_albedo.py <p>_srcuv.png), 0 = off")
ap.add_argument("--source-tone", type=float, default=0.0, help="weight of the source model's overall skin tone (needs --source), 0 = Epic's tone")
ap.add_argument("--src-dark", type=float, default=0.45, help="darkest source mid-band value let through (log units; brows, stubble)")
ap.add_argument("--brows", type=float, default=0.0, help="paint the source's brows (dark texels of the brow band) over Epic's brow patch, 0 = off")
ap.add_argument("--brow-l", type=float, default=50.0, help="Lab L below which a source texel of the brow band counts as brow")
ap.add_argument("--tone-lum", type=float, default=0.3, help="share of the source's brightness offset (its texture has baked light)")
ap.add_argument("--tone-resid", type=float, default=0.6, help="share of the source's regional low-band colour inside the face window")
ap.add_argument("--tone-clip", type=float, default=0.25, help="clip of that regional difference, log units")
ap.add_argument("--qa", action="store_true")
a = ap.parse_args()
S = f"{CFG['work']}/skin/{a.player}"

# keep-zones in UV (u, v from the top-left; MetaHuman head layout): (u0, u1, v0, v1, keep 0..1)
KEEP = [(0.04, 0.20, 0.30, 0.60, 1.0), (0.80, 0.96, 0.30, 0.60, 1.0),       # ears
        (0.40, 0.60, 0.535, 0.605, 0.85),                                      # lips
        (0.42, 0.58, 0.465, 0.52, 0.8),                                        # nostrils / alar groove
        (0.285, 0.435, 0.355, 0.39, 0.9), (0.565, 0.715, 0.355, 0.39, 0.9)]    # lash line / lid margin


def mask(n):
    """1 = attenuate the middle band, 0 = keep. Face + neck region, keep-zones cut out, feathered."""
    m = np.zeros((1024, 1024), np.float32)
    cv2.ellipse(m, (512, 520), (430, 470), 0, 0, 360, 1.0, -1)              # face, forehead, jaw, upper neck
    cv2.rectangle(m, (60, 640), (964, 1024), 1.0, -1)                        # neck / below the jaw
    for u0, u1, v0, v1, k in KEEP:
        x0, x1, y0, y1 = int(u0 * 1024), int(u1 * 1024), int(v0 * 1024), int(v1 * 1024)
        sub = np.zeros_like(m)
        cv2.ellipse(sub, ((x0 + x1) // 2, (y0 + y1) // 2), ((x1 - x0) // 2, (y1 - y0) // 2), 0, 0, 360, 1.0, -1)
        m = m * (1 - sub * k)
    m = cv2.GaussianBlur(m, (0, 0), 8)
    return cv2.resize(m, (n, n), interpolation=cv2.INTER_LINEAR)


def blur_big(x, sigma):
    """Large Gaussian via a downsampled pass (8K x sigma 160 directly is slow)."""
    h = x.shape[0]; f = max(1, int(sigma // 8)); sm = cv2.resize(x, (h // f, h // f), interpolation=cv2.INTER_AREA)
    sm = cv2.GaussianBlur(sm, (0, 0), sigma / f)
    return cv2.resize(sm, (h, h), interpolation=cv2.INTER_LINEAR)


def split(x, ss, sl):
    lo = blur_big(x, sl); s = cv2.GaussianBlur(x, (0, 0), ss)
    return lo, s - lo, x - s


rep = {"player": a.player, "args": vars(a)}
# --- normal map
n = cv2.imread(f"{S}_T_Head_N_VT.png", cv2.IMREAD_UNCHANGED)
depth = 65535.0 if n.dtype == np.uint16 else 255.0
N = n[..., :3][..., ::-1].astype(np.float32) / depth * 2 - 1                 # RGB in -1..1
H = N.shape[0]; sc = H / 8192.0
M = mask(H)
xy = N[..., :2]
out = np.empty_like(xy)
for c in range(2):
    lo, mid, hi = split(np.ascontiguousarray(xy[..., c]), a.sigma_s * sc, a.sigma_l * sc)
    rep[f"normal_mid_rms_{c}"] = float(np.sqrt(np.mean((mid * M) ** 2)))
    out[..., c] = lo + mid * (1 - M * (1 - a.k)) + hi
z = np.sqrt(np.clip(1 - out[..., 0] ** 2 - out[..., 1] ** 2, 0.0, 1.0))
NO = np.dstack([out, z])
cv2.imwrite(f"{S}_head_normal.png", np.clip((NO * 0.5 + 0.5) * 65535, 0, 65535).astype(np.uint16)[..., ::-1])
del N, xy, out, z
# --- base colour (sRGB 8-bit), log-linear split so creases are multiplicative shading
b = cv2.imread(f"{S}_T_Head_BC_VT.png", cv2.IMREAD_UNCHANGED)
B = b[..., :3].astype(np.float32) / 255.0
lin = np.where(B <= 0.04045, B / 12.92, ((B + 0.055) / 1.055) ** 2.4)
L = np.log(np.clip(lin, 1e-4, 1)); hb = B.shape[0]; scb = hb / 8192.0; Mb = mask(hb)[..., None]
lo, mid, hi = split(L, a.sigma_s_albedo, a.sigma_l * scb)
rep["albedo_mid_rms"] = float(np.sqrt(np.mean((mid * Mb) ** 2)))
L2 = lo + mid * (1 - Mb * (1 - a.k_albedo)) + hi
Ws = None
if a.source > 0 and os.path.exists(f"{S}_srcuv.png"):
    # the source model's own colour detail (brows, lips, lids, freckles, stubble shadow) replaces Epic's middle band where the source skin
    # was found close to the head (< 3-6 mm), looks like skin (hair, glasses, clothing rejected by colour distance to its cheek median) and
    # lies in the face mask; Epic keeps the overall tone (low band, chosen against the sheet) and the pores (high band)
    sb = cv2.resize(cv2.imread(f"{S}_srcuv.png").astype(np.float32) / 255.0, (hb, hb), interpolation=cv2.INTER_CUBIC)  # BGR like the base colour
    dist = cv2.resize(np.load(f"{S}_srcuv_dist.npy"), (hb, hb), interpolation=cv2.INTER_NEAREST)
    slin = np.where(sb <= 0.04045, sb / 12.92, ((sb + 0.055) / 1.055) ** 2.4)
    SL = np.log(np.clip(slin, 1e-4, 1))
    lab = cv2.cvtColor(np.clip(sb, 0, 1).astype(np.float32), cv2.COLOR_BGR2Lab)
    cheek = np.zeros((hb, hb), bool); cheek[int(0.47 * hb):int(0.55 * hb), int(0.30 * hb):int(0.38 * hb)] = True
    cheek[int(0.47 * hb):int(0.55 * hb), int(0.62 * hb):int(0.70 * hb)] = True
    ok = cheek & (dist < 0.004)
    ref = np.median(lab[ok], axis=0) if ok.sum() > 100 else np.median(lab[dist < 0.004], axis=0)
    dE = np.sqrt((((lab - ref) * np.array([0.6, 1.0, 1.0])) ** 2).sum(-1))
    wskin = np.clip((28 - dE) / 12, 0, 1)
    wdist = np.clip((0.006 - np.nan_to_num(dist, posinf=1)) / 0.003, 0, 1)
    win = np.zeros((hb, hb), np.float32)                                            # brows to chin: no hairline, no collar
    win[int(0.30 * hb):int(0.665 * hb), int(0.26 * hb):int(0.74 * hb)] = 1
    win = cv2.GaussianBlur(win, (0, 0), 0.02 * hb)
    Ws = cv2.GaussianBlur((wskin * wdist).astype(np.float32), (0, 0), 3 * hb / 2048) * mask(hb) * win * a.source
    SL = np.where((wdist > 0)[..., None], SL, L)                                    # no source: Epic (keeps the band split finite)
    slo, smid, shi = split(SL, max(1.5, 2.0 * hb / 2048), a.sigma_l * scb)
    smid = smid - np.median(smid[Ws > 0.5], axis=0) if (Ws > 0.5).sum() > 100 else smid
    smid = np.clip(smid, -a.src_dark, 0.2)                                                 # baked highlights and hair edges of the source
    L2 = L2 + Ws[..., None] * (smid - mid * (1 - Mb * (1 - a.k_albedo)))
    rep["source_cover"] = float((Ws > 0.5).mean()); rep["source_ref_lab"] = ref.tolist()
    if a.source_tone > 0:
        # overall tone from the source too: (1) one log-colour offset for the whole head = source cheek median - Epic cheek median
        # (keeps head and ears consistent), (2) a share of the remaining low-band difference (regional colour: pale forehead, rosier
        # cheeks, stubble-shadowed jaw) inside the face window where the source is skin, smoothed so no seam follows the hairline
        okc = cheek & (dist < 0.004) & (wskin > 0.5)
        okc = okc if okc.sum() > 100 else (Ws > 0.5)
        delta = np.median((slo - lo)[okc], axis=0)
        # the source texture carries baked flat light (much brighter than an albedo): its hue / chroma is taken fully, its
        # brightness only by tone_lum
        lum = float(delta.mean()); delta = delta - lum + a.tone_lum * lum
        resid = np.clip(slo - lo - delta, -a.tone_clip, a.tone_clip)
        wt = np.zeros((hb, hb), np.float32)
        wt[int(0.22 * hb):int(0.70 * hb), int(0.24 * hb):int(0.76 * hb)] = 1
        wt = cv2.GaussianBlur(wt, (0, 0), 0.03 * hb) * cv2.GaussianBlur((wskin * wdist).astype(np.float32), (0, 0), 0.01 * hb) * mask(hb)
        L2 = L2 + a.source_tone * (delta[None, None, :] + a.tone_resid * wt[..., None] * resid)
        bf = f"{S}_T_Body_BC_VT.png"
        if os.path.exists(bf):   # same offset on the body (hands, neck seam) -> <p>_body_albedo.png (ue_skin_apply imports it)
            bb = cv2.imread(bf)[..., :3].astype(np.float32) / 255.0
            bl = np.where(bb <= 0.04045, bb / 12.92, ((bb + 0.055) / 1.055) ** 2.4) * np.exp(a.source_tone * delta)[None, None, :]
            bs = np.where(bl <= 0.0031308, bl * 12.92, 1.055 * np.clip(bl, 0, None) ** (1 / 2.4) - 0.055)
            cv2.imwrite(f"{S}_body_albedo.png", np.clip(bs * 255 + 0.5, 0, 255).astype(np.uint8)); del bb, bl, bs
        if a.brows > 0:
            # the source's painted brows (dark, thick) replace Epic's light brow patch: dark source texels in the brow band of the UV,
            # mapped into the new tone (source log colour - its raw cheek offset + the applied offset)
            raw = np.median((slo - lo)[okc], axis=0)
            band = np.zeros((hb, hb), np.float32)                                      # brows only: fringe above v 0.297, lid crease below 0.338
            band[int(0.297 * hb):int(0.338 * hb), int(0.33 * hb):int(0.48 * hb)] = 1; band[int(0.297 * hb):int(0.338 * hb), int(0.52 * hb):int(0.68 * hb)] = 1
            dark = ((lab[..., 0] < a.brow_l) & (dist < 0.005)).astype(np.float32) * band
            dark = cv2.morphologyEx(dark, cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))
            nc, lbl, stt, _ = cv2.connectedComponentsWithStats(dark.astype(np.uint8))         # drop specks: keep the brow bodies
            keep = [i for i in range(1, nc) if stt[i, cv2.CC_STAT_AREA] > 0.15 * stt[1:, cv2.CC_STAT_AREA].max()] if nc > 1 else []
            dark = np.isin(lbl, keep).astype(np.float32)
            wb = np.clip(cv2.GaussianBlur(cv2.dilate(dark, np.ones((3, 3), np.uint8)), (0, 0), 1.5 * hb / 2048) * 1.4, 0, 1) * a.brows
            SLb = SL - raw[None, None, :] + delta[None, None, :]
            L2 = L2 * (1 - wb[..., None]) + np.minimum(SLb, L2) * wb[..., None]
            rep["brow_cover"] = float((wb > 0.5).mean())
        rep["tone_delta_log"] = delta.tolist(); rep["tone_resid_cover"] = float((wt > 0.5).mean())
lin2 = np.exp(L2)
s2 = np.where(lin2 <= 0.0031308, lin2 * 12.92, 1.055 * np.clip(lin2, 0, None) ** (1 / 2.4) - 0.055)
cv2.imwrite(f"{S}_head_albedo.png", np.clip(s2 * 255 + 0.5, 0, 255).astype(np.uint8))
if a.qa:
    v = lambda im: cv2.resize(im, (1024, 1024), interpolation=cv2.INTER_AREA)
    n8 = lambda im: (np.clip(im * 0.5 + 0.5, 0, 1) * 255).astype(np.uint8)[..., ::-1]
    N0 = n[..., :3].astype(np.float32) / depth
    top = np.hstack([v((N0 * 255).astype(np.uint8)), v(n8(NO))])
    bot = np.hstack([v(b[..., :3]), v(np.clip(s2 * 255, 0, 255).astype(np.uint8))])
    if Ws is not None:
        top = np.hstack([top[:, :1024], v(cv2.cvtColor((Ws / max(a.source, 1e-6) * 255).astype(np.uint8), cv2.COLOR_GRAY2BGR))])
    cv2.imwrite(f"{S}_young_qa.jpg", np.vstack([top, bot]), [cv2.IMWRITE_JPEG_QUALITY, 88])
json.dump(rep, open(f"{S}_young.json", "w"), indent=1)
print("YOUNG OK", json.dumps(rep))

"""[look-inst] 2D plan of a clean instrument corpus from the Meshy body's ray-cast height maps (venv numpy + cv2 + scipy; NOT Blender).

    T:/dt-work/venv/Scripts/python.exe bl_inst_plan2d.py <kind> <workdir>
reads  <workdir>/<kind>_dump.npz (bl_inst_remesh.py --dump: body-slot top-down / bottom-up height maps at 0.5 mm x size)
writes <workdir>/<kind>_plan.npz: symmetric plate outline (polyline), purfling contours, f-hole polygons (treble + mirrored),
       smooth arching fields A_top / A_bot (extrapolated past the outline), signed distance raster (0.1 mm x size) and fill points.

Symmetry: everything is taken from the treble side (+x), which carries no chinrest, and mirrored; the arching is the average of
both sides where both are clean (outside the chinrest box), the treble side alone inside it."""
import sys, json, numpy as np, cv2
from scipy import ndimage as ndi

KIND, W = sys.argv[1], sys.argv[2]
S = {"violin": 1.0, "viola": 1.14, "cello": 2.1}[KIND]
d = np.load(f"{W}/{KIND}_dump.npz")
xs, ys, zt, zb, nt, nb = d["xs"], d["ys"], d["ztop"], d["zbot"], d["ntop"], d["nbot"]
H = float(xs[1] - xs[0])
P = dict(overhang=2.5e-3 * S ** 0.8, edge_th=3.8e-3 * S ** 0.6, purf_in=3.9e-3 * S ** 0.7, purf_w=1.3e-3 * S ** 0.5,
         flute_d=6.0e-3 * S ** 0.7, flute_depth=0.35e-3 * S ** 0.7, flute_w=2.2e-3 * S ** 0.7, sigma_top=5e-3 * S,
         sigma_bot=4e-3 * S, h_fill=1.5e-3 * S ** 0.75)
P["crest"] = min(P["edge_th"] / 2, P["overhang"] * 0.8)

# ---- symmetric mirror sampling helpers (grid is symmetric if x0 = -x1; resample by interpolation otherwise)
def mirror(a):
    """a(x, y) -> a(-x, y) on the same grid (linear interpolation in x)."""
    out = np.full_like(a, np.nan)
    xi = np.interp(-xs, xs, np.arange(len(xs)))
    i0 = np.clip(np.floor(xi).astype(int), 0, len(xs) - 2); f = xi - i0
    out = a[:, i0] * (1 - f) + a[:, i0 + 1] * f
    return out

mask = ~np.isnan(zt) | ~np.isnan(zb)
mt = mask.copy(); mt[:, xs < 0] = False
msym = mt | (mirror(mt.astype(float)) > 0.5)

# ---- corpus top / bottom edge (cut the neck and the end button / bracket): per column y extents, centre columns extrapolated
hw = np.array([xs[r].max() if r.any() else 0 for r in (msym & (xs > 0))])
jmid = np.argmax(hw)
# neck rows: above the corpus the half-width drops below ~30 mm x size
neck_rows = [j for j in range(jmid, len(ys)) if 0 < hw[j] < 0.03 * S]
y_neck = ys[neck_rows[0]]
neck_hw = float(np.median(hw[neck_rows[: int(0.04 * S / H)]]))
cols = np.where(xs >= 0)[0]
ymax = np.full(len(xs), np.nan); ymin = np.full(len(xs), np.nan)
for i in cols:
    c = msym[:, i] & (ys < y_neck + 0.02 * S)
    if c.any(): ymax[i] = ys[c].max(); ymin[i] = ys[c].min()
def fitq(yv, lo, hi):
    sel = (xs >= lo) & (xs <= hi) & ~np.isnan(yv)
    A = np.stack([np.ones(sel.sum()), xs[sel] ** 2, xs[sel] ** 4], 1)
    return np.linalg.lstsq(A, yv[sel], rcond=None)[0]
xc_top = neck_hw + 0.004 * S
ct = fitq(ymax, xc_top, xc_top + 0.02 * S)
xc_bot = 0.022 * S                                    # end button + chinrest bracket feet live within ~20 mm of the centre line
cb = fitq(ymin, xc_bot, xc_bot + 0.03 * S)
ax = np.abs(xs)
ytop_c = ct[0] + ct[1] * ax ** 2 + ct[2] * ax ** 4
ybot_c = cb[0] + cb[1] * ax ** 2 + cb[2] * ax ** 4
YY = ys[:, None]
cut = np.ones_like(msym)
cut &= ~((ax[None, :] < xc_top) & (YY > ytop_c[None, :]))
cut &= ~((ax[None, :] < xc_bot) & (YY < ybot_c[None, :]))
cut &= YY < y_neck + 0.004 * S
M = msym & cut
M = ndi.binary_fill_holes(M)
# keep the main component
lab, nl = ndi.label(M); M = lab == (np.argmax(np.bincount(lab.ravel())[1:]) + 1)

# ---- fine raster (0.1 mm x size): smooth outline + signed distance
F = 5
h = H / F
xf = xs[0] + np.arange(len(xs) * F) * h - H / 2 + h / 2
yf = ys[0] + np.arange(len(ys) * F) * h - H / 2 + h / 2
Mf = cv2.resize(M.astype(np.float32), (len(xf), len(yf)), interpolation=cv2.INTER_LINEAR)
Mf = cv2.GaussianBlur(Mf, (0, 0), 0.9e-3 * S / h)
Mf = 0.5 * (Mf + Mf[:, ::-1]) if abs(xs[0] + xs[-1]) < 1e-6 else Mf
inside = (Mf > 0.5).astype(np.uint8)
din = cv2.distanceTransform(inside, cv2.DIST_L2, 5) * h
dout = cv2.distanceTransform(1 - inside, cv2.DIST_L2, 5) * h
SD = np.where(inside > 0, din - h / 2, -(dout - h / 2)).astype(np.float32)     # signed distance, + inside
SD = cv2.GaussianBlur(SD, (0, 0), 0.25e-3 * S / h)

def contour(level, field=SD, minlen=0.004):
    b = (field > level).astype(np.uint8)
    cs, _ = cv2.findContours(b, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
    out = []
    for c in cs:
        c = c[:, 0, :].astype(float)
        # subpixel: move each point along the gradient to the level set (one Newton step)
        pts = np.stack([xf[0] + c[:, 0] * h, yf[0] + c[:, 1] * h], 1)
        pts = refine(pts, field, level)
        L = np.sum(np.linalg.norm(np.diff(np.vstack([pts, pts[:1]]), axis=0), axis=1))
        if L > minlen: out.append(pts)
    return out

def samp(field, pts, gx=None, gy=None):
    gx = xf if gx is None else gx; gy = yf if gy is None else gy
    fx = (pts[:, 0] - gx[0]) / (gx[1] - gx[0]); fy = (pts[:, 1] - gy[0]) / (gy[1] - gy[0])
    return ndi.map_coordinates(field, [fy, fx], order=1, mode="nearest")

def refine(pts, field, level, it=3):
    gy_, gx_ = np.gradient(field, h)
    for _ in range(it):
        v = samp(field, pts) - level
        g = np.stack([samp(gx_, pts), samp(gy_, pts)], 1)
        gn = np.maximum((g ** 2).sum(1), 1e-6)
        pts = pts - (v / gn)[:, None] * g
    return pts

def resample(pts, ds, smooth=0):
    pts = np.vstack([pts, pts[:1]])
    L = np.concatenate([[0], np.cumsum(np.linalg.norm(np.diff(pts, axis=0), axis=1))])
    n = max(8, int(round(L[-1] / ds)))
    t = np.linspace(0, L[-1], n, endpoint=False)
    q = np.stack([np.interp(t, L, pts[:, 0]), np.interp(t, L, pts[:, 1])], 1)
    for _ in range(smooth):
        q = 0.5 * q + 0.25 * (np.roll(q, 1, 0) + np.roll(q, -1, 0))
    return q

def orient_ccw(q):
    a = 0.5 * np.sum(q[:, 0] * np.roll(q[:, 1], -1) - np.roll(q[:, 0], -1) * q[:, 1])
    return q if a > 0 else q[::-1]

def symmetrise_loop(q, ds):
    """make a closed loop exactly mirror-symmetric in x: keep the +x half, mirror it; start at the bottom centre."""
    # rebuild from the right half: points with x >= 0 ordered from bottom (min y) to top along the loop
    q = orient_ccw(q)
    i0 = np.argmin(np.where(q[:, 1] < q[:, 1].mean(), np.abs(q[:, 0]), 9))      # bottom centre
    q = np.roll(q, -i0, 0)
    # ccw from bottom centre goes to +x first; the half ends at the first return to x < 0 (top centre)
    j = np.where(q[20:, 0] < 0)[0]
    half = q[: j[0] + 20] if len(j) else q
    half = half[half[:, 0] >= -1e-4]
    half = np.vstack([[0, half[0, 1]], half, [0, half[-1, 1]]])
    half[0, 0] = 0; half[-1, 0] = 0
    L = np.concatenate([[0], np.cumsum(np.linalg.norm(np.diff(half, axis=0), axis=1))])
    n = max(4, int(round(L[-1] / ds)))
    t = np.linspace(0, L[-1], n + 1)
    hr = np.stack([np.interp(t, L, half[:, 0]), np.interp(t, L, half[:, 1])], 1)
    hl = hr[-2:0:-1] * [-1, 1]
    return np.vstack([hr, hl])

# ---- the arching: normalized Gaussian convolution of the clean plate samples, symmetrised
SDc = cv2.resize(SD, (len(xs), len(ys)), interpolation=cv2.INTER_AREA)       # signed distance on the 0.5 mm grid
CHIN = (xs[None, :] < -0.012 * S) & (YY < ys.min() + 0.105 * S)              # bass lower bout (chinrest) box (violin/viola)
EXCL = np.zeros_like(M)
ybot0 = ys[M.any(1)].min(); ytop0 = ys[M.any(1)].max()
EXCL |= (np.abs(xs)[None, :] < 0.024 * S) & (YY < ybot0 + 0.03 * S)          # saddle / end button / bracket remnants
EXCL |= (np.abs(xs)[None, :] < neck_hw + 0.004 * S) & (YY > ytop0 - 0.016 * S)  # neck root
EXCL_B = (np.abs(xs)[None, :] < neck_hw + 0.004 * S) & (YY > ytop0 - 0.016 * S)   # back: only the neck root / button
def arch(z, nz, sign, sigma, excl=None):
    ok = ~np.isnan(z) & (SDc > 3.5e-3 * S) & (np.nan_to_num(nz * sign) > 0.55) & ~(EXCL if sign > 0 else EXCL_B)
    if excl is not None: ok &= ~excl
    if KIND != "cello" and sign > 0: ok &= ~CHIN
    for it, (sg, thr) in enumerate([(1, 2.5e-3), (1, 1.5e-3), (0.75, 1.0e-3), (0.75, 0.8e-3)]):
        w = ok.astype(float); zz = np.where(ok, z, 0)
        s_ = sigma * sg / H
        A = ndi.gaussian_filter(zz, s_, mode="nearest") / np.maximum(ndi.gaussian_filter(w, s_, mode="nearest"), 1e-6)
        bad = ok & (np.abs(z - A) > thr * S)          # f-holes, remnants, glued-on parts
        ok &= ~bad
    w = ok.astype(float); zz = np.where(ok, z, 0)
    A = None
    for k in (8, 4, 2, 1):                      # coarse to fine: large gaps (excluded zones) filled from the coarser fits
        s_ = sigma * k / H
        ws = ndi.gaussian_filter(w, s_, mode="nearest")
        Ak = ndi.gaussian_filter(zz, s_, mode="nearest") / np.maximum(ws, 1e-9)
        if A is None: A = Ak; continue
        a = np.clip(ws / 0.35, 0, 1) ** 2
        A = Ak * a + A * (1 - a)
    A = ndi.gaussian_filter(A, sigma * 0.5 / H, mode="nearest")
    # symmetrise: average with the mirror (weights by sample support)
    w = ndi.gaussian_filter(ok.astype(float), sigma / H, mode="nearest")
    wm = mirror(w); Am = mirror(A)
    A = (A * w + Am * wm) / np.maximum(w + wm, 1e-6)
    return A, ok

Atop, oktop = arch(zt, nt, 1, P["sigma_top"])
Abot, okbot = arch(zb, nb, -1, P["sigma_bot"])

# ---- f-holes: deep / missing samples of the top inside the outline, treble side, mirrored
hole = (SDc > 4e-3 * S) & (np.isnan(zt) | (zt < Atop - 1.5e-3 * S)) & (xs[None, :] > 0.012 * S)
hole &= (YY > ys.min() + 0.12 * S) & (YY < ys.min() + 0.26 * S)
if KIND == "cello":
    # the Meshy cello f-holes are shallow engraved outlines: local detrend (3 mm x size), groove mask, closed + filled
    zz = np.where(np.isnan(zt), Atop, zt)
    det = zz - ndi.gaussian_filter(zz, 3e-3 * S / H)
    g = (det < -0.35e-3 * S) & (SDc > 12e-3 * S) & (xs[None, :] > 0.03 * S) & (YY > ys.min() + 0.12 * S) & (YY < ys.min() + 0.26 * S)
    g = ndi.binary_closing(g, iterations=2)
    lab_, n_ = ndi.label(g)
    if n_:
        sz = ndi.sum(g, lab_, range(1, n_ + 1)); g = lab_ == (np.argmax(sz) + 1)
    hole = ndi.binary_fill_holes(ndi.binary_dilation(g, iterations=1))
lab, nl = ndi.label(hole)
fh = []; FH = {}
if nl and KIND != "cello" or nl:
    sizes = ndi.sum(hole, lab, range(1, nl + 1))
    hm = lab == (np.argmax(sizes) + 1)
    jj, ii = np.nonzero(hm); px, py = xs[ii], ys[jj]
    rE1 = 2.6e-3 * S ** 0.9; rE2 = 3.3e-3 * S ** 0.9          # upper / lower eye radii
    ytip = py.max(); ylo = py.min()
    lo = py < ylo + 2 * rE2
    E2 = np.array([px[lo].mean(), ylo + rE2])                  # lower eye centre
    hi = py > ytip - 2 * rE1
    E1 = np.array([px[hi].mean(), ytip - rE1 * 1.1])          # upper eye centre (Meshy has only the wing tip)
    # spine: row centroids of the blob between the eyes, cubic x(y)
    yy = np.unique(py); cx = np.array([px[py == v].mean() for v in yy])
    sel = (yy > E2[1] + rE2) & (yy < E1[1] - rE1)
    cf = np.polyfit(np.concatenate([[E2[1]] * 5, yy[sel], [E1[1]] * 5]), np.concatenate([[E2[0]] * 5, cx[sel], [E1[0]] * 5]), 3)
    img = np.zeros((len(yf), len(xf)), np.float32)
    def P2(p): return (int(round((p[0] - xf[0]) / h)), int(round((p[1] - yf[0]) / h)))
    R = lambda r: max(1, int(round(r / h)))
    cv2.circle(img, P2(E1), R(rE1), 1, -1); cv2.circle(img, P2(E2), R(rE2), 1, -1)
    # stem: from the inner side of the upper eye to the outer side of the lower eye, width peaks mid-way
    ts = np.linspace(0, 1, 400)
    yv = E1[1] + (E2[1] - E1[1]) * ts
    xv = np.polyval(cf, yv)
    # attach tangentially: stem runs along the eyes' sides (upper: outer side, lower: inner side)
    off = np.where(ts < 0.5, 1, -1)
    wv = (0.95e-3 + 1.45e-3 * np.sin(np.pi * ts) ** 0.7) * S ** 0.9      # half width
    for x_, y_, w_ in zip(xv, yv, wv): cv2.circle(img, P2((x_, y_)), R(w_), 1, -1)
    # wings: flare where the stem meets each eye
    for E, r, t0, sgn in [(E1, rE1, 0.07, 1), (E2, rE2, 0.93, -1)]:
        k = int(t0 * 399); st = np.array([xv[k], yv[k]])
        d_ = st - E; d_ /= np.linalg.norm(d_); nrm = np.array([-d_[1], d_[0]])
        tri = np.array([E + nrm * r * 0.95, E - nrm * r * 0.95, st + d_ * 1.2e-3 * S]); tri = np.array([P2(t) for t in tri], np.int32)
        cv2.fillConvexPoly(img, tri, 1)
    # nicks at the middle (small notches cut into both sides)
    k = 200; st = np.array([xv[k], yv[k]]); tg = np.array([xv[k + 1] - xv[k - 1], yv[k + 1] - yv[k - 1]]); tg /= np.linalg.norm(tg)
    nr = np.array([-tg[1], tg[0]])
    for sg in (1, -1):
        tri = np.array([st + nr * sg * wv[k] * 1.9, st + nr * sg * wv[k] * 0.9 + tg * 0.6e-3 * S, st + nr * sg * wv[k] * 0.9 - tg * 0.6e-3 * S])
        cv2.fillConvexPoly(img, np.array([P2(t) for t in tri], np.int32), 1)
    img = cv2.GaussianBlur(img, (0, 0), 0.2e-3 * S / h)
    cs = contour(0.5, img, 0.01)
    c = orient_ccw(resample(max(cs, key=len), 0.4e-3 * S, smooth=1))
    fh = [c, orient_ccw(c * [-1, 1])]
    FH = dict(E1=E1.tolist(), E2=E2.tolist(), meshy_tip=float(ytip), meshy_bottom=float(ylo), length=float(ytip - ylo))
    # second arch pass without the f-hole surroundings
    fm = cv2.resize(img, (len(xs), len(ys)), interpolation=cv2.INTER_AREA) > 0.05
    fm = fm | fm[:, ::-1]
    fm = ndi.binary_dilation(fm | hm | hm[:, ::-1], iterations=int(3e-3 * S / H))
    Atop, oktop = arch(zt, nt, 1, P["sigma_top"], fm)

# ---- loops
ds = 1.0e-3 * S ** 0.8
outline = symmetrise_loop(resample(contour(0.0)[0] if len(contour(0.0)) == 1 else max(contour(0.0), key=len), ds / 2, 3), ds)
crest_lvl = P["crest"]
purf = [P["purf_in"], P["purf_in"] + P["purf_w"]]
loops = {}
for nm, lv in [("purf_out", purf[0]), ("purf_in", purf[1])]:
    cs = contour(lv)
    loops[nm] = symmetrise_loop(resample(max(cs, key=len), ds / 2, 2), ds * 0.8)

# outline normals (outward) and widths
def normals(q):
    t = np.roll(q, -1, 0) - np.roll(q, 1, 0); t /= np.linalg.norm(t, axis=1)[:, None]
    return np.stack([t[:, 1], -t[:, 0]], 1)        # ccw loop: outward = (ty, -tx)

out = dict(outline=outline, out_n=normals(outline), purf_out=loops["purf_out"], purf_in=loops["purf_in"],
           xs=xs, ys=ys, Atop=Atop.astype(np.float32), Abot=Abot.astype(np.float32), xf=xf, yf=yf, SD=SD,
           params=json.dumps(P), y_neck=y_neck, neck_hw=neck_hw)
for i, c in enumerate(fh): out[f"fhole{i}"] = c

# fill points (hex grid) inside the purfling inner loop, away from loops and f-holes
hf_ = P["h_fill"]
gx = np.arange(xs[0], xs[-1], hf_); gy = np.arange(ys[0], ys[-1], hf_ * np.sqrt(3) / 2)
pts = np.array([(x + (0.5 * hf_ if j % 2 else 0), y) for j, y in enumerate(gy) for x in gx])
sd = samp(SD, pts)
keep = sd > purf[1] + 0.6 * hf_
if fh:
    from matplotlib.path import Path
    for c in fh:
        keep &= ~Path(c).contains_points(pts, radius=0)
        dd = np.min(np.linalg.norm(pts[:, None, :] - c[None, ::2, :], axis=2), axis=1) if len(pts) < 400000 else None
        keep &= dd > 0.6 * hf_
out["fill"] = pts[keep]
# fill between crest and purfling (narrow band): one row of points at mid distance via a contour
band = []
for lv in [(crest_lvl + purf[0]) / 2]:
    cs = contour(lv); band.append(symmetrise_loop(resample(max(cs, key=len), ds / 2, 2), ds))
out["band"] = band[0]
np.savez_compressed(f"{W}/{KIND}_plan.npz", **out)

# report
def width_at(yq):
    xsect = []
    q = outline; n = len(q)
    for i in range(n):
        a, b = q[i], q[(i + 1) % n]
        if (a[1] - yq) * (b[1] - yq) <= 0 and a[1] != b[1]:
            xsect.append(a[0] + (yq - a[1]) / (b[1] - a[1]) * (b[0] - a[0]))
    return (max(xsect) - min(xsect)) if xsect else None
rep = {"kind": KIND, "grid_m": H, "y_neck": float(y_neck), "neck_hw": neck_hw, "outline_pts": len(outline),
       "outline_bounds": [outline.min(0).tolist(), outline.max(0).tolist()],
       "fholes": [len(c) for c in fh], "fill_pts": int(keep.sum()), "params": P,
       "max_width": float(outline[:, 0].max() * 2), "fhole": FH}
json.dump(rep, open(f"{W}/{KIND}_plan.json", "w"), indent=1)
print(json.dumps(rep))

# debug image
img = np.zeros((len(yf) // 2, len(xf) // 2, 3), np.uint8)
v = np.clip((Atop - np.nanmin(Atop)) / (np.ptp(Atop) + 1e-9) * 200, 0, 255).astype(np.uint8)
img[...] = cv2.resize(v, (img.shape[1], img.shape[0]))[..., None]
def draw(q, col):
    pp = np.stack([(q[:, 0] - xf[0]) / h / 2, (q[:, 1] - yf[0]) / h / 2], 1).astype(np.int32)
    cv2.polylines(img, [pp], True, col, 1)
draw(outline, (0, 0, 255)); draw(loops["purf_out"], (0, 255, 0)); draw(loops["purf_in"], (0, 255, 0)); draw(band[0], (255, 0, 0))
for c in fh: draw(c, (0, 255, 255))
for p in out["fill"][::3]:
    cv2.circle(img, (int((p[0] - xf[0]) / h / 2), int((p[1] - yf[0]) / h / 2)), 0, (255, 128, 0), -1)
cv2.imwrite(f"{W}/{KIND}_plan.png", img[::-1])

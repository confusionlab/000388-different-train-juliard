# Performance capture, step 2: the four bows as 2D line segments, every frame, from the 4K footage.
#   python tools/train3d/perf_bow2d.py --work T:/dt-work/quartet3d/perf [--stage thin|track|all] [--only cellist]
# In : <work>/seg/perf_4k.mp4 (static camera, green screen)
# Out: <work>/bow2d/<player>_T.npy    thin-structure map of the player's bow region (uint8, frames x h x w)
#      <work>/bow2d/<player>.npz      per frame: theta, rho (line through c0 + rho * n, direction e(theta)), s_tip, s_low
#                                     (extent of the bow along e, 4K pixels from c0), score, ok flags
#      <work>/bow2d/<player>_kymo.png position-along-the-bow (vertical) against time, with the tracked tip
#
# Method. The camera is locked off, so a per-pixel temporal median is a clean plate even where the bows sweep. The
# difference to it, minus its morphological opening, keeps only thin moving structures: the bows (stick and hair).
# Per player a weighted Hough transform in the bow's region and angle range gives line candidates; a Viterbi pass
# picks one per frame (strong, and moving smoothly); a weighted least-squares refit follows. Along the line the
# support profile gives the visible ends: the tip (which is in front of the green screen for the violins and the
# viola, and for the cello) and the lowest visible point towards the frog.
import sys, os, json
import numpy as np, cv2

def arg(name, default=None):
    return sys.argv[sys.argv.index(name) + 1] if name in sys.argv else default
WORK = arg('--work', 'T:/dt-work/quartet3d/perf')
STAGE = arg('--stage', 'all')
ONLY = arg('--only')
OUT = f'{WORK}/bow2d'; os.makedirs(OUT, exist_ok=True)
HERE = os.path.dirname(os.path.abspath(__file__))
CFG = json.load(open(arg('--config', os.path.join(HERE, 'perf_config.json'))))
PLAYERS = CFG['bow2d']          # roi [x0, y0, x1, y1] (4K px), ang [lo, hi] degrees of the frog->tip direction (image, y down)
BIN_R = 3.0; BIN_A = 0.5


def plate(path):
    p = f'{WORK}/bg4k.npy'
    if os.path.exists(p):
        return np.load(p)
    cap = cv2.VideoCapture(path); n = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
    step = max(1, n // 64); fr = []; i = 0
    while True:
        ok, f = cap.read()
        if not ok: break
        if i % step == 0: fr.append(f)
        i += 1
    fr = np.stack(fr); bg = np.empty(fr.shape[1:], np.uint8)
    for y in range(0, fr.shape[1], 135):
        blk = fr[:, y:y + 135].astype(np.float32)
        # median over the samples in which the pixel shows the green screen, so a bow that rests in one place for a long
        # time (or a player's most usual pose edge) does not become part of the plate; plain median where it never does
        green = (blk[..., 1] - np.maximum(blk[..., 0], blk[..., 2])) > 13
        m = np.where(green[..., None], blk, np.nan)
        with np.errstate(all='ignore'):
            import warnings
            with warnings.catch_warnings():
                warnings.simplefilter('ignore'); med = np.nanmedian(m, axis=0)
        plain = np.median(blk, axis=0)
        ok = green.sum(0) >= 6
        bg[y:y + 135] = np.where(ok[..., None], med, plain).astype(np.uint8)
    np.save(p, bg)
    return bg


def green_alpha(f):
    """Soft 'not the green screen' matte of a BGR image (log footage: the screen is only ~20-25 levels greener)."""
    g = cv2.GaussianBlur(f, (0, 0), 1.5).astype(np.float32)
    gd = g[..., 1] - np.maximum(g[..., 0], g[..., 2])
    return np.clip((16.0 - gd) / 8.0, 0, 1)


def stage_thin():
    src = f'{WORK}/seg/perf_4k.mp4'
    bg = plate(src)
    cap = cv2.VideoCapture(src); n = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
    k = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (23, 23))
    k2 = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (31, 31)); k3 = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (13, 13))
    pad = 24
    mm = {}; rects = {}
    for p, c in PLAYERS.items():
        x0, y0, x1, y1 = c['roi']
        rects[p] = (max(0, x0 - pad), max(0, y0 - pad), min(bg.shape[1], x1 + pad), min(bg.shape[0], y1 + pad))
        mm[p] = np.lib.format.open_memmap(f'{OUT}/{p}_T.npy', 'w+', np.uint8, (n, y1 - y0, x1 - x0))
    lab = cv2.VideoCapture(f'{WORK}/labels.mp4')            # SAM 2 people + instruments (1080p), composite_masks.py
    for i in range(n):
        ok, f = cap.read()
        if not ok:
            raise SystemExit(f'short read at {i}')
        L = lab.read()[1][..., 0] > 12
        for p, c in PLAYERS.items():
            x0, y0, x1, y1 = c['roi']; X0, Y0, X1, Y1 = rects[p]
            crop = f[Y0:Y1, X0:X1]
            # thin moving structures: difference to the clean plate, minus its opening
            D = np.abs(crop.astype(np.int16) - bg[Y0:Y1, X0:X1]).max(2).astype(np.uint8)
            D = cv2.GaussianBlur(D, (0, 0), 1.2)
            T = cv2.subtract(D, cv2.morphologyEx(D, cv2.MORPH_OPEN, k))
            # keep them only in front of the green screen: bodies and instruments (thick, not green) are cut out
            a = cv2.resize(L[Y0 // 2:(Y1 + 1) // 2, X0 // 2:(X1 + 1) // 2].astype(np.uint8), None, fx=2, fy=2, interpolation=cv2.INTER_NEAREST)[:Y1 - Y0, :X1 - X0]
            body = cv2.dilate(cv2.morphologyEx(a, cv2.MORPH_OPEN, k2), k3)
            T[body > 0] = 0
            mm[p][i] = T[y0 - Y0:y0 - Y0 + (y1 - y0), x0 - X0:x0 - X0 + (x1 - x0)]
        if i % 100 == 0: print('thin', i, flush=True)
    for m in mm.values(): m.flush()


def candidates(T, c, K=4, thr=10):
    """Weighted Hough in the ROI. Returns [(theta_deg, rho, score)] best first; rho about the ROI centre."""
    ys, xs = np.nonzero(T > thr)
    if len(xs) < 50:
        return []
    w = np.minimum(T[ys, xs].astype(np.float32), 60) / 60
    h, wd = T.shape; cx, cy = wd / 2, h / 2
    X = xs - cx; Y = ys - cy
    angs = np.arange(c['ang'][0], c['ang'][1] + 1e-6, BIN_A)
    R = np.hypot(wd, h) / 2; nb = int(2 * R / BIN_R) + 1
    acc = np.zeros((len(angs), nb), np.float32)
    for a, th in enumerate(np.radians(angs)):
        rho = -np.sin(th) * X + np.cos(th) * Y
        acc[a] = np.bincount(((rho + R) / BIN_R).astype(np.int32), weights=w, minlength=nb)[:nb]
    def best(acc):
        acc = cv2.GaussianBlur(acc, (0, 0), sigmaX=6 / BIN_R, sigmaY=0.6 / BIN_A)   # stick + hair become one ridge
        a, r = np.unravel_index(np.argmax(acc), acc.shape)
        return a, r, acc[a, r]
    out = []
    alive = np.ones(len(xs), bool)
    for _ in range(K):
        a, r, sc = best(acc)
        if sc <= 0: break
        th = np.radians(angs[a]); rho0 = r * BIN_R - R + BIN_R / 2
        out.append((float(angs[a]), float(rho0), float(sc)))
        # take this line's pixels out of the accumulator and look again
        near = alive & (np.abs(-np.sin(th) * X + np.cos(th) * Y - rho0) < 30)
        if not near.any(): break
        for a2, t2 in enumerate(np.radians(angs)):
            rho = -np.sin(t2) * X[near] + np.cos(t2) * Y[near]
            acc[a2] -= np.bincount(((rho + R) / BIN_R).astype(np.int32), weights=w[near], minlength=nb)[:nb]
        alive &= ~near
    return out


def refit(T, th, rho, band=26, thr=8, iters=3):
    h, wd = T.shape; cx, cy = wd / 2, h / 2
    ys, xs = np.nonzero(T > thr)
    X = xs - cx; Y = ys - cy; w = np.minimum(T[ys, xs].astype(np.float64), 60)
    for it in range(iters):
        e = np.array([np.cos(th), np.sin(th)]); nrm = np.array([-e[1], e[0]])
        d = X * nrm[0] + Y * nrm[1] - rho
        m = np.abs(d) < (band if it == 0 else band * 0.7)
        if m.sum() < 30: break
        ww = w[m]; px = X[m]; py = Y[m]
        mx, my = np.average(px, weights=ww), np.average(py, weights=ww)
        C = np.cov(np.stack([px - mx, py - my]), aweights=ww)
        ev, evec = np.linalg.eigh(C); v = evec[:, 1]
        if v @ e < 0: v = -v
        th = np.arctan2(v[1], v[0]); nrm = np.array([-v[1], v[0]]); rho = mx * nrm[0] + my * nrm[1]
    return th, rho


def profile(T, th, rho, band=20, step=2.0):
    """Support of the bow along the line: mean of the strongest thin response across the band, sampled every `step` px."""
    h, wd = T.shape; cx, cy = wd / 2, h / 2
    e = np.array([np.cos(th), np.sin(th)]); nrm = np.array([-e[1], e[0]])
    L = np.hypot(wd, h) / 2
    s = np.arange(-L, L, step); d = np.arange(-band, band + 1, 2.0)
    px = cx + s[:, None] * e[0] + (rho + d[None]) * nrm[0]; py = cy + s[:, None] * e[1] + (rho + d[None]) * nrm[1]
    v = cv2.remap(T, px.astype(np.float32), py.astype(np.float32), cv2.INTER_LINEAR, borderMode=cv2.BORDER_CONSTANT, borderValue=0)
    inside = (px[:, len(d) // 2] >= 0) & (px[:, len(d) // 2] < wd) & (py[:, len(d) // 2] >= 0) & (py[:, len(d) // 2] < h)
    return s, v.max(1).astype(np.float32), inside


def ends(s, P, inside, thr=12, run=40, gap=70, step=2.0):
    """Tip = far end (largest s) of the outermost supported run; low = the near end of the support connected to it
    (gaps up to `gap` px bridged: the bow passes behind hair, hands, instruments)."""
    on = (cv2.GaussianBlur(P[None], (0, 0), 2)[0] > thr)
    idx = np.nonzero(on)[0]
    if len(idx) < run / step:
        return np.nan, np.nan, False
    # runs
    br = np.nonzero(np.diff(idx) > 1)[0]
    starts = np.r_[idx[0], idx[br + 1]]; stops = np.r_[idx[br], idx[-1]]
    runs = [(a, b) for a, b in zip(starts, stops) if (b - a) * step >= run]
    if not runs:
        return np.nan, np.nan, False
    a, b = runs[-1]
    lo = a
    for a2, b2 in reversed(runs[:-1]):
        if (lo - b2) * step <= gap: lo = a2
        else: break
    tip = s[b]
    # sub-sample: where the smoothed profile crosses the threshold
    Ps = cv2.GaussianBlur(P[None], (0, 0), 1.5)[0]
    if b + 1 < len(s) and Ps[b] > thr > Ps[b + 1]:
        tip = s[b] + step * (Ps[b] - thr) / max(Ps[b] - Ps[b + 1], 1e-6)
    off_frame = (b + 3 >= len(s)) or (not inside[min(b + 3, len(s) - 1)])
    return float(tip), float(s[lo]), not off_frame


def line_x(th_deg, rho, shape, frac=0.5):
    """x (ROI px) where a candidate line crosses the height frac * h."""
    h, wd = shape; th = np.radians(th_deg); e = np.array([np.cos(th), np.sin(th)]); nrm = np.array([-e[1], e[0]])
    t = (frac * h - h / 2 - rho * nrm[1]) / (e[1] if abs(e[1]) > 1e-6 else 1e-6)
    return wd / 2 + rho * nrm[0] + t * e[0]


def track(group):
    """Players of one group share a region (two bows side by side): one Viterbi over ordered tuples of candidates."""
    import itertools
    names = group if isinstance(group, list) else [group]
    c = PLAYERS[names[0]]
    T = np.load(f'{OUT}/{names[0]}_T.npy', mmap_mode='r'); n = len(T); shape = T.shape[1:]
    cache = f'{OUT}/{names[0]}_cand.json'
    if os.path.exists(cache) and '--recand' not in sys.argv:
        cand = json.load(open(cache))
    else:
        cand = [candidates(np.asarray(T[i]), c, K=5 if len(names) > 1 else 4) for i in range(n)]
        json.dump(cand, open(cache, 'w'))
    smax = np.percentile([cs[0][2] for cs in cand if cs], 80)
    MISS = 0.9; la = 0.05; lr = 0.012; JUMP = 1.2
    hints = {p: {int(h[0]): h[1:] for h in PLAYERS[p].get('hints', [])} for p in names}     # frame -> [angle, x at mid height (ROI px)]
    def states(i):
        idx = list(range(len(cand[i]))) + [-1]
        return [t for t in itertools.product(idx, repeat=len(names)) if len(set(k for k in t if k >= 0)) == sum(k >= 0 for k in t)]
    def unary(i, st):
        u = 0.0
        for p, k in zip(names, st):
            if k < 0: u += MISS; continue
            th, rho, sc = cand[i][k]
            u += 1.0 - min(sc / smax, 1.3)
            lim = PLAYERS[p].get('ang_own')
            if lim and not (lim[0] <= th <= lim[1]): u += 5
            xa = PLAYERS[p].get('x_at')                       # [height fraction, x min, x max] (ROI px): where this bow can be
            if xa and not (xa[1] <= line_x(th, rho, shape, xa[0]) <= xa[2]): u += 5
            if i in hints[p]:
                ha, hx = hints[p][i]
                u += 0.5 * abs(th - ha) + 0.05 * abs(line_x(th, rho, shape) - hx)
            # a short stub is not a bow
        if len(names) == 2 and st[0] >= 0 and st[1] >= 0 and PLAYERS[names[0]].get('left_of'):
            # ordering prior where the two bows are seen side by side at the given height
            fr = PLAYERS[names[0]]['left_of']
            if line_x(*cand[i][st[0]][:2], shape, fr) > line_x(*cand[i][st[1]][:2], shape, fr): u += 0.6
        for p in names:
            if i in hints[p] and st[names.index(p)] < 0: u += 5
        return u
    def trans(i, a, b):                                    # state a at i, state b at i - 1
        t = 0.0
        for ka, kb in zip(a, b):
            if ka < 0 or kb < 0: t += 0.15 if (ka < 0) != (kb < 0) else 0.0
            else:
                A = cand[i][ka]; Bc = cand[i - 1][kb]
                t += min(la * abs(A[0] - Bc[0]) + lr * abs(line_x(A[0], A[1], shape) - line_x(Bc[0], Bc[1], shape)), JUMP)
        return t
    prev_s = states(0); prev_c = np.array([unary(0, s) for s in prev_s]); back = [None]
    for i in range(1, n):
        ss = states(i); tot = np.zeros(len(ss)); bk = np.zeros(len(ss), int)
        for a, sa in enumerate(ss):
            tt = np.array([trans(i, sa, sb) for sb in prev_s]) + prev_c
            bk[a] = tt.argmin(); tot[a] = tt.min() + unary(i, sa)
        back.append((bk, prev_s)); prev_s = ss; prev_c = tot
    sel = [None] * n; j = int(np.argmin(prev_c)); cur = prev_s
    for i in range(n - 1, -1, -1):
        sel[i] = cur[j]
        if i > 0: j = int(back[i][0][j]); cur = back[i][1]
    for pi, p in enumerate(names):
        th = np.full(n, np.nan); rho = np.full(n, np.nan); tip = np.full(n, np.nan); low = np.full(n, np.nan)
        score = np.zeros(n); tip_ok = np.zeros(n, bool)
        s0, P0, _ = profile(np.asarray(T[0]), 0.0, 0.0)
        kymo = np.zeros((len(s0), n), np.float32)
        for i in range(n):
            k = sel[i][pi]
            if k < 0: continue
            Ti = np.asarray(T[i])
            t, r = refit(Ti, np.radians(cand[i][k][0]), cand[i][k][1])
            s, P, inside = profile(Ti, t, r)
            tp, lw, ok = ends(s, P, inside)
            if not np.isfinite(tp) or tp - lw < PLAYERS[p].get('min_len', 200):      # a stub is not a bow
                continue
            th[i], rho[i], tip[i], low[i], score[i], tip_ok[i] = t, r, tp, lw, cand[i][k][2] / smax, ok and np.isfinite(tp)
            kymo[:, i] = P
        x0, y0, x1, y1 = c['roi']
        np.savez(f'{OUT}/{p}.npz', theta=th, rho=rho, s_tip=tip, s_low=low, score=score, tip_ok=tip_ok,
                 c0=np.array([(x0 + x1) / 2, (y0 + y1) / 2]), roi=np.array(c['roi']), s_axis=s0)
        k8 = np.clip(kymo * 5, 0, 255).astype(np.uint8)[::-1]
        vis = cv2.cvtColor(cv2.resize(k8, (n * 3, len(s0)), interpolation=cv2.INTER_NEAREST), cv2.COLOR_GRAY2BGR)
        for i in range(n):
            for val, col in ((tip[i], (0, 0, 255) if tip_ok[i] else (0, 160, 255)), (low[i], (255, 120, 0))):
                if np.isfinite(val):
                    y = len(s0) - 1 - int(np.argmin(np.abs(s0 - val)))
                    cv2.circle(vis, (i * 3 + 1, y), 1, col, -1)
        cv2.imwrite(f'{OUT}/{p}_kymo.png', vis)
        print(p, 'frames with a line', int(np.isfinite(th).sum()), '/', n, 'tip in frame', int(tip_ok.sum()))


def overlay(frames):
    """Check images: the tracked segments drawn on 4K frames (half size)."""
    cap = cv2.VideoCapture(f'{WORK}/seg/perf_4k.mp4')
    D = {p: np.load(f'{OUT}/{p}.npz') for p in PLAYERS if os.path.exists(f'{OUT}/{p}.npz')}
    cols = {'cellist': (60, 60, 255), 'violin_left': (255, 160, 60), 'viola_right': (60, 255, 120), 'violin_right': (60, 220, 255)}
    import subprocess
    vid = subprocess.Popen(['ffmpeg', '-v', 'error', '-y', '-f', 'rawvideo', '-pix_fmt', 'bgr24', '-s', '1920x1080', '-r', '30', '-i', '-',
                            '-c:v', 'libx264', '-crf', '20', '-pix_fmt', 'yuv420p', f'{OUT}/overlay.mp4'], stdin=subprocess.PIPE) if '--video' in sys.argv else None
    i = 0
    while True:
        ok, f = cap.read()
        if not ok: break
        if i in frames or vid is not None:
            for p, d in D.items():
                if not np.isfinite(d['theta'][i]): continue
                e = np.array([np.cos(d['theta'][i]), np.sin(d['theta'][i])]); nrm = np.array([-e[1], e[0]])
                o = d['c0'] + d['rho'][i] * nrm
                a = o + e * (d['s_low'][i] if np.isfinite(d['s_low'][i]) else -200); b = o + e * (d['s_tip'][i] if np.isfinite(d['s_tip'][i]) else 200)
                cv2.line(f, tuple(int(v) for v in a), tuple(int(v) for v in b), cols[p], 2, cv2.LINE_AA)
                cv2.circle(f, tuple(int(v) for v in b), 12, cols[p], 2 if d['tip_ok'][i] else 1)
            small = cv2.resize(f, (1920, 1080), interpolation=cv2.INTER_AREA)
            cv2.putText(small, str(i), (20, 50), cv2.FONT_HERSHEY_SIMPLEX, 1.4, (255, 255, 255), 3)
            if i in frames: cv2.imwrite(f'{OUT}/ov_{i:04d}.jpg', small, [cv2.IMWRITE_JPEG_QUALITY, 85])
            if vid is not None: vid.stdin.write(small.tobytes())
        i += 1
    if vid is not None:
        vid.stdin.close(); vid.wait()


def thin_done():
    cap = cv2.VideoCapture(f'{WORK}/seg/perf_4k.mp4'); n = int(cap.get(cv2.CAP_PROP_FRAME_COUNT)); cap.release()
    try:
        return all(np.load(f'{OUT}/{p}_T.npy', mmap_mode='r').shape == (n, c['roi'][3] - c['roi'][1], c['roi'][2] - c['roi'][0]) for p, c in PLAYERS.items())             and os.path.exists(f'{OUT}/thin.done')
    except Exception:
        return False

if STAGE == 'thin' or (STAGE == 'all' and (not thin_done() or '--rethin' in sys.argv)):
    if os.path.exists(f'{OUT}/thin.done'): os.remove(f'{OUT}/thin.done')
    stage_thin(); open(f'{OUT}/thin.done', 'w').write('ok')
if STAGE in ('track', 'all'):
    for g in CFG['bow2d_groups']:
        if ONLY and ONLY not in g: continue
        track(g)
if STAGE in ('track', 'all', 'overlay'):
    overlay([int(x) for x in arg('--frames', '20,60,100,140,180,220,260,300,340,380,420').split(',')])

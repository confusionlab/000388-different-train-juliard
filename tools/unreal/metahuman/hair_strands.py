"""Strand building for hair_gen.py (stage "strands"): sleek layer, bun coil, flyaways. See hair_gen.py."""
import json, math
import numpy as np
from scipy.spatial import cKDTree
import scipy.sparse as sp
from hair_lib import *
import hair_params as HP

K = 26                                   # working points per sleek strand before the final resample


def unit(v):
    return v / (np.linalg.norm(v, axis=-1, keepdims=True) + 1e-20)


def resample_fixed(paths, k):
    """list of polylines -> (n,k,3) uniformly by arc length, lengths (n)."""
    out = np.zeros((len(paths), k, 3)); L = np.zeros(len(paths))
    for i, p in enumerate(paths):
        s = np.concatenate([[0], np.cumsum(np.linalg.norm(np.diff(p, axis=0), axis=1))])
        L[i] = s[-1]
        t = np.linspace(0, s[-1], k)
        out[i] = np.stack([np.interp(t, s, p[:, j]) for j in range(3)], 1)
    return out, L


def resample_var(P, n_out, chunk=20000):
    """(N,K,3) polylines -> list of (N_i, n, 3) arrays grouped by n; returns flat pts, counts in the original strand order."""
    N, Kk, _ = P.shape
    seg = np.linalg.norm(np.diff(P, axis=1), axis=2)
    s = np.concatenate([np.zeros((N, 1)), np.cumsum(seg, 1)], 1)
    res = [None] * N
    for n in np.unique(n_out):
        idx = np.where(n_out == n)[0]
        for c0 in range(0, len(idx), chunk):
            ii = idx[c0:c0 + chunk]
            t = np.linspace(0, 1, n)[None, :] * s[ii, -1:]
            j = (t[:, :, None] >= s[ii][:, None, :]).sum(-1) - 1
            j = np.clip(j, 0, Kk - 2)
            r = np.arange(len(ii))[:, None]
            s0 = s[ii][r, j]; s1 = s[ii][r, j + 1]
            f = ((t - s0) / np.maximum(s1 - s0, 1e-12))[:, :, None]
            q = P[ii][r, j] * (1 - f) + P[ii][r, j + 1] * f
            for a, b in zip(ii, q):
                res[a] = b
    return res


def smooth_noise(rng, n, k, octaves=((1.0, 1.0), (2.3, 0.45))):
    """(n,k) smooth random curves along the strand parameter, zero at the root."""
    u = np.linspace(0, 1, k)[None, :]
    out = np.zeros((n, k))
    for fr, amp in octaves:
        out += amp * np.sin(2 * np.pi * (fr * u * rng.uniform(0.6, 1.6, (n, 1)) + rng.random((n, 1))))
    out -= out[:, :1]
    return out


def hat_frame(G, F_):
    """Places the hat: centred on the mid plane behind the front hairline, the rim plane fitted to the scalp under the rim
    (so it rests on the head all round as well as a flat rim can), plus the reference's small extra tilts, dropped onto the hair."""
    V, T, S = G.V, G.T, G.SKIN
    dom_v = np.unique(F_["Td"])
    mid = dom_v[np.abs(V[dom_v, 0] - G.XC) < 0.012]
    hairline = V[mid[np.argmin(V[mid, 1])]]                             # front hairline at the centre
    th = np.linspace(0, 2 * np.pi, 96, endpoint=False)
    tg = np.linspace(-0.05, 0.09, 57)

    def frame(up):
        ex = unit(np.array([1.0, 0, 0]) - up * up[0]); ey = np.cross(up, ex)
        return ex, ey

    def under(c, ex, ey, up, rho=0.97):
        """Height (along up, relative to the rim plane through c) of the scalp under each rim sample; nan where there is none."""
        rim = c + np.outer(np.cos(th) * HP.HAT_RX * rho, ex) + np.outer(np.sin(th) * HP.HAT_RY * rho, ey)
        P = rim[:, None, :] + tg[None, :, None] * up[None, None, :]
        _, _, sd, _ = S.closest(P.reshape(-1, 3)); sd = sd.reshape(len(th), len(tg))
        inside = sd < 0
        h = np.full(len(th), np.nan)
        for i in range(len(th)):
            k = np.where(inside[i])[0]
            if len(k) and k[-1] + 1 < len(tg):
                j = k[-1]; h[i] = tg[j] + (tg[j + 1] - tg[j]) * (-sd[i, j]) / (sd[i, j + 1] - sd[i, j] + 1e-12)
        return rim, h

    up = np.array([0, 0, 1.0]); ex, ey = frame(up)
    c = np.array([G.XC + HP.HAT_SHIFT_X, hairline[1] + HP.HAT_FRONT_GAP + HP.HAT_RY, hairline[2] + 0.01])
    for it in range(8):
        rim, h = under(c, ex, ey, up)
        ok = np.isfinite(h)
        pts = rim[ok] + np.outer(h[ok], up)
        pc = pts.mean(0)
        n = np.linalg.svd(pts - pc)[2][2]; n = n if n[2] > 0 else -n
        up = unit(0.5 * up + 0.5 * n); ex, ey = frame(up)
        c = c + up * np.nanquantile(h, HP.HAT_SINK_Q)
        # keep the front of the rim at its place behind the hairline
        fr_pt = c - ey * HP.HAT_RY
        c = c + ey * (hairline[1] + HP.HAT_FRONT_GAP - fr_pt[1]) / max(ey[1], 0.5)
    fit_tilt = (math.degrees(math.atan2(-up[1], up[2])), math.degrees(math.atan2(up[0], up[2])))
    # the reference's extra tilt (front lower, her-left side lower)
    a, b = math.radians(HP.HAT_TILT_FWD_DEG), math.radians(HP.HAT_TILT_SIDE_DEG)
    up = unit(up + (-ey) * math.tan(a) + ex * math.tan(b)); ex, ey = frame(up)
    for _ in range(3):
        rim, h = under(c, ex, ey, up)
        c = c + up * (np.nanquantile(h, HP.HAT_SINK_Q) + HP.HAT_HAIR_GAP)
    rim, h = under(c, ex, ey, up)
    gapv = -h[np.isfinite(h)]
    fr = {"centre": c.tolist(), "ex": ex.tolist(), "ey": ey.tolist(), "up": up.tolist(), "rx": HP.HAT_RX, "ry": HP.HAT_RY,
          "height": HP.HAT_HEIGHT, "front_hairline": hairline.tolist(), "fit_tilt_fwd_side_deg": fit_tilt,
          "tilt_fwd_side_deg": (math.degrees(math.atan2(-up[1], up[2])), math.degrees(math.atan2(up[0], up[2]))),
          "rim_over_scalp": int(np.isfinite(h).sum()), "rim_gap_mm": [float(gapv.min() * 1000), float(np.median(gapv) * 1000), float(gapv.max() * 1000)]}
    json.dump(fr, open(f"{TMP}/hat_frame.json", "w"), indent=1)
    return fr


def hat_coords(fr, P):
    q = P - np.array(fr["centre"])
    return q @ np.array(fr["ex"]), q @ np.array(fr["ey"]), q @ np.array(fr["up"])


def under_hat(fr, P, margin=0.004):
    """1 inside the hat's footprint column (soft edge), for the height clamp of the sleek layer."""
    x, y, z = hat_coords(fr, P)
    r = np.sqrt((x / (fr["rx"] + margin)) ** 2 + (y / (fr["ry"] + margin)) ** 2)
    return np.clip((1.0 - r) / 0.06, 0, 1) * (z > -0.03)


def in_hat(fr, P, margin=0.003):
    """Inside the hat's solid (with the rose's volume on top), for culling flyaways."""
    x, y, z = hat_coords(fr, P)
    r = np.sqrt((x / (fr["rx"] + margin)) ** 2 + (y / (fr["ry"] + margin)) ** 2)
    return (r < 1.0) & (z > -0.004) & (z < fr["height"] + 0.05)


def bun_curve(F_, n=600):
    """Centre line of the bun's rope: emerges at the foot, one ring against the head, a smaller turn on top, end tucked into the middle."""
    F = F_["F"]; nb = F_["nb"]
    e1 = unit(np.array([0, 0, 1.0]) - nb * nb[2]); e2 = np.cross(nb, e1)
    turns = HP.BUN_TURNS
    kt = np.array([0.0, 0.18, 1.25, 1.55, 2.15, turns]) / turns
    R = np.interp(np.linspace(0, 1, n), kt, [0.007, HP.BUN_R1, HP.BUN_R1, (HP.BUN_R1 + HP.BUN_R2) / 2, HP.BUN_R2, 0.004])
    H = np.interp(np.linspace(0, 1, n), kt, [HP.BUN_H1 * 0.8, HP.BUN_H1, HP.BUN_H1, (HP.BUN_H1 + HP.BUN_H2) / 2, HP.BUN_H2, HP.BUN_H2 - 0.022])
    r = np.interp(np.linspace(0, 1, n), kt, [HP.BUN_TUBE1 * 0.75, HP.BUN_TUBE1, HP.BUN_TUBE1, (HP.BUN_TUBE1 + HP.BUN_TUBE2) / 2, HP.BUN_TUBE2, HP.BUN_TUBE2 * 0.4])
    # smooth the profiles
    ker = np.hanning(41); ker /= ker.sum()
    def sm(a):
        return np.convolve(np.pad(a, 20, mode="edge"), ker, mode="valid")
    R, H, r = sm(R), sm(H), sm(r)
    th = HP.BUN_THETA0 + HP.BUN_DIR * 2 * np.pi * turns * np.linspace(0, 1, n)
    rad = np.outer(np.cos(th), e1) + np.outer(np.sin(th), e2)
    C = F + rad * R[:, None] + np.outer(H, nb)
    Tn = unit(np.gradient(C, axis=0))
    N1 = unit(rad - Tn * (rad * Tn).sum(1, keepdims=True))
    N2 = np.cross(Tn, N1)
    s = np.concatenate([[0], np.cumsum(np.linalg.norm(np.diff(C, axis=0), axis=1))])
    return {"C": C, "T": Tn, "N1": N1, "N2": N2, "s": s, "r": r, "L": s[-1], "e1": e1, "e2": e2}


def bun_strands(G, F_, rng, n, stray_frac=0.0, npts=30):
    """Strands of the bun: root on the scalp under the bun, a hidden lead-in, then along the twisted rope. -> (n,npts,3), stray flags."""
    B = bun_curve(F_)
    L = B["L"]
    ln = rng.uniform(0.15, 0.19, n)
    s0 = np.clip(rng.uniform(-0.07, L - 0.11, n), 0.0, None)
    s1 = np.minimum(s0 + ln, L)
    nb_ = 34                                                           # sub-bundles in the rope's cross-section (visible strand groups)
    brho = np.sqrt(rng.random(nb_)) ** 0.8; bphi = rng.random(nb_) * 2 * np.pi
    bi = rng.integers(0, nb_, n)
    sig = 0.16
    cx = brho[bi] * np.cos(bphi[bi]) + rng.normal(0, sig, n); cy = brho[bi] * np.sin(bphi[bi]) + rng.normal(0, sig, n)
    rho = np.sqrt(cx ** 2 + cy ** 2); phi0 = np.arctan2(cy, cx)
    rho = np.where(rho > 1, 2 - rho, rho).clip(0.05, 1.0)
    rho = rho ** 0.75
    nlead = 4
    m = npts - nlead
    u = np.linspace(0, 1, m)[None, :]
    s = s0[:, None] + (s1 - s0)[:, None] * u                            # (n,m)
    def at(a):
        return np.stack([np.interp(s.ravel(), B["s"], a[:, j]) for j in range(a.shape[1])], 1).reshape(n, m, -1) if a.ndim == 2 else np.interp(s.ravel(), B["s"], a).reshape(n, m)
    C, N1, N2, r = at(B["C"]), at(B["N1"]), at(B["N2"]), at(B["r"])
    phi = phi0[:, None] + HP.BUN_DIR * 2 * np.pi * s / HP.BUN_TWIST_PITCH
    # ends tucked into the rope
    dist_end = np.minimum(s - s0[:, None], s1[:, None] - s)
    tuck = 0.35 + 0.65 * np.clip(dist_end / 0.02, 0, 1)
    rr = r * rho[:, None] * tuck
    rr = rr * (1 + 0.05 * smooth_noise(rng, n, m))
    P = C + N1 * (rr * np.cos(phi))[:, :, None] + N2 * (rr * np.sin(phi))[:, :, None]
    P += 0.0004 * np.stack([smooth_noise(rng, n, m, ((3.1, 1.0),)) for _ in range(3)], 2)
    stray = rng.random(n) < stray_frac
    if stray.any():                                                    # ends that leave the rope
        k = np.where(stray)[0]
        tail = np.clip((u - rng.uniform(0.72, 0.9, (len(k), 1))) / 0.2, 0, 1) ** 1.6
        out = unit(P[k] - C[k])
        amp = rng.uniform(0.004, 0.016, (len(k), 1))
        P[k] += out * (tail * amp)[:, :, None] + N2[k] * (tail * amp * rng.uniform(-0.6, 0.6, (len(k), 1)))[:, :, None]
    # lead-in: root on the scalp below the strand's first rope point
    start = P[:, 0]
    root, _, _, nn = G.DOMS.closest(start)
    w = np.linspace(0, 1, nlead + 1)[None, :-1, None]
    w2 = w ** 1.5
    lead = root[:, None, :] * (1 - w2) + start[:, None, :] * w2 + nn[:, None, :] * (0.002 * np.sin(np.pi * w))
    return np.concatenate([lead, P], 1), stray


def build(G):
    rng = np.random.default_rng(G.args.seed + 100)
    log = G.log
    V, T, SKIN = G.V, G.T, G.SKIN
    F_ = G.load_field()
    DOM = Surf(V, F_["Td"]); G.DOMS = DOM
    gz = np.load(f"{TMP}/guides.npz")
    gp = np.split(gz["pts"], np.cumsum(gz["counts"])[:-1])
    GP, GL = resample_fixed(gp, K)
    ng = len(GP)
    fr = hat_frame(G, F_)
    log("hat frame: centre", np.round(fr["centre"], 4), "hairline", np.round(fr["front_hairline"], 4), "tilt fwd/side deg", np.round(fr["tilt_fwd_side_deg"], 1),
        "(fit", np.round(fr["fit_tilt_fwd_side_deg"], 1), ") rim gap over the scalp mm (min/med/max)", np.round(fr["rim_gap_mm"], 1), "samples over scalp", fr["rim_over_scalp"], "/ 96")

    # ---- upstream-length field D (how far the longest hair lying here has travelled) and the layer thickness
    gs = (np.linspace(0, 1, K)[None, :] * GL[:, None]).ravel()
    tree = cKDTree(GP.reshape(-1, 3))
    dd, ii = tree.query(V, k=32, distance_upper_bound=0.008)
    sv = np.where(np.isfinite(dd), gs[np.minimum(ii, len(gs) - 1)], 0.0)
    D = np.maximum(sv.max(1), 0.01)
    E = np.concatenate([T[:, [0, 1]], T[:, [1, 2]], T[:, [2, 0]]]); E = np.concatenate([E, E[:, ::-1]])
    A = sp.csr_matrix((np.ones(len(E)), (E[:, 0], E[:, 1])), shape=(len(V), len(V))); A.data[:] = 1
    Wn = sp.diags(1 / np.maximum(np.asarray(A.sum(1)).ravel(), 1)) @ A
    for _ in range(3):
        D = 0.5 * D + 0.5 * (Wn @ D)
    gmag = np.linalg.norm(F_["grad"], axis=1)
    thick = np.clip(HP.THICK_K * gmag, HP.THICK_MIN, 0.012)
    for _ in range(2):
        thick = 0.5 * thick + 0.5 * (Wn @ thick)

    # ---- sleek layer (group 0)
    n0 = G.args.n
    roots, mroot = G.sample_roots(F_, n0)
    n0 = len(roots)
    gtree = cKDTree(GP[:, 0])
    dg, ig = gtree.query(roots, k=4)
    pw, pside = G.part_weight(roots)
    gw_, gside = G.part_weight(GP[:, 0])
    same = (gside[ig] == pside[:, None]) | (pw[:, None] < 0.15)
    prob = np.exp(-(dg / 0.004) ** 2) * same + 1e-9
    prob /= prob.sum(1, keepdims=True)
    pick = (rng.random((n0, 1)) > np.cumsum(prob, 1)).sum(1).clip(0, 3)
    gi = ig[np.arange(n0), pick]
    off = roots - GP[gi, 0]
    sK = np.linspace(0, 1, K)[None, :] * GL[gi][:, None]                # arc length along the guide
    clump = rng.uniform(HP.CLUMP_LO, HP.CLUMP_HI, (n0, 1))
    w = clump + (1 - clump) * np.exp(-sK / 0.018)
    P = GP[gi] + off[:, None, :] * w[:, :, None]
    # frizz: smooth sideways noise, a few stray (crossing) hairs
    amp = rng.lognormal(math.log(HP.FRIZZ), 0.5, (n0, 1))
    stray = rng.random(n0) < HP.STRAY_FRAC
    amp[stray] *= 6.0
    tang = unit(np.gradient(GP[gi], axis=1))
    P += np.cross(tang, np.array([0.3, 0.2, 0.93])) * (amp * smooth_noise(rng, n0, K))[:, :, None]
    log("sleek: projecting", n0 * K, "points")
    c, t, _, nn = DOM.closest(P.reshape(-1, 3))
    Dp = DOM.interp(D, c, t)
    th = DOM.interp(thick, c, t)
    dF = np.linalg.norm(c - F_["F"], axis=1)
    near_bun = np.clip(1 - (dF - HP.SINK_R) / 0.05, 0, 1)             # 1 at the bun, 0 from 5 cm away
    cap = HP.THICK_MAX + (HP.THICK_MAX_BUN - HP.THICK_MAX) * near_bun ** 1.5
    uh = under_hat(fr, c)
    cap = cap * (1 - uh) + np.minimum(cap, HP.HAIR_UNDER_HAT_MAX) * uh
    th = np.minimum(th, cap)
    s_flat = sK.ravel()
    layer = np.clip(s_flat / Dp, 0, 1) ** 0.85
    gh = rng.uniform(HP.CLUMP_HEIGHT[0], HP.CLUMP_HEIGHT[1], ng)          # per clump: ridges
    jit = np.repeat(rng.uniform(0.85, 1.0, n0) * gh[gi], K)
    h = th * layer * jit + 0.00012 * np.clip(s_flat / 0.004, 0, 1)
    lift = np.repeat(np.where(stray, rng.uniform(0.0005, 0.003, n0), 0.0), K) * np.sin(np.pi * np.tile(np.linspace(0, 1, K), n0)) * (1 - uh)
    h = h + lift
    P = (c + nn * h[:, None]).reshape(n0, K, 3)
    P[:, 0] = roots
    # tuck the ends under the bun's first ring
    endp = P[:, -1]
    radial = endp - F_["F"]; radial -= np.outer(radial @ F_["nb"], F_["nb"]); radial = unit(radial)
    t1 = endp - radial * 0.004 + F_["nb"] * 0.004
    t2 = endp - radial * 0.006 + F_["nb"] * 0.010
    P = np.concatenate([P, t1[:, None], t2[:, None]], 1)
    Ls = np.linalg.norm(np.diff(P, axis=1), axis=2).sum(1)
    ncv = np.clip((Ls / 0.0095).astype(int) + 4, 10, 24)
    strands0 = resample_var(P, ncv)
    log("sleek strands", n0, "length cm pcts", np.round(np.percentile(Ls, [5, 50, 95]) * 100, 1), "mean CVs", ncv.mean())

    # ---- bun (group 1) + bun strays (group 2)
    Pb, _ = bun_strands(G, F_, rng, HP.N_BUN, npts=30)
    Pbs, _ = bun_strands(G, F_, rng, HP.N_BUN_STRAY, stray_frac=1.0, npts=30)
    strands1 = list(Pb)
    log("bun strands", len(strands1))

    # ---- flyaways, baby hairs, wisps (group 2)
    from hair_fly import flyaways
    strands2, fine2, grp2 = flyaways(G, F_, rng, fr, DOM, GP, GL, D, thick)
    strands2 += list(Pbs); fine2 += [False] * len(Pbs); grp2 += [2] * len(Pbs)
    log("group 2 strands", len(strands2))

    # ---- assemble, collide, widths
    allS = strands0 + strands1 + strands2
    group = np.array([0] * len(strands0) + [1] * len(strands1) + list(grp2), np.int32)
    fine = np.array([False] * (len(strands0) + len(strands1)) + list(fine2))
    counts = np.array([len(s) for s in allS], np.int32)
    pts = np.concatenate(allS)
    first = np.concatenate([[0], np.cumsum(counts)[:-1]])
    isroot = np.zeros(len(pts), bool); isroot[first] = True
    # collision with the skin (head, ears, neck): nothing but the roots below the surface
    for it in range(3):
        cp, ti, sd, nn = SKIN.closest(pts)
        idx_in_strand = np.arange(len(pts)) - np.repeat(first, counts)
        minh = np.minimum(0.0003, 0.00012 * idx_in_strand)
        bad = (sd < minh) & ~isroot
        log(f"collision pass {it}: {int(bad.sum())} points pushed out")
        if not bad.any():
            break
        pts[bad] = cp[bad] + nn[bad] * (minh[bad] + 0.0002)[:, None]
    # roots exactly on the skin surface
    cp, ti, sd, nn = SKIN.closest(pts[first])
    log("root distance to the skin (mm): max", float(np.abs(sd).max() * 1000))
    pts[first] = cp
    # hat: nothing inside the hat's solid
    inside = in_hat(fr, pts, margin=0.0005) & np.repeat(group != 3, counts)
    cp, ti, sd, nn = SKIN.closest(pts[inside]) if inside.any() else (None, None, np.zeros(0), None)
    log("points inside the hat volume:", int(inside.sum()), "max height above the scalp there (mm):", float(sd.max() * 1000) if inside.any() else 0)
    # widths (cm)
    u = (np.arange(len(pts)) - np.repeat(first, counts)) / np.repeat(np.maximum(counts - 1, 1), counts)
    tp = np.clip((u - 0.45) / 0.55, 0, 1); tp = tp * tp * (3 - 2 * tp)
    fine_p = np.repeat(fine, counts)
    wr = np.where(fine_p, HP.W_FINE_ROOT, HP.W_ROOT); wt = np.where(fine_p, HP.W_FINE_TIP, HP.W_TIP)
    # sleek and bun strands end hidden inside the bun: keep them nearly full width to the end
    hidden = np.repeat(group < 2, counts)
    width = np.where(hidden, wr + (0.0055 - wr) * tp, wr + (wt - wr) * tp).astype(np.float32)
    guide = np.zeros(len(counts), np.int32)
    for gid, ngd in ((0, HP.N_UE_GUIDES_SLEEK), (1, HP.N_UE_GUIDES_BUN), (2, HP.N_UE_GUIDES_FLY), (3, 12)):
        k = np.where(group == gid)[0]
        guide[rng.choice(k, min(ngd, len(k)), replace=False)] = 1
    np.savez_compressed(f"{TMP}/strands.npz", pts=pts.astype(np.float32), counts=counts, group=group, width_cm=width, guide=guide, fine=fine)
    seglen = np.linalg.norm(np.diff(pts, axis=0), axis=1); seglen[first[1:] - 1] = 0
    log("TOTAL strands", len(counts), "points", len(pts), "per group", np.bincount(group).tolist(), "CVs min/max", counts.min(), counts.max(),
        "max segment mm", float(seglen.max() * 1000))
    colg = np.array([[40, 40, 40], [140, 60, 20], [20, 90, 200], [200, 40, 160]], np.uint8)[np.repeat(group, counts)]
    G.debug_img("dbg_strands", [G.skin_cloud(), (pts, colg)])

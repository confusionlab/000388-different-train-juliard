"""Strand generator for straight hair (violin_left): a side-swept curtain fringe over the upper forehead, medium length over the ear tops,
a full back down to the nape with soft tapered ends, soft volume on top. Parameters: hair_params.STYLES[<player>] (azimuth tables etc.).
Input: hair/<player>/tmp/geo.npz from bl_hair_dump.py (HAIR_PLAYER=<player>; source model aligned with tmp/scan_fix.npy).

  set HAIR_PLAYER=violin_left & python hair_fringe.py [--seed 7] [--nodebug]
Output: hair/<player>/tmp/strands.npz in hair_gen.py's format (pts, counts, group, width_cm, guide, fine), cover.npy, head_frame.json,
dbg_*.jpg.  Groups: 0 = top / sides / back, 1 = fringe (strands ending over the forehead and temples), 2 = strays.
How it works
  frame   azimuth about a vertical axis through E + (0, AZ_CENTRE_Y): 0 = front, ~62..120 = the ear, 180 = the back
  roots   scalp above ROOT_Z(azimuth) where the source's nearest colour is hair (holes filled ROOT_FILL above the line), smoothed soft hairline
  comb    flow = horizontal direction away from the whorl (crown), split at the part (PART_X, his left), swept to his right in front (SWEEP),
          plus gravity growing with the length grown (G_BASE + G_LEN * s); strands leave the root at LIFT_DEG from the normal (volume)
  growth  guides step STEP metres, turned towards the flow + gravity, kept between CLEAR and the envelope = source shell * ENV_SCALE + ENV_PAD
          (times a per-guide layer); a guide stops when it drops below END_Z(azimuth) + a per-guide taper jitter (blunt-ish soft cut)
  child   interpolation of the 3 nearest guides on the same side of the part (arc-length parameter), root offset tightening towards the tip
          into clumps (stronger in the fringe), random trim, a slight wave, push-out from the skin
"""
import argparse, json, os, sys, time
import numpy as np
import scipy.sparse as sp
from scipy.spatial import cKDTree
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from hair_lib import *
import hair_params as HP

ap = argparse.ArgumentParser()
ap.add_argument("--seed", type=int, default=7)
ap.add_argument("--nodebug", action="store_true")
args = ap.parse_args()
ST = HP.STYLES[PLAYER]
rng = np.random.default_rng(args.seed)
T0 = time.time()


def log(*a):
    print(f"[{time.time() - T0:6.1f}s]", *a, flush=True)


def unit(v):
    return v / (np.linalg.norm(v, axis=-1, keepdims=True) + 1e-20)


def sstep(x, a, b):
    t = np.clip((x - a) / (b - a), 0, 1); return t * t * (3 - 2 * t)


g = np.load(f"{TMP}/geo.npz")
hv = g["head_v"]; ht = g["head_t"][g["head_mat"] == 0]
used = np.unique(ht); remap = -np.ones(len(hv), int); remap[used] = np.arange(len(used))
V = hv[used]; T = remap[ht]
occl = g["head_occl"][used]; shell = np.nan_to_num(g["head_shell"][used], nan=0.0)
EYE = (g["j_leye"] + g["j_reye"]) / 2
SKIN = Surf(V, T)
VN = SKIN.vn
Ed = np.concatenate([T[:, [0, 1]], T[:, [1, 2]], T[:, [2, 0]]]); Ed = np.concatenate([Ed, Ed[:, ::-1]])
A = sp.csr_matrix((np.ones(len(Ed)), (Ed[:, 0], Ed[:, 1])), shape=(len(V), len(V))); A.data[:] = 1
Wn = sp.diags(1 / np.maximum(np.asarray(A.sum(1)).ravel(), 1)) @ A
CEN = np.array([EYE[0], EYE[1] + 0.08, EYE[2] + 0.02])
AZC = np.array([EYE[0], EYE[1] + ST["AZ_CENTRE_Y"]])
XP = EYE[0] + ST["PART_X"]                                  # part line x
WH = np.array([EYE[0] + ST["WHORL"][0], EYE[1] + ST["WHORL"][1]])


def smooth(x, n):
    for _ in range(n):
        x = 0.5 * x + 0.5 * (Wn @ x)
    return x


def az(P):
    return np.degrees(np.arctan2(P[..., 0] - AZC[0], -(P[..., 1] - AZC[1])))


def table(tab, a):
    t = np.array(tab, float)
    return np.interp(np.abs(a), t[:, 0], t[:, 1])


def end_z(P):
    a = az(P)
    z = table(ST["END_Z"], a)
    z -= ST["END_ASYM"] * (a < 0) * np.clip(1 - np.abs(a) / 90, 0, 1)
    return EYE[2] + z


def debug_img(name, layers, views=("front", "left", "back", "right", "top"), size=0.34, res=600):
    if args.nodebug:
        return
    import cv2
    cv2.imwrite(f"{TMP}/{name}.jpg", np.hstack([splat(layers, v, CEN, size=size, res=res) for v in views]), [cv2.IMWRITE_JPEG_QUALITY, 88])


# ------------------------------------------------------------------------------------------------ root mask
hcol = g["head_col"][used]
lum = hcol @ np.array([0.3, 0.59, 0.11])
zr = EYE[2] + table(ST["ROOT_Z"], az(V))
ok = (occl < 0.003) & (V[:, 2] > zr)
dark = ok & ((lum < ST["MASK_LUM"]) | (V[:, 2] > zr + ST["ROOT_FILL"]))
seed = np.argmax(np.where(dark, V[:, 2], -1))
idx = np.where(dark)[0]
comp = sp.csgraph.connected_components(A[dark][:, dark], directed=False)[1]
hair = np.zeros(len(V), bool); hair[idx[comp == comp[np.where(idx == seed)[0][0]]]] = True
m = smooth(hair.astype(float), ST["MASK_SMOOTH"])
m = np.clip((m - 0.5) * 2.2 + 0.5, 0, 1); m[occl > 0.003] = 0
sh = smooth(shell.clip(0, 0.06), 6)
log("skin verts", len(V), "hair verts", int(hair.sum()), "shell p50/p95 cm on hair", np.percentile(sh[hair] * 100, [50, 95]).round(2))
hl0, hl1 = ST["HAIRLINE"]


def sample_roots(n):
    tri = np.where((m[T] > 0.2).any(1))[0]
    Tm = T[tri]
    P, t, bc = dense_samples(V, Tm, int(n * 3), rng)
    mm = (m[Tm[t]] * bc).sum(1)
    keep = rng.random(len(P)) < sstep(mm, hl0, hl1)
    P, tt, bc = P[keep][:n], Tm[t[keep][:n]], bc[keep][:n]
    return P, unit((VN[tt] * bc[:, :, None]).sum(1))


def tangent(vec, nrm):
    return unit(vec - (vec * nrm).sum(-1, keepdims=True) * nrm)


def flow(P, nrm):
    """combing direction on the scalp (unit tangent)."""
    q = np.zeros_like(P); q[:, 0] = P[:, 0] - WH[0]; q[:, 1] = P[:, 1] - WH[1]
    r = np.linalg.norm(q[:, :2], axis=1, keepdims=True)
    f = q / np.maximum(r, 0.02)                                 # away from the whorl, fading near it
    front0 = sstep(-(P[:, 1] - WH[1]), 0.0, 0.05)              # in front of the whorl
    lat = sstep(np.abs(P[:, 0] - EYE[0]), *ST["TEMPLE_X"]) * sstep(EYE[2] + ST["TEMPLE_ZTOP"] - P[:, 2], -0.01, 0.01)
    front = front0 * (1 - lat)                                  # temples / sideburns: not the fringe's forward combing
    f[:, 1] += front0 * lat * ST["TEMPLE_BACK"]                 # temples: back and down (over the ear top)
    f[:, 2] -= front0 * lat * ST["TEMPLE_DOWN"]
    dx = P[:, 0] - XP
    f[:, 0] += front * np.sign(dx) * ST["PART_PUSH"] * np.exp(-np.abs(dx) / ST["PART_FALLOFF"])         * (ST["PART_FRONT"] + (1 - ST["PART_FRONT"]) * sstep(P[:, 1] - EYE[1], ST["PART_Y"][0], ST["PART_Y"][1]))   # weaker at the hairline
    f[:, 1] -= front * ST["FWD"] * sstep(-(P[:, 1] - (EYE[1] + 0.07)), -0.03, 0.02)    # front: combed forward over the forehead
    f[:, 0] -= front * ST["SWEEP"] * sstep(-(P[:, 1] - (EYE[1] + 0.06)), -0.02, 0.04)    # the fringe sweeps to his right
    if ST.get("CURTAIN"):                                       # curtain: the front hair falls away from the part to both sides
        f[:, 0] += front * np.sign(dx) * ST["CURTAIN"] * np.exp(-np.abs(dx) / ST["CURTAIN_FALL"]) * sstep(-(P[:, 1] - (EYE[1] + 0.07)), -0.03, 0.02)
    f[:, 2] -= 0.25 * (1 - front)                               # sides / back: down
    return tangent(f, nrm)


def grow(P0, n0, layer, taper):
    n = len(P0); K = int(ST["MAX_LEN"] / ST["STEP"]) + 1
    top = sstep(P0[:, 2] - EYE[2], 0.03, 0.09)
    lift = np.radians(ST["LIFT_DEG"][1] + (ST["LIFT_DEG"][0] - ST["LIFT_DEG"][1]) * top)
    fr0 = sstep(-(P0[:, 1] - EYE[1]), -ST["FRONT_ZONE"][1], -ST["FRONT_ZONE"][0]) * top     # front hairline roots rise more (volume at the front)
    lift = lift + (np.radians(ST["LIFT_FRONT_DEG"]) - lift) * fr0
    d = unit(np.cos(lift)[:, None] * n0 + np.sin(lift)[:, None] * flow(P0, n0))
    p = P0.copy(); pts = np.zeros((n, K, 3)); pts[:, 0] = p
    end = np.full(n, K - 1)
    alive = np.ones(n, bool)
    down = np.array([0, 0, -1.0])
    for k in range(1, K):
        s = k * ST["STEP"]
        a = np.where(alive)[0]
        if len(a) == 0:
            break
        pa = p[a] + d[a] * ST["STEP"]
        c, t, sd, nn = SKIN.closest(pa)
        frs = sstep(-(c[:, 1] - EYE[1]), -ST["FRONT_ZONE"][1], -ST["FRONT_ZONE"][0])
        topz = sstep(c[:, 2] - EYE[2], ST["TOP_Z"][0], ST["TOP_Z"][1])
        H = SKIN.interp(sh, c, t) * (ST["ENV_SCALE"] + (ST["ENV_FRONT"] - ST["ENV_SCALE"]) * frs) + ST["ENV_PAD"] + ST["TOP_ADD"] * topz
        ez = end_z(pa)
        tuck = 1 - (1 - ST["TUCK"][0]) * (1 - sstep(pa[:, 2] - ez, 0.0, ST["TUCK"][1])) * (np.abs(az(pa)) < ST["TUCK"][2])
        latp = sstep(np.abs(pa[:, 0] - EYE[0]), *ST["TEMPLE_X"]) * sstep(EYE[2] + ST["TEMPLE_ZTOP"] - pa[:, 2], -0.01, 0.01) * (pa[:, 1] < EYE[1] + 0.07)
        if "SIDE_ENV" in ST:                                    # sides over / behind the ears lie flatter (tapered, no helmet)
            fs, a0, a1, a2, a3, zt = ST["SIDE_ENV"]; aa = np.abs(az(pa))
            sidew = sstep(aa, a0, a1) * (1 - sstep(aa, a2, a3)) * sstep(EYE[2] + zt - pa[:, 2], -0.015, 0.015)
            tuck = tuck * (1 - (1 - fs) * sidew)
        env = np.maximum(H * layer[a] * tuck * (1 - (1 - ST.get("TEMPLE_ENV", 1.0)) * latp), ST["CLEAR"] * 3)   # temples / sideburns lie flatter                # ends tuck in towards the skin above the cut line
        over = sd > env
        fl = flow(c, nn)
        kg = ST["G_BASE"] + ST["G_LEN"] * s
        dn = d[a] + ST["K_FLOW"] * fl + kg * down
        if "CURTAIN_GROW" in ST:                                # curtain: after the front roll the fringe falls outward, away from the part
            kc, s0, s1, fall = ST["CURTAIN_GROW"]; dxp = pa[:, 0] - XP
            dn[:, 0] += kc * sstep(s, s0, s1) * np.sign(dxp) * np.exp(-np.abs(dxp) / fall) * frs * (pa[:, 2] > EYE[2] - 0.01)
        dn[over] -= 0.6 * nn[over]
        floor = env * np.maximum(ST["FLOOR"][0] + (ST["FLOOR"][1] - ST["FLOOR"][0]) * frs, ST["FLOOR_TOP"] * topz)      # keep some volume: not below this height
        low = (sd < ST["CLEAR"] * 2.5) | (sd < floor)
        dn[low] += 0.6 * nn[low]
        under = sd < floor
        pa[under] += nn[under] * ((floor[under] - sd[under]) * 0.5)[:, None]
        da = unit(dn)
        pa[over] -= nn[over] * ((sd[over] - env[over]) * 0.6)[:, None]
        lo2 = sd < ST["CLEAR"]
        pa[lo2] = c[lo2] + nn[lo2] * ST["CLEAR"]
        d[a] = da; p[a] = pa; pts[a, k] = pa
        stop = (s > ST["MIN_LEN"]) & (pa[:, 2] < ez + taper[a])
        end[a[stop]] = k; alive[a[stop]] = False
    for i in np.where(end < K - 1)[0]:
        pts[i, end[i] + 1:] = pts[i, end[i]]
    return pts, end


def resample(P, k, frac=None):
    """polylines (n,K,3) -> k points evenly over arc length (up to frac of the length)."""
    seg = np.linalg.norm(np.diff(P, axis=1), axis=2)
    s = np.concatenate([np.zeros((len(P), 1)), np.cumsum(seg, 1)], 1)
    L = s[:, -1:] * (1 if frac is None else frac[:, None])
    t = np.linspace(0, 1, k)[None] * L
    out = np.zeros((len(P), k, 3))
    for i0 in range(0, len(P), 20000):
        sl = slice(i0, i0 + 20000)
        j = np.clip((t[sl, :, None] >= s[sl, None, :]).sum(-1) - 1, 0, P.shape[1] - 2)
        rr = np.arange(j.shape[0])[:, None]
        s0 = s[sl][rr, j]; s1 = s[sl][rr, j + 1]
        f = ((t[sl] - s0) / np.maximum(s1 - s0, 1e-12))[..., None]
        out[sl] = P[sl][rr, j] * (1 - f) + P[sl][rr, j + 1] * f
    return out


def push_out(P, clear):
    sh_ = P.shape; Q = P.reshape(-1, 3).copy()
    c, t, sd, n = SKIN.closest(Q)
    bad = (sd < clear) & (sd > -0.03)
    Q[bad] = c[bad] + n[bad] * clear
    return Q.reshape(sh_)


def parallel_frames(P):
    Tg = unit(np.gradient(P, axis=1))
    ref = np.where(np.abs(Tg[:, :1, 2:3]) < 0.9, np.array([0, 0, 1.0]), np.array([1.0, 0, 0]))
    Ns = [unit(np.cross(Tg[:, 0], ref[:, 0]))]
    for k in range(1, P.shape[1]):
        nk = Ns[-1] - (Ns[-1] * Tg[:, k]).sum(1, keepdims=True) * Tg[:, k]
        Ns.append(unit(nk))
    N = np.stack(Ns, 1)
    return Tg, N, np.cross(Tg, N)


if __name__ == "__main__":
    KC = ST["CV"]
    ng = ST["N_GUIDES"]
    GP, Gn = sample_roots(ng)
    ng = len(GP)
    layer = rng.uniform(*ST["LAYER"], ng) ** 0.6
    taper = rng.uniform(*ST["END_TAPER"], ng)
    G, gend = grow(GP, Gn, layer, taper)
    G = resample(G, KC)
    Glen = np.linalg.norm(np.diff(G, axis=1), axis=2).sum(1)
    log("guides", ng, "length cm p5/50/95", np.percentile(Glen * 100, [5, 50, 95]).round(1), "hit max length", int((gend == gend.max()).sum()))
    gtip = G[:, -1]
    gfr = (np.abs(az(gtip)) < 50) & (gtip[:, 2] > EYE[2] - 0.01)            # fringe guides (end over the forehead / temples)
    gside = np.sign(GP[:, 0] - XP) * (GP[:, 1] < WH[1])                     # part side in front of the whorl (0 behind)
    # children
    n = ST["N_HAIR"]
    CP, Cn = sample_roots(n)
    n = len(CP)
    tree = cKDTree(GP)
    dd, ii = tree.query(CP, k=8)
    cside = np.sign(CP[:, 0] - XP) * (CP[:, 1] < WH[1])
    w = 1.0 / (dd + 0.002) ** 2
    w[gside[ii] != cside[:, None]] *= 1e-4                                   # never across the part
    w[:, 3:] = 0
    w /= w.sum(1, keepdims=True)
    C = (G[ii] * w[:, :, None, None]).sum(1)
    u = np.linspace(0, 1, KC)[None, :, None]
    off = (CP - C[:, 0])[:, None, :]
    # clumps: cluster guides by root position; children pulled towards their clump's centre curve near the tip
    nc = ST["N_CLUMPS"]
    ci = rng.choice(ng, nc, replace=False)
    _, gcl = cKDTree(GP[ci]).query(GP)
    cfront = gfr[ii[:, 0]]
    _, own = cKDTree(GP[ci]).query(CP)
    sidec = gside[ci][own] == cside
    ct = rng.uniform(*ST["CLUMP_TIP"], n) * np.where(cfront, ST["CLUMP_FRONT"] / np.mean(ST["CLUMP_TIP"]), 1.0) * sidec
    ct = np.clip(ct, 0, 0.97)
    Cc = G[ci][own]
    C = C + off * (1 - u)                                                    # root offset fades out along the strand
    cl = (u ** np.where(cfront, ST["CLUMP_EXP_FRONT"], 1.3)[:, None, None]) * ct[:, None, None]
    # clump target: the clump guide shifted to the child's interpolated root neighbourhood (keeps the clump's own shape near the tip)
    C = C * (1 - cl) + (Cc + (C[:, :1] - Cc[:, :1]) * np.where(cfront, ST["CLUMP_KEEP_FRONT"], 0.35)[:, None, None]) * cl
    C[:, 0] = CP
    trim = rng.uniform(*ST["TRIM"], n)
    if "FRINGE_TRIM" in ST:                                                  # wispy, uneven fringe tips
        trim[cfront] = rng.uniform(*ST["FRINGE_TRIM"], int(cfront.sum()))
    # fringe locks: fringe children gather by TIP position onto a few fringe guides near the tip (pointed locks with gaps between them)
    fi = np.where(cfront)[0]; gF = np.where(gfr)[0]
    if len(fi) and len(gF) > ST["N_LOCKS"]:
        lk = rng.choice(gF, ST["N_LOCKS"], replace=False)
        if ST.get("LOCK_EVEN"):                                              # evenly spread lock tips (farthest-point sampling)
            gF = gF[G[gF, -1, 2] >= np.percentile(G[gF, -1, 2], 20)]          # not the lowest tips (FPS favours outliers)
            tp = G[gF, -1]; sel = [int(rng.integers(len(gF)))]; dmin = np.linalg.norm(tp - tp[sel[0]], axis=1)
            for _ in range(ST["N_LOCKS"] - 1):
                j = int(np.argmax(dmin)); sel.append(j); dmin = np.minimum(dmin, np.linalg.norm(tp - tp[j], axis=1))
            lk = gF[np.array(sel)]
        _, ol = cKDTree(G[lk, -1]).query(C[fi, -1])
        if ST.get("LOCK_SIDE"):                                              # a lock only gathers hair from its own side of the part
            for sgn in (-1, 1):
                ls = np.where(gside[lk] == sgn)[0]; cs = cside[fi] == sgn
                if len(ls) and cs.any():
                    ol[cs] = ls[cKDTree(G[lk[ls], -1]).query(C[fi[cs], -1])[1]]
        Lk = G[lk][ol]
        st_ = rng.uniform(*ST["LOCK_STRENGTH"], len(fi))[:, None, None] * u ** ST["LOCK_EXP"]
        C[fi] = C[fi] * (1 - st_) + (Lk + (C[fi, :1] - Lk[:, :1]) * ST.get("LOCK_KEEP", 0.08)) * st_
        C[fi, 0] = CP[fi]
        trim[fi] *= rng.uniform(*ST["LOCK_TRIM"], ST["N_LOCKS"])[ol]                  # jagged lock lengths
        if ST.get("LOCK_ROUND"):                                             # broad ribbon locks with soft rounded points: the strands
            tdir = unit(Lk[:, -1] - Lk[:, -4])                                # get shorter towards the lock's lateral edges (no needle tips)
            nrm = Lk[:, -1] - CEN; nrm[:, 2] = 0; nrm = unit(nrm)
            rel = C[fi, -1] - Lk[:, -1]
            rel = rel - (rel * tdir).sum(1, keepdims=True) * tdir; rel = rel - (rel * nrm).sum(1, keepdims=True) * nrm
            rl = np.linalg.norm(rel, axis=1); rad = np.ones(ST["N_LOCKS"])
            for j in range(ST["N_LOCKS"]):
                if (ol == j).sum() > 5:
                    rad[j] = np.percentile(rl[ol == j], 90)
            trim[fi] *= 1 - ST["LOCK_ROUND"] * np.clip(rl / np.maximum(rad[ol], 1e-4), 0, 1) ** 2
    C = resample(C, KC, trim)
    # slight wave
    Tg, N1, N2 = parallel_frames(C)
    s = np.concatenate([np.zeros((n, 1)), np.cumsum(np.linalg.norm(np.diff(C, axis=1), axis=2), 1)], 1)
    amp = rng.uniform(*ST["WAVE_A"], nc)[own]; lam = rng.uniform(*ST["WAVE_LAMBDA"], nc)[own]; ph = rng.uniform(0, 6.3, nc)[own] + rng.normal(0, 0.3, n)
    C = C + (amp[:, None] * sstep(s, 0.01, 0.05))[..., None] * np.sin(2 * np.pi * s / lam[:, None] + ph[:, None])[..., None] * N1
    C += rng.normal(0, ST["FRIZZ"], C.shape) * u
    if ST.get("CURL_OUT"):                                                   # fringe tips turn outward (curtain), more towards the temples
        dxc = C[:, -1, 0] - XP
        wo = cfront * sstep(np.abs(dxc), 0.01, 0.05) * rng.uniform(0.4, 1.2, n)
        diro = unit(np.stack([np.sign(dxc), -0.35 * np.ones(n), 0.25 * np.ones(n)], 1))
        C += (ST["CURL_OUT"] * wo)[:, None, None] * sstep(u, 0.55, 1.0) ** 1.5 * diro[:, None, :]
    C = push_out(C, ST["CLEAR"] * 0.75)
    C[:, 0] = CP
    log("children", n)
    # strays: copies of random children, looser, a bit longer, more frizz
    ns = ST["N_STRAY"]
    si = rng.choice(n, ns, replace=False)
    S = resample(C[si], KC)
    Tg, N1, N2 = parallel_frames(S)
    S = S + (rng.uniform(0.002, 0.006, ns)[:, None, None] * u ** 1.5) * (np.cos(rng.uniform(0, 6.3, (ns, 1, 1))) * N1 + np.sin(rng.uniform(0, 6.3, (ns, 1, 1))) * N2)
    S += rng.normal(0, 0.0006, S.shape) * u
    S = push_out(S, ST["CLEAR"] * 0.75); S[:, 0] = C[si, 0]
    grp_child = np.where(cfront, 1, 0)
    groups = [(C[grp_child == 0], 0), (C[grp_child == 1], 1), (S, 2)]
    pts, counts, group, width, guide = [], [], [], [], []
    for P, gid in groups:
        nn_, k, _ = P.shape
        pts.append(P.reshape(-1, 3)); counts.append(np.full(nn_, k)); group.append(np.full(nn_, gid))
        uu = np.linspace(0, 1, k)
        wv = ST["W_ROOT"] + (ST["W_TIP"] - ST["W_ROOT"]) * uu ** 1.5
        width.append(np.tile(wv, nn_))
        gf = np.zeros(nn_, np.int32); gf[rng.choice(nn_, max(8, nn_ // 50), replace=False)] = 1
        guide.append(gf)
    pts = np.concatenate(pts).astype(np.float32); counts = np.concatenate(counts).astype(np.int32)
    group = np.concatenate(group).astype(np.int32); width = np.concatenate(width).astype(np.float32); guide = np.concatenate(guide)
    fine = (group == 2).astype(np.int32)
    cover = np.zeros(len(hv), np.float32); cover[used] = np.clip((m - 0.3) / 0.4, 0, 1)
    np.save(f"{TMP}/cover.npy", cover)
    json.dump({"xc": float(EYE[0]), "eye_y": float(EYE[1]), "eye_z": float(EYE[2])}, open(f"{TMP}/head_frame.json", "w"))
    np.savez_compressed(f"{TMP}/strands.npz", pts=pts, counts=counts, group=group, width_cm=width, guide=guide, fine=fine)
    first = np.concatenate([[0], np.cumsum(counts)[:-1]])
    L = np.array([np.linalg.norm(np.diff(pts[f:f + c], axis=0), axis=1).sum() for f, c in zip(first[::50], counts[::50])])
    log("wrote", f"{TMP}/strands.npz", "strands", len(counts), "points", len(pts), {k: int((group == k).sum()) for k in (0, 1, 2)},
        "length cm p5/50/95 (1/50 sample)", np.percentile(L * 100, [5, 50, 95]).round(1))
    col = np.array([(60, 90, 140), (40, 160, 230), (30, 30, 230)], np.uint8)[np.repeat(group, counts)]
    sel = rng.random(len(pts)) < 0.35
    P, t, bc = dense_samples(V, T, 250000, np.random.default_rng(1))
    mm = (m[T[t]] * bc).sum(1)
    skin = np.stack([205 - 120 * mm, 170 - 60 * mm, 150 - 100 * mm], 1).clip(0, 255).astype(np.uint8)
    debug_img("dbg_strands", [(P - SKIN.fn[t] * 0.0005, skin), (pts[sel], col[sel])])
    debug_img("dbg_mask", [(P, skin)])

"""Strand generator for the other players' grooms: clipper-faded short sides/back + a textured (curly) top grown into the source model's
hair volume. Parameters: hair_params.STYLES[<player>]. Inputs: hair/<player>/tmp/geo.npz from bl_hair_dump.py (HAIR_PLAYER=<player>),
which carries the source model's hair shell (distance from the built face's skin to the source's outer surface along the normal) and
its colour there.

  set HAIR_PLAYER=violin_right & python hair_quiff.py [--seed 7] [--nodebug]
Output: hair/<player>/tmp/strands.npz in hair_gen.py's format (pts, counts, group, width_cm, guide, fine) + dbg_*.jpg
  group 0 = short faded sides and back, 1 = top (curly clumps), 2 = strays / frizz on the top
How it works
  mask    hair = the source's colour over the scalp is not skin (red / blue-to-red thresholds), flood-filled from the crown, smoothed
  zones   top weight from the shell thickness (the source's quiff volume), sides elsewhere; side length fades with height (the fade)
  sides   short strands leave the scalp at an angle that flattens along the strand, combed down and back, re-projected over the skin
  top     guides grow in 3D from the scalp: they leave at an angle from the normal, are combed back (and turned down behind the crown),
          and steer back inside an envelope = shell x per-strand layer; children copy a guide with their root offset (tightening to the
          tip) and the guide's helical curl (radius / wavelength per clump, small per-child jitter); strays with wider, looser curls
"""
import argparse, os, sys, time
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
hv = g["head_v"]; ht_all = g["head_t"]; ht = ht_all[g["head_mat"] == 0]
used = np.unique(ht); remap = -np.ones(len(hv), int); remap[used] = np.arange(len(used))
V = hv[used]; T = remap[ht]
occl = g["head_occl"][used]; shell = np.nan_to_num(g["head_shell"][used], nan=0.0); scol = g["head_shell_col"][used]
EYE = (g["j_leye"] + g["j_reye"]) / 2
SKIN = Surf(V, T)
VN = SKIN.vn
E = np.concatenate([T[:, [0, 1]], T[:, [1, 2]], T[:, [2, 0]]]); E = np.concatenate([E, E[:, ::-1]])
A = sp.csr_matrix((np.ones(len(E)), (E[:, 0], E[:, 1])), shape=(len(V), len(V))); A.data[:] = 1
Wn = sp.diags(1 / np.maximum(np.asarray(A.sum(1)).ravel(), 1)) @ A
CEN = np.array([EYE[0], EYE[1] + 0.08, EYE[2] + 0.02])


def smooth(x, n):
    for _ in range(n):
        x = 0.5 * x + 0.5 * (Wn @ x)
    return x


def debug_img(name, layers, views=("front", "left", "back", "right", "top"), size=0.34, res=600):
    if args.nodebug:
        return
    import cv2
    cv2.imwrite(f"{TMP}/{name}.jpg", np.hstack([splat(layers, v, CEN, size=size, res=res) for v in views]), [cv2.IMWRITE_JPEG_QUALITY, 88])


def skin_cloud(n=250000, col=(205, 170, 150)):
    P, t, bc = dense_samples(V, T, n, np.random.default_rng(1))
    return (P - SKIN.fn[t] * 0.0005, col)


# ------------------------------------------------------------------------------------------------ mask + zones
# colour of the NEAREST source surface (head_col): the shell colour would paint the forehead under the quiff's overhang as hair
hcol = g["head_col"][used]
r = hcol[:, 0]; br = hcol[:, 2] / np.maximum(r, 1e-3)
dark = (r < ST["MASK_R"]) & (br < ST["MASK_BR"]) & (occl < 0.003) & (V[:, 2] > EYE[2] - 0.12)
dark &= ~((V[:, 1] < EYE[1] + 0.045) & (V[:, 2] < EYE[2] + 0.045))           # never the face (brows, eyes, cheeks)
dark &= ~((V[:, 1] < EYE[1] + ST["EAR_Y"]) & (V[:, 2] < EYE[2] + ST["SIDEBURN_Z"]))   # in front of the ears: sideburns end at mid ear
dark |= (V[:, 1] > EYE[1] + ST["EAR_Y"] + 0.035) & (V[:, 2] > EYE[2] + ST["NAPE_Z"]) & (occl < 0.003)   # behind the ears: all hair
dark &= V[:, 2] > EYE[2] + ST["NAPE_Z"]
dark &= ~((V[:, 1] < EYE[1] + ST["FRONT_Y"]) & (V[:, 2] < EYE[2] + ST["FRONT_Z"]))     # front hairline (under the quiff's overhang)
seed = np.argmax(np.where(dark, V[:, 2], -1))
idx = np.where(dark)[0]
comp = sp.csgraph.connected_components(A[dark][:, dark], directed=False)[1]
hair = np.zeros(len(V), bool); hair[idx[comp == comp[np.where(idx == seed)[0][0]]]] = True
m = smooth(hair.astype(float), ST["MASK_SMOOTH"])
m = np.clip((m - 0.5) * 2.2 + 0.5, 0, 1); m[occl > 0.003] = 0
sh = smooth(shell, 6)
wtop = sstep(sh, *ST["TOP_SHELL"]) * sstep(V[:, 2] - EYE[2], ST["TOP_ZMIN"] - 0.015, ST["TOP_ZMIN"] + 0.01)
wtop *= sstep(V[:, 2] - EYE[2] - ST["BACK_TOP_Z"] * sstep(V[:, 1] - EYE[1], 0.10, 0.14), -0.01, 0.01)   # the back: top mass ends higher
wtop = smooth(wtop, 4) * (m > 0.2)
log("skin verts", len(V), "hair verts", int(hair.sum()), "top verts (w>0.5)", int((wtop > 0.5).sum()), "shell top p50/p95 cm",
    np.percentile(sh[wtop > 0.5] * 100, [50, 95]) if (wtop > 0.5).any() else None)

hl0, hl1 = ST["HAIRLINE"]


def sample_roots(n, weight):
    """area-weighted roots on the haired scalp with a soft hairline, weighted per vertex (0..1)."""
    tri = np.where((m[T] > 0.2).any(1))[0]
    Tm = T[tri]
    P, t, bc = dense_samples(V, Tm, int(n * 4), rng)
    mm = (m[Tm[t]] * bc).sum(1); ww = (weight[Tm[t]] * bc).sum(1)
    dens = sstep(mm, hl0, hl1) * ww
    keep = rng.random(len(P)) < dens
    P, tt, bc = P[keep][:n], Tm[t[keep][:n]], bc[keep][:n]
    nrm = unit((VN[tt] * bc[:, :, None]).sum(1))
    return P, nrm, (wtop[tt] * bc).sum(1), (sh[tt] * bc).sum(1)


def tangent(vec, nrm):
    d = vec - (vec * nrm).sum(1, keepdims=True) * nrm
    return unit(d)


def parallel_frames(P):
    """(n,k,3) polylines -> tangents, normals, binormals (parallel transport)."""
    Tg = unit(np.gradient(P, axis=1))
    ref = np.where(np.abs(Tg[:, :1, 2:3]) < 0.9, np.array([0, 0, 1.0]), np.array([1.0, 0, 0]))
    N1 = unit(np.cross(Tg[:, 0], ref[:, 0]))
    Ns = [N1]
    for k in range(1, P.shape[1]):
        n = Ns[-1] - (Ns[-1] * Tg[:, k]).sum(1, keepdims=True) * Tg[:, k]
        Ns.append(unit(n))
    N = np.stack(Ns, 1)
    return Tg, N, np.cross(Tg, N)


def push_out(P, clear=0.0006):
    """keep points at least `clear` outside the skin (points near the scalp only)."""
    sh_ = P.shape; Q = P.reshape(-1, 3)
    c, t, sd, n = SKIN.closest(Q)
    bad = (sd < clear) & (np.abs(sd) < 0.03)
    Q[bad] = c[bad] + n[bad] * clear
    return Q.reshape(sh_)


# ------------------------------------------------------------------------------------------------ sides
def build_sides():
    n = ST["N_SIDE"]
    P0, n0, wt, _ = sample_roots(n, np.clip(1 - wtop * 0.85, 0, 1))
    z = P0[:, 2] - EYE[2]
    f = sstep(z, *ST["SIDE_Z"]) ** 0.8
    L = (ST["SIDE_LEN"][0] + (ST["SIDE_LEN"][1] - ST["SIDE_LEN"][0]) * f) * rng.uniform(0.75, 1.2, len(P0))
    L = L * (1 - wt) + 0.03 * wt                                                    # under the top's edge: longer, blends in
    lift0 = np.radians(ST["SIDE_LIFT_DEG"][0]); lift1 = np.radians(ST["SIDE_LIFT_DEG"][1])
    K = ST["CV_SIDE"]
    flow = np.array(ST["SIDE_FLOW"], float)
    front = sstep(-(P0[:, 1] - (EYE[1] + 0.06)), 0, 0.03)                          # temples: combed back more than down
    fl = unit(flow[None] * (1 - front[:, None]) + np.array([0, 1.0, -0.35])[None] * front[:, None] + rng.normal(0, 0.15, (len(P0), 3)))
    pts = np.zeros((len(P0), K, 3)); pts[:, 0] = P0
    p = P0.copy(); nn = n0.copy()
    for k in range(1, K):
        u = k / (K - 1)
        a = lift0 + (lift1 - lift0) * u
        d = unit(np.cos(a)[..., None] * tangent(fl, nn) + np.sin(a)[..., None] * nn) if np.ndim(a) else unit(np.cos(a) * tangent(fl, nn) + np.sin(a) * nn)
        p = p + d * (L / (K - 1))[:, None]
        c, t, sd, nn2 = SKIN.closest(p)
        low = sd < 0.0005 * (1 + 2 * u)
        p[low] = c[low] + nn2[low] * 0.0005 * (1 + 2 * u)
        nn = nn2
        pts[:, k] = p
    pts += rng.normal(0, ST["SIDE_WAVE"], pts.shape) * np.linspace(0, 1, K)[None, :, None]
    log("sides", len(P0), "length cm p5/50/95", np.percentile(L * 100, [5, 50, 95]))
    return pts


# ------------------------------------------------------------------------------------------------ top
def flow_top(P, nrm):
    f = np.array(ST["TOP_FLOW"], float)[None].repeat(len(P), 0)
    crown_y = EYE[1] + 0.13
    f[:, 2] -= ST["TOP_BACK_DROP"] * sstep(P[:, 1], crown_y - 0.01, crown_y + 0.04)
    return tangent(f, nrm)


def grow_guides(P0, n0, L, layer, K=24):
    """3D growth from the roots: leave at an angle from the normal, combed along the flow, kept inside the source's shell envelope."""
    front = sstep(-(P0[:, 1] - (EYE[1] + 0.07)), -0.02, 0.03)                     # 1 at the front hairline
    a0 = np.radians(ST["TOP_ANGLE_DEG"][1] + (ST["TOP_ANGLE_DEG"][0] - ST["TOP_ANGLE_DEG"][1]) * front)
    up = unit(n0 * (1 - front[:, None] * ST["FRONT_UP"]) + np.array([0, 0, 1.0]) * (front[:, None] * ST["FRONT_UP"]))   # the quiff rises
    d = unit(np.cos(a0)[:, None] * up + np.sin(a0)[:, None] * flow_top(P0, n0))
    p = P0.copy(); pts = np.zeros((len(P0), K, 3)); pts[:, 0] = p
    step = L / (K - 1)
    for k in range(1, K):
        p = p + d * step[:, None]
        c, t, sd, nn = SKIN.closest(p)
        H = SKIN.interp(sh, c, t) * ST["ENV_SCALE"] + ST["ENV_PAD"]
        env = H * layer
        over = sd > env
        fl = flow_top(c, nn)
        # comb: turn towards the flow; above the envelope: turn down onto the shell, below 3 mm: turn out
        dn = d + 0.22 * fl
        dn[over] = dn[over] - (0.9 * nn[over]) - 0.2 * d[over]
        low = sd < 0.003
        dn[low] += 0.5 * nn[low]
        d = unit(dn)
        p[over] = p[over] - nn[over] * ((sd[over] - env[over]) * 0.6)[:, None]           # pull back towards the envelope
        pts[:, k] = p
    return pts


def build_top():
    n = ST["N_TOP"]
    P0, n0, wt, _ = sample_roots(n, wtop)
    ng = ST["N_GUIDES_TOP"]
    gi = rng.choice(len(P0), ng, replace=False)
    shr = SKIN.interp(sh, *SKIN.closest(P0[gi])[:2])
    Lg = np.clip(ST["TOP_LEN_K"] * shr + ST["TOP_LEN_B"], ST["TOP_LEN"][0] * 0.5, ST["TOP_LEN"][1]) * rng.uniform(0.85, 1.15, ng)
    layer = rng.uniform(*ST["LAYER"], ng) ** 0.6
    G = grow_guides(P0[gi], n0[gi], Lg, layer)
    G = push_out(G, 0.0008)
    log("top guides grown", ng)
    # children: nearest guide by root, offset tightening to the tip
    _, own = cKDTree(P0[gi]).query(P0)
    K = G.shape[1]
    u = np.linspace(0, 1, K)[None, :, None]
    off = (P0 - P0[gi][own])[:, None, :]
    tight = 1 - ST["CLUMP_TIP"] * u * rng.uniform(0.6, 1.2, (len(P0), 1, 1))
    C = G[own] + off * tight
    C[:, 0] = P0
    # length variation per child: trim by resampling a fraction of the guide
    # curls: per guide radius / wavelength / phase; children jitter
    R = rng.uniform(*ST["CURL_R"], ng)[own] * rng.uniform(1 - ST["CURL_JIT"], 1 + ST["CURL_JIT"], len(P0))
    lam = rng.uniform(*ST["CURL_LAMBDA"], ng)[own] * rng.uniform(0.92, 1.08, len(P0))
    ph = rng.uniform(0, 2 * np.pi, ng)[own] + rng.normal(0, ST["CURL_PHASE_JIT"], len(P0))
    hand = np.where(rng.random(ng) < 0.5, 1.0, -1.0)[own]
    Tg, N1, N2 = parallel_frames(C)
    s = np.concatenate([np.zeros((len(C), 1)), np.cumsum(np.linalg.norm(np.diff(C, axis=1), axis=2), 1)], 1)
    ramp = sstep(s, 0.0, ST["CURL_RAMP"])
    phi = 2 * np.pi * s / lam[:, None] * hand[:, None] + ph[:, None]
    C = C + (R[:, None] * ramp)[..., None] * (np.cos(phi)[..., None] * N1 + np.sin(phi)[..., None] * N2)
    C += rng.normal(0, ST["FRIZZ"], C.shape) * u
    C = push_out(C, 0.0006)
    log("top strands", len(C))
    # strays: looser, longer curls from random top roots
    ns = ST["N_STRAY"]
    si = rng.choice(len(P0), ns, replace=False)
    S0 = G[own[si]] + off[si] * 0.3
    S0[:, 0] = P0[si]
    Tg, N1, N2 = parallel_frames(S0)
    s2 = np.concatenate([np.zeros((ns, 1)), np.cumsum(np.linalg.norm(np.diff(S0, axis=1), axis=2), 1)], 1) * rng.uniform(1.0, 1.25, (ns, 1))
    R2 = rng.uniform(0.007, 0.013, ns)
    phi2 = 2 * np.pi * s2 / rng.uniform(0.03, 0.05, ns)[:, None] + rng.uniform(0, 6.3, ns)[:, None]
    S = S0 + (R2[:, None] * sstep(s2, 0, 0.02))[..., None] * (np.cos(phi2)[..., None] * N1 + np.sin(phi2)[..., None] * N2)
    S += unit(S0[:, -1:] - S0[:, :1]) * (s2[..., None] * 0.08)
    S = push_out(S, 0.0006)
    return C, G, S


def resample(P, k):
    seg = np.linalg.norm(np.diff(P, axis=1), axis=2)
    s = np.concatenate([np.zeros((len(P), 1)), np.cumsum(seg, 1)], 1)
    t = np.linspace(0, 1, k)[None] * s[:, -1:]
    out = np.zeros((len(P), k, 3))
    for i0 in range(0, len(P), 20000):
        sl = slice(i0, i0 + 20000)
        j = np.clip((t[sl, :, None] >= s[sl, None, :]).sum(-1) - 1, 0, P.shape[1] - 2)
        rr = np.arange(j.shape[0])[:, None]
        s0 = s[sl][rr, j]; s1 = s[sl][rr, j + 1]
        f = ((t[sl] - s0) / np.maximum(s1 - s0, 1e-12))[..., None]
        out[sl] = P[sl][rr, j] * (1 - f) + P[sl][rr, j + 1] * f
    return out


if __name__ == "__main__":
    side = build_sides()
    top, G, stray = build_top()
    top = resample(top, ST["CV_TOP"]); stray = resample(stray, ST["CV_TOP"])
    groups = [(side, 0), (top, 1), (stray, 2)]
    pts, counts, group, width, guide = [], [], [], [], []
    for P, gid in groups:
        n, k, _ = P.shape
        pts.append(P.reshape(-1, 3)); counts.append(np.full(n, k)); group.append(np.full(n, gid))
        u = np.linspace(0, 1, k)
        w = ST["W_ROOT"] + (ST["W_TIP"] - ST["W_ROOT"]) * u ** 1.5
        width.append(np.tile(w, n))
        gf = np.zeros(n, np.int32); gf[rng.choice(n, max(8, n // 50), replace=False)] = 1
        guide.append(gf)
    pts = np.concatenate(pts).astype(np.float32); counts = np.concatenate(counts).astype(np.int32)
    group = np.concatenate(group).astype(np.int32); width = np.concatenate(width).astype(np.float32); guide = np.concatenate(guide)
    fine = (group == 2).astype(np.int32)
    cover = np.zeros(len(hv), np.float32); cover[used] = np.clip((m - 0.3) / 0.4, 0, 1)
    np.save(f"{TMP}/cover.npy", cover)
    import json
    json.dump({"xc": float(EYE[0]), "eye_y": float(EYE[1]), "eye_z": float(EYE[2])}, open(f"{TMP}/head_frame.json", "w"))                                              # QA shader: scalp undercoat under the hair
    np.savez_compressed(f"{TMP}/strands.npz", pts=pts, counts=counts, group=group, width_cm=width, guide=guide, fine=fine)
    log("wrote", f"{TMP}/strands.npz", "strands", len(counts), "points", len(pts), {k: int((group == k).sum()) for k in (0, 1, 2)})
    sc = (np.concatenate([np.full((len(side) * side.shape[1], 3), (60, 90, 140)), np.full((len(top) * top.shape[1], 3), (40, 140, 220)),
                          np.full((len(stray) * stray.shape[1], 3), (30, 30, 230))])).astype(np.uint8)
    sel = rng.random(len(pts)) < 0.5
    debug_img("dbg_strands", [skin_cloud(), (pts[sel], sc[sel])])
    P, t, bc = dense_samples(V, T, 300000, np.random.default_rng(1))
    mm = (m[T[t]] * bc).sum(1); ww = (wtop[T[t]] * bc).sum(1)
    col = np.stack([200 - 150 * mm, 200 - 100 * mm + 0 * ww, 200 - 150 * mm + 55 * ww], 1).clip(0, 255).astype(np.uint8)
    debug_img("dbg_mask", [(P, col)])

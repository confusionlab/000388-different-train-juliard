"""Strand generator for the cellist's groom (sleek centre-parted hair pulled back into a low coiled bun, flyaways).

  python hair_gen.py [--stage field|guides|strands] [--seed 7] [--n 70000]
Stages cache into T:/unreal/metahuman/hair/tmp (field.npz, guides.npz); the result is tmp/strands.npz:
  pts (N,3 float32, Blender world metres), counts (per curve), group (0 sleek, 1 bun, 2 flyaways), width_cm (per point), guide (per curve)
How it works
  field   hair mask on the B head's skin from the scan-like mesh's texture; flow field = -grad u of the Poisson problem
          Laplace(u) = 1 on the haired scalp, u = 0 under the bun (every root sends its hair to the bun, flux = layer thickness),
          Neumann at the hairline and around the ears, plus a sideways term next to the centre part
  guides  ~4500 streamlines traced on the scalp from random roots to the bun
  strands children around the guides (clumps), layered above the scalp by travelled distance, tucked under the bun; the bun as a
          twisted rope along a two-turn coil; baby hairs, wisps, flyaways
"""
import argparse, json, os, sys, time
import numpy as np
import scipy.sparse as sp
import scipy.sparse.linalg as spl
from scipy.spatial import cKDTree
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from hair_lib import *
import hair_params as HP

ap = argparse.ArgumentParser()
ap.add_argument("--stage", default="all")
ap.add_argument("--seed", type=int, default=7)
ap.add_argument("--n", type=int, default=HP.N_SLEEK)
ap.add_argument("--nodebug", action="store_true")
args = ap.parse_args()
rng = np.random.default_rng(args.seed)
T0 = time.time()
def log(*a):
    print(f"[{time.time() - T0:6.1f}s]", *a, flush=True)

g = np.load(f"{TMP}/geo.npz")
FIX = np.load(f"{TMP}/scan_fix.npy")
hv = g["head_v"]; ht_all = g["head_t"]; ht = ht_all[g["head_mat"] == 0]
used = np.unique(ht); remap = -np.ones(len(hv), int); remap[used] = np.arange(len(used))
V = hv[used]; T = remap[ht]; occl = g["head_occl"][used]
EYE = (g["j_leye"] + g["j_reye"]) / 2
XC = float(EYE[0])                                    # the head's mid plane
SKIN = Surf(V, T)
CEN = np.array([XC, EYE[1] + 0.08, EYE[2]])           # debug view centre


def debug_img(name, layers, views=("front", "left", "back", "top"), size=0.34, res=800):
    if args.nodebug:
        return
    import cv2
    cv2.imwrite(f"{TMP}/{name}.jpg", np.hstack([splat(layers, v, CEN, size=size, res=res) for v in views]), [cv2.IMWRITE_JPEG_QUALITY, 88])


def skin_cloud(n=250000, col=(205, 170, 150)):
    P, t, bc = dense_samples(V, T, n, np.random.default_rng(1))
    return (P - SKIN.fn[t] * 0.0005, col)


# ------------------------------------------------------------------------------------------------ field
def stage_field():
    sv = g["scan_v"] @ FIX[:3, :3].T + FIX[:3, 3]; sc = g["scan_col"]
    tree = cKDTree(sv)
    _, i = tree.query(V, k=4)
    lum = sc[i].max(2).mean(1)
    E = np.concatenate([T[:, [0, 1]], T[:, [1, 2]], T[:, [2, 0]]]); E = np.concatenate([E, E[:, ::-1]])
    A = sp.csr_matrix((np.ones(len(E)), (E[:, 0], E[:, 1])), shape=(len(V), len(V))); A.data[:] = 1
    Wn = sp.diags(1 / np.maximum(np.asarray(A.sum(1)).ravel(), 1)) @ A
    dark = (lum < HP.MASK_LUM) & (occl < 0.003) & (V[:, 2] > HP.MASK_ZMIN)
    # flood from the top of the head through dark vertices
    seed = np.argmax(np.where(dark, V[:, 2], -1))
    comp = sp.csgraph.connected_components(A[dark][:, dark], directed=False)[1]
    idx = np.where(dark)[0]
    hair = np.zeros(len(V), bool); hair[idx[comp == comp[np.where(idx == seed)[0][0]]]] = True
    m = hair.astype(float)
    for _ in range(HP.MASK_SMOOTH):
        m = 0.5 * m + 0.5 * (Wn @ m)
    m = np.clip((m - 0.5) * 2.2 + 0.5, 0, 1)                           # re-sharpen: smooth outline, same position
    m[occl > 0.003] = 0
    # bun frame
    Bc = np.array(HP.BUN_CENTRE)
    F, ft, _, fn = SKIN.closest(Bc[None]); F = F[0]
    nb = Bc - F; nb /= np.linalg.norm(nb)
    log("bun centre", Bc, "foot", np.round(F, 4), "axis", np.round(nb, 3), "foot-centre mm", np.linalg.norm(Bc - F) * 1000)
    dF = np.linalg.norm(V - F, axis=1)
    dom = (m > 0.5) | ((dF < HP.SINK_R + 0.012) & (occl < 0.003))
    tri_in = dom[T].all(1)
    Td = T[tri_in]
    # largest connected component of the domain
    Ad = sp.csr_matrix((np.ones(len(Td) * 3), (Td.ravel(), Td[:, [1, 2, 0]].ravel())), shape=(len(V), len(V)))
    nc, lab = sp.csgraph.connected_components(Ad + Ad.T, directed=False)
    cnt = np.bincount(lab[np.unique(Td)], minlength=nc); keep = lab == cnt.argmax()
    Td = Td[keep[Td].all(1)]
    dv = np.unique(Td); log("domain verts", len(dv), "tris", len(Td), "area cm2", Surf(V, Td).area.sum() * 1e4)
    # cotan stiffness + lumped mass on the domain
    n = len(V)
    I, J, Wt = [], [], []
    mass = np.zeros(n)
    for a, b, c in ((0, 1, 2), (1, 2, 0), (2, 0, 1)):
        pa, pb, pc = V[Td[:, a]], V[Td[:, b]], V[Td[:, c]]
        u, v = pa - pc, pb - pc
        cot = (u * v).sum(1) / (np.linalg.norm(np.cross(u, v), axis=1) + 1e-12)
        cot = np.clip(cot, 0.02, 20) * 0.5
        I += [Td[:, a], Td[:, b]]; J += [Td[:, b], Td[:, a]]; Wt += [cot, cot]
    area = Surf(V, Td).area
    for k in range(3):
        np.add.at(mass, Td[:, k], area / 3)
    I, J, Wt = np.concatenate(I), np.concatenate(J), np.concatenate(Wt)
    Wm = sp.csr_matrix((Wt, (I, J)), shape=(n, n))
    K = sp.diags(np.asarray(Wm.sum(1)).ravel()) - Wm
    sink = np.zeros(n, bool); sink[dv] = dF[dv] < HP.SINK_R
    free = np.zeros(n, bool); free[dv] = True; free &= ~sink
    fi = np.where(free)[0]
    log("sink verts", int(sink.sum()), "free", len(fi))
    u = np.zeros(n)
    u[fi] = spl.spsolve(K[fi][:, fi].tocsc(), mass[fi])
    # per-vertex gradient
    pa, pb, pc = V[Td[:, 0]], V[Td[:, 1]], V[Td[:, 2]]
    nrm = np.cross(pb - pa, pc - pa); a2 = np.linalg.norm(nrm, axis=1, keepdims=True); nh = nrm / (a2 + 1e-20)
    gf = (u[Td[:, 0], None] * np.cross(nh, pc - pb) + u[Td[:, 1], None] * np.cross(nh, pa - pc) + u[Td[:, 2], None] * np.cross(nh, pb - pa)) / (a2 + 1e-20)
    gv = np.zeros((n, 3)); wsum = np.zeros(n)
    for k in range(3):
        np.add.at(gv, Td[:, k], gf * area[:, None]); np.add.at(wsum, Td[:, k], area)
    gv /= np.maximum(wsum, 1e-12)[:, None]
    # smooth the gradient a little on the domain graph
    Adn = sp.csr_matrix((np.ones(len(I)), (I, J)), shape=(n, n)); Adn.data[:] = 1
    Wdn = sp.diags(1 / np.maximum(np.asarray(Adn.sum(1)).ravel(), 1)) @ Adn
    for _ in range(2):
        gv = 0.5 * gv + 0.5 * (Wdn @ gv)
    gmag = np.linalg.norm(gv, axis=1)
    log("u max", u.max(), "|grad| pcts (m)", np.percentile(gmag[dv], [10, 50, 90, 99]))
    np.savez_compressed(f"{TMP}/field.npz", m=m, Td=Td, u=u, grad=gv, F=F, nb=nb, Bc=Bc, lum=lum, sink=sink)
    # QA albedo for the whole head mesh: scan colours, the haired scalp replaced by a scalp tone (so that thin spots show)
    _, ia = tree.query(hv, k=3)
    hcol = sc[ia].mean(1)
    face = (lum > 0.55) & (V[:, 2] > EYE[2] - 0.08) & (V[:, 2] < EYE[2] + 0.06) & (V[:, 1] < EYE[1] + 0.04)
    tone = np.median(hcol[used][face], axis=0) * np.array(HP.SCALP_TINT)
    mfull = np.zeros(len(hv)); mfull[used] = np.clip((m - 0.25) / 0.4, 0, 1)
    hcol = hcol * (1 - mfull[:, None]) + tone[None] * mfull[:, None]
    cover = np.zeros(len(hv)); cover[used] = np.clip((m - 0.45) / 0.45, 0, 1)      # 4th channel: hair cover (scalp undercoat in the QA shader)
    np.save(f"{TMP}/head_col.npy", np.concatenate([hcol, cover[:, None]], 1).astype(np.float32))
    json.dump({"xc": XC, "eye_y": float(EYE[1]), "eye_z": float(EYE[2])}, open(f"{TMP}/head_frame.json", "w"))
    log("scalp tone", np.round(tone, 3))
    P, t, bc = dense_samples(V, T, 400000, np.random.default_rng(1))
    mm = (m[T[t]] * bc).sum(1); uu = (u[T[t]] * bc).sum(1)
    col = np.stack([60 + 150 * (1 - mm), 60 + 120 * (1 - mm), 60 + 100 * (1 - mm)], 1)
    col[mm > 0.5] = np.stack([np.clip(uu / max(u.max(), 1e-9), 0, 1) * 255, 80 + 0 * uu, 255 - np.clip(uu / max(u.max(), 1e-9), 0, 1) * 255], 1)[mm > 0.5]
    band = np.abs((uu / max(u.max(), 1e-9) * 40) % 1 - 0.5) < 0.06
    col[band & (mm > 0.5)] = 255
    debug_img("dbg_field", [(P, col.astype(np.uint8))])


def load_field():
    f = np.load(f"{TMP}/field.npz")
    return {k: f[k] for k in f.files}


# ------------------------------------------------------------------------------------------------ guides
def part_x(y):
    """The centre part: x of the part line at depth y (a slight zigzag)."""
    a1, f1, a2, f2 = HP.PART_WOBBLE
    return XC + HP.PART_OFFSET + a1 * np.sin((y - EYE[1]) * f1) + a2 * np.sin((y - EYE[1]) * f2 + 1.3)


def part_weight(P):
    """1 on the part line in front of the crown, 0 away from it / behind the crown. -> weight, side (+1 her left)."""
    dx = P[:, 0] - part_x(P[:, 1])
    wy = np.clip((HP.PART_END_Y - P[:, 1]) / 0.03, 0, 1)             # fades out over 3 cm before the crown end
    wz = np.clip((P[:, 2] - (EYE[2] + 0.03)) / 0.02, 0, 1)
    return np.exp(-np.abs(dx) / HP.PART_FALLOFF) * wy * wz, np.where(dx >= 0, 1.0, -1.0)


def trace(F_, roots, step=0.004, max_steps=110):
    """Streamlines of the flow on the scalp domain from the roots to the sink. -> list of polylines (k,3), all starting at the root."""
    DOM = Surf(V, F_["Td"])
    flow = -F_["grad"]; flow /= np.linalg.norm(flow, axis=1, keepdims=True) + 1e-20
    Fp = F_["F"]
    n = len(roots)
    P = roots.copy()
    path = np.full((max_steps + 1, n, 3), np.nan); path[0] = P
    alive = np.ones(n, bool)
    prev = np.zeros((n, 3))
    for s in range(max_steps):
        ia = np.where(alive)[0]
        if len(ia) == 0:
            break
        c, t, _, nn = DOM.closest(P[ia])
        d = DOM.interp(flow, c, t)
        d /= np.linalg.norm(d, axis=1, keepdims=True) + 1e-20
        w, side = part_weight(c)
        lat = np.zeros_like(d); lat[:, 0] = side
        d = d + (HP.PART_PUSH * w)[:, None] * lat
        d -= (d * nn).sum(1, keepdims=True) * nn
        d /= np.linalg.norm(d, axis=1, keepdims=True) + 1e-20
        if s > 0:                                                    # a little inertia keeps the lines smooth
            d = 0.65 * d + 0.35 * prev[ia]; d /= np.linalg.norm(d, axis=1, keepdims=True) + 1e-20
        prev[ia] = d
        q = c + d * step
        q, _, _, _ = DOM.closest(q)
        P[ia] = q; path[s + 1, ia] = q
        alive[ia[np.linalg.norm(q - Fp, axis=1) < HP.SINK_R * 0.9]] = False
    out = []
    for i in range(n):
        p = path[:, i]; p = p[~np.isnan(p[:, 0])]
        out.append(p)
    return out, ~alive


def sample_roots(F_, n, density_pow=1.0, mask_lo=0.5):
    """Random roots on the haired scalp (area weighted, soft hairline, thinner along the part)."""
    m = F_["m"]
    tri = np.where((m[T] > 0.25).any(1))[0]
    Tm = T[tri]
    P, t, bc = dense_samples(V, Tm, int(n * 3.2), rng)
    mm = (m[Tm[t]] * bc).sum(1)
    dens = np.clip((mm - HP.HAIRLINE_LO) / (HP.HAIRLINE_HI - HP.HAIRLINE_LO), 0, 1) ** density_pow
    w, _ = part_weight(P)
    dxp = np.abs(P[:, 0] - part_x(P[:, 1]))
    dens *= (1 + HP.PART_DENSITY_BOOST * w) / (1 + HP.PART_DENSITY_BOOST)
    dens *= 1 - np.where(w > 0.3, np.exp(-(dxp / HP.PART_GAP) ** 2), 0) * 0.92
    keep = rng.random(len(P)) < dens
    P, t, bc = P[keep][:n], Tm[t[keep][:n]], bc[keep][:n]
    return P, mm[keep][:n]


def stage_guides():
    F_ = load_field()
    roots, _ = sample_roots(F_, HP.N_GUIDES)
    paths, reached = trace(F_, roots)
    L = np.array([np.linalg.norm(np.diff(p, axis=0), axis=1).sum() for p in paths])
    log("guides", len(paths), "reached the bun", int(reached.sum()), "length cm pcts", np.percentile(L, [5, 50, 95, 100]) * 100)
    ok = reached
    paths = [p for p, o in zip(paths, ok) if o]
    cnt = np.array([len(p) for p in paths]); pts = np.concatenate(paths)
    np.savez_compressed(f"{TMP}/guides.npz", pts=pts, counts=cnt)
    s = np.concatenate([np.arange(len(p)) for p in paths]) * 0.004
    col = np.stack([np.clip(s / 0.25, 0, 1) * 255, 60 + 0 * s, 255 - np.clip(s / 0.25, 0, 1) * 255], 1).astype(np.uint8)
    debug_img("dbg_guides", [skin_cloud(), (pts + 0.001 * SKIN.closest(pts)[3], col)])


if __name__ == "__main__":
    if args.stage in ("all", "field") and (args.stage == "field" or not os.path.exists(f"{TMP}/field.npz")):
        stage_field()
    if args.stage in ("all", "guides") and (args.stage == "guides" or not os.path.exists(f"{TMP}/guides.npz")):
        stage_guides()
    if args.stage in ("all", "strands"):
        from hair_strands import build
        build(sys.modules[__name__])

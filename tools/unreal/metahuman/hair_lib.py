"""Shared numpy helpers for the groom generator (hair_gen.py): mesh queries, debug splat renders. Runs in the helper venv (numpy + scipy)."""
import os
import numpy as np
from scipy.spatial import cKDTree

W = "T:/unreal/metahuman"
HAIR = f"{W}/hair"
# HAIR_PLAYER selects the player: the cellist (default) keeps hair/tmp, the others use hair/<player>/tmp (hair_quiff.py etc.)
PLAYER = os.environ.get("HAIR_PLAYER", "cellist")
PDIR = HAIR if PLAYER == "cellist" else f"{HAIR}/{PLAYER}"
TMP = f"{PDIR}/tmp"


def _closest_pt_tri(p, a, b, c):
    """Closest point on triangles (Ericson). p,a,b,c: (...,3)."""
    p = np.broadcast_to(p, a.shape)
    ab, ac, ap = b - a, c - a, p - a
    d1 = (ab * ap).sum(-1); d2 = (ac * ap).sum(-1)
    bp = p - b; d3 = (ab * bp).sum(-1); d4 = (ac * bp).sum(-1)
    cp = p - c; d5 = (ab * cp).sum(-1); d6 = (ac * cp).sum(-1)
    vc = d1 * d4 - d3 * d2; vb = d5 * d2 - d1 * d6; va = d3 * d6 - d5 * d4
    eps = 1e-30
    res = np.empty(a.shape)
    done = np.zeros(p.shape[:-1], bool)
    def put(mask, val):
        m = mask & ~done
        res[m] = val[m]; done[m] = True
    put((d1 <= 0) & (d2 <= 0), a)
    put((d3 >= 0) & (d4 <= d3), b)
    put((d6 >= 0) & (d5 <= d6), c)
    v = d1 / (d1 - d3 + eps)
    put((vc <= 0) & (d1 >= 0) & (d3 <= 0), a + v[..., None] * ab)
    w = d2 / (d2 - d6 + eps)
    put((vb <= 0) & (d2 >= 0) & (d6 <= 0), a + w[..., None] * ac)
    w = (d4 - d3) / ((d4 - d3) + (d5 - d6) + eps)
    put((va <= 0) & ((d4 - d3) >= 0) & ((d5 - d6) >= 0), b + w[..., None] * (c - b))
    den = 1.0 / (va + vb + vc + eps)
    v = vb * den; w = vc * den
    put(np.ones_like(done), a + ab * v[..., None] + ac * w[..., None])
    return res


class Surf:
    """Triangle mesh with closest-point queries (k nearest centroids, exact point-triangle distance)."""
    def __init__(self, V, T, k=14):
        self.V = np.asarray(V, np.float64); self.T = np.asarray(T)
        self.A, self.B, self.C = self.V[self.T[:, 0]], self.V[self.T[:, 1]], self.V[self.T[:, 2]]
        self.cen = (self.A + self.B + self.C) / 3
        n = np.cross(self.B - self.A, self.C - self.A)
        self.area = np.linalg.norm(n, axis=1) / 2
        self.fn = n / (np.linalg.norm(n, axis=1, keepdims=True) + 1e-30)
        self.tree = cKDTree(self.cen)
        self.k = min(k, len(self.T))
        vn = np.zeros_like(self.V)
        for j in range(3):
            np.add.at(vn, self.T[:, j], n)
        self.vn = vn / (np.linalg.norm(vn, axis=1, keepdims=True) + 1e-30)

    def closest(self, P, chunk=150000, smooth_normal=True):
        """-> closest point, triangle index, signed distance (+ outside), normal (interpolated vertex normal)."""
        P = np.asarray(P, np.float64)
        cp = np.empty_like(P); ti = np.empty(len(P), np.int64); sd = np.empty(len(P)); nn = np.empty_like(P)
        for s in range(0, len(P), chunk):
            p = P[s:s + chunk]
            _, idx = self.tree.query(p, k=self.k, workers=-1)
            if idx.ndim == 1:
                idx = idx[:, None]
            q = _closest_pt_tri(p[:, None, :], self.A[idx], self.B[idx], self.C[idx])
            d = np.linalg.norm(q - p[:, None, :], axis=-1)
            j = d.argmin(1); r = np.arange(len(p))
            c = q[r, j]; t = idx[r, j]
            cp[s:s + chunk] = c; ti[s:s + chunk] = t
            if smooth_normal:
                bc = self.bary(c, t)
                n = (self.vn[self.T[t]] * bc[:, :, None]).sum(1)
                n /= np.linalg.norm(n, axis=1, keepdims=True) + 1e-30
            else:
                n = self.fn[t]
            nn[s:s + chunk] = n
            sg = np.sign(((p - c) * self.fn[t]).sum(1)); sg[sg == 0] = 1
            sd[s:s + chunk] = d[r, j] * sg
        return cp, ti, sd, nn

    def bary(self, c, t):
        a, b, cc = self.A[t], self.B[t], self.C[t]
        v0, v1, v2 = b - a, cc - a, c - a
        d00 = (v0 * v0).sum(1); d01 = (v0 * v1).sum(1); d11 = (v1 * v1).sum(1); d20 = (v2 * v0).sum(1); d21 = (v2 * v1).sum(1)
        den = d00 * d11 - d01 * d01 + 1e-30
        v = (d11 * d20 - d01 * d21) / den; w = (d00 * d21 - d01 * d20) / den
        return np.stack([1 - v - w, v, w], 1)

    def interp(self, vals, c, t):
        """Interpolate a per-vertex quantity at surface points (c on triangle t)."""
        bc = self.bary(c, t)
        vv = vals[self.T[t]]
        return (vv * bc[:, :, None]).sum(1) if vv.ndim == 3 else (vv * bc).sum(1)


VIEWS = {  # name: (right axis, up axis, depth axis towards the camera)
    "front": (np.array([1., 0, 0]), np.array([0, 0, 1.]), np.array([0, -1., 0])),
    "back": (np.array([-1., 0, 0]), np.array([0, 0, 1.]), np.array([0, 1., 0])),
    "left": (np.array([0, -1., 0]), np.array([0, 0, 1.]), np.array([1., 0, 0])),     # camera on +X (her left side)
    "right": (np.array([0, 1., 0]), np.array([0, 0, 1.]), np.array([-1., 0, 0])),
    "top": (np.array([1., 0, 0]), np.array([0, 1., 0]), np.array([0, 0, 1.])),
}


def splat(layers, view, centre, size=0.34, res=900, bg=235):
    """Z-buffered orthographic point splat. layers: list of (points Nx3, colours Nx3 uint8 or one colour). -> BGR image."""
    R, U, D = VIEWS[view]
    P = np.concatenate([np.asarray(l[0]) for l in layers])
    Cc = np.concatenate([np.broadcast_to(np.asarray(l[1], np.uint8), (len(l[0]), 3)) for l in layers])
    q = P - centre
    x = ((q @ R) / size + 0.5) * res; y = (0.5 - (q @ U) / size) * res; z = q @ D
    ok = (x >= 0) & (x < res) & (y >= 0) & (y < res)
    x, y, z, Cc = x[ok].astype(int), y[ok].astype(int), z[ok], Cc[ok]
    o = np.argsort(z)                      # far first, near last overwrites
    im = np.full((res, res, 3), bg, np.uint8)
    im[y[o], x[o]] = Cc[o][:, ::-1]
    return im


def dense_samples(V, T, n, rng, weights=None):
    """Area-weighted random points on triangles -> points, triangle index, barycentric."""
    A, B, C = V[T[:, 0]], V[T[:, 1]], V[T[:, 2]]
    area = np.linalg.norm(np.cross(B - A, C - A), axis=1) / 2
    w = area if weights is None else area * weights
    t = rng.choice(len(T), n, p=w / w.sum())
    r1, r2 = rng.random(n), rng.random(n)
    s = np.sqrt(r1)
    bc = np.stack([1 - s, s * (1 - r2), s * r2], 1)
    P = A[t] * bc[:, :1] + B[t] * bc[:, 1:2] + C[t] * bc[:, 2:3]
    return P, t, bc

"""Shoes (black leather block-heel pumps) + sheer tights shell for the MetaHuman cellist.

    blender -b T:/unreal/metahuman/anim/cellist_retarget.blend -P bl_cloth_shoes.py -- [--fast] [--norender]

Reads the retarget scene (never saves over it), builds
  * `tights` : shell of the body's own faces below the waist (+0.3 mm), body weights / UVs kept, attr `body_vid`
  * `shoes`  : both pumps, modelled around the POSED feet of frame REF, rigidly bound to foot_/ball_ and
               stored un-posed (rest space) so that the armature modifier reproduces the modelled shape at REF
and writes shoes_tights.blend / shoes_tights.json / hidden-vertex masks / QA renders.

The shoe is fully parametric (P below). It is built in a canonical per-foot frame (mm): X lateral, Y forward
(heel -> toe), Z up, floor at Z = 0; the right foot is right-handed, the left foot is the mirror image.
Shared between both shoes: sole outline, sole/heel profile, heel block, topology, UVs.  Per foot: the upper,
which is ray-projected on a "last" = union of inflated slab-wise convex hulls of that posed foot.
"""
import bpy, bmesh, sys, os, json, math, time
import numpy as np
from mathutils import Vector
from mathutils.bvhtree import BVHTree

ARGS = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
FAST, NORENDER = "--fast" in ARGS, "--norender" in ARGS
SRC = r"T:\unreal\metahuman\anim\cellist_retarget.blend"
WORK = r"T:\unreal\metahuman\cloth\work"
OUT_BLEND = os.path.join(WORK, "shoes_tights.blend")
OUT_JSON = os.path.join(WORK, "shoes_tights.json")
OUT_HIDE = os.path.join(WORK, "shoes_hidden_body_vids.npy")
QA = os.path.join(WORK, "shoes_qa")
REF = 0                      # reference frame the shoes are modelled at
CHECK_FRAMES = [0, 425, 761, 1275]
TIGHTS_Z = 0.93              # rest-pose waist cut (m)
TIGHTS_OFF = 0.0003          # shell offset (m)
FPS = 30

P = dict(                    # ---- shoe design, mm ----
    c=3.2,                   # clearance skin -> outer leather surface (leather 1.8 + tights 0.3 + air)
    c_min=2.9,               # enforced minimum of the above
    rho=0.8,                 # topline roll radius (leather thickness = 2*rho)
    ts=4.0,                  # outsole thickness
    t_in=1.5,                # insole surface above the feather line
    welt=1.0,                # sole edge sticking out of the upper
    N=88, a=8, nb=10,        # columns around, coons arc size, heel columns per side
    fr=[0, .06, .14, .24, .34, .44, .54, .64, .74, .83, .91, .965, 1.0],   # rows feather -> topline
    seat_pitch=8.0,          # deg, pitch of the heel seat (the foot itself is pitched ~20 deg)
    heel_len=44.0,           # heel block length at the seat
    heel_sx=0.80, heel_back_in=4.0,   # taper of the block towards the floor
    heel_rows=7, toplift=4.0,
    toe_allow=20.0, x_tip=-9.0, y_wide=150.0, toe_a=2.0, toe_b=1.5,     # almond toe outline
    puff_y0=158.0, puff_a=2.6, puff_b=2.2, puff_n=2.5,                    # toe box (toe puff) profile
    top_back=36.0,           # topline height above the FOOT BOTTOM at the heel back
    top_ctrl=[(40, 36), (80, 26), (118, 20)],     # (y from heel back, topline height above the foot bottom)
    top_fore=20.0,           # side topline height above the foot bottom at the ball
    throat=0.755,            # throat (front of the opening) position as fraction of the foot length
    throat_hw=30.0, throat_drop=10.0, throat_p=2.2,   # plan shape of the throat U: y = y_th - drop*(|x|/hw)^p
    ball_blend=12.0,         # half width of the foot_/ball_ weight blend
)

t0 = time.time()
def log(*a): print("[shoes %6.1fs]" % (time.time() - t0), *a, flush=True)

# ------------------------------------------------------------------ small numeric helpers
def smax(a, b, k):
    h = np.clip(0.5 + 0.5 * (a - b) / k, 0, 1); return b + (a - b) * h + k * h * (1 - h)
def smin(a, b, k): return -smax(-a, -b, k)
def sstep(t): t = np.clip(t, 0, 1); return t * t * (3 - 2 * t)

def hull2d(Pts):
    Pts = np.unique(np.round(Pts, 3), axis=0)
    Pts = Pts[np.lexsort((Pts[:, 1], Pts[:, 0]))].tolist()
    def half(seq):
        h = []
        for p in seq:
            while len(h) >= 2 and (h[-1][0] - h[-2][0]) * (p[1] - h[-2][1]) - (h[-1][1] - h[-2][1]) * (p[0] - h[-2][0]) <= 0: h.pop()
            h.append(p)
        return h
    lo, up = half(Pts), half(Pts[::-1])
    return np.array(lo[:-1] + up[:-1])          # CCW

def inflate2d(H, d, n=32):
    a = np.linspace(0, 2 * np.pi, n, endpoint=False)
    return hull2d((H[:, None, :] + d * np.c_[np.cos(a), np.sin(a)][None]).reshape(-1, 2))

def resample_closed(Pc, step):
    Q = np.vstack([Pc, Pc[:1]]); s = np.r_[0, np.cumsum(np.linalg.norm(np.diff(Q, axis=0), axis=1))]
    n = int(round(s[-1] / step)); t = np.linspace(0, s[-1], n, endpoint=False)
    return np.c_[np.interp(t, s, Q[:, 0]), np.interp(t, s, Q[:, 1])]

def gauss_closed(Pc, sigma_pts):
    r = int(3 * sigma_pts); k = np.exp(-0.5 * (np.arange(-r, r + 1) / sigma_pts) ** 2); k /= k.sum()
    return np.c_[[np.convolve(np.r_[Pc[-r:, i], Pc[:, i], Pc[:r, i]], k, mode="valid") for i in range(Pc.shape[1])]].T

def arclen(Q): return np.r_[0, np.cumsum(np.linalg.norm(np.diff(Q, axis=0), axis=1))]

def hermite(xs, ys):
    xs, ys = np.asarray(xs, float), np.asarray(ys, float)
    m = np.empty_like(ys); m[1:-1] = (ys[2:] - ys[:-2]) / (xs[2:] - xs[:-2]); m[0] = (ys[1] - ys[0]) / (xs[1] - xs[0]); m[-1] = (ys[-1] - ys[-2]) / (xs[-1] - xs[-2])
    def f(x):
        x = np.asarray(x, float); i = np.clip(np.searchsorted(xs, x) - 1, 0, len(xs) - 2)
        h = xs[i + 1] - xs[i]; t = (x - xs[i]) / h; t2, t3 = t * t, t * t * t
        y = (2 * t3 - 3 * t2 + 1) * ys[i] + (t3 - 2 * t2 + t) * h * m[i] + (-2 * t3 + 3 * t2) * ys[i + 1] + (t3 - t2) * h * m[i + 1]
        y = np.where(x < xs[0], ys[0] + m[0] * (x - xs[0]), y); y = np.where(x > xs[-1], ys[-1] + m[-1] * (x - xs[-1]), y)
        return y
    return f

def fib_sphere(n):
    i = np.arange(n) + 0.5; ph = np.arccos(1 - 2 * i / n); th = np.pi * (1 + 5 ** 0.5) * i
    return np.c_[np.cos(th) * np.sin(ph), np.sin(th) * np.sin(ph), np.cos(ph)]
SPH = fib_sphere(80)

def hull3d(Pts):
    bm = bmesh.new()
    for p in Pts: bm.verts.new(p)
    bmesh.ops.convex_hull(bm, input=bm.verts)
    dead = [v for v in bm.verts if not v.link_faces]
    if dead: bmesh.ops.delete(bm, geom=dead, context="VERTS")
    bm.verts.index_update()
    V = np.array([v.co[:] for v in bm.verts]); F = [[v.index for v in f.verts] for f in bm.faces]
    bm.free(); return V, F

def coons(Bot, Top, Left, Right):
    a, b = len(Bot) - 1, len(Left) - 1
    u = np.linspace(0, 1, a + 1)[:, None, None]; v = np.linspace(0, 1, b + 1)[None, :, None]
    return ((1 - v) * Bot[:, None] + v * Top[:, None] + (1 - u) * Left[None] + u * Right[None]
            - ((1 - u) * (1 - v) * Bot[0] + u * (1 - v) * Bot[a] + (1 - u) * v * Top[0] + u * v * Top[a]))

# ------------------------------------------------------------------ scene access
def eval_world(obj):
    dg = bpy.context.evaluated_depsgraph_get(); m = obj.evaluated_get(dg).data
    a = np.empty(len(m.vertices) * 3, np.float32); m.vertices.foreach_get("co", a)
    M = np.array(obj.matrix_world); return a.reshape(-1, 3).astype(np.float64) @ M[:3, :3].T + M[:3, 3]

def bone_world(arm, b): return np.array(arm.matrix_world @ arm.pose.bones[b].matrix)
def bone_rest(arm, b): return np.array(arm.matrix_world @ arm.data.bones[b].matrix_local)
def xf(M, Pn): return Pn @ M[:3, :3].T + M[:3, 3]
def rot_angle(A, B):
    Ra = A[:3, :3] / np.linalg.norm(A[:3, :3], axis=0); Rb = B[:3, :3] / np.linalg.norm(B[:3, :3], axis=0)
    return math.degrees(math.acos(max(-1, min(1, (np.trace(Ra @ Rb.T) - 1) / 2))))

class Frame:
    """canonical shoe frame <-> world.  canonical mm: X lateral, Y forward, Z up."""
    def __init__(s, side, psi, x0, y0):
        s.side, s.psi, s.x0, s.y0 = side, psi, x0, y0
        s.f = np.array([math.sin(psi), -math.cos(psi)]); s.l = np.array([-math.cos(psi), -math.sin(psi)])
        s.sg = -1.0 if side == "l" else 1.0
    def to_c(s, W):
        return np.c_[(s.sg * (W[:, :2] @ s.l) - s.x0), (W[:, :2] @ s.f - s.y0), W[:, 2]] * 1000.0
    def to_w(s, C):
        C = C / 1000.0; X = s.sg * (C[:, 0] + s.x0); Y = C[:, 1] + s.y0
        return np.c_[X[:, None] * s.l[None] + Y[:, None] * s.f[None], C[:, 2]]

def foot_frame(side, Wv):
    """Wv: world verts (m) of one posed foot. yaw = direction of minimal plan width."""
    low = Wv[Wv[:, 2] < 0.09]; best = None
    for psi in np.radians(np.arange(-70, 70, 0.25)):
        l = np.array([-math.cos(psi), -math.sin(psi)]); wd = np.ptp(low[:, :2] @ l)
        if best is None or wd < best[0]: best = (wd, psi)
    fr = Frame(side, best[1], 0.0, 0.0); C = fr.to_c(Wv)
    y0 = C[:, 1].min(); hb = C[(C[:, 1] < y0 + 40) & (C[:, 2] < 100)]
    fr.x0 = (hb[:, 0].min() + hb[:, 0].max()) / 2000.0; fr.y0 = y0 / 1000.0
    return fr

def dense_points(V, T, n=4):
    B = np.array([(i / n, j / n, 1 - (i + j) / n) for i in range(n + 1) for j in range(n + 1 - i)])
    return np.einsum("kb,tbd->tkd", B, V[T]).reshape(-1, 3)

# ------------------------------------------------------------------ shared design (both feet)
def make_design(feet):
    D = {}; c = P["c"]
    foot_len = max(f["pts"][f["pts"][:, 2] < 90][:, 1].max() for f in feet.values())
    ys = np.arange(0, foot_len + 0.1, 2.0)
    lines, zbs = [], []
    for f in feet.values():
        pts = f["pts"]; zb = np.full(len(ys), np.nan)
        b = np.clip(np.round(pts[:, 1] / 2.0).astype(int), 0, len(ys) - 1)
        for i in range(len(ys)):
            m = b == i
            if m.any(): zb[i] = pts[m, 2].min()
        ok = ~np.isnan(zb); zb = np.interp(ys, ys[ok], zb[ok]); zbs.append(zb)
        m = (ys > 35) & (ys < 120); k = np.polyfit(ys[m], zb[m], 1); lines.append(k); f["line"] = k; f["zb"] = zb
    zb_min = np.minimum(*zbs)
    line = lambda y: np.minimum(np.polyval(lines[0], y), np.polyval(lines[1], y))
    # ---- sole outline (plan): hull of the low foot points of both feet + almond toe
    low = []
    for f in feet.values():
        pts = f["pts"]; lvl = 5 + 60 * sstep((pts[:, 1] - 105) / 45)
        low.append(pts[pts[:, 2] < np.polyval(f["line"], pts[:, 1]).clip(min=f["zb"].min()) + lvl][:, :2])
    H1 = inflate2d(hull2d(np.vstack(low)), c)
    def halves(O):
        i0 = O[:, 1].argmin(); O = np.roll(O, -i0, axis=0); it = O[:, 1].argmax()
        return O, it
    H1d, it = halves(resample_closed(H1, 0.5))
    yw = P["y_wide"]; XL = np.interp(yw, H1d[:it + 1, 1], H1d[:it + 1, 0]); XM = np.interp(yw, H1d[it:, 1][::-1], H1d[it:, 0][::-1])
    y_tip = foot_len + P["toe_allow"]; t = np.linspace(0, 1, 80); sh = (1 - t ** P["toe_a"]) ** (1 / P["toe_b"])
    alm = np.vstack([np.c_[P["x_tip"] + (XL - P["x_tip"]) * sh, yw + t * (y_tip - yw)], np.c_[P["x_tip"] + (XM - P["x_tip"]) * sh, yw + t * (y_tip - yw)]])
    O = resample_closed(hull2d(np.vstack([H1, alm])), 0.5); O = gauss_closed(O, 6.0)
    O, it = halves(resample_closed(O, 0.5))
    tg = np.roll(O, -1, axis=0) - np.roll(O, 1, axis=0); tg /= np.linalg.norm(tg, axis=1)[:, None]; On = np.c_[tg[:, 1], -tg[:, 0]]
    D.update(O=O, On=On, it=it, y_hb=O[0, 1], y_tip=O[it, 1], foot_len=foot_len)
    lat, med = O[:it + 1], O[it:][::-1]
    D["xl"] = lambda y: np.interp(y, lat[:, 1], lat[:, 0]); D["xm"] = lambda y: np.interp(y, med[:, 1], med[:, 0])
    D["xc"] = lambda y: 0.5 * (D["xl"](y) + D["xm"](y))
    y_hb = D["y_hb"]; y_br = y_hb + P["heel_len"]; D["y_br"] = y_br
    # ---- feather-line / sole-top profile z_f(y)
    yt = np.arange(y_hb - 20, D["y_tip"] + 20, 0.25); dz = 0.0
    need = P["t_in"] + 1.1
    for _ in range(8):
        a = smax(np.full_like(yt, P["ts"]), line(yt) - dz, 10.0)
        zbr = np.interp(y_br, yt, a); seat = zbr + math.tan(math.radians(P["seat_pitch"])) * (y_br - yt)
        zf = np.where(yt < y_br + 25, smin(a, seat, 2.5), a)
        m = (yt > 2) & (yt < foot_len - 2); viol = (zf[m] + need - np.interp(yt[m], ys, zb_min)).max()
        if viol <= 1e-3: break
        dz += viol
    D["zf"] = lambda y: np.interp(y, yt, zf); D["dz"] = dz
    D["y_th"] = P["throat"] * foot_len
    # ---- columns around the outline: 0 = heel back, N/2 = toe tip, lateral side first
    N, nb = P["N"], P["nb"]; s = arclen(O[:it + 1]); sb = np.interp(y_br, O[:it + 1, 1], s)
    tl = np.r_[np.linspace(0, sb, nb + 1)[:-1], np.linspace(sb, s[-1], N // 2 - nb + 1)]
    Om = np.vstack([O[it:], O[:1]]); s2 = arclen(Om); sb2 = np.interp(y_br, Om[::-1, 1], s2[::-1])
    tm = np.r_[np.linspace(0, sb2, N // 2 - nb + 1)[:-1], np.linspace(sb2, s2[-1], nb + 1)][1:-1]
    def at(Q, sq, tq): return np.c_[np.interp(tq, sq, Q[:, 0]), np.interp(tq, sq, Q[:, 1])]
    cols = np.vstack([at(O[:it + 1], s, tl), at(Om, s2, tm)]); assert len(cols) == N, len(cols)
    tg = np.roll(cols, -1, axis=0) - np.roll(cols, 1, axis=0); tg /= np.linalg.norm(tg, axis=1)[:, None]
    D["cols"] = cols; D["coln"] = np.c_[tg[:, 1], -tg[:, 0]]
    # spine (inside the foot), used as ray origin
    sy = np.array([y_hb + 28, 70, 110, 150, D["y_tip"] - 45]); sz = D["zf"](sy) + np.array([30, 24, 22, 18, 15])
    D["spine"] = np.c_[D["xc"](sy), sy, sz]
    return D

def spine_near(D, m):
    S = D["spine"]; best = None
    for i in range(len(S) - 1):
        a, b = S[i], S[i + 1]; t = np.clip(np.dot(m - a, b - a) / np.dot(b - a, b - a), 0, 1); q = a + t * (b - a); d = np.linalg.norm(m - q)
        if best is None or d < best[0]: best = (d, q)
    return best[1]

# ------------------------------------------------------------------ mesh builder
class MB:
    def __init__(s): s.v = []; s.f = []; s.mat = []; s.isl = []; s.part = []; s.sharp = set()
    def add(s, Pn):
        i0 = len(s.v); Pn = np.asarray(Pn, float).reshape(-1, 3); s.v.extend(Pn.tolist()); return np.arange(i0, i0 + len(Pn))
    def V(s): return np.array(s.v)
    def grid(s, idx, closed, out, mat, isl, part):
        """idx (C,R) vertex ids. out: outward vector for the first face. mat/isl: value or f(c,r)."""
        C, R = idx.shape; V = s.V(); q = [idx[0, 0], idx[1, 0], idx[1, 1], idx[0, 1]]
        n = np.cross(V[q[1]] - V[q[0]], V[q[3]] - V[q[0]]) + np.cross(V[q[2]] - V[q[1]], V[q[3]] - V[q[2]])
        flip = np.dot(n, out) < 0
        for c in range(C if closed else C - 1):
            c2 = (c + 1) % C
            for r in range(R - 1):
                f = (idx[c, r], idx[c2, r], idx[c2, r + 1], idx[c, r + 1])
                s.f.append(tuple(int(i) for i in (f[::-1] if flip else f)))
                s.mat.append(mat(c, r) if callable(mat) else mat); s.isl.append(isl(c, r) if callable(isl) else isl); s.part.append(part(c, r) if callable(part) else part)
    def patch(s, bot, top, left, right, zfun, out, mat, isl, part):
        """coons patch between 4 boundary index arrays (bot/top: a+1, left/right: b+1)."""
        V = s.V(); Pc = coons(V[bot], V[top], V[left], V[right]); a, b = len(bot) - 1, len(left) - 1
        if zfun is not None: Pc[..., 2] = zfun(Pc[..., 0], Pc[..., 1])
        idx = np.zeros((a + 1, b + 1), int); idx[:, 0] = bot; idx[:, b] = top; idx[0, :] = left; idx[a, :] = right
        idx[1:a, 1:b] = s.add(Pc[1:a, 1:b]).reshape(a - 1, b - 1)
        s.grid(idx, False, out, mat, isl, part); return idx
    def sharp_ring(s, ids, closed=True):
        for i in range(len(ids) if closed else len(ids) - 1): s.sharp.add(frozenset((int(ids[i]), int(ids[(i + 1) % len(ids)]))))

ISL = dict(vamp=0, quarter_lat=1, quarter_med=2, lining_vamp=3, lining_lat=4, lining_med=5, insole=6, sole=7, heel_cover=8, heel_breast=9, toplift=10, heel_top=11)

# ------------------------------------------------------------------ one shoe (canonical mm)
def build_shoe(foot, D):
    c, rho, N, nb, a = P["c"], P["rho"], P["N"], P["nb"], P["a"]
    pts = foot["pts"]; zf, xc, O, On, it = D["zf"], D["xc"], D["O"], D["On"], D["it"]
    y_hb, y_br, y_tip, y_th = D["y_hb"], D["y_br"], D["y_tip"], D["y_th"]
    # ---- topline cut surface  z = Ztop(y)
    zb_fore = float(foot["zb"][np.arange(len(foot["zb"])) * 2.0 > 140].min())
    zfb = lambda y: smax(np.polyval(foot["line"], np.asarray(y, float)), np.full(np.shape(y), zb_fore), 10.0)      # smooth foot-bottom line
    cy = [y_hb - 10, y_hb] + [y_hb + y for y, _ in P["top_ctrl"]] + [y_th, y_th + 30]
    cz = [float(zfb(y_hb)) + P["top_back"] + 2, float(zfb(y_hb)) + P["top_back"]] + [float(zfb(y_hb + y)) + h for y, h in P["top_ctrl"]] + [float(zfb(y_th)) + P["top_fore"], float(zfb(y_th + 30)) + P["top_fore"]]
    Zside = hermite(cy, cz); xct = float(xc(y_th)); kap = P["throat_drop"] / P["throat_hw"] ** P["throat_p"]
    def gfun(Pn):          # > 0 : shoe opening,  < 0 : leather
        Pn = np.asarray(Pn, float).reshape(-1, 3)
        return smin(Pn[:, 2] - Zside(Pn[:, 1]), y_th - kap * np.abs(Pn[:, 0] - xct) ** P["throat_p"] - Pn[:, 1], 10.0)
    foot["g"] = gfun; foot["Zside"] = Zside
    # ---- last = union of inflated slab hulls (foot below the cap + feather line + toe puff)
    Oin = O - c * On; des = [np.c_[Oin, zf(Oin[:, 1]) + c]]
    toe_top = pts[pts[:, 1] > P["puff_y0"] + 8][:, 2].max() + 0.3; zb0 = P["ts"] + c; yp1 = Oin[:, 1].max()
    lat, med = Oin[:it + 1], Oin[it:][::-1]
    for y in np.arange(P["puff_y0"], yp1, 1.0):
        t = (y - P["puff_y0"]) / (yp1 - P["puff_y0"]); h = (toe_top - zb0) * (1 - t ** P["puff_a"]) ** (1 / P["puff_b"])
        xa, xb = np.interp(y, med[:, 1], med[:, 0]), np.interp(y, lat[:, 1], lat[:, 0]); th = np.linspace(0, np.pi, 17); e = 2 / P["puff_n"]
        des.append(np.c_[(xa + xb) / 2 + (xb - xa) / 2 * np.sign(np.cos(th)) * np.abs(np.cos(th)) ** e, np.full(17, y), zb0 + h * np.sin(th) ** e])
    des = np.vstack(des); body = pts[pts[:, 2] <= Zside(pts[:, 1]) + 15 + 70 * sstep((pts[:, 1] - (y_th - 60)) / 30)]; allp = np.vstack([body, des])
    LV, LF = [], []; n0 = 0
    for ya in np.arange(allp[:, 1].min() - 1, allp[:, 1].max() + 1, 5.5):
        sl = allp[(allp[:, 1] >= ya - 8.0) & (allp[:, 1] < ya + 14.0)]
        if len(sl) < 8: continue
        hv, _ = hull3d(sl); hv, hf = hull3d((hv[:, None, :] + c * SPH[None]).reshape(-1, 3))
        LV.append(hv); LF += [[i + n0 for i in f] for f in hf]; n0 += len(hv)
    # the vamp is leather in tension: one hull for the whole forepart (bridges toe box -> throat without a valley)
    hv, _ = hull3d(allp[allp[:, 1] >= y_th - 12]); hv, hf = hull3d((hv[:, None, :] + c * SPH[None]).reshape(-1, 3))
    LV.append(hv); LF += [[i + n0 for i in f] for f in hf]; n0 += len(hv)
    LV = np.vstack(LV); last = BVHTree.FromPolygons(LV.tolist(), LF); foot["last"] = (LV, LF)
    fbvh = BVHTree.FromPolygons(foot["V"].tolist(), foot["T"].tolist())
    def project(mp):
        q = spine_near(D, mp); d = mp - q; d /= np.linalg.norm(d)
        hit = last.ray_cast(Vector(q + d * 400), Vector(-d), 400)
        return np.array(hit[0]) if hit[0] is not None else None
    # ---- upper: columns from the feather line to the topline
    cols, coln = D["cols"], D["coln"]; fr = np.array(P["fr"]); nh = len(fr) - 1
    y_fan, y_hc = y_th - 45, y_hb + 30; U = np.zeros((N, nh + 1, 3))
    # fan columns of the vamp: spread them evenly along the throat (by arc length from the toe tip)
    dcol = np.linalg.norm(np.diff(np.vstack([cols, cols[:1]]), axis=0), axis=1); ufan = np.zeros(N)
    kl = int(np.argmin(np.abs(cols[:N // 2, 1] - y_th))); km = N // 2 + int(np.argmin(np.abs(cols[N // 2:, 1] - y_th)))
    sl_ = np.cumsum(dcol[kl:N // 2][::-1])[::-1]; ufan[kl:N // 2] = sl_ / sl_[0]; sm_ = np.cumsum(dcol[N // 2:km]); ufan[N // 2 + 1:km + 1] = -sm_ / sm_[-1]
    w_th = 0.42 * float(D["xl"](y_th) - D["xm"](y_th))
    for k in range(N):
        F0 = np.array([cols[k, 0], cols[k, 1], zf(cols[k, 1]) + 1.2])
        Ay = float(smin(smax(np.array(F0[1]), np.array(y_hc), 12.0), np.array(y_fan), 30.0)); A = np.array([xc(Ay) + 0.5 * (F0[0] - xc(F0[1])), Ay, 230.0])
        if kl <= k <= km:
            tg_ = np.array([xct + ufan[k] * w_th, y_th - kap * abs(ufan[k] * w_th) ** P["throat_p"]]); wf = float(sstep((F0[1] - (y_th - 5)) / 25))
            A[:2] = (1 - wf) * A[:2] + wf * (F0[:2] + 1.5 * (tg_ - F0[:2]))
        path = []
        for t in np.linspace(0, 1, 140) ** 1.3:
            h = project(F0 + t * (A - F0))
            if h is None: continue
            g = gfun(h)[0]
            if path and g >= 0:
                g0 = gfun(path[-1])[0]; w = g0 / (g0 - g); path.append(path[-1] + w * (h - path[-1])); break
            path.append(h)
        path = np.array(path); s = arclen(path)
        U[k] = np.c_[[np.interp(fr * s[-1], s, path[:, i]) for i in range(3)]].T
    # fairing (Taubin, no shrink) + clearance against the real foot
    def lap(X):
        L = 0.5 * (np.roll(X, 1, axis=0) + np.roll(X, -1, axis=0)) - X
        L[:, 1:-1] = 0.5 * L[:, 1:-1] + 0.5 * (0.5 * (X[:, :-2] + X[:, 2:]) - X[:, 1:-1]); return L
    for _ in range(10): U += 0.5 * lap(U); U -= 0.53 * lap(U)
    def enforce(X, dmin):
        npush = 0; worst = 1e9
        for i in np.ndindex(X.shape[:-1]):
            loc, _, _, d = fbvh.find_nearest(Vector(X[i]))
            worst = min(worst, d)
            dm = dmin[i] if isinstance(dmin, np.ndarray) else dmin
            if d < dm and d > 1e-6: X[i] = np.array(loc) + (X[i] - np.array(loc)) / d * dm; npush += 1
        return npush, worst
    def normals(X):
        ds = np.roll(X, -1, axis=0) - np.roll(X, 1, axis=0); dh = np.gradient(X, axis=1); n = np.cross(ds, dh); n /= np.linalg.norm(n, axis=2)[..., None]
        return n, dh / np.linalg.norm(dh, axis=2)[..., None]
    # tights surface of this foot (skin + 0.3 mm) for the lining test
    fV, fT = foot["V"], foot["T"]; fn = np.zeros_like(fV); tn = np.cross(fV[fT[:, 1]] - fV[fT[:, 0]], fV[fT[:, 2]] - fV[fT[:, 0]])
    for i in range(3): np.add.at(fn, fT[:, i], tn)
    fn /= np.linalg.norm(fn, axis=1)[:, None].clip(1e-9); sgn = 1.0 if np.dot(fn[fV[:, 2].argmin()], [0, 0, -1]) > 0 else -1.0
    tb = BVHTree.FromPolygons((fV + sgn * 0.3 * fn).tolist(), fT.tolist())
    lin_rows = list(range(nh - 1, 1, -1)); Creq = np.full((N, nh + 1), P["c_min"]); orow = [nh, nh, nh] + lin_rows; Loff = np.full((N, nh + 1), 2 * rho)
    U_s = U.copy()
    for it_ in range(20):
        X = U_s.copy(); enforce(X, Creq); dd = X - U_s
        for _ in range(4): dd = dd + 0.5 * lap(dd)
        U = U_s + 1.5 * dd; foot["push"] = enforce(U, Creq); Un, Uh = normals(U)
        if np.dot(Un[N // 4, nh // 2], U[N // 4, nh // 2] - spine_near(D, U[N // 4, nh // 2])) < 0: Un = -Un
        T, Tn, Tu = U[:, nh], Un[:, nh], Uh[:, nh]; C0 = T - rho * Tn
        rim = [C0 + rho * (math.cos(th) * Tn + math.sin(th) * Tu) for th in np.radians([60, 120, 180])]
        Lg = np.stack([U[:, r] - Loff[:, r, None] * Un[:, r] for r in lin_rows], axis=1); foot["push_lin"] = enforce(Lg, Creq[:, lin_rows] - Loff[:, lin_rows])
        G = np.concatenate([np.stack(rim, axis=1), Lg], axis=1); gi_ = np.arange(G.shape[0] * G.shape[1]).reshape(G.shape[:2])
        gf = [(k, r) for k in range(N) for r in range(G.shape[1] - 1)]
        hits = sorted(set(j for j, _ in BVHTree.FromPolygons(G.reshape(-1, 3).tolist(), [[gi_[k, r], gi_[(k + 1) % N, r], gi_[(k + 1) % N, r + 1], gi_[k, r + 1]] for k, r in gf]).overlap(tb)))
        foot["c_req"] = (float(Creq.max()), float(Loff.min())); foot["lin_hits"] = len(hits)
        if not hits: break
        for j in hits:
            k, r = gf[j]
            for kk in (k - 1, k, k + 1, k + 2):
                for rr in (r, r + 1):
                    if rr >= 3 and Loff[kk % N, orow[rr]] > 0.45: Loff[kk % N, orow[rr]] -= 0.2      # thin the (invisible) lining first
                    else: Creq[kk % N, orow[rr]] += 0.15
    lin = [Lg[:, i] for i in range(Lg.shape[1])]
    tuck = np.c_[cols - 1.5 * coln, zf(cols[:, 1]) - 1.5]
    ins_xy = cols - (2 * rho + 0.8) * coln; ins = np.c_[ins_xy, zf(ins_xy[:, 1]) + P["t_in"]]
    S = np.stack([tuck] + [U[:, r] for r in range(nh + 1)] + rim + lin + [ins], axis=1); R = S.shape[1]
    mb = MB(); sidx = mb.add(S).reshape(N, R)
    r_rim2 = 1 + nh + 2                       # row index of the roll top (seam outer/lining)
    ks = int(np.argmin(np.abs(cols[:N // 2, 1] - (y_hb + 112))))
    def seg(cc): return 1 if cc < ks else (2 if cc >= N - ks else 0)
    mb.grid(sidx, True, np.array([0, -1.0, 0]), 0, lambda cc, r: (ISL["vamp"], ISL["quarter_lat"], ISL["quarter_med"])[seg(cc)] if r < r_rim2 else (ISL["lining_vamp"], ISL["lining_lat"], ISL["lining_med"])[seg(cc)],
            lambda cc, r: "outer" if r < r_rim2 else "lining")
    # ---- insole
    ir = sidx[:, R - 1]; h2 = a // 2; ci = lambda k: ir[k % N]
    zin = lambda x, y: zf(y) + P["t_in"]
    mb.patch(np.array([ci(k) for k in range(-h2, h2 + 1)]), np.array([ci(k) for k in range(N // 2 + h2, N // 2 - h2 - 1, -1)]),
             np.array([ci(k) for k in range(N - h2, N // 2 + h2 - 1, -1)]), np.array([ci(k) for k in range(h2, N // 2 - h2 + 1)]), zin, np.array([0, 0, 1.0]), 0, ISL["insole"], "insole")
    # ---- outsole: columns nb-1 .. N-(nb-1) (starts inside the heel block)
    sc_ = list(range(nb - 1, N - nb + 2)); wl = np.full(len(sc_), P["welt"]); wl[0] = wl[-1] = -2.0; wl[1] = wl[-2] = 0.2
    cxy = cols[sc_]; cn = coln[sc_]; zc_ = zf(cxy[:, 1])
    s0 = np.c_[cxy - 4.5 * cn, zc_]; s1 = np.c_[cxy + wl[:, None] * cn, zc_]; s2 = np.c_[cxy + (wl[:, None] - 0.3) * cn, zc_ - P["ts"]]
    so = mb.add(np.stack([s0, s1, s2], axis=1)).reshape(len(sc_), 3)
    mb.grid(so, False, np.array([0, 0, 1.0]), 1, ISL["sole"], "sole")
    mb.sharp_ring(so[1:-1, 1], False); mb.sharp_ring(so[1:-1, 2], False)
    b_ = so[:, 2]; nS = len(sc_); mid = nS // 2; a2 = P["a"]; Vv = mb.V()
    br = mb.add(Vv[b_[-1]] + (Vv[b_[0]] - Vv[b_[-1]]) * np.linspace(0, 1, a2 + 1)[1:-1, None])
    bot = np.r_[b_[-1], br, b_[0]]; top = b_[mid + a2 // 2: mid - a2 // 2 - 1: -1] if mid - a2 // 2 - 1 >= 0 else None
    mb.patch(bot, top, b_[nS - 1: mid + a2 // 2 - 1: -1], b_[0: mid - a2 // 2 + 1], lambda x, y: zf(y) - P["ts"], np.array([0, 0, -1.0]), 1, ISL["sole"], "sole")
    # ---- heel block
    hc = list(range(N - nb, N)) + list(range(0, nb + 1)); M0 = len(hc)                     # medial breast .. heel back .. lateral breast
    topxy = cols[hc]; pb0, pb1 = topxy[-1], topxy[0]
    brx = pb0 + (pb1 - pb0) * np.linspace(0, 1, a2 + 1)[1:-1, None]; ring = np.vstack([topxy, brx]); ring[M0:, 1] += 0.6; ring[[0, M0 - 1], 1] += 0.6
    Mr = len(ring); xh = 0.5 * (pb0[0] + pb1[0]); ybr = ring[M0:, 1].mean()
    botxy = np.c_[xh + (ring[:, 0] - xh) * P["heel_sx"], ybr - (ybr - ring[:, 1]) * (P["heel_len"] - P["heel_back_in"]) / P["heel_len"]]
    ztop_r = zf(ring[:, 1]); nr = P["heel_rows"]; rows = []
    for j in range(nr + 1):
        z = ztop_r + (P["toplift"] - ztop_r) * j / nr; v = (ztop_r - z) / ztop_r; rows.append(np.c_[ring + (botxy - ring) * v[:, None], z])
    rows.append(np.c_[botxy, np.zeros(Mr)]); hb_ = mb.add(np.stack(rows, axis=1)).reshape(Mr, nr + 2)
    mb.grid(hb_, True, np.array([0, -1.0, 0]) if False else (np.r_[ring[0] - np.array([xh, ybr - 20]), 0]), lambda cc, r: 0 if r < nr else 1,
            lambda cc, r: ISL["heel_cover"] if cc < M0 - 1 else ISL["heel_breast"], "heel")
    mb.sharp_ring(hb_[:, nr]); mb.sharp_ring(hb_[:, nr + 1]); mb.sharp_ring(hb_[0, :], False); mb.sharp_ring(hb_[M0 - 1, :], False)
    def cap(row, out, mat, isl):
        r_ = hb_[:, row]; hbk = nb                                             # ring index of the heel back
        mb.patch(r_[hbk - 4: hbk + 5], np.r_[r_[0], r_[Mr - 1: M0 - 2: -1]], r_[hbk - 4:: -1], r_[hbk + 4: M0], None, out, mat, isl, "heel")
    cap(nr + 1, np.array([0, 0, -1.0]), 1, ISL["toplift"]); cap(0, np.array([0, 0, 1.0]), 0, ISL["heel_top"])
    foot["mb"] = mb; foot["U"] = U; foot["nh"] = nh
    if "--debug" in ARGS: np.save(os.path.join(QA, "tmp", "U_%s.npy" % foot["frame"].side), U); np.save(os.path.join(QA, "tmp", "Creq_%s.npy" % foot["frame"].side), Creq)
    foot["heel"] = dict(back=float(ztop_r[nb]), breast=float(ztop_r[M0:].mean()), top_len=float(np.ptp(ring[:, 1])), top_w=float(np.ptp(ring[:, 0])), bot_len=float(np.ptp(botxy[:, 1])), bot_w=float(np.ptp(botxy[:, 0])))
    # closed solid for inside tests: outer rows 0..nh + cap in the cut surface + bottom in the feather surface
    sv = [U.reshape(-1, 3)]; sf = []; gi = np.arange(N * (nh + 1)).reshape(N, nh + 1)
    for k in range(N):
        for r in range(nh): sf.append([gi[k, r], gi[(k + 1) % N, r], gi[(k + 1) % N, r + 1], gi[k, r + 1]])
    def lid(ringp, ringi, zfun, n0):
        cen = ringp[:, :2].mean(0); prev = ringi; K = 10
        for j in range(1, K + 1):
            lam = 1 - j / K; xy = cen + lam * (ringp[:, :2] - cen); z = zfun(xy[:, 1]) * (1 - lam ** 4) + ringp[:, 2] * lam ** 4
            cur = np.arange(n0, n0 + N); n0 += N; sv.append(np.c_[xy, z])
            for k in range(N): sf.append([prev[k], prev[(k + 1) % N], cur[(k + 1) % N], cur[k]])
            prev = cur
        return n0
    n1 = lid(U[:, nh], gi[:, nh], Zside, N * (nh + 1)); lid(U[:, 0], gi[:, 0], lambda y: zf(y) - 0.5, n1)
    foot["solid"] = BVHTree.FromPolygons(np.vstack(sv).tolist(), sf)
    Vn = mb.V(); part = np.array(mb.part)
    foot["bvh_outer"] = BVHTree.FromPolygons(Vn.tolist(), [f for f, p in zip(mb.f, part) if p in ("outer", "sole", "heel")])
    foot["lin_faces"] = [f for f, p in zip(mb.f, part) if p in ("lining", "insole")]
    foot["bvh_lining"] = BVHTree.FromPolygons(Vn.tolist(), foot["lin_faces"])
    return mb

def inside(bvh, p, d=Vector((0.31, 0.17, 0.93)).normalized()):
    n = 0; o = Vector(p)
    while n < 50:
        h = bvh.ray_cast(o, d)
        if h[0] is None: break
        n += 1; o = h[0] + d * 1e-3
    return n % 2 == 1

# ------------------------------------------------------------------ UV (unwrap the canonical right shoe, pack by hand)
def unwrap_pack(mb):
    me = bpy.data.meshes.new("uv_tmp"); V = mb.V() / 1000.0; me.from_pydata(V.tolist(), [], mb.f); me.update()
    ob = bpy.data.objects.new("uv_tmp", me); bpy.context.scene.collection.objects.link(ob)
    bm = bmesh.new(); bm.from_mesh(me); isl = mb.isl
    for e in bm.edges:
        fs = e.link_faces; e.seam = len(fs) == 2 and isl[fs[0].index] != isl[fs[1].index]
    bm.to_mesh(me); bm.free(); me.uv_layers.new(name="UVMap")
    for o in bpy.context.view_layer.objects: o.select_set(False)
    bpy.context.view_layer.objects.active = ob; ob.select_set(True)
    bpy.ops.object.mode_set(mode="EDIT"); bpy.ops.mesh.select_all(action="SELECT")
    bpy.ops.uv.unwrap(method="ANGLE_BASED", margin=0.001); bpy.ops.object.mode_set(mode="OBJECT")
    uv = np.zeros(len(me.loops) * 2); me.uv_layers[0].data.foreach_get("uv", uv); uv = uv.reshape(-1, 2)
    F = np.array(mb.f); isl = np.array(isl); loops_of = np.arange(len(F) * 4).reshape(-1, 4)
    def area2(p): return 0.5 * np.abs((p[:, 1, 0] - p[:, 0, 0]) * (p[:, 2, 1] - p[:, 0, 1]) - (p[:, 2, 0] - p[:, 0, 0]) * (p[:, 1, 1] - p[:, 0, 1]) ) + 0.5 * np.abs((p[:, 2, 0] - p[:, 0, 0]) * (p[:, 3, 1] - p[:, 0, 1]) - (p[:, 3, 0] - p[:, 0, 0]) * (p[:, 2, 1] - p[:, 0, 1]))
    def area3(p): return 0.5 * np.linalg.norm(np.cross(p[:, 1] - p[:, 0], p[:, 2] - p[:, 0]), axis=1) + 0.5 * np.linalg.norm(np.cross(p[:, 2] - p[:, 0], p[:, 3] - p[:, 0]), axis=1)
    boxes = {}
    for name, i in ISL.items():
        fm = isl == i; L = loops_of[fm].ravel(); q = uv[L]
        sc = math.sqrt(area3(V[F[fm]]).sum() / area2(uv[loops_of[fm]]).sum()); q = q * sc            # metres
        best = None
        for ang in np.radians(np.arange(0, 180, 3)):
            Rm = np.array([[math.cos(ang), -math.sin(ang)], [math.sin(ang), math.cos(ang)]]); r = q @ Rm.T; e = np.ptp(r, axis=0)
            if best is None or e[0] * e[1] < best[0]: best = (e[0] * e[1], ang)
        ang = best[1]; Rm = np.array([[math.cos(ang), -math.sin(ang)], [math.sin(ang), math.cos(ang)]]); r = q @ Rm.T
        if np.ptp(r[:, 0]) < np.ptp(r[:, 1]): r = r[:, ::-1] * np.array([1, -1])
        r -= r.min(0); uv[L] = r; boxes[name] = (L, r.max(0))
    order = sorted(boxes, key=lambda k: -boxes[k][1][1])
    def pack(S):
        mg = 0.012 * S; x = y = mg; rowh = 0; pos = {}
        for k in order:
            w, h = boxes[k][1]
            if x + w + mg > S: x = mg; y += rowh + mg; rowh = 0
            if x + w + mg > S: return None
            pos[k] = (x, y); x += w + mg; rowh = max(rowh, h)
        return pos if y + rowh + mg <= S else None
    lo, hi = 0.05, 3.0
    for _ in range(40):
        mid = 0.5 * (lo + hi)
        if pack(mid) is None: lo = mid
        else: hi = mid
    pos = pack(hi)
    for k in order: uv[boxes[k][0]] = (uv[boxes[k][0]] + np.array(pos[k])) / hi
    # texel density check per material slot (m per UV unit from area ratio)
    mat = np.array(mb.mat); dens = {}
    for mi, nm in ((0, "shoe_leather"), (1, "shoe_sole")):
        fm = mat == mi; dens[nm] = float(math.sqrt(area3(V[F[fm]]).sum() / area2(uv[loops_of[fm]]).sum()))
    per_isl = {n: float(math.sqrt(area3(V[F[isl == i]]).sum() / area2(uv[loops_of[isl == i]]).sum())) for n, i in ISL.items()}
    bpy.data.objects.remove(ob); bpy.data.meshes.remove(me)
    return uv.reshape(-1, 4, 2), hi, dens, per_isl

# ------------------------------------------------------------------ materials
def mat_simple(name, color, rough, coat=0.0, alpha_mix=None):
    m = bpy.data.materials.get(name) or bpy.data.materials.new(name); m.use_nodes = True; nt = m.node_tree; nt.nodes.clear()
    out = nt.nodes.new("ShaderNodeOutputMaterial"); b = nt.nodes.new("ShaderNodeBsdfPrincipled")
    b.inputs["Base Color"].default_value = (*color, 1); b.inputs["Roughness"].default_value = rough
    if "Coat Weight" in b.inputs: b.inputs["Coat Weight"].default_value = coat; b.inputs["Coat Roughness"].default_value = 0.15
    if alpha_mix is None: nt.links.new(b.outputs[0], out.inputs[0])
    else:   # sheer fabric: more opaque at grazing angles
        tr = nt.nodes.new("ShaderNodeBsdfTransparent"); mx = nt.nodes.new("ShaderNodeMixShader"); lw = nt.nodes.new("ShaderNodeLayerWeight"); mr = nt.nodes.new("ShaderNodeMapRange")
        lw.inputs["Blend"].default_value = 0.35; mr.inputs["To Min"].default_value = alpha_mix[0]; mr.inputs["To Max"].default_value = alpha_mix[1]
        nt.links.new(lw.outputs["Facing"], mr.inputs["Value"]); nt.links.new(mr.outputs[0], mx.inputs[0]); nt.links.new(tr.outputs[0], mx.inputs[1]); nt.links.new(b.outputs[0], mx.inputs[2]); nt.links.new(mx.outputs[0], out.inputs[0])
        m.diffuse_color = (*color, 0.6)
        try: m.surface_render_method = "BLENDED"
        except Exception: pass
    m.diffuse_color = (*color, m.diffuse_color[3]); return m

# ================================================================== main
if os.path.normcase(os.path.abspath(bpy.data.filepath or "x")) != os.path.normcase(SRC): bpy.ops.wm.open_mainfile(filepath=SRC)
os.makedirs(QA, exist_ok=True)
sc = bpy.context.scene
KEEP = {"mh_cellist", "mh_cellist_body", "MHC_cellist_C_Body"}
for o in list(bpy.data.objects):
    if o.name not in KEEP: bpy.data.objects.remove(o, do_unlink=True)
arm, body = bpy.data.objects["mh_cellist"], bpy.data.objects["mh_cellist_body"]
src_fps = sc.render.fps; sc.render.fps = FPS; sc.frame_start, sc.frame_end = 0, 1699
arm.data.pose_position = "POSE"
BONES = ["foot_l", "ball_l", "foot_r", "ball_r"]
J = dict(source=SRC, reference_frame=REF, fps_set=FPS, fps_in_source=src_fps, params=P)

# ---- A. foot pose variation over the animation
frames = list(range(0, 1700, 25 if FAST else 1)); BW = {b: [] for b in BONES}
for f in frames:
    sc.frame_set(f)
    for b in BONES: BW[b].append(bone_world(arm, b))
BW = {b: np.array(v) for b, v in BW.items()}; i_ref = frames.index(REF); var = {}
for sd in "lr":
    Fm, Bm = BW["foot_" + sd], BW["ball_" + sd]; d = {}
    for nm, A in (("foot", Fm), ("ball", Bm)):
        pos = A[:, :3, 3]; dev = np.linalg.norm(pos - pos[i_ref], axis=1) * 1000; ang = np.array([rot_angle(A[i], A[i_ref]) for i in range(len(A))])
        d[nm] = dict(pos_range_mm=[float(x) for x in np.ptp(pos, axis=0) * 1000], max_pos_dev_mm=float(dev.max()), max_pos_dev_frame=int(frames[dev.argmax()]),
                     max_rot_dev_deg=float(ang.max()), max_rot_dev_frame=int(frames[ang.argmax()]), z_range_mm=float(np.ptp(pos[:, 2]) * 1000))
    rel = np.array([np.linalg.inv(Fm[i]) @ Bm[i] for i in range(len(Fm))])
    d["ball_rel_foot_max_rot_dev_deg"] = float(max(rot_angle(rel[i], rel[i_ref]) for i in range(len(rel))))
    d["ball_rel_foot_max_pos_dev_mm"] = float(np.linalg.norm(rel[:, :3, 3] - rel[i_ref, :3, 3], axis=1).max() * 10)
    var[sd] = d; log("variation", sd, json.dumps(d))
J["foot_pose_variation"] = dict(frames_sampled=len(frames), **var)

# ---- B. reference frame: posed body, per-foot canonical frames
sc.frame_set(REF)
me = body.data; nv = len(me.vertices)
rest = np.empty(nv * 3, np.float32); me.vertices.foreach_get("co", rest); Mb = np.array(body.matrix_world); rest = xf(Mb, rest.reshape(-1, 3).astype(np.float64))
tri = np.empty(len(me.polygons) * 3, np.int32); me.polygons.foreach_get("vertices", tri); tri = tri.reshape(-1, 3)
posed = eval_world(body)
SK_ref = {b: bone_world(arm, b) @ np.linalg.inv(bone_rest(arm, b)) for b in BONES}
feet = {}
for sd in "rl":
    sel = ((rest[:, 0] > 0) if sd == "l" else (rest[:, 0] < 0)) & (posed[:, 2] < 0.20) & (rest[:, 2] < 0.30)
    fr_ = foot_frame(sd, posed[sel & (posed[:, 2] < 0.16)])
    vid = np.nonzero(sel)[0]; remap = -np.ones(nv, int); remap[vid] = np.arange(len(vid)); T = tri[sel[tri].all(1)]; Tl = remap[T]
    Vc = fr_.to_c(posed[vid]); feet[sd] = dict(frame=fr_, vid=vid, V=Vc, T=Tl, pts=np.vstack([Vc, dense_points(Vc, Tl)]))
    feet[sd]["ball_y"] = float(fr_.to_c(bone_world(arm, "ball_" + sd)[:3, 3][None])[0, 1])
    log("foot", sd, "yaw %.2f deg" % math.degrees(fr_.psi), "verts", len(vid), "ball joint y %.1f" % feet[sd]["ball_y"])

# ---- C. shoes
D = make_design(feet)
log("design: foot_len %.1f  shoe outline y %.1f..%.1f  breast %.1f  throat %.1f  dz %.2f  zf(heel back) %.1f zf(breast) %.1f" % (D["foot_len"], D["y_hb"], D["y_tip"], D["y_br"], D["y_th"], D["dz"], D["zf"](D["y_hb"]), D["zf"](D["y_br"])))
for sd in "rl":
    build_shoe(feet[sd], D); f = feet[sd]
    log("shoe", sd, "verts", len(f["mb"].v), "faces", len(f["mb"].f), "push(outer n,min d)", f["push"], "push(lining)", f["push_lin"], "c_req", f["c_req"], "lin_hits", f["lin_hits"], "heel", f["heel"])
uvq, uv_scale, uv_dens, uv_isl = unwrap_pack(feet["r"]["mb"])
log("uv: metres per UV unit (atlas side) %.4f" % uv_scale, uv_dens, uv_isl)

mats = dict(shoe_leather=mat_simple("shoe_leather", (0.004, 0.004, 0.0045), 0.36, coat=0.15), shoe_sole=mat_simple("shoe_sole", (0.02, 0.018, 0.016), 0.6),
            tights=mat_simple("tights", (0.015, 0.012, 0.012), 0.75, alpha_mix=(0.42, 0.93)))
Vw, Fw, Fm_, UVl, Wb, SIDE, SH, MODEL = [], [], [], [], [], [], [], {}
n0 = 0
for sd in "rl":
    f = feet[sd]; mb = f["mb"]; Vc = mb.V(); W = f["frame"].to_w(Vc); flip = sd == "l"
    for fi, q in enumerate(mb.f):
        q2 = q[::-1] if flip else q; Fw.append([i + n0 for i in q2]); Fm_.append(mb.mat[fi]); UVl.append(uvq[fi][::-1] if flip else uvq[fi])
    wb = sstep((Vc[:, 1] - (f["ball_y"] - P["ball_blend"])) / (2 * P["ball_blend"]))
    Vw.append(W); Wb.append(wb); SIDE += [sd] * len(W); SH += [frozenset(i + n0 for i in e) for e in mb.sharp]; MODEL[sd] = (n0, n0 + len(W)); n0 += len(W)
Vw = np.vstack(Vw); Wb = np.concatenate(Wb); SIDE = np.array(SIDE)
# un-pose with the blended skinning matrix of the reference frame
Vrest = np.zeros_like(Vw)
for sd in "rl":
    m = SIDE == sd; Mf, Mbl = SK_ref["foot_" + sd], SK_ref["ball_" + sd]
    Mi = np.linalg.inv((1 - Wb[m])[:, None, None] * Mf[None] + Wb[m][:, None, None] * Mbl[None])
    Vrest[m] = np.einsum("nij,nj->ni", Mi[:, :3, :3], Vw[m]) + Mi[:, :3, 3]
sme = bpy.data.meshes.new("shoes"); sme.from_pydata(Vrest.tolist(), [], Fw); sme.update()
for nm in ("shoe_leather", "shoe_sole"): sme.materials.append(mats[nm])
sme.polygons.foreach_set("material_index", Fm_); sme.shade_smooth()
sa = sme.attributes.new("sharp_edge", "BOOLEAN", "EDGE") if "sharp_edge" not in sme.attributes else sme.attributes["sharp_edge"]
ev = np.empty(len(sme.edges) * 2, np.int32); sme.edges.foreach_get("vertices", ev); ev = ev.reshape(-1, 2); SHs = set(SH)
sa.data.foreach_set("value", [frozenset((int(a_), int(b_))) in SHs for a_, b_ in ev])
uvl = sme.uv_layers.new(name="UVMap"); uvl.data.foreach_set("uv", np.array(UVl).reshape(-1))
shoes = bpy.data.objects.new("shoes", sme); sc.collection.objects.link(shoes)
for sd in "rl":
    gf, gb = shoes.vertex_groups.new(name="foot_" + sd), shoes.vertex_groups.new(name="ball_" + sd)
    for i in np.nonzero(SIDE == sd)[0]:
        w = float(Wb[i])
        if w < 1 - 1e-6: gf.add([int(i)], 1 - w, "REPLACE")
        if w > 1e-6: gb.add([int(i)], w, "REPLACE")
md = shoes.modifiers.new("Armature", "ARMATURE"); md.object = arm
sme.update()

# ---- D. tights
log("tights ...")
tme = body.data.copy(); tme.name = "tights"; tme.transform(body.matrix_world); tme.update()
tights = bpy.data.objects.new("tights", tme); sc.collection.objects.link(tights)
for g in body.vertex_groups: tights.vertex_groups.new(name=g.name)          # same order/indices as the body
co = np.empty(nv * 3, np.float32); tme.vertices.foreach_get("co", co); co = co.reshape(-1, 3).astype(np.float64)
vn = np.empty(nv * 3, np.float32); tme.vertex_normals.foreach_get("vector", vn); vn = vn.reshape(-1, 3).astype(np.float64)
key = np.round(co * 1e5).astype(np.int64); _, inv, cnt = np.unique(key, axis=0, return_inverse=True, return_counts=True); inv = inv.ravel()
acc = np.zeros((len(cnt), 3)); np.add.at(acc, inv, vn); vn = acc[inv]; vn /= np.linalg.norm(vn, axis=1)[:, None].clip(1e-9)
J_dup = int((cnt > 1).sum())
gname = {g.index: g.name for g in body.vertex_groups}
legw = np.zeros(nv)
for v in me.vertices:
    for g in v.groups:
        n_ = gname[g.group]
        if n_.startswith(("upperarm", "lowerarm", "hand", "thumb_", "index_", "middle_", "ring_", "pinky_", "clavicle")) or "metacarpal" in n_ or "wrist" in n_: legw[v.index] += g.weight
fok = (rest[tri][:, :, 2] <= TIGHTS_Z).all(1)
# connected components of the faces below the cut; keep those that carry leg/pelvis weights (drops the hands)
par = np.arange(nv)
def find(x):
    while par[x] != x: par[x] = par[par[x]]; x = par[x]
    return x
for a_, b_, c_ in tri[fok]:
    ra, rb, rc = find(a_), find(b_), find(c_); par[rb] = ra; par[rc] = ra
used = np.zeros(nv, bool); used[tri[fok].ravel()] = True; root = np.array([find(i) for i in range(nv)])
keepv = np.zeros(nv, bool)
for r in np.unique(root[used]):
    m = used & (root == r)
    if legw[m].mean() < 0.25: keepv |= m
tme.vertices.foreach_set("co", (co + TIGHTS_OFF * vn).astype(np.float32).ravel())
bm = bmesh.new(); bm.from_mesh(tme); lay = bm.verts.layers.int.new("body_vid")
for v in bm.verts: v[lay] = v.index
bmesh.ops.delete(bm, geom=[v for v in bm.verts if not keepv[v.index]], context="VERTS")
bm.to_mesh(tme); bm.free(); tme.materials.clear(); tme.materials.append(mats["tights"]); tme.polygons.foreach_set("material_index", np.zeros(len(tme.polygons), np.int32)); tme.update()
tvid = np.empty(len(tme.vertices), np.int32); tme.attributes["body_vid"].data.foreach_get("value", tvid)
assert (np.diff(tvid) > 0).all()
# weights must equal the body's exactly
bad = 0
for v in tme.vertices:
    bw = {g.group: g.weight for g in me.vertices[tvid[v.index]].groups}; tw = {g.group: g.weight for g in v.groups}
    if bw != tw: bad += 1
md = tights.modifiers.new("Armature", "ARMATURE"); md.object = arm
J["tights"] = dict(verts=len(tme.vertices), faces=len(tme.polygons), tris_only=bool(all(p.loop_total == 3 for p in tme.polygons)), slots=["tights"], uv_layers=[u.name for u in tme.uv_layers], waist_cut_z_m=TIGHTS_Z, offset_m=TIGHTS_OFF,
                   vertex_groups=len(tights.vertex_groups), weight_mismatch_verts=bad, body_vid_attr="body_vid", coincident_position_groups_in_body=J_dup, rest_z_max=float(rest[tvid][:, 2].max()))
log("tights", J["tights"])

# ---- E. verification of the skinning at a few frames
ver = {}
for f in CHECK_FRAMES:
    sc.frame_set(f); E = eval_world(shoes); B = eval_world(body); Tt = eval_world(tights); d = {}
    worst = 0.0; rig = 0.0
    for sd in "rl":
        m = SIDE == sd; Sf = bone_world(arm, "foot_" + sd) @ np.linalg.inv(bone_rest(arm, "foot_" + sd)); Sb = bone_world(arm, "ball_" + sd) @ np.linalg.inv(bone_rest(arm, "ball_" + sd))
        exp = (1 - Wb[m])[:, None] * xf(Sf, Vrest[m]) + Wb[m][:, None] * xf(Sb, Vrest[m]); worst = max(worst, np.linalg.norm(E[m] - exp, axis=1).max())
        rigid = xf(Sf @ np.linalg.inv(SK_ref["foot_" + sd]), Vw[m]); rig = max(rig, np.linalg.norm(E[m] - rigid, axis=1).max())
    dt = np.linalg.norm(Tt - B[tvid], axis=1) * 1000
    ver[f] = dict(shoes_vs_expected_skinning_mm=float(worst * 1000), shoes_vs_rigid_copy_of_modelled_shape_mm=float(rig * 1000), tights_to_body_mm=[float(dt.min()), float(dt.mean()), float(dt.max())])
    if f == REF: ver[f]["shoes_vs_modelled_mm"] = float(np.linalg.norm(E - Vw, axis=1).max() * 1000)
    log("verify", f, ver[f])
J["verification"] = ver

# ---- F. penetration over the animation (the shoe is rigid w.r.t. foot_: bring the posed tights into REF space)
pf = sorted(set(list(range(0, 1700, 200 if FAST else 20)) + [761, 914, 1568, 1699]))
t_of_body = -np.ones(nv, int); t_of_body[tvid] = np.arange(len(tvid))
pen = {sd: dict(max_pen_outer_mm=0.0, frame=None, n_verts_max=0, min_dist_outer_mm=1e9, min_dist_frame=None, tri_hits_outer_max=0, tri_hits_lining_max=0, tri_hits_lining_frame=None) for sd in "rl"}
ttri = np.empty(len(tme.polygons) * 3, np.int32); tme.polygons.foreach_get("vertices", ttri); ttri = ttri.reshape(-1, 3)
for f in pf:
    sc.frame_set(f); Tt = eval_world(tights)
    for sd in "rl":
        ft = feet[sd]; S = SK_ref["foot_" + sd] @ np.linalg.inv(bone_world(arm, "foot_" + sd) @ np.linalg.inv(bone_rest(arm, "foot_" + sd)))
        ids = t_of_body[ft["vid"]]; ids = ids[ids >= 0]; C = ft["frame"].to_c(xf(S, Tt[ids])); g = ft["g"](C); p = pen[sd]
        near = (C[:, 1] > D["y_hb"] - 15) & (C[:, 1] < D["y_tip"] + 10) & (C[:, 2] < ft["Zside"](C[:, 1]) + 45)
        npen = 0
        for i in np.nonzero(near)[0]:
            d = ft["bvh_outer"].find_nearest(Vector(C[i]), 20.0)[3]
            if d is None: continue
            ins = inside(ft["solid"], C[i])
            if ins:
                if g[i] < -3 and d < p["min_dist_outer_mm"]: p["min_dist_outer_mm"] = float(d); p["min_dist_frame"] = f
            elif g[i] < -1.0:
                npen += 1
                if d > p["max_pen_outer_mm"]: p["max_pen_outer_mm"] = float(d); p["frame"] = f
        p["n_verts_max"] = max(p["n_verts_max"], npen)
        # triangle/triangle intersections tights x leather
        loc = -np.ones(len(Tt), int); loc[ids[near]] = np.arange(near.sum()); tt = ttri[(loc[ttri] >= 0).all(1)]
        if len(tt):
            tb = BVHTree.FromPolygons(C[near].tolist(), loc[tt].tolist()); ho = len(tb.overlap(ft["bvh_outer"])); hl = len(tb.overlap(ft["bvh_lining"]))
            if f == REF and hl and "--debug" in ARGS:
                Vn_ = ft["mb"].V(); cc = np.array([Vn_[list(ft["lin_faces"][j])].mean(0) for j in sorted(set(j for _, j in tb.overlap(ft["bvh_lining"])))])
                log("lining hits", sd, len(cc), "y hist", np.histogram(cc[:, 1], bins=[-10, 20, 50, 90, 130, 160, 190, 250])[0], "z-zf hist", np.histogram(cc[:, 2] - D["zf"](cc[:, 1]), bins=[-5, 1, 2, 4, 8, 15, 30, 80])[0], "g hist", np.histogram(ft["g"](cc), bins=[-100, -30, -10, -4, -1, 5])[0])
            p["tri_hits_outer_max"] = max(p["tri_hits_outer_max"], ho)
            if hl > p["tri_hits_lining_max"]: p["tri_hits_lining_max"] = hl; p["tri_hits_lining_frame"] = f
J["penetration"] = dict(frames_sampled=len(pf), note="tights verts (skin + 0.3 mm) vs outer leather; min_dist_outer_mm < leather thickness (1.8) means the tights touch the lining", **pen)
log("penetration", json.dumps(pen))

# ---- G. body vertices hidden inside the shoes (hide mask) at REF
sc.frame_set(REF); hide = []
for sd in "rl":
    ft = feet[sd]; C = ft["V"]; g = ft["g"](C)
    hide += [int(ft["vid"][i]) for i in np.nonzero(g < -4.0)[0] if inside(ft["solid"], C[i])]
hide = np.array(sorted(hide), np.int32); np.save(OUT_HIDE, hide)
J["hidden_body_vertices"] = dict(count=int(len(hide)), npy=OUT_HIDE, rule="inside the shoe and > 4 mm below the topline cut surface at the reference frame", indices=hide.tolist())

# ---- sole plane vs floor over the animation, sizes
plane = {}
for sd in "rl":
    lo, hi = MODEL[sd]; Wm = Vw[lo:hi]; bot = Wm[Wm[:, 2] < 1e-5]; Cb = feet[sd]["frame"].to_c(bot); heel = bot[Cb[:, 1] < D["y_br"] + 1]; fore = bot[Cb[:, 1] > D["y_br"] + 1]
    zr = {"heel": [1e9, -1e9], "fore": [1e9, -1e9]}; Sr = np.linalg.inv(SK_ref["foot_" + sd]); Rr = np.linalg.inv(bone_rest(arm, "foot_" + sd))
    for i in range(len(frames)):
        S = BW["foot_" + sd][i] @ Rr @ Sr
        for nm, pp in (("heel", heel), ("fore", fore)):
            z = xf(S, pp)[:, 2] * 1000; zr[nm][0] = min(zr[nm][0], float(z.min())); zr[nm][1] = max(zr[nm][1], float(z.max()))
    plane[sd] = dict(ref_frame_heel_z_mm=[float(heel[:, 2].min() * 1000), float(heel[:, 2].max() * 1000)], ref_frame_fore_z_mm=[float(fore[:, 2].min() * 1000), float(fore[:, 2].max() * 1000)],
                     anim_heel_bottom_z_mm_min_max=zr["heel"], anim_forefoot_sole_z_mm_min_max=zr["fore"], n_heel_bottom_verts=int(len(heel)), n_fore_bottom_verts=int(len(fore)))
J["sole_plane_vs_floor"] = plane; log("sole plane", json.dumps(plane))
Cr = feet["r"]["mb"].V()
J["shoes"] = dict(verts=len(sme.vertices), faces=len(sme.polygons), quads=int(sum(p.loop_total == 4 for p in sme.polygons)), verts_per_shoe=len(feet["r"]["mb"].v), slots=["shoe_leather", "shoe_sole"],
                  bones=["foot_r", "ball_r", "foot_l", "ball_l"], uv_layer="UVMap", uv_metres_per_uv_unit={k: uv_scale for k in ("shoe_leather", "shoe_sole")}, uv_density_check_m_per_unit_by_slot=uv_dens, uv_density_by_island=uv_isl,
                  uv_note="left and right shoe share the same (overlapping, mirrored) UV layout", uv_islands=list(ISL),
                  sizes_mm=dict(shoe_length=float(np.ptp(Cr[:, 1])), shoe_width=float(np.ptp(Cr[:, 0])), sole_thickness=P["ts"], sole_edge_welt=P["welt"], heel_height_back=feet["r"]["heel"]["back"], heel_height_breast=feet["r"]["heel"]["breast"],
                                heel_block=feet["r"]["heel"], toplift=P["toplift"], leather_thickness_at_topline=2 * P["rho"], foot_length=D["foot_len"], toe_box_height_r=float(feet["r"]["U"][:, :, 2][feet["r"]["U"][:, :, 1] > 160].max()), toe_box_height_l=float(feet["l"]["U"][:, :, 2][feet["l"]["U"][:, :, 1] > 160].max())),
                  frames={sd: dict(yaw_deg=math.degrees(feet[sd]["frame"].psi), ball_joint_y_mm=feet[sd]["ball_y"], foot_bottom_line=[float(x) for x in feet[sd]["line"]]) for sd in "rl"},
                  rest_pose_note="mesh is stored un-posed (inverse blended skin matrix of frame %d); in the rest pose the shoe is bent at the ball joint and the heel block is below the floor" % REF,
                  rest_pose_z_min_mm=float(Vrest[:, 2].min() * 1000))
log("sizes", json.dumps(J["shoes"]["sizes_mm"]))

# ---- H. save
for o in (shoes, tights): o.matrix_world.identity()
sc.frame_set(REF)
bpy.data.orphans_purge(do_recursive=True)
bpy.ops.wm.save_as_mainfile(filepath=OUT_BLEND, copy=True, compress=True)
json.dump(J, open(OUT_JSON, "w"), indent=1)
log("saved", OUT_BLEND)

# ---- I. QA renders (not saved into the .blend)
if not NORENDER:
    sc.render.engine = "CYCLES"; sc.cycles.samples = 40 if FAST else 64; sc.cycles.use_denoising = True
    try:
        pr = bpy.context.preferences.addons["cycles"].preferences
        for t in ("OPTIX", "CUDA"):
            try:
                pr.compute_device_type = t; pr.get_devices()
                for d in pr.devices: d.use = d.type == t
                if any(d.use for d in pr.devices): sc.cycles.device = "GPU"; break
            except Exception: pass
    except Exception as e: log("gpu setup failed", e)
    sc.render.resolution_x, sc.render.resolution_y = 1400, 1000; sc.render.film_transparent = False; sc.view_settings.view_transform = "Standard"
    w = bpy.data.worlds.new("qa"); w.use_nodes = True; w.node_tree.nodes["Background"].inputs[0].default_value = (0.75, 0.75, 0.75, 1); w.node_tree.nodes["Background"].inputs[1].default_value = 0.8; sc.world = w
    sun = bpy.data.objects.new("qa_sun", bpy.data.lights.new("qa_sun", "SUN")); sun.data.energy = 2.5; sun.data.angle = 0.2; sun.rotation_euler = (math.radians(50), 0, math.radians(-35)); sc.collection.objects.link(sun)
    bpy.ops.mesh.primitive_plane_add(size=8, location=(0, 0, -0.0003)); floor = bpy.context.object; floor.data.materials.append(mat_simple("qa_floor", (0.6, 0.6, 0.6), 0.6))
    body.data.materials.clear(); body.data.materials.append(mat_simple("qa_skin", (0.78, 0.55, 0.45), 0.5))
    cam = bpy.data.objects.new("qa_cam2", bpy.data.cameras.new("qa_cam2")); sc.collection.objects.link(cam); sc.camera = cam
    def shot(name, loc, tgt, lens=85):
        cam.data.lens = lens; cam.location = loc; d = Vector(tgt) - Vector(loc); cam.rotation_euler = d.to_track_quat("-Z", "Y").to_euler()
        sc.render.filepath = os.path.join(QA, name + ".png"); bpy.ops.render.render(write_still=True)
    for f in ([0] if FAST else [0, 761]):
        arm.data.pose_position = "POSE"; sc.frame_set(f)
        pl, pr_ = bone_world(arm, "ball_l")[:3, 3], bone_world(arm, "ball_r")[:3, 3]; cL = Vector(pl) + Vector((0, 0.05, 0.03)); cR = Vector(pr_) + Vector((0.01, 0.05, 0.03)); c = (cL + cR) / 2 + Vector((0, 0, 0.1))
        floor.hide_render = False
        shot("f%04d_side_L" % f, c + Vector((2.2, 0, 0.05)), c); shot("f%04d_side_R" % f, c + Vector((-2.2, 0, 0.05)), c)
        shot("f%04d_front" % f, c + Vector((0, -2.2, 0.1)), c); shot("f%04d_q3" % f, c + Vector((1.4, -1.6, 0.7)), c)
        shot("f%04d_close_L_lat" % f, cL + Vector((1.2, -0.15, 0.12)), cL, 120); shot("f%04d_close_L_top" % f, cL + Vector((0.5, -0.5, 1.0)), cL, 120)
        shot("f%04d_close_R_lat" % f, cR + Vector((-1.1, -0.5, 0.15)), cR, 120); shot("f%04d_close_L_frontq" % f, cL + Vector((0.5, -1.0, 0.35)), cL, 120)
        shot("f%04d_top" % f, c + Vector((0, -0.05, 2.5)), c + Vector((0, -0.05, 0)), 150)
        shot("f%04d_close_back" % f, c + Vector((0.3, 1.5, 0.25)), c - Vector((0, 0, 0.08)), 120)
        floor.hide_render = True
        shot("f%04d_below_behind" % f, c + Vector((0.5, 1.2, -0.9)), c - Vector((0, 0, 0.08)), 100)
        if f == REF:
            body.hide_render = tights.hide_render = True; cs = (cL + cR) / 2
            shot("shoes_only_plan", cs + Vector((0, 0, 2.2)), cs, 200); shot("shoes_only_bottom", cs + Vector((0, 0.001, -2.2)), cs, 200)
            shot("shoes_only_inside", cL + Vector((0.25, 0.9, 1.3)), cL, 160)
            wo = shoes.copy(); wo.data = shoes.data.copy(); sc.collection.objects.link(wo); wm_ = wo.modifiers.new("w", "WIREFRAME"); wm_.thickness = 0.0005; wm_.use_even_offset = False
            wo.data.materials.clear(); wo.data.materials.append(mat_simple("qa_wire", (0.9, 0.9, 0.9), 0.9)); mats["shoe_leather"].node_tree.nodes["Principled BSDF"].inputs["Base Color"].default_value = (0.08, 0.1, 0.16, 1)
            shot("shoes_only_wire_side", cL + Vector((1.2, -0.4, 0.25)), cL, 120); shot("shoes_only_wire_plan", cs + Vector((0, 0, 2.2)), cs, 200); shot("shoes_only_wire_backbelow", cL + Vector((0.5, 0.9, -0.6)), cL, 120)
            mats["shoe_leather"].node_tree.nodes["Principled BSDF"].inputs["Base Color"].default_value = (0.004, 0.004, 0.0045, 1)
            bpy.data.objects.remove(wo); body.hide_render = tights.hide_render = False
    floor.hide_render = False; arm.data.pose_position = "REST"; sc.frame_set(REF)
    shot("rest_side_L", Vector((2.3, -0.15, 0.12)), Vector((0.12, -0.15, 0.1)), 100); shot("rest_front", Vector((0, -2.4, 0.15)), Vector((0, -0.15, 0.1)), 100)
    arm.data.pose_position = "POSE"
log("done")

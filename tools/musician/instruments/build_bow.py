"""Bow (round 2): a fully procedural bow for close-ups, and its spec <kind>_bow.json (bow frame BF).

  blender -b -P tools/musician/instruments/build_bow.py -- --kind violin --out T:/unreal/musician/instrument/violin_bow
          [--render T:/unreal/musician/instrument/r2/bow/renders] [--views frog_thumb,head,...] [--samples 128]

BF (docs/MUSICIAN.md): origin at the hair start (where the hair leaves the ferrule), +x along the hair to the tip, +z from the
hair to the stick, +y = z x x (with the tip to the player's left and the hair down, +y points to the player: the thumb's side
of the stick; index, middle and ring fingers lie on the -y side).

Everything is built in BF (millimetres) from lutherie numbers, then put into the round-1 MESH frame (the spec's mesh_to_bf is
kept from round 1, so actor transforms computed from it stay valid). The Meshy bow GLB is used only through the round-1
spec: its camber (stick centre line) is refitted smoothly, and the frog / head sizes follow it.

Parts (material slots): stick + head (M_BowStick, pernambuco: Vuillaume taper, octagonal or round), head plate
(M_BowTipPlate), frog body and screw button (M_BowEbony), ferrule, heel plate, underslide, eye rings, button collars and the
silver-wire lapping (M_BowMetal), eyes, slide and button dot (M_BowPearl), thumb leather (M_BowLeather), hair (M_BowHair:
individual strands, 3 or 4 layers, rings every 10 mm; UV u = fraction along the hair from the frog, v = strand index / count).
"""
import bpy, bmesh, json, math, os, random, sys, time
import numpy as np
from mathutils import Vector, Matrix

own = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
opt = lambda k, d=None: own[own.index(k) + 1] if k in own else d
KIND = opt("--kind"); OUT = opt("--out"); os.makedirs(OUT, exist_ok=True)
KC = KIND[0].upper() + KIND[1:]
REPO = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", ".."))
SPECF = os.path.join(REPO, "tools", "musician", "instruments", f"{KIND}_bow.json")
T0 = time.time()
log = lambda *a: print(f"[bow {time.time() - T0:5.1f}s]", *a, flush=True)

# --------------------------------------------------------------------------------------------------------------- design
# mm unless noted. Sources (from bow-making literature and makers' published measurements, e.g. Vuillaume's taper as given
# by Saint-George "The Bow" and modern makers' tables): stick diameter at the frog end violin 8.6, viola 8.9, cello 10.5;
# constant for ~110 mm, then a progressive (faster towards the head) taper to violin 5.3, viola 5.8, cello 6.8 at the head.
# Hair ribbon violin 10 x 0.7, viola 11 x 0.8, cello 13 x 0.9; a horse hair is 0.15-0.20 mm thick; a violin bow carries
# ~160-200 hairs, a cello bow ~200-250. Lapping (silver wire) ~ 30-36 mm, thumb leather ~ 15-20 mm; screw button ~ 20 mm.
# Kept from round 1 (the Meshy model, measured): hair length, camber line, frog length (back), button end, balance, mass.
DESIGN = {
    "violin": dict(d_frog=8.6, d_head=5.3, octagon=None, hair_w=10.0, hair_t=0.7, layers=3, strand=0.175, head_k=1.00, head_hw=3.65,
                   leather=17.0, lapping=34.0, button=20.0, eye_r=2.2),
    "viola": dict(d_frog=8.9, d_head=5.8, octagon=(None, 250.0), hair_w=11.0, hair_t=0.8, layers=3, strand=0.18, head_k=1.04, head_hw=3.95,
                  leather=17.5, lapping=34.0, button=20.5, eye_r=2.3),
    "cello": dict(d_frog=10.5, d_head=6.8, octagon=(None, None), hair_w=13.0, hair_t=0.9, layers=3, strand=0.19, head_k=1.12, head_hw=4.4,
                  leather=19.0, lapping=36.0, button=21.0, eye_r=2.6),
}[KIND]
# octagon=(from, to) in BF x (None = the stick's end / the head); the stick is round under the grip and the last 30 mm
R1 = json.load(open(os.path.join("T:/unreal/musician/instrument/r2/bow/r1_ref", f"{KIND}_bow.json")))   # round-1 spec (reference)
HL = R1["hair_length"] * 1000.0
HW, HT = DESIGN["hair_w"], DESIGN["hair_t"]
X_BACK = R1["frog"]["back"][0] * 1000.0              # frog heel (round 1)
X_BTN = R1["frog"]["button_end"][0] * 1000.0          # end of the screw button (round 1)
X_SE = X_BTN + DESIGN["button"]                       # end of the stick (inside the button)
LF = -X_BACK                                          # frog length (heel .. ferrule front at x = 0)
KF = LF / 40.2                                        # frog scale relative to the violin design
rng = random.Random({"violin": 11, "viola": 12, "cello": 13}[KIND])

# camber: smooth fit of the round-1 stick centre line (Meshy), away from the button and the head
st = np.array(R1["stick"]) * 1000.0
sel = (st[:, 0] > X_SE + 8) & (st[:, 0] < HL - 40)
CAM = np.polyfit(st[sel, 0], st[sel, 1], 4)
zc = lambda x: float(np.polyval(CAM, x))
dzc = lambda x: float(np.polyval(np.polyder(CAM), x))
res = st[sel, 1] - np.polyval(CAM, st[sel, 0])
log(f"camber fit: rms {np.sqrt((res ** 2).mean()):.3f} mm, max {np.abs(res).max():.3f} mm over {sel.sum()} samples")

X_HS = HL - 24.0 * DESIGN["head_k"]                  # where the head starts (the stick's last ring)
TAPER0 = X_SE + 110.0


def r_in(x):
    """stick radius (across the flats for an octagon), Vuillaume-like: constant 110 mm, then faster towards the head"""
    if x <= TAPER0: return DESIGN["d_frog"] / 2
    u = min(1.0, (x - TAPER0) / (X_HS - TAPER0))
    return (DESIGN["d_frog"] - (DESIGN["d_frog"] - DESIGN["d_head"]) * u ** 1.45) / 2


# grip: thumb leather from the frog's front-top corner, then the lapping
FR_TOP_FRONT = -0.10 * LF                             # frog front at its top (see frog profile)
X_L0 = FR_TOP_FRONT + 0.3
X_L1 = X_L0 + DESIGN["leather"]
X_W1 = X_L1 + DESIGN["lapping"]


def round_k(x):
    """corner radius share rk / r_in of the stick section: ~0.12 octagon, 0.97 round"""
    oc = DESIGN["octagon"]
    if oc is None: return 0.97
    a = X_SE if oc[0] is None else oc[0]
    b = X_HS - 30.0 if oc[1] is None else oc[1]
    sm = lambda t: 0.0 if t <= 0 else 1.0 if t >= 1 else t * t * (3 - 2 * t)
    w = sm((x - a + 2) / 4.0) * (1 - sm((x - b) / 30.0))          # 1 = octagon
    w *= 1 - sm((x - (X_L0 + 1.0)) / 4.0) * (1 - sm((x - (X_W1 + 0.3)) / 4.0))   # round under the grip (transitions just outside it)
    return 0.97 + (0.12 - 0.97) * w


M_ARC = 5                                             # points per corner arc; ring = 8 * M_ARC
NRING = 8 * M_ARC


def oct_ring(rin, k):
    """(y, h) points and normals of a rounded octagon (flats at 0, 45, ... deg; Minkowski sum of an octagon and a circle)"""
    rk = k * rin
    ci = (rin - rk) / math.cos(math.pi / 8)
    pts, nrm = [], []
    for c in range(8):
        a = math.pi / 8 + c * math.pi / 4
        cx, cy = ci * math.cos(a), ci * math.sin(a)
        for j in range(M_ARC):
            ph = c * math.pi / 4 + (math.pi / 4) * j / (M_ARC - 1)
            pts.append((cx + rk * math.cos(ph), cy + rk * math.sin(ph))); nrm.append((math.cos(ph), math.sin(ph)))
    return pts, nrm


def mean_radius(rin, k):
    p, _ = oct_ring(rin, k); return float(np.mean([math.hypot(*q) for q in p]))


# --------------------------------------------------------------------------------------------------------------- builder
BM = bmesh.new()
UV = BM.loops.layers.uv.new("UVMap")
MATS = ["M_BowStick", "M_BowEbony", "M_BowMetal", "M_BowPearl", "M_BowLeather", "M_BowTipPlate", "M_BowHair"]
MI = {m: i for i, m in enumerate(MATS)}
VN = {}                                               # vertex -> analytic normal (BF)


def vert(p, n=None):
    v = BM.verts.new(p)
    if n is not None: VN[v] = Vector(n).normalized()
    return v


def face(vs, mat, uvs=None, smooth=True):
    try: f = BM.faces.new(vs)
    except ValueError: return None
    f.material_index = MI[mat]; f.smooth = smooth
    if uvs:
        for l, uv in zip(f.loops, uvs): l[UV].uv = uv
    return f


def loft(rings, mat, uvs=None, closed=True, caps=(False, False), cap_smooth=False):
    """rings: list of vertex lists (same length); uvs: list of lists of (u, v) per ring vertex (v may wrap: last col uses 1)"""
    n = len(rings[0]); m = n if closed else n - 1
    for i in range(len(rings) - 1):
        a, b = rings[i], rings[i + 1]
        for k in range(m):
            k2 = (k + 1) % n
            uv = None
            if uvs:
                ua, ub = uvs[i], uvs[i + 1]
                v2 = ua[k2][1] if k2 else (1.0 if closed else ua[k2][1])
                vb2 = ub[k2][1] if k2 else (1.0 if closed else ub[k2][1])
                uv = [ua[k], (ua[k2][0], v2), (ub[k2][0], vb2), ub[k]]
            face((a[k], a[k2], b[k2], b[k]), mat, uv)
    if caps[0]: face(rings[0][::-1], mat, smooth=cap_smooth)
    if caps[1]: face(rings[-1], mat, smooth=cap_smooth)


# ------------------------------------------------------------------------------------------------------------- the stick
def stick_xs():
    xs, x = [], X_SE
    while x < X_HS - 1e-6:
        xs.append(x)
        x += 2.0 if (x < X_W1 + 15 or x > X_HS - 45) else 5.0
    xs.append(X_HS)
    return xs


def stick_ring(x, rscale=1.0, add=0.0, kk=None):
    rin = r_in(x) * rscale + add; k = round_k(x) if kk is None else kk
    pts, nrm = oct_ring(rin, k)
    z0 = zc(x); s = dzc(x)
    vs = [vert((x, py, z0 + ph), (-s * nh, ny, nh)) for (py, ph), (ny, nh) in zip(pts, nrm)]
    return vs


def build_stick():
    xs = stick_xs(); rings, uvs = [], []
    for x in xs:
        rings.append(stick_ring(x)); uvs.append([((x - X_SE) / 10.0, k / NRING) for k in range(NRING)])
    loft(rings, "M_BowStick", uvs, caps=(True, False))
    return rings[-1]


# -------------------------------------------------------------------------------------------------------------- the head
def catmull(pts, n):
    """smooth curve through pts (Catmull-Rom), resampled to n points by arc length"""
    P = [np.array(p, float) for p in pts]; P = [2 * P[0] - P[1]] + P + [2 * P[-1] - P[-2]]
    dense = []
    for i in range(1, len(P) - 2):
        p0, p1, p2, p3 = P[i - 1], P[i], P[i + 1], P[i + 2]
        for t in np.linspace(0, 1, 40, endpoint=False):
            dense.append(0.5 * ((2 * p1) + (-p0 + p2) * t + (2 * p0 - 5 * p1 + 4 * p2 - p3) * t * t + (-p0 + 3 * p1 - 3 * p2 + p3) * t ** 3))
    dense.append(P[-2]); dense = np.array(dense)
    s = np.concatenate([[0], np.cumsum(np.linalg.norm(np.diff(dense, axis=0), axis=1))])
    tgt = np.linspace(0, s[-1], n)
    return np.stack([np.interp(tgt, s, dense[:, 0]), np.interp(tgt, s, dense[:, 1])], 1)


HEAD = {}


def build_head(last_ring):
    k = DESIGN["head_k"]; H1 = HL
    r0 = r_in(X_HS); z0 = zc(X_HS)
    hu = HT / 2 + 0.07                                 # the head's underside: just above the hair's top surface
    zt = z0 + r0                                       # the head's back rises from the stick's top line
    top = [(X_HS, zt), (H1 - 14 * k, zt + 0.35 * k), (H1 - 4 * k, zt + 0.9 * k), (H1 + 5 * k, zt + 1.7 * k), (H1 + 10 * k, zt + 1.3 * k),
           (H1 + 12.2 * k, zt + 0.4 * k)]
    bot = [(X_HS, z0 - r0), (H1 - 17 * k, z0 - r0 - 0.8 * k), (H1 - 10.5 * k, 12.5 * k), (H1 - 6.5 * k, 6.0 * k), (H1 - 3.2 * k, 2.2 * k),
           (H1 - 1.0 * k, hu + 0.3 * k), (H1 + 2.0 * k, hu), (H1 + 6.0 * k, hu), (H1 + 8.0 * k, hu + 0.3 * k), (H1 + 8.6 * k, hu + 0.9 * k)]
    NS = 56
    T = catmull(top, NS); B = catmull(bot, NS)
    hw1 = DESIGN["head_hw"]
    rings, uvs, s_u = [last_ring], [[((X_HS - X_SE) / 10.0, j / NRING) for j in range(NRING)]], (X_HS - X_SE) / 10.0
    prev_c = None
    for i in range(1, NS):
        s = i / (NS - 1)
        b, t = B[i], T[i]
        c = 0.5 * (b + t); a = 0.5 * np.linalg.norm(t - b)
        eh = (t - b) / (2 * a)                         # along the section (x, z)
        w = min(1.0, s / 0.38); w = w * w * (3 - 2 * w)
        hw = r0 + (hw1 - r0) * w
        p = 2.0 + 2.2 * w                              # superellipse: 2 = round (stick) .. boxy cheeks
        ring = []
        for j in range(NRING):
            th = 2 * math.pi * j / NRING
            # same angular positions as the stick ring (y = cos, h = sin): the first ring matches the stick
            ct, sn = math.cos(th), math.sin(th)
            py = hw * math.copysign(abs(ct) ** (2 / p), ct); ph = a * math.copysign(abs(sn) ** (2 / p), sn)
            q = c + eh * ph
            ring.append(vert((float(q[0]), py, float(q[1]))))
        if prev_c is not None: s_u += np.linalg.norm(c - prev_c) / 10.0
        prev_c = c
        rings.append(ring); uvs.append([(s_u, j / NRING) for j in range(NRING)])
    loft(rings, "M_BowStick", uvs)
    # the face: cap of the last ring (wood, under the plate) and the plate (0.7 mm, bone), its edge slightly rounded
    face(rings[-1], "M_BowStick", smooth=False)
    b, t = B[-1], T[-1]; eh = (t - b) / np.linalg.norm(t - b); nf = np.array([eh[1], -eh[0]])   # forward normal of the face
    if nf[0] < 0: nf = -nf
    last = [v.co.copy() for v in rings[-1]]
    cen = sum(last, Vector()) / len(last)
    plate = []
    liner = [[vert(tuple(cen + (q - cen) * 1.0 + Vector((nf[0], 0, nf[1])) * d)) for q in last] for d in (0.0, 0.3)]
    loft(liner, "M_BowEbony")
    for d, sc in ((0.30, 1.0), (0.75, 1.0), (0.92, 0.985), (1.0, 0.955)):
        plate.append([vert(tuple(cen + (q - cen) * sc + Vector((nf[0], 0, nf[1])) * (d + 0.005))) for q in last])
    loft(plate, "M_BowTipPlate", [[(j / NRING * 2, 0.0) for j in range(NRING)]] * 4, caps=(False, True))
    HEAD.update(point=(float(t[0] + nf[0] * 1.0), 0.0, float(t[1] + nf[1] * 1.0)), chin=(float(b[0]), 0.0, float(b[1])), underside=hu)


# --------------------------------------------------------------------------------------------------------------- the frog
Z_STICK_FROG = lambda x: zc(x) - r_in(x) * (0.97 if round_k(x) > 0.5 else 1.0) + 0.15   # frog top: into the stick's bottom flat
ZB = -HT / 2 - 0.02                                   # frog body bottom = ferrule inner bottom (the hair rests on it)
T_BAND = 0.30; T_BOT = 0.25                           # ferrule side / bottom thickness; underslide thickness = T_BOT
Z_OUT = ZB - T_BOT                                    # bottom of the bow (ferrule bottom, underslide)
HB = HW / 2                                           # body half-width at the ferrule (= the hair's half-width)
HTOP = r_in(X_BACK) * 0.93                            # body half-width at the top (stick)
X_FER = -5.5 * KF                                     # ferrule back edge
Z_FER = ZB + 4.9 * KF                                 # ferrule top on the cheeks
H_FROG = Z_STICK_FROG(-LF / 2) - ZB
RB = 0.8                                              # bottom edge rounding (cheeks / bottom)
FRONT_C = None


def fr_v(z): return (z - ZB) / H_FROG


FRONT_PTS = [(4.9, -0.12), (5.6, -0.7), (6.6, -1.9), (8.0, -3.4), (10.0, -4.75), (12.4, -5.5), (14.4, -5.45), (15.9, -4.95), (16.9, -4.35), (17.6, -4.1), (19.0, -4.0)]


def _front_curve():
    zs = [(ZB + (z + 0.37) * KF) for z, _ in FRONT_PTS]; xs = [x * KF for _, x in FRONT_PTS]
    c = catmull(list(zip(zs, xs)), 400)
    return c[:, 0], c[:, 1]


def x_front(z):
    if z <= Z_FER: return -0.12
    zz, xx = FRONT_C
    return float(np.interp(z, zz, xx))


def x_back(z):
    v = fr_v(z); x = -LF + 0.9 * KF * v + 0.5 * KF * (2 * v - 1) ** 2 - 0.5 * KF
    dz = z - ZB; r = 3.0 * KF
    if dz < r: x += r - math.sqrt(max(0.0, r * r - (r - dz) ** 2))      # rounded heel corner (bottom)
    dt = ZB + H_FROG - z; r2 = 1.0 * KF
    if dt < r2: x += r2 - math.sqrt(max(0.0, r2 * r2 - (r2 - dt) ** 2))
    return x


def hw_frog(z):
    v = fr_v(z); vf = (Z_FER - ZB) / H_FROG
    if v <= vf: hw = HB
    else: hw = HB + (HTOP - HB) * min(1.0, (v - vf) / (1 - vf))
    hw += 0.12 * math.sin(math.pi * min(1.0, v))
    dz = z - ZB
    if dz < RB: hw -= RB - math.sqrt(max(0.0, RB * RB - (RB - dz) ** 2))
    return hw


def rc_front(z): return 0.25 if fr_v(z) <= (Z_FER - ZB) / H_FROG + 0.02 else 1.0 * KF
def rc_back(z): return 0.3 if fr_v(z) <= 0.47 else 1.0 * KF


NC, NA, NF_, NB_ = 30, 5, 8, 8


def slice_pts(z):
    xb, xf, hw = x_back(z), x_front(z), max(0.05, hw_frog(z))
    rf, rb = min(rc_front(z), hw * 0.9), min(rc_back(z), hw * 0.9)
    P = []
    for i in range(NC): P.append((xb + rb + (xf - rf - xb - rb) * i / NC, hw))
    for i in range(NA): a = math.pi / 2 - (math.pi / 2) * i / NA; P.append((xf - rf + rf * math.cos(a), hw - rf + rf * math.sin(a)))
    for i in range(NF_): P.append((xf, (hw - rf) - 2 * (hw - rf) * i / NF_))
    for i in range(NA): a = -(math.pi / 2) * i / NA; P.append((xf - rf + rf * math.cos(a), -(hw - rf) + rf * math.sin(a)))
    for i in range(NC): P.append((xf - rf - (xf - rf - xb - rb) * i / NC, -hw))
    for i in range(NA): a = -math.pi / 2 - (math.pi / 2) * i / NA; P.append((xb + rb + rb * math.cos(a), -(hw - rb) + rb * math.sin(a)))
    for i in range(NB_): P.append((xb, -(hw - rb) + 2 * (hw - rb) * i / NB_))
    for i in range(NA): a = math.pi - (math.pi / 2) * i / NA; P.append((xb + rb + rb * math.cos(a), (hw - rb) + rb * math.sin(a)))
    return P


def frog_z(z, x):
    """the slices bend with the stick's underside (camber): z at height fraction v follows the frog top at x"""
    v = fr_v(z); top = Z_STICK_FROG(x)
    return ZB + v * (top - ZB) if v <= 1 else top + (z - (ZB + H_FROG))


def build_frog():
    global FRONT_C
    FRONT_C = _front_curve()
    zs = [ZB + d for d in (0.0, 0.02, 0.06, 0.13, 0.22, 0.34, 0.5, 0.66, 0.8)]
    zs += list(np.linspace(ZB + 1.0, ZB + H_FROG, 70)[0:]) + [Z_FER, Z_FER + 0.05]
    zs = sorted(set(round(z, 5) for z in zs))
    rings, uvs = [], []
    for z in zs:
        P = slice_pts(z)
        rings.append([vert((x, y, frog_z(z, x))) for x, y in P]); uvs.append([(x / 10.0, z / 10.0) for x, y in P])
    loft(rings, "M_BowEbony", uvs, caps=(True, True))
    # ferrule: a U band (cheeks + bottom) round the body's front, x in [X_FER, 0]
    zb_ = np.concatenate([np.linspace(Z_FER, ZB + RB, 12), [ZB + RB - RB * (1 - math.cos(a)) for a in np.linspace(0.15, math.pi / 2, 6)]])
    def band_outline(x, off_side, off_bot):
        inner, outer = [], []
        for z in zb_:                                     # +y cheek, top -> bottom corner
            hw = hw_frog(z); dz = z - ZB
            if dz < RB:                                   # on the rounded edge: offset along its normal
                a = math.acos(max(-1, min(1, (RB - dz) / RB)))
                ny, nz = math.sin(a), -math.cos(a); off = off_side + (off_bot - off_side) * (-nz)
            else: ny, nz, off = 1.0, 0.0, off_side
            inner.append((hw, frog_z(z, x))); outer.append((hw + ny * off, frog_z(z, x) + nz * off))
        inner += [(0.0, frog_z(ZB, x))]; outer += [(0.0, frog_z(ZB, x) - off_bot)]
        inner += [(-y, z) for y, z in inner[-2::-1]]; outer += [(-y, z) for y, z in outer[-2::-1]]
        return inner, outer
    xs = [X_FER, X_FER + 0.12, *np.linspace(X_FER + 0.5, -0.5, 6), -0.12, 0.0]
    rings = []
    for x in xs:
        e = 0.12 if (x == xs[0] or x == xs[-1]) else (0.04 if (x == xs[1] or x == xs[-2]) else 0.0)
        inner, outer = band_outline(x, T_BAND - e, T_BOT - e)
        rings.append(([vert((x, y, z)) for y, z in outer], [vert((x, y + (0.0 if y == 0 else math.copysign(0.005, y)), z)) for y, z in inner]))
    for (o1, i1), (o2, i2) in zip(rings, rings[1:]):
        loft([o1, o2], "M_BowMetal", closed=False)
        loft([i2, i1], "M_BowMetal", closed=False)
    for o, i, flip in ((rings[0][0], rings[0][1], True), (rings[-1][0], rings[-1][1], False)):
        for k in range(len(o) - 1):
            q = (o[k], o[k + 1], i[k + 1], i[k]); face(q[::-1] if not flip else q, "M_BowMetal", smooth=False)
    for k in (0, -1):                                  # top ends of the band on the cheeks
        loft([[r[0][k], r[1][k]] for r in rings], "M_BowMetal", closed=False)
    # underslide (metal frame) and pearl slide on the bottom, from the heel to the ferrule
    hwf = hw_frog(ZB + 0.001)
    def plate_rect(x0, x1, hw, z0, z1, mat, rc=0.4, hole=None):
        def rr(x0_, x1_, hw_, rc_):
            P = []
            for (cx, cy, a0) in ((x1_ - rc_, hw_ - rc_, 90), (x1_ - rc_, -hw_ + rc_, 0), (x0_ + rc_, -hw_ + rc_, -90), (x0_ + rc_, hw_ - rc_, 180)):
                for j in range(5):
                    a = math.radians(a0 - 90 * j / 4)
                    P.append((cx + rc_ * math.cos(a), cy + rc_ * math.sin(a)))
            return P
        o = rr(x0, x1, hw, rc)
        ob = [vert((x, y, frog_z(ZB, x) + z0)) for x, y in o]; ot = [vert((x, y, frog_z(ZB, x) + z1)) for x, y in o]
        loft([ob, ot], mat, closed=True)
        if hole is None:
            face(ob[::-1], mat, smooth=False)
        else:
            h = rr(*hole)
            hb = [vert((x, y, frog_z(ZB, x) + z0)) for x, y in h]; ht = [vert((x, y, frog_z(ZB, x) + z1)) for x, y in h]
            loft([ht, hb], mat, closed=True)
            n = len(o)
            for k in range(n): face((ob[(k + 1) % n], ob[k], hb[k], hb[(k + 1) % n]), mat, smooth=False)
    xs0, xs1 = x_back(ZB + 0.3) + 0.35, X_FER - 0.02
    sw = hwf - RB + 0.15
    hole = (xs0 + 1.6 * KF, xs1 - 1.4 * KF, sw - 0.55 * KF, 0.35)
    plate_rect(xs0, xs1, sw, -T_BOT, 0.0, "M_BowMetal", 0.5, hole=hole)
    plate_rect(hole[0] + 0.01, hole[1] - 0.01, hole[2] - 0.01, -T_BOT + 0.015, 0.0, "M_BowPearl", 0.34)
    # heel plate (metal) over the lower back: follows the heel's profile
    zz = [ZB + d for d in np.linspace(0.0, 0.46 * H_FROG, 16)]
    rows = []
    for z in zz:
        hw = hw_frog(z) + 0.02; xb = x_back(z)
        ny = 7
        rows.append(([vert((xb - 0.32, -hw + 2 * hw * j / (ny - 1), frog_z(z, xb))) for j in range(ny)],
                     [vert((xb + 0.05, -hw + 2 * hw * j / (ny - 1), frog_z(z, xb))) for j in range(ny)]))
    loft([r[0] for r in rows], "M_BowMetal", closed=False)
    loft([r[1] for r in rows][::-1], "M_BowMetal", closed=False)
    loft([rows[0][1], rows[0][0]], "M_BowMetal", closed=False)
    for side in (0, -1):
        loft([[r[0][side], r[1][side]] for r in rows], "M_BowMetal", closed=False)
    loft([rows[-1][0], rows[-1][1]], "M_BowMetal", closed=False)
    # eyes: pearl disc in a metal ring, both cheeks
    xe = X_BACK + 0.56 * LF; ze = ZB + 0.47 * H_FROG; re_ = DESIGN["eye_r"]
    for sgn in (1, -1):
        hw = hw_frog(ze); dh = (hw_frog(ze + 0.05) - hw_frog(ze - 0.05)) / 0.1
        n = Vector((0, sgn, -dh)).normalized(); c = Vector((xe, sgn * hw, frog_z(ze, xe)))
        ex = Vector((1, 0, 0)); ez = n.cross(ex).normalized()
        def disc_pt(r, a, h): return c + ex * (r * math.cos(a)) + ez * (r * math.sin(a)) + n * h
        N = 36
        ring_o = [vert(tuple(disc_pt(re_ * 1.36, 2 * math.pi * j / N, -0.05))) for j in range(N)]
        ring_ot = [vert(tuple(disc_pt(re_ * 1.33, 2 * math.pi * j / N, 0.045))) for j in range(N)]
        ring_it = [vert(tuple(disc_pt(re_ * 1.04, 2 * math.pi * j / N, 0.06))) for j in range(N)]
        ring_i = [vert(tuple(disc_pt(re_ * 1.0, 2 * math.pi * j / N, 0.03))) for j in range(N)]
        rs = [ring_o, ring_ot, ring_it, ring_i] if sgn > 0 else [ring_i, ring_it, ring_ot, ring_o]
        loft(rs, "M_BowMetal")
        pr = [[vert(tuple(disc_pt(re_ * f, 2 * math.pi * j / N, h))) for j in range(N)] for f, h in ((1.0, 0.03), (0.75, 0.07), (0.4, 0.085))]
        uvs = [[(0.5 + 0.5 * f * math.cos(2 * math.pi * j / N), 0.5 + 0.5 * f * math.sin(2 * math.pi * j / N)) for j in range(N)] for f in (1.0, 0.75, 0.4)]
        loft(pr if sgn > 0 else pr[::-1], "M_BowPearl", uvs if sgn > 0 else uvs[::-1])
        cv = vert(tuple(disc_pt(0, 0, 0.09)))
        last = pr[-1]
        for j in range(N):
            f_ = face((last[j], last[(j + 1) % N], cv) if sgn > 0 else (cv, last[(j + 1) % N], last[j]), "M_BowPearl")
    FROG.update(eye=(xe, ze), eye_r=re_)


FROG = {}


# -------------------------------------------------------------------------------------------------------- button, grip
def build_button():
    s = dzc(X_SE); ax = Vector((1, 0, s)).normalized()
    base = Vector((X_SE, 0, zc(X_SE)))
    r0 = r_in(X_SE); L = DESIGN["button"]; k = round_k(X_SE + 0.5)
    def part(d0, d1, rf, mat, ncap=(True, True), dome=0.0):
        rings = []
        for d, f in ((d0, rf * 0.975), (d0 + 0.12, rf), (d1 - 0.12, rf), (d1, rf * 0.975)):
            pts, nr = oct_ring(r0 * f, k)
            c = base - ax * d
            rings.append([vert(tuple(c + Vector((0, py, ph)))) for py, ph in pts])
        loft(rings, mat, [[(d / 10.0, j / NRING) for j in range(NRING)] for d in (d0, d0 + 0.12, d1 - 0.12, d1)], caps=ncap)
    c1, eb = 2.0, L - 2.0 - 2.0 - 2.4
    part(0.0, c1, 1.02, "M_BowMetal")
    part(c1, c1 + eb, 0.985, "M_BowEbony")
    part(c1 + eb, c1 + eb + 2.0, 1.02, "M_BowMetal")
    # end cap (ebony) with the pearl dot
    d0 = c1 + eb + 2.0; rings = []
    prof = [(0.0, 0.985), (1.5, 0.985), (2.1, 0.90), (2.4, 0.70)]
    for d, f in prof:
        pts, _ = oct_ring(r0 * f, k); c = base - ax * (d0 + d)
        rings.append([vert(tuple(c + Vector((0, py, ph)))) for py, ph in pts])
    loft(rings, "M_BowEbony", caps=(True, True))
    c = base - ax * (d0 + 2.4 + 0.02); rr = 1.35 * r0 / 4.3
    dot = [[vert(tuple(c - ax * h + Vector((0, f * rr * math.cos(2 * math.pi * j / 24), f * rr * math.sin(2 * math.pi * j / 24))))) for j in range(24)]
           for f, h in ((1.0, -0.05), (1.0, 0.05), (0.6, 0.12))]
    loft(dot, "M_BowPearl", caps=(False, True))
    return tuple(base - ax * (d0 + 2.4 + 0.12))


def build_grip():
    # thumb leather: a sleeve over the round stick, ends slightly rounded
    xs = list(np.linspace(X_L0, X_L1, 24))
    rings, uvs = [], []
    for i, x in enumerate(xs):
        e = 0.0
        if i in (0, len(xs) - 1): e = 0.2
        rings.append(stick_ring(x, rscale=1.07 if DESIGN['octagon'] else 1.0, add=0.45 - e, kk=0.97)); uvs.append([((x - X_L0) / 10.0, j / NRING) for j in range(NRING)])
    loft(rings, "M_BowLeather", uvs, caps=(True, True), cap_smooth=False)
    # silver-wire lapping: a tight helix of 0.34 mm wire
    wr = 0.17; pitch = 2 * wr * 1.02
    n_turn = int((X_W1 - X_L1 - 0.4) / pitch); seg = 16; ns = 6
    pts = []
    for i in range(n_turn * seg + 1):
        t = i / seg; x = X_L1 + 0.2 + wr + t * pitch
        a = 2 * math.pi * t; rr = r_in(x) + wr * 0.92
        pts.append(Vector((x, rr * math.cos(a), zc(x) + rr * math.sin(a))))
    rings = []
    for i, p in enumerate(pts):
        tg = (pts[min(i + 1, len(pts) - 1)] - pts[max(i - 1, 0)]).normalized()
        rad = Vector((0, p.y, p.z - zc(p.x))).normalized()
        b = tg.cross(rad).normalized(); nn = b.cross(tg).normalized()
        rings.append([vert(tuple(p + (nn * math.cos(2 * math.pi * j / ns) + b * math.sin(2 * math.pi * j / ns)) * wr),
                           tuple(nn * math.cos(2 * math.pi * j / ns) + b * math.sin(2 * math.pi * j / ns))) for j in range(ns)])
    loft(rings, "M_BowMetal", [[(i * 0.05, j / ns) for j in range(ns)] for i in range(len(rings))], caps=(True, True))
    # under the wire: a thin dark band (the stick's wood is hidden; avoids light leaks between turns)
    xs = list(np.linspace(X_L1 + 0.15, X_W1 - 0.15, 30))
    loft([stick_ring(x, add=0.03, kk=0.97) for x in xs], "M_BowEbony")


# ------------------------------------------------------------------------------------------------------------- the hair
HAIR = {}
STRAIGHT = []
TIPW = 2 * DESIGN["head_hw"] + 0.3                     # hair ribbon width where it enters the head (mm)


def build_hair():
    d0 = DESIGN["strand"]; NL = DESIGN["layers"]
    nper = int(round((HW - d0) / (d0 * 0.98))) + 1
    strands = []
    for l in range(NL):
        z = -HT / 2 + d0 / 2 + l * (HT - d0) / (NL - 1)
        off = (d0 * 0.49) if l % 2 else 0.0
        n = nper - (1 if l % 2 else 0)
        for i in range(n):
            y = -HW / 2 + d0 / 2 + off + i * (HW - d0 - 2 * off) / max(1, n - 1) if not off else -HW / 2 + d0 / 2 + off + i * d0 * 0.98
            strands.append(dict(y=y + rng.uniform(-0.25, 0.25) * d0, z=z + rng.uniform(-0.22, 0.22) * d0, d=d0 * rng.uniform(0.88, 1.12),
                                ay=rng.uniform(0.008, 0.035), az=rng.uniform(0.004, 0.015), ly=rng.uniform(70, 220), lz=rng.uniform(70, 220),
                                py=rng.uniform(0, 6.28), pz=rng.uniform(0, 6.28), rot=rng.uniform(0, 6.28), loose=0.0, sideout=0.0, layer=l))
    # clamp to the ribbon envelope
    for s_ in strands:
        s_["y"] = max(-HW / 2 + s_["d"] / 2, min(HW / 2 - s_["d"] / 2, s_["y"]))
        s_["z"] = max(-HT / 2 + s_["d"] / 2 + s_["az"], min(HT / 2 - s_["d"] / 2 - s_["az"], s_["z"]))
    bottom = [s_ for s_ in strands if s_["layer"] == 0]
    for s_ in rng.sample(bottom, 3): s_["loose"] = rng.uniform(0.15, 0.4)
    edge = max(strands, key=lambda s_: s_["y"]); edge["sideout"] = 0.35
    KH = DESIGN['head_k']
    xs = [-2.5, 0.0] + [float(x) for x in np.arange(10.0, HL - 1e-6, 10.0)] + [HL, HL + 3.0 * KH, HL + 4.8 * KH, HL + 6.0 * KH]
    nx = len(xs)
    # offsets per ring: waviness, then the bundle's centroid (straight strands) put back on the hair line exactly
    off = np.zeros((len(strands), nx, 2))
    for k, s_ in enumerate(strands):
        for j, x in enumerate(xs):
            xx = min(max(x, 0.0), HL)
            env = math.sin(math.pi * xx / HL) ** 0.5 if 0 < xx < HL else 0.0
            off[k, j] = (s_["y"] + env * s_["ay"] * math.sin(2 * math.pi * xx / s_["ly"] + s_["py"]),
                         s_["z"] + env * s_["az"] * math.sin(2 * math.pi * xx / s_["lz"] + s_["pz"]))
    straight = [k for k, s_ in enumerate(strands) if not s_["loose"] and not s_["sideout"]]
    mean = off[straight].mean(0)
    off -= mean[None]
    ns = 3
    for k, s_ in enumerate(strands):
        rings, uvs = [], []
        for j, x in enumerate(xs):
            y, z = off[k, j]
            u = min(max(x, 0.0), HL) / HL
            if s_["loose"]: z -= s_["loose"] * math.sin(math.pi * u)
            if s_["sideout"]: y += s_["sideout"] * math.sin(math.pi * u)
            y *= 1.0 + (TIPW / HW - 1.0) * min(1.0, max(0.0, x / HL))   # the ribbon narrows to the head's mortise
            if x > HL + 4.0 * KH: z += (0.45 if x < HL + 5.5 * KH else 2.2)   # up into the head's mortise behind the plate
            r = s_["d"] / 2
            ring = []
            for q in range(ns):
                a = s_["rot"] + 2 * math.pi * q / ns
                ring.append(vert((x, y + r * math.cos(a), z + r * math.sin(a)), (0, math.cos(a), math.sin(a))))
            rings.append(ring); uvs.append([(x / HL, k / len(strands))] * ns)
        loft(rings, "M_BowHair", uvs, caps=(True, True))
        if not s_["loose"] and not s_["sideout"]: STRAIGHT.extend(v for r in rings[1:-3] for v in r)
    HAIR.update(count=len(strands), layers=NL, per_layer=nper, d=d0, centroid_err=float(np.abs(off[straight].mean(0)).max()), xs=xs)


# ----------------------------------------------------------------------------------------------------------------- build
last = build_stick()
build_head(last)
build_frog()
button_end = build_button()
build_grip()
build_hair()
log(f"built: {len(BM.verts)} verts, {len(BM.faces)} faces")

# ------------------------------------------------------------------------------------------- mesh frame, normals, object
mtb = R1["mesh_to_bf"]
M_BF = Matrix([[mtb[c * 4 + r] for c in range(4)] for r in range(4)])          # mesh (m) -> BF (m), kept from round 1
M_INV = M_BF.inverted()
R_INV = M_INV.to_3x3()
bmesh.ops.recalc_face_normals(BM, faces=BM.faces[:])
bmesh.ops.triangulate(BM, faces=[f for f in BM.faces if len(f.verts) > 4])
me = bpy.data.meshes.new(f"SM_{KC}Bow")
# smooth vertex normals from smooth faces only (flat caps do not bend the sides); analytic normals where known
BM.normal_update()
vsum = {}
for f in BM.faces:
    if not f.smooth: continue
    n = f.normal * f.calc_area()
    for v in f.verts: vsum[v] = vsum.get(v, Vector()) + n
loop_n = []
for f in BM.faces:
    for l in f.loops:
        if not f.smooth: n = f.normal
        else: n = VN.get(l.vert) or vsum.get(l.vert, f.normal)
        loop_n.append(tuple((R_INV @ Vector(n)).normalized()))
BM.verts.index_update(); STRAIGHT_I = [v.index for v in STRAIGHT]
for v in BM.verts: v.co = M_INV @ (v.co * 0.001)
BM.to_mesh(me); BM.free()
me.normals_split_custom_set(loop_n)


def pmat(name, base, rough, metal=0.0, coat=0.0, aniso=0.0, sheen=0.0, film=0.0, sss=0.0):
    m = bpy.data.materials.new(name); m.use_nodes = True
    p = m.node_tree.nodes["Principled BSDF"]
    p.inputs["Base Color"].default_value = (*base, 1); p.inputs["Roughness"].default_value = rough; p.inputs["Metallic"].default_value = metal
    if coat: p.inputs["Coat Weight"].default_value = coat; p.inputs["Coat Roughness"].default_value = 0.08
    if aniso: p.inputs["Anisotropic"].default_value = aniso
    if sheen: p.inputs["Sheen Weight"].default_value = sheen
    if film: p.inputs["Thin Film Thickness"].default_value = film; p.inputs["Thin Film IOR"].default_value = 1.45
    if sss: p.inputs["Subsurface Weight"].default_value = sss; p.inputs["Subsurface Radius"].default_value = (0.4, 0.3, 0.2)
    return m, p


def grain(m, p, c0, c1, scale_v, scale_u, bump=0.0):
    nt = m.node_tree
    tc = nt.nodes.new("ShaderNodeTexCoord"); mp = nt.nodes.new("ShaderNodeMapping")
    mp.inputs["Scale"].default_value = (scale_u, scale_v, 1)
    nz = nt.nodes.new("ShaderNodeTexNoise"); nz.inputs["Scale"].default_value = 3.0; nz.inputs["Detail"].default_value = 6
    wv = nt.nodes.new("ShaderNodeTexWave"); wv.wave_type = "BANDS"; wv.bands_direction = "Y"
    wv.inputs["Scale"].default_value = 1.0; wv.inputs["Distortion"].default_value = 2.5; wv.inputs["Detail"].default_value = 5; wv.inputs["Detail Scale"].default_value = 2.0
    ramp = nt.nodes.new("ShaderNodeValToRGB"); ramp.color_ramp.elements[0].color = (*c0, 1); ramp.color_ramp.elements[1].color = (*c1, 1)
    nt.links.new(tc.outputs["UV"], mp.inputs["Vector"]); nt.links.new(mp.outputs["Vector"], wv.inputs["Vector"])
    nt.links.new(wv.outputs["Fac"], ramp.inputs["Fac"]); nt.links.new(ramp.outputs["Color"], p.inputs["Base Color"])
    if bump:
        bp = nt.nodes.new("ShaderNodeBump"); bp.inputs["Strength"].default_value = bump; bp.inputs["Distance"].default_value = 0.00002
        nt.links.new(wv.outputs["Fac"], bp.inputs["Height"]); nt.links.new(bp.outputs["Normal"], p.inputs["Normal"])


mats = {}
m, p = pmat("M_BowStick", (0.12, 0.04, 0.018), 0.35, coat=1.0); grain(m, p, (0.085, 0.028, 0.012), (0.15, 0.052, 0.022), 70.0, 0.12, 0.03); mats[m.name] = m
m, p = pmat("M_BowEbony", (0.006, 0.0055, 0.005), 0.32, coat=0.35); grain(m, p, (0.004, 0.0037, 0.0034), (0.011, 0.0098, 0.009), 18.0, 0.3, 0.01); mats[m.name] = m
m, p = pmat("M_BowMetal", (0.93, 0.92, 0.89), 0.16, metal=1.0); mats[m.name] = m
m, p = pmat("M_BowPearl", (0.75, 0.75, 0.72), 0.10, coat=1.0, film=420.0, sss=0.15)
nt = m.node_tree; nz = nt.nodes.new("ShaderNodeTexNoise"); nz.inputs["Scale"].default_value = 18.0; nz.inputs["Distortion"].default_value = 3.0
ramp = nt.nodes.new("ShaderNodeValToRGB"); ramp.color_ramp.elements[0].color = (0.52, 0.60, 0.66, 1); ramp.color_ramp.elements[1].color = (0.93, 0.86, 0.80, 1)
nt.links.new(nz.outputs["Fac"], ramp.inputs["Fac"]); nt.links.new(ramp.outputs["Color"], p.inputs["Base Color"])
th = nt.nodes.new("ShaderNodeMath"); th.operation = "MULTIPLY_ADD"; th.inputs[1].default_value = 700.0; th.inputs[2].default_value = 250.0
nt.links.new(nz.outputs["Fac"], th.inputs[0]); nt.links.new(th.outputs[0], p.inputs["Thin Film Thickness"]); mats[m.name] = m
m, p = pmat("M_BowLeather", (0.040, 0.020, 0.010), 0.62, sheen=0.15)
nt = m.node_tree; nz = nt.nodes.new("ShaderNodeTexNoise"); nz.inputs["Scale"].default_value = 900.0; nz.inputs["Detail"].default_value = 8
tc = nt.nodes.new("ShaderNodeTexCoord"); nt.links.new(tc.outputs["Object"], nz.inputs["Vector"])
bp = nt.nodes.new("ShaderNodeBump"); bp.inputs["Strength"].default_value = 1.0; bp.inputs["Distance"].default_value = 0.00008
nt.links.new(nz.outputs["Fac"], bp.inputs["Height"]); nt.links.new(bp.outputs["Normal"], p.inputs["Normal"]); mats[m.name] = m
m, p = pmat("M_BowTipPlate", (0.86, 0.82, 0.71), 0.28, coat=0.5, sss=0.2); mats[m.name] = m
m, p = pmat("M_BowHair", (0.86, 0.83, 0.74), 0.38, aniso=0.75, sheen=0.3, sss=0.25)
nt = m.node_tree; tg = nt.nodes.new("ShaderNodeTangent"); tg.direction_type = "UV_MAP"; tg.uv_map = "UVMap"
nt.links.new(tg.outputs["Tangent"], p.inputs["Tangent"])
nz = nt.nodes.new("ShaderNodeTexNoise"); nz.inputs["Scale"].default_value = 1.0; tc = nt.nodes.new("ShaderNodeTexCoord")
sep = nt.nodes.new("ShaderNodeSeparateXYZ"); nt.links.new(tc.outputs["UV"], sep.inputs[0])
cmb = nt.nodes.new("ShaderNodeCombineXYZ"); nt.links.new(sep.outputs["Y"], cmb.inputs["X"])
mul = nt.nodes.new("ShaderNodeVectorMath"); mul.operation = "SCALE"; mul.inputs["Scale"].default_value = 400.0
nt.links.new(cmb.outputs[0], mul.inputs[0]); nt.links.new(mul.outputs[0], nz.inputs["Vector"])
ramp = nt.nodes.new("ShaderNodeValToRGB"); ramp.color_ramp.elements[0].color = (0.70, 0.66, 0.56, 1); ramp.color_ramp.elements[1].color = (0.93, 0.91, 0.84, 1)
nt.links.new(nz.outputs["Fac"], ramp.inputs["Fac"]); nt.links.new(ramp.outputs["Color"], p.inputs["Base Color"]); mats[m.name] = m
for nm in MATS: me.materials.append(mats[nm])
bpy.ops.wm.read_factory_settings(use_empty=True) if False else None
for o in list(bpy.data.objects): bpy.data.objects.remove(o)
ob = bpy.data.objects.new(f"SM_{KC}Bow", me); bpy.context.scene.collection.objects.link(ob)
tris = sum(len(p.vertices) - 2 for p in me.polygons)
hair_tris = sum(len(p.vertices) - 2 for p in me.polygons if p.material_index == MI["M_BowHair"])
log(f"triangles {tris} (hair {hair_tris}, {HAIR['count']} strands in {HAIR['layers']} layers)")

# ------------------------------------------------------------------------------------------------------------------ spec
mesh_to_bf = [M_BF[r][c] for c in range(4) for r in range(4)]
mm = lambda p: [round(p[0] / 1000, 5), round(p[1] / 1000, 5), round(p[2] / 1000, 5)]
nv = lambda n: [round(c, 4) for c in Vector(n).normalized()]
stick = []
for x in np.arange(X_SE, X_HS + 1e-6, 5.0):
    stick.append([round(x / 1000, 5), round(zc(x) / 1000, 5), round(mean_radius(r_in(x), round_k(x)) / 1000, 5)])
# where the section is an octagon / round
sect, cur, x0 = [], None, X_SE
for x in np.arange(X_SE, X_HS + 0.01, 1.0):
    s_ = "octagon" if round_k(x) < 0.3 else ("round" if round_k(x) > 0.9 else "blend")
    if s_ != cur:
        if cur: sect.append([round(x0 / 1000, 4), round(x / 1000, 4), cur])
        cur, x0 = s_, x
sect.append([round(x0 / 1000, 4), round(X_HS / 1000, 4), cur])

# finger contacts on the geometry (BF mm -> m)
def stick_surf(x, ang_deg):
    """point on the stick's surface at x, at angle ang from +y towards +z (0 = thumb side, 90 = top, 180 = far side, 270 = under)"""
    a = math.radians(ang_deg); pts, nrm = oct_ring(r_in(x), round_k(x))
    k = int(round(a / (2 * math.pi) * NRING)) % NRING
    # exact on the profile: walk the ring for the point whose normal angle is nearest
    best = min(range(NRING), key=lambda j: abs((math.atan2(nrm[j][1], nrm[j][0]) - a + math.pi) % (2 * math.pi) - math.pi))
    py, ph = pts[best]; ny, nh = nrm[best]
    return (x, py, zc(x) + ph), (-dzc(x) * nh, ny, nh)


def cheek(x, z, sgn):
    hw = hw_frog(z); dh = (hw_frog(z + 0.05) - hw_frog(z - 0.05)) / 0.1
    return (x, sgn * hw, frog_z(z, x)), (0, sgn, -dh)


xe, ze = FROG["eye"]
z_thr = max((ZB + v * H_FROG for v in np.linspace(0.4, 0.95, 56)), key=lambda z: -x_front(z))   # deepest point of the throat
cont = {}
p_, n_ = (x_front(z_thr), 0.35 * hw_frog(z_thr), frog_z(z_thr, x_front(z_thr))), (0.8, 0.0, -0.6)
ps_, ns_ = stick_surf(FR_TOP_FRONT + 2.0 * KF, 285.0)
cont["thumb"] = dict(p=mm(p_), n=nv(n_), stick_p=mm(ps_), stick_n=nv(ns_),
                     note="bent thumb: tip in the frog's throat (the corner under the thumb projection), its side against the stick's underside just ahead of the frog (stick_p)")
if KIND == "cello":
    pi_, ni_ = stick_surf(X_L1 + 0.35 * DESIGN["lapping"], 145.0)
    cont["index"] = dict(p=mm(pi_), n=nv(ni_), note="index: the stick lies across the middle phalanx / PIP, far side and a little over the top, on the lapping (1/3 of it)")
    pm_, nm_ = cheek(-2.5 * KF - 0.0, ZB + 0.62 * H_FROG, -1)
    cont["middle"] = dict(p=mm(pm_), n=nv(nm_), note="middle: opposite the thumb, pad/2nd joint over the frog's front on the far cheek (just behind the ferrule)")
    pr_, nr_ = cheek(xe, ze, -1)
    cont["ring"] = dict(p=mm(pr_), n=nv(nr_), note="ring: over the frog's eye, far cheek")
    pp_, np_ = cheek(X_BACK + 0.26 * LF, ZB + 0.30 * H_FROG, -1)
    cont["pinky"] = dict(p=mm(pp_), n=nv(np_), note="pinky: far cheek of the frog low near the slide / heel (not on top of the stick)")
else:
    pi_, ni_ = stick_surf(X_L1 + 0.5 * DESIGN["lapping"], 135.0)
    cont["index"] = dict(p=mm(pi_), n=nv(ni_), note="index: contact between its first and second joint, far side over the top of the stick, middle of the lapping")
    pm_, nm_ = cheek(-3.5 * KF, ZB + 0.72 * H_FROG, -1)
    cont["middle"] = dict(p=mm(pm_), n=nv(nm_), note="middle: opposite the thumb, over the frog's front on the far cheek")
    pr_, nr_ = cheek(xe, ze, -1)
    cont["ring"] = dict(p=mm(pr_), n=nv(nr_), note="ring: on the frog's far cheek at the eye")
    pp_, np_ = stick_surf(X_BACK + 0.30 * LF, 100.0)
    cont["pinky"] = dict(p=mm(pp_), n=nv(np_), note="pinky: curved, tip on top of the stick above the frog's back half")

spec = {
    "kind": f"{KIND}_bow", "version": 2, "generator": "tools/musician/instruments/build_bow.py (round 2, procedural)",
    "mesh": f"T:/unreal/musician/instrument/{KIND}_bow/SM_{KC}Bow.fbx",
    "mesh_note": "procedural bow built in BF, stored in the round-1 mesh frame (mesh_to_bf unchanged from v1)",
    "mesh_to_bf": [round(v, 7) for v in mesh_to_bf],
    "unreal": {"static_mesh": f"/Game/Musician/Instruments/SM_{KC}Bow",
               "mesh_to_bf": [float("%.10g" % (v * (0.01 if k // 4 != 1 else -0.01) if k < 12 else v)) for k, v in enumerate(mesh_to_bf)],
               "note": "static mesh local (cm, Unreal axes: u = 100 * diag(1, -1, 1) * b) -> BF (m)",
               "slots": MATS,
               "hair_uv": "M_BowHair: UV0 u = fraction along the hair (0 at the hair start, 1 at the hair end; <0 / >1 inside the ferrule / head), v = strand index / count; rings every 10 mm"},
    "hair_length": round(HL / 1000, 5), "hair_width": HW / 1000, "hair_thickness": HT / 1000,
    "hair_start": [0, 0, 0], "hair_end": [round(HL / 1000, 5), 0, 0],
    "hair_line": [[round(HL / 1000 * k / 10, 5), 0, 0] for k in range(11)],
    "hair_note": "straight under tension; the strands' centroid line; the surface facing the strings is at z = -hair_thickness/2",
    "hair_width_at_head": round(TIPW / 1000, 5),
    "hair_width_note": "the strands fan from hair_width at the frog to hair_width_at_head where they enter the head (linear); hair_width stays the contact width at the frog",
    "hair_strands": {"count": HAIR["count"], "layers": HAIR["layers"], "diameter_mm": [round(DESIGN["strand"] * 0.88, 3), round(DESIGN["strand"] * 1.12, 3)], "loose": 4},
    "stick": stick,
    "stick_note": "[x, z, radius] in BF every 5 mm from the stick's end at the button to the head; radius = mean radius of the section (octagon: across flats * ~1.04)",
    "stick_section": {"ranges": sect, "across_flats_radius_note": "octagon: radius across the flats = d/2 of the taper; see build_bow.py r_in()",
                      "taper_mm": {"d_frog": DESIGN["d_frog"], "d_head": DESIGN["d_head"], "constant_to_x": round(TAPER0 / 1000, 4)}},
    "tip": mm(HEAD["point"]),
    "head": {"point": mm(HEAD["point"]), "chin": mm(HEAD["chin"]), "start_x": round(X_HS / 1000, 5), "underside_z": round(HEAD["underside"] / 1000, 5)},
    "frog": {
        "ferrule": mm((X_FER / 2, 0.0, (ZB + Z_FER) / 2)), "ferrule_x": [round(X_FER / 1000, 5), 0.0],
        "back": mm((X_BACK, 0.0, ZB + 0.5 * H_FROG)), "half_width": round((HB + T_BAND) / 1000, 5), "bottom_z": round(Z_OUT / 1000, 5),
        "top_z_front": round(Z_STICK_FROG(FR_TOP_FRONT) / 1000, 5), "front_top_x": round(FR_TOP_FRONT / 1000, 5),
        "eye": mm((xe, 0, ze)), "button_end": mm(button_end),
        "thumb": cont["thumb"]["p"], "index": cont["index"]["p"], "middle": cont["middle"]["p"], "ring": cont["ring"]["p"], "pinky": cont["pinky"]["p"],
        "contacts": cont,
        "contacts_note": ("finger contact places on the bow's surface (p, BF m) with the outward surface normal n; the motion layer should put "
                          "the finger skin on p (offset along n by nothing: p is on the surface). Franco-Belgian hold. "
                          + ("Cello: thumb bent in the frog's throat against the stick; index across its middle phalanx on the lapping; middle "
                             "opposite the thumb on the frog's front (far cheek); ring over the eye; pinky low on the far cheek near the slide."
                             if KIND == "cello" else
                             "Violin/viola: thumb bent at the frog's front corner against the stick; index between its first and second joint on "
                             "the lapping, over the top on the far side; middle opposite the thumb on the frog's front; ring at the eye; pinky "
                             "curved on top of the stick above the frog's back half.")),
    },
    "grip": {"leather_x": [round(X_L0 / 1000, 5), round(X_L1 / 1000, 5)], "lapping_x": [round(X_L1 / 1000, 5), round(X_W1 / 1000, 5)]},
    "balance_x": R1["balance_x"], "mass": R1["mass"],
    "length": round((HEAD["point"][0] - button_end[0]) / 1000, 4),
    "build": {"design": DESIGN, "camber_poly_mm": [float(c) for c in CAM], "triangles": tris, "hair_triangles": hair_tris},
}

# ---------------------------------------------------------------------------------------------------------------- checks
V = np.array([v.co[:] for v in me.vertices]); Mb = np.array(M_BF)
Vb = (V @ Mb[:3, :3].T + Mb[:3, 3]) * 1000.0                    # BF mm
mi = np.zeros(len(me.polygons), dtype=int); me.polygons.foreach_get("material_index", mi)
H = Vb[STRAIGHT_I]
errs = []
for x in HAIR["xs"][1:-3]:
    s_ = H[np.abs(H[:, 0] - x) < 1e-3]
    if len(s_): errs.append(float(np.abs(s_[:, 1:].mean(0)).max()))
hair_all = sorted({v for p in me.polygons if p.material_index == MI["M_BowHair"] for v in p.vertices})
HA = Vb[hair_all]
stick_v = sorted({v for p in me.polygons if p.material_index == MI["M_BowStick"] for v in p.vertices})
S_ = Vb[stick_v]; serr = []
sx = np.array([q[0] for q in stick]) * 1000; sz = np.array([q[1] for q in stick]) * 1000; sr = np.array([q[2] for q in stick]) * 1000
for x in stick_xs()[1:-1]:
    q = S_[np.abs(S_[:, 0] - x) < 1e-3]
    if len(q) != NRING: continue
    z, r = np.interp(x, sx, sz), np.interp(x, sx, sr)
    serr.append(abs(float(np.mean(np.hypot(q[:, 1], q[:, 2] - z))) - r))
spec["checks"] = {"hair_centroid_vs_line_mm_max": round(max(errs), 5), "hair_ring_stations": len(errs),
                  "hair_note": "centroid of the straight strands (all but the 3 loose and 1 bulging edge strand) at every ring vs the spec's hair line",
                  "stick_mean_radius_err_mm_max": round(max(serr), 5), "stick_rings_checked": len(serr), "stick_note": "mesh ring mean radius about the spec centre line vs spec radius (linear between the 5 mm samples)",
                  "hair_envelope_mm_straight_y_min_max_z_min": [round(float(H[:, 1].min()), 3), round(float(H[:, 1].max()), 3), round(float(H[(H[:, 0] > 5) & (H[:, 0] < HL - 5), 2].min()), 3)]}
log("checks", spec["checks"])
json.dump(spec, open(SPECF, "w"), indent=1)
log(f"spec -> {SPECF}; length {spec['length'] * 1000:.1f} mm, frog back {X_BACK:.1f}, bottom {Z_OUT:.2f}, half width {HB + T_BAND:.2f} mm")
bpy.ops.wm.save_as_mainfile(filepath=os.path.join(OUT, f"{KIND}_bow_built.blend"))
bpy.ops.object.select_all(action="DESELECT"); ob.select_set(True); bpy.context.view_layer.objects.active = ob
bpy.ops.export_scene.fbx(filepath=os.path.join(OUT, f"SM_{KC}Bow.fbx"), use_selection=True, object_types={"MESH"}, apply_unit_scale=True,
                         apply_scale_options="FBX_SCALE_ALL", mesh_smooth_type="FACE", use_mesh_modifiers=False, use_tspace=True,
                         axis_forward="-Z", axis_up="Y", embed_textures=False, path_mode="COPY", bake_anim=False, use_custom_props=False)
log("fbx written")

# ---------------------------------------------------------------------------------------------------------------- render
RD = opt("--render")
if RD:
    os.makedirs(RD, exist_ok=True)
    sce = bpy.context.scene
    sce.render.engine = "CYCLES"
    prefs = bpy.context.preferences.addons["cycles"].preferences
    for dt in ("OPTIX", "CUDA"):
        try:
            prefs.compute_device_type = dt; prefs.get_devices(); break
        except Exception: pass
    for d in prefs.devices: d.use = True
    sce.cycles.device = "GPU"; sce.cycles.samples = int(opt("--samples", "160")); sce.cycles.use_denoising = True
    sce.view_settings.view_transform = "AgX"; sce.view_settings.look = "AgX - Medium High Contrast"; sce.view_settings.exposure = -0.3
    sce.render.resolution_x, sce.render.resolution_y = 1400, 1050
    w = bpy.data.worlds.new("w"); sce.world = w; w.use_nodes = True
    w.node_tree.nodes["Background"].inputs[0].default_value = (0.30, 0.31, 0.33, 1); w.node_tree.nodes["Background"].inputs[1].default_value = 0.25
    TO_W = M_INV                                             # BF (m) -> mesh/world (m)
    def W(p): return TO_W @ Vector(p)
    def area(name, loc, tgt, size, energy):
        l = bpy.data.lights.new(name, "AREA"); l.size = size; l.energy = energy
        o = bpy.data.objects.new(name, l); sce.collection.objects.link(o)
        o.location = loc; d = (Vector(tgt) - Vector(loc)).normalized()
        o.rotation_euler = d.to_track_quat("-Z", "Y").to_euler(); return o
    floor = bpy.data.meshes.new("bg"); bmf = bmesh.new()
    cam = bpy.data.objects.new("cam", bpy.data.cameras.new("cam")); sce.collection.objects.link(cam); sce.camera = cam
    cam.data.lens = 70; cam.data.sensor_width = 36
    k = KF
    xm = HL / 2
    VIEWS = {   # name: (target BF mm, camera direction FROM target (BF), field width mm, up BF)
        "frog_thumb": ((-18 * k, 0, 8 * k), (0.35, 1.0, 0.25), 75 * k, (0, 0, 1)),
        "frog_far": ((-18 * k, 0, 8 * k), (0.35, -1.0, 0.3), 75 * k, (0, 0, 1)),
        "frog_under": ((-18 * k, 0, 2 * k), (0.25, 0.35, -1.0), 70 * k, (1, 0, 0)),
        "frog_q34": ((-10 * k, 0, 9 * k), (1.0, 0.8, -0.35), 70 * k, (0, 0, 1)),
        "ferrule": ((0, 0, 0.5), (1.0, 0.45, -0.25), 26 * k, (0, 0, 1)),
        "button": ((X_BTN + 10, 0, zc(X_SE)), (0.2, 1.0, 0.3), 45, (0, 0, 1)),
        "grip": (((X_L0 + X_W1) / 2, 0, zc(X_L1)), (0.0, 1.0, 0.35), 70, (0, 0, 1)),
        "head": ((HL + 0 * k, 0, 11 * k), (0.15, 1.0, 0.1), 55 * k, (0, 0, 1)),
        "head_face": ((HL + 7 * k, 0, 12 * k), (1.0, 0.55, 0.15), 42 * k, (0, 0, 1)),
        "hair_close": ((xm, 0, 0), (0.25, 0.5, -1.0), 20, (1, 0, 0)),
        "hair_end": ((HL - 4, 0, 2), (-0.3, 0.8, -0.45), 26, (0, 0, 1)),
        "full": ((xm - 30, 0, 12), (0, 1, 0), 820, (0, 0, 1)),
    }
    want = opt("--views", ",".join(VIEWS)).split(",")
    R3 = TO_W.to_3x3()
    lights = []
    for name in want:
        tgt, d, fw, up = VIEWS[name]
        for l in lights: bpy.data.objects.remove(l)
        tw = W([c / 1000 for c in tgt]); dw = (R3 @ Vector(d)).normalized(); upw = (R3 @ Vector(up)).normalized()
        dist = fw / 1000 * cam.data.lens / 36
        cam.location = tw + dw * dist
        zc_ = dw; xc = upw.cross(zc_).normalized(); yc = zc_.cross(xc)
        cam.matrix_world = Matrix.Translation(cam.location) @ Matrix((xc, yc, zc_)).transposed().to_4x4()
        cam.data.clip_start = dist * 0.05; cam.data.clip_end = 10
        s = max(dist, 0.05)
        lights = [area("key", tw + (dw + xc * 0.9 + yc * 0.9).normalized() * s * 3, tw, s * 1.2, 22 * s * s * 9),
                  area("fill", tw + (dw - xc * 1.2 + yc * 0.2).normalized() * s * 3, tw, s * 2.5, 6 * s * s * 9),
                  area("rim", tw + (-dw + yc * 0.8).normalized() * s * 3, tw, s * 0.8, 18 * s * s * 9)]
        sce.render.filepath = os.path.join(RD, f"{KIND}_bow_{name}.png")
        bpy.ops.render.render(write_still=True)
        log("rendered", sce.render.filepath)

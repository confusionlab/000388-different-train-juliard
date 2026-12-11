"""[look r3] Photoreal hand detail textures in the MetaHuman body UV layout (all four players share it).

    T:/dt-work/venv/Scripts/python.exe tools/unreal/look/hand_tex.py [--preview] [--out T:/unreal/musician/look/hands]
in : hand_geo.npz + hand_bones.json (bl_hand_bake.py: rest-pose position / normal per texel of the body UV band v in [0, 0.5], 8192 x 4096)
out: T_LK_Hand_BC.png  RGB = albedo multiplier / 2 (linear, 0.5 = unchanged), A = nail plate mask
     T_LK_Hand_N.png   tangent-space detail normal (DirectX / Unreal convention, rows downward)
     T_LK_Hand_M.png   R = roughness multiplier / 2, G = cavity (1 = open skin), B = subsurface (opacity) multiplier, A = white mix (nail free edge)
     + hand_tex.json (parameters, measured nail sizes) and *_preview.jpg
Everything is built in finger coordinates (hand_coords.py): mm along the finger from the MCP joint, mm from the fingertip, angle round
the bone (0 = nail side), so it follows each finger whatever the UV stretch. Features (sizes for an adult hand, scaled by the finger):
nail plate with lunula, free edge, onychodermal band, cuticle / eponychium and lateral folds (plate glossier, raised 0.1 mm); dorsal
knuckle wrinkles (concentric, broken) and pigment at MCP / PIP / DIP; palmar flexion creases (DIP single, PIP and base double), palm
creases (distal / proximal transverse, thenar, wrist) plus minor lines; fingerprint ridges on the pads (0.48 mm); dorsal veins and
extensor tendons; rhombic skin furrows; redder fingertips and palm, drier knuckles; less subsurface scattering in the thin fingers."""
import json, os, sys, time
import numpy as np
import cv2
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import hand_coords as HC
A = sys.argv[1:]
def opt(k, d): return type(d)(A[A.index(k) + 1]) if k in A else d
OUT = opt("--out", "T:/unreal/musician/look/hands")
PREVIEW = "--preview" in A
# feature strengths (all in one place for tuning)
P = dict(nail_len=0.56, nail_halfwidth=0.74, nail_raise=0.10, free_edge=0.9, lunula=[3.2, 1.6, 1.3, 0.9, 0.5],
         wr_depth=0.075, wr_sigma=0.13, crease_depth=0.22, crease_sigma=0.42, palm_depth=0.34, palm_sigma=0.62, minor_depth=0.035,
         print_amp=0.010, print_pitch=0.48, furrow_amp=0.012, furrow_pitch=0.75, vein_h=0.16, vein_w=2.3, tendon_h=0.14, tendon_w=2.6,
         knuckle_col={"MCP": [0.95, 0.88, 0.87], "PIP": [0.90, 0.80, 0.80], "DIP": [0.93, 0.85, 0.85]},
         nail_col=[1.10, 0.97, 1.02], lunula_col=[1.22, 1.17, 1.15], cuticle_col=[0.95, 0.84, 0.85], fold_col=[0.97, 0.88, 0.89],
         tip_col=[1.00, 0.90, 0.92], palm_col=[1.03, 0.95, 0.93], vein_col=[0.96, 0.975, 1.025], crease_col=[0.92, 0.86, 0.86],
         rough_nail=0.45, rough_knuckle=1.18, rough_cuticle=1.12, rough_pad=0.92, sss_finger=0.78, sss_nail=0.6)
t0 = time.time()
geo, B = HC.load(OUT)
R, info = HC.coords(geo, B)
cov = geo["cov"]; Hh, W = cov.shape
pos = geo["pos"][cov].astype(np.float64) * 1000.0            # mm
nrm = geo["nrm"][cov].astype(np.float64)
scl = np.maximum(geo["scl"][cov].astype(np.float64), 0.03)
hwt = geo["hw"][cov].astype(np.float64)
n = len(pos)
f, side, a, aj, tip, th, c, rad = R["finger"], R["side"], R["a"], R["aj"], R["tip"], R["th"], R["c"], R["rad"]
cth = np.cos(th)
print("coords", n, "texels", round(time.time() - t0, 1), "s")


# ---------------------------------------------------------------- noise (3D, on the rest-pose position in mm: no UV seams)
def _h(ix, iy, iz, seed):
    h = (ix.astype(np.int64) * 73856093) ^ (iy.astype(np.int64) * 19349663) ^ (iz.astype(np.int64) * 83492791) ^ (seed * 2654435761)
    h = (h ^ (h >> 13)) * 1274126177
    return ((h ^ (h >> 16)) & 0xFFFFFF) / float(0xFFFFFF)


def vnoise(p, seed=0):
    i = np.floor(p).astype(np.int64); fr = p - i; u = fr * fr * (3 - 2 * fr)
    out = 0.0
    for dx in (0, 1):
        for dy in (0, 1):
            for dz in (0, 1):
                w = (u[:, 0] if dx else 1 - u[:, 0]) * (u[:, 1] if dy else 1 - u[:, 1]) * (u[:, 2] if dz else 1 - u[:, 2])
                out = out + w * _h(i[:, 0] + dx, i[:, 1] + dy, i[:, 2] + dz, seed)
    return out * 2 - 1


def fbm(p, scale, octaves=3, seed=0):
    s, amp, tot, out = 1.0 / scale, 1.0, 0.0, 0.0
    for o in range(octaves):
        out = out + amp * vnoise(p * s, seed + o * 17); tot += amp; s *= 2.03; amp *= 0.5
    return out / tot


def ss(e0, e1, x):
    t = np.clip((x - e0) / (e1 - e0), 0, 1); return t * t * (3 - 2 * t)


def groove(d, sigma): return np.exp(-(d / sigma) ** 2)


# ---------------------------------------------------------------- accumulators
height = np.zeros(n)                    # mm (+ = raised)
col = np.ones((n, 3))                   # albedo multiplier
rough = np.ones(n); cav = np.ones(n); sss = np.ones(n); white = np.zeros(n); nailm = np.zeros(n)
creasew = np.zeros(n)                   # crease interior weight (colour + cavity)


def tint(mask, rgb):
    global col
    col = col * (1 + mask[:, None] * (np.array(rgb)[None] - 1))


finfo = {s: info[s]["fingers"] for s in "lr"}
J1 = np.zeros(n); J2 = np.zeros(n); TIP = np.zeros(n); RADD = np.full(n, 7.0)
for si, s in enumerate("lr"):
    for fi, fn in enumerate(HC.FING):
        m = (side == si) & (f == fi)
        if not m.any(): continue
        jm = finfo[s][fn]["joints_mm"]; J1[m] = jm[1]; J2[m] = jm[2]; TIP[m] = finfo[s][fn]["tip_mm"]
        # finger radius at the distal phalanx (median), for the nail width
        md = m & (a > jm[2]) & (tip > 4)
        RADD[m] = np.median(rad[md]) if md.any() else 7.0
fing = f >= 0
dorsal_w = ss(-0.2, 0.35, cth)           # nail / back side of the finger
palmar_w = ss(-0.2, -0.6, cth)
seed_f = (side * 5 + np.maximum(f, 0)).astype(np.float64)

# ---------------------------------------------------------------- nails
Ld = np.maximum(TIP - J2, 1.0)
nail_len = P["nail_len"] * Ld                                     # visible plate incl. free edge, from the tip
hw_n = P["nail_halfwidth"] * RADD                                 # arc half-width
u = tip                                                           # mm from the fingertip along the finger
on_d = fing & (a > J2 - 2)
u0 = 0.35                                                          # plate ends just short of the tip seen from above (short nails)
lat = np.sin(th) * rad                                             # linear mm across the finger seen from above (top view)
facing = ss(0.15, 0.45, cth) * ss(-0.2, 0.2, np.cos(th) * rad - 0.25 * RADD)   # on the dorsal face, above the axis
hw_u = hw_n * (0.86 + 0.14 * ss(nail_len, 0.4 * nail_len, u))     # slightly narrower at the proximal end
cl = lat                                                           # nail / cuticle / fold work in the top-view frame
cn = np.clip(cl / np.maximum(hw_u, 1e-3), -1.5, 1.5)
u_prox = nail_len - 0.22 * nail_len * cn ** 2                      # cuticle arc, convex towards the knuckle
d_lat = hw_u - np.abs(cl)
d_prox = u_prox - u
d_dist = u - u0
sd = np.minimum(np.minimum(d_lat, d_prox), d_dist)                 # signed distance inside the plate (mm, approx.)
plate = np.where(on_d, ss(-0.12, 0.12, sd) * facing, 0.0)
nailm = plate
# lunula (pale half moon at the proximal end), size per finger
lun = np.array(P["lunula"])[np.clip(f, 0, 4)]
lun_edge = u_prox - lun * np.sqrt(np.clip(1 - (cn / 0.78) ** 2, 0, 1))      # convex towards the tip
lunm = plate * ss(-0.15, 0.25, u - lun_edge) * ss(0.95, 0.6, np.abs(cn)) * (lun > 0)
fe = P["free_edge"]
freem = plate * ss(u0 + fe + 0.12, u0 + fe - 0.12, u)              # free edge (off-white)
onyx = plate * groove(u - (u0 + fe + 0.35), 0.3) * 0.6            # onychodermal band (pink-white line under the edge)
nb_noise = fbm(pos, 1.2, 2, 3)
streak = 0.5 + 0.5 * np.sin(cl / 0.45 * 2 * np.pi + 2.0 * fbm(pos, 3.0, 2, 5))   # faint longitudinal ridges
tint(plate, P["nail_col"])
tint(plate * (0.04 + 0.03 * nb_noise), [1.0, 1.0, 1.0])
tint(lunm, P["lunula_col"])
tint(onyx, [1.10, 1.06, 1.05])
white = np.maximum(white, freem * 0.85)
# cuticle / eponychium: band proximal to the plate, and the lateral folds beside it
cut = on_d * ss(0.0, 0.25, -d_prox) * ss(1.6, 0.6, -d_prox) * ss(1.2, 0.8, np.abs(cn))
fold = on_d * ss(0.0, 0.3, -d_lat) * ss(1.5, 0.5, -d_lat) * ss(u_prox + 1.0, u_prox - 0.5, u) * ss(0.0, 0.8, u - u0) * (cth > -0.5)
tint(np.clip(cut, 0, 1), P["cuticle_col"]); tint(np.clip(fold, 0, 1) * 0.8, P["fold_col"])
# height: raised plate with a groove along the lateral folds and a soft eponychium lip overlapping its root
height += plate * P["nail_raise"] + plate * streak * 0.006
height -= on_d * groove(d_lat + 0.05, 0.16) * 0.07 * ss(u0 - 0.2, u0 + 0.8, u) * (u < u_prox + 0.3) * (cth > -0.3)
height += cut * 0.06 - on_d * groove(d_prox + 0.05, 0.12) * 0.06 * (np.abs(cn) < 1.05)
height -= freem * ss(u0 + 0.25, u0, u) * 0.03
rough = rough * (1 + plate * (P["rough_nail"] - 1)) * (1 + np.clip(cut + fold, 0, 1) * (P["rough_cuticle"] - 1))
sss = sss * (1 + plate * (P["sss_nail"] - 1))
cav = cav * (1 - 0.35 * on_d * groove(d_lat + 0.05, 0.2) * (u < u_prox) * (cth > -0.3)) * (1 - 0.3 * on_d * groove(d_prox, 0.15) * (np.abs(cn) < 1))
print("nails", round(time.time() - t0, 1), "s")

# ---------------------------------------------------------------- dorsal knuckle wrinkles (PIP, DIP on the fingers, IP / MCP on the thumb)
def wrinkles(pp, da, cc, Ea, Ecx, nl, seed):
    """transverse, bent, broken lines of different lengths across a joint (not closed rings); returns 0..1 groove weight"""
    hsum = np.zeros(len(da)); rng_ = np.random.default_rng(seed)
    for k in range(nl):
        off = (k / max(nl - 1, 1) * 2 - 1) * Ea * rng_.uniform(0.8, 1.0)            # line position across the joint
        bend = rng_.uniform(0.2, 0.6) * Ea * (1 if off >= 0 else 0.5)             # ends bend towards the tip
        half = Ecx * rng_.uniform(0.5, 1.0) * (1 - 0.45 * abs(off) / Ea)            # central lines are the longest
        q = (cc - rng_.normal(0, 0.12) * Ecx) / np.maximum(half, 0.5)
        d = da - off - bend * q ** 2 + 0.15 * fbm(pp, 1.5, 2, seed + k)
        broken = ss(-0.25, 0.25, fbm(pp + 31 * k, 1.4, 2, seed + 7 * k) + 0.3)
        amp = rng_.uniform(0.55, 1.0) * (1 - 0.35 * abs(off) / Ea)
        hsum = np.maximum(hsum, groove(d, P["wr_sigma"] * rng_.uniform(0.85, 1.35)) * broken * amp * ss(1.0, 0.65, np.abs(q)))
    return hsum * ss(1.3, 1.0, np.abs(da) / Ea)


def knuckle(mask, jpos, Ea, Ec, nl, depth, colname, seed):
    global height, creasew, col
    ix = np.where(mask & (dorsal_w > 0))[0]
    out = np.zeros(n)
    if not len(ix): return out
    pp = pos[ix]; da = a[ix] - jpos[ix]; cc = c[ix]; Ecx = Ec[ix]; w = dorsal_w[ix]
    hz = wrinkles(pp, da, cc, Ea, Ecx, nl, seed) * ss(1.25, 0.95, np.abs(cc) / Ecx) * w
    height[ix] -= hz * depth
    creasew[ix] = np.maximum(creasew[ix], hz * 0.4)
    pig = w * ss(1.25, 0.15, np.sqrt((da / (Ea * 1.15)) ** 2 + (cc / (Ecx * 0.9)) ** 2)) * (0.75 + 0.25 * fbm(pp, 2.0, 2, seed + 3))
    col[ix] = col[ix] * (1 + pig[:, None] * (np.array(P["knuckle_col"][colname])[None] - 1))
    out[ix] = pig
    return out


long_ = fing & (f > 0)
pig = np.zeros(n); pig2 = np.zeros(n); pig3 = np.zeros(n); pig4 = np.zeros(n)
for si in (0, 1):
    for fi in range(1, 5):
        sel = (side == si) & (f == fi)
        pig += knuckle(sel & (np.abs(a - J1) < 9), J1, 3.4, 1.0 * RADD, 9, P["wr_depth"] * 1.25, "PIP", 11 + 10 * fi + si)
        pig2 += knuckle(sel & (np.abs(a - J2) < 6), J2, 2.2, 0.95 * RADD, 5, P["wr_depth"], "DIP", 211 + 10 * fi + si)
    sel = (side == si) & (f == 0)
    pig3 += knuckle(sel & (np.abs(a - J2) < 7), J2, 2.8, 1.0 * RADD, 7, P["wr_depth"] * 1.1, "DIP", 37 + si)
    pig4 += knuckle(sel & (np.abs(a - J1) < 9), J1, 4.0, 1.0 * RADD, 5, P["wr_depth"] * 0.7, "MCP", 41 + si)
rough = rough * (1 + np.clip(pig + pig2 + pig3 + pig4, 0, 1) * (P["rough_knuckle"] - 1))
# MCP knuckles of the long fingers (on the back of the hand: 3D frame at each MCP head)
for si, s in enumerate("lr"):
    nh = np.array(info[s]["dorsal"])
    for fn in HC.FING[1:]:
        h1 = np.array(B[f"{fn}_01_{s}"]["head"]) * 1000; h2 = np.array(B[f"{fn}_02_{s}"]["head"]) * 1000
        ax = HC.unit(h2 - h1); acr = HC.unit(np.cross(ax, nh))
        rel = pos - h1
        m = (side == si) & (np.abs(rel @ ax) < 14) & (np.abs(rel @ acr) < 13) & ((nrm @ nh) > 0.25)
        da = rel[m] @ ax + 1.5; dc = rel[m] @ acr
        e = np.sqrt((da / 5.0) ** 2 + (dc / 8.5) ** 2)
        hs = wrinkles(pos[m], da, dc, 4.5, np.full(m.sum(), 8.0), 6, 51 + 3 * si + HC.FING.index(fn)) * ss(1.2, 0.9, np.abs(dc) / 8.0) * 0.8
        height[m] -= hs * P["wr_depth"] * 0.8; creasew[m] = np.maximum(creasew[m], hs * 0.35)
        pg = ss(1.3, 0.2, e) * (0.7 + 0.3 * fbm(pos[m], 2.0, 2, 57))
        cm = col[m] * (1 + pg[:, None] * (np.array(P["knuckle_col"]["MCP"])[None] - 1)); col[m] = cm
        rough[m] *= 1 + pg * (P["rough_knuckle"] - 1) * 0.8
        height[m] += ss(1.4, 0.0, np.sqrt((da / 7) ** 2 + (dc / 7) ** 2)) * 0.0     # (the knuckle bump is in the mesh)
print("knuckles", round(time.time() - t0, 1), "s")

# ---------------------------------------------------------------- palmar flexion creases on the fingers
def flexion(mask, apos, depth, sigma, seed):
    global height, creasew
    ix = np.where(mask & (palmar_w > 0))[0]
    if not len(ix): return
    w = palmar_w[ix] * ss(1.15, 0.8, np.abs(np.angle(np.exp(1j * (th[ix] - np.pi)))) / (np.pi / 2))   # across the palmar side, fading to the sides
    d = a[ix] - apos[ix] - 0.25 * fbm(pos[ix], 3.0, 2, seed)
    hz = groove(d, sigma * (0.8 + 0.4 * (0.5 + 0.5 * fbm(pos[ix], 4.0, 1, seed + 5)))) * w * (0.6 + 0.4 * (0.5 + 0.5 * fbm(pos[ix], 3.0, 2, seed + 9)))
    height[ix] -= hz * depth; creasew[ix] = np.maximum(creasew[ix], hz * 0.8)


for fm, jpos, k_ in ((long_, J2 - 0.8, 0.8), (long_, J1 - 1.7, 1.0), (long_, J1 + 0.5, 0.45), (long_, 0.42 * J1 + 1.3, 1.0), (long_, 0.42 * J1 - 0.7, 0.4),
                     ((f == 0), J2 - 0.5, 1.0), ((f == 0), J1 - 1.4, 0.8), ((f == 0), J1 + 0.7, 0.4)):
    flexion(fm & fing & (np.abs(a - jpos) < 3), jpos, P["crease_depth"] * k_, P["crease_sigma"] * (0.7 + 0.3 * k_), int(jpos.max() * 7) % 97)
# finger pads: whorl / loop ridges + redness
pad_c = J2 + 0.55 * (TIP - J2)
dpa = a - pad_c; dpc = np.angle(np.exp(1j * (th - np.pi))) * rad
padw = fing * palmar_w * ss(1.0, 0.6, np.sqrt((dpa / (0.48 * Ld)) ** 2 + (dpc / (0.9 * RADD)) ** 2))
rr = np.sqrt((dpa * 1.25) ** 2 + dpc ** 2) + 0.6 * fbm(pos, 2.0, 2, 71)
height += padw * P["print_amp"] * np.sin(rr / P["print_pitch"] * 2 * np.pi)
# ridges also on the other phalanges' palmar side (straighter, weaker)
height += fing * palmar_w * (1 - padw) * 0.5 * P["print_amp"] * np.sin((a * 0.9 + 0.3 * dpc + 0.8 * fbm(pos, 2.5, 2, 73)) / P["print_pitch"] * 2 * np.pi)
rough = rough * (1 + padw * (P["rough_pad"] - 1))
tint(fing * ss(14, 3, tip) * (0.6 + 0.4 * palmar_w), P["tip_col"])
print("flexion", round(time.time() - t0, 1), "s")

# ---------------------------------------------------------------- palm and wrist creases (hand-plane coordinates)
hx, hy = R["hx"], R["hy"]
palm = (~fing) & (R["dors"] < -0.15)
palmw = ss(-0.15, -0.45, R["dors"]) * (~fing)
tint(palmw, P["palm_col"])


def polyline_dist(px, py, pts):
    d = np.full(len(px), np.inf); t_ = np.zeros(len(px)); L = 0.0; tot = sum(np.linalg.norm(np.subtract(pts[i + 1], pts[i])) for i in range(len(pts) - 1))
    for i in range(len(pts) - 1):
        ax_, ay_ = pts[i]; bx_, by_ = pts[i + 1]; vx, vy = bx_ - ax_, by_ - ay_; ll = vx * vx + vy * vy
        t = np.clip(((px - ax_) * vx + (py - ay_) * vy) / ll, 0, 1)
        dd = np.hypot(px - ax_ - t * vx, py - ay_ - t * vy)
        b = dd < d; d[b] = dd[b]; t_[b] = (L + t[b] * np.sqrt(ll)) / tot
        L += np.sqrt(ll)
    return d, t_


def spline(pts, k=24):
    pts = np.array(pts, float); out = []
    for i in range(len(pts) - 1):
        p0 = pts[max(i - 1, 0)]; p1 = pts[i]; p2 = pts[i + 1]; p3 = pts[min(i + 2, len(pts) - 1)]
        for t in np.linspace(0, 1, k, endpoint=False):
            t2, t3 = t * t, t * t * t
            out.append(0.5 * ((2 * p1) + (-p0 + p2) * t + (2 * p0 - 5 * p1 + 4 * p2 - p3) * t2 + (-p0 + 3 * p1 - 3 * p2 + p3) * t3))
    out.append(pts[-1]); return [tuple(p) for p in out]


rng = np.random.default_rng(7)
for si, s in enumerate("lr"):
    m = np.where((side == si) & palm)[0]
    if not len(m): continue
    fwd = np.array(info[s]["fwd"]); acr = np.array(info[s]["across"]); wr = np.array(B[f"hand_{s}"]["head"]) * 1000
    def hp(bn): q = np.array(B[bn]["head"]) * 1000 - wr; return np.array([q @ fwd, q @ acr])
    I, M_, Rg, Pk = hp(f"index_01_{s}"), hp(f"middle_01_{s}"), hp(f"ring_01_{s}"), hp(f"pinky_01_{s}")
    T1, T2 = hp(f"thumb_01_{s}"), hp(f"thumb_02_{s}")
    ul = Pk[1] - 9.0                                         # ulnar edge
    rad_e = I[1] + 9.0                                        # radial edge
    heart = spline([(Pk[0] - 16, ul - 2), (Rg[0] - 15, Rg[1]), (M_[0] - 12, M_[1] + 1), ((I[0] + M_[0]) / 2 - 4, (I[1] + M_[1]) / 2 + 1)])
    R0 = (I[0] - 21, rad_e - 1)
    head = spline([R0, (M_[0] - 31, M_[1] + 2), (Rg[0] - 38, Rg[1] - 2), (Pk[0] - 45, ul + 6)])
    life = spline([R0, (T2[0] - 4, (T2[1] + M_[1]) / 2 + 2), ((T1[0] + 14), M_[1] + 6), (6, M_[1] + 2)])
    wrist1 = spline([(1.5, ul - 4), (2.5, M_[1]), (1.0, rad_e + 4)])
    wrist2 = spline([(-7, ul - 4), (-6, M_[1]), (-7.5, rad_e + 4)])
    px, py = hx[m], hy[m]
    warp = 0.6 * fbm(pos[m], 4.0, 2, 81 + si)
    for pts, dep, sig, fade_end in ((heart, 1.0, 1.0, True), (head, 0.9, 1.0, True), (life, 1.0, 1.1, True), (wrist1, 0.6, 0.8, False), (wrist2, 0.45, 0.7, False)):
        d, t = polyline_dist(px + warp, py + warp * 0.5, pts)
        endf = ss(0.0, 0.12, t) * ss(1.0, 0.85, t) if fade_end else 1.0
        hz = groove(d, P["palm_sigma"] * sig * (0.75 + 0.5 * (0.5 + 0.5 * fbm(pos[m], 6.0, 2, 83)))) * endf * palmw[m] * (0.55 + 0.45 * (0.5 + 0.5 * fbm(pos[m], 5.0, 2, 87)))
        height[m] -= hz * P["palm_depth"] * dep; creasew[m] = np.maximum(creasew[m], hz)
    # minor creases: short random arcs, mostly parallel to the main lines
    hs = np.zeros(len(m))
    for k in range(45):
        cx = rng.uniform(min(Pk[0], I[0]) - 48, max(Pk[0], I[0]) - 4); cy = rng.uniform(ul, rad_e)
        ang = rng.normal(0.25 if rng.random() < 0.6 else 1.2, 0.35); L = rng.uniform(6, 18)
        dx, dy = np.cos(ang) * L / 2, np.sin(ang) * L / 2; bow = rng.normal(0, 2.5)
        pts = spline([(cx - dy * 0 - dx, cy - dy), (cx + bow * np.sin(ang), cy - bow * np.cos(ang)), (cx + dx, cy + dy)], 8)
        d, t = polyline_dist(px + warp * 0.4, py, pts)
        hs = np.maximum(hs, groove(d, 0.2) * ss(0, 0.3, t) * ss(1, 0.7, t) * ss(1, 0.8, t) * rng.uniform(0.4, 1.0))
    height[m] -= hs * P["minor_depth"] * palmw[m]; creasew[m] = np.maximum(creasew[m], hs * 0.5 * palmw[m])
    rflow = (px * 0.35 + py * 0.94) + 1.5 * fbm(pos[m], 8.0, 2, 89)
    height[m] += palmw[m] * 0.6 * P["print_amp"] * np.sin(rflow / P["print_pitch"] * 2 * np.pi)
    # thenar / hypothenar mottling redness
    tint_m = (0.5 + 0.5 * fbm(pos[m], 6.0, 2, 91)) * palmw[m] * 0.6
    col[m] = col[m] * (1 + tint_m[:, None] * (np.array([1.02, 0.93, 0.94])[None] - 1))
print("palm", round(time.time() - t0, 1), "s")

# ---------------------------------------------------------------- back of the hand: veins, tendons
for si, s in enumerate("lr"):
    nh = np.array(info[s]["dorsal"]); fwd = np.array(info[s]["fwd"]); acr = np.array(info[s]["across"]); wr = np.array(B[f"hand_{s}"]["head"]) * 1000
    m = np.where((side == si) & (~fing) & (R["dors"] > 0.1))[0]
    if not len(m): continue
    dw = ss(0.1, 0.5, R["dors"][m])
    def hp(bn): q = np.array(B[bn]["head"]) * 1000 - wr; return np.array([q @ fwd, q @ acr])
    mc = [hp(f"{fn}_01_{s}") for fn in HC.FING[1:]]
    px, py = hx[m], hy[m]
    warp = 0.9 * fbm(pos[m], 6.0, 2, 101 + si)
    vh = np.zeros(len(m)); th_ = np.zeros(len(m))
    # extensor tendons: wrist centre -> each MCP head
    for k, q in enumerate(mc):
        d, t = polyline_dist(px, py, spline([(6, mc[1][1] + (q[1] - mc[1][1]) * 0.35), (q[0] * 0.55, q[1] * 0.85 + mc[1][1] * 0.15), (q[0] - 6, q[1])], 8))
        th_ = np.maximum(th_, np.exp(-(d / P["tendon_w"]) ** 2) * ss(0.05, 0.35, t) * ss(1.0, 0.8, t) * (0.6 if k == 3 else 1.0))
    # veins: from the webs (between MCP heads) proximally, merging into an arch and two wrist trunks
    webs = [((mc[i][0] + mc[i + 1][0]) / 2 - 7, (mc[i][1] + mc[i + 1][1]) / 2) for i in range(3)]
    arch_x = np.mean([w_[0] for w_ in webs]) - 22
    rad_tr = (2, mc[0][1] + 10); uln_tr = (3, mc[3][1] - 6)
    paths = [[webs[0], (webs[0][0] - 12, webs[0][1] + 2), (arch_x, mc[0][1] + 3), rad_tr],
             [webs[1], (webs[1][0] - 14, webs[1][1] - 1), (arch_x - 2, (mc[1][1] + mc[2][1]) / 2), (arch_x - 14, mc[1][1] - 2), uln_tr],
             [webs[2], (webs[2][0] - 10, webs[2][1] - 2), (arch_x + 2, mc[3][1] - 2), uln_tr],
             [(arch_x, mc[0][1] + 3), (arch_x - 3, mc[1][1] + 2), (arch_x - 2, (mc[1][1] + mc[2][1]) / 2)]]
    for k, pth in enumerate(paths):
        d, t = polyline_dist(px + warp, py + 0.6 * warp, spline(pth, 10))
        vh = np.maximum(vh, np.exp(-(d / P["vein_w"]) ** 2) * (0.75 + 0.25 * np.sin(t * 9 + k)) * ss(0.0, 0.06, t))
    fade = ss(-4, 4, px) * ss(mc[1][0] + 2, mc[1][0] - 10, px)
    height[m] += (vh * P["vein_h"] + th_ * P["tendon_h"]) * dw * fade
    vt = vh * dw * fade
    col[m] = col[m] * (1 + vt[:, None] * (np.array(P["vein_col"])[None] - 1))
print("veins", round(time.time() - t0, 1), "s")

# ---------------------------------------------------------------- skin furrows (rhombic micro relief) + colour mottle, everywhere on the hand
dorsal_any = np.where(fing, dorsal_w, ss(0.0, 0.4, R["dors"]))
ua = np.where(fing, a, hx); uc = np.where(fing, c, hy)
wp = 1.2 * fbm(pos, 3.0, 2, 121)
f1 = 1 - np.abs(np.sin(((0.82 * ua + 0.57 * uc) + wp) / P["furrow_pitch"] * np.pi))
f2 = 1 - np.abs(np.sin(((0.82 * ua - 0.57 * uc) + wp * 0.7) / (P["furrow_pitch"] * 1.13) * np.pi))
furrow = (f1 ** 6 * ss(-0.3, 0.4, fbm(pos, 2.0, 2, 123)) + f2 ** 6 * ss(-0.3, 0.4, fbm(pos, 2.0, 2, 125)))
height -= furrow * P["furrow_amp"] * (0.4 + 0.6 * dorsal_any) * (1 - plate)
mott = fbm(pos, 5.0, 3, 131)
tint((1 - plate) * 0.5, [1 + 0.05 * 0, 1, 1])
col = col * (1 + 0.035 * mott[:, None] * np.array([1.0, 1.4, 1.3])[None] * (1 - plate[:, None]))
rough = rough * (1 + 0.08 * fbm(pos, 1.5, 2, 141)) * (1 + 0.06 * furrow)
# crease interiors: darker and occluded
tint(np.clip(creasew, 0, 1) * 0.6, P["crease_col"])
cav = cav * (1 - 0.4 * np.clip(creasew, 0, 1))
# thin fingers: less scattering (they otherwise read as wax)
sss = sss * np.where(fing, P["sss_finger"] + (1 - P["sss_finger"]) * ss(J1 * 0.3, 0.0, a), 1.0)
# fade everything out where the hand weight ends (wrist / forearm) so the hand layer has no border
fadew = ss(0.05, 0.4, hwt) * np.where(fing, 1.0, ss(-25, -5, hx))
print("furrows", round(time.time() - t0, 1), "s")


# ---------------------------------------------------------------- images
def img(vals, neutral):
    out = np.empty((Hh, W) + np.shape(neutral), np.float32); out[...] = neutral; out[cov] = vals; return out


def lerpn(v, neutral, w): return neutral + (v - np.array(neutral)) * (w[:, None] if np.ndim(v) > 1 else w)


colf = lerpn(col, [1.0, 1.0, 1.0], fadew)
hgt = img(height * fadew, 0.0)
# dilate the height a few texels past the islands, so the border gradients are not cliffs
hm = cov.copy(); hd = hgt.copy()
for _ in range(6):
    s_ = cv2.blur(np.where(hm, hd, 0).astype(np.float32), (3, 3)); c_ = cv2.blur(hm.astype(np.float32), (3, 3))
    grow = (~hm) & (c_ > 0); hd[grow] = s_[grow] / c_[grow]; hm |= grow
sc2 = img(scl, 0.15); sc2 = np.where(cov, sc2, cv2.dilate(sc2, np.ones((7, 7), np.uint8)))
gx = (np.roll(hd, -1, 1) - np.roll(hd, 1, 1)) / (2 * np.maximum(sc2, 0.03))
gy = (np.roll(hd, -1, 0) - np.roll(hd, 1, 0)) / (2 * np.maximum(sc2, 0.03))
nx, ny, nz = -gx, -gy, np.ones_like(gx)          # DirectX / Unreal: +G = towards the top row (image rows go down)
ln = np.sqrt(nx * nx + ny * ny + nz * nz); nx, ny, nz = nx / ln, ny / ln, nz / ln
nx[~hm] = 0; ny[~hm] = 0; nz[~hm] = 1
bc = np.concatenate([img(np.clip(colf / 2, 0, 1), [0.5, 0.5, 0.5]), img(nailm * fadew, 0.0)[..., None]], 2)
mk = np.stack([img(np.clip(lerpn(rough, 1.0, fadew) / 2, 0, 1), 0.5), img(lerpn(cav, 1.0, fadew), 1.0), img(lerpn(sss, 1.0, fadew), 1.0),
               img(white * fadew, 0.0)], 2)
nm = np.stack([nx * 0.5 + 0.5, ny * 0.5 + 0.5, nz * 0.5 + 0.5], 2)


def save(name, rgba):
    u8 = (np.clip(rgba, 0, 1) * 255 + 0.5).astype(np.uint8)
    if u8.shape[2] == 4: u8 = u8[..., [2, 1, 0, 3]]
    else: u8 = u8[..., ::-1]
    cv2.imwrite(f"{OUT}/{name}.png", u8)


save("T_LK_Hand_BC", bc); save("T_LK_Hand_N", nm); save("T_LK_Hand_M", mk)
nails = {}
for si, s in enumerate("lr"):
    for fi, fn in enumerate(HC.FING):
        mm = (side == si) & (f == fi) & (nailm > 0.5)
        if mm.any():
            nails[f"{fn}_{s}"] = {"len_mm": round(float(np.ptp(tip[mm])), 1), "width_mm": round(float(np.ptp(c[mm])), 1), "lunula_px": int((lunm[mm] > 0.5).sum())}
json.dump({"params": P, "nails": nails, "info": info, "texels": int(n)}, open(f"{OUT}/hand_tex.json", "w"), indent=1)
print("HANDTEX OK", round(time.time() - t0, 1), "s", json.dumps(nails)[:600])
if PREVIEW:
    import glob
    # albedo applied to the cellist's body albedo (4K -> upsampled to the band), the normal shaded with a raking light
    base = cv2.imread("T:/unreal/metahuman/skin/cellist_body_albedo.png")[:2048].astype(np.float32) / 255
    base = cv2.resize(base, (W, Hh), interpolation=cv2.INTER_CUBIC)[..., ::-1] ** 2.2
    lit = np.clip(base * colf_img if False else base, 0, 1)
    cimg = img(colf, [1.0, 1.0, 1.0])
    alb = base * cimg; alb = alb * (1 - mk[..., 3:4]) + mk[..., 3:4] * np.array([0.72, 0.66, 0.58])
    L = np.array([-0.5, -0.55, 0.67]); L /= np.linalg.norm(L)
    shade = np.clip(nx * L[0] + ny * L[1] + nz * L[2], 0, 1) / L[2]
    pv = np.clip(alb * shade[..., None] * mk[..., 1:2], 0, 1) ** (1 / 2.2)
    y0, y1, x0, x1 = 0, 1400, 2300, 3900
    crop = (pv[y0:y1, x0:x1, ::-1] * 255).astype(np.uint8)
    cv2.imwrite(f"{OUT}/hand_tex_preview.jpg", crop, [cv2.IMWRITE_JPEG_QUALITY, 90])
    # palm island
    y0, y1, x0, x1 = 1700, 3100, 0, 1200
    cv2.imwrite(f"{OUT}/hand_tex_preview_palm.jpg", (pv[y0:y1, x0:x1, ::-1] * 255).astype(np.uint8), [cv2.IMWRITE_JPEG_QUALITY, 90])
    print("preview written")

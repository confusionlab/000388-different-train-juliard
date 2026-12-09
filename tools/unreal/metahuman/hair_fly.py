"""Group 2 of the groom: baby hairs along the hairline, wisps in front of / behind the ears, nape strays, flyaways over the top.
Everything is rooted on the scalp. Strands that would end up inside the hat go to group 3 (shown only without the hat)."""
import math
import numpy as np
from hair_lib import *
import hair_params as HP
from hair_strands import unit, smooth_noise, in_hat


def tangent_basis(n, pref):
    a = unit(pref - n * (pref * n).sum(-1, keepdims=True))
    return a, np.cross(n, a)


def hang(SKIN, rng, root, d0, length, nsteps=20, gravity=1.4, clearance=0.002, wave_amp=0.002, wave_len=0.04, wave_dir=None):
    """A free strand: starts along d0, bends down under gravity, waves sideways, stays off the skin. -> (nsteps,3)."""
    ds = length / (nsteps - 1)
    p = root.copy(); d = unit(d0)
    out = [p.copy()]
    down = np.array([0, 0, -1.0])
    if wave_dir is None:
        a = rng.random() * 2 * np.pi; wave_dir = np.array([math.cos(a), math.sin(a), 0])
    ph = rng.random() * 2 * np.pi
    for i in range(1, nsteps):
        s = i * ds
        d = unit(d + down * gravity * ds / 0.02 * 0.12)
        wv = wave_dir * (wave_amp * 2 * np.pi / wave_len) * math.cos(2 * np.pi * s / wave_len + ph) * min(1.0, s / 0.015)
        p = p + (d + wv) * ds
        cp, _, sd, nn = SKIN.closest(p[None])
        cl = clearance * min(1.0, s / 0.01)
        if sd[0] < cl:
            p = cp[0] + nn[0] * cl
            d = unit(d - nn[0] * min(0.0, float(d @ nn[0])))        # slide along the skin
        out.append(p.copy())
    return np.array(out)


def wisp(SKIN, rng, anchor, d0, length, nh, **kw):
    """A thin lock of nh hairs sharing one hanging path."""
    path = hang(SKIN, rng, anchor, d0, length, **kw)
    k = len(path)
    u = np.linspace(0, 1, k)
    res = []
    tn = unit(np.gradient(path, axis=0))
    side = unit(np.cross(tn, np.array([0.0, 0.0, 1.0]) + 1e-3)); side2 = np.cross(tn, side)
    for _ in range(nh):
        o = rng.normal(0, 1, 2) * 0.0011
        taper = (0.35 + 0.65 * np.exp(-u / 0.3)) * (1 + 0.5 * u * rng.random())
        frac = rng.uniform(0.6, 1.0)                                  # shorter hairs inside the lock
        kk = max(8, int(round(k * frac)))
        q = path + side * (o[0] * taper)[:, None] + side2 * (o[1] * taper)[:, None]
        q += 0.0005 * np.stack([np.sin(2 * np.pi * (u * rng.uniform(1, 3) + rng.random())) * u for _ in range(3)], 1)
        q = q[:kk]
        cp, _, sd, nn = SKIN.closest(q[:1])
        q[0] = cp[0]
        res.append(q)
    return res


def flyaways(G, F_, rng, fr, DOM, GP, GL, D, thick):
    V, T, SKIN = G.V, G.T, G.SKIN
    m = F_["m"]
    flow_v = unit(-F_["grad"])
    strands, fine = [], []
    Kg = GP.shape[1]

    # ---------------------------------------------------------------- baby hairs on the hairline band
    tri = np.where(((m[T] > 0.12) & (m[T] < 0.80)).all(1) & (G.occl[T] < 0.003).all(1))[0]
    P, t, bc = dense_samples(V, T[tri], HP.N_BABY * 3, rng)
    mm = (m[T[tri][t]] * bc).sum(1)
    keep = rng.random(len(P)) < np.clip((mm - 0.12) / 0.35, 0, 1) * np.clip((0.80 - mm) / 0.2, 0, 1)
    P = P[keep][:HP.N_BABY]; nrm = SKIN.fn[tri[t[keep][:HP.N_BABY]]]
    n = len(P)
    c, tt, _, _ = DOM.closest(P)
    fl = DOM.interp(flow_v, c, tt)
    fl = unit(fl - nrm * (fl * nrm).sum(1, keepdims=True))
    nape = (P[:, 2] < F_["F"][2] + 0.005) & (P[:, 1] > G.EYE[1] + 0.07)
    downt = unit(np.array([0, 0, -1.0]) - nrm * nrm[:, 2:3] * -1.0 * -1.0)
    downt = unit(np.array([0, 0, -1.0])[None] - nrm * (-nrm[:, 2:3]))
    d0 = np.where(nape[:, None] & (rng.random((n, 1)) < 0.65), downt, fl)
    ang = rng.normal(0, math.radians(24), n)
    wild = rng.random(n) < HP.BABY_WILD
    ang[wild] = rng.uniform(-np.pi, np.pi, wild.sum())
    side = np.cross(nrm, d0)
    d0 = d0 * np.cos(ang)[:, None] + side * np.sin(ang)[:, None]
    side = np.cross(nrm, d0)
    L = np.clip(rng.lognormal(math.log(0.014), 0.55, n), 0.004, 0.045)
    L[nape] = np.minimum(L[nape] * 1.5, 0.04)
    k = 10
    u = np.linspace(0, 1, k)[None, :]
    kap = rng.normal(0, 28.0, (n, 1))                                  # rad per metre: gentle curl in the tangent plane
    phi = kap * u * L[:, None]
    ds = (L / (k - 1))[:, None]
    a = np.cumsum(np.cos(phi) * ds, 1) - np.cos(phi[:, :1]) * ds
    b = np.cumsum(np.sin(phi) * ds, 1)
    b -= b[:, :1]
    flat = P[:, None, :] + d0[:, None, :] * a[:, :, None] + side[:, None, :] * b[:, :, None]
    lift = L[:, None] * rng.uniform(HP.BABY_LIFT[0], HP.BABY_LIFT[1], (n, 1)) * u ** rng.uniform(1.2, 2.2, (n, 1))
    lift[nape] *= 1.4
    # follow the skin's curvature only where the tangent-plane path stays close to it (a blind projection jumps across the neck)
    cp, _, sd, nn = SKIN.closest(flat.reshape(-1, 3))
    near = (np.abs(sd) < 0.006)[:, None]
    Q = np.where(near, cp + nn * (lift.ravel() + 0.0002)[:, None], flat.reshape(-1, 3) + np.repeat(nrm, k, 0) * (lift.ravel() + 0.0002)[:, None]).reshape(n, k, 3)
    Q[:, 0] = P
    strands += list(Q); fine += [True] * n

    # ---------------------------------------------------------------- wisps at the ears and the nape
    ear_v = (G.occl > 0.003) & (np.abs(V[:, 0] - G.XC) > 0.055) & (V[:, 2] > G.EYE[2] - 0.065) & (V[:, 2] < G.EYE[2] + 0.03) & (V[:, 1] > G.EYE[1] + 0.03) & (V[:, 1] < G.EYE[1] + 0.16)
    band = (m > 0.3) & (m < 0.75) & (G.occl < 0.003)
    nw = 0
    for sgn in (1, -1):
        ev = ear_v & (np.sign(V[:, 0] - G.XC) == sgn)
        ec = V[ev].mean(0); etop = V[ev][:, 2].max(); ebot = V[ev][:, 2].min()
        G.log(f"ear {'L' if sgn > 0 else 'R'}: centre {np.round(ec, 3)}, z {ebot:.3f}..{etop:.3f}, {int(ev.sum())} verts")
        sameside = np.sign(V[:, 0] - G.XC) == sgn
        zone_burn = band & sameside & (V[:, 1] < ec[1] - 0.010) & (V[:, 2] > ec[2] - 0.005) & (V[:, 2] < etop + 0.03)
        zone_back = band & sameside & (V[:, 1] > ec[1] + 0.012) & (V[:, 2] < ec[2] + 0.01) & (np.abs(V[:, 0] - G.XC) > 0.03)
        outward = np.array([float(sgn), 0, 0])
        zb = np.where(zone_burn)[0]; zk = np.where(zone_back)[0]
        G.log("  sideburn zone verts", len(zb), "behind-ear zone verts", len(zk))
        if len(zb):
            zb_low = zb[np.argsort(V[zb, 2])[:max(4, len(zb) // 2)]]     # lower part of the sideburn hairline
            for _ in range(HP.WISPS_SIDEBURN):
                a = V[rng.choice(zb_low)]
                d = unit(np.array([0, -0.20, -1.0]) + outward * 0.22 + rng.normal(0, 0.12, 3))
                strands += wisp(SKIN, rng, a, d, rng.uniform(0.04, 0.085), int(rng.integers(5, 12)), clearance=rng.uniform(0.0015, 0.005),
                                wave_amp=rng.uniform(0.001, 0.003), wave_len=rng.uniform(0.03, 0.06), gravity=1.5)
                nw += 1
            for _ in range(HP.SINGLES_SIDEBURN):
                a = V[rng.choice(zb)]
                d = unit(np.array([0, -0.25, -0.8]) + outward * 0.3 + rng.normal(0, 0.3, 3))
                strands += wisp(SKIN, rng, a, d, rng.uniform(0.02, 0.07), 1, clearance=rng.uniform(0.001, 0.006), wave_amp=rng.uniform(0.001, 0.004),
                                wave_len=rng.uniform(0.025, 0.05), gravity=1.2)
        if len(zk):
            for _ in range(HP.WISPS_BEHIND_EAR):
                a = V[rng.choice(zk)]
                d = unit(np.array([0, -0.15, -1.0]) + outward * 0.45 + rng.normal(0, 0.12, 3))
                strands += wisp(SKIN, rng, a, d, rng.uniform(0.07, 0.125), int(rng.integers(5, 12)), clearance=rng.uniform(0.003, 0.009),
                                wave_amp=rng.uniform(0.0015, 0.004), wave_len=rng.uniform(0.04, 0.07), gravity=1.3, nsteps=22)
                nw += 1
            for _ in range(HP.SINGLES_BEHIND_EAR):
                a = V[rng.choice(zk)]
                d = unit(np.array([0, 0.1, -0.9]) + outward * 0.4 + rng.normal(0, 0.3, 3))
                strands += wisp(SKIN, rng, a, d, rng.uniform(0.03, 0.10), 1, clearance=rng.uniform(0.002, 0.008), wave_amp=rng.uniform(0.001, 0.004),
                                wave_len=rng.uniform(0.03, 0.06), gravity=1.2)
    fine += [True] * (len(strands) - len(fine))
    G.log("wisps", nw, "strands so far", len(strands))

    # ---------------------------------------------------------------- flyaways lifting off the sleek layer
    nf = HP.N_FLY
    gi = rng.integers(0, len(GP), nf)
    f0 = rng.uniform(0.0, 0.7, nf)
    Lf = np.clip(rng.lognormal(math.log(0.045), 0.45, nf), 0.015, 0.11)
    k = 14
    sK = np.linspace(0, 1, Kg)[None, :] * GL[gi][:, None]
    s_t = f0[:, None] * GL[gi][:, None] + np.linspace(0, 1, k)[None, :] * Lf[:, None]
    s_t = np.minimum(s_t, GL[gi][:, None] * 0.97)
    Q = np.zeros((nf, k, 3))
    for i in range(nf):
        for j in range(3):
            Q[i, :, j] = np.interp(s_t[i], sK[i], GP[gi[i], :, j])
    u = np.linspace(0, 1, k)[None, :]
    tn = unit(np.gradient(Q, axis=1))
    c, tt, _, nn = DOM.closest(Q.reshape(-1, 3))
    nn = nn.reshape(nf, k, 3)
    sidev = np.cross(nn, tn)
    drift = rng.normal(0, 0.006, (nf, 1)) * u ** 1.5 + 0.0015 * smooth_noise(rng, nf, k)
    A = rng.lognormal(math.log(0.005), 0.6, (nf, 1)).clip(0.0015, 0.016)
    h = 0.0006 * np.clip(u / 0.1, 0, 1) + A * u ** rng.uniform(1.3, 2.6, (nf, 1))
    Q = c.reshape(nf, k, 3) + sidev * drift[:, :, None] + nn * h[:, :, None]
    Q[:, 0] = c.reshape(nf, k, 3)[:, 0]
    strands += list(Q); fine += [True] * nf

    # ---------------------------------------------------------------- hat: strands entering the hat's solid -> group 3
    grp = []
    for q in strands:
        grp.append(3 if in_hat(fr, q, margin=0.002).any() else 2)
    return strands, fine, grp

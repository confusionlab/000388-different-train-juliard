"""[look r3] Finger / hand coordinates per texel of the hand band (from bl_hand_bake.py), shared by hand_tex.py.

coords(geo, bones) -> dict of per-covered-texel arrays:
  side 0 = left / 1 = right, finger 0..4 (thumb..pinky) or -1 (palm / back of the hand / wrist), seg 0 (metacarpal / hand), 1..3 phalanx,
  a = mm along the finger from its MCP joint (thumb: from thumb_01 head), aj = mm from the nearest joint (signed), tip = mm from the fingertip,
  th = angle round the bone (rad, 0 = dorsal / nail side, +-pi = palmar), c = circumferential mm (th x radius), rad = radius (mm),
  hx, hy = hand-plane mm (hx along the middle finger from the wrist, hy across towards the thumb), dors = normal . dorsal (-1 palm .. 1 back)."""
import json
import numpy as np
FING = ["thumb", "index", "middle", "ring", "pinky"]


def unit(v): return v / (np.linalg.norm(v, axis=-1, keepdims=True) + 1e-12)


def chains(B, s):
    out = []
    for f in FING:
        if f == "thumb": pts = [B[f"thumb_01_{s}"]["head"], B[f"thumb_02_{s}"]["head"], B[f"thumb_03_{s}"]["head"]]
        else: pts = [B[f"{f}_metacarpal_{s}"]["head"], B[f"{f}_01_{s}"]["head"], B[f"{f}_02_{s}"]["head"], B[f"{f}_03_{s}"]["head"]]
        h2 = np.array(B[f"{f}_02_{s}"]["head"]); h3 = np.array(B[f"{f}_03_{s}"]["head"])   # (the rig's bone tails do not point along the finger)
        pts.append((h3 + unit(h3 - h2) * 0.035).tolist())     # generous tip, trimmed by the texels later
        out.append(np.array(pts))
    return out


def seg_dist(P, a, b):
    ab = b - a; t = np.clip(((P - a) @ ab) / (ab @ ab), 0, 1)
    q = a + t[:, None] * ab
    return np.linalg.norm(P - q, axis=1), t


def coords(geo, B):
    cov = geo["cov"]; P = geo["pos"][cov].astype(np.float64); Nn = geo["nrm"][cov].astype(np.float64)
    n = len(P); R = {k: np.zeros(n) for k in ("a", "aj", "tip", "th", "c", "rad", "hx", "hy", "dors", "seglen")}
    R["side"] = np.zeros(n, np.int8); R["finger"] = -np.ones(n, np.int8); R["seg"] = np.zeros(n, np.int8)
    info = {}
    hl, hr = np.array(B["hand_l"]["head"]), np.array(B["hand_r"]["head"])
    side = (np.linalg.norm(P - hr, axis=1) < np.linalg.norm(P - hl, axis=1)).astype(np.int8); R["side"] = side
    for si, s in enumerate("lr"):
        m = side == si; Ps = P[m]; Ns = Nn[m]; idx = np.where(m)[0]
        ch = chains(B, s)
        # pass 1: the real fingertip = the finger's texels farthest from its last joint (the distal phalanx may be flexed in the rest pose)
        best0 = np.full(len(Ps), np.inf); bf0 = -np.ones(len(Ps), int); last0 = np.zeros(len(Ps), bool)
        for fi, C in enumerate(ch):
            for k_ in range(len(C) - 1):
                d, t = seg_dist(Ps, C[k_], C[k_ + 1]); b_ = d < best0; best0[b_] = d[b_]; bf0[b_] = fi; last0[b_] = (k_ == len(C) - 2) & (t[b_] > 0)
        for fi, C in enumerate(ch):
            q = Ps[(bf0 == fi) & (best0 < 0.014) & last0]
            if len(q) < 50: continue
            dd = np.linalg.norm(q - C[-2], axis=1)
            tp = q[dd >= np.percentile(dd, 99.0)].mean(0)
            C[-1] = C[-2] + (tp - C[-2]) * 1.15
        wrist = np.array(B[f"hand_{s}"]["head"])
        mid1 = np.array(B[f"middle_01_{s}"]["head"])
        across = np.array(B[f"index_01_{s}"]["head"]) - np.array(B[f"pinky_01_{s}"]["head"])
        fwd = unit(mid1 - wrist); across = unit(across - (across @ fwd) * fwd)
        nh = unit(np.cross(fwd, across))
        # sign: the back of the hand is the island near the top of the band (v < 0.17), found on the metacarpal region
        nm = np.linalg.norm(Ps - (wrist + mid1) / 2, axis=1) < 0.03
        vrow = np.where(cov)[0][idx]
        top = vrow < 0.17 * geo["res"]
        k = nm & top
        sgn = np.sign((Ns[k] @ nh).mean()) if k.any() else 1.0
        nh = nh * sgn
        info[s] = {"fwd": fwd.tolist(), "across": across.tolist(), "dorsal": nh.tolist(), "sign": float(sgn), "n_top": int(k.sum())}
        # bone axis that carries the dorsal direction on the long fingers -> used for the thumb
        ax_votes = {}
        for f in ("index", "middle", "ring", "pinky"):
            b = B[f"{f}_03_{s}"]
            for an in ("x", "y", "z"):
                ax_votes.setdefault(an, []).append(float(unit(np.array(b[an])) @ nh))
        dax = max(ax_votes, key=lambda an: abs(np.mean(ax_votes[an]))); dsg = np.sign(np.mean(ax_votes[dax]))
        info[s]["dorsal_axis"] = [dax, float(dsg), {k: np.round(v, 2).tolist() for k, v in ax_votes.items()}]
        # nearest finger polyline (segments 1..: phalanges; seg 0: metacarpal)
        best = np.full(len(Ps), np.inf); bf = -np.ones(len(Ps), int); bs = np.zeros(len(Ps), int); bt = np.zeros(len(Ps))
        for fi, C in enumerate(ch):
            for k_ in range(len(C) - 1):
                d, t = seg_dist(Ps, C[k_], C[k_ + 1])
                segno = (k_ + 1) if fi == 0 else k_             # thumb chain starts at its 01 (= metacarpal-like, seg 1)
                better = d < best
                best[better] = d[better]; bf[better] = fi; bs[better] = segno; bt[better] = t[better]
        # tips: trim the generous extension to the texels' real extent
        for fi, C in enumerate(ch):
            mm = (bf == fi) & (bs == 4 if fi else bs == 4)
        for fi, C in enumerate(ch):
            fm = bf == fi
            segs = []
            a0 = 0.0
            # cumulative length along the chain starting at the MCP (long fingers: point 1; thumb: point 0)
            start = 0 if fi == 0 else 1
            for k_ in range(len(C) - 1):
                segs.append(np.linalg.norm(C[k_ + 1] - C[k_]))
            cum = np.concatenate([[0], np.cumsum(segs)])
            q = np.where(fm)[0]
            kk = bs[q] - (1 if fi == 0 else 0)                  # chain segment index
            along = cum[kk] + bt[q] * np.array(segs)[kk] - cum[start]
            ax = unit(C[kk + 1] - C[kk])
            # dorsal per segment: for long fingers the hand dorsal orthogonalised; for the thumb, its bones' dorsal axis
            if fi == 0:
                names = [f"thumb_01_{s}", f"thumb_02_{s}", f"thumb_03_{s}", f"thumb_03_{s}"]
                dvec = np.array([unit(np.array(B[names[min(k_, 3)]][dax])) * dsg for k_ in range(len(C) - 1)])[kk]
            else:
                dvec = np.repeat(nh[None], len(q), 0)
            dvec = unit(dvec - (dvec * ax).sum(1, keepdims=True) * ax)
            sv = np.cross(ax, dvec)
            base = C[kk] + ((Ps[q] - C[kk]) * ax).sum(1, keepdims=True) * ax
            r = Ps[q] - base
            th = np.arctan2((r * sv).sum(1), (r * dvec).sum(1))
            rad = np.linalg.norm(r, axis=1)
            # joint positions along the finger (MCP, PIP, DIP) for aj
            joints = cum[start:-1] - cum[start]
            aj = along[:, None] - joints[None, :]
            ajn = aj[np.arange(len(q)), np.abs(aj).argmin(1)]
            tipmax = np.percentile(along[kk == len(C) - 2], 99.9) if (kk == len(C) - 2).any() else along.max()
            ii = idx[q]
            R["finger"][ii] = fi; R["seg"][ii] = np.clip(bs[q] if fi else bs[q], 0, 4); R["a"][ii] = along * 1000; R["aj"][ii] = ajn * 1000
            R["tip"][ii] = (tipmax - along) * 1000; R["th"][ii] = th; R["rad"][ii] = rad * 1000; R["c"][ii] = th * rad * 1000
            info[s].setdefault("fingers", {})[FING[fi]] = {"joints_mm": (joints * 1000).round(1).tolist(), "tip_mm": round(tipmax * 1000, 1),
                                                           "seglen_mm": (np.array(segs) * 1000).round(1).tolist()}
        # the long fingers' metacarpal segment (seg 0) and the thumb's first segment are hand, not finger
        hand = (bf > 0) & (bs == 0) | (bf < 0) | (best > 0.022)
        R["finger"][idx[hand]] = -1
        # centre th on the UV islands: the back-of-hand island (rows < 0.17) and the palm island (+pi) should be symmetric about th = 0
        vr = np.where(cov)[0][idx] / geo["res"]
        for fi in range(5):
            q = np.where(R["finger"][idx] == fi)[0]
            if not len(q): continue
            th = R["th"][idx[q]]; top = vr[q] < 0.17
            ph = []
            if top.any(): ph.append(np.arctan2(np.sin(th[top]).mean(), np.cos(th[top]).mean()))
            if (~top).any(): ph.append(np.arctan2(np.sin(th[~top]).mean(), np.cos(th[~top]).mean()) + np.pi)
            off = np.arctan2(np.mean(np.sin(ph)), np.mean(np.cos(ph)))
            th = np.angle(np.exp(1j * (th - off)))
            R["th"][idx[q]] = th; R["c"][idx[q]] = th * R["rad"][idx[q]]
            info[s]["fingers"][FING[fi]]["th_offset_deg"] = round(float(np.degrees(off)), 1)
        rel = Ps - wrist
        R["hx"][idx] = (rel @ fwd) * 1000; R["hy"][idx] = (rel @ across) * 1000
        R["dors"][idx] = Ns @ nh
    return R, info


def load(d="T:/unreal/musician/look/hands"):
    g = np.load(f"{d}/hand_geo.npz"); geo = {k: g[k] for k in g.files}; geo["res"] = int(geo["res"])
    B = json.load(open(f"{d}/hand_bones.json"))
    return geo, B

"""Candidate A / refinement: fit the MetaHuman face to the REFERENCE PHOTOS only (no scan), by moving the Creator's 79 sculpt landmarks.

  python face_fit_a.py [--variant A] [--iters 4] [--gain 0.8] [--front head_y000] [--profile head_y090]
Per iteration: export the head (ue_face_lm.py), render it from the front, MediaPipe landmarks on render and reference, similarity-align the
reference to the render, interpolate the 2D landmark residuals at the sculpt landmarks (x, z); the facial profile line of the reference
(silhouette of the profile photo, aligned at nose tip and chin) against the mesh's midline profile gives the depth residual (y) for
the landmarks near the midline. The model keeps the result on its identity manifold (it is a constrained solve, not a free deform).
"""
import argparse, json, os, subprocess, sys
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
CFG = json.load(open(os.path.join(HERE, "mh_config.json")))
ap = argparse.ArgumentParser()
ap.add_argument("--variant", default="A"); ap.add_argument("--iters", type=int, default=4); ap.add_argument("--gain", type=float, default=0.8)
ap.add_argument("--front", default="head_y000"); ap.add_argument("--profile", default="head_y090"); ap.add_argument("--player", default=CFG["player"])
ap.add_argument("--no-depth", action="store_true")
a = ap.parse_args()
W = CFG["work"]; H = f"{W}/head"; PV = f"{a.player}_{a.variant}" if a.variant else a.player

def run(cmd, **kw):
    r = subprocess.run(cmd, capture_output=True, text=True, **kw)
    return r

def ue(env):
    s = ";".join(f"{k}={v}" for k, v in env.items())
    r = run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", f"{HERE}/mh.ps1", "ue_face_lm.py", "-Set", s])
    last = open(f"{CFG['logs']}/mh.log", encoding="utf-8").read().strip().splitlines()[-1]
    if "LM OK" not in last:
        raise SystemExit("unreal step failed: " + last)

def blender(*args):
    r = run([CFG["blender"], "-b", "--factory-startup", "-P", f"{HERE}/bl_head.py", "--", *[str(x) for x in args]])
    if not any(l.startswith(("rendered", "lifted", "dumped")) for l in r.stdout.splitlines()):
        print(r.stdout[-2000:]); raise SystemExit("blender step failed")

def sim2d(P, Q):
    pc, qc = P.mean(0), Q.mean(0)
    Hm = (P - pc).T @ (Q - qc)
    U, S, Vt = np.linalg.svd(Hm)
    d = np.sign(np.linalg.det(Vt.T @ U.T))
    R = Vt.T @ np.diag([1, d]) @ U.T
    s = (S * [1, d]).sum() / ((P - pc) ** 2).sum()
    return s, R, qc - s * R @ pc

import likeness
ref_img, _ = likeness.load(f"{W}/refs/{a.front}.png")
ref = likeness.landmarks(ref_img)
reg = likeness._mp()["regions"]
rigid = sorted(set(reg["eyes"] + reg["nose"] + reg["brows"] + reg["oval"] + reg["mouth"]))
ref_xy = np.stack([ref["pts"][:, 0], -ref["pts"][:, 1]], 1)            # image y down -> up

prof = None
if not a.no_depth:
    pa = likeness.analyse(f"{W}/refs/{a.profile}.png")
    prof = pa["profile"]

def contour_features(z, f):
    """z ascending (up), f forward. -> indices of nose tip, pogonion (chin), nasion."""
    n = len(z)
    tip = int(np.argmax(f))
    lower = np.arange(n) < tip
    zl = z[lower]; fl = f[lower]
    span = z[tip] - z.min()
    cand = (zl < z[tip] - 0.45 * span * 0 - 0.02 * 0) & (zl < z[tip] - 0.35 * span)
    pog = int(np.nonzero(lower)[0][cand][np.argmax(fl[cand])]) if cand.any() else 0
    upper = (np.arange(n) > tip) & (z < z[tip] + 0.9 * (z.max() - z[tip]))
    nas = int(np.nonzero(upper)[0][np.argmin(f[upper])]) if upper.any() else n - 1
    return tip, pog, nas

hist = []
env = {"MH_VARIANT": a.variant}
if os.environ.get("FIT_RESET") != "0" and a.variant == "A":
    pass
ue(env)
for it in range(a.iters + 1):
    fbx = f"{W}/body/{PV}_mh_head.fbx"
    pre = f"{H}/{PV}_it"
    blender("render", fbx, pre + "_front.png", pre + "_cam.json", "--clay", "--res", 1536)
    r = run([CFG["python"], f"{HERE}/mp_landmarks.py", pre + "_front.png", pre + "_lm2d.json"])
    if r.returncode:
        raise SystemExit("no face in render")
    blender("lift", fbx, pre + "_cam.json", pre + "_lm2d.json", pre + "_lm3d.json")
    L = json.load(open(pre + "_lm3d.json"))["pts"]
    ok = [i for i in rigid if L[i] is not None]
    cur = np.array([[L[i][0], L[i][2]] for i in ok])
    s, R, t = sim2d(ref_xy[ok], cur)
    tgt = (s * (R @ ref_xy[ok].T)).T + t
    disp = tgt - cur
    iod = np.linalg.norm(np.mean([L[i] for i in reg["eyes"][:len(reg["eyes"]) // 2] if L[i]], 0) - np.mean([L[i] for i in reg["eyes"][len(reg["eyes"]) // 2:] if L[i]], 0))
    rms = float(np.sqrt((disp ** 2).sum(1).mean()))
    lm79 = np.array(json.load(open(f"{H}/{PV}_lm79.json")))            # Unreal cm
    P79 = np.stack([lm79[:, 0], -lm79[:, 1], lm79[:, 2]], 1) / 100.0     # Blender metres
    all3 = np.array([L[i] for i in ok])
    d79 = np.zeros((len(P79), 3))
    sig = 0.010
    for k, p in enumerate(P79):
        dd = np.linalg.norm(all3 - p, axis=1)
        w = np.exp(-dd ** 2 / (2 * sig ** 2))
        if w.sum() > 0.05:
            v = (disp * w[:, None]).sum(0) / w.sum()
            d79[k, 0], d79[k, 2] = v[0], v[1]
    depth_rms = None
    if prof is not None:
        blender("dump", fbx, pre + "_mesh.json", "--skip", "none")
        g = json.load(open(pre + "_mesh.json")); V = np.array(g["v"])
        chin_z = min(L[152][2], L[175][2]) if L[152] and L[175] else V[:, 2].min() + 0.1
        zs = np.linspace(chin_z - 0.01, chin_z + 0.19, 120)
        mid = V[np.abs(V[:, 0]) < 0.012]
        fm = np.array([(-mid[np.abs(mid[:, 2] - z) < 0.003][:, 1]).max() if (np.abs(mid[:, 2] - z) < 0.003).any() else np.nan for z in zs])
        okz = ~np.isnan(fm); zs, fm = zs[okz], fm[okz]
        rz = -prof["ys"][::-1].astype(float); rf = prof["fwd"][::-1].astype(float)       # ascending z, forward positive (px)
        t1, p1, n1 = contour_features(zs, fm); t2, p2, n2 = contour_features(rz, rf)
        sc = (zs[t1] - zs[p1]) / max(1e-6, rz[t2] - rz[p2])
        rz_m = (rz - rz[p2]) * sc + zs[p1]
        rf_m = rf * sc
        rf_i = np.interp(zs, rz_m, rf_m, left=np.nan, right=np.nan)
        okc = ~np.isnan(rf_i) & (zs > zs[p1] - 0.005) & (zs < zs[n1] + 0.03)
        off = np.median((fm - rf_i)[okc])                               # depth offset: robust mean over the face
        dfw = (rf_i + off) - fm                                         # reference forward minus mesh forward
        depth_rms = float(np.sqrt(np.nanmean(dfw[okc] ** 2)))
        for k, p in enumerate(P79):
            if abs(p[0]) < 0.02 and zs[okc].min() <= p[2] <= zs[okc].max():
                d79[k, 1] = -float(np.interp(p[2], zs[okc], dfw[okc]))  # forward = -y
        json.dump({"z": zs.tolist(), "mesh": fm.tolist(), "ref": (rf_i + off).tolist()}, open(pre + f"_profile_{it}.json", "w"))
    hist.append({"iter": it, "front_rms_pct_iod": round(rms / iod * 100, 2), "front_max_pct_iod": round(float(np.sqrt((disp ** 2).sum(1)).max()) / iod * 100, 2),
                 "profile_rms_mm": None if depth_rms is None else round(depth_rms * 1000, 2), "scale_ref_to_mh": float(s)})
    print(hist[-1], flush=True)
    if it == a.iters:
        break
    mv = np.nonzero(np.linalg.norm(d79, axis=1) > 1e-5)[0]
    dl = d79[mv] * a.gain
    dl = np.clip(dl, -0.008, 0.008)
    json.dump({"indices": mv.tolist(), "deltas": np.stack([dl[:, 0] * 100, -dl[:, 1] * 100, dl[:, 2] * 100], 1).tolist()}, open(pre + "_deltas.json", "w"))
    ue({"MH_VARIANT": a.variant, "MH_LM_APPLY": pre + "_deltas.json", "MH_BODY": "0"})
json.dump(hist, open(f"{H}/{PV}_fit_history.json", "w"), indent=1)

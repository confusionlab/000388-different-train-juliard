"""Face shape past the Creator's identity model by editing the head DNA directly (characters round 5).

  python dna_face_edit.py analyse --player viola_right --pv viola_right_D [--target <head>/viola_right_b_target.json]
  python dna_face_edit.py edit    --player viola_right --pv viola_right_D --tag e1 [--gain 0.8] [--sigma 9] [--clamp 8] ...
Inputs: <work>/dna/<pv>/MHC_<pv>_Head.dna (ue_dna.py export), the source head target <work>/head/<player>_<tag>_target.json (head_fit.py:
the player's own Meshy model, similarity-aligned to the round-1 MetaHuman head, Unreal cm).
Steps:
  1. DNA mesh positions (dna25.py: in-place reader of UE 5.8's chunked DNA 2.5); Blender frame = (x, -z, y) * 0.01 of the DNA.
  2. re-align the target to the CURRENT head: rigid ICP (point-to-plane, optional uniform scale) on the upper face only (forehead below the
     hairline, brows, nose bridge, cheekbones; not the mouth / jaw / chin = what we want to change); the stored target sits on the round-1
     head, the current one moved (exports of later rebuilds are offset by ~2 cm).
  3. residual: signed distance along the head normal from each head LOD0 vertex to the target surface (dense samples of the target triangles),
     valid where the target is near (< 15 mm) and facing the same way.
  4. field: confidence-weighted Gaussian smoothing of the residual over the head surface (sigma mm), clamped, times a region mask
     (face front; faded out at the neck seam - the body DNA's neck must keep matching -, behind the jaw angle, above the brows; low at the
     eyes / eyelids); displacement = gain * field * normal.
  5. every mesh of every LOD (teeth, saliva, eyes, eyeshell, lashes, eyeEdge, cartilage too) and every joint gets the displacement
     interpolated from the LOD0 head at its own position (Gaussian, k nearest), so the rig stays consistent: same skinning, blend-shape
     deltas unchanged (they add to the new neutral), joints move with the skin they drive. Joints are local translations in the DNA:
     world positions are rebuilt with the joint rotations, moved, and written back as local translations.
  6. out: <work>/dna/<pv>/MHC_<pv>_Head_<tag>.dna + QA (heat maps before/after) in <work>/dna/<pv>/qa/.
"""
import argparse, json, os, sys
import numpy as np
from scipy.spatial import cKDTree

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from dna25 import DNA

CFG = json.load(open(os.path.join(HERE, "mh_config.json")))
W = CFG["work"]


def to_bl(P):
    return np.stack([P[:, 0], -P[:, 2], P[:, 1]], 1) * 0.01


def to_dna(D):          # displacement Blender (m) -> DNA (cm)
    return np.stack([D[:, 0], D[:, 2], -D[:, 1]], 1) * 100.0


def find_meshes(d):
    """(offset, n) of the vertex position arrays of every mesh, in DNA mesh order (LOD0 head first)."""
    def pos(o, n):
        v = d.get(o, n)
        if not np.isfinite(v).all() or np.abs(v).max() > 1000:
            return False
        return np.linalg.norm(v, axis=1).mean() > 50 and v[:, 1].min() > 50    # the head sits 1-2 m up (DNA y up, cm)
    return d.triples("geom", nmin=20, keep=pos)


def find_joints(d):
    tr = [(o, n) for o, n in d.triples("defn", nmin=50)]
    if len(tr) < 2 or tr[0][1] != tr[1][1]:
        raise RuntimeError(f"joint arrays not found in defn: {tr}")
    return tr[0], tr[1]          # neutral translations, rotations (degrees)


def find_hierarchy(d, nj):
    """joint names (u32 count + length-prefixed strings) and parent indices (u32 count + u16 BE) of the nj joints in defn."""
    import struct
    lo, size = d.sections["defn"]
    u = d.u32_all(lo, lo + size)
    names, parents = None, None
    for i in np.nonzero(u == nj)[0]:
        p = lo + int(i) + 4
        a = np.frombuffer(bytes(d.b[p:p + 2 * nj]), ">u2")
        if parents is None and (a < nj).all() and all(a[j] <= j for j in range(nj)):
            parents = a.astype(int).tolist()
        if names is None:
            q, out = p, []
            try:
                for _ in range(nj):
                    L = struct.unpack(">I", d.b[q:q + 4])[0]
                    if not 0 < L < 128:
                        raise ValueError
                    out.append(bytes(d.b[q + 4:q + 4 + L]).decode("ascii")); q += 4 + L
                names = out
            except Exception:
                pass
    if parents is None:
        raise RuntimeError("joint hierarchy not found")
    return names, parents


def rot_xyz(e):
    """Euler degrees (x, y, z) -> matrix, Maya rotate order xyz (R = Rz Ry Rx, column vectors)."""
    x, y, z = np.radians(e)
    cx, sx, cy, sy, cz, sz = np.cos(x), np.sin(x), np.cos(y), np.sin(y), np.cos(z), np.sin(z)
    Rx = np.array([[1, 0, 0], [0, cx, -sx], [0, sx, cx]])
    Ry = np.array([[cy, 0, sy], [0, 1, 0], [-sy, 0, cy]])
    Rz = np.array([[cz, -sz, 0], [sz, cz, 0], [0, 0, 1]])
    return Rz @ Ry @ Rx


def joint_world(parents, T, R):
    n = len(parents)
    Wr = [None] * n; Wt = np.zeros((n, 3))
    for j in range(n):            # parents precede children in DNA order (checked below)
        L = rot_xyz(R[j]); p = parents[j]
        if p < 0 or p == j:
            Wr[j] = L; Wt[j] = T[j]
        else:
            if Wr[p] is None:
                raise RuntimeError("joint order: parent after child")
            Wr[j] = Wr[p] @ L; Wt[j] = Wr[p] @ T[j] + Wt[p]
    return Wr, Wt


def vertex_normals(V, F):
    fn = np.cross(V[F[:, 1]] - V[F[:, 0]], V[F[:, 2]] - V[F[:, 0]])
    N = np.zeros_like(V)
    for k in range(3):
        np.add.at(N, F[:, k], fn)
    return N / (np.linalg.norm(N, axis=1, keepdims=True) + 1e-12)


def head_faces(pv):
    """Triangles of the LOD0 head on the DNA position indices: from the geometry export (body/<pv>_mh_head.fbx, split vertices) dumped
    once with bl_head.py, mapped to the DNA positions by nearest neighbour (exact: same positions)."""
    js = f"{W}/dna/{pv}/head_bl.json"
    if not os.path.exists(js):
        import subprocess
        subprocess.run([CFG["blender"], "-b", "--factory-startup", "-P", f"{HERE}/bl_head.py", "--", "dump", f"{W}/body/{pv}_mh_head.fbx", js],
                       capture_output=True, text=True)
    g = json.load(open(js))
    return np.array(g["v"]), np.array(g["t"])


def target_samples(TV, TT, n=9):
    S, SN = [], []
    tn = np.cross(TV[TT[:, 1]] - TV[TT[:, 0]], TV[TT[:, 2]] - TV[TT[:, 0]])
    tn /= np.linalg.norm(tn, axis=1, keepdims=True) + 1e-12
    for a in np.linspace(0, 1, n):
        for b in np.linspace(0, 1 - a, max(1, int(round((1 - a) * (n - 1))) + 1)):
            S.append(a * TV[TT[:, 0]] + b * TV[TT[:, 1]] + (1 - a - b) * TV[TT[:, 2]]); SN.append(tn)
    return np.concatenate(S), np.concatenate(SN)


def residual(H, N, S, SN, maxd=0.015):
    dist, k = cKDTree(S).query(H)
    r = ((S[k] - H) * N).sum(1)
    cosn = (SN[k] * N).sum(1)
    return r, (dist < maxd) & (cosn > 0.5), dist


def icp(TV, H, N, region, scale=False, it=40, centre=None):
    """Rigid (+ uniform scale) transform of the target onto the head: point-to-plane from target vertices in the head's region.
    Solved in coordinates centred on `centre` (the nose tip): the linearised rotation is badly conditioned 1.4 m from the origin."""
    c0_ = np.zeros(3) if centre is None else np.asarray(centre)
    M_, X_, d_ = _icp(TV - c0_, H - c0_, N, region, scale, it)
    C = np.eye(4); C[:3, 3] = -c0_; Ci = np.eye(4); Ci[:3, 3] = c0_
    return Ci @ M_ @ C, X_ + c0_, d_


def _icp(TV, H, N, region, scale=False, it=40):
    tree = cKDTree(H[region]); Hr, Nr = H[region], N[region]
    A_ = np.eye(4)
    X = TV.copy()
    for i in range(it):
        d, k = tree.query(X)
        m = d < np.percentile(d, 80)
        p, q, n = X[m], Hr[k[m]], Nr[k[m]]
        # linearised point-to-plane: rotation w, translation t, scale s
        c = np.cross(p, n)
        cols = [c, n] + ([((p - p.mean(0)) * n).sum(1, keepdims=True)] if scale else [])
        A = np.hstack(cols); b = ((q - p) * n).sum(1)
        x = np.linalg.lstsq(A, b, rcond=None)[0]
        w, t = x[:3], x[3:6]
        s = 1 + (x[6] if scale else 0)
        Wm = np.array([[0, -w[2], w[1]], [w[2], 0, -w[0]], [-w[1], w[0], 0]])
        U, _, Vt = np.linalg.svd(np.eye(3) + Wm); Rm = U @ Vt
        c0 = p.mean(0)
        M = np.eye(4); M[:3, :3] = Rm * s; M[:3, 3] = t + (c0 - Rm * s @ c0 if scale else 0)
        if not scale:
            M[:3, 3] = t
        X = X @ M[:3, :3].T + M[:3, 3]
        A_ = M @ A_
    d, k = tree.query(X)
    return A_, X, d


def regions(H, N, lm):
    """Masks on the head from a few geometric anchors (Blender frame, front = -y). lm: dict with nose_tip, eye_mid, chin, z values."""
    x0 = lm["cx"]; z_eye, z_nose, z_chin, z_brow = lm["z_eye"], lm["z_nose"], lm["z_chin"], lm["z_brow"]
    front = N[:, 1] < -0.15
    face_w = lm["face_w"]
    ax = np.abs(H[:, 0] - x0)
    # upper rigid part for ICP: brows .. nose base, inner face
    upper = front & (H[:, 2] > z_nose - 0.005) & (H[:, 2] < z_brow + 0.025) & (ax < face_w * 0.42)
    return front, upper


def smooth_field(H, val, conf, sigma, k=200):
    tree = cKDTree(H)
    d, j = tree.query(H, k=k)
    w = np.exp(-0.5 * (d / sigma) ** 2) * conf[j]
    return (w * val[j]).sum(1) / (w.sum(1) + 1e-9), w.sum(1)


def smoothstep(e0, e1, x):
    t = np.clip((x - e0) / (e1 - e0), 0, 1)
    return t * t * (3 - 2 * t)


def anchors(H, N):
    front = N[:, 1] < -0.3
    cx = np.median(H[front, 0])
    mid = np.abs(H[:, 0] - cx) < 0.006
    # nose tip = most forward midline vertex in the face band
    zc = H[:, 2]
    cand = mid & front
    nose = H[cand][np.argmin(H[cand, 1])]
    # chin: lowest forward-most region on midline below the nose
    below = cand & (zc < nose[2] - 0.03)
    prof = H[below]
    # chin point = most forward point below the mouth (search 5-9 cm under the nose)
    bb = prof[(prof[:, 2] < nose[2] - 0.05) & (prof[:, 2] > nose[2] - 0.10)]
    chin = bb[np.argmin(bb[:, 1])]
    # menton: front edge of the down-facing under-chin on the midline (normal z < -0.5, within 5 cm under the chin point)
    sel = mid & (N[:, 2] < -0.5) & (zc < chin[2]) & (zc > chin[2] - 0.05) & (H[:, 1] < chin[1] + 0.05)
    mm = H[sel]
    menton = mm[np.argmin(mm[:, 1])] if len(mm) else chin - np.array([0, 0, 0.015])
    z_eye = nose[2] + 0.035; z_brow = nose[2] + 0.055
    band = front & (np.abs(zc - nose[2]) < 0.01)
    face_w = np.percentile(H[band, 0], 99) - np.percentile(H[band, 0], 1)
    return {"cx": float(cx), "nose": nose.tolist(), "chin": chin.tolist(), "menton": menton.tolist(), "z_nose": float(nose[2]),
            "z_eye": float(z_eye), "z_brow": float(z_brow), "z_chin": float(menton[2]), "face_w": float(face_w)}


def heat(path, H, val, title, lim=0.008):
    import cv2
    img = np.full((820, 1640, 3), 255, np.uint8)
    cx = np.median(H[:, 0])

    def draw(X, Y, v, ox, order):
        sx = (X - cx) * 2400 + 410 + ox; sy = 820 - ((Y - 1.24) * 2400 + 20)
        for x, y, t in zip(sx[order].astype(int), sy[order].astype(int), v[order]):
            if np.isnan(t):
                col = (205, 205, 205)
            else:
                t = float(np.clip(t / lim, -1, 1)); col = (int(255 * max(0, -t)), int(255 * (1 - abs(t))), int(255 * max(0, t)))
            cv2.circle(img, (x, y), 1, col, -1)
    draw(H[:, 0], H[:, 2], val, 0, np.argsort(-H[:, 1]))
    draw(-H[:, 1] + cx, H[:, 2], val, 820, np.argsort(H[:, 0]))
    cv2.putText(img, title, (16, 28), 0, 0.62, (0, 0, 0), 2)
    cv2.putText(img, f"red = grow outwards, blue = inwards, full colour = {lim * 1000:.0f} mm", (16, 56), 0, 0.55, (0, 0, 0), 1)
    cv2.imwrite(path, img)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd")
    ap.add_argument("--player", required=True); ap.add_argument("--pv")
    ap.add_argument("--target"); ap.add_argument("--tag", default="e1")
    ap.add_argument("--gain", type=float, default=0.8); ap.add_argument("--sigma", type=float, default=9.0, help="mm")
    ap.add_argument("--clamp", type=float, default=8.0, help="mm, |field| cap")
    ap.add_argument("--eye-weight", type=float, default=0.25); ap.add_argument("--scale-icp", action="store_true")
    ap.add_argument("--brow-fade", type=float, default=0.0, help="m above the brow line where the field fades out (0: fade at the brows)")
    ap.add_argument("--neck-fade", type=float, default=0.02, help="m below the menton over which the field fades to 0")
    ap.add_argument("--only", default="", help="comma list of regions to keep: lower (mouth/jaw/chin/cheeks below the nose), mid, all")
    ap.add_argument("--ops", default="", help="landmark sculpt ops (face_sculpt.py format, UE cm): [{ids: [lm79 indices], move: [out, fwd, up], r}]")
    ap.add_argument("--lm", default="", help="the character's 79 Creator landmarks (UE cm), default <head>/<player>_lm79.json")
    ap.add_argument("--ops-scale", type=float, default=1.0)
    a = ap.parse_args()
    pv = a.pv or a.player
    D = f"{W}/dna/{pv}"; qa = f"{D}/qa"; os.makedirs(qa, exist_ok=True)
    src = f"{D}/MHC_{pv}_Head.dna"
    d = DNA(src)
    meshes = find_meshes(d)
    o0, n0 = meshes[0]
    P0 = d.get(o0, n0).astype(np.float64)
    H = to_bl(P0)
    BV, BT = head_faces(pv)
    dd, jj = cKDTree(H).query(BV)
    good = dd < 1e-4                    # the export also holds teeth / eyes / lashes: keep the triangles on the head's own vertices
    if good.sum() < 0.6 * len(BV) or len(np.unique(jj[good])) < 0.99 * len(H):
        raise RuntimeError(f"head export does not match the DNA LOD0 head ({good.sum()} of {len(BV)} verts): re-export both")
    F = jj[BT[good[BT].all(1)]]
    N = vertex_normals(H, F)
    lm = anchors(H, N)
    front, upper = regions(H, N, lm)
    tf = a.target or sorted([f for f in os.listdir(f"{W}/head") if f.startswith(a.player + "_") and f.endswith("_target.json")])[-1]
    tf = tf if os.path.isabs(tf) else f"{W}/head/{tf}"
    T = json.load(open(tf))
    TV = np.array(T["vertices"]); TV = np.stack([TV[:, 0], -TV[:, 1], TV[:, 2]], 1) / 100.0
    TT = np.array(T["indices"]).reshape(-1, 3)
    # initial: nose tips together
    tfront = TV[:, 1] < np.percentile(TV[:, 1], 40)
    tnose = TV[np.argmin(TV[:, 1] + 10 * np.abs(TV[:, 0] - np.median(TV[:, 0])))]
    TV0 = TV + (np.array(lm["nose"]) - tnose)
    tsel = TV0[:, 2] > lm["z_nose"] - 0.01            # target points of the upper face only (the lower face is what differs)
    M, TVu, dres = icp(TV0[tsel], H, N, upper, scale=a.scale_icp, centre=lm["nose"])
    TVa = TV0 @ M[:3, :3].T + M[:3, 3]
    S, SN = target_samples(TVa, TT)
    r, ok, dist = residual(H, N, S, SN)
    info = {"target": tf, "anchors": lm, "icp_upper_resid_mm_med": float(np.median(dres) * 1000), "icp_scale": float(np.cbrt(np.linalg.det(M[:3, :3]))),
            "icp_shift_m": (np.array(lm["nose"]) - tnose).round(4).tolist(), "icp_rot_deg": float(np.degrees(np.arccos(np.clip((np.trace(M[:3, :3] / np.cbrt(np.linalg.det(M[:3, :3]))) - 1) / 2, -1, 1))))}
    zc = H[:, 2]
    # masks
    ax = np.abs(H[:, 0] - lm["cx"])
    m_neck = smoothstep(lm["z_chin"] - a.neck_fade, lm["z_chin"] + 0.004, zc)          # 0 under the jaw line .. 1 at the menton
    # the jaw underside/neck: also fade by depth behind the jaw angle (back of the jaw, ear lobes)
    y_ear = lm["nose"][1] + 0.085
    m_back = 1 - smoothstep(y_ear - 0.02, y_ear, H[:, 1])
    z_top = lm["z_brow"] + a.brow_fade
    m_top = 1 - smoothstep(z_top - 0.005, z_top + 0.012, zc)
    m_side = 1 - smoothstep(lm["face_w"] * 0.5, lm["face_w"] * 0.5 + 0.02, ax)
    mask = m_neck * m_back * m_top * m_side * (N[:, 1] < 0.3)
    # eyes: weight down within ~1.6 cm of the eye centres (eyelids, sockets), mesh 3/4 = eyes
    eye_c = []
    for (o, n) in meshes[3:5]:
        eye_c.append(to_bl(d.get(o, n).astype(np.float64)).mean(0))
    de = np.min([np.linalg.norm(H - c, axis=1) for c in eye_c], axis=0)
    m_eye = a.eye_weight + (1 - a.eye_weight) * smoothstep(0.014, 0.024, de)
    mask = mask * m_eye
    if a.only == "lower":
        mask *= 1 - smoothstep(lm["z_nose"] - 0.01, lm["z_nose"] + 0.005, zc)
    conf = ok.astype(float) * np.clip(1 - dist / 0.015, 0, 1)
    rc = np.clip(r, -a.clamp / 1000, a.clamp / 1000)
    fld, wsum = smooth_field(H, rc, conf, a.sigma / 1000)
    cover = smoothstep(0.5, 3.0, wsum)          # where the target had no valid samples nearby, no edit
    disp_n = a.gain * fld * cover * mask
    # smooth the residual part once more (no ridges at mask edges)
    disp_n, _ = smooth_field(H, disp_n, np.ones(len(H)), 0.004, k=60)
    Dh = disp_n[:, None] * N
    if a.ops:
        # landmark-anchored moves (vectors, not along the normal): Gaussian falloff, one side only (no pull across the midline)
        L = np.array(json.load(open(a.lm or f"{W}/head/{a.player}_lm79.json")), float)
        Lb = np.stack([L[:, 0], -L[:, 1], L[:, 2]], 1) / 100.0                    # UE cm -> Blender m
        dl, _ = cKDTree(H).query(Lb)
        if np.median(dl) > 0.002:
            raise RuntimeError(f"landmarks are not on this head (median {np.median(dl)*1000:.1f} mm)")
        xm = float(np.median(Lb[[3, 4, 5, 6, 7, 8, 12, 62, 64, 65]][:, 0]))
        Dops = np.zeros_like(H)
        for op in json.load(open(a.ops)):
            o_, f_, u_ = op["move"]; rr = op["r"] / 100.0
            for i in op["ids"]:
                sx = np.sign(Lb[i, 0] - xm) if abs(Lb[i, 0] - xm) > 0.003 else 0.0
                w = np.exp(-np.sum((H - Lb[i]) ** 2, axis=1) / rr ** 2)
                if sx != 0:
                    w *= np.clip(0.5 + 200.0 * sx * (H[:, 0] - xm), 0, 1)
                Dops += w[:, None] * np.array([sx * o_, -f_, u_]) / 100.0 * a.ops_scale   # fwd (+y UE) = -y Blender
        # pin the neck seam (the body DNA's neck ring must keep matching) and the back of the head
        zb = H[:, 2].min()
        pin = smoothstep(zb + 0.02, zb + 0.05, H[:, 2]) * m_back
        Dh = Dh + Dops * pin[:, None]
        info["ops"] = {"file": a.ops, "scale": a.ops_scale, "max_mm": float(np.linalg.norm(Dops * pin[:, None], axis=1).max() * 1000)}
    # every mesh: displacement interpolated from LOD0 head vertices
    tree = cKDTree(H)

    def interp(X, sig=0.004, k=16):
        dk, jk = tree.query(X, k=k)
        w = np.exp(-0.5 * (dk / sig) ** 2) + 1e-12
        # far from the head surface (inside the skull/mouth) the displacement decays
        fall = np.exp(-0.5 * (np.maximum(dk[:, 0] - 0.003, 0) / 0.012) ** 2)
        return (w[:, :, None] * Dh[jk]).sum(1) / w.sum(1)[:, None] * fall[:, None]
    os.makedirs(f"{D}/delta_{a.tag}", exist_ok=True)
    per_mesh = []
    for mi, (o, n) in enumerate(meshes):
        X = to_bl(d.get(o, n).astype(np.float64))
        Dm = Dh if mi == 0 else interp(X)
        d.set(o, d.get(o, n).astype(np.float64) + to_dna(Dm))
        per_mesh.append([mi, n, float(np.abs(np.linalg.norm(Dm, axis=1)).max() * 1000)])
    # joints
    (ot, nj), (orr, _) = find_joints(d)
    Tj = d.get(ot, nj).astype(np.float64); Rj = d.get(orr, nj).astype(np.float64)
    jnames, parents = find_hierarchy(d, nj)
    if True:
        Wr, Wt = joint_world(parents, Tj, Rj)
        Jb = to_bl(Wt)
        Dj = to_dna(interp(Jb, sig=0.006))
        Wt2 = Wt + Dj
        T2 = Tj.copy()
        for j in range(nj):
            p = parents[j]
            T2[j] = Wt2[j] if p < 0 or p == j else Wr[p].T @ (Wt2[j] - Wt2[p])
        d.set(ot, T2)
        mv = np.linalg.norm(Dj, axis=1) * 10
        jinfo = f"joints moved: {int((mv > 0.1).sum())} > 0.1 mm, max {mv.max():.2f} mm"
    for nm, V in (("base", H), (a.tag, H + Dh)):
        with open(f"{qa}/{nm}.obj", "w") as fo:
            fo.write("".join(f"v {x:.6f} {y:.6f} {z:.6f}\n" for x, y, z in V))
            fo.write("".join(f"f {i+1} {j+1} {k+1}\n" for i, j, k in F))
    out = f"{D}/MHC_{pv}_Head_{a.tag}.dna"
    d.save(out)
    # report
    r2, ok2, _ = residual(H + Dh, vertex_normals(H + Dh, F), S, SN)
    sel = ok & (mask > 0.5)
    info.update({"tag": a.tag, "args": vars(a), "out": out, "disp_mm_max": float(np.linalg.norm(Dh, axis=1).max() * 1000),
                 "disp_mm_p99": float(np.percentile(np.abs(disp_n[mask > 0.05]), 99) * 1000) if (mask > 0.05).any() else 0,
                 "resid_masked_mm_before": [float(np.mean(np.abs(r[sel])) * 1000), float(np.percentile(np.abs(r[sel]), 90) * 1000)],
                 "resid_masked_mm_after": [float(np.mean(np.abs(r2[sel])) * 1000), float(np.percentile(np.abs(r2[sel]), 90) * 1000)],
                 "meshes": per_mesh, "joints": jinfo})
    json.dump(info, open(f"{D}/edit_{a.tag}.json", "w"), indent=1)
    heat(f"{qa}/{a.tag}_resid_before.jpg", H, np.where(ok, r, np.nan), f"{pv} residual to the source head (after upper-face ICP)")
    dn = (Dh * N).sum(1)
    heat(f"{qa}/{a.tag}_disp.jpg", H, np.where(np.linalg.norm(Dh, axis=1) > 1e-5, dn, np.nan), f"{pv} {a.tag}: applied displacement (normal part)", lim=0.005)
    heat(f"{qa}/{a.tag}_resid_after.jpg", H + Dh, np.where(ok2, r2, np.nan), f"{pv} {a.tag}: residual after")
    print(json.dumps({k: v for k, v in info.items() if k not in ("meshes", "args")}, indent=1))


if __name__ == "__main__":
    main()

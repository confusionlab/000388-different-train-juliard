"""Likeness metric: compare a render of the digital double with a reference photo.

usage:
  likeness.py compare <render.png> <reference.png> [--out side_by_side.jpg] [--json out.json] [--profile auto|on|off]
  likeness.py batch <renders_dir> <refs_dir> [--out-dir DIR]         match by _y<yaw>/_p<pitch> tokens (render_y030.png <-> head_y030.png)
  likeness.py calibrate [--refs T:\\unreal\\metahuman\\refs]           same-person vs different-person baselines

Models (all Apache-2.0, no registration), in T:\\unreal\\metahuman\\models\\:
  face_landmarker.task (MediaPipe Face Landmarker, 478 pts), selfie_multiclass_256x256.tflite (MediaPipe multiclass selfie
  segmenter: 0 bg, 1 hair, 2 body skin, 3 face skin, 4 clothes, 5 accessories), face_detection_yunet_2023mar.onnx (OpenCV Zoo YuNet),
  face_recognition_sface_2021dec.onnx (OpenCV Zoo SFace).

Metrics (render is mapped INTO the reference image frame; distances in % of the reference inter-ocular distance (IOD) =
distance between the two eye-contour centroids):
  landmarks_eye2 : similarity transform from the 2 eye centres (exact on the eyes, so eye error ~0 by construction)
  landmarks_procrustes : least-squares similarity (Umeyama, scale+rotation+translation) over all 468 mesh points (irises excluded)
      -> rms / max overall and per region: eyes, brows, nose, mouth, oval (face oval = jaw line + forehead contour)
  iou_head  : head+hair silhouette IoU after the Procrustes alignment. Head region = segmenter classes hair|face-skin (no neck,
              no clothes, no hat/accessories unless --accessories), intersected with a background key (alpha or plain-colour
              backdrop) for crisp edges, then CUT at the chin line: pixels below the line through the chin landmark (#152)
              perpendicular to the reference eye axis are removed (so neck/bun below the chin line do not count).
  iou_oval  : IoU of the filled face-oval landmark polygons (after the same alignment).
  sface_cos : SFace embedding cosine similarity (YuNet detection + SFace alignCrop). OpenCV's same-identity threshold is 0.363;
              see `calibrate` for this character's numbers.
  profile   : used when the face mesh fails on either image or |yaw| > 65 deg: the front profile line (forehead to chin =
              rows spanned by the face-skin class) is extracted from the head silhouette, both lines are scaled to equal height,
              shifted to best fit, RMS/max distance in % of reference head height (crown to chin); iou_head after that alignment.
"""
import argparse, json, math, os, re, sys
from pathlib import Path

os.environ.setdefault("GLOG_minloglevel", "2"); os.environ.setdefault("TF_CPP_MIN_LOG_LEVEL", "2")
import cv2
import numpy as np

MODELS = Path(r"T:\unreal\metahuman\models")
REFS_DEFAULT = Path(r"T:\unreal\metahuman\refs")
CHARS = Path(r"T:\dt-work\chars")
SFACE_THR = 0.363

_cache = {}


# ------------------------------------------------------------------ io
def load(path):
    im = cv2.imread(str(path), cv2.IMREAD_UNCHANGED)
    if im is None:
        raise FileNotFoundError(path)
    alpha = None
    if im.ndim == 2:
        im = cv2.cvtColor(im, cv2.COLOR_GRAY2BGR)
    if im.shape[2] == 4:
        alpha = im[:, :, 3].astype(np.float32) / 255.0
        bg = np.full_like(im[:, :, :3], 205)
        im = (im[:, :, :3] * alpha[..., None] + bg * (1 - alpha[..., None])).astype(np.uint8)
        alpha = alpha > 0.5
    if im.dtype != np.uint8:
        im = (im / 257).astype(np.uint8)
    return im, alpha


# ------------------------------------------------------------------ mediapipe
def _mp():
    if "mp" not in _cache:
        import mediapipe as mp
        from mediapipe.tasks.python import vision, BaseOptions
        lm = vision.FaceLandmarker.create_from_options(vision.FaceLandmarkerOptions(
            base_options=BaseOptions(model_asset_path=str(MODELS / "face_landmarker.task")), num_faces=1,
            output_facial_transformation_matrixes=True, min_face_detection_confidence=0.3, min_face_presence_confidence=0.3))
        seg = vision.ImageSegmenter.create_from_options(vision.ImageSegmenterOptions(
            base_options=BaseOptions(model_asset_path=str(MODELS / "selfie_multiclass_256x256.tflite")),
            output_confidence_masks=True, output_category_mask=False))
        C = vision.FaceLandmarksConnections
        idx = lambda conns: sorted({c.start for c in conns} | {c.end for c in conns})
        regions = dict(eyes=idx(C.FACE_LANDMARKS_LEFT_EYE) + idx(C.FACE_LANDMARKS_RIGHT_EYE),
                       brows=idx(C.FACE_LANDMARKS_LEFT_EYEBROW) + idx(C.FACE_LANDMARKS_RIGHT_EYEBROW),
                       nose=idx(C.FACE_LANDMARKS_NOSE), mouth=idx(C.FACE_LANDMARKS_LIPS), oval=idx(C.FACE_LANDMARKS_FACE_OVAL))
        # ordered oval loop
        adj = {}
        for c in C.FACE_LANDMARKS_FACE_OVAL:
            adj.setdefault(c.start, []).append(c.end); adj.setdefault(c.end, []).append(c.start)
        start = C.FACE_LANDMARKS_FACE_OVAL[0].start
        loop, prev, cur = [start], None, start
        while True:
            nxt = [n for n in adj[cur] if n != prev]
            if not nxt or nxt[0] == start:
                break
            prev, cur = cur, nxt[0]
            loop.append(cur)
        _cache.update(mp=mp, lm=lm, seg=seg, regions=regions, oval_loop=loop,
                      leye=idx(C.FACE_LANDMARKS_LEFT_EYE), reye=idx(C.FACE_LANDMARKS_RIGHT_EYE))
    return _cache


def landmarks(img):
    """-> dict(pts (468,2) px, yaw, pitch, roll deg) or None. yaw sign: + = subject turned to HER left (nose to image right)."""
    c = _mp()
    h, w = img.shape[:2]
    s = min(1.0, 1600 / max(h, w))
    small = cv2.resize(img, (int(w * s), int(h * s)), interpolation=cv2.INTER_AREA) if s < 1 else img
    rgb = np.ascontiguousarray(cv2.cvtColor(small, cv2.COLOR_BGR2RGB))
    r = c["lm"].detect(c["mp"].Image(image_format=c["mp"].ImageFormat.SRGB, data=rgb))
    if not r.face_landmarks:
        return None
    p = np.array([[q.x * w, q.y * h] for q in r.face_landmarks[0]], np.float64)
    out = dict(pts=p[:468], iris=p[468:])
    if r.facial_transformation_matrixes:
        R = np.asarray(r.facial_transformation_matrixes[0])[:3, :3]
        R = R / np.linalg.norm(R[:, 0])
        yaw = math.degrees(math.atan2(R[0, 2], R[2, 2]))
        pitch = math.degrees(math.asin(-np.clip(R[1, 2], -1, 1)))
        roll = math.degrees(math.atan2(R[1, 0], R[0, 0]))
        out.update(yaw=yaw, pitch=pitch, roll=roll)  # sign matches the refs convention (verified: head_y030 -> +, head_y-30 -> -)
    return out


def _seg_probs(img_bgr):
    c = _mp()
    rgb = np.ascontiguousarray(cv2.cvtColor(img_bgr, cv2.COLOR_BGR2RGB))
    r = c["seg"].segment(c["mp"].Image(image_format=c["mp"].ImageFormat.SRGB, data=rgb))
    h, w = img_bgr.shape[:2]
    return np.stack([cv2.resize(m.numpy_view().astype(np.float32), (w, h), interpolation=cv2.INTER_LINEAR)
                     for m in r.confidence_masks], -1)


def segment(img):
    """Two-pass multiclass segmentation: full image, then a square crop around the head so the head gets the full 256 px."""
    h, w = img.shape[:2]
    lab = _seg_probs(img).argmax(-1)
    head = np.isin(lab, (1, 3))
    ys, xs = np.nonzero(head)
    if len(ys) > 50:
        cx, cy = (xs.min() + xs.max()) / 2, (ys.min() + ys.max()) / 2
        side = int(max(xs.max() - xs.min(), ys.max() - ys.min()) * 1.5)
        x0, y0 = int(max(0, cx - side / 2)), int(max(0, cy - side / 2))
        x1, y1 = int(min(w, x0 + side)), int(min(h, y0 + side))
        crop = img[y0:y1, x0:x1]
        if crop.size:
            lab[y0:y1, x0:x1] = _seg_probs(crop).argmax(-1)
    return lab.astype(np.uint8)


def bg_key(img, alpha):
    if alpha is not None:
        return alpha, "alpha"
    b = np.concatenate([img[:8].reshape(-1, 3), img[-8:].reshape(-1, 3), img[:, :8].reshape(-1, 3), img[:, -8:].reshape(-1, 3)])
    med = np.median(b, 0)
    if np.median(np.abs(b - med).max(1)) > 14:
        return None, "none (busy background)"
    d = np.abs(img.astype(np.int16) - med).max(2)
    return d > 22, "plain bg %s" % med.astype(int).tolist()


def head_mask(img, alpha, lab, accessories=False):
    m = np.isin(lab, (1, 3, 5) if accessories else (1, 3))
    key, how = bg_key(img, alpha)
    if key is not None:
        m = cv2.dilate(m.astype(np.uint8), np.ones((9, 9), np.uint8)).astype(bool) & key
        m = cv2.morphologyEx(m.astype(np.uint8), cv2.MORPH_OPEN, np.ones((3, 3), np.uint8)).astype(bool)
    return m, how


# ------------------------------------------------------------------ embedding
def sface_feature(img):
    if "fr" not in _cache:
        _cache["det"] = cv2.FaceDetectorYN.create(str(MODELS / "face_detection_yunet_2023mar.onnx"), "", (320, 320), 0.6, 0.3, 5000)
        _cache["fr"] = cv2.FaceRecognizerSF.create(str(MODELS / "face_recognition_sface_2021dec.onnx"), "")
    h, w = img.shape[:2]
    s = min(1.0, 1024 / max(h, w))
    small = cv2.resize(img, (int(w * s), int(h * s)), interpolation=cv2.INTER_AREA) if s < 1 else img
    det = _cache["det"]
    det.setInputSize((small.shape[1], small.shape[0]))
    _, faces = det.detect(small)
    if faces is None or len(faces) == 0:
        return None, None
    f = faces[np.argmax(faces[:, 2] * faces[:, 3])]
    crop = _cache["fr"].alignCrop(small, f)
    return _cache["fr"].feature(crop), float(f[14])


def sface_cos(f1, f2):
    if f1 is None or f2 is None:
        return None
    return float(_cache["fr"].match(f1, f2, cv2.FaceRecognizerSF_FR_COSINE))


# ------------------------------------------------------------------ geometry
def eye_centres(pts):
    c = _mp()
    # MediaPipe LEFT_EYE = subject's left eye = image right in a frontal view
    return pts[c["reye"]].mean(0), pts[c["leye"]].mean(0)


def sim_from_eyes(src, dst):
    s0, s1 = eye_centres(src)
    d0, d1 = eye_centres(dst)
    zs, zd = complex(*(s1 - s0)), complex(*(d1 - d0))
    k = zd / zs
    a, b = k.real, k.imag
    M = np.array([[a, -b, 0], [b, a, 0]], np.float64)
    M[:, 2] = d0 - M[:, :2] @ s0
    return M


def sim_procrustes(src, dst):
    ms, md = src.mean(0), dst.mean(0)
    xs, xd = src - ms, dst - md
    U, S, Vt = np.linalg.svd(xd.T @ xs / len(src))
    D = np.diag([1, np.sign(np.linalg.det(U @ Vt))])
    R = U @ D @ Vt
    sc = np.trace(np.diag(S) @ D) / (xs ** 2).sum(1).mean()
    M = np.zeros((2, 3))
    M[:, :2] = sc * R
    M[:, 2] = md - M[:, :2] @ ms
    return M


def apply(M, p):
    return p @ M[:, :2].T + M[:, 2]


def lm_errors(src, dst, M):
    c = _mp()
    e0, e1 = eye_centres(dst)
    iod = float(np.linalg.norm(e1 - e0))
    d = np.linalg.norm(apply(M, src) - dst, axis=1) / iod * 100
    out = dict(rms=float(np.sqrt((d ** 2).mean())), max=float(d.max()))
    for k, ix in c["regions"].items():
        out[k] = dict(rms=float(np.sqrt((d[ix] ** 2).mean())), max=float(d[ix].max()))
    out["scale"] = float(np.hypot(M[0, 0], M[1, 0]))
    out["rot_deg"] = float(math.degrees(math.atan2(M[1, 0], M[0, 0])))
    return out


def iou(a, b):
    u = np.logical_or(a, b).sum()
    return float(np.logical_and(a, b).sum() / u) if u else None


def poly_mask(shape, pts):
    m = np.zeros(shape[:2], np.uint8)
    cv2.fillPoly(m, [np.round(pts).astype(np.int32)], 1)
    return m.astype(bool)


def chin_cut(shape, pts_ref):
    """mask of pixels on the head side of the line through the chin (#152) perpendicular to the ref eye axis."""
    e0, e1 = eye_centres(pts_ref)
    ax = (e1 - e0) / np.linalg.norm(e1 - e0)
    down = np.array([-ax[1], ax[0]])
    if down @ (pts_ref[152] - (e0 + e1) / 2) < 0:
        down = -down
    h, w = shape[:2]
    yy, xx = np.mgrid[0:h, 0:w]
    return (xx - pts_ref[152][0]) * down[0] + (yy - pts_ref[152][1]) * down[1] <= 0


# ------------------------------------------------------------------ profile mode
def profile_line(img, alpha, lab, n=100):
    face = lab == 3
    hm, _ = head_mask(img, alpha, lab)
    if face.sum() < 200 or hm.sum() < 500:
        return None
    hair = lab == 1
    fy, fx = np.nonzero(face)
    if hair.sum() > 200:
        direction = 1 if fx.mean() > np.nonzero(hair)[1].mean() else -1
    else:
        direction = 1
    rows = np.nonzero(face.sum(1) > 3)[0]
    y_top, y_bot = int(rows.min()), int(rows.max())
    crown = int(np.nonzero(hm.any(1))[0].min())
    ys = np.linspace(y_top, y_bot, n)
    fwd = []
    msk = hm | face
    for y in ys:
        xs = np.nonzero(msk[int(round(y))])[0]
        fwd.append(np.nan if len(xs) == 0 else (xs.max() if direction > 0 else -xs.min()))
    fwd = np.array(fwd, float)
    ok = ~np.isnan(fwd)
    fwd[~ok] = np.interp(np.nonzero(~ok)[0], np.nonzero(ok)[0], fwd[ok]) if ok.sum() > 2 else 0
    return dict(dir=direction, y_top=y_top, y_bot=y_bot, crown=crown, ys=ys, fwd=fwd, mask=hm)


def profile_compare(ref, ren):
    pr, pn = ref["profile"], ren["profile"]
    if pr is None or pn is None:
        return None
    s = (pr["y_bot"] - pr["y_top"]) / max(1, pn["y_bot"] - pn["y_top"])
    fn = pn["fwd"] * s
    off = float(np.mean(pr["fwd"] - fn))
    res = pr["fwd"] - (fn + off)
    head_h = pr["y_bot"] - pr["crown"]
    # transform render -> ref frame: x' = dir_r*(dir_n*x*s + off'), y' = (y - y_top_n)*s + y_top_r
    # forward coord f = dir*x ; f_ref = s*f_ren + off  ->  x_ref = dir_r*(s*dir_n*x_ren + off)
    a = pr["dir"] * pn["dir"] * s
    M = np.array([[a, 0, pr["dir"] * off], [0, s, pr["y_top"] - pn["y_top"] * s]], np.float64)
    h, w = ref["img"].shape[:2]
    warped = cv2.warpAffine(pn["mask"].astype(np.uint8), M, (w, h), flags=cv2.INTER_NEAREST).astype(bool)
    cut = np.zeros((h, w), bool)
    cut[: pr["y_bot"] + 1] = True
    return dict(rms_pct_head_h=float(np.sqrt((res ** 2).mean()) / head_h * 100), max_pct_head_h=float(np.abs(res).max() / head_h * 100),
                iou_head=iou(pr["mask"] & cut, warped & cut), facing_ref=pr["dir"], facing_render=pn["dir"],
                mirrored=pr["dir"] != pn["dir"], M=M)


# ------------------------------------------------------------------ analysis
def analyse(path, accessories=False, need_seg=True):
    img, alpha = load(path)
    a = dict(path=str(path), img=img, alpha=alpha)
    a["lm"] = landmarks(img)
    a["feat"], a["det_score"] = sface_feature(img)
    if need_seg:
        a["lab"] = segment(img)
        a["head"], a["key"] = head_mask(img, alpha, a["lab"], accessories)
        a["profile"] = profile_line(img, alpha, a["lab"])
    return a


def compare(ren, ref, mode="auto"):
    R = dict(render=ren["path"], reference=ref["path"])
    R["sface_cos"] = sface_cos(ren["feat"], ref["feat"])
    R["sface_same_identity_at_0.363"] = None if R["sface_cos"] is None else R["sface_cos"] >= SFACE_THR
    for k, a in (("render", ren), ("reference", ref)):
        R[f"pose_{k}"] = None if a["lm"] is None else {q: round(a["lm"][q], 1) for q in ("yaw", "pitch", "roll") if q in a["lm"]}
    have_lm = ren["lm"] is not None and ref["lm"] is not None
    big_yaw = any(a["lm"] is not None and abs(a["lm"].get("yaw", 0)) > 65 for a in (ren, ref))
    R["M_vis"] = None
    if have_lm:
        src, dst = ren["lm"]["pts"], ref["lm"]["pts"]
        M2, MP = sim_from_eyes(src, dst), sim_procrustes(src, dst)
        R["landmarks_eye2"] = lm_errors(src, dst, M2)
        R["landmarks_procrustes"] = lm_errors(src, dst, MP)
        h, w = ref["img"].shape[:2]
        o_ref = poly_mask(ref["img"].shape, dst[_mp()["oval_loop"]])
        o_ren = poly_mask(ref["img"].shape, apply(MP, src)[_mp()["oval_loop"]])
        R["iou_oval"] = iou(o_ref, o_ren)
        if "head" in ren:
            warped = cv2.warpAffine(ren["head"].astype(np.uint8), MP, (w, h), flags=cv2.INTER_NEAREST).astype(bool)
            cut = chin_cut(ref["img"].shape, dst)
            R["iou_head"] = iou(ref["head"] & cut, warped & cut)
            R["iou_head_eye2"] = iou(ref["head"] & cut,
                                     cv2.warpAffine(ren["head"].astype(np.uint8), M2, (w, h), flags=cv2.INTER_NEAREST).astype(bool) & cut)
        R["M_vis"] = MP
        R["mode"] = "landmarks"
    if (mode == "on") or (mode == "auto" and (not have_lm or big_yaw)):
        pc = profile_compare(ref, ren) if "profile" in ren else None
        R["profile"] = None if pc is None else {k: v for k, v in pc.items() if k != "M"}
        if pc is not None:
            if R["M_vis"] is None:
                R["M_vis"] = pc["M"]
                R["iou_head"] = pc["iou_head"]
            R["mode"] = "profile" if not have_lm else "landmarks+profile"
    R.setdefault("mode", "none (no face / silhouette found)")
    R["bg_key"] = dict(render=ren.get("key"), reference=ref.get("key"))
    return R


# ------------------------------------------------------------------ visual
def _fmt(v, nd=1):
    return "-" if v is None else (f"{v:.{nd}f}" if isinstance(v, float) else str(v))


def caption_lines(R):
    L = [f"ref: {Path(R['reference']).name}   render: {Path(R['render']).name}   mode: {R['mode']}"]
    L.append(f"SFace cos {_fmt(R['sface_cos'], 3)} (same-id thr 0.363)   IoU head {_fmt(R.get('iou_head'), 3)}   "
             f"IoU oval {_fmt(R.get('iou_oval'), 3)}   pose ref {R['pose_reference']} render {R['pose_render']}")
    for k in ("landmarks_procrustes", "landmarks_eye2"):
        e = R.get(k)
        if e:
            L.append(f"{'Procrustes' if 'proc' in k else 'eye 2-pt'} lm err %IOD rms {e['rms']:.1f} max {e['max']:.1f} | "
                     + "  ".join(f"{r} {e[r]['rms']:.1f}/{e[r]['max']:.1f}" for r in ("eyes", "brows", "nose", "mouth", "oval")))
    p = R.get("profile")
    if p:
        L.append(f"profile line rms {p['rms_pct_head_h']:.2f}% max {p['max_pct_head_h']:.2f}% of head height   "
                 f"IoU head {_fmt(p['iou_head'], 3)}   mirrored {p['mirrored']}")
    return L


def side_by_side(R, ren, ref, out, panel_h=640):
    h, w = ref["img"].shape[:2]
    M = R["M_vis"]
    if M is None:
        M = np.array([[ref["img"].shape[0] / ren["img"].shape[0], 0, 0], [0, ref["img"].shape[0] / ren["img"].shape[0], 0]])
    warped = cv2.warpAffine(ren["img"], M, (w, h), flags=cv2.INTER_LINEAR, borderValue=(205, 205, 205))
    # crop: reference head bbox (+ margin)
    if ref["lm"] is not None:
        pts = ref["lm"]["pts"]
        x0, y0 = pts.min(0); x1, y1 = pts.max(0)
        fw, fh = x1 - x0, y1 - y0
        box = [x0 - 0.6 * fw, y0 - 0.75 * fh, x1 + 0.6 * fw, y1 + 0.35 * fh]
    elif ref.get("head") is not None and ref["head"].any():
        ys, xs = np.nonzero(ref["head"])
        fw, fh = xs.max() - xs.min(), ys.max() - ys.min()
        box = [xs.min() - 0.2 * fw, ys.min() - 0.1 * fh, xs.max() + 0.2 * fw, ys.max() + 0.25 * fh]
    else:
        box = [0, 0, w, h]
    bw, bh = box[2] - box[0], box[3] - box[1]
    if bw / bh > 0.8:  # keep panels portrait-ish
        cy = (box[1] + box[3]) / 2; bh = bw / 0.8; box[1], box[3] = cy - bh / 2, cy + bh / 2
    else:
        cx = (box[0] + box[2]) / 2; bw = bh * 0.8; box[0], box[2] = cx - bw / 2, cx + bw / 2
    box = [int(round(v)) for v in box]
    pad = max(0, -box[0], -box[1], box[2] - w, box[3] - h)

    def crop(im, fill=205):
        im = cv2.copyMakeBorder(im, pad, pad, pad, pad, cv2.BORDER_CONSTANT, value=(fill, fill, fill))
        c = im[box[1] + pad:box[3] + pad, box[0] + pad:box[2] + pad]
        return cv2.resize(c, (int(panel_h * c.shape[1] / c.shape[0]), panel_h), interpolation=cv2.INTER_AREA)

    sc = panel_h / (box[3] - box[1])
    p_ref, p_ren = crop(ref["img"]), crop(warped)
    p_ov = cv2.addWeighted(p_ref, 0.5, p_ren, 0.5, 0)
    p_lm = cv2.addWeighted(cv2.cvtColor(cv2.cvtColor(p_ref, cv2.COLOR_BGR2GRAY), cv2.COLOR_GRAY2BGR), 0.55,
                           np.full_like(p_ref, 255), 0.45, 0)
    to_panel = lambda p: (p - [box[0], box[1]]) * sc
    if ref["lm"] is not None and ren["lm"] is not None and R["mode"].startswith("landmarks"):
        a, b = to_panel(ref["lm"]["pts"]), to_panel(apply(M, ren["lm"]["pts"]))
        loop = _mp()["oval_loop"]
        cv2.polylines(p_lm, [np.round(a[loop]).astype(np.int32)], True, (0, 160, 0), 1, cv2.LINE_AA)
        cv2.polylines(p_lm, [np.round(b[loop]).astype(np.int32)], True, (0, 0, 220), 1, cv2.LINE_AA)
        for P, col in ((a, (0, 160, 0)), (b, (0, 0, 220))):
            for x, y in P:
                cv2.circle(p_lm, (int(x), int(y)), 1, col, -1, cv2.LINE_AA)
    if ref.get("head") is not None:
        hm_ref = crop((ref["head"] * 255).astype(np.uint8)[..., None].repeat(3, 2), 0)[:, :, 0] > 127
        ren_h = cv2.warpAffine(ren["head"].astype(np.uint8) * 255, M, (w, h), flags=cv2.INTER_NEAREST) if ren.get("head") is not None else None
        hm_ren = crop(ren_h[..., None].repeat(3, 2), 0)[:, :, 0] > 127 if ren_h is not None else None
        for m, col in ((hm_ref, (0, 160, 0)), (hm_ren, (0, 0, 220))):
            if m is not None:
                cs, _ = cv2.findContours(m.astype(np.uint8), cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
                cv2.drawContours(p_lm, cs, -1, col, 1, cv2.LINE_AA)
    if R.get("profile") and ref.get("profile") is not None and ren.get("profile") is not None:
        for a_, col in ((ref, (0, 160, 0)), (ren, (0, 0, 220))):
            pl = a_["profile"]
            pts = np.stack([pl["fwd"] * pl["dir"], pl["ys"]], 1)
            if a_ is ren:
                pts = apply(M, pts)
            cv2.polylines(p_lm, [np.round(to_panel(pts)).astype(np.int32)], False, col, 2, cv2.LINE_AA)
    for p, t in ((p_ref, "reference"), (p_ren, "render (aligned)"), (p_ov, "50% overlay"), (p_lm, "green=ref red=render")):
        cv2.putText(p, t, (8, 22), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (255, 255, 255), 3, cv2.LINE_AA)
        cv2.putText(p, t, (8, 22), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (20, 20, 20), 1, cv2.LINE_AA)
    row = np.hstack([p_ref, p_ren, p_ov, p_lm])
    lines = caption_lines(R)
    strip = np.full((22 * len(lines) + 12, row.shape[1], 3), 255, np.uint8)
    for i, t in enumerate(lines):
        cv2.putText(strip, t, (8, 22 + 22 * i), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (0, 0, 0), 1, cv2.LINE_AA)
    sheet = np.vstack([row, strip])
    if out:
        cv2.imwrite(str(out), sheet, [cv2.IMWRITE_JPEG_QUALITY, 90])
    return sheet


def clean(R):
    return {k: v for k, v in R.items() if k != "M_vis"}


def run_compare(render, reference, out=None, js=None, mode="auto", accessories=False, quiet=False):
    ren, ref = analyse(render, accessories), analyse(reference, accessories)
    R = compare(ren, ref, mode)
    sheet = side_by_side(R, ren, ref, out)
    if js:
        Path(js).write_text(json.dumps(clean(R), indent=1), encoding="utf-8")
    if not quiet:
        print("\n".join(caption_lines(R)))
    return R, sheet


# ------------------------------------------------------------------ batch
TOK = re.compile(r"_y(-?\d+)(?:_p(-?\d+))?")


def yp(name):
    m = TOK.search(Path(name).stem)
    return None if not m else (int(m.group(1)), int(m.group(2) or 0))


def batch(renders_dir, refs_dir, out_dir=None):
    renders_dir, refs_dir = Path(renders_dir), Path(refs_dir)
    out_dir = Path(out_dir or renders_dir / "likeness")
    out_dir.mkdir(parents=True, exist_ok=True)
    refs = {}
    for f in sorted(refs_dir.glob("head_y*.png")):
        k = yp(f.name)
        if k and k not in refs:
            refs[k] = f
    rows, sheets = [], []
    for f in sorted(list(renders_dir.glob("*.png")) + list(renders_dir.glob("*.jpg"))):
        k = yp(f.name)
        if not k:
            continue
        ref = refs.get(k)
        if ref is None:
            cand = [r for r in refs if r[1] == k[1] and abs(r[0] - k[0]) <= 10]
            ref = refs[min(cand, key=lambda r: abs(r[0] - k[0]))] if cand else None
        if ref is None:
            print("no reference for", f.name); continue
        R, sheet = run_compare(f, ref, out_dir / f"{f.stem}_vs_{ref.stem}.jpg", quiet=True)
        rows.append(clean(R)); sheets.append(sheet)
        print(f"{f.name} vs {ref.name}: sface {_fmt(R['sface_cos'], 3)} iou {_fmt(R.get('iou_head'), 3)} mode {R['mode']}")
    md = ["| render | reference | mode | SFace cos | lm RMS %IOD (Procr.) | lm max | eyes | brows | nose | mouth | oval | lm RMS (eye 2-pt) | IoU head | IoU oval | profile RMS %H |",
          "|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for R in rows:
        e, e2, p = R.get("landmarks_procrustes"), R.get("landmarks_eye2"), R.get("profile")
        g = lambda r: "-" if not e else f"{e[r]['rms']:.1f}"
        md.append(f"| {Path(R['render']).name} | {Path(R['reference']).name} | {R['mode']} | {_fmt(R['sface_cos'], 3)} | "
                  f"{'-' if not e else f'{e['rms']:.1f}'} | {'-' if not e else f'{e['max']:.1f}'} | {g('eyes')} | {g('brows')} | "
                  f"{g('nose')} | {g('mouth')} | {g('oval')} | {'-' if not e2 else f'{e2['rms']:.1f}'} | "
                  f"{_fmt(R.get('iou_head'), 3)} | {_fmt(R.get('iou_oval'), 3)} | {'-' if not p else f'{p['rms_pct_head_h']:.2f}'} |")
    (out_dir / "likeness_table.md").write_text("\n".join(md) + "\n", encoding="utf-8")
    (out_dir / "likeness_table.json").write_text(json.dumps(rows, indent=1), encoding="utf-8")
    if sheets:
        W = 1600
        comb = np.vstack([cv2.resize(s, (W, int(s.shape[0] * W / s.shape[1])), interpolation=cv2.INTER_AREA) for s in sheets])
        cv2.imwrite(str(out_dir / "likeness_sheet.jpg"), comb, [cv2.IMWRITE_JPEG_QUALITY, 85])
    print("\n".join(md))
    print("->", out_dir)


# ------------------------------------------------------------------ calibrate
def calibrate(refs_dir):
    refs_dir = Path(refs_dir)
    ix = {}
    if (refs_dir / "index.json").exists():
        ix = json.loads((refs_dir / "index.json").read_text(encoding="utf-8")).get("images", {})
    ok = lambda n: (refs_dir / f"{n}.png").exists() and (not ix or ix.get(n, {}).get("accepted") is not False)
    anchor = CHARS / "cellist" / "face.png"
    same_pairs = [(anchor, refs_dir / f"{n}.png") for n in
                  ("head_y000", "head_hat_y000", "head_y000_p20", "head_y000_p-20", "head_y030", "head_y-30", "head_y030_p15",
                   "head_y-30_p15", "face_flat_y000", "face_flat_y045", "face_flat_y-45") if ok(n)]
    same_pairs += [(refs_dir / f"{a}.png", refs_dir / f"{b}.png") for a, b in
                   (("head_y000", "head_hat_y000"), ("head_y000", "face_flat_y000"), ("head_y030", "head_y030_p15"),
                    ("head_y-30", "head_y-30_p15"), ("head_y000", "head_y000_p20"), ("head_y000", "head_y030"),
                    ("head_y000", "head_y-30")) if ok(a) and ok(b)]
    others = [CHARS / p / "face.png" for p in ("violin_left", "viola_right", "violin_right")]
    diff_pairs = [(anchor, o) for o in others]
    if ok("head_y000"):
        diff_pairs += [(refs_dir / "head_y000.png", o) for o in others]
    diff_pairs += [(others[i], others[j]) for i in range(3) for j in range(i + 1, 3)]
    cache = {}

    def get(p):
        if p not in cache:
            cache[p] = analyse(p, need_seg=False)
        return cache[p]

    out = {}
    for label, pairs in (("same_person", same_pairs), ("different_person", diff_pairs)):
        rows = []
        for a, b in pairs:
            A, B = get(a), get(b)
            cos = sface_cos(A["feat"], B["feat"])
            lmr = None
            if A["lm"] is not None and B["lm"] is not None:
                lmr = lm_errors(A["lm"]["pts"], B["lm"]["pts"], sim_procrustes(A["lm"]["pts"], B["lm"]["pts"]))["rms"]
            name = lambda p: p.name if p.parent == refs_dir else f"{p.parent.name}/{p.name}"
            rows.append(dict(a=name(a), b=name(b), sface_cos=cos, lm_rms_procrustes=lmr,
                             yaw_a=None if A["lm"] is None else round(A["lm"].get("yaw", 0), 1),
                             yaw_b=None if B["lm"] is None else round(B["lm"].get("yaw", 0), 1)))
            print(f"{label:16s} {rows[-1]['a']:28s} {rows[-1]['b']:28s} cos {_fmt(cos, 3)}  lmRMS {_fmt(lmr, 2)} %IOD  "
                  f"yaw {rows[-1]['yaw_a']}/{rows[-1]['yaw_b']}")
        cs = [r["sface_cos"] for r in rows if r["sface_cos"] is not None]
        ls = [r["lm_rms_procrustes"] for r in rows if r["lm_rms_procrustes"] is not None]
        out[label] = dict(pairs=rows, sface_mean=float(np.mean(cs)) if cs else None, sface_min=float(np.min(cs)) if cs else None,
                          sface_max=float(np.max(cs)) if cs else None, lm_rms_mean=float(np.mean(ls)) if ls else None,
                          lm_rms_min=float(np.min(ls)) if ls else None, lm_rms_max=float(np.max(ls)) if ls else None)
    # landmark error is only meaningful at matched pose: summarise the same-person pairs with |dyaw| < 5 deg separately
    mp_rows = [r for r in out["same_person"]["pairs"] if r["yaw_a"] is not None and r["yaw_b"] is not None
               and abs(r["yaw_a"] - r["yaw_b"]) < 5]
    cs = [r["sface_cos"] for r in mp_rows if r["sface_cos"] is not None]
    ls = [r["lm_rms_procrustes"] for r in mp_rows if r["lm_rms_procrustes"] is not None]
    out["same_person_matched_pose"] = dict(pairs=[f"{r['a']} | {r['b']}" for r in mp_rows],
                                           sface_mean=float(np.mean(cs)) if cs else None, sface_min=float(np.min(cs)) if cs else None,
                                           sface_max=float(np.max(cs)) if cs else None, lm_rms_mean=float(np.mean(ls)) if ls else None,
                                           lm_rms_min=float(np.min(ls)) if ls else None, lm_rms_max=float(np.max(ls)) if ls else None,
                                           note="includes pitch-only changes (p+-20, p15) which add 2-6 %IOD")
    for k in out:
        o = out[k]
        print(f"{k}: SFace cos mean {_fmt(o['sface_mean'], 3)} [{_fmt(o['sface_min'], 3)} .. {_fmt(o['sface_max'], 3)}]   "
              f"landmark RMS mean {_fmt(o['lm_rms_mean'], 2)} [{_fmt(o['lm_rms_min'], 2)} .. {_fmt(o['lm_rms_max'], 2)}] %IOD")
    (refs_dir / "calibration.json").write_text(json.dumps(out, indent=1), encoding="utf-8")
    print("->", refs_dir / "calibration.json")
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sp = ap.add_subparsers(dest="cmd", required=True)
    c = sp.add_parser("compare"); c.add_argument("render"); c.add_argument("reference")
    c.add_argument("--out"); c.add_argument("--json"); c.add_argument("--profile", default="auto", choices=("auto", "on", "off"))
    c.add_argument("--accessories", action="store_true", help="count hat/accessories as part of the head region")
    b = sp.add_parser("batch"); b.add_argument("renders_dir"); b.add_argument("refs_dir"); b.add_argument("--out-dir")
    k = sp.add_parser("calibrate"); k.add_argument("--refs", default=str(REFS_DEFAULT))
    a = ap.parse_args()
    if a.cmd == "compare":
        run_compare(a.render, a.reference, a.out, a.json, a.profile, a.accessories)
    elif a.cmd == "batch":
        batch(a.renders_dir, a.refs_dir, a.out_dir)
    else:
        calibrate(a.refs)


if __name__ == "__main__":
    main()

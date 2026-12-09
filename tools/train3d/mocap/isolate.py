"""Per-person isolated videos: everyone except one musician (and their instrument) is replaced by a clean green plate.
  python isolate.py <src.mp4> <labels.mp4> <out_dir> [--scale 1]
labels: grey label video from composite_masks.py (25*k; 1..4 people, 5..8 their instruments), at 1920x1080.
src may be a higher-resolution version of the same frames (labels are upscaled). Output is stamped at exactly 30 fps
(one output frame per source frame) so that RGB MoCap's 30 fps working clip maps 1:1 onto source frames.
"""
import subprocess, sys, os
import cv2, numpy as np

src, labp, out = sys.argv[1:4]
os.makedirs(out, exist_ok=True)
GROUPS = {"cellist": (1, 5), "violin_left": (2, 6), "violin_right": (3, 7), "viola_right": (4, 8)}
only = sys.argv[sys.argv.index("--only") + 1].split(",") if "--only" in sys.argv else list(GROUPS)

def frames(path, gray=False):
    cap = cv2.VideoCapture(path)
    while True:
        ok, f = cap.read()
        if not ok:
            break
        yield f[..., 0] if gray else f

def key(f):  # True = foreground (not green screen)
    b, g, r = [f[..., i].astype(np.int16) for i in range(3)]
    return (g - np.maximum(r, b)) < 14

# pass 1: clean plate = temporal median of background samples, holes inpainted
cap = cv2.VideoCapture(src); n = int(cap.get(cv2.CAP_PROP_FRAME_COUNT)); W = int(cap.get(3)); H = int(cap.get(4)); cap.release()
sw, sh = W // 4, H // 4
samples, valid = [], []
for i, f in enumerate(frames(src)):
    if i % 12 == 0:
        s = cv2.resize(f, (sw, sh), interpolation=cv2.INTER_AREA)
        fg = cv2.dilate(key(s).astype(np.uint8), np.ones((9, 9), np.uint8)) > 0
        samples.append(np.where(fg[..., None], np.nan, s.astype(np.float32))); valid.append(~fg)
plate = np.nanmedian(np.stack(samples), 0)
hole = np.isnan(plate[..., 0])
plate = cv2.inpaint(np.nan_to_num(plate).astype(np.uint8), hole.astype(np.uint8), 9, cv2.INPAINT_TELEA)
plate = cv2.GaussianBlur(plate, (0, 0), 3)
plate = cv2.resize(plate, (W, H), interpolation=cv2.INTER_CUBIC)
cv2.imwrite(os.path.join(out, "plate.jpg"), plate)

enc = {p: subprocess.Popen(["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "bgr24", "-s", f"{W}x{H}", "-r", "30",
                            "-i", "-", "-c:v", "libx264", "-crf", "12", "-preset", "fast", "-pix_fmt", "yuv420p",
                            os.path.join(out, f"iso_{p}.mp4")], stdin=subprocess.PIPE) for p in only}
k5 = np.ones((5, 5), np.uint8)
boxes = {p: [] for p in GROUPS}
for i, (f, lab) in enumerate(zip(frames(src), frames(labp, True))):
    k = np.rint(lab / 25.0).astype(np.uint8)
    k = cv2.medianBlur(k, 5)
    labeled = k > 0
    _, idx = cv2.distanceTransformWithLabels((~labeled).astype(np.uint8), cv2.DIST_L2, 3, labelType=cv2.DIST_LABEL_PIXEL)
    lut = np.zeros(idx.max() + 1, np.uint8)
    lut[idx[labeled]] = k[labeled]
    near = lut[idx]
    if (W, H) != (k.shape[1], k.shape[0]):
        near = cv2.resize(near, (W, H), interpolation=cv2.INTER_NEAREST)
        k = cv2.resize(k, (W, H), interpolation=cv2.INTER_NEAREST)
    fg = cv2.dilate(key(f).astype(np.uint8), k5) > 0
    for p, grp in GROUPS.items():
        ys, xs = np.nonzero(k == grp[0])
        boxes[p].append([xs.min(), ys.min(), xs.max(), ys.max()] if len(xs) else [0, 0, 0, 0])
        if p not in enc:
            continue
        mine = np.isin(k, grp)
        other = fg & ~np.isin(near, grp)
        other = (cv2.dilate(other.astype(np.uint8), k5) > 0) & ~mine
        enc[p].stdin.write(np.where(other[..., None], plate, f).tobytes())
    if i % 50 == 0:
        print(i, flush=True)
for e in enc.values():
    e.stdin.close(); e.wait()
np.savez(os.path.join(out, "mask_boxes.npz"), **{p: np.array(b) for p, b in boxes.items()}, size=np.array([W, H]))
print("done", i + 1)

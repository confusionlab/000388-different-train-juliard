"""Split a character sheet into its views. usage: split_sheet.py <person> <sheetNN.png>
Writes <person>/view_{front,left,back,right}.png (person centred on a square light-grey canvas) and face.png"""
import sys, cv2, numpy as np
ROOT = r"T:\dt-work\chars"
who, sheet = sys.argv[1], sys.argv[2]
SUB = sys.argv[3] if len(sys.argv) > 3 else ""      # optional sub-folder for the views (so earlier views are not overwritten)
FACE = not (len(sys.argv) > 4 and sys.argv[4] == "noface")
import os
OUTD = os.path.join(ROOT, who, SUB); os.makedirs(OUTD, exist_ok=True)
img = cv2.imread(rf"{ROOT}\{who}\{sheet}")
H, W = img.shape[:2]
bg = np.median(img[:40].reshape(-1, 3), axis=0)
d = np.abs(img.astype(np.float32) - bg).max(axis=2)
fg = cv2.morphologyEx((d > 28).astype(np.uint8), cv2.MORPH_OPEN, np.ones((5, 5), np.uint8))
cols = fg.sum(axis=0) > 6
runs, x = [], 0
while x < W:
    if cols[x]:
        x1 = x
        while x1 < W and (cols[x1] or cols[x1:x1 + 40].any()):
            x1 += 1
        if x1 - x > 60:
            runs.append((x, x1))
        x = x1
    else:
        x += 1
print("runs", runs)
assert len(runs) >= (5 if FACE else 4), "expected 4 figures (+ face)"
names = ["front", "left", "back", "right"]
tops, bots = [], []
for (x0, x1) in runs[:4]:
    ys = np.nonzero(fg[:, x0:x1].sum(axis=1) > 3)[0]
    tops.append(ys.min()); bots.append(ys.max())
y0, y1 = min(tops), max(bots)
side = int((y1 - y0) * 1.08)
for name, (x0, x1) in zip(names, runs[:4]):
    canvas = np.empty((side, side, 3), np.uint8); canvas[:] = bg.astype(np.uint8)
    m = 12
    xa, xb = max(0, x0 - m), min(W, x1 + m)
    ya, yb = max(0, y0 - m), min(H, y1 + m)
    crop = img[ya:yb, xa:xb]
    # fade the crop edges into the flat background so no seams remain
    ox = (side - crop.shape[1]) // 2; oy = (side - crop.shape[0]) // 2
    if ox < 0:
        raise SystemExit(f"{name} wider than tall?")
    canvas[oy:oy + crop.shape[0], ox:ox + crop.shape[1]] = crop
    cv2.imwrite(os.path.join(OUTD, f"view_{name}.png"), canvas)
    print(name, crop.shape, "figure px height", bots[names.index(name)] - tops[names.index(name)])
if FACE:
    cv2.imwrite(os.path.join(OUTD, "face.png"), img[:, max(0, runs[4][0] - 10):])
prev = np.hstack([cv2.resize(cv2.imread(os.path.join(OUTD, f"view_{n}.png")), (512, 512)) for n in names])
cv2.imwrite(os.path.join(OUTD, "views_preview.jpg"), prev)

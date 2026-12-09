import cv2, numpy as np, sys
src, lab, out = sys.argv[1:4]
frames = [int(x) for x in sys.argv[4:]]
a, b = cv2.VideoCapture(src), cv2.VideoCapture(lab)
cols = np.array([(0,0,0),(60,60,255),(255,120,60),(120,255,60),(60,220,255),(30,30,160),(160,60,30),(60,160,30),(30,110,160)], np.float32)
tiles = []
i = 0
while True:
    ok, f = a.read(); ok2, l = b.read()
    if not ok or not ok2: break
    if i in frames:
        k = np.rint(l[..., 0] / 25.0).astype(int).clip(0, 8)
        vis = np.where((k > 0)[..., None], f * 0.4 + cols[k] * 0.6, f).astype(np.uint8)
        cv2.putText(vis, str(i), (20, 60), 0, 2, (255, 255, 255), 3)
        tiles.append(cv2.resize(vis, (960, 540)))
    i += 1
print(i, 'frames')
cv2.imwrite(out, np.vstack(tiles))

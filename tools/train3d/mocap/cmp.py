import cv2, numpy as np, sys
a = cv2.VideoCapture(sys.argv[1]); b = cv2.VideoCapture(sys.argv[2]); errs = []
while True:
    o1, f = a.read(); o2, g = b.read()
    if not (o1 and o2): break
    f = cv2.cvtColor(cv2.resize(f, (480, 270), interpolation=cv2.INTER_AREA), cv2.COLOR_BGR2GRAY).astype(np.float32)
    g = cv2.cvtColor(cv2.resize(g, (480, 270), interpolation=cv2.INTER_AREA), cv2.COLOR_BGR2GRAY).astype(np.float32)
    errs.append(np.abs((f - f.mean()) - (g - g.mean())).mean())
e = np.array(errs); print(len(e), e.mean(), e.max(), int(e.argmax()), e[-5:])

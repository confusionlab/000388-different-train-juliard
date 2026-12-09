import cv2, numpy as np, sys
a = cv2.VideoCapture(sys.argv[1]); b = cv2.VideoCapture(sys.argv[2])
def grab(c, n):
    out = []
    for _ in range(n):
        ok, f = c.read()
        if not ok: break
        out.append(cv2.cvtColor(cv2.resize(f, (480, 270), interpolation=cv2.INTER_AREA), cv2.COLOR_BGR2GRAY).astype(np.float32))
    return out
A = grab(a, 500); B = grab(b, 40)
print(len(A), 'hi-res frames')
for j in (0, 20, 39):
    d = [np.abs((A[i] - A[i].mean()) - (B[j] - B[j].mean())).mean() for i in range(len(A) - 0)]
    i = int(np.argmin(d)); print('ref', j, '-> hi', i, 'offset', i - j, 'err', d[i], 'neighbours', d[max(i-1,0)], d[min(i+1,len(d)-1)])

import cv2, numpy as np, glob, os
REF = r"T:\dt-work\chars\ref"; S = 4096/1920
HB = {"cellist": (545,150,745,350), "violin_left": (760,115,960,315), "violin_right": (1310,100,1510,300), "viola_right": (1380,150,1590,360)}
ts = sorted(os.path.basename(p)[5:11] for p in glob.glob(REF + r"\full_*.png"))
rows = []
for who,(x0,y0,x1,y1) in HB.items():
    r = []
    for t in ts:
        c = cv2.resize(cv2.imread(rf"{REF}\full_{t}.png")[int(y0*S):int(y1*S), int(x0*S):int(x1*S)], (190,190))
        cv2.putText(c, t, (4,16), 0, 0.5, (255,255,255), 1); r.append(c)
    rows.append(np.hstack(r))
cv2.imwrite(REF + r"\heads_all.jpg", np.vstack(rows))

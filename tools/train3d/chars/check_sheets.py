import cv2, numpy as np, sys
R = r"T:\dt-work\chars"
tag = sys.argv[1]
for p in ["cellist", "violin_left", "violin_right", "viola_right"]:
    def L(n, h=900):
        im = cv2.imread(rf"{R}\check\{p}_{tag}_{n}.png"); return cv2.resize(im, (im.shape[1] * h // im.shape[0], h))
    body = np.hstack([L(n) for n in ("front", "left", "back", "right", "q34")])
    ref = cv2.imread(rf"{R}\ref\{p}\head_0010.0.jpg"); ref = cv2.resize(ref, (600, 600))
    faces = np.hstack([ref] + [L(n, 600) for n in ("faceL", "face34", "face")])
    seat = np.hstack([L(n, 700) for n in ("seat_front", "seat_left", "seat_q34", "seat_back")])
    cv2.imwrite(rf"{R}\check\{p}_{tag}_body.jpg", body); cv2.imwrite(rf"{R}\check\{p}_{tag}_faces.jpg", faces); cv2.imwrite(rf"{R}\check\{p}_{tag}_seated.jpg", seat)

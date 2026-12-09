"""Cut per-person reference crops (body + head) out of the graded 4K frames."""
import cv2, os
REF = r"T:\dt-work\chars\ref"
S = 4096 / 1920
# boxes in 1920-wide preview coordinates: (x0, y0, x1, y1)
BOX = {
 "cellist":      {"body": (270, 140, 790, 1012), "head": (545, 150, 745, 350)},
 "violin_left":  {"body": (520, 110, 980, 900),  "head": (760, 115, 960, 315)},
 "violin_right": {"body": (1060, 100, 1600, 900), "head": (1310, 100, 1510, 300)},
 "viola_right":  {"body": (1140, 140, 1680, 1012), "head": (1380, 150, 1590, 360)},
}
for t in ("0010.0", "0058.0", "0042.0", "0020.0", "0030.0", "0100.0"):
    img = cv2.imread(rf"{REF}\full_{t}.png")
    for who, b in BOX.items():
        for part, (x0, y0, x1, y1) in b.items():
            c = img[int(y0 * S):int(y1 * S), int(x0 * S):int(x1 * S)]
            if part == "head":
                c = cv2.resize(c, None, fx=2, fy=2, interpolation=cv2.INTER_LANCZOS4)
            os.makedirs(rf"{REF}\{who}", exist_ok=True)
            cv2.imwrite(rf"{REF}\{who}\{part}_{t}.jpg", c, [cv2.IMWRITE_JPEG_QUALITY, 95])
# contact sheet of heads for a quick look
import numpy as np
rows = []
for who in BOX:
    rows.append(np.hstack([cv2.resize(cv2.imread(rf"{REF}\{who}\head_{t}.jpg"), (420, 420)) for t in ("0010.0", "0058.0", "0042.0")]))
cv2.imwrite(rf"{REF}\heads_sheet.jpg", np.vstack(rows))

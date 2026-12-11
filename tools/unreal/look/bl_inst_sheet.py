"""[look-inst] before | after contact sheet: venv python bl_inst_sheet.py <qa dir> <kind> <out.jpg> view1,view2,..."""
import sys
from PIL import Image, ImageDraw
D, K, OUT, V = sys.argv[1], sys.argv[2], sys.argv[3], sys.argv[4].split(",")
rows = []
for v in V:
    ims = []
    for t in ("before", "after"):
        try: ims.append(Image.open(f"{D}/{K}_{t}_{v}.png").convert("RGB"))
        except FileNotFoundError: ims.append(Image.new("RGB", (960, 540)))
    w, h = ims[0].size
    r = Image.new("RGB", (w * 2 + 8, h)); r.paste(ims[0], (0, 0)); r.paste(ims[1], (w + 8, 0))
    d = ImageDraw.Draw(r); d.text((8, 8), f"{K} {v} BEFORE (Meshy)", fill=(255, 255, 0)); d.text((w + 16, 8), f"{v} AFTER (r2)", fill=(255, 255, 0))
    rows.append(r)
S = Image.new("RGB", (rows[0].width, sum(r.height + 8 for r in rows)))
y = 0
for r in rows: S.paste(r, (0, y)); y += r.height + 8
S.save(OUT, quality=88)

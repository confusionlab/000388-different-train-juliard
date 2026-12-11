"""[look] labelled comparison sheet: rows = variants (or before/after), columns = shots.
    python look_sheet.py --out sheet.jpg --width 640 --row "label=dir_or_glob" ... --cols Close,HandNeck,Default,HandBow [--frame 0200] [--look Warm]
A row dir is searched for a PNG whose name contains '_<Col>.' and the frame (first match)."""
import argparse, glob, os
from PIL import Image, ImageDraw, ImageFont
ap = argparse.ArgumentParser()
ap.add_argument("--out", required=True); ap.add_argument("--width", type=int, default=640)
ap.add_argument("--row", action="append", required=True); ap.add_argument("--cols", default="Close,HandNeck,Default,HandBow")
ap.add_argument("--frame", default="0200"); ap.add_argument("--look", default="")
a = ap.parse_args()
cols = a.cols.split(",")
try: font = ImageFont.truetype("arial.ttf", 18)
except Exception: font = ImageFont.load_default()
rows = []
for r in a.row:
    lab, d = r.split("=", 1)
    imgs = []
    for c in cols:
        fs = sorted(f for f in glob.glob(os.path.join(d, "**", "*.png"), recursive=True) if f"_{c}." in os.path.basename(f) and a.frame in os.path.basename(f) and (a.look in os.path.basename(f)))
        imgs.append(Image.open(fs[0]).convert("RGB") if fs else None)
    rows.append((lab, imgs))
W = a.width; H = int(W * 9 / 16); hdr = 26
S = Image.new("RGB", (W * len(cols), (H + hdr) * len(rows)), (20, 20, 20)); D = ImageDraw.Draw(S)
for i, (lab, imgs) in enumerate(rows):
    for j, im in enumerate(imgs):
        x, y = j * W, i * (H + hdr)
        D.text((x + 6, y + 4), f"{lab}  {cols[j]}", fill=(230, 230, 230), font=font)
        if im is not None: S.paste(im.resize((W, H), Image.LANCZOS), (x, y + hdr))
S.save(a.out, quality=90); print("sheet", a.out, S.size)

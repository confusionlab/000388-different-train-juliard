"""Review sheet of the carriage stills (perf_render.sh): one row per (look, frame), one column per camera (Close, Default, HandBow,
HandNeck), each tile labelled.   python review_sheet.py <dir with SEQ_<Look>[_PT]_<Cam>.<frame>.png> --stills 200,1400 --out sheet.jpg"""
import argparse, glob, os, re
from PIL import Image, ImageDraw, ImageFont

ap = argparse.ArgumentParser()
ap.add_argument("dir")
ap.add_argument("--stills", default="200,1400")
ap.add_argument("--out", required=True)
ap.add_argument("--tile", default="640x360")
a = ap.parse_args()
tw, th = (int(v) for v in a.tile.split("x"))
cams = ["Close", "Default", "HandBow", "HandNeck"]
looks = ["Warm", "Noir"]
frames = [int(f) for f in a.stills.split(",")]
found = {}
for p in glob.glob(os.path.join(a.dir, "*.png")):
    m = re.match(r"SEQ_(\w+?)(?:_PT)?_(\w+)\.(\d+)\.png$", os.path.basename(p))
    if m:
        found[(m.group(1), m.group(2), int(m.group(3)))] = p
rows = [(l, f) for f in frames for l in looks]
sheet = Image.new("RGB", (tw * len(cams), (th + 22) * len(rows)), (24, 24, 24))
d = ImageDraw.Draw(sheet)
try:
    font = ImageFont.truetype("arial.ttf", 15)
except OSError:
    font = ImageFont.load_default()
for r, (l, f) in enumerate(rows):
    for c, cam in enumerate(cams):
        x, y = c * tw, r * (th + 22)
        p = found.get((l, cam, f))
        if p:
            sheet.paste(Image.open(p).convert("RGB").resize((tw, th), Image.LANCZOS), (x, y + 22))
        d.text((x + 6, y + 3), f"{l} {cam}  frame {f}  ({f * 1001 / 30000:.2f} s)" + ("" if p else "  MISSING"), fill=(230, 230, 230), font=font)
sheet.save(a.out, quality=90)
print("sheet", a.out, len(found), "stills")

"""Before / after likeness sheet: rows = source model render, then one row per studio render set (path-traced, MH_Studio).
  python ba_sheet.py --player violin_right --rows "round 1:vr4" "round 2:vr5" --out T:/unreal/musician/characters/compare/violin_right_sheet_r2.jpg
Source row: <musician>/characters/compare/<p>/ref/head_y###.png (bl_compare_views.py --ref-out). Render rows: <work>/renders/studio/pathtraced_<tag>/
SEQ_Studio_<p>.000N.png (frames = yaws 0, 30, 60, 90). Each image is cropped to the head and shoulders (top 62 %)."""
import argparse, glob, os
from PIL import Image, ImageDraw, ImageFont
ap = argparse.ArgumentParser()
ap.add_argument("--player", required=True); ap.add_argument("--rows", nargs="+", required=True); ap.add_argument("--out", required=True)
ap.add_argument("--work", default="T:/unreal/metahuman"); ap.add_argument("--cmp", default="T:/unreal/musician/characters/compare")
ap.add_argument("--crop", type=float, default=0.62)
a = ap.parse_args()
TW = 330
def tile(p, crop):
    im = Image.open(p).convert("RGB")
    if crop:
        im = im.crop((0, 0, im.width, int(im.height * crop)))
    return im.resize((TW, int(TW * im.height / im.width)))
rows = [("source model", [tile(f"{a.cmp}/{a.player}/ref/head_y{y:03d}.png", 0) for y in (0, 30, 60, 90)])]
for r in a.rows:
    label, tag = r.split(":", 1)
    fs = sorted(glob.glob(f"{a.work}/renders/studio/pathtraced_{tag}/SEQ_Studio_*.png"))[:4]
    rows.append((f"{label} ({tag})", [tile(f, a.crop) for f in fs]))
font = ImageFont.truetype("arial.ttf", 18)
H = [max(t.height for t in ts) for _, ts in rows]
sheet = Image.new("RGB", (TW * 4, sum(H) + 28 * len(rows)), (255, 255, 255))
d = ImageDraw.Draw(sheet); y = 0
for (label, ts), h in zip(rows, H):
    d.text((6, y + 4), f"{a.player}: {label}", fill=(0, 0, 0), font=font); y += 28
    for i, t in enumerate(ts):
        sheet.paste(t, (i * TW, y))
    y += h
os.makedirs(os.path.dirname(a.out), exist_ok=True)
sheet.save(a.out, quality=90)
print("SHEET", a.out, sheet.size)

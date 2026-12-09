"""Round-2 scene sheet: path-traced stills of the carriage (looks x cameras) with the MetaHuman cellist + garment detail crops.
  python scene_sheet.py --dir-warm <stills dir> --dir-noir <stills dir> [--frame 200] [--out compare/round2_sheet.jpg] [--note "..."]"""
import argparse, os
from PIL import Image, ImageDraw, ImageFont
ap = argparse.ArgumentParser()
ap.add_argument("--dir-warm", required=True); ap.add_argument("--dir-noir", required=True); ap.add_argument("--frame", type=int, default=200)
ap.add_argument("--cams", default="Close,Default,Aisle,Window"); ap.add_argument("--out", default="T:/unreal/metahuman/compare/round2_sheet.jpg")
ap.add_argument("--crops", default="Warm:Close:900,520,1720,1080;Warm:Default:330,250,930,850;Warm:Aisle:830,260,1380,1060;Warm:Window:790,220,1330,560")
ap.add_argument("--note", default="")
a = ap.parse_args()
cams = a.cams.split(",")
def still(look, cam):
    d = a.dir_warm if look == "Warm" else a.dir_noir
    for name in (f"SEQ_{look}_PT_{cam}", f"SEQ_{look}_{cam}"):
        p = os.path.join(d, f"{name}.{a.frame:04d}.png")
        if os.path.exists(p): return p
TW, TH = 760, 428
font = ImageFont.truetype("arial.ttf", 18); big = ImageFont.truetype("arialbd.ttf", 22)
crops = [c.split(":") for c in a.crops.split(";")]
CW, CH = 760 * len(cams) // len(crops), 560
W = TW * len(cams); H = 44 + 2 * (TH + 30) + 40 + CH + (34 if a.note else 0)
S = Image.new("RGB", (W, H), (245, 245, 245)); d = ImageDraw.Draw(S)
d.text((10, 10), "Round 2: MetaHuman cellist (Option 1) in the carriage, garments simulated (Blender cloth -> geometry caches), path-traced, frame %d" % a.frame, font=big, fill=(0, 0, 0))
for r, look in enumerate(("Warm", "Noir")):
    for c, cam in enumerate(cams):
        p = still(look, cam); y = 44 + r * (TH + 30)
        if p:
            S.paste(Image.open(p).convert("RGB").resize((TW, TH), Image.LANCZOS), (c * TW, y))
        d.text((c * TW + 8, y + TH + 4), f"{look} / {cam}", font=font, fill=(0, 0, 0))
y = 44 + 2 * (TH + 30)
d.text((10, y + 8), "details: tulle sleeve + collar (Close), blouse / skirt / sleeve (Default, Aisle), through the window (Window)", font=big, fill=(0, 0, 0))
for i, (look, cam, box) in enumerate(crops):
    p = still(look, cam)
    if not p: continue
    x0, y0, x1, y1 = [int(v) for v in box.split(",")]
    im = Image.open(p).convert("RGB").crop((x0, y0, x1, y1))
    r = min(CW / im.width, CH / im.height); im = im.resize((int(im.width * r), int(im.height * r)), Image.LANCZOS)
    S.paste(im, (i * CW + (CW - im.width) // 2, y + 40))
if a.note:
    d.text((10, H - 28), a.note, font=font, fill=(60, 60, 60))
S.save(a.out, quality=90); print(a.out)

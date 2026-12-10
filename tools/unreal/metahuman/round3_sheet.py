"""Round-3 sheet (round 4 reuses it with --title / --pair-title / --labels / --hands-title): the drift fix (before / after crops), the skin-visibility metric over the whole take, path-traced stills (Warm / Noir x
Close / Default / Aisle / Window) at frames 200 and 660.
    python round3_sheet.py --pt-warm <dir> --pt-noir <dir> --before <review root> --after <review root> --mask-before <root> --mask-after <root>
                           [--metric-final <root>] [--out T:/unreal/metahuman/compare/round3_sheet.jpg] [--note "..."]
"""
import argparse
import glob
import json
import os

import numpy as np
from PIL import Image, ImageDraw, ImageFont

ap = argparse.ArgumentParser()
for k in ("pt-warm", "pt-noir", "before", "after", "mask-before", "mask-after"):
    ap.add_argument("--" + k, required=True)
ap.add_argument("--metric-final", default="")
ap.add_argument("--frames", default="200,660")
ap.add_argument("--cams", default="Close,Default,Aisle,Window")
ap.add_argument("--out", default="T:/unreal/metahuman/compare/round3_sheet.jpg")
ap.add_argument("--note", default="")
ap.add_argument("--hands", default="", help="label=path;label=path (path-traced hand close-ups, one row)")
ap.add_argument("--title", default="Round 3: MetaHuman cellist - body / garment drift found and fixed (geometry caches were not running), sleeves re-simulated")
ap.add_argument("--pair-title", default="Before | after (Lumen review, 960x540): left of each pair = round-2 state, right = round 3")
ap.add_argument("--labels", default="before fix,cache fix,final: + correctives-aware re-sim", help="metric series labels (mask-before, mask-after, metric-final)")
ap.add_argument("--hands-title", default="Hands, path-traced (body correctives ON at render time)")
a = ap.parse_args()
cams = a.cams.split(",")
frames = [int(x) for x in a.frames.split(",")]
font = ImageFont.truetype("arial.ttf", 17)
big = ImageFont.truetype("arialbd.ttf", 22)
mid = ImageFont.truetype("arialbd.ttf", 18)


def find(d, look, cam, f):
    for name in (f"SEQ_{look}_PT_{cam}", f"SEQ_{look}_{cam}"):
        for sub in ("", f"frames_{cam}"):
            p = os.path.join(d, sub, f"{name}.{f:04d}.png")
            if os.path.exists(p):
                return p
    return None


def tile(p, w, h, box=None):
    if not p:
        return Image.new("RGB", (w, h), (60, 60, 60))
    im = Image.open(p).convert("RGB")
    if box:
        sx, sy = im.size[0] / 1920.0, im.size[1] / 1080.0
        im = im.crop((int(box[0] * sx), int(box[1] * sy), int(box[2] * sx), int(box[3] * sy)))
    return im.resize((w, h), Image.LANCZOS)


def series(root, cam):
    rows = []
    for f in sorted(glob.glob(os.path.join(root, "Warm", f"frames_{cam}", "*.png"))):
        fr = int(f.split(".")[-2])
        if fr >= 1700:
            continue
        x = np.asarray(Image.open(f).convert("RGB")).astype(np.int16)
        r, g, b = x[..., 0], x[..., 1], x[..., 2]
        rows.append((fr, int(((r - np.maximum(g, b) > 60) & (r > 110)).sum())))
    return np.array(rows)


TW, TH = 480, 270
W = TW * 4
# --- section 1: before / after crops (review renders, same frames)
pairs = [("Close", 200, (0, 380, 1500, 1080)), ("Close", 660, (500, 300, 1700, 1080)), ("Default", 660, (0, 240, 800, 1080))]
CW, CH = 320, 200
sec1_h = 30 + CH + 26
# --- section 2: metric chart
LAB = a.labels.split(",")
roots = [(LAB[0], a.mask_before, (200, 60, 60)), (LAB[1], a.mask_after, (230, 150, 40))]
if a.metric_final:
    roots.append((LAB[2], a.metric_final, (40, 140, 60)))
CHART_H = 210
sec2_h = 30 + 2 * CHART_H + 20
# --- section 3: PT grid
sec3_h = len(frames) * (30 + 2 * (TH + 24))
hands = [h.split("=", 1) for h in a.hands.split(";")] if a.hands else []
HW = W // max(len(hands), 1); HH = HW * 9 // 16
sec4_h = (30 + HH + 24) if hands else 0
H = 44 + sec1_h + sec2_h + sec3_h + sec4_h + (20 + 20 * len(a.note.split("|")) if a.note else 10)
S = Image.new("RGB", (W, H), (245, 245, 245))
d = ImageDraw.Draw(S)
d.text((10, 10), a.title, font=big, fill=(0, 0, 0))
y = 44
d.text((10, y), a.pair_title, font=mid, fill=(0, 0, 0))
y += 30
x = 10
for cam, f, box in pairs:
    for k, root in enumerate((a.before, a.after)):
        S.paste(tile(find(os.path.join(root, "Warm"), "Warm", cam, f), CW, CH, box), (x + k * (CW + 4), y))
    d.text((x, y + CH + 3), f"{cam} {f}: before | after", font=font, fill=(0, 0, 0))
    x += 2 * CW + 24
y += CH + 26
d.text((10, y), "Visible skin where a garment must be (red px per frame, unlit mask render, every 5th frame of the 57 s take)", font=mid, fill=(0, 0, 0))
y += 30
summary = {}
for ci, cam in enumerate(("Close", "Default")):
    data = [(lab, series(r, cam), col) for lab, r, col in roots]
    ymax = max(max(s[:, 1].max() for _, s, _ in data), 1)
    x0, y0, cw, chh = 80, y + ci * CHART_H, W - 520, CHART_H - 40
    d.rectangle((x0, y0, x0 + cw, y0 + chh), outline=(150, 150, 150), fill=(255, 255, 255))
    d.text((10, y0 + chh // 2 - 10), cam, font=mid, fill=(0, 0, 0))
    d.text((x0 + 4, y0 + 2), f"{ymax} px", font=font, fill=(110, 110, 110))
    for t in range(0, 1700, 200):
        xx = x0 + cw * t / 1700
        d.line((xx, y0 + chh, xx, y0 + chh + 5), fill=(100, 100, 100)); d.text((xx - 10, y0 + chh + 6), str(t), font=font, fill=(80, 80, 80))
    ly = y0 + 6
    for lab, s, col in data:
        pts = [(x0 + cw * fr / 1700, y0 + chh - chh * v / ymax) for fr, v in s]
        d.line(pts, fill=col, width=2)
        bad = int((s[:, 1] >= 150).sum())
        summary.setdefault(cam, {})[lab] = {"frames": int(len(s)), "defective": bad, "red_px_total": int(s[:, 1].sum())}
        d.text((x0 + cw + 12, ly), lab, font=font, fill=col)
        d.text((x0 + cw + 12, ly + 19), f"   {s[:, 1].sum() / 1e6:.2f} M red px, max {s[:, 1].max()}/frame, {bad}/{len(s)} fr >= 150 px", font=font, fill=col)
        ly += 44
y += 2 * CHART_H + 20
for f in frames:
    d.text((10, y), f"Path-traced 1920x1080, frame {f}", font=mid, fill=(0, 0, 0))
    y += 30
    for r, (look, dd) in enumerate((("Warm", a.pt_warm), ("Noir", a.pt_noir))):
        for c, cam in enumerate(cams):
            S.paste(tile(find(dd, look, cam, f), TW, TH), (c * TW, y))
            d.text((c * TW + 6, y + TH + 2), f"{look} / {cam}", font=font, fill=(0, 0, 0))
        y += TH + 24
if hands:
    d.text((10, y), a.hands_title, font=mid, fill=(0, 0, 0))
    y += 30
    for i, (lab, p) in enumerate(hands):
        S.paste(tile(p, HW, HH), (i * HW, y)); d.text((i * HW + 6, y + HH + 2), lab, font=font, fill=(0, 0, 0))
    y += HH + 24
if a.note:
    for k, line in enumerate(a.note.split("|")):
        d.text((10, y + 8 + 20 * k), line.strip(), font=font, fill=(60, 60, 60))
S.save(a.out, quality=90)
json.dump(summary, open(os.path.splitext(a.out)[0] + ".json", "w"), indent=1)
print("SHEET", a.out, json.dumps(summary))

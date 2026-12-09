"""Portrait checkpoint sheet: reference | Option 1 (MetaHuman skin) | Option 2 (photo-mapped delit skin), path-traced studio views with the
strand hair + one carriage row (Warm Close), likeness numbers under every render.

  python portrait_sheet.py --studio <renders dir> --frames "mh:0,1,3;photo:4,5,7" --carriage "mh:<png>;photo:<png>" [--out compare/portrait_sheet.jpg]
The studio frames are copied to compare/O1|O2/render_y###.png and scored with likeness.py batch (refs = head_y###)."""
import argparse, glob, json, os, shutil, subprocess, sys
from PIL import Image, ImageDraw, ImageFont

HERE = os.path.dirname(os.path.abspath(__file__))
W = "T:/unreal/metahuman"
ap = argparse.ArgumentParser()
ap.add_argument("--studio", required=True); ap.add_argument("--frames", required=True)
ap.add_argument("--views", default="y000,y030,y090"); ap.add_argument("--carriage", default="")
ap.add_argument("--out", default=f"{W}/compare/portrait_sheet.jpg"); ap.add_argument("--note", default="")
ap.add_argument("--cols", default="", help="key|compare dir|label;... (default: mh|O1|Option 1;photo|O2|Option 2). A key without frames keeps the "
                "existing compare/<dir> renders (e.g. round 1)")
ap.add_argument("--carriage-title", default="carriage, Warm Close, path-traced (hat on)")
a = ap.parse_args()
views = a.views.split(",")
opts = [tuple(c.split("|")) for c in a.cols.split(";")] if a.cols else [("mh", "O1", "Option 1: MetaHuman skin"), ("photo", "O2", "Option 2: photo-mapped (delit)")]
frames = {k: [int(x) for x in v.split(",")] for k, v in (s.split(":") for s in a.frames.split(";"))}
pngs = sorted(glob.glob(os.path.join(a.studio, "*.png")))
for skin, d, _ in opts:
    if skin not in frames:
        continue
    od = f"{W}/compare/{d}"
    os.makedirs(od, exist_ok=True)
    for v, fr in zip(views, frames[skin]):
        src = next(p for p in pngs if p.endswith(f".{fr:04d}.png"))
        shutil.copy(src, f"{od}/render_{v}.png")
    subprocess.run([sys.executable, os.path.join(HERE, "likeness.py"), "batch", od, f"{W}/refs"], check=True, capture_output=True)
car = dict(s.split(":", 1) for s in a.carriage.split(";")) if a.carriage else {}

H, PW, cap = 620, 465, 96
font = ImageFont.truetype("arial.ttf", 17); big = ImageFont.truetype("arialbd.ttf", 22)
rows = len(views) + (1 if car else 0)
CH = 330
sheet = Image.new("RGB", (PW * (len(opts) + 1) + 20 * len(opts), 50 + len(views) * (H + cap) + ((CH + 60) if car else 0) + (30 if a.note else 0)), (245, 245, 245))
d = ImageDraw.Draw(sheet)
d.text((10, 12), "reference (AI turnaround)", font=big, fill=(0, 0, 0))
for j, (_, _, label) in enumerate(opts):
    d.text((PW * (j + 1) + 20 * (j + 1), 12), label, font=big, fill=(0, 0, 0))


def fit(im, w, h):
    im = im.convert("RGB"); r = min(w / im.width, h / im.height)
    im = im.resize((int(im.width * r), int(im.height * r)), Image.LANCZOS)
    c = Image.new("RGB", (w, h), (205, 205, 205)); c.paste(im, ((w - im.width) // 2, (h - im.height) // 2)); return c


summary = {}
for i, v in enumerate(views):
    y = 50 + i * (H + cap)
    sheet.paste(fit(Image.open(f"{W}/refs/head_{v}.png"), PW, H), (0, y))
    d.text((8, y + H + 6), f"head_{v}", font=font, fill=(60, 60, 60))
    for j, (skin, k, label) in enumerate(opts):
        x = PW * (j + 1) + 20 * (j + 1)
        sheet.paste(fit(Image.open(f"{W}/compare/{k}/render_{v}.png"), PW, H), (x, y))
        t = json.load(open(f"{W}/compare/{k}/likeness/likeness_table.json"))
        r = next(q for q in t if os.path.basename(q["render"]) == f"render_{v}.png")
        lines = [f"SFace cos {r['sface_cos']:.2f}   head IoU {r['iou_head']:.2f}"]
        row = {"sface": round(r["sface_cos"], 3), "iou_head": round(r["iou_head"], 3)}
        if r["mode"] == "landmarks":
            p = r["landmarks_procrustes"]
            lines.append(f"landmarks RMS {p['rms']:.1f} % IOD (max {p['max']:.1f})   oval IoU {r['iou_oval']:.2f}")
            lines.append(f"eyes {p['eyes']['rms']:.1f}  brows {p['brows']['rms']:.1f}  nose {p['nose']['rms']:.1f}  mouth {p['mouth']['rms']:.1f}  oval {p['oval']['rms']:.1f}")
            row.update(lm_rms=round(p["rms"], 2), iou_oval=round(r["iou_oval"], 3))
        else:
            pr = r.get("profile") or {}
            lines.append(f"profile line RMS {pr.get('rms_pct_head_h', float('nan')):.2f} % of head height")
            row.update(profile_rms=round(pr.get("rms_pct_head_h", float("nan")), 2))
        summary.setdefault(skin, {})[v] = row
        for n, l in enumerate(lines):
            d.text((x + 8, y + H + 6 + n * 22), l, font=font, fill=(0, 0, 0))
if car:
    y = 50 + len(views) * (H + cap)
    d.text((8, y + 4), a.carriage_title, font=big, fill=(0, 0, 0))
    sheet.paste(fit(Image.open(f"{W}/refs/head_hat_y000.png"), PW, CH), (0, y + 34))
    for j, (skin, k, label) in enumerate(opts):
        if skin in car:
            sheet.paste(fit(Image.open(car[skin]), PW, CH), (PW * (j + 1) + 20 * (j + 1), y + 34))
if a.note:
    d.text((10, sheet.height - 26), a.note, font=font, fill=(60, 60, 60))
sheet.save(a.out, quality=92)
json.dump(summary, open(os.path.splitext(a.out)[0] + ".json", "w"), indent=1)
print(a.out); print(json.dumps(summary, indent=1))

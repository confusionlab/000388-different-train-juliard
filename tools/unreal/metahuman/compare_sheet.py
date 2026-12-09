"""Sheet for the face-fit checkpoint: per view the reference image and one render per candidate, with the likeness numbers.
  python compare_sheet.py A:"landmark fit" B:"From Custom Mesh" [...] [--out T:/unreal/metahuman/compare/sheet.jpg]
Needs <work>/compare/<X>/render_y###.png and likeness/likeness_table.json (likeness.py batch)."""
import json, os, sys
from PIL import Image, ImageDraw, ImageFont
W = "T:/unreal/metahuman"
out = sys.argv[sys.argv.index("--out") + 1] if "--out" in sys.argv else f"{W}/compare/sheet.jpg"
views = sys.argv[sys.argv.index("--views") + 1].split(",") if "--views" in sys.argv else ["y000", "y030", "y060", "y090"]
skip = {"--out", "--views"}
args = [a for i, a in enumerate(sys.argv[1:], 1) if not a.startswith("--") and sys.argv[i - 1] not in skip]
cands = [a.split(":", 1) for a in args]
H, PW = 620, 465
font = ImageFont.truetype("arial.ttf", 17); big = ImageFont.truetype("arialbd.ttf", 22)
cap = 96
sheet = Image.new("RGB", (PW * (1 + len(cands)) + 20, 50 + len(views) * (H + cap)), (245, 245, 245))
d = ImageDraw.Draw(sheet)
d.text((10, 12), "reference (AI turnaround)", font=big, fill=(0, 0, 0))
for j, (k, label) in enumerate(cands):
    d.text((PW * (j + 1) + 20, 12), f"{k}: {label}", font=big, fill=(0, 0, 0))
def fit(im):
    im = im.convert("RGB"); r = min(PW / im.width, H / im.height)
    im = im.resize((int(im.width * r), int(im.height * r)), Image.LANCZOS)
    c = Image.new("RGB", (PW, H), (205, 205, 205)); c.paste(im, ((PW - im.width) // 2, (H - im.height) // 2)); return c
summary = {}
for i, v in enumerate(views):
    y = 50 + i * (H + cap)
    sheet.paste(fit(Image.open(f"{W}/refs/head_{v}.png")), (0, y))
    d.text((8, y + H + 6), f"head_{v}", font=font, fill=(60, 60, 60))
    for j, (k, label) in enumerate(cands):
        f = f"{W}/compare/{k}/render_{v}.png"
        im = Image.open(f)
        bg = Image.new("RGB", im.size, (205, 205, 205))
        if im.mode == "RGBA":
            bg.paste(im, mask=im.split()[3]); im = bg
        sheet.paste(fit(im), (PW * (j + 1) + 20, y))
        t = json.load(open(f"{W}/compare/{k}/likeness/likeness_table.json"))
        r = next(x for x in t if os.path.basename(x["render"]) == f"render_{v}.png")
        lines = [f"SFace cos {r['sface_cos']:.2f}   head IoU {r['iou_head']:.2f}"]
        row = {"sface": round(r["sface_cos"], 3), "iou_head": round(r["iou_head"], 3)}
        if r["mode"] == "landmarks":
            p = r["landmarks_procrustes"]
            lines.append(f"landmarks RMS {p['rms']:.1f} % IOD (max {p['max']:.1f})   oval IoU {r['iou_oval']:.2f}")
            lines.append(f"eyes {p['eyes']['rms']:.1f}  brows {p['brows']['rms']:.1f}  nose {p['nose']['rms']:.1f}  mouth {p['mouth']['rms']:.1f}  oval {p['oval']['rms']:.1f}")
            row.update(lm_rms=round(p["rms"], 2), lm_max=round(p["max"], 2), iou_oval=round(r["iou_oval"], 3))
        else:
            pr = r.get("profile") or {}
            lines.append(f"profile line RMS {pr.get('rms_pct_head_h', float('nan')):.2f} % of head height")
            row.update(profile_rms=round(pr.get("rms_pct_head_h", float("nan")), 2))
        summary.setdefault(k, {})[v] = row
        for n, l in enumerate(lines):
            d.text((PW * (j + 1) + 28, y + H + 6 + n * 22), l, font=font, fill=(0, 0, 0))
sheet.save(out, quality=92)
json.dump(summary, open(os.path.splitext(out)[0] + ".json", "w"), indent=1)
print(out); print(json.dumps(summary))

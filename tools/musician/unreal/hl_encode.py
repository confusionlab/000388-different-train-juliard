"""Hands lab review media from the rendered PNGs (handslab.ps1 runs it with the venv python; needs ffmpeg and Pillow).

  python hl_encode.py <out>        (<out> = T:/unreal/musician/renders/<round>, holding build.json and png/<placement>_<Cam>/)
-> <out>/<placement>_<Cam>.mp4   one clip per camera, H.264 crf 18, frame number and camera burnt in (frame = anim JSON frame)
   <out>/<placement>_grid.mp4    all cameras of a placement side by side (3 x 2, synchronised), the quickest review
   <out>/contact_sheet.jpg       rows = cameras, columns = 6 frames across the range (the bake's check frames included)
   audio: props.json "audio" (wav, t = 0 at frame 0) is muxed into the clips when present."""
import glob
import json
import os
import subprocess
import sys

from PIL import Image, ImageDraw, ImageFont

OUT = sys.argv[1].rstrip("/\\")
B = json.load(open(os.path.join(OUT, "build.json")))
FONT = "C\\:/Windows/Fonts/consola.ttf"
try:
    PF = ImageFont.truetype("C:/Windows/Fonts/consola.ttf", 18)
except Exception:
    PF = ImageFont.load_default()


def frames_of(d):
    fs = sorted(glob.glob(os.path.join(d, "*.png")))
    return fs, [int(os.path.basename(f).split(".")[-2]) for f in fs]


def run(cmd):
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode:
        print("ffmpeg failed:", " ".join(cmd), r.stderr[-1500:])
    return r.returncode == 0


results = {"clips": [], "grids": [], "sheet": None}
by_pl = {}
for j in B["render_jobs"]:
    d = j["out"]
    fs, nums = frames_of(d)
    if not fs:
        print("no frames in", d)
        continue
    pl, cam = j["name"].rsplit("_", 1)
    by_pl.setdefault(pl, []).append((cam, d, fs, nums))
    stem = os.path.basename(fs[0]).rsplit(".", 2)[0]
    props = json.load(open(B["job"]["placements"][pl]["props"]))
    audio = props.get("audio")
    mp4 = os.path.join(OUT, f"{j['name']}.mp4")
    label = f"drawtext=fontfile='{FONT}':text='{pl} {cam}  f %{{eif\\:n+{nums[0]}\\:d}}':x=12:y=10:fontsize=22:fontcolor=white:box=1:boxcolor=black@0.45"
    cmd = ["ffmpeg", "-y", "-loglevel", "error", "-framerate", "30", "-start_number", str(nums[0]), "-i", os.path.join(d, f"{stem}.%04d.png")]
    if audio and os.path.exists(audio):
        cmd += ["-ss", f"{nums[0] / 30.0:.4f}", "-i", audio, "-map", "0:v", "-map", "1:a", "-c:a", "aac", "-b:a", "192k", "-shortest"]
    cmd += ["-vf", label, "-c:v", "libx264", "-crf", "18", "-preset", "medium", "-pix_fmt", "yuv420p", mp4]
    if run(cmd):
        results["clips"].append(mp4)
        print("clip", mp4, len(fs), "frames", nums[0], "-", nums[-1])

order = ["Wide", "LeftHand", "LeftHandThumb", "BowContact", "BowHand", "Side"]
for pl, items in by_pl.items():
    items.sort(key=lambda it: order.index(it[0]) if it[0] in order else 99)
    clips = [os.path.join(OUT, f"{pl}_{cam}.mp4") for cam, *_ in items if os.path.exists(os.path.join(OUT, f"{pl}_{cam}.mp4"))]
    if len(clips) >= 2:
        k = len(clips)
        cols = 3 if k > 4 else 2
        rows = (k + cols - 1) // cols
        ins = []
        for c in clips:
            ins += ["-i", c]
        fl = "".join(f"[{i}:v]scale=640:360,setsar=1[v{i}];" for i in range(k))
        lay = "|".join(f"{(i % cols) * 640}_{(i // cols) * 360}" for i in range(k))
        fl += "".join(f"[v{i}]" for i in range(k)) + f"xstack=inputs={k}:layout={lay}:fill=black[out]"
        g = os.path.join(OUT, f"{pl}_grid.mp4")
        if run(["ffmpeg", "-y", "-loglevel", "error", *ins, "-filter_complex", fl, "-map", "[out]", "-c:v", "libx264", "-crf", "20", "-pix_fmt", "yuv420p", g]):
            results["grids"].append(g)
            print("grid", g)

# contact sheet
rows = [(pl, cam, fs, nums) for pl, items in by_pl.items() for cam, d, fs, nums in items]
if rows:
    checks = set()
    for pl in by_pl:
        props = json.load(open(B["job"]["placements"][pl]["props"]))
        checks |= {c["frame"] for c in props.get("checks", [])}
    TW, TH, LW = 384, 216, 150
    sel_all = []
    for pl, cam, fs, nums in rows:
        lo, hi = nums[0], nums[-1]
        want = sorted({lo + (hi - lo) * i // 5 for i in range(6)} | {c for c in checks if lo <= c <= hi})
        if len(want) > 6:
            ck = [c for c in want if c in checks]
            rest = [c for c in want if c not in checks]
            want = sorted(ck + rest[: max(0, 6 - len(ck))])
        sel_all.append(want)
    ncol = max(len(s) for s in sel_all)
    sheet = Image.new("RGB", (LW + ncol * TW, len(rows) * (TH + 22) + 10), (24, 24, 24))
    dr = ImageDraw.Draw(sheet)
    for r, ((pl, cam, fs, nums), want) in enumerate(zip(rows, sel_all)):
        y = 10 + r * (TH + 22)
        dr.text((8, y + TH // 2 - 20), f"{pl}\n{cam}", fill=(230, 230, 230), font=PF)
        for c, f in enumerate(want):
            i = min(range(len(nums)), key=lambda k: abs(nums[k] - f))
            im = Image.open(fs[i]).convert("RGB").resize((TW, TH), Image.LANCZOS)
            sheet.paste(im, (LW + c * TW, y))
            dr.text((LW + c * TW + 6, y + TH + 2), f"f {nums[i]}" + ("  (check)" if nums[i] in checks else ""), fill=(255, 220, 120) if nums[i] in checks else (200, 200, 200), font=PF)
    p = os.path.join(OUT, "contact_sheet.jpg")
    sheet.save(p, quality=90)
    results["sheet"] = p
    print("sheet", p)
json.dump(results, open(os.path.join(OUT, "media.json"), "w"), indent=1)

"""Review media of a quick window (tools/musician/quick.sh): bl_qa.py PNGs -> one MP4 with the views side by side (take frame and
time burnt in, the window's audio if the bake names a wav) and a contact strip JPG (every --strip-step-th frame, views in columns).

  python tools/musician/fast/qa_media.py <quick dir> --views t_front,lh_side --f0 <take frame of window frame 0> [--fps 30] [--step 1]
         [--strip 8]
  reads <quick dir>/qa/qa_<frame>_<view>.png and <quick dir>/bake/*_props.json; writes <quick dir>/<name>.mp4, <name>_strip.jpg
"""
import argparse, glob, json, os, re, shutil, subprocess, sys
from PIL import Image, ImageDraw, ImageFont

ap = argparse.ArgumentParser()
ap.add_argument("dir"); ap.add_argument("--views", required=True); ap.add_argument("--f0", type=int, default=0)
ap.add_argument("--fps", type=float, default=30); ap.add_argument("--step", type=int, default=1); ap.add_argument("--strip", type=int, default=8)
ap.add_argument("--name", default=None); ap.add_argument("--label", default="")
a = ap.parse_args()
views = a.views.split(",")
qa = os.path.join(a.dir, "qa")
name = a.name or os.path.basename(os.path.normpath(a.dir))
frames = sorted({int(m.group(1)) for p in glob.glob(os.path.join(qa, "qa_*_*.png")) for m in [re.match(r"qa_(\d+)_", os.path.basename(p))] if m})
if not frames:
    sys.exit(f"no QA images in {qa}")
try:
    font = ImageFont.truetype("arial.ttf", 15); big = ImageFont.truetype("arialbd.ttf", 17)
except OSError:
    font = big = ImageFont.load_default()

def grid(f):
    ims = [Image.open(os.path.join(qa, f"qa_{f:04d}_{v}.png")).convert("RGB") for v in views if os.path.exists(os.path.join(qa, f"qa_{f:04d}_{v}.png"))]
    W, H = ims[0].size
    g = Image.new("RGB", (W * len(ims), H), "black")
    d = ImageDraw.Draw(g)
    for k, im in enumerate(ims):
        g.paste(im, (k * W, 0)); d.text((k * W + 8, H - 22), views[k], fill=(255, 255, 0), font=font)
    k = a.f0 + f
    d.text((8, 6), f"{a.label}  take frame {k}  t = {k / a.fps:.2f} s  (window frame {f})", fill=(255, 230, 120), font=big)
    return g

tmp = os.path.join(a.dir, "_frames")
shutil.rmtree(tmp, ignore_errors=True); os.makedirs(tmp)
for i, f in enumerate(frames):
    grid(f).save(os.path.join(tmp, f"g_{i:05d}.jpg"), quality=92)
# audio of the window (props.json audio + audio_t0 = score time of window frame 0)
props = next(iter(glob.glob(os.path.join(a.dir, "bake", "*_props.json"))), None)
wav, at0 = None, 0.0
if props:
    P = json.load(open(props))
    wav, at0 = P.get("audio"), float(P.get("audio_t0") or 0)
    if wav and not os.path.exists(wav):
        wav = None
mp4 = os.path.join(a.dir, f"{name}.mp4")
rate = a.fps / a.step
cmd = ["ffmpeg", "-y", "-loglevel", "error", "-framerate", f"{rate:g}", "-i", os.path.join(tmp, "g_%05d.jpg")]
if wav:
    cmd += ["-ss", f"{at0 + frames[0] / a.fps:.3f}", "-t", f"{len(frames) / rate:.3f}", "-i", wav, "-c:a", "aac", "-b:a", "128k", "-shortest"]
cmd += ["-vf", "pad=ceil(iw/2)*2:ceil(ih/2)*2", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", "20", "-preset", "veryfast", mp4]
r = subprocess.run(cmd, capture_output=True, text=True)
if r.returncode:
    print("ffmpeg failed:", r.stderr[-1500:])
# contact strip: every --strip-th rendered frame, one row each (views side by side), half size
sel = frames[:: max(1, a.strip // a.step)]
rows = [grid(f) for f in sel]
W, H = rows[0].size
w, h = W // 2, H // 2
cols = 2 if len(rows) > 6 else 1
nr = (len(rows) + cols - 1) // cols
strip = Image.new("RGB", (w * cols, h * nr), "black")
for i, g in enumerate(rows):
    strip.paste(g.resize((w, h)), ((i // nr) * w, (i % nr) * h))
sp = os.path.join(a.dir, f"{name}_strip.jpg")
strip.save(sp, quality=85)
shutil.rmtree(tmp, ignore_errors=True)
print(json.dumps({"mp4": mp4, "strip": sp, "frames": len(frames), "audio": wav}))

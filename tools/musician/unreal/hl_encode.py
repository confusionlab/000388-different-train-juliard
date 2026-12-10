"""Hands lab review media from the rendered PNGs (handslab.ps1 runs it with the venv python; needs ffmpeg and Pillow).

  python hl_encode.py <out>        (<out> = T:/unreal/musician/renders/<round>, holding build.json and png/<placement>_<Cam>/)
-> <out>/<placement>_<Cam>.mp4   one clip per camera, H.264 crf 18, camera and anim frame number burnt in, with the score's audio
   <out>/<placement>_grid.mp4    all cameras of a placement (synchronised, 4 x 2 / 3 x 2 at 480 x 270 each), with audio: the quickest review
   <out>/contact_sheet.jpg       compact: 6 representative frames (2 columns) x the cameras of each placement (a camera block per frame)
   <out>/stills/                 path-traced stills (handslab.ps1 -Stills), shown on the review page
   <out>/index.html              review page: grid MP4, contact sheet, stills, the build.json checks and the bake's metrics
   T:/unreal/musician/renders/index.html   list of the rounds
Audio: props.json "audio" (wav, "audio_t0" = score time of frame 0); without it the wav is looked up by the score name in
T:/unreal/musician/brain/audio (<score>_<player>.wav, <score>_<kind>.wav, <score>.wav; score = the bake folder name minus a _rNN suffix)."""
import glob
import html
import json
import os
import re
import subprocess
import sys
import time

from PIL import Image, ImageDraw, ImageFont

OUT = sys.argv[1].rstrip("/\\")
ROOT = os.path.dirname(OUT)
AUDIO_DIR = "T:/unreal/musician/brain/audio"
FPS = 30
FONT = "C\\:/Windows/Fonts/consola.ttf"
try:
    PF = ImageFont.truetype("C:/Windows/Fonts/consola.ttf", 16)
except Exception:
    PF = ImageFont.load_default()
ORDER = ["Wide", "LeftHand", "LeftHandThumb", "Fingerboard", "BowContact", "BowHand", "Side"]


def load(p, default=None):
    try:
        return json.load(open(p))
    except Exception:
        return default


B = load(os.path.join(OUT, "build.json"), {})
BS = load(os.path.join(OUT, "build_stills.json"), {})


def frames_of(d):
    fs = sorted(glob.glob(os.path.join(d, "*.png")))
    return fs, [int(os.path.basename(f).split(".")[-2]) for f in fs]


def run(cmd):
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode:
        print("ffmpeg failed:", " ".join(cmd)[:400], r.stderr[-1500:])
    return r.returncode == 0


def find_audio(props, props_path):
    """(wav, t0 seconds of frame 0, how it was found)"""
    a = props.get("audio")
    if a and os.path.exists(a):
        return a, float(props.get("audio_t0", props.get("t0", 0.0)) or 0.0), "props.json"
    folder = os.path.basename(os.path.dirname(props_path))
    names = [props.get("score")] if props.get("score") else []
    names += [re.sub(r"_r\d+[a-z]?$", "", folder), folder, re.sub(r"_[^_]+$", "", folder)]
    stem = os.path.basename(props_path).replace("_props.json", "")
    players = [props.get("score_player"), props.get("player"), stem, stem.split("_")[0]]
    for sc in [n for n in names if n]:
        for p in [x for x in players if x] + [None]:
            w = os.path.join(AUDIO_DIR, f"{sc}_{p}.wav" if p else f"{sc}.wav")
            if os.path.exists(w):
                return w.replace("\\", "/"), float(props.get("audio_t0", 0.0) or 0.0), f"by name ({sc})"
    return None, 0.0, "none"


results = {"clips": [], "grids": {}, "sheet": None, "audio": {}, "stills": {}}
by_pl = {}
props_of = {}
for j in B.get("render_jobs", []):
    d = j["out"]
    fs, nums = frames_of(d)
    if not fs:
        print("no frames in", d)
        continue
    pl, cam = j["name"].rsplit("_", 1)
    by_pl.setdefault(pl, []).append((cam, d, fs, nums))
    pp = B["job"]["placements"][pl]["props"]
    if pl not in props_of:
        props_of[pl] = load(pp, {})
        results["audio"][pl] = dict(zip(("wav", "t0", "found"), find_audio(props_of[pl], pp)))
    wav, at0 = results["audio"][pl]["wav"], results["audio"][pl]["t0"]
    stem = os.path.basename(fs[0]).rsplit(".", 2)[0]
    mp4 = os.path.join(OUT, f"{j['name']}.mp4")
    label = f"drawtext=fontfile='{FONT}':text='{pl} {cam}  f %{{eif\\:n+{nums[0]}\\:d}}':x=12:y=10:fontsize=22:fontcolor=white:box=1:boxcolor=black@0.45"
    cmd = ["ffmpeg", "-y", "-loglevel", "error", "-framerate", str(FPS), "-start_number", str(nums[0]), "-i", os.path.join(d, f"{stem}.%04d.png")]
    if wav:
        # audio t = at0 + frame / fps; the clip starts at frame nums[0]
        cmd += ["-ss", f"{max(0.0, at0 + nums[0] / FPS):.4f}", "-i", wav, "-map", "0:v", "-map", "1:a", "-c:a", "aac", "-b:a", "192k", "-shortest"]
    cmd += ["-vf", label, "-c:v", "libx264", "-crf", "18", "-preset", "medium", "-pix_fmt", "yuv420p", mp4]
    if run(cmd):
        results["clips"].append(mp4)
        print("clip", mp4, len(fs), "frames", nums[0], "-", nums[-1], "audio", wav or "-")

for pl, items in by_pl.items():
    items.sort(key=lambda it: ORDER.index(it[0]) if it[0] in ORDER else 99)
    clips = [os.path.join(OUT, f"{pl}_{cam}.mp4") for cam, *_ in items if os.path.exists(os.path.join(OUT, f"{pl}_{cam}.mp4"))]
    if len(clips) >= 2:
        k = len(clips)
        cols = 4 if k > 6 else (3 if k > 4 else 2)
        tw, th = (480, 270) if cols == 4 else (640, 360)
        ins = []
        for c in clips:
            ins += ["-i", c]
        fl = "".join(f"[{i}:v]scale={tw}:{th},setsar=1[v{i}];" for i in range(k))
        lay = "|".join(f"{(i % cols) * tw}_{(i // cols) * th}" for i in range(k))
        fl += "".join(f"[v{i}]" for i in range(k)) + f"xstack=inputs={k}:layout={lay}:fill=black[out]"
        g = os.path.join(OUT, f"{pl}_grid.mp4")
        cmd = ["ffmpeg", "-y", "-loglevel", "error", *ins, "-filter_complex", fl, "-map", "[out]"]
        if results["audio"].get(pl, {}).get("wav"):
            cmd += ["-map", "0:a?", "-c:a", "copy"]
        cmd += ["-c:v", "libx264", "-crf", "20", "-pix_fmt", "yuv420p", g]
        if run(cmd):
            results["grids"][pl] = g
            print("grid", g)


# ---- compact contact sheet: 6 representative frames, each a block of the placement's cameras
def pick_frames(pl, lo, hi, k=6):
    """the bake's check frames spread over the range (k of them), filled up evenly"""
    checks = sorted({c["frame"] for c in props_of.get(pl, {}).get("checks", []) if lo <= c["frame"] <= hi})
    if len(checks) > k:
        checks = [checks[round(i * (len(checks) - 1) / (k - 1))] for i in range(k)]
    even = [lo + (hi - lo) * (2 * i + 1) // (2 * k) for i in range(k)]
    out = list(checks)
    for e in even:
        if len(out) >= k:
            break
        if all(abs(e - c) > (hi - lo) / (3 * k) for c in out):
            out.append(e)
    return sorted(out)[:k], set(checks)


sheet_blocks = []
for pl, items in by_pl.items():
    lo = max(it[3][0] for it in items)
    hi = min(it[3][-1] for it in items)
    sel, checks = pick_frames(pl, lo, hi)
    sheet_blocks.append((pl, items, sel, checks))
if sheet_blocks:
    tiles = []
    for pl, items, sel, checks in sheet_blocks:
        cams = len(items)
        bc = 4 if cams > 6 else 3
        TW, TH = (240, 135) if bc == 4 else (288, 162)          # ~1930 px wide sheet either way
        br = (cams + bc - 1) // bc
        for f in sel:
            blk = Image.new("RGB", (bc * TW, br * TH + 22), (24, 24, 24))
            d = ImageDraw.Draw(blk)
            for i, (cam, _, fs, nums) in enumerate(items):
                j = min(range(len(nums)), key=lambda x: abs(nums[x] - f))
                im = Image.open(fs[j]).convert("RGB").resize((TW, TH), Image.LANCZOS)
                blk.paste(im, ((i % bc) * TW, 22 + (i // bc) * TH))
                d.text(((i % bc) * TW + 4, 22 + (i // bc) * TH + 2), cam, fill=(255, 255, 255), font=PF)
            d.text((4, 3), f"{pl}  f {f}  ({f / FPS:.1f} s)" + ("  check" if f in checks else ""), fill=(255, 220, 120) if f in checks else (220, 220, 220), font=PF)
            tiles.append(blk)
    cols = 2
    w = max(t.width for t in tiles)
    h = max(t.height for t in tiles)
    rows = (len(tiles) + cols - 1) // cols
    sheet = Image.new("RGB", (cols * w + (cols - 1) * 8, rows * h + (rows - 1) * 8), (10, 10, 10))
    for i, t in enumerate(tiles):
        sheet.paste(t, ((i % cols) * (w + 8), (i // cols) * (h + 8)))
    p = os.path.join(OUT, "contact_sheet.jpg")
    sheet.save(p, quality=88)
    results["sheet"] = p
    results["sheet_frames"] = {pl: sel for pl, _, sel, _ in sheet_blocks}
    print("sheet", p, sheet.size)

# ---- stills (path traced): copy-free, just list them
for d in sorted(glob.glob(os.path.join(OUT, "stills", "*"))):
    fs = sorted(glob.glob(os.path.join(d, "*.png")))
    if fs:
        results["stills"][os.path.basename(d)] = [os.path.relpath(f, OUT).replace("\\", "/") for f in fs]
json.dump(results, open(os.path.join(OUT, "media.json"), "w"), indent=1)


# ---- review page
def esc(x):
    return html.escape(str(x))


def rel(p):
    return os.path.relpath(p, OUT).replace("\\", "/")


def checks_table(b):
    rows = []
    for pl, r in b.items():
        if not isinstance(r, dict) or "anim_json" not in r:
            continue
        conv = r.get("conventions", [])
        cmax = max((c["max_cm"] for c in conv), default=None)
        mb = {k: v.get("bounds_err_cm") for k, v in r.get("meshes", {}).items()}
        ep = r.get("endpin", {})
        cl = r.get("clothes", {})
        cams = r.get("camera_rig", {})
        camtxt = "<br>".join(f"{esc(k)}: visible {v.get('target_visible_share', '-')}"
                             + (f", offset {v.get('offset')} ({v.get('offset_deviation_deg')} deg)" if "offset" in v else "")
                             + (f", boom {v['boom_shortened_frames']} f" if v.get("boom_shortened_frames") else "") for k, v in cams.items())
        rows.append(f"<tr><td><b>{esc(pl)}</b><br>{esc(r.get('character'))}</td><td>{esc(os.path.basename(os.path.dirname(r.get('anim_json', ''))))}/"
                    f"{esc(os.path.basename(r.get('anim_json', '')))}<br>{esc(r.get('frames'))}</td>"
                    f"<td class={'ok' if cmax is not None and cmax < 0.01 else 'bad'}>{esc(cmax)} cm ({len(conv)} frames)</td>"
                    f"<td>{esc(mb)}</td><td>bow on string {esc(r.get('bow_on_string_share', '-'))}, {esc(r.get('bow_on_off_changes', '-'))} on/off<br>"
                    f"frames with stops {esc(r.get('stop_frames_share', '-'))}</td>"
                    f"<td>{esc({k: v for k, v in ep.items() if k != 'error'}) if ep else '-'}{'<br><span class=bad>' + esc(ep['error'][-200:]) + '</span>' if ep.get('error') else ''}</td>"
                    f"<td>{'on' if cl and 'actor' in cl else esc(cl.get('skipped') or ('error' if cl.get('error') else 'off'))}</td><td class=small>{camtxt}</td></tr>")
    if not rows:
        return "<p>no build report</p>"
    return ("<table><tr><th>placement</th><th>bake</th><th>bones vs bake</th><th>mesh bounds err</th><th>bow / stops</th><th>endpin</th>"
            "<th>clothes</th><th>cameras</th></tr>" + "".join(rows) + "</table>")


def metrics_block(b):
    out = []
    for pl, r in b.items():
        if not isinstance(r, dict) or "props_json" not in r:
            continue
        m = load(r["props_json"].replace("_props.json", "_metrics.json"))
        if m and m.get("headline"):
            out.append(f"<h3>{esc(pl)}: bake metrics (motion)</h3><pre>{esc(json.dumps(m['headline'], indent=1))[:4000]}</pre>")
    return "".join(out)


job = B.get("job", {})
rnd = os.path.basename(OUT)
parts = [f"""<!doctype html><html><head><meta charset=utf-8><title>Hands lab {esc(rnd)}</title><style>
body{{font:14px system-ui,sans-serif;background:#161616;color:#ddd;margin:20px;max-width:1500px}} a{{color:#8cf}} h1,h2,h3{{font-weight:600}}
video,img{{max-width:100%;border:1px solid #333}} table{{border-collapse:collapse;margin:8px 0}} td,th{{border:1px solid #333;padding:4px 7px;vertical-align:top;text-align:left}}
.ok{{color:#7d7}} .bad{{color:#f77}} .small{{font-size:12px}} pre{{background:#111;padding:8px;overflow:auto;font-size:12px}} .stills img{{width:32%;margin:2px}}
</style></head><body><h1>Hands lab {esc(rnd)}</h1>
<p>score <b>{esc(job.get('score'))}</b>, bake <code>{esc(job.get('bake'))}</code>, quality {esc(job.get('quality'))} {esc(job.get('res'))},
clothes {esc('on' if job.get('clothes', True) else 'off')}, built {esc(time.strftime('%Y-%m-%d %H:%M', time.localtime(os.path.getmtime(os.path.join(OUT, 'build.json')))) if B else '-')}.
<a href="../index.html">all rounds</a></p>"""]
for pl, g in results["grids"].items():
    au = results["audio"].get(pl, {})
    parts.append(f"<h2>{esc(pl)}</h2><video src='{rel(g)}' controls preload=metadata width=1280></video>"
                 f"<p class=small>audio: {esc(au.get('wav') or 'none')} ({esc(au.get('found'))}). Clips: "
                 + " ".join(f"<a href='{rel(os.path.join(OUT, f'{pl}_{cam}.mp4'))}'>{esc(cam)}</a>" for cam, *_ in by_pl[pl]) + "</p>")
if results["sheet"]:
    parts.append(f"<h2>Contact sheet</h2><a href='{rel(results['sheet'])}'><img src='{rel(results['sheet'])}'></a>")
if results["stills"]:
    parts.append("<h2>Path-traced stills</h2><div class=stills>" + "".join(
        f"<a href='{s}'><img src='{s}' title='{esc(k)} {esc(os.path.basename(s))}'></a>" for k, v in results["stills"].items() for s in v) + "</div>")
parts.append("<h2>Checks (build.json)</h2>" + checks_table(B))
if BS:
    parts.append("<h3>Stills build</h3>" + checks_table(BS))
parts.append(metrics_block(B))
parts.append(f"<p class=small>files: <a href='build.json'>build.json</a> <a href='media.json'>media.json</a> &middot; "
             f"rerun: <code>powershell -ExecutionPolicy Bypass -File tools/musician/unreal/handslab.ps1 -Round {esc(rnd)} -Bake {esc(job.get('bake'))}</code></p></body></html>")
open(os.path.join(OUT, "index.html"), "w", encoding="utf-8").write("\n".join(parts))
print("review page", os.path.join(OUT, "index.html"))

# rounds index
rows = []
for d in sorted(glob.glob(os.path.join(ROOT, "*")), key=os.path.getmtime, reverse=True):
    if os.path.isdir(d) and (os.path.exists(os.path.join(d, "index.html")) or os.path.exists(os.path.join(d, "build.json"))):
        b = load(os.path.join(d, "build.json"), {})
        j = b.get("job", {})
        n = os.path.basename(d)
        link = f"{n}/index.html" if os.path.exists(os.path.join(d, "index.html")) else f"{n}/"
        rows.append(f"<tr><td><a href='{link}'>{esc(n)}</a></td><td>{esc(j.get('score', ''))}</td><td>{esc(j.get('bake', ''))}</td>"
                    f"<td>{esc(', '.join(j.get('placements', {})))}</td><td>{esc(time.strftime('%m-%d %H:%M', time.localtime(os.path.getmtime(d))))}</td></tr>")
open(os.path.join(ROOT, "index.html"), "w", encoding="utf-8").write(
    "<!doctype html><meta charset=utf-8><title>Hands lab rounds</title><style>body{font:14px system-ui;background:#161616;color:#ddd;margin:20px}"
    "a{color:#8cf}td,th{border:1px solid #333;padding:4px 8px}table{border-collapse:collapse}</style><h1>Hands lab rounds</h1>"
    "<table><tr><th>round</th><th>score</th><th>bake</th><th>placements</th><th>modified</th></tr>" + "".join(rows) + "</table>")

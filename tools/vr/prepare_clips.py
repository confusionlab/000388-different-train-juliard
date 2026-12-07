"""Trim / clean source footage into the working clips the depth models consume.

  python prepare_clips.py <downloads_dir> <clips_dir>

For each entry of clips.json whose `source` file is found (recursively) in downloads_dir:
  * trims to `trim` [start, end] if given
  * deinterlaces (bwdif) when ffprobe reports an interlaced field order
  * crops letterbox / pillarbox bars (ffmpeg cropdetect), so bars don't become a flat depth plane
  * encodes H.264 CRF 14 (visually lossless), keeps the native frame rate and audio
Output: <clips_dir>/<id>.mp4
"""
import json
import re
import subprocess
import sys
from collections import Counter
from pathlib import Path

HERE = Path(__file__).parent


def probe(path):
    r = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
                        "stream=width,height,field_order,r_frame_rate", "-of", "json", str(path)],
                       capture_output=True, text=True, check=True)
    return json.loads(r.stdout)["streams"][0]


def detect_crop(path, ss, dur):
    cmd = ["ffmpeg", "-hide_banner", "-ss", str(ss), "-t", str(dur), "-i", str(path),
           "-vf", "fps=2,cropdetect=limit=0.09:round=2:reset=0", "-f", "null", "-"]
    r = subprocess.run(cmd, capture_output=True, text=True)
    crops = re.findall(r"crop=(\d+:\d+:\d+:\d+)", r.stderr)
    return Counter(crops).most_common(1)[0][0] if crops else None


def to_sec(t):
    parts = [float(p) for p in str(t).split(":")]
    s = 0.0
    for p in parts:
        s = s * 60 + p
    return s


def main():
    downloads, clips_dir = Path(sys.argv[1]), Path(sys.argv[2])
    clips_dir.mkdir(parents=True, exist_ok=True)
    cfg = json.loads((HERE / "clips.json").read_text())
    for c in cfg["clips"]:
        matches = [p for p in downloads.rglob("*") if p.name == c["source"]]
        if not matches:
            print(f"[{c['id']}] source not found: {c['source']}")
            continue
        src = matches[0]
        info = probe(src)
        ss, dur = 0.0, None
        if c.get("trim"):
            ss, end = to_sec(c["trim"][0]), to_sec(c["trim"][1])
            dur = end - ss
        filters = []
        if info.get("field_order") not in (None, "progressive", "unknown"):
            filters.append("bwdif=mode=send_frame:parity=auto")
        crop = detect_crop(src, ss, dur or 10)
        if crop:
            cw, ch, _, _ = map(int, crop.split(":"))
            if cw < int(info["width"]) - 8 or ch < int(info["height"]) - 8:
                filters.append(f"crop={crop}")
        filters.append("scale=trunc(iw/2)*2:trunc(ih/2)*2,setsar=1")
        out = clips_dir / f"{c['id']}.mp4"
        cmd = ["ffmpeg", "-v", "error", "-y", "-ss", str(ss), "-i", str(src)]
        if dur:
            cmd += ["-t", f"{dur:.3f}"]
        cmd += ["-vf", ",".join(filters), "-c:v", "libx264", "-crf", "14", "-preset", "slow", "-pix_fmt", "yuv420p",
                "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", str(out)]
        subprocess.run(cmd, check=True)
        print(f"[{c['id']}] {src.name} -> {out.name}  field_order={info.get('field_order')}  filters={filters}")


if __name__ == "__main__":
    main()

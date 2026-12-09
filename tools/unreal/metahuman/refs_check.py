"""Consistency check of the cellist reference set against the sheet face (identity anchor).

usage:
  refs_check.py score [--force]                 SFace cosine vs face.png (+ measured head pose) for every image -> index.json scores
  refs_check.py set NAME accept|reject "note"   record the visual-inspection verdict in index.json
  refs_check.py sheet                           contact_sheet.jpg (labelled thumbnails, green = accepted, red = rejected, grey = pending)
  refs_check.py report                          print a table

Automatic flags (scores.flags): 'drift' = SFace cos < DRIFT_THR for |yaw| <= 45 views; 'yaw_sign' = measured yaw has the wrong sign;
'yaw_off' = measured |yaw| differs > 20 deg from the requested one (MediaPipe yaw saturates beyond ~60 deg, profiles are not checked).
The final accept/reject is set by visual inspection (`set`).
"""
import json, os, sys
from pathlib import Path

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).parent))
import likeness as L  # noqa: E402

REFS = Path(r"T:\unreal\metahuman\refs")
INDEX = REFS / "index.json"
ANCHOR = Path(r"T:\dt-work\chars\cellist\face.png")
DRIFT_THR = 0.55   # cellist same-person pairs score ~0.75-0.9, other performers ~0.1-0.35 (see calibration.json)


def load_ix():
    return json.loads(INDEX.read_text(encoding="utf-8"))


def save_ix(ix):
    tmp = INDEX.with_suffix(f".{os.getpid()}.tmp")
    tmp.write_text(json.dumps(ix, indent=1), encoding="utf-8")
    tmp.replace(INDEX)


def score(force=False):
    ix = load_ix()
    A = L.analyse(ANCHOR, need_seg=False)
    for name, e in sorted(ix["images"].items()):
        f = REFS / e["file"]
        if not f.exists() or (e.get("scores") and not force and e["scores"].get("file_mtime") == f.stat().st_mtime):
            continue
        B = L.analyse(f, need_seg=False)
        s = dict(file_mtime=f.stat().st_mtime, sface_cos_vs_face=L.sface_cos(A["feat"], B["feat"]),
                 face_detected_yunet=B["feat"] is not None, mesh_detected=B["lm"] is not None)
        if B["lm"] is not None:
            s["measured_yaw"] = round(B["lm"].get("yaw", 0), 1)
            s["measured_pitch"] = round(B["lm"].get("pitch", 0), 1)
            if e["kind"] in ("head", "head_hat", "face_flat"):
                Pm = L.sim_procrustes(B["lm"]["pts"], A["lm"]["pts"])
                s["lm_rms_vs_face"] = round(L.lm_errors(B["lm"]["pts"], A["lm"]["pts"], Pm)["rms"], 2)
        flags = []
        y = e.get("yaw")
        if e["kind"] in ("head", "head_hat", "face_flat") and y is not None:
            if abs(y) <= 45 and (s["sface_cos_vs_face"] is None or s["sface_cos_vs_face"] < DRIFT_THR):
                flags.append("drift")
            if "measured_yaw" in s and abs(y) <= 60:
                if y and np.sign(s["measured_yaw"]) != np.sign(y) and abs(s["measured_yaw"]) > 5:
                    flags.append("yaw_sign")
                if abs(abs(s["measured_yaw"]) - abs(y)) > 20:
                    flags.append("yaw_off")
        s["flags"] = flags
        e["scores"] = s
        print(f"{name:18s} cos {L._fmt(s['sface_cos_vs_face'], 3)}  yaw {s.get('measured_yaw')}  pitch {s.get('measured_pitch')}  "
              f"lmRMS {s.get('lm_rms_vs_face')}  {flags}")
    save_ix(ix)


def set_verdict(name, verdict, note):
    ix = load_ix()
    e = ix["images"][name]
    e["accepted"] = verdict == "accept"
    e["note"] = note
    save_ix(ix)
    print(name, verdict, note)


def sheet():
    ix = load_ix()
    from PIL import Image, ImageDraw, ImageFont
    kinds = ["head", "head_hat", "hat", "face_flat", "closeup"]
    tiles = []  # (label, path, accepted, info)
    for n in sorted(ix["images"], key=lambda n: (kinds.index(ix["images"][n]["kind"]), n)):
        e = ix["images"][n]
        sc = e.get("scores", {})
        tiles.append((n, REFS / e["file"], e.get("accepted"), f"cos {L._fmt(sc.get('sface_cos_vs_face'), 2)} yaw~"
                      f"{sc.get('measured_yaw', '-')} {e['resolution']} {','.join(sc.get('flags', []))}"))
    for n in sorted(ix["images"]):  # superseded / rejected versions at the end
        for h in ix["images"][n].get("history", []):
            tiles.append((Path(h["file"]).stem, REFS / h["file"], False, h.get("note", "") or "superseded"))
    T, cols = 300, 8
    rows = (len(tiles) + cols - 1) // cols
    out = Image.new("RGB", (cols * T, rows * (T + 44)), (255, 255, 255))
    d = ImageDraw.Draw(out)
    try:
        font = ImageFont.truetype("arial.ttf", 13)
    except Exception:
        font = ImageFont.load_default()
    for i, (n, f, acc, info) in enumerate(tiles):
        x, y = (i % cols) * T, (i // cols) * (T + 44)
        if f.exists():
            im = Image.open(f).convert("RGB")
            im.thumbnail((T - 8, T - 8))
            out.paste(im, (x + (T - im.width) // 2, y + 4 + (T - 8 - im.height) // 2))
        col = (0, 150, 0) if acc is True else (200, 0, 0) if acc is False else (130, 130, 130)
        d.rectangle([x + 1, y + 1, x + T - 2, y + T + 40], outline=col, width=4)
        if acc is False:
            d.line([x + 4, y + 4, x + T - 4, y + T - 4], fill=col, width=3)
        tag = "ACCEPTED" if acc is True else "REJECTED" if acc is False else "pending"
        d.text((x + 8, y + T), f"{n}  {tag}", fill=col, font=font)
        d.text((x + 8, y + T + 18), info[:44], fill=(60, 60, 60), font=font)
    out.save(REFS / "contact_sheet.jpg", quality=88)
    print("->", REFS / "contact_sheet.jpg")


def report():
    ix = load_ix()
    for n, e in sorted(ix["images"].items()):
        sc = e.get("scores", {})
        print(f"{n:18s} {str(e.get('accepted')):5s} cos {L._fmt(sc.get('sface_cos_vs_face'), 3)} yaw {sc.get('measured_yaw')} "
              f"{sc.get('flags')} {e.get('note', '')}")


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "report"
    if cmd == "score":
        score("--force" in sys.argv)
    elif cmd == "set":
        set_verdict(sys.argv[2], sys.argv[3], sys.argv[4] if len(sys.argv) > 4 else "")
    elif cmd == "sheet":
        sheet()
    else:
        report()

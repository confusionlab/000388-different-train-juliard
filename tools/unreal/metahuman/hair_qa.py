"""QA of the groom + hat renders against the references: comparison sheet and silhouette IoU per angle.

  python hair_qa.py [--qa T:/unreal/metahuman/hair/qa]
Needs qa/render_<view>.png and qa/render_<view>_hat.png (bl_hair_render.py --both). Writes qa/compare_sheet.jpg (reference | render |
render with hat per angle, then the hat references and the close-ups), qa/iou.json.
IoU = hair+face mask (likeness.py's head mask: MediaPipe multiclass segmentation AND background key) of the render against the
reference. Alignment: similarity from the two eyes where both images have face landmarks (yaw <= 60), otherwise from the masks'
bounding boxes (profile / back views; this flatters the number a little, the mode is reported).
"""
import json, os, sys
from pathlib import Path
import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import likeness as LK

W = "T:/unreal/metahuman"
qa = sys.argv[sys.argv.index("--qa") + 1] if "--qa" in sys.argv else f"{W}/hair/qa"
REFS = f"{W}/refs"; SHEET = "T:/dt-work/chars/cellist"
ANGLES = ["y000", "y030", "y-30", "y060", "y090", "y-90", "y135", "y180", "p20"]
def ref_of(v):
    return f"{REFS}/head_y000_p20.png" if v == "p20" else f"{REFS}/head_{v}.png"


def bbox(m):
    ys, xs = np.nonzero(m)
    return xs.min(), ys.min(), xs.max(), ys.max()


def masks_iou(ren_path, ref_path, accessories=False, cache={}):
    def an(p):
        if (p, accessories) not in cache:
            cache[p, accessories] = LK.analyse(p, accessories)
        return cache[p, accessories]
    ren, ref = an(ren_path), an(ref_path)
    h, w = ref["img"].shape[:2]
    mode = "bbox"
    M = None
    if ren["lm"] is not None and ref["lm"] is not None and all(abs(a["lm"].get("yaw", 0)) < 50 for a in (ren, ref)):
        M = LK.sim_from_eyes(ren["lm"]["pts"], ref["lm"]["pts"]); mode = "eyes"
    if M is None:
        if ren["head"].sum() < 500 or ref["head"].sum() < 500:
            return None, "no mask", None
        a, b = bbox(ren["head"]), bbox(ref["head"])
        s = ((b[2] - b[0]) / (a[2] - a[0]) + (b[3] - b[1]) / (a[3] - a[1])) / 2
        tx = (b[0] + b[2]) / 2 - s * (a[0] + a[2]) / 2; ty = b[1] - s * a[1]
        M = np.array([[s, 0, tx], [0, s, ty]], np.float32)
    warped = cv2.warpAffine(ren["head"].astype(np.uint8), M[:2].astype(np.float32), (w, h), flags=cv2.INTER_NEAREST).astype(bool)
    rm = ref["head"]
    if mode == "eyes":
        cut = LK.chin_cut(ref["img"].shape, ref["lm"]["pts"])
        warped, rm = warped & cut, rm & cut
    ov = np.zeros((h, w, 3), np.uint8); ov[..., 1] = (rm & warped) * 200; ov[..., 2] = (warped & ~rm) * 255; ov[..., 0] = (rm & ~warped) * 255
    return float(LK.iou(rm, warped)), mode, ov


def fit(im, pw, ph, bg=(200, 200, 200)):
    if isinstance(im, np.ndarray):
        im = Image.fromarray(im[..., ::-1])
    im = im.convert("RGB"); r = min(pw / im.width, ph / im.height)
    im = im.resize((max(1, int(im.width * r)), max(1, int(im.height * r))), Image.LANCZOS)
    c = Image.new("RGB", (pw, ph), bg); c.paste(im, ((pw - im.width) // 2, (ph - im.height) // 2)); return c


def sheet_head(view, out):
    """Head crop of a sheet view (full-body) with the same proportions as the turnaround frames."""
    im = Image.open(f"{SHEET}/view_{view}.png").convert("RGB"); w, h = im.size
    a = np.asarray(im).astype(int)
    bgc = np.median(a[:20].reshape(-1, 3), 0)
    fg = (np.abs(a - bgc).max(2) > 30)
    rows = np.nonzero(fg.any(1))[0]; top = rows.min()
    band = fg[top:top + int(0.14 * h)]
    xs = np.nonzero(band.any(0))[0]; cx = (xs.min() + xs.max()) // 2
    ch = int(0.235 * h); cw = int(ch * 0.75)
    y0 = max(0, top - int(0.03 * h)); x0 = max(0, min(w - cw, cx - cw // 2))
    im.crop((x0, y0, x0 + cw, y0 + ch)).save(out)
    return out


PW, PH, CAP = 400, 533, 30
font = ImageFont.truetype("arial.ttf", 16); big = ImageFont.truetype("arialbd.ttf", 20)
rows, res = [], {}
for v in ANGLES:
    ref = ref_of(v)
    r0, r1 = f"{qa}/render_{v}.png", f"{qa}/render_{v}_hat.png"
    if not os.path.exists(r0):
        continue
    i, mode, ov = masks_iou(r0, ref)
    res[v] = {"iou": None if i is None else round(i, 3), "align": mode}
    cells = [(ref, f"reference head_{v}" if v != "p20" else "reference head_y000_p20"), (r0, f"render {v}   IoU {i:.3f} ({mode})" if i is not None else f"render {v} (no mask)")]
    if ov is not None:
        cells.append((ov, "overlap: green both, red render only, blue ref only"))
    if os.path.exists(r1):
        cells.append((r1, f"render {v} + hat"))
    rows.append(cells)
# hat references
tmpd = f"{qa}/_sheetcrops"; os.makedirs(tmpd, exist_ok=True)
hat_pairs = [(f"{REFS}/head_hat_y000.png", "y000", "reference head_hat_y000")]
for sv, v in (("front", "y000"), ("left", "y-90"), ("back", "y180"), ("right", "y090")):
    hat_pairs.append((sheet_head(sv, f"{tmpd}/sheet_{sv}.png"), v, f"identity sheet: {sv}"))
for ref, v, label in hat_pairs:
    r1 = f"{qa}/render_{v}_hat.png"
    if not os.path.exists(r1):
        continue
    i, mode, ov = masks_iou(r1, ref, accessories=True)
    key = "hat_" + Path(ref).stem
    res[key] = {"iou": None if i is None else round(i, 3), "align": mode, "render": f"render_{v}_hat.png"}
    cells = [(ref, label), (r1, f"render {v} + hat   IoU {i:.3f} ({mode})" if i is not None else f"render {v} + hat")]
    if ov is not None:
        cells.append((ov, "overlap (hair + face + hat)"))
    rows.append(cells)
# close-ups (visual only)
def crop_half(p, left):
    im = Image.open(p).convert("RGB"); w, h = im.size
    return np.asarray(im.crop((0, 0, w // 2, h) if left else (w // 2, 0, w, h)))[..., ::-1]
cu = [[(f"{REFS}/hair_part.png", "reference hair_part"), (f"{qa}/render_part.png", "render part")],
      [(crop_half(f"{REFS}/hair_bun.png", True), "reference hair_bun (back)"), (f"{qa}/render_bunback.png", "render bun back"),
       (crop_half(f"{REFS}/hair_bun.png", False), "reference hair_bun (side)"), (f"{qa}/render_bunside.png", "render bun side")],
      [(f"{REFS}/hat_top.png", "reference hat_top"), (f"{qa}/render_hattop_hat.png", "render hat top"),
       (f"{REFS}/hat_side.png", "reference hat_side"), (f"{qa}/render_hatside_hat.png", "render hat side")]]
for cells in cu:
    cells = [c for c in cells if isinstance(c[0], np.ndarray) or os.path.exists(c[0])]
    if len(cells) > 1:
        rows.append(cells)
ncol = max(len(r) for r in rows)
sheet = Image.new("RGB", (PW * ncol + 10 * (ncol + 1), 46 + len(rows) * (PH + CAP + 10)), (245, 245, 245))
d = ImageDraw.Draw(sheet)
d.text((10, 10), "Cellist groom + hat: reference | Cycles render (B head, QA albedo)", font=big, fill=(0, 0, 0))
for j, cells in enumerate(rows):
    y = 46 + j * (PH + CAP + 10)
    for k, (im, label) in enumerate(cells):
        x = 10 + k * (PW + 10)
        sheet.paste(fit(Image.open(im) if isinstance(im, str) else im, PW, PH), (x, y))
        d.text((x + 4, y + PH + 5), label, font=font, fill=(0, 0, 0))
sheet.save(f"{qa}/compare_sheet.jpg", quality=90)
json.dump(res, open(f"{qa}/iou.json", "w"), indent=1)
print(f"{qa}/compare_sheet.jpg", sheet.size)
print(json.dumps(res))

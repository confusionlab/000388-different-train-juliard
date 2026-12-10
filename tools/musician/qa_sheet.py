"""Contact sheet of bl_qa.py renders: python qa_sheet.py <qa_dir> <frame,...> [views] -> <qa_dir>/sheet_<frame>.jpg (2 x 3 grid, half size)."""
import os, sys
from PIL import Image, ImageDraw
d = sys.argv[1]
views = sys.argv[3].split(",") if len(sys.argv) > 3 else ["lh_front", "lh_side", "lh_top", "lh_under", "wide"]
for f in [int(x) for x in sys.argv[2].split(",")]:
    ims = [(v, Image.open(os.path.join(d, f"qa_{f:04d}_{v}.png")).convert("RGB")) for v in views if os.path.exists(os.path.join(d, f"qa_{f:04d}_{v}.png"))]
    W, H = ims[0][1].size; w, h = W * 6 // 10, H * 6 // 10
    cols = 3; rows = (len(ims) + cols - 1) // cols
    sh = Image.new("RGB", (cols * w, rows * h), "white")
    for k, (v, im) in enumerate(ims):
        sh.paste(im.resize((w, h)), ((k % cols) * w, (k // cols) * h))
        ImageDraw.Draw(sh).text(((k % cols) * w + 8, (k // cols) * h + 6), f"{f} {v}", fill=(255, 255, 0))
    sh.save(os.path.join(d, f"sheet_{f:04d}.jpg"), quality=85)
    print(os.path.join(d, f"sheet_{f:04d}.jpg"))

"""Cellist MetaHuman reference set generator (Nano Banana 3 edit via fal.ai).

usage:
  refs_gen.py [--only a,b,c] [--jobs 3] [--dry]        generate missing images (resumable: existing files are skipped)
  refs_gen.py --redo name [--extra "prompt add-on"]    move refs/<name>.png to refs/_rejected/<name>.vN.png and regenerate
  refs_gen.py --list                                   list jobs + budget status

Conventions (also written to refs/index.json):
  yaw  > 0 : the subject's head turned to HER left -> nose points to the RIGHT edge of the image, we see her RIGHT cheek / right ear.
  yaw  < 0 : turned to her right -> nose points to image left, we see her LEFT cheek / left ear.  (+-90 = profiles, 180 = back)
  pitch > 0: camera ABOVE eye level looking down; pitch < 0: camera below looking up.
  Sheet views: view_right.png shows her right side (nose to image right) = +90 ; view_left.png = -90.

The fal key is read from T:\\dt-work\\secrets\\fal_key.txt into the environment only (never printed).
Every successful call -> one JSON line in T:\\dt-work\\chars\\scripts\\spend_log.jsonl (agent="refs_gen", est_usd).
Hard budget: BUDGET_USD over all refs_gen lines in that log.
"""
import argparse, json, os, shutil, sys, threading, time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np
from PIL import Image

CHAR = Path(r"T:\dt-work\chars\cellist")
REFS = Path(r"T:\unreal\metahuman\refs")
INP = REFS / "_inputs"
REJ = REFS / "_rejected"
SPEND = Path(r"T:\dt-work\chars\scripts\spend_log.jsonl")
INDEX = REFS / "index.json"
EP = "google/nano-banana-3/edit"
BUDGET_USD = 5.00

# ---- price estimate (fal bills this endpoint by tokens; no per-image price is published) ----
# fal model page (12-2026): text/thinking tokens $1.764 in / $8.823 out per 1M; image tokens $1.764 in / $35.294 out per 1M.
# fal pricing API returns only "unit_price 1 USD per unit" (units = token cost), usage API not permitted with this key.
# Assumed tokens (conservative, Gemini 3.x image token table): output image 1K 1120, 2K 1680, 4K 2520;
# thinking_level=high ~2500 output text tokens; each input image ~1100 tokens + ~400 prompt tokens.
IMG_OUT_TOK = {"1K": 1120, "2K": 1680, "4K": 2520}
PRICE_BASIS = ("token estimate: out_img_tok(1K1120/2K1680/4K2520)*$35.294/M + 2500 thinking tok*$8.823/M "
               "+ (1100*n_inputs+400) in tok*$1.764/M; rates from fal.ai/models/google/nano-banana-3/edit (Dec 2026)")


def est_usd(res, n_inputs):
    return round(IMG_OUT_TOK[res] * 35.294e-6 + 2500 * 8.823e-6 + (1100 * n_inputs + 400) * 1.764e-6, 4)


def spent():
    tot, n = 0.0, 0
    if SPEND.exists():
        for line in SPEND.read_text(encoding="utf-8").splitlines():
            try:
                d = json.loads(line)
            except Exception:
                continue
            if d.get("agent") == "refs_gen":
                tot += float(d.get("est_usd", 0)); n += 1
    return tot, n


# ---------------------------------------------------------------- input crops
def _head_crop(src, out, top_frac=0.22, pad=0.18):
    im = Image.open(src).convert("RGB")
    a = np.asarray(im).astype(np.int16)
    h, w = a.shape[:2]
    band = a[: int(h * top_frac)]
    bg = np.median(np.concatenate([band[:, :20].reshape(-1, 3), band[:, -20:].reshape(-1, 3)]), axis=0)
    m = np.abs(band - bg).max(axis=2) > 28
    ys, xs = np.nonzero(m)
    x0, x1, y0, y1 = xs.min(), xs.max(), ys.min(), band.shape[0]
    cx, side = (x0 + x1) / 2, max(x1 - x0, y1 - y0) * (1 + pad)
    box = (int(max(0, cx - side / 2)), int(max(0, y0 - side * 0.08)), int(min(w, cx + side / 2)), int(min(h, y0 - side * 0.08 + side)))
    im.crop(box).save(out)


def prep_inputs():
    INP.mkdir(parents=True, exist_ok=True)
    f = INP / "face_head.png"
    if not f.exists():
        Image.open(CHAR / "face.png").convert("RGB").crop((0, 120, 1237, 1480)).save(f)
    for v in ("front", "left", "right", "back"):
        o = INP / f"head_{v}.png"
        if not o.exists():
            _head_crop(CHAR / f"view_{v}.png", o)
    return {
        "face": CHAR / "face.png", "face_head": INP / "face_head.png",
        "front": INP / "head_front.png", "left": INP / "head_left.png", "right": INP / "head_right.png", "back": INP / "head_back.png",
        "body_front": CHAR / "view_front.png", "body_left": CHAR / "view_left.png", "body_right": CHAR / "view_right.png",
        "body_back": CHAR / "view_back.png",
    }


# ---------------------------------------------------------------- prompts
IDENT = ("The reference images show one real young East Asian woman from a studio character sheet. Photograph exactly the same "
         "person again in the same studio session. Preserve her identity precisely: same face shape and proportions, same eye "
         "shape and eyelids, same eyebrows, same nose, same lips, same jawline and chin, same skin tone, the same small moles and "
         "freckles in the same places, same light natural makeup (soft rosy-pink eyelids toward the outer corners, natural glossy "
         "pink lips). Do not beautify, slim, retouch, age or de-age her; natural skin with fine pores and slight unevenness. ")
HAIR_NOHAT = ("Her black hair has a centre part and is combed back sleek and smooth into a neat low bun at the nape of the neck, "
              "with a few fine flyaway strands at the temples and in front of the ears. She is NOT wearing a hat: no hat, no rose, "
              "no headpiece, no hair accessory; the top of her head and the sleek hair are fully visible. ")
HAIR_HAT = ("Her black hair has a centre part and is combed back sleek into a low bun at the nape, a few fine flyaways at the "
            "temples. She wears the same small black pillbox hat with a black fabric rose on top, placed exactly as in the "
            "reference. ")
CLOTH = "She wears the same black blouse with a pointed collar. "
EXPR = "Neutral relaxed expression, mouth closed, eyes open. "
LIGHT = ("Even soft frontal studio light from large softboxes, no hard shadows, plain seamless light grey background. "
         "Photorealistic high-end photograph, true-to-life colour, sharp focus. Single photograph, no text, no labels, no borders. ")
PORTRAIT = "85 mm lens head-and-shoulders portrait, her head fills about 60% of the frame height. "


def yaw_text(y):
    if y == 0:
        return "Frontal view: her head and shoulders face the camera straight on, she looks straight into the lens. "
    s = "left" if y > 0 else "right"
    edge = "right" if y > 0 else "left"
    a = abs(y)
    if a == 60:  # v2: v1 came out at ~35-40 deg
        near = "right" if y > 0 else "left"
        return (f"Strong turn, much closer to profile than to three-quarter: her head and upper body are rotated 60 degrees to "
                f"her {s}, her nose points toward the {edge} edge of the image. Because of this strong turn the far eye is partly "
                "hidden behind the bridge of her nose, the tip of her nose sticks out beyond the outline of her far cheek, the far "
                f"side of her face is only a thin sliver, and her {near} ear is fully visible near the middle of the head outline. "
                "Her eyes look in the direction her head points, not at the camera. ")
    if a <= 60:
        return (f"Her head and upper body are rotated together {a} degrees to her {s} (like a turntable), so her nose points toward "
                f"the {edge} side of the image and we see more of the {'right' if y > 0 else 'left'} side of her face; "
                f"{'three-quarter' if a < 50 else 'strong three-quarter'} view. Her eyes look in the direction her head points, "
                "not at the camera. ")
    if a == 90:
        side = "right" if y > 0 else "left"
        return (f"Exact side profile: she is rotated 90 degrees to her {s}, her nose points to the {edge} edge of the image, we see "
                f"only the {side} side of her face and her {side} ear; the far eye is hidden. She looks straight ahead in the "
                "direction she faces. ")
    if a == 135:
        side = "right" if y > 0 else "left"
        return (f"Rear three-quarter view: she is rotated 135 degrees to her {s}, facing away from the camera toward the "
                f"{edge}-back; we see the back of her head with the low bun, her {side} ear, and only the edge of her {side} "
                "cheek and eyelashes; the face itself is mostly hidden. ")
    if a == 180:
        return ("View from directly behind: she faces away from the camera; we see the back of her head, the sleek hair combed "
                "toward the nape and the low bun centred, both ears just visible at the sides, the back of the collar. ")
    raise ValueError(y)


def pitch_text(p):
    if p == 0:
        return "Camera at her eye level. "
    # v2 wording: v1 ("camera N degrees above") was ignored for frontal views (the model copied the reference camera)
    if p > 0:
        return (f"HIGH-ANGLE shot - do not copy the camera angle of the reference photo: the camera is placed above her, {p} degrees "
                "above her eye line, pointing down at her face. Because of this high viewpoint the top of her head and the "
                "centre-part line running back toward the crown are clearly visible, her forehead looks larger, her eyes sit lower "
                "inside the head outline, the tip of her nose overlaps toward her upper lip, her chin looks smaller and hides most of "
                "her neck, and the collar and shoulders are seen from above. She keeps her head upright and looks straight ahead at "
                "the horizon (below the lens), not up at the camera. ")
    return (f"LOW-ANGLE shot - do not copy the camera angle of the reference photo: the camera is placed below her, {abs(p)} "
            "degrees below her eye line, pointing up at her face. Because of this low viewpoint the underside of her chin and jaw "
            "and the front of her neck are visible, the nostrils are clearly visible, her eyes sit higher inside the head outline, "
            "her forehead looks shorter, the top of her head is hidden, and her ears appear lower relative to her eyes. She keeps "
            "her head upright and looks straight ahead at the horizon (above the lens), not down at the camera. ")


def head_inputs(y):
    a = abs(y)
    side = "right" if y > 0 else "left"
    if a == 0:
        return ["face_head"]
    if a <= 30:
        return ["face_head", side]
    if a <= 90:
        return ["face_head", side]
    return [side, "back"] if a < 180 else ["back", "face_head"]


def build_jobs():
    J = []
    for y, p in [(0, 0), (30, 0), (-30, 0), (60, 0), (-60, 0), (90, 0), (-90, 0), (135, 0), (-135, 0), (180, 0),
                 (0, 20), (0, -20), (30, 15), (-30, 15)]:
        name = (f"head_y{y:03d}" if y >= 0 else f"head_y-{abs(y)}") + (f"_p{p}" if p else "")
        prompt = IDENT + HAIR_NOHAT + CLOTH + EXPR + yaw_text(y) + pitch_text(p) + PORTRAIT + LIGHT
        if abs(y) >= 135:
            prompt = prompt.replace(EXPR, "")
        J.append(dict(name=name, kind="head", yaw=y, pitch=p, res="2K", aspect="3:4", inputs=head_inputs(y), prompt=prompt))
    J.append(dict(name="head_hat_y000", kind="head_hat", yaw=0, pitch=0, res="2K", aspect="3:4", inputs=["face_head"],
                  prompt=IDENT + HAIR_HAT + CLOTH + EXPR + yaw_text(0) + pitch_text(0) + PORTRAIT + LIGHT))
    HAT = ("Product-style close-up photograph of the small black pillbox hat with the black fabric rose on top, exactly the hat she "
           "wears in the references (same felt/wool texture, same height and diameter proportions, same rose with layered petals "
           "and leaves, same position of the rose on the hat). ")
    J.append(dict(name="hat_top", kind="hat", yaw=None, pitch=45, res="2K", aspect="4:3", inputs=["face_head", "back", "right"],
                  prompt=HAT + "The hat is worn by the same woman (sleek black hair, centre part visible around it); camera above "
                  "and in front at about 45 degrees, three-quarter top view, the hat and rose fill most of the frame, her forehead and "
                  "hair visible at the bottom edge. " + LIGHT))
    J.append(dict(name="hat_side", kind="hat", yaw=90, pitch=0, res="2K", aspect="4:3", inputs=["right", "face_head"],
                  prompt=HAT + "Pure side view at eye level of the hat as worn on her head (we see the right side of her head, sleek "
                  "hair), showing the hat's height, the slight tilt and how it sits on the head, the rose silhouette on top; the hat "
                  "fills most of the frame. " + LIGHT))
    MAC = "Macro close-up photograph, 100 mm macro lens, even soft studio light, extremely detailed, true-to-life colour. Single photograph, no text. "
    J += [
        dict(name="skin_cheek", kind="closeup", yaw=None, pitch=None, res="4K", aspect="1:1", inputs=["face_head"],
             prompt=IDENT + "Extreme macro close-up of her left cheek and the side of her nose (the cheek on the right side of the "
             "image in the frontal reference), showing real skin texture: individual pores, fine vellus hair, subtle redness, the "
             "small dark mole below the outer corner of her left eye. No makeup foundation look, no smoothing. " + MAC),
        dict(name="eye_closeup", kind="closeup", yaw=0, pitch=0, res="4K", aspect="16:9", inputs=["face_head"],
             prompt=IDENT + "Close-up of both of her eyes and eyebrows, frontal, eyes open looking into the lens: exact eye shape, "
             "eyelid folds, dark brown iris colour and texture, catchlights, upper and lower lashes, eyebrow hair direction and "
             "shape, the rosy eyelid makeup. Frame from just above the eyebrows to the middle of the nose. " + MAC),
        dict(name="lips_closeup", kind="closeup", yaw=0, pitch=0, res="4K", aspect="16:9", inputs=["face_head"],
             prompt=IDENT + "Close-up of her mouth, frontal, lips closed and relaxed: exact lip shape and fullness, cupid's bow, "
             "natural glossy pink lip colour, fine lip lines, philtrum and the skin around the mouth. Frame from below the nose "
             "to the chin. " + MAC),
        dict(name="hair_part", kind="closeup", yaw=0, pitch=35, res="4K", aspect="1:1", inputs=["face_head", "front"],
             prompt=IDENT + HAIR_NOHAT + "Close-up of her hairline and centre part seen from the front and above (camera about 35 "
             "degrees above, looking down at the top of her head), showing the hairline shape, the straight centre part, how the "
             "hair is combed back sleek, individual strands, scalp visible along the part, flyaways at the temples. Her forehead "
             "and eyebrows at the bottom of the frame. " + MAC),
        dict(name="hair_bun", kind="closeup", yaw=180, pitch=0, res="4K", aspect="16:9", inputs=["back", "right"],
             prompt=HAIR_NOHAT + "Two photographs of the same woman's low bun placed side by side in one image with a thin gap: "
             "left half = close-up of the low bun from directly behind; right half = close-up of the same bun from her right side "
             "(profile). Show how the sleek hair is gathered toward the nape, the twist of the bun, its size relative to the head, "
             "strand detail and the nape hairline. No hat. Even soft studio light, plain light grey background, photorealistic, "
             "extremely detailed. No text."),
        dict(name="sleeve_fabric", kind="closeup", yaw=None, pitch=None, res="4K", aspect="4:3", inputs=["face", "body_front"],
             prompt="Close-up photograph of the sleeve of the same black blouse as in the reference: the sheer black tulle long "
             "sleeve with small black flocked polka dots over her forearm (her skin visible through the sheer tulle), showing the "
             "exact dot size and spacing, the fine mesh, the gathered fullness, and the opaque black buttoned cuff at the wrist. "
             "Same light skin tone. " + MAC),
        dict(name="collar_buttons", kind="closeup", yaw=0, pitch=0, res="4K", aspect="3:4", inputs=["face", "body_front"],
             prompt="Close-up photograph of the front of the same black blouse as in the reference, worn by the same woman (frame "
             "from her chin down to the middle of the chest, face cropped out above the chin): the pointed collar, the concealed "
             "button placket, the small black buttons, stitching and fabric texture, the subtle woven pattern of the black fabric. "
             + MAC),
        dict(name="hands", kind="closeup", yaw=None, pitch=None, res="4K", aspect="16:9", inputs=["face", "body_front"],
             prompt="Photograph of the same young East Asian woman's hands (same skin tone as in the references), with the cuffs "
             "of the sheer black dotted tulle sleeves at the wrists: left half of the image both hands relaxed palm-down, right half "
             "both hands palm-up, fingers relaxed and slightly apart, natural short unpainted nails, no rings, no jewellery. Even "
             "soft studio light, plain light grey background, photorealistic, sharp, true-to-life skin detail. No text."),
        dict(name="shoes_tights", kind="closeup", yaw=None, pitch=None, res="4K", aspect="16:9", inputs=["body_front", "body_right"],
             prompt="Photograph of the same woman's lower legs and feet as in the references, from just below the knee (hem of "
             "the black pencil skirt visible at the top) to the floor: sheer dark black tights (skin tone slightly visible through "
             "them) and the same black low-heeled closed pumps with rounded toe. Left half of the image: side view; right half: "
             "front view. Standing naturally, feet together. Even soft studio light, plain light grey seamless background and floor, "
             "photorealistic, detailed. No text."),
    ]
    FLAT = ("Photograph her as a texture-capture reference: perfectly even, shadowless, cross-polarised ring/dome light from all "
            "around, NO specular highlights, no shine on the skin, no shadows under the nose, chin or eyebrows, flat uniform "
            "illumination, neutral white balance. Hair pulled back tightly (low bun, no flyaways in front of the face), no hat, "
            "no jewellery, ears visible, eyes open looking where the head points, mouth closed, neutral expression. Very long "
            "telephoto lens look (almost orthographic, minimal perspective), face and neck fill most of the frame, plain light "
            "grey background, extremely sharp, high resolution skin detail. Single photograph, no text. ")
    for y in (0, 90, -90, 45, -45):
        name = "face_flat_y000" if y == 0 else (f"face_flat_y{y:03d}" if y > 0 else f"face_flat_y-{abs(y)}")
        J.append(dict(name=name, kind="face_flat", yaw=y, pitch=0, res="4K", aspect="3:4",
                      inputs=["face_head"] + ([] if y == 0 else ["right" if y > 0 else "left"]),
                      prompt=IDENT + yaw_text(y).replace("Her head and upper body are rotated together", "Her head is turned")
                      + FLAT))
    return J


# ---------------------------------------------------------------- index
_lock = threading.Lock()


def load_index():
    if INDEX.exists():
        return json.loads(INDEX.read_text(encoding="utf-8"))
    return {"conventions": {}, "images": {}}


def save_index(ix):
    ix["conventions"] = {
        "yaw": "degrees; +yaw = subject's head turned to HER left = nose points to the RIGHT edge of the image = we see her RIGHT "
               "cheek/ear. -yaw = turned to her right, we see her left cheek. +-90 profiles, 180 back. view_right.png of the sheet = +90.",
        "pitch": "degrees; +pitch = camera ABOVE eye level looking down; -pitch = camera below looking up. Head kept level.",
        "identity_anchor": str(CHAR / "face.png"),
        "endpoint": EP,
    }
    tmp = INDEX.with_suffix(f".{os.getpid()}.tmp")
    tmp.write_text(json.dumps(ix, indent=1), encoding="utf-8")
    os.replace(tmp, INDEX)


# ---------------------------------------------------------------- generation
def gen_one(job, paths, extra=""):
    import fal_client, httpx
    out = REFS / f"{job['name']}.png"
    prompt = job["prompt"] + (" " + extra if extra else "")
    args = dict(prompt=prompt, aspect_ratio=job["aspect"], resolution=job["res"], output_format="png", num_images=1,
                thinking_level="high")
    args["image_urls"] = [fal_client.upload_file(str(paths[k])) for k in job["inputs"]]
    t0 = time.time()
    res = fal_client.subscribe(EP, arguments=args)
    url = res["images"][0]["url"]
    data = httpx.get(url, timeout=600, follow_redirects=True).content
    tmp = out.with_suffix(".part")
    tmp.write_bytes(data)
    os.replace(tmp, out)
    secs = round(time.time() - t0)
    usd = est_usd(job["res"], len(job["inputs"]))
    with _lock:
        SPEND.parent.mkdir(parents=True, exist_ok=True)
        with open(SPEND, "a", encoding="utf-8") as f:
            f.write(json.dumps(dict(t=time.strftime("%Y-%m-%d %H:%M:%S"), agent="refs_gen", endpoint=EP, out=str(out),
                                    res=job["res"], secs=secs, est_usd=usd, price_basis=PRICE_BASIS)) + "\n")
        ix = load_index()
        old = ix["images"].get(job["name"], {})
        ix["images"][job["name"]] = dict(
            file=out.name, kind=job["kind"], yaw=job["yaw"], pitch=job["pitch"], prompt=prompt,
            inputs=[str(paths[k]) for k in job["inputs"]], resolution=job["res"], aspect=job["aspect"],
            size=[res["images"][0].get("width"), res["images"][0].get("height")], accepted=None, scores={},
            note="", attempts=old.get("attempts", 0) + 1, history=old.get("history", []))
        save_index(ix)
    print(f"saved {out.name}  {secs}s  est ${usd}", flush=True)
    return usd


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--only", default="")
    ap.add_argument("--redo", default="")
    ap.add_argument("--extra", default="")
    ap.add_argument("--jobs", type=int, default=3)
    ap.add_argument("--dry", action="store_true")
    ap.add_argument("--list", action="store_true")
    a = ap.parse_args()
    REFS.mkdir(parents=True, exist_ok=True)
    paths = prep_inputs()
    jobs = build_jobs()
    tot, n = spent()
    if a.list:
        for j in jobs:
            print(f"{j['name']:18s} {j['res']} {j['aspect']:5s} est ${est_usd(j['res'], len(j['inputs']))}  "
                  f"{'exists' if (REFS / (j['name'] + '.png')).exists() else '-'}  {j['inputs']}")
        print(f"spent so far ${tot:.3f} in {n} calls, budget ${BUDGET_USD}")
        return
    # repair: files that exist but have no index entry (e.g. lost to a concurrent index write)
    ix = load_index()
    fixed = False
    for j in jobs:
        f = REFS / f"{j['name']}.png"
        if f.exists() and j["name"] not in ix["images"]:
            w, h = Image.open(f).size
            ix["images"][j["name"]] = dict(file=f.name, kind=j["kind"], yaw=j["yaw"], pitch=j["pitch"], prompt=j["prompt"],
                                           inputs=[str(paths[k]) for k in j["inputs"]], resolution=j["res"], aspect=j["aspect"],
                                           size=[w, h], accepted=None, scores={}, note="", attempts=1, history=[])
            fixed = True
            print("reindexed", j["name"])
    if fixed:
        save_index(ix)
    names = [s for s in (a.redo or a.only).split(",") if s]
    if names:
        unknown = set(names) - {j["name"] for j in jobs}
        if unknown:
            sys.exit(f"unknown job(s): {unknown}")
        jobs = [j for j in jobs if j["name"] in names]
    if a.redo:
        REJ.mkdir(exist_ok=True)
        ix = load_index()
        for j in jobs:
            src = REFS / f"{j['name']}.png"
            if src.exists():
                k = 1
                while (REJ / f"{j['name']}.v{k}.png").exists():
                    k += 1
                shutil.move(str(src), str(REJ / f"{j['name']}.v{k}.png"))
                e = ix["images"].get(j["name"])
                if e:
                    e.setdefault("history", []).append(dict(file=f"_rejected/{j['name']}.v{k}.png", note=e.get("note", ""),
                                                            scores=e.get("scores", {}), prompt_extra=e.get("prompt_extra", "")))
        save_index(ix)
    todo = [j for j in jobs if not (REFS / f"{j['name']}.png").exists()]
    plan, budget_left = [], BUDGET_USD - tot
    for j in todo:
        c = est_usd(j["res"], len(j["inputs"]))
        if c > budget_left:
            print(f"BUDGET STOP before {j['name']} (left ${budget_left:.3f}, needs ${c})")
            break
        budget_left -= c
        plan.append(j)
    print(f"spent ${tot:.3f} ({n} calls); planned {len(plan)} calls, est ${BUDGET_USD - tot - budget_left:.3f}")
    if a.dry or not plan:
        for j in plan:
            print(" ", j["name"])
        return
    os.environ["FAL_KEY"] = open(r"T:\dt-work\secrets\fal_key.txt").read().strip()

    def run(j):
        for attempt in range(2):
            try:
                return gen_one(j, paths, a.extra)
            except Exception as e:  # noqa
                msg = str(e).replace(os.environ.get("FAL_KEY", "@@"), "***")[:300]
                print(f"FAIL {j['name']} attempt {attempt + 1}: {msg}", flush=True)
                time.sleep(5)
        return 0

    with ThreadPoolExecutor(a.jobs) as ex:
        list(ex.map(run, plan))
    if a.extra:
        ix = load_index()
        for j in plan:
            if j["name"] in ix["images"]:
                ix["images"][j["name"]]["prompt_extra"] = a.extra
        save_index(ix)
    tot, n = spent()
    print(f"total spent ${tot:.3f} in {n} calls")


if __name__ == "__main__":
    main()

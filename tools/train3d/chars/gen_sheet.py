"""Character sheet with Nano Banana 3 (fal: google/nano-banana-3/edit) from the footage crops.
usage: gen_sheet.py <person> <version> [--extra "more instructions"] [--with-sheet sheetNN.png] [--res 4K]
Writes T:/dt-work/chars/<person>/sheet<version>.png and appends to T:/dt-work/chars/spend_log.jsonl"""
import argparse, json, os, sys, time, httpx
os.environ["FAL_KEY"] = open(r"T:\dt-work\secrets\fal_key.txt").read().strip()
import fal_client

ROOT = r"T:\dt-work\chars"
ENDPOINT = "google/nano-banana-3/edit"
PEOPLE = {
 "cellist": dict(
    refs=["body_0010.0", "body_0058.0", "head_0010.0", "head_0058.0"],
    who="the young East Asian woman in the foreground who holds the cello (NOT the man behind her)",
    desc="Young East Asian woman, slim, about 1.62 m tall. Black hair pulled back into a low bun at the nape, a few loose strands at the temple. "
         "A small black pillbox hat worn tilted on top of the head with a black fabric rose and a small piece of black net veil at its back. "
         "Black collared blouse with a solid black body and sheer black dotted-mesh (swiss dot) long puffed sleeves with solid cuffs, tucked into a "
         "black fitted pencil skirt that ends just below the knee. Sheer skin-tone tights. Black closed-toe pumps with a low block heel."),
 "violin_left": dict(
    refs=["body_0010.0", "head_0010.0", "head_0042.0", "head_0020.0"],
    who="the young man in the grey-brown suit sitting behind the cellist (NOT the woman with the cello)",
    desc="Young white man in his early twenties, slim, about 1.80 m tall. Thick, wavy dark-brown hair, medium length, covering the top of the ears and the nape, "
         "fringe swept to the side; dark eyebrows, clean shaven, straight nose. Two-piece taupe (grey-brown) wool suit: single-breasted jacket with notch lapels, worn buttoned, "
         "a white pocket square in the breast pocket, matching trousers. White dress shirt, grey-brown tie. Silver wristwatch with a leather strap on the left wrist. "
         "Grey socks, black leather lace-up derby shoes."),
 "violin_right": dict(
    refs=["body_0010.0", "head_0010.0", "head_0030.0", "head_0100.0"],
    who="the young man with the curly blond hair in the dark suit, sitting BEHIND the woman with the glasses (he is partly hidden by her; NOT the woman)",
    desc="Young white man in his early twenties, medium build, about 1.83 m tall. Voluminous curly strawberry-blond hair piled high on top, short on the sides and back; fair skin, "
         "light eyebrows, clean shaven. Black two-piece suit: single-breasted jacket with notch lapels, matching black trousers. Black dress shirt underneath (dark, low contrast with the jacket). "
         "A gold metal wristwatch on the left wrist. Black socks, black leather lace-up derby shoes."),
 "viola_right": dict(
    refs=["body_0010.0", "body_0058.0", "head_0010.0", "head_0058.0"],
    who="the young woman with the glasses and the long auburn hair in the foreground (NOT the blond man behind her)",
    desc="Young white woman in her twenties, slim, about 1.68 m tall. Straight auburn-brown hair, a little longer than shoulder length, with lighter blonde ends (ombre) and a full fringe (bangs) "
         "over the forehead. Glasses with thin, rounded-rectangular grey-teal frames. A small black fascinator: a narrow black crescent-shaped headband-style hat across the top of the head with a "
         "short black dotted net veil over the forehead. Small earrings. A single strand of pearls. Black wrap-front dress with a V neckline with collar, three-quarter-length sleeves, fitted waist "
         "and a flared A-line skirt that ends mid-calf. Sheer skin-tone tights. Black patent pointed-toe T-strap heels with ankle strap."),
}
PROMPT = """Create a photorealistic character turnaround reference sheet (as used for 3D modelling) of one real person: {who}, shown in the attached photos (frames of a film shoot against a green screen; in them the person sits side-on and holds a string instrument).

Identity and outfit to reproduce exactly: {desc}

The sheet: ONE image, plain uniform light-grey seamless studio background (#d0d0d0), no text, no labels, no lines, no borders. Five figures of the SAME person in a single row, evenly spaced, not touching or overlapping each other, in this order from left to right:
1. FRONT view, full body
2. LEFT-side profile view (the person faces the left edge of the picture), full body
3. BACK view, full body
4. RIGHT-side profile view (the person faces the right edge of the picture), full body
5. a head-and-shoulders close-up portrait of the face, front view, neutral expression, looking at the camera

In the four full-body views the person STANDS upright and relaxed in a neutral A-pose: feet about shoulder width apart, legs straight, arms straight and held away from the body at about 40 degrees, hands open with fingers slightly apart, palms facing the thighs, neutral expression, mouth closed, looking straight ahead. All four full-body figures have exactly the same height, the same scale, heads on one line and feet on one line, and are complete from the top of the hat/hair to the soles of the shoes (nothing cropped). Orthographic-like view (long lens, camera at chest height), no perspective distortion.

No instrument, no bow, no chair, no props, no other people. Remove every trace of green: no green spill on skin, hair or clothes. Flat, even, soft, shadowless studio lighting from all sides (like a photogrammetry scan), no cast shadows on the background, no rim light, natural neutral colours; black clothes must keep visible fabric detail (dark charcoal rather than crushed black).

Faithfulness matters most: keep this person's real face (profile shape, nose, jaw, eyes, eyebrows), skin tone, hairstyle and hair colour, body build, and every item of clothing exactly as in the photos; the views must be mutually consistent (same garments, same lengths, same accessories on the correct side in every view). Photograph-like realism, not an illustration, not a 3D render.{extra}"""

ap = argparse.ArgumentParser()
ap.add_argument("person"); ap.add_argument("version")
ap.add_argument("--extra", default=""); ap.add_argument("--with-sheet"); ap.add_argument("--res", default="4K")
ap.add_argument("--aspect", default="21:9"); ap.add_argument("--prompt-only", help="replace the whole prompt (edit of --with-sheet)")
a = ap.parse_args()
p = PEOPLE[a.person]
files = [rf"{ROOT}\ref\{a.person}\{r}.jpg" for r in p["refs"]]
if a.with_sheet:
    files = [rf"{ROOT}\{a.person}\{a.with_sheet}"] + files
urls = [fal_client.upload_file(f) for f in files]
prompt = a.prompt_only or PROMPT.format(who=p["who"], desc=p["desc"], extra=("\n\n" + a.extra) if a.extra else "")
t0 = time.time()
res = fal_client.subscribe(ENDPOINT, arguments=dict(prompt=prompt, image_urls=urls, aspect_ratio=a.aspect, resolution=a.res,
                                                     output_format="png", num_images=1, thinking_level="high", safety_tolerance="5"))
os.makedirs(rf"{ROOT}\{a.person}", exist_ok=True)
out = rf"{ROOT}\{a.person}\sheet{a.version}.png"
open(out[:-4] + ".result.json", "w").write(json.dumps(res, indent=1))
open(out, "wb").write(httpx.get(res["images"][0]["url"], timeout=300, follow_redirects=True).content)
im = res["images"][0]
with open(rf"{ROOT}\spend_log.jsonl", "a") as f:
    f.write(json.dumps(dict(t=time.strftime("%Y-%m-%d %H:%M:%S"), endpoint=ENDPOINT, person=a.person, out=out, res=a.res, secs=round(time.time() - t0))) + "\n")
print("saved", out, im.get("width"), im.get("height"), "|", (res.get("description") or "")[:300])

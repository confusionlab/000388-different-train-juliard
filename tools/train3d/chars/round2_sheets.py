"""Round 2 sheets (Nano Banana 3 edit), run in parallel. usage: round2_sheets.py [names...]  (default: all)
Writes new files only (never overwrites): viola_right/sheet05.png, cellist/sheet06.png, instruments/<kind>_sheet01.png"""
import json, os, sys, time, httpx
from concurrent.futures import ThreadPoolExecutor
os.environ["FAL_KEY"] = open(r"T:\dt-work\secrets\fal_key.txt").read().strip()
import fal_client
R = r"T:\dt-work\chars"
EP = "google/nano-banana-3/edit"
INSTR = ("Photorealistic product reference sheet for 3D modelling: ONE image, plain uniform light-grey seamless background (#d0d0d0), no text, no labels, "
         "no stand, no person, no hands. Four views of the SAME object in a row, evenly spaced with wide gaps, not touching, all upright (scroll at the top), "
         "same scale, tops and bottoms aligned, each complete and uncropped, orthographic-like (long lens), in this order from left to right: 1. FRONT view "
         "(the top plate with f-holes, bridge and strings faces the camera); 2. LEFT SIDE view, exactly side-on (ribs, arching, bridge and fingerboard in "
         "profile, scroll in profile); 3. BACK view (flamed maple back, back of neck and scroll); 4. RIGHT SIDE view, exactly side-on. Flat, even, soft, "
         "shadowless lighting like a photogrammetry scan: no strong specular highlights, no studio reflections, no cast shadows. No bow. ")
JOBS = {
 "viola_right": dict(out=rf"{R}\viola_right\sheet05.png", aspect="21:9",
    refs=[rf"{R}\viola_right\sheet03.png", rf"{R}\ref\viola_right\head_0010.0.jpg", rf"{R}\ref\viola_right\head_0058.0.jpg"],
    prompt="Edit the first image (a character turnaround sheet; the other images are photos of the real woman for reference). Keep EVERYTHING exactly as it is - "
           "layout, the five figures, pose, face, hair, dress, pearls, shoes, background, lighting - with only these two changes in all five figures: "
           "(1) REMOVE THE GLASSES completely: she wears no glasses at all in this version; show her natural eyes, eyebrows, nose bridge and temples cleanly where the glasses were. "
           "(2) Make the black headband much slimmer and flatter, like in the photos: a flat fabric band only 3 cm wide and less than 1 cm thick, lying close on the hair across the top of the head "
           "from ear to ear, a little behind the fringe. No net, no veil, no volume. Keep small stud earrings. Photographic realism."),
 "cellist": dict(out=rf"{R}\cellist\sheet06.png", aspect="21:9",
    refs=[rf"{R}\cellist\sheet05.png", rf"{R}\ref\cellist\head_0010.0.jpg", rf"{R}\ref\cellist\head_0058.0.jpg"],
    prompt="Edit the first image (a character turnaround sheet; the other images are photos of the real woman for reference). Keep EVERYTHING exactly as it is - "
           "layout, the five figures, pose, hair, clothes, shoes, background, lighting - with only these changes in all five figures: "
           "(1) the decoration on the pillbox hat becomes a LARGE, full black fabric rose, about 10 cm across and 5 cm high (as big as in the photos, nearly as wide as the hat itself), "
           "one solid compact flower with layered petals, attached at the back half of the hat on the centre line; no net, no veil, no ribbon, no bow. It must look the same from every side. "
           "(2) her face completely natural, exactly like the real person in the photos: no make-up, pale natural lips (not red, not dark), soft full cheeks, soft low nose bridge, "
           "small rounded nose tip, gentle jawline; keep the profile shape of the photos in the two side views. "
           "(3) hair perfectly sleek, no loose strands, no earrings. Photographic realism."),
 "violin": dict(out=rf"{R}\instruments\violin_sheet01.png", aspect="16:9", refs=[rf"{R}\ref\violin_right\body_0010.0.jpg", rf"{R}\ref\violin_left\body_0010.0.jpg"],
    prompt=INSTR + "The object: a fine old full-size (4/4) VIOLIN like the ones in the attached film frames: golden-orange to red-brown oil varnish with gentle antique wear, "
           "spruce top, two-piece flamed maple back and ribs, black ebony fingerboard, pegs, tailpiece and chinrest (chinrest on the left of the tailpiece as seen from the front), "
           "maple bridge, four strings, purfling. Correct proportions: body length 35.5 cm, total length 59 cm."),
 "viola": dict(out=rf"{R}\instruments\viola_sheet01.png", aspect="16:9", refs=[rf"{R}\ref\viola_right\body_0010.0.jpg"],
    prompt=INSTR + "The object: a fine old VIOLA like the one held by the woman in the foreground of the attached film frame: darker red-brown antique varnish with wear, spruce top, "
           "flamed maple back and ribs, black ebony fingerboard, pegs, tailpiece and chinrest (chinrest on the left of the tailpiece as seen from the front), maple bridge, four strings, "
           "purfling. Viola proportions: body length 41 cm, total length 67 cm, a little broader and deeper-ribbed than a violin."),
 "cello": dict(out=rf"{R}\instruments\cello_sheet01.png", aspect="16:9", refs=[rf"{R}\ref\cellist\body_0010.0.jpg", rf"{R}\ref\cellist\body_0058.0.jpg"],
    prompt=INSTR + "The object: a fine CELLO like the one in the attached film frames: warm orange-brown varnish, spruce top, strongly flamed maple back, ribs and neck, black ebony "
           "fingerboard, pegs and tailpiece, maple bridge, four strings, purfling. NO endpin (the endpin is fully retracted; only the small black endpin collar is visible at the bottom). "
           "Correct cello proportions: body length 75 cm, total length 122 cm, deep ribs (about 12 cm)."),
}
def run(name):
    j = JOBS[name]
    if os.path.exists(j["out"]):
        return name + ": exists, skipped"
    t0 = time.time()
    res = fal_client.subscribe(EP, arguments=dict(prompt=j["prompt"], image_urls=[fal_client.upload_file(f) for f in j["refs"]], aspect_ratio=j["aspect"],
                                                  resolution="4K", output_format="png", num_images=1, thinking_level="high", safety_tolerance="5"))
    open(j["out"][:-4] + ".result.json", "w").write(json.dumps(res, indent=1))
    open(j["out"], "wb").write(httpx.get(res["images"][0]["url"], timeout=300, follow_redirects=True).content)
    with open(rf"{R}\spend_log.jsonl", "a") as f:
        f.write(json.dumps(dict(t=time.strftime("%Y-%m-%d %H:%M:%S"), endpoint=EP, person=name, out=j["out"], res="4K", round=2, secs=round(time.time() - t0))) + "\n")
    return name + ": saved " + j["out"]
names = sys.argv[1:] or list(JOBS)
with ThreadPoolExecutor(5) as ex:
    futs = {n: ex.submit(run, n) for n in names}
    for n, f in futs.items():
        try:
            print(f.result())
        except Exception as e:
            print(n, "FAILED", str(e)[:300])

"""Textured mesh from the sheet views with Meshy 7.5 multi-image-to-3d on fal.
usage: gen_mesh.py <dir under chars> <tag> img1 [img2 img3 img4] [--poly N] [--pose a-pose|none] [--texres 4k] [--geo 2k] [--sym auto]
Downloads to T:/dt-work/chars/<dir>/meshy_<tag>/ ; the fal result json is kept next to it."""
import argparse, json, os, time, httpx
os.environ["FAL_KEY"] = open(r"T:\dt-work\secrets\fal_key.txt").read().strip()
import fal_client
ROOT = r"T:\dt-work\chars"
ENDPOINT = "meshy/v7.5/multi-image-to-3d"
ap = argparse.ArgumentParser()
ap.add_argument("dir"); ap.add_argument("tag"); ap.add_argument("images", nargs="+")
ap.add_argument("--poly", type=int, default=60000); ap.add_argument("--pose", default="a-pose")
ap.add_argument("--texres", default="4k"); ap.add_argument("--geo", default="2k"); ap.add_argument("--sym", default="auto")
ap.add_argument("--texture-prompt")
a = ap.parse_args()
out = rf"{ROOT}\{a.dir}\meshy_{a.tag}"
os.makedirs(out, exist_ok=True)
urls = [fal_client.upload_file(p if os.path.isabs(p) else rf"{ROOT}\{a.dir}\{p}") for p in a.images]
args = dict(image_urls=urls, topology="triangle", target_polycount=a.poly, should_remesh=True, symmetry_mode=a.sym,
            should_texture=True, texture_model="meshy-7", enable_pbr=True, texture_resolution=a.texres,
            geometry_resolution=a.geo, image_enhancement=False, target_formats=["glb", "fbx"], multi_view_thumbnails=True)
if a.pose != "none":
    args["pose_mode"] = a.pose
if a.texture_prompt:
    args["texture_prompt"] = a.texture_prompt
t0 = time.time()
res = fal_client.subscribe(ENDPOINT, arguments=args)
json.dump(res, open(out + r"\result.json", "w"), indent=1)
def get(f, name):
    if f and f.get("url"):
        open(rf"{out}\{name}", "wb").write(httpx.get(f["url"], timeout=600, follow_redirects=True).content)
get(res.get("model_glb"), "model.glb")
get((res.get("model_urls") or {}).get("fbx"), "model.fbx")
for i, t in enumerate(res.get("texture_urls") or []):
    for k, f in t.items():
        get(f, f"tex{i}_{k}.png")
for k, f in (res.get("thumbnail_urls") or {}).items():
    get(f, f"thumb_{k}.png")
with open(rf"{ROOT}\spend_log.jsonl", "a") as f:
    f.write(json.dumps(dict(t=time.strftime("%Y-%m-%d %H:%M:%S"), endpoint=ENDPOINT, person=a.dir, out=out,
                            args={k: v for k, v in args.items() if k != "image_urls"}, secs=round(time.time() - t0))) + "\n")
print("done", out, round(time.time() - t0), "s", os.listdir(out))

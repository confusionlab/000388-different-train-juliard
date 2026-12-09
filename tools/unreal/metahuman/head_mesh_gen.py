"""Head scan stand-in: textured head mesh from the reference turnaround with Meshy 7.5 multi-image-to-3d on fal.
  python head_mesh_gen.py [--player cellist] [--tag a] [--views head_y000,head_y090,head_y-90,head_y180]
Out: <work>/head/meshy_<tag>/model.glb (+ textures, result.json). Skips when the model exists. One call, logged to the spend log."""
import argparse, json, os, time
import httpx
ap = argparse.ArgumentParser()
ap.add_argument("--work", default="T:/unreal/metahuman"); ap.add_argument("--tag", default="a")
ap.add_argument("--views", default="head_y000,head_y090,head_y-90,head_y180"); ap.add_argument("--poly", type=int, default=200000)
a = ap.parse_args()
out = f"{a.work}/head/meshy_{a.tag}"
os.makedirs(out, exist_ok=True)
if os.path.exists(out + "/model.glb"):
    raise SystemExit("exists: " + out)
os.environ["FAL_KEY"] = open(r"T:\dt-work\secrets\fal_key.txt").read().strip()
import fal_client
ENDPOINT = "meshy/v7.5/multi-image-to-3d"
urls = [fal_client.upload_file(f"{a.work}/refs/{v}.png") for v in a.views.split(",")]
args = dict(image_urls=urls, topology="triangle", target_polycount=a.poly, should_remesh=True, symmetry_mode="off", should_texture=True,
            texture_model="meshy-7", enable_pbr=False, texture_resolution="4k", geometry_resolution="2k", image_enhancement=False,
            target_formats=["glb"], multi_view_thumbnails=True)
t0 = time.time()
res = fal_client.subscribe(ENDPOINT, arguments=args)
json.dump(res, open(out + "/result.json", "w"), indent=1)
def get(f, name):
    if f and f.get("url"):
        open(f"{out}/{name}", "wb").write(httpx.get(f["url"], timeout=600, follow_redirects=True).content)
get(res.get("model_glb"), "model.glb")
for i, t in enumerate(res.get("texture_urls") or []):
    for k, f in t.items():
        get(f, f"tex{i}_{k}.png")
for k, f in (res.get("thumbnail_urls") or {}).items():
    get(f, f"thumb_{k}.png")
os.makedirs(r"T:\dt-work\chars\scripts", exist_ok=True)
with open(r"T:\dt-work\chars\scripts\spend_log.jsonl", "a") as f:
    f.write(json.dumps(dict(t=time.strftime("%Y-%m-%d %H:%M:%S"), endpoint=ENDPOINT, out=out, secs=round(time.time() - t0), est_usd=0.80,
                            price_note="assumed: Meshy multi-image-to-3d with texture, fal list price not readable with this key",
                            args={k: v for k, v in args.items() if k != "image_urls"})) + "\n")
print("done", out, round(time.time() - t0), "s", os.listdir(out))

"""Generic Nano Banana 3 call. usage: nb3.py <out.png> <prompt> [ref images...] [--aspect 16:9] [--res 4K]
With reference images -> google/nano-banana-3/edit, without -> google/nano-banana-3"""
import argparse, json, os, time, httpx
os.environ["FAL_KEY"] = open(r"T:\dt-work\secrets\fal_key.txt").read().strip()
import fal_client
ap = argparse.ArgumentParser()
ap.add_argument("out"); ap.add_argument("prompt"); ap.add_argument("refs", nargs="*")
ap.add_argument("--aspect", default="16:9"); ap.add_argument("--res", default="4K")
a = ap.parse_args()
args = dict(prompt=a.prompt, aspect_ratio=a.aspect, resolution=a.res, output_format="png", num_images=1, thinking_level="high")
ep = "google/nano-banana-3"
if a.refs:
    ep += "/edit"; args["image_urls"] = [fal_client.upload_file(r) for r in a.refs]
t0 = time.time()
res = fal_client.subscribe(ep, arguments=args)
open(a.out[:-4] + ".result.json", "w").write(json.dumps(res, indent=1))
open(a.out, "wb").write(httpx.get(res["images"][0]["url"], timeout=300, follow_redirects=True).content)
with open(r"T:\dt-work\chars\spend_log.jsonl", "a") as f:
    f.write(json.dumps(dict(t=time.strftime("%Y-%m-%d %H:%M:%S"), endpoint=ep, out=a.out, res=a.res, secs=round(time.time() - t0))) + "\n")
print("saved", a.out)

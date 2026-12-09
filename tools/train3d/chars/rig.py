"""Auto-rig a Meshy mesh with fal meshy/rigging. usage: rig.py <person> <meshtag> <height_m> [--template mixamo] [--no-fingers]
Tries the requested template (with fingers), then falls back to meshyrig without fingers. Output: <person>/rig_<meshtag>/"""
import argparse, json, os, time, httpx
os.environ["FAL_KEY"] = open(r"T:\dt-work\secrets\fal_key.txt").read().strip()
import fal_client
ROOT = r"T:\dt-work\chars"
ENDPOINT = "meshy/rigging"
ap = argparse.ArgumentParser()
ap.add_argument("person"); ap.add_argument("tag"); ap.add_argument("height", type=float)
ap.add_argument("--template", default="mixamo"); ap.add_argument("--no-fingers", action="store_true")
a = ap.parse_args()
src = json.load(open(rf"{ROOT}\{a.person}\meshy_{a.tag}\result.json"))["model_glb"]["url"]
out = rf"{ROOT}\{a.person}\rig_{a.tag}"
os.makedirs(out, exist_ok=True)
tries = [dict(skeleton_template=a.template, include_fingers=not a.no_fingers), dict(skeleton_template=a.template, include_fingers=False),
         dict(skeleton_template="meshyrig", include_fingers=False)]
res = None
for t in tries:
    args = dict(model_url=src, height_meters=a.height, **t)
    try:
        t0 = time.time()
        res = fal_client.subscribe(ENDPOINT, arguments=args)
        break
    except Exception as e:
        print("failed with", t, "->", str(e)[:300])
if res is None:
    raise SystemExit("rigging failed")
json.dump(dict(args={k: v for k, v in args.items() if k != "model_url"}, result=res), open(out + r"\result.json", "w"), indent=1)
for k in ("rigged_character_glb", "rigged_character_fbx"):
    f = res.get(k)
    if f:
        open(rf"{out}\{k}.{k[-3:]}", "wb").write(httpx.get(f["url"], timeout=600, follow_redirects=True).content)
with open(rf"{ROOT}\spend_log.jsonl", "a") as f:
    f.write(json.dumps(dict(t=time.strftime("%Y-%m-%d %H:%M:%S"), endpoint=ENDPOINT, person=a.person, out=out, args=t, secs=round(time.time() - t0))) + "\n")
print("rigged", a.person, t, os.listdir(out))

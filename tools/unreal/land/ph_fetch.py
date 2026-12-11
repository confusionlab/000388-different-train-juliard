"""Download the land's free assets from Poly Haven (CC0) listed in land_assets.json.

  python tools/unreal/land/ph_fetch.py [--only id,id]

Models: glTF + its bin + textures (the 'include' list of the Poly Haven files API) -> <dl>/<id>/<id>.gltf.
Textures: diff / nor_gl / arm JPG -> <dl>/<id>/<id>_<map>.jpg. Already downloaded files of the right size are skipped.
Writes <dl>/LICENSES.json (asset id, licence, source URL) for the docs.
"""
import json, os, sys, urllib.request, argparse

HERE = os.path.dirname(os.path.abspath(__file__))
API = "https://api.polyhaven.com"
UA = {"User-Agent": "dt-land-fetch/1.0"}


def get_json(url):
    with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=60) as r:
        return json.load(r)


def fetch(url, path, size=None):
    if os.path.exists(path) and (size is None or os.path.getsize(path) == size):
        return False
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".part"
    with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=300) as r, open(tmp, "wb") as f:
        while True:
            b = r.read(1 << 20)
            if not b:
                break
            f.write(b)
    os.replace(tmp, path)
    return True


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--only", default="")
    a = ap.parse_args()
    cfg = json.load(open(os.path.join(HERE, "land_assets.json")))
    dl = cfg["dl"]
    only = set(filter(None, a.only.split(",")))
    lic = {}
    for kind in ("models", "textures"):
        for aid, spec in cfg[kind].items():
            if only and aid not in only:
                continue
            info = get_json(f"{API}/info/{aid}")
            files = get_json(f"{API}/files/{aid}")
            lic[aid] = {"licence": "CC0", "source": f"https://polyhaven.com/a/{aid}", "authors": list(info.get("authors", {}).keys()), "role": spec["role"]}
            res = spec["res"]
            n = 0
            if kind == "models":
                e = files["gltf"][res]["gltf"]
                n += fetch(e["url"], f"{dl}/{aid}/{aid}.gltf", e["size"])
                for rel, inc in e.get("include", {}).items():
                    n += fetch(inc["url"], f"{dl}/{aid}/{rel}", inc["size"])
                for key, v in files.items():               # the glTF's JPG colour maps carry no alpha: the cut-out maps come separately
                    if "alpha" in key.lower() and isinstance(v, dict) and res in v:
                        fmt = "png" if "png" in v[res] else "jpg"
                        n += fetch(v[res][fmt]["url"], f"{dl}/{aid}/textures/{aid}_{key}_{res}.{fmt}", v[res][fmt]["size"])
            else:
                for m, key in (("diff", "Diffuse"), ("nor_gl", "nor_gl"), ("arm", "arm")):
                    if key not in files:
                        print("  no map", key, "for", aid)
                        continue
                    e = files[key][res]["jpg"]
                    n += fetch(e["url"], f"{dl}/{aid}/{aid}_{m}.jpg", e["size"])
            print(f"{kind[:-1]} {aid} {res}: {n} new file(s)", flush=True)
    p = f"{dl}/LICENSES.json"
    old = json.load(open(p)) if os.path.exists(p) else {}
    old.update(lic)
    json.dump(old, open(p, "w"), indent=1)


if __name__ == "__main__":
    main()

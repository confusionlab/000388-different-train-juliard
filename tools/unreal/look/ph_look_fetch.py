"""[look] round 2: download the free (CC0) Poly Haven texture sets / models used for the coach, the props and the garments.
    T:/dt-work/venv/Scripts/python.exe tools/unreal/look/ph_look_fetch.py
-> T:/unreal/musician/look/ph/<id>/<id>_<map>.jpg (diff, nor_gl, rough, ao, arm) or <id>/<id>.gltf (+ bin, textures); LICENSES.json"""
import json, os, urllib.request

API = "https://api.polyhaven.com"; UA = {"User-Agent": "dt-look-fetch/1.0"}
DL = "T:/unreal/musician/look/ph"
TEX = {   # id: (resolution, role)
    "old_wood_floor": ("2k", "coach floor: narrow worn dark planks"),
    "green_metal_rust": ("2k", "paint chips / primer mask and chipped-paint normal for the coach metal"),
    "poly_wool_herringbone": ("2k", "suit cloth weave (normal / roughness)"),
    "rough_linen": ("2k", "shirt / blouse weave"),
    "cotton_jersey": ("2k", "knit weave (crepe dresses)"),
    "brown_leather": ("2k", "suitcases / instrument cases"),
    "fabric_leather_01": ("2k", "worn leather (hat band, case corners)"),
}
MODELS = {"vintage_suitcase": ("2k", "luggage on the racks")}


def get_json(url):
    with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=60) as r: return json.load(r)


def fetch(url, path, size=None):
    if os.path.exists(path) and (size is None or os.path.getsize(path) == size): return 0
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=300) as r, open(path + ".part", "wb") as f:
        while True:
            b = r.read(1 << 20)
            if not b: break
            f.write(b)
    os.replace(path + ".part", path); return 1


lic = {}
for aid, (res, role) in TEX.items():
    files = get_json(f"{API}/files/{aid}"); info = get_json(f"{API}/info/{aid}")
    lic[aid] = {"licence": "CC0", "source": f"https://polyhaven.com/a/{aid}", "authors": list(info.get("authors", {})), "role": role}
    for key, mp in (("Diffuse", "diff"), ("nor_gl", "nor_gl"), ("Rough", "rough"), ("AO", "ao"), ("arm", "arm"), ("Displacement", "disp")):
        if key in files and res in files[key] and "jpg" in files[key][res]:
            e = files[key][res]["jpg"]; n = fetch(e["url"], f"{DL}/{aid}/{aid}_{mp}.jpg", e["size"]); print(aid, mp, "new" if n else "have")
for aid, (res, role) in MODELS.items():
    files = get_json(f"{API}/files/{aid}"); info = get_json(f"{API}/info/{aid}")
    lic[aid] = {"licence": "CC0", "source": f"https://polyhaven.com/a/{aid}", "authors": list(info.get("authors", {})), "role": role}
    e = files["gltf"][res]["gltf"]; fetch(e["url"], f"{DL}/{aid}/{aid}.gltf", e["size"])
    for rel, inc in e.get("include", {}).items(): fetch(inc["url"], f"{DL}/{aid}/{rel}", inc["size"])
    print(aid, "model ok")
json.dump(lic, open(f"{DL}/LICENSES.json", "w"), indent=1)

"""Summarise a GLB: nodes, skin, materials, textures, accessor bounds. usage: glb_info.py file.glb"""
import json, struct, sys
for path in sys.argv[1:]:
    b = open(path, "rb").read()
    n = struct.unpack("<I", b[12:16])[0]
    g = json.loads(b[20:20 + n])
    print("==", path, len(b) // 1024, "kB", "| generator:", g["asset"].get("generator"))
    print(" scenes roots:", [g["nodes"][i].get("name") for i in g["scenes"][0]["nodes"]])
    for i, nd in enumerate(g["nodes"]):
        if "mesh" in nd or i in g["scenes"][0]["nodes"] or nd.get("name", "").endswith("Hips"):
            print("  node", i, nd.get("name"), {k: nd[k] for k in ("translation", "rotation", "scale", "mesh", "skin") if k in nd})
    for s in g.get("skins", []):
        print(" skin joints:", len(s["joints"]), "skeleton root:", s.get("skeleton"))
    for m in g.get("meshes", []):
        for p in m["primitives"]:
            acc = g["accessors"][p["attributes"]["POSITION"]]
            print(" mesh", m.get("name"), "verts", acc["count"], "tris", g["accessors"][p["indices"]]["count"] // 3, "min", [round(v, 3) for v in acc["min"]], "max", [round(v, 3) for v in acc["max"]], "attrs", sorted(p["attributes"]))
    for m in g.get("materials", []):
        print(" material", m.get("name"), "alpha", m.get("alphaMode", "OPAQUE"), "doubleSided", m.get("doubleSided"), list(m.get("pbrMetallicRoughness", {}).keys()), [k for k in m if k.endswith("Texture")])
    print(" images", [(im.get("name"), im.get("mimeType")) for im in g.get("images", [])], "animations", len(g.get("animations", [])))

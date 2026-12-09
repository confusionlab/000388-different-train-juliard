"""Writes the groom deliverables from tmp/strands.npz: cellist_hair.abc (Blender metres), cellist_hair_ue.abc (Unreal cm, (x,-y,z)*100),
cellist_hair.json. Needs tools/hair_abc_write.exe (hair_abc_build.ps1), tmp/hat.json (bl_hair_hat.py), optional qa/iou.json.

  python hair_export.py
"""
import json, os, subprocess, sys
import numpy as np
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import hair_params as HP

W = "T:/unreal/metahuman"; H = f"{W}/hair"; TMP = f"{H}/tmp"
z = np.load(f"{TMP}/strands.npz")
pts, counts, group, width, guide = z["pts"], z["counts"], z["group"], z["width_cm"], z["guide"]
g = np.load(f"{TMP}/geo.npz")
binf = f"{TMP}/strands.bin"
with open(binf, "wb") as f:
    f.write(np.array([len(counts), len(pts)], np.int32).tobytes())
    f.write(counts.astype(np.int32).tobytes()); f.write(pts.astype(np.float32).tobytes()); f.write(width.astype(np.float32).tobytes())
    f.write(group.astype(np.int32).tobytes()); f.write(guide.astype(np.int32).tobytes())
exe = f"{H}/tools/hair_abc_write.exe"
for out, mode in ((f"{H}/cellist_hair.abc", "m"), (f"{H}/cellist_hair_ue.abc", "ue")):
    r = subprocess.run([exe, binf, out, mode], capture_output=True, text=True)
    print(r.stdout.strip(), r.stderr.strip())
    if r.returncode:
        raise SystemExit("alembic writer failed")
os.remove(binf)

first = np.concatenate([[0], np.cumsum(counts)[:-1]])
seg = np.linalg.norm(np.diff(pts, axis=0), axis=1); seg[first[1:] - 1] = 0
length = np.add.reduceat(np.concatenate([seg, [0]]), first)
names = {0: "sleek scalp-to-bun hair", 1: "bun coil", 2: "flyaways, baby hairs, wisps, bun strays", 3: "flyaways rooted under the hat (hide when the hat is worn)"}
groups = {}
for k in sorted(set(group.tolist())):
    m = group == k
    groups[str(k)] = {"name": names[k], "strands": int(m.sum()), "guides_flagged": int(guide[m].sum()), "points": int(counts[m].sum()),
                      "cvs_min_max": [int(counts[m].min()), int(counts[m].max())],
                      "length_cm_p5_p50_p95": [round(float(v) * 100, 1) for v in np.percentile(length[m], [5, 50, 95])]}
hat = json.load(open(f"{TMP}/hat.json")) if os.path.exists(f"{TMP}/hat.json") else None
iou = json.load(open(f"{H}/qa/iou.json")) if os.path.exists(f"{H}/qa/iou.json") else None
info = {
    "files": {
        "cellist_hair.abc": "Alembic curves, Blender scene space of cellist_B_mh_head.fbx: metres, Z up, character faces -Y. Convert (x, -y, z) * 100 for Unreal.",
        "cellist_hair_ue.abc": "the same groom already converted to Unreal space: centimetres, (x, -y, z) * 100. Import with rotation 0 / scale 1 (no conversion).",
        "cellist_hat.fbx": "pillbox hat + rose, one mesh 'cellist_hat', slots hat_felt / rose_fabric, same space as cellist_hair.abc (Blender FBX defaults).",
        "cellist_hat.blend": "the hat's source scene",
        "cellist_scalp_mask.png": "hair cover on the head mesh's UVs (white = haired scalp, soft hairline, part line open): multiply a dark scalp undercoat by it",
        "qa/compare_sheet.jpg": "reference | render per angle", "qa/iou.json": "silhouette IoU per angle"},
    "alembic": {"object": "/cellist_hair/cellist_hairShape (one curves object, linear, non-periodic, root-to-tip)",
                "attributes": {"groom_width": "per vertex, float, centimetres", "groom_group_id": "per curve, int32", "groom_guide": "per curve, int32 (1 = guide)",
                               "groom_id": "per curve, int32, unique"},
                "curve_schema_widths": "per vertex; metres in cellist_hair.abc, centimetres in cellist_hair_ue.abc",
                "written_with": "tools/hair_abc_write.exe (Alembic 1.8.9 from UE 5.8 ThirdParty); Blender's exporter drops the groom_* attributes"},
    "strands_total": int(len(counts)), "points_total": int(len(pts)), "groups": groups,
    "width_cm": {"root": HP.W_ROOT, "tip": HP.W_TIP, "fine_root": HP.W_FINE_ROOT, "fine_tip": HP.W_FINE_TIP,
                 "note": "groups 0/1 end hidden inside the bun and only taper to 0.0055; fine = baby hairs / wisps / flyaways",
                 "min": float(width.min()), "max": float(width.max())},
    "joints_world_m": {"head": g["j_head"].tolist(), "FACIAL_L_Eye": g["j_leye"].tolist(), "FACIAL_R_Eye": g["j_reye"].tolist(),
                       "note": "rest positions (armature.matrix_world @ bone.head_local) of T:/unreal/metahuman/body/cellist_B_mh_head.fbx"},
    "hat": hat,
    "unreal": {
        "import": "Groom importer on cellist_hair_ue.abc with no conversion (or cellist_hair.abc with rotation (0,0,0) and scale (100,-100,100)).",
        "groups": "0 sleek, 1 bun, 2 flyaways, 3 flyaways under the hat: give group 3 a hidden material (or width 0) while the hat is on.",
        "guides": "groom_guide = 1 on about 2 % of each group (imported guides). Nothing here needs simulation: disable physics on all groups, or tick 'override guides' and let the engine decimate.",
        "width": "leave 'Hair Width' override off so groom_width is used; if it is ignored set root 0.008 cm, tip scale 0.4.",
        "interpolation": "all strands are real: hair-to-guide density 0.02 or imported guides; no extra interpolated children needed. Max 30 CVs per strand (engine limit 32 by default).",
        "binding": "Groom binding to the head skeletal mesh, material section 0 (head skin). Every root lies on the skin surface of the B head (< 0.01 mm in Blender); the bun strands' roots are on the scalp under the bun (hidden lead-in), so the whole groom follows the head rigidly. Re-align rigidly with the three joints if the head changed.",
        "hair_shader": {"melanin": 0.93, "redness": 0.30, "dye_color": [1, 1, 1], "roughness": 0.26, "scatter": 0.7, "specular": 0.5, "backlit": 0.3,
                        "note": "Cycles QA used Principled Hair (Chiang): melanin 0.93, melanin redness 0.42, roughness 0.24, radial roughness 0.40, IOR 1.55, random colour 0.06"},
        "scalp": "The QA renders darken the haired scalp (78 % towards near-black) except on the part line, as MetaHuman scalp textures do. Without an undercoat the scalp shows through at the hairline and beside the part.",
        "hat_material": "hat_felt / rose_fabric: near-black (albedo about 0.007 linear), roughness 1.0, a little cloth sheen, fine fibre normal (UVs are metric: 1 UV unit = 0.46 m on the hat)."},
    "qa_iou": iou,
}
json.dump(info, open(f"{H}/cellist_hair.json", "w"), indent=1)
print("wrote", f"{H}/cellist_hair.json")
print(json.dumps(groups, indent=1))

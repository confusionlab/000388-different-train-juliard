"""Compare the parity dumps (ue_parity.py) of the MetaHuman project and the main project, and both with the bake files.
    python parity_cmp.py <parity_mh.json> <parity_main.json> [--car car_body.json] [--anim cellist_body_anim.json] [--out parity_r4.json]"""
import json, sys
import numpy as np
from scipy.spatial.transform import Rotation as Rot
A = sys.argv[1:]
def opt(k, d): return A[A.index(k) + 1] if k in A else d
mh, mn = json.load(open(A[0])), json.load(open(A[1]))
car = json.load(open(opt("--car", "T:/unreal/metahuman/src/trainshake/car_body.json")))
res = {}
# car body: MH keys vs main keys vs car_body.json
fr = sorted(set(int(k) for k in mh["rig"]) & set(int(k) for k in mn["rig"]))
def rig(d, f):
    v = d["rig"][str(f)]; return np.array(v[:3]), Rot.from_euler("xyz", [v[3], -v[4], v[5]], degrees=True)   # roll, pitch, yaw (UE pitch sign)
dl, da = [], []
for f in fr:
    p1, r1 = rig(mh, f); p2, r2 = rig(mn, f)
    dl.append(np.linalg.norm(p1 - p2) * 10); da.append(np.degrees((r1 * r2.inv()).magnitude()))
piv = np.array(car["pivot_cm"], float)
dc = [np.linalg.norm(rig(mh, f)[0] - (piv + np.array(car["rig"]["loc"][f]))) * 10 for f in fr if f < len(car["rig"]["loc"])]
amp = [np.linalg.norm(np.array(car["rig"]["loc"][f])) * 10 for f in fr if f < len(car["rig"]["loc"])]
res["car_body"] = dict(frames=len(fr), mh_vs_main_max_mm=float(max(dl)), mh_vs_main_max_deg=float(max(da)), mh_vs_car_json_max_mm=float(max(dc)),
                       motion_amplitude_mm=dict(rms=float(np.sqrt(np.mean(np.square(amp)))), max=float(max(amp))),
                       sample=[dict(frame=f, mh=mh["rig"][str(f)][:3], main=mn["rig"][str(f)][:3]) for f in (0, 200, 660, 1700) if str(f) in mh["rig"]])
# the cellist player's animation (same FBX in both): per bone local rotation difference, and the motion itself
res["player_bones"] = {}
for b in mh["player"]:
    if b not in mn["player"]: continue
    q1, q2 = np.array(mh["player"][b]), np.array(mn["player"][b])
    d = np.degrees((Rot.from_quat(q1[:, :4]) * Rot.from_quat(q2[:, :4]).inv()).magnitude())
    mot = np.degrees((Rot.from_quat(q1[:, :4]) * Rot.from_quat(q1[0, :4]).inv()).magnitude())
    res["player_bones"][b] = dict(mh_vs_main_max_deg=float(d.max()), mh_vs_main_max_cm=float(np.abs(q1[:, 4:] - q2[:, 4:]).max()), motion_range_deg=float(mot.max()),
                                  f200=[round(x, 5) for x in q1[200, :4]], f200_main=[round(x, 5) for x in q2[200, :4]])
# MetaHuman body animation vs the retarget JSON it was built from
an = opt("--anim", "T:/unreal/metahuman/anim/cellist_body_anim.json")
try:
    aj = json.load(open(an)); res["mh_anim_file"] = an; res["mh_anim_keys"] = list(aj.keys())[:8]
except Exception as e:
    aj = None
res["mh_bones"] = {}
for b, rows in mh["mh"].items():
    q = np.array(rows)
    mot = np.degrees((Rot.from_quat(q[:, :4]) * Rot.from_quat(q[0, :4]).inv()).magnitude())
    res["mh_bones"][b] = dict(motion_range_deg=float(mot.max()), f200=[round(x, 5) for x in q[200]], f660=[round(x, 5) for x in q[660]])
out = opt("--out", "T:/unreal/metahuman/r4/parity_r4.json")
json.dump(res, open(out, "w"), indent=1)
print(json.dumps({k: (v if k != "player_bones" else {b: {kk: vv for kk, vv in x.items() if not kk.startswith("f2")} for b, x in v.items()}) for k, v in res.items() if k not in ("mh_bones",)}, indent=0)[:3000])

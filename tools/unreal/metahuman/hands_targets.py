"""Hand close-up camera targets from a runtime-hook probe (ue_rt_hook.py, MH_RT=probe), in the coach's REST frame (round 4: train motion).
    python hands_targets.py <probe prefix> <out.json> [--frames 200,660] [--car T:/unreal/metahuman/src/trainshake/car_body.json]
bow = mean of the right hand + finger joints, neck = left hand + fingers, head; world cm from the Body component's world transform x the bone's
component-space transform, then the car body's motion at that frame removed (rest = pivot + R^T (world - pivot - L)), because the hand
cameras ride CoachRig (ue_hands_cam.py keys them relative to the rig's rest transform)."""
import json, sys
import numpy as np
from scipy.spatial.transform import Rotation as Rot
import rt_read

A = sys.argv[1:]
def opt(k, d): return A[A.index(k) + 1] if k in A else d
prefix, out = A[0], A[1]
FR = [int(x) for x in opt("--frames", "200,660").split(",")]
car = opt("--car", "T:/unreal/metahuman/src/trainshake/car_body.json")
h, d = rt_read.load(prefix)
bn = h["body_bones"]; m = d["meta"]
def T(r):
    M = np.eye(4); M[:3, :3] = Rot.from_quat(r[3:7]).as_matrix() * (r[7:10] if len(r) >= 10 else 1); M[:3, 3] = r[:3]; return M
groups = {"bow": [b for b in bn if b == "hand_r" or (b.endswith("_r") and any(f in b for f in ("index_0", "middle_0", "ring_0", "pinky_0", "thumb_0")))],
          "neck": [b for b in bn if b == "hand_l" or (b.endswith("_l") and any(f in b for f in ("index_0", "middle_0", "ring_0", "pinky_0", "thumb_0")))],
          "head": ["head"]}
cb = None
try:
    cb = json.load(open(car))
except OSError:
    pass
res = {}
for f in FR:
    k = next(i for i in range(len(m)) if m[i, 5] == 3 and int(m[i, 2]) == f)
    W = T(d["body_w"][k])
    res[str(f)] = {}
    for g, names in groups.items():
        P = np.array([(W @ T(d["body"][k][bn.index(n)]))[:3, 3] for n in names]).mean(0)
        if cb:
            piv = np.array(cb["pivot_cm"], float); L = np.array(cb["rig"]["loc"][f], float); R = np.array(cb["rig"]["rot"][f], float).reshape(3, 3)
            P = piv + R.T @ (P - piv - L)
        res[str(f)][g] = [float(x) for x in P]
json.dump(res, open(out, "w"), indent=1)
print(json.dumps(res))

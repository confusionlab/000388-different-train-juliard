"""Round 4: does everything ride together in the real render? From a runtime-hook probe (ue_rt_hook.py, MH_RT=probe):
    python rt_follow.py <probe prefix> [--car T:/unreal/metahuman/src/trainshake/car_body.json] [--out file.json]
* cache sync: each garment cache's elapsed time x 30 vs the rendered frame (median / p99 / frames > 0.5);
* garments vs body: world transform of every GeometryCacheComponent vs the Body component (they must share one transform);
* body vs the coach: Body world(f) vs CoachRig(f) * CoachRig(rest)^-1 * Body(rest) from car_body.json (cm, deg);
* feet: foot_l / foot_r / ball_* in the Body's component space over the take (the static shoes sit on CoachRig at the MetaHuman's
  transform, so shoe - foot offset = this motion)."""
import json, sys
import numpy as np
from scipy.spatial.transform import Rotation as Rot
import rt_read

A = sys.argv[1:]
def opt(k, d): return A[A.index(k) + 1] if k in A else d
h, d = rt_read.load(A[0])
car = json.load(open(opt("--car", "T:/unreal/metahuman/src/trainshake/car_body.json")))
m = d["meta"]; r = np.where((m[:, 5] == 3) & (m[:, 2] < 1700))[0]
_fl = d["body"][r, h["body_bones"].index("foot_l"), :3]                 # drop un-animated warm-up ticks (each job's first tick: reference pose)
r = r[np.linalg.norm(_fl - np.median(_fl, 0), axis=1) < 5.0]
f = m[r, 2].astype(int)
out = {"probe": A[0], "ticks": int(len(r))}
el = d["gc_t"][r][:, :, 1] * 30.0
e = np.abs(el - f[:, None]).max(1)
out["cache_sync_frames"] = dict(median=float(np.median(e)), p99=float(np.percentile(e, 99)), over_half=int((e > 0.5).sum()), caches=h["gcs"])


def T(rec):
    M = np.eye(4); M[:3, :3] = Rot.from_quat(rec[3:7]).as_matrix(); M[:3, 3] = rec[:3]; return M


bw = d["body_w"][r]; gw = d["gc_w"][r]
dg = [max(np.linalg.norm(gw[i, j, :3] - bw[i, :3]) for j in range(gw.shape[1])) for i in range(len(r))]
da = [max(np.degrees((Rot.from_quat(gw[i, j, 3:7]) * Rot.from_quat(bw[i, 3:7]).inv()).magnitude()) for j in range(gw.shape[1])) for i in range(len(r))]
out["garments_vs_body"] = dict(max_cm=float(max(dg)), max_deg=float(max(da)))
piv = np.array(car["pivot_cm"], float)
def rig(k):
    M = np.eye(4); M[:3, :3] = np.array(car["rig"]["rot"][k], float).reshape(3, 3); M[:3, 3] = piv + np.array(car["rig"]["loc"][k], float); return M
R0 = np.eye(4); R0[:3, 3] = piv                                         # the rig's rest transform (pivot, no rotation)
B0 = R0 @ np.linalg.inv(rig(f[0])) @ T(bw[0])                          # body at rest, from the first animated frame
pe, ae, mv = [], [], []
for i, k in enumerate(f):
    P = rig(k) @ np.linalg.inv(R0) @ B0; Bk = T(bw[i])
    pe.append(np.linalg.norm(P[:3, 3] - Bk[:3, 3])); ae.append(np.degrees(Rot.from_matrix(P[:3, :3] @ Bk[:3, :3].T).magnitude()))
    mv.append(np.linalg.norm(Bk[:3, 3] - B0[:3, 3]))
out["body_vs_coachrig"] = dict(max_mm=float(10 * max(pe)), max_deg=float(max(ae)), body_motion_mm=dict(rms=float(10 * np.sqrt(np.mean(np.square(mv)))), max=float(10 * max(mv))))
bn = h["body_bones"]; feet = {}
for b in ("foot_l", "foot_r", "ball_l", "ball_r"):
    P = d["body"][r, bn.index(b), :3]; dev = np.linalg.norm(P - np.median(P, 0), axis=1)
    feet[b] = dict(max_mm=float(10 * dev.max()), p99_mm=float(10 * np.percentile(dev, 99)))
out["feet_in_body_frame"] = feet
print(json.dumps(out, indent=1))
if opt("--out", ""):
    json.dump(out, open(opt("--out", ""), "w"), indent=1)

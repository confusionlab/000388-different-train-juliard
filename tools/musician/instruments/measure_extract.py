"""Measurements of a Meshy instrument from its height maps (step 2; numpy, run with T:\dt-work\venv):
  python tools/musician/instruments/measure_extract.py <npz> <out.json> <heel_y> <nut_y> <bridge_y>
neck rows (centre top, back, half-width by depth below the top), the plate across the bridge, outline widths per y."""
import numpy as np, sys, json
d = np.load(sys.argv[1]); out = sys.argv[2]
heel, nut, yb = map(float, sys.argv[3:6])
xs, ys, zs, top, bot, R, L = d["xs"], d["ys"], d["zs"], d["top"], d["bot"], d["right"], d["left"]
ix0 = np.argmin(abs(xs)); J = lambda y: int(np.argmin(abs(ys - y)))
res = {"neck": [], "plate_at_bridge": [], "widths": []}
for y in np.arange(heel, nut + 1e-9, 0.005):
    j = J(y); zt = top[j, ix0]; zb = bot[j, ix0]
    hw = []
    for dz in np.arange(0.0, 0.0605, 0.001):
        k = int(np.argmin(abs(zs - (zt - dz))))
        w = R[k, j] - L[k, j]
        hw.append(None if np.isnan(w) else round(float(w) / 2, 5))
    res["neck"].append({"y": round(float(ys[j]), 4), "top": round(float(zt), 5), "back": round(float(zb), 5), "halfwidth_by_depth_mm": hw})
# top plate across x near the bridge, without bridge / strings: min of rows before and after the bridge
rows = [top[J(yb + o)] for o in (-0.012, -0.010, 0.010, 0.012)]
pl = np.nanmin(np.array(rows), axis=0)
for i in range(len(xs)):
    if not np.isnan(pl[i]): res["plate_at_bridge"].append([round(float(xs[i]), 4), round(float(pl[i]), 5)])
for j in range(0, len(ys), 5):
    ok = ~np.isnan(top[j])
    if ok.any(): res["widths"].append([round(float(ys[j]), 4), round(float(xs[ok].min()), 4), round(float(xs[ok].max()), 4), round(float(np.nanmax(top[j])), 4), round(float(np.nanmin(bot[j])), 4)])
json.dump(res, open(out, "w"))
print("ok", len(res["neck"]))

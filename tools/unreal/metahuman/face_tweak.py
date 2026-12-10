"""Small, targeted face-shape adjustments on the Creator's 79 sculpt landmarks (MetaHuman keeps the result on its identity manifold):
slimmer lower cheeks / jaw, slightly more open, less hooded eyes. Writes the delta JSON for ue_face_lm.py (MH_LM_APPLY).
  python face_tweak.py <lm79.json> <out_deltas.json> [--jaw 0.25] [--eye 0.07] [--scale 1.0]
Landmark roles (cellist, UE cm, midline x ~ 0.9): upper lids 35 36 20 | 44 51 52, lower lids 37 | 53, outer corners 18 | 22,
lower cheek / jaw 21 28 38 46 73 | 55 1 54 68 69, cheekbones 41 | 58.
Round 4 (viola_right lm79, x signed by side, y forward, z up): mouth corners 32 | 48, upper lip 31 | 47, lower lip 16 | 9, lip centre 4,
chin sides 30 | 3, chin 62, jaw front 43 | 63, under the chin 8, throat 12, jowl / cheek by the mouth 29 | 2, cheek apex 23 | 66,
lower cheek / jaw line 28 | 1, jaw angle 46 | 68, cheek side 21 | 55.  --move "29,2=-0.2,0,0.1" = both jowls 2 mm in, 1 mm up."""
import argparse, json
import numpy as np
ap = argparse.ArgumentParser(); ap.add_argument("lm"); ap.add_argument("out")
ap.add_argument("--move", action="append", default=[],
                help="'i,j,...=out,fwd,up' cm: generic move; 'out' is away from the midline (signed per side), fwd = +y (Unreal face forward), up = +z")
ap.add_argument("--jaw", type=float, default=0.25); ap.add_argument("--eye", type=float, default=0.07); ap.add_argument("--scale", type=float, default=1.0)
a = ap.parse_args()
L = np.array(json.load(open(a.lm))); xm = float(np.median(L[[3, 4, 5, 6, 7, 8, 12, 62, 64, 65]][:, 0]))
D = {}
def add(i, v): D[i] = D.get(i, np.zeros(3)) + np.array(v, float) * a.scale
for ids, k in (((21, 55), 1.0), ((28, 1), 1.0), ((38, 54), 0.8), ((46, 68), 0.6), ((73, 69), 0.6), ((41, 58), 0.4)):
    for i in ids:
        add(i, [-np.sign(L[i, 0] - xm) * a.jaw * k, 0, 0])            # towards the midline
for i in (35, 36, 20, 44, 51, 52):
    add(i, [0, 0, a.eye])                                                # upper lid up: more lid show, less hooded
for i in (37, 53):
    add(i, [0, 0, -a.eye * 0.35])                                        # lower lid a touch down
for i in (18, 22):
    add(i, [np.sign(L[i, 0] - xm) * a.eye * 0.6, 0, 0])                  # outer corners slightly out: longer eye
for m in a.move:                                                         # round 4: generic moves (lower face, cheeks, chin, mouth corners)
    ids, v = m.split("=")
    o, f, u = [float(x) for x in v.split(",")]
    for i in [int(x) for x in ids.split(",")]:
        sx = np.sign(L[i, 0] - xm) if abs(L[i, 0] - xm) > 0.3 else 0.0
        add(i, [sx * o, f, u])
idx = sorted(D)
json.dump({"indices": idx, "deltas": [D[i].tolist() for i in idx], "midline_x": xm, "args": vars(a)}, open(a.out, "w"), indent=1)
print("deltas", len(idx), "midline x %.2f" % xm)

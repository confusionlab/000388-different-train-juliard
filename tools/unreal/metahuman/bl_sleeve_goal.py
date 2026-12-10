"""Round 3: raise the sleeves' pin (goal) weights in the existing garments.blend without a rebuild (same values as bl_cloth_build.py now
writes): forearm section 0.03 -> GOAL_FOREARM, free middle 0.08 -> GOAL_MID; contact pins (higher) are kept.
The left (string-arm) sleeve slid up over the bent elbow when the hand went high on the neck (frames ~400-1700) and stayed bunched.
    blender -b T:/unreal/metahuman/cloth/work/garments.blend -P bl_sleeve_goal.py   (saves the opened file)
    env: GOAL_FOREARM / GOAL_MID (new), OLD_FOREARM / OLD_MID (values to replace), SLEEVES=g_sleeve_l,g_sleeve_r
Round 3 final (string arm, garments_corr.blend): SLEEVES=g_sleeve_l OLD 0.20/0.12 -> GOAL 0.50/0.35 (the corrected upper arm pushed the
tulle down to the elbow and the forearm reaches into the cello: the sleeve now follows the arm closely)."""
import bpy, numpy as np
import os
GOAL_FOREARM, GOAL_MID = float(os.environ.get("GOAL_FOREARM", 0.20)), float(os.environ.get("GOAL_MID", 0.12))
OLD_FOREARM, OLD_MID = float(os.environ.get("OLD_FOREARM", 0.03)), float(os.environ.get("OLD_MID", 0.08))
for n in os.environ.get("SLEEVES", "g_sleeve_l,g_sleeve_r").split(","):
    o = bpy.data.objects[n]; vg = o.vertex_groups["goal"]
    g = np.zeros(len(o.data.vertices))
    for v in o.data.vertices:
        for e in v.groups:
            if e.group == vg.index: g[v.index] = e.weight
    new = g.copy()
    new[np.abs(g - OLD_FOREARM) < 2e-3] = GOAL_FOREARM
    new[np.abs(g - OLD_MID) < 2e-3] = GOAL_MID
    for i in np.where(new != g)[0]:
        vg.add([int(i)], float(new[i]), "REPLACE")
    print("GOAL", n, "changed", int((new != g).sum()), "of", len(g), "hist old", np.unique(np.round(g, 2), return_counts=True))
bpy.ops.wm.save_mainfile()

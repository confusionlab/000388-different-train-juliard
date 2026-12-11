"""[look r3] Hand geometry in the MetaHuman body UV layout (input for hand_tex.py, the photoreal hand detail textures).

    blender -b T:/unreal/metahuman/cloth/work/garments.blend -P bl_hand_bake.py -- [--res 8192 --vmax 0.5 --body mh_cellist_body --arm mh_cellist]
Rasterises every body triangle that is weighted to a hand / finger bone into the top band of the body UV tile (Unreal v in [0, vmax],
image rows from the top, the same orientation as the body textures), at res x res*vmax texels, with the rest-pose position (m) and normal
per texel and the mm-per-texel scale. Writes T:/unreal/musician/look/hands/hand_geo.npz + hand_bones.json (rest heads / tails, local axes
of the hand and finger bones). All MetaHuman bodies share this UV layout, so the result serves the four players."""
import bpy, sys, os, json
import numpy as np
A = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
def opt(k, d): return type(d)(A[A.index(k) + 1]) if k in A else d
RES, VMAX = opt("--res", 8192), opt("--vmax", 0.5)
BODY, ARM = opt("--body", "mh_cellist_body"), opt("--arm", "mh_cellist")
OUT = "T:/unreal/musician/look/hands"; os.makedirs(OUT, exist_ok=True)
H = int(RES * VMAX)
FING = ["thumb", "index", "middle", "ring", "pinky"]
body = bpy.data.objects[BODY]; arm = bpy.data.objects[ARM]; me = body.data
Mw = np.array(body.matrix_world); Ma = np.array(arm.matrix_world)
V = np.empty(len(me.vertices) * 3); me.vertices.foreach_get("co", V); V = V.reshape(-1, 3) @ Mw[:3, :3].T + Mw[:3, 3]
me.calc_loop_triangles()
TV = np.empty(len(me.loop_triangles) * 3, np.int32); me.loop_triangles.foreach_get("vertices", TV); TV = TV.reshape(-1, 3)
TL = np.empty(len(me.loop_triangles) * 3, np.int32); me.loop_triangles.foreach_get("loops", TL); TL = TL.reshape(-1, 3)
fn = np.cross(V[TV[:, 1]] - V[TV[:, 0]], V[TV[:, 2]] - V[TV[:, 0]]); N = np.zeros_like(V)
for k in range(3): np.add.at(N, TV[:, k], fn)
N /= np.linalg.norm(N, axis=1, keepdims=True) + 1e-12
uvl = np.empty(len(me.loops) * 2, np.float32); me.uv_layers[0].data.foreach_get("uv", uvl); uvl = uvl.reshape(-1, 2)
uvl = uvl - np.floor(uvl.min(0))                       # UDIM tile -> 0..1
# hand weight per vertex
hw = np.zeros(len(V))
gi = {g.index: g.name for g in body.vertex_groups}
handg = {i for i, n in gi.items() if n.startswith(("hand_", "thumb", "index", "middle", "ring", "pinky")) and "toe" not in n}
for v in me.vertices:
    for g in v.groups:
        if g.group in handg: hw[v.index] += g.weight
sel = np.where(hw[TV].max(1) > 0.02)[0]
print("HANDTRIS", len(sel), "of", len(TV))
pos = np.zeros((H, RES, 3), np.float32); nrm = np.zeros((H, RES, 3), np.float32); scl = np.zeros((H, RES), np.float32)
hwm = np.zeros((H, RES), np.float32); cov = np.zeros((H, RES), bool)
for t in sel:
    q = uvl[TL[t]].astype(np.float64) * RES; q[:, 1] = RES - q[:, 1]       # image rows from the top (Unreal v)
    if q[:, 1].min() > H + 2: continue
    x0, y0 = np.maximum(np.floor(q.min(0)).astype(int), 0); x1, y1 = np.minimum(np.ceil(q.max(0)).astype(int), [RES - 1, H - 1])
    if x1 < x0 or y1 < y0: continue
    xs, ys = np.meshgrid(np.arange(x0, x1 + 1) + 0.5, np.arange(y0, y1 + 1) + 0.5)
    a, b, c = q; d = (b[1] - c[1]) * (a[0] - c[0]) + (c[0] - b[0]) * (a[1] - c[1])
    if abs(d) < 1e-12: continue
    l1 = ((b[1] - c[1]) * (xs - c[0]) + (c[0] - b[0]) * (ys - c[1])) / d; l2 = ((c[1] - a[1]) * (xs - c[0]) + (a[0] - c[0]) * (ys - c[1])) / d; l3 = 1 - l1 - l2
    m = (l1 >= -0.01) & (l2 >= -0.01) & (l3 >= -0.01)
    if not m.any(): continue
    P = V[TV[t]]; Nn = N[TV[t]]
    yy, xx = ys[m].astype(int), xs[m].astype(int)
    L = np.stack([l1[m], l2[m], l3[m]], 1)
    pos[yy, xx] = L @ P; nn = L @ Nn; nrm[yy, xx] = nn / (np.linalg.norm(nn, axis=1, keepdims=True) + 1e-12)
    area3 = 0.5 * np.linalg.norm(np.cross(P[1] - P[0], P[2] - P[0])); area2 = 0.5 * abs(d)
    scl[yy, xx] = np.sqrt(area3 / max(area2, 1e-12)) * 1000.0           # mm per texel
    hwm[yy, xx] = L @ hw[TV[t]]; cov[yy, xx] = True
print("COVERED", int(cov.sum()))
bones = {}
for b in arm.data.bones:
    n = b.name
    if not (n.startswith("hand_") or n.startswith("lowerarm_") or any(n.startswith(f + "_0") or n == f + "_metacarpal_l" or n == f + "_metacarpal_r" for f in FING)):
        continue
    if any(s in n for s in ("bulge", "side", "half", "_in_", "pip", "dip", "mcp", "palm", "slide", "twist", "correct")):
        continue
    M = Ma[:3, :3]
    bones[n] = {"head": (M @ np.array(b.head_local) + Ma[:3, 3]).tolist(), "tail": (M @ np.array(b.tail_local) + Ma[:3, 3]).tolist(),
                "x": (M @ np.array(b.matrix_local)[:3, 0]).tolist(), "y": (M @ np.array(b.matrix_local)[:3, 1]).tolist(),
                "z": (M @ np.array(b.matrix_local)[:3, 2]).tolist()}
json.dump(bones, open(f"{OUT}/hand_bones.json", "w"), indent=1)
np.savez_compressed(f"{OUT}/hand_geo.npz", pos=pos, nrm=nrm.astype(np.float16), scl=scl.astype(np.float16), hw=hwm.astype(np.float16), cov=cov,
                    res=RES, vmax=VMAX)
print("HANDBAKE OK", sorted(bones), H, RES)

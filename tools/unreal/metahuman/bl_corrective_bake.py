"""Bake the Unreal RigLogic body correctives (bl_corrective_skin.py --bake) into the cloth-sim rig, so the garments are simulated against the
body exactly as Unreal renders it with the body post-process ABP ON.
    blender -b T:/unreal/metahuman/cloth/work/garments.blend -P bl_corrective_bake.py -- <corrective_delta.npz> <out.blend>
Per animation frame f (sim frame f + T0) and corrective bone b: armature-space pose M_on = Delta_b(f) @ M_off -> pose basis keys (location,
quaternion, scale; linear). Bones already keyed by the retarget action are left alone (their Delta must be ~identity: checked). Descendants
of baked bones are baked too (with their own pose) so nothing inherits twice. Sim frames <= T_REST: rest basis (the rest -> seated
transition), linear blend up to sim frame T0. Saves to <out.blend> (garments.blend itself is not touched)."""
import os, sys
import bpy
import numpy as np
from mathutils import Matrix
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from bl_cloth_lib import T0, fcurves_of

A = sys.argv[sys.argv.index("--") + 1:]
npz, out = A[0], A[1]
T_REST = 40
z = np.load(npz)
frames, names, D = list(z["frames"]), [str(n) for n in z["bones"]], z["D"]
arm = bpy.data.objects["mh_cellist"]
act = arm.animation_data.action
keyed = set()
for fc in fcurves_of(act):
    if fc.data_path.startswith('pose.bones["'):
        keyed.add(fc.data_path.split('"')[1])
Dn = {n: D[:, i] for i, n in enumerate(names)}
bad = []
for n in list(Dn):
    dev_t = np.abs(Dn[n][:, :3, 3]).max(); dev_r = np.abs(Dn[n][:, :3, :3] - np.eye(3)).max()
    if n in keyed:
        if dev_t > 0.05 or dev_r > 5e-3:
            bad.append((n, round(float(dev_t), 3), round(float(dev_r), 4)))
        del Dn[n]
    elif dev_t < 0.01 and dev_r < 1e-4:
        del Dn[n]
print("BAKE keyed bones with a non-identity delta (left alone):", bad)
K = set(Dn)
for n in list(K):
    K |= {c.name for c in arm.data.bones[n].children_recursive}
K -= keyed
order = [b.name for b in arm.data.bones if b.name in K]           # parents first
print("BAKE corrective bones", len(Dn), "baked (incl. descendants)", len(order))
rest = {b.name: np.array(b.matrix_local) for b in arm.data.bones}
par = {b.name: (b.parent.name if b.parent else None) for b in arm.data.bones}
# evaluate only the armature
hidden = []
for o in bpy.data.objects:
    if o is not arm and not o.hide_viewport:
        o.hide_viewport = True; hidden.append(o)
sc = bpy.context.scene
fidx = {f: i for i, f in enumerate(frames)}
nF = len(frames)
L = np.zeros((len(order), nF, 3)); Q = np.zeros((len(order), nF, 4)); Sc = np.ones((len(order), nF, 3))
for i, f in enumerate(frames):
    sc.frame_set(f + T0)
    Moff = {pb.name: np.array(pb.matrix) for pb in arm.pose.bones}
    Mon = {}
    for j, n in enumerate(order):
        Mon[n] = (Dn[n][i] if n in Dn else np.eye(4)) @ Moff[n]
        p = par[n]
        Mp = Mon[p] if p in Mon else (Moff[p] if p else None)
        basis = (np.linalg.inv(np.linalg.inv(rest[p]) @ rest[n]) @ np.linalg.inv(Mp) @ Mon[n]) if p else np.linalg.inv(rest[n]) @ Mon[n]
        loc, rot, scl = Matrix(basis.tolist()).decompose()
        q = np.array([rot.w, rot.x, rot.y, rot.z])
        if i and np.dot(q, Q[j, i - 1]) < 0:
            q = -q
        L[j, i], Q[j, i], Sc[j, i] = loc[:], q, scl[:]
    if i % 200 == 0:
        print("BAKE frame", f, flush=True)
for o in hidden:
    o.hide_viewport = False
kf = np.r_[T_REST, np.array(frames, float) + T0]
for j, n in enumerate(order):
    pb = arm.pose.bones[n]; pb.rotation_mode = "QUATERNION"
    for path, vals, cnt, restv in ((f'pose.bones["{n}"].location', L[j], 3, [0, 0, 0]), (f'pose.bones["{n}"].rotation_quaternion', Q[j], 4, [1, 0, 0, 0]),
                                   (f'pose.bones["{n}"].scale', Sc[j], 3, [1, 1, 1])):
        for k in range(cnt):
            fc = act.fcurve_ensure_for_datablock(arm, path, index=k) if hasattr(act, "fcurve_ensure_for_datablock") else act.fcurves.new(path, index=k)
            fc.keyframe_points.clear()
            v = np.r_[restv[k], vals[:, k]]
            fc.keyframe_points.add(len(kf))
            fc.keyframe_points.foreach_set("co", np.stack([kf, v], 1).ravel())
            fc.keyframe_points.foreach_set("interpolation", [bpy.types.Keyframe.bl_rna.properties["interpolation"].enum_items["LINEAR"].value] * len(kf))
            fc.update()
bpy.ops.wm.save_as_mainfile(filepath=out, compress=False)
print("BAKE OK", out, len(order), "bones,", nF, "frames")

"""Glasses for a MetaHuman (viola_right's thin metal frames, from the character model), modelled in the reference pose of the ASSEMBLED face
(body/<p>_built_face.fbx), exported for Unreal like the cellist's hat (static mesh in component space, attached to the face's 'head' socket).

    blender -b --factory-startup -P bl_glasses.py -- <player> [--w 0.026 --h 0.019 --r 0.008 --wire 0.0013 --lens-dy 0.024]
-> T:/unreal/metahuman/hair/<p>_hat_ue.fbx (the name the hat pipeline reads), <p>_glasses.json, qa render <p>_glasses_qa.png
Frames: two rounded rectangles centred on the eye joints, the lens plane --lens-dy in front of them, a bridge arc, temples back to above the ears
(found by ray casts on the head) bending down behind them. Wire = a tube of radius --wire."""
import bpy, bmesh, sys, json, math
import numpy as np
from mathutils import Vector, Matrix
from mathutils.bvhtree import BVHTree

a = sys.argv[sys.argv.index("--") + 1:]
P = a[0]
def opt(n, d): return float(a[a.index(n) + 1]) if n in a else d
W, Hh, R, WIRE, DY = opt("--w", 0.024), opt("--h", 0.019), opt("--r", 0.008), opt("--wire", 0.0013), opt("--lens-dy", 0.024)
WORK = "T:/unreal/metahuman"
bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.ops.import_scene.fbx(filepath=f"{WORK}/body/{P}_built_face.fbx", automatic_bone_orientation=False)
arm = next(o for o in bpy.data.objects if o.type == "ARMATURE")
face = max((o for o in bpy.data.objects if o.type == "MESH"), key=lambda o: len(o.data.vertices))
J = lambda n: np.array(arm.matrix_world @ arm.data.bones[n].head_local)
eL, eR = J("FACIAL_L_Eye"), J("FACIAL_R_Eye")
dg = bpy.context.evaluated_depsgraph_get()
fe = face.evaluated_get(dg); fm = fe.to_mesh(); M = np.array(fe.matrix_world)
V = np.array([v.co[:] for v in fm.vertices]) @ M[:3, :3].T + M[:3, 3]
fm.calc_loop_triangles()
mi = np.array([t.material_index for t in fm.loop_triangles]); T = np.array([t.vertices[:] for t in fm.loop_triangles])
T = T[mi == 0]                                    # head skin only
tree = BVHTree.FromPolygons([Vector(p) for p in V], T.tolist())
front = min(eL[1], eR[1]) - DY                    # the face looks along -y
def rrect(c, w, h, r, n=64):
    pts = []
    for k in range(n):
        t = 2 * math.pi * k / n
        x, z = math.cos(t), math.sin(t)
        # superellipse-like rounded rectangle
        e = 2.0 / max(0.25, (r / min(w, h)) * 2.0) if False else 4.0
        sx = math.copysign(abs(x) ** (2 / e), x) * w; sz = math.copysign(abs(z) ** (2 / e), z) * h
        pts.append(np.array([c[0] + sx, front, c[2] + sz]))
    return pts
curves = []
rimL = rrect(eL, W, Hh, R); rimR = rrect(eR, W, Hh, R)
curves.append(rimL + [rimL[0]]); curves.append(rimR + [rimR[0]])
# bridge: from the inner top of each rim, a shallow arc over the nose
mid = (eL + eR) / 2                                 # inner top corner of each rim = the rim point nearest the nose bridge, upper half
iL = min((p for p in rimL if p[2] > eL[2]), key=lambda p: abs(p[0] - mid[0]))
iR = min((p for p in rimR if p[2] > eR[2]), key=lambda p: abs(p[0] - mid[0]))
br = [iL + (iR - iL) * t + np.array([0, -0.002 * math.sin(math.pi * t), 0.0015 * math.sin(math.pi * t)]) for t in np.linspace(0, 1, 12)]
curves.append(br)
info = {"eyes": [eL.tolist(), eR.tolist()], "lens_plane_y": float(front)}
for e, rim in ((eL, rimL), (eR, rimR)):
    s = np.sign(e[0] - (eL[0] + eR[0]) / 2)
    hinge = max(rim, key=lambda p: s * p[0] + 0.3 * p[2])
    # ear: ray from beside the head inwards at eye height, a bit behind the eye
    path = [hinge]
    for k, dy in enumerate(np.linspace(0.01, 0.095, 10)):
        y = front + dy
        o = Vector((e[0] + s * 0.2, y, e[2] + 0.004))
        h = tree.ray_cast(o, Vector((-s, 0, 0)), 0.3)
        x = (h[0].x + s * 0.004) if h[0] is not None else path[-1][0]
        x = s * max(s * x, s * hinge[0])             # straight back from the hinge, never inwards across the lens
        path.append(np.array([x, y, e[2] + 0.004 - 0.002 * k / 9]))
    end = path[-1]
    for k in range(1, 6):                         # down behind the ear
        path.append(end + np.array([-s * 0.002 * k / 5, 0.006 * k / 5, -0.018 * k / 5]))
    curves.append(path)
    info["temple_" + ("l" if s > 0 else "r")] = [p.tolist() for p in path[::3]]
# tubes
cu = bpy.data.curves.new("glasses", "CURVE"); cu.dimensions = "3D"; cu.bevel_depth = WIRE; cu.bevel_resolution = 3
for c in curves:
    sp = cu.splines.new("POLY"); sp.points.add(len(c) - 1)
    for p, q in zip(sp.points, c): p.co = (*q, 1.0)
ob = bpy.data.objects.new("glasses", cu); bpy.context.scene.collection.objects.link(ob)
bpy.context.view_layer.objects.active = ob; ob.select_set(True)
bpy.ops.object.convert(target="MESH")
g = bpy.context.view_layer.objects.active; g.name = "glasses"
m = bpy.data.materials.new("M_glasses_frame"); g.data.materials.append(m)
for o in list(bpy.data.objects):
    if o is not g: bpy.data.objects.remove(o, do_unlink=True)
for o in bpy.data.objects: o.select_set(o is g)
out = f"{WORK}/hair/{P}_hat_ue.fbx"
bpy.ops.export_scene.fbx(filepath=out, use_selection=True, object_types={"MESH"}, apply_unit_scale=True, apply_scale_options="FBX_SCALE_UNITS",
                         mesh_smooth_type="FACE", add_leaf_bones=False, bake_space_transform=False)
info["verts"] = len(g.data.vertices); info["fbx"] = out
json.dump(info, open(f"{WORK}/hair/{P}_glasses.json", "w"), indent=1)
print("GLASSES", out, info["verts"], "lens plane y", round(front, 4))

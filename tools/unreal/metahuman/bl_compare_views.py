"""Likeness comparison renders of an exported MetaHuman head: the SAME albedo for every candidate (colours of the textured target head
transferred to the nearest vertices), neutral studio light, the reference set's framing and yaw convention.

  blender -b --factory-startup -P bl_compare_views.py -- <head.fbx> <target.glb> <xform.json> <out_dir> [--yaws 0,30,60,90] [--res 1400]
Writes <out_dir>/render_y000.png ... (+yaw: head turned to HER left, nose to the image right, as head_y030.png of the references).
--ref-out <dir>: also render the textured target itself (aligned by the xform, same camera / light) as <dir>/head_y000.png ... - the
reference set for likeness.py when the source model is the identity target (the other players: no generated reference images).
"""
import json, math, os, sys
import bpy
import numpy as np
from mathutils import Matrix, Vector
from mathutils.bvhtree import BVHTree

a = sys.argv[sys.argv.index("--") + 1:]
fbx, glb, xform, out = a[:4]
def opt(n, d):
    return a[a.index(n) + 1] if n in a else d
yaws = [int(v) for v in opt("--yaws", "0,30,60,90").split(",")]
res = int(opt("--res", "1400"))
os.makedirs(out, exist_ok=True)
bpy.ops.wm.read_factory_settings(use_empty=True)

# target with texture
bpy.ops.import_scene.gltf(filepath=glb)
bpy.context.view_layer.update()
X = np.array(json.load(open(xform)))
tv, tris, tuv, timg, off = [], [], [], [], 0
images = []
for tg in [o for o in bpy.context.scene.objects if o.type == "MESH"]:
    M = X @ np.array(tg.matrix_world)
    me = tg.data
    me.calc_loop_triangles()
    co = np.array([v.co for v in me.vertices]) @ M[:3, :3].T + M[:3, 3]
    uvl = np.array([d.uv[:] for d in me.uv_layers.active.data])
    img = None
    for m in me.materials:
        for n in m.node_tree.nodes:
            if n.type == "TEX_IMAGE" and n.image and (img is None or "color" in n.image.name.lower() or "base" in n.image.name.lower()):
                img = n.image
    if img is None:                                  # untextured part (e.g. a watch / helper mesh of a full-body model): skip
        print("skip untextured", tg.name); continue
    if img not in images:
        images.append(img)
    for t in me.loop_triangles:
        tris.append([v + off for v in t.vertices]); tuv.append([uvl[l] for l in t.loops]); timg.append(images.index(img))
    tv.append(co); off += len(co)
tv = np.concatenate(tv); tris = np.array(tris); tuv = np.array(tuv)
PX = []
for img in images:
    w, h = img.size
    PX.append(np.array(img.pixels[:], dtype=np.float32).reshape(h, w, 4))
print("target bbox", tv.min(0), tv.max(0))
print("target:", len(tv), "verts", len(tris), "tris", [i.name for i in images])
def eye_mid(f):
    b4 = set(bpy.data.objects)
    bpy.ops.import_scene.fbx(filepath=f, automatic_bone_orientation=False)
    bpy.context.view_layer.update()
    new = [o for o in bpy.data.objects if o not in b4]
    arm_ = next(o for o in new if o.type == "ARMATURE")
    e = np.mean([np.array(arm_.matrix_world @ arm_.data.bones[n].head_local) for n in ("FACIAL_L_Eye", "FACIAL_R_Eye")], axis=0)
    for o in new:
        bpy.data.objects.remove(o)
    return e
if "--ref-fbx" in a:                                 # the target was aligned to this head; candidates may sit elsewhere (root offset)
    shift = eye_mid(fbx) - eye_mid(opt("--ref-fbx", ""))
else:
    shift = np.zeros(3)
if True:
    tv = tv + shift
    print("target shifted by", np.round(shift, 4))
bvh = BVHTree.FromPolygons([Vector(v) for v in tv], [tuple(t) for t in tris])
tgt_objs = list(bpy.context.scene.objects)

before = set(bpy.data.objects)
bpy.ops.import_scene.fbx(filepath=fbx, automatic_bone_orientation=False)
head = max((o for o in bpy.data.objects if o not in before and o.type == "MESH"), key=lambda o: len(o.data.vertices))
for o in bpy.data.objects:
    if o not in before and o.type == "MESH" and o is not head:
        bpy.data.objects.remove(o)
bpy.context.view_layer.update()
HMw = np.array(head.matrix_world)
_e = head.evaluated_get(bpy.context.evaluated_depsgraph_get())
_m = _e.to_mesh()
hv = np.array([v.co for v in _m.vertices]) @ HMw[:3, :3].T + HMw[:3, 3]      # as displayed (armature in its rest pose)
_e.to_mesh_clear()
print("head bbox", hv.min(0), hv.max(0))
col = np.zeros((len(hv), 4), np.float32); col[:, 3] = 1
for i, p in enumerate(hv):
    loc, nrm, idx, dist = bvh.find_nearest(Vector(p))
    if loc is None:
        col[i, :3] = 0.5; continue
    t = tris[idx]; A, B, C = tv[t[0]], tv[t[1]], tv[t[2]]
    v0, v1, v2 = B - A, C - A, np.array(loc) - A
    d00, d01, d11, d20, d21 = v0 @ v0, v0 @ v1, v1 @ v1, v2 @ v0, v2 @ v1
    den = d00 * d11 - d01 * d01 + 1e-20
    bv = (d11 * d20 - d01 * d21) / den; bw = (d00 * d21 - d01 * d20) / den
    u = tuv[idx][0] * (1 - bv - bw) + tuv[idx][1] * bv + tuv[idx][2] * bw
    px = PX[timg[idx]]; h, w = px.shape[:2]
    col[i] = px[min(h - 1, max(0, int(u[1] % 1.0 * h))), min(w - 1, max(0, int(u[0] % 1.0 * w)))]
    col[i, 3] = 1
ca = head.data.color_attributes.new("albedo", "FLOAT_COLOR", "POINT")
ca.data.foreach_set("color", col.ravel())
REF_OUT = opt("--ref-out", "")
if REF_OUT:
    os.makedirs(REF_OUT, exist_ok=True)
    XS = X.copy(); XS[:3, 3] += shift
    for o in tgt_objs:
        if o.parent is None:
            o.matrix_world = Matrix(XS.tolist()) @ o.matrix_world
        o.hide_render = True
    bpy.context.view_layer.update()
else:
    for o in tgt_objs:
        bpy.data.objects.remove(o)
# materials: skin + eyes + teeth from the transferred colours, helper shells (slots named M_Hide*) removed
mat = bpy.data.materials.new("albedo"); mat.use_nodes = True
nt = mat.node_tree; b = nt.nodes["Principled BSDF"]
at = nt.nodes.new("ShaderNodeVertexColor"); at.layer_name = "albedo"
nt.links.new(at.outputs["Color"], b.inputs["Base Color"])
b.inputs["Roughness"].default_value = 0.55
if "Subsurface Weight" in b.inputs:
    b.inputs["Subsurface Weight"].default_value = 0.0
hide = [i for i, m in enumerate(head.data.materials) if m and "Hide" in m.name]
import bmesh
bm = bmesh.new(); bm.from_mesh(head.data)
bmesh.ops.delete(bm, geom=[f for f in bm.faces if f.material_index in hide], context="FACES")
bm.to_mesh(head.data); bm.free()
for i in range(len(head.data.materials)):
    head.data.materials[i] = mat
for p in head.data.polygons:
    p.use_smooth = True

sc = bpy.context.scene
for e in ("BLENDER_EEVEE_NEXT", "BLENDER_EEVEE"):
    try:
        sc.render.engine = e; break
    except Exception:
        pass
wd = bpy.data.worlds.new("w"); sc.world = wd; wd.use_nodes = True
wd.node_tree.nodes["Background"].inputs[0].default_value = (0.78, 0.78, 0.78, 1)
wd.node_tree.nodes["Background"].inputs[1].default_value = 0.75
key = bpy.data.objects.new("key", bpy.data.lights.new("key", "AREA")); sc.collection.objects.link(key)
key.data.size = 1.5; key.data.energy = 12
bones = None
arm = next((o for o in bpy.data.objects if o.type == "ARMATURE"), None)
eye = np.mean([np.array(arm.matrix_world @ arm.data.bones[n].head_local) for n in ("FACIAL_L_Eye", "FACIAL_R_Eye")], axis=0)
key.location = (eye[0] + 0.3, eye[1] - 1.6, eye[2] + 0.5)
key.rotation_euler = (math.radians(72), 0, math.radians(10))
cam = bpy.data.objects.new("cam", bpy.data.cameras.new("cam")); sc.collection.objects.link(cam); sc.camera = cam
cam.data.lens = 85; cam.data.sensor_width = 36
top = hv[:, 2].max()
centre = Vector((eye[0], eye[1] + 0.09, eye[2] - 0.045))            # about the head's centre; framing like the references
dist = 1.55
sc.render.resolution_x = int(res * 0.75); sc.render.resolution_y = res
sc.view_settings.view_transform = "Standard"
pivot = bpy.data.objects.new("pivot", None); sc.collection.objects.link(pivot)
pivot.location = (eye[0], eye[1] + 0.09, 0)
bpy.context.view_layer.update()
for o in bpy.data.objects:
    if o.parent is None and o not in (cam, key, pivot):
        mw = o.matrix_world.copy(); o.parent = pivot; o.matrix_parent_inverse = pivot.matrix_world.inverted(); o.matrix_world = mw
cam.location = (centre.x, centre.y - dist, centre.z); cam.rotation_euler = (math.pi / 2, 0, 0)
cam.data.sensor_fit = "VERTICAL"
for y in yaws:
    pivot.rotation_euler = (0, 0, math.radians(y))
    sc.render.filepath = f"{out}/render_y{y:03d}.png" if y >= 0 else f"{out}/render_y{y}.png"
    bpy.ops.render.render(write_still=True)
    print("rendered", sc.render.filepath)
if REF_OUT:
    head.hide_render = True
    for o in tgt_objs:
        o.hide_render = False
        if o.type == "MESH":
            for m in o.data.materials:
                b_ = m.node_tree.nodes.get("Principled BSDF") if m and m.use_nodes else None
                if b_:
                    b_.inputs["Metallic"].default_value = 0.0; b_.inputs["Roughness"].default_value = 0.55
    for y in yaws:
        pivot.rotation_euler = (0, 0, math.radians(y))
        sc.render.filepath = f"{REF_OUT}/head_y{y:03d}.png" if y >= 0 else f"{REF_OUT}/head_y{y}.png"
        bpy.ops.render.render(write_still=True)
        print("rendered ref", sc.render.filepath)
